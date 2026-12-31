"""Histórico das músicas usadas: o que foi baixado de um acervo, link, arquivo enviado ou gravação.

Fica no servidor (`data/history.json`), então aparece em qualquer aparelho. Cada entrada aponta
para o arquivo já salvo em `data/input`: gerar de novo não baixa nada outra vez. Um link só tem
arquivo local depois que o 1º job dele termina (o yt-dlp grava o WAV com o título do vídeo); até
lá, gerar de novo usa o próprio link.
"""

import hashlib
import json
import math
import re
import threading
import time
from pathlib import Path

FILE = "history.json"
MAX_ENTRIES = 200
KINDS = ("acervo", "link", "arquivo", "gravação")

_lock = threading.Lock()


def _path(data_dir: Path) -> Path:
    return data_dir / FILE


def _read(data_dir: Path) -> list[dict]:
    try:
        data = json.loads(_path(data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [e for e in data if isinstance(e, dict) and "id" in e] if isinstance(data, list) else []


def _write(data_dir: Path, entries: list[dict]) -> None:
    path = _path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)  # troca atômica: um erro no meio não corrompe o histórico


def entry_id(source: str) -> str:
    return hashlib.sha1(source.encode()).hexdigest()[:12]


def record(data_dir: Path, kind: str, source: str, title: str, origin: str = "") -> dict:
    """Registra (ou sobe para o topo) a música de `source`: caminho em data/input ou link."""
    if kind not in KINDS:
        raise ValueError(f"tipo inválido: {kind}")
    now = time.time()
    with _lock:
        entries = _read(data_dir)
        key = entry_id(source)
        old = next((e for e in entries if e["id"] == key), None)
        entry = old or {"id": key, "kind": kind, "source": source, "uses": 0}
        if not (old and old.get("local")):  # link já baixado mantém o título do vídeo
            entry["title"] = title
        entry["origin"] = origin or entry.get("origin", "")
        entry["used"] = now
        entry["uses"] = int(entry.get("uses", 0)) + 1
        entries = [entry, *(e for e in entries if e["id"] != key)][:MAX_ENTRIES]
        _write(data_dir, entries)
    return entry


def resolve_link(data_dir: Path, url: str, audio: Path) -> None:
    """O link já foi baixado: guarda o WAV local e o título do vídeo para gerar sem baixar."""
    full = audio.with_name(re.sub(r"\.[\d.]+-(fim|[\d.]+)$", "", audio.stem) + audio.suffix)
    if not full.is_file():
        return
    title = re.sub(r"\s*\[[\w-]+\]$", "", full.stem).replace("_", " ").strip()
    with _lock:
        entries = _read(data_dir)
        for e in entries:
            if e["id"] == entry_id(url):
                e["local"] = str(full)
                e["title"] = title or e["title"]
                _write(data_dir, entries)
                return


def load(data_dir: Path) -> list[dict]:
    """Entradas, da mais recente para a mais antiga, com `available` (o arquivo ainda existe)."""
    with _lock:
        entries = _read(data_dir)
    out = []
    for e in entries:
        local = e.get("local") or ("" if e["kind"] == "link" else e["source"])
        ok = (bool(local) and Path(local).is_file()) or e["kind"] == "link"
        out.append(
            {
                "id": e["id"],
                "kind": e["kind"],
                "title": e.get("title") or "música",
                "origin": e.get("origin", ""),
                "used": e.get("used", 0),
                "uses": e.get("uses", 1),
                "url": e["source"] if e["kind"] == "link" else "",
                "cached": bool(local) and Path(local).is_file(),
                "available": ok,
            }
        )
    return out


def source_of(data_dir: Path, entry: str) -> tuple[dict, str]:
    """(entrada, fonte para o pipeline): o arquivo local se existe; senão, o link."""
    with _lock:
        found = next((e for e in _read(data_dir) if e["id"] == entry), None)
    if found is None:
        raise KeyError(entry)
    local = found.get("local") or ("" if found["kind"] == "link" else found["source"])
    if local and Path(local).is_file():
        return found, local
    if found["kind"] == "link":
        return found, found["source"]
    raise ValueError("o arquivo desta música não está mais no servidor; envie ou baixe de novo")


def raw(data_dir: Path) -> list[dict]:
    """Entradas como estão no arquivo (para o backup)."""
    with _lock:
        return _read(data_dir)


def _inside(path: str, folder: Path) -> bool:
    try:
        return Path(path).resolve().is_relative_to(folder.resolve())
    except (OSError, ValueError):
        return False


def _used(value) -> float:
    """Quando foi usada (s): número finito e plausível, senão 0 (um infinito quebraria o JSON)."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return 0.0
    try:
        used = float(value)
    except OverflowError:
        return 0.0
    return used if math.isfinite(used) and 0 <= used < 1e11 else 0.0


def clean_entry(data_dir: Path, e: dict) -> dict | None:
    """Entrada de um backup, só se for segura: arquivo local só dentro de data/input.

    Sem isso, um backup editado faria o app ler qualquer arquivo do servidor ao gerar de novo.
    """
    kind, source = e.get("kind"), e.get("source")
    if kind not in KINDS or not isinstance(source, str) or not source:
        return None
    inputs = data_dir / "input"
    if kind == "link":
        if not re.match(r"https?://", source):
            return None
    elif not _inside(source, inputs):
        return None
    out = {
        "id": entry_id(source),  # refeito: o id sempre vem da fonte
        "kind": kind,
        "source": source,
        "title": str(e.get("title") or "música")[:300],
        "origin": str(e.get("origin") or "")[:300],
        "used": _used(e.get("used")),
        "uses": min(e["uses"], 10**6) if type(e.get("uses")) is int and e["uses"] > 0 else 1,
    }
    local = e.get("local")
    if isinstance(local, str) and local and _inside(local, inputs):
        out["local"] = local
    return out


def merge(data_dir: Path, entries: list[dict]) -> int:
    """Junta entradas de um backup: mesmo id fica a usada por último. Devolve quantas são novas."""
    cleaned = [c for e in entries if (c := clean_entry(data_dir, e)) is not None]
    with _lock:
        current = _read(data_dir)
        by_id = {e["id"]: e for e in current}
        added = 0
        for e in cleaned:
            old = by_id.get(e["id"])
            if old is None:
                added += 1
                by_id[e["id"]] = e
            elif e["used"] > float(old.get("used", 0)):
                if "local" not in e and old.get("local"):  # o WAV já baixado continua valendo
                    e = {**e, "local": old["local"]}
                by_id[e["id"]] = e
        if not cleaned:
            return 0
        merged = sorted(by_id.values(), key=lambda e: -float(e.get("used", 0)))[:MAX_ENTRIES]
        _write(data_dir, merged)
    return added


def remove(data_dir: Path, entry: str) -> bool:
    """Tira a entrada do histórico (o arquivo em data/input fica: outros lotes podem usá-lo)."""
    with _lock:
        entries = _read(data_dir)
        kept = [e for e in entries if e["id"] != entry]
        if len(kept) == len(entries):
            return False
        _write(data_dir, kept)
    return True
