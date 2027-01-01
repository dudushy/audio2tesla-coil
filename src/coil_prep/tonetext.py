"""Melodias de uma voz escritas como código de "bipe": Arduino, `beep` do Linux e G-code M300.

São os formatos em que as pessoas publicam melodias para buzzer em fóruns e repositórios, o mais
perto que existe do que a bobina toca (uma frequência por vez, liga e desliga):

- **Arduino** (`tone()`): `int melody[] = { NOTE_E5, 8, NOTE_D5, 8, ... }` com `int tempo = 180;`
  (nota e figura; figura negativa é pontuada), ou dois vetores, `melody[]` e `durations[]`, como no
  exemplo toneMelody (figura 4 = 1/4 de segundo, mais 30% de pausa).
- **beep**: `beep -f 440 -l 200 -n -f 494 -l 200` (Hz e ms; `-D` e `-d` são pausas, `-r` repete).
- **M300**: `M300 S440 P200` (Hz e ms), com `G4 P200` de pausa, como nas impressoras 3D.

O texto vem de fora (colado, enviado ou baixado): toda expressão regular aqui é de tempo linear e
o trabalho total tem teto.
"""

import math
import re

from .notation import DEFAULT_BPM, MAX_NOTES, MAX_SECONDS, Song

EXTS = {".ino", ".gcode"}
MAX_TEXT = 2 * 1024 * 1024
MAX_REPEATS = 1000
SEMITONE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}

_ARRAY = re.compile(r"(\w{1,60})\s*\[\s*(?:\w{1,20}\s*)?\]\s*(?:PROGMEM\s*)?=\s*\{([^{}]*)\}")
_TEMPO = re.compile(r"\btempo\s*=\s*(\d{1,4})\b", re.IGNORECASE)
_NOTE = re.compile(r"NOTE_([A-G])([SB]?)(\d)")  # S = sustenido, B = bemol
_NUMBER = re.compile(r"-?\d{1,7}(?:\.\d{1,6})?")
_ARDUINO = re.compile(r"\bNOTE_[A-G][SB]?\d\b")
_BEEP = re.compile(r"(?:^|[ \t;&|])beep[ \t]+-", re.MULTILINE)
_BEEP_OPT = re.compile(r"(?:^|\s)-([fldDr])\s*(\d{1,7}(?:\.\d{1,6})?)")
_BEEP_NEW = re.compile(r"\s(?:-n|--new)(?=\s|$)")
_SEGMENT = re.compile(r"[;&|]+")
_SLEEP = re.compile(r"sleep\s+(\d{1,4}(?:\.\d{1,6})?)")
_M300 = re.compile(r"^[ \t]*M300\b", re.MULTILINE | re.IGNORECASE)
_GCODE = re.compile(r"[ \t]*(M300|G4)\b([^;\n]*)", re.IGNORECASE)
_PARAM = re.compile(r"([SP])\s*(\d{1,7}(?:\.\d{1,6})?)", re.IGNORECASE)


def looks_like_arduino(text: str) -> bool:
    return bool(_ARDUINO.search(text)) and "{" in text


def looks_like_beep(text: str) -> bool:
    return bool(_BEEP.search(text))


def looks_like_m300(text: str) -> bool:
    return bool(_M300.search(text))


def looks_like(text: str) -> bool:
    return looks_like_arduino(text) or looks_like_beep(text) or looks_like_m300(text)


def hz_to_midi(hz: float) -> int | None:
    """Nota MIDI mais próxima da frequência; None para pausa ou frequência fora do que se ouve."""
    if not 16.0 <= hz <= 20000.0:
        return None
    return round(69 + 12 * math.log2(hz / 440.0))


class _Line:
    """Melodia sendo montada: notas em sequência, com o relógio em segundos."""

    def __init__(self) -> None:
        self.notes: list[tuple[float, float, int]] = []
        self.now = 0.0
        self.steps = 0

    def add(self, pitch: int | None, sounding: float, step: float) -> None:
        """Toca `pitch` por `sounding` s e avança `step` s (None = pausa)."""
        self.steps += 1
        if self.steps > 2 * MAX_NOTES:  # pausas e repetições também contam
            raise ValueError("a melodia tem notas demais")
        if pitch is not None and sounding > 0 and 0 <= pitch <= 127:
            if len(self.notes) >= MAX_NOTES:
                raise ValueError("a melodia tem notas demais")
            self.notes.append((self.now, self.now + sounding, pitch))
        self.now += max(step, 0.0)
        if self.now > MAX_SECONDS:
            raise ValueError("a melodia tem durações absurdas (mais de 6 horas)")

    def song(self, bpm: float = DEFAULT_BPM) -> Song:
        if not self.notes:
            raise ValueError("a melodia não tem notas")
        return Song(bpm, [("Melodia", self.notes)])


def _strip_comments(code: str) -> str:
    """Tira `// ...` e `/* ... */` numa passada só (comentário sem fim vai até o fim do texto)."""
    out = []
    pos, size = 0, len(code)
    while pos < size:
        start = code.find("/", pos)
        if start < 0 or start + 1 >= size:
            break
        mark = code[start + 1]
        if mark == "/":
            end = code.find("\n", start)
        elif mark == "*":
            end = code.find("*/", start + 2)
            end = end + 2 if end >= 0 else -1
        else:
            out.append(code[pos : start + 1])
            pos = start + 1
            continue
        out.append(code[pos:start])
        out.append(" ")
        if end < 0:
            return "".join(out)
        pos = end
    out.append(code[pos:])
    return "".join(out)


