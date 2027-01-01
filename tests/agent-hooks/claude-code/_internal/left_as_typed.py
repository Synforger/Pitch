"""Whether the hook left a call as it was typed, the one reading of that for the tests.

    python3 left_as_typed.py <event> < <the hook's answer>      exit 0 where it did

It did where it answered nothing, or where all it did was put the functions of the send gate at the head of a Bash
command: `. <file>; export BASH_ENV=<the same file>; ` with a file of the gate's folder among the marks, and behind it
the very command of the event, on a line that names a program that sends and hands code on. A decision, the gate put
into a line, a head on any other line, or anything else said is not leaving it.

The names and the signs are written out here and not taken from the guard, so that a head the guard puts on a line it
should not have is seen.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

NAMES_SENDER = re.compile(r"(?<![\w.-])(?:ssh|scp|sftp|rsync)(?![\w.-])")
HANDS_CODE_ON = re.compile(r"(?<![\w.-])(?:bash|zsh|sh|dash|ksh|eval|source|alias|export)(?![\w.-])"
                           r"|(?<![\w.-])(?:declare|typeset)\s+-[A-Za-z]*x|(?<![\w.-])set\s+(?:-[A-Za-z]*a|-o\s+allexport)\b"
                           r"|(?<![\w.-])(?:python[\d.]*|perl|ruby|node)\s+(?:-\S+\s+)*-[A-Za-z]*[ce](?![\w-])"
                           r"|(?:^|[;&|(){}\n]|\b(?:then|do|else)\b)\s*\.\s")


def left_as_typed(event: str, answer: str) -> bool:
    """Whether `answer`, what the hook said of the call `event`, leaves that call as it was typed."""
    if not answer.strip():
        return True
    state = os.environ.get("AREA_GUARD_STATE")
    try:
        said = json.loads(answer)["hookSpecificOutput"]
        typed = json.loads(event)["tool_input"]["command"]
        line = said["updatedInput"]["command"]
    except (ValueError, KeyError, TypeError):
        return False
    if not state or "permissionDecision" in said:
        return False
    folder = re.escape(str(Path(state).absolute() / "send-gate"))
    head = re.fullmatch(rf"\. ({folder}/[0-9a-f]{{32}}\.bash); export BASH_ENV=\1; (.*)", line, re.DOTALL)
    return bool(head and head[2] == typed and NAMES_SENDER.search(typed) and HANDS_CODE_ON.search(typed))


if __name__ == "__main__":
    sys.exit(0 if left_as_typed(sys.argv[1], sys.stdin.read()) else 1)
