"""The checks on trial: a new check that a machine may run for its record alone, stopping nothing.

ON_TRIAL names them. A check that is not named there always stops, whatever a setting says, so
nothing that already holds a push can be loosened from here. Ending a trial is taking its line out
of ON_TRIAL: the check then stops on every machine, with no setting needed.

What a machine does with a check on trial is its setting trials.txt (guard_places), one line
`<check> stop` or `<check> record`; blank lines and lines that start with `#` count for none. With
no line the check records only. A file that cannot be taken as written makes every check stop.

Each push a check on trial judges leaves one line in `<state>/trials/<check>.jsonl`: when, the
answer, how many pushed files were found, their pushed paths, the seconds it took and, when
nothing could be compared, the kind of the error. No content, and nothing of the private side.

The check imports this (same_files.py); doctor.sh and trials.sh run it:

    trials.py settings    print why trials.txt cannot be taken as written (nothing when it can)
    trials.py report      print one line per check on trial; exit 1 when one has recorded only for
                          more than 3 days, 2 when a record cannot be read, 0 otherwise

The command line stays in this file: it only prints what the record holds.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import math
import os
import statistics
import sys
import time
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path

import guard_places

ON_TRIAL: tuple[str, ...] = (
    "same-files",
)

#: What a setting may say of a check.
STOP = "stop"
RECORD = "record"
MODES = (STOP, RECORD)
#: What a check answered for one push, the one that weighs most first: of two judgements of one
#: push the heavier is kept.
STOPPED = "stop"
UNKNOWN = "unknown"
PASSED = "pass"
ANSWERS = (STOPPED, UNKNOWN, PASSED)

DAY_S = 86400
KEPT_DAYS = 30
KEPT_PATHS = 20
#: A trial that has recorded only for longer than this is due to be ended.
RECORD_ONLY_DAYS = 3
#: How long a push waits for another one to finish writing before it leaves no line: a write takes
#: milliseconds, so this is reached only when the holder of the lock hangs.
LOCK_WAIT_S = 2.0
LOCK_POLL_S = 0.02


# --- the setting --------------------------------------------------------------

def parsed_modes(text: str) -> tuple[dict[str, str], str | None]:
    """What the lines of trials.txt say of each check they name, or what is wrong with the first bad
    line. What is wrong is told by the line's number: its words are not repeated."""
    modes: dict[str, str] = {}
    for number, line in enumerate(text.splitlines(), start=1):
        words = line.split()
        if not words or words[0].startswith("#"):
            continue
        if words[0] not in ON_TRIAL:
            return {}, f"line {number} names no check on trial"
        if len(words) != 2 or words[1] not in MODES:
            return {}, f"line {number} is not `<check> {STOP}` or `<check> {RECORD}`"
        if words[0] in modes:
            return {}, f"line {number} names a check a second time"
        modes[words[0]] = words[1]
    return modes, None


def load_modes() -> tuple[dict[str, str], str | None]:
    """check -> mode for every check on trial, and why trials.txt could not be taken as written
    (None when it could, or when there is none)."""
    table = guard_places.setting("trials.txt")
    modes: dict[str, str] = {}
    wrong = None
    # Read without asking first whether it is there: a settings folder that cannot be looked into must
    # not pass for one with no file.
    try:
        modes, wrong = parsed_modes(table.read_text(encoding="utf-8"))
    except FileNotFoundError:
        if table.is_symlink():
            wrong = "it is a link to no file"
    except (OSError, UnicodeDecodeError) as error:
        wrong = f"it cannot be read ({type(error).__name__})"
    if wrong:
        return dict.fromkeys(ON_TRIAL, STOP), f"{table}: {wrong}, so every check on trial stops"
    return {check: modes.get(check, RECORD) for check in ON_TRIAL}, None


def load_mode(check: str) -> tuple[str, str | None]:
    """Whether `check` stops or records only, and why trials.txt could not be taken as written. A
    check that is not on trial stops."""
    if check not in ON_TRIAL:
        return STOP, None
    modes, why = load_modes()
    return modes[check], why


# --- the record ---------------------------------------------------------------

def record_file(check: str) -> Path:
    return guard_places.trials_folder() / f"{check}.jsonl"


def seconds_since_epoch(record: dict) -> float:
    return datetime.fromisoformat(record["at"]).timestamp()


def is_record(value: object) -> bool:
    if not isinstance(value, dict) or value.get("answer") not in ANSWERS:
        return False
    if not isinstance(value.get("paths"), list) or not isinstance(value.get("hits"), int):
        return False
    if not isinstance(value.get("seconds"), (int, float)):
        return False
    try:
        seconds_since_epoch(value)
    except (KeyError, TypeError, ValueError):
        return False
    return True


