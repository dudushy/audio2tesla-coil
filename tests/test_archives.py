"""Acervos de melodias e partituras: BiMMuDa, Bard Music Player, buzzer, Rock Corpus e Lieder.

Nenhum teste vai à rede: o `_get` de cada acervo é trocado por respostas montadas aqui.
"""

import io
import json
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from coil_prep import (
    bimmuda,
    bmpmidi,
    buzzersongs,
    gitrepo,
    importers,
    library,
    openscore,
    rockcorpus,
    sitelinks,
    tonetext,
)
from coil_prep.midi import read_midi_parts
from coil_prep.notation import to_midi
from coil_prep.web.app import create_app
from tests.test_importers import measure, note, score
from tests.test_web import midi_bytes, wait_done

ARDUINO = """
// comentário com NOTE_C1, 4 que não conta
#define REST 0
int tempo = 120;
int melody[] = {
  NOTE_C4,4, NOTE_CS4,8, REST,8, /* NOTE_D1,1, */
  NOTE_BB3,-4, NOTE_A4,2
};
"""
TONE_MELODY = """
int melody[] = { NOTE_C4, NOTE_G3, 0, NOTE_EB4|
  NOTE_C5 };
int noteDurations[] = { 4, 8, 8, 4 };
"""
BEEP = "beep -f 440 -l 500 -n -f 880 -l 250 -D 250 \\\n  -n -f 523.25 -l 100 -r 2 -d 50\nsleep 1\nbeep -f 262 -l 100"
M300 = "; Megalovania\nM300 S294 P200\nM300 S0 P100\nG4 P300\nM300 S587 P400 ; ré\nG1 X10\n"


@pytest.fixture(autouse=True)
def clean_caches(monkeypatch):
    """Cada teste começa sem lista guardada e sem esperar entre os pedidos."""
    monkeypatch.setattr(gitrepo, "_trees", {})
    monkeypatch.setattr(gitrepo, "MIN_INTERVAL", 0.0)
    for module in (bimmuda, buzzersongs, openscore, rockcorpus):
        monkeypatch.setattr(module, "_index", (0.0, []))
    monkeypatch.setattr(rockcorpus, "_songs", {})
    monkeypatch.setattr(rockcorpus, "_failed", 0.0)
    monkeypatch.setattr(rockcorpus, "MIN_INTERVAL", 0.0)
    monkeypatch.setattr(bmpmidi, "_cache", {})
    monkeypatch.setattr(bmpmidi, "_files", {})
    monkeypatch.setattr(bmpmidi, "MIN_INTERVAL", 0.0)


def notes_of(song):
    return [(round(a, 3), round(b, 3), p) for a, b, p in song.voices[0][1]]


# --- gitrepo ---


def test_gitrepo_lists_files_once_and_builds_the_raw_address(monkeypatch):
    calls = []

    def get(url, limit, accept="*/*"):
        calls.append(url)
        if "api.github.com" in url:
            return json.dumps(
                {"tree": [{"type": "blob", "path": "a/b c.mid"}, {"type": "tree", "path": "a"}, 7]}
            ).encode()
        return b"dados"

    monkeypatch.setattr(gitrepo, "_get", get)
    assert gitrepo.tree("dono/repo", "main") == ["a/b c.mid"]
    assert gitrepo.tree("dono/repo", "main") == ["a/b c.mid"] and len(calls) == 1
    assert gitrepo.raw("dono/repo", "main", "a/b c.mid", 10) == b"dados"
    assert calls[1] == "https://raw.githubusercontent.com/dono/repo/main/a/b%20c.mid"
    assert gitrepo.check_query("  Canção  DO mar ", 0) == ["cancao", "do", "mar"]
    for query, page in (("", 0), ("x" * 101, 0), ("ok", -1)):
        with pytest.raises(ValueError):
            gitrepo.check_query(query, page)
    # lista vencida e a API no limite de pedidos: vale a lista antiga; sem lista, o erro sobe
    monkeypatch.setattr(gitrepo, "TREE_TTL", 0.0)
    monkeypatch.setattr(gitrepo, "_get", lambda *a: (_ for _ in ()).throw(OSError("403")))
    assert gitrepo.tree("dono/repo", "main") == ["a/b c.mid"]
    with pytest.raises(OSError):
        gitrepo.tree("dono/outro", "main")
    page = gitrepo.paginate([{"n": i} for i in range(45)], 2)
    assert len(page["results"]) == 5 and page["total"] == 45 and not page["has_next"]


# --- BiMMuDa ---

