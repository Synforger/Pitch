#!/usr/bin/env python3
"""Count the tool calls whose verdict changes between two versions of the guard, over conversation records.

Run by `scripts/new-stops.sh`, by a reviewer of a pull request that tightens the guard. Both versions are exported
from git (new_stops_versions.py). Each record (new_stops_records.py) is one conversation: all its tool calls are
judged by the area-guard.py of each version, in the order of the record and under a trial session of its own
(new_stops_replay.py), so that what it read marks it as it did then. With `--after-settings` the version after reads
the settings of a folder in place of the machine's (new_stops_settings.py). The calls that the `--tool` globs and `--match`
patterns pick among those of the last days are counted by the pair of verdicts (new_stops_match.py). No call is run
and nothing is written but the hook's own trial marks, which sit under session ids of this run in the real folder of
marks: the folder is not moved, for the guard stops a session that moves it.

The hook judges against the files as they are now. A counted call of a file tool whose path is gone is counted apart
(`missing=N changed=M`) and is not among the unchanged pairs.

Before it judges, it writes one line to the standard error (how many calls the patterns picked, how many are
replayed, and about how long judging takes); `--count-only` stops there and judges nothing.

Prints two lines (`records N / commands N / matched N`, then the pairs such as `pass->stop=3`), one line per call
whose verdict changed (its number, the verdict before and after, and the kind of the reason), then the missing line
and the changes by tool name (`tool`) and by kind of reason (`kind`). Never a command, a path or a reason, which may
carry a word of a boundary; `--show` adds the head of the command, path or input, for records outside one.

usage: new-stops.sh <version before> <version after> --match <regex> [--match <regex> ...] [--with <regex>]
                    [--tool <glob> ...] [--days 14] [--records unmarked|<folder or file>...] [--after-settings <folder>]
                    [--count-only] [--show] [--repo <repository>]
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import new_stops_cache  # noqa: E402
import new_stops_match  # noqa: E402
import new_stops_records  # noqa: E402
import new_stops_replay  # noqa: E402
import new_stops_settings  # noqa: E402
import new_stops_signals  # noqa: E402
import new_stops_versions  # noqa: E402

DEFAULT_DAYS = 14.0
USAGE_EXIT = 2


def parse(arguments: list[str]) -> argparse.Namespace:
    """The call's arguments."""
    parser = argparse.ArgumentParser(prog="new-stops.sh", description="Count the tool calls a change of the guard would start to stop.")
    parser.add_argument("before", help="the version (commit, branch or tag) before the change")
    parser.add_argument("after", help="the version after the change")
    parser.add_argument("--match", action="append", required=True, type=new_stops_match.compile_pattern,
                        help="a regular expression; a call whose command, path or input it finds is counted (repeat for more: any one)")
    parser.add_argument("--with", dest="required", type=new_stops_match.compile_pattern,
                        help="a regular expression a counted call must find too")
    parser.add_argument("--tool", action="append", default=[], metavar="GLOB",
                        help="count only the calls of tools whose name fits (repeat for more: any one; default every tool)")
    parser.add_argument("--days", type=float, default=DEFAULT_DAYS, help="count the calls of this many days (default 14)")
    parser.add_argument("--records", nargs="+", default=[new_stops_records.UNMARKED], metavar="unmarked|PATH",
                        help="`unmarked`: the records of the sessions with no mark of an area; or folders and files of records")
    parser.add_argument("--after-settings", type=Path, metavar="FOLDER",
                        help="a folder of settings by their flat names: the version after reads these in place of the machine's")
    parser.add_argument("--count-only", action="store_true", help="print how many calls the patterns pick, how many would be replayed and about how long that takes, then stop without judging")
    parser.add_argument("--show", action="store_true", help="print the head of each changed call, for records outside a boundary")
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2], help="the repository the versions are in")
    return parser.parse_args(arguments)


