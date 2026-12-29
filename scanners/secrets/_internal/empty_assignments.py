"""Which empty assignments the key scanner is not shown. Called by secret_check.py; touches no file.

A command that empties a variable for the program it starts writes `GITHUB_TOKEN= A=b program`.
gitleaks passes over the space after `GITHUB_TOKEN=` and reads the assignment behind it, name and all,
as the value of the token. So the empty assignment is blanked, byte for byte: every line and every
other byte stays where it was.

Only one that cannot hide a key is blanked:
- the value behind it is shorter than any key gitleaks' rule for keys with no shape of their own takes;
- the two stand on one line;
- its name is no key in base32, which is capitals and digits, ends in `=` and holds no `_`: the name
  holds a `_`, or is shorter than a key."""

from __future__ import annotations

import re

# generic-api-key of gitleaks takes a value of 10 characters or more.
SHORTEST_KEY_CHARACTERS = 10
_NAME = rb"[A-Z_][A-Z0-9_]*="
_EMPTIED = rb"(?:[A-Z0-9]*_[A-Z0-9_]*|[A-Z][A-Z0-9]{0,%d})=" % (SHORTEST_KEY_CHARACTERS - 2)
EMPTY = re.compile(rb"(?<![\w.$=-])" + _EMPTIED + rb"(?:\"\"|'')?(?=[ \t]+" + _NAME
                   + rb"[^\s=]\S{0,%d}(?:\s|\Z))" % (SHORTEST_KEY_CHARACTERS - 2))


def blanked(data: bytes) -> bytes:
    """The data with each such empty assignment replaced by as many spaces."""
    return EMPTY.sub(lambda found: b" " * len(found[0]), data)
