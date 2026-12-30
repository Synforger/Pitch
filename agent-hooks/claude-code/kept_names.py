"""Whether a command line leaves the names of its programs meaning what they say.

area-guard.py takes a heredoc body that `cat` only prints as one word, and reads no line of it as code
(heredoc_bodies_as_words). That stands only on a line that cannot change what `cat` names. What such a line may
hold is listed here; a line that holds anything else keeps the reading that takes the body as code."""

from __future__ import annotations

import re

#: The builtins and keywords of bash and of zsh: a command of one of these names runs inside the shell.
SHELL_WORDS = frozenset("""
    - . : [ [[ alias always autoload bg bind bindkey break builtin bye caller case cd chdir command compadd comparguments
    compcall compctl compdescribe compfiles compgen compgroups complete compopt compquote compset comptags comptry
    compvalues continue coproc declare dirs disable disown echo echotc echoti emulate enable end eval exec exit export
    false fc fg float foreach function functions getln getopts hash help history integer jobs kill let limit local log
    logout mapfile nocorrect noglob popd print printf pushd pushln pwd r read readarray readonly rehash repeat return
    sched select set setopt shift shopt source suspend test times trap true ttyctl type typeset ulimit umask unalias
    unfunction unhash unlimit unset unsetopt vared wait whence where which zcompile zformat zle zmodload zparseopts
    zregexparse zstyle
""".split())
#: Those of SHELL_WORDS that change what no name means (`printf` only without `-v`).
HARMLESS = frozenset({":", "[", "cd", "echo", "false", "printf", "pwd", "test", "true"})
#: Keywords that stand before a command without being it, or close a compound command.
BEFORE_COMMAND = frozenset({"!", "{", "}", "do", "done", "elif", "else", "fi", "if", "then", "time", "until", "while"})
ASSIGNMENT = re.compile(r"[A-Za-z_]\w*(?:\[[^\]]*\])?\+?=.*", re.S)
#: The name of a program as it is written: no variable, substitution, pattern or option stands for it.
PROGRAM_NAME = re.compile(r"[\w./][\w./+-]*")
#: Text that sets a name while it reads like a value: arithmetic, a `${…}` that assigns or indexes, `{name}>`.
SETS_IN_PASSING = re.compile(r"\(\(|\$\[|\$\{[^}]*[=\[]|\{\w+\}[<>]")

#: One command of a split line, as area-guard.py's split_steps gives it: (words, redirections, here-string, the
#: operator that ends it).
Step = tuple[list[str], list[tuple[str, str]], str | None, str]


def keeps_names(line: str, steps: list[Step]) -> bool:
    """Whether every command of `line` (its heredoc bodies taken out, split into `steps`; no substitution on it)
    leaves every name as it is: a program named as written, which runs in a process of its own, or one of HARMLESS.
    An assignment, the definition of a function, any other builtin and a command whose name is put together do
    not."""
    if SETS_IN_PASSING.search(line):
        return False
    return all(_keeps(words, ended_by) for words, _, _, ended_by in steps)


def only_cat_is_fed(steps: list[Step]) -> bool:
    """Whether every command of `steps` that a heredoc feeds is `cat` itself, no program in front of it: one in
    front of it may send what `cat` prints elsewhere (`script <file> cat`)."""
    fed = [_command(words) for words, redirects, _, _ in steps if any(how == "<<" for how, _ in redirects)]
    return bool(fed) and all(command[:1] == ["cat"] for command in fed)


def _command(words: list[str]) -> list[str]:
    """The words of a step from its command on, past the keywords that stand before it."""
    start = next((at for at, word in enumerate(words) if word not in BEFORE_COMMAND), len(words))
    return words[start:]


def _keeps(words: list[str], ended_by: str) -> bool:
    """Whether the command of one step leaves every name as it is."""
    command = _command(words)
    if not command:
        return True
    name = command[0]
    if ASSIGNMENT.fullmatch(name):
        return False
    if name == "for":       # its words are values; its variable must not be the path programs are found by
        return command[1:2] not in (["PATH"], ["path"])
    if ended_by.startswith("("):
        return False        # `name ()`: the definition of a function
    if name in SHELL_WORDS:
        return name in HARMLESS and not (name == "printf" and any(word.startswith("-v") for word in command[1:]))
    return PROGRAM_NAME.fullmatch(name) is not None
