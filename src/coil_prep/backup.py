"""Backup do que não dá para gerar de novo: avaliações, histórico e calibragem.

O /data do servidor não tem backup. Áudio baixado, stems e saídas se refazem; já as avaliações
(feedback.jsonl e as notas editadas em feedback/), o histórico (history.json) e a calibragem
(device.json) se perdem. `export` junta tudo num JSON só; `restore` devolve sem apagar nada:
- avaliações: entram só as que ainda não existem (linha idêntica conta como a mesma);
- notas editadas: entram só as de jobs que ainda não têm arquivo;
- histórico: junta pelo id e fica a entrada usada por último (até o limite do histórico);
- calibragem: volta só se o aparelho ainda não tem uma (a atual nunca é trocada).

Nada é gravado antes de o arquivo inteiro ser validado.
"""

import json
import math
import re
import time
from pathlib import Path

from . import __version__, feedback, history
from .profile import COIL_HIGH, COIL_LOW, Profile, load_profile, save_profile

FORMAT = "coil-prep-backup"
VERSION = 1
DEVICE = "device.json"
NOTES_DIR = "feedback"
MAX_BYTES = 200 * 2**20  # bem acima de anos de uso (as notas editadas são a maior parte)
NOT_BACKUP = (
    'Este arquivo não é um backup do coil-prep. Escolha o .json baixado em "Baixar backup".'
)
JOB_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


class BackupError(ValueError):
    """Arquivo que não é um backup válido (a mensagem vai para a tela)."""


def export(data_dir: Path) -> dict:
    """Tudo o que entra no backup, como um objeto JSON."""
    notes = {}
    folder = data_dir / NOTES_DIR
    if folder.is_dir():
        for path in sorted(folder.glob("*.json")):
            try:
                notes[path.stem] = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue  # arquivo corrompido não pode impedir o backup do resto
    try:
        device = load_profile(data_dir / DEVICE)
    except ValueError:
        device = None
    return {
        "format": FORMAT,
        "version": VERSION,
        "app_version": __version__,
        "exported": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "feedback": feedback.load(data_dir),
        "feedback_notes": notes,
        "history": history.raw(data_dir),
        "device": _device_dict(device),
    }


def _device_dict(p: Profile | None) -> dict | None:
    if p is None:
        return None
    return {"min_hz": p.min_hz, "max_hz": p.max_hz, "name": p.name, "notes": list(p.notes)}


# campos de texto das avaliações (ver feedback.record nas rotas): outro tipo quebraria a sugestão
# de parte e o aprendizado ao ler o arquivo, e o erro só sairia editando o /data à mão
TEXT_FIELDS = ("ts", "kind", "stem", "arm", "source", "job_id", "tag", "method", "separator",
               "batch", "notes_file", "picked")  # fmt: skip
MAX_DEPTH = 20


def _plain(value, depth: int = 0) -> None:
    """Só JSON gravável e relido sem erro: números finitos e texto que vira UTF-8."""
    if depth > MAX_DEPTH:
        raise ValueError("aninhado demais")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("número infinito")
    if isinstance(value, str):
        value.encode("utf-8")  # recusa metade de um par substituto (\ud800)
    elif isinstance(value, dict):
        for k, v in value.items():
            _plain(k, depth + 1)
            _plain(v, depth + 1)
    elif isinstance(value, list):
        for v in value:
            _plain(v, depth + 1)


def _metrics(m) -> None:
    if m is None:
        return
    if not isinstance(m, dict):
        raise TypeError("medidas")
    for v in m.values():
        if v is None:
            continue
        # o aprendizado converte cada medida em float: texto ou número gigante quebraria
        if not isinstance(v, int | float) or not math.isfinite(float(v)):
            raise ValueError("medida")


def _side(s) -> None:
    """Lado de uma comparação (vencedora ou outra): braço e medidas."""
    if not isinstance(s, dict):
        raise TypeError("comparação")
    if s.get("arm") is not None and not isinstance(s["arm"], str):
        raise ValueError("braço")
    _metrics(s.get("metrics"))


