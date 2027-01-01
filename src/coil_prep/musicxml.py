"""MusicXML (.musicxml, .xml e o compactado .mxl): o formato de troca dos editores de partitura.

MuseScore, Sibelius, Finale, Dorico e os programas que leem partitura em PDF ou foto (Audiveris,
homr, PlayScore) exportam MusicXML, e acervos como o OpenScore publicam nele. Aqui cada parte
(e cada pauta de uma parte, como as duas mãos do piano) vira uma trilha de um .mid.

Lido: alturas com acidentes, ligaduras de prolongamento, acordes, vozes (`backup`/`forward`),
instrumentos transpositores, mudanças de andamento, ritornelos e casas de 1ª/2ª vez. Ficam de
fora: apojaturas, notas de guia, percussão sem altura e os saltos D.C., D.S. e coda.
"""

import io
import math
import statistics
import xml.etree.ElementTree as ET
import zipfile
import zlib
from dataclasses import dataclass, field

from .notation import MAX_NOTES, Bar, Song, clock, play_order, to_midi

EXTS = {".musicxml", ".xml", ".mxl"}
MAX_XML = 20 * 1024 * 1024  # teto do XML já descompactado (a árvore ocupa várias vezes isso)
STEP = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
BEAT_UNIT = {"whole": 4.0, "half": 2.0, "quarter": 1.0, "eighth": 0.5, "16th": 0.25}
MAX_MEASURES = 20_000  # por parte
MAX_PARTS = 128
MAX_NUMBER = 1e6  # número maior que isso num campo da partitura é lixo


@dataclass
class _Measure:
    bar: Bar = field(default_factory=Bar)
    length: float = 0.0  # semínimas
    # (início, duração, altura MIDI, pauta, começa ligadura, termina ligadura)
    notes: list[tuple[float, float, int, int, bool, bool]] = field(default_factory=list)
    tempos: list[tuple[float, float]] = field(default_factory=list)  # (início, bpm)


def unpack(data: bytes) -> bytes:
    """XML de dentro de um .mxl (zip); outros arquivos voltam como vieram."""
    if not data.startswith(b"PK"):
        return data
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = {n: None for n in z.namelist() if not n.endswith("/")}  # ordem do arquivo
            root = None
            if "META-INF/container.xml" in names:
                box = _parse(_member(z, "META-INF/container.xml"))
                for el in box.iter():
                    if _tag(el) == "rootfile" and el.get("full-path") in names:
                        root = el.get("full-path")
                        break
            if root is None:
                scores = [
                    n
                    for n in names
                    if not n.startswith("META-INF/") and n.lower().endswith((".xml", ".musicxml"))
                ]
                if not scores:
                    raise ValueError("o .mxl não traz uma partitura MusicXML")
                root = scores[0]
            return _member(z, root)
    except (
        zipfile.BadZipFile,
        zlib.error,
        EOFError,
        KeyError,
        OSError,
        RuntimeError,
        NotImplementedError,
    ):
        raise ValueError("o .mxl está corrompido ou protegido por senha") from None


def _member(z: zipfile.ZipFile, name: str) -> bytes:
    if z.getinfo(name).file_size > MAX_XML:
        raise ValueError("partitura grande demais")
    with z.open(name) as f:
        data = f.read(MAX_XML + 1)
    if len(data) > MAX_XML:
        raise ValueError("partitura grande demais")
    return data


def _parse(data: bytes) -> ET.Element:
    if len(data) > MAX_XML:
        raise ValueError("partitura grande demais")
    # entidades declaradas no arquivo servem para estourar a memória ("billion laughs"); o
    # MusicXML não usa nenhuma, então um arquivo que declara é recusado antes de abrir
    for enc in ("utf-8", "utf-16-le", "utf-16-be"):
        if "<!ENTITY".encode(enc) in data:
            raise ValueError("XML com entidades declaradas não é aceito")
    try:
        return ET.fromstring(data)
    except (ET.ParseError, ValueError, LookupError):
        raise ValueError("o arquivo não é um XML válido") from None


