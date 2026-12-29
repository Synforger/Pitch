"""Whether a command that was to run with the send gate in it did, looked at once the call has run.

Called by area-guard.py as it puts the gate into a command (`leave`), by the gate as it starts (`ran`), and by handed.py
after each Bash call (`reasons`). The gate stands in the line only if Claude Code runs the input a hook hands back in
the place of the one it was given, which cannot be seen before the call. Where it did not, the line ran as it was typed
and what it sent was judged by nobody, so the agent is told.

A line can end without reaching its send, and a call in the background is looked at before it does. So a gate that did
not start is told only where the command the call shows holds no gate either.

A note is one file per call under `<marks folder>/gated/`, named by the session and the call. It holds the path of the
call's ticket (send_tickets.py), and is removed by the check that reads it. A call with no note costs one look for it.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
import guard_places  # noqa: E402
from area_marks import UNNAMED_CALL, remove_stale  # noqa: E402

FOLDER = "gated"


def leave(session: str, call: str | None, ticket: Path) -> None:
    """Keep which ticket the gate of this call reads. Raises OSError when it cannot be kept: a call that cannot be
    checked after is not let run."""
    note = _note(session, call)
    note.parent.mkdir(parents=True, exist_ok=True)
    remove_stale(note.parent)
    note.write_text(str(ticket), encoding="utf-8")


def ran(ticket: Path) -> None:
    """Keep that a gate of the ticket's call started."""
    _started(ticket).touch()


def reasons(event: dict, session: str) -> list[str]:
    """What to tell the agent when the gate was to be in this command and was not: one line, or none."""
    if event.get("tool_name") != "Bash":
        return []
    note = _note(session, event.get("tool_use_id"))
    try:
        ticket = Path(note.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    note.unlink(missing_ok=True)
    if _started(ticket).exists() or str(ticket) in str((event.get("tool_input") or {}).get("command")):
        return []
    return ["area-guard: this command was to run with the send gate in it and ran without: what it sent was judged by "
            "nobody. Send nothing more that way, and tell the guard's tab with the version of Claude Code"]


def _started(ticket: Path) -> Path:
    return ticket.with_suffix(".ran")


def _note(session: str, call: str | None) -> Path:
    """The file of a call's note, named by the two ids (word characters; any other is replaced)."""
    return guard_places.marks_folder().absolute() / FOLDER / re.sub(r"[^\w-]", "_", f"{session}.{call or UNNAMED_CALL}")
