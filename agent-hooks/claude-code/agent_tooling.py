"""Whether code a command runs is a script an agent keeps among its tools, as that agent committed
it, for the entry guard (`area-guard.py`): such a script looks over where it is run, so neither the
walk its Python code makes of that folder (left_out) nor the relative names its shell code writes
(named_stretches) are counted as reads.

Such a script is a file under `<agents folder>/<agent>/.tooling/`, in the agent's own git
repository, or under `src/.tooling/` of the template those tools are handed out from
(`tools/agent-template` beside the agents' folder, or a worktree of it in
`tools/agent-template.worktrees/`), and the code is what the repository's HEAD holds for it. A file
changed since, one the repository does not hold, code that is more than the file (a command that
writes to it before running it) and a run that gives the script a variable that changes what it does
(`BASH_ENV=… bash test.sh`, given_variables) are none.
"""

from __future__ import annotations

import functools
import os
from pathlib import Path

import given_variables

#: The folder of an agent's own tools, under the agent's folder.
TOOLS = ".tooling"
#: The repository of the agents' template, beside the agents' folder, and where the tools it hands them lie in it.
TEMPLATE = "agent-template"
TEMPLATE_TOOLS = ("src", TOOLS)
#: How long git is waited for: reading one blob of a local repository.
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
    """The checkout of the template (the clone or a worktree of it) a file of the tools it hands the agents lies in,
    or None for any other file."""
    if agents is None:
        return None
    tools = agents.resolve().parent / "tools"
    try:
        parts = file.resolve().relative_to(tools).parts
    except (OSError, ValueError):
        return None
    depth = 1 if parts[:1] == (TEMPLATE,) else 2 if parts[:1] == (f"{TEMPLATE}.worktrees",) else 0
    if not depth or parts[depth:depth + len(TEMPLATE_TOOLS)] != TEMPLATE_TOOLS:
        return None
    checkout = tools.joinpath(*parts[:depth])
    return checkout if (checkout / ".git").exists() else None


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
    """Whether `code`, read from `file`, is what the HEAD of `repository` holds for it."""
    if repository is None:
        return False
    import subprocess   # loaded where it is used: most calls ask git nothing
    try:
        # What git is told of another repository through the environment is left out.
        environment = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
        blob = subprocess.run(["git", "-C", str(repository), "cat-file", "blob",
                               f"HEAD:{file.resolve().relative_to(repository).as_posix()}"],
                              capture_output=True, env=environment, timeout=GIT_SECONDS)
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    return blob.returncode == 0 and blob.stdout.decode("utf-8", "replace") == code
