"""Rock Corpus RS200 (https://rockcorpus.midside.com): a melodia vocal de 200 clássicos do rock.

Trevor de Clercq e David Temperley transcreveram de ouvido a melodia cantada de 200 músicas da
lista "500 Greatest Songs of All Time" da Rolling Stone. As transcrições são CC BY 4.0 (a licença
cobre a transcrição; as músicas continuam com direitos autorais: uso pessoal). O app baixa uma vez
o zip da versão 2.1 (673 KB) e a lista de títulos, com 10 s entre os pedidos, como o robots.txt do
site pede, e guarda em memória por uma semana.

O `.mel` é texto: cada compasso (`|`) é dividido em partes iguais, e cada parte é um grau da escala
(1 a 7, com `b`, `#` ou `n`) ou um ponto (nada começa ali). `[E]` é o tom, `[OCT=4]` a oitava da
primeira nota, `[..b..bb]` os graus sempre bemóis; cada nota fica na oitava mais próxima da
anterior, e `^`/`v` sobem ou descem uma oitava. Só o início das notas é anotado: aqui cada nota
dura até a seguinte, uma pausa (`R`) ou um compasso vazio. O `.tim` dá o instante de cada compasso
na gravação original, então o andamento sai igual ao do disco.
"""

import http.client
import io
import re
import threading
import time
import urllib.request
import zipfile
import zlib

from . import gitrepo
from .notation import MAX_NOTES, Song, to_midi

BASE = "https://rockcorpus.midside.com/"
ZIP_URL = BASE + "versions/rock_corpus_v2-1.zip"
LIST_URL = BASE + "overview/rs200.txt"
ATTRIBUTION = "Rock Corpus (Trevor de Clercq e David Temperley), CC BY 4.0"
USER_AGENT = "coil-prep (uso pessoal)"
MIN_INTERVAL = 10.0  # Crawl-delay do robots.txt do site
INDEX_TTL = 7 * 24 * 3600.0
MAX_ZIP = 4 * 1024 * 1024
MAX_LIST = 256 * 1024
MAX_TEXT = 256 * 1024
MAX_ENTRIES = 5000  # o zip de verdade tem 1.418
MAX_UNPACKED = 16 * 1024 * 1024
RETRY = 600.0  # s até tentar de novo depois de uma falha
MAX_MEASURES = 5000
MAX_SLOTS = 512  # partes de um compasso
MAJOR = (0, 2, 4, 5, 7, 9, 11)
TONIC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
FILL = {".": 1, "-": 3, "_": 4, "=": 6}
DEFAULT_MEASURE = 2.0  # s, sem o .tim: 4/4 a 120 bpm
# nomes que o zip escreve diferente entre a melodia e os tempos
TIM_ALIAS = {"youvelostthatlovinfeelin": "youvegotthatlovinfeelin"}
LIST_ALIAS = {
    "bluesuedeshoesperkins": "bluesuedeshoes",
    "georgiaonmymiind": "georgiaonmymind",
    "inthestillofthenite": "inthestillofthenight",
}

_lock = threading.Lock()
_net = threading.Lock()
_last = 0.0
_index: tuple[float, list[dict]] = (0.0, [])
_failed = 0.0  # quando a última montagem da lista falhou
_songs: dict[str, tuple[str, str]] = {}  # id -> (texto do .mel, texto do .tim)

_MEL = re.compile(r"rs200_melody/([\w'.-]+)_(?:dt|tdc)\.mel")
_TIM = re.compile(r"timing_data/([\w'.-]+)\.tim")
_KEY = re.compile(r"([A-G])([#b]?)")
_METER = re.compile(r"(\d{1,2})/(\d{1,2})")
_MODE = re.compile(r"[.b]{7}")
_REST = re.compile(r"R(?:\*(\d{1,4}))?")


def _get(url: str, limit: int) -> bytes:
    global _last
    with _net:
        wait = MIN_INTERVAL - (time.monotonic() - _last)
        if _last and wait > 0:
            time.sleep(wait)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=30) as res:
                data = res.read(limit + 1)
        except http.client.HTTPException as e:  # resposta cortada ou malformada
            raise OSError(str(e)) from None
        finally:
            _last = time.monotonic()
    if len(data) > limit:
        raise ValueError("arquivo grande demais")
    return data


