"""Which names of a list the key scanner is not shown. Called by secret_check.py; touches no file.

Claude Code writes the features it asks for into every request it records, as a list of names that end in a day
(`"oauth-<day>","interleaved-thinking-<day>"`). gitleaks reads a name that holds `oauth` or `token` as the name of a
key, the comma as the sign that sets it, and the next name as its value. So the first of the two is blanked, byte for
byte: every line and every other byte stays where it was.

Only one that cannot hide a key is blanked:
- it holds a word that names a key: gitleaks takes no other name for one, so any other is left as it is;
- it stands in a list, behind `[` or `,`: what is set behind `:` or `=` may be a password;
- it is words of small letters and a day, as no made key is;
- what stands right behind it is another such name: a key there would be told by the name ahead of it."""

from __future__ import annotations

import re

_NAME = rb"[a-z]{2,20}(?:-[a-z]{2,20}){0,7}-20\d\d-?[01]\d-?[0-3]\d"
#: The words that make a name the name of a key, as gitleaks' `generic-api-key` rule lists them.
_NAMES_A_KEY = rb"(?=[a-z-]{0,150}(?:access|api|auth|cred|key|passw|secret|token))"
IN_A_LIST = re.compile(rb"([\[,]\s{0,12}[\"']?)" + _NAMES_A_KEY + rb"(" + _NAME + rb")(?=[\"']?\s{0,12},\s{0,12}[\"']?" + _NAME + rb"(?![\w.=-]))")


def blanked(data: bytes) -> bytes:
    """The data with each such name replaced by as many spaces."""
    return IN_A_LIST.sub(lambda found: found[1] + b" " * len(found[2]), data)
