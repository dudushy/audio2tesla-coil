"""Toques de celular em RTTTL: melodias de uma voz, já pensadas para onda quadrada.

Fontes:
- PICAXE (https://picaxe.com/rtttl-ringtones-for-tune-command/): 3 zips com ~11 mil toques de pop,
  rock, rap, jogos e TV, baixados uma vez (2,4 MB) e guardados em memória. O site não tem
  robots.txt nem licença declarada: uso pessoal.
- FlipperMusicRTTTL (https://github.com/neverfa11ing/FlipperMusicRTTTL): ~1,2 mil toques
  organizados (jogos de Amiga, C64, NES, SNES, temas de TV). Sem licença declarada: uso pessoal.

RTTTL ("nome:d=4,o=5,b=120:8e6,8d#6,...") vira um .mid de uma trilha, gerado como os outros.
"""

import io
import json
import re
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
import zipfile

PICAXE = "https://picaxe.com/downloads/"
PICAXE_ZIPS = ("rtttl.zip", "rtttl2.zip", "rtttl3.zip")
FLIPPER_TREE = (
    "https://api.github.com/repos/neverfa11ing/FlipperMusicRTTTL/git/trees/main?recursive=1"
)
FLIPPER_RAW = "https://raw.githubusercontent.com/neverfa11ing/FlipperMusicRTTTL/main/"
FLIPPER_DIRS = ("ArcadeTones/", "Theme_Songs/", "RTTTL_generics/")
USER_AGENT = "coil-prep (uso pessoal)"
MIN_INTERVAL = 1.0
LIST_TTL = 24 * 3600.0
PAGE_SIZE = 20
MAX_QUERY = 100
MAX_ZIP = 8 * 1024 * 1024
MAX_TEXT = 64 * 1024

_lock = threading.Lock()
_index_lock = threading.Lock()
_last = 0.0
_index: tuple[float, list[dict]] = (0.0, [])
_texts: dict[str, str] = {}  # id -> RTTTL (PICAXE fica todo em memória; Flipper sob demanda)

_NOTE = re.compile(r"^(\d*)([a-hp])(#?)(\.?)(\d?)(\.?)$")
SEMITONE = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11, "h": 11}


def _get(url: str, limit: int, accept: str = "*/*") -> bytes:
    global _last
    with _lock:
        wait = MIN_INTERVAL - (time.monotonic() - _last)
        if wait > 0:
            time.sleep(wait)
        _last = time.monotonic()
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    with urllib.request.urlopen(req, timeout=60) as res:
        data = res.read(limit + 1)
    if len(data) > limit:
        raise ValueError("arquivo grande demais")
    return data


def _fold(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in norm if not unicodedata.combining(c))


def _title(filename: str, text: str) -> str:
    """Nome do arquivo ("Artista - Música.txt"); se é só número, o nome de dentro do RTTTL."""
    stem = re.sub(r"\.txt$", "", filename.rsplit("/", 1)[-1], flags=re.IGNORECASE).strip()
    if re.fullmatch(r"[\d_ -]*", stem) and ":" in text:
        stem = text.split(":", 1)[0].strip() or stem
    return " ".join(stem.replace("_", " ").split())


def index() -> list[dict]:
    """[{id, title, group}] de todos os toques (lista guardada por 1 dia)."""
    global _index
    with _index_lock:
        stamp, cached = _index
        if cached and time.monotonic() - stamp < LIST_TTL:
            return cached
        out, seen = [], set()
        for z in PICAXE_ZIPS:
            try:
                arch = zipfile.ZipFile(io.BytesIO(_get(PICAXE + z, MAX_ZIP)))
            except (OSError, ValueError, zipfile.BadZipFile):
                continue  # uma fonte fora do ar não derruba as outras
            for name in arch.namelist():
                if name.endswith("/") or arch.getinfo(name).file_size > MAX_TEXT:
                    continue
                text = arch.read(name).decode("latin-1").strip()
                title = _title(name, text)
                if not text or _fold(title) in seen:
                    continue
                seen.add(_fold(title))
                rid = f"picaxe/{z}/{name}"
                _texts[rid] = text
                out.append({"id": rid, "title": title, "group": "toques de celular"})
        try:
            tree = json.loads(_get(FLIPPER_TREE, 8 * 1024 * 1024, "application/vnd.github+json"))
        except (OSError, ValueError):
            tree = {}
        for t in tree.get("tree", []):
            path = t.get("path", "")
            if t.get("type") != "blob" or not path.lower().endswith(".txt"):
                continue
            if not path.startswith(FLIPPER_DIRS):
                continue
            title = _title(path, "")
            group = " ".join(path.split("/")[1:-1]) or path.split("/")[0]
            group = {"Theme_Songs": "temas", "RTTTL_generics": "variados"}.get(group, group)
            if _fold(title) in seen:
                continue
            seen.add(_fold(title))
            out.append({"id": f"flipper/{path}", "title": title, "group": group})
        out.sort(key=lambda s: _fold(s["title"]))
        if out:
            _index = (time.monotonic(), out)
        return out


