"""Repositório de MIDIs do Bard Music Player (https://bardmusicplayer.com/midis).

~8,6 mil MIDIs de pop, rock, anime e jogos arranjados por fãs para os bardos do FFXIV, em que cada
instrumento toca uma nota por vez. É outro site e outra base, diferente do XIVMIDI.

O site tem uma API JSON sem login: `GET /api/midis?where[title][like]=<texto>` (também `artist`),
paginada, e `GET /api/midis/<id>` com o endereço do arquivo. Não filtra por título e artista no
mesmo pedido, então a busca faz os dois e junta. O robots.txt não traz nenhuma regra e o site não
tem termos de uso nem licença para os arquivos: como no XIVMIDI, uso pessoal, um arquivo por vez,
com no mínimo 1 s entre pedidos. Nunca commitar os MIDIs.
"""

import http.client
import threading
import time
import urllib.parse
import urllib.request

from .gitrepo import load_json

BASE = "https://bardmusicplayer.com"
FILES = f"{BASE}/api/midis/file/"
USER_AGENT = "coil-prep (uso pessoal)"
MIN_INTERVAL = 1.0
TTL = 600.0
PAGE_SIZE = 20
MAX_QUERY = 100
MAX_JSON = 2 * 1024 * 1024
MAX_FILE = 5 * 1024 * 1024
MAX_ID = 10**9
SIZES = {
    "solo": "solo",
    "duo": "dueto",
    "trio": "trio",
    "quartet": "quarteto",
    "quintet": "quinteto",
    "sextet": "sexteto",
    "septet": "septeto",
    "octet": "octeto",
}

_lock = threading.Lock()
_mem = threading.Lock()  # protege os dois caches
_last = 0.0
_cache: dict[tuple[str, int], tuple[float, dict]] = {}
_files: dict[int, tuple[dict, bytes]] = {}


def _get(url: str, limit: int) -> bytes:
    global _last
    with _lock:  # serializa e espaça os pedidos ao site
        wait = MIN_INTERVAL - (time.monotonic() - _last)
        if wait > 0:
            time.sleep(wait)
        _last = time.monotonic()
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=30) as res:
                data = res.read(limit + 1)
        except http.client.HTTPException as e:  # resposta cortada ou malformada
            raise OSError(str(e)) from None
    if len(data) > limit:
        raise ValueError("arquivo grande demais")
    return data


def _int(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return 0


def _song(doc) -> dict | None:
    """Um item da API já conferido, ou None se vier incompleto."""
    if not isinstance(doc, dict):
        return None
    song_id, title, url = doc.get("id"), doc.get("title"), doc.get("url")
    if not (isinstance(song_id, int) and 0 < song_id < MAX_ID):
        return None
    if not (isinstance(title, str) and title.strip() and isinstance(url, str)):
        return None
    if not url.startswith(FILES):  # só baixa do próprio site
        return None
    tracks = doc.get("tracks") if isinstance(doc.get("tracks"), list) else []
    return {
        "id": song_id,
        "title": " ".join(title.split()),
        "artist": " ".join(str(doc.get("artist") or "").split()),
        "size": SIZES.get(str(doc.get("ensembleSize") or ""), ""),
        "instruments": [
            str(t.get("instrument") or t.get("name") or "")
            for t in tracks[:8]
            if isinstance(t, dict)
        ],
        "duration": str(doc.get("duration") or "")[:8],
        "downloads": _int(doc.get("downloads")),
        "url": url,
    }


def _page(params: dict) -> tuple[list[dict], bool]:
    url = f"{BASE}/api/midis?{urllib.parse.urlencode(params)}"
    data = load_json(_get(url, MAX_JSON))
    docs = data.get("docs") if isinstance(data, dict) else None
    songs = [s for s in map(_song, docs if isinstance(docs, list) else []) if s]
    return songs, bool(isinstance(data, dict) and data.get("hasNextPage"))


def search(query: str, page: int = 0) -> dict:
    """Busca no título e no artista (dois pedidos), os mais baixados primeiro."""
    query = " ".join(query.split())
    if not query or len(query) > MAX_QUERY:
        raise ValueError("digite o que buscar (até 100 caracteres)")
    if page < 0:
        raise ValueError("página inválida")
    key = (query.lower(), page)
    with _mem:
        hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < TTL:
        return hit[1]
    found: dict[int, dict] = {}
    has_next = False
    for field in ("title", "artist"):
        songs, more = _page(
            {
                f"where[{field}][like]": query,
                "limit": PAGE_SIZE,
                "page": page + 1,
                "sort": "-downloads",
            }
        )
        has_next = has_next or more
        for s in songs:
            found.setdefault(s["id"], s)
    results = sorted(found.values(), key=lambda s: -s["downloads"])
    data = {"results": results, "has_next": has_next}
    with _mem:
        if len(_cache) >= 100:
            _cache.pop(next(iter(_cache)), None)
        _cache[key] = (time.monotonic(), data)
    return data


def download(song_id: int) -> tuple[dict, bytes]:
    """(música, bytes do .mid). O endereço do arquivo vem da própria API, pelo número."""
    if not (isinstance(song_id, int) and 0 < song_id < MAX_ID):
        raise ValueError("música inválida")
    with _mem:
        found = _files.get(song_id)
    if found is None:
        data = load_json(_get(f"{BASE}/api/midis/{song_id}", MAX_JSON))
        song = _song(data.get("doc") if isinstance(data, dict) else None)
        if song is None or song["id"] != song_id:
            raise ValueError("música não encontrada no acervo")
        # a API já manda o endereço codificado; isto só cobre letra acentuada que escapar
        midi = _get(urllib.parse.quote(song["url"], safe=":/%()!*'~,;@&=+$"), MAX_FILE)
        if not midi.startswith(b"MThd"):
            raise ValueError("o arquivo baixado não é um MIDI")
        found = (song, midi)
        with _mem:
            if len(_files) >= 30:
                _files.pop(next(iter(_files)), None)
            _files[song_id] = found
    return found
