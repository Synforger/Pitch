"""The git the guard itself runs while it judges a call or looks after one. The repository it asks may be anyone's, so
nothing its own settings name is run by the asking: its fsmonitor command, its filters, its diff programs, the
programs of its submodules, the hook a rewritten index runs and the transport of a lazy fetch.

Reads and writes: runs git. The entry guard, the look after a call and `github_host` call `run` for every git of
theirs; the git hooks and the scanners run where the operator or the agent typed git and keep their own.

Not kept out: a git older than 2.45 takes no word of GIT_NO_LAZY_FETCH.
"""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import subprocess

#: Held for every call: no lock of an index is taken (a command still running there would trip on it), no fsmonitor
#: command is run, no signature is checked (`log.showSignature` runs the repository's gpg.program), and `diff` does
#: not rewrite the index (a rewrite runs the post-index-change hook).
ALWAYS = ("--no-optional-locks", "-c", "core.fsmonitor=false", "-c", "log.showSignature=false",
          "-c", "diff.autoRefreshIndex=false")
#: The subcommands that read the contents of the work tree, so that a filter may run; those the guard runs.
READ_CONTENTS = frozenset({"status", "diff", "hash-object"})
#: What `status` and `diff` are told besides: a submodule is not entered (its own settings would apply there), so of
#: a submodule only a change of its commit is named; `diff` runs no program of the repository on what it shows.
SAFE_OPTIONS = {"status": ("--ignore-submodules=dirty",),
                "diff": ("--ignore-submodules=dirty", "--no-ext-diff", "--no-textconv")}
#: The keys of a filter that name a program.
PROGRAM_VARIABLES = frozenset({"clean", "smudge", "process"})
#: The scopes whose settings come from the repository itself.
OF_THE_REPOSITORY = frozenset({"local", "worktree"})

#: The filters set aside, by repository: read once for a judgement.
_set_aside: dict[str, dict[str, str]] = {}


def forget() -> None:
    """Drop what was read of the repositories: a process that judges more than one call asks this before each."""
    _set_aside.clear()


def run(words: Sequence[str], *, folder: str | os.PathLike | None = None, env: Mapping[str, str] | None = None,
        **options: object) -> subprocess.CompletedProcess:
    """`git <words>` as `subprocess.run` gives it with `options`, asked of the repository of `folder` (of `cwd` or the
    current folder for None). `words` are the subcommand and its words, `-c` settings of the call ahead of them.
    Where the repository's filters cannot be read, a call that would read contents is not made: the answer is the
    failed one of the reading."""
    import subprocess   # loaded where it is used: most calls of the guard ask git nothing
    told = list(words)
    command = 0
    while told[command:command + 1] == ["-c"]:
        command += 2
    subcommand = told[command] if command < len(told) else ""
    told[command + 1:command + 1] = SAFE_OPTIONS.get(subcommand, ())
    environment = {**(os.environ if env is None else env), "GIT_NO_LAZY_FETCH": "1"}
    head = ["git", *(() if folder is None else ("-C", str(folder))), *ALWAYS]
    if subcommand in READ_CONTENTS and "--no-filters" not in told:
        where = _repository(folder if folder is not None else options.get("cwd"))
        if where not in _set_aside and not _may_set_filters(where):
            _set_aside[where] = {}
        if where not in _set_aside:
            asked = subprocess.run([*head, "config", "--show-scope", "-z", "--get-regexp", r"^filter\."],
                                   env=environment, cwd=options.get("cwd"), timeout=options.get("timeout"),
                                   capture_output=True, stdin=subprocess.DEVNULL, check=False)
            # ends 1 where no filter is set
            if asked.returncode not in (0, 1):
                empty = "" if options.get("text") or options.get("encoding") else b""
                return subprocess.CompletedProcess(asked.args, asked.returncode, empty, empty)
            _set_aside[where] = _overrides(asked.stdout.decode(errors="surrogateescape"))
        environment = _with_settings(environment, _set_aside[where])
    return subprocess.run([*head, *told], env=environment, **options)


def _repository(folder: object) -> str:
    """The nearest folder at or above `folder` that holds a `.git`, else `folder` itself: what one reading of the
    filters stands for."""
    start = os.path.realpath(os.fspath(folder) if folder is not None else os.curdir)
    at = start
    while not os.path.lexists(os.path.join(at, ".git")):
        if (above := os.path.dirname(at)) == at:
            return start
        at = above
    return at


def _may_set_filters(top: str) -> bool:
    """Whether the settings of the repository at `top` may name a filter: a file of them holds the word, or includes
    another file. True where the files are not found or cannot be read, and git is asked then. Reading them here saves
    the git of the asking for the repositories that set none, which most do."""
    try:
        git_folder = common = os.path.join(top, ".git")
        if os.path.isfile(git_folder):
            # a linked work tree or a submodule: the file names the folder its settings are in
            with open(git_folder, errors="surrogateescape") as pointer:
                named = pointer.read().strip()
            if not named.startswith("gitdir:"):
                return True
            git_folder = common = os.path.join(top, named.removeprefix("gitdir:").strip())
            if os.path.isfile(shared := os.path.join(git_folder, "commondir")):
                with open(shared, errors="surrogateescape") as pointer:
                    common = os.path.join(git_folder, pointer.read().strip())
        files = [os.path.join(common, "config")]
        if os.path.lexists(own := os.path.join(git_folder, "config.worktree")):
            files.append(own)
        for file in files:
            with open(file, errors="replace") as settings:
                text = settings.read().lower()
            if "filter" in text or "include" in text:
                return True
    except OSError:
        return True
    return False


def _overrides(listing: str) -> dict[str, str]:
    """The settings that put the operator's own in the place of each filter program the repository names, from what
    `git config --show-scope -z` lists. A filter of the operator (git-lfs) so stays as it is. Only the keys the
    repository sets are written: git takes a `process` that is set, empty as well, ahead of `clean`."""
    theirs: dict[str, str] = {}
    named: dict[str, set[str]] = {}
    fields = listing.split("\0")
    for scope, entry in zip(fields[::2], fields[1::2]):
        key, _, value = entry.partition("\n")
        name, _, variable = key.removeprefix("filter.").rpartition(".")
        if scope not in OF_THE_REPOSITORY:
            theirs[key] = value
        elif name and variable in PROGRAM_VARIABLES:
            named.setdefault(name, set()).add(variable)
    settings: dict[str, str] = {}
    for name, variables in named.items():
        for variable in sorted(variables):
            settings[f"filter.{name}.{variable}"] = theirs.get(f"filter.{name}.{variable}", "")
        settings[f"filter.{name}.required"] = theirs.get(f"filter.{name}.required", "false")
    return settings


def _with_settings(environment: dict[str, str], settings: Mapping[str, str]) -> dict[str, str]:
    """`environment` with `settings` given to git through GIT_CONFIG_KEY_n: a filter's name may hold a `=`, which
    `-c` would cut the key at."""
    if not settings:
        return environment
    count = environment.get("GIT_CONFIG_COUNT", "")
    first = int(count) if count.isdigit() else 0
    added = dict(environment)
    for number, (key, value) in enumerate(settings.items(), first):
        added[f"GIT_CONFIG_KEY_{number}"] = key
        added[f"GIT_CONFIG_VALUE_{number}"] = value
    added["GIT_CONFIG_COUNT"] = str(first + len(settings))
    return added
