"""MIDIsite (https://www.midisite.co.uk): meta-busca que aponta para MIDIs em sites de terceiros.

Sem API nem termos; o robots.txt só bloqueia `/images/`. Os resultados não são hospedados lá: cada
um é um link para a página de outro site (BitMidi, sites de corais, igrejas...). Por isso o app só
lê a busca (10 resultados por página, com no mínimo 1 s entre pedidos) e mostra o link: a pessoa
abre a página, baixa o .mid e envia em Gerar. O app nunca baixa de sites desconhecidos.
"""

import html
import re
import threading
import time
import urllib.parse
import urllib.request

BASE = "https://www.midisite.co.uk"
USER_AGENT = "coil-prep (uso pessoal)"
MIN_INTERVAL = 1.0
TTL = 600.0
MAX_QUERY = 100
MAX_HTML = 2 * 1024 * 1024
PAGE_SIZE = 10

_ITEM = re.compile(
    r'<p><b><a href="(?P<url>https?://[^"]+)">(?P<title>[^<]+)</a></b>'
    r"<br />(?P<file>[^<]*)<br />(?P<page>[^<]*)</p>"
)
_TOTAL = re.compile(r"out of <b>(\d+)</b>")
_lock = threading.Lock()
_last = 0.0
_cache: dict[tuple[str, int], tuple[float, dict]] = {}


def _get(url: str) -> bytes:
    global _last
    with _lock:
        wait = MIN_INTERVAL - (time.monotonic() - _last)
        if wait > 0:
            time.sleep(wait)
        _last = time.monotonic()
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=30) as res:
            return res.read(MAX_HTML)


def parse_search(page_html: str, start: int = 0) -> dict:
    """[{url, title, file, host}], total de resultados e se há próxima página."""
    results = []
    for m in _ITEM.finditer(page_html):
        url = html.unescape(m["url"])
        title = " ".join(html.unescape(m["title"]).split())
        title = re.sub(r"^Download\s+", "", title)
        results.append(
            {
                "url": url,
                "title": title,
                "file": html.unescape(m["file"]).strip(),
                "host": urllib.parse.urlparse(url).hostname or "",
            }
        )
    total = _TOTAL.search(page_html)
    n = int(total[1]) if total else None
    return {"results": results, "total": n, "has_next": n is not None and start + PAGE_SIZE < n}


def search(query: str, page: int = 0) -> dict:
    query = " ".join(query.split())
    if not query or len(query) > MAX_QUERY:
        raise ValueError("digite o que buscar (até 100 caracteres)")
    if page < 0:
        raise ValueError("página inválida")
    key = (query.lower(), page)
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < TTL:
        return hit[1]
    start = page * PAGE_SIZE
    q = urllib.parse.urlencode({"mode": "search", "t": query, "m": 0, "x": PAGE_SIZE, "s": start})
    data = parse_search(_get(f"{BASE}/?{q}").decode("utf-8", "replace"), start)
    if len(_cache) >= 100:
        _cache.pop(next(iter(_cache)))
    _cache[key] = (time.monotonic(), data)
    return data
