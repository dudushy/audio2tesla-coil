"""Partituras e melodias em texto que viram .mid ao chegar: MusicXML, ABC e RTTTL."""

import io
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from coil_prep import abcnotation, importers, musicxml
from coil_prep.midi import read_midi_parts
from coil_prep.notation import Bar, clock, play_order
from coil_prep.web.app import create_app

RTTTL = "SuperMar:d=4,o=5,b=120:8e6,8e6,8p,8e6"
ABC = """X:1
T:Escala em sol
M:4/4
L:1/8
Q:1/4=120
K:G
G2 A2 B2 c2 | d2 e2 f2 g2 |]
"""
USDX = "#TITLE:Música\n#ARTIST:Banda\n#BPM:300\n#GAP:0\n: 0 4 0 La\n: 4 4 2 la\nE\n"


def note(step, octave, duration, extra="", alter=None):
    change = f"<alter>{alter}</alter>" if alter is not None else ""
    return (
        f"<note>{extra}<pitch><step>{step}</step>{change}<octave>{octave}</octave></pitch>"
        f"<duration>{duration}</duration></note>"
    )


def score(*parts, names=("Flauta", "Piano")):
    listing = "".join(
        f'<score-part id="P{i}"><part-name>{names[i]}</part-name></score-part>'
        for i in range(len(parts))
    )
    body = "".join(f'<part id="P{i}">{part}</part>' for i, part in enumerate(parts))
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 4.0 Partwise//EN" '
        '"http://www.musicxml.org/dtds/partwise.dtd">'
        f'<score-partwise version="4.0"><part-list>{listing}</part-list>{body}</score-partwise>'
    ).encode()


def measure(content, divisions=None):
    head = f"<attributes><divisions>{divisions}</divisions></attributes>" if divisions else ""
    return f"<measure>{head}{content}</measure>"


def pitches(song, voice=0):
    return [p for _, _, p in song.voices[voice][1]]


# --- ordem de tocar ---


def test_play_order_opens_repeats_and_endings():
    # |: 0 |1 1 :|2 2 || 3
    bars = [
        Bar(forward=True),
        Bar(backward=True, endings=frozenset({1}), ending_stop=True),
        Bar(endings=frozenset({2}), ending_stop=True),
        Bar(),
    ]
    assert play_order(bars) == [0, 1, 0, 2, 3]
    # sem |: a volta é para o começo; times=3 toca três vezes
    assert play_order([Bar(), Bar(backward=True, times=3), Bar()]) == [0, 1, 0, 1, 0, 1, 2]
    # |1,2 :|3: o trecho toca três vezes
    three = [
        Bar(forward=True),
        Bar(backward=True, endings=frozenset({1, 2}), ending_stop=True),
        Bar(endings=frozenset({3}), ending_stop=True),
    ]
    assert play_order(three) == [0, 1, 0, 1, 0, 2]
    # um :| a mais na 2ª casa (comum em ABC) não faz tocar uma terceira vez
    extra = [
        Bar(forward=True),
        Bar(backward=True, endings=frozenset({1}), ending_stop=True),
        Bar(backward=True, endings=frozenset({2}), ending_stop=True),
    ]
    assert play_order(extra) == [0, 1, 0, 2]
    # 1ª casa sem a 2ª marcada: volta uma vez e segue
    lone = [Bar(), Bar(backward=True, endings=frozenset({1}), ending_stop=True), Bar()]
    assert play_order(lone) == [0, 1, 0, 2]
    # dois trechos seguidos, cada um com o seu ritornelo
    two = [Bar(forward=True), Bar(backward=True), Bar(forward=True), Bar(backward=True)]
    assert play_order(two) == [0, 1, 0, 1, 2, 3, 2, 3]


def test_clock_follows_tempo_changes():
    to_sec = clock([(0, 60), (4, 120)])
    assert to_sec(4) == pytest.approx(4.0)  # 4 semínimas a 60 bpm
    assert to_sec(8) == pytest.approx(6.0)  # + 4 semínimas a 120 bpm
    assert to_sec.bpm == 60
    assert clock([])(2) == pytest.approx(1.0)  # sem marca: 120 bpm
    assert clock([(0, 0), (0, 99999)])(2) == pytest.approx(1.0)  # andamento absurdo é ignorado


# --- MusicXML ---


