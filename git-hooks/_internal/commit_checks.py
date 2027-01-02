#!/usr/bin/env python3
"""The checks of a commit, run as one program: git-hooks/pre-commit hands over to it once the repository's own
hook has run and the repository's kind is told.

    commit_checks.py <a file holding the repository's kind> <status of the repository's hook>
                     <a file of the allowed committer addresses, a line each> <top of the work tree>

In order, the first that refuses ending the run: the tab's own files (staged_places.py), the files left outside
(left_outside.py), a secret key in the added lines (scanners/secrets/secret-scan.py), then by the repository's
kind the private documents (scanners/corpus/corpus-scan.py) or the committer and the word list
(scanners/words/anon-scan.sh). A staged content the word scan found nothing in, in this version of the scan and
the list, is not read again (agent-hooks/claude-code/looked_files.py). Exit 0: the commit goes on.
"""

from __future__ import annotations

import atexit
import functools
import io
import os
import runpy
import subprocess
import sys
from collections.abc import Callable
from contextlib import redirect_stdout
from pathlib import Path

GUARD = Path(__file__).resolve().parents[2]
HOOKS = GUARD / "agent-hooks/claude-code"
sys.path[:0] = [str(Path(__file__).resolve().parent), str(HOOKS), str(GUARD / "_common")]
from clean_contents import CleanContents, Staged  # noqa: E402

GIT = ("git", "-c", "core.quotepath=off")
#: What the hook's dispatcher::detect_repo_kind answers.
KINDS = ("exempt", "corpus", "enforced", "synforger", "no-remote", "other")
#: The kinds of a repository whose commits must carry one of the allowed addresses.
ENFORCED = ("synforger", "no-remote", "enforced")
#: The mode git gives a submodule, which has no blob to read.
GITLINK = b"160000"
#: The statuses of the changes that bring a content into the commit.
BRINGING = (b"A", b"C", b"M", b"R", b"T")


def git(*args: str) -> bytes:
    return subprocess.run([*GIT, *args], capture_output=True, check=True).stdout


@functools.cache
def asked_settings() -> subprocess.Popen:
    """The one git asked for the settings the checks go by, started at the first call: a hook makes that call
    ahead of its other checks, so that git answers while they run."""
    return subprocess.Popen(["git", "config", "-z", "--get-regexp", r"^(user\.email|guard\.wordlist)$"],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)


@functools.cache
def asked_replaced() -> subprocess.Popen:
    """The git asked for the replaced objects, started at the first call, as `asked_settings` is."""
    return CleanContents.ask_replaced()


@functools.cache
def settings() -> dict[str, str]:
    """The settings of git the checks go by, as they were written, the last of each. Where git cannot say them
    the commit is refused: read as unset, the repository's own word list would give way to another."""
    run = asked_settings()
    output, complaint = run.communicate()
    if run.returncode not in (0, 1):    # 1: none of them is set
        raise SystemExit(f"[guard] git config ended with {run.returncode}, so which word list and committer hold "
                         f"here is not known, and the commit is refused: {os.fsdecode(complaint).strip()}")
    said = os.fsdecode(output)
    return dict(entry.partition("\n")[::2] for entry in said.split("\0") if entry)


def repository_kind(answered_into: str) -> str:
    """The kind of the repository, read from the pipe the hook's shell answers it into while this program starts.
    Where the shell told none, the run ends refused: no kind is not a kind with fewer checks."""
    kind = Path(answered_into).read_text(errors="surrogateescape").rstrip("\n")
    if kind not in KINDS:
        raise SystemExit(f"[guard] the kind of this repository could not be told ({kind!r}), so the commit is refused")
    return kind


def top_of_work_tree(given: str) -> str:
    """The top of the work tree as the hook gave it; where it gave none, asked of git, which fails where there is
    no telling."""
    return given or os.fsdecode(git("rev-parse", "--show-toplevel")).rstrip("\n")


def staged_changes() -> list[Staged]:
    fields = git("diff", "--cached", "--raw", "-z", "--no-renames", "--no-abbrev").split(b"\0")
    changes = []
    for head, name in zip(fields[0::2], fields[1::2]):
        _, mode, _, blob, status = head.split()
        changes.append(Staged(os.fsdecode(name), mode, blob.decode("ascii"), status))
    return changes


