"""Which integer constants the key scanner is not shown. Called by secret_check.py; touches no file.

A program sets a published constant to a variable a hash table or a generator calls its key, and gitleaks reads the
name, the sign and the number as a key. So a number written as code writes an integer is blanked, byte for byte: every
line and every other byte stays where it was. It is blanked by spaces, which gitleaks' rule takes between a name that
holds `key` and its sign: a number that stands there leaves the value behind the sign to be told.

Only a number like that is blanked:
- `0x` and 16 hexadecimal digits at the most, what 64 bits hold, then nothing but the suffix of an integer type;
- it is the whole of its value: ahead of it stands a blank or a sign that sets or separates, a `=` or `:` glued to
  it being that of a name or an operator and no letter of a longer value; behind it stands what ends a value for
  gitleaks (a blank, `;`, a quote, a line's end);
- no quote opens ahead of it: a quoted number is a string, and a string may be a key."""

from __future__ import annotations

import re

# generic-api-key of gitleaks takes a value of 10 characters or more, and passes over 5 spaces at the most to
# reach one: a number this long leaves too many spaces for it to reach the word behind them.
SHORTEST_KEY_CHARACTERS = 10
# C and C++ (`ULL`), JavaScript (`n`), Rust (`_u64`)
_SUFFIX = rb"(?:[uU](?:ll|LL|[lL])?|(?:ll|LL|[lL])[uU]?|n|_?[ui](?:8|16|32|64|128|size))?"
# It starts by the letters `0x` themselves, so that only the places that hold them are tried. What may stand around
# the number is listed, not what may not: any letter left out keeps the number shown.
CONSTANT = re.compile(rb"0[xX](?<![^\s=:({\[,>|?]0[xX])[0-9a-fA-F]{1,16}" + _SUFFIX
                      + rb"(?=[\s;\"'`]|\\[nr]|\Z)")
QUOTES = b"\"'`"
BLANKS = b" \t"
# The letters of a word a `=` or a `:` is glued to, and the signs that make the word behind them a value.
WORD = frozenset(b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.+/-")
SETS = b"=:,>|?"


def _ahead(data: bytes, end: int, passed: bytes | frozenset[int]) -> int:
    """Where the run of the letters `passed` that ends at `end` starts."""
    while end > 0 and data[end - 1] in passed:
        end -= 1
    return end


def _inside_a_value(data: bytes, start: int) -> bool:
    """Whether what starts at `start` is the rest of a value: `name = abc=0x...`, not `name=0x...` or `name:=0x...`."""
    glued = data[start - 1:start]
    if glued == b":":
        return start > 1 and data[start - 2] in WORD       # `alice:0x...`, not `key: 0x...`
    if glued != b"=":
        return False
    word = _ahead(data, start - 1, WORD)
    if word == start - 1:
        return False        # `==`, `:=`, `|=`: an operator
    sign = _ahead(data, word, BLANKS + QUOTES)
    return sign > 0 and data[sign - 1] in SETS


def blanked(data: bytes) -> bytes:
    """The data with each such number replaced by as many spaces."""
    def spaces(found: re.Match[bytes]) -> bytes:
        ahead = _ahead(data, found.start(), BLANKS)
        if (ahead > 0 and data[ahead - 1] in QUOTES) or _inside_a_value(data, found.start()) \
                or len(found[0]) < SHORTEST_KEY_CHARACTERS:
            return found[0]
        return b" " * len(found[0])
    return CONSTANT.sub(spaces, data)