def test_musicxml_reads_ties_chords_rests_and_accidentals():
    part = measure(
        '<direction><sound tempo="60"/></direction>'
        + note("C", 4, 2, '<tie type="start"/>')
        + note("C", 4, 2, '<tie type="stop"/>')
        + note("E", 4, 4, alter=-1)
        + note("G", 4, 4, "<chord/>")
        + "<note><rest/><duration>4</duration></note>"
        + note("F", 5, 4, alter=1)
        + note("A", 4, 2, "<grace/>")
        + note("B", 4, 4, "<cue/>")
        + note("C", 6, 2),
        divisions=2,
    )
    song = musicxml.parse(score(part))
    assert song.bpm == 60
    assert song.voices[0][0] == "Flauta"
    # semínima = 1 s: dó ligado (2 s), acorde mi bemol + sol (2 s), pausa (2 s), fá sustenido
    assert song.voices[0][1] == [
        (0.0, 2.0, 60),
        (2.0, 4.0, 63),
        (2.0, 4.0, 67),
        (6.0, 8.0, 78),
        (10.0, 11.0, 84),  # a nota de guia antes dela ocupou 2 s sem soar
    ]


def test_musicxml_opens_repeats_with_first_and_second_endings():
    first = measure(
        '<barline location="left"><repeat direction="forward"/></barline>' + note("C", 4, 1),
        divisions=1,
    )
    ending1 = measure(
        '<barline location="left"><ending number="1" type="start"/></barline>'
        + note("D", 4, 1)
        + '<barline location="right"><ending number="1" type="stop"/>'
        '<repeat direction="backward"/></barline>'
    )
    ending2 = measure(
        '<barline location="left"><ending number="2" type="start"/></barline>'
        + note("E", 4, 1)
        + '<barline location="right"><ending number="2" type="discontinue"/></barline>'
    )
    last = measure(note("F", 4, 1))
    song = musicxml.parse(score(first + ending1 + ending2 + last))
    assert pitches(song) == [60, 62, 60, 64, 65]
    assert song.voices[0][1][-1][:2] == (2.0, 2.5)  # 120 bpm quando a partitura não diz


def test_musicxml_splits_staves_transposes_and_follows_voices():
    clarinet = measure(
        "<attributes><divisions>1</divisions>"
        "<transpose><chromatic>-2</chromatic><octave-change>-1</octave-change></transpose>"
        "</attributes>" + note("D", 5, 4)
    )
    piano = measure(
        note("C", 5, 4, "")
        .replace("</duration>", "</duration><staff>1</staff>")
        .replace("<note>", "<note>", 1)
        + "<backup><duration>4</duration></backup>"
        + note("C", 3, 2).replace("</duration>", "</duration><staff>2</staff>")
        + note("G", 3, 2).replace("</duration>", "</duration><staff>2</staff>"),
        divisions=1,
    )
    song = musicxml.parse(score(clarinet, piano, names=("Clarinete", "Piano")))
    assert [name for name, _ in song.voices] == ["Clarinete", "Piano (pauta 1)", "Piano (pauta 2)"]
    assert pitches(song, 0) == [60]  # ré escrito soa dó uma oitava abaixo
    assert song.voices[2][1] == [(0.0, 1.0, 48), (1.0, 2.0, 55)]  # a mão esquerda volta ao início


def test_musicxml_tempo_change_and_metronome_mark():
    part = measure(
        "<direction><direction-type><metronome><beat-unit>quarter</beat-unit><beat-unit-dot/>"
        "<per-minute>40</per-minute></metronome></direction-type></direction>" + note("C", 4, 2),
        divisions=1,
    ) + measure('<direction><sound tempo="120"/></direction>' + note("D", 4, 2))
    notes = musicxml.parse(score(part)).voices[0][1]
    assert notes[0] == pytest.approx((0.0, 2.0, 60))  # semínima pontuada = 40: semínima = 60
    assert notes[1] == pytest.approx((2.0, 3.0, 62))


