#!/usr/bin/env python3
"""Looks for secret keys in files, standard input, or the lines a commit or a push adds.

    secret-scan.py [--name <shown>] [<file>...]     standard input when no file is given
    secret-scan.py --binaries-as-runs <file>...     a file that is no text by its printable runs alone
    secret-scan.py --staged                         the lines the staged changes add
    secret-scan.py --commits <rev>...               the lines the commits add (pre-push)
    secret-scan.py --report-fd <n> <file>...        the same as above, and an answer a program reads

One line per key, `<name>:<line>: <kind of key>`, never its value; `--fingerprints` adds the print that
secret-allow.txt takes. Exit 0 nothing found, 1 found, 2 something could not be looked through (gitleaks is
missing or failed, or a zip or a file in it cannot be read) and no key was found in the rest. The name is
hyphenated as the other scanners' are (send-scan.py); what other code imports is secret_check.py.

A zip, as a file or added by a commit or a push, is read file by file (zip_parts.py), and a key in one of them
is told under `<name>!<file in the zip>`. What cannot be read of it is said on stderr, unless a pattern of
secret-allow.txt names the zip.

The answer of --report-fd is written to the descriptor once every file was looked through, a line a file,
`<number of the file, from 0> <flags>|- <lines>|-`, then `end`: `h` it holds a key, on these lines of its own
(a key of a file in a zip has none), `u` it is a zip that could not be read, `x` a file in it could not.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "_internal"))
import secret_check  # noqa: E402
import zip_parts  # noqa: E402

STDIN_NAME = "stdin"
# What could not be read: (the zip or `<zip>!<file in it>`, why, the path of the zip)
Unread = list[tuple[str, str, str]]


def parts_asked(files: list[Path], name_given: str | None, data_given: bytes | None, staged: bool,
                commits: list[str] | None) -> tuple[list[secret_check.Part], Unread]:
    """(the parts to look through, what of the zips among them cannot be read)."""
    unread: Unread = []
    if staged or commits:
        return added_parts(staged, commits, unread), unread
    if not files:
        data = sys.stdin.buffer.read() if data_given is None else data_given
        return [secret_check.Part(name_given or STDIN_NAME, data)], unread
    parts = []
    for path in files:
        name, data, at = name_given or str(path), path.read_bytes(), str(path.absolute())
        # the bytes of a zip are looked through as they are too where something of it was not read
        if not zip_parts.opens_as_zip(data) or zip_members(path, name, at, parts, unread):
            parts.append(secret_check.Part(name, data, at))
    return parts, unread


def added_parts(staged: bool, commits: list[str] | None, unread: Unread) -> list[secret_check.Part]:
    """The parts of the lines the commit or the push adds; a zip it adds is read file by file, whole."""
    import added_lines
    found = added_lines.staged() if staged else added_lines.committed(commits)
    binaries = added_lines.binaries(found)
    parts, read = [], []
    for whole in found:
        data = binaries.get(whole.blob, b"")
        if not zip_parts.opens_as_zip(data) \
                or zip_members(data, name_of(whole.commit, whole.path), whole.path, parts, unread):
            read.append(whole)
    if commits:
        parts += message_parts(commits)
    return (parts + [part_of(run.commit, run.path, run.lines, run.numbers)
                     for whole in read for run in added_lines.runs(whole)]
            + [part_of(command.commit, command.path, command.lines, command.numbers, new_lines)
               for command, new_lines in added_lines.commands(read)])


def message_parts(revs: list[str]) -> list[secret_check.Part]:
    """The texts of the commits and the annotated tags a push sends: no added line holds them."""
    import added_lines
    dest = added_lines.dest_known_module()
    known = os.environ.get("GUARD_DEST_KNOWN")
    folder = Path(known) if known else None
    return [secret_check.Part(f"{sha[:10]}:{kind} message", text.encode())
            for kind, texts in (("commit", dest.commit_messages(folder, revs)), ("tag", dest.tag_messages(folder, revs)))
            for sha, text in texts]


def zip_members(source: Path | bytes, name: str, path: str, parts: list[secret_check.Part], unread: Unread) -> bool:
    """Add to `parts` the files of the zip, and to `unread` what of it cannot be read; whether anything was."""
    held, missed = zip_parts.opened(source)
    parts += [secret_check.Part(f"{name}!{member}" if member else name, data, path) for member, data in held]
    unread += [(f"{name}!{member}" if member else name, why, path) for member, why in missed]
    return bool(missed)


def name_of(commit: str | None, path: str) -> str:
    return f"{commit[:10]}:{path}" if commit else path


def part_of(commit: str | None, path: str, lines: list[bytes], numbers: list[int],
            new_lines: frozenset[int] | None = None) -> secret_check.Part:
    return secret_check.Part(name_of(commit, path), b"\n".join(lines), path, numbers, new_lines)


def not_let_through(unread: Unread) -> Unread:
    """`unread` less what a pattern of secret-allow.txt names."""
    if not unread:
        return unread
    import secret_allow
    allowed = secret_allow.load()
    return [one for one in unread if not secret_allow.allows(allowed, "", one[2])]


def write_report(descriptor: int, files: list[Path], found: list[secret_check.Finding], unread: Unread) -> None:
    said = []
    for number, path in enumerate(files):
        top, below = str(path), f"{path}!"
        lines = sorted({one.line for one in found if one.name == top})
        flags = ("h" if lines or any(one.name.startswith(below) for one in found) else "") \
            + ("u" if any(name == top for name, _, _ in unread) else "") \
            + ("x" if any(name.startswith(below) for name, _, _ in unread) else "")
        said.append(f"{number} {flags or '-'} {','.join(map(str, lines)) or '-'}\n")
    with os.fdopen(descriptor, "w", closefd=False) as report:
        report.write("".join([*said, "end\n"]))


def looked_through(*, files: list[Path] | None = None, name: str | None = None, data: bytes | None = None,
                   staged: bool = False, commits: list[str] | None = None, fingerprints: bool = False,
                   binaries_as_runs: bool = False, report_fd: int | None = None) -> int:
    """What the command does once its arguments are read: look through what is asked for, say what was found and
    give the exit status. The parameters are the arguments' names; `data` stands for standard input. A git hook
    calls it in its own interpreter, where building a parser would load what colours its help."""
    # Every failure is 2: a traceback would exit 1, which reads as a key found.
    try:
        parts, unread = parts_asked(files or [], name, data, staged, commits)
        found = secret_check.findings(parts, binaries_as_runs=binaries_as_runs)
        unread = not_let_through(unread)
    except secret_check.CannotScan as error:
        print(f"secret-scan: {error}", file=sys.stderr)
        return 2
    except Exception as error:  # noqa: BLE001
        print(f"secret-scan: cannot look for secret keys ({type(error).__name__}: {error})", file=sys.stderr)
        return 2
    for one in found:
        print(f"{one.told()} [{one.print_}]" if fingerprints else one.told())
    for unread_name, why, _ in unread:
        print(f"secret-scan: {unread_name}: could not be read ({why}), so it is not known to hold no key",
              file=sys.stderr)
    if report_fd is not None:
        write_report(report_fd, files or [], found, unread)
    return 1 if found else 2 if unread else 0


def main() -> int:
    import argparse     # loaded for the command alone: a hook that calls looked_through reads no arguments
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
    return looked_through(**vars(args))


if __name__ == "__main__":
    sys.exit(main())
