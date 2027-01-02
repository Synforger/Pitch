"""Whether code a command runs is a script an agent keeps among its tools, as that agent committed
it, for the entry guard (`area-guard.py`): such a script looks over where it is run, so neither the
walk its Python code makes of that folder (left_out) nor the relative names its shell code writes
(named_stretches) are counted as reads.

Such a script is a file under `<agents folder>/<agent>/.tooling/`, in the agent's own git
repository, or under `src/.tooling/` of the template those tools are handed out from
(the clone at `tools/Keel`, or under its old name `tools/agent-template`, beside
the agents' folder), and the code is what the
repository's HEAD holds for it. A file changed since, one the repository does not hold, code that is
more than the file (a command that writes to it before running it) and a run that gives the script a
variable that changes what it does (`BASH_ENV=… bash test.sh`, given_variables) are none. Nor is one in
a worktree of the template: what the clone's HEAD holds was reviewed, a commit there was not.
"""

from __future__ import annotations

import functools
import os
from pathlib import Path

import given_variables
import judging_git

#: The folder of an agent's own tools, under the agent's folder.
TOOLS = ".tooling"
#: The repository of the agents' template, beside the agents' folder, and where the tools it hands them lie in it.
#: The names the clone goes by: one is the folder, and the other a link to it or not there.
TEMPLATE_NAMES = ("Keel", "agent-template")
TEMPLATE_TOOLS = ("src", TOOLS)
#: How long git is waited for: listing the tools of a local repository.
GIT_SECONDS = 5


def repository_of(file: Path, agents: Path | None) -> Path | None:
    """The folder of the agent's own repository (`<agents folder>/<agent>`) a file of its tools lies in, or None
    for a file that is not under `<agents folder>/<agent>/.tooling/` of an agent with a repository."""
    if agents is None:
        return None
    try:
        held = agents.resolve()
        parts = file.resolve().relative_to(held).parts
    except (OSError, ValueError):
        return None
    if len(parts) < 3 or parts[1] != TOOLS or not (held / parts[0] / ".git").exists():
        return None
    return held / parts[0]


def template_of(file: Path, agents: Path | None) -> Path | None:
    """The template's clone, where a file is one of the tools it hands the agents, or None for any other file."""
    if agents is None:
        return None
    try:
        tools = agents.resolve().parent / "tools"
        named = [tools / name for name in TEMPLATE_NAMES]
        # Two folders, one under each name, or a link that leads to neither name, leave which is the template untold.
        folders = {path.resolve() for path in named if path.exists()}
        if len(folders) != 1 or (clone := folders.pop()) not in named:
            return None
        inside = file.resolve().is_relative_to(clone.joinpath(*TEMPLATE_TOOLS))
    except OSError:
        return None
    return clone if inside and (clone / ".git").exists() else None


def is_committed_script(file: Path, code: str, agents: Path | None) -> bool:
    """Whether `code`, read from `file`, is a script of an agent's tools, or of the template's, as the HEAD of its
    repository holds it (see the module's docstring), run by the command line being judged with no variable given to
    it. `agents` is the folder of the agents' folders, None when there is none. What cannot be told is none."""
    return _held_at_head(file, code, repository_of(file, agents) or template_of(file, agents)) and runs_plainly()


def is_committed_by_agent(file: Path, code: str, agents: Path | None) -> bool:
    """is_committed_script for a script of an agent's own tools alone: what only the agent's own copy may do."""
    return _held_at_head(file, code, repository_of(file, agents)) and runs_plainly()


def runs_plainly() -> bool:
    """Whether the command line being judged gives what it runs no variable (given_variables). A call that judges
    no command line is none: what it runs cannot be told."""
    from calls import line   # loaded where it is used: calls loads this module
    judged = line.current()
    return judged is not None and not given_variables.gives_variables(judged.command)


@functools.lru_cache(maxsize=None)
def _held_at_head(file: Path, code: str, repository: Path | None) -> bool:
    """Whether `code`, read from `file`, is what the HEAD of `repository` holds for it. A file that is no valid UTF-8
    is none: its text is not what its bytes were."""
    if repository is None:
        return False
    try:
        held = _tools_at_head(repository).get(file.resolve().relative_to(repository).as_posix())
        return held is not None and held == _blob_name(code.encode(), len(held))
    except (OSError, ValueError):
        return False


def _blob_name(data: bytes, length: int) -> str:
    """The name git gives a file of this content, in a repository whose names are `length` digits long."""
    import hashlib   # loaded where it is used: most calls ask git nothing
    return hashlib.new("sha256" if length == 64 else "sha1", b"blob %d\0" % len(data) + data).hexdigest()


@functools.lru_cache(maxsize=None)
def _tools_at_head(repository: Path) -> dict[str, str]:
    """The name git gives each file of the tools at the HEAD of `repository`, by its path from there: asked once for
    all of them, since a script of the tools runs dozens more. Empty where git does not answer."""
    import subprocess   # loaded where it is used: most calls ask git nothing
    try:
        # What git is told of another repository through the environment is left out.
        environment = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
        listed = judging_git.run(["ls-tree", "-r", "-z", "HEAD", "--", TOOLS, "/".join(TEMPLATE_TOOLS)],
                                 folder=repository, capture_output=True, env=environment, timeout=GIT_SECONDS)
    except (OSError, subprocess.SubprocessError):
        return {}
    if listed.returncode != 0:
        return {}
    rows = (row.partition(b"\t") for row in listed.stdout.split(b"\0") if row)
    return {os.fsdecode(path): said.split()[2].decode() for said, _, path in rows if said.split()[1] == b"blob"}
