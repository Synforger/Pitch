"""The variables a command line has given a value written out, for certain, by the time one of its commands runs: what
a send says with them is read as if it were typed (`T=/srv/run; ssh h "python $T/recv.py"`). Asked by outgoing.py and
told_inputs.py.

What a send carries has to be known, not likely, so this reads the line in order and keeps a name only while nothing
could have left it with another value: an assignment that may not run (after `||`, inside an `if` or a loop, after
`&&` once that chain has ended) or that runs in a shell of its own (a pipe, `&`, a subshell) drops the name, as does a
command that is handed the bare name (`read T`). `eval`, `source`, a function or a `case` leave nothing told. A
variable the line does not set comes from outside it and is never told, HOME apart.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable

from shell_commands import ASSIGNMENT, ENDS, PIPES, RUNTIME, VARIABLE, Word, _tokens

#: What may set any name.
SETS_ANY = frozenset({"eval", "source", ".", "function", "case", "trap", "coproc"})
#: What opens a block whose commands may not run, or run more than once.
OPENS = frozenset({"if", "while", "until", "for", "select"})
REPEATS = OPENS - {"if"}
#: Words before the command of a step.
PASSED = frozenset({"then", "do", "else", "elif", "!", "time"})
GIVES = frozenset({"export", "readonly", "local", "declare", "typeset"})


def at(places: tuple[tuple[str, int], ...]) -> dict[str, str]:
    """The names told at the command that stands at `places` (Command.places), with their values: those of the line
    around it are told in a substitution too."""
    values = {"HOME": os.path.expanduser("~")}
    for line, start in places:
        values = before(_tokens(line), start, values)
    return values if places else {}


def before(tokens: list[tuple], start: int, given: dict[str, str]) -> dict[str, str]:
    """The names told at the command that begins at the token `start` of one line, `given` those told where the line
    begins."""
    reader = _Reader(given)
    for at in range(start):
        if not reader.take(tokens, at):
            return {}
    if reader.in_a_loop:                    # what stands after the command runs before it in the next round
        reader.drop_named(str(token[1]) for token in tokens[start:] if token[0] in ("word", "inner"))
    return reader.values


def filled(word: str, values: dict[str, str]) -> str:
    """The word with the told variables written out; the word as it was when the shell fills in anything else."""
    if not (word.expands if isinstance(word, Word) else RUNTIME.search(word)):
        return word
    text = VARIABLE.sub(lambda m: values.get(m.group(1) or m.group(2), m.group(0)), word)
    return word if RUNTIME.search(text) else Word(text, globs=isinstance(word, Word) and word.globs)


class _Reader:
    """The names told so far, as the tokens of a line are taken in order."""

    def __init__(self, given: dict[str, str]) -> None:
        self.values = dict(given)
        self._words: list[Word] = []
        self._chained: set[str] = set()         # told only while the `&&` they stand behind goes on
        self._after = ";"                       # the operator before the step
        self._blocks: list[tuple[str, bool]] = []       # (what opened it, whether it surely runs, once, in this shell)

    @property
    def in_a_loop(self) -> bool:
        return any(opened in REPEATS for opened, _ in self._blocks)

    def drop_named(self, texts: Iterable[str]) -> None:
        """Drop each name a text is, or may set."""
        for text in texts:
            for name in [name for name in self.values if name in text]:
                if text == name or re.search(rf"(?<![\w$]){name}(?:\[[^\]]*\])?\s*(?:[-+*/%&|^]|<<|>>)?=|(?:\+\+|--){name}\b"
                                             rf"|\b{name}(?:\+\+|--)|\{{{name}:?=|-v{name}\b", text):
                    self._drop(name)

    def take(self, tokens: list[tuple], at: int) -> bool:
        """Take one token in; False when nothing can be told of the line from here on."""
        token = tokens[at]
        if token[0] == "word":
            if not (at and tokens[at - 1][0] == "redirect"):
                self._words.append(token[1])
            return True
        if token[0] not in ("control", "break"):
            return True
        operator = token[1] if token[0] == "control" else ";"
        if token[0] == "break" and not self._words:
            return True                     # a line break after an operator that waits for the command after it
        if operator == "(":
            if self._words and not self._words[-1].endswith("="):
                return False                # a function
            self.drop_named(self._words)
            self._blocks.append(("(", False))
        else:
            if not self._step(self._words, operator):
                return False
            if operator == ")" and self._blocks:
                self._blocks.pop()
        self._words = []
        self._after = operator
        return True

    def _step(self, words: list[Word], operator: str) -> bool:
        words = list(words)
        while words and (words[0] in OPENS or words[0] in PASSED or words[0] == "{"):
            word = words.pop(0)
            if word == "{":
                self._blocks.append(("{", self._surely()))
            elif word in OPENS:
                self._blocks.append((str(word), False))
        if words and words[0] in SETS_ANY:
            return False
        if words and words[0] in ENDS:
            if self._blocks:
                self._blocks.pop()
            words = words[1:]
        given = words[1:] if words and words[0] in GIVES else words
        if given and all(ASSIGNMENT.fullmatch(word) for word in given):
            for word in given:
                self._give(word, operator)
        else:
            self.drop_named(words)
        if operator != "&&":
            for name in self._chained:
                self._drop(name, chained=False)
            self._chained = set()
        return True

    def _surely(self) -> bool:
        """Whether a step here runs whatever the steps before it did, in the shell that goes on."""
        return self._after in (";", "&") and all(sure for _, sure in self._blocks)

    def _give(self, word: Word, operator: str) -> None:
        name, _, value = word.partition("=")
        text = VARIABLE.sub(lambda m: self.values.get(m.group(1) or m.group(2), m.group(0)), value) \
            if word.expands else value
        known = not name.endswith("+") and not (word.expands and RUNTIME.search(text))
        chained = self._after == "&&" and all(sure for _, sure in self._blocks)
        self._drop(name.rstrip("+"))
        if known and operator not in PIPES | {"&"} and (self._surely() or chained):
            self.values[name] = text
            if not self._surely():
                self._chained.add(name)

    def _drop(self, name: str, *, chained: bool = True) -> None:
        self.values.pop(name, None)
        if chained:
            self._chained.discard(name)
