"""BiMMuDa (https://github.com/madelinehamilton/BiMMuDa): a melodia dos sucessos da Billboard.

Billboard Melodic Music Dataset: a melodia principal (uma voz, MIDI) das 5 músicas mais tocadas
de cada ano, de 1950 em diante, transcrita à mão e revisada. O app usa só o `<ano>_<pos>_full.mid`
(a música inteira) e duas tabelas de `metadata/`: a das músicas (título, artista, ano) e a das
melodias, que diz quais músicas têm melodia transcrita (rap falado não tem). O caminho do arquivo
sai do ano e da posição, sem consultar a API do GitHub.
O repositório não declara licença e as músicas têm direitos autorais: uso pessoal, um arquivo por
vez, nada copiado para o app.
"""

import csv
import io
import re
import threading
import time

from . import gitrepo

REPO = "madelinehamilton/BiMMuDa"
BRANCH = "main"
METADATA = "metadata/bimmuda_per_song_metadata.csv"
MELODIES = "metadata/bimmuda_per_melody_metadata.csv"
INDEX_TTL = 24 * 3600.0
MAX_CSV = 2 * 1024 * 1024
MAX_FILE = 1024 * 1024

_MELODY = re.compile(r"^(\d{4})_0?(\d)_", re.MULTILINE)  # "1950_01_1,chorus,..."
_lock = threading.Lock()
_index: tuple[float, list[dict]] = (0.0, [])


def index() -> list[dict]:
    """[{path, title, artist, year, position}] das músicas que têm melodia (guardado por 1 dia)."""
    global _index
    with _lock:
        stamp, cached = _index
        if cached and time.monotonic() - stamp < INDEX_TTL:
            return cached
        melodies = gitrepo.raw(REPO, BRANCH, MELODIES, MAX_CSV).decode("utf-8-sig", "replace")
        files = {
            (int(y), int(p)): f"bimmuda_dataset/{y}/{p}/{y}_{int(p):02d}_full.mid"
            for y, p in _MELODY.findall(melodies)
        }
        text = gitrepo.raw(REPO, BRANCH, METADATA, MAX_CSV).decode("utf-8-sig", "replace")
        try:
            rows = list(csv.DictReader(io.StringIO(text)))
        except csv.Error:
            raise ValueError("tabela do acervo malformada") from None
        out = []
        for row in rows:
            try:
                key = (int(row["Year"]), int(row["Position"]))
            except (KeyError, TypeError, ValueError):
                continue
            title = " ".join((row.get("Title") or "").split())
            if key not in files or not title:  # rap falado e afins: sem melodia transcrita
                continue
            out.append(
                {
                    "path": files[key],
                    "title": title,
                    "artist": " ".join((row.get("Artist") or "").split()),
                    "year": key[0],
                    "position": key[1],
                }
            )
        out.sort(key=lambda s: (-s["year"], s["position"]))
        if out:
            _index = (time.monotonic(), out)
        return out


def search(query: str, page: int = 0) -> dict:
    """Todas as palavras precisam aparecer em "título artista ano"."""
    words = gitrepo.check_query(query, page)
    found = [
        s
        for s in index()
        if all(w in gitrepo.fold(f"{s['title']} {s['artist']} {s['year']}") for w in words)
    ]
    return gitrepo.paginate(found, page)


def download(path: str) -> tuple[dict, bytes]:
    """(música, bytes do .mid) de um caminho da lista."""
    song = next((s for s in index() if s["path"] == path), None)
    if song is None:
        raise ValueError("música não encontrada no acervo")
    data = gitrepo.raw(REPO, BRANCH, path, MAX_FILE)
    if not data.startswith(b"MThd"):
        raise ValueError("o arquivo baixado não é um MIDI")
    return song, data
