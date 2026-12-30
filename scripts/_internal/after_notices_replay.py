"""Write the files of one conversation into its disposable copy again, each between the version's hook before a call
and its hook after it.

Used by `after_notices.py`. The calls of a conversation run one after another, and a file is in the copy only while its
own call is judged, so no call is told of another's file.
"""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import after_notices_edits  # noqa: E402
import after_notices_heredocs  # noqa: E402
import hook_verdicts  # noqa: E402
import shadow_repositories  # noqa: E402
from after_notices_calls import SHELL_TOOLS, Conversation, Result  # noqa: E402
from new_stops_records import Call  # noqa: E402
from shadow_machine import ShadowMachine  # noqa: E402

BEFORE_HOOK = ("agent-hooks", "claude-code", "area-guard.py")
AFTER_HOOK = ("agent-hooks", "claude-code", "handed.py")

#: What became of a counted write.
REPLAYED, STOPPED, FAILED, UNKNOWN, ERROR = "replayed", "stopped", "failed", "unknown", "error"
#: The delimiter of the command that stands for a heredoc's write; lengthened while the content holds it as a line.
DELIMITER = "AFTER_NOTICES_END"
#: Marks the judging of a whole command for what it reads, apart from the judging of what it writes.
READING = "-read"


class Written(NamedTuple):
    """One counted write: the day it was made, what became of it, what the watch told the agent ('' when nothing),
    whether it only left a note, the seconds the hooks before and after the call took (None where one did not run),
    whether it was a heredoc of a command, whether the record says the guard refused it then, and whether only the
    text an edit takes out and puts in stood for the file."""

    day: str
    outcome: str
    notice: str = ""
    noted: bool = False
    before_seconds: float | None = None
    after_seconds: float | None = None
    heredoc: bool = False
    refused: bool = False
    partial: bool = False


class Write(NamedTuple):
    """One file to write again: its path on the machine, the content before (None when not there or not known) and
    after, and the input of the call that writes it, told the path the copy keeps it at."""

    place: str
    before: str | None
    after: str
    input_of: Callable[[str], dict]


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


def heredoc_command(path: str, content: str) -> str:
    """The command that writes `content` to `path` and does nothing else: what stands for a heredoc's write."""
    delimiter = DELIMITER
    while delimiter in content.split("\n"):
        delimiter += "_"
    return f"cat > {shlex.quote(path)} <<'{delimiter}'\n{content}{delimiter}"


