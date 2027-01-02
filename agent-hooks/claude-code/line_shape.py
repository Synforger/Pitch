"""The shape of a command line: its commands, the pipes and groups they stand in, the functions it defines and the
substitutions inside its words. line_flow.py follows what goes through it, and heredoc_runs.py asks both of the line
with a mark where each heredoc opened. Nothing here touches a file.

The line is cut into tokens by shell_commands, which reads the quotes as the shell does. A group is a command with
commands inside, and the reader is what builds the two, so the three share this file.
"""

from __future__ import annotations

from collections.abc import Iterator

from command_inputs import GROUPS, LEADS, PIPES
from shell_commands import _tokens, program_of

#: How deep a substitution inside a substitution is followed.
NESTED = 4


class Node:
    """A command of a line: its words, its redirections and the lines inside its words (each with the word)."""

    def __init__(self) -> None:
        self.words: list[str] = []
        self.redirects: list[tuple[str, str]] = []
        self.inside: list[tuple[str, Group]] = []
        self.parent: Group | None = None
        self.pipeline: list[Node] = []
        self.order = 0
        self._program: tuple[int, list[str]] = (-1, [])     # (how many words it was read of, what was read)

    @property
    def program(self) -> list[str]:
        """The program and its words, past what runs it (`sudo`, `env`, an assignment); empty where there is none.
        Read once for the words the node holds, which are only added to: the readers ask for it over and over."""
        if self._program[0] != len(self.words):
            self._program = len(self.words), program_of(list(self.words))[0]
        return self._program[1]

    @property
    def name(self) -> str:
        program = self.program
        return program[0][program[0].rfind("/") + 1:] if program else ""     # os.path.basename, without its cost


class Group(Node):
    """Commands read as one (`( )`, `{ }`, a loop, `if`, `case`), and the line itself (`opener` is ""). `function`
    is the name whose body it is; `holder` is the command and the word a substitution's line stands in."""

    def __init__(self, opener: str = "", function: str = "") -> None:
        super().__init__()
        self.opener, self.function = opener, function
        self.nodes: list[Node] = []
        self.holder: tuple[Node, str] | None = None
        # of a whole line: the bodies of its functions by name and the calls of them (line_flow, filled by it)
        self.functions: tuple[dict, dict] | None = None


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
