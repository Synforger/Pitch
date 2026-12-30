"""The shape of a command line as data goes through it: its commands, the pipes and groups they stand in, the
functions it defines and the substitutions inside its words, and from those, where what one command is fed can go.
heredoc_runs.py asks it of the line with a mark where each heredoc opened. Nothing here touches a file.

The line is cut into tokens by shell_commands, which reads the quotes as the shell does.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator

from command_inputs import GROUPS, LEADS, PIPES
from shell_commands import _tokens, program_of

#: How deep a substitution inside a substitution is followed.
NESTED = 4
#: A word that sets a variable (`v=…`, `v+=…`, `v[1]=…`).
ASSIGNS = re.compile(r"[A-Za-z_]\w*(?:\[[^\]]*\])?\+?=")
#: The redirections that write what a command prints.
WRITES = frozenset({">", ">>", ">|", "&>", "&>>"})
#: Programs that write the words they are handed to their output.
PRINTS_ARGUMENTS = frozenset({"echo", "printf"})


class Node:
    """A command of a line: its words, its redirections and the lines inside its words (each with the word)."""

    def __init__(self) -> None:
        self.words: list[str] = []
        self.redirects: list[tuple[str, str]] = []
        self.inside: list[tuple[str, Group]] = []
        self.parent: Group | None = None
        self.pipeline: list[Node] = []
        self.order = 0

    @property
    def program(self) -> list[str]:
        """The program and its words, past what runs it (`sudo`, `env`, an assignment); empty where there is none."""
        return program_of(list(self.words))[0]

    @property
    def name(self) -> str:
        program = self.program
        return os.path.basename(program[0]) if program else ""


class Group(Node):
    """Commands read as one (`( )`, `{ }`, a loop, `if`, `case`), and the line itself (`opener` is ""). `function`
    is the name whose body it is; `holder` is the command and the word a substitution's line stands in."""

    def __init__(self, opener: str = "", function: str = "") -> None:
        super().__init__()
        self.opener, self.function = opener, function
        self.nodes: list[Node] = []
        self.holder: tuple[Node, str] | None = None


class _Reader:
    """Reads the tokens of one line into the group that stands for it."""

    def __init__(self, line: Group, depth: int, count: list[int]) -> None:
        self.depth, self.count = depth, count
        self.open: list[tuple[Group, list[Node] | None]] = [(line, None)]
        self.pipeline: list[Node] | None = None
        self.node: Node | None = None
        self.piped = self.naming = False
        self.function = ""
        self.last = ""      # the word or the redirection's target read last: a substitution inside it follows it

    def add(self, node: Node) -> Node:
        group = self.open[-1][0]
        if self.pipeline is None:
            self.pipeline = []
        node.parent, node.pipeline, node.order = group, self.pipeline, self.count[0]
        self.count[0] += 1
        self.pipeline.append(node)
        group.nodes.append(node)
        return node

    def current(self) -> Node:
        if self.node is None:
            self.node = self.add(Node())
        return self.node

    def enter(self, opener: str) -> None:
        group = Group(opener, self.function)
        self.add(group)
        self.open.append((group, self.pipeline))
        self.pipeline, self.node, self.function, self.piped = None, None, "", False

    def leave(self) -> None:
        group, pipeline = self.open.pop()
        self.pipeline, self.node, self.piped = pipeline, group, False

    def word(self, word: str) -> None:
        bare = getattr(word, "bare", "") == word
        top = self.open[-1][0]
        if bare and (self.node is None or isinstance(self.node, Group)) and top.opener in GROUPS \
                and word == GROUPS[top.opener]:
            self.leave()
            return
        if self.node is None and bare:
            if word in GROUPS:
                self.enter(word)
                return
            if word in LEADS or word in ("time", "-p"):
                return
            if word == "function":
                self.naming = True
                return
        if self.naming:
            self.function, self.naming = word, False
            return
        self.current().words.append(word)
        self.last = word

    def inner(self, code: str) -> None:
        if self.node is None or self.depth >= NESTED:
            return
        line = read(code, self.depth + 1, self.count)
        line.holder = (self.node, self.last)
        self.node.inside.append((self.last, line))

    def read(self, tokens: list[tuple]) -> None:
        at, array = 0, 0
        while at < len(tokens):
            kind, value = tokens[at][0], tokens[at][1] if len(tokens[at]) > 1 else ""
            if kind == "inner":
                self.inner(value)
            elif array:     # the list an array is set to: its words belong to the command that sets it
                if kind == "control":
                    array += {"(": 1, ")": -1}.get(value, 0)
                elif kind == "word":
                    self.current().words.append(value)
                    self.last = value
            elif kind == "word":
                self.word(value)
            elif kind == "redirect":
                if at + 1 < len(tokens) and tokens[at + 1][0] == "word":
                    self.last = tokens[at + 1][1]
                    self.current().redirects.append((value, self.last))
                    at += 1
            elif kind == "break":
                if not (self.piped and self.node is None):
                    self.node, self.pipeline = None, None
            elif kind != "control":
                pass        # a heredoc the line opened beside a marked one
            elif value == "(":
                if self.node is not None and len(self.node.words) == 1 and tokens[at + 1:at + 2] == [("control", ")")]:
                    self.function = self.node.words[0]      # `f() …`
                    self.forget()
                    at += 1
                elif self.node is not None and self.node.words and self.node.words[-1].endswith("="):
                    array = 1
                else:
                    self.enter("(")
            elif value == ")":
                if self.open[-1][0].opener == "(":
                    self.leave()
                else:       # the pattern of a `case`
                    self.node, self.pipeline = None, None
            elif value in PIPES:
                self.node, self.piped = None, True
            else:
                self.node, self.pipeline, self.piped = None, None, False
            at += 1

    def forget(self) -> None:
        self.pipeline.remove(self.node)
        self.node.parent.nodes.remove(self.node)
        self.node = None


