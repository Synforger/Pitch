"""Which names of stored files the key scanner is not shown. Called by secret_check.py; touches no file.

A program that names a file by a short hash of what it holds keeps that name under `key` in its JSON
(`"key": "scene/<hash>"`). gitleaks reads the field as the name of a key and the path as its value. So the path is
blanked, byte for byte: every line and every other byte stays where it was.

Only one that cannot hide a key is blanked:
- its field is `key` alone, or says that it names something stored (`image_key`): `api_key` and the like are shown;
- it is folders of small letters, then 8 to 16 small hexadecimal digits, what 64 bits hold, and an ending at the most;
- the quotes hold nothing else, so a longer value is shown whole."""

from __future__ import annotations

import re

_FIELD = rb"\"(?:(?:asset|background|cache|file|image|object|scene|thumbnail)_)?key\"\s{0,4}:\s{0,4}\""
_PATH = rb"(?:[a-z]{2,20}/){1,4}[0-9a-f]{8,16}(?:\.[a-z]{2,5})?"
STORED = re.compile(rb"(" + _FIELD + rb")(" + _PATH + rb")(?=\")")


def blanked(data: bytes) -> bytes:
    """The data with each such path replaced by as many spaces."""
    return STORED.sub(lambda found: found[1] + b" " * len(found[2]), data)
