"""Busca única em todos os acervos de notas (MIDI, partituras e note block).

Cada fonte responde em paralelo, com limite de tempo; a que falhar ou demorar aparece com o erro,
sem derrubar as outras. Todos os resultados vêm no mesmo formato, com a origem e a ação:
- "generate": o app baixa e gera (POST em `endpoint` com `body`);
- "movements": partitura com vários movimentos (escolher um antes de gerar);
- "link": o site não permite baixar automaticamente; abre a página para baixar e enviar.
"""

import re
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor, wait

from . import (
    beatsaver,
    bimmuda,
    bitmidi,
    bmpmidi,
    buzzersongs,
    chordpacks,
    coilmidi,
    encore,
    lakh,
    midis101,
    midisite,
    midiworld,
    nbssongs,
    noteblockworld,
    openscore,
    ringtones,
    rockcorpus,
    scores,
    sitelinks,
    xivmidi,
)

TIMEOUT = 20.0  # s por busca; o resto da página não espera uma fonte lenta

SOURCES = {
    "bimmuda": {
        "label": "Sucessos da Billboard (BiMMuDa)",
        "kind": "Melodia de 1 voz",
        "about": "A melodia principal, já em uma voz, das 5 músicas mais tocadas de cada ano, "
        "de 1950 em diante, transcrita à mão. Busque por título, artista ou ano. Sem licença "
        "declarada: uso pessoal.",
        "url": "https://github.com/madelinehamilton/BiMMuDa",
    },
    "rockcorpus": {
        "label": "Clássicos do rock (Rock Corpus)",
        "kind": "Melodia de 1 voz",
        "about": "A melodia cantada de ~190 músicas da lista das 500 maiores da Rolling Stone, "
        "transcrita de ouvido, no andamento da gravação. Transcrições CC BY 4.0 (Trevor de "
        "Clercq e David Temperley).",
        "url": "https://rockcorpus.midside.com/",
    },
    "lakh": {
        "label": "Lakh MIDI Dataset",
        "kind": "MIDI",
        "about": "~17 mil MIDIs de pop e rock (sobretudo até ~2010). CC-BY 4.0 (Colin Raffel).",
        "url": "https://colinraffel.com/projects/lmd/",
    },
    "midiworld": {
        "label": "MIDIWorld",
        "kind": "MIDI",
        "about": "MIDIs de pop, rock, TV, filmes e jogos enviados ao site desde 1995.",
        "url": "https://www.midiworld.com/",
    },
    "xivmidi": {
        "label": "XIVMIDI",
        "kind": "MIDI",
        "about": "~4 mil arranjos solo (1 voz) de pop, anime e jogos feitos por fãs para os bardos "
        "do FFXIV. Sem licença declarada: uso pessoal.",
        "url": "https://xivmidi.com/files?bandsize=1",
    },
    "bmpmidi": {
        "label": "Bard Music Player",
        "kind": "MIDI",
        "about": "~8,6 mil MIDIs de pop, rock, anime e jogos arranjados por fãs para os bardos "
        "do FFXIV (cada instrumento toca uma nota por vez). Os solos já são uma voz só. Sem "
        "licença declarada: uso pessoal.",
        "url": "https://bardmusicplayer.com/midis",
    },
    "ringtones": {
        "label": "Toques de celular (RTTTL)",
        "kind": "Melodia de 1 voz",
        "about": "~11 mil toques de celular de pop, rock, jogos e TV (PICAXE e FlipperMusicRTTTL): "
        "melodias de uma voz feitas para onda quadrada. Sem licença declarada: uso pessoal.",
        "url": "https://picaxe.com/rtttl-ringtones-for-tune-command/",
    },
    "buzzer": {
        "label": "Músicas de buzzer (Arduino)",
        "kind": "Melodia de 1 voz",
        "about": "~95 melodias escritas para o buzzer do Arduino, o mesmo tipo de som da "
        "bobina: temas de filmes, jogos, pop e clássicos (arduino-songs, de Robson Couto, e "
        "hibit-dev/buzzer, MIT).",
        "url": "https://github.com/robsoncouto/arduino-songs",
    },
    "coilmidi": {
        "label": "MIDIs para bobina e disquete",
        "kind": "MIDI",
        "about": "71 MIDIs arranjados para bobina de Tesla (teslaworksumn) e ~280 para drives de "
        "disquete (coon42): vozes simples, prontas para tocar. Sem licença declarada: uso pessoal.",
        "url": "https://github.com/teslaworksumn/tesla-coil-midi",
    },
    "midis101": {
        "label": "Midis101",
        "kind": "MIDI",
        "about": "~92 mil MIDIs de pop, rock, TV e jogos enviados ao site. Uso pessoal.",
        "url": "https://www.midis101.com/",
    },
    "midisite": {
        "label": "MIDIsite",
        "kind": "MIDI",
        "about": "Meta-busca com ~1,5 milhão de MIDIs em sites de terceiros. O app só mostra o "
        "link: abra a página, baixe o .mid e envie em Gerar.",
        "url": "https://www.midisite.co.uk/",
    },
    "mcutils": {
        "label": "MC Utils",
        "kind": "NBS (Minecraft)",
        "about": "~550 arranjos de note block feitos por fãs (repositório flytegg/nbs-songs).",
        "url": "https://mcutils.com/note-block-songs",
    },
    "noteblockworld": {
        "label": "Note Block World",
        "kind": "NBS (Minecraft)",
        "about": "Site oficial do Open Note Block Studio. Baixar exige login no site: "
        "abra a página, baixe o .nbs e envie em Gerar.",
        "url": "https://noteblock.world/",
    },
    "mutopia": {
        "label": "Mutopia Project",
        "kind": "Partitura (MIDI)",
        "about": "Partituras clássicas em domínio público e Creative Commons, com o MIDI delas.",
        "url": "https://www.mutopiaproject.org/",
    },
    "lieder": {
        "label": "OpenScore Lieder",
        "kind": "Partitura (MusicXML)",
        "about": "~1,4 mil canções do século XIX para voz e piano (Schubert, Schumann, "
        "Brahms...), em domínio público (CC0). A linha da voz é a melodia.",
        "url": "https://github.com/OpenScore/Lieder",
    },
    "chords": {
        "label": "Free MIDI Chords",
        "kind": "Progressão de acordes",
        "about": "194 progressões de acordes (MIT, Ludovic Drolez) tocadas como arpejo de 1 voz. "
        "Busque por emoção (triste, alegre...), graus (I V vi IV) e tom (Am, G); "
        'acrescente "raiz" para só a nota raiz.',
        "url": "https://github.com/ldrolez/free-midi-chords",
    },
    "sitelinks": {
        "label": "Outros sites de MIDI",
        "kind": "MIDI",
        "about": "VGMusic (jogos), Bach Central e Midikaos (música do mundo): sites sem busca "
        "nem download automático. O app abre uma pesquisa na web em cada um; baixe o .mid e "
        "envie em Gerar.",
        "url": "https://github.com/albertmeronyo/awesome-midi-sources",
    },
    "scorelinks": {
        "label": "Sites de partituras",
        "kind": "Partitura ou MIDI",
        "about": "MuseScore, Flat.io, Music Box Maniacs, Ichigo's, VGLeadSheets, IMSLP, Musica "
        "Brasilis, abcnotation.com, Cyber Hymnal e National Anthems: sites que não permitem "
        "download automático. O app abre uma pesquisa na web em cada um; baixe o arquivo "
        "(MusicXML, MIDI ou ABC) e envie na aba Enviar.",
        "url": "https://musescore.com/sheetmusic",
    },
    "encore": {
        "label": "Chorus Encore (Clone Hero)",
        "kind": "Voz e teclado com altura",
        "about": "Charts de Clone Hero e Rock Band feitos por fãs. O app usa só as trilhas com "
        "nota de verdade: a voz cantada (PART VOCALS) e o teclado (Pro Keys). Só aparecem charts "
        "com a voz. Uso pessoal.",
        "url": "https://www.enchor.us/",
    },
    "beatsaver": {
        "label": "BeatSaver (Beat Saber)",
        "kind": "Áudio + ritmo marcado",
        "about": "Mapas de Beat Saber feitos por fãs. O mapa não tem notas, só o ritmo marcado à "
        "mão: o app transcreve o áudio que vem com ele e corta as notas nos blocos do mapa. "
        "Gera no modo inteligente (demora mais). Uso pessoal.",
        "url": "https://beatsaver.com/",
    },
    "bitmidi": {
        "label": "BitMidi",
        "kind": "MIDI",
        "about": "Acervo grande de MIDIs. O site não permite downloads automáticos: abra a "
        "página, baixe o .mid e envie em Gerar.",
        "url": "https://bitmidi.com/",
    },
}


