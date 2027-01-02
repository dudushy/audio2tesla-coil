import itertools
import json
import zipfile

import numpy as np
import pytest

from coil_prep import game, pipeline

SR = game.SR


def tone(seconds: float, amp: float = 0.5) -> np.ndarray:
    t = np.arange(int(SR * seconds)) / SR
    return (amp * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def silence(seconds: float) -> np.ndarray:
    return np.zeros(int(SR * seconds), np.float32)


class FakeSession:
    def __init__(self, fn):
        self.fn, self.calls = fn, []

    def run(self, _outputs, feeds):
        self.calls.append(feeds)
        return self.fn(feeds)


def fake_model(durations, presence, scores):
    """Sessões de mentira: 100 quadros por segundo, fronteiras e alturas fixas."""
    frames = lambda f: round(float(f["duration"][0]) * 100)
    n = len(durations)
    return {
        "encoder": FakeSession(
            lambda f: (
                np.zeros((1, frames(f), 4), np.float32),
                np.zeros((1, frames(f), 4), np.float32),
                np.ones((1, frames(f)), bool),
            )
        ),
        "dur2bd": FakeSession(lambda f: (np.zeros_like(f["maskT"]),)),
        "segmenter": FakeSession(lambda f: (f["prev_boundaries"],)),
        "bd2dur": FakeSession(lambda f: (np.array([durations], np.float32), np.ones((1, n), bool))),
        "estimator": FakeSession(
            lambda f: (np.array([presence], bool), np.array([scores], np.float32))
        ),
        "timestep": 0.01,
    }


def test_chunks_split_on_silence_and_skip_it():
    y = np.concatenate([silence(1.0), tone(2.0), silence(1.5), tone(3.0), silence(1.0)])
    got = game.chunks(y)
    assert len(got) == 2
    (a1, b1), (a2, b2) = got
    # cada pedaço cobre o som com ~0,1 s de folga e deixa o silêncio longo de fora
    assert 0.85 * SR <= a1 <= 1.0 * SR and 3.0 * SR <= b1 <= 3.15 * SR
    assert 4.35 * SR <= a2 <= 4.5 * SR and 7.5 * SR <= b2 <= 7.65 * SR


def test_chunks_keep_short_pauses_together():
    y = np.concatenate([tone(1.5), silence(0.1), tone(1.5)])
    assert game.chunks(y) == [(0, len(y))]


def test_chunks_of_silence_or_nothing_are_empty():
    assert game.chunks(silence(2.0)) == []
    assert game.chunks(np.zeros(0, np.float32)) == []


def test_chunks_cut_long_stretches_without_pause(monkeypatch):
    monkeypatch.setattr(game, "MAX_CHUNK", 4.0)
    y = tone(11.0)
    got = game.chunks(y)
    assert got[0][0] == 0 and got[-1][1] == len(y)
    assert all(b - a <= 4.0 * SR + game.HOP for a, b in got)
    assert all(prev[1] == nxt[0] for prev, nxt in itertools.pairwise(got))  # sem buracos


def test_transcribe_runs_the_sampling_loop_and_keeps_sung_notes():
    model = fake_model([0.5, 0.3, 0.02, 0.4], [True, False, True, True], [60.25, 0.0, 62.0, 64.5])
    notes = game._transcribe(model, tone(1.22))
    # a 2ª nota não tem voz e a 3ª é curta demais: as duas somem, mas o tempo delas conta
    assert notes == [pytest.approx((0.0, 0.5, 60.25)), pytest.approx((0.82, 1.22, 64.5))]
    steps = [float(f["t"][0]) for f in model["segmenter"].calls]
    assert steps == pytest.approx([i / game.STEPS for i in range(game.STEPS)])
    assert all(int(f["language"][0]) == 0 for f in model["segmenter"].calls)


def test_notes_from_audio_places_each_chunk_in_song_time(monkeypatch):
    monkeypatch.setattr(
        game, "_model", lambda size: fake_model([0.2, 0.6], [True, True], [57.3, 59])
    )
    y = np.concatenate([silence(2.0), tone(1.0), silence(2.0), tone(1.0)])
    notes = game.notes_from_audio(y)
    assert len(notes) == 4
    assert [p for *_, p in notes] == [(57.3,), (59.0,), (57.3,), (59.0,)]
    assert 1.85 <= notes[0][0] <= 2.0 and 4.85 <= notes[2][0] <= 5.0
    assert notes[1][0] == pytest.approx(notes[0][0] + 0.2)


def test_notes_from_audio_rejects_other_rates_and_silence(monkeypatch):
    monkeypatch.setattr(game, "_model", lambda size: pytest.fail("não devia carregar o modelo"))
    assert game.notes_from_audio(silence(1.0)) == []
    with pytest.raises(ValueError, match="44100"):
        game.notes_from_audio(tone(1.0), 16000)


def test_unknown_size_is_refused():
    with pytest.raises(ValueError, match="desconhecido"):
        game._model("enorme")


def test_model_cache_follows_xdg(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    assert game.model_dir("small") == tmp_path / "coil-prep" / f"game-{game.VERSION}-small"
    assert not game.downloaded("small")


def test_download_extracts_only_the_expected_files(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))

    def fake_fetch(url, dst, size, attempts=None):
        assert url.endswith(f"GAME-{game.VERSION}-small-onnx.zip") and size == game.MODELS["small"]
        dst.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(dst, "w") as z:
            for part in game.PARTS:
                z.writestr(f"GAME-x/{part}.onnx", b"onnx")
            z.writestr("GAME-x/config.json", json.dumps({"samplerate": SR}))
            z.writestr("../../fora.txt", "não devia sair do zip")
            z.writestr("GAME-x/extra.bin", "ignorado")
        return dst

    monkeypatch.setattr(game, "fetch", fake_fetch)
    folder = game._download("small")
    assert sorted(p.name for p in folder.iterdir()) == sorted(
        [f"{p}.onnx" for p in game.PARTS] + ["config.json"]
    )
    assert not (tmp_path / "fora.txt").exists() and not list(tmp_path.rglob("fora.txt"))
    assert not folder.with_name(folder.name + ".zip").exists()  # o zip some depois de extraído
    assert game.downloaded("small")
    monkeypatch.setattr(game, "fetch", lambda *a: pytest.fail("já estava baixado"))
    assert game._download("small") == folder


def test_incomplete_archive_is_an_error(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))

    def fake_fetch(url, dst, size, attempts=None):
        dst.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(dst, "w") as z:
            z.writestr("encoder.onnx", b"onnx")
        return dst

    monkeypatch.setattr(game, "fetch", fake_fetch)
    with pytest.raises(RuntimeError, match="incompleto"):
        game._download("small")


