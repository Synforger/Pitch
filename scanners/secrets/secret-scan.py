#!/usr/bin/env python3
"""Looks for secret keys in files, standard input, or the lines a commit or a push adds.

    secret-scan.py [--name <shown>] [<file>...]     standard input when no file is given
    secret-scan.py --binaries-as-runs <file>...     a file that is no text by its printable runs alone
    secret-scan.py --staged                         the lines the staged changes add
    secret-scan.py --commits <rev>...               the lines the commits add (pre-push)
    secret-scan.py --report-fd <n> <file>...        the same as above, and an answer a program reads

One line per key, `<name>:<line>: <kind of key>`, never its value; `--fingerprints` adds the print that
secret-allow.txt takes. Exit 0 nothing found, 1 found, 2 nothing could be looked through (gitleaks is
missing or failed). The name is hyphenated as the other scanners' are (send-scan.py); what other code
imports is secret_check.py.

The answer of --report-fd is written to the descriptor once every file was looked through, a line a file,
`<number of the file, from 0> h|- <lines>|-`, then `end`: `h` it holds a key, on these lines.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "_internal"))
import secret_check  # noqa: E402

STDIN_NAME = "stdin"


def parts_asked(args: argparse.Namespace) -> list[secret_check.Part]:
    if args.staged or args.commits:
        import added_lines
        found = added_lines.staged() if args.staged else added_lines.committed(args.commits)
        return ([part_of(run.commit, run.path, run.lines, run.numbers)
                 for whole in found for run in added_lines.runs(whole)]
                + [part_of(command.commit, command.path, command.lines, command.numbers, new_lines)
                   for command, new_lines in added_lines.commands(found)])
    if not args.files:
        return [secret_check.Part(args.name or STDIN_NAME, sys.stdin.buffer.read())]
    return [secret_check.Part(args.name or str(path), path.read_bytes(), str(path.absolute()))
            for path in args.files]


def part_of(commit: str | None, path: str, lines: list[bytes], numbers: list[int],
            new_lines: frozenset[int] | None = None) -> secret_check.Part:
    name = f"{commit[:10]}:{path}" if commit else path
    return secret_check.Part(name, b"\n".join(lines), path, numbers, new_lines)


def write_report(descriptor: int, files: list[Path], found: list[secret_check.Finding]) -> None:
    said = []
    for number, path in enumerate(files):
        lines = sorted({one.line for one in found if one.name == str(path)})
        said.append(f"{number} {'h' if lines else '-'} {','.join(map(str, lines)) or '-'}\n")
    with os.fdopen(descriptor, "w", closefd=False) as report:
        report.write("".join([*said, "end\n"]))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--name", help="the name to tell findings under (standard input, or one file)")
    parser.add_argument("--fingerprints", action="store_true", help="add the print secret-allow.txt takes")
    parser.add_argument("--report-fd", type=int, help="write what each file holds to this descriptor")
    parser.add_argument("--binaries-as-runs", action="store_true",
                        help="read a file that is no text by its printable runs alone (the look after a call)")
    what = parser.add_mutually_exclusive_group()
    what.add_argument("--staged", action="store_true")
    what.add_argument("--commits", nargs="+", metavar="REV")
    parser.add_argument("files", nargs="*", type=Path)
    args = parser.parse_args()
    if args.name and len(args.files) > 1:
        parser.error("--name names one file")
    if args.report_fd is not None and (args.name or not args.files):
        parser.error("--report-fd answers for named files")
    # Every failure is 2: a traceback would exit 1, which reads as a key found.
    try:
        found = secret_check.findings(parts_asked(args), binaries_as_runs=args.binaries_as_runs)
    except secret_check.CannotScan as error:
        print(f"secret-scan: {error}", file=sys.stderr)
        return 2
    except Exception as error:  # noqa: BLE001
        print(f"secret-scan: cannot look for secret keys ({type(error).__name__}: {error})", file=sys.stderr)
        return 2
    for one in found:
        print(f"{one.told()} [{one.print_}]" if args.fingerprints else one.told())
    if args.report_fd is not None:
        write_report(args.report_fd, args.files, found)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
