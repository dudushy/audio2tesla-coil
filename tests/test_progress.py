import json
import time

from coil_prep import fetch as fetch_mod
from coil_prep.pipeline import stage_plan
from coil_prep.progress import DEFAULTS, MIN_AUDIO_S, Timings, Tracker, stage, stepper
from coil_prep.separate import BarReader
from coil_prep.web.jobs import JobManager


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def test_timings_learn_the_rate_and_survive_restart(tmp_path):
    path = tmp_path / "timings.json"
    t = Timings(path)
    base, rate = DEFAULTS["transcribe"]
    assert t.expect("transcribe", 100) == base + rate * 100
    t.record("transcribe", base + 0.5 * 100, 100)  # bem mais lenta que o padrão
    learned = Timings(path).expect("transcribe", 100)
    assert base + rate * 100 < learned < base + 0.5 * 100
    assert json.loads(path.read_text())["transcribe"] > rate


def test_timings_ignore_a_corrupt_file_and_unknown_stages(tmp_path):
    path = tmp_path / "timings.json"
    path.write_text("{não é json")
    t = Timings(path)
    t.record("inventada", 10, 10)  # etapa desconhecida: nem grava
    assert path.read_text() == "{não é json"
    assert t.expect("render", 1) == DEFAULTS["render"][0] + DEFAULTS["render"][1] * MIN_AUDIO_S


def test_tracker_follows_the_plan_and_never_goes_back():
    clock = Clock()
    tr = Tracker(Timings(), clock=clock)
    assert tr.snapshot()["value"] == 0 and tr.snapshot()["eta"] is None
    tr.set_plan(["download", "transcribe", "render"])
    tr.set_audio(60)
    tr.begin("download", "Baixando")
    clock.now += 2
    first = tr.snapshot()
    assert 0 < first["value"] < 1 and first["eta"] > 0 and first["stage"] == "download"
    tr.begin("render", "Gerando")  # pulou a transcrição: ela sai do plano
    assert tr.plan == []
    clock.now += 1
    later = tr.snapshot()
    assert later["value"] >= first["value"]
    tr.finish()
    assert tr.snapshot()["value"] == 1.0 and tr.snapshot()["eta"] == 0
    assert [k for k, _ in tr.done] == ["download", "render"]


def test_tracker_uses_the_real_fraction_after_the_model_loads():
    clock = Clock()
    tr = Tracker(Timings(), clock=clock)
    tr.set_audio(180)
    tr.set_plan(["separate.htdemucs"])
    tr.begin("separate.htdemucs", "Isolando")
    clock.now += 5  # carga do modelo
    tr.step(0.0)
    clock.now += 10
    tr.step(0.5)  # metade em 10 s: faltam ~10 s, não o padrão de ~67 s
    assert 8 <= tr.remaining() <= 12


def test_tracker_never_promises_zero_while_running():
    clock = Clock()
    tr = Tracker(Timings(), clock=clock)
    tr.begin("render", "Gerando")
    clock.now += 600  # muito mais que o esperado
    assert tr.remaining() >= 0.5
    assert tr.snapshot()["value"] <= 0.99


def test_cached_separation_does_not_teach_the_speed(tmp_path):
    t = Timings(tmp_path / "t.json")
    clock = Clock()
    tr = Tracker(t, clock=clock)
    tr.begin("separate.htdemucs", "Isolando")
    clock.now += 0.2
    tr.finish()
    assert not (tmp_path / "t.json").exists()


def test_stage_helpers_work_with_a_plain_callback():
    seen = []
    stage(seen.append, "render", "Gerando")
    assert seen == ["Gerando"] and stepper(seen.append) is None
    tr = Tracker()
    assert stepper(tr) == tr.step


def test_bar_reader_reads_tqdm_from_demucs():
    got = []
    r = BarReader(1, got.append)
    r.feed("Warning: x\n\r  0%|     | 0.0/35.1 [00:00<?, ?seconds/s]\r 17%|█")
    r.feed("█  | 5.85/35.1 [00:01<00:08,  3.32seconds/s]\r100%|████| 35.1/35.1 [00:08<00:00]\n")
    assert got[0] == 0 and abs(got[1] - 5.85 / 35.1) < 1e-6 and got[-1] == 1.0
    assert "Warning" in r.text()


