"""Which names of stored files the key scanner is not shown. Called by secret_check.py; touches no file.

A program that names a file by a short hash of what it holds keeps that name under `key` in its JSON
(`"key": "scene/<hash>"`). gitleaks reads the field as the name of a key and the path as its value. So the path is
blanked, byte for byte: every line and every other byte stays where it was.

Only one that cannot hide a key is blanked:
- its field is `key` alone, or says that it names something stored (`image_key`): `api_key` and the like are shown;
- it is folders of small letters, then 8 to 16 small hexadecimal digits, what 64 bits hold, and an ending at the most;
- the quotes hold nothing else, so a longer value is shown whole.

A record that a program keeps in a file of its own under the same id (`<id>.json` with `"key": "<id>"`) is read the same
way, and its value is blanked too where it is the file's own name, 8 to 32 small hexadecimal digits: that value stands in
the name of the file already."""

from __future__ import annotations

import os
import re

_FIELD = rb"\"(?:(?:asset|background|cache|file|image|object|scene|thumbnail)_)?key\"\s{0,4}:\s{0,4}\""
_PATH = rb"(?:[a-z]{2,20}/){1,4}[0-9a-f]{8,16}(?:\.[a-z]{2,5})?"
STORED = re.compile(rb"(" + _FIELD + rb")(" + _PATH + rb")(?=\")")
OWN_NAME = re.compile(r"[0-9a-f]{8,32}")


def blanked(data: bytes, path: str | None = None) -> bytes:
    """The data, of the file at `path` where it is one, with each such value replaced by as many spaces."""
    data = STORED.sub(_emptied, data)
    own = os.path.splitext(os.path.basename(path or ""))[0]
    if OWN_NAME.fullmatch(own):
        data = re.sub(rb"(" + _FIELD + rb")(" + own.encode() + rb")(?=\")", _emptied, data)
    return data


def _emptied(found: re.Match[bytes]) -> bytes:
    return found[1] + b" " * len(found[2])
