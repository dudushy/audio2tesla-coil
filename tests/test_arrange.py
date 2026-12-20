"""Arranjo "melodia + baixo" em uma voz e ligação das frases."""

import json
from itertools import pairwise

import pytest
from conftest import sine, write_wav

from coil_prep import arrange, pipeline
from coil_prep.arrange import ARTICULATION, bass_part, clean_melody, fold_bass, weave_bass
from coil_prep.midi import MidiPart, Note, midi_to_hz
from coil_prep.web.app import batch_plan


def test_clean_melody_only_joins_notes_of_the_same_phrase():
    lead = [(0.0, 0.4, (60,)), (0.5, 0.8, (62.3,)), (1.2, 1.5, (64,))]
    got = clean_melody(lead)
    assert got[0] == (0.0, 0.5 - ARTICULATION, (60,))  # falha de 0,1 s: mesma frase
    assert got[1:] == lead[1:]  # pausa de 0,4 s fica; alturas não mudam


def test_bass_fills_the_pauses_without_touching_the_melody():
    lead = [(0.0, 0.3, (72,)), (1.0, 1.3, (74,))]
    bass = [(0.31, 0.9, (48,))]
    got = weave_bass(lead, bass)
    assert got[0] == lead[0] and got[-1] == lead[-1]
    start = 0.3 + ARTICULATION  # a pausa de articulação depois da melodia continua
    assert got[1] == (start, start + arrange.BASS_LEN, (48,))


def test_bass_never_overlaps_the_melody_and_skips_short_gaps():
    lead = [(0.0, 0.3, (72,)), (0.4, 0.7, (74,))]  # pausa de 0,1 s: não cabe toque
    assert weave_bass(lead, [(0.3, 0.7, (48,))]) == lead


def test_long_note_gets_a_quick_bass_hit_where_the_bass_attacks():
    lead = [(0.0, 2.0, (72,))]
    got = weave_bass(lead, [(1.0, 1.5, (48,))])
    assert got == [
        (0.0, 1.0 - ARTICULATION, (72,)),
        (1.0, 1.0 + arrange.HOLD_HIT, (48,)),
        (1.0 + arrange.HOLD_HIT + ARTICULATION, 2.0, (72,)),
    ]
    for (_, b, _), (a, _, _) in pairwise(got):
        assert b <= a  # sempre 1 voz


def test_on_grid_a_repeated_cell_gives_way_to_the_bass():
    cells = [(0.0, 0.17, (72,)), (0.25, 0.42, (72,)), (0.5, 0.67, (72,)), (0.75, 0.92, (72,))]
    got = weave_bass(cells, [(0.25, 1.0, (48,)), (0.5, 1.0, (48,))], on_grid=True)
    assert [p[0] for _, _, p in got] == [72, 48, 72, 72]  # nunca duas repetições seguidas


def test_fold_bass_uses_the_lowest_octave_the_coil_plays():
    got = fold_bass([(0.0, 1.0, (28,)), (1.0, 2.0, (50,))], 100.0, 800.0)
    assert [p[0] for _, _, p in got] == [52, 50]  # E1 -> E3 (165 Hz); D3 (147 Hz) já cabe
    assert all(midi_to_hz(p[0]) >= 100 for _, _, p in got)


def test_bass_part_is_the_lowest_track_that_is_not_the_melody():
    melody = MidiPart(0, "Lead (canal 1)", [Note(0, 1, 72), Note(1, 2, 74)])
    bass = MidiPart(1, "Trilha 2 (canal 2)", [Note(0, 1, 40), Note(1, 2, 43)])
    pad = MidiPart(2, "Pad", [Note(0, 2, p) for p in (36, 40, 43)])  # acordes: fica de fora
    assert bass_part([melody, bass, pad], lead=0) is bass
    assert bass_part([melody, pad], lead=0) is None


@pytest.fixture
def stems(tmp_path, monkeypatch):
    """Música de 4 s com as 4 partes falsas; a voz canta em 2-3,8 s."""
    src = tmp_path / "song.wav"
    write_wav(src, sine(220, 4.0))

    def band(audio, out_dir, *_a, **_k):
        out_dir.mkdir(parents=True, exist_ok=True)
        paths = {s: out_dir / f"{s}.wav" for s in ("vocals", "drums", "bass", "other")}
        for p in paths.values():
            write_wav(p, 0.5 * sine(220, 4.0))
        return paths

    monkeypatch.setattr(pipeline, "can_separate", lambda: True)
    monkeypatch.setattr(pipeline, "separate_band", band)
    monkeypatch.setattr(pipeline, "separate", lambda a, s, o, *_a, **_k: o / "vocals.wav")
    monkeypatch.setattr(pipeline, "voice_notes", lambda p: [(2.0, 3.8, (69.0,))])
    monkeypatch.setattr(pipeline, "notes_from", lambda p: [Note(0.0, 1.5, 76, 0.8)])
    monkeypatch.setattr(arrange, "bass_notes", lambda p: [(0.0, 4.0, (45,)), (2.9, 4.0, (41,))])
    return src


def test_melobass_weaves_the_bass_into_the_sung_melody(stems, tmp_path):
    r = pipeline.process(str(stems), tmp_path / "w", None, "mix", method="melobass")
    notes = json.loads(r.notes_file.read_text())["current"]
    pitches = [n["pitch"] for n in notes]
    assert r.lead == "voice" and r.wav.name.endswith(".mix.melobass.wav")
    assert 76 in pitches and 69 in pitches  # introdução dos instrumentos e a voz
    assert 53 in pitches  # F3 (175 Hz): o toque do baixo no meio da nota longa cantada
    spans = sorted((n["start"], n["end"]) for n in notes)
    assert all(b <= a + 1e-9 for (_, b), (a, _) in pairwise(spans))


def test_melobass_needs_demucs_for_audio(stems, tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "can_separate", lambda: False)
    with pytest.raises(ValueError, match="Demucs"):
        pipeline.process(str(stems), tmp_path / "w", None, "mix", method="melobass")


def test_melobass_is_one_variation_whatever_the_parts():
    plan = batch_plan(False, ["other", "mix"], ["auto", "melobass", "melody"])
    assert [(s, m) for s, _, m, _, _ in plan][:2] == [("mix", "auto"), ("mix", "melobass")]
    assert [m for _, _, m, _, _ in plan].count("melobass") == 1
    assert [m for _, _, m, _, _ in batch_plan(True, ["mix"], ["melobass"])] == ["melobass"]


def test_melobass_on_a_midi_uses_the_bass_track(tmp_path):
    import mido

    mid = mido.MidiFile(ticks_per_beat=480)
    for channel, notes in ((0, [(72, 480), (74, 1920)]), (1, [(40, 960), (43, 960), (45, 960)])):
        track = mido.MidiTrack()
        track.append(mido.MetaMessage("track_name", name="Bass" if channel else "Lead"))
        for pitch, length in notes:
            track.append(mido.Message("note_on", note=pitch, velocity=100, channel=channel))
            track.append(mido.Message("note_off", note=pitch, channel=channel, time=length))
        mid.tracks.append(track)
    path = tmp_path / "song.mid"
    mid.save(str(path))
    r = pipeline.process(str(path), tmp_path / "w", None, "mix", method="melobass")
    pitches = [n["pitch"] for n in json.loads(r.notes_file.read_text())["current"]]
    assert pitches[:2] == [72, 74] and any(p % 12 == 7 for p in pitches)  # o G do baixo entrou
