#!/usr/bin/env python3
"""Count the notices a version of the guard's after-call watch would give over the file writes of conversation records.

Run by `scripts/after-notices.sh`. The version is exported from git (new_stops_versions.py) and its scan of private
documents is told to judge with the tables as they are (frozen_tables.py), of which one small copy is made. Each
conversation gets a disposable copy of the machine with its settings (shadow_machine.py,
shadow_settings.py), where its writes are made again (after_notices_replay.py); two conversations run side by side.
The times are then taken from a sample judged one at a time. No command is run, and no file, setting or mark of the
machine is written.

usage: after-notices.sh <version> [--days 14] [--records unmarked|<folder or file>...] [--after-settings <folder>]
                        [--count-only] [--repo <repository>]
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import after_notices_calls  # noqa: E402
import after_notices_edits  # noqa: E402
import after_notices_report  # noqa: E402
import frozen_tables  # noqa: E402
import new_stops_cache  # noqa: E402
import new_stops_records  # noqa: E402
import new_stops_settings  # noqa: E402
import new_stops_signals  # noqa: E402
import new_stops_versions  # noqa: E402
import shadow_settings  # noqa: E402
from after_notices_replay import Replay, Written  # noqa: E402
from shadow_machine import ShadowMachine  # noqa: E402

DEFAULT_DAYS = 14.0
USAGE_EXIT = 2
#: How many conversations are replayed at once.
WORKERS = 2
#: How many writes are judged one at a time for their times.
TIMED_WRITES = 100


def parse(arguments: list[str]) -> argparse.Namespace:
    """The call's arguments."""
    parser = argparse.ArgumentParser(prog="after-notices.sh",
                                     description="Count the notices the watch after a call would give.")
    parser.add_argument("version", help="the version (commit, branch or tag) whose watch is counted")
    parser.add_argument("--days", type=float, default=DEFAULT_DAYS, help="count the writes of this many days (default 14)")
    parser.add_argument("--records", nargs="+", default=[new_stops_records.UNMARKED], metavar="unmarked|PATH",
                        help="`unmarked`: the records of the sessions with no mark of an area; or folders and files of records")
    parser.add_argument("--after-settings", type=Path, metavar="FOLDER",
                        help="a folder of settings by their flat names, read in place of the machine's")
    parser.add_argument("--count-only", action="store_true",
                        help="print how much there is to replay and about how long that takes, then stop")
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2],
                        help="the repository the version is in")
    return parser.parse_args(arguments)


def plan_of(picked: after_notices_calls.Picked) -> str:
    write_count = sum(len(each.counted) for each in picked.conversations)
    other_count = sum(call.tool not in after_notices_edits.PLACE_ARGUMENTS
                      for each in picked.conversations if each.replays_reads for call in each.calls)
    return after_notices_report.plan_line(record_count=picked.record_count, call_count=picked.call_count,
                                          write_count=write_count, other_count=other_count, workers=WORKERS,
                                          sample_count=TIMED_WRITES)


def sample_of(conversations: list[after_notices_calls.Conversation],
              count: int) -> list[after_notices_calls.Conversation]:
    """The conversations cut down to `count` of their writing calls, taken evenly over all of them."""
    every = [(index, position) for index, each in enumerate(conversations) for position in sorted(each.counted)]
    taken = every if len(every) <= count else [every[number * len(every) // count] for number in range(count)]
    sample = []
    for index, each in enumerate(conversations):
        positions = {position for at, position in taken if at == index}
        if positions:
            sample.append(each._replace(calls=each.calls[:max(positions) + 1], counted=positions))
    return sample


class Count:
    """Replays conversations, each in a copy of the machine of its own under one private folder."""

    def __init__(self, tree: Path, private: Path, after_settings: Path | None) -> None:
        """Make the one copy of the tables, and list what each machine copy gets."""
        self.tree = tree
        self.private = private
        self.after_settings = after_settings
        self.cache = private / "cache"
        frozen_tables.copy_tables(self.cache)
        self.boundaries = shadow_settings.tier_files_of(tree, private / "listing")
        #: A session id no earlier run had.
        self.run = f"after-notices-{os.getpid()}-{time.time_ns()}"
        self.stopped = threading.Event()

    def written(self, conversation: after_notices_calls.Conversation, name: str) -> list[Written]:
        """What became of a conversation's writes, in a copy made for it and removed after it."""
        folder = self.private / name
        try:
            shadow = ShadowMachine(folder, cache=self.cache)
            shadow_settings.fill(shadow, self.tree, self.after_settings, self.boundaries)
            return Replay(self.tree, shadow, self.stopped).writes_of(conversation, f"{self.run}-{name}")
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def side_by_side(self, conversations: list[after_notices_calls.Conversation]) -> list[Written]:
        """What became of the writes of every conversation, WORKERS of them at a time."""
        longest_first = sorted(range(len(conversations)), key=lambda index: -len(conversations[index].counted))
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            try:
                futures = {index: pool.submit(self.written, conversations[index], f"conversation-{index}")
                           for index in longest_first}
                return [each for index in range(len(conversations)) for each in futures[index].result()]
            except BaseException:
                # Stopped from outside: what is not yet judged is dropped, so that the copies are removed now.
                self.stopped.set()
                pool.shutdown(cancel_futures=True)
                raise

    def one_at_a_time(self, conversations: list[after_notices_calls.Conversation], count: int) -> list[Written]:
        """The writes of `count` writing calls taken from the conversations, judged with nothing beside them."""
        return [each for index, conversation in enumerate(sample_of(conversations, count))
                for each in self.written(conversation, f"timed-{index}")]


def main(arguments: list[str]) -> int:
    parsed = parse(arguments)
    picked = after_notices_calls.picked(parsed.records, parsed.days)
    print(plan_of(picked), file=sys.stderr)
    if parsed.count_only:
        return 0
    new_stops_signals.stop_on_signals()
    try:
        with (new_stops_versions.exported_tree(parsed.repo, parsed.version) as tree,
              new_stops_settings.private_folder() as private):
            try:
                frozen_tables.freeze(tree)
                count = Count(tree, private, parsed.after_settings)
                written = count.side_by_side(picked.conversations)
                # A call may write several files: as many calls are taken as make about TIMED_WRITES writes.
                calls = sum(len(each.counted) for each in picked.conversations)
                timed = count.one_at_a_time(picked.conversations, round(TIMED_WRITES * calls / max(len(written), 1)))
            finally:
                # A walk the scan started outlives its call, and would write into a copy while it is removed.
                new_stops_cache.end_processes_under([tree, private])
    except (new_stops_versions.VersionError, new_stops_settings.SettingsError, new_stops_cache.CacheError) as error:
        print(f"after-notices: {error}", file=sys.stderr)
        return USAGE_EXIT
    except new_stops_signals.Stopped as stopped:
        return new_stops_signals.SIGNAL_EXIT + stopped.args[0]
    for line in after_notices_report.report_lines(written, timed, record_count=picked.record_count,
                                                  call_count=picked.call_count, shell_count=picked.shell_count):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
