#!/usr/bin/env python3
"""Count the notices a version of the guard's after-call watch would give over the file writes of conversation records.

Run by `scripts/after-notices.sh`. The version is exported from git (new_stops_versions.py), the machine's settings
are copied into a disposable copy of the machine (shadow_settings.py) with copies of the tables of private documents
(new_stops_cache.py), and each conversation's writes are made there again (after_notices_replay.py). No command is
run, and no file, setting or mark of the machine is written.

usage: after-notices.sh <version> [--days 14] [--records unmarked|<folder or file>...] [--after-settings <folder>]
                        [--count-only] [--repo <repository>]
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import after_notices_calls  # noqa: E402
import after_notices_edits  # noqa: E402
import after_notices_report  # noqa: E402
import new_stops_cache  # noqa: E402
import new_stops_records  # noqa: E402
import new_stops_settings  # noqa: E402
import new_stops_signals  # noqa: E402
import new_stops_versions  # noqa: E402
import shadow_settings  # noqa: E402
from after_notices_replay import Replay  # noqa: E402
from shadow_machine import ShadowMachine  # noqa: E402

DEFAULT_DAYS = 14.0
USAGE_EXIT = 2
#: The scan of private documents of a version; its tables are brought up to date before anything is judged.
SCAN_FILE = Path("scanners/corpus/corpus-scan.py")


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
                                          write_count=write_count, other_count=other_count)


def main(arguments: list[str]) -> int:
    parsed = parse(arguments)
    picked = after_notices_calls.picked(parsed.records, parsed.days)
    print(plan_of(picked), file=sys.stderr)
    if parsed.count_only:
        return 0
    new_stops_signals.stop_on_signals()
    # A session id no earlier run had.
    run = f"after-notices-{os.getpid()}-{time.time_ns()}"
    try:
        with (new_stops_versions.exported_tree(parsed.repo, parsed.version) as tree,
              new_stops_settings.private_folder() as private):
            shadow = ShadowMachine(private)
            try:
                shadow_settings.fill(shadow, tree, parsed.after_settings)
                new_stops_cache.make_copy(shadow.cache)
                if (tree / SCAN_FILE).is_file():
                    new_stops_cache.bring_up_to_date(tree, shadow.environment())
                replay = Replay(tree, shadow)
                written = [each for index, conversation in enumerate(picked.conversations)
                           for each in replay.writes_of(conversation, f"{run}-{index}")]
            finally:
                # A walk the scan started outlives its call, and would write into the copy while it is removed.
                new_stops_cache.end_processes_under([tree, private])
    except (new_stops_versions.VersionError, new_stops_settings.SettingsError, new_stops_cache.CacheError) as error:
        print(f"after-notices: {error}", file=sys.stderr)
        return USAGE_EXIT
    except new_stops_signals.Stopped as stopped:
        return new_stops_signals.SIGNAL_EXIT + stopped.args[0]
    for line in after_notices_report.report_lines(written, record_count=picked.record_count,
                                                  call_count=picked.call_count, shell_count=picked.shell_count):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
