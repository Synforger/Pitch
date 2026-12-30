"""Whether a command line leaves the names of its programs meaning what they say.

area-guard.py takes a heredoc body that `cat` only prints as one word, and reads no line of it as code
(heredoc_bodies_as_words). That stands only on a line that cannot change what `cat` names: every command of it is
a program that only reads or a builtin that changes no name. Any other program may put another `cat` ahead on the
path, and any other builtin may give the name a new meaning, so such a line keeps the reading that takes the body
as code."""

from __future__ import annotations

import re

#: Programs that read the files their words name and run none of their words.
READERS = frozenset({"cat", "cut", "grep", "head", "ls", "tail", "wc"})
#: Builtins that change what no name means. `printf` is none: its `-v` sets a name, and a brace or a `$'…'` string
#: may spell that option.
HARMLESS = frozenset({":", "[", "cd", "echo", "false", "pwd", "test", "true"})
#: Keywords that stand before a command without being it, or close a compound command.
BEFORE_COMMAND = frozenset({"!", "{", "}", "do", "done", "elif", "else", "fi", "if", "then", "time", "until", "while"})
#: Text that sets a name while it reads like a value: arithmetic, a `${…}` that assigns or indexes, `{name}>`.
SETS_IN_PASSING = re.compile(r"\(\(|\$\[|\$\{[^}]*[=\[]|\{\w+\}[<>]")

#: One command of a split line, as area-guard.py's split_steps gives it: (words, redirections, here-string, the
#: operator that ends it).
Step = tuple[list[str], list[tuple[str, str]], str | None, str]


def keeps_names(line: str, steps: list[Step]) -> bool:
    """Whether every command of `line` (its heredoc bodies taken out, split into `steps`; no substitution on it) is
    one of READERS or HARMLESS, and nothing on the line sets a name in passing."""
    if SETS_IN_PASSING.search(line):
        return False
    commands = (_command(words) for words, _, _, _ in steps)
    return all(not command or command[0] in READERS | HARMLESS for command in commands)


def _command(words: list[str]) -> list[str]:
    """The words of a step from its command on, past the keywords that stand before it."""
    start = next((at for at, word in enumerate(words) if word not in BEFORE_COMMAND), len(words))
    return words[start:]
