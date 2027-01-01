"""Músicas para buzzer de Arduino: melodias de uma voz, escritas para o mesmo tipo de som da bobina.

- robsoncouto/arduino-songs (https://github.com/robsoncouto/arduino-songs): ~40 temas de filmes,
  jogos e clássicos (Star Wars, Zelda, Tetris, Asa Branca, Pulo da Gaita). Sem licença declarada;
  o autor pede só o crédito: uso pessoal.
- hibit-dev/buzzer (https://github.com/hibit-dev/buzzer): ~55 músicas, licença MIT, com pop
  recente além de filmes e jogos.
As composições têm direitos autorais. A lista vem da árvore de cada repositório e o `.ino` é
baixado só quando a pessoa pede; `tonetext` lê as notas e o app gera o .mid.
"""

import re
import threading
import time

from . import gitrepo, tonetext
from .notation import to_midi

REPOS = {
    "robsoncouto": ("robsoncouto/arduino-songs", "master", "arduino-songs"),
    "hibit": ("hibit-dev/buzzer", "master", "hibit-dev/buzzer"),
}
INDEX_TTL = 24 * 3600.0
MAX_FILE = 512 * 1024
SKIP = {"buzzer"}  # esqueleto de exemplo do hibit, sem música
# pastas do robsoncouto com o nome todo junto: o título escrito no README dele
TITLES = {
    "asabranca": "Asa Branca (Luiz Gonzaga)",
    "babyelephantwalk": "Baby Elephant Walk",
    "bloodytears": "Bloody Tears (Castlevania II)",
    "brahmslullaby": "Brahms' Lullaby",
    "cannonind": "Canon in D (Pachelbel)",
    "cantinaband": "Cantina Band (Star Wars)",
    "furelise": "Für Elise (Beethoven)",
    "gameofthrones": "Game of Thrones",
    "greenhill": "Green Hill Zone (Sonic the Hedgehog)",
    "happybirthday": "Happy Birthday",
    "harrypotter": "Hedwig's Theme (Harry Potter)",
    "imperialmarch": "Imperial March (Star Wars)",
    "jigglypuffsong": "Jigglypuff's Song (Pokémon)",
    "keyboardcat": "Keyboard Cat",
    "merrychristmas": "We Wish You a Merry Christmas",
    "miichannel": "Mii Channel Theme",
    "minuetg": "Minuet in G (Petzold)",
    "nevergonnagiveyouup": "Never Gonna Give You Up (Rick Astley)",
    "odetojoy": "Ode to Joy (Beethoven)",
    "pinkpanther": "Pink Panther Theme",
    "princeigor": "Prince Igor (Borodin)",
    "professorlayton": "Professor Layton's Theme",
    "pulodagaita": "Pulo da Gaita (O Auto da Compadecida)",
    "silentnight": "Silent Night",
    "songofstorms": "Song of Storms (Zelda: Ocarina of Time)",
    "starwars": "Star Wars Theme",
    "startrekintro": "Star Trek Intro",
    "supermariobros": "Super Mario Bros. Overworld Theme",
    "takeonme": "Take On Me (A-ha)",
    "thegodfather": "The Godfather Theme",
    "thelick": "The Lick",
    "thelionsleepstonight": "The Lion Sleeps Tonight",
    "vampirekiller": "Vampire Killer (Castlevania)",
    "zeldaslullaby": "Zelda's Lullaby (Ocarina of Time)",
    "zeldatheme": "The Legend of Zelda Theme",
}
GROUPS = {"games": "jogos", "movies": "filmes e séries", "songs": "músicas", "other": "outras"}

_lock = threading.Lock()
_index: tuple[float, list[dict]] = (0.0, [])
_INO = re.compile(r"(?:[\w.-]+/)*([\w.-]+)/\1\.ino")


def _title(folder: str) -> str:
    return (
        TITLES.get(folder) or " ".join(folder.replace("_", " ").replace("-", " ").split()).title()
    )


def index() -> list[dict]:
    """[{source, path, title, group}] de todas as músicas (lista guardada por 1 dia)."""
    global _index
    with _lock:
        stamp, cached = _index
        if cached and time.monotonic() - stamp < INDEX_TTL:
            return cached
        out = []
        failed: Exception | None = None
        for source, (repo, branch, label) in REPOS.items():
            try:
                paths = gitrepo.tree(repo, branch)
            except (OSError, ValueError) as e:
                failed = e  # um repositório fora do ar não derruba o outro
                continue
            for path in paths:
                m = _INO.fullmatch(path)
                if not m or m[1] in SKIP:
                    continue
                kind = GROUPS.get(path.split("/")[1]) if path.count("/") >= 3 else None
                out.append(
                    {
                        "source": source,
                        "path": path,
                        "title": _title(m[1]),
                        "group": f"{label} · {kind}" if kind else label,
                    }
                )
        out.sort(key=lambda s: (gitrepo.fold(s["title"]), s["source"]))
        if not out and failed is not None:  # nenhum respondeu: a busca mostra a fonte fora do ar
            raise failed
        if out and failed is None:  # lista pela metade não fica guardada por 1 dia
            _index = (time.monotonic(), out)
        return out


def search(query: str, page: int = 0) -> dict:
    words = gitrepo.check_query(query, page)
    found = [
        s for s in index() if all(w in gitrepo.fold(f"{s['title']} {s['path']}") for w in words)
    ]
    return gitrepo.paginate(found, page)


def download(source: str, path: str) -> tuple[str, bytes]:
    """(título, bytes do .mid) de uma música da lista: baixa o .ino e converte."""
    song = next((s for s in index() if s["source"] == source and s["path"] == path), None)
    if song is None:
        raise ValueError("música não encontrada no acervo")
    repo, branch, _ = REPOS[source]
    text = gitrepo.raw(repo, branch, path, MAX_FILE).decode("utf-8", "replace")
    return song["title"], to_midi(tonetext.parse_arduino(text))