def run_script(path: Path, arguments: list[str]) -> object:
    """Run a script of the guard in this interpreter, as `python3 <path> <arguments>` would, and return what it
    exits with: a program of its own would cost a start."""
    before = sys.argv
    sys.argv = [str(path), *arguments]
    try:
        runpy.run_path(str(path), run_name="__main__")
    except SystemExit as ended:
        return ended.code
    finally:
        sys.argv = before
    return 0


def held_elsewhere(changes: list[Staged], top: str) -> bool:
    """Whether a staged path is another tab's to commit, told on stderr."""
    if not os.environ.get("GUARD_WORK_FOLDER"):
        return False
    import staged_places
    before = sys.stdin
    sys.stdin = io.StringIO("".join(f"{change.name}\0" for change in changes))
    try:
        return staged_places.main([top_of_work_tree(top)]) != 0
    finally:
        sys.stdin = before


def left_outside(names: list[str]) -> bool:
    """Whether a staged file may not be committed: a session that had read another boundary left it outside."""
    script = HOOKS / "left_outside.py"
    if not script.is_file():
        return False
    ended = run_script(script, ["--before-commit", *names])
    if isinstance(ended, str):
        print(ended, file=sys.stderr)
    return ended not in (0, None)


def key_scan() -> Callable[..., int]:
    """`looked_through` of the key scan (scanners/secrets/secret-scan.py), loaded into this interpreter."""
    script = runpy.run_path(str(GUARD / "scanners/secrets/secret-scan.py"), run_name="secret_scan")
    return script["looked_through"]


def adds_a_key() -> bool:
    """Whether the lines the commit adds hold a secret key. A scan that could not look lets the commit through
    (said on stderr): it stays on this machine, and the push is what stops then."""
    sys.stdout.flush()
    with redirect_stdout(sys.stderr):
        ended = key_scan()(staged=True, fingerprints=True)
    return ended not in (0, 2)


def carries_documents(top: str) -> bool:
    """Whether the lines the commit adds hold text of the private documents the repository lies outside of."""
    corpus = GUARD / "scanners/corpus/corpus-scan.py"
    if not corpus.is_file():
        print("[pre-commit] corpus-scan.py could not be resolved — re-run install.sh from a healthy checkout",
              file=sys.stderr)
        return True
    added = git("diff", "--cached", "-U0", "--no-color", "--no-ext-diff", "--no-prefix", "--diff-filter=ACMRT")
    if not added:
        return False
    import tempfile     # loaded where it is used, here and in holds_a_word: most commits make no file

    import run_compiled
    with tempfile.NamedTemporaryFile(prefix="guard-added.") as diff:
        diff.write(added)
        diff.flush()
        # in this interpreter, compiled once as a push runs it: a python of its own costs a save its start
        sys.stdout.flush()
        ended = run_compiled.ran_here(str(corpus), ["--diff", diff.name, "--repo", top_of_work_tree(top), "--commit"])
    if isinstance(ended, str):
        print(ended, file=sys.stderr)
    return ended not in (0, None)


def wrong_committer(allowed: list[str]) -> bool:
    address = settings().get("user.email", "").rstrip("\n")
    if address in allowed:
        return False
    print("[pre-commit] identity mismatch on an enforced repo.\n"
          f"             user.email = {address or '<unset>'}\n"
          "             allowed:\n" + "".join(f"               {one}\n" for one in allowed)
          + "             Fix: git config user.email <one of the above>", file=sys.stderr)
    return True


def mirror(changes: list[Staged], folder: Path) -> tuple[list[str], list[tuple[Staged, bytes]]]:
    """Write each staged content under `folder` at its path, and return the files and what each holds. The staged
    contents are scanned, not the files of the work tree: the two differ once a file is edited after `git add`."""
    renamed = Path(f"{folder}.renamed")
    paths, read, apart = [], [], 0
    for change in changes:
        flat = change.name.replace("\n", "_")        # the scanner takes one name a line
        copy = folder / flat
        # Two names of the index may be one name here (the newline replaced, or a file system that takes `A` for
        # `a`): no copy is written over another.
        try:
            if copy.exists():
                raise FileExistsError(copy)
            copy.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            apart += 1
            copy = renamed / str(apart) / flat
            copy.parent.mkdir(parents=True)
        shown = subprocess.run(["git", "show", f":0:{change.name}"], capture_output=True)
        if shown.returncode != 0:
            # Anything that cannot be read is not let through unread.
            raise SystemExit(f"[pre-commit] the staged content of {change.name} could not be read, so it was not "
                             f"scanned")
        copy.write_bytes(shown.stdout)
        paths.append(str(copy))
        read.append((change, shown.stdout))
    return paths, read


