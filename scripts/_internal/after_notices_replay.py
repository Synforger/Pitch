"""Write the files of one conversation into the disposable copy again, each between the version's hook before a call
and its hook after it.

Used by `after_notices.py`. Conversations run one after another: a file is in the copy only while its own call is
judged, so no call is told of another's file, and the time of the watch is measured with no other call beside it.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import after_notices_edits  # noqa: E402
import hook_verdicts  # noqa: E402
import shadow_repositories  # noqa: E402
from after_notices_calls import Conversation, Result  # noqa: E402
from new_stops_records import Call  # noqa: E402
from shadow_machine import ShadowMachine  # noqa: E402

BEFORE_HOOK = ("agent-hooks", "claude-code", "area-guard.py")
AFTER_HOOK = ("agent-hooks", "claude-code", "handed.py")

#: What became of a counted write.
REPLAYED, STOPPED, FAILED, UNKNOWN, ERROR = "replayed", "stopped", "failed", "unknown", "error"


class Written(NamedTuple):
    """One counted write: the day it was made, what became of it, what the watch told the agent ('' when nothing),
    whether it only left a note, and the seconds the watch after the call took (None when it did not run)."""

    day: str
    outcome: str
    notice: str = ""
    noted: bool = False
    seconds: float | None = None


class HookFailed(Exception):
    """A hook that ended badly or did not end: it judged nothing."""


def run_hook(hook: Path, event: dict, environment: dict[str, str]) -> tuple[dict, float]:
    """(what the hook said, the seconds it took); an empty dictionary when it said nothing."""
    started = time.monotonic()
    try:
        done = subprocess.run([sys.executable, str(hook)], input=json.dumps(event), capture_output=True, text=True,
                              env=environment, timeout=hook_verdicts.TIMEOUT_SECONDS)
        said = json.loads(done.stdout) if done.stdout.strip() else {}
    except (subprocess.TimeoutExpired, ValueError) as error:
        raise HookFailed from error
    if done.returncode != 0 or not isinstance(said, dict):
        raise HookFailed
    return said, time.monotonic() - started


def is_refusal(said: dict) -> bool:
    """Whether the hook before a call refused it."""
    return said.get("hookSpecificOutput", {}).get("permissionDecision") == "deny"


class Replay:
    """The replay of conversations through one version's hooks in one copy of the machine."""

    def __init__(self, tree: Path, shadow: ShadowMachine) -> None:
        """Judge with the hooks of `tree` in `shadow`."""
        self.before_hook = tree.joinpath(*BEFORE_HOOK)
        self.after_hook = tree.joinpath(*AFTER_HOOK)
        self.shadow = shadow

    def writes_of(self, conversation: Conversation, session: str) -> list[Written]:
        """What became of each counted write of a conversation, under one trial session."""
        contents: dict[str, str] = {}
        written = []
        for position, call in enumerate(conversation.calls):
            if call.tool not in after_notices_edits.PLACE_ARGUMENTS:
                if conversation.replays_reads:
                    self._judge_other(conversation, call, session)
                continue
            if position in conversation.counted:
                written.append(self._write(conversation, call, session, contents))
            else:
                self._follow(conversation, call, contents)
        return written

    def _follow(self, conversation: Conversation, call: Call, contents: dict[str, str]) -> None:
        """Keep what a write that is not counted left in its file, for a later edit of it."""
        result = conversation.results.get(call.identifier)
        place = after_notices_edits.place_of(call.tool, call.arguments, call.cwd)
        if place is None or (result is not None and result.failed):
            return
        after = self._after(call, result, contents.get(place))[1]
        if after is None:
            contents.pop(place, None)
        else:
            contents[place] = after

    def _after(self, call: Call, result: Result | None, kept: str | None) -> tuple[str | None, str | None]:
        """(the file before the call, the file after it), each None when not known: the record's word first, then
        what the conversation's earlier writes left."""
        before = result.before if result is not None and result.before is not None else kept
        return before, after_notices_edits.content_after(call.tool, call.arguments, before,
                                                         result.after if result is not None else None)

    def _event(self, call: Call, session: str, name: str, arguments: dict, cwd: str) -> dict:
        return {"session_id": session, "tool_name": call.tool, "tool_input": arguments, "cwd": cwd,
                "tool_use_id": call.identifier or None, "hook_event_name": name, "transcript_path": None}

    def _judge_other(self, conversation: Conversation, call: Call, session: str) -> None:
        """Ask the hook before a call that writes no file, so that what it reads marks the session."""
        cwd = call.cwd if os.path.isdir(call.cwd) else str(self.shadow.home)
        environment = self.shadow.environment()
        if conversation.work_folder:
            environment["GUARD_WORK_FOLDER"] = conversation.work_folder
        try:
            run_hook(self.before_hook, self._event(call, session, "PreToolUse", call.arguments, cwd), environment)
        except HookFailed:
            pass    # a call that is not counted: the session stays as it was

    def _write(self, conversation: Conversation, call: Call, session: str, contents: dict[str, str]) -> Written:
        day = datetime.fromtimestamp(call.called_at or 0).strftime("%Y-%m-%d")
        result = conversation.results.get(call.identifier)
        if result is not None and result.failed:
            return Written(day, FAILED)
        place = after_notices_edits.place_of(call.tool, call.arguments, call.cwd)
        if place is None:
            return Written(day, UNKNOWN)
        before, after = self._after(call, result, contents.get(place))
        if after is None:
            return Written(day, UNKNOWN)
        target = self.shadow.path_of(place)
        cwd = self.shadow.path_of(call.cwd or Path.home())
        argument = after_notices_edits.PLACE_ARGUMENTS[call.tool]
        arguments = {**call.arguments, argument: str(target)}
        environment = self.shadow.environment(conversation.work_folder)
        try:
            cwd.mkdir(parents=True, exist_ok=True)
            target.parent.mkdir(parents=True, exist_ok=True)
            shadow_repositories.mirror(self.shadow, Path(place).parent)
            if before is not None:
                target.write_text(before, encoding="utf-8", errors="replace")
            said, _ = run_hook(self.before_hook, self._event(call, session, "PreToolUse", arguments, str(cwd)),
                               environment)
            if is_refusal(said):
                return Written(day, STOPPED)
            started = time.monotonic()
            target.write_text(after, encoding="utf-8", errors="replace")
            event = self._event(call, session, "PostToolUse", arguments, str(cwd))
            event.update(tool_response={}, duration_ms=round((time.monotonic() - started) * 1000))
            said, seconds = run_hook(self.after_hook, event, environment)
        except (HookFailed, OSError):
            return Written(day, ERROR)
        finally:
            if target.is_file():
                target.unlink()
        contents[place] = after
        notice = said.get("reason", "") if said.get("decision") == "block" else ""
        noted = not notice and bool(said.get("hookSpecificOutput", {}).get("additionalContext"))
        return Written(day, REPLAYED, notice, noted, seconds)
