import time

import pytest
from fastapi.testclient import TestClient

from coil_prep import library, midisite, midiworld, noteblockworld, xivmidi
from coil_prep.web.app import create_app
from tests.test_web import midi_bytes, wait_done

MIDIWORLD_PAGE = """<ul>
<li>
Dancing Queen (ABBA) - <a href="https://www.midiworld.com/download/29" target="_blank">download</a>
<div id="audio-player29">x</div></li>
<li>
Bohemian Rhapsody &amp; more (Queen) - <a href="https://www.midiworld.com/download/6745" target="_blank">download</a>
</li><li>Sem artista - <a href="https://www.midiworld.com/download/7">download</a></li>
</ul><ul class="listing"><li><a href="https://www.midiworld.com/search/2/?q=queen" class="nomark">next »</a></li></ul>"""


def test_midiworld_parse_splits_title_and_artist():
    r = midiworld.parse_search(MIDIWORLD_PAGE)
    assert r["has_next"]
    assert r["results"] == [
        {"id": 29, "title": "Dancing Queen", "artist": "ABBA", "broken": False},
        {"id": 6745, "title": "Bohemian Rhapsody & more", "artist": "Queen", "broken": False},
        {"id": 7, "title": "Sem artista", "artist": "", "broken": False},
    ]


def test_midiworld_download_checks_id_and_content(monkeypatch):
    monkeypatch.setattr(midiworld, "_get", lambda url, limit: b"<html>erro</html>")
    midiworld._files.clear()
    with pytest.raises(ValueError):
        midiworld.download(-1)
    with pytest.raises(ValueError, match="não é um MIDI"):
        midiworld.download(5)


def test_noteblockworld_lists_public_songs_with_link(monkeypatch):
    page = {
        "total": 2,
        "content": [
            {"publicId": "abc", "title": "Zelda", "originalAuthor": "Nintendo", "duration": 61.4,
             "uploader": {"username": "fã"}, "visibility": "public"},
            {"publicId": "zzz", "title": "privada", "visibility": "private"},
        ],
    }  # fmt: skip
    monkeypatch.setattr(noteblockworld, "_get", lambda url: page)
    noteblockworld._cache.clear()
    r = noteblockworld.search("zelda")
    assert [s["url"] for s in r["results"]] == ["https://noteblock.world/song/abc"]
    assert r["results"][0]["author"] == "Nintendo" and not r["has_next"]


def test_unified_search_keeps_working_when_one_source_fails(monkeypatch):
    def ok(q, page):
        return {"results": [{"title": q, "subtitle": "", "detail": "", "action": {"type": "link", "url": "u"}}],
                "total": 1, "has_next": False}  # fmt: skip

    def broken(q, page):
        raise OSError("fora do ar")

    def slow(q, page):
        time.sleep(0.5)
        return ok(q, page)

    providers = dict.fromkeys(library.PROVIDERS, ok) | {"midiworld": broken, "bitmidi": slow}
    monkeypatch.setattr(library, "PROVIDERS", providers)
    monkeypatch.setattr(library, "TIMEOUT", 0.2)
    r = library.search("  zelda  ")
    by = {s["id"]: s for s in r["sources"]}
    assert r["query"] == "zelda" and set(by) == set(library.SOURCES)
    assert by["lakh"]["results"][0]["title"] == "zelda" and by["lakh"]["kind"] == "MIDI"
    assert by["midiworld"]["error"] and not by["midiworld"]["results"]
    assert "demorou" in by["bitmidi"]["error"]
    one = library.search("zelda", "lakh", 2)
    assert [s["id"] for s in one["sources"]] == ["lakh"] and one["sources"][0]["page"] == 2
    with pytest.raises(ValueError):
        library.search("x", "naoexiste")
    with pytest.raises(ValueError):
        library.search("   ")


def test_featured_classics_come_first_in_mutopia(monkeypatch):
    from coil_prep import scores

    monkeypatch.setattr(scores, "search", lambda q, start=0: {"results": [], "has_next": False})
    r = library._mutopia("elise", 0)
    assert r["results"][0]["title"] == "Für Elise"
    assert r["results"][0]["action"]["body"]["part"] == 16


def test_midiworld_generate_endpoint(monkeypatch, tmp_path):
    data = midi_bytes(tmp_path)
    monkeypatch.setattr(midiworld, "_get", lambda url, limit: data)
    midiworld._files.clear()
    client = TestClient(create_app(tmp_path / "data"))
    r = client.post(
        "/api/midiworld/generate", json={"id": 29, "title": "Dancing Queen", "artist": "ABBA"}
    )
    assert r.status_code == 200, r.text
    job = r.json()["jobs"][0]
    assert job["source"].startswith("ABBA_-_Dancing_Queen-")
    assert wait_done(client, job["id"])["status"] == "done"
    assert client.get("/api/library/search?q=").status_code == 422


def test_batch_with_separators_skips_identical_combinations(tmp_path):
    from coil_prep.web.app import batch_plan

    plan = batch_plan(
        False, ["vocals", "other", "piano", "mix"], ["melody"], ("demucs", "roformer")
    )
    got = [(s, sep, label) for s, _, _, sep, label in plan]
    assert got == [
        ("vocals", "demucs", "vocals · Demucs"),
        ("vocals", "roformer", "vocals · RoFormer"),
        ("other", "demucs", "other · Demucs"),  # RoFormer não separa "other": sairia igual
        ("piano", "demucs", "piano · Demucs"),
        ("mix", "demucs", "mix"),
    ]


