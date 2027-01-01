"""Sites sem busca utilizável nem download automático permitido: só link.

Dois grupos:
- "midi": sites antigos de MIDI (da lista awesome-midi-sources). O VGMusic pede para não linkar
  direto os arquivos.
- "scores": sites de partituras e melodias da comunidade. O robots.txt ou os termos deles proíbem
  o download automático (MuseScore, Music Box Maniacs, IMSLP, Musica Brasilis), exigem conta
  (Flat.io) ou os termos ainda não foram conferidos (Ichigo's, VGLeadSheets, abcnotation, Cyber
  Hymnal, National Anthems).
Por isso o app não acessa nenhum deles: monta uma pesquisa na web restrita a cada site (DuckDuckGo,
`site:`) com o texto buscado. A pessoa abre, baixa o arquivo e envia em Gerar ou na aba Enviar.
"""

import urllib.parse

SEARCH_URL = "https://duckduckgo.com/?q="
SITES = [
    {
        "name": "VGMusic",
        "domain": "vgmusic.com",
        "about": "músicas de videogame (NES, SNES, Mega Drive, PC...) refeitas por fãs; "
        "direitos dos autores, uso pessoal",
    },
    {
        "name": "Bach Central",
        "domain": "bachcentral.com",
        "about": "obras de J. S. Bach organizadas por BWV",
    },
    {
        "name": "UltraStar (USDB)",
        "domain": "usdb.animux.de",
        "about": "karaokê com a melodia cantada nota a nota; o site exige conta: entre, baixe o "
        ".txt e envie em Gerar ou na aba Enviar",
    },
    {
        "name": "Midikaos",
        "domain": "midikaos.mnstrl.org",
        "about": "~3 mil MIDIs de música do mundo e folclore reunidos por um professor",
    },
]
SCORE_SITES = [
    {
        "name": "MuseScore",
        "domain": "musescore.com",
        "about": "o maior acervo de partituras da comunidade, com muito pop; baixar pede conta "
        "(e Pro, na maioria). Baixe em MusicXML ou MIDI e envie",
    },
    {
        "name": "Flat.io",
        "domain": "flat.io",
        "about": "partituras públicas da comunidade; com conta, exporte em MusicXML, MIDI ou ABC",
    },
    {
        "name": "Music Box Maniacs",
        "domain": "musicboxmaniacs.com",
        "about": "~100 mil melodias arranjadas para caixinha de música (poucas notas, simples); "
        "exportar o MIDI pede login",
    },
    {
        "name": "Ichigo's Sheet Music",
        "domain": "ichigos.com",
        "about": "partituras de anime e jogos, com MIDI e uma seção de melodia com cifra",
    },
    {
        "name": "VGLeadSheets",
        "domain": "vgleadsheets.com",
        "about": "melodia e cifra de músicas de jogos, em PDF (o app ainda não lê PDF: abra no "
        "MuseScore e exporte em MusicXML)",
    },
    {
        "name": "IMSLP",
        "domain": "imslp.org",
        "about": "partituras em domínio público, quase tudo PDF escaneado; algumas obras têm "
        "MIDI ou MusicXML",
    },
    {
        "name": "Musica Brasilis",
        "domain": "musicabrasilis.org.br",
        "about": "partituras de compositores brasileiros (Nazareth, Chiquinha Gonzaga...)",
    },
    {
        "name": "abcnotation.com",
        "domain": "abcnotation.com",
        "about": "índice de melodias em ABC de vários sites: copie o texto e cole na aba Enviar",
    },
    {
        "name": "Cyber Hymnal",
        "domain": "hymntime.com",
        "about": "mais de 17 mil hinos, cada um com MIDI a quatro vozes (a melodia é a mais aguda)",
    },
    {
        "name": "National Anthems",
        "domain": "nationalanthems.info",
        "about": "hinos nacionais de todos os países, com partitura",
    },
]
GROUPS = {"midi": SITES, "scores": SCORE_SITES}


def links(query: str, group: str = "midi") -> list[dict]:
    """Um link de pesquisa por site do grupo: [{name, url, about}]."""
    query = " ".join(query.split())
    if not query or len(query) > 100:
        raise ValueError("digite o que buscar (até 100 caracteres)")
    return [
        {
            "name": s["name"],
            "url": SEARCH_URL + urllib.parse.quote_plus(f"site:{s['domain']} {query}"),
            "about": s["about"],
        }
        for s in GROUPS[group]
    ]
