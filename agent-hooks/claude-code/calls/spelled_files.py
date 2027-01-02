"""The files a run file's name may stand for where a script writes it and does not settle it: those the judged line,
and the shell scripts it names itself, spell and that fit what is left of the name. Asked by calls.call_reading.

A script may set the folder of a run file in more ways than can be followed through (`declare`, `local`, twice,
`${1:-…}`, `for`, `case`). Every such folder stands written somewhere, so each file that fits is read beside what is
read as before: reading more can refuse more and never lets anything by.

Only what may be new is guessed from: a name written in a script the line names that no branch of its origin holds as
it is (the line git-hooks draws for a repository's own hook) and that is no script of an agent's tools as the agent
committed it (agent_tooling.is_committed_by_agent: an agent's repository may have no origin). A name that only the
typed line or a file read after those writes is not guessed at.

A guessed file is read only where a branch of its origin does not hold it as it is, and where it does not write the
name itself: read, it would be guessed for the same name again, each time for every file that fits.
"""

from __future__ import annotations

import functools
import glob
import os
import re
from pathlib import Path

import agent_tooling
import cdpath
import destination_words
import guard_places
import judging_git
from later import later_pattern

#: A stretch of text that may spell a file or a folder, a pattern of them included.
SPELLS = re.compile(r"[\w@%+,./~*?\[\]-]+")
#: What the shell fills into a name: a substitution or a variable.
FILLED = later_pattern(r"\$\([^()]*\)|`[^`]*`|\$\{[^}]*\}|\$\w+|\$[@*#?$!-]")
#: The endings of the files of code each kind of program runs; a kind not listed here runs any of them.
ENDINGS = {"python": (".py",), "shell": (".sh", ".bash"), "node": (".js", ".mjs", ".cjs", ".ts")}
CODE_ENDINGS = tuple(ending for endings in ENDINGS.values() for ending in endings)
#: The most files one name is read as, and the largest script whose spellings are looked at.
MOST_FILES = 16
SCRIPT_BYTES = 200_000
#: The longest a question to git about a script may take.
GIT_SECONDS = 5


def fitting(name: str, kind: str, here: str) -> list[str]:
    """The paths of the files that are there that `name`, used from `here`, may stand for; none for a name with
    nothing the shell fills in. `kind` is what runs the file (`python`, `shell`, ...)."""
    if "$" not in name and "`" not in name:
        return []
    # a word handed on to a script keeps the quotes it was written into it with
    return list(_fitting(name.replace("'", ""), kind, here, cdpath.judged_line()))


@functools.lru_cache(maxsize=None)
def _fitting(name: str, kind: str, here: str, line: str) -> tuple[str, ...]:
    scripts = _scripts(line, here)
    if not any(_unquoted(name) in _unquoted(text) for text in scripts):
        return ()
    texts = [line, *scripts]
    # a name one of them settles is that name, there or not: nothing else is guessed for it
    for text in texts:
        if not FILLED.search(settled := destination_words.with_here(name, text)):
            path = os.path.join(here, os.path.expanduser(settled))
            return (os.path.realpath(path),) if os.path.isfile(path) else ()
    tail = FILLED.split(name)[-1]
    words = _spelled(texts)
    if "/" in tail and (rest := tail.partition("/")[2]):     # `"$D/lib/x.py"`: `lib/x.py` under a spelled folder
        folders = [here, *(path for word in words if os.path.isdir(path := os.path.join(here, word)))]
        found = (os.path.join(folder, rest) for folder in folders)
    else:       # the whole name is filled in, or all but its ending: any spelled file of the kind
        endings = ENDINGS.get(kind, CODE_ENDINGS)
        found = (path for word in words for path in _named(os.path.join(here, word))
                 if path.endswith(endings) and path.endswith(tail))
    out: dict[str, None] = {}
    for path in found:
        if os.path.isfile(path) and not _writes(path, name) and not _on_origin(os.path.realpath(path)):
            out.setdefault(os.path.realpath(path))
            if len(out) == MOST_FILES:
                break
    return tuple(out)


def _writes(path: str, name: str) -> bool:
    """Whether the file writes `name`."""
    if os.path.getsize(path) > SCRIPT_BYTES:
        return False
    with open(path, errors="replace") as held:
        return _unquoted(name) in _unquoted(held.read())


def _unquoted(text: str) -> str:
    """`text` without its quote marks: `"$D"/x.py` writes the name `$D/x.py`."""
    return text.replace("'", "").replace('"', "")


def _scripts(line: str, here: str) -> list[str]:
    """The texts of the shell scripts the line names that may be new (the module's docstring)."""
    out = []
    for word in dict.fromkeys(SPELLS.findall(line)):
        path = os.path.join(here, os.path.expanduser(word.lstrip("-")))
        if path.endswith(ENDINGS["shell"]) and os.path.isfile(path) and os.path.getsize(path) <= SCRIPT_BYTES \
                and not _on_origin(os.path.realpath(path)):
            with open(path, errors="replace") as script:
                text = script.read()
            if not agent_tooling.is_committed_by_agent(Path(path), text, guard_places.agents_folder()):
                out.append(text)
    return out


@functools.lru_cache(maxsize=None)
def _on_origin(path: str) -> bool:
    """Whether a branch of the origin of the repository the file stands in holds it as it is, at its path. What cannot
    be told (no repository, no origin, a git that does not answer) is no."""
    import subprocess   # loaded where it is used: most calls guess no file
    # what git is told of another repository through the environment is left out
    environment = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}

    def git(folder: str, *words: str, stdin: str | None = None) -> str:
        return judging_git.run(words, folder=folder, input=stdin, capture_output=True, text=True, check=True,
                               env=environment, timeout=GIT_SECONDS).stdout.strip()

    try:
        top = git(os.path.dirname(path), "rev-parse", "--show-toplevel")
        name = os.path.relpath(path, os.path.realpath(top))
        branches = git(top, "for-each-ref", f"--format=%(refname):{name}", "refs/remotes/origin/")
        if not branches:
            return False
        held = git(top, "cat-file", "--batch-check=%(objectname)", stdin=branches + "\n").split("\n")
        # --no-filters: the bytes that run are counted
        return git(top, "hash-object", "--no-filters", "--", path) in held
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def _spelled(texts: list[str]) -> list[str]:
    """Each stretch of the texts that may spell a file or a folder."""
    words = dict.fromkeys(os.path.expanduser(word.lstrip("-")) for text in texts for word in SPELLS.findall(text))
    words.pop("", None)
    return list(words)


def _named(path: str) -> list[str]:
    """The paths a spelled word names: itself, or what its pattern matches now."""
    return sorted(glob.glob(path)) if any(mark in path for mark in "*?[") else [path]