def test_musicxml_reads_compressed_mxl_and_becomes_midi(tmp_path):
    xml = score(measure(note("C", 4, 1) + note("E", 4, 1), divisions=1))
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(
            "META-INF/container.xml",
            '<container><rootfiles><rootfile full-path="music/score.xml"/></rootfiles></container>',
        )
        z.writestr("music/score.xml", xml)
    path = tmp_path / "a.mid"
    path.write_bytes(importers.convert(packed.getvalue(), ".mxl"))
    parts = read_midi_parts(path)
    assert [n.pitch for n in parts[0].notes] == [60, 64]
    assert parts[0].notes[1].start == pytest.approx(0.5)
    no_box = io.BytesIO()
    with zipfile.ZipFile(no_box, "w") as z:
        z.writestr("partitura.musicxml", xml)
    assert pitches(musicxml.parse(no_box.getvalue())) == [60, 64]


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"isto nao e xml", "XML válido"),
        (b"<html><body/></html>", "não é uma partitura"),
        (b"<score-timewise/>", "timewise"),
        (score(measure("<note><rest/><duration>4</duration></note>", 1)), "notas com altura"),
        (score(""), "compassos"),
        (
            (
                b'<!DOCTYPE x [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;">]>'
                b"<score-partwise>&b;</score-partwise>"
            ),
            "entidades",
        ),
        (b"PK\x03\x04quebrado", "corrompido"),
    ],
)
def test_musicxml_rejects_what_it_cannot_read(data, message):
    with pytest.raises(ValueError, match=message):
        musicxml.parse(data)


def test_musicxml_refuses_a_zip_that_unpacks_too_big(monkeypatch):
    monkeypatch.setattr(musicxml, "MAX_XML", 1000)
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("a.xml", b"<score-partwise>" + b" " * 5000 + b"</score-partwise>")
    with pytest.raises(ValueError, match="grande demais"):
        musicxml.parse(packed.getvalue())


def test_musicxml_one_wrong_part_does_not_shift_the_others():
    # a viola tem um compasso com o dobro das notas (erro de edição): as outras partes mandam
    good = measure(note("C", 4, 2), 1) + measure(note("D", 4, 2))
    wrong = measure(note("E", 3, 2) + note("F", 3, 2), 1) + measure(note("G", 3, 2))
    song = musicxml.parse(score(good, good, wrong, names=("Violino 1", "Violino 2", "Viola")))
    assert [a for a, _, _ in song.voices[0][1]] == [0.0, 1.0]
    assert [a for a, _, _ in song.voices[2][1]] == [0.0, 1.0, 1.0]


# --- ABC ---


def test_abc_applies_key_signature_octaves_and_lengths():
    song = abcnotation.parse(ABC)
    assert song.bpm == 120
    # sol maior: o fá sai sustenido; minúscula = oitava acima
    assert pitches(song) == [67, 69, 71, 72, 74, 76, 78, 79]
    assert song.voices[0][1][1] == pytest.approx((0.5, 1.0, 69))  # L:1/8 com "2" = semínima


def test_abc_accidentals_last_until_the_bar_and_modes_change_the_signature():
    song = abcnotation.parse("X:1\nL:1/4\nK:C\n^F F =F F | F _B, c' |]")
    assert pitches(song) == [66, 66, 65, 65, 65, 58, 84]
    # ré dórico: sem acidentes; mi bemol menor: 6 bemóis
    assert pitches(abcnotation.parse("X:1\nK:Ddor\nB c f")) == [71, 72, 77]
    assert pitches(abcnotation.parse("X:1\nK:Ebm\nG d")) == [66, 73]
    assert pitches(abcnotation.parse("X:1\nK:D exp _b\nf b")) == [77, 82]
    assert pitches(abcnotation.parse("X:1\nK:C transpose=-12\nc")) == [60]


def test_abc_broken_rhythm_tuplets_ties_chords_and_rests():
    song = abcnotation.parse(
        'X:1\nL:1/8\nQ:1/4=60\nK:C\nC>D E<F | (3GAB c2-c2 | z2 "Am"[CEG]4 !trill!{g}D/2D/ |]'
    )
    notes = song.voices[0][1]
    assert [round(b - a, 4) for a, b, _ in notes[:4]] == [0.75, 0.25, 0.25, 0.75]
    assert [round(b - a, 4) for a, b, _ in notes[4:7]] == [0.3333, 0.3333, 0.3333]
    assert notes[7] == pytest.approx((3.0, 5.0, 72))  # dó ligado ao dó seguinte
    chord = notes[8:11]
    assert [p for _, _, p in chord] == [60, 64, 67] and chord[0][:2] == pytest.approx((6.0, 8.0))
    assert [round(b - a, 4) for a, b, _ in notes[11:]] == [
        0.25,
        0.25,
    ]  # cifra e ornamento ignorados