def _mmss(seconds) -> str:
    if not seconds:
        return ""
    s = round(float(seconds))
    return f"{s // 60}:{s % 60:02d}"


def _lakh(q: str, page: int) -> dict:
    r = lakh.search(q, page)
    items = [
        {
            "title": s["title"],
            "subtitle": s["artist"],
            "detail": f"versão {s['version']}" if s["version"] > 1 else "",
            "action": {
                "type": "generate",
                "endpoint": "/api/lakh/generate",
                "body": {"path": s["path"]},
            },
        }
        for s in r["results"]
    ]
    return {"results": items, "total": r["total"], "has_next": r["has_next"]}


def _midiworld(q: str, page: int) -> dict:
    r = midiworld.search(q, page)
    items = [
        {
            "title": s["title"],
            "subtitle": s["artist"],
            "detail": "arquivo indisponível no site" if s["broken"] else "",
            "action": {"type": "unavailable", "reason": midiworld.BROKEN}
            if s["broken"]
            else {
                "type": "generate",
                "endpoint": "/api/midiworld/generate",
                "body": {"id": s["id"], "title": s["title"], "artist": s["artist"]},
            },
        }
        for s in r["results"]
    ]
    return {"results": items, "total": None, "has_next": r["has_next"]}


def _xivmidi(q: str, page: int) -> dict:
    r = xivmidi.search(q, page)
    items = [
        {
            "title": s["title"],
            "subtitle": s["artist"],
            "detail": ", ".join(s["instruments"]),
            "action": {
                "type": "generate",
                "endpoint": "/api/xivmidi/generate",
                "body": {"id": s["id"], "title": s["title"], "artist": s["artist"]},
            },
        }
        for s in r["results"]
    ]
    return {"results": items, "total": None, "has_next": r["has_next"]}


