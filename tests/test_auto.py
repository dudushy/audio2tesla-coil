"""Modo automático: segue a voz se a música é cantada; senão, a transcrição dos instrumentos."""

import json

import pytest
from conftest import sine, write_wav

from coil_prep import pipeline
from coil_prep.midi import Note, fill_pauses
from coil_prep.web.app import batch_plan


@pytest.fixture
def song(tmp_path, monkeypatch):
    """Música de 4 s com stems falsos; devolve uma função que roda o modo com a voz em `gain`."""
    src = tmp_path / "song.wav"
    write_wav(src, sine(220, 4.0))
    asked = []

    def run(gain: float, installed: bool = True):
        def separate(audio, stem, out_dir, *_args, **_kw):
            out_dir.mkdir(parents=True, exist_ok=True)
            write_wav(out_dir / "vocals.wav", gain * sine(220, 4.0))
            return out_dir / "vocals.wav"

        def transcribe(path):
            asked.append(path.name)
            return [Note(0.0, 1.5, 64, 0.8), Note(2.2, 3.5, 67, 0.8)]

        monkeypatch.setattr(pipeline, "can_separate", lambda: installed)
        monkeypatch.setattr(pipeline, "separate", separate)
        monkeypatch.setattr(pipeline, "notes_from", transcribe)
        monkeypatch.setattr(
            pipeline, "voice_notes", lambda p: [(2.0, 2.9, (57.3,)), (3.0, 3.8, (60.0,))]
        )
        r = pipeline.process(str(src), tmp_path / "w", None, "mix", method="auto")
        return r, json.loads(r.notes_file.read_text())["current"], asked

    return run


def test_sung_song_follows_the_voice_and_fills_the_intro(song):
    r, notes, asked = song(0.5)  # -6 dB
    # a introdução (0-1,5 s) entra; a nota que toca durante o canto não interrompe a voz
    assert [n["pitch"] for n in notes] == [64, 57.3, 60]
    assert r.lead == "voice" and asked == ["no_vocals.wav"]


def test_instrumental_song_ignores_leakage_in_the_voice_stem(song):
    r, notes, asked = song(0.03)  # -30 dB: só vazamento
    assert [n["pitch"] for n in notes] == [64, 67]
    assert r.lead == "instrument" and asked == ["song.wav"]


def test_without_demucs_falls_back_to_the_transcription(song):
    r, notes, _ = song(0.5, installed=False)
    assert [n["pitch"] for n in notes] == [64, 67] and r.lead == ""


def test_fill_pauses_cuts_the_filler_at_the_pause_edges():
    lead = [(2.0, 3.0, (60,)), (3.5, 4.0, (62,))]
    got = fill_pauses(lead, [(0.5, 2.5, (40,)), (3.0, 3.5, (41,))], 4.0)
    assert got == [(0.5, 2.0, (40,)), *lead]  # a pausa de 0,5 s é curta: fica em silêncio


def test_auto_is_one_variation_whatever_the_parts():
    plan = batch_plan(False, ["other", "vocals", "mix"], ["auto"])
    assert [(s, m) for s, _, m, _, _ in plan] == [("mix", "auto")]
