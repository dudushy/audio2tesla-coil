"""Partituras e melodias em texto que viram .mid ao chegar: MusicXML, ABC, RTTTL, UltraStar e
código de bipe (Arduino, beep e M300).

Um só lugar decide o formato, pelo nome do arquivo e, no .txt e no texto colado, pelo conteúdo.
O .mid que sai é gerado como qualquer outro arquivo de notas enviado ao app.

Na linha de comando, para converter sem abrir o app:

    python -m coil_prep.importers partitura.mxl saida.mid
"""

import re
import struct
import sys
import zlib
from pathlib import Path

from . import abcnotation, musicxml, ringtones, tonetext, ultrastar
from .notation import to_midi

RTTTL_EXT = ".rtttl"
TEXT_EXTS = {ultrastar.EXT, abcnotation.EXT, RTTTL_EXT} | tonetext.EXTS
EXTS = TEXT_EXTS | musicxml.EXTS  # tudo o que vira .mid ao chegar
MAX_TEXT = abcnotation.MAX_TEXT
# "nome:d=4,o=5,b=120:notas": o trecho do meio só traz os padrões d, o e b
_RTTTL = re.compile(r"[^:]{0,80}:(?:[dob]=\d{1,4},?){0,3}:.", re.IGNORECASE)
# o que um arquivo malformado consegue provocar além do ValueError dos leitores: número que
# estoura, zip truncado, trilhas demais para o MIDI
_BROKEN = (ArithmeticError, EOFError, RecursionError, struct.error, zlib.error)


def looks_like_rtttl(text: str) -> bool:
    return bool(_RTTTL.match("".join(text[:400].split())))


def _guard(read, *args) -> bytes:
    try:
        return read(*args)
    except _BROKEN:
        raise ValueError("o arquivo está corrompido ou tem números absurdos") from None


def _abc(text: str) -> bytes:
    return to_midi(abcnotation.parse(text))


def _rtttl(text: str) -> bytes:
    return ringtones.to_midi(" ".join(text.split()))


def _tone(text: str) -> bytes:
    return to_midi(tonetext.parse(text))


def text_to_midi(text: str) -> bytes:
    """Texto colado ou .txt: descobre o formato (UltraStar, ABC, bipe ou RTTTL) e converte."""
    head = text[:4096]
    if ultrastar.looks_like(head.encode("latin-1", "replace")):
        return _guard(ultrastar.to_midi, text)
    if abcnotation.looks_like(text):
        return _guard(_abc, text)
    if tonetext.looks_like(text):
        return _guard(_tone, text)
    if looks_like_rtttl(text):
        return _guard(_rtttl, text)
    if "#BPM:" in head.upper():  # UltraStar sem #TITLE nem #ARTIST
        return _guard(ultrastar.to_midi, text)
    raise ValueError(
        "não reconheci o texto: esperado um toque RTTTL (nome:d=4,o=5,b=120:notas), "
        "uma música em ABC (com o campo K:), uma melodia de Arduino (NOTE_xx), de beep ou "
        "de M300, ou um .txt do UltraStar"
    )


def title_of(text: str) -> str:
    """Nome que o próprio texto traz: o campo T: do ABC ou o começo do RTTTL."""
    if abcnotation.looks_like(text):
        for line in text.splitlines()[:200]:
            if line.lstrip().startswith("T:"):
                return " ".join(line.split(":", 1)[1].split())[:80]
        return ""
    if looks_like_rtttl(text):
        return " ".join(text.split(":", 1)[0].split())[:80]
    return ""


def convert(data: bytes, ext: str) -> bytes:
    """Arquivo de partitura ou melodia -> .mid. `ext` em minúsculas, com o ponto."""
    if ext in musicxml.EXTS:
        return _guard(musicxml.convert, data)
    if ext not in TEXT_EXTS:
        raise ValueError(f"formato não suportado: {ext}")
    text = abcnotation.decode(data)
    if ext == abcnotation.EXT:
        return _guard(_abc, text)
    if ext == RTTTL_EXT:
        return _guard(_rtttl, text)
    if ext in tonetext.EXTS:
        return _guard(_tone, text)
    return text_to_midi(text)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("uso: python -m coil_prep.importers <entrada> <saida.mid>", file=sys.stderr)
        return 2
    source, dest = Path(argv[0]), Path(argv[1])
    try:
        midi = convert(source.read_bytes(), source.suffix.lower())
    except (OSError, ValueError) as e:
        print(f"erro: {e}", file=sys.stderr)
        return 1
    dest.write_bytes(midi)
    print(f"{dest} ({len(midi)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
