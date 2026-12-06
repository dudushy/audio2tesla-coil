"""Progressões de acordes do free-midi-chords (Ludovic Drolez, MIT) como melodia de 1 voz.

O acervo original (github.com/ldrolez/free-midi-chords) tem ~13 mil MIDIs de acordes e
progressões, gerados por script a partir de uma lista de 194 progressões em graus romanos
(`chordpacks_data`). A bobina toca 1 nota por vez, então um acorde tocado junto vira ruído: aqui
cada progressão é refeita localmente, em qualquer tom, como **arpejo** (as notas do acorde uma
depois da outra) ou só a **nota raiz** de cada acorde. Nada é baixado.

Os graus seguem o mingus, usado pelo gerador original: maiúscula ou minúscula não muda o acorde
(sem sufixo, vale o acorde da escala do tom: maior, ou menor natural nas progressões menores);
`M`/`m`/`dim`/`7`/`dom7`/`sus4`... definem a qualidade; `b`/`#` antes do grau deslocam o acorde
inteiro; `/grau` põe esse baixo embaixo. Os ritmos do pacote (pop, soul...) não são reproduzidos.
"""

import re
import unicodedata

from . import chordpacks_data

ATTRIBUTION = "free-midi-chords (Ludovic Drolez), MIT — https://github.com/ldrolez/free-midi-chords"
PAGE_SIZE = 20
MAX_QUERY = 100
BPM = 100
LOOPS = 2  # a progressão toca duas vezes

NOTE_NAMES = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
_SHARPS = {"C#": "Db", "D#": "Eb", "F#": "Gb", "G#": "Ab", "A#": "Bb"}
MAJOR_SCALE = [0, 2, 4, 5, 7, 9, 11]
MINOR_SCALE = [0, 2, 3, 5, 7, 8, 10]
_DEGREES = {"I": 0, "II": 1, "III": 2, "IV": 3, "V": 4, "VI": 5, "VII": 6}
# intervalos (semitons a partir da raiz) dos sufixos que aparecem nas progressões
SHAPES = {
    "M": (0, 4, 7),
    "m": (0, 3, 7),
    "dim": (0, 3, 6),
    "5": (0, 7),
    "M-5": (0, 4, 6),
    "dom7": (0, 4, 7, 10),
    "M7": (0, 4, 7, 11),
    "m7": (0, 3, 7, 10),
    "6": (0, 4, 7, 9),
    "M6": (0, 4, 7, 9),
    "m6": (0, 3, 7, 9),
    "sus2": (0, 2, 7),
    "sus4": (0, 5, 7),
    "add9": (0, 4, 7, 14),
    "madd9": (0, 3, 7, 14),
    "9": (0, 4, 7, 10, 14),
    "m9": (0, 3, 7, 10, 14),
    "69": (0, 4, 7, 9, 14),
}
_TOKEN = re.compile(r"^(?P<acc>[b#]*)(?P<deg>[IViv]+)(?P<suf>[^/]*)(?:/(?P<bass>.+))?$")
MODES = {
    "major": ("Maior", chordpacks_data.MAJOR, MAJOR_SCALE),
    "minor": ("Menor", chordpacks_data.MINOR, MINOR_SCALE),
    "modal": ("Modal", chordpacks_data.MODAL, MAJOR_SCALE),
}
STYLES = {"arpeggio": "arpejo", "root": "nota raiz"}
# emoções do pacote (inglês) com o equivalente em português, para buscar nos dois idiomas
MOODS = {
    "Cadence": "cadência",
    "Dark": "sombria",
    "Dramatic": "dramática",
    "Empowered": "confiante",
    "Excited": "animada",
    "Hopeful": "esperançosa",
    "Joyful": "alegre",
    "Lonely": "solitária",
    "Mysterious": "misteriosa",
    "Nostalgic": "nostálgica",
    "Peaceful": "tranquila",
    "Playful": "brincalhona",
    "Rebellious": "rebelde",
    "Relaxed": "relaxada",
    "Romantic": "romântica",
    "Sad": "triste",
    "Spiritual": "espiritual",
    "Surprised": "surpresa",
    "Tender": "terna",
    "Triumphant": "triunfante",
}


