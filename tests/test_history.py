"""Histórico das músicas usadas, biblioteca de populares e título legível do lote."""

import time

from fastapi.testclient import TestClient

from coil_prep import bitmidi, history, library, midis101, xivmidi
from coil_prep.web.app import create_app, display_title
from coil_prep.web.jobs import JobManager

M101_HOME = """
<h2 class="topdownloads">Top Downloads (this week)</h2>
<div class="midi-list">
  <p class="link"><a href="/free-midi/37506-wham-last-christmas">Wham  Last Christmas</a></p>
  <p class="info">File Size: 49.42 KB, Downloaded 6222 times, Added: Jul, 03 2011</p>
  <p class="link"><a href="/free-midi/10109-mariah-carey-all-i-want">Mariah Carey All I Want</a></p>
  <p class="info">File Size: 63 KB, Downloaded 8923 times, Added: Nov, 10 2010</p>
</div>
"""

XIV_CARD = (
    '<div class="file-card"><a class="btn btn-ghost" href="/files/'
    'aa56831d-666b-49e7-a77a-e5efd7b93744">Details</a>'
    '<button class="file-card-title" title="Beethoven - Virus"></button>'
    '<span class="file-card-instrument">Piano</span>'
    '<span class="file-card-stat"><svg viewBox="0 0 16 16"><path d="M8 2"></path></svg>649</span>'
    '<span class="file-card-stat"><svg><path></path></svg>0</span>'
    '<div aria-label="Arranged for 1 player"></div></div>'
)


def test_record_moves_to_the_top_and_counts_uses(tmp_path):
    history.record(tmp_path, "arquivo", "/x/a.mid", "A")
    history.record(tmp_path, "acervo", "/x/b.mid", "B", "Midis101")
    history.record(tmp_path, "arquivo", "/x/a.mid", "A")
    entries = history.load(tmp_path)
    assert [e["title"] for e in entries] == ["A", "B"]
    assert entries[0]["uses"] == 2 and entries[1]["origin"] == "Midis101"
    assert not entries[0]["available"]  # o arquivo não existe


def test_link_gets_the_local_audio_and_the_video_title(tmp_path):
    url = "https://www.youtube.com/watch?v=abc"
    history.record(tmp_path, "link", url, url)
    wav = tmp_path / "input" / "Rick_Astley_-_Never [abc].wav"
    wav.parent.mkdir()
    wav.write_bytes(b"RIFF")
    trimmed = wav.with_name("Rick_Astley_-_Never [abc].30-90.wav")
    history.resolve_link(tmp_path, url, trimmed)  # o trecho aponta para o arquivo inteiro
    entry = history.load(tmp_path)[0]
    assert entry["title"] == "Rick Astley - Never" and entry["cached"]
    assert history.source_of(tmp_path, entry["id"])[1] == str(wav)
    history.record(tmp_path, "link", url, url)  # usar de novo não perde o título
    assert history.load(tmp_path)[0]["title"] == "Rick Astley - Never"


def test_remove_and_missing_file(tmp_path):
    history.record(tmp_path, "arquivo", str(tmp_path / "sumiu.mid"), "Sumiu")
    entry = history.load(tmp_path)[0]["id"]
    try:
        history.source_of(tmp_path, entry)
        raise AssertionError("devia falhar")
    except ValueError:
        pass
    assert history.remove(tmp_path, entry) and not history.load(tmp_path)


def test_history_endpoints_generate_again_without_downloading(tmp_path, monkeypatch):
    seen = []

    def fake(source, data_dir, profile, stem, progress=None, **kw):
        seen.append((source, kw.get("method", "melody"), kw.get("graded", False)))
        raise ValueError("sem áudio de verdade")

    monkeypatch.setattr(midis101, "download", lambda slug: b"MThd" + b"\0" * 20)
    c = TestClient(create_app(tmp_path / "data", JobManager(tmp_path / "data", fake)))
    r = c.post("/api/midis101/generate", json={"slug": "1-a-b", "title": "Blue (Da Ba Dee)"})
    assert r.status_code == 200
    entries = c.get("/api/history").json()["entries"]
    assert entries[0]["title"] == "Blue (Da Ba Dee)" and entries[0]["origin"] == "Midis101"
    assert entries[0]["kind"] == "acervo" and entries[0]["cached"]

    monkeypatch.setattr(midis101, "download", lambda slug: (_ for _ in ()).throw(OSError()))
    r = c.post(f"/api/history/{entries[0]['id']}/generate", json={"methods": "smart"})
    assert r.status_code == 200 and len(r.json()["jobs"]) == 4  # inteligente de arquivo de notas
    for _ in range(100):
        if len(seen) >= 6:
            break
        time.sleep(0.05)
    assert all(src.endswith(".mid") for src, _, _ in seen)
    assert [g for *_, g in seen[-4:]] == [True] * 4
    assert c.get("/api/history").json()["entries"][0]["uses"] == 2

    assert c.delete(f"/api/history/{entries[0]['id']}").status_code == 200
    assert c.post(f"/api/history/{entries[0]['id']}/generate", json={}).status_code == 404


