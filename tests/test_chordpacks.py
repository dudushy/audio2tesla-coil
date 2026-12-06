from itertools import pairwise

import pytest
from fastapi.testclient import TestClient

from coil_prep import chordpacks, library, sitelinks
from coil_prep.midi import read_midi_parts
from coil_prep.web.app import create_app
from tests.test_web import wait_done

MAJ, MIN = chordpacks.MAJOR_SCALE, chordpacks.MINOR_SCALE


def test_chord_follows_mingus_rules():
    assert chordpacks.chord("I", MAJ) == [0, 4, 7]
    assert chordpacks.chord("ii", MAJ) == chordpacks.chord("II", MAJ) == [2, 5, 9]  # caixa não muda
    assert chordpacks.chord("V7", MAJ) == [7, 11, 14, 17]  # tétrade da escala
    assert chordpacks.chord("iii", MIN) == [3, 7, 10]  # III da menor natural é maior
    assert chordpacks.chord("bVIIM", MAJ) == [10, 14, 17]
    assert chordpacks.chord("#IVdim", MAJ) == [6, 9, 12]
    assert chordpacks.chord("I/bVII", MAJ) == [-2, 0, 4, 7]  # baixo embaixo
    with pytest.raises(ValueError):
        chordpacks.chord("Ixyz", MAJ)


def test_whole_pack_is_understood():
    cat = chordpacks.catalog()
    assert len(cat) == 194  # 50 maiores + 60 menores + 84 modais, nenhuma descartada
    assert len({p["id"] for p in cat}) == len(cat)


def test_search_by_mood_numerals_and_key():
    r = chordpacks.search("Am triste")
    assert r["total"] > 0
    assert all(
        p["mode"] == "minor" and p["key"] == "A" and "Sad" in p["tags"] for p in r["results"]
    )
    assert chordpacks.search("sad")["total"] == chordpacks.search("TRISTE")["total"]
    seq = chordpacks.search("I V vi IV")["results"]
    assert [p["numerals"] for p in seq] == [["I", "V", "vi", "IV"]]  # exato, não "I iii IV vi"
    g = chordpacks.search("G alegre raiz")["results"][0]
    assert g["key"] == "G" and g["style"] == "root" and g["mode"] != "minor"
    assert chordpacks.search("bohemian rhapsody")["total"] == 0
    assert "MIT" in r["attribution"]
    with pytest.raises(ValueError):
        chordpacks.search("  ")


def test_arpeggio_is_one_voice_and_root_follows_bass():
    segs = chordpacks.segments("major:0", "C", "arpeggio")
    assert all(b <= c for (_, b, _), (c, _, _) in pairwise(segs))  # 1 nota por vez
    first_bar = {p[0] for a, _, p in segs if a < 2.4}
    assert first_bar == {60, 64, 67, 72}  # C E G C'
    roots = chordpacks.segments("major:4", "D", "root")  # I iii IV vi
    n = len(chordpacks.get("major:4")["numerals"])
    assert [p[0] for _, _, p in roots[:n]] == [62, 66, 67, 71]
    assert len(roots) == n * chordpacks.LOOPS
    with pytest.raises(ValueError):
        chordpacks.segments("major:0", "H")
    with pytest.raises(ValueError):
        chordpacks.segments("major:9999")


def test_midi_bytes_is_a_single_part(tmp_path):
    path = tmp_path / "p.mid"
    path.write_bytes(chordpacks.midi_bytes("modal:3", "Eb", "root"))
    parts = read_midi_parts(path)
    assert len(parts) == 1 and parts[0].notes


def test_library_entries_and_generate_endpoint(tmp_path):
    r = library._chords("I V vi IV", 0)
    item = r["results"][0]
    assert item["action"]["body"] == {"id": "major:18", "key": "C", "style": "arpeggio"}
    assert item["title"] == "C - I V vi IV - arpejo"
    client = TestClient(create_app(tmp_path / "data"))
    res = client.post("/api/chords/generate", json=item["action"]["body"])
    assert res.status_code == 200, res.text
    assert wait_done(client, res.json()["jobs"][0]["id"])["status"] == "done"
    bad = client.post("/api/chords/generate", json={"id": "major:0", "key": "X"})
    assert bad.status_code == 422


def test_sitelinks_are_web_searches_only():
    r = library._sitelinks("mega man", 0)
    urls = [i["action"]["url"] for i in r["results"]]
    assert urls[0] == "https://duckduckgo.com/?q=site%3Avgmusic.com+mega+man"
    assert len(urls) == len(sitelinks.SITES) and all(
        i["action"]["type"] == "link" for i in r["results"]
    )
    assert library._sitelinks("mega man", 1)["results"] == []
