"""One question asked beside the work that goes on, for outgoing.py: the look for secret keys waits for a program of its
own, and the rest of the judgement of a send does not need its answer to start."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Generic, TypeVar

Answer = TypeVar("Answer")


class Beside(Generic[Answer]):
    """`ask()` in a thread that starts at once. `answer()` waits for it, gives the same each time it is called, and
    raises what `ask` raised: a question that broke is never one that found nothing."""

    def __init__(self, ask: Callable[[], Answer]) -> None:
        self._ask = ask
        self._answer: Answer | None = None
        self._broke: BaseException | None = None
        self._thread = threading.Thread(target=self._run, daemon=True)      # the guard's own deadline ends it too
        self._thread.start()

    def answer(self) -> Answer:
        self._thread.join()
        if self._broke is not None:
            raise self._broke
        return self._answer

    def _run(self) -> None:
        try:
            self._answer = self._ask()
        except BaseException as broke:  # noqa: BLE001 -- told by answer()
            self._broke = broke
