"""What the send gate (send_gate.py) is told of the call it stands in, kept where an agent may not write.

area-guard.py leaves a ticket as it puts the gate into a call, and the gate reads it before each send of that call. It
holds the session the call is judged for, the environment the hook ran in, and where each gated program is: a line can
set any variable ahead of the gate (`HOME=/x ssh ...`), and what is judged must not follow it. A name that holds a
secret is left out of the environment kept. A ticket is good for any number of sends (a loop), until STALE_S.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import NamedTuple

import area_marks
import guard_places
from credentials import SECRET_NAME
from gated_words import GATED, SCRIPT_SHELL

FOLDER = "send-gate"
NAME = re.compile(r"[0-9a-f]{32}")


class Ticket(NamedTuple):
    session: str
    environment: dict[str, str]
    programs: dict[str, str]    # where each gated program and the shell of scripts is, by its name


def leave(session: str) -> Path:
    """Keep a ticket for a call of the session. Raises OSError when it cannot be kept."""
    import secrets
    import shutil   # loaded only for a call the gate is put into
    folder = guard_places.marks_folder().absolute() / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    area_marks.remove_stale(folder)
    environment = {key: value for key, value in os.environ.items() if not SECRET_NAME.search(key)}
    programs = {tool: found for tool in sorted(GATED | {SCRIPT_SHELL}) if (found := shutil.which(tool))}
    path = folder / secrets.token_hex(16)
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as out:
        json.dump(Ticket(session, environment, programs)._asdict(), out)
    return path


def own_functions(path: str, folder: Path | None = None) -> bool:
    """Whether `path` is a file of functions written here, as a line under one of them hands it on in BASH_ENV."""
    held = Path(path)
    return held.parent == (folder or guard_places.marks_folder().absolute() / FOLDER) \
        and held.suffix == ".bash" and bool(NAME.fullmatch(held.stem))


def read(path: Path) -> Ticket | None:
    """The ticket kept at `path`; None when there is none, or it is too old for a call that still runs."""
    if path.parent.name != FOLDER or not NAME.fullmatch(path.name):
        return None
    try:
        if time.time() - path.stat().st_mtime > area_marks.STALE_S:
            return None
        return Ticket(**json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return None


def functions(note: Path, gate: list[str], *, keeps: bool = True) -> Path:
    """The file beside the ticket at `note` that gives a bash a function for each gated program, which runs `gate`."""
    import shlex
    path = note.with_suffix(".bash")
    ahead = shlex.join(gate)
    lines = [f'{tool}() {{ {ahead} {tool} "$@"; }}' for tool in sorted(GATED)]
    written = path.with_name(f"{path.name}.{os.getpid()}")
    held = [f"readonly -f {' '.join(sorted(GATED))}"] if keeps else []
    written.write_text("\n".join([*lines, *held, ""]), encoding="utf-8")
    os.replace(written, path)
    return path