SONGS_CSV = (
    "Title,Artist,Year,Position,Genre (Broad 1)\n"
    "Hey Jude,The Beatles,1968,1,Rock\n"
    '"Love Is Blue, again",Paul Mauriat,1968,2,Pop\n'
    "Rap Falado,MC Teste,2020,3,Rap\n"
    "Sem Ano,Alguém,mil,1,Pop\n"
    "Lose Control,Teddy Swims,2024,1,Pop\n"
)
MELODIES_CSV = "Melody ID,Type\n1968_01_1,verse\n1968_01_2,chorus\n1968_02_1,N/A\n2024_01_1,verse\n"


def fake_bimmuda(monkeypatch, midi):
    urls = []

    def get(url, limit, accept="*/*"):
        urls.append(url)
        if url.endswith("per_song_metadata.csv"):
            return SONGS_CSV.encode()
        if url.endswith("per_melody_metadata.csv"):
            return MELODIES_CSV.encode()
        return midi

    monkeypatch.setattr(gitrepo, "_get", get)
    return urls


def test_bimmuda_lists_only_songs_with_a_melody_and_searches_by_year(monkeypatch, tmp_path):
    urls = fake_bimmuda(monkeypatch, midi_bytes(tmp_path))
    songs = bimmuda.index()
    assert [(s["title"], s["year"]) for s in songs] == [
        ("Lose Control", 2024),
        ("Hey Jude", 1968),
        ("Love Is Blue, again", 1968),
    ]  # mais recente primeiro; o rap sem melodia e a linha sem ano ficam de fora
    assert songs[1]["path"] == "bimmuda_dataset/1968/1/1968_01_full.mid"
    assert not any("api.github.com" in u for u in urls)  # não gasta o limite da API
    assert [s["title"] for s in bimmuda.search("beatles 1968")["results"]] == ["Hey Jude"]
    assert bimmuda.search("1968")["total"] == 2
    song, data = bimmuda.download(songs[1]["path"])
    assert song["artist"] == "The Beatles" and data.startswith(b"MThd")
    assert urls[-1].endswith("/main/bimmuda_dataset/1968/1/1968_01_full.mid")
    with pytest.raises(ValueError, match="não encontrada"):
        bimmuda.download("bimmuda_dataset/../../segredo.mid")


def test_bimmuda_refuses_a_download_that_is_not_midi(monkeypatch):
    fake_bimmuda(monkeypatch, b"<html>404</html>")
    with pytest.raises(ValueError, match="não é um MIDI"):
        bimmuda.download(bimmuda.index()[0]["path"])


def test_bimmuda_endpoint_generates_with_artist_and_title(monkeypatch, tmp_path):
    fake_bimmuda(monkeypatch, midi_bytes(tmp_path))
    client = TestClient(create_app(tmp_path / "data"))
    body = {"path": "bimmuda_dataset/1968/1/1968_01_full.mid"}
    r = client.post("/api/bimmuda/generate", json=body)
    assert r.status_code == 200, r.text
    assert wait_done(client, r.json()["jobs"][0]["id"])["status"] == "done"
    entry = client.get("/api/history").json()["entries"][0]
    assert entry["title"] == "The Beatles - Hey Jude" and "Billboard" in entry["origin"]
    assert client.post("/api/bimmuda/generate", json={"path": "x.mid"}).status_code == 422


# --- Bard Music Player ---


def bmp_doc(song_id, title, artist="", downloads="1", size="solo", url=None):
    return {
        "id": song_id,
        "title": title,
        "artist": artist,
        "ensembleSize": size,
        "duration": "2:37",
        "downloads": downloads,
        "tracks": [{"name": "Harp", "instrument": "Harp"}],
        "url": url or f"https://bardmusicplayer.com/api/midis/file/{song_id}.mid",
    }


def test_bmpmidi_search_joins_title_and_artist_and_drops_bad_items(monkeypatch):
    urls = []

    def get(url, limit):
        urls.append(url)
        docs = (
            [bmp_doc(1, "Zelda Medley", "Koji Kondo", "50"), bmp_doc(2, "Zelda  Rap", "", "x")]
            if "title" in url
            else [
                bmp_doc(1, "Zelda Medley", "Koji Kondo", "50"),
                bmp_doc(3, "Saria's Song", "Zelda", "900", "trio"),
                bmp_doc(4, "Fora", "Zelda", "9", url="https://outro.site/api/midis/file/x.mid"),
                bmp_doc("5", "Id errado"),
                "lixo",
            ]
        )
        return json.dumps({"docs": docs, "hasNextPage": "artist" in url}).encode()

    monkeypatch.setattr(bmpmidi, "_get", get)
    r = bmpmidi.search("  zelda ", 1)
    assert [(s["id"], s["downloads"], s["size"]) for s in r["results"]] == [
        (3, 900, "trio"),
        (1, 50, "solo"),
        (2, 0, "solo"),
    ]  # sem repetir, mais baixados primeiro, só endereços do próprio site
    assert r["has_next"] and r["results"][2]["title"] == "Zelda Rap"
    assert "where%5Btitle%5D%5Blike%5D=zelda" in urls[0] and "page=2" in urls[0]
    assert "where%5Bartist%5D%5Blike%5D=zelda" in urls[1] and "sort=-downloads" in urls[1]
    bmpmidi.search("zelda", 1)
    assert len(urls) == 2  # a mesma busca vem do cache
    for query, page in (("", 0), ("x" * 101, 0), ("ok", -1)):
        with pytest.raises(ValueError):
            bmpmidi.search(query, page)


