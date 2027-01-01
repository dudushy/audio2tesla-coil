"""OpenScore Lieder (https://github.com/OpenScore/Lieder): ~1,4 mil canções do século XIX.

Partituras para voz e piano (Schubert, Schumann, Brahms, Fanny Hensel, Clara Schumann...)
transcritas por voluntários e dedicadas ao domínio público (CC0). A linha da voz é a melodia.
A lista vem da árvore do repositório; o `.mxl` (MusicXML compactado) é baixado só quando a pessoa
pede e convertido em .mid pelo leitor de MusicXML do app, com uma trilha por parte.
"""

import threading
import time

from . import gitrepo, importers

REPO = "OpenScore/Lieder"
BRANCH = "main"
ATTRIBUTION = "OpenScore Lieder Corpus, CC0 — https://github.com/OpenScore/Lieder"
INDEX_TTL = 24 * 3600.0
MAX_FILE = 5 * 1024 * 1024

_lock = threading.Lock()
_index: tuple[float, list[dict]] = (0.0, [])


def _words(name: str) -> str:
    return " ".join(name.replace("_", " ").split())


def index() -> list[dict]:
    """[{path, title, composer, collection}] de todas as canções (lista guardada por 1 dia)."""
    global _index
    with _lock:
        stamp, cached = _index
        if cached and time.monotonic() - stamp < INDEX_TTL:
            return cached
        out = []
        for path in gitrepo.tree(REPO, BRANCH):
            parts = path.split("/")
            if len(parts) != 5 or parts[0] != "scores" or not parts[4].lower().endswith(".mxl"):
                continue
            out.append(
                {
                    "path": path,
                    "title": _words(parts[3]),
                    "composer": _words(parts[1]),
                    "collection": _words(parts[2]),
                }
            )
        out.sort(key=lambda s: (gitrepo.fold(s["composer"]), gitrepo.fold(s["title"])))
        if out:
            _index = (time.monotonic(), out)
        return out


def search(query: str, page: int = 0) -> dict:
    """Todas as palavras precisam aparecer em "título compositor coleção"."""
    words = gitrepo.check_query(query, page)
    found = [
        s
        for s in index()
        if all(w in gitrepo.fold(f"{s['title']} {s['composer']} {s['collection']}") for w in words)
    ]
    return gitrepo.paginate(found, page) | {"attribution": ATTRIBUTION}


def download(path: str) -> tuple[dict, bytes]:
    """(canção, bytes do .mid) de um caminho da lista: baixa o .mxl e converte."""
    song = next((s for s in index() if s["path"] == path), None)
    if song is None:
        raise ValueError("canção não encontrada no acervo")
    return song, importers.convert(gitrepo.raw(REPO, BRANCH, path, MAX_FILE), ".mxl")
