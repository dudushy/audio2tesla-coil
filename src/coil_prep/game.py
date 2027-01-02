"""GAME: voz cantada -> notas (início, fim e altura), por um modelo treinado só para isso.

GAME ("Generative Adaptive MIDI Extractor", Team OpenVPI; https://github.com/openvpi/GAME) é o
sucessor do SOME. Em vez de medir a altura quadro a quadro e decidir por regras onde cada nota
começa e acaba (`voice.notes_from_track`), ele prevê as fronteiras das notas (um laço de difusão
discreta, D3PM) e depois a altura de cada uma, com centésimos de semitom. Foi treinado com ruído,
eco e acompanhamento misturados, então aguenta a voz separada com vazamento.

Roda no onnxruntime, o mesmo do Basic Pitch e do RMVPE: não precisa do PyTorch. O projeto publica
os grafos ONNX mas não o laço de inferência; o daqui segue o ONNX.md e o `inference/me_infer.py`
do repositório (código MIT). Os pesos são CC BY-NC-SA 4.0 (uso não comercial): por isso são
baixados na 1ª vez para o cache e nunca entram na imagem nem no repositório.
"""

import contextlib
import json
import os
import shutil
import threading
import zipfile
import zlib
from pathlib import Path

import numpy as np

from .downloads import fetch

VERSION = "1.0.3"
# tamanho -> bytes do zip da release (o "small" tem ~12 M de parâmetros; o "large", ~100 M)
MODELS = {"small": 45_676_364, "medium": 179_775_226, "large": 361_619_205}
DEFAULT = "small"
URL = "https://github.com/openvpi/GAME/releases/download/v{v}/GAME-{v}-{size}-onnx.zip"
PARTS = ("encoder", "segmenter", "estimator", "dur2bd", "bd2dur")

SR = 44100
STEPS = 8  # passos do D3PM (padrão do `infer.py extract`: t0 = 0, 8 passos)
SEG_THRESHOLD = 0.2  # confiança mínima de uma fronteira (recomendado pelo projeto)
SEG_RADIUS = 2  # quadros (20 ms): a fronteira é o máximo local neste raio
EST_THRESHOLD = 0.2  # confiança mínima para a nota ter voz
# corte em pedaços nos silêncios, como o `infer.py` (slicer: -40 dB, 200 ms de silêncio, 1 s)
HOP = 441  # 10 ms
SILENCE_DB = -40.0
MIN_SILENCE = 0.2  # s
MIN_CHUNK = 1.0  # s
MAX_CHUNK = 30.0  # s; o custo do modelo cresce com o quadrado do tamanho do pedaço
PAD = 0.1  # s de silêncio mantido em cada ponta do pedaço
MIN_NOTE = 0.04  # s
SEED = 1337
ATTEMPTS = 6  # há plano B (voice.notes_from_track): sem rede, desiste em ~1 min

_lock = threading.Lock()
_sessions: dict[str, dict] = {}


def model_dir(size: str = DEFAULT) -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "coil-prep" / f"game-{VERSION}-{size}"


def available() -> bool:
    try:
        import onnxruntime  # noqa: F401
    except ImportError:
        return False
    return True


def downloaded(size: str = DEFAULT) -> bool:
    dst = model_dir(size)
    return all((dst / f"{p}.onnx").is_file() for p in PARTS) and (dst / "config.json").is_file()


