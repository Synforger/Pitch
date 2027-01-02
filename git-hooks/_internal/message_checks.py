#!/usr/bin/env python3
"""The checks of a commit's message, run as one program: git-hooks/commit-msg hands over to it once the
repository's own hook has run and the repository's kind is told.

    message_checks.py <repository kind> <status of the repository's hook> <message file>

A secret key in the message (scanners/secrets/secret-scan.py) refuses in every repository, `exempt` and `corpus`
too; then, but for those two kinds, a word of the list (scanners/words/anon-scan.sh). A message the word scan
found nothing in, in this version of the scan and the list, is not read again
(agent-hooks/claude-code/looked_files.py). The key scan reads every message, every time. Exit 0: the commit goes
on.
"""

from __future__ import annotations

import io
import os
import re
import subprocess
import sys
from contextlib import redirect_stdout
from pathlib import Path

from commit_checks import GUARD, asked_settings, leave, run_script, settings
from clean_contents import CleanContents

#: The line `git commit -v` writes ahead of the diff it shows: from it on, nothing is part of the message.
SCISSORS = re.compile(rb"^# -{24} >8 -{24}$", re.MULTILINE)


def holds_a_key(message: bytes) -> bool:
    """Whether the message holds a secret key. A scan that could not look lets the commit through (said on
    stderr), as that of the added lines does (commit_checks.py): the push is what stops then."""
    scan = GUARD / "scanners/secrets/secret-scan.py"
    if not scan.is_file():
        print("[commit-msg] secret-scan.py could not be resolved, so the message was not looked through for keys",
              file=sys.stderr)
        return False
    # what lies under the scissors is the diff: a line it takes away may hold the key the commit removes
    shown = SCISSORS.search(message)
    before = sys.stdin
    sys.stdin = io.TextIOWrapper(io.BytesIO(message[:shown.start()] if shown else message))
    try:
        with redirect_stdout(sys.stderr):
            ended = run_script(scan, ["--fingerprints", "--name", "commit message"])
    finally:
        sys.stdin = before
    return ended not in (0, None, 2)        # an end in words counts as one that found something


def holds_a_word(path: str, message: bytes) -> bool:
    """Whether the message file holds a word of the list, told by the scanner."""
    clean = CleanContents(from_index=False, listed=settings().get("guard.wordlist", "").rstrip("\n"))
    asked = clean.unindexed(path, message)
    if clean.holds(asked):
        print("anon-scan: clean")
        return False
    environment = {**os.environ, "ANON_SCAN_PATHS": path}
    if clean.looked is not None:
        environment["ANON_WORDS_FILE"] = clean.table   # the list the results are kept under
    sys.stdout.flush()
    if subprocess.run(["bash", str(GUARD / "scanners/words/anon-scan.sh")], env=environment).returncode != 0:
        return True
    # kept only where the file still holds what was asked of: one changed under the scan was not read as it was
    clean.add([(asked, Path(path).read_bytes())])
    return False


def main(argv: list[str]) -> int:
    kind, local_status, path = argv[0], int(argv[1]), argv[2]
    message = Path(path).read_bytes()
    words_are_read = kind not in ("exempt", "corpus")
    if words_are_read:
        asked_settings()
    if holds_a_key(message):
        print("[commit-msg] refused for secret keys in the message: what looks like one is listed above",
              file=sys.stderr)
        return 1
    # no word scan: `exempt` opts out, and a `corpus` repository holds the lists' words by design (its commits
    # are scanned for area text by pre-commit and pre-push)
    if not words_are_read:
        return local_status
    if not (GUARD / "scanners/words/anon-scan.sh").is_file():
        print("[commit-msg] anon-scan.sh could not be resolved in the guard checkout.\n"
              "             The guard checkout is likely missing or moved — re-run its\n"
              "             install.sh from a healthy checkout.", file=sys.stderr)
        return 1
    return 1 if holds_a_word(path, message) else local_status


if __name__ == "__main__":
    leave(main(sys.argv[1:]))
