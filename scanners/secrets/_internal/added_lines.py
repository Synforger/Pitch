"""The lines a commit would add: those staged, or those of the commits a push sends.

What the repository's own settings could hide is read all the same: a file its attributes call binary
is shown as text, no textconv or external diff runs, and replaced objects are not followed. Which
commits a push sends, and what of a rewritten history the destination already holds, are decided in
scanners/destinations/dest-known.py; this file only takes the lines with their numbers, and reads from
the new file the lines a trailing backslash joins to them.
"""
from __future__ import annotations

import importlib.util
import os
import re
import subprocess
from pathlib import Path
from types import ModuleType
from typing import NamedTuple

DEST_KNOWN = Path(__file__).resolve().parents[2] / "destinations/dest-known.py"
COMMIT_MARK = b"guard-secret-commit "     # no line of a patch's content starts so: each has a sign ahead
GIT = ("git", "-c", "core.quotepath=off", "-c", "diff.suppressBlankEmpty=false")
# One line of context: whether the line ahead of an added one ends in a backslash is in the patch, so that no new
# file is read where none does. The lines added are the same as with none, and a merge's too.
PATCH = ("--text", "--no-textconv", "--no-ext-diff", "--no-color", "--no-relative", "--full-index", "-U1",
         "--src-prefix=a/", "--dst-prefix=b/", "--submodule=short", "--find-renames")
NEW_START = re.compile(rb" \+(\d+)")


class Added(NamedTuple):
    commit: str | None        # None for what is staged
    path: str
    blob: bytes               # the file's new blob
    numbers: list[int]        # the line number of each line, in the new file
    lines: list[bytes]
    continued: set[int]       # lines of the new file the patch shows, added or not, that end in a backslash


def staged() -> list[Added]:
    """What the staged changes add, per file. In a merge, only the lines no parent has, as `committed`
    reads a merge: the other side's lines are committed already."""
    # put to git beside the diff: a commit waits for both
    head_place = start_git("rev-parse", "--git-path", "MERGE_HEAD")
    found = parse(run_git("diff", "--cached", *PATCH, "--diff-filter=ACMRT"))
    merge_head = Path(answer_of(head_place).decode().strip())
    for head in merge_head.read_text().split() if merge_head.is_file() else []:
        against = {(added.path, number) for added in parse(run_git("diff", "--cached", head, *PATCH,
                                                                   "--diff-filter=ACMRT"))
                   for number in added.numbers}
        found = [kept_only(added, [(added.path, number) in against for number in added.numbers]) for added in found]
    return [added for added in found if added.lines]


def kept_only(added: Added, keeps: list[bool]) -> Added:
    """`added` with the lines `keeps` marks."""
    return added._replace(numbers=[number for number, keep in zip(added.numbers, keeps) if keep],
                          lines=[line for line, keep in zip(added.lines, keeps) if keep])


def runs(added: Added) -> list[Added]:
    """`added` cut where its line numbers jump: each piece holds lines that stand together in the new file, so
    they are read as one text, and lines apart are not. Lines only taken out between two leave no jump."""
    cuts = [0, *(at for at in range(1, len(added.numbers)) if added.numbers[at] != added.numbers[at - 1] + 1),
            len(added.numbers)]
    return [added._replace(numbers=added.numbers[start:end], lines=added.lines[start:end])
            for start, end in zip(cuts, cuts[1:])]


def commands(found: list[Added]) -> list[tuple[Added, frozenset[int]]]:
    """The commands `found` adds only a part of: lines joined by a trailing backslash, each command whole as the
    new file holds it, with the lines of it, from 1, that are added. A new file is read only when the patch shows
    such a backslash on the line ahead of added ones or on their last, all of them in one call."""
    joined = [(added, [run for run in runs(added)
                       if run.numbers[0] - 1 in added.continued or run.numbers[-1] in added.continued])
              for added in found]
    files = new_files({added.blob for added, open_runs in joined if open_runs})
    out = []
    for added, open_runs in joined:
        if not open_runs:
            continue
        lines = files[added.blob]
        spans: list[list[int]] = []          # first and last line of each command, in the order of the file
        for run in open_runs:
            first, last = run.numbers[0], run.numbers[-1]
            if spans and last <= spans[-1][1]:
                continue
            while first > 1 and goes_on(lines[first - 2]):
                first -= 1
            while last < len(lines) and goes_on(lines[last - 1]):
                last += 1
            if spans and first <= spans[-1][1]:
                spans[-1][1] = last
            else:
                spans.append([first, last])
        numbers = set(added.numbers)
        for first, last in spans:
            among = numbers.intersection(range(first, last + 1))
            if len(among) <= last - first:      # all of it added: its run holds it already
                out.append((added._replace(numbers=list(range(first, last + 1)), lines=lines[first - 1:last]),
                            frozenset(number - first + 1 for number in among)))
    return out


def goes_on(line: bytes) -> bool:
    """Whether the line ends in the backslash that joins the next one to it."""
    return line.rstrip(b"\r").endswith(b"\\")


