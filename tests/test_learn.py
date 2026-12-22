import json
import time
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from coil_prep import learn, worker
from coil_prep.pipeline import Result
from coil_prep.web import app as web
from coil_prep.web.app import create_app
from coil_prep.web.jobs import JobManager

GOOD = {"grade": 0.8, "overlap": 0.05, "median_note_ms": 180, "out_of_range": 0.0, "moved": 0.0,
        "segments": 120, "lead_voice": True, "has_bpm": True}  # fmt: skip
BAD = {**GOOD, "grade": 0.3, "overlap": 0.4, "median_note_ms": 60}


def rating(arm: str, good: bool, metrics: dict | None = None) -> dict:
    m = metrics or (GOOD if good else BAD)
    return {"kind": "rating", "arm": arm, "metrics": m, "rating": 1 if good else -1}


def test_arm_names():
    assert learn.arm_of("audio", "vocals", "exact") == "audio:vocals/exact"
    assert learn.arm_of("notes", "mix", "melody", part=-1) == "notes:mix/melody/all"
    assert learn.arm_of("audio", "vocals", "melody", "roformer") == "audio:vocals/melody/roformer"
    assert learn.arm_of("audio", "mix", "melody", "roformer") == "audio:mix/melody"
    assert learn.split_arm("audio:vocals/exact") == ("vocals", "exact")


def test_ratings_teach_which_form_pleases():
    # mesmas medidas: a diferença só pode vir da forma de conversão
    entries = [rating("audio:vocals/exact", True, GOOD) for _ in range(6)]
    entries += [rating("audio:mix/auto", False, GOOD) for _ in range(6)]
    model = learn.fit(entries)
    assert model.ready and model.labels == 12
    assert model.prob("audio:vocals/exact") > 0.6
    assert model.prob("audio:mix/auto") < 0.4


def test_ratings_teach_which_measures_please():
    entries = [rating("audio:mix/auto", True, GOOD), rating("audio:mix/auto", False, BAD)] * 6
    model = learn.fit(entries)
    assert model.prob("audio:mix/auto", GOOD) > 0.7
    assert model.prob("audio:mix/auto", BAD) < 0.3


def test_comparisons_count_as_wins():
    entry = {
        "kind": "compare",
        "winner": {"arm": "audio:other/melody", "metrics": GOOD},
        "others": [{"arm": "audio:mix/auto", "metrics": GOOD}, {"arm": "audio:mix/noteblock"}],
    }
    model = learn.fit([entry] * 5)
    assert model.labels == 10 and model.arm_counts["audio:other/melody"] == 10
    assert model.prob("audio:other/melody") > model.prob("audio:mix/auto")
    assert model.prob("audio:other/melody") > model.prob("audio:mix/noteblock")


def test_old_and_partial_entries_are_ignored_or_filled():
    assert learn.fit([{"kind": "rating", "stem": "other", "rating": 1}]) is None  # sem "arm"
    model = learn.fit([rating("audio:mix/auto", True, {"grade": None})] * 3)
    assert np.isfinite(model.weights).all()  # coluna sem nenhuma medida não vira NaN
    assert not model.ready


def test_choose_needs_enough_ratings_and_a_clear_win():
    default = "audio:mix/auto"
    few = learn.fit(
        [rating("audio:vocals/exact", True, GOOD)] * 4 + [rating(default, False, GOOD)] * 4
    )
    assert learn.choose(few, ["audio:vocals/exact", default], default) is None  # poucas
    many = learn.fit(
        [rating("audio:vocals/exact", True, GOOD)] * 8 + [rating(default, False, GOOD)] * 8
    )
    assert learn.choose(many, ["audio:vocals/exact", default], default) == "audio:vocals/exact"
    tie = learn.fit(
        [rating("audio:vocals/exact", True, GOOD)] * 8 + [rating(default, True, GOOD)] * 8
    )
    assert learn.choose(tie, ["audio:vocals/exact", default], default) is None  # sem vantagem
    assert learn.choose(None, [default], default) is None


def test_model_follows_the_feedback_file(tmp_path):
    assert learn.model_for(tmp_path) is None
    path = tmp_path / "feedback.jsonl"
    path.write_text(json.dumps(rating("audio:mix/auto", True)) + "\n", encoding="utf-8")
    first = learn.model_for(tmp_path)
    assert first.labels == 1 and learn.model_for(tmp_path) is first  # sem mudança: mesmo modelo
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rating("audio:mix/auto", False)) + "\n")
    assert learn.model_for(tmp_path).labels == 2


def fake_result(data: Path, name: str, grade: float) -> Result:
    from coil_prep import notes as notes_mod

    wav = data / f"{name}.wav"
    wav.write_bytes(b"")
    notes_mod.save(data / f"{name}.json", 100, 800, [], [])
    return Result(wav=wav, notes_file=data / f"{name}.json", original=None, stem="mix",
                  min_hz=100, max_hz=800, notes=50, segments=40, overlap=0.1, shift=0,
                  out_of_range=0.0, median_note_ms=150, moved=0.0, peak_db=-8, clipped=False,
                  grade=grade)  # fmt: skip