def load_records(check: str) -> list[dict]:
    """The lines kept for `check`, oldest first; a line that cannot be read as one is left out."""
    try:
        text = record_file(check).read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return []
    records = []
    for line in text.splitlines():
        with contextlib.suppress(ValueError):
            value = json.loads(line)
            if is_record(value):
                records.append(value)
    return records


def merged(old: dict, new: dict) -> dict:
    """One line for two judgements of the same push: pre-push judges a refused push of several refs
    once over all of them and again ref by ref."""
    paths = sorted(set(old["paths"]) | set(new["paths"]))
    return {**old,
            "answer": min(old["answer"], new["answer"], key=ANSWERS.index),
            "hits": max(old["hits"], new["hits"], len(paths)),
            "paths": paths[:KEPT_PATHS],
            "seconds": round(old["seconds"] + new["seconds"], 3),
            "error": new["error"] or old.get("error")}


def with_record(records: list[dict], new: dict) -> list[dict]:
    """The lines to keep once `new` is in: none older than KEPT_DAYS, one a push."""
    oldest = seconds_since_epoch(new) - KEPT_DAYS * DAY_S
    kept = [record for record in records if seconds_since_epoch(record) >= oldest]
    for index, old in enumerate(kept):
        if new["push"] and old.get("push") == new["push"]:
            return [*kept[:index], merged(old, new), *kept[index + 1:]]
    return [*kept, new]


@contextlib.contextmanager
def locked(lock: Path) -> Iterator[None]:
    """Hold `lock` for one writer at a time; TimeoutError when another keeps it too long."""
    with open(lock, "a") as handle:
        give_up = time.monotonic() + LOCK_WAIT_S
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > give_up:
                    raise TimeoutError("the record is held by another push") from None
                time.sleep(LOCK_POLL_S)
        yield


def add_record(check: str, *, answer: str, paths: list[str], seconds: float, error: str | None,
               push: str) -> None:
    """Keep what `check` answered for one push; nothing for a check that is not on trial. `push` names
    the push, so that a second judgement of it joins its line. Raises OSError when it cannot be kept."""
    if check not in ON_TRIAL:
        return
    table = record_file(check)
    table.parent.mkdir(parents=True, exist_ok=True)
    with locked(table.with_suffix(".lock")):
        new = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "push": push, "answer": answer,
               "hits": len(paths), "paths": paths[:KEPT_PATHS], "seconds": round(seconds, 3), "error": error}
        lines = "".join(json.dumps(record) + "\n" for record in with_record(load_records(check), new))
        # Renamed over the old file, so that a reader never meets half of it.
        passing = table.with_name(f".{table.name}.new-{os.getpid()}")
        try:
            passing.write_text(lines, encoding="utf-8")
            os.replace(passing, table)
        finally:
            passing.unlink(missing_ok=True)


# --- the report ---------------------------------------------------------------

def summary(check: str, mode: str, records: list[dict], now: float) -> tuple[str, bool]:
    """The report's line for one check, and whether it has recorded only for too long."""
    head = f"trials: {check} {'records only' if mode == RECORD else 'stops'}"
    if not records:
        return f"{head}, no push yet", False
    age = now - min(seconds_since_epoch(record) for record in records)
    stopped = sum(record["answer"] == STOPPED for record in records)
    unknown = sum(record["answer"] == UNKNOWN for record in records)
    seconds = [record["seconds"] for record in records]
    line = (f"{head}, for {max(1, math.ceil(age / DAY_S))} day(s): {stopped} of {len(records)} pushes would have "
            f"stopped, {unknown} not compared, median {statistics.median(seconds):.1f} s, "
            f"longest {max(seconds):.1f} s")
    return line, mode == RECORD and age > RECORD_ONLY_DAYS * DAY_S


def report() -> int:
    modes, why = load_modes()
    if why:
        print(f"trials: {why}", file=sys.stderr)
    status = 0
    for check in ON_TRIAL:
        try:
            records = load_records(check)
        except OSError as error:
            print(f"trials: {check} the record cannot be read ({type(error).__name__})")
            status = 2
            continue
        line, overdue = summary(check, modes[check], records, time.time())
        print(line)
        if overdue:
            status = max(status, 1)
    return status


def main(argv: list[str]) -> int:
    if argv == ["report"]:
        return report()
    if argv == ["settings"]:
        why = load_modes()[1]
        if why:
            print(why)
        return 0
    print("usage: trials.py <report|settings>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
