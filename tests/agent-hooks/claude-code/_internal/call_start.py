"""Keep the start of a call as the entry guard keeps it, for a test that hands the check after a call an event the
entry guard never saw. Without it the check looks back the call's duration and a second, and tells of the settings the
test itself has just written.

Run by `keep_start` of call-start.bash: `call_start.py <guard root> <session> <call id> [started at, epoch seconds]`.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def keep(guard_root: str, session: str, call: str, started_at: float | None) -> None:
    """Keep that the call starts now, or at `started_at`; a start kept already (the entry guard ran) stays as it is."""
    sys.path.insert(0, str(Path(guard_root) / "agent-hooks" / "claude-code"))
    import settings_watch

    event = {"session_id": session, "tool_use_id": call}
    record = settings_watch._start_file(event)
    if record.exists():
        return
    settings_watch.started(event)
    if started_at is not None:
        os.utime(record, (started_at, started_at))


if __name__ == "__main__":
    root, session, call, at = sys.argv[1:]
    keep(root, session, call, float(at) if at else None)
