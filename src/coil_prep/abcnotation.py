"""Notação ABC (.abc): melodias escritas em texto, feitas para copiar e colar.

É o formato dos acervos de música tradicional e popular mantidos pela comunidade (The Session,
abcnotation.com): uma melodia cabe em poucas linhas, como

    X:1
    T:Parabéns
    M:3/4
    L:1/8
    K:C
    G>G | A2 G2 c2 | B4 G>G | A2 G2 d2 | c4 |]

Lido: o cabeçalho (M, L, Q, K com modos e acidentes), oitavas, durações, pausas, ritmo pontuado
(`>` e `<`), quiálteras, ligaduras, acordes entre colchetes, várias vozes (V:), ritornelos e casas
de 1ª/2ª vez. Cifras entre aspas, ornamentos, apojaturas e letra são ignorados. De um arquivo
com várias músicas, só a primeira é usada.
"""

import re
from dataclasses import dataclass, field

from .notation import DEFAULT_BPM, MAX_NOTES, Bar, Song, clock, play_order

EXT = ".abc"
MAX_TEXT = 2 * 1024 * 1024
STEP = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
FIFTHS = {"C": 0, "G": 1, "D": 2, "A": 3, "E": 4, "B": 5, "F": -1}
MODES = {
    "maj": 0,
    "ion": 0,
    "mix": -1,
    "dor": -2,
    "min": -3,
    "aeo": -3,
    "m": -3,
    "phr": -4,
    "loc": -5,
    "lyd": 1,
}
SHARPS, FLATS = "FCGDAEB", "BEADGCF"
BODY_FIELDS = frozenset("IKLMmNPQRrsTUVWw+")  # campos que podem aparecer no meio da música
CLEF_WORDS = frozenset({"none", "clef", "treble", "bass", "alto", "tenor", "perc"})
MAX_VOICES = 64
MAX_EVENTS = 3_000_000  # fichas tocadas, com as repetições abertas
FIELD_CHARS = 300  # quanto de um campo é lido: o resto só pode ser lixo

# Os limites ({0,200}, \d{0,3}...) mantêm a leitura linear: texto colado é entrada de fora, e uma
# expressão sem teto deixa uma linha malformada travar o servidor.

_FIELD = re.compile(r"([A-Za-z+]):(.*)")
_TOKEN = re.compile(
    r"""
    (?P<skip>"[^"\n]{0,200}" | ![A-Za-z0-9<>.()+/^-]{1,24}! | \+[A-Za-z0-9<>.()^-]{1,24}\+
        | \{[^}\n]{0,200}\})
  | \[(?P<inline>[A-Za-z]):(?P<inline_value>[^\]\n]{0,200})\]
  | (?P<bar>:{0,4}\|{1,4}:{0,4}\]? | \[\| | :{2,4}) (?P<bar_ending>[1-9](?:[,-][1-9]){0,8})?
  | \[(?P<ending>[1-9](?:[,-][1-9]){0,8})
  | \((?P<tuplet>[2-9])(?::(?P<tq>[1-9]?))?(?::(?P<tr>[1-9]?))?
  | (?P<chord_open>\[)
  | (?P<chord_close>\])(?P<chord_num>\d{0,3})(?P<chord_slash>/{0,8})(?P<chord_den>\d{0,3})
  | (?P<acc>\^{1,2}|_{1,2}|=)?(?P<note>[A-Ga-g])(?P<oct>[,']{0,8})
        (?P<num>\d{0,3})(?P<slash>/{0,8})(?P<den>\d{0,3})
  | (?P<rest>[zx])(?P<rest_num>\d{0,3})(?P<rest_slash>/{0,8})(?P<rest_den>\d{0,3})
  | (?P<bar_rest>[ZX])(?P<bar_rest_num>\d{0,3})
  | (?P<broken>>{1,3}|<{1,3})
  | (?P<tie>-)
  | (?P<other>.)
    """,
    re.VERBOSE,
)
_TEMPO = re.compile(r"(\d{1,4}/\d{1,4}(?:\s+\d{1,4}/\d{1,4}){0,3})\s*=\s*(\d{1,4}(?:\.\d{1,3})?)")
_LABEL = re.compile(r'(?:name|nm)\s{0,8}=\s{0,8}"([^"]{0,80})"')
_KEY = re.compile(r"\s*([A-Ga-g])([#b]?)\s*([A-Za-z]*)")


