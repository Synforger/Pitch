"""Which signs of a chain of emptied members the key scanner is not shown. Called by secret_check.py; touches no file.

A compiler of TypeScript empties what a file will export in one chain (`t.a=t.b=void 0`). gitleaks reads
a member whose name holds `key` or `token` as the name of a key, and the next member with its `=void` as the value.
So the signs that join such a chain are blanked, byte for byte: every line and every other byte stays where it was.

Nothing that could be a key is blanked:
- only the `=` signs are, so a key with a shape of its own is still seen where it stands, in a name too;
- the chain holds members of one object and nothing else, and ends by emptying them: no value is set in it."""

from __future__ import annotations

import re

_MEMBER = rb"\.[A-Za-z_$][\w$]{0,99}"
_SETS = rb"[ \t]{0,3}=[ \t]{0,3}"
#: Read from the head of a chain alone, so that a long one is not read again from each of its members: what comes before
#: it is no `=`, with as many spaces between as `_SETS` takes.
CHAIN = re.compile(rb"(?<![\w$.=])(?<!=[ \t])(?<!=[ \t]{2})(?<!=[ \t]{3})(?P<object>[A-Za-z_$][\w$]{0,30})" + _MEMBER
                   + rb"(?:" + _SETS + rb"(?P=object)" + _MEMBER + rb")+" + _SETS + rb"void 0(?![\w$.])")


def blanked(data: bytes) -> bytes:
    """The data with each `=` of such a chain replaced by a space."""
    return CHAIN.sub(lambda found: found[0].replace(b"=", b" "), data)
