"""BeatSaver (https://beatsaver.com): mapas de Beat Saber feitos por fãs, com o áudio da música.

O mapa não tem altura de nota: cada bloco guarda só o tempo (em batidas), a posição numa grade 4x3,
a cor do sabre e a direção do corte. O que ele tem de valioso é o ritmo marcado à mão por uma pessoa,
já sincronizado com o áudio que vem no mesmo .zip. O app usa os dois juntos: o áudio passa pela
transcrição de sempre e os instantes dos blocos viram a grade onde as notas são cortadas (ver
`beatgrid.py`).

API pública e aberta (api.beatsaver.com, sem chave). O .zip vem do CDN do próprio BeatSaver. O app
baixa UM mapa quando a pessoa pede para gerar, com no mínimo 1 s entre pedidos. O áudio é de
músicas com direitos autorais: uso pessoal, nunca commitar.
"""

import io
import json
import re
import threading
import time
import urllib.parse
import urllib.request
import zipfile

API = "https://api.beatsaver.com"
CDN_HOSTS = (
    "r2cdn.beatsaver.com",
    "cdn.beatsaver.com",
    "eu.cdn.beatsaver.com",
    "na.cdn.beatsaver.com",
)
USER_AGENT = "coil-prep (uso pessoal)"
MIN_INTERVAL = 1.0
TTL = 600.0
MAX_QUERY = 100
MAX_JSON = 4 * 1024 * 1024
MAX_ZIP = 60 * 1024 * 1024
MAX_MEMBER = 40 * 1024 * 1024  # áudio de ~10 min em .ogg
MAX_DAT = 20 * 1024 * 1024
AUDIO_EXTS = {".egg": ".ogg", ".ogg": ".ogg", ".wav": ".wav"}
MIN_GAP = 0.06  # s; blocos mais próximos que isso (os dois sabres juntos) são o mesmo ataque

_ID = re.compile(r"[0-9a-f]{1,8}")
_lock = threading.Lock()
_last = 0.0
_cache: dict[tuple, tuple[float, dict]] = {}


def _get(url: str, limit: int) -> bytes:
    global _last
    with _lock:  # serializa e espaça os pedidos ao site
        wait = MIN_INTERVAL - (time.monotonic() - _last)
        if wait > 0:
            time.sleep(wait)
        _last = time.monotonic()
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=60) as res:
            data = res.read(limit + 1)
    if len(data) > limit:
        raise ValueError("arquivo grande demais")
    return data


def _item(m: dict) -> dict:
    meta = m.get("metadata") or {}
    stats = m.get("stats") or {}
    return {
        "id": m["id"],
        "title": (meta.get("songName") or m.get("name") or "").strip(),
        "artist": (meta.get("songAuthorName") or "").strip(),
        "mapper": (meta.get("levelAuthorName") or "").strip(),
        "bpm": meta.get("bpm"),
        "seconds": meta.get("duration"),
        "upvotes": stats.get("upvotes"),
        "curated": bool(m.get("curator") or m.get("curatedAt")),
    }


def parse_search(data: dict) -> dict:
    docs = data.get("docs") or []
    info = data.get("info") or {}
    pages = info.get("pages")
    return {
        "results": [_item(m) for m in docs if m.get("id")],
        "total": info.get("total"),
        "pages": pages,
    }


def _search(params: dict, page: int) -> dict:
    key = (tuple(sorted(params.items())), page)
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < TTL:
        return hit[1]
    url = f"{API}/search/text/{page}?{urllib.parse.urlencode(params)}"
    data = parse_search(json.loads(_get(url, MAX_JSON)))
    data["has_next"] = data["pages"] is not None and page + 1 < data["pages"]
    if len(_cache) >= 100:
        _cache.pop(next(iter(_cache)))
    _cache[key] = (time.monotonic(), data)
    return data


def search(query: str, page: int = 0) -> dict:
    """Mapas que batem com a busca, os mais bem avaliados primeiro."""
    query = " ".join(query.split())
    if not query or len(query) > MAX_QUERY:
        raise ValueError("digite o que buscar (até 100 caracteres)")
    if page < 0:
        raise ValueError("página inválida")
    return _search({"q": query, "sortOrder": "Relevance"}, page)