class Replay:
    """The replay of one conversation through one version's hooks in one copy of the machine."""

    def __init__(self, tree: Path, shadow: ShadowMachine, stopped: threading.Event) -> None:
        """Judge with the hooks of `tree` in `shadow`, until `stopped` is set."""
        self.before_hook = tree.joinpath(*BEFORE_HOOK)
        self.after_hook = tree.joinpath(*AFTER_HOOK)
        self.shadow = shadow
        self.stopped = stopped

    def writes_of(self, conversation: Conversation, session: str) -> list[Written]:
        """What became of each counted write of a conversation, under one trial session."""
        contents: dict[str, str] = {}
        written: list[Written] = []
        for position, call in enumerate(conversation.calls):
            if self.stopped.is_set():
                break
            is_counted = position in conversation.counted
            if call.tool in after_notices_edits.PLACE_ARGUMENTS:
                if is_counted:
                    written.append(self._file_write(conversation, call, session, contents))
                else:
                    self._follow(conversation, call, contents)
                continue
            if conversation.replays_reads:
                self._judge_reading(conversation, call, session)
            if call.tool in SHELL_TOOLS:
                written += self._heredoc_writes(conversation, call, session, contents, is_counted=is_counted)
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

    def _judge_reading(self, conversation: Conversation, call: Call, session: str) -> None:
        """Ask the hook before a call about the call as it was made, so that what it reads marks the session."""
        cwd = call.cwd if os.path.isdir(call.cwd) else str(self.shadow.home)
        environment = self.shadow.environment()
        if conversation.work_folder:
            environment["GUARD_WORK_FOLDER"] = conversation.work_folder
        event = self._event(call, session, "PreToolUse", call.arguments, cwd)
        event["tool_use_id"] = f"{call.identifier}{READING}"
        try:
            run_hook(self.before_hook, event, environment)
        except HookFailed:
            pass    # not a counted judgement: the session stays as it was

    def _file_write(self, conversation: Conversation, call: Call, session: str, contents: dict[str, str]) -> Written:
        result = conversation.results.get(call.identifier)
        refused = result is not None and result.refused
        if result is not None and result.failed and not refused:
            return Written(day_of(call), FAILED)
        place = after_notices_edits.place_of(call.tool, call.arguments, call.cwd)
        before, after = (None, None) if place is None else self._after(call, result, contents.get(place))
        partial = False
        if place is not None and after is None:
            # The file is not known: the text the edit names stands for it, at the path it names.
            fragments = after_notices_edits.fragments_of(call.tool, call.arguments)
            if fragments is not None:
                (before, after), partial = fragments, True
        if place is None or after is None:
            return Written(day_of(call), UNKNOWN, refused=refused)
        argument = after_notices_edits.PLACE_ARGUMENTS[call.tool]
        found = self._judge(conversation, call, session,
                            Write(place, before, after, lambda path: {**call.arguments, argument: path}))
        if partial:
            # A part is no base for a later edit, and what was kept of the file did not take this one.
            contents.pop(place, None)
        elif found.outcome == REPLAYED and not refused:
            # A refused write left the machine's file as it was.
            contents[place] = after
        return found._replace(refused=refused, partial=partial)

    def _heredoc_writes(self, conversation: Conversation, call: Call, session: str, contents: dict[str, str], *,
                        is_counted: bool) -> list[Written]:
        heredocs = after_notices_heredocs.heredoc_writes(str(call.arguments.get("command", "")), call.cwd,
                                                         str(Path.home()))
        result = conversation.results.get(call.identifier)
        refused = result is not None and result.refused
        written = []
        for heredoc in heredocs:
            if result is not None and result.failed and not refused:
                written.append(Written(day_of(call), FAILED, heredoc=True))
                continue
            if is_counted:
                write = Write(heredoc.path, None, heredoc.content,
                              lambda path, content=heredoc.content: {"command": heredoc_command(path, content)})
                written.append(self._judge(conversation, call, session, write)._replace(heredoc=True, refused=refused))
            if not refused:
                contents[heredoc.path] = heredoc.content
        return written if is_counted else []

    def _judge(self, conversation: Conversation, call: Call, session: str, write: Write) -> Written:
        """Write one file in the copy between the two hooks, and take it away again."""
        day = day_of(call)
        target = self.shadow.path_of(write.place)
        cwd = self.shadow.path_of(call.cwd or Path.home())
        arguments = write.input_of(str(target))
        environment = self.shadow.environment(conversation.work_folder)
        try:
            cwd.mkdir(parents=True, exist_ok=True)
            target.parent.mkdir(parents=True, exist_ok=True)
            shadow_repositories.mirror(self.shadow, Path(write.place).parent)
            if write.before is not None:
                target.write_text(write.before, encoding="utf-8", errors="replace")
            said, before_seconds = run_hook(
                self.before_hook, self._event(call, session, "PreToolUse", arguments, str(cwd)), environment)
            if is_refusal(said):
                return Written(day, STOPPED, before_seconds=before_seconds)
            started = time.monotonic()
            target.write_text(write.after, encoding="utf-8", errors="replace")
            event = self._event(call, session, "PostToolUse", arguments, str(cwd))
            event.update(tool_response={}, duration_ms=round((time.monotonic() - started) * 1000))
            said, after_seconds = run_hook(self.after_hook, event, environment)
        except (HookFailed, OSError):
            return Written(day, ERROR)
        finally:
            if target.is_file():
                target.unlink()
        notice = said.get("reason", "") if said.get("decision") == "block" else ""
        noted = not notice and bool(said.get("hookSpecificOutput", {}).get("additionalContext"))
        return Written(day, REPLAYED, notice, noted, before_seconds, after_seconds)


def day_of(call: Call) -> str:
    """The day a call was made, on this machine's clock."""
    return datetime.fromtimestamp(call.called_at or 0).strftime("%Y-%m-%d")
