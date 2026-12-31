import json

import pytest
from fastapi.testclient import TestClient

from coil_prep import backup, feedback, history
from coil_prep.profile import Profile, load_profile, save_profile
from coil_prep.web.app import create_app


@pytest.fixture
def filled(tmp_path):
    """Pasta de dados com avaliações, notas editadas, histórico e calibragem."""
    data = tmp_path / "data"
    (data / "input").mkdir(parents=True)
    song = data / "input" / "song-1234.wav"
    song.write_bytes(b"RIFF")
    feedback.record(data, {"kind": "rating", "rating": 1, "arm": "melody"})
    feedback.record(data, {"kind": "rating", "rating": -1, "arm": "exact"})
    (data / "feedback").mkdir()
    (data / "feedback" / "job1.json").write_text('{"job_id": "job1"}', encoding="utf-8")
    history.record(data, "arquivo", str(song), "Song")
    history.record(data, "link", "https://example.com/v", "Video")
    save_profile(Profile(100, 800, notes=(45, 57)), data / "device.json")
    return data


def raw(data) -> bytes:
    return json.dumps(backup.export(data)).encode()


def test_restore_on_empty_data_brings_everything_back(filled, tmp_path):
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    (fresh / "input").symlink_to(filled / "input")  # mesmo servidor: os arquivos continuam lá
    summary = backup.restore(fresh, raw(filled))
    assert summary == {
        "feedback": 2,
        "ratings": 2,
        "feedback_notes": 1,
        "history": 2,
        "device": "restored",
    }
    assert feedback.load(fresh) == feedback.load(filled)
    assert (fresh / "feedback" / "job1.json").read_text() == '{"job_id": "job1"}'
    assert {e["title"] for e in history.load(fresh)} == {"Song", "Video"}
    assert load_profile(fresh / "device.json") == load_profile(filled / "device.json")


def test_restore_twice_adds_nothing_and_keeps_current_calibration(filled):
    before = feedback.load(filled)
    save_profile(Profile(200, 900), filled / "device.json")
    summary = backup.restore(filled, raw(filled))
    assert summary["feedback"] == summary["feedback_notes"] == summary["history"] == 0
    assert summary["device"] == "kept"
    assert feedback.load(filled) == before
    assert load_profile(filled / "device.json").min_hz == 200


def test_restore_merges_new_ratings_in_time_order(filled, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    feedback.merge(other, [{"ts": "2000-01-01T00:00:00", "kind": "rating", "rating": 1}])
    assert backup.restore(filled, raw(other))["feedback"] == 1
    assert feedback.load(filled)[0]["ts"] == "2000-01-01T00:00:00"
    assert feedback.count_ratings(feedback.load(filled)) == 3


@pytest.mark.parametrize(
    "content, message",
    [
        (b"\xff\xfe", "JSON"),
        (b"[]", "não é um backup"),
        (b'{"format": "outro"}', "não é um backup"),
        (b'{"format": "coil-prep-backup", "version": 99}', "mais nova"),
        (b'{"format": "coil-prep-backup", "version": 1, "feedback": {}}', "avaliações"),
        (b'{"format": "coil-prep-backup", "version": 1, "history": [1]}', "histórico"),
        (
            b'{"format": "coil-prep-backup", "version": 1, "feedback_notes": {"../x": {}}}',
            "notas",
        ),
        (b'{"format": "coil-prep-backup", "version": 1, "device": {"min_hz": 9}}', "calibragem"),
        (
            b'{"format": "coil-prep-backup", "version": 1, "device": {"min_hz": 9, "max_hz": 1}}',
            "calibragem",
        ),
    ],
)
def test_invalid_files_are_rejected_without_writing(tmp_path, content, message):
    data = tmp_path / "data"
    data.mkdir()
    with pytest.raises(backup.BackupError, match=message):
        backup.restore(data, content)
    assert list(data.iterdir()) == []


def test_history_entries_pointing_outside_input_are_dropped(tmp_path):
    data = tmp_path / "data"
    (data / "input").mkdir(parents=True)
    content = {
        "format": "coil-prep-backup",
        "version": 1,
        "history": [
            {"id": "x", "kind": "arquivo", "source": "/etc/passwd", "title": "a"},
            {"id": "y", "kind": "arquivo", "source": str(data / "input" / ".." / ".." / "z")},
            {"id": "z", "kind": "link", "source": "file:///etc/passwd"},
            {"id": "w", "kind": "link", "source": "https://example.com/a", "local": "/etc/passwd"},
        ],
    }
    assert backup.restore(data, json.dumps(content).encode())["history"] == 1
    (entry,) = history.raw(data)
    assert entry["source"] == "https://example.com/a" and "local" not in entry


def test_history_merge_keeps_downloaded_file_when_backup_entry_is_newer(filled):
    url = "https://example.com/v"
    local = filled / "input" / "video.wav"
    local.write_bytes(b"RIFF")
    entries = history.raw(filled)
    for e in entries:
        if e["source"] == url:
            e["local"] = str(local)
    history._write(filled, entries)
    newer = {"id": "?", "kind": "link", "source": url, "title": "Novo", "used": 9e12}
    assert history.merge(filled, [newer]) == 0
    (entry,) = [e for e in history.raw(filled) if e["source"] == url]
    assert entry["title"] == "Novo" and entry["local"] == str(local)


def test_backup_endpoints_round_trip(filled, tmp_path, static_dir):
    client = TestClient(create_app(filled, static=static_dir))
    r = client.get("/api/backup")
    assert r.status_code == 200
    assert r.headers["content-disposition"].startswith('attachment; filename="coil-prep-backup-')
    assert r.json()["format"] == "coil-prep-backup"
    fresh = TestClient(create_app(tmp_path / "fresh", static=static_dir))
    up = fresh.post("/api/backup", files={"file": ("b.json", r.content, "application/json")})
    assert up.status_code == 200 and up.json()["ratings"] == 2
    assert fresh.get("/api/state").json()["ratings"] == 2
    bad = fresh.post("/api/backup", files={"file": ("b.json", b"oi", "application/json")})
    assert bad.status_code == 422 and "backup" in bad.json()["detail"]


@pytest.fixture
def static_dir(tmp_path):
    folder = tmp_path / "static"
    folder.mkdir()
    (folder / "index.html").write_text("<title>coil-prep</title>")
    return folder
