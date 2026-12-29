"""Judge the calls of conversations with two versions of the guard: each conversation under a trial session of its own.

Used by `new_stops.py`. The guard marks a session with what it reads, so the calls of one conversation run one after
another in the order of its record, and no other conversation shares its session. Conversations run side by side.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hook_verdicts  # noqa: E402
import new_stops_match  # noqa: E402
from new_stops_records import Call  # noqa: E402

#: How many hooks run at once.
WORKERS = 4
TIMED_OUT = "timeout"
#: What the session that counts was handed about itself. None of it holds for the conversation being judged: its tab,
#: the folder it works in, and whether it is a child tab.
COUNTING_SESSION_VARIABLES = ("PWA_SID", "GUARD_WORK_FOLDER", "AGENT_CHILD")


class Conversation(NamedTuple):
    """One record's calls up to the last one the count takes in, the positions of those it takes in, and the work
    folder the session had (None when the guard kept none)."""

    calls: list[Call]
    counted: list[int]
    work_folder: str | None


class Judgement(NamedTuple):
    """What one version of the guard said of one call: the verdict as the count writes it, and the kind of its reason."""

    verdict: str
    kind: str


def trial_environment(work_folder: str | None) -> dict[str, str]:
    """The environment the hook judges a conversation in: this one's, but for what is about the session counting."""
    environment = {name: value for name, value in os.environ.items() if name not in COUNTING_SESSION_VARIABLES}
    if work_folder:
        environment["GUARD_WORK_FOLDER"] = work_folder
    return environment


def judge_conversation(hook: Path, words: dict[str, list[str]], conversation: Conversation,
                       session: str, stopped: threading.Event) -> list[Judgement]:
    """The judgements of one version's hook on each call of a conversation, in order, under one trial session id.
    Ends early once `stopped` is set."""
    environment = trial_environment(conversation.work_folder)
    judgements = []
    for call in conversation.calls:
        if stopped.is_set():
            break
        cwd = call.cwd if os.path.isdir(call.cwd) else str(Path.home())
        try:
            verdict, reason, _ = hook_verdicts.verdict_of(hook, cwd, call.tool, call.arguments, session=session,
                                                          environment=environment)
        except subprocess.TimeoutExpired:
            verdict, reason = TIMED_OUT, ""
        kind = hook_verdicts.kind_of(reason, words) or new_stops_match.finer_kind(reason)
        judgements.append(Judgement(new_stops_match.stated(verdict), kind))
    return judgements


def judge_all(before_tree: Path, after_tree: Path,
              conversations: list[Conversation]) -> list[tuple[list[Judgement], list[Judgement]]]:
    """For each conversation, the judgements of the guard in the tree before and of the one after."""
    # A session id no earlier run had: the guard keeps a session's marks in a file of its name.
    run = f"new-stops-{os.getpid()}-{time.time_ns()}"
    hooks = {side: hook_verdicts.hook_of(str(tree)) for side, tree in (("before", before_tree), ("after", after_tree))}
    words = {side: hook_verdicts.reason_words(hook) for side, hook in hooks.items()}
    longest_first = sorted(range(len(conversations)), key=lambda index: -len(conversations[index].calls))
    stopped = threading.Event()
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        try:
            futures = {(index, side): pool.submit(judge_conversation, hook, words[side], conversations[index],
                                                  f"{run}-{side}-{index}", stopped)
                       for index in longest_first for side, hook in hooks.items()}
            return [(futures[index, "before"].result(), futures[index, "after"].result())
                    for index in range(len(conversations))]
        except BaseException:
            # Stopped from outside: the calls not yet judged are dropped, so that what the run made is removed now.
            stopped.set()
            pool.shutdown(cancel_futures=True)
            raise
