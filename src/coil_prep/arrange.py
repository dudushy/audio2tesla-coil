"""Arranjo "melodia + baixo" em uma voz, e limpeza da melodia transcrita.

É a ideia das versões "1 bit" de músicas conhecidas: um som só, que alterna a melodia com toques
curtos do baixo. A melodia manda; o baixo entra nas pausas dela e, nas notas longas, como um toque
rápido no tempo em que o baixo ataca. Tudo continua em 1 voz por vez.

A limpeza só liga as notas de uma mesma frase (ver `clean_melody`): as alturas ficam como medidas.
"""

import math
from pathlib import Path
from statistics import median

from .midi import MidiPart, Note, chordiness, midi_to_hz, notes_from, skyline
from .voice import ARTICULATION

PHRASE_GAP = 0.15  # s; falha menor que isso entre duas notas é a mesma frase

# baixo
BASS_GAP = 0.15  # s; pausa mínima da melodia em que cabe um toque do baixo
BASS_LEN = 0.35  # s; toque mais longo do baixo numa pausa
BASS_LATE = 0.06  # s; o baixo atacou logo antes da pausa: ainda vale
BASS_SUSTAIN = 0.4  # s; pausa a partir da qual entra também o baixo que já vinha soando
HOLD = 0.5  # s; nota da melodia a partir da qual cabe um toque do baixo no meio
HOLD_HIT = 0.1  # s; duração desse toque
HOLD_EDGE = 0.2  # s de melodia preservados no começo e no fim da nota longa
HOLD_EVERY = 0.4  # s entre dois toques na mesma nota
MIN_HIT = 0.08  # s; mais curto que isso o arco não forma
BASS_TOP = 55  # altura mediana (MIDI) máxima de uma trilha de baixo sem "bass" no nome


def clean_melody(segments: list[tuple]) -> list[tuple]:
    """Liga as notas da mesma frase: a falha curta entre duas notas vira só a articulação.

    Medido no Vocadito (40 trechos, voz separada pelo Demucs): o tempo com a nota certa sobe de
    80% para 82% (SwiftF0) e de 68% para 69% (Basic Pitch), sem mudar nenhuma nota. As outras
    correções testadas pioraram o acerto e ficaram de fora: oitava "isolada" (5 de 6 eram saltos
    reais do cantor), deslize virando começo da nota seguinte e nota curta levada para o tom.
    """
    out = []
    for i, (a, b, p) in enumerate(segments):
        if i + 1 < len(segments) and 0 < segments[i + 1][0] - b < PHRASE_GAP:
            b = max(b, segments[i + 1][0] - ARTICULATION)
        out.append((a, b, p))
    return out


def bass_notes(path: Path) -> list[tuple]:
    """Notas do baixo isolado: a mais grave transcrita pelo Basic Pitch em cada instante.

    Medido em 20 trechos com baixo conhecido: nota certa em 71% das batidas e errada em 6%. A mais
    "melódica" (`lead_line`) erra 14%; o SwiftF0, treinado em voz, achou só 53% (e não desce de 47 Hz).
    """
    return lowest_line(notes_from(path))


def bass_part(parts: list[MidiPart], lead: int | None = None) -> MidiPart | None:
    """Trilha do baixo de um .mid/.nbs (a mais grave que não é só acordes), ou None."""

    def middle(p: MidiPart) -> float:
        return median(n.pitch for n in p.notes)

    def named(p: MidiPart) -> bool:
        return "bass" in p.name.lower() or "baix" in p.name.lower()

    found = [p for p in parts if p.notes and p.id != lead and chordiness(p.notes) < 0.5]
    found = [p for p in found if named(p) or middle(p) <= BASS_TOP]
    return min(found, key=lambda p: (not named(p), middle(p), p.id), default=None)


def lowest_line(notes: list[Note]) -> list[tuple]:
    """Em cada instante, a nota mais grave (1 voz)."""
    flipped = [Note(n.start, n.end, -n.pitch, n.amp, n.part) for n in notes]
    return [(a, b, (-p,)) for a, b, (p,) in skyline(flipped, 1, 0.06, 0.02)]


def fold_bass(
    bass: list[tuple], min_hz: float, max_hz: float, allowed: tuple[int, ...] = ()
) -> list[tuple]:
    """Cada nota do baixo na oitava mais grave que a bobina toca (de preferência, já ouvida nela)."""
    out = []
    for a, b, (p,) in bass:
        p = round(p)
        fits = [q for q in range(p % 12, 128, 12) if min_hz <= midi_to_hz(q) <= max_hz]
        fits = [q for q in fits if q in allowed] or fits
        if fits:
            out.append((a, b, (fits[0],)))
    return out


def _swap_repeats(lead: list[tuple], bass: list[tuple]) -> list[tuple]:
    """Tira da melodia as repetições em que o baixo ataca (nunca duas seguidas): fica a pausa."""
    starts, out, swapped = [s for s, _, _ in bass], [], False
    for i, (a, b, p) in enumerate(lead):
        again = i and lead[i - 1][2] == p and a - lead[i - 1][1] < PHRASE_GAP
        swapped = bool(again and not swapped and any(abs(s - a) < BASS_LATE for s in starts))
        if not swapped:
            out.append((a, b, p))
    return out


def weave_bass(lead: list[tuple], bass: list[tuple], on_grid: bool = False) -> list[tuple]:
    """Melodia com toques do baixo nas pausas e no meio das notas longas, sempre em 1 voz.

    `on_grid`: a melodia passou por `to_grid`, que parte a nota longa em repetições iguais; o toque
    do baixo entra então no lugar de uma repetição.
    """
    if not lead or not bass:
        return list(lead)
    if on_grid:
        lead = _swap_repeats(lead, bass)
    out, g = [], ARTICULATION
    end = max(lead[-1][1], bass[-1][1])
    cursor = 0.0
    for a, b, p in [*lead, (end, end, None)]:
        out += _hits_in_gap(bass, cursor, a) if a - cursor >= BASS_GAP else []
        cursor = max(cursor, b)
        if p is None:
            break
        start = a
        if b - a >= HOLD:
            last = -math.inf
            for s, _, q in bass:
                if not a + HOLD_EDGE <= s <= b - HOLD_EDGE - HOLD_HIT or s - last < HOLD_EVERY:
                    continue
                out += [(start, s - g, p), (s, s + HOLD_HIT, q)]
                start, last = s + HOLD_HIT + g, s
        out.append((start, b, p))
    return sorted(out, key=lambda s: s[0])


def _hits_in_gap(bass: list[tuple], lo: float, hi: float) -> list[tuple]:
    out = []
    first = lo + ARTICULATION if lo else 0.0
    for s, e, q in bass:
        if s >= hi or e <= first or (s < lo - BASS_LATE and hi - lo < BASS_SUSTAIN):
            continue
        start = max(s, first)
        stop = min(e, start + BASS_LEN, hi - ARTICULATION)
        if out:  # notas do baixo coladas: a anterior cede a pausa
            pa, pb, pq = out[-1]
            out[-1] = (pa, min(pb, start - ARTICULATION), pq)
        if stop - start >= MIN_HIT:
            out.append((start, stop, q))
    return [h for h in out if h[1] - h[0] >= MIN_HIT]
