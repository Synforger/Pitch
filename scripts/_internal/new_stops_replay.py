"""Judge the calls of conversations with two versions of the guard: each conversation under a trial session of its own.

Used by `new_stops.py`. The guard marks a session with what it reads, so the calls of one conversation run one after
another in the order of its record, and no other conversation shares its session. Conversations run side by side. The
judgements of each are kept as soon as it ends (new_stops_store.py), and kept ones are read instead of judged.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hook_verdicts  # noqa: E402
import new_stops_match  # noqa: E402
import new_stops_store  # noqa: E402
from new_stops_records import Call  # noqa: E402

#: How many hooks run at once, unless the call says.
WORKERS = 4
TIMED_OUT = "timeout"
#: How the verdict of a hook that ended without answering starts.
ENDED = "exit "
#: The verdict of a call the guard refused since it broke or ran out of its time, and the words of such a refusal
#: (fail_closed.py): it says nothing of the call, and may be how the count was run.
BROKE = "broke"
BROKE_SAYS = ("the guard broke on this call", "the guard did not finish within")
#: The two versions of a count, in the order of its pairs.
SIDES = ("before", "after")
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


def folder_of(call: Call) -> str:
    """The folder a call is judged in: the one it was made in, or the home folder when that one is gone."""
    return call.cwd if os.path.isdir(call.cwd) else str(Path.home())


def judge_conversation(hook: Path, words: dict[str, list[str]], conversation: Conversation,
                       session: str, stopped: threading.Event) -> list[Judgement]:
    """The judgements of one version's hook on each call of a conversation, in order, under one trial session id.
    Ends early once `stopped` is set."""
    environment = trial_environment(conversation.work_folder)
    judgements = []
    for call in conversation.calls:
        if stopped.is_set():
            break
        try:
            verdict, reason, _ = hook_verdicts.verdict_of(hook, folder_of(call), call.tool, call.arguments,
                                                          session=session, environment=environment)
        except subprocess.TimeoutExpired:
            verdict, reason = TIMED_OUT, ""
        if any(words in reason for words in BROKE_SAYS):
            verdict = BROKE
        kind = hook_verdicts.kind_of(reason, words) or new_stops_match.finer_kind(reason)
        judgements.append(Judgement(new_stops_match.stated(verdict), kind))
    return judgements


def kept_judgements(store: Path, key: str, conversation: Conversation) -> list[Judgement] | None:
    """The judgements of a conversation kept under the key, or None when there are none."""
    kept = new_stops_store.load(store, key, len(conversation.calls))
    return None if kept is None else [Judgement(*row) for row in kept]


def is_keepable(judgements: list[Judgement], conversation: Conversation) -> bool:
    """Whether judgements may be read again by a later run: one for each call, none of a hook that did not answer
    or that broke, which may answer when asked again."""
    return len(judgements) == len(conversation.calls) and not any(
        each.verdict in (TIMED_OUT, BROKE) or each.verdict.startswith(ENDED) for each in judgements)


def judge_all(before_tree: Path, after_tree: Path, conversations: list[Conversation], *,
              keys: list[tuple[str, str]], store: Path, workers: int,
              is_unchanged: Callable[[], bool]) -> list[tuple[list[Judgement], list[Judgement]]]:
    """For each conversation, the judgements of the guard in the tree before and of the one after, kept under its two
    keys. Judgements made once `is_unchanged` says the settings are no longer those of the keys are not kept."""
    # A session id no earlier run had: the guard keeps a session's marks in a file of its name.
    run = f"new-stops-{os.getpid()}-{time.time_ns()}"
    hooks = {side: hook_verdicts.hook_of(str(tree)) for side, tree in zip(SIDES, (before_tree, after_tree))}
    words = {side: hook_verdicts.reason_words(hook) for side, hook in hooks.items()}
    longest_first = sorted(range(len(conversations)), key=lambda index: -len(conversations[index].calls))
    judged = {(index, side): kept
              for index, conversation in enumerate(conversations) for side, key in zip(SIDES, keys[index])
              if (kept := kept_judgements(store, key, conversation)) is not None}
    stopped = threading.Event()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        try:
            futures = {pool.submit(judge_conversation, hooks[side], words[side], conversations[index],
                                   f"{run}-{side}-{index}", stopped): (index, side)
                       for index in longest_first for side in SIDES if (index, side) not in judged}
            # Kept here and not by the workers: a signal to the whole group, which ends hooks too, is raised in this
            # thread before it takes up what those hooks seemed to answer.
            for future in as_completed(futures):
                index, side = futures[future]
                judged[index, side] = future.result()
                if is_keepable(judged[index, side], conversations[index]) and is_unchanged():
                    new_stops_store.save(store, keys[index][SIDES.index(side)], judged[index, side])
        except BaseException:
            # Stopped from outside: the calls not yet judged are dropped, so that what the run made is removed now.
            stopped.set()
            pool.shutdown(cancel_futures=True)
            raise
    return [(judged[index, "before"], judged[index, "after"]) for index in range(len(conversations))]