def test_bmpmidi_download_asks_the_site_for_the_file_address(monkeypatch, tmp_path):
    midi = midi_bytes(tmp_path)
    urls = []

    def get(url, limit):
        urls.append(url)
        if url.endswith("/api/midis/7"):
            return json.dumps({"doc": bmp_doc(7, "In the End", "Linkin Park")}).encode()
        if url.endswith("/api/midis/8"):
            return json.dumps({"doc": bmp_doc(8, "X", url="https://evil.example/x.mid")}).encode()
        if url.endswith("/api/midis/9"):
            return json.dumps({"doc": bmp_doc(9, "Y")}).encode()
        return midi if url.endswith("/7.mid") else b"<html>"

    monkeypatch.setattr(bmpmidi, "_get", get)
    song, data = bmpmidi.download(7)
    assert song["title"] == "In the End" and data == midi
    assert urls == [
        "https://bardmusicplayer.com/api/midis/7",
        "https://bardmusicplayer.com/api/midis/file/7.mid",
    ]
    bmpmidi.download(7)
    assert len(urls) == 2
    with pytest.raises(ValueError, match="não encontrada"):
        bmpmidi.download(8)  # endereço de outro site: não baixa
    with pytest.raises(ValueError, match="não é um MIDI"):
        bmpmidi.download(9)
    for bad in (0, -3, 10**12, "7", True):
        with pytest.raises(ValueError):
            bmpmidi.download(bad)
    client = TestClient(create_app(tmp_path / "data"))
    r = client.post("/api/bmpmidi/generate", json={"id": 7})
    assert r.status_code == 200, r.text
    assert client.get("/api/history").json()["entries"][0]["title"] == "Linkin Park - In the End"
    assert client.post("/api/bmpmidi/generate", json={"id": 8}).status_code == 422
    assert client.post("/api/bmpmidi/generate", json={"id": "abc"}).status_code == 422


# --- código de bipe: Arduino, beep e M300 ---


def test_arduino_pairs_follow_tempo_dots_rests_and_flats():
    song = tonetext.parse_arduino(ARDUINO)
    # tempo 120: semínima = 0,5 s; soa 90% da figura; -4 = semínima pontuada
    assert notes_of(song) == [
        (0.0, 0.45, 60),
        (0.5, 0.725, 61),
        (1.0, 1.675, 58),  # NOTE_BB3 = si bemol; a pausa de colcheia veio antes
        (1.75, 2.65, 69),
    ]
    assert song.bpm == 120


def test_arduino_two_arrays_follow_the_tone_melody_example_and_survive_typos():
    song = tonetext.parse_arduino(TONE_MELODY)
    # figura 4 = 0,25 s e mais 30% de pausa; "NOTE_EB4|\n NOTE_C5" é um item só (erro do sketch)
    assert notes_of(song) == [(0.0, 0.25, 60), (0.325, 0.45, 55), (0.65, 0.9, 63)]
    in_ms = "int notes[] = {NOTE_A4, NOTE_B4}; int times[] = {500, 250};"
    assert notes_of(tonetext.parse_arduino(in_ms)) == [(0.0, 0.5, 69), (0.5, 0.75, 71)]
    with pytest.raises(ValueError, match="não achei a melodia"):
        tonetext.parse_arduino("int melody[] = { NOTE_C4, NOTE_D4 };")
    with pytest.raises(ValueError):  # só pausas
        tonetext.parse_arduino("int melody[] = { REST, 4, REST, 4 };")


def test_beep_reads_frequencies_lengths_repeats_and_pauses():
    song = tonetext.parse_beep(BEEP)
    assert notes_of(song) == [
        (0.0, 0.5, 69),
        (0.5, 0.75, 81),  # -D 250: pausa depois da nota
        (1.0, 1.1, 72),
        (1.15, 1.25, 72),  # -r 2 com -d 50 entre as repetições
        (2.25, 2.35, 60),  # sleep 1
    ]
    with pytest.raises(ValueError, match="não tem notas"):
        tonetext.parse_beep("echo beep")


