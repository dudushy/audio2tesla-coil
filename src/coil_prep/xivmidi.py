"""XIVMIDI (https://xivmidi.com): arranjos para os bardos do FFXIV, com filtro por nº de players.

O site não tem API nem licença declarada para os arquivos ("freely shared", sem termos). A
biblioteca é uma página HTML (24 cartões por página) com busca por `q`, filtro `bandsize` (1 = solo,
o que a bobina toca) e `page`. O robots.txt libera `/files` e `/downloads/`. O app só lê a busca e
baixa UM arquivo quando a pessoa pede para gerar, com no mínimo 1 s entre pedidos. Os MIDIs são
arranjos de músicas com direitos autorais: uso pessoal, nunca commitar.
"""

import html
import re
import threading
import time
import urllib.parse
import urllib.request

BASE = "https://xivmidi.com"
USER_AGENT = "coil-prep (uso pessoal)"
MIN_INTERVAL = 1.0
TTL = 600.0
MAX_QUERY = 100
MAX_HTML = 2 * 1024 * 1024
MAX_FILE = 5 * 1024 * 1024

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_CARD = re.compile(r'<div class="file-card">')
_ID = re.compile(r'href="/files/(' + _UUID.pattern + ')"')
_TITLE = re.compile(r'class="file-card-title" title="([^"]*)"')
_ARTIST = re.compile(r'class="file-card-artist" title="([^"]*)"')
_INSTRUMENT = re.compile(r'class="file-card-instrument">([^<]*)<')
_PLAYERS = re.compile(r'aria-label="Arranged for (\d+) player')
_NEXT = re.compile(r'<a href="[^"]*" class="btn btn-ghost">Next')
_DOWNLOADS = re.compile(r'class="file-card-stat"><svg.*?</svg>(\d+)</span>', re.DOTALL)
_TOTAL = re.compile(r"Page <!-- -->\d+<!-- --> of <!-- -->(\d+)")

_lock = threading.Lock()
_last = 0.0
_cache: dict[tuple[str, bool, int], tuple[float, dict]] = {}
_files: dict[str, bytes] = {}


def _get(url: str, limit: int) -> bytes:
    global _last
    with _lock:  # serializa e espaça os pedidos ao site
        wait = MIN_INTERVAL - (time.monotonic() - _last)
        if wait > 0:
            time.sleep(wait)
        _last = time.monotonic()
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=30) as res:
            data = res.read(limit + 1)
    if len(data) > limit:
        raise ValueError("arquivo grande demais")
    return data


def parse_search(page_html: str) -> dict:
    """[{id, title, artist, instruments, players}] e se há próxima página."""
    results = []
    for card in _CARD.split(page_html)[1:]:
        m_id, m_title = _ID.search(card), _TITLE.search(card)
        if not (m_id and m_title):
            continue
        m_artist, m_players = _ARTIST.search(card), _PLAYERS.search(card)
        m_down = _DOWNLOADS.search(card)
        results.append(
            {
                "id": m_id[1],
                "title": html.unescape(m_title[1]).strip(),
                "artist": html.unescape(m_artist[1]).strip() if m_artist else "",
                "instruments": [html.unescape(i).strip() for i in _INSTRUMENT.findall(card)],
                "players": int(m_players[1]) if m_players else None,
                "downloads": int(m_down[1]) if m_down else None,
            }
        )
    total = _TOTAL.search(page_html)
    return {
        "results": results,
        "has_next": bool(_NEXT.search(page_html)),
        "pages": int(total[1]) if total else None,
    }


def search(query: str, page: int = 0, solo: bool = True) -> dict:
    query = " ".join(query.split())
    if not query or len(query) > MAX_QUERY:
        raise ValueError("digite o que buscar (até 100 caracteres)")
    if page < 0:
        raise ValueError("página inválida")
    key = (query.lower(), solo, page)
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < TTL:
        return hit[1]
    params = {"q": query}
    if solo:
        params["bandsize"] = "1"
    if page:
        params["page"] = str(page + 1)
    url = f"{BASE}/files?{urllib.parse.urlencode(params)}"
    data = parse_search(_get(url, MAX_HTML).decode("utf-8", "replace"))
    if len(_cache) >= 100:
        _cache.pop(next(iter(_cache)))
    _cache[key] = (time.monotonic(), data)
    return data


def popular() -> list[dict]:
    """Arranjos solo mais baixados do site (a ordem "Downloads" da biblioteca)."""
    url = f"{BASE}/files?bandsize=1&sort=downloads_desc"
    return parse_search(_get(url, MAX_HTML).decode("utf-8", "replace"))["results"]


def download(file_id: str) -> bytes:
    if not isinstance(file_id, str) or not _UUID.fullmatch(file_id):
        raise ValueError("música inválida")
    if file_id not in _files:
        data = _get(f"{BASE}/downloads/files/{file_id}", MAX_FILE)
        if not data.startswith(b"MThd"):
            raise ValueError("o arquivo baixado não é um MIDI")
        if len(_files) >= 30:
            _files.pop(next(iter(_files)))
        _files[file_id] = data
    return _files[file_id]