def _bimmuda_item(s: dict) -> dict:
    return {
        "title": s["title"],
        "subtitle": s["artist"],
        "detail": f"{s['year']} · {s['position']}º lugar do ano",
        "action": {
            "type": "generate",
            "endpoint": "/api/bimmuda/generate",
            "body": {"path": s["path"]},
        },
    }


def _bimmuda(q: str, page: int) -> dict:
    r = bimmuda.search(q, page)
    return {
        "results": [_bimmuda_item(s) for s in r["results"]],
        "total": r["total"],
        "has_next": r["has_next"],
    }


def _rock_item(s: dict) -> dict:
    return {
        "title": s["title"],
        "subtitle": s["artist"],
        "detail": " · ".join(x for x in (s["year"], "melodia vocal") if x),
        "action": {
            "type": "generate",
            "endpoint": "/api/rockcorpus/generate",
            "body": {"id": s["id"]},
        },
    }


def _rockcorpus(q: str, page: int) -> dict:
    r = rockcorpus.search(q, page)
    return {
        "results": [_rock_item(s) for s in r["results"]],
        "total": r["total"],
        "has_next": r["has_next"],
    }


def _bmpmidi(q: str, page: int) -> dict:
    r = bmpmidi.search(q, page)
    items = [
        {
            "title": s["title"],
            "subtitle": s["artist"],
            "detail": " · ".join(
                x for x in (s["size"], _downloads(s["downloads"]), s["duration"]) if x
            ),
            "action": {
                "type": "generate",
                "endpoint": "/api/bmpmidi/generate",
                "body": {"id": s["id"]},
            },
        }
        for s in r["results"]
    ]
    return {"results": items, "total": None, "has_next": r["has_next"]}


def _buzzer_item(s: dict) -> dict:
    return {
        "title": s["title"],
        "subtitle": s["group"],
        "detail": "",
        "action": {
            "type": "generate",
            "endpoint": "/api/buzzer/generate",
            "body": {"source": s["source"], "path": s["path"]},
        },
    }


def _buzzer(q: str, page: int) -> dict:
    r = buzzersongs.search(q, page)
    return {
        "results": [_buzzer_item(s) for s in r["results"]],
        "total": r["total"],
        "has_next": r["has_next"],
    }