def test_sung_notes_uses_game_when_available(monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(game, "available", lambda: True)
    monkeypatch.setattr(game, "downloaded", lambda size: True)
    monkeypatch.setattr(
        game, "voice_notes", lambda p, size: asked.append(size) or [(0.0, 1.0, (60.0,))]
    )
    monkeypatch.setattr(pipeline, "voice_notes", lambda p: pytest.fail("não devia cair na reserva"))
    assert pipeline.sung_notes(tmp_path / "vocals.wav") == [(0.0, 1.0, (60.0,))]
    monkeypatch.setenv("COIL_GAME", "Medium")
    pipeline.sung_notes(tmp_path / "vocals.wav")
    assert asked == ["small", "medium"]


def test_sung_notes_warns_before_the_first_download(monkeypatch, tmp_path):
    said = []
    monkeypatch.setattr(game, "available", lambda: True)
    monkeypatch.setattr(game, "downloaded", lambda size: False)
    monkeypatch.setattr(game, "voice_notes", lambda p, size: [])
    pipeline.sung_notes(tmp_path / "vocals.wav", said.append)
    assert len(said) == 1 and "46 MB" in said[0]


def test_each_size_downloads_to_its_own_archive(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    asked = []

    def fake_fetch(url, dst, size, attempts=None):
        asked.append((dst.name, attempts))
        raise RuntimeError("sem rede")

    monkeypatch.setattr(game, "fetch", fake_fetch)
    for size in game.MODELS:
        with pytest.raises(RuntimeError, match="sem rede"):
            game._download(size)
    assert asked == [(f"game-{game.VERSION}-{size}.zip", game.ATTEMPTS) for size in game.MODELS]


def test_corrupt_archive_is_removed_and_reported(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))

    def fake_fetch(url, dst, size, attempts=None):
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(b"isto nao e um zip")
        return dst

    monkeypatch.setattr(game, "fetch", fake_fetch)
    with pytest.raises(RuntimeError, match="corrompido"):
        game._download("small")
    assert not list((tmp_path / "coil-prep").glob("*.zip"))


def test_unreadable_model_is_removed_so_the_next_run_downloads_again(monkeypatch, tmp_path):
    pytest.importorskip("onnxruntime")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    folder = game.model_dir("small")
    folder.mkdir(parents=True)
    for part in game.PARTS:
        (folder / f"{part}.onnx").write_bytes(b"lixo")
    (folder / "config.json").write_text(
        json.dumps({"samplerate": SR, "loop": True, "timestep": 0.01})
    )
    monkeypatch.setattr(game, "_sessions", {})
    with pytest.raises(RuntimeError, match="ilegível"):
        game._model("small")
    assert not folder.exists()


@pytest.mark.parametrize("error", [RuntimeError("sem rede"), OSError("disco cheio")])
def test_sung_notes_falls_back_when_game_fails(monkeypatch, tmp_path, error):
    said = []

    def broken(p, size):
        raise error

    monkeypatch.setattr(game, "available", lambda: True)
    monkeypatch.setattr(game, "downloaded", lambda size: True)
    monkeypatch.setattr(game, "voice_notes", broken)
    monkeypatch.setattr(pipeline, "voice_notes", lambda p: [(0.0, 1.0, (57.0,))])
    assert pipeline.sung_notes(tmp_path / "vocals.wav", said.append) == [(0.0, 1.0, (57.0,))]
    assert len(said) == 1 and str(error) in said[0]


@pytest.mark.parametrize("value", ["off", "0", "qualquer"])
def test_sung_notes_can_be_turned_off(monkeypatch, tmp_path, value):
    monkeypatch.setenv("COIL_GAME", value)
    monkeypatch.setattr(game, "available", lambda: True)
    monkeypatch.setattr(game, "voice_notes", lambda p, size: pytest.fail("desligado"))
    monkeypatch.setattr(pipeline, "voice_notes", lambda p: [(0.0, 1.0, (57.0,))])
    assert pipeline.sung_notes(tmp_path / "vocals.wav") == [(0.0, 1.0, (57.0,))]


def test_exact_on_the_vocals_stem_reads_sung_notes_and_other_stems_do_not(tmp_path, monkeypatch):
    from conftest import sine, write_wav

    src = tmp_path / "song.wav"
    write_wav(src, sine(220, 2.0))
    monkeypatch.setattr(pipeline, "separate", lambda a, stem, *_a, **_k: src)
    monkeypatch.setattr(pipeline, "sung_notes", lambda p, progress: [(0.1, 0.9, (57.3,))])
    monkeypatch.setattr(pipeline, "voice_notes", lambda p: [(0.1, 0.9, (64.0,))])

    def pitches(stem):
        r = pipeline.process(str(src), tmp_path / stem, None, stem, method="exact")
        return [n["pitch"] for n in json.loads(r.notes_file.read_text())["current"]]

    assert pitches("vocals") == [57.3]
    assert pitches("mix") == [64]
    assert pitches("other") == [64]
