"""One version of a repository, exported from git into a folder that is removed when the count is done.

Used by after_notices.py and by `new_stops.py`, which judges commands with the guard each folder holds, and by
new_stops_settings.py, which changes a line of such a folder.
"""
from __future__ import annotations

import subprocess
import tarfile
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


class VersionError(Exception):
    """A version that cannot be exported or changed; the message says which and why."""


def commit_of(repository: Path, version: str) -> str:
    """The commit a version (a commit, a branch or a tag) names in the repository."""
    done = subprocess.run(["git", "-C", str(repository), "rev-parse", "--verify", "--quiet", f"{version}^{{commit}}"],
                          capture_output=True, text=True)
    if done.returncode != 0:
        raise VersionError(f"{version} is no commit of {repository}")
    return done.stdout.strip()


@contextmanager
def exported_tree(repository: Path, version: str) -> Iterator[Path]:
    """The folder holding the version's files as `git archive` writes them; the folder is gone when the block ends."""
    commit = commit_of(repository, version)
    with tempfile.TemporaryDirectory(prefix="new-stops-") as folder:
        with subprocess.Popen(["git", "-C", str(repository), "archive", "--format=tar", commit], stdout=subprocess.PIPE) as archive:
            assert archive.stdout is not None
            with tarfile.open(fileobj=archive.stdout, mode="r|") as stream:
                stream.extractall(folder, filter="data")
        if archive.returncode != 0:
            raise VersionError(f"git archive of {version} failed")
        yield Path(folder)


def replace_line(tree: Path, relative: Path, line: str, replacement: str) -> None:
    """Put `replacement` in place of the one line of an exported file that is `line`. A version with no such line, or
    with more than one, is refused: a change that did not take would leave that version reading the machine's place."""
    try:
        lines = (tree / relative).read_text(encoding="utf-8").split("\n")
    except OSError:
        raise VersionError(f"a version has no {relative}: nothing is counted") from None
    if lines.count(line) != 1:
        raise VersionError(f"{relative} of a version has {lines.count(line)} lines `{line}`, not one: nothing is counted")
    lines[lines.index(line)] = replacement
    (tree / relative).write_text("\n".join(lines), encoding="utf-8")