def decode(data: bytes) -> str:
    if len(data) > MAX_TEXT:
        raise ValueError("texto grande demais")
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def looks_like(text: str) -> bool:
    """Tem cara de ABC: um campo K: (obrigatório) e outro campo de cabeçalho antes dele."""
    fields = [m[1] for line in text.splitlines()[:200] if (m := _FIELD.match(line.strip()))]
    return "K" in fields and any(f in fields for f in "XTML")


def _length(num: str, slashes: str, den: str) -> float:
    """Multiplicador de duração: "3" = 3, "/" = 1/2, "//" = 1/4, "3/2" = 1,5."""
    value = float(int(num)) if num else 1.0
    if den:
        return value / max(int(den), 1)
    return value / (2 ** len(slashes))


def _fraction(text: str) -> float | None:
    m = re.fullmatch(r"\s*(\d{1,4})\s*/\s*(\d{1,4})\s*", text[:FIELD_CHARS])
    return int(m[1]) / int(m[2]) if m and int(m[2]) else None


def _key(value: str) -> tuple[dict[str, int], int] | None:
    """Campo K: -> (acidentes da armadura por letra, semitons de transposição)."""
    text = re.sub(r'"[^"]*"', " ", value[:FIELD_CHARS]).strip()
    shift = 0
    for name, scale in (("transpose", 1), ("octave", 12)):
        m = re.search(rf"\b{name}\s*=\s*(-?\d{{1,2}})", text)
        if m:
            shift += scale * int(m[1])
            text = text.replace(m[0], " ")
    sig: dict[str, int] = {}
    head = text.split()
    first = head[0] if head else ""
    if not first or re.split(r"[=+-]", first.lower())[0] in CLEF_WORDS:
        rest = text  # sem tom ("K:none") ou só a clave ("K:bass", "K:clef=alto")
    elif first in ("HP", "Hp"):  # gaita de foles: fá e dó sustenidos
        sig = {"F": 1, "C": 1}
        rest = text[2:]
    else:
        m = _KEY.match(text)
        if not m:
            return None
        count = FIFTHS[m[1].upper()] + {"#": 7, "b": -7, "": 0}[m[2]]
        mode = m[3].lower()
        used = len(m[0])
        if mode == "exp":  # armadura explícita: valem só os acidentes listados depois
            count = 0
        elif mode in ("clef", "treble", "bass", "alto", "tenor", "perc"):
            used = m.start(3)
        elif mode:
            offset = MODES.get(mode[:3])
            if offset is None:
                used = m.start(3)
            else:
                count += offset
        for letter in SHARPS[: max(count, 0)]:
            sig[letter] = 1
        for letter in FLATS[: max(-count, 0)]:
            sig[letter] = -1
        rest = text[used:]
    for acc, letter in re.findall(r"(?<![A-Za-z])(\^{1,2}|_{1,2}|=)([A-Ga-g])(?![A-Za-z])", rest):
        sig[letter.upper()] = {"^": 1, "^^": 2, "_": -1, "__": -2, "=": 0}[acc]
    return sig, shift


def _tempo(value: str) -> float | None:
    """Campo Q: -> semínimas por minuto. "1/4=120", "3/8=80" ou só "120".

    O número sozinho conta semínimas, como no abc2midi (o tocador mais usado).
    """
    text = re.sub(r'"[^"]*"', " ", value[:FIELD_CHARS])
    m = _TEMPO.search(text)
    if m:
        beat = sum(f for f in (_fraction(part) for part in m[1].split()) if f)
        return float(m[2]) * beat * 4 if beat else None
    m = re.search(r"\d{1,4}(?:\.\d{1,3})?", text)
    return float(m[0]) if m else None


@dataclass
class _Voice:
    name: str
    tokens: list[tuple] = field(default_factory=list)  # fichas na ordem em que foram escritas
    shift: int = 0


