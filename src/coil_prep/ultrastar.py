"""UltraStar (karaokê): o .txt de uma música traz a melodia cantada com altura, sílaba a sílaba.

Cada linha de nota é `<tipo> <início> <duração> <altura> <sílaba>`, com início e duração em
batidas do arquivo e altura em semitons a partir do dó central (0 = C4 = MIDI 60). Os tipos `:`
(normal) e `*` (dourada) têm altura; `F`, `R` e `G` (livre e falada) não, e ficam de fora. A
batida dura 60 / (BPM x 4) s (o #BPM do arquivo é um quarto do real) e #GAP (ms) é o atraso da 1ª
batida. `- <início>` quebra a frase; no modo antigo #RELATIVE:yes, `- <a> <b>` também soma `b` ao
início das próximas notas. Em dueto, `P1`/`P2` separam as vozes (cada uma vira uma trilha).

O maior acervo (USDB, usdb.animux.de) exige conta até para buscar: o app só aponta a pesquisa e
aceita o .txt baixado em Enviar.
"""

import io
import re

EXT = ".txt"
MAX_TEXT = 2 * 1024 * 1024
PITCHED = (":", "*")
_HEADER = re.compile(r"#([A-Za-z0-9]+):(.*)")


def decode(data: bytes) -> str:
    if len(data) > MAX_TEXT:
        raise ValueError("arquivo do UltraStar grande demais")
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def _number(text: str) -> float:
    return float(text.strip().replace(",", "."))


def parse(text: str) -> dict:
    """{title, artist, voices: {nome: [(início s, fim s, altura MIDI)]}}."""
    headers: dict[str, str] = {}
    voices: dict[str, list[tuple[float, float, int]]] = {}
    voice = "P1"
    offset = 0.0  # modo #RELATIVE: início da frase atual, em batidas
    beat = gap = None
    relative = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        m = _HEADER.fullmatch(line)
        if m:
            headers[m[1].upper()] = m[2].strip()
            continue
        if beat is None:  # fim do cabeçalho
            try:
                bpm = _number(headers.get("BPM", ""))
            except ValueError:
                raise ValueError("arquivo do UltraStar sem #BPM válido") from None
            if bpm <= 0:
                raise ValueError("arquivo do UltraStar sem #BPM válido")
            beat = 60.0 / (bpm * 4)
            try:
                gap = _number(headers.get("GAP", "0") or "0") / 1000
            except ValueError:
                gap = 0.0
            relative = headers.get("RELATIVE", "").lower() == "yes"
        kind = line[0]
        if kind == "E":
            break
        if kind == "P":
            voice = "P" + (line[1:].strip() or "1")
            offset = 0.0
            continue
        parts = line[1:].split(maxsplit=3)
        if kind == "-":
            if relative and len(parts) >= 2:
                offset += _number(parts[1])
            elif relative and parts:
                offset += _number(parts[0])
            continue
        if kind not in PITCHED or len(parts) < 3:
            continue
        try:
            start, length, pitch = int(parts[0]), int(parts[1]), int(parts[2])
        except ValueError:
            continue
        if length <= 0:
            continue
        a = gap + (offset + start) * beat
        voices.setdefault(voice, []).append((a, a + length * beat, 60 + pitch))
    if not any(voices.values()):
        raise ValueError("o arquivo não tem notas do UltraStar")
    return {
        "title": headers.get("TITLE", ""),
        "artist": headers.get("ARTIST", ""),
        "voices": voices,
    }


def looks_like(data: bytes) -> bool:
    head = data[:4096].decode("latin-1").upper()
    return "#BPM:" in head and ("#TITLE:" in head or "#ARTIST:" in head)


def to_midi(text: str) -> bytes:
    """.mid com uma trilha por voz (tempo em segundos preservado a 120 bpm)."""
    import mido

    song = parse(text)
    tpb = 480
    sec = 2 * tpb  # 120 bpm: 1 s = 2 batidas
    mid = mido.MidiFile(type=1, ticks_per_beat=tpb)
    names = {"P1": "Voz 1", "P2": "Voz 2", "P3": "Voz 3"}
    for voice, notes in song["voices"].items():
        track = mido.MidiTrack([mido.MetaMessage("track_name", name=names.get(voice, voice))])
        events = []
        for a, b, p in notes:
            if 0 <= p <= 127:
                events.append((round(a * sec), 1, p))
                events.append((round(b * sec), 0, p))
        last = 0
        for tick, on, p in sorted(events):  # note_off antes do note_on no mesmo tique
            msg = "note_on" if on else "note_off"
            track.append(mido.Message(msg, note=p, velocity=100 if on else 0, time=tick - last))
            last = tick
        mid.tracks.append(track)
    buf = io.BytesIO()
    mid.save(file=buf)
    return buf.getvalue()