def test_abc_opens_repeats_endings_and_reads_two_voices():
    song = abcnotation.parse("X:1\nL:1/4\nK:C\n|: C D |1 E :|2 F || G |]")
    assert pitches(song) == [60, 62, 64, 60, 62, 65, 67]
    assert (
        pitches(abcnotation.parse("X:1\nL:1/4\nK:C\nC D :: E F :|")) == [60, 62] * 2 + [64, 65] * 2
    )
    # sem |:, o :| volta ao ritornelo anterior; o :| da 2ª casa não repete de novo
    sloppy = abcnotation.parse("X:1\nL:1/4\nK:C\nC :| D |1 E :|2 F :|")
    assert pitches(sloppy) == [60, 60, 62, 64, 62, 65]
    duet = abcnotation.parse(
        'X:1\nL:1/4\nV:1 name="Melodia"\nV:2 name="Baixo" octave=-1\nK:C\n'
        "[V:1] c d |\n[V:2] C G, |\nV:1\ne2 |\nV:2\nC2 |"
    )
    assert [name for name, _ in duet.voices] == ["Melodia", "Baixo"]
    assert pitches(duet, 0) == [72, 74, 76] and pitches(duet, 1) == [48, 43, 48]
    assert duet.voices[1][1][2][0] == pytest.approx(1.0)  # cada voz conta o próprio tempo


def test_abc_inline_fields_default_length_and_first_tune_only():
    song = abcnotation.parse(
        "Título colado junto\nX:1\nM:2/4\nK:C\nC [L:1/4] C [K:G] F [Q:1/4=60] F\nX:2\nK:C\nc"
    )
    notes = song.voices[0][1]
    # 2/4 < 0,75: a nota padrão é a semicolcheia (0,125 s a 120); depois semínima, sol maior e 60 bpm
    assert [p for _, _, p in notes] == [60, 60, 66, 66]
    assert [a for a, _, _ in notes] == pytest.approx([0.0, 0.125, 0.625, 1.125])
    assert notes[-1][1] == pytest.approx(2.125)
    assert abcnotation.looks_like("X:1\nT:a\nK:C\nCDE") and not abcnotation.looks_like("a:b:c")
    with pytest.raises(ValueError, match="K:"):
        abcnotation.parse("X:1\nT:sem tom\nCDE")
    with pytest.raises(ValueError, match="sem notas"):
        abcnotation.parse("X:1\nK:C\nz4 |]")


# --- escolha do formato ---


def test_text_is_recognized_by_its_content(tmp_path):
    def first_pitches(data, ext):
        path = tmp_path / f"out{ext}.mid"
        path.write_bytes(importers.convert(data, ext))
        return [n.pitch for n in read_midi_parts(path)[0].notes]

    assert first_pitches(RTTTL.encode(), ".txt") == [88, 88, 88]
    assert first_pitches(RTTTL.encode(), ".rtttl") == [88, 88, 88]
    assert first_pitches(ABC.encode("cp1252"), ".txt")[:2] == [67, 69]
    assert first_pitches(ABC.encode(), ".abc")[:2] == [67, 69]
    assert first_pitches(USDX.encode(), ".txt") == [60, 62]
    assert first_pitches(b"Mario : d=4, o=5,\n b=120 :\n 8e6, 8g6", ".txt") == [88, 91]
    assert importers.title_of(RTTTL) == "SuperMar" and importers.title_of(ABC) == "Escala em sol"
    for junk in (b"oi", b"lista: comprar pao", b"https://exemplo.com/a:b:c"):
        with pytest.raises(ValueError):
            importers.convert(junk, ".txt")
    with pytest.raises(ValueError, match="não suportado"):
        importers.convert(b"%PDF-1.7", ".pdf")


def test_command_line_converts_a_file(tmp_path, capsys):
    source, dest = tmp_path / "a.abc", tmp_path / "a.mid"
    source.write_text(ABC, encoding="utf-8")
    assert importers.main([str(source), str(dest)]) == 0
    assert len(read_midi_parts(dest)[0].notes) == 8
    assert importers.main([str(tmp_path / "falta.abc"), str(dest)]) == 1
    assert importers.main([]) == 2
    assert "erro" in capsys.readouterr().err


# --- entrada de fora: nada trava nem estoura ---