def new_files(blobs: set[bytes]) -> dict[bytes, list[bytes]]:
    """The lines of each blob, all read by one git."""
    files = {}
    for blob, data in new_bytes(blobs).items():
        lines = data.split(b"\n")
        files[blob] = lines[:-1] if lines[-1] == b"" else lines
    return files


def binaries(found: list[Added]) -> dict[bytes, bytes]:
    """The bytes of each new file an added line of which holds a NUL, as a binary's do, by blob."""
    return new_bytes({added.blob for added in found if any(b"\0" in line for line in added.lines)})


def new_bytes(blobs: set[bytes]) -> dict[bytes, bytes]:
    """The bytes of each blob, all read by one git."""
    if not blobs:
        return {}
    wanted = sorted(blobs)
    out = run_git("cat-file", "--batch", sent=b"".join(blob + b"\n" for blob in wanted))
    files, at = {}, 0
    for blob in wanted:
        end = out.index(b"\n", at)
        head = out[at:end].split()          # `<id> blob <bytes>`, or `<id> missing`
        if len(head) != 3:
            raise ValueError(f"git has no object {blob.decode('ascii', 'replace')}")
        at = end + 1 + int(head[2])
        files[blob] = out[end + 1:at]
        at += 1
    return files


def committed(revs: list[str]) -> list[Added]:
    """What the commits of `revs` add, per commit and file, less what the destination of a rewritten
    history already holds (GUARD_DEST_KNOWN and GUARD_DEST_KIN, as the other checks of a push read them).
    A merge adds the lines none of its parents had."""
    found = parse(run_git("log", "--root", "--cc", "--no-show-signature",
                          f"--format={COMMIT_MARK.decode()}%H", *PATCH, *revs, "--"))
    known = os.environ.get("GUARD_DEST_KNOWN")
    if not (known or os.environ.get("GUARD_DEST_KIN")):
        return found
    dest = dest_known_module()
    held = dest.held(Path(known) if known else None, dest.OBJECTS)
    kin = dest.read_kin() or {}
    out = []
    for added in found:
        if added.blob.decode("ascii", "replace") in held:
            continue
        original = kin.get(added.commit or "", set())
        out.append(kept_only(added, [line.rstrip(b"\r").decode("utf-8", "replace") not in original
                                     for line in added.lines]))
    return [added for added in out if added.lines]


def run_git(*args: str, sent: bytes | None = None) -> bytes:
    return subprocess.run([*GIT, *args], input=sent, capture_output=True, check=True, env=git_environment()).stdout


def start_git(*args: str) -> subprocess.Popen:
    """Put a question to git and go on: `answer_of` reads what it answers."""
    return subprocess.Popen([*GIT, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=git_environment())


def answer_of(asked: subprocess.Popen) -> bytes:
    """What a git `start_git` started answers; a git that failed raises, as `run_git` does."""
    output, complaint = asked.communicate()
    if asked.returncode != 0:
        raise subprocess.CalledProcessError(asked.returncode, asked.args, output, complaint)
    return output


def git_environment() -> dict[str, str]:
    """The environment git is asked in: replaced objects are not followed."""
    return {**os.environ, "GIT_NO_REPLACE_OBJECTS": "1"}


def dest_known_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("dest_known", DEST_KNOWN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def parse(patch: bytes) -> list[Added]:
    """The added lines of a `git diff` or `git log -p` output made with `PATCH`, combined diffs too."""
    out: list[Added] = []
    commit: str | None = None
    current: Added | None = None
    blob = b""
    signs = 0          # how many sign columns the hunk being read has; 0 outside a hunk
    number = 0
    for line in patch.split(b"\n"):
        if line.startswith(COMMIT_MARK):
            commit, current, signs = line[len(COMMIT_MARK):].decode("ascii", "replace"), None, 0
        elif line.startswith((b"diff --git ", b"diff --cc ", b"diff --combined ")):
            current, blob, signs = None, b"", 0
        elif line.startswith(b"@@"):
            signs = len(line) - len(line.lstrip(b"@")) - 1
            start = NEW_START.search(line)
            number = int(start.group(1)) if start else 1
        elif signs:
            columns = line[:signs]
            if not columns or columns.startswith(b"\\") or b"-" in columns:
                continue
            if current is not None:
                if columns == b"+" * signs:
                    current.numbers.append(number)
                    current.lines.append(line[signs:])
                if goes_on(line[signs:]):
                    current.continued.add(number)
            number += 1
        elif line.startswith(b"index ") and b".." in line:
            blob = (line.split(b"..", 1)[1].split() or [b""])[0]
        elif line.startswith(b"+++ "):
            name = line[4:].rstrip(b"\t")
            if name.startswith(b'"') and name.endswith(b'"'):
                name = name[1:-1]
            if name.startswith(b"b/"):
                current = Added(commit, name[2:].decode("utf-8", "replace"), blob, [], [], set())
                out.append(current)
    return [added for added in out if added.lines]
