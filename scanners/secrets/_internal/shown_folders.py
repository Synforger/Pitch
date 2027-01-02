"""Which folder names of a log line the key scanner is not shown. Called by secret_check.py; touches no file.

A program writes the folder of a call and the id it gave the call into one line (`cwd=/work/<words>-keys -> sid=<id>`).
gitleaks reads a folder whose name holds `key` or `token` as the name of a key, the `>` of the arrow as the sign that
sets it, and the id as its value. So the name of that folder is blanked, byte for byte: every line and every other
byte stays where it was, and what stands behind the arrow is read under its own name.

Only one that cannot hide a key is blanked:
- it is the last part of a path from the root: `API_KEY -> sid=...` names a key;
- it is words of small letters, with a number at most ahead of them, as no made key is;
- what stands behind the arrow is set under a name of its own that ends in `id`: a value with no name there may be
  what the path names, and with no arrow the path may be where a key is put (`secret/api_key value=...`)."""

from __future__ import annotations

import re

_ARROW_TO_AN_ID = re.compile(rb"[ \t]->[ \t](?=[a-z_]{0,40}id=)")
_FOLDER = re.compile(rb"(?:\A|[\s=])/(?:[^\s/\"'`=:;,]{1,255}/){0,40}((?:\d{1,6}-)?[a-z]{2,20}(?:-[a-z]{2,20}){0,9})\Z")
#: The longest path looked at ahead of an arrow.
_PATH_BYTES = 4096


def blanked(data: bytes) -> bytes:
    """The data with each such name replaced by as many spaces."""
    if b"->" not in data:
        return data
    kept, read_to = [], 0
    for arrow in _ARROW_TO_AN_ID.finditer(data):
        # looked back no further than a path is long, so that a long line of arrows is not walked again for each
        line_from = max(arrow.start() - _PATH_BYTES, read_to)
        line_from = max(data.rfind(b"\n", line_from, arrow.start()) + 1, line_from)
        ahead = data[line_from:arrow.start()]
        # the path is what stands behind the last blank or `=`, so that a long line is not walked from its head
        path_from = max(map(ahead.rfind, (b" ", b"\t", b"=")))
        if found := _FOLDER.search(ahead, max(path_from, 0)):
            start, end = (line_from + at for at in found.span(1))
            kept += [data[read_to:start], b" " * (end - start)]
            read_to = end
    return b"".join([*kept, data[read_to:]])
