"""scripts/count-gated-lines.sh: the Bash lines of the last days that the send gate's head may be put ahead of, and
the calls of ssh, scp, sftp and rsync in them (gated_line_reading.py), as numbers.

The line reader (gated_words, shell_commands), the table of destinations (send-scan.py) and the reader of records
(new_stops_records) are those of the version counted, exported from git into a folder removed at the end. The table
reads the machine's settings.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from types import ModuleType

import gated_line_reading
import new_stops_versions

DEFAULT_DAYS = 10.0
#: A call that may repeat what stands after it; how often is then read by a person.
LOOPS = re.compile(r"(?<![\w.-])(?:for|while|until|xargs)(?![\w.-])")
#: Where the version's parts are imported from, ahead of this folder.
PART_FOLDERS = ("scripts/_internal", "agent-hooks/claude-code", "_common")
#: The standings whose input is told, since a send to such a machine may be stopped.
TOLD_INPUT = ("declared", "needs an order", "variable")
#: The inputs of a declared machine that nobody has to read.
PLAIN_INPUT = ("none", "text", "file")
#: The entry guard beside this script, and the id of the agent's session a command runs in, as Claude Code hands it on.
ENTRY_GUARD = Path(__file__).resolve().parents[2] / "agent-hooks/claude-code/area-guard.py"
SESSION_VARIABLE = "CLAUDE_CODE_SESSION_ID"
MAY_WRITE_TIMEOUT_S = 120


def load_version(tree: Path, version: str) -> tuple[ModuleType, ModuleType, ModuleType, ModuleType]:
    """(line reader, word cutter, table of destinations, reader of records) of the exported version."""
    for part in PART_FOLDERS:
        sys.path.insert(0, str(tree / part))
    try:
        import gated_words
        import new_stops_records
        import shell_commands
        # the table's file name holds a `-`, so it cannot be imported by name
        spec = importlib.util.spec_from_file_location("send_scan", tree / "scanners/destinations/send-scan.py")
        places = importlib.util.module_from_spec(spec)
        sys.modules["send_scan"] = places
        spec.loader.exec_module(places)
    except (ImportError, OSError) as error:
        sys.exit(f"count-gated-lines: {version} cannot be loaded ({error}): nothing is counted")
    if not hasattr(gated_words, "catchable"):
        sys.exit(f"count-gated-lines: {version} has no gated_words.catchable: nothing is counted")
    return gated_words, shell_commands, places, new_stops_records


def refuse_unwritable(lines_file: Path) -> None:
    """Ask the guard whether the agent's session may write the file of --lines, which holds commands: the guard reads
    the call, not where this script writes. Outside a session there is nothing to ask."""
    if not (session := os.environ.get(SESSION_VARIABLE)):
        return
    answer = subprocess.run([sys.executable, str(ENTRY_GUARD), "may-write", session, str(lines_file)],
                            capture_output=True, text=True, timeout=MAY_WRITE_TIMEOUT_S)
    if answer.returncode != 0:
        sys.exit(answer.stderr.strip() or "count-gated-lines: the entry guard does not let this session write --lines")


def count(parts: tuple[ModuleType, ModuleType, ModuleType, ModuleType], records_wanted: list[str], days: float,
          lines_file: Path | None) -> None:
    """Read the records and print the numbers; write the lines a person has to read to `lines_file`."""
    gated, shell, places, records = parts
    named_hosts = sum(line.pattern.startswith("host:") for line in places.rules())
    files = records.record_files(records_wanted, days)
    line_count, headed, kinds, inputs, most = 0, 0, Counter(), Counter(), Counter()
    to_read: list[dict[str, object]] = []
    for _, calls, recent in records.calls_of_days(files, days):
        for at in recent:
            call = calls[at]
            line = call.arguments.get("command") or "" if call.tool == "Bash" else ""
            line_count += bool(line)
            if not gated.catchable(line):
                continue
            headed += 1
            reader = gated_line_reading.LineReader(gated, shell)
            reader.read(line)
            here = Counter()
            reasons = ["unread line"] if reader.is_unread else []
            for use in reader.uses:
                where = "in handed code" if use.depth else "on the line"
                for machine in gated_line_reading.machines_of(use) or [""]:
                    standing = gated_line_reading.standing_of(machine, places) if machine else "no machine"
                    kinds[standing, where] += 1
                    if standing in TOLD_INPUT:
                        fed = gated_line_reading.input_of(use, str(call.cwd or "."))
                        if fed == "none" and "|" in line.replace("||", ""):
                            fed = "none (the line has a pipe)"  # may run into a variable or a group: a person reads it
                        inputs[standing, where, fed] += 1
                        here[standing] += 1
                        if standing != "declared" or fed not in PLAIN_INPUT:
                            reasons.append(f"{standing}, {where}, {fed}")
            if here:
                loops = "in a loop" if LOOPS.search(line) else "no loop"
                most[loops] = max(most[loops], here.total())
                kinds["lines", loops] += 1
                if loops == "in a loop":
                    reasons.append("read how often the loop runs")
            if reasons:
                to_read.append({"reasons": sorted(set(reasons)), "line": line})
    print(f"conversation records read {len(files)} / host lines of the settings {named_hosts}")
    print(f"conversations marked with a boundary (not read with unmarked) {len(records.marked_sessions())}")
    print(f"Bash lines {line_count} / lines the head may be put ahead of {headed}")
    for key, number in sorted(kinds.items()):
        print("  ", *key, number)
    print("inputs of the calls to a declared machine, one needing an order, or a variable:")
    for key, number in sorted(inputs.items()):
        print("  ", *key, number)
    print("most such calls written on one line:", dict(most))
    print("lines a person reads:", len(to_read), dict(Counter(reason for row in to_read for reason in row["reasons"])))
    if lines_file:
        lines_file.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in to_read), encoding="utf-8")


def main(arguments: list[str]) -> None:
    parser = argparse.ArgumentParser(prog="count-gated-lines.sh", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("version", help="the version (commit, branch or tag) whose gate is counted")
    parser.add_argument("--days", type=float, default=DEFAULT_DAYS, help="count the calls of this many days (default 10)")
    parser.add_argument("--records", nargs="+", default=["unmarked"], metavar="unmarked|PATH",
                        help="the records read (default: those of sessions with no boundary in their marks)")
    parser.add_argument("--lines", type=Path, metavar="FILE", help="write the lines a person has to read to this file")
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2],
                        help="the repository the version is in")
    options = parser.parse_args(arguments)
    if options.lines:
        refuse_unwritable(options.lines)
    try:
        with new_stops_versions.exported_tree(options.repo, options.version) as tree:
            count(load_version(tree, options.version), options.records, options.days, options.lines)
    except new_stops_versions.VersionError as error:
        sys.exit(f"count-gated-lines: {error}")


if __name__ == "__main__":
    main(sys.argv[1:])