def _plain(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _measures(text: str) -> list[list]:
    """Compassos do .mel: cada um é a lista das partes, que são None (nada), "R" (pausa) ou
    (tom, bemóis do modo, oitava pedida, saltos, acidente, grau)."""
    body = "\n".join(line.split("%", 1)[0] for line in text.splitlines())
    tonic, mode, octave = 0, frozenset(), None
    out: list[list] = []
    current: list = []
    pos, size = 0, len(body)
    leap, accidental = 0, ""
    while pos < size:
        ch = body[pos]
        pos += 1
        if ch == "[":
            end = body.find("]", pos)
            if end < 0:
                break
            tag = body[pos:end].strip()
            pos = end + 1
            key = _KEY.fullmatch(tag)
            if key:
                tonic = (TONIC[key[1]] + {"#": 1, "b": -1, "": 0}[key[2]]) % 12
                mode = frozenset()  # tom novo volta ao modo maior
            elif tag.startswith("OCT="):
                octave = int(tag[4:]) if tag[4:].isdigit() and len(tag) <= 6 else None
            elif _MODE.fullmatch(tag):
                mode = frozenset(i + 1 for i, c in enumerate(tag) if c == "b")
        elif ch == "|":
            out.append(current)
            current = []
            if len(out) > MAX_MEASURES:
                raise ValueError("a transcrição tem compassos demais")
        elif ch == "R":
            m = _REST.match(body, pos - 1)
            pos = m.end()
            current.append("R")
            extra = min(int(m[1] or 1), MAX_MEASURES) - 1
            if len(out) + extra > MAX_MEASURES:
                raise ValueError("a transcrição tem compassos demais")
            out.extend([["R"]] * extra)  # R*34 = 34 compassos de pausa, com o que fecha no |
        elif ch in FILL:
            current.extend([None] * FILL[ch])
        elif ch == "^":
            leap += 1
        elif ch == "v":
            leap -= 1
        elif ch in "b#n":
            accidental = ch
        elif ch in "1234567":
            current.append((tonic, mode, octave, leap, accidental, int(ch)))
            octave, leap, accidental = None, 0, ""
        if len(current) > MAX_SLOTS:
            raise ValueError("a transcrição tem um compasso com partes demais")
    if current:
        out.append(current)
    return out


def _starts(timing: str, count: int) -> list[float]:
    """Instante em que começa cada compasso (e o fim do último): do .tim, ou 2 s por compasso."""
    marks: dict[int, float] = {}
    for line in timing.splitlines():
        parts = line.split()
        if len(parts) == 2:
            try:
                at, number = float(parts[0]), int(parts[1])
            except ValueError:
                continue
            if 0 <= number <= MAX_MEASURES and 0 <= at < 24 * 3600:
                marks[number] = at
    known = sorted(marks)
    if len(known) < 2:
        return [i * DEFAULT_MEASURE for i in range(count + 1)]
    first, last = known[0], known[-1]
    length = max((marks[last] - marks[first]) / (last - first), 0.1)
    out = []
    prev = None
    for i in range(count + 1):
        if i in marks:
            at = marks[i]
        elif i < first:
            at = marks[first] - (first - i) * length
        elif i > last:
            at = marks[last] + (i - last) * length
        else:  # buraco no meio: divide igualmente entre os vizinhos conhecidos
            lo = max(k for k in known if k < i)
            hi = min(k for k in known if k > i)
            at = marks[lo] + (marks[hi] - marks[lo]) * (i - lo) / (hi - lo)
        if prev is not None and at <= prev:
            at = prev + 0.05
        out.append(at)
        prev = at
    shift = min(out[0], 0.0)
    return [t - shift for t in out]


def parse(mel: str, timing: str = "") -> Song:
    """Transcrição .mel (e os tempos .tim, se houver) -> melodia de uma voz."""
    if len(mel) > MAX_TEXT or len(timing) > MAX_TEXT:
        raise ValueError("transcrição grande demais")
    measures = _measures(mel)
    starts = _starts(timing, len(measures))
    notes: list[tuple[float, float, int]] = []
    open_note: tuple[float, int] | None = None  # (início, nota) ainda soando
    previous: int | None = None

    def close(at: float) -> None:
        nonlocal open_note
        if open_note is not None and at > open_note[0]:
            notes.append((open_note[0], at, open_note[1]))
        open_note = None

    for index, slots in enumerate(measures):
        begin, end = starts[index], starts[index + 1]
        if not slots or all(s == "R" for s in slots):  # compasso vazio: a nota não atravessa
            close(begin)
            continue
        step = (end - begin) / len(slots)
        for k, slot in enumerate(slots):
            at = begin + k * step
            if slot is None:
                continue
            close(at)
            if slot == "R":
                continue
            tonic, mode, octave, leap, accidental, degree = slot
            offset = MAJOR[degree - 1]
            if accidental == "b" or (not accidental and degree in mode):
                offset -= 1
            elif accidental == "#":
                offset += 1
            pc = (tonic + offset) % 12
            if octave is not None or previous is None:
                pitch = 12 * ((4 if octave is None else octave) + 1) + pc
            else:  # a oitava mais próxima da nota anterior; trítono sobe
                delta = (pc - previous) % 12
                pitch = previous + (delta if delta <= 6 else delta - 12)
            pitch += 12 * leap
            previous = pitch
            if 0 <= pitch <= 127:
                if len(notes) >= MAX_NOTES:
                    raise ValueError("a transcrição tem notas demais")
                open_note = (at, pitch)
    close(starts[-1])
    if not notes:
        raise ValueError("a transcrição não tem notas")
    lead = notes[0][0]  # a introdução instrumental não vira silêncio no começo
    notes = [(a - lead, b - lead, p) for a, b, p in notes]
    length = (starts[-1] - starts[0]) / max(len(measures), 1)
    return Song(240.0 / length if length > 0 else 120.0, [("Voz", notes)])


def _unzip(data: bytes) -> tuple[dict[str, str], dict[str, str]]:
    """(melodias, tempos) do zip, por nome. O tamanho declarado no zip não é confiável: cada
    arquivo é lido até o teto, e o total descompactado também tem teto."""
    mels: dict[str, str] = {}
    tims: dict[str, str] = {}
    total = 0
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for info in z.infolist()[:MAX_ENTRIES]:
                if info.filename.startswith("__MACOSX"):
                    continue
                if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    continue
                mel, tim = _MEL.search(info.filename), _TIM.search(info.filename)
                if not (mel or tim):
                    continue
                with z.open(info) as member:
                    raw = member.read(MAX_TEXT + 1)
                total += len(raw)
                if total > MAX_UNPACKED:
                    raise ValueError("zip do acervo grande demais")
                if len(raw) > MAX_TEXT:
                    continue
                text = raw.decode("utf-8", "replace")
                if mel:
                    mels[_plain(mel[1])] = text
                else:
                    tims[_plain(tim[1])] = text
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError):
        raise ValueError("zip do acervo corrompido") from None
    return mels, tims


