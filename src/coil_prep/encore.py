"""Chorus Encore (https://www.enchor.us): charts de Clone Hero / Rock Band feitos por fãs.

Os charts em MIDI (`notes.mid`) seguem o formato do Rock Band: a trilha `PART VOCALS` tem a melodia
cantada como notas MIDI de verdade (alturas 36 a 84, uma por sílaba), e `PART REAL_KEYS_X` (Pro
Keys) e `PART KEYS_ANIM_RH` têm o teclado com as alturas reais. As outras trilhas (guitarra,
bateria, baixo de 5 botões) são posições de botão, não notas, e ficam de fora. Assim sai um .mid
só com melodia, que entra no app como os outros acervos de MIDI.

A busca é a API do próprio site (POST em api.enchor.us/search). Os charts vêm empacotados em .sng
(arquivos.enchor.us): um cabeçalho com a lista de arquivos e os dados mascarados com XOR. O app
lê só o cabeçalho e o `notes.mid` (uns 200 KB) com pedidos de intervalo (Range), sem baixar o
áudio (dezenas de MB). Um chart por pedido de gerar, com no mínimo 1 s entre pedidos. Os charts
são arranjos de músicas com direitos autorais: uso pessoal, nunca commitar.
"""

import io
import json
import re
import struct
import threading
import time
import urllib.request

API = "https://api.enchor.us"
FILES = "https://files.enchor.us"
USER_AGENT = "coil-prep (uso pessoal)"
MIN_INTERVAL = 1.0
TTL = 600.0
MAX_QUERY = 100
MAX_JSON = 4 * 1024 * 1024
HEADER_CHUNK = 64 * 1024
MAX_HEADER = 4 * 1024 * 1024
MAX_MIDI = 5 * 1024 * 1024
PER_PAGE = 25
VOCAL_LOW, VOCAL_HIGH = 36, 84  # alturas da voz no formato do Rock Band (fora disso são marcas)
KEYS_LOW, KEYS_HIGH = 48, 72  # Pro Keys: C3 a C5
# trilhas com altura de verdade, na ordem em que entram no .mid (nome no chart, nome no app)
PITCHED = (
    ("PART VOCALS", "Voz (melodia cantada)", VOCAL_LOW, VOCAL_HIGH),
    ("PART REAL_KEYS_X", "Teclado (Pro Keys)", KEYS_LOW, KEYS_HIGH),
    ("PART KEYS_ANIM_RH", "Piano, mão direita", 0, 127),
)

_MD5 = re.compile(r"[0-9a-f]{32}")
_lock = threading.Lock()
_last = 0.0
_cache: dict[tuple, tuple[float, dict]] = {}


def _request(req: urllib.request.Request, limit: int) -> bytes:
    global _last
    with _lock:  # serializa e espaça os pedidos ao site
        wait = MIN_INTERVAL - (time.monotonic() - _last)
        if wait > 0:
            time.sleep(wait)
        _last = time.monotonic()
        req.add_header("User-Agent", USER_AGENT)
        with urllib.request.urlopen(req, timeout=30) as res:
            data = res.read(limit + 1)
    if len(data) > limit:
        raise ValueError("arquivo grande demais")
    return data


def _range(url: str, start: int, length: int) -> bytes:
    req = urllib.request.Request(url, headers={"Range": f"bytes={start}-{start + length - 1}"})
    data = _request(req, max(length, HEADER_CHUNK))
    return data[:length]


def _item(c: dict) -> dict:
    notes = c.get("notesData") or {}
    return {
        "md5": c.get("md5", ""),
        "version": int(c.get("encoderVersion") or 0),
        "video": bool(c.get("hasVideoBackground")),
        "title": (c.get("name") or "").strip(),
        "artist": (c.get("artist") or "").strip(),
        "charter": re.sub(r"<[^>]*>", "", c.get("charter") or "").strip(),
        "seconds": (c.get("song_length") or 0) / 1000 or None,
        "vocals": bool(notes.get("hasVocals")),
        "instruments": list(notes.get("instruments") or []),
    }


def parse_search(data: dict) -> dict:
    items = [_item(c) for c in data.get("data") or [] if _MD5.fullmatch(c.get("md5") or "")]
    return {"results": [s for s in items if s["vocals"]], "found": data.get("found")}


