"""Aprende com as avaliações qual forma de conversão soa melhor na bobina.

Dados (feedback.jsonl, ver feedback.py):
- "rating": 👍/👎 de uma variação -> amostra (x, 1 ou 0);
- "compare": a variação marcada como a que soou melhor vence cada uma das outras do lote ->
  amostra (x_vencedora - x_outra, 1). É o modelo de Bradley-Terry: as duas viram a mesma conta.

x = [viés, uma coluna por forma de conversão ("braço"), medidas do resultado padronizadas].
O modelo é uma regressão logística com regularização (prior normal nos pesos), ajustada por
Newton em NumPy: com dezenas a centenas de avaliações leva milissegundos e ocupa poucos KB. Não
há arquivo de modelo: ele é refeito a partir do feedback.jsonl quando o arquivo muda.

Usos:
- `Model.prob`: chance de 👍 de uma variação pronta, para recomendar a melhor do lote;
- `choose`: no Automático, troca a forma padrão pela que mais agradou, quando já há avaliações
  suficientes dela e a vantagem é clara. As outras formas continuam sendo testadas no Inteligente.
"""

import math
import threading
import warnings
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import feedback

# medidas do resultado; as que faltam (ex.: nota só existe no Inteligente) entram como a média
NUMERIC = (
    "grade",
    "overlap",
    "median_note_ms",
    "out_of_range",
    "moved",
    "segments",
    "lead_voice",
    "has_bpm",
)
MIN_LABELS = 10  # avaliações (👍/👎 ou comparações) antes de o modelo recomendar
MIN_ARM = 5  # avaliações envolvendo uma forma antes de o Automático trocar por ela
MARGIN = 0.1  # vantagem mínima na chance de 👍 para o Automático trocar de forma
L2 = 1.0  # força da regularização: com poucos dados, os pesos ficam perto de zero
ITERATIONS = 30


def arm_of(
    kind: str, stem: str, method: str, separator: str = "demucs", part: int | None = None
) -> str:
    """Nome da forma de conversão: "audio:vocals/exact", "notes:mix/melody/all"..."""
    name = f"{kind}:{stem}/{method}"
    if part == -1:
        name += "/all"
    if separator != "demucs" and stem != "mix":
        name += f"/{separator}"
    return name


def split_arm(arm: str) -> tuple[str, str]:
    """(stem, forma de conversão) de um braço de áudio."""
    stem, method = arm.split(":", 1)[1].split("/")[:2]
    return stem, method


def metrics(result) -> dict:
    """Medidas de um `pipeline.Result` que entram no modelo (e ficam gravadas na avaliação)."""
    return {
        "grade": result.grade,
        "overlap": round(result.overlap, 4),
        "median_note_ms": round(result.median_note_ms, 1),
        "out_of_range": round(result.out_of_range, 4),
        "moved": round(result.moved, 4),
        "segments": result.segments,
        "lead_voice": result.lead == "voice",
        "has_bpm": bool(result.bpm),
    }


def _raw(m: dict) -> list[float]:
    """Medidas em escala boa para o modelo (log nas que crescem muito); NaN = não medida."""
    out = []
    for key in NUMERIC:
        v = m.get(key)
        if v is None:
            out.append(math.nan)
        elif key == "median_note_ms":
            out.append(math.log(max(float(v), 1.0)))
        elif key == "segments":
            out.append(math.log1p(max(float(v), 0.0)))
        else:
            out.append(float(v))
    return out


@dataclass(frozen=True)
class Model:
    arms: tuple[str, ...]
    mean: np.ndarray
    std: np.ndarray
    weights: np.ndarray
    labels: int  # amostras usadas (cada comparação conta uma por variação vencida)
    arm_counts: dict  # amostras que envolvem cada braço

    @property
    def ready(self) -> bool:
        return self.labels >= MIN_LABELS

    def _vector(self, arm: str, m: dict | None, bias: float = 1.0) -> np.ndarray:
        x = np.zeros(1 + len(self.arms) + len(NUMERIC))
        x[0] = bias
        if arm in self.arms:
            x[1 + self.arms.index(arm)] = 1.0
        if m is not None:
            z = (np.array(_raw(m)) - self.mean) / self.std
            x[1 + len(self.arms) :] = np.nan_to_num(z)  # não medida = média
        return x

    def prob(self, arm: str, m: dict | None = None) -> float:
        """Chance de 👍; sem medidas, a de um resultado médio desse braço."""
        return float(_sigmoid(self._vector(arm, m) @ self.weights))