def test_m300_reads_tones_silence_and_dwell():
    assert notes_of(tonetext.parse_m300(M300)) == [(0.0, 0.2, 62), (0.6, 1.0, 74)]
    assert tonetext.hz_to_midi(440) == 69 and tonetext.hz_to_midi(0) is None
    assert tonetext.hz_to_midi(1e9) is None


def test_tone_text_is_recognized_in_paste_upload_and_txt(tmp_path):
    for text, first in ((ARDUINO, 60), (BEEP, 69), (M300, 62)):
        assert tonetext.looks_like(text)
        data = importers.text_to_midi(text)
        path = tmp_path / "a.mid"
        path.write_bytes(data)
        assert read_midi_parts(path)[0].notes[0].pitch == first
    assert not tonetext.looks_like("SuperMar:d=4,o=5,b=120:8e6")
    assert not tonetext.looks_like("X:1\nT:Teste\nK:C\nCDEF|")
    client = TestClient(create_app(tmp_path / "data"))
    r = client.post("/api/paste/generate", json={"text": ARDUINO})
    assert r.status_code == 200, r.text
    assert client.get("/api/history").json()["entries"][0]["title"] == "Melodia colada"
    for name, text in (("tema.ino", ARDUINO), ("som.gcode", M300), ("bipes.txt", BEEP)):
        r = client.post("/api/batches", data={"stems": "mix"}, files={"file": (name, text)})
        assert r.status_code == 200, (name, r.text)
        assert r.json()["jobs"][0]["source"].endswith(".mid")
    r = client.post(
        "/api/batches", data={"stems": "mix"}, files={"file": ("x.ino", "void setup(){}")}
    )
    assert r.status_code == 422


@pytest.mark.parametrize(
    "text",
    [
        "int m[] = {" + "NOTE_C4,4," * 150_000 + "};",
        "int m[] = {" + "{" * 100_000,
        "beep " + "-f 440 -l 1 -n " * 100_000,
        "beep -f 440 -l 9999999 -r 9999999 -d 9999999",
        "M300 S440 P9999999\n" * 50_000,
        "int melody[] = { NOTE_C4, 0.000001 }; int tempo = 10;",
        "/*" * 200_000,
    ],
)
def test_hostile_tone_text_is_fast_and_fails_cleanly(text):
    start = time.monotonic()
    try:
        to_midi(tonetext.parse(text))
    except ValueError:
        pass
    assert time.monotonic() - start < 5.0


# --- músicas de buzzer ---


def fake_buzzer(monkeypatch):
    trees = {
        "robsoncouto/arduino-songs": ["README.md", "asabranca/asabranca.ino", "tetris/tetris.ino"],
        "hibit-dev/buzzer": [
            "src/buzzer/buzzer.ino",
            "src/songs/shape_of_you/shape_of_you.ino",
            "src/games/tetris/outro.ino",
        ],
    }

    def get(url, limit, accept="*/*"):
        for repo, paths in trees.items():
            if f"repos/{repo}/" in url:
                return json.dumps({"tree": [{"type": "blob", "path": p} for p in paths]}).encode()
        return (TONE_MELODY if "hibit" in url else ARDUINO).encode()

    monkeypatch.setattr(gitrepo, "_get", get)


def test_buzzer_lists_both_repositories_with_readable_titles(monkeypatch, tmp_path):
    fake_buzzer(monkeypatch)
    assert [(s["title"], s["group"]) for s in buzzersongs.index()] == [
        ("Asa Branca (Luiz Gonzaga)", "arduino-songs"),
        ("Shape Of You", "hibit-dev/buzzer · músicas"),
        ("Tetris", "arduino-songs"),
    ]  # o esqueleto de exemplo e o .ino fora do padrão pasta/pasta.ino ficam de fora
    assert buzzersongs.search("asa branca")["total"] == 1
    title, data = buzzersongs.download("hibit", "src/songs/shape_of_you/shape_of_you.ino")
    path = tmp_path / "a.mid"
    path.write_bytes(data)
    assert title == "Shape Of You"
    assert [n.pitch for n in read_midi_parts(path)[0].notes] == [60, 55, 63]
    with pytest.raises(ValueError, match="não encontrada"):
        buzzersongs.download("hibit", "asabranca/asabranca.ino")
    client = TestClient(create_app(tmp_path / "data"))
    body = {"source": "robsoncouto", "path": "asabranca/asabranca.ino"}
    r = client.post("/api/buzzer/generate", json=body)
    assert r.status_code == 200, r.text
    assert wait_done(client, r.json()["jobs"][0]["id"])["status"] == "done"
    bad = {"source": "outro", "path": "../x.ino"}
    assert client.post("/api/buzzer/generate", json=bad).status_code == 422


