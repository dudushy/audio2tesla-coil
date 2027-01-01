"""Base dos leitores de partitura em texto (MusicXML, ABC): repetições, andamento e o .mid final.

Os leitores trabalham em semínimas (a unidade de andamento do MIDI) e entregam as vozes já em
segundos; o .mid que sai daqui é lido como qualquer outro enviado ao app.
"""

import bisect
import io
import math
from dataclasses import dataclass, field

MAX_NOTES = 200_000  # por arquivo: uma sinfonia inteira tem umas 100 mil
MAX_PLAYED = 20_000  # compassos depois de abrir as repetições
MAX_VOICES = 64
MAX_SECONDS = 6 * 3600.0  # música mais longa que isso é número absurdo no arquivo
DEFAULT_BPM = 120.0
MIN_BPM, MAX_BPM = 10.0, 1000.0


@dataclass
class Bar:
    """O que um compasso diz sobre a ordem de tocar (ritornelos e casas de 1ª/2ª vez)."""

    forward: bool = False  # |: no começo
    backward: bool = False  # :| no fim
    times: int = 2  # quantas vezes o trecho toca ao todo
    endings: frozenset[int] = frozenset()  # casas a que o compasso pertence (vazio = sempre)
    ending_stop: bool = False  # a casa termina aqui


@dataclass
class Song:
    bpm: float = DEFAULT_BPM  # andamento inicial, só para a grade de quem abrir o .mid
    voices: list[tuple[str, list[tuple[float, float, int]]]] = field(default_factory=list)


def play_order(bars: list[Bar]) -> list[int]:
    """Índices dos compassos na ordem em que tocam, com ritornelos e casas abertos.

    Sem D.C., D.S. e coda: esses saltos são ignorados e a música segue em frente.
    """
    # última casa do grupo de casas que começa em cada compasso (|1,2 :|3 -> 3), calculada
    # de trás para a frente uma vez só
    last_turn = [0] * (len(bars) + 1)
    for j in range(len(bars) - 1, -1, -1):
        if bars[j].endings:
            after = bars[j + 1] if j + 1 < len(bars) else None
            joined = after is not None and after.endings and not after.forward
            last_turn[j] = max(*bars[j].endings, last_turn[j + 1] if joined else 0)
    order: list[int] = []
    i, start, turn = 0, 0, 1
    done: set[int] = set()
    while i < len(bars) and len(order) < MAX_PLAYED:
        bar = bars[i]
        if bar.forward and i != start:
            start, turn = i, 1
        if bar.endings and turn not in bar.endings:
            i += 1
            continue
        order.append(i)
        if bar.backward and i not in done:
            # com casas, volta até a última delas (|1,2 :|3 toca três vezes); um :| na última
            # casa não volta mais
            turns = last_turn[i] if bar.endings else bar.times
            if turn < max(turns, 2):
                turn += 1
                i = start
                continue
            done.add(i)
            start, turn = i + 1, 1
        elif bar.endings and bar.ending_stop:  # saiu pela última casa: o trecho acabou
            start, turn = i + 1, 1
        i += 1
    return order


def clock(marks: list[tuple[float, float]]):
    """Função posição (semínimas) -> segundos, para as marcas (posição, bpm) da música."""
    clean = sorted((max(q, 0.0), bpm) for q, bpm in marks if MIN_BPM <= bpm <= MAX_BPM)
    points, secs, bpms = [0.0], [0.0], [DEFAULT_BPM]
    for q, bpm in clean:
        if q <= points[-1]:
            bpms[-1] = bpm
            continue
        secs.append(secs[-1] + (q - points[-1]) * 60.0 / bpms[-1])
        points.append(q)
        bpms.append(bpm)

    def to_sec(q: float) -> float:
        i = max(bisect.bisect_right(points, q) - 1, 0)
        return secs[i] + (q - points[i]) * 60.0 / bpms[i]

    to_sec.bpm = bpms[0]
    return to_sec


def to_midi(song: Song) -> bytes:
    """.mid com uma trilha por voz. Os tempos em segundos são preservados no andamento inicial."""
    import mido

    voices = [(name, notes) for name, notes in song.voices if notes]
    if not voices:
        raise ValueError("o arquivo não tem notas com altura")
    if len(voices) > MAX_VOICES:
        raise ValueError("o arquivo tem vozes demais")
    for _, notes in voices:
        for a, b, _ in notes:
            if not (math.isfinite(a) and math.isfinite(b)) or b > MAX_SECONDS:
                raise ValueError("o arquivo tem durações absurdas (mais de 6 horas de música)")
    bpm = song.bpm if MIN_BPM <= song.bpm <= MAX_BPM else DEFAULT_BPM
    tpb = 480
    per_sec = tpb * bpm / 60.0
    mid = mido.MidiFile(type=1, ticks_per_beat=tpb)
    for index, (name, notes) in enumerate(voices):
        track = mido.MidiTrack([mido.MetaMessage("track_name", name=name[:60] or "Voz")])
        if index == 0:
            track.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(bpm), time=0))
        events = []
        for a, b, p in notes:
            if 0 <= p <= 127 and b > a >= 0:
                on = round(a * per_sec)
                events.append((on, 1, p))
                events.append((max(round(b * per_sec), on + 1), 0, p))
        last = 0
        for tick, on, p in sorted(events):  # note_off antes do note_on no mesmo tique
            kind = "note_on" if on else "note_off"
            track.append(mido.Message(kind, note=p, velocity=100 if on else 0, time=tick - last))
            last = tick
        mid.tracks.append(track)
    buf = io.BytesIO()
    mid.save(file=buf)
    return buf.getvalue()
