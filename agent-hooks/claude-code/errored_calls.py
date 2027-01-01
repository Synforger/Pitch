"""The calls of a conversation that came back as an error, read from its record, for the looks after calls (hand_after.py).

The check in front of a call keeps that the call is under way, and the look after it takes that back. No look comes
for a call that another hook or the operator refused once the guard had let it through, so the record of the
conversation is what says that it is over.
"""

from __future__ import annotations

import datetime
import json

from order import lines_from_the_end


def errored_since(transcript: str | None, since: float) -> dict[str, float]:
    """The ids of the tool calls whose result in the record is an error written since `since`, each with when. Such a
    call is over by then: it was refused and never ran, or it ran and failed. Empty where the record does not read."""
    found: dict[str, float] = {}
    for raw in lines_from_the_end(transcript):
        try:
            row = json.loads(raw)
            at = datetime.datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")).timestamp()
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        if at < since:
            break
        content = (row.get("message") or {}).get("content")
        for block in content if isinstance(content, list) else []:
            if isinstance(block, dict) and block.get("type") == "tool_result" and block.get("is_error"):
                found[block.get("tool_use_id")] = at
    return found
