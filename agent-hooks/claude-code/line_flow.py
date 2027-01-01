"""Where what a command of a line is fed, or prints, can go: into which commands, files and variables. heredoc_runs.py
asks it of the command a heredoc feeds. The line's shape is read by line_shape. Nothing here touches a file.
"""

from __future__ import annotations

import re

from line_shape import Group, Node, every_node

#: A word that sets a variable (`v=…`, `v+=…`, `v[1]=…`).
ASSIGNS = re.compile(r"[A-Za-z_]\w*(?:\[[^\]]*\])?\+?=")
#: The redirections that write what a command prints.
WRITES = frozenset({">", ">>", ">|", "&>", "&>>"})
#: Programs that write the words they are handed to their output.
PRINTS_ARGUMENTS = frozenset({"echo", "printf"})


def _functions(line: Group) -> tuple[dict[str, list[Group]], dict[str, list[Node]]]:
    """(the bodies of the functions the line defines, the calls of them), by name."""
    bodies: dict[str, list[Group]] = {}
    calls: dict[str, list[Node]] = {}
    nodes = list(every_node(line))
    for node in nodes:
        if isinstance(node, Group) and node.function:
            bodies.setdefault(node.function, []).append(node)
    for node in nodes:
        if not isinstance(node, Group) and node.name in bodies:
            calls.setdefault(node.name, []).append(node)
    return bodies, calls


class Flow:
    """Where what a command is fed, or prints, can go: the commands that get it on their standard input
    (`receivers`), the files it is written to (`files`), the commands that are handed it as a word (`handed`),
    and whether it is kept in a variable (`kept`)."""

    def __init__(self, line: Group, start: Node) -> None:
        self.receivers: list[Node] = []
        self.files: list[str] = []
        self.handed: list[tuple[Node, str]] = []
        self.kept = False
        if line.functions is None:
            line.functions = _functions(line)
        self._bodies, self._calls = line.functions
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