def _lieder(q: str, page: int) -> dict:
    r = openscore.search(q, page)
    items = [
        {
            "title": s["title"],
            "subtitle": s["composer"],
            "detail": s["collection"],
            "action": {
                "type": "generate",
                "endpoint": "/api/lieder/generate",
                "body": {"path": s["path"]},
            },
        }
        for s in r["results"]
    ]
    return {"results": items, "total": r["total"], "has_next": r["has_next"]}


def _ringtones(q: str, page: int) -> dict:
    r = ringtones.search(q, page)
    items = [
        {
            "title": s["title"],
            "subtitle": s["group"],
            "detail": "",
            "action": {
                "type": "generate",
                "endpoint": "/api/ringtones/generate",
                "body": {"id": s["id"]},
            },
        }
        for s in r["results"]
    ]
    return {"results": items, "total": r["total"], "has_next": r["has_next"]}


def _coilmidi(q: str, page: int) -> dict:
    r = coilmidi.search(q, page)
    items = [
        {
            "title": s["title"],
            "subtitle": s["group"],
            "detail": "",
            "action": {
                "type": "generate",
                "endpoint": "/api/coilmidi/generate",
                "body": {"source": s["source"], "path": s["path"]},
            },
        }
        for s in r["results"]
    ]
    return {"results": items, "total": r["total"], "has_next": r["has_next"]}


def _midis101(q: str, page: int) -> dict:
    r = midis101.search(q, page)
    items = [
        {
            "title": s["title"],
            "subtitle": "",
            "detail": "",
            "action": {
                "type": "generate",
                "endpoint": "/api/midis101/generate",
                "body": {"slug": s["slug"], "title": s["title"]},
            },
        }
        for s in r["results"]
    ]
    return {"results": items, "total": None, "has_next": r["has_next"]}


def _midisite(q: str, page: int) -> dict:
    r = midisite.search(q, page)
    items = [
        {
            "title": s["title"],
            "subtitle": s["host"],
            "detail": s["file"],
            "action": {"type": "link", "url": s["url"]},
        }
        for s in r["results"]
    ]
    return {"results": items, "total": r["total"], "has_next": r["has_next"]}


def _mcutils(q: str, page: int) -> dict:
    r = nbssongs.search(q, page)
    items = [
        {
            "title": s["title"],
            "subtitle": "",
            "detail": _mmss(s["seconds"]),
            "action": {
                "type": "generate",
                "endpoint": "/api/nbs-songs/generate",
                "body": {"name": s["name"]},
            },
        }
        for s in r["results"]
    ]
    return {"results": items, "total": r["total"], "has_next": r["has_next"]}


def _noteblockworld(q: str, page: int) -> dict:
    r = noteblockworld.search(q, page)
    items = [
        {
            "title": s["title"],
            "subtitle": s["author"],
            "detail": " · ".join(
                x
                for x in (_mmss(s["seconds"]), f"por {s['uploader']}" if s["uploader"] else "")
                if x
            ),
            "action": {"type": "link", "url": s["url"]},
        }
        for s in r["results"]
    ]
    return {"results": items, "total": r["total"], "has_next": r["has_next"]}


def _encore_item(s: dict) -> dict:
    return {
        "title": s["title"],
        "subtitle": s["artist"],
        "detail": " · ".join(
            x
            for x in (_mmss(s["seconds"]), f"chart de {s['charter']}" if s["charter"] else "")
            if x
        ),
        "action": {
            "type": "generate",
            "endpoint": "/api/encore/generate",
            "body": {
                "md5": s["md5"],
                "version": s["version"],
                "video": s["video"],
                "title": s["title"],
                "artist": s["artist"],
            },
        },
    }


def _encore(q: str, page: int) -> dict:
    r = encore.search(q, page)
    return {
        "results": [_encore_item(s) for s in r["results"]],
        "total": None,
        "has_next": r["has_next"],
    }


def _beatsaver_item(s: dict) -> dict:
    votes = f"{s['upvotes']:,} votos".replace(",", ".") if s.get("upvotes") else ""
    return {
        "title": s["title"],
        "subtitle": s["artist"],
        "detail": " · ".join(
            x
            for x in (_mmss(s["seconds"]), votes, f"mapa de {s['mapper']}" if s["mapper"] else "")
            if x
        ),
        "action": {
            "type": "generate",
            "endpoint": "/api/beatsaver/generate",
            "body": {"id": s["id"], "title": s["title"], "artist": s["artist"]},
        },
    }


