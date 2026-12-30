"""Which integer constants the key scanner is not shown. Called by secret_check.py; touches no file.

A program sets a published constant to a variable a hash table or a generator calls its key, and gitleaks reads the
name, the sign and the number as a key. So a number that code assigns or lists is blanked, byte for byte: every line and
every other byte stays where it was. It is blanked by spaces, which gitleaks' rule takes between a name that holds
`key` and its sign: a number that stands there leaves the value behind the sign to be told.

Only a number like that is blanked:
- `0x` and 16 hexadecimal digits at the most, what 64 bits hold, then nothing but the suffix of an integer type;
- behind it stands what ends a value for gitleaks (a blank, `;`, a quote, a line's end);
- ahead of it, blanks aside, stands `=`, or what opens or parts a list (`{`, `(`, `[`, `,`). A number behind a `:`, a
  `|`, a `>`, a `?` or a word (`Bearer 0x...`) is shown;
- behind a `=` or a `,`, one with no suffix has a blank between: `API_KEY=0x...` is how a setting or an argument is
  written, and `password,0x...` how a table of values is;
- a `=` it is glued to is that of a name or an operator, not a letter of a longer value."""

from __future__ import annotations

import re

# generic-api-key of gitleaks takes a value of 10 characters or more, and passes over 5 spaces at the most to
# reach one: a number this long leaves too many spaces for it to reach the word behind them.
SHORTEST_KEY_CHARACTERS = 10
# C and C++ (`ULL`), JavaScript (`n`), Rust (`_u64`)
_SUFFIX = rb"[uU](?:ll|LL|[lL])?|(?:ll|LL|[lL])[uU]?|n|_?[ui](?:8|16|32|64|128|size)"
# It starts by the letters `0x` themselves, so that only the places that hold them are tried.
CONSTANT = re.compile(rb"0[xX][0-9a-fA-F]{1,16}(?P<suffix>" + _SUFFIX + rb")?(?=[\s;\"'`]|\\[nr]|\Z)")
BLANKS = b" \t\r\n"
LIST_SIGNS = b"{(["
# The letters of a word a `=` is glued to, and what ahead of such a word makes it a value: a sign, past quotes.
WORD = frozenset(b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.+/-")
QUOTED = BLANKS + b"\"'`"
SETS = b"=:,>|?"


def _ahead(data: bytes, end: int, passed: bytes | frozenset[int]) -> int:
    """Where the run of the letters `passed` that ends at `end` starts."""
    while end > 0 and data[end - 1] in passed:
        end -= 1
    return end


def _inside_a_value(data: bytes, start: int) -> bool:
    """Whether the `=` glued ahead of `start` is a letter of a longer value: `name = abc=0x...`, not `name=0x...`."""
    word = _ahead(data, start - 1, WORD)
    if word == start - 1:
        return False        # `==`, `:=`, `|=`: an operator
    sign = _ahead(data, word, QUOTED)
    return sign > 0 and data[sign - 1] in SETS


def _set_or_listed(data: bytes, start: int, suffixed: bool) -> bool:
    """Whether the number at `start` stands where code assigns one or lists one."""
    sign = _ahead(data, start, BLANKS)
    if sign == 0:
        return False
    if data[sign - 1] in LIST_SIGNS:
        return True
    if data[sign - 1:sign] == b",":
        return suffixed or sign < start
    if data[sign - 1:sign] != b"=":
        return False
    if sign < start:
        return suffixed or data[start - 1] in b" \t"
    return suffixed and not _inside_a_value(data, start)


def blanked(data: bytes) -> bytes:
    """The data with each such number replaced by as many spaces."""
    def spaces(found: re.Match[bytes]) -> bytes:
        if len(found[0]) < SHORTEST_KEY_CHARACTERS or not _set_or_listed(data, found.start(), bool(found["suffix"])):
            return found[0]
        return b" " * len(found[0])
    return CONSTANT.sub(spaces, data)
