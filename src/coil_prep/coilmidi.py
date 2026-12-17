"""MIDIs arranjados para bobina de Tesla e drives de disquete (vozes simples, prontos para tocar).

- teslaworksumn/tesla-coil-midi (https://github.com/teslaworksumn/tesla-coil-midi): 71 MIDIs
  preparados para bobina (Thunderstruck, Beat It, Axel F...).
- coon42/Floppy-Music--midis- (https://github.com/coon42/Floppy-Music--midis-): ~280 MIDIs
  otimizados para drives de disquete, que também tocam uma nota por vez por drive.
Repositórios sem licença declarada: uso pessoal. A lista vem da árvore do repositório (1 pedido,
guardada por 1 dia) e cada arquivo é baixado do endereço "raw" do GitHub.
"""

import json
import threading
import time
import unicodedata
import urllib.parse
import urllib.request

REPOS = {
    "tesla": ("teslaworksumn/tesla-coil-midi", "master", "bobina de Tesla"),
    "floppy": ("coon42/Floppy-Music--midis-", "master", "drives de disquete"),
}
USER_AGENT = "coil-prep (uso pessoal)"
MIN_INTERVAL = 0.5
LIST_TTL = 24 * 3600.0
PAGE_SIZE = 20
MAX_QUERY = 100
MAX_FILE = 5 * 1024 * 1024

_lock = threading.Lock()
_last = 0.0
_index: tuple[float, list[dict]] = (0.0, [])


def _get(url: str, limit: int, accept: str = "*/*") -> bytes:
    global _last
    with _lock:
        wait = MIN_INTERVAL - (time.monotonic() - _last)
        if wait > 0:
            time.sleep(wait)
        _last = time.monotonic()
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    with urllib.request.urlopen(req, timeout=30) as res:
        data = res.read(limit + 1)
    if len(data) > limit:
        raise ValueError("arquivo grande demais")
    return data


def _fold(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in norm if not unicodedata.combining(c))


def index() -> list[dict]:
    """[{source, path, title, group}] de todos os MIDIs (lista guardada por 1 dia)."""
    global _index
    stamp, cached = _index
    if cached and time.monotonic() - stamp < LIST_TTL:
        return cached
    out = []
    for source, (repo, branch, label) in REPOS.items():
        url = f"https://api.github.com/repos/{repo}/git/trees/{branch}?recursive=1"
        try:
            tree = json.loads(_get(url, 8 * 1024 * 1024, "application/vnd.github+json"))
        except (OSError, ValueError):
            continue
        for t in tree.get("tree", []):
            path = t.get("path", "")
            if t.get("type") == "blob" and path.lower().endswith((".mid", ".midi")):
                title = " ".join(
                    path.rsplit("/", 1)[-1].rsplit(".", 1)[0].replace("_", " ").split()
                )
                out.append({"source": source, "path": path, "title": title, "group": label})
    out.sort(key=lambda s: (_fold(s["title"]), s["source"]))
    if out:
        _index = (time.monotonic(), out)
    return out


def search(query: str, page: int = 0) -> dict:
    query = " ".join(query.split())
    if not query or len(query) > MAX_QUERY:
        raise ValueError("digite o que buscar (até 100 caracteres)")
    if page < 0:
        raise ValueError("página inválida")
    words = _fold(query).split()
    found = [s for s in index() if all(w in _fold(f"{s['title']} {s['path']}") for w in words)]
    start = page * PAGE_SIZE
    return {
        "results": found[start : start + PAGE_SIZE],
        "total": len(found),
        "has_next": start + PAGE_SIZE < len(found),
    }


def download(source: str, path: str) -> tuple[str, bytes]:
    """(título, bytes) de um MIDI da lista."""
    song = next((s for s in index() if s["source"] == source and s["path"] == path), None)
    if song is None:
        raise ValueError("MIDI não encontrado no acervo")
    repo, branch, _ = REPOS[source]
    url = f"https://raw.githubusercontent.com/{repo}/{branch}/{urllib.parse.quote(path)}"
    return song["title"], _get(url, MAX_FILE)