def _beatsaver(q: str, page: int) -> dict:
    r = beatsaver.search(q, page)
    items = [_beatsaver_item(s) for s in r["results"]]
    return {"results": items, "total": r["total"], "has_next": r["has_next"]}


def _featured(q: str) -> list[dict]:
    """Peças em destaque (trilha da melodia já conferida) que batem com a busca."""
    words = [w for w in q.lower().split() if w]
    found = []
    for p in scores.FEATURED:
        text = f"{p['title']} {p['composer']}".lower()
        if words and all(w in text for w in words):
            found.append(
                {
                    "title": p["title"],
                    "subtitle": p["composer"],
                    "detail": "destaque: melodia conferida",
                    "action": {
                        "type": "generate",
                        "endpoint": "/api/scores/generate",
                        "body": {"file": p["file"], "title": p["title"], "part": p["part"]},
                    },
                }
            )
    return found


def _mutopia(q: str, page: int) -> dict:
    r = scores.search(q, page * scores.PAGE_SIZE)
    items = _featured(q) if page == 0 else []
    for s in r["results"]:
        title = s["title"]
        if s["file"].endswith(".zip"):
            action = {"type": "movements", "file": s["file"], "title": title}
        else:
            action = {
                "type": "generate",
                "endpoint": "/api/scores/generate",
                "body": {"file": s["file"], "title": title},
            }
        items.append(
            {
                "title": title,
                "subtitle": s["composer"],
                "detail": " · ".join(x for x in (s["instrument"], s["license"]) if x),
                "action": action,
            }
        )
    return {"results": items, "total": None, "has_next": r["has_next"]}


def _chords(q: str, page: int) -> dict:
    r = chordpacks.search(q, page)
    items = [
        {
            "title": chordpacks.title(p, p["key"], p["style"]),
            "subtitle": ", ".join(chordpacks.MOODS.get(t, t) for t in p["tags"]),
            "detail": chordpacks.MODES[p["mode"]][0] + (" · nova" if p["new"] else ""),
            "action": {
                "type": "generate",
                "endpoint": "/api/chords/generate",
                "body": {"id": p["id"], "key": p["key"], "style": p["style"]},
            },
        }
        for p in r["results"]
    ]
    return {"results": items, "total": r["total"], "has_next": r["has_next"]}


def _sitelinks(q: str, page: int) -> dict:
    items = [
        {
            "title": f"Pesquisar no {s['name']}",
            "subtitle": s["about"],
            "detail": "pesquisa na web restrita ao site",
            "action": {"type": "link", "url": s["url"]},
        }
        for s in (sitelinks.links(q) if page == 0 else [])
    ]
    return {"results": items, "total": len(items), "has_next": False}


def _scorelinks(q: str, page: int) -> dict:
    items = [
        {
            "title": f"Pesquisar no {s['name']}",
            "subtitle": s["about"],
            "detail": "pesquisa na web restrita ao site",
            "action": {"type": "link", "url": s["url"]},
        }
        for s in (sitelinks.links(q, "scores") if page == 0 else [])
    ]
    return {"results": items, "total": len(items), "has_next": False}


def _bitmidi(q: str, page: int) -> dict:
    r = bitmidi.search(q, page)
    items = [
        {
            "title": s["name"],
            "subtitle": "",
            "detail": "",
            "action": {"type": "link", "url": s["url"]},
        }
        for s in r["results"]
    ]
    return {"results": items, "total": None, "has_next": r["has_next"]}


PROVIDERS = {
    "bimmuda": _bimmuda,
    "rockcorpus": _rockcorpus,
    "lakh": _lakh,
    "midiworld": _midiworld,
    "xivmidi": _xivmidi,
    "bmpmidi": _bmpmidi,
    "ringtones": _ringtones,
    "buzzer": _buzzer,
    "coilmidi": _coilmidi,
    "midis101": _midis101,
    "midisite": _midisite,
    "mcutils": _mcutils,
    "noteblockworld": _noteblockworld,
    "mutopia": _mutopia,
    "lieder": _lieder,
    "chords": _chords,
    "sitelinks": _sitelinks,
    "scorelinks": _scorelinks,
    "bitmidi": _bitmidi,
    "encore": _encore,
    "beatsaver": _beatsaver,
}
_pool = ThreadPoolExecutor(max_workers=len(PROVIDERS), thread_name_prefix="busca")


