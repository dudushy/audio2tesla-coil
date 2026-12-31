import io
import itertools
import subprocess

import pytest
from conftest import sine, write_wav

from coil_prep import separate as sep
from coil_prep.pipeline import process


def fake_popen(on_cmd, stderr: str = ""):
    """Popen falso do Demucs: chama `on_cmd(cmd)` (que cria os stems) e escreve `stderr`."""

    class Proc:
        def __init__(self, cmd, **kwargs):
            on_cmd(cmd)
            self.stderr = io.StringIO(stderr)

        def wait(self):
            return 0

    return Proc


def test_separate_runs_demucs_once_then_uses_cache(tmp_path, monkeypatch):
    src = tmp_path / "Minha Música [x].mp3"
    src.write_bytes(b"")
    calls = []

    def make(cmd):
        calls.append(cmd)
        out = sep.stem_path(src, "vocals", tmp_path / "out")  # arquivo que o Demucs criaria
        out.parent.mkdir(parents=True)
        out.write_bytes(b"x")

    monkeypatch.setattr(sep, "_popen", fake_popen(make))
    monkeypatch.setattr(sep.importlib.util, "find_spec", lambda name: object())
    first = sep.separate(src, "vocals", tmp_path / "out")
    again = sep.separate(src, "vocals", tmp_path / "out")
    assert first == again == tmp_path / "out" / "htdemucs" / "Minha Música [x]" / "vocals.wav"
    assert len(calls) == 1
    cmd = calls[0]
    assert (
        cmd[1:3] == ["-m", "demucs"]
        and "cpu" in cmd
        and cmd[cmd.index("--two-stems") + 1] == "vocals"
    )


def test_separate_without_demucs_gives_clear_error(tmp_path, monkeypatch):
    monkeypatch.setattr(sep.importlib.util, "find_spec", lambda name: None)
    with pytest.raises(RuntimeError, match=r"pip install -e '\.\[separate\]'"):
        sep.separate(tmp_path / "a.mp3", "vocals", tmp_path / "out")


def test_pipeline_separate_error_is_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(sep.importlib.util, "find_spec", lambda name: None)
    src = tmp_path / "in.wav"
    write_wav(src, sine(440))
    with pytest.raises(RuntimeError, match="Demucs não instalado"):
        process(str(src), tmp_path / "work", None, "other")


def test_pipeline_midi_ignores_stem(tmp_path):
    from test_midi import make_mid

    mid = tmp_path / "a.mid"
    make_mid(mid, [(0, 60, 0, 2)])
    res = process(str(mid), tmp_path / "work", None, "other")  # .mid não passa pelo Demucs
    assert res.stem == "mix"


def test_default_stem_is_other():
    assert sep.DEFAULT_STEM == "other"


def test_model_for_each_part_and_separator():
    assert sep.model_for("vocals") == "htdemucs"
    assert sep.model_for("other", "demucs_hq") == "htdemucs_ft"
    assert (
        sep.model_for("piano", "demucs_hq") == sep.model_for("guitar", "roformer") == "htdemucs_6s"
    )
    assert sep.model_for("vocals", "roformer") == "roformer"
    assert sep.model_for("other", "roformer") == "htdemucs"  # RoFormer só separa a voz
    with pytest.raises(ValueError):
        sep.model_for("vocals", "magica")


def test_piano_uses_six_stem_model_and_own_cache(tmp_path, monkeypatch):
    src = tmp_path / "m.wav"
    src.write_bytes(b"")
    seen = []

    def make(cmd):
        seen.append(cmd)
        model = cmd[cmd.index("-n") + 1]
        out = sep.stem_path(src, "piano", tmp_path / "out", model)
        out.parent.mkdir(parents=True)
        out.write_bytes(b"x")

    monkeypatch.setattr(sep, "_popen", fake_popen(make))
    monkeypatch.setattr(sep.importlib.util, "find_spec", lambda name: object())
    got = sep.separate(src, "piano", tmp_path / "out")
    assert got == tmp_path / "out" / "htdemucs_6s" / "m" / "piano.wav"
    assert seen[0][seen[0].index("-n") + 1] == "htdemucs_6s"
    with pytest.raises(ValueError):
        sep.separate(src, "kazoo", tmp_path / "out")