def _fold(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in norm if not unicodedata.combining(c))


def chord(token: str, scale: list[int]) -> list[int]:
    """Semitons (relativos à tônica, crescentes) do acorde `token` ("IV", "bVIIM", "I/bVII"...)."""
    m = _TOKEN.match(token)
    if not m:
        raise ValueError(f"acorde não reconhecido: {token}")
    deg = _DEGREES.get(m["deg"].upper())
    if deg is None:
        raise ValueError(f"grau não reconhecido: {token}")
    shift = m["acc"].count("#") - m["acc"].count("b")
    suf = m["suf"]
    if suf in ("", "7"):  # acorde da própria escala: terças empilhadas (tríade ou tétrade)
        size = 4 if suf == "7" else 3
        idx = [deg + 2 * k for k in range(size)]
        notes = [scale[i % 7] + 12 * (i // 7) for i in idx]
    elif suf in SHAPES:
        root = scale[deg]
        notes = [root + s for s in SHAPES[suf]]
    else:
        raise ValueError(f"tipo de acorde não reconhecido: {token}")
    notes = [n + shift for n in notes]
    if m["bass"]:
        bass = chord(m["bass"], scale)[0]
        while bass >= notes[0]:
            bass -= 12
        notes = [bass, *notes]
    return notes


def _parse(line: str) -> tuple[list[str], list[str]]:
    numerals, _, tags = line.partition(" =")
    return numerals.split(), tags.split()


def catalog() -> list[dict]:
    """[{id, mode, numerals, tags, new}] de todas as progressões (id = "modo:índice")."""
    out = []
    for mode, (_, lines, scale) in MODES.items():
        for i, line in enumerate(lines):
            numerals, tags = _parse(line)
            try:
                for t in numerals:
                    chord(t, scale)
            except ValueError:
                continue  # sufixo novo no pacote que este gerador ainda não conhece
            new = "New" in tags
            tags = [t for t in tags if t != "New"]
            out.append(
                {"id": f"{mode}:{i}", "mode": mode, "numerals": numerals, "tags": tags, "new": new}
            )
    return out


def parse_key(word: str) -> tuple[str, str | None] | None:
    """ "C" -> ("C", "major"), "Am"/"F#m" -> ("A"/"Gb", "minor"); None se não for um tom."""
    m = re.fullmatch(r"([A-Ga-g])([#b]?)(m|min|menor|maior|maj)?", word)
    if not m:
        return None
    name = m[1].upper() + m[2]
    name = _SHARPS.get(name, name)
    flats = {"Cb": "B", "Fb": "E", "E#": "F", "B#": "C"}
    name = flats.get(name, name)
    if name not in NOTE_NAMES:
        return None
    if m[3] in ("m", "min", "menor"):
        return name, "minor"
    return name, "major" if m[3] else None


def _text(p: dict) -> str:
    label = MODES[p["mode"]][0]
    moods = " ".join(f"{t} {MOODS.get(t, '')}" for t in p["tags"])
    extra = "nova new" if p["new"] else ""
    return _fold(f"{p['mode']} {label} {moods} {extra} acorde acordes progressao")


def _is_numeral(word: str) -> bool:
    m = _TOKEN.match(word)
    return bool(m) and m["deg"].upper() in _DEGREES and m["suf"] in ("", "7", *SHAPES)


def _has_sequence(numerals: list[str], seq: list[str]) -> bool:
    """`seq` aparece em `numerals`, na ordem e sem nada no meio (graus comparados exatamente)."""
    n = len(seq)
    return any(numerals[i : i + n] == seq for i in range(len(numerals) - n + 1))


def search(query: str, page: int = 0) -> dict:
    """Progressões em que todas as palavras aparecem (graus, emoção em inglês ou português, modo).

    Uma palavra que seja um tom ("C", "Am", "F#m") escolhe o tom; sem tom, as maiores e modais
    ficam em C e as menores em A (o relativo de C maior). "raiz" troca o arpejo pela nota raiz.
    """
    query = " ".join(query.split())
    if not query or len(query) > MAX_QUERY:
        raise ValueError("digite uma emoção, um tom ou os graus (até 100 caracteres)")
    if page < 0:
        raise ValueError("página inválida")
    key, key_mode, words, seq, style = None, None, [], [], "arpeggio"
    for w in query.split():
        k = parse_key(w)
        if _fold(w) in ("raiz", "root"):
            style = "root"
        elif _fold(w) in ("arpejo", "arpeggio"):
            style = "arpeggio"
        elif k and key is None:
            key, key_mode = k
        elif _is_numeral(w):
            seq.append(w)  # grau romano: comparado exatamente, na ordem digitada
        else:
            words.append(_fold(w))
    found = []
    for p in catalog():
        if key_mode and (p["mode"] == "minor") != (key_mode == "minor"):
            continue  # "Am" só traz menores; "Cmaj" só maiores e modais
        if seq and not _has_sequence(p["numerals"], seq):
            continue
        if all(w in _text(p) for w in words):
            tonic = key or ("A" if p["mode"] == "minor" else "C")
            found.append(p | {"key": tonic, "style": style})
    start = page * PAGE_SIZE
    return {
        "results": found[start : start + PAGE_SIZE],
        "total": len(found),
        "has_next": start + PAGE_SIZE < len(found),
        "attribution": ATTRIBUTION,
    }


def get(pid: str) -> dict:
    p = next((p for p in catalog() if p["id"] == pid), None)
    if p is None:
        raise ValueError("progressão não encontrada no acervo")
    return p


def title(p: dict, key: str, style: str) -> str:
    suffix = "m" if p["mode"] == "minor" else ""
    return f"{key}{suffix} - {' '.join(p['numerals'])} - {STYLES[style]}"


def segments(pid: str, key: str = "C", style: str = "arpeggio") -> list[tuple]:
    """[(início s, fim s, (nota MIDI,))] da progressão em `key`, 1 compasso 4/4 por acorde."""
    if key not in NOTE_NAMES:
        raise ValueError(f"tom inválido: {key}")
    if style not in STYLES:
        raise ValueError(f"estilo inválido: {style}")
    p = get(pid)
    scale = MODES[p["mode"]][2]
    tonic = 60 + NOTE_NAMES.index(key)  # C4..B4
    if tonic > 66:
        tonic -= 12  # mantém tudo perto do meio da faixa da bobina
    beat = 60 / BPM
    bar = 4 * beat
    out, t = [], 0.0
    for _ in range(LOOPS):
        for token in p["numerals"]:
            notes = [tonic + n for n in chord(token, scale)]
            if style == "root":
                out.append((t, t + bar - 0.05, (notes[0],)))
            else:
                # colcheias subindo e descendo pelas notas do acorde (8 por compasso)
                up = notes + [notes[0] + 12] if len(notes) < 4 else notes
                cycle = up + up[-2:0:-1]
                step = bar / 8
                for k in range(8):
                    a = t + k * step
                    out.append((a, a + step * 0.9, (cycle[k % len(cycle)],)))
            t += bar
    return out


def midi_bytes(pid: str, key: str = "C", style: str = "arpeggio") -> bytes:
    """O .mid de 1 voz (formato de `midi.write_midi`) da progressão."""
    import tempfile
    from pathlib import Path

    from .midi import write_midi

    segs = segments(pid, key, style)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "prog.mid"
        write_midi(path, segs, BPM)
        return path.read_bytes()