def _one(source: str, q: str, page: int) -> dict:
    info = SOURCES[source] | {"id": source}
    try:
        data = PROVIDERS[source](q, page)
    except ValueError as e:
        return info | {"results": [], "error": str(e)}
    except Exception:  # noqa: BLE001 - site fora do ar, HTML mudou...: só esta fonte falha
        return info | {"results": [], "error": "fonte indisponível agora"}
    return info | data | {"page": page}


def search(q: str, source: str | None = None, page: int = 0) -> dict:
    """Todas as fontes (página 0) ou uma só (`source`, qualquer página)."""
    q = " ".join(q.split())
    if not q or len(q) > 100:
        raise ValueError("digite o que buscar (até 100 caracteres)")
    if source is not None:
        if source not in PROVIDERS:
            raise ValueError(f"fonte desconhecida: {source}")
        return {"query": q, "sources": [_one(source, q, page)]}
    futures = {s: _pool.submit(_one, s, q, 0) for s in PROVIDERS}
    wait(futures.values(), timeout=TIMEOUT)
    out = []
    for s, f in futures.items():
        if f.done():
            out.append(f.result())
        else:
            out.append(
                SOURCES[s] | {"id": s, "results": [], "error": "demorou demais para responder"}
            )
    return {"query": q, "sources": out}


# --- biblioteca sem busca: prateleiras com o que é mais baixado em cada acervo ---

POPULAR_TTL = 6 * 3600.0  # s; o ranking dos sites muda devagar
_popular_cache: dict[str, tuple[float, dict]] = {}
_building: dict[str, Future] = {}  # prateleira sendo montada agora: quem pedir espera a mesma
_building_lock = threading.Lock()


def _downloads(n) -> str:
    return f"{n:,} downloads".replace(",", ".") if n else ""


def _shelf_week() -> list[dict]:
    return [
        {
            "title": s["title"],
            "subtitle": "",
            "detail": _downloads(s["downloads"]) + " no total",  # o ranking é da semana
            "action": {
                "type": "generate",
                "endpoint": "/api/midis101/generate",
                "body": {"slug": s["slug"], "title": s["title"]},
            },
        }
        for s in midis101.popular()
    ]


def _shelf_solo() -> list[dict]:
    return [
        {
            "title": s["title"],
            "subtitle": s["artist"],
            "detail": " · ".join(
                x for x in (_downloads(s.get("downloads")), *s["instruments"]) if x
            ),
            "action": {
                "type": "generate",
                "endpoint": "/api/xivmidi/generate",
                "body": {"id": s["id"], "title": s["title"], "artist": s["artist"]},
            },
        }
        for s in xivmidi.popular()
    ]


def _shelf_coil() -> list[dict]:
    return [
        {
            "title": s["title"],
            "subtitle": "",
            "detail": "",
            "action": {
                "type": "generate",
                "endpoint": "/api/coilmidi/generate",
                "body": {"source": s["source"], "path": s["path"]},
            },
        }
        for s in coilmidi.index()
        if s["source"] == "tesla"
    ]


def _shelf_billboard() -> list[dict]:
    return [_bimmuda_item(s) for s in bimmuda.index() if s["position"] == 1]


def _shelf_rock() -> list[dict]:
    return [_rock_item(s) for s in rockcorpus.index()[:50]]


def _shelf_buzzer() -> list[dict]:
    return [_buzzer_item(s) for s in buzzersongs.index()]


def _shelf_classic() -> list[dict]:
    return [
        {
            "title": p["title"],
            "subtitle": p["composer"],
            "detail": "melodia conferida",
            "action": {
                "type": "generate",
                "endpoint": "/api/scores/generate",
                "body": {"file": p["file"], "title": p["title"], "part": p["part"]},
            },
        }
        for p in scores.FEATURED
    ]


def _shelf_bitmidi() -> list[dict]:
    return [
        {
            "title": re.sub(r"\.midi?$", "", s["name"], flags=re.IGNORECASE),
            "subtitle": "",
            "detail": "",
            "action": {"type": "link", "url": s["url"]},
        }
        for s in bitmidi.popular()
    ]


def _shelf_beatsaver() -> list[dict]:
    return [_beatsaver_item(s) for s in beatsaver.popular()]


