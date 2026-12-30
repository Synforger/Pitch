"""What a count does when it is asked to stop: end by removing what it made.

Used by `new_stops.py` and after_notices.py, which listen for the signals, and new_stops_settings.py, which removes
copies of private documents' prints and does not let that be cut short.
"""
from __future__ import annotations

import signal
from collections.abc import Iterator
from contextlib import contextmanager

#: The exit status of a run a signal stopped is this and the signal's number.
SIGNAL_EXIT = 128
STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


class Stopped(BaseException):
    """A signal asked the run to stop; its argument is the signal's number."""


def stop_on_signals() -> None:
    """Make Ctrl-C and TERM raise Stopped, so that what the run made (exported trees, copies of the cache) is removed.
    A second signal is not heard: it would cut the removal short."""
    def stop(number: int, _frame: object) -> None:
        for each in STOP_SIGNALS:
            signal.signal(each, signal.SIG_IGN)
        raise Stopped(number)

    for each in STOP_SIGNALS:
        signal.signal(each, stop)


@contextmanager
def signals_not_heard() -> Iterator[None]:
    """While the block runs, a signal to stop does nothing."""
    before = {each: signal.signal(each, signal.SIG_IGN) for each in STOP_SIGNALS}
    try:
        yield
    finally:
        for each, handler in before.items():
            signal.signal(each, handler)
