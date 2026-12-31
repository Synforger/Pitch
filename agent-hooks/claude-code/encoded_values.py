"""The file a long base64 value of a tool call stands for, read by outgoing.py where the call sends: a file handed to
a service as a string of its bytes is read as that file. Nothing is read or written here."""

from __future__ import annotations

import base64
import io
import re
import zipfile

#: The shortest value taken for encoded bytes: 64 characters are 48 bytes, sixteen characters of Japanese.
LEAST = 64
#: From this length, bytes that are no text and open as no known file are still content that cannot be read. Under it
#: such a value is more likely a token or a digest than a file.
LEAST_UNTOLD = 512
DATA_URL = re.compile(r"\A\s*data:[^,]*;base64,")
ENCODED = re.compile(r"[A-Za-z0-9+/]+={0,2}|[A-Za-z0-9_-]+={0,2}")
#: A digest written in hex is in the letters of base64 too.
HEX = re.compile(r"[0-9A-Fa-f]+")
#: The first bytes of the files that are read by what their name ends in.
SIGNATURES = {b"%PDF-": ".pdf", b"\x89PNG\r\n": ".png", b"\xff\xd8\xff": ".jpg"}
ZIP_SIGNATURE = b"PK\x03\x04"
OFFICE_FOLDERS = {"word/": ".docx", "xl/": ".xlsx", "ppt/": ".pptx"}


def zip_suffix(data: bytes) -> str:
    """What the name of a zip of these bytes ends in: an Office document is one too."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as opened:
            names = opened.namelist()
    except Exception:  # noqa: BLE001 — a zip that does not open is told so where it is read
        return ".zip"
    return next((suffix for folder, suffix in OFFICE_FOLDERS.items() if any(n.startswith(folder) for n in names)), ".zip")


def is_text(data: bytes) -> bool:
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return b"\0" not in data


def encoded_file(value: str) -> tuple[bytes, str] | None:
    """(the bytes, what the name of a file of them ends in) when `value` is a file written as base64, else None.
    Lines of one encoding are joined; a value with a blank in a line is words."""
    written = DATA_URL.sub("", value).strip()
    if len(written) < LEAST or " " in written or "\t" in written:
        return None
    written = "".join(written.split())
    if not ENCODED.fullmatch(written) or HEX.fullmatch(written):
        return None
    bare = written.rstrip("=")
    if len(bare) % 4 == 1:
        return None
    data = base64.b64decode(bare.translate(str.maketrans("-_", "+/")) + "=" * (-len(bare) % 4))
    if data.startswith(ZIP_SIGNATURE):
        return data, zip_suffix(data)
    if suffix := next((suffix for signature, suffix in SIGNATURES.items() if data.startswith(signature)), None):
        return data, suffix
    if is_text(data) or len(written) >= LEAST_UNTOLD:
        return data, ".txt"
    return None
