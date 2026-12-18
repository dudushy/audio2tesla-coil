"""Midis101 (https://www.midis101.com): busca em ~92 mil MIDIs de pop, rock, TV e jogos.

O robots.txt só fecha /wp-admin/ e /admin/, e o site não tem termos de uso nem API. A busca é uma
página HTML (/search/<texto>/pg-N) e cada arquivo sai de /download/<id-nome>. O app só lê a busca e
baixa UM arquivo quando a pessoa pede, com no mínimo 1 s entre pedidos. Os MIDIs são versões de
obras com direitos autorais: uso pessoal.
"""

import html
import re
import threading
import time
import urllib.parse
import urllib.request

BASE = "https://www.midis101.com"
USER_AGENT = "coil-prep (uso pessoal)"
MIN_INTERVAL = 1.0
TTL = 600.0
MAX_QUERY = 100
MAX_HTML = 2 * 1024 * 1024
MAX_FILE = 5 * 1024 * 1024

_ITEM = re.compile(r'<a href="/free-midi/(?P<slug>\d+-[\w-]+)">(?P<name>[^<]+)</a>')
_TOP = re.compile(
    r'<a href="/free-midi/(?P<slug>\d+-[\w-]+)">(?P<name>[^<]+)</a>\s*</p>\s*'
    r'<p class="info">[^<]*?Downloaded (?P<n>\d+) times'
)
_NEXT = re.compile(r'href="/search/[^"]*/pg-(\d+)"')
_SLUG = re.compile(r"\d+-[\w-]+")
_lock = threading.Lock()
_last = 0.0
_cache: dict[tuple[str, int], tuple[float, dict]] = {}


def _get(url: str, limit: int) -> bytes:
    global _last
    with _lock:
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


def parse_search(page_html: str, page: int) -> dict:
    """[{slug, title}] e se há próxima página (as páginas começam em 1 no site)."""
    results, seen = [], set()
    for m in _ITEM.finditer(page_html):
        if m["slug"] in seen:
            continue
        seen.add(m["slug"])
        title = " ".join(html.unescape(m["name"]).replace("_", " ").split())
        results.append({"slug": m["slug"], "title": title})
    pages = [int(n) for n in _NEXT.findall(page_html)]
    return {"results": results, "has_next": bool(pages) and max(pages) > page + 1}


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
    url = f"{BASE}/search/{urllib.parse.quote(query)}/pg-{page + 1}"
    data = parse_search(_get(url, MAX_HTML).decode("utf-8", "replace"), page)
    if len(_cache) > 200:
        _cache.clear()
    _cache[key] = (time.monotonic(), data)
    return data


def parse_popular(page_html: str) -> list[dict]:
    """Bloco "Top Downloads (this week)" da página inicial: [{slug, title, downloads}]."""
    start = page_html.find("topdownloads")
    if start < 0:
        return []
    out, seen = [], set()
    for m in _TOP.finditer(page_html, start):
        if m["slug"] not in seen:
            seen.add(m["slug"])
            title = " ".join(html.unescape(m["name"]).replace("_", " ").split())
            out.append({"slug": m["slug"], "title": title, "downloads": int(m["n"])})
    return out


def popular() -> list[dict]:
    """Os mais baixados da semana no site (a página inicial; um pedido só)."""
    return parse_popular(_get(BASE + "/", MAX_HTML).decode("utf-8", "replace"))


def download(slug: str) -> bytes:
    """Bytes do .mid `slug` ("91158-dancing-queen"); confere que é MIDI de verdade."""
    if not _SLUG.fullmatch(slug):
        raise ValueError("identificador inválido")
    data = _get(f"{BASE}/download/{slug}", MAX_FILE)
    if not data.startswith(b"MThd"):
        raise ValueError("o site não devolveu um arquivo MIDI")
    return data