def search(query: str, page: int = 0) -> dict:
    """Charts que batem com a busca e têm a voz com altura (os outros não servem à bobina)."""
    query = " ".join(query.split())
    if not query or len(query) > MAX_QUERY:
        raise ValueError("digite o que buscar (até 100 caracteres)")
    if page < 0:
        raise ValueError("página inválida")
    key = (query.lower(), page)
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < TTL:
        return hit[1]
    body = {
        "search": query,
        "page": page + 1,
        "per_page": PER_PAGE,
        "instrument": None,
        "difficulty": None,
        "drumType": None,
        "source": "website",
        "drumsReviewed": False,
        "sort": None,
    }
    req = urllib.request.Request(
        f"{API}/search",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    data = parse_search(json.loads(_request(req, MAX_JSON)))
    found = data["found"] or 0
    data["has_next"] = (page + 1) * PER_PAGE < found
    if len(_cache) >= 100:
        _cache.pop(next(iter(_cache)))
    _cache[key] = (time.monotonic(), data)
    return data


# --- .sng: cabeçalho, lista de arquivos e dados mascarados ---


def parse_header(data: bytes) -> tuple[bytes, dict, dict[str, tuple[int, int]]] | None:
    """(máscara XOR, metadados, {arquivo: (tamanho, posição)}); None se faltam bytes."""
    if data[:6] != b"SNGPKG":
        raise ValueError("o arquivo baixado não é um chart .sng")
    try:
        mask = data[10:26]
        o = 26
        _, count = struct.unpack_from("<QQ", data, o)
        o += 16
        meta = {}
        for _ in range(count):
            (kl,) = struct.unpack_from("<i", data, o)
            key = data[o + 4 : o + 4 + kl].decode("utf-8", "replace")
            o += 4 + kl
            (vl,) = struct.unpack_from("<i", data, o)
            meta[key] = data[o + 4 : o + 4 + vl].decode("utf-8", "replace")
            o += 4 + vl
        _, count = struct.unpack_from("<QQ", data, o)
        o += 16
        files = {}
        for _ in range(count):
            nl = data[o]
            name = data[o + 1 : o + 1 + nl].decode("utf-8", "replace")
            o += 1 + nl
            size, pos = struct.unpack_from("<QQ", data, o)
            o += 16
            files[name] = (size, pos)
    except (struct.error, IndexError):
        return None
    if o > len(data):
        return None
    return mask, meta, files


def unmask(data: bytes, mask: bytes) -> bytes:
    """Byte i do arquivo = guardado XOR máscara[i % 16] XOR (i % 256)."""
    key = bytes(mask[i % 16] ^ i for i in range(256))
    full = (key * (len(data) // 256 + 1))[: len(data)]
    return bytes(a ^ b for a, b in zip(data, full, strict=True))


def melody_midi(raw: bytes) -> bytes:
    """.mid só com as trilhas que têm altura (voz e teclado), com o mapa de tempo do chart."""
    import mido

    try:
        mid = mido.MidiFile(file=io.BytesIO(raw))
    except (OSError, ValueError, EOFError) as e:
        raise ValueError(f"notes.mid inválido ({e})") from None
    out = mido.MidiFile(type=1, ticks_per_beat=mid.ticks_per_beat)
    conductor = mido.MidiTrack()  # tempos e compassos de todas as trilhas (o Rock Band usa a 1ª)
    events = []
    for track in mid.tracks:
        tick = 0
        for msg in track:
            tick += msg.time
            if msg.type in ("set_tempo", "time_signature"):
                events.append((tick, msg))
    last = 0
    for tick, msg in sorted(events, key=lambda e: e[0]):
        conductor.append(msg.copy(time=tick - last))
        last = tick
    out.tracks.append(conductor)
    names = {next((m.name.strip() for m in t if m.type == "track_name"), ""): t for t in mid.tracks}
    kept = 0
    for name, label, low, high in PITCHED:
        track = names.get(name)
        if track is None:
            continue
        new = mido.MidiTrack([mido.MetaMessage("track_name", name=label)])
        tick, last, notes = 0, 0, 0
        for msg in track:
            tick += msg.time
            if msg.type in ("note_on", "note_off") and low <= msg.note <= high:
                new.append(msg.copy(channel=0, time=tick - last))
                last = tick
                notes += msg.type == "note_on" and msg.velocity > 0
        if notes >= 8:  # algumas notas soltas são marcas, não melodia
            out.tracks.append(new)
            kept += 1
    if not kept:
        raise ValueError("este chart não tem a voz nem o teclado com altura (só a letra)")
    buf = io.BytesIO()
    out.save(file=buf)
    return buf.getvalue()


def sng_url(md5: str, version: int = 0, video: bool = False) -> str:
    if not isinstance(md5, str) or not _MD5.fullmatch(md5):
        raise ValueError("chart inválido")
    if not isinstance(version, int) or not 0 <= version < 100:
        raise ValueError("chart inválido")
    folder = f"charts/v{version}/" if version else ""
    return f"{FILES}/{folder}{md5}{'_novideo' if video else ''}.sng"


def download(md5: str, version: int = 0, video: bool = False) -> bytes:
    """.mid de melodia do chart: lê o cabeçalho do .sng e só o `notes.mid` (pedidos de intervalo)."""
    url = sng_url(md5, version, video)
    size = HEADER_CHUNK
    while True:
        head = _range(url, 0, size)
        parsed = parse_header(head)
        if parsed is not None or len(head) < size or size >= MAX_HEADER:
            break
        size *= 4
    if parsed is None:
        raise ValueError("cabeçalho do chart ilegível")
    mask, _, files = parsed
    if "notes.mid" not in files:
        raise ValueError("este chart não tem notes.mid (formato .chart, sem a voz com altura)")
    length, pos = files["notes.mid"]
    if length > MAX_MIDI:
        raise ValueError("notes.mid grande demais")
    raw = unmask(_range(url, pos, length), mask)
    if not raw.startswith(b"MThd"):
        raise ValueError("notes.mid inválido")
    return melody_midi(raw)
