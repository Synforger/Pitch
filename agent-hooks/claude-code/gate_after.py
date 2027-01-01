"""What came of a command that was to run with the send gate in it, looked at once the call has run.

Called by area-guard.py as it puts the gate into a command (`leave`), by the gate as it starts (`ran`) and as it refuses
(`refused`), and by handed.py after each Bash call (`reasons`). What the gate refused is told here too, as the line may
have sent the gate's own words to /dev/null. The gate stands in the line only if Claude Code runs the input a hook hands back in
the place of the one it was given, which cannot be seen before the call. Where it did not, the line ran as it was typed
and what it sent was judged by nobody, so the agent is told.

A line can end without reaching its send, and a call in the background is looked at before it does. So a gate that did
not start is told only where the command the call shows holds no gate either.

A note is one file per call under `<marks folder>/gated/`, named by the session and the call. It holds one line for each
time the call was judged with the gate put into it: the path of that judgement's ticket (send_tickets.py). The line that
runs holds the ticket of one of them only. The note is removed by the check that reads it. A call with no note costs one
look for it.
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
    """Add `ticket` to those the gate of this call may read. Raises OSError when it cannot be kept: a call that cannot be
    checked after is not let run."""
    note = _note(session, call)
    note.parent.mkdir(parents=True, exist_ok=True)
    remove_stale(note.parent)
    with open(note, "a", encoding="utf-8") as out:
        out.write(f"{ticket}\n")


def ran(ticket: Path) -> None:
    """Keep that a gate of the ticket's call started."""
    _started(ticket).touch()


def refused(ticket: Path, why: str) -> None:
    """Keep why a gate of the ticket's call sent nothing."""
    with open(_refusals(ticket), "a", encoding="utf-8") as out:
        out.write(f"{why}\n")


def reasons(event: dict, session: str) -> list[str]:
    """What to tell the agent when the gate stopped a send of this command, or was to be in it and was not."""
    if event.get("tool_name") != "Bash":
        return []
    note = _note(session, event.get("tool_use_id"))
    try:
        tickets = [Path(line) for line in note.read_text(encoding="utf-8").splitlines()]
    except FileNotFoundError:
        return []
    note.unlink(missing_ok=True)
    stopped = [_refusals(ticket).read_text(encoding="utf-8").strip() for ticket in tickets if _refusals(ticket).exists()]
    if stopped:
        why = "\n".join(stopped)
        return [f"send-gate: this command was stopped at a send, which did not go: {why}"]
    command = str((event.get("tool_input") or {}).get("command"))
    if any(_started(ticket).exists() or str(ticket) in command for ticket in tickets):
        return []
    return ["area-guard: this command was to run with the send gate in it and ran without: what it sent was judged by "
            "nobody. Send nothing more that way, and tell the guard's tab with the version of Claude Code"]


def _started(ticket: Path) -> Path:
    return ticket.with_suffix(".ran")


def _refusals(ticket: Path) -> Path:
    return ticket.with_suffix(".refused")


def _note(session: str, call: str | None) -> Path:
    """The file of a call's note, named by the two ids (word characters; any other is replaced)."""
    return guard_places.marks_folder().absolute() / FOLDER / re.sub(r"[^\w-]", "_", f"{session}.{call or UNNAMED_CALL}")