def search(query: str, page: int = 0) -> dict:
    """Busca por todas as palavras no nome (sem acento/maiúsculas)."""
    query = " ".join(query.split())
    if not query or len(query) > MAX_QUERY:
        raise ValueError("digite o que buscar (até 100 caracteres)")
    if page < 0:
        raise ValueError("página inválida")
    words = _fold(query).split()
    found = [s for s in index() if all(w in _fold(s["title"]) for w in words)]
    start = page * PAGE_SIZE
    return {
        "results": found[start : start + PAGE_SIZE],
        "total": len(found),
        "has_next": start + PAGE_SIZE < len(found),
    }


def get(rid: str) -> tuple[str, str]:
    """(título, texto RTTTL) de um toque da lista."""
    song = next((s for s in index() if s["id"] == rid), None)
    if song is None:
        raise ValueError("toque não encontrado no acervo")
    if rid not in _texts:
        path = rid.removeprefix("flipper/")
        text = _get(FLIPPER_RAW + urllib.parse.quote(path), MAX_TEXT).decode("latin-1")
        if len(_texts) > 20000:
            _texts.pop(next(k for k in _texts if k.startswith("flipper/")), None)
        _texts[rid] = text.strip()
    return song["title"], _texts[rid]


def parse(text: str) -> tuple[list[tuple[float, float, int]], float]:
    """RTTTL -> ([(início s, fim s, nota MIDI)], duração total s). Pausa = "p".

    Padrões do cabeçalho (d=4, o=6, b=63) como na especificação da Nokia. Aceita "h" (si alemão),
    ponto antes ou depois da oitava e ignora o que não entende.
    """
    parts = text.strip().split(":")
    if len(parts) < 3:
        raise ValueError("RTTTL inválido: esperado 'nome:padrões:notas'")
    defaults = {"d": 4, "o": 6, "b": 63}
    for item in parts[1].split(","):
        key, _, value = item.strip().lower().partition("=")
        if key in defaults and value.strip().isdigit():
            defaults[key] = int(value)
    if not 1 <= defaults["b"] <= 900 or defaults["d"] <= 0:
        raise ValueError("RTTTL inválido: andamento ou duração fora do normal")
    whole = 4 * 60.0 / defaults["b"]  # semibreve em s
    notes, t = [], 0.0
    for token in ":".join(parts[2:]).split(","):
        m = _NOTE.match(token.strip().lower())
        if not m:
            continue
        dur = whole / (int(m[1]) if m[1] and int(m[1]) > 0 else defaults["d"])
        if m[4] or m[6]:
            dur *= 1.5
        if m[2] != "p":
            octave = int(m[5]) if m[5] else defaults["o"]
            pitch = 12 * (octave + 1) + SEMITONE[m[2]] + (1 if m[3] else 0)
            if 0 <= pitch <= 127:
                notes.append((t, t + dur, pitch))
        t += dur
    if not notes:
        raise ValueError("RTTTL sem notas")
    return notes, t


def to_midi(text: str) -> bytes:
    """.mid de uma trilha com as notas do RTTTL (tempo em segundos preservado a 120 bpm)."""
    import mido

    notes, _ = parse(text)
    mid = mido.MidiFile(ticks_per_beat=480)
    track = mido.MidiTrack()
    mid.tracks.append(track)
    track.append(mido.MetaMessage("track_name", name="Ringtone"))
    tick = lambda s: round(s * 960)  # 120 bpm: 960 ticks por segundo
    now = 0
    for a, b, p in notes:
        start, stop = tick(a), max(tick(b) - 12, tick(a) + 1)  # pequena separação entre notas
        track.append(mido.Message("note_on", note=p, velocity=100, time=start - now))
        track.append(mido.Message("note_off", note=p, time=stop - start))
        now = stop
    buf = io.BytesIO()
    mid.save(file=buf)
    return buf.getvalue()