def _sigmoid(z):
    return 1.0 / (1.0 + np.exp(-np.clip(z, -30, 30)))


def _samples(entries: list[dict]) -> list[tuple[str, dict, str | None, dict | None, float]]:
    """(braço, medidas, braço rival, medidas rivais, rótulo) do que dá para aprender."""
    out = []
    for e in entries:
        if e.get("kind") == "rating" and e.get("arm") and e.get("rating") in (1, -1):
            out.append((e["arm"], e.get("metrics") or {}, None, None, float(e["rating"] == 1)))
        elif e.get("kind") == "compare" and (e.get("winner") or {}).get("arm"):
            w = e["winner"]
            for other in e.get("others") or []:
                if other.get("arm"):
                    out.append(
                        (
                            w["arm"],
                            w.get("metrics") or {},
                            other["arm"],
                            other.get("metrics") or {},
                            1.0,
                        )
                    )
    return out


def fit(entries: list[dict]) -> Model | None:
    samples = _samples(entries)
    if not samples:
        return None
    arms = tuple(sorted({s[0] for s in samples} | {s[2] for s in samples if s[2]}))
    rows = [_raw(s[1]) for s in samples] + [_raw(s[3]) for s in samples if s[2]]
    raw = np.array(rows, dtype=float)
    with warnings.catch_warnings():  # coluna sem nenhuma medida: média 0 e desvio 1
        warnings.simplefilter("ignore", RuntimeWarning)
        mean = np.nan_to_num(np.nanmean(raw, axis=0)) if len(raw) else np.zeros(len(NUMERIC))
        std = np.nan_to_num(np.nanstd(raw, axis=0))
    std[std < 1e-6] = 1.0
    blank = Model(arms, mean, std, np.zeros(1 + len(arms) + len(NUMERIC)), 0, {})
    x, y = [], []
    counts: dict[str, int] = {}
    for arm, m, rival, rm, label in samples:
        if rival is None:
            x.append(blank._vector(arm, m))
        else:  # diferença: o viés some, sobra o quanto uma é melhor que a outra
            x.append(blank._vector(arm, m) - blank._vector(rival, rm))
            counts[rival] = counts.get(rival, 0) + 1
        counts[arm] = counts.get(arm, 0) + 1
        y.append(label)
    weights = _newton(np.array(x), np.array(y))
    return Model(arms, mean, std, weights, len(samples), counts)


def _newton(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Máximo a posteriori da regressão logística com prior N(0, 1/L2)."""
    w = np.zeros(x.shape[1])
    eye = L2 * np.eye(x.shape[1])
    for _ in range(ITERATIONS):
        p = _sigmoid(x @ w)
        grad = x.T @ (p - y) + L2 * w
        hess = (x.T * (p * (1 - p))) @ x + eye
        delta = np.linalg.solve(hess, grad)
        w -= delta
        if np.max(np.abs(delta)) < 1e-6:
            break
    return w


_cache: dict[Path, tuple[tuple, Model | None]] = {}
_lock = threading.Lock()


def model_for(data_dir: Path) -> Model | None:
    """Modelo das avaliações de `data_dir`, refeito só quando o feedback.jsonl muda."""
    path = data_dir / feedback.FILE
    try:
        st = path.stat()
        key = (st.st_mtime_ns, st.st_size)
    except OSError:
        return None
    with _lock:
        cached = _cache.get(path)
        if cached and cached[0] == key:
            return cached[1]
        model = fit(feedback.load(data_dir))
        _cache[path] = (key, model)
        return model


def choose(model: Model | None, candidates: list[str], default: str) -> str | None:
    """Braço para o Automático, ou None para manter o padrão.

    Só troca por um braço com pelo menos `MIN_ARM` avaliações e chance de 👍 pelo menos `MARGIN`
    maior que a do padrão (num resultado médio): com poucos dados, nada muda.
    """
    if model is None or not model.ready:
        return None
    base = model.prob(default)
    best, best_p = None, base + MARGIN
    for arm in candidates:
        if arm == default or model.arm_counts.get(arm, 0) < MIN_ARM:
            continue
        p = model.prob(arm)
        if p >= best_p:
            best, best_p = arm, p
    return best
