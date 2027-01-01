"""Acesso a repositórios públicos do GitHub, compartilhado pelos acervos que moram lá.

A lista de arquivos vem da árvore do repositório (1 pedido à API, guardado por 1 dia; sem login o
GitHub aceita 60 pedidos por hora) e cada arquivo é baixado do endereço "raw", um por vez, só
quando a pessoa pede. Nada é copiado para o repositório nem para a imagem do app.
"""

import http.client
import json
import threading
import time
import unicodedata
import urllib.parse
import urllib.request

USER_AGENT = "coil-prep (uso pessoal)"
MIN_INTERVAL = 0.5
TREE_TTL = 24 * 3600.0
MAX_TREE = 8 * 1024 * 1024
PAGE_SIZE = 20
MAX_QUERY = 100

_lock = threading.Lock()
_last = 0.0
_trees: dict[tuple[str, str], tuple[float, list[str]]] = {}


def _get(url: str, limit: int, accept: str = "*/*") -> bytes:
    global _last
    with _lock:
        wait = MIN_INTERVAL - (time.monotonic() - _last)
        if wait > 0:
            time.sleep(wait)
        _last = time.monotonic()
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            data = res.read(limit + 1)
    except http.client.HTTPException as e:  # resposta cortada ou malformada
        raise OSError(str(e)) from None
    if len(data) > limit:
        raise ValueError("arquivo grande demais")
    return data


def fold(text: str) -> str:
    """Minúsculas e sem acento, para comparar o que foi digitado com os títulos."""
    norm = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in norm if not unicodedata.combining(c))


def load_json(data: bytes):
    """json.loads que só falha com ValueError (JSON aninhado demais também)."""
    try:
        return json.loads(data)
    except RecursionError:
        raise ValueError("resposta malformada") from None


def tree(repo: str, branch: str) -> list[str]:
    """Caminhos de todos os arquivos do repositório (lista guardada por 1 dia)."""
    key = (repo, branch)
    hit = _trees.get(key)
    if hit and time.monotonic() - hit[0] < TREE_TTL:
        return hit[1]
    url = f"https://api.github.com/repos/{repo}/git/trees/{branch}?recursive=1"
    try:
        data = load_json(_get(url, MAX_TREE, "application/vnd.github+json"))
        if not isinstance(data, dict) or not isinstance(data.get("tree"), list):
            raise ValueError("resposta malformada")  # noqa: TRY004
    except (OSError, ValueError):
        if hit:  # API fora do ar ou no limite de pedidos: a lista vencida ainda serve
            return hit[1]
        raise
    paths = [
        t["path"]
        for t in data["tree"]
        if isinstance(t, dict) and t.get("type") == "blob" and isinstance(t.get("path"), str)
    ]
    if paths:
        _trees[key] = (time.monotonic(), paths)
    return paths


def raw(repo: str, branch: str, path: str, limit: int) -> bytes:
    """Bytes de um arquivo do repositório. `path` precisa ter vindo de `tree`."""
    return _get(
        f"https://raw.githubusercontent.com/{repo}/{branch}/{urllib.parse.quote(path)}", limit
    )


def check_query(query: str, page: int) -> list[str]:
    """Palavras da busca, já sem acento; recusa busca vazia, longa demais ou página negativa."""
    query = " ".join(query.split())
    if not query or len(query) > MAX_QUERY:
        raise ValueError("digite o que buscar (até 100 caracteres)")
    if page < 0:
        raise ValueError("página inválida")
    return fold(query).split()


def paginate(found: list[dict], page: int) -> dict:
    start = page * PAGE_SIZE
    return {
        "results": found[start : start + PAGE_SIZE],
        "total": len(found),
        "has_next": start + PAGE_SIZE < len(found),
    }
