"""Which names of a way to exchange keys the key scanner is not shown. Called by secret_check.py; touches no file.

A program that opens a TLS connection writes which way the two sides agreed on a key (`key_exchange=<name>`), on every
connection of its log. gitleaks reads the field as the name of a key and the name, letters and digits mixed, as its
value. So that name is blanked, byte for byte: every line and every other byte stays where it was.

Only one that cannot hide a key is blanked: the field is `key_exchange` and nothing before or behind it, and the value
is one of the names below, whole. Each is public: the list of TLS groups names them
(https://www.iana.org/assignments/tls-parameters, TLS Supported Groups). The short names (`X25519`, `secp256r1`) are
not here: gitleaks takes no value under ten characters for a key."""

from __future__ import annotations

import re

NAMES = (b"X25519MLKEM768", b"SecP256r1MLKEM768", b"SecP384r1MLKEM1024", b"curveSM2MLKEM768", b"X25519Kyber768Draft00",
         b"SecP256r1Kyber768Draft00", b"P256Kyber768Draft00", b"X25519Kyber512Draft00")
_NAMED = re.compile(rb"""(?<![\w.-])(?P<field>key_exchange["']?[ \t]{0,4}[:=][ \t]{0,4}["']?)(?P<name>"""
                    + b"|".join(NAMES) + rb""")(?![\w./+=-])""")


def blanked(data: bytes) -> bytes:
    """The data with each such name replaced by as many spaces."""
    if b"key_exchange" not in data:
        return data
    return _NAMED.sub(lambda found: found["field"] + b" " * len(found["name"]), data)
