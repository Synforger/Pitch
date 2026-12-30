"""Whether a command line runs the body of a heredoc it feeds to a program that does not run it itself
(`cat <<E | grep -v x | bash`), and as what code. area-guard.py (read_heredocs) asks it, and reads such a body as
the code of a shell. Nothing here touches a file.

A body runs where
- what it is fed to prints into a command that runs its input (a shell, `at`, `ssh` with no command of its own),
  however many commands, groups and functions stand between, or is handed to one as a word (`eval`);
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Sequence

import code_options
import line_flow
import makefile_recipes
from calls import languages, program_runs
from programs import registry
from shell_commands import program_of

#: The word that stands where the heredoc of this number opened.
MARK = "__GUARD_HEREDOC_{}__"
MARKED = re.compile(r"__GUARD_HEREDOC_(\d+)__")
#: The names a program reads its own standard input by.
STDIN_FILES = frozenset({"/dev/stdin", "/dev/fd/0", "-"})
#: A string in quotes, in a file of settings that hands its strings to a shell.
QUOTED_STRING = re.compile(r"\"((?:[^\"\\]|\\.)*)\"|'([^']*)'")

Runner = Callable[[list[str]], str]


def shells() -> frozenset[str]:
    return registry.names_with("code", shell_option="-c")


def input_runner(words: list[str], stdin_runner: Runner, depth: int = 0) -> str:
    """How the body is read where a command runs its standard input as commands ("flow", or "crontab" for the
    lines of a crontab), or "" where it does not. `stdin_runner` tells the programs that do though they are not
    named a shell."""
    program = program_of(list(words))[0]
    if not program:
        return ""
    name, args = os.path.basename(program[0]), program[1:]
    if name in registry.names_with("runs_rest", container=True):
        return ""
    # asked ahead of the shell: `xargs sh -c` runs what it is fed, though the shell is handed a `-c` string
    if found := stdin_runner(words):
        return "crontab" if found == "crontab" else "flow"
    if name in shells():
        return "flow" if _shell_runs_input(name, program, stdin_runner, depth) else ""
    if name == "ssh":
        valued = registry.words_of("ssh", "sends", "options_with_value")
        at = 0
        while at < len(args) and args[at].startswith("-"):
            at += 2 if args[at] in valued else 1
        remote = " ".join(args[at + 1:])
        return "flow" if not remote or _line_runs_input(remote, stdin_runner, depth + 1) else ""
    if name in makefile_recipes.programs():
        return "recipes" if STDIN_FILES.intersection(makefile_recipes.named_files(program)) else ""
    if name == "tmux" and args[:1] and args[0] in ("source", "source-file"):
        return "strings" if STDIN_FILES.intersection(args[1:]) else ""
    if name == "parallel":
        return "flow" if all(word.startswith("-") for word in args) else ""
    return ""


def _shell_runs_input(name: str, program: list[str], stdin_runner: Runner, depth: int) -> bool:
    if found := program_runs.run_of(list(program), "", None):
        return found[1] in STDIN_FILES
    return any(_line_runs_input(code, stdin_runner, depth + 1) for code in code_options.first_code(name, program[1:]))


def _line_runs_input(code: str, stdin_runner: Runner, depth: int) -> bool:
    """Whether a command line handed to a shell runs what that shell is fed."""
    if depth > line_flow.NESTED:
        return True
    try:
        line = line_flow.read(code)
    except ValueError:
        return True
    return any(node.name == "eval" or input_runner(node.words, stdin_runner, depth)
               for node in line_flow.every_node(line) if not isinstance(node, line_flow.Group))


def runs_handed(node: line_flow.Node, word: str) -> bool:
    """Whether a command runs what a substitution in its `word` prints."""
    program = node.program
    if not program or program[0] == word:
        return True
    name = node.name
    if name in ("eval", "source", "."):
        return True
    return name in shells() and ("-c" in program or word.startswith("<("))


def how_run(line: str, stdin_runner: Runner) -> dict[int, str]:
    """For each mark of `line` whose body the line runs, how the body is read ("flow", "crontab", "recipes",
    "scripts", "strings"). `line` is the command line with a mark where each heredoc opened and no bodies. A line
    the shell could not split gives none."""
    try:
        whole = line_flow.read(line)
    except ValueError:
        return {}
    nodes = list(line_flow.every_node(whole))
    found: dict[int, str] = {}
    for start in nodes:
        for word in [*start.words, *(target for _, target in start.redirects)]:
            if not (mark := MARKED.fullmatch(word)):
                continue
            flow = line_flow.Flow(whole, start)
            # What `ssh` is fed directly is read as lines of the other machine by the readers of a command handed
            # on; only what reaches it through another command is added here.
            how = next((how for node in flow.receivers if not (node is start and node.name == "ssh")
                        if (how := input_runner([w for w in node.words if not MARKED.fullmatch(w)], stdin_runner))), "")
            if not how and any(runs_handed(node, held) for node, held in flow.handed):
                how = "flow"
            if how:
                found[int(mark.group(1))] = how
    return found


def runs_other_language(body: str) -> bool:
    """Whether a body's `#!` line names the interpreter of another language: it is no code of a shell."""
    if not body.startswith("#!"):
        return False
    words = body[2:].split("\n", 1)[0].split()
    if words and os.path.basename(words[0]) == "env":
        words = [word for word in words[1:] if not word.startswith("-")]
    return bool(words) and languages.language_of(words[0]) not in (None, "shell")


def code_of(how: str, body: str) -> str:
    """The command lines of a body that is read as `how` says."""
    if how == "recipes":
        return makefile_recipes.recipe_script(body)
    if how == "strings":
        strings = [double.replace('\\"', '"') or single for double, single in QUOTED_STRING.findall(body)]
        return "\n".join([body, *strings])
    return body
