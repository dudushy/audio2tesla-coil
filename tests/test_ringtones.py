"""Acervos de melodias prontas: toques RTTTL, MIDIs para bobina/disquete e Midis101."""

import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from coil_prep import coilmidi, midis101, ringtones
from coil_prep.web.app import create_app
from tests.test_web import midi_bytes, wait_done

MARIO = "SuperMar:d=4,o=5,b=120:8e6,8e6,8p,8e6,8p,8c6,4e6,g6.,h,p,16c#7"


def test_rtttl_parse_follows_the_nokia_defaults():
    notes, total = ringtones.parse(MARIO)
    # b=120: semibreve = 2 s; colcheia = 0,25 s; "g6." = semínima pontuada = 0,75 s
    assert [p for _, _, p in notes] == [88, 88, 88, 84, 88, 91, 83, 97]  # h = si; c#7 = 97
    assert notes[2][0] == pytest.approx(0.75)  # depois de duas colcheias e uma pausa
    assert notes[5][1] - notes[5][0] == pytest.approx(0.75)
    assert total == pytest.approx(3.875)  # 6 colcheias + 2 semínimas + 1 pontuada + 1 semicolcheia


def test_rtttl_rejects_text_without_notes():
    with pytest.raises(ValueError):
        ringtones.parse("so um nome")
    with pytest.raises(ValueError, match="sem notas"):
        ringtones.parse("x:d=4,o=5,b=100:p,p")


def _zip(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr(name, text)
    return buf.getvalue()


@pytest.fixture
def fake_sources(monkeypatch):
    tree = {"tree": [
        {"type": "blob", "path": "ArcadeTones/NES/Zelda - Overworld.txt"},
        {"type": "blob", "path": "Unsorted 10k Song Archive.zip"},
        {"type": "blob", "path": "README.md"},
    ]}  # fmt: skip
    zips = {
        "rtttl.zip": _zip({"0071.txt": "Tetris:d=4,o=5,b=160:e6,8b,8c6"}),
        "rtttl2.zip": _zip({"Abba - Dancing Queen .txt": "DQ:d=8,o=5,b=100:a,b,c6"}),
        "rtttl3.zip": _zip({"Abba - Dancing Queen.txt": "dup:d=8,o=5,b=100:a"}),
    }
    asked = []

    def get(url, limit, accept="*/*"):
        asked.append(url)
        if url.startswith(ringtones.PICAXE):
            return zips[url.rsplit("/", 1)[-1]]
        if "api.github.com" in url:
            return json.dumps(tree).encode()
        return b"Zelda:d=4,o=5,b=120:a,b"

    monkeypatch.setattr(ringtones, "_get", get)
    monkeypatch.setattr(ringtones, "_index", (0.0, []))
    ringtones._texts.clear()
    return asked


def test_ringtone_index_merges_sources_and_skips_duplicates(fake_sources):
    titles = [s["title"] for s in ringtones.index()]
    assert titles == ["Abba - Dancing Queen", "Tetris", "Zelda - Overworld"]  # 0071 -> nome interno
    assert ringtones.search("zelda")["results"][0]["group"] == "NES"
    title, text = ringtones.get("flipper/ArcadeTones/NES/Zelda - Overworld.txt")
    assert title == "Zelda - Overworld" and text.startswith("Zelda:")
    with pytest.raises(ValueError):
        ringtones.get("picaxe/nao/existe.txt")


def test_ringtone_generate_endpoint(fake_sources, tmp_path):
    client = TestClient(create_app(tmp_path / "data"))
    rid = ringtones.search("tetris")["results"][0]["id"]
    r = client.post("/api/ringtones/generate", json={"id": rid})
    assert r.status_code == 200, r.text
    job = r.json()["jobs"][0]
    assert job["source"].startswith("Tetris-")
    assert wait_done(client, job["id"])["status"] == "done"
    assert client.post("/api/ringtones/generate", json={"id": "x"}).status_code == 422


def test_coilmidi_lists_midis_of_both_repositories(monkeypatch, tmp_path):
    trees = {
        "teslaworksumn/tesla-coil-midi": [
            {"type": "blob", "path": "Songs/ACDC - Thunderstruck.mid"}
        ],
        "coon42/Floppy-Music--midis-": [
            {"type": "blob", "path": "midis/3 Part/Mario.MID"},
            {"type": "blob", "path": "midis/notes.txt"},
        ],
    }
    data = midi_bytes(tmp_path)

    def get(url, limit, accept="*/*"):
        for repo, tree in trees.items():
            if repo in url and "api.github.com" in url:
                return json.dumps({"tree": tree}).encode()
        return data

    monkeypatch.setattr(coilmidi, "_get", get)
    monkeypatch.setattr(coilmidi, "_index", (0.0, []))
    assert [s["title"] for s in coilmidi.index()] == ["ACDC - Thunderstruck", "Mario"]
    assert coilmidi.search("3 part")["results"][0]["group"] == "drives de disquete"
    client = TestClient(create_app(tmp_path / "data"))
    r = client.post(
        "/api/coilmidi/generate", json={"source": "tesla", "path": "Songs/ACDC - Thunderstruck.mid"}
    )
    assert r.status_code == 200, r.text
    assert wait_done(client, r.json()["jobs"][0]["id"])["status"] == "done"
    bad = {"source": "tesla", "path": "../segredo.mid"}
    assert client.post("/api/coilmidi/generate", json=bad).status_code == 422


MIDIS101_PAGE = """<table>
<tr><td><a href="/free-midi/91158-dancing-queen">dancing_queen</a></td></tr>
<tr><td><a href="/free-midi/90878-somebody-to-love-queen">Somebody_To_Love_Queen</a></td></tr>
<tr><td><a href="/free-midi/91158-dancing-queen">dancing_queen</a></td></tr>
</table><ul class="pagination"><li><a class="page-link" href="/search/queen/pg-1">1</a></li>
<li><a class="page-link" href="/search/queen/pg-2">2</a></li></ul>"""


def test_midis101_parse_and_download(monkeypatch, tmp_path):
    r = midis101.parse_search(MIDIS101_PAGE, 0)
    assert r == {
        "results": [
            {"slug": "91158-dancing-queen", "title": "dancing queen"},
            {"slug": "90878-somebody-to-love-queen", "title": "Somebody To Love Queen"},
        ],
        "has_next": True,
    }
    assert not midis101.parse_search(MIDIS101_PAGE, 1)["has_next"]
    data = midi_bytes(tmp_path)
    monkeypatch.setattr(midis101, "_get", lambda url, limit: data if "/download/" in url else b"x")
    client = TestClient(create_app(tmp_path / "data"))
    r = client.post(
        "/api/midis101/generate", json={"slug": "91158-dancing-queen", "title": "dancing queen"}
    )
    assert r.status_code == 200, r.text
    assert wait_done(client, r.json()["jobs"][0]["id"])["status"] == "done"
    assert client.post("/api/midis101/generate", json={"slug": "../x"}).status_code == 422
    monkeypatch.setattr(midis101, "_get", lambda url, limit: b"<html>")
    with pytest.raises(ValueError, match="MIDI"):
        midis101.download("1-x")
