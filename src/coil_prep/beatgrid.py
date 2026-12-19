"""Grade de ritmo marcada à mão (mapa do Beat Saber): onde cortar o áudio e criar as notas.

A transcrição de áudio acerta a altura, mas erra o início das notas em dezenas de ms e quebra ou
junta notas ao acaso. Um mapa do BeatSaver tem o contrário: nenhuma altura, mas cada bloco é um
ataque que uma pessoa marcou ouvindo a música, sincronizado com o mesmo áudio. Aqui cada intervalo
entre dois ataques vira (no máximo) uma nota, com a altura que mais soa nele na transcrição.

Os instantes ficam num arquivo ao lado do áudio baixado (`<áudio>.beats.json`), para que gerar de
novo pelo histórico ou cortar um trecho continuem usando a mesma grade.
"""

import json
import math
from bisect import bisect_right
from itertools import pairwise
from pathlib import Path
from statistics import median

from .midi import GRID_FILL, GRID_GATE

SUFFIX = ".beats.json"
# os mesmos da grade de pulso (`midi.to_grid`). Medido em 3 mapas (Megalovania, Enemy, Rasputin)
# com a nota comum: em "other" a grade do mapa ganhou da grade de pulso nos três (0,34 -> 0,40;
# 0,11 -> 0,13; 0,25 -> 0,33) e na mixagem em dois (perdeu no Enemy); na voz de música cantada
# perdeu da transcrição pura (o mapa marca bateria e instrumentos, não as sílabas), por isso o
# modo inteligente só a usa em "other" e na mixagem.
FILL = GRID_FILL  # fração do intervalo em que a melodia precisa soar para virar nota
GATE = GRID_GATE  # fração do intervalo que a nota dura; o resto rearticula a seguinte
MAX_CELL_BEATS = 4.0  # intervalo maior que 4x a mediana: o mapa parou (intro, ponte...)
MIN_CELL = 0.5  # s; teto mínimo do intervalo, para mapas muito densos
MIN_NOTE = 0.06  # s


def sidecar(audio: Path) -> Path:
    return audio.with_name(audio.name + SUFFIX)


def save(audio: Path, onsets: list[float], bpm: float, origin: str = "") -> Path:
    path = sidecar(audio)
    data = {"onsets": [round(t, 4) for t in onsets], "bpm": bpm, "origin": origin}
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def load(audio: Path) -> dict | None:
    """{onsets, bpm} da grade salva ao lado do áudio, ou None se o áudio não veio com mapa."""
    path = sidecar(audio)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        onsets = sorted(float(t) for t in data["onsets"])
        bpm = float(data.get("bpm") or 0) or None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return {"onsets": onsets, "bpm": bpm} if len(onsets) >= 2 else None


def has_grid(source: str) -> bool:
    return load(Path(source)) is not None


def to_beats(segments: list[tuple], onsets: list[float]) -> list[tuple]:
    """Melodia de 1 voz (segmentos (início, fim, (altura,))) recortada nos ataques do mapa.

    Cada intervalo [ataque, próximo ataque) com melodia em pelo menos `FILL` dele vira uma nota
    que começa no ataque, com a altura que mais soa no intervalo, e dura `GATE` dele (ou até a
    melodia calar, se cala antes). Nota longa atravessando vários ataques vira notas repetidas,
    como o jogo pede um corte em cada bloco. Onde o mapa para por muito tempo (intro sem blocos,
    final), a melodia transcrita fica como está.
    """
    if not segments:
        return []
    onsets = sorted(t for t in onsets if t >= 0)
    if len(onsets) < 2:
        return list(segments)
    step = median(b - a for a, b in pairwise(onsets))
    cap = max(MAX_CELL_BEATS * step, MIN_CELL)
    margin = step / 2  # o som logo antes de um ataque é a mesma nota, adiantada na transcrição
    out: list[tuple] = []
    # antes do 1º ataque (introdução sem blocos): a melodia transcrita, como está
    out += [_clip(s, -1.0, onsets[0] - margin) for s in segments if s[0] < onsets[0]]
    ends = [s[1] for s in segments]  # 1 voz: os fins também vêm em ordem
    for i, a in enumerate(onsets):
        last = i + 1 == len(onsets)
        nxt = math.inf if last else onsets[i + 1]
        b = a + step if last else min(nxt, a + cap)
        lo = bisect_right(ends, a)
        sounding: dict[int, float] = {}
        last_end: dict[int, float] = {}
        for s, e, p in segments[lo:]:
            if s >= b:
                break
            overlap = min(e, b) - max(s, a)
            if overlap <= 0:
                continue
            pitch = round(p[0])
            sounding[pitch] = sounding.get(pitch, 0.0) + overlap
            last_end[pitch] = max(last_end.get(pitch, a), min(e, b))
        if sounding and sum(sounding.values()) >= FILL * (b - a):
            pitch = max(sounding, key=lambda q: (sounding[q], q))
            end = min(a + GATE * (b - a), max(last_end[pitch], a + MIN_NOTE))
            out.append((a, end, (pitch,)))
        if nxt > b:  # o mapa parou (ponte, final): o que a transcrição achou nesse trecho fica
            out += [_clip(s, b, nxt - margin) for s in segments if s[1] > b and s[0] < nxt]
    out = [s for s in out if s and s[1] - s[0] >= MIN_NOTE]
    out.sort(key=lambda s: s[0])
    clean: list[tuple] = []
    for s in out:  # 1 voz: um segmento nunca invade o seguinte
        if clean and s[0] < clean[-1][1]:
            clean[-1] = (clean[-1][0], s[0], clean[-1][2])
        clean.append(s)
    return [s for s in clean if s[1] - s[0] >= MIN_NOTE]


def _clip(seg: tuple, lo: float, hi: float) -> tuple | None:
    a, b = max(seg[0], lo), min(seg[1], hi)
    return (a, b, (round(seg[2][0]),)) if b - a >= MIN_NOTE else None