def popular() -> list[dict]:
    """Mapas com curadoria mais bem avaliados (a seleção dos curadores do BeatSaver)."""
    return _search({"sortOrder": "Rating", "curated": "true"}, 0)["results"]


# --- mapa: do .zip saem o áudio e os instantes dos blocos ---


def _beat_to_seconds(bpm: float, regions: list[tuple], events: list[tuple]):
    """Função batida -> segundos do mapa.

    `regions` (BPMInfo.dat / AudioData): trechos (batida inicial, final, s inicial, final), o mapa
    de tempo exato que o jogo usa quando existe. `events` (bpmEvents do v3): (batida, bpm). Sem
    nenhum dos dois, o BPM do Info.dat vale para a música toda.
    """
    if regions:
        regions = sorted(regions)

        def by_region(b: float) -> float:
            for b0, b1, s0, s1 in regions:
                if b <= b1:
                    if b < b0:  # antes da 1ª região ou entre duas: BPM do Info.dat
                        return s0 - (b0 - b) * 60.0 / bpm
                    return s0 + (b - b0) * (s1 - s0) / (b1 - b0)
            b0, b1, s0, s1 = regions[-1]  # depois da última: o mesmo andamento dela
            return s1 + (b - b1) * (s1 - s0) / (b1 - b0)

        return by_region
    steps = [(0.0, 0.0, bpm)]  # (batida, segundos, bpm a partir dela)
    for b, m in sorted(events):
        if m <= 0:
            continue
        b0, s0, m0 = steps[-1]
        if b <= b0:
            steps[-1] = (b0, s0, m)
            continue
        steps.append((b, s0 + (b - b0) * 60.0 / m0, m))

    def by_events(b: float) -> float:
        b0, s0, m0 = steps[0]
        for step in steps:
            if step[0] <= b:
                b0, s0, m0 = step
        return s0 + (b - b0) * 60.0 / m0

    return by_events


def _regions(audio_info: dict) -> list[tuple]:
    """Trechos de tempo de um BPMInfo.dat (v2: `_regions`) ou AudioData v4 (`bpmData`)."""
    freq = audio_info.get("_songFrequency") or audio_info.get("songFrequency") or 0
    if not freq:
        return []
    out = []
    for r in audio_info.get("_regions") or []:
        out.append(
            (
                r["_startBeat"],
                r["_endBeat"],
                r["_startSampleIndex"] / freq,
                r["_endSampleIndex"] / freq,
            )
        )
    for r in audio_info.get("bpmData") or []:
        out.append((r["sb"], r["eb"], r["si"] / freq, r["ei"] / freq))
    return [r for r in out if r[1] > r[0] and r[3] > r[2]]


def _difficulties(info: dict) -> list[tuple[str, str]]:
    """[(característica, arquivo da dificuldade)] do Info.dat v2 ou v4."""
    out = []
    for s in info.get("_difficultyBeatmapSets") or []:
        for d in s.get("_difficultyBeatmaps") or []:
            out.append((s.get("_beatmapCharacteristicName", ""), d.get("_beatmapFilename", "")))
    for d in info.get("difficultyBeatmaps") or []:
        out.append((d.get("characteristic", ""), d.get("beatmapDataFilename", "")))
    return [(c, f) for c, f in out if f]


def _note_beats(diff: dict) -> list[float]:
    """Batidas dos blocos (sem bombas, paredes nem arcos) de uma dificuldade v2, v3 ou v4."""
    if "_notes" in diff:  # v2: _type 3 = bomba
        return [float(n["_time"]) for n in diff["_notes"] if n.get("_type") in (0, 1)]
    beats = [float(n.get("b", 0.0)) for n in diff.get("colorNotes") or []]  # v3 e v4
    if not beats:  # v3: blocos-corrente também são cortes
        beats = [float(n.get("b", 0.0)) for n in diff.get("burstSliders") or []]
    return beats