def test_buzzer_keeps_one_repository_when_the_other_is_down(monkeypatch):
    def get(url, limit, accept="*/*"):
        if "hibit-dev" in url:
            raise OSError("fora do ar")
        return json.dumps({"tree": [{"type": "blob", "path": "doom/doom.ino"}]}).encode()

    monkeypatch.setattr(gitrepo, "_get", get)
    assert [s["title"] for s in buzzersongs.index()] == ["Doom"]
    monkeypatch.setattr(gitrepo, "_get", lambda *a: (_ for _ in ()).throw(OSError("403")))
    monkeypatch.setattr(gitrepo, "_trees", {})
    with pytest.raises(OSError):  # nenhum dos dois: a busca avisa que a fonte está fora do ar
        buzzersongs.index()
    assert library.search("doom", "buzzer")["sources"][0]["error"] == "fonte indisponível agora"


# --- Rock Corpus ---


def test_rock_corpus_reads_the_examples_of_its_own_manual():
    ode = rockcorpus.parse("[D] [4/4] 3345 | 5432 | 1123 | 3..22... |")
    pitches = [p for _, _, p in ode.voices[0][1]]
    assert pitches == [66, 66, 67, 69, 69, 67, 66, 64, 62, 62, 64, 66, 66, 64, 64]
    first = notes_of(ode)
    assert first[0] == (0.0, 0.5, 66)  # 4 partes num compasso de 2 s
    assert first[12] == (6.0, 6.75, 66) and first[13] == (6.75, 7.0, 64)  # 8 partes; 3 delas
    assert first[14] == (7.0, 8.0, 64)  # a última dura até o fim
    scale = rockcorpus.parse("[C] [OCT=4] 1234 | ^1765 |")
    assert [p for _, _, p in scale.voices[0][1]] == [60, 62, 64, 65, 72, 71, 69, 67]


def test_rock_corpus_modes_accidentals_rests_and_multi_dots():
    # modo eólio: 3, 6 e 7 bemóis; "n7" desfaz; "#4" sobe; trítono sobe; "v" desce a oitava
    song = rockcorpus.parse(
        "% título\n[A] [..b..bb] [OCT=3] 1 3 7 n7 | #4 v1 | R*2 | [C] 1 _ | 5 R"
    )
    assert [p for _, _, p in song.voices[0][1]] == [57, 60, 55, 56, 51, 45, 48, 43]
    notes = notes_of(song)
    assert notes[5] == (3.0, 4.0, 45)  # a nota não atravessa os compassos de pausa
    assert notes[6] == (8.0, 10.0, 48)  # "1 _" = 1 parte de nota e 4 de silêncio: a nota segue
    assert notes[7] == (10.0, 11.0, 43)  # "5 R": a pausa corta a nota no meio do compasso
    with pytest.raises(ValueError, match="não tem notas"):
        rockcorpus.parse("[G#] R*180 |\n% Mostly unpitched")
    with pytest.raises(ValueError, match="compassos demais"):
        rockcorpus.parse("1 | R*9999 | " * 3)


def test_rock_corpus_uses_the_recording_times_and_drops_the_intro():
    timing = "10.0\t0\n12.0\t1\n13.0\t2\n15.0\t4\n"  # compasso 3 sem marca: fica no meio
    song = rockcorpus.parse("[C] R | 1 2 | 3 | 4 | 5 |", timing)
    assert notes_of(song) == [
        (0.0, 0.5, 60),  # o compasso de espera do começo não vira silêncio
        (0.5, 1.0, 62),
        (1.0, 2.0, 64),
        (2.0, 3.0, 65),
        (3.0, 4.25, 67),  # depois da última marca segue o compasso médio (1,25 s)
    ]
    assert notes_of(rockcorpus.parse("1 |", "lixo\n1 2 3\n"))[0] == (0.0, 2.0, 60)


def rock_zip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(
            "rock_corpus_v2-1/rs200_melody/hey_jude_tdc.mel", "[F] [OCT=4] ...5 | 3. .. .3 56 |"
        )
        z.writestr("rock_corpus_v2-1/timing_data/hey_jude.tim", "0.5\t0\n2.5\t1\n4.5\t2\n")
        z.writestr("rock_corpus_v2-1/rs200_melody/blue_suede_shoes_dt.mel", "[A] 1 3 5 |")
        z.writestr("rock_corpus_v2-1/rs200_melody/the_message_tdc.mel", "[G#] R*180 |")
        z.writestr("__MACOSX/rock_corpus_v2-1/rs200_melody/._hey_jude_tdc.mel", "lixo")
        z.writestr("rock_corpus_v2-1/rs200_harmony/hey_jude_tdc.har", "S: [F] I |")
    return buf.getvalue()