def _tag(el: ET.Element) -> str:
    return el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""


def _child(el: ET.Element, name: str) -> ET.Element | None:
    return next((c for c in el if _tag(c) == name), None)


def _text(el: ET.Element | None, name: str, default: str = "") -> str:
    child = _child(el, name) if el is not None else None
    return (child.text or "").strip() if child is not None else default


def _float(text: str, default: float = 0.0) -> float:
    try:
        value = float(text)
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) and abs(value) <= MAX_NUMBER else default


def _endings(text: str) -> frozenset[int]:
    numbers = (n for n in text.replace(",", " ").split()[:20] if n.isdigit() and len(n) <= 2)
    return frozenset(int(n) for n in numbers if int(n) > 0)


def _read_part(part: ET.Element) -> list[_Measure]:
    measures: list[_Measure] = []
    divisions = 1.0
    shift = 0  # instrumento transpositor: semitons a somar à nota escrita
    open_endings: frozenset[int] = frozenset()
    for node in part:
        if _tag(node) != "measure":
            continue
        if len(measures) >= MAX_MEASURES:
            raise ValueError("partitura com compassos demais")
        m = _Measure()
        m.bar.endings = open_endings
        cursor = last = 0.0
        for el in node:
            tag = _tag(el)
            if tag == "attributes":
                div = _float(_text(el, "divisions"))
                if div >= 1e-3:
                    divisions = div
                tr = _child(el, "transpose")
                if tr is not None:
                    shift = round(
                        _float(_text(tr, "chromatic")) + 12 * _float(_text(tr, "octave-change"))
                    )
                    shift = max(-127, min(127, shift))
            elif tag in ("backup", "forward"):
                step = max(_float(_text(el, "duration")), 0.0) / divisions
                cursor = max(cursor - step, 0.0) if tag == "backup" else cursor + step
            elif tag == "note":
                if _child(el, "grace") is not None:  # apojatura: não ocupa tempo
                    continue
                dur = max(_float(_text(el, "duration")), 0.0) / divisions
                start = last if _child(el, "chord") is not None else cursor
                # nota de guia ocupa o tempo dela, mas não soa
                pitch = _child(el, "pitch") if _child(el, "cue") is None else None
                if pitch is not None and dur > 0:
                    step = STEP.get(_text(pitch, "step").upper())
                    octave = _float(_text(pitch, "octave"), -99)
                    if step is not None and -2 <= octave <= 12:
                        midi = round(
                            12 * (octave + 1) + step + _float(_text(pitch, "alter")) + shift
                        )
                        ties = {t.get("type") for t in el if _tag(t) == "tie"}
                        staff = int(_float(_text(el, "staff"), 1)) or 1
                        m.notes.append((start, dur, midi, staff, "start" in ties, "stop" in ties))
                if _child(el, "chord") is None:
                    last, cursor = cursor, cursor + dur
            elif tag == "barline":
                for sub in el:
                    if _tag(sub) == "repeat":
                        if sub.get("direction") == "forward":
                            m.bar.forward = True
                        elif sub.get("direction") == "backward":
                            m.bar.backward = True
                            m.bar.times = min(int(_float(sub.get("times", ""), 2)) or 2, 16)
                    elif _tag(sub) == "ending":
                        if sub.get("type") == "start":
                            open_endings = _endings(sub.get("number", ""))
                            m.bar.endings = open_endings
                        else:  # stop ou discontinue
                            m.bar.ending_stop = True
                            open_endings = frozenset()
            if tag in ("direction", "sound"):
                for sound in el.iter() if tag == "direction" else [el]:
                    bpm = _float(sound.get("tempo", "")) if _tag(sound) == "sound" else 0.0
                    if bpm > 0:
                        m.tempos.append((cursor, bpm))
                if tag == "direction" and not m.tempos:
                    for metro in el.iter():
                        if _tag(metro) != "metronome":
                            continue
                        unit = BEAT_UNIT.get(_text(metro, "beat-unit"))
                        per = _float(_text(metro, "per-minute"))
                        if unit and per > 0:
                            dotted = 1.5 if _child(metro, "beat-unit-dot") is not None else 1.0
                            m.tempos.append((cursor, per * unit * dotted))
            m.length = max(m.length, cursor)
        measures.append(m)
    return measures