def test_abc_blank_line_ends_the_tune_but_not_between_staves():
    assert pitches(abcnotation.parse("X:1\nL:1/4\nK:C\nC D E |\n\nAdded by Bob\n")) == [60, 62, 64]
    spaced = abcnotation.parse("X:1\nL:1/4\nK:C\nC D |\n\nE F |\n\nT:Outra\nK:C\nG |")
    assert pitches(spaced) == [60, 62, 64, 65]


def test_abc_ties_inside_chords_and_across_the_bar():
    # o dó solto não se liga ao acorde; dentro do acorde, só a nota com "-" segue soando
    notes = abcnotation.parse("X:1\nL:1/4\nQ:1/4=60\nK:C\nc [c-e] [ce] |").voices[0][1]
    assert notes == [(0.0, 1.0, 72), (1.0, 2.0, 76), (1.0, 3.0, 72), (2.0, 3.0, 76)]
    held = abcnotation.parse("X:1\nL:1/4\nQ:1/4=60\nK:C\n^F-|F F|").voices[0][1]
    assert held == [(0.0, 2.0, 66), (2.0, 3.0, 65)]  # o sustenido vale só para a nota ligada


def test_abc_clef_only_key_and_old_style_decorations():
    assert pitches(abcnotation.parse("X:1\nK:bass\nF B")) == [65, 71]
    assert pitches(abcnotation.parse("X:1\nK:C clef=treble\nF")) == [65]
    assert pitches(abcnotation.parse("X:1\nK:C\n+fff+C !mf!D")) == [60, 62]


@pytest.mark.parametrize(
    "text",
    [
        "X:1\nQ:1/" + "111111/" * 40 + "1\nK:C\nC|",
        "X:1\nK:C\nC" + "[K:" * 60_000,
        "X:1\nK:C\nC" + "{" * 60_000,
        "X:1\nK:C\nC" + '"' * 60_001,
        "X:1\nK:C\nC|\n" + "V:1 name=" * 20_000,
        "a:d=1" + " " * 200_000 + "x",
        "X:1\nK:C\nCDE|" + "\n" * 200_000,
    ],
)
def test_hostile_text_is_read_in_linear_time(text):
    started = time.perf_counter()
    try:
        importers.text_to_midi(text)
    except ValueError:
        pass
    importers.title_of(text)
    assert time.perf_counter() - started < 2.0


@pytest.mark.parametrize(
    "text",
    [
        "X:1\nK:C\nC" + "9" * 400,
        "X:1\nK:C\nC" + "/" * 1100,
        "X:1\nM:" + "9" * 400 + "/1\nK:C\nZ" + "9" * 400,
        "X:1\nK:C\nC999C999" * 40_000,
        "X:1\nK:C\n" + "".join(f"[V:{i}]C" for i in range(200)),
        "X:1\nK:C\n|:" + "C" * 150_000 + "|1,2,3,4,5,6,7,8 C:|9 C|]",
        "a:d=4:" + "9" * 400 + "c",
        "#TITLE:a\n#BPM:300\n#GAP:inf\n: 0 4 0 La\nE\n",
        "#TITLE:a\n#BPM:300\n: " + "9" * 400 + " 4 0 La\nE\n",
    ],
)
def test_absurd_numbers_never_escape_as_another_error(text):
    # ou o número absurdo é cortado e a música sai, ou vira o erro que o servidor mostra (422)
    try:
        importers.text_to_midi(text)
    except ValueError:
        pass


def test_ultrastar_without_title_is_still_read(tmp_path):
    path = tmp_path / "a.mid"
    path.write_bytes(importers.convert(b"#BPM:300\n: 0 4 0 La\n: 4 4 2 la\nE\n", ".txt"))
    assert [n.pitch for n in read_midi_parts(path)[0].notes] == [60, 62]


@pytest.mark.parametrize(
    "content",
    [
        note("C", 4, "1e308") + note("D", 4, "1e308"),
        "<attributes><divisions>1e-320</divisions></attributes>" + note("C", 4, 1),
        note("C", "1e308", 1),
        "<attributes><transpose><chromatic>1e308</chromatic></transpose></attributes>"
        + note("C", 4, 1)
        + note("C", 4, 999999) * 40,
    ],
)
def test_musicxml_absurd_numbers_do_not_crash(content):
    try:
        importers.convert(score(measure(content, 1)), ".xml")
    except ValueError:
        pass


