import pytest
from fastapi.testclient import TestClient

from coil_prep import spotify
from coil_prep.spotify import Track, find, is_spotify, parse_track, score, track_id
from coil_prep.web.app import create_app
from coil_prep.web.jobs import JobManager

ID = "4u7EnebtmKWzUH433cf5Qv"
LINK = f"https://open.spotify.com/intl-pt/track/{ID}?si=abc"
PAGE = """<html><head><meta property="og:title" content="Bohemian Rhapsody - Remastered 2011"/>
<meta property="og:description" content="Queen · A Night At The Opera · Song · 1975"/>
<meta name="music:duration" content="354"/></head></html>"""
SONG = Track("Bohemian Rhapsody - Remastered 2011", "Queen", 354)


def video(title, seconds, channel="Outro", id="x"):
    return {"id": id, "title": title, "duration": seconds, "channel": channel}


def test_reads_the_track_id_and_refuses_what_is_not_a_song():
    assert track_id(LINK) == track_id(f"https://open.spotify.com/track/{ID}") == ID
    for bad in ("album/" + ID, "playlist/" + ID, "episode/" + ID, "track/curto"):
        with pytest.raises(ValueError, match="álbum, playlist"):
            track_id(f"https://open.spotify.com/{bad}")
    with pytest.raises(ValueError, match="link curto"):
        track_id("https://spotify.link/abc")


def test_only_real_spotify_hosts_count():
    assert is_spotify(LINK) and is_spotify("https://spotify.link/x")
    assert not is_spotify("https://notspotify.com/track/x")
    assert not is_spotify("https://open.spotify.com.evil.io/track/x")
    assert not is_spotify("https://www.youtube.com/watch?v=x")


def test_parses_the_public_page():
    assert parse_track(PAGE) == SONG
    with pytest.raises(ValueError):
        parse_track("<html></html>")


def test_score_prefers_the_same_recording():
    same = score(SONG, video("Queen - Bohemian Rhapsody (Official Audio)", 355, "Queen Official"))
    clip = score(SONG, video("Queen – Bohemian Rhapsody (Official Video)", 360, "Queen Official"))
    assert same > clip
    for other in (
        video("Queen - Bohemian Rhapsody (Live Aid 1985)", 354),
        video("Bohemian Rhapsody - Queen (Karaoke)", 354),
        video("Queen - Bohemian Rhapsody", 420),  # duração de outra versão
        video("Queen - Bohemian Rhapsody", None),  # transmissão ao vivo
        video("Queen - We Will Rock You", 354),
        video("Bohemian Rhapsody", 354, "Panic"),  # outro artista
    ):
        assert score(SONG, other) is None, other


def test_version_words_are_fine_when_spotify_has_them():
    live = Track("Alive (Live)", "Pearl Jam", 300)
    assert score(live, video("Pearl Jam - Alive (Live)", 301)) is not None
    accents = Track("Águas de Março", "Elis Regina, Tom Jobim", 210)
    assert score(accents, video("Elis Regina - Aguas de Marco", 211)) is not None


def test_another_version_only_wins_when_the_original_is_missing():
    song = Track('Happy - From "Despicable Me 2"', "Pharrell Williams", 233)
    original = score(song, video("Pharrell Williams - Happy (Official Video)", 240))
    ballroom = score(song, video("Pharrell Williams - Happy [Ballroom Version]", 235))
    assert original > ballroom


def test_find_returns_the_best_video_or_says_what_to_do(monkeypatch):
    monkeypatch.setattr(spotify, "read_track", lambda url: SONG)
    found = [
        video("Queen - Bohemian Rhapsody (Official Video)", 360, "Queen Official", "clipe"),
        video("Queen - Bohemian Rhapsody (Audio)", 354, "Queen Official", "disco"),
    ]
    asked = []
    monkeypatch.setattr(spotify, "_search", lambda q, c: asked.append(q) or found)
    assert find(LINK).url.endswith("v=disco")
    assert asked == ["Queen Bohemian Rhapsody audio"]
    found.clear()
    with pytest.raises(ValueError, match="não achei no YouTube"):
        find(LINK)


def test_api_turns_the_spotify_link_into_the_video(tmp_path, monkeypatch):
    got = []

    def fake(source, data_dir, profile, stem, progress=None, **kw):
        got.append(source)
        raise ValueError("fim")

    c = TestClient(create_app(tmp_path, JobManager(tmp_path, fake)))
    yt = "https://www.youtube.com/watch?v=disco"
    monkeypatch.setattr(spotify, "find", lambda url, cookies: spotify.Match(yt, SONG))
    r = c.post("/api/batches", data={"url": LINK, "stems": "mix"})
    assert r.status_code == 200 and r.json()["jobs"][0]["source"] == yt
    assert c.get("/api/history").json()["entries"][0]["title"] == yt

    def fail(error):
        def run(url, cookies):
            raise error

        monkeypatch.setattr(spotify, "find", run)
        return c.post("/api/batches", data={"url": LINK, "stems": "mix"}).status_code

    assert fail(ValueError("álbum")) == 422 and fail(OSError()) == 502