def test_bar_reader_adds_up_the_models_of_a_bag():
    got = []
    r = BarReader(4, got.append)
    for frac in (0.5, 1.0, 0.1, 1.0, 0.5):
        r.feed(f"| {frac * 10}/10 [x]\r")
    assert got[-1] == (2 + 0.5) / 4


def test_download_hook_turns_bytes_into_fraction():
    got = []
    hook = fetch_mod._hook(got.append)
    hook({"status": "downloading", "downloaded_bytes": 50, "total_bytes": 200})
    hook({"status": "downloading", "downloaded_bytes": 10})  # sem total: ignora
    hook({"status": "finished"})
    assert got == [0.25, 1.0]


def test_stage_plan_follows_the_pipeline_branches(monkeypatch):
    from coil_prep import pipeline

    monkeypatch.setattr(pipeline, "can_separate", lambda: True)
    keys = lambda **kw: [k for k, _ in stage_plan(**kw)]
    assert keys(method="melody", stem="other", is_midi=False, is_url=True) == [
        "download",
        "separate.htdemucs",
        "transcribe",
        "render",
    ]
    assert keys(method="auto", stem="mix", is_midi=False, trimmed=True) == [
        "trim",
        "separate.htdemucs",
        "sung",
        "transcribe",
        "render",
    ]
    assert keys(method="melody", stem="piano", is_midi=False) == [
        "separate.htdemucs_6s",
        "transcribe",
        "render",
    ]
    assert keys(method="melody", stem="mix", is_midi=True, graded=True) == ["grade", "render"]
    # a voz separada no modo automático serve também para dar a nota: entra uma vez só
    assert (
        keys(method="auto", stem="mix", is_midi=False, graded=True).count("separate.htdemucs") == 1
    )
    assert keys(method="melobass", stem="other", is_midi=False) == [
        "separate.htdemucs",
        "separate.band",
        "sung",
        "transcribe",
        "render",
    ]
    assert keys(method="mt3", stem="mix", is_midi=False, graded=True)[-3:] == [
        "separate.htdemucs",
        "grade",
        "render",
    ]
    # afinação exata: a voz separada da música é lida como canto; a gravação, pelo medidor de altura
    assert keys(method="exact", stem="vocals", is_midi=False) == [
        "separate.htdemucs",
        "sung",
        "render",
    ]
    assert keys(method="exact", stem="mix", is_midi=False) == ["voice", "render"]


def test_batch_eta_counts_the_queue_and_shares_the_separation(tmp_path, monkeypatch):
    from coil_prep import pipeline

    monkeypatch.setattr(pipeline, "can_separate", lambda: True)
    gate = __import__("threading").Event()

    def slow(source, data_dir, profile, stem, progress=None, **kw):
        progress.set_audio(180)
        progress.begin("separate.htdemucs", "Isolando")
        gate.wait(5)
        raise ValueError("parou")

    jm = JobManager(tmp_path, process_fn=slow)
    src = tmp_path / "m.wav"
    src.write_bytes(b"")
    a = jm.submit(str(src), "other", batch="b1")
    b = jm.submit(str(src), "other", batch="b1", method="exact")
    for _ in range(100):
        if a.tracker is not None and a.tracker.stage is not None:  # já abriu a 1ª etapa
            break
        time.sleep(0.02)
    info = jm.batch_progress("b1")
    sep = jm.timings.expect("separate.htdemucs", 180)
    # a 2ª variação reaproveita a separação da 1ª: só a extração e o render entram
    rest = jm.timings.estimate(["voice", "render"], 180)
    assert info["ahead"] == 0 and not info["rough"]
    assert rest < info["eta"] <= sep + rest + jm.timings.estimate(["transcribe", "render"], 180) + 1
    assert "progress" in a.to_dict() and "progress" not in b.to_dict()
    gate.set()
