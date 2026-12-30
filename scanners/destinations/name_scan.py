"""The strings of a program or a packed file, and whether they hold a name or an identifier of a
boundary the file may not carry. Called by the gate of handed files (agent-hooks' handed_gate.py) with
the names and shapes send-scan.py collected for one recipient. Touches no file.

What is read is what `strings` reads (runs of printable bytes, UTF-8 included) and the wide ASCII
strings a Windows program keeps; a name that is not ASCII is also looked for as its bytes are written
in UTF-16 and cp932. The documents of other boundaries are not compared: a program holds too much
that everybody writes.

Gigabytes are looked through, so a pattern is run only on the lines that hold a word every match of
it holds; a pattern with no such word is run on everything."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator

A_NAME = "a name"
AN_IDENTIFIER = "an identifier"
# Every byte that is no part of a string ends the line.
STRING_BYTES = bytes(byte if byte == 9 or 32 <= byte < 127 or byte >= 128 else 10 for byte in range(256))
WIDE = re.compile(rb"(?:[\x20-\x7e]\x00){3}")
# How far on each side of a hit a fine phrase may reach into the strings beside it.
BESIDE_BYTES = 200
# Past this many lines that hold the word, running the pattern on everything once is cheaper.
LINES_AT_MOST = 2000


class NameScan:
    """The names and identifier shapes one recipient's files may not carry."""

    def __init__(self, names: list[tuple[str, re.Pattern[str]]], shapes: list[re.Pattern[str]],
                 allowed: list[str] = ()) -> None:
        """`names` are (the name, how it is found in a text); `allowed` are phrases that are fine. A phrase may span
        strings that lie beside each other in the file, written with a space between two."""
        self._patterns = [(A_NAME, _needle(word), shape) for word, shape in names] \
            + [(AN_IDENTIFIER, _needle(_literal_of(shape)), shape) for shape in shapes]
        self._encoded = [spelled for word, _ in names if not word.isascii() for spelled in _spellings(word)]
        self._allowed = [re.compile(re.escape(phrase), re.IGNORECASE) for phrase in allowed if phrase]

    @staticmethod
    def strings_of(data: bytes) -> bytes:
        """The strings of some bytes, one a line."""
        found = data.translate(STRING_BYTES)
        if WIDE.search(data):   # every other byte, from an even and from an odd offset
            found = b"\n".join((found, data[0::2].translate(STRING_BYTES), data[1::2].translate(STRING_BYTES)))
        return found

    def kinds(self, data: bytes, strings: bytes | None = None) -> set[str]:
        """Which of A_NAME and AN_IDENTIFIER the strings of `data` hold."""
        strings = self.strings_of(data) if strings is None else strings
        lowered = strings.lower()
        found = {A_NAME} if any(spelled in data for spelled in self._encoded) else set()
        for kind, needle, pattern in self._patterns:
            if kind not in found and needle in lowered \
                    and any(self._holds(pattern, text, beside) for text, beside in _texts_with(strings, lowered, needle)):
                found.add(kind)
        return found

    def _holds(self, pattern: re.Pattern[str], data: bytes, beside: bytes) -> bool:
        """Whether the pattern is in the string, once the fine phrases are taken out of it; and, when it is, still in
        the string with those beside it once they are taken out of all of them."""
        for each in (data, beside):
            text = each.decode("utf-8", "replace")
            for phrase in self._allowed:
                text = phrase.sub(" ", text)
            if pattern.search(text) is None:
                return False
        return True


def _texts_with(strings: bytes, lowered: bytes, needle: bytes) -> Iterator[tuple[bytes, bytes]]:
    """The lines of `strings` that hold `needle`, each with the line and those beside it joined by spaces; or all of
    it at once when that is no use."""
    if not needle or lowered.count(needle) > LINES_AT_MOST:
        yield strings, strings
        return
    at = lowered.find(needle)
    while at >= 0:
        start = lowered.rfind(b"\n", 0, at) + 1
        end = lowered.find(b"\n", at + len(needle))
        end = len(lowered) if end < 0 else end
        near = strings[max(0, start - BESIDE_BYTES):end + BESIDE_BYTES]
        yield strings[start:end], b" ".join(filter(None, near.split(b"\n")))
        at = lowered.find(needle, end)


def _needle(word: str) -> bytes:
    return word.lower().encode("utf-8")


def _literal_of(shape: re.Pattern[str]) -> str:
    """The longest run of plain characters every match of the pattern holds; empty when there is none
    to be told. Only the characters that stand by themselves at the top of the pattern are sure."""
    try:
        parsed = re._parser.parse(shape.pattern, shape.flags)
    except (AttributeError, re.error):
        return ""
    longest, run = "", ""
    for operation, argument in parsed:
        run = run + chr(argument) if str(operation) == "LITERAL" else ""
        longest = max(longest, run, key=len)
    return longest


def _spellings(word: str) -> set[bytes]:
    """The bytes a name that is not ASCII is written in, besides precomposed UTF-8."""
    found = {unicodedata.normalize("NFD", word).encode("utf-8")}
    for encoding in ("utf-16-le", "utf-16-be", "cp932"):
        try:
            found.add(word.encode(encoding))
        except UnicodeError:
            continue
    return found
