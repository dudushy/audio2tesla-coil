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
import re
import time
from pathlib import Path

from . import __version__, feedback, history
from .profile import Profile, load_profile, save_profile

FORMAT = "coil-prep-backup"
VERSION = 1
DEVICE = "device.json"
NOTES_DIR = "feedback"
MAX_BYTES = 50 * 2**20  # bem acima de anos de uso; recusa arquivo errado antes de ler tudo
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


def parse(raw: bytes) -> dict:
    """Valida o arquivo inteiro e devolve os dados prontos para `restore`."""
    if len(raw) > MAX_BYTES:
        raise BackupError("arquivo grande demais para ser um backup do coil-prep")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise BackupError("o arquivo não é um backup do coil-prep (JSON inválido)") from None
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise BackupError("o arquivo não é um backup do coil-prep")
    if not isinstance(data.get("version"), int) or data["version"] > VERSION:
        raise BackupError("backup de uma versão mais nova do app: atualize o app antes")
    entries = data.get("feedback", [])
    notes = data.get("feedback_notes", {})
    past = data.get("history", [])
    device = data.get("device")
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        raise BackupError("backup inválido: avaliações com formato errado")
    if not isinstance(notes, dict) or not all(
        isinstance(v, dict) and JOB_ID.fullmatch(str(k)) for k, v in notes.items()
    ):
        raise BackupError("backup inválido: notas editadas com formato errado")
    if not isinstance(past, list) or not all(isinstance(e, dict) and "id" in e for e in past):
        raise BackupError("backup inválido: histórico com formato errado")
    profile = None
    if device is not None:
        try:
            profile = Profile(
                float(device["min_hz"]),
                float(device["max_hz"]),
                str(device.get("name", "plasma-speaker")),
                tuple(int(n) for n in device.get("notes", ())),
            )
        except (KeyError, TypeError, ValueError):
            raise BackupError("backup inválido: calibragem com formato errado") from None
    return {"feedback": entries, "feedback_notes": notes, "history": past, "device": profile}


def restore(data_dir: Path, raw: bytes) -> dict:
    """Junta o backup aos dados atuais. Devolve quanto entrou de cada coisa."""
    data = parse(raw)
    added_feedback = feedback.merge(data_dir, data["feedback"])
    folder = data_dir / NOTES_DIR
    added_notes = 0
    for job_id, content in data["feedback_notes"].items():
        path = folder / f"{job_id}.json"
        if path.exists():
            continue
        folder.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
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