def _voice_shift(value: str) -> int:
    shift = 0
    for name, scale in (("transpose", 1), ("octave", 12)):
        m = re.search(rf"\b{name}\s*=\s*(-?\d{{1,2}})", value)
        if m:
            shift += scale * int(m[1])
    if re.search(r"\b(?:clef\s*=\s*)?treble-8\b", value):
        shift -= 12
    if re.search(r"\b(?:clef\s*=\s*)?treble\+8\b", value):
        shift += 12
    return shift


def _first_tune(text: str) -> list[str]:
    lines: list[str] = []
    seen_key = in_body = after_blank = False
    for raw in text.splitlines():
        if not raw.strip():
            after_blank = in_body  # linha em branco fecha a música
            continue
        line = raw.split("%", 1)[0].strip() if not raw.startswith("%%") else ""
        if not line:
            continue
        m = _FIELD.match(line)
        if not lines and not m:  # texto solto antes do cabeçalho (título colado junto)
            continue
        if m and m[1] == "X" and seen_key:
            break
        is_field = bool(m) and m[1] in BODY_FIELDS
        if after_blank:
            # depois do branco só continua o que ainda é música (sites colam linhas em branco
            # entre as pautas); título novo ou texto corrido é outra coisa
            if "|" not in line or (is_field and m[1] == "T"):
                break
            after_blank = False
        if seen_key and not is_field:
            in_body = True
        if m and m[1] == "K":
            seen_key = True
        lines.append(line)
    return lines


def parse(text: str) -> Song:
    """Primeira música do texto ABC -> vozes em segundos."""
    lines = _first_tune(text)
    meter, unit, tempo_text, key_text = 1.0, None, None, None
    voices: dict[str, _Voice] = {}
    current = None
    body_at = len(lines)

    def voice(value: str) -> _Voice:
        """Voz do campo V: ("1", "2 name=..."), criada na primeira vez que aparece."""
        value = value[:FIELD_CHARS]
        words = value.split()
        vid = words[0][:40] if words else "1"
        if vid not in voices:
            if len(voices) >= MAX_VOICES:
                raise ValueError("ABC com vozes demais")
            label = _LABEL.search(value)
            voices[vid] = _Voice(label[1] if label else f"Voz {vid}", shift=_voice_shift(value))
        return voices[vid]

    for index, line in enumerate(lines):
        m = _FIELD.match(line)
        if not m:
            continue
        name, value = m[1], m[2].strip()
        if name == "M":
            meter = _fraction(value) or 1.0  # "C", "C|" e "none": compasso de uma semibreve
        elif name == "L":
            unit = _fraction(value) or unit
        elif name == "Q":
            tempo_text = value
        elif name == "V":
            voice(value)
        elif name == "K":
            key_text = value
            body_at = index + 1
            break
    if key_text is None:
        raise ValueError("ABC sem o campo K: (tom), que fecha o cabeçalho")
    if unit is None:
        unit = 1 / 16 if meter < 0.75 else 1 / 8
    key = _key(key_text)
    if key is None:
        raise ValueError(f"ABC com tom que não entendi: K:{key_text}")

    for line in lines[body_at:]:
        m = _FIELD.match(line)
        # no corpo, letra de nota seguida de ":" é música ("B:|"), não campo
        if m and m[1] in BODY_FIELDS:
            if m[1] == "V":
                current = voice(m[2])
            elif m[1] in "KLMQ":
                current = current or voice("1")
                current.tokens.append(("field", m[1], m[2].strip()))
            continue
        current = current or voice(next(iter(voices), "1"))
        for t in _TOKEN.finditer(line):
            kind = t.lastgroup
            if kind in ("skip", "other") or kind is None:
                continue
            if kind == "inline_value":
                if t["inline"] == "V":
                    current = voice(t["inline_value"])
                elif t["inline"] in "KLMQ":
                    current.tokens.append(("field", t["inline"], t["inline_value"].strip()))
            elif kind in ("bar", "bar_ending"):
                current.tokens.append(("bar", t["bar"], t["bar_ending"] or ""))
            elif kind == "ending":
                current.tokens.append(("bar", "", t["ending"]))
            elif kind in ("tuplet", "tq", "tr"):
                current.tokens.append(("tuplet", int(t["tuplet"]), t["tq"] or "", t["tr"] or ""))
            elif kind == "chord_open":
                current.tokens.append(("chord_open",))
            elif kind in ("chord_close", "chord_num", "chord_slash", "chord_den"):
                current.tokens.append(
                    ("chord_close", _length(t["chord_num"], t["chord_slash"], t["chord_den"]))
                )
            elif kind in ("note", "oct", "num", "slash", "den"):
                letter = t["note"]
                octave = (1 if letter.islower() else 0) + t["oct"].count("'") - t["oct"].count(",")
                current.tokens.append(
                    (
                        "note",
                        letter.upper(),
                        octave,
                        t["acc"] or "",
                        _length(t["num"], t["slash"], t["den"]),
                    )
                )
            elif kind in ("rest", "rest_num", "rest_slash", "rest_den"):
                current.tokens.append(
                    ("rest", _length(t["rest_num"], t["rest_slash"], t["rest_den"]))
                )
            elif kind in ("bar_rest", "bar_rest_num"):
                current.tokens.append(("bar_rest", int(t["bar_rest_num"] or 1)))
            elif kind == "broken":
                current.tokens.append(("broken", t["broken"]))
            elif kind == "tie":
                current.tokens.append(("tie",))

    marks: list[tuple[float, float]] = []
    first_bpm = _tempo(tempo_text) if tempo_text else None
    if first_bpm:
        marks.append((0.0, first_bpm))
    drafts = []
    total = 0
    for v in voices.values():
        notes = _play(v, key, unit, meter, marks)
        total += len(notes)
        if total > MAX_NOTES:
            raise ValueError("ABC com notas demais")
        drafts.append((v.name, notes))
    to_sec = clock(marks)
    song = Song(bpm=first_bpm or DEFAULT_BPM)
    for name, notes in drafts:
        if notes:
            song.voices.append((name, sorted((to_sec(a), to_sec(b), p) for a, b, p in notes)))
    if not song.voices:
        raise ValueError("ABC sem notas")
    return song