@contextlib.contextmanager
def _download_lock(dst: Path):
    """Um download por vez entre processos (o app e a linha de comando dividem o cache)."""
    try:
        import fcntl
    except ImportError:  # Windows: sem trava entre processos
        yield
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    with open(dst.with_name(dst.name + ".lock"), "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _download(size: str) -> Path:
    """Baixa e extrai os grafos ONNX (com retomada). Só os arquivos esperados saem do zip."""
    dst = model_dir(size)
    if downloaded(size):
        return dst
    with _download_lock(dst):
        if downloaded(size):  # outro processo terminou enquanto este esperava
            return dst
        # `with_suffix` cortaria o ".3-small" do nome e todos os tamanhos dividiriam um zip
        archive = dst.with_name(dst.name + ".zip")
        fetch(URL.format(v=VERSION, size=size), archive, MODELS[size], ATTEMPTS)
        dst.mkdir(parents=True, exist_ok=True)
        wanted = {f"{p}.onnx" for p in PARTS} | {"config.json"}
        try:
            with zipfile.ZipFile(archive) as z:
                for info in z.infolist():
                    name = Path(info.filename).name
                    if name in wanted and not info.is_dir():
                        tmp = dst / (name + ".part")
                        with z.open(info) as src, open(tmp, "wb") as out:
                            while block := src.read(1 << 20):
                                out.write(block)
                        os.replace(tmp, dst / name)
        except (zipfile.BadZipFile, zlib.error) as e:
            archive.unlink(missing_ok=True)  # senão o zip estragado seria reaproveitado para sempre
            raise RuntimeError(f"download do GAME corrompido ({e})") from None
        missing = [n for n in wanted if not (dst / n).is_file()]
        if missing:
            raise RuntimeError(f"modelo GAME incompleto: faltam {', '.join(sorted(missing))}")
        archive.unlink(missing_ok=True)
    return dst


def _model(size: str) -> dict:
    if size not in MODELS:
        raise ValueError(f"tamanho do GAME desconhecido: {size}")
    with _lock:
        if size not in _sessions:
            try:
                import onnxruntime as ort
            except ImportError as e:
                raise RuntimeError(f"GAME precisa do onnxruntime ({e})") from None
            folder = _download(size)
            # o laço do D3PM sorteia números: com a semente fixa, a mesma música dá as mesmas
            # notas quando cada geração roda num processo novo (o padrão, ver worker.py); com
            # COIL_ISOLATE=0 o sorteio continua de onde parou e as notas podem variar um pouco
            ort.set_seed(SEED)
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = min(4, os.cpu_count() or 1)
            opts.log_severity_level = 3
            # sem a arena: cada pedaço tem um tamanho, e a arena guardaria o maior de todos
            opts.enable_cpu_mem_arena = False
            try:
                config = json.loads((folder / "config.json").read_text())
                if config.get("samplerate") != SR or not config.get("loop"):
                    raise ValueError("formato inesperado")
                _sessions[size] = {
                    p: ort.InferenceSession(
                        str(folder / f"{p}.onnx"), opts, providers=["CPUExecutionProvider"]
                    )
                    for p in PARTS
                } | {"timestep": float(config["timestep"])}
            except Exception as e:  # noqa: BLE001 (os erros do onnxruntime derivam de Exception)
                shutil.rmtree(folder, ignore_errors=True)  # a próxima geração baixa de novo
                raise RuntimeError(f"modelo GAME ilegível ({e})") from None
        return _sessions[size]


def chunks(y: np.ndarray, sr: int = SR) -> list[tuple[int, int]]:
    """Pedaços [início, fim) em amostras, cortados nos silêncios; o que é só silêncio fica fora."""
    n = len(y)
    peak = float(np.max(np.abs(y))) if n else 0.0
    if peak <= 0:
        return []
    frames = n // HOP
    if frames < 2:
        return [(0, n)]
    power = (y[: frames * HOP].astype(np.float64) ** 2).reshape(frames, HOP).mean(axis=1)
    level = np.sqrt(np.convolve(power, np.ones(4) / 4, mode="same"))  # janela de ~40 ms
    loud = level >= peak * 10 ** (SILENCE_DB / 20)
    edges = np.flatnonzero(np.diff(np.concatenate(([0], loud.view(np.int8), [0]))))
    runs = [[int(a), int(b)] for a, b in zip(edges[::2], edges[1::2], strict=True)]
    if not runs:
        return []
    gap, pad = round(MIN_SILENCE * sr / HOP), round(PAD * sr / HOP)
    merged = [runs[0]]
    for a, b in runs[1:]:
        short = (merged[-1][1] - merged[-1][0]) * HOP < MIN_CHUNK * sr
        if a - merged[-1][1] < gap or (short and (b - merged[-1][0]) * HOP <= MAX_CHUNK * sr):
            merged[-1][1] = b
        else:
            merged.append([a, b])
    out = []
    limit = round(MAX_CHUNK * sr / HOP)
    for i, (a, b) in enumerate(merged):
        a = max(a - pad, merged[i - 1][1] if i else 0)
        b = min(b + pad, merged[i + 1][0] if i + 1 < len(merged) else frames)
        while b - a > limit:  # trecho sem pausa: corta no ponto mais fraco da 2ª metade da janela
            cut = a + limit // 2 + int(np.argmin(level[a + limit // 2 : a + limit]))
            out.append((a * HOP, cut * HOP))
            a = cut
        out.append((a * HOP, n if b == frames else b * HOP))
    return out


def _transcribe(model: dict, wave: np.ndarray) -> list[tuple[float, float, float]]:
    """Notas (início, fim, altura MIDI) de um pedaço, com o tempo contado do começo dele."""
    seconds = np.array([len(wave) / SR], np.float32)
    x_seg, x_est, mask = model["encoder"].run(
        None, {"waveform": wave[None].astype(np.float32), "duration": seconds}
    )
    (known,) = model["dur2bd"].run(None, {"durations": seconds[None], "maskT": mask})
    boundaries = known
    for step in range(STEPS):
        (boundaries,) = model["segmenter"].run(
            None,
            {
                "x_seg": x_seg,
                "language": np.zeros(1, np.int64),  # 0 = qualquer idioma
                "known_boundaries": known,
                "prev_boundaries": boundaries,
                "t": np.array([step / STEPS], np.float32),
                "maskT": mask,
                "threshold": np.array(SEG_THRESHOLD, np.float32),
                "radius": np.array(SEG_RADIUS, np.int64),
            },
        )
    durations, mask_n = model["bd2dur"].run(None, {"boundaries": boundaries, "maskT": mask})
    presence, scores = model["estimator"].run(
        None,
        {
            "x_est": x_est,
            "boundaries": boundaries,
            "maskT": mask,
            "maskN": mask_n,
            "threshold": np.array(EST_THRESHOLD, np.float32),
        },
    )
    out, t = [], 0.0
    for d, ok, sung, pitch in zip(durations[0], mask_n[0], presence[0], scores[0], strict=True):
        if not ok:
            break
        if sung and d >= MIN_NOTE and np.isfinite(pitch) and pitch > 0:
            out.append((t, t + float(d), float(pitch)))
        t += float(d)
    return out


def notes_from_audio(y: np.ndarray, sr: int = SR, size: str = DEFAULT) -> list[tuple]:
    """Segmentos (início, fim, (altura MIDI fracionária,)) da voz em `y` (mono, 44,1 kHz)."""
    if sr != SR:
        raise ValueError(f"o GAME espera áudio a {SR} Hz")
    y = np.asarray(y, np.float32)
    peak = float(np.max(np.abs(y))) if len(y) else 0.0
    if peak <= 0:
        return []
    model = _model(size)
    out = []
    with _lock:  # uma transcrição por vez: as sessões são compartilhadas e pesadas
        for a, b in chunks(y):
            try:
                found = _transcribe(model, y[a:b] / peak * 0.9)
            except Exception as e:  # noqa: BLE001 (os erros do onnxruntime derivam de Exception)
                raise RuntimeError(f"o GAME falhou ao ler a voz ({e})") from None
            for start, end, pitch in found:
                t = a / SR
                out.append((round(t + start, 3), round(t + end, 3), (round(pitch, 2),)))
    return out


def voice_notes(path, size: str = DEFAULT) -> list[tuple]:
    """Notas da voz gravada em `path` (voz separada, cantarolada ou com acompanhamento leve)."""
    from .ffmpeg import decode_mono
    from .voice import _articulate

    return _articulate(notes_from_audio(decode_mono(path, SR), SR, size))
