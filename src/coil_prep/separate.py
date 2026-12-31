"""Separação de partes da música (stems). Roda em CPU: é lenta, por isso há cache.

Separadores (escolha do usuário; medidos num PC de 6 núcleos, 30 s de música):
- "demucs": Demucs htdemucs, 4 partes (voz, bateria, baixo, outros). ~24 s.
- "demucs_hq": Demucs htdemucs_ft (4 modelos afinados, um por parte). Melhor, ~90 s.
- "roformer": Mel-Band RoFormer (python-audio-separator), estado da arte para isolar a voz.
  Só separa voz x instrumental; as outras partes seguem com o Demucs.
Piano e guitarra só existem no Demucs de 6 partes (htdemucs_6s, ~23 s), qualquer que seja o
separador escolhido (a separação de piano é a mais fraca dos modelos).
"""

import importlib.util
import os
import re
import shutil
import subprocess
import sys
import wave
from collections.abc import Callable
from pathlib import Path

import numpy as np

from .downloads import fetch
from .ffmpeg import FfmpegError, run_ffmpeg

STEMS = ("vocals", "other", "bass", "drums", "piano", "guitar")
SEPARATOR_CHOICES = ("demucs", "demucs_hq", "roformer")
MODEL_COUNT = {"htdemucs_ft": 4}  # sacola de modelos: uma barra de progresso por modelo
BAR = re.compile(r"\|\s*([\d.]+)/([\d.]+)\s*\[")  # "| 52.6/117.0 [" da barra do tqdm
OnProgress = Callable[[float], None]
MODEL = "htdemucs"
DEMUCS_MODELS = {"demucs": "htdemucs", "demucs_hq": "htdemucs_ft"}
SIX_STEMS = "htdemucs_6s"
ROFORMER_MODEL = "vocals_mel_band_roformer.ckpt"  # Kimberley Jensen, SDR 12,6 na voz (a melhor)
ROFORMER_FILES = {  # baixados aqui (com retomada); o audio-separator só os encontra prontos
    "vocals_mel_band_roformer.ckpt": 913106900,
    "vocals_mel_band_roformer.yaml": 944,
}
ROFORMER_URL = (
    "https://github.com/nomadkaraoke/python-audio-separator/releases/download/model-configs/"
)
DEFAULT_STEM = "other"  # melhor na Blue (melodia em sintes); em música cantada teste --stem vocals
DEFAULT_DIR = Path("separated")  # já está no .gitignore
_popen = subprocess.Popen  # trocado nos testes sem afetar o ffmpeg (que também usa subprocess)


def can_separate() -> bool:
    """O Demucs está instalado? (a imagem lite não tem)"""
    return importlib.util.find_spec("demucs") is not None


def model_for(stem: str, separator: str = "demucs") -> str:
    """Nome do modelo que separa `stem` com o `separator` escolhido (também a pasta do cache)."""
    if separator not in SEPARATOR_CHOICES:
        raise ValueError(f"separador inválido: {separator}")
    if stem in ("piano", "guitar"):
        return SIX_STEMS
    if separator == "roformer" and stem == "vocals":
        return "roformer"
    return DEMUCS_MODELS.get(separator, MODEL)


def stem_path(src: Path, stem: str, out_dir: Path, model: str = MODEL) -> Path:
    """Onde fica o stem: <out>/<modelo>/<nome da faixa>/<stem>.wav."""
    return out_dir / model / src.stem / f"{stem}.wav"


def separate(
    src: Path,
    stem: str = DEFAULT_STEM,
    out_dir: Path = DEFAULT_DIR,
    separator: str = "demucs",
    on_progress: OnProgress | None = None,
) -> Path:
    """Devolve o WAV do stem pedido, separando só se ainda não existir em `out_dir`.

    `on_progress` recebe a fração já separada (0..1), lida da barra que o Demucs imprime.
    """
    if stem not in STEMS:
        raise ValueError(f"parte inválida: {stem}")
    model = model_for(stem, separator)
    target = stem_path(src, stem, out_dir, model)
    if target.exists():
        return target
    if model == "roformer":
        return _roformer(src, target)
    return _demucs(src, stem, out_dir, model, target, on_progress)


def separate_band(
    src: Path, out_dir: Path = DEFAULT_DIR, on_progress: OnProgress | None = None
) -> dict[str, Path]:
    """Voz, baixo, bateria e o resto ("other") numa passada só do Demucs: {parte: WAV}.

    Custa o mesmo que separar só a voz. Também grava a soma sem a voz (`no_vocals.wav`), que o
    modo automático procura ao lado da voz já separada.
    """
    stems = {s: stem_path(src, s, out_dir) for s in ("vocals", "drums", "bass", "other")}
    backing = stems["vocals"].with_name("no_vocals.wav")
    if not all(p.exists() for p in stems.values()):
        _demucs(src, None, out_dir, MODEL, stems["vocals"], on_progress)
    if not backing.exists():
        inputs = [a for s in ("drums", "bass", "other") for a in ("-i", str(stems[s]))]
        partial = backing.with_name("no_vocals.part.wav")
        run_ffmpeg(["-y", *inputs, "-filter_complex", "amix=inputs=3:normalize=0", str(partial)])
        partial.replace(backing)
    return stems