def read(line: str, depth: int = 0, count: list[int] | None = None) -> Group:
    """The line as its commands and groups. Raises ValueError where the shell could not split it."""
    group = Group()
    _Reader(group, depth, count if count is not None else [0]).read(_tokens(line))
    return group


def every_node(group: Group) -> Iterator[Node]:
    """Each command and group of the line, those inside substitutions included."""
    for node in group.nodes:
        yield node
        if isinstance(node, Group):
            yield from every_node(node)
        for _, line in node.inside:
            yield from every_node(line)


class Flow:
    """Where what a command is fed, or prints, can go: the commands that get it on their standard input
    (`receivers`), the files it is written to (`files`), the commands that are handed it as a word (`handed`),
    and whether it is kept in a variable (`kept`)."""

    def __init__(self, line: Group, start: Node) -> None:
        self.receivers: list[Node] = []
        self.files: list[str] = []
        self.handed: list[tuple[Node, str]] = []
        self.kept = False
        self._calls: dict[str, list[Node]] = {}
        self._bodies: dict[str, list[Group]] = {}
        nodes = list(every_node(line))
        for node in nodes:
            if isinstance(node, Group) and node.function:
                self._bodies.setdefault(node.function, []).append(node)
        for node in nodes:
            if not isinstance(node, Group) and node.name in self._bodies:
                self._calls.setdefault(node.name, []).append(node)
        self._seen: set[int] = set()
        self._left: set[int] = set()
        self._queue = [start]
        while self._queue:
            self._take(self._queue.pop())

    def _take(self, node: Node) -> None:
        if id(node) in self._seen:
            return
        self._seen.add(id(node))
        if isinstance(node, Group):
            self._queue += node.nodes
        else:
            self.receivers.append(node)
            self._queue += self._bodies.get(node.name, [])
        self._leave(node)

    def _leave(self, node: Node) -> None:
        """What `node` prints: to its redirections, down its pipeline, and out of what holds it."""
        if id(node) in self._left:
            return
        self._left.add(id(node))
        self._written(node)
        self._queue += node.pipeline[node.pipeline.index(node) + 1:]
        group = node.parent
        if group is None:
            return
        if group.holder is not None:
            self._held(*group.holder)
        elif group.opener or group.function:
            self._leave(group)
            for call in self._calls.get(group.function, []):
                self._leave(call)

    def _written(self, node: Node) -> None:
        targets = [target for operator, target in node.redirects if operator in WRITES]
        if not isinstance(node, Group) and node.name == "tee":
            targets += [word for word in node.program[1:] if not word.startswith("-")]
        for target in targets:
            if target.startswith(">("):
                self._queue += [each for word, line in node.inside if word == target for each in line.nodes]
            else:
                self.files.append(target)

    def _held(self, node: Node, word: str) -> None:
        """What a substitution inside `word` of `node` prints."""
        if ASSIGNS.match(word) or (node.parent is not None and node.parent.opener == "for") \
                or any(ASSIGNS.match(each) and each.endswith("=") for each in node.words):
            self.kept = True
        elif word.startswith(">("):
            return
        elif any(target == word for _, target in node.redirects):
            self._queue.append(node)        # `< <(…)`: it is the standard input
        else:
            self.handed.append((node, word))
            if node.name in PRINTS_ARGUMENTS:
                self._leave(node)