def _pitch(token: str) -> int | None | bool:
    """Nota MIDI de "NOTE_CS5"; None para pausa (REST ou 0); False se não é nota.

    Vale o começo do item: sketches publicados têm erros de digitação como `NOTE_FS4|`.
    """
    m = _NOTE.match(token)
    if m:
        return 12 * (int(m[3]) + 1) + SEMITONE[m[1]] + {"S": 1, "B": -1, "": 0}[m[2]]
    if token in ("REST", "0"):
        return None
    return False


def _number(token: str) -> float | None:
    return float(token) if _NUMBER.fullmatch(token) else None


def parse_arduino(text: str) -> Song:
    if len(text) > MAX_TEXT:
        raise ValueError("texto grande demais")
    code = _strip_comments(text)
    tempo_match = _TEMPO.search(code)
    tempo = float(tempo_match[1]) if tempo_match else DEFAULT_BPM
    if not 10 <= tempo <= 1000:
        tempo = DEFAULT_BPM
    pitches: list[int | None] = []
    numeric: list[list[float]] = []
    for _, body in _ARRAY.findall(code):
        tokens = [t for t in (part.strip() for part in body.split(",")) if t]
        if not tokens:
            continue
        as_pitch = [_pitch(t) for t in tokens]
        as_number = [_number(t) for t in tokens]
        has_note = any(p is not None and p is not False for p in as_pitch)
        paired = (
            has_note
            and len(tokens) % 2 == 0
            and all(p is not False for p in as_pitch[0::2])
            and all(n not in (None, 0.0) for n in as_number[1::2])
        )
        if paired:  # nota, figura, nota, figura... com o andamento em `tempo`
            line = _Line()
            whole = 240.0 / tempo
            for pitch, figure in zip(as_pitch[0::2], as_number[1::2], strict=True):
                length = whole / abs(figure) * (1.5 if figure < 0 else 1.0)
                line.add(pitch, length * 0.9, length)
            return line.song(tempo)
        if has_note and all(p is not False for p in as_pitch):
            pitches = pitches or as_pitch
        elif all(n is not None for n in as_number):
            numeric.append(as_number)
    # as figuras são o vetor de números do tamanho da melodia (há outros, como o dos pinos)
    figures = next((n for n in numeric if len(n) == len(pitches)), numeric[0] if numeric else [])
    if not pitches or not figures:
        raise ValueError(
            "não achei a melodia do Arduino: esperado um vetor com NOTE_xx e as figuras "
            "(juntos, ou em dois vetores do mesmo tamanho)"
        )
    line = _Line()
    in_ms = max(abs(f) for f in figures) > 64  # figuras (4, 8, 16) ou já em milissegundos
    for pitch, figure in zip(pitches, figures, strict=False):
        if figure == 0:
            continue
        if in_ms:
            line.add(pitch, abs(figure) / 1000.0, abs(figure) / 1000.0)
        else:  # toneMelody: 1000 ms / figura, e mais 30% de pausa até a próxima
            length = 1.0 / abs(figure) * (1.5 if figure < 0 else 1.0)
            line.add(pitch, length, length * 1.3)
    return line.song()


def _beep(line: _Line, command: str) -> None:
    """Um comando `beep ...`: cada trecho separado por -n é uma nota."""
    for part in _BEEP_NEW.split(command):
        opts = {"f": 440.0, "l": 200.0, "r": 1.0, "d": 0.0, "D": 0.0}
        seen = set()
        for key, value in _BEEP_OPT.findall(part):
            opts[key] = float(value)
            seen.add(key)
        repeats = int(min(max(opts["r"], 1.0), MAX_REPEATS))
        between = opts["D"] if "D" in seen else opts["d"] if "d" in seen else 100.0
        length = opts["l"] / 1000.0
        pitch = hz_to_midi(opts["f"])
        for i in range(repeats):
            last = i == repeats - 1
            gap = opts["D"] if last and "D" in seen else 0.0 if last else between
            line.add(pitch, length, length + gap / 1000.0)


def parse_beep(text: str) -> Song:
    if len(text) > MAX_TEXT:
        raise ValueError("texto grande demais")
    line = _Line()
    joined = text.replace("\\\r\n", " ").replace("\\\n", " ")
    for raw in joined.splitlines():
        # "beep ...; sleep 1 && beep ...": cada comando da linha, na ordem
        for segment in _SEGMENT.split(raw.split("#", 1)[0]):
            command = segment.strip()
            if command.startswith("beep") and (len(command) == 4 or command[4] in " \t"):
                _beep(line, command)
                continue
            pause = _SLEEP.match(command)
            if pause:
                line.add(None, 0.0, float(pause[1]))
    return line.song()


def parse_m300(text: str) -> Song:
    if len(text) > MAX_TEXT:
        raise ValueError("texto grande demais")
    line = _Line()
    for raw in text.splitlines():
        m = _GCODE.match(raw)
        if not m:
            continue
        params = {k.upper(): float(v) for k, v in _PARAM.findall(m[2])}
        if m[1].upper() == "G4":  # espera: P em ms, S em segundos
            line.add(None, 0.0, params.get("P", 0.0) / 1000.0 + params.get("S", 0.0))
            continue
        length = params.get("P", 1000.0) / 1000.0
        line.add(hz_to_midi(params.get("S", 260.0)), length, length)
    return line.song()


def parse(text: str) -> Song:
    """Descobre qual dos três formatos é e devolve a melodia."""
    if len(text) > MAX_TEXT:
        raise ValueError("texto grande demais")
    if looks_like_arduino(text):
        return parse_arduino(text)
    if looks_like_m300(text):
        return parse_m300(text)
    if looks_like_beep(text):
        return parse_beep(text)
    raise ValueError("não reconheci a melodia: esperado código de Arduino, beep ou M300")