def _demucs(
    src: Path,
    stem: str | None,
    out_dir: Path,
    model: str,
    target: Path,
    on_progress: OnProgress | None = None,
) -> Path:
    """Separa `stem` do resto, ou as 4 partes se `stem` é None."""
    if not can_separate():
        raise RuntimeError(
            "Demucs não instalado. Instale o extra: pip install -e '.[separate]' "
            "(no Docker: rebuild com WITH_SEPARATE=1)\n"
            "(baixa o PyTorch, vários GB; o modelo é baixado na primeira execução)"
        )
    work = out_dir / model / f"_chunks-{src.stem}"
    pcm = _to_pcm(src, work)
    if pcm is not None and _frames(pcm) > CHUNK_TRIGGER * SR:
        try:
            _demucs_chunked(pcm, stem, out_dir, model, target.parent, work, on_progress)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        if not target.exists():
            raise RuntimeError(f"Demucs falhou ao separar {src}: a parte pedida não foi gravada")
        return target
    shutil.rmtree(work, ignore_errors=True)  # música curta: o Demucs lê o arquivo original
    _run_demucs(src, stem, out_dir, model, BarReader(MODEL_COUNT.get(model, 1), on_progress))
    if not target.exists():
        raise RuntimeError(f"Demucs falhou ao separar {src}: a parte pedida não foi gravada")
    return target


def _run_demucs(src: Path, stem: str | None, out_dir: Path, model: str, bars: "BarReader") -> None:
    cmd = [
        sys.executable, "-m", "demucs", "-d", "cpu", "-n", model,
        *(["--two-stems", stem] if stem else []), "-o", str(out_dir), str(src),
    ]  # fmt: skip
    # saída capturada: o TUI ocupa o terminal, então o Demucs não pode escrever nele
    proc = _popen(
        cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace"
    )
    assert proc.stderr is not None
    for chunk in iter(lambda: proc.stderr.read(256), ""):
        bars.feed(chunk)
    code = proc.wait()
    if code != 0:
        tail = bars.text().strip().splitlines()[-5:]
        raise RuntimeError(f"Demucs falhou ao separar {src}:\n" + "\n".join(tail))


# Música longa em pedaços: o Demucs guarda a música inteira e as partes na memória, e o pico
# cresce ~0,3 GB por minuto (medido: 1,8 GB com 4 min, 3,6 GB com 10 min). Em pedaços de 2 min
# com 5 s de sobreposição (emendados com crossfade), o pico fica no de uma música de 2 min.
SR = 44100  # taxa dos modelos do Demucs
CHUNK_SECONDS = 120.0
OVERLAP_SECONDS = 5.0
CHUNK_TRIGGER = 150.0  # até aqui a música vai inteira (sem emendas)


def _to_pcm(src: Path, work: Path) -> Path | None:
    """WAV 16 bits estéreo a 44,1 kHz, para cortar por amostra. None se o ffmpeg não lê."""
    work.mkdir(parents=True, exist_ok=True)
    dst = work / "full.wav"
    try:
        run_ffmpeg(["-y", "-i", str(src), "-vn", "-ac", "2", "-ar", str(SR),
                    "-c:a", "pcm_s16le", str(dst)])  # fmt: skip
    except FfmpegError:
        return None
    return dst


def _frames(path: Path) -> int:
    with wave.open(str(path)) as w:
        return w.getnframes()


def chunk_spans(frames: int, size: int, overlap: int) -> list[tuple[int, int]]:
    """(início, fim) em amostras de cada pedaço; cada um sobrepõe o anterior em `overlap`.

    O último pedaço nunca é menor que a sobreposição (senão a emenda não cabe nele).
    """
    spans, start, step = [], 0, size - overlap
    while True:
        end = min(start + size, frames)
        spans.append((start, end))
        if end >= frames:
            return spans
        start += step
        if frames - start < 2 * overlap:  # sobra pequena: estica o pedaço atual até o fim
            spans[-1] = (spans[-1][0], frames)
            return spans


def _demucs_chunked(
    pcm: Path,
    stem: str | None,
    out_dir: Path,
    model: str,
    dest: Path,
    work: Path,
    on_progress: OnProgress | None,
) -> None:
    spans = chunk_spans(_frames(pcm), int(CHUNK_SECONDS * SR), int(OVERLAP_SECONDS * SR))
    models = MODEL_COUNT.get(model, 1)
    names = []
    with wave.open(str(pcm)) as w:
        params = w.getparams()
        for i, (a, b) in enumerate(spans):
            name = f"part{i:03d}"
            w.setpos(a)
            with wave.open(str(work / f"{name}.wav"), "wb") as out:
                out.setparams(params)
                out.writeframes(w.readframes(b - a))
            names.append(name)
    (work / "full.wav").unlink()
    for i, name in enumerate(names):
        share = (lambda f, i=i: on_progress((i + f) / len(names))) if on_progress else None
        _run_demucs(work / f"{name}.wav", stem, work, model, BarReader(models, share))
        (work / f"{name}.wav").unlink()  # o disco também não dobra
    first = work / model / names[0]
    dest.mkdir(parents=True, exist_ok=True)
    overlap = int(OVERLAP_SECONDS * SR)
    for part in sorted(first.glob("*.wav")):
        pieces = [work / model / n / part.name for n in names]
        partial = dest / f"{part.stem}.part.wav"
        join_chunks(pieces, partial, overlap)
        partial.replace(dest / part.name)


