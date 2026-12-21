"""Link de música do Spotify -> vídeo do YouTube com a mesma gravação.

O áudio do Spotify é protegido (DRM) e não é baixado nem tocado aqui. Do Spotify vêm só o título,
o artista e a duração, da página pública da faixa (sem conta nem chave de API). A música é
procurada no YouTube, como fazem o spotDL e o Sunnify, e segue o caminho normal dos links.
"""

import re
import unicodedata
import urllib.error
import urllib.request
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

USER_AGENT = "coil-prep (uso pessoal)"
MAX_PAGE = 3_000_000
RESULTS = 8  # vídeos comparados por busca
MAX_DIFF = 20.0  # s: além disso é clipe com cena extra, ao vivo ou outra versão
TRACK = re.compile(r"^/(?:intl-[a-z-]+/)?(?:embed/)?track/([A-Za-z0-9]{22})/?$")
# "- Remastered 2011", '- From "Filme"', "(feat. Fulano)": atrapalham a busca e não mudam a melodia
NOISE = re.compile(
    r"\s+-\s+(?:(?:\d{4}\s+)?remaster(?:ed)?\b|from\s).*$|\s*[(\[](?:feat\.?|ft\.?|with)\s[^)\]]*[)\]]",
    re.IGNORECASE,
)
# versões que mudam a melodia ou o tempo: só valem se o título do Spotify também disser
OTHER_VERSION = (
    "live", "ao vivo", "cover", "karaoke", "instrumental", "remix", "nightcore", "sped up",
    "slowed", "8d", "acoustic", "acustico", "reaction", "tutorial", "piano", "mashup", "loop",
)  # fmt: skip


@dataclass(frozen=True)
class Track:
    title: str
    artist: str
    seconds: float

    @property
    def name(self) -> str:
        return f"{self.artist} - {self.title}"


@dataclass(frozen=True)
class Match:
    url: str  # vídeo escolhido no YouTube
    track: Track


def is_spotify(url: str) -> bool:
    host = (urlparse(url.strip()).hostname or "").lower()
    return host in ("spotify.link", "spotify.com") or host.endswith(".spotify.com")


def track_id(url: str) -> str:
    """Id da faixa; ValueError com o que fazer quando o link não é de uma música."""
    parsed = urlparse(url.strip())
    found = TRACK.match(parsed.path)
    if (parsed.hostname or "").lower() == "open.spotify.com" and found:
        return found.group(1)
    if (parsed.hostname or "").lower() == "spotify.link":
        raise ValueError(
            "link curto do Spotify: abra no navegador e copie o endereço open.spotify.com/track/…"
        )
    raise ValueError(
        "use o link de uma música do Spotify (open.spotify.com/track/…); "
        "álbum, playlist e podcast não são aceitos"
    )


class _Meta(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.found: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list) -> None:
        a = dict(attrs)
        key = a.get("property") or a.get("name")
        if tag == "meta" and key and a.get("content"):
            self.found.setdefault(key, a["content"])


def parse_track(page: str) -> Track:
    meta = _Meta()
    meta.feed(page)
    m = meta.found
    title = m.get("og:title", "").strip()
    artist = (
        m.get("music:musician_description") or m.get("og:description", "").split(" · ")[0]
    ).strip()
    try:
        seconds = float(m.get("music:duration", ""))
    except ValueError:
        seconds = 0.0
    if not title or not artist or seconds <= 0:
        raise ValueError("não consegui ler os dados desta música no Spotify")
    return Track(title, artist, seconds)


def read_track(url: str) -> Track:
    # o endereço é montado aqui a partir do id: nada do link do usuário vai para o pedido
    page = f"https://open.spotify.com/track/{track_id(url)}"
    req = urllib.request.Request(page, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=20) as res:
            return parse_track(res.read(MAX_PAGE).decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise ValueError("música não encontrada no Spotify") from None
        raise


def _words(text: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", text.casefold())
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    return re.findall(r"\w+", plain)


def _has(words: list[str], phrase: str) -> bool:
    return f" {phrase} " in f" {' '.join(words)} "


def score(track: Track, video: dict) -> float | None:
    """Quanto o vídeo parece a mesma gravação (maior = melhor); None = é outra coisa."""
    seconds = video.get("duration")
    if not seconds or abs(seconds - track.seconds) > MAX_DIFF:
        return None
    title, channel = _words(video.get("title") or ""), _words(video.get("channel") or "")
    wanted = _words(NOISE.sub("", track.title))
    if not wanted or sum(w in title for w in wanted) / len(wanted) < 0.75:
        return None
    # vários artistas ("A, B"): basta o principal, no título ou no canal
    artist = _words(track.artist.split(",")[0])
    if artist and not all(w in title + channel for w in artist):
        return None
    original = _words(track.title)
    if any(_has(title, v) and not _has(original, v) for v in OTHER_VERSION):
        return None
    points = -abs(seconds - track.seconds)
    if artist and _has(channel, " ".join(artist)):
        points += 5  # canal do artista (inclui os automáticos "Artista - Topic")
    if _has(title, "audio") or _has(channel, "topic"):
        points += 2  # áudio do disco, sem cenas de clipe
    if _has(title, "version") and not _has(original, "version"):
        points -= 10  # "Ballroom Version", "Extended Version": só na falta da original
    return points


def _search(query: str, cookies: Path | None) -> list[dict]:
    from yt_dlp import YoutubeDL

    opts = {"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True}
    if cookies is not None and cookies.is_file():
        opts["cookiefile"] = str(cookies)
    with YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"ytsearch{RESULTS}:{query}", download=False) or {}
    return [v for v in info.get("entries") or [] if v and v.get("id")]


def find(url: str, cookies: Path | None = None) -> Match:
    """Vídeo do YouTube com a música do link. ValueError se nenhum for a mesma gravação."""
    track = read_track(url)
    try:
        videos = _search(f"{track.artist} {NOISE.sub('', track.title)} audio", cookies)
    except Exception as e:  # yt-dlp levanta DownloadError e variantes
        raise OSError(f"busca no YouTube falhou: {e}") from e
    ranked = [(s, v["id"]) for v in videos if (s := score(track, v)) is not None]
    if not ranked:
        raise ValueError(
            f"não achei no YouTube a mesma gravação de “{track.name}”; "
            "cole o link do vídeo ou envie o arquivo"
        )
    best = max(ranked, key=lambda r: r[0])[1]
    return Match(f"https://www.youtube.com/watch?v={best}", track)
