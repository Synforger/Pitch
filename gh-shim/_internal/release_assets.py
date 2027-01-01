"""The files `gh release create|upload` sends after the tag, as text to scan: called by gh-guard.sh, which
adds what this prints to everything else the call sends.

    release_assets.py <gh argument>...

Prints each file's name and its text: a text file whole, an Office document, a PDF and a zip as the guard
reads a file curl uploads (outgoing.file_text). A file that gives no text (a program, a disk image) is not
held back -- releases are made of those -- and one `not read` line on stderr says that only its name was
looked at. Exit 1: a file cannot be read without using up what gh would send (a pipe).

Which words name files is read as gh 2.98.0 reads them (pkg/cmd/release/shared/upload.go): `<file>#<label>`
is split at the first `#`, and a word with no `#` is a pattern gh expands itself (Go's filepath.Glob). The
file named by the whole word is read too where there is one.
"""

from __future__ import annotations

import glob
import re
import stat
import sys
from pathlib import Path

GUARD_ROOT = Path(__file__).resolve().parents[2]
SEND_SCAN = GUARD_ROOT / "scanners/destinations/send-scan.py"
VERBS = frozenset({"create", "new", "upload"})
# The options of `gh release create` and `upload` that take a value, from their --help (gh 2.98.0).
VALUE_LETTERS = frozenset("nFtR")
VALUE_OPTIONS = frozenset({"--discussion-category", "--notes", "--notes-file", "--notes-start-tag", "--repo",
                           "--target", "--title"})
MAGIC = frozenset("*?[\\")


def positionals(args: list[str]) -> list[str]:
    """The words of a gh call that are neither an option nor an option's value."""
    out: list[str] = []
    at = 0
    while at < len(args):
        word = args[at]
        at += 1
        if word == "--":
            return out + args[at:]
        if word.startswith("--"):
            at += word in VALUE_OPTIONS
        elif word.startswith("-") and word != "-":
            for place, letter in enumerate(word[1:], 1):
                if letter in VALUE_LETTERS:
                    at += place == len(word) - 1    # the value is the next word, not the rest of this one
                    break
        else:
            out.append(word)
    return out


def asset_words(args: list[str]) -> list[str]:
    """The words that name assets: what follows the tag of a `release create|upload`."""
    words = positionals(args)
    return words[3:] if words[:1] == ["release"] and words[1:2] and words[1] in VERBS else []


def expanded(pattern: str) -> list[str]:
    """The files gh's own expansion finds for `pattern`: a star takes a leading dot, `[^` negates a
    class and `\\` keeps the next character as it is."""
    if not MAGIC.intersection(pattern):
        return []
    as_here = re.sub(r"\\(.)|\[\^", lambda found: glob.escape(found[1]) if found[1] else "[!", pattern)
    return glob.glob(as_here, include_hidden=True)


def paths_of(word: str) -> list[Path]:
    """The files `word` can make gh send, folders left out (gh sends none)."""
    mark = word.find("#")
    others = [word[:mark]] if mark > 0 else [] if mark == 0 else expanded(word)
    return [path for path in map(Path, dict.fromkeys([word, *others])) if path.exists() and not path.is_dir()]


def text_of(path: Path) -> tuple[bytes, str]:
    """(what is scanned of the file, why something of it was not read, or "")."""
    import outgoing   # loaded only for a call that sends a file
    text, unread = outgoing.file_text(path, SEND_SCAN)
    if unread and unread[0].over == "file":
        # a text file past what is read of a document, told as text by its head alone: taken whole
        data = path.read_bytes()
        text = outgoing.from_utf16(data)
        return (b"", outgoing.NOT_TEXT) if text is data and data.startswith(outgoing.UTF16_MARKS) else (text, "")
    why = outgoing.count_unread(path, unread) if unread else ""
    return (text or "").encode("utf-8", "replace"), why


def main(args: list[str]) -> int:
    paths = dict.fromkeys(path for word in asset_words(args) for path in paths_of(word))
    if not paths:
        return 0
    sys.path.insert(0, str(GUARD_ROOT / "agent-hooks/claude-code"))
    for path in paths:
        if not stat.S_ISREG(path.stat().st_mode):
            print(f"[gh-guard] {path} is not a regular file: it cannot be looked at without using up what gh "
                  f"would send. Write it to a file and attach that.", file=sys.stderr)
            return 1
        text, why = text_of(path)
        if why:
            print(f"[gh-guard] not read: {path.name} ({why}); only its name was looked at", file=sys.stderr)
        # a NUL would make the word scan take the whole of what is sent for a binary file
        sys.stdout.buffer.write(f"\n{path.name}\n".encode("utf-8", "replace") + text.replace(b"\0", b"\n") + b"\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