def _check_rating(e) -> None:
    if not isinstance(e, dict):
        raise TypeError("avaliação")
    _plain(e)
    for k in TEXT_FIELDS:
        if e.get(k) is not None and not isinstance(e[k], str):
            raise ValueError(k)
    if "rating" in e and (isinstance(e["rating"], bool) or e["rating"] not in (1, -1, None)):
        raise ValueError("nota")
    _metrics(e.get("metrics"))
    if e.get("winner") is not None:
        _side(e["winner"])
    others = e.get("others")
    if others is not None:
        if not isinstance(others, list):
            raise ValueError("outras")
        for o in others:
            _side(o)


def _profile(device) -> Profile:
    """Calibragem com as mesmas regras de PUT /api/profile."""
    min_hz, max_hz = float(device["min_hz"]), float(device["max_hz"])
    notes = tuple(int(n) for n in device.get("notes", ()))
    if not (math.isfinite(min_hz) and math.isfinite(max_hz)) or max_hz < 2 * min_hz:
        raise ValueError("faixa")
    if any(n < COIL_LOW or n > COIL_HIGH for n in notes):
        raise ValueError("notas")
    name = device.get("name", "plasma-speaker")
    if not isinstance(name, str):
        raise TypeError("nome")
    return Profile(min_hz, max_hz, name, notes)


def parse(raw: bytes, data_dir: Path) -> dict:
    """Valida e limpa o arquivo inteiro; devolve os dados prontos para `restore`.

    Tudo o que pode falhar acontece aqui, antes de gravar qualquer coisa.
    """
    if len(raw) > MAX_BYTES:
        raise BackupError("Arquivo grande demais para ser um backup do coil-prep.")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise BackupError(NOT_BACKUP) from None
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise BackupError(NOT_BACKUP)
    if not isinstance(data.get("version"), int) or data["version"] > VERSION:
        raise BackupError("Backup de uma versão mais nova do app: atualize o app antes.")
    entries = data.get("feedback", [])
    notes = data.get("feedback_notes", {})
    past = data.get("history", [])
    device = data.get("device")
    try:
        if not isinstance(entries, list):
            raise TypeError
        for e in entries:
            _check_rating(e)
    except (ValueError, TypeError, OverflowError, UnicodeEncodeError):
        raise BackupError("Backup inválido: avaliações com formato errado.") from None
    try:
        if not isinstance(notes, dict):
            raise TypeError
        for k, v in notes.items():
            if not (isinstance(v, dict) and JOB_ID.fullmatch(k)):
                raise ValueError
            _plain(v)
    except (ValueError, TypeError, UnicodeEncodeError):
        raise BackupError("Backup inválido: notas editadas com formato errado.") from None
    try:
        if not isinstance(past, list) or not all(isinstance(e, dict) for e in past):
            raise ValueError
        cleaned = [c for e in past if (c := history.clean_entry(data_dir, e)) is not None]
        for c in cleaned:
            _plain(c)
    except (ValueError, TypeError, OverflowError, UnicodeEncodeError):
        raise BackupError("Backup inválido: histórico com formato errado.") from None
    profile = None
    if device is not None:
        try:
            profile = _profile(device)
        except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
            raise BackupError("Backup inválido: calibragem com formato errado.") from None
    return {"feedback": entries, "feedback_notes": notes, "history": cleaned, "device": profile}


def restore(data_dir: Path, raw: bytes) -> dict:
    """Junta o backup aos dados atuais. Devolve quanto entrou de cada coisa."""
    data = parse(raw, data_dir)
    added_feedback = feedback.merge(data_dir, data["feedback"])
    folder = data_dir / NOTES_DIR
    added_notes = 0
    for job_id, content in data["feedback_notes"].items():
        path = folder / f"{job_id}.json"
        if path.exists():
            continue
        folder.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)  # sem arquivo pela metade que depois "já existe"
        added_notes += 1
    added_history = history.merge(data_dir, data["history"])
    device = "none"
    if data["device"] is not None:
        if (data_dir / DEVICE).exists():
            device = "kept"
        else:
            save_profile(data["device"], data_dir / DEVICE)
            device = "restored"
    return {
        "feedback": added_feedback,
        "ratings": feedback.count_ratings(feedback.load(data_dir)),
        "feedback_notes": added_notes,
        "history": added_history,
        "device": device,
    }