def parse(data: bytes) -> Song:
    """Partitura MusicXML -> vozes em segundos (uma por parte e pauta)."""
    root = _parse(unpack(data))
    kind = _tag(root)
    if kind == "score-timewise":
        raise ValueError(
            "MusicXML no formato timewise não é aceito: exporte de novo como partwise (o padrão)"
        )
    if kind != "score-partwise":
        raise ValueError("o arquivo não é uma partitura MusicXML")
    names = {}
    for el in root.iter():
        if _tag(el) == "score-part":
            names[el.get("id")] = " ".join(_text(el, "part-name").split())
    nodes = [p for p in root if _tag(p) == "part"]
    if len(nodes) > MAX_PARTS:
        raise ValueError("partitura com partes demais")
    parts = [(p.get("id"), _read_part(p)) for p in nodes]
    parts = [(pid, measures) for pid, measures in parts if measures]
    if not parts:
        raise ValueError("a partitura não tem compassos")
    count = max(len(measures) for _, measures in parts)
    # a ordem de tocar vem da parte que marca ritornelos (os editores repetem em todas)
    bars = [Bar() for _ in range(count)]
    for _, measures in parts:
        if any(m.bar.forward or m.bar.backward or m.bar.endings for m in measures):
            bars = [m.bar for m in measures] + [Bar() for _ in range(count - len(measures))]
            break
    order = play_order(bars)
    # o compasso dura o que a maioria das partes diz: uma parte com erro de edição (compasso
    # curto ou com notas a mais) não atrasa nem adianta as outras
    lengths = [
        max(statistics.multimode(round(ms[i].length, 6) for _, ms in parts if i < len(ms)))
        for i in range(count)
    ]
    starts, now = [], 0.0
    for i in order:
        starts.append(now)
        now += lengths[i]
    marks = [
        (starts[k] + at, bpm)
        for _, measures in parts
        for k, i in enumerate(order)
        if i < len(measures)
        for at, bpm in measures[i].tempos
    ]
    to_sec = clock(marks)
    song = Song(bpm=to_sec.bpm)
    total = 0
    for pid, measures in parts:
        staves: dict[int, list[list[float]]] = {}
        tied: dict[tuple[int, int], list[float]] = {}  # (pauta, altura) -> nota aberta
        for k, i in enumerate(order):
            if i >= len(measures):
                continue
            for at, dur, midi, staff, tie_start, tie_stop in measures[i].notes:
                start = starts[k] + at
                held = tied.pop((staff, midi), None)
                if tie_stop and held is not None and abs(held[1] - start) < 1e-3:
                    held[1] = start + dur
                    note = held
                else:
                    note = [start, start + dur, midi]
                    staves.setdefault(staff, []).append(note)
                    total += 1
                    if total > MAX_NOTES:
                        raise ValueError("partitura com notas demais")
                if tie_start:
                    tied[(staff, midi)] = note
        name = names.get(pid) or "Parte"
        for staff in sorted(staves):
            label = f"{name} (pauta {staff})" if len(staves) > 1 else name
            notes = sorted((to_sec(a), to_sec(b), int(p)) for a, b, p in staves[staff])
            song.voices.append((label, notes))
    if not any(notes for _, notes in song.voices):
        raise ValueError("a partitura não tem notas com altura")
    return song


def convert(data: bytes) -> bytes:
    return to_midi(parse(data))