def test_roformer_runs_in_subprocess_and_caches(tmp_path, monkeypatch):
    src = tmp_path / "m.wav"
    src.write_bytes(b"")
    calls = []

    def fake_run(cmd, check=False, **kwargs):
        calls.append(cmd)
        work = __import__("pathlib").Path(cmd[4])
        (work / "m_(Vocals)_model.wav").write_bytes(b"voz")
        return subprocess.CompletedProcess(cmd, 0, stdout="m_(Vocals)_model.wav\n", stderr="")

    fetched = []
    monkeypatch.setattr(sep, "fetch", lambda url, dst, size: fetched.append(dst.name))
    monkeypatch.setattr(sep.subprocess, "run", fake_run)
    monkeypatch.setattr(sep.importlib.util, "find_spec", lambda name: object())
    out = sep.separate(src, "vocals", tmp_path / "out", "roformer")
    assert sorted(fetched) == sorted(sep.ROFORMER_FILES)
    assert out == tmp_path / "out" / "roformer" / "m" / "vocals.wav" and out.read_bytes() == b"voz"
    assert sep.separate(src, "vocals", tmp_path / "out", "roformer") == out
    assert len(calls) == 1 and sep.ROFORMER_MODEL in calls[0]


def read_pcm(path):
    import wave

    import numpy as np

    with wave.open(str(path)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").reshape(
            -1, w.getnchannels()
        )


@pytest.mark.parametrize("frames", [10, 99, 100, 101, 250, 1000])
def test_chunk_spans_cover_everything_with_overlap(frames):
    spans = sep.chunk_spans(frames, 40, 8)
    assert spans[0][0] == 0 and spans[-1][1] == frames
    for (_, b1), (a2, b2) in itertools.pairwise(spans):
        assert b1 - a2 == 8  # sobreposição exata entre vizinhos
        assert b2 - a2 >= 8  # o último também comporta a emenda


def test_join_chunks_rebuilds_the_signal(tmp_path):
    import numpy as np

    rng = np.random.default_rng(1)
    full = (rng.uniform(-0.5, 0.5, (1000, 2)) * 32767).astype("<i2")
    pieces = []
    for i, (a, b) in enumerate(sep.chunk_spans(len(full), 300, 50)):
        p = tmp_path / f"p{i}.wav"
        write_wav(p, full[a:b] / 32767)
        pieces.append(p)
    sep.join_chunks(pieces, tmp_path / "joined.wav", 50)
    joined = read_pcm(tmp_path / "joined.wav")
    assert joined.shape == full.shape
    assert np.abs(joined.astype(int) - full.astype(int)).max() <= 1  # só arredondamento


def test_long_song_is_separated_in_chunks(tmp_path, monkeypatch):
    """Música longa: um Demucs por pedaço e as partes emendadas no lugar de sempre."""
    import shutil

    import numpy as np

    monkeypatch.setattr(sep, "CHUNK_SECONDS", 1.0)
    monkeypatch.setattr(sep, "OVERLAP_SECONDS", 0.1)
    monkeypatch.setattr(sep, "CHUNK_TRIGGER", 1.5)
    src = tmp_path / "longa.wav"
    write_wav(src, np.stack([sine(220, 3.2, 0.5), sine(330, 3.2, 0.5)], axis=1))
    calls = []

    def make(cmd):  # "separa" copiando o pedaço para as duas partes
        calls.append(cmd)
        chunk = sep.Path(cmd[-1])
        out = sep.Path(cmd[cmd.index("-o") + 1]) / "htdemucs" / chunk.stem
        out.mkdir(parents=True)
        shutil.copy(chunk, out / "vocals.wav")
        shutil.copy(chunk, out / "no_vocals.wav")

    monkeypatch.setattr(sep, "_popen", fake_popen(make))
    monkeypatch.setattr(sep.importlib.util, "find_spec", lambda name: object())
    stem = sep.separate(src, "vocals", tmp_path / "out")
    assert stem == tmp_path / "out" / "htdemucs" / "longa" / "vocals.wav"
    assert len(calls) == 4  # 3,2 s em pedaços de 1 s com 0,1 s de sobreposição
    assert np.abs(read_pcm(stem).astype(int) - read_pcm(src).astype(int)).max() <= 1
    assert (stem.parent / "no_vocals.wav").exists()
    assert not any(p.name.startswith("_chunks") for p in (tmp_path / "out" / "htdemucs").iterdir())


def test_short_song_goes_to_demucs_whole(tmp_path, monkeypatch):
    import numpy as np

    src = tmp_path / "curta.wav"
    write_wav(src, np.stack([sine(220, 1.0), sine(220, 1.0)], axis=1))
    calls = []

    def make(cmd):
        calls.append(cmd)
        out = sep.stem_path(src, "vocals", tmp_path / "out")
        out.parent.mkdir(parents=True)
        out.write_bytes(b"x")

    monkeypatch.setattr(sep, "_popen", fake_popen(make))
    monkeypatch.setattr(sep.importlib.util, "find_spec", lambda name: object())
    sep.separate(src, "vocals", tmp_path / "out")
    assert len(calls) == 1 and calls[0][-1] == str(src)