def join_chunks(pieces: list[Path], dst: Path, overlap: int) -> None:
    """Emenda WAVs que se sobrepõem em `overlap` amostras, com crossfade linear na sobreposição.

    Lê um pedaço por vez: a memória não depende da duração da música.
    """
    tail = None  # fim do pedaço anterior, ainda não gravado
    with wave.open(str(dst), "wb") as out:
        for k, piece in enumerate(pieces):
            with wave.open(str(piece)) as w:
                if k == 0:
                    out.setparams(w.getparams())
                width, channels = w.getsampwidth(), w.getnchannels()
                data = np.frombuffer(w.readframes(w.getnframes()), dtype=f"<i{width}")
            data = data.reshape(-1, channels).astype(np.float32)
            if tail is not None:
                n = min(len(tail), len(data))
                fade = np.linspace(0.0, 1.0, n, dtype=np.float32)[:, None]
                data[:n] = tail[:n] * (1 - fade) + data[:n] * fade
            last = k == len(pieces) - 1
            keep = len(data) if last else max(len(data) - overlap, 0)
            limit = float(2 ** (8 * width - 1))
            out.writeframes(
                np.clip(np.round(data[:keep]), -limit, limit - 1).astype(f"<i{width}").tobytes()
            )
            tail = None if last else data[keep:]


class BarReader:
    """Lê as barras do tqdm que o Demucs escreve no stderr ("  45%|███ | 52.6/117.0 [...]").

    O htdemucs_ft roda 4 modelos em sequência, cada um com a própria barra: a fração total
    soma as barras já completas. Guarda o fim do texto para a mensagem de erro.
    """

    def __init__(self, models: int = 1, on_progress: OnProgress | None = None) -> None:
        self.models = max(models, 1)
        self.on_progress = on_progress
        self.finished = 0  # barras que chegaram ao fim
        self.last = 0.0
        self._pending = ""
        self._tail = ""

    def feed(self, chunk: str) -> None:
        self._tail = (self._tail + chunk)[-4000:]
        pieces = re.split(r"[\r\n]", self._pending + chunk)
        self._pending = pieces.pop()
        for piece in pieces:
            self._line(piece)

    def _line(self, line: str) -> None:
        m = BAR.search(line)
        if not m:
            return
        done, total = float(m.group(1)), float(m.group(2))
        if total <= 0:
            return
        frac = min(done / total, 1.0)
        if frac < self.last and (self.last >= 0.99 or frac < self.last - 0.3):
            # a barra recomeçou: outro modelo da sacola
            self.finished += 1
        self.last = frac
        if self.on_progress is not None:
            self.on_progress(min((self.finished + frac) / self.models, 1.0))

    def text(self) -> str:
        return self._tail


def _roformer(src: Path, target: Path) -> Path:
    """Voz com o Mel-Band RoFormer, num processo à parte (modelo grande, memória devolvida ao fim)."""
    if importlib.util.find_spec("audio_separator") is None:
        raise RuntimeError(
            "RoFormer não instalado: pip install 'audio-separator[cpu]' "
            "(no Docker: rebuild com WITH_SEPARATE=1)"
        )
    work = target.parent / "_roformer"
    work.mkdir(parents=True, exist_ok=True)
    code = (
        "import sys\n"
        "from audio_separator.separator import Separator\n"
        "s = Separator(output_dir=sys.argv[2], model_file_dir=sys.argv[3], output_single_stem='Vocals')\n"
        "s.load_model(model_filename=sys.argv[4])\n"
        "print('\\n'.join(s.separate(sys.argv[1])))\n"
    )
    models_dir = (
        Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "audio-separator"
    )
    for name, size in ROFORMER_FILES.items():
        fetch(ROFORMER_URL + name, models_dir / name, size)
    cmd = [sys.executable, "-c", code, str(src), str(work), str(models_dir), ROFORMER_MODEL]
    result = subprocess.run(cmd, check=False, capture_output=True, text=True)
    made = [work / Path(p.strip()).name for p in result.stdout.splitlines() if p.strip()]
    made = [p for p in made if p.is_file()]
    if result.returncode != 0 or not made:
        tail = (result.stderr or "").strip().splitlines()[-5:]
        raise RuntimeError(f"RoFormer falhou ao separar {src}:\n" + "\n".join(tail))
    shutil.move(str(made[0]), target)
    shutil.rmtree(work, ignore_errors=True)
    return target
