"""Which integer constants the key scanner is not shown. Called by secret_check.py; touches no file.

A program sets a published constant to a variable a hash table or a generator calls its key, and gitleaks reads the
name, the sign and the number as a key. So a number written as code writes an integer is blanked, byte for byte: every
line and every other byte stays where it was. It is blanked by spaces, which gitleaks' rule takes between a name that
holds `key` and its sign: a number that stands there leaves the value behind the sign to be told.

Only a number like that is blanked:
- `0x` and 16 hexadecimal digits at the most, what 64 bits hold, then nothing but the suffix of an integer type;
- it is a word of its own: nothing that a value of a key is written with stands against it, `=` ahead of it apart;
- no quote opens ahead of it: a quoted number is a string, and a string may be a key."""

from __future__ import annotations

import re

# generic-api-key of gitleaks takes a value of 10 characters or more, and passes over 5 spaces at the most to
# reach one: a number this long leaves too many spaces for it to reach the word behind them.
SHORTEST_KEY_CHARACTERS = 10
# C and C++ (`ULL`), JavaScript (`n`), Rust (`_u64`)
_SUFFIX = rb"(?:[uU](?:ll|LL|[lL])?|(?:ll|LL|[lL])[uU]?|n|_?[ui](?:8|16|32|64|128|size))?"
# It starts by the letters `0x` themselves, so that only the places that hold them are tried.
CONSTANT = re.compile(rb"0[xX](?<![\w.+/$-]0[xX])[0-9a-fA-F]{1,16}" + _SUFFIX + rb"(?![\w.+/=-])")
QUOTES = b"\"'`"
BLANKS = b" \t"


def blanked(data: bytes) -> bytes:
    """The data with each such number replaced by as many spaces."""
    def spaces(found: re.Match[bytes]) -> bytes:
        ahead = found.start() - 1
        while ahead >= 0 and data[ahead] in BLANKS:
            ahead -= 1
        if (ahead >= 0 and data[ahead] in QUOTES) or len(found[0]) < SHORTEST_KEY_CHARACTERS:
            return found[0]
        return b" " * len(found[0])
    return CONSTANT.sub(spaces, data)