SHELVES = {
    "week": (
        "Mais baixadas da semana",
        "O top da semana no Midis101 (MIDI completo; o app tira a melodia).",
        "midis101",
        _shelf_week,
    ),
    "billboard": (
        "Nº 1 da Billboard, ano a ano",
        "A melodia da música mais tocada de cada ano, da mais recente a 1950, já em uma voz.",
        "bimmuda",
        _shelf_billboard,
    ),
    "rock": (
        "Clássicos do rock",
        "A melodia cantada das 50 primeiras da lista da Rolling Stone (Rock Corpus, CC BY 4.0).",
        "rockcorpus",
        _shelf_rock,
    ),
    "solo": (
        "Arranjos de 1 voz mais baixados",
        "Os arranjos solo mais baixados do XIVMIDI: já são uma voz só, soam limpos na bobina.",
        "xivmidi",
        _shelf_solo,
    ),
    "coil": (
        "Feitas para bobina de Tesla",
        "MIDIs arranjados para bobinas musicais (teslaworksumn/tesla-coil-midi).",
        "coilmidi",
        _shelf_coil,
    ),
    "buzzer": (
        "Feitas para buzzer",
        "Melodias escritas para o buzzer do Arduino: uma nota por vez, como na bobina.",
        "buzzer",
        _shelf_buzzer,
    ),
    "classic": (
        "Clássicas famosas",
        "Peças do Mutopia com a trilha da melodia já escolhida (domínio público e CC).",
        "mutopia",
        _shelf_classic,
    ),
    "beatsaver": (
        "Destaques do Beat Saber",
        (
            "Mapas com curadoria mais bem avaliados do BeatSaver: o áudio vira melodia cortada "
            "no ritmo marcado pelo mapa (modo inteligente, demora mais)."
        ),
        "beatsaver",
        _shelf_beatsaver,
    ),
    "bitmidi": (
        "Populares no BitMidi",
        "Só link: o site não permite baixar automaticamente. Abra, baixe o .mid e envie.",
        "bitmidi",
        _shelf_bitmidi,
    ),
}


def _shelf(key: str) -> dict:
    """Monta a prateleira (vai ao site) e guarda no cache se veio alguma coisa."""
    title, about, source, build = SHELVES[key]
    info = {"id": key, "title": title, "about": about, "source": SOURCES[source]["label"]}
    try:
        items = build()
    except Exception:  # noqa: BLE001 - site fora do ar ou HTML mudou: só esta prateleira falha
        return info | {"results": [], "error": "fonte indisponível agora"}
    data = info | {"results": items}
    if items:  # prateleira vazia (HTML mudou?) é tentada de novo na próxima visita
        _popular_cache[key] = (time.monotonic(), data)
    return data


def _build(key: str) -> Future:
    """Montagem da prateleira em segundo plano, uma por vez: pedidos juntos esperam a mesma."""
    with _building_lock:
        running = _building.get(key)
        if running is None or running.done():
            running = _building[key] = _pool.submit(_shelf, key)
        return running


def warm() -> None:
    """Enche o cache das prateleiras ao subir o servidor, sem esperar.

    Sem isso, a 1ª visita depois de um restart esperava os sites e a prateleira mais lenta
    (Midis101) passava dos 20 s, aparecendo vazia com "demorou demais para responder".
    """
    for key in SHELVES:
        _build(key)


def popular() -> dict:
    """Todas as prateleiras em paralelo; a que demorar aparece com erro, sem segurar as outras.

    Cache vencido continua aparecendo enquanto a versão nova é montada em segundo plano.
    """
    now = time.monotonic()
    ready: dict[str, dict] = {}
    futures: dict[str, Future] = {}
    for k in SHELVES:
        hit = _popular_cache.get(k)
        if hit is None:
            futures[k] = _build(k)
            continue
        if now - hit[0] >= POPULAR_TTL:
            _build(k)  # atualiza para a próxima visita; esta já mostra a anterior
        ready[k] = hit[1]
    wait(futures.values(), timeout=TIMEOUT)
    shelves = []
    for k, (title, about, source, _) in SHELVES.items():
        if k in ready:
            shelves.append(ready[k])
            continue
        f = futures[k]
        shelves.append(
            f.result()
            if f.done()
            else {
                "id": k,
                "title": title,
                "about": about,
                "source": SOURCES[source]["label"],
                "results": [],
                "error": "demorou demais para responder",
            }
        )
    return {"shelves": shelves}