def test_musicxml_caps_measures_parts_and_repeat_work(monkeypatch):
    many = "".join(
        "<measure><barline><ending number='1,2' type='start'/>"
        "<repeat direction='backward'/></barline></measure>"
        for _ in range(15_000)
    )
    started = time.perf_counter()
    with pytest.raises(ValueError, match="notas com altura"):
        musicxml.parse(score(many))
    assert time.perf_counter() - started < 5.0
    with pytest.raises(ValueError, match="compassos demais"):
        musicxml.parse(score("<measure/>" * (musicxml.MAX_MEASURES + 1)))
    monkeypatch.setattr(musicxml, "MAX_PARTS", 3)
    with pytest.raises(ValueError, match="partes demais"):
        musicxml.parse(
            b"<score-partwise>" + b"<part id='a'><measure/></part>" * 4 + b"</score-partwise>"
        )


def test_mxl_with_a_damaged_stream_is_a_clear_error():
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("a.xml", score(measure(note("C", 4, 1), 1)) * 50)
    raw = bytearray(packed.getvalue())
    start = raw.index(b"a.xml") + 5
    raw[start + 4 : start + 40] = b"\xff" * 36
    with pytest.raises(ValueError):
        importers.convert(bytes(raw), ".mxl")


# --- servidor ---


@pytest.mark.parametrize(
    ("name", "data", "expected"),
    [
        ("Partitura.musicxml", score(measure(note("C", 4, 1), 1)), [60]),
        ("Partitura.xml", score(measure(note("D", 4, 1), 1)), [62]),
        ("Melodia.abc", ABC.encode(), [67, 69, 71, 72, 74, 76, 78, 79]),
        ("Toque.rtttl", RTTTL.encode(), [88, 88, 88]),
        ("Toque.txt", RTTTL.encode(), [88, 88, 88]),
    ],
)
def test_upload_of_each_format_becomes_midi(tmp_path, name, data, expected):
    client = TestClient(create_app(tmp_path / "data"))
    r = client.post("/api/batches", data={"stems": "mix"}, files={"file": (name, data)})
    assert r.status_code == 200, r.text
    assert r.json()["jobs"][0]["source"].endswith(".mid")
    parts = read_midi_parts(next((tmp_path / "data" / "input").glob("*.mid")))
    assert [n.pitch for n in parts[0].notes] == expected


def test_upload_reports_bad_scores_as_422_and_keeps_pdf_out(tmp_path):
    client = TestClient(create_app(tmp_path / "data"))
    for name, data in (("a.xml", b"<html/>"), ("a.mxl", b"PK\x03\x04x"), ("a.abc", b"sem tom")):
        r = client.post("/api/batches", data={"stems": "mix"}, files={"file": (name, data)})
        assert r.status_code == 422, (name, r.text)
    r = client.post("/api/batches", data={"stems": "mix"}, files={"file": ("a.pdf", b"%PDF")})
    assert r.status_code == 422 and "formato não suportado" in r.json()["detail"]
    assert not list((tmp_path / "data" / "input").glob("*"))


def test_pasted_melody_generates_and_enters_the_history(tmp_path):
    client = TestClient(create_app(tmp_path / "data"))
    r = client.post("/api/paste/generate", json={"text": f"\n  {RTTTL}\n"})
    assert r.status_code == 200, r.text
    assert len(r.json()["jobs"]) == 2  # melodia + todas as trilhas, como um .mid enviado
    saved = next((tmp_path / "data" / "input").glob("*.mid"))
    assert saved.name.startswith("SuperMar-")
    assert [n.pitch for n in read_midi_parts(saved)[0].notes] == [88, 88, 88]
    entry = client.get("/api/history").json()["entries"][0]
    assert entry["title"] == "SuperMar" and entry["kind"] == "arquivo"
    assert (
        client.post("/api/paste/generate", json={"text": ABC, "title": "Meu nome"}).status_code
        == 200
    )
    assert client.post("/api/paste/generate", json={"text": "   "}).status_code == 422
    bad = client.post("/api/paste/generate", json={"text": "uma frase qualquer"})
    assert bad.status_code == 422 and "RTTTL" in bad.json()["detail"]
    huge = client.post("/api/paste/generate", json={"text": "a" * (importers.MAX_TEXT + 1)})
    assert huge.status_code == 413