ROCK_LIST = (
    "blue_suede_shoes_perkins\t95\tBlue Suede Shoes\tCarl Perkins\t1956\t*\n"
    "hey_jude\t8\tHey Jude\tThe Beatles\t1968\t\n"
    "the_message\t51\tThe Message\tGrandmaster Flash\t1982\t*\n"
    "sem_arquivo\t1\tNão Veio\tNinguém\t1970\t\n"
    "linha quebrada\n"
)


def test_rock_corpus_index_search_and_endpoint(monkeypatch, tmp_path):
    urls = []

    def get(url, limit):
        urls.append(url)
        return ROCK_LIST.encode() if url.endswith(".txt") else rock_zip()

    monkeypatch.setattr(rockcorpus, "_get", get)
    songs = rockcorpus.index()
    assert [(s["title"], s["rank"]) for s in songs] == [("Hey Jude", 8), ("Blue Suede Shoes", 95)]
    rockcorpus.index()
    assert len(urls) == 2  # lista e zip, uma vez só
    r = rockcorpus.search("beatles 1968")
    assert r["total"] == 1 and "CC BY 4.0" in r["attribution"]
    song, data = rockcorpus.download("heyjude")
    path = tmp_path / "a.mid"
    path.write_bytes(data)
    assert song["artist"] == "The Beatles"
    assert [n.pitch for n in read_midi_parts(path)[0].notes] == [60, 57, 57, 60, 62]
    with pytest.raises(ValueError, match="não encontrada"):
        rockcorpus.download("themessage")  # só canto falado: não entra na lista
    client = TestClient(create_app(tmp_path / "data"))
    r = client.post("/api/rockcorpus/generate", json={"id": "heyjude"})
    assert r.status_code == 200, r.text
    assert wait_done(client, r.json()["jobs"][0]["id"])["status"] == "done"
    assert client.post("/api/rockcorpus/generate", json={"id": "../x"}).status_code == 422


def test_rock_corpus_waits_between_requests_as_the_site_asks(monkeypatch):
    slept = []
    monkeypatch.setattr(rockcorpus, "MIN_INTERVAL", 10.0)
    monkeypatch.setattr(rockcorpus, "_last", 0.0)
    monkeypatch.setattr(rockcorpus.time, "sleep", slept.append)

    class Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(rockcorpus.urllib.request, "urlopen", lambda req, timeout: Response(b"x"))
    rockcorpus._get("https://rockcorpus.midside.com/a", 10)
    rockcorpus._get("https://rockcorpus.midside.com/b", 10)
    assert len(slept) == 1 and 9.0 < slept[0] <= 10.0
    with pytest.raises(ValueError, match="grande demais"):
        monkeypatch.setattr(rockcorpus, "MIN_INTERVAL", 0.0)
        rockcorpus._get("https://rockcorpus.midside.com/c", 0)


# --- OpenScore Lieder ---


def mxl_bytes():
    xml = score(measure(note("C", 4, 2) + note("E", 4, 2), divisions=1), names=("Voz",))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("score.xml", xml)
    return buf.getvalue()


def test_lieder_lists_scores_by_composer_and_converts_the_mxl(monkeypatch, tmp_path):
    paths = [
        "scores/Schubert,_Franz/_/Der_Erlkönig,_D.328/lc1.mxl",
        "scores/Hensel,_Fanny_(Mendelssohn)/5_Lieder,_Op.10/1_Nach_Süden/lc2.mxl",
        "scores/Schubert,_Franz/_/Der_Erlkönig,_D.328/lc1.mscx",
        "data/corpus.mxl",
    ]

    def get(url, limit, accept="*/*"):
        if "api.github.com" in url:
            return json.dumps({"tree": [{"type": "blob", "path": p} for p in paths]}).encode()
        return mxl_bytes()

    monkeypatch.setattr(gitrepo, "_get", get)
    songs = openscore.index()
    assert [(s["composer"], s["collection"], s["title"]) for s in songs] == [
        ("Hensel, Fanny (Mendelssohn)", "5 Lieder, Op.10", "1 Nach Süden"),
        ("Schubert, Franz", "", "Der Erlkönig, D.328"),
    ]
    r = openscore.search("erlkonig schubert")
    assert r["total"] == 1 and "CC0" in r["attribution"]
    _, data = openscore.download(paths[0])
    path = tmp_path / "a.mid"
    path.write_bytes(data)
    assert [n.pitch for n in read_midi_parts(path)[0].notes] == [60, 64]
    with pytest.raises(ValueError, match="não encontrada"):
        openscore.download("scores/../x.mxl")
    client = TestClient(create_app(tmp_path / "data"))
    r = client.post("/api/lieder/generate", json={"path": paths[0]})
    assert r.status_code == 200, r.text
    entry = client.get("/api/history").json()["entries"][0]
    assert entry["title"] == "Schubert, Franz - Der Erlkönig, D.328"
    assert client.post("/api/lieder/generate", json={"path": paths[2]}).status_code == 422


