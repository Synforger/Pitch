"""One piece of work over a long list, shared out among forked processes: corpus-scan.py makes the
prints of the lines of what is sent this way.

Each process takes a stretch of the list and sees everything the parent holds, so nothing is copied
to it; what it gives back comes through a pipe. A process that ends any other way than by giving its
answer fails the whole call: a stretch left out would be a stretch that was never judged.
"""

from __future__ import annotations

import os
import pickle
import sys
from collections.abc import Callable

#: The most processes one call makes, the machine's processors permitting. Past four the work of a
#: send grows no shorter than the start of a process, and the machine has other sends to judge.
MOST_PROCESSES = 4


class Unfinished(Exception):
    """A process gave no answer."""


def over(work: Callable[[list], list], items: list, least_each: int) -> list:
    """`work(items)`, the same list in the same order, made in several processes when there are at
    least `least_each` items for two of them. `work` gives a list for any stretch of `items`, what it
    gives for a stretch depends on that stretch alone, and it starts no thread and prints nothing."""
    count = min(MOST_PROCESSES, os.cpu_count() or 1, len(items) // least_each)
    if count < 2 or not hasattr(os, "fork"):
        return work(items)
    size = -(-len(items) // count)
    parts = [items[at:at + size] for at in range(0, len(items), size)]
    sys.stdout.flush()
    sys.stderr.flush()
    started: list[tuple[int, int]] = []       # (process, the pipe its answer comes through)
    try:
        for part in parts[1:]:
            reading, writing = os.pipe()
            try:
                child = os.fork()
            except OSError:
                os.close(reading)
                os.close(writing)
                return work(items)            # no room for another process: the work is done here
            if child == 0:
                _answer(work, part, writing, [reading, *(pipe for _, pipe in started)])
            os.close(writing)
            started.append((child, reading))
        found = list(work(parts[0]))
        while started:
            child, reading = started.pop(0)
            with os.fdopen(reading, "rb") as pipe:
                answer = pipe.read()
            if os.waitpid(child, 0)[1] != 0:
                raise Unfinished("a process of the scan did not finish its part")
            found += pickle.loads(answer)
        return found
    finally:
        for child, reading in started:        # only on the way out of a failure
            os.close(reading)
            os.waitpid(child, 0)


def _answer(work: Callable[[list], list], part: list, writing: int, closing: list[int]) -> None:
    """In a forked process: write `work(part)` to the pipe and end, running nothing of the parent's."""
    status = 1
    try:
        for pipe in closing:
            os.close(pipe)
        answer = pickle.dumps(work(part))
        with os.fdopen(writing, "wb") as out:
            out.write(answer)
        status = 0
    finally:
        os._exit(status)