def test_upload_and_link_go_to_the_history(tmp_path):
    def fake(source, data_dir, profile, stem, progress=None, **kw):
        raise ValueError("sem áudio de verdade")

    c = TestClient(create_app(tmp_path / "data", JobManager(tmp_path / "data", fake)))
    c.post("/api/batches", data={"url": "https://a/b", "stems": "mix", "methods": "auto"})
    c.post(
        "/api/batches",
        data={"stems": "mix", "methods": "melody"},
        files={"file": ("Minha_Música.mp3", b"ID3" + b"\0" * 64)},
    )
    entries = c.get("/api/history").json()["entries"]
    assert [(e["kind"], e["title"]) for e in entries] == [
        ("arquivo", "Minha Música"),
        ("link", "https://a/b"),
    ]


def test_display_title_drops_what_the_app_adds():
    assert display_title("Blue_(Da_Ba_Dee)-1a2b3c4d.mid") == "Blue (Da Ba Dee)"
    assert display_title("Rick_Astley [dQw4w9WgXcQ].30-90.wav") == "Rick Astley"
    assert display_title("voz-1a2b3c4d.rec.wav") == "voz"


def test_popular_parsers():
    top = midis101.parse_popular(M101_HOME)
    assert top[0] == {"slug": "37506-wham-last-christmas", "title": "Wham Last Christmas",
                      "downloads": 6222}  # fmt: skip
    assert len(top) == 2
    assert midis101.parse_popular("<html></html>") == []
    card = xivmidi.parse_search(XIV_CARD)["results"][0]
    assert card["downloads"] == 649 and card["title"] == "Beethoven - Virus"


def test_popular_shelves_survive_a_broken_source(monkeypatch):
    library._popular_cache.clear()
    monkeypatch.setattr(
        midis101, "popular", lambda: [{"slug": "1-a", "title": "A", "downloads": 1200}]
    )
    monkeypatch.setattr(xivmidi, "popular", lambda: (_ for _ in ()).throw(OSError()))
    monkeypatch.setattr(
        bitmidi, "popular", lambda: [{"name": "Song.mid", "url": "https://bitmidi.com/x"}]
    )
    monkeypatch.setattr(library.coilmidi, "index", list)
    shelves = {s["id"]: s for s in library.popular()["shelves"]}
    assert shelves["week"]["results"][0]["detail"] == "1.200 downloads no total"
    assert shelves["solo"]["error"] and not shelves["solo"]["results"]
    assert shelves["bitmidi"]["results"][0]["title"] == "Song"
    assert shelves["bitmidi"]["results"][0]["action"]["type"] == "link"
    assert len(shelves["classic"]["results"]) >= 10
    library._popular_cache.clear()


def fake_shelves(monkeypatch, calls: list, gate=None):
    """Todas as prateleiras com um construtor falso que conta as chamadas."""

    def build(key):
        def run():
            calls.append(key)
            if gate is not None:
                gate.wait(5)
            return [{"title": f"{key} {len(calls)}"}]

        return run

    shelves = {k: (*v[:3], build(k)) for k, v in library.SHELVES.items()}
    monkeypatch.setattr(library, "SHELVES", shelves)
    library._popular_cache.clear()
    library._building.clear()


def test_warm_fills_the_shelves_before_the_first_visit(monkeypatch):
    calls: list = []
    fake_shelves(monkeypatch, calls)
    library.warm()
    for f in list(library._building.values()):
        f.result(timeout=5)
    before = len(calls)
    shelves = library.popular()["shelves"]
    assert before == len(library.SHELVES) and len(calls) == before  # a visita não foi aos sites
    assert all(s["results"] and "error" not in s for s in shelves)
    library._popular_cache.clear()


def test_visits_during_the_build_share_the_same_request(monkeypatch):
    import threading

    calls: list = []
    gate = threading.Event()
    fake_shelves(monkeypatch, calls, gate)
    library.warm()
    visits = [threading.Thread(target=library.popular) for _ in range(3)]
    for t in visits:
        t.start()
    gate.set()
    for t in visits:
        t.join(10)
    assert sorted(calls) == sorted(library.SHELVES)  # cada site, uma vez só
    library._popular_cache.clear()


def test_stale_shelf_shows_the_old_list_while_it_refreshes(monkeypatch):
    calls: list = []
    fake_shelves(monkeypatch, calls)
    old = {"id": "week", "title": "x", "results": [{"title": "antiga"}]}
    for k in library.SHELVES:
        library._popular_cache[k] = (time.monotonic() - library.POPULAR_TTL - 1, old | {"id": k})
    shelves = library.popular()["shelves"]
    assert all(s["results"][0]["title"] == "antiga" for s in shelves)  # resposta na hora
    for f in list(library._building.values()):
        f.result(timeout=5)
    fresh = library.popular()["shelves"]
    assert all(s["results"][0]["title"] != "antiga" for s in fresh)
    library._popular_cache.clear()