def test_midiworld_broken_link_is_remembered_and_marked(monkeypatch):
    import urllib.error

    calls = []

    def gone(url, limit):
        calls.append(url)
        if "/download/" in url:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return MIDIWORLD_PAGE.encode()

    monkeypatch.setattr(midiworld, "_get", gone)
    midiworld._files.clear()
    midiworld._broken.clear()
    midiworld._cache.clear()
    with pytest.raises(ValueError, match="link quebrado"):
        midiworld.download(6745)
    with pytest.raises(ValueError, match="link quebrado"):
        midiworld.download(6745)
    assert sum("/download/" in c for c in calls) == 1  # não tenta de novo
    r = library._midiworld("queen", 0)
    queen = next(i for i in r["results"] if i["subtitle"] == "Queen")
    assert queen["action"]["type"] == "unavailable" and "indisponível" in queen["detail"]
    assert r["results"][0]["action"]["type"] == "generate"
    midiworld._broken.clear()


XIVMIDI_PAGE = (
    '<div class="files-grid"><div class="file-card"><div class="file-card-actions">'
    '<a class="btn btn-ghost" href="/files/74a54b93-67aa-4130-a02c-5379daaca4ce">Details</a></div>'
    '<button type="button" class="file-card-title" title="Dumb ways to die">'
    '<span class="file-card-title-text">Dumb ways to die</span></button>'
    '<p class="file-card-artist" title="Tangerine Kitty">Tangerine Kitty</p>'
    '<div class="file-card-instruments"><span class="file-card-instrument">Harp</span></div>'
    '<div class="bandsize-dots" role="img" aria-label="Arranged for 1 player"></div></div>'
    '<div class="file-card"><a class="btn btn-ghost" href="/files/d199c48a-da3e-4e73-be57-cafa21f27e46">'
    'Details</a><button type="button" class="file-card-title" title="Rock &amp; roll">x</button>'
    '</div></div><nav class="pagination"><span class="pagination-info">Page <!-- -->1<!-- --> of '
    '<!-- -->176</span><a href="/files?bandsize=1&page=2" class="btn btn-ghost">Next \u2192</a></nav>'
)


def test_xivmidi_parse_cards_and_pagination():
    r = xivmidi.parse_search(XIVMIDI_PAGE)
    assert r["has_next"] and r["pages"] == 176
    assert r["results"][0] == {
        "id": "74a54b93-67aa-4130-a02c-5379daaca4ce",
        "title": "Dumb ways to die",
        "artist": "Tangerine Kitty",
        "instruments": ["Harp"],
        "players": 1,
        "downloads": None,
    }
    assert r["results"][1]["title"] == "Rock & roll" and r["results"][1]["artist"] == ""


def test_xivmidi_search_builds_url_and_download_checks_id(monkeypatch):
    urls = []

    def fake(url, limit):
        urls.append(url)
        return XIVMIDI_PAGE.encode() if "/files?" in url else b"<html>erro</html>"

    monkeypatch.setattr(xivmidi, "_get", fake)
    xivmidi._cache.clear()
    xivmidi._files.clear()
    xivmidi.search("zelda theme", 2)
    assert urls[0] == "https://xivmidi.com/files?q=zelda+theme&bandsize=1&page=3"
    with pytest.raises(ValueError):
        xivmidi.download("../../etc/passwd")
    with pytest.raises(ValueError):
        xivmidi.download("74a54b93-67aa-4130-a02c-5379daaca4ce")  # resposta não é MIDI


def test_xivmidi_generate_endpoint(monkeypatch, tmp_path):
    data = midi_bytes(tmp_path)
    monkeypatch.setattr(xivmidi, "_get", lambda url, limit: data)
    xivmidi._files.clear()
    client = TestClient(create_app(tmp_path / "data"))
    r = client.post(
        "/api/xivmidi/generate",
        json={"id": "74a54b93-67aa-4130-a02c-5379daaca4ce", "title": "Dumb ways to die"},
    )
    assert r.status_code == 200, r.text
    assert wait_done(client, r.json()["jobs"][0]["id"])["status"] == "done"
    assert client.post("/api/xivmidi/generate", json={"id": "x"}).status_code == 422


MIDISITE_PAGE = (
    '<p class="m1">Results <b>1</b> to <b>10</b> out of <b>343</b></p>'
    '<p class="m2">Find sheet music for <a href="https://www.sheetmusicdirect.com/Search.aspx?'
    'query=zelda&amp;affiliate=67601">zelda</a></p>'
    '<p><b><a href="https://bitmidi.com/zelda-shop-mid">Download Zelda &amp; Link - Shop</a></b>'
    "<br />101405.mid<br />Zelda Shop.mid \u2014 Free MIDI \u2014 BitMidi</p>"
)


def test_midisite_parse_only_result_rows_and_paginates():
    r = midisite.parse_search(MIDISITE_PAGE, 0)
    assert r["total"] == 343 and r["has_next"]
    assert r["results"] == [
        {
            "url": "https://bitmidi.com/zelda-shop-mid",
            "title": "Zelda & Link - Shop",
            "file": "101405.mid",
            "host": "bitmidi.com",
        }
    ]
    assert not midisite.parse_search(MIDISITE_PAGE, 340)["has_next"]


def test_midisite_search_url_and_link_action(monkeypatch):
    urls = []
    monkeypatch.setattr(midisite, "_get", lambda url: urls.append(url) or MIDISITE_PAGE.encode())
    midisite._cache.clear()
    r = library._midisite("the legend of zelda", 2)
    assert urls == ["https://www.midisite.co.uk/?mode=search&t=the+legend+of+zelda&m=0&x=10&s=20"]
    assert r["results"][0]["action"] == {
        "type": "link",
        "url": "https://bitmidi.com/zelda-shop-mid",
    }