def picked_conversations(files: list[Path], parsed: argparse.Namespace) -> tuple[list[new_stops_replay.Conversation], int]:
    """The conversations that hold a call to count, and how many calls of the days the records hold. A call two records
    carry (a conversation written out again under a new session) is one call, counted in the first of them."""
    since = time.time() - parsed.days * new_stops_records.SECONDS_PER_DAY
    seen: set[str] = set()
    conversations = []
    command_count = 0
    for record in files:
        calls = list(new_stops_records.tool_calls(record))
        counted = []
        for position, call in enumerate(calls):
            if call.called_at is None or call.called_at < since or call.identifier in seen:
                continue
            if call.identifier:
                seen.add(call.identifier)
            command_count += 1
            text = new_stops_match.matched_text(call.tool, call.arguments, call.cwd)
            if new_stops_match.is_picked(call.tool, text, tools=parsed.tool, matches=parsed.match,
                                         required=parsed.required):
                counted.append(position)
        if counted:
            conversations.append(new_stops_replay.Conversation(
                calls[:counted[-1] + 1], counted, new_stops_records.work_folder_of(record.stem)))
    return conversations, command_count


def result_lines(conversations: list[new_stops_replay.Conversation],
                 judged: list[tuple[list[new_stops_replay.Judgement], list[new_stops_replay.Judgement]]], *,
                 record_count: int, command_count: int, show: bool) -> list[str]:
    """What the count prints of the judgements."""
    pairs, change_lines, by_tool, by_kind = [], [], [], []
    number = missing_count = missing_changed_count = 0
    for conversation, (before, after) in zip(conversations, judged):
        for position in conversation.counted:
            number += 1
            call, was, now = conversation.calls[position], before[position], after[position]
            is_changed = was.verdict != now.verdict
            place = new_stops_match.named_place(call.tool, call.arguments, call.cwd)
            is_missing = place is not None and not os.path.exists(place)
            if is_missing:
                missing_count += 1
                missing_changed_count += is_changed
            if is_changed or not is_missing:
                pairs.append((was.verdict, now.verdict))
            if is_changed:
                kind = new_stops_match.kind_of_change(was.kind, now.kind, now.verdict)
                text = new_stops_match.matched_text(call.tool, call.arguments, call.cwd) if show else None
                change_lines.append(new_stops_match.change_line(number, was.verdict, now.verdict, kind, text))
                by_tool.append((call.tool, was.verdict, now.verdict))
                by_kind.append((kind, was.verdict, now.verdict))
    lines = new_stops_match.summary_lines(record_count=record_count, command_count=command_count,
                                          matched_count=number, pairs=pairs) + change_lines
    if missing_count:
        lines.append(new_stops_match.missing_line(missing_count=missing_count, changed_count=missing_changed_count))
    return lines + new_stops_match.group_lines("tool", by_tool) + new_stops_match.group_lines("kind", by_kind)


def main(arguments: list[str]) -> int:
    parsed = parse(arguments)
    files = new_stops_records.record_files(parsed.records, parsed.days)
    conversations, command_count = picked_conversations(files, parsed)
    print(new_stops_match.matched_line(record_count=len(files), command_count=command_count,
                                       matched_count=sum(len(each.counted) for each in conversations),
                                       replay_counts=[len(each.calls) for each in conversations],
                                       workers=new_stops_replay.WORKERS), file=sys.stderr)
    if parsed.count_only:
        return 0
    new_stops_signals.stop_on_signals()
    try:
        with (new_stops_versions.exported_tree(parsed.repo, parsed.before) as before_tree,
              new_stops_versions.exported_tree(parsed.repo, parsed.after) as after_tree,
              new_stops_settings.swapped_settings(before_tree, after_tree, parsed.after_settings)):
            judged = new_stops_replay.judge_all(before_tree, after_tree, conversations)
    except (new_stops_versions.VersionError, new_stops_settings.SettingsError, new_stops_cache.CacheError) as error:
        print(f"new-stops: {error}", file=sys.stderr)
        return USAGE_EXIT
    except new_stops_signals.Stopped as stopped:
        return new_stops_signals.SIGNAL_EXIT + stopped.args[0]
    for line in result_lines(conversations, judged, record_count=len(files), command_count=command_count,
                             show=parsed.show):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