# --- .kar, links e busca única ---


def test_karaoke_kar_is_stored_as_midi(tmp_path):
    client = TestClient(create_app(tmp_path / "data"))
    files = {"file": ("Banda - Música.KAR", midi_bytes(tmp_path))}
    r = client.post("/api/batches", data={"stems": "mix"}, files=files)
    assert r.status_code == 200, r.text
    assert r.json()["jobs"][0]["source"].endswith(".mid")
    bad = client.post("/api/batches", data={"stems": "mix"}, files={"file": ("a.kar", b"RIFF")})
    assert bad.status_code == 422 and "karaokê" in bad.json()["detail"]


def test_score_sites_are_links_only_and_never_fetched():
    links = sitelinks.links("asa branca", "scores")
    assert [s["name"] for s in links][:2] == ["MuseScore", "Flat.io"] and len(links) == 10
    assert all(s["url"].startswith("https://duckduckgo.com/?q=site%3A") for s in links)
    assert links[0]["url"].endswith("site%3Amusescore.com+asa+branca")
    assert len(sitelinks.links("asa branca")) == 4  # o grupo de MIDI continua como era
    r = library._scorelinks("asa branca", 0)
    assert all(i["action"]["type"] == "link" for i in r["results"]) and r["total"] == 10
    assert library._scorelinks("asa branca", 1)["results"] == []
    assert "thesession" not in json.dumps(sitelinks.GROUPS)  # a licença de lá proíbe


def test_new_archives_answer_the_unified_search_in_the_common_shape(monkeypatch, tmp_path):
    fake_buzzer(monkeypatch)
    monkeypatch.setattr(
        bimmuda,
        "index",
        lambda: [
            {
                "path": "p.mid",
                "title": "Hey Jude",
                "artist": "The Beatles",
                "year": 1968,
                "position": 1,
            }
        ],
    )
    monkeypatch.setattr(
        rockcorpus,
        "index",
        lambda: [
            {
                "id": "heyjude",
                "title": "Hey Jude",
                "artist": "The Beatles",
                "year": "1968",
                "rank": 8,
            }
        ],
    )
    monkeypatch.setattr(
        openscore,
        "index",
        lambda: [{"path": "s.mxl", "title": "Hey Jude", "composer": "X", "collection": ""}],
    )
    monkeypatch.setattr(
        bmpmidi,
        "_get",
        lambda url, limit: json.dumps(
            {"docs": [bmp_doc(1, "Hey Jude", "The Beatles", "1234")]}
        ).encode(),
    )
    assert set(library.PROVIDERS) == set(library.SOURCES)
    expected = {
        "bimmuda": ("/api/bimmuda/generate", {"path": "p.mid"}, "1968 · 1º lugar do ano"),
        "rockcorpus": ("/api/rockcorpus/generate", {"id": "heyjude"}, "1968 · melodia vocal"),
        "bmpmidi": ("/api/bmpmidi/generate", {"id": 1}, "solo · 1.234 downloads · 2:37"),
        "lieder": ("/api/lieder/generate", {"path": "s.mxl"}, ""),
    }
    for source, (endpoint, body, detail) in expected.items():
        one = library.search("hey jude", source)["sources"][0]
        item = one["results"][0]
        assert "error" not in one and item["title"] == "Hey Jude", source
        assert item["action"] == {"type": "generate", "endpoint": endpoint, "body": body}
        assert item["detail"] == detail and one["label"] == library.SOURCES[source]["label"]
    buzzer = library.search("asa", "buzzer")["sources"][0]["results"][0]
    assert buzzer["action"]["body"] == {"source": "robsoncouto", "path": "asabranca/asabranca.ino"}
    assert [i["title"] for i in library._shelf_billboard()] == ["Hey Jude"]
    assert library._shelf_rock()[0]["subtitle"] == "The Beatles"
    assert len(library._shelf_buzzer()) == 3
    for key in ("billboard", "rock", "buzzer"):
        assert library.SHELVES[key][2] in library.SOURCES


# --- respostas malformadas e texto hostil (achados da revisão) ---


@pytest.mark.parametrize(
    "text",
    [
        "NOTE_C4 { " + "/* " * 300_000,
        "x" + "\n" * 1_000_000 + "x",
        "NOTE_C4 { a[" + " " * 1_000_000,
        "beep -f1" + " -n -r999 -l0 -d0" * 100_000,
    ],
)
def test_review_inputs_that_were_quadratic_are_now_linear(text):
    start = time.monotonic()
    tonetext.looks_like(text)
    try:
        importers.text_to_midi(text)
    except ValueError:
        pass
    assert time.monotonic() - start < 5.0


