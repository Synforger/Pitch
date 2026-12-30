"""Running gitleaks over blocks of bytes: the one place of the guard that calls it.

Nothing the scanned repository or folder holds can turn a rule off: the config is the guard's own
(gitleaks.toml beside this file), `gitleaks:allow` comments are ignored, and gitleaks runs in an empty
folder that is also where it looks for a `.gitleaksignore`. The value of a hit is redacted by gitleaks
and never read here.
"""
from __future__ import annotations

import bisect
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import NamedTuple

CONFIG = Path(__file__).with_name("gitleaks.toml")
# gitleaks passes over an input whose first bytes are those of an archive, a PDF or a program, and says
# nothing was found: a line of text ahead of the blocks keeps every one of them read.
HEADER = b"guard secret scan\n\n"
# What stands between two blocks, so that no rule reads the end of one and the start of the next as one key. A blank
# line does not part them: several rules pass line breaks, gitleaks' curl rules as far as 5 lines on. Measured: 4 of
# these lines still join a curl to the next block and 5 part them; one more than that here. The blank lines around
# them are where gitleaks may cut a long input. The private-key rule has no bound and reads across.
LINES_BETWEEN = 6
BETWEEN = b"\n" + b"#\n" * LINES_BETWEEN + b"\n"
FOUND_STATUS = 3     # apart from gitleaks' own 1, which it also exits with when it fails
TIMEOUT_S = 170      # inside the 180 s the send checks are given
MISSING = "gitleaks is not installed, so nothing can be looked through for secret keys: brew install gitleaks"


class CannotScan(Exception):
    """Why nothing could be looked through."""


class Hit(NamedTuple):
    block: int        # which block
    first_line: int   # in that block, from 1
    last_line: int
    rule: str


def hits(blocks: list[bytes]) -> list[Hit]:
    """Where gitleaks finds a key in the blocks, all of them read in one run."""
    program = shutil.which("gitleaks")
    if not program or not os.path.isabs(program):
        raise CannotScan(MISSING)
    stream = bytearray(HEADER)
    starts = []
    line = HEADER.count(b"\n") + 1
    for block in blocks:
        ended = block if block.endswith(b"\n") else block + b"\n"
        starts.append(line)
        stream += ended + BETWEEN
        line += ended.count(b"\n") + BETWEEN.count(b"\n")
    environment = {key: value for key, value in os.environ.items() if not key.startswith("GITLEAKS_")}
    try:
        with tempfile.TemporaryDirectory(prefix="guard-secrets-") as empty:
            run = subprocess.run(
                [program, "stdin", "--config", str(CONFIG), "--ignore-gitleaks-allow",
                 "--gitleaks-ignore-path", empty, "--redact", "--no-banner", "--log-level", "error",
                 "--report-format", "json", "--report-path", "-", "--exit-code", str(FOUND_STATUS)],
                input=bytes(stream), capture_output=True, cwd=empty, env=environment, timeout=TIMEOUT_S)
        if run.returncode not in (0, FOUND_STATUS):
            raise CannotScan(f"gitleaks failed (exit {run.returncode})")
        rows = json.loads(run.stdout or b"[]")
        found = [(int(row["StartLine"]), int(row["EndLine"]), str(row["RuleID"])) for row in rows]
    except subprocess.TimeoutExpired:
        raise CannotScan(f"gitleaks did not finish within {TIMEOUT_S} s") from None
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise CannotScan(f"gitleaks could not be run ({type(error).__name__})") from None
    if run.returncode == FOUND_STATUS and not found:
        raise CannotScan("gitleaks reported a key and did not say where")
    out = []
    for first, last, rule in found:
        block = max(bisect.bisect_right(starts, first) - 1, 0)
        out.append(Hit(block, max(first - starts[block] + 1, 1), max(last - starts[block] + 1, 1), rule))
    return out
