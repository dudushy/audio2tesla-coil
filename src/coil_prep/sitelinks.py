"""Sites antigos de MIDI sem busca nem API (da lista awesome-midi-sources): só link.

Nenhum deles tem busca própria utilizável nem licença para download automático, e o VGMusic pede
para não linkar direto os arquivos. Por isso o app não acessa esses sites: monta uma pesquisa na
web restrita a cada um (DuckDuckGo, `site:`) com o texto buscado. A pessoa abre, baixa o .mid e
envia em Gerar.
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


def links(query: str) -> list[dict]:
    """Um link de pesquisa por site: [{name, url, about}]."""
    query = " ".join(query.split())
    if not query or len(query) > 100:
        raise ValueError("digite o que buscar (até 100 caracteres)")
    return [
        {
            "name": s["name"],
            "url": SEARCH_URL + urllib.parse.quote_plus(f"site:{s['domain']} {query}"),
            "about": s["about"],
        }
        for s in SITES
    ]