def _measures(tokens: list[tuple]) -> tuple[list[list[tuple]], list[Bar]]:
    """Separa as fichas em compassos e lê ritornelos e casas das barras."""
    groups: list[list[tuple]] = [[]]
    bars = [Bar()]
    open_endings: frozenset[int] = frozenset()

    def close_ending() -> None:
        nonlocal open_endings
        if open_endings:
            bars[-1].ending_stop = True
            open_endings = frozenset()

    for token in tokens:
        if token[0] != "bar":
            groups[-1].append(token)
            continue
        symbol, ending = token[1], token[2]
        backward = symbol.startswith(":")
        forward = symbol.endswith(":") and len(symbol) > 1
        if symbol.strip(":") == "" and symbol:  # "::" fecha um trecho e abre outro
            backward = forward = True
        double = "||" in symbol or "]" in symbol or "[|" in symbol
        if backward:
            bars[-1].backward = True
        if open_endings and (backward or double or ending or forward):
            close_ending()
        if symbol and groups[-1]:
            groups.append([])
            bars.append(Bar())
        if forward:
            bars[-1].forward = True
        if ending:
            numbers = set()
            for piece in ending.split(","):
                lo, _, hi = piece.partition("-")
                numbers.update(range(int(lo), int(hi or lo) + 1))
            open_endings = frozenset(numbers)
        bars[-1].endings = open_endings
    return groups, bars


