"""Acervos de jogos de ritmo: BeatSaver (áudio + grade), Chorus Encore (voz com altura) e UltraStar."""

import io
import json
import struct
import zipfile

import mido
import pytest
from conftest import sine, write_wav
from fastapi.testclient import TestClient

from coil_prep import beatgrid, beatsaver, encore, library, pipeline, ultrastar
from coil_prep.midi import Note, read_midi_parts
from coil_prep.web.app import batch_plan, create_app

# --- BeatSaver: .zip do mapa -> áudio + instantes dos blocos ---


def map_zip(info: dict, diffs: dict, audio=b"OggS fake", extra: dict | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Info.dat", json.dumps(info))
        z.writestr("song.egg", audio)
        for name, data in (diffs | (extra or {})).items():
            z.writestr(name, json.dumps(data))
    return buf.getvalue()


INFO_V2 = {
    "_version": "2.1.0",
    "_songName": "Teste",
    "_songAuthorName": "Banda",
    "_beatsPerMinute": 120.0,
    "_songFilename": "song.egg",
    "_difficultyBeatmapSets": [
        {
            "_beatmapCharacteristicName": "Standard",
            "_difficultyBeatmaps": [
                {"_beatmapFilename": "Easy.dat"},
                {"_beatmapFilename": "Expert.dat"},
            ],
        },
        {
            "_beatmapCharacteristicName": "OneSaber",
            "_difficultyBeatmaps": [{"_beatmapFilename": "One.dat"}],
        },
    ],
}


def test_beatsaver_zip_uses_the_densest_standard_difficulty():
    easy = {"_version": "2.0.0", "_notes": [{"_time": 4, "_type": 0}]}
    expert = {
        "version": "3.3.0",
        # os dois sabres juntos na batida 2 viram um ataque; bombas não existem em colorNotes
        "colorNotes": [{"b": 2}, {"b": 2}, {"b": 3}, {"b": 3.5}],
    }
    one = {
        "version": "3.3.0",
        "colorNotes": [{"b": x / 4} for x in range(40)],
    }  # outra característica
    data = beatsaver.parse_zip(
        map_zip(INFO_V2, {"Easy.dat": easy, "Expert.dat": expert, "One.dat": one})
    )
    assert data["difficulty"] == "Expert" and data["ext"] == ".ogg"
    assert data["onsets"] == [1.0, 1.5, 1.75]  # 120 bpm: batida = 0,5 s
    assert data["audio"] == b"OggS fake" and data["title"] == "Teste" and data["bpm"] == 120.0


def test_beatsaver_tempo_map_regions_and_bpm_events():
    to_s = beatsaver._beat_to_seconds(120.0, [], [(4.0, 60.0)])  # a partir da batida 4, 60 bpm
    assert to_s(2) == 1.0 and to_s(4) == 2.0 and to_s(6) == 4.0
    # BPMInfo.dat: 8 batidas em 4 s, depois 8 batidas em 2 s
    regions = beatsaver._regions(
        {
            "_songFrequency": 1000,
            "_regions": [
                {"_startBeat": 0, "_endBeat": 8, "_startSampleIndex": 0, "_endSampleIndex": 4000},
                {
                    "_startBeat": 8,
                    "_endBeat": 16,
                    "_startSampleIndex": 4000,
                    "_endSampleIndex": 6000,
                },
            ],
        }
    )
    to_s = beatsaver._beat_to_seconds(120.0, regions, [])
    assert to_s(4) == 2.0 and to_s(12) == 5.0 and to_s(20) == 7.0  # depois: o andamento da última


def test_beatsaver_v2_skips_bombs_and_rejects_maps_without_audio():
    diff = {"_notes": [{"_time": 1, "_type": 3}, {"_time": 2, "_type": 1}]}
    data = beatsaver.parse_zip(map_zip(INFO_V2, {"Easy.dat": diff, "Expert.dat": diff}))
    assert data["onsets"] == [1.0]
    no_audio = INFO_V2 | {"_songFilename": "nao.egg"}
    with pytest.raises(ValueError, match="áudio"):
        beatsaver.parse_zip(map_zip(no_audio, {"Expert.dat": diff}))
    with pytest.raises(ValueError, match="mapa"):
        beatsaver.parse_zip(b"isto nao e zip")


def test_beatsaver_download_checks_id_and_cdn(monkeypatch):
    meta = {"id": "3d9af", "metadata": {"songName": "Megalovania", "songAuthorName": "Toby Fox"}}
    calls = []

    def get(url, limit):
        calls.append(url)
        if url.startswith(beatsaver.API):
            return json.dumps(
                meta | {"versions": [{"state": "Published", "downloadURL": cdn}]}
            ).encode()
        return map_zip(INFO_V2, {"Expert.dat": {"colorNotes": [{"b": 1}, {"b": 2}]}})

    monkeypatch.setattr(beatsaver, "_get", get)
    cdn = "https://r2cdn.beatsaver.com/abc.zip"
    data = beatsaver.download("3d9af")
    assert data["title"] == "Megalovania" and data["artist"] == "Toby Fox"
    assert calls == [f"{beatsaver.API}/maps/id/3d9af", cdn]
    cdn = "https://evil.example/abc.zip"  # o .zip só vem do CDN do BeatSaver
    with pytest.raises(ValueError):
        beatsaver.download("3d9af")
    with pytest.raises(ValueError):
        beatsaver.download("../x")


def test_beatsaver_search_parses_api(monkeypatch):
    page = {
        "docs": [
            {
                "id": "c5",
                "name": "x",
                "metadata": {
                    "songName": "Megalovania",
                    "songAuthorName": "Toby Fox",
                    "levelAuthorName": "Sinlord",
                    "bpm": 120,
                    "duration": 159,
                },
                "stats": {"upvotes": 8043},
            }
        ],
        "info": {"total": 30, "pages": 2},
    }
    monkeypatch.setattr(beatsaver, "_get", lambda url, limit: json.dumps(page).encode())
    beatsaver._cache.clear()
    r = beatsaver.search("megalovania")
    assert r["has_next"] and r["results"][0]["mapper"] == "Sinlord"
    item = library._beatsaver("megalovania", 0)["results"][0]
    assert item["action"]["endpoint"] == "/api/beatsaver/generate"
    assert item["detail"] == "2:39 · 8.043 votos · mapa de Sinlord"


# --- grade do mapa: a melodia transcrita recortada nos ataques ---


def test_to_beats_cuts_notes_at_the_map_onsets():
    # transcrição: uma nota longa (60) que atravessa 3 ataques e uma curta (62) fora do lugar
    segs = [(0.95, 2.4, (60,)), (2.6, 2.9, (62,))]
    onsets = [1.0, 1.5, 2.0, 2.5]
    out = beatgrid.to_beats(segs, onsets)
    assert [s[0] for s in out] == [1.0, 1.5, 2.0, 2.5]  # cada bloco é um ataque
    assert [s[2][0] for s in out] == [60, 60, 60, 62]
    assert all(b - a <= 0.5 * beatgrid.GATE + 1e-9 for a, b, _ in out[:3])


def test_to_beats_keeps_the_transcription_where_the_map_stops():
    # mapa só entre 10 e 11 s: a introdução (0-3 s) e o final (20 s) ficam como a transcrição achou
    segs = [(0.0, 3.0, (55,)), (10.0, 11.4, (60,)), (20.0, 21.0, (64,))]
    out = beatgrid.to_beats(segs, [10.0, 10.5, 11.0])
    pitches = [s[2][0] for s in out]
    assert pitches[0] == 55 and out[0][:2] == (0.0, 3.0)
    assert pitches[-1] == 64 and out[-1][0] == 20.0
    assert [s[0] for s in out if s[2][0] == 60] == [10.0, 10.5, 11.0]


def test_to_beats_leaves_silent_cells_empty():
    out = beatgrid.to_beats([(1.0, 1.4, (60,))], [1.0, 1.5, 2.0])
    assert [s[0] for s in out] == [1.0]


def test_grid_sidecar_roundtrip(tmp_path):
    audio = tmp_path / "a.ogg"
    audio.write_bytes(b"x")
    assert beatgrid.load(audio) is None
    beatgrid.save(audio, [1.0, 0.5, 2.0], 128.0, "beatsaver:1")
    assert beatgrid.load(audio) == {"onsets": [0.5, 1.0, 2.0], "bpm": 128.0}
    assert beatgrid.has_grid(str(audio))


def test_beatmap_method_uses_the_grid_next_to_the_audio(tmp_path, monkeypatch):
    src = tmp_path / "song.wav"
    write_wav(src, sine(220, 4.0, 0.5))
    monkeypatch.setattr(pipeline, "notes_from", lambda p: [Note(0.4, 3.2, 69, 0.8)])
    with pytest.raises(ValueError, match="BeatSaver"):
        pipeline.process(str(src), tmp_path / "w", None, "mix", method="beatmap")
    beatgrid.save(src, [0.5, 1.0, 1.5, 2.0], 120.0)
    r = pipeline.process(str(src), tmp_path / "w", None, "mix", method="beatmap")
    notes = json.loads(r.notes_file.read_text())["current"]
    assert [n["start"] for n in notes][:4] == [0.5, 1.0, 1.5, 2.0] and r.bpm == 120.0
    # trecho: a grade acompanha o corte (o tempo da saída começa no início do trecho)
    r = pipeline.process(
        str(src), tmp_path / "w", None, "mix", method="beatmap", start=1.0, end=3.0
    )
    notes = json.loads(r.notes_file.read_text())["current"]
    assert [round(n["start"], 3) for n in notes][:2] == [0.0, 0.5]


def test_smart_plan_adds_the_map_grid_only_with_a_map(monkeypatch):
    monkeypatch.setattr("coil_prep.web.app.can_separate", lambda: True)
    plain = [(s, m) for s, _, m, _, _ in batch_plan(False, ["mix"], ["smart"])]
    beats = [(s, m) for s, _, m, _, _ in batch_plan(False, ["mix"], ["smart"], beats=True)]
    assert "beatmap" not in {m for _, m in plain}
    assert beats == [*plain, ("other", "beatmap"), ("mix", "beatmap")]
    monkeypatch.setattr("coil_prep.web.app.can_separate", lambda: False)
    lite = [(s, m) for s, _, m, _, _ in batch_plan(False, ["mix"], ["smart"], beats=True)]
    assert lite[-1] == ("mix", "beatmap") and ("other", "beatmap") not in lite


def test_beatsaver_generate_saves_audio_and_grid(tmp_path, monkeypatch):
    song = {
        "title": "Megalovania",
        "artist": "Toby Fox",
        "bpm": 120.0,
        "audio": b"OggS",
        "ext": ".ogg",
        "onsets": [1.0, 1.5],
        "difficulty": "Expert",
    }
    monkeypatch.setattr(beatsaver, "download", lambda map_id: song)
    monkeypatch.setattr("coil_prep.web.app.can_separate", lambda: False)
    client = TestClient(create_app(tmp_path / "data"))
    r = client.post("/api/beatsaver/generate", json={"id": "3d9af", "methods": "beatmap"})
    assert r.status_code == 200, r.text
    job = r.json()["jobs"][0]
    assert job["variant"] == "ritmo do Beat Saber"
    audio = tmp_path / "data" / "input" / job["source"].rsplit("/", 1)[-1]
    assert audio.name.startswith("Toby_Fox_-_Megalovania-") and audio.suffix == ".ogg"
    assert beatgrid.load(audio)["onsets"] == [1.0, 1.5]
    entry = client.get("/api/history").json()["entries"][0]
    assert entry["origin"] == "BeatSaver"
    assert (
        client.post("/api/beatsaver/generate", json={"id": "1", "methods": "x"}).status_code == 422
    )


def test_beatmap_without_a_map_is_refused(tmp_path):
    client = TestClient(create_app(tmp_path / "data"))
    write_wav(tmp_path / "a.wav", sine(220, 1.0))
    wav = (tmp_path / "a.wav").read_bytes()
    r = client.post(
        "/api/batches", data={"stems": "mix", "methods": "beatmap"}, files={"file": ("a.wav", wav)}
    )
    assert r.status_code == 422 and "BeatSaver" in r.json()["detail"]


# --- Chorus Encore: .sng -> notes.mid -> só as trilhas com altura ---


def rb_midi() -> bytes:
    mid = mido.MidiFile(type=1, ticks_per_beat=480)
    tempo = mido.MidiTrack([mido.MetaMessage("set_tempo", tempo=500000, time=0)])
    mid.tracks.append(tempo)

    def track(name, notes):
        t = mido.MidiTrack([mido.MetaMessage("track_name", name=name)])
        for n in notes:
            t.append(mido.Message("note_on", note=n, velocity=100, time=0))
            t.append(mido.Message("note_off", note=n, velocity=0, time=240))
        return t

    # voz: 10 sílabas com altura + marcas de frase (105) e percussão (96) que não são notas
    mid.tracks.append(track("PART VOCALS", [105, 96, *range(60, 70)]))
    mid.tracks.append(track("PART GUITAR", [96, 97, 98] * 5))  # botões, não notas
    mid.tracks.append(track("PART REAL_KEYS_X", [50, 52]))  # poucas notas: não entra
    buf = io.BytesIO()
    mid.save(file=buf)
    return buf.getvalue()


def sng(files: dict[str, bytes], mask: bytes = bytes(range(7, 23))) -> bytes:
    meta = {"name": "Teste", "artist": "Banda"}
    head = b"SNGPKG" + struct.pack("<I", 1) + mask
    body = b"".join(
        struct.pack("<i", len(k)) + k.encode() + struct.pack("<i", len(v)) + v.encode()
        for k, v in meta.items()
    )
    head += struct.pack("<QQ", len(body) + 8, len(meta)) + body
    entries, blobs = b"", b""
    table = sum(1 + len(n) + 16 for n in files)
    pos = len(head) + 16 + table + 8
    for name, data in files.items():
        entries += (
            bytes([len(name)]) + name.encode() + struct.pack("<QQ", len(data), pos + len(blobs))
        )
        blobs += encore.unmask(data, mask)  # o XOR é simétrico
    head += struct.pack("<QQ", table + 8, len(files)) + entries
    return head + struct.pack("<Q", len(blobs)) + blobs


def test_encore_reads_header_and_only_the_notes_mid(monkeypatch, tmp_path):
    raw = sng({"song.opus": b"\0" * 5000, "notes.mid": rb_midi()})
    asked = []

    def ranged(url, start, length):
        asked.append((start, length))
        return raw[start : start + length]

    monkeypatch.setattr(encore, "_range", ranged)
    data = encore.download("13f1cda0cb1d12e9591cd5e522840eff")
    assert asked[0][0] == 0 and asked[-1][1] == len(rb_midi())  # o áudio nunca é pedido
    (tmp_path / "m.mid").write_bytes(data)
    parts = read_midi_parts(tmp_path / "m.mid")
    assert len(parts) == 1 and parts[0].name.startswith("Voz (melodia cantada)")
    assert [n.pitch for n in parts[0].notes] == list(range(60, 70))


def test_encore_refuses_charts_without_pitched_tracks(monkeypatch):
    mid = mido.MidiFile(type=1)
    mid.tracks.append(mido.MidiTrack([mido.MetaMessage("track_name", name="PART GUITAR")]))
    buf = io.BytesIO()
    mid.save(file=buf)
    with pytest.raises(ValueError, match="altura"):
        encore.melody_midi(buf.getvalue())
    raw = sng({"notes.chart": b"[Song]"})
    monkeypatch.setattr(encore, "_range", lambda url, start, length: raw[start : start + length])
    with pytest.raises(ValueError, match="notes.mid"):
        encore.download("13f1cda0cb1d12e9591cd5e522840eff")
    with pytest.raises(ValueError):
        encore.sng_url("../x")
    assert encore.sng_url("a" * 32, 2, True).endswith("charts/v2/" + "a" * 32 + "_novideo.sng")


def test_encore_search_keeps_only_charts_with_vocals():
    data = {
        "found": 2,
        "data": [
            {
                "md5": "a" * 32,
                "name": "Com voz",
                "artist": "X",
                "charter": "<b>Fã</b>",
                "song_length": 61000,
                "notesData": {"hasVocals": True, "instruments": ["guitar"]},
            },
            {"md5": "b" * 32, "name": "Sem voz", "notesData": {"hasVocals": False}},
        ],
    }
    r = encore.parse_search(data)
    assert [s["title"] for s in r["results"]] == ["Com voz"] and r["results"][0]["charter"] == "Fã"
    item = library._encore_item(r["results"][0])
    assert item["detail"] == "1:01 · chart de Fã" and item["action"]["body"]["md5"] == "a" * 32


# --- UltraStar: .txt do karaokê -> .mid ---

USDX = """#TITLE:Música
#ARTIST:Banda
#BPM:150
#GAP:1000
: 0 4 0 Lá
* 4 4 2 lá
F 8 4 5 (fala)
- 12
: 16 8 -3 fim
E
"""


def test_ultrastar_parses_pitched_notes_in_seconds():
    song = ultrastar.parse(USDX)
    beat = 60 / (150 * 4)  # o #BPM é um quarto do real
    assert song["title"] == "Música" and song["artist"] == "Banda"
    want = [
        (1.0, 1.0 + 4 * beat, 60),
        (1.0 + 4 * beat, 1.0 + 8 * beat, 62),
        (1.0 + 16 * beat, 1.0 + 24 * beat, 57),  # a fala (F) não tem altura
    ]
    got = song["voices"]["P1"]
    assert [p for *_, p in got] == [p for *_, p in want]
    assert [t for a, b, _ in got for t in (a, b)] == pytest.approx(
        [t for a, b, _ in want for t in (a, b)]
    )


def test_ultrastar_relative_mode_and_duet():
    rel = "#BPM:100\n#RELATIVE:yes\n: 0 2 0 a\n- 4 4\n: 0 2 1 b\nE\n"
    beat = 60 / 400
    assert [n[0] for n in ultrastar.parse(rel)["voices"]["P1"]] == [0.0, 4 * beat]
    duet = "#TITLE:D\n#BPM:100\nP1\n: 0 2 0 a\nP2\n: 0 2 4 b\nE\n"
    assert set(ultrastar.parse(duet)["voices"]) == {"P1", "P2"}
    with pytest.raises(ValueError, match="BPM"):
        ultrastar.parse("#TITLE:x\n: 0 1 0 a\n")


def test_ultrastar_upload_becomes_midi(tmp_path):
    client = TestClient(create_app(tmp_path / "data"))
    r = client.post(
        "/api/batches",
        data={"stems": "mix"},
        files={"file": ("Banda - Música.txt", USDX.encode("cp1252"))},
    )
    assert r.status_code == 200, r.text
    assert r.json()["jobs"][0]["source"].endswith(".mid")
    parts = read_midi_parts(next((tmp_path / "data" / "input").glob("*.mid")))
    assert [n.pitch for n in parts[0].notes] == [60, 62, 57]
    bad = client.post("/api/batches", data={"stems": "mix"}, files={"file": ("x.txt", b"oi")})
    assert bad.status_code == 422
