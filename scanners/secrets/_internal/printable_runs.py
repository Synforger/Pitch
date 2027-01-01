"""What of a binary block a scan with only a look's time is shown: its runs of printable characters, each with the
byte on either side, and every line end, so that a finding stands on the line it stands on in the block. Asked by
secret_check.py for the look after a call alone: what leaves the machine is read whole.

No rule of gitleaks finds a key in fewer than SHORTEST printable characters. A block is shown whole where that is
not enough to tell what a rule would find: it holds the header of a private key, whose rule reads across any bytes,
or one of the words a rule needs that may stand outside what it finds.
"""
from __future__ import annotations

import re

SHORTEST = 8
#: A run of printable characters: ASCII with its white space, or a character past ASCII written in UTF-8. A byte
#: that is part of neither is decoded to a lone surrogate, which ends the run.
RUN = re.compile("[\\t-\\r\\x20-\\x7e\\x80-\\ud7ff\\ue000-\\U0010ffff]{%d,}" % SHORTEST)
#: In lower case: the words without which gitleaks does not try a rule whose match need not hold them, and the words
#: of the header of a private key.
WHOLE_WORDS = (b"private key", b"airtable", b"facebook", b"sourcegraph")
#: git takes a file for binary by a NUL in this many of its first bytes.
PROBE = 8000


def shown(data: bytes) -> bytes:
    """The block as it is where it is text; else its printable runs."""
    if b"\0" not in data[:PROBE]:
        return data
    lowered = data.lower()
    if any(word in lowered for word in WHOLE_WORDS):
        return data
    text = data.decode("utf-8", "surrogateescape")     # every byte comes back as it was
    pieces, done = [], 0
    for run in RUN.finditer(text):
        start, end = max(run.start() - 1, done), min(run.end() + 1, len(text))
        pieces.append("\n" * text.count("\n", done, start))
        pieces.append(text[start:end])
        done = end
    pieces.append("\n" * text.count("\n", done))
    return "".join(pieces).encode("utf-8", "surrogateescape")