def _play(
    v: _Voice,
    key: tuple[dict[str, int], int],
    unit: float,
    meter: float,
    marks: list[tuple[float, float]],
) -> list[list[float]]:
    """Notas da voz em semínimas [início, fim, altura], na ordem em que tocam."""
    groups, bars = _measures(v.tokens)
    sig, shift = key
    shift += v.shift
    out: list[list[float]] = []
    now = 0.0  # semínimas
    tied: dict[int, list[float]] = {}
    last: list[list[float]] = []  # notas do último evento, para "-" e ritmo pontuado
    last_span = [0.0, 0.0]  # início e duração do último evento (nota, acorde ou pausa)
    next_factor = 1.0
    tuplet = [1.0, 0]  # multiplicador e quantas notas faltam
    # acorde aberto: (altura, duração, letra e oitava escritas, acidente, ligada à próxima)
    chord: list[list] | None = None
    # acidente de uma nota ligada: vale para a continuação dela, mesmo depois da barra
    carry: dict[tuple[str, int], int] = {}
    spelled: list[tuple[tuple[str, int], int]] = []  # como a última nota foi escrita
    budget = MAX_EVENTS

    def emit(pitches: list[int], length: float) -> None:
        nonlocal now, next_factor, last
        if len(out) + len(pitches) > MAX_NOTES:
            raise ValueError("ABC com notas demais")
        dur = length * unit * 4 * next_factor
        next_factor = 1.0
        if tuplet[1] > 0:
            dur *= tuplet[0]
            tuplet[1] -= 1
        fresh = []
        for p in pitches:
            held = tied.pop(p, None)
            if held is not None and abs(held[1] - now) < 1e-6:
                held[1] = now + dur
                fresh.append(held)
            else:
                note = [now, now + dur, p]
                out.append(note)
                fresh.append(note)
        tied.clear()
        carry.clear()
        last = fresh
        last_span[0], last_span[1] = now, dur
        now += dur

    for index in play_order(bars):
        accidentals: dict[tuple[str, int], int] = {}
        budget -= len(groups[index]) + 1
        if budget < 0:
            raise ValueError("ABC longo demais")
        for token in groups[index]:
            kind = token[0]
            if kind == "field":
                name, value = token[1], token[2]
                if name == "K":
                    parsed = _key(value)
                    if parsed:
                        sig, shift = parsed[0], parsed[1] + v.shift
                elif name == "L":
                    unit = _fraction(value) or unit
                elif name == "M":
                    meter = _fraction(value) or meter
                elif name == "Q":
                    bpm = _tempo(value)
                    if bpm:
                        marks.append((now, bpm))
            elif kind == "note":
                _, letter, octave, acc, length = token
                if acc:
                    accidentals[(letter, octave)] = {"^": 1, "^^": 2, "_": -1, "__": -2, "=": 0}[
                        acc
                    ]
                where = (letter, octave)
                alter = accidentals.get(where, carry.get(where, sig.get(letter, 0)))
                pitch = 60 + STEP[letter] + 12 * octave + alter + shift
                if chord is not None:
                    chord.append([pitch, length, where, alter, False])
                elif 0 <= pitch <= 127:
                    emit([pitch], length)
                    spelled = [(where, alter)]
                else:
                    emit([], length)
                    spelled = []
            elif kind == "chord_open":
                chord = []
            elif kind == "chord_close":
                members = [m for m in chord or [] if 0 <= m[0] <= 127]
                if chord:
                    emit([m[0] for m in members], chord[0][1] * token[1])
                    spelled = [(m[2], m[3]) for m in members]
                    for note, member in zip(last, members, strict=True):
                        if member[4]:  # ligadura escrita dentro do acorde: só esta nota segue
                            tied[member[0]] = note
                            carry[member[2]] = member[3]
                chord = None
            elif kind == "rest":
                emit([], token[1])
                spelled = []
            elif kind == "bar_rest":
                now += token[1] * meter * 4
                last, spelled = [], []
                tied.clear()
                carry.clear()
            elif kind == "tuplet":
                p = token[1]
                default_q = {2: 3, 3: 2, 4: 3, 6: 2, 8: 3}.get(p, 2)
                q = int(token[2]) if token[2] else default_q
                tuplet[0], tuplet[1] = q / p, int(token[3]) if token[3] else p
            elif kind == "broken":
                n = len(token[1])
                short, long = 0.5**n, 2 - 0.5**n
                mine, nxt = (long, short) if token[1][0] == ">" else (short, long)
                new_dur = last_span[1] * mine
                for note in last:
                    note[1] = last_span[0] + new_dur
                now = last_span[0] + new_dur
                last_span[1] = new_dur
                next_factor = nxt
            elif kind == "tie":
                if chord is not None:
                    if chord:
                        chord[-1][4] = True
                    continue
                for note in last:
                    tied[int(note[2])] = note
                carry.update(spelled)
    return out