def onsets(beats: list[float], to_seconds) -> list[float]:
    """Instantes únicos dos ataques, em segundos e em ordem (blocos juntos viram um)."""
    times = sorted(to_seconds(b) for b in beats)
    out: list[float] = []
    for t in times:
        if t < 0:
            continue
        if not out or t - out[-1] >= MIN_GAP:
            out.append(round(t, 4))
    return out


def _read(z: zipfile.ZipFile, name: str, limit: int) -> bytes:
    info = z.getinfo(name)
    if info.file_size > limit:
        raise ValueError("arquivo do mapa grande demais")
    with z.open(info) as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise ValueError("arquivo do mapa grande demais")
    return data


def parse_zip(data: bytes) -> dict:
    """{title, artist, bpm, audio, ext, onsets, difficulty} de um .zip de mapa do Beat Saber.

    A grade vem da dificuldade "Standard" com mais blocos: quanto mais denso, mais o mapa segue
    cada som da música (as fáceis pulam ataques). O arquivo é lido na memória, sem extrair nada.
    """
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ValueError("o arquivo baixado não é um mapa do Beat Saber") from None
    names = {n.lower(): n for n in z.namelist() if "/" not in n and "\\" not in n}
    if "info.dat" not in names:
        raise ValueError("mapa sem Info.dat")
    info = json.loads(_read(z, names["info.dat"], MAX_DAT))
    song = info.get("song") or {}
    audio_meta = info.get("audio") or {}
    bpm = float(info.get("_beatsPerMinute") or audio_meta.get("bpm") or 0)
    if bpm <= 0:
        raise ValueError("mapa sem BPM")
    audio_name = (info.get("_songFilename") or audio_meta.get("songFilename") or "").lower()
    ext = AUDIO_EXTS.get(audio_name[audio_name.rfind(".") :] if "." in audio_name else "")
    if not ext or audio_name not in names:
        raise ValueError("mapa sem o áudio da música")
    regions = []
    tempo_name = (audio_meta.get("audioDataFilename") or "bpminfo.dat").lower()
    if tempo_name in names:
        regions = _regions(json.loads(_read(z, names[tempo_name], MAX_DAT)))

    best: tuple[int, str, list[float], list] = (0, "", [], [])
    for characteristic, filename in _difficulties(info):
        if characteristic.lower() != "standard" or filename.lower() not in names:
            continue
        diff = json.loads(_read(z, names[filename.lower()], MAX_DAT))
        beats = _note_beats(diff)
        events = [
            (float(e.get("b", 0.0)), float(e.get("m", 0.0))) for e in diff.get("bpmEvents") or []
        ]
        if len(beats) > best[0]:
            best = (len(beats), filename, beats, events)
    if not best[0]:
        raise ValueError("mapa sem blocos na dificuldade Standard")
    _, filename, beats, events = best
    times = onsets(beats, _beat_to_seconds(bpm, regions, events))
    return {
        "title": (info.get("_songName") or song.get("title") or "").strip(),
        "artist": (info.get("_songAuthorName") or song.get("author") or "").strip(),
        "bpm": bpm,
        "audio": _read(z, names[audio_name], MAX_MEMBER),
        "ext": ext,
        "onsets": times,
        "difficulty": filename.rsplit(".", 1)[0],
    }


def download(map_id: str) -> dict:
    """Mapa `map_id` (ex.: "3d9af") já lido: ver `parse_zip`."""
    if not isinstance(map_id, str) or not _ID.fullmatch(map_id):
        raise ValueError("mapa inválido")
    meta = json.loads(_get(f"{API}/maps/id/{map_id}", MAX_JSON))
    versions = meta.get("versions") or []
    url = next((v.get("downloadURL") for v in versions if v.get("state") == "Published"), None)
    url = url or (versions[0].get("downloadURL") if versions else None)
    if not url or urllib.parse.urlparse(url).hostname not in CDN_HOSTS:
        raise ValueError("o mapa não tem arquivo para baixar")
    data = parse_zip(_get(url, MAX_ZIP))
    item = _item(meta)
    data["title"] = item["title"] or data["title"]
    data["artist"] = item["artist"] or data["artist"]
    return data
