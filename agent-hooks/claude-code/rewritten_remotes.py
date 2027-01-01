"""Which settings of a remote a git call writes, and whether a later push of the same line goes by them.

The guard reads where a remote leads before a line runs. area-guard.py (rewritten_pushes) asks, for each git call of a
line, what it writes of where a push goes, and judges the push there as well as where the remote led before.

Judgement of the words of a git call: it reads no file and asks no one.
"""
from __future__ import annotations

import re

#: The keys `git config` writes that move where a push goes (`url.*.insteadOf` is held by settings_then_send.py).
PUSH_KEY = re.compile(r"remote\.(?:.+\.(?:push)?url|pushdefault)|branch\..+\.(?:push)?remote", re.I)
#: The keys of one remote's addresses, its name as the group.
ADDRESS_KEY = re.compile(r"remote\.(.+)\.(?:push)?url", re.I)
#: The options of `git remote add` that take the next word as their value.
ADD_VALUED = frozenset({"-t", "--track", "-m", "--master"})
#: What makes `git config` read, take away, or write another file than the ones git reads.
NOT_WRITTEN = frozenset({"--get", "--get-all", "--get-regexp", "--list", "-l", "--unset", "--unset-all", "--file", "-f",
                         "--remove-section", "--rename-section"})


def written(sub: str, words: list[str]) -> list[tuple[str, str]]:
    """The (key, value) a `git <sub>` of these words writes that moves where a push goes."""
    if sub == "remote":
        return _of_remote(words)
    if sub != "config" or NOT_WRITTEN & set(words):
        return []
    for at, word in enumerate(words[:-1]):
        if PUSH_KEY.fullmatch(word):
            return [(word, words[at + 1])]
    return []


def concerns(key: str, named: str | None) -> bool:
    """Whether a push that names the repository `named` (None: none) may go by `key`: the address of another remote
    than the one named does not."""
    found = ADDRESS_KEY.fullmatch(key)
    return found is None or not named or any(mark in named or mark in found.group(1) for mark in "$`") \
        or found.group(1) == named


def _of_remote(words: list[str]) -> list[tuple[str, str]]:
    operands: list[str] = []
    options: set[str] = set()
    takes_next = False
    for word in words:
        if takes_next:
            takes_next = False
        elif word in ADD_VALUED:
            takes_next = True
        elif word.startswith("-"):
            options.add(word)
        else:
            operands.append(word)
    if len(operands) < 3 or "--delete" in options:
        return []
    verb, name, address = operands[:3]
    if verb == "add":
        return [(f"remote.{name}.url", address)]
    if verb == "set-url":
        return [(f"remote.{name}.{'pushurl' if '--push' in options else 'url'}", address)]
    return []