def test_beep_reads_every_command_of_a_line_in_order():
    one_line = "beep -f 440 -l 100 && beep -f 880 -l 100; sleep 1\nbeep -f 262 -l 100 # fim"
    assert notes_of(tonetext.parse_beep(one_line)) == [
        (0.0, 0.1, 69),
        (0.1, 0.2, 81),
        (1.2, 1.3, 60),
    ]


def test_arduino_picks_the_number_array_with_the_size_of_the_melody():
    sketch = "int pins[]={2,3}; int m[]={NOTE_C4,NOTE_D4,NOTE_E4}; int d[]={4,4,2};"
    assert [(round(b - a, 3), p) for a, b, p in tonetext.parse_arduino(sketch).voices[0][1]] == [
        (0.25, 60),
        (0.25, 62),
        (0.5, 64),
    ]
    code = "a = b / c; // x\nint m[] = {NOTE_C4, 4}; /* sem fim"
    assert tonetext._strip_comments(code) == "a = b / c;  \nint m[] = {NOTE_C4, 4};  "


@pytest.mark.parametrize(
    "body", [b"[]", b'{"tree": null}', b"[" * 100_000, b"<html>", b'{"tree": [1, {"path": 2}]}']
)
def test_malformed_github_answers_never_become_a_500(monkeypatch, tmp_path, body):
    monkeypatch.setattr(gitrepo, "_get", lambda *a: body)
    client = TestClient(create_app(tmp_path / "data"))
    for endpoint, payload in (
        ("/api/buzzer/generate", {"source": "hibit", "path": "a/a.ino"}),
        ("/api/lieder/generate", {"path": "scores/a/b/c/d.mxl"}),
    ):
        assert client.post(endpoint, json=payload).status_code in (422, 502), endpoint
    one = library.search("doom", "lieder")["sources"][0]
    assert one["results"] == [] and one.get("error") or body.startswith(b'{"tree": [')


def test_malformed_site_answers_never_become_a_500(monkeypatch, tmp_path):
    client = TestClient(create_app(tmp_path / "data"))
    monkeypatch.setattr(bmpmidi, "_get", lambda url, limit: b"[" * 100_000)
    assert client.post("/api/bmpmidi/generate", json={"id": 3}).status_code == 422
    huge = json.dumps({"docs": [bmp_doc(1, "A", downloads=1e999)]}).encode()
    monkeypatch.setattr(bmpmidi, "_get", lambda url, limit: huge)
    assert bmpmidi.search("a")["results"][0]["downloads"] == 0
    monkeypatch.setattr(gitrepo, "_get", lambda *a: b'a,b\n"' + b"x" * 200_000)
    assert client.post("/api/bimmuda/generate", json={"path": "p.mid"}).status_code == 422
    monkeypatch.setattr(rockcorpus, "_get", lambda url, limit: b"<html>fora do ar</html>")
    assert client.post("/api/rockcorpus/generate", json={"id": "heyjude"}).status_code == 422


def test_rock_corpus_zip_is_read_with_a_ceiling_and_failures_are_remembered(monkeypatch):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("rock_corpus_v2-1/rs200_melody/hey_jude_tdc.mel", "[F] 5 | 3 |")
        z.writestr("rock_corpus_v2-1/rs200_melody/bomba_dt.mel", "1 | " * 200_000)  # 800 KB
        z.writestr("rock_corpus_v2-1/rs200_melody/lzma_dt.mel", "1 |", zipfile.ZIP_LZMA)
    mels, tims = rockcorpus._unzip(buf.getvalue())
    assert list(mels) == ["heyjude"] and tims == {}
    monkeypatch.setattr(rockcorpus, "MAX_UNPACKED", 5)
    with pytest.raises(ValueError, match="grande demais"):
        rockcorpus._unzip(buf.getvalue())
    with pytest.raises(ValueError, match="corrompido"):
        rockcorpus._unzip(b"PK\x03\x04 lixo")
    calls = []

    def down(url, limit):
        calls.append(url)
        raise OSError("fora do ar")

    monkeypatch.setattr(rockcorpus, "_get", down)
    for _ in range(3):
        with pytest.raises(OSError):
            rockcorpus.index()
    assert len(calls) == 1  # não insiste no site a cada busca
    good = [{"id": "heyjude", "title": "Hey Jude", "artist": "", "year": "", "rank": 8}]
    monkeypatch.setattr(rockcorpus, "_index", (time.monotonic() - rockcorpus.INDEX_TTL - 1, good))
    assert rockcorpus.index() == good  # lista vencida continua valendo enquanto o site não volta