def wait_done(c, batch_id, count):
    for _ in range(200):
        b = c.get(f"/api/batches/{batch_id}").json()
        if sum(j["status"] == "done" for j in b["jobs"]) == count:
            return b
        time.sleep(0.02)
    raise AssertionError("o lote não terminou")


def test_best_of_batch_is_recorded_once(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "can_separate", lambda: False)
    data = tmp_path / "data"
    n = iter(range(100))

    def fake(source, data_dir, profile, stem, progress=None, **kw):
        return fake_result(data_dir, f"r{next(n)}", 0.5)

    c = TestClient(create_app(data, JobManager(data, fake)))
    batch = c.post("/api/batches", data={"url": "https://a/b", "stems": "mix", "methods": "smart"})
    bid = batch.json()["id"]
    b = wait_done(c, bid, len(web.SMART_LITE))
    assert b["picked"] is None and b["learned"] == {}
    winner = b["jobs"][1]["id"]
    assert c.post(f"/api/batches/{bid}/best", json={"job_id": "x"}).status_code == 422
    r = c.post(f"/api/batches/{bid}/best", json={"job_id": winner})
    assert r.status_code == 200 and r.json()["compared"] == len(web.SMART_LITE) - 1
    assert c.post(f"/api/batches/{bid}/best", json={"job_id": winner}).status_code == 409
    assert c.get(f"/api/batches/{bid}").json()["picked"] == winner
    entry = json.loads((data / "feedback.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert entry["kind"] == "compare" and entry["winner"]["arm"] == "audio:mix/exact"
    assert entry["winner"]["metrics"]["grade"] == 0.5 and len(entry["others"]) == 2

    # 👍 também grava a forma e as medidas; com dados suficientes o lote mostra a chance de 👍
    other = b["jobs"][0]["id"]
    assert c.post(f"/api/jobs/{other}/feedback", json={"rating": -1, "tag": "picotado"}).is_success
    rated = json.loads((data / "feedback.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert rated["arm"] == "audio:mix/melody" and rated["metrics"]["segments"] == 40
    state = c.get("/api/state").json()["learning"]
    assert state == {"labels": 3, "needed": learn.MIN_LABELS}


def test_auto_switches_to_the_learned_form(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "can_separate", lambda: True)
    data = tmp_path / "data"
    data.mkdir()
    lines = [rating("audio:vocals/exact", True, GOOD)] * 8 + [
        rating("audio:mix/auto", False, GOOD)
    ] * 8
    (data / "feedback.jsonl").write_text("".join(json.dumps(e) + "\n" for e in lines), "utf-8")

    def fake(source, data_dir, profile, stem, progress=None, **kw):
        raise ValueError("sem áudio de verdade")

    c = TestClient(create_app(data, JobManager(data, fake)))
    job = c.post("/api/batches", data={"url": "https://a/b", "stems": "mix", "methods": "auto"})
    (made,) = job.json()["jobs"]
    assert made["variant"] == "aprendido · vocals · afinação exata" and made["stem"] == "vocals"
    # o Personalizado e o Inteligente não mudam
    smart = c.post("/api/batches", data={"url": "https://a/b", "stems": "mix", "methods": "smart"})
    assert len(smart.json()["jobs"]) == len(web.SMART_AUDIO)


def tone(path: Path) -> None:
    import wave

    rate = 22050
    t = np.arange(rate * 2) / rate
    y = (0.4 * np.sign(np.sin(2 * np.pi * 330 * t)) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(y.tobytes())


class Recorder:
    def __init__(self):
        self.calls = []

    def __call__(self, message):
        self.calls.append(("msg", message))

    def set_plan(self, keys):
        self.calls.append(("plan", keys))

    def begin(self, key, message):
        self.calls.append(("begin", key))


def test_worker_runs_the_pipeline_in_another_process(tmp_path):
    tone(tmp_path / "tom.wav")
    progress = Recorder()
    result = worker.run(str(tmp_path / "tom.wav"), tmp_path, None, "mix", progress,
                        method="noteblock")  # fmt: skip
    assert isinstance(result, Result) and result.wav.exists() and result.notes > 0
    assert ("begin", "render") in progress.calls  # o andamento chega do filho
    assert any(kind == "plan" for kind, _ in progress.calls)


def test_worker_returns_the_pipeline_error(tmp_path):
    with pytest.raises(Exception) as err:
        worker.run(str(tmp_path / "nao-existe.wav"), tmp_path, None, "mix", method="noteblock")
    assert "nao-existe" in str(err.value) or "não" in str(err.value)
