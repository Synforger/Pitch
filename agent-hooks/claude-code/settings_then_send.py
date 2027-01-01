"""Whether a command line writes a file git reads its settings from ahead of its own commit or push.

The guard reads a repository's settings before the line runs, so what the same line writes there is not seen: what it
writes is not read at all, only that it writes ahead of the send. area-guard.py (written_settings_sent) asks, with
the writes and the git calls it has read of the line.

Judgement of the text and the words of a line: it reads no file and asks no one.
"""
from __future__ import annotations

import re
import shlex
from later import later_pattern

#: The subcommands that run the hooks a setting may take away.
SENDS = frozenset({"commit", "push"})
#: The keys `git config` writes that bring in a file of settings or rewrite where a push goes.
MOVING_CONFIG_KEY = re.compile(r"include\.path|includeif\..+\.path|url\..+\.(?:push)?insteadof", re.I)
#: A commit or a push as a line spells it.
SEND_TEXT = re.compile(r"\bgit\b[^\n;&|()]*?\s(?:push|commit)(?![\w-])")
#: What may run a command elsewhere than where its words stand: a function, a loop, a trap, and code handed to a
#: shell or read in from a file.
OUT_OF_ORDER = later_pattern(r"\(\)\s*[{(]|\b(?:function|for|while|until|select|trap|eval|source|bash|sh|zsh|xargs)\b"
                          r"|(?:^|[;&|\n]\s*)\.\s")


def with_new_folders(command: str, folders: dict[str, str]) -> str:
    """`command` with each use of a name of `folders` (name to the folder `mktemp -d` makes) written out as that
    folder, for a name the line sets once."""
    for name, folder in folders.items():
        if len(re.findall(rf"(?<![\w$]){name}=|\b(?:for|read)\s+(?:-\w+\s+)*{name}\b", command)) == 1:
            command = re.sub(rf"\$\{{{name}\}}|\${name}(?!\w)", lambda _: folder, command)
    return command


def ahead_of_last_send(command: str, sends: int) -> str | None:
    """The part of a line ahead of its last commit or push, where the line is read in the order it stands and spells
    each of its `sends`; None where the order cannot be told, so that all of it may run ahead of a send."""
    spelled = list(SEND_TEXT.finditer(command))
    if len(spelled) != sends or OUT_OF_ORDER.search(command):
        return None
    ahead = command[:spelled[-1].start()]
    try:
        shlex.split(ahead, comments=True)
    except ValueError:
        return None
    return ahead


def moving_key(words: list[str]) -> str:
    """The key a `git config` of these words (those after `config`) names that brings in settings or rewrites an
    address, when a value follows it; "" otherwise."""
    for at, word in enumerate(words):
        if MOVING_CONFIG_KEY.fullmatch(word):
            return word if len(words) > at + 1 else ""
    return ""