def holds_a_word(changes: list[Staged]) -> bool:
    """Whether a staged content holds a word of the list, told by the scanner."""
    clean = CleanContents(listed=settings().get("guard.wordlist", "").rstrip("\n"), replaced=asked_replaced())
    unread = [change for change in changes if not clean.holds(change)]
    if not unread:
        print("anon-scan: clean")
        return False
    import tempfile
    with tempfile.TemporaryDirectory(prefix="guard-staged.") as temporary:
        folder = Path(temporary) / "staged"
        folder.mkdir()
        paths, read = mirror(unread, folder)
        environment = {**os.environ, "ANON_SCAN_PATHS": "\n".join(paths)}
        if clean.looked is not None:
            environment["ANON_WORDS_FILE"] = clean.table   # the list the results are kept under
        sys.stdout.flush()
        if subprocess.run(["bash", str(GUARD / "scanners/words/anon-scan.sh")], env=environment).returncode != 0:
            print(f"[pre-commit] the leak is in the STAGED content (paths above mirror the repo layout under "
                  f"{folder})", file=sys.stderr)
            return True
        # a copy taken away under the scan was not read, though the scan passes over it
        if all(os.path.isfile(path) for path in paths):
            clean.add(read)
    return False


def leave(status: int) -> None:
    """End a hook's program here. Taking the interpreter apart costs every commit some milliseconds, and by now
    nothing is left for it: what was registered to run at the end is run, and what was printed is written out."""
    atexit._run_exitfuncs()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(status)


def main(argv: list[str]) -> int:
    kind, local_status, allowed_from, top = repository_kind(argv[0]), int(argv[1]), argv[2], argv[3]
    if kind not in ("exempt", "corpus"):
        asked_settings()
        asked_replaced()
    changes = staged_changes()
    # It runs before the `exempt` exit: an exempt repository skips the scans, not the tabs' folders.
    if held_elsewhere(changes, top):
        return 1
    brought = [change for change in changes if change.status in BRINGING]
    # Two checks hold every repository, `exempt` and `corpus` too: no scope makes them safe to publish.
    if brought:
        if left_outside([change.name for change in brought]):
            return 1
        if adds_a_key():
            print("[pre-commit] the staged changes add what looks like a secret key (file:line above; the value "
                  "is not shown)", file=sys.stderr)
            return 1
    # `exempt` is the only hard skip (an explicit opt-out). Every other repository, `other` too, gets the word
    # scan by default: a personal identifier leaking is a concern wherever the repository points.
    if kind == "exempt":
        return local_status
    # `corpus`: only the private-document scan, over the lines this commit adds. GUARD_CORPUS_SKIP=1 is the
    # audited escape hatch.
    if kind == "corpus":
        if os.environ.get("GUARD_CORPUS_SKIP") == "1":
            return local_status
        return 1 if carries_documents(top) else local_status
    if kind in ENFORCED and wrong_committer(Path(allowed_from).read_text(errors="surrogateescape").splitlines()):
        return 1
    if not (GUARD / "scanners/words/anon-scan.sh").is_file():
        print("[pre-commit] anon-scan.sh could not be resolved.\n"
              "             It is looked up in the guard-dispatcher checkout's scanners/\n"
              "             directory, and it is not there — the guard checkout is likely\n"
              "             missing or moved. Re-run guard-dispatcher's install.sh from a\n"
              "             healthy checkout.", file=sys.stderr)
        return 1
    # A submodule's commit is no file: with no file named, anon-scan would read the whole tree.
    files = [change for change in brought if change.mode != GITLINK]
    if files and holds_a_word(files):
        return 1
    return local_status


if __name__ == "__main__":
    leave(main(sys.argv[1:]))
