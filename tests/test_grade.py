"""Nota comum entre as formas de conversão e o lote inteligente."""

import time

import numpy as np
import pytest
from conftest import sine, write_wav
from fastapi.testclient import TestClient

from coil_prep import grade, pipeline
from coil_prep.web import app as web
from coil_prep.web.app import batch_plan, create_app
from coil_prep.web.jobs import JobManager

MELODY = [(0.0, 1.0, (69,)), (1.0, 2.0, (72,)), (2.5, 3.0, (64,))]


def test_score_is_the_time_on_the_right_note_or_in_silence():
    ref = grade.reference_notes(MELODY)
    assert grade.score(ref, MELODY) == pytest.approx(1.0)
    assert grade.score(ref, [(0.0, 3.0, (69 + 12,))]) < 0.5  # oitava não importa; notas sim
    octave = [(a, b, (p[0] - 12,)) for a, b, p in MELODY]
    assert grade.score(ref, octave) == pytest.approx(1.0)
    silent = grade.score(ref, [])
    assert silent == pytest.approx(0.5 / 3, abs=0.02)  # só acerta a pausa de 0,5 s
    assert grade.score(ref, MELODY[:2]) > silent


def test_salience_finds_the_note_with_its_harmonics():
    tone = sum(sine(220 * h, 1.0, 0.5 / h) for h in range(1, 6))
    pcs, active = grade.salience(np.concatenate([tone, np.zeros(22050)]))
    assert active[:30].all() and not active[-10:].any()
    assert np.bincount(pcs[active], minlength=12).argmax() == 9  # lá


def test_pipeline_grades_against_the_mix_without_demucs(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "can_separate", lambda: False)
    song = np.concatenate([sine(440, 0.6, 0.5), sine(523.25, 0.6, 0.5), sine(659.26, 0.6, 0.5)])
    write_wav(tmp_path / "a.wav", song)
    graded = pipeline.process(str(tmp_path / "a.wav"), tmp_path / "w", None, "mix",
                              method="noteblock", graded=True)  # fmt: skip
    plain = pipeline.process(
        str(tmp_path / "a.wav"), tmp_path / "w", None, "mix", method="noteblock"
    )
    # Note Block toca batidas de 0,1 s com folga entre elas: acerta as notas, não todo o tempo
    assert graded.grade is not None and graded.grade > 0.4
    assert plain.grade is None


def test_smart_plan_depends_on_demucs(monkeypatch):
    monkeypatch.setattr(web, "can_separate", lambda: True)
    full = batch_plan(False, ["mix"], ["smart"])
    assert [(s, m) for s, _, m, _, _ in full] == list(web.SMART_AUDIO)
    assert full[0][4] == "automático" and full[2][4] == "vocals · afinação exata"
    monkeypatch.setattr(web, "can_separate", lambda: False)
    assert [(s, m) for s, _, m, _, _ in batch_plan(False, ["mix"], ["smart"])] == list(
        web.SMART_LITE
    )
    notes = batch_plan(True, ["mix"], ["smart"])
    assert [lb for *_, lb in notes] == [
        "trilhas automáticas", "todas as trilhas", "estilo Note Block", "melodia + baixo",
    ]  # fmt: skip


def test_smart_batch_asks_for_the_grade(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "can_separate", lambda: False)
    seen = []

    def fake(source, data_dir, profile, stem, progress=None, **kw):
        seen.append(kw.get("graded", False))
        raise ValueError("sem áudio de verdade")

    c = TestClient(create_app(tmp_path / "data", JobManager(tmp_path / "data", fake)))
    r = c.post("/api/batches", data={"url": "https://a/b", "stems": "mix", "methods": "smart"})
    assert len(r.json()["jobs"]) == len(web.SMART_LITE)
    c.post("/api/batches", data={"url": "https://a/b", "stems": "mix", "methods": "melody"})
    for _ in range(100):
        if len(seen) == len(web.SMART_LITE) + 1:
            break
        time.sleep(0.05)
    assert seen == [True] * len(web.SMART_LITE) + [False]