def index() -> list[dict]:
    """[{id, title, artist, year, rank}] das músicas com melodia (guardado por 1 semana).

    Se o site falhar, vale a lista anterior, e a próxima tentativa fica para daqui a 10 min.
    """
    global _index, _songs, _failed
    with _lock:
        stamp, cached = _index
        now = time.monotonic()
        if cached and now - stamp < INDEX_TTL:
            return cached
        if _failed and now - _failed < RETRY:
            if cached:
                return cached
            raise OSError("o site do acervo não respondeu há pouco")
        try:
            listing = _get(LIST_URL, MAX_LIST).decode("utf-8", "replace")
            mels, tims = _unzip(_get(ZIP_URL, MAX_ZIP))
        except (OSError, ValueError):
            _failed = time.monotonic()
            if cached:
                return cached
            raise
        out = []
        songs = {}
        for line in listing.splitlines():
            cols = [c.strip() for c in line.split("\t")]
            key = _plain(cols[0])
            key = LIST_ALIAS.get(key, key)
            if len(cols) < 5 or key not in mels:
                continue
            pair = (mels[key], tims.get(TIM_ALIAS.get(key, key), ""))
            try:
                parse(*pair)
            except ValueError:  # rap e canto falado: transcrição sem nenhuma nota
                continue
            songs[key] = pair
            out.append(
                {
                    "id": key,
                    "title": cols[2],
                    "artist": cols[3],
                    "year": cols[4] if cols[4].isdigit() else "",
                    "rank": int(cols[1]) if cols[1].isdigit() else 999,
                }
            )
        out.sort(key=lambda s: s["rank"])
        if not out:
            _failed = time.monotonic()
            return cached
        _songs = songs  # troca de uma vez: quem está lendo fica com o dicionário antigo
        _failed = 0.0
        _index = (time.monotonic(), out)
        return out


def search(query: str, page: int = 0) -> dict:
    """Todas as palavras precisam aparecer em "título artista ano"."""
    words = gitrepo.check_query(query, page)
    found = [
        s
        for s in index()
        if all(w in gitrepo.fold(f"{s['title']} {s['artist']} {s['year']}") for w in words)
    ]
    return gitrepo.paginate(found, page) | {"attribution": ATTRIBUTION}


def download(song_id: str) -> tuple[dict, bytes]:
    """(música, bytes do .mid) gerado da transcrição."""
    song = next((s for s in index() if s["id"] == song_id), None)
    pair = _songs.get(song_id)
    if song is None or pair is None:
        raise ValueError("música não encontrada no acervo")
    mel, tim = pair
    return song, to_midi(parse(mel, tim))
