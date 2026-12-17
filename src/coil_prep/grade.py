"""Nota comum entre as formas de conversão: quão perto a bobina fica da melodia da música.

A `fidelity` compara cada resultado com a própria referência (o stem que ele usou), então um
número dela não se compara com o de outra forma. Aqui todas as variações de uma música são medidas
contra a MESMA referência:
  - áudio: a voz separada pelo Demucs se a música é cantada; senão (ou sem o Demucs), a mixagem;
  - .mid/.nbs: a melodia automática do arquivo (a voz mais aguda das trilhas que parecem melodia).

Em cada quadro (23 ms) a referência dá a nota mais saliente (soma de harmônicos, qualquer oitava,
porque a bobina dobra oitavas). A nota é a fração do tempo em que a bobina acerta: toca essa nota
quando a melodia soa, ou fica em silêncio quando ela some.

Medido em 28 clipes com gabarito (Vocadito cantado e o mesmo canto tocado por um instrumento
sintético, com acompanhamento): escolher a forma com a maior nota deu mais tempo na nota certa que
usar sempre o automático. A nota da `fidelity` não serviu para isso (correlação ~0 com o acerto).
"""

from pathlib import Path

import numpy as np

from .ffmpeg import decode_mono
from .fidelity import FRAME, HOP, MAX_SECONDS, _env_db, _frames
from .midi import RATE

LOW, HIGH = 45, 91  # notas MIDI candidatas a melodia (A2..F#6)
HARMONICS = 8
DECAY = 0.8  # peso de cada harmônico em relação ao anterior
TOP_HZ = 5000.0
ACTIVE_DB = 25.0  # abaixo disso (em relação ao pico) a melodia está em silêncio
FRAME_S = HOP / RATE


def salience(samples: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(classe da nota mais saliente por quadro, quadros em que a melodia soa)."""
    x = np.asarray(samples, dtype=np.float64)[: int(MAX_SECONDS * RATE)]
    power = _frames(x)
    mag = np.sqrt(power)
    pitches = np.arange(LOW, HIGH)
    sal = np.zeros((len(mag), len(pitches)))
    for i, p in enumerate(pitches):
        f0 = 440.0 * 2 ** ((p - 69) / 12)
        for h in range(1, HARMONICS + 1):
            if f0 * h > TOP_HZ:
                break
            sal[:, i] += DECAY ** (h - 1) * mag[:, round(f0 * h * FRAME / RATE)]
    env = _env_db(power, RATE, 100.0, 800.0)
    return pitches[sal.argmax(axis=1)] % 12, env > env.max() - ACTIVE_DB


def reference_audio(
    path: Path, offset: float = 0.0, length: float | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """Referência de áudio. `offset`/`length` (s): só o trecho pedido, sem a margem do pipeline."""
    x = decode_mono(path, RATE)[int(offset * RATE) :]
    return salience(x if length is None else x[: int(length * RATE)])


def reference_notes(segments: list[tuple]) -> tuple[np.ndarray, np.ndarray]:
    """Referência de um arquivo de notas: (início, fim, (altura,)) da melodia automática."""
    n = int(min(max((b for _, b, _ in segments), default=0.0), MAX_SECONDS) / FRAME_S) + 1
    pcs, active = np.zeros(n, dtype=int), np.zeros(n, dtype=bool)
    for a, b, p in segments:
        i, j = int(a / FRAME_S), min(int(b / FRAME_S) + 1, n)
        pcs[i:j], active[i:j] = round(p[0]) % 12, True
    return pcs, active


def score(reference: tuple[np.ndarray, np.ndarray], segments: list[tuple]) -> float:
    """Fração dos quadros em que a bobina acerta a melodia (0..1)."""
    pcs, active = reference
    n = len(pcs)
    if not n:
        return 0.0
    played = np.full(n, -1)
    for a, b, p in segments:
        i, j = int(a / FRAME_S), min(int(b / FRAME_S) + 1, n)
        if i < j:
            played[i:j] = round(p[0]) % 12
    right = np.where(active, played == pcs, played < 0)
    return float(right.mean())
