"""The commands of a line with each `for` loop over words written out opened into one run of its body a word.

Called by area-guard.py for the reading of what a command walks, and by no other reading: where a command writes and
sends is judged on the line as it stands. A loop is opened only where the run can be told from its words: the list is
plain words (no variable, pattern or substitution) and no more than MOST_WORDS of them, and the body names the
variable only as `$name` or `${name}`: a command handed the bare name (`read d`, `printf -v d`, `local d`, `((d++))`)
may set it again, and so may one that runs code the words do not show (`eval`, `source`, a function the line
defines). A body that leaves a round early (`break`, `continue`, `return`, `exit`) is not opened either. Any other
loop stands as it is, as does a line too long once opened.

A command is (its words, its redirections, its here-string, the operator that ends it), as area-guard.py's Step.

written_loops.py opens loops for the reading of what a line sends, and stays apart: it gives back a line of text,
which the send readers cut again, and it leaves a loop that stands in a group, is fed, or whose name is read after it.
The walk reading works on steps already cut, and opens a loop wherever it stands.
"""

from __future__ import annotations

import re

MOST_WORDS = 16
MOST_COMMANDS = 400
PLAIN_WORD = re.compile(r"[\w./+@%:,~-]+")
# The words that may stand before `for` or `done` on their command.
BEFORE = frozenset({"!", "do", "then", "else", "elif", "time", "{"})
LOOPS = frozenset({"for", "while", "until", "select"})
# What ends a round early, and what runs code that may set any name.
NOT_TOLD = frozenset({"break", "continue", "return", "exit", "eval", "source", "."})

Step = tuple[list[str], list[tuple[str, str]], "str | None", str]


def _head(words: list[str]) -> list[str]:
    at = 0
    while at < len(words) and words[at] in BEFORE:
        at += 1
    return words[at:]


def _done_at(steps: list[Step], start: int) -> int | None:
    """Where the loop that opens at `start` closes."""
    depth = 0
    for at in range(start, len(steps)):
        first = "".join(_head(steps[at][0])[:1])
        if first in LOOPS:
            depth += 1
        elif first == "done":
            depth -= 1
            if depth == 0:
                return at
    return None


def _functions(steps: list[Step]) -> set[str]:
    """The names of the functions the line defines."""
    found = set()
    for at, (words, _, _, ended_by) in enumerate(steps[:-1]):
        if words and ended_by == "(" and not steps[at + 1][0] and steps[at + 1][3] == ")":
            found.add(words[-1])
        head = _head(words)
        if head[:1] == ["function"] and head[1:2]:
            found.add(head[1])
    return found


def _run(body: list[Step], name: str, functions: set[str]) -> bool:
    """Whether one round of the body can be told with the name written out."""
    bare = re.compile(rf"(?:\+\+|--)?{name}(?:\+\+|--)?|-v{name}")
    other_use = re.compile(rf"\$\{{[#!]?{name}[^\w}}]|\$\{{[#!]{name}\}}|\$\(\(.*\b{name}\b")
    for words, redirects, here, _ in body:
        texts = [*words, *(target for _, target in redirects), *([here] if here else [])]
        head = _head(words)
        if head[:1] and (head[0] in NOT_TOLD or head[0] in functions) or any(map(bare.fullmatch, words)) \
                or any(word.startswith((f"{name}=", f"{name}+=")) or other_use.search(word) for word in texts):
            return False
    return True


def _written_out(step: Step, name: str, value: str) -> Step:
    use = re.compile(rf"\${name}(?!\w)|\$\{{{name}\}}")

    def filled(text: str) -> str:
        return use.sub(lambda _: value, text)

    words, redirects, here, ended_by = step
    return ([filled(word) for word in words], [(operator, filled(target)) for operator, target in redirects],
            None if here is None else filled(here), ended_by)


def opened(steps: list[Step], around: frozenset[str] | set[str] = frozenset()) -> list[Step]:
    """`steps` with each loop that can be told opened, the loops inside it too."""
    out: list[Step] = []
    at = 0
    functions = _functions(steps) | around
    while at < len(steps):
        words = steps[at][0]
        head = _head(words)
        found = head[:1] == ["for"] and head[2:3] == ["in"] and re.fullmatch(r"[A-Za-z_]\w*", head[1])
        values = head[3:] if found else []
        end = _done_at(steps, at) if values and len(values) <= MOST_WORDS and steps[at][3] == ";" \
            and all(map(PLAIN_WORD.fullmatch, values)) else None
        body = steps[at + 1:end] if end is not None else []
        if not body or body[0][0][:1] != ["do"] or not _run(body, head[1], functions):
            out.append(steps[at])
            at += 1
            continue
        body = [(body[0][0][1:], *body[0][1:]), *body[1:]]
        # what stood before `for` on its command, then a round for each word, then the command of `done`
        out.append((words[:len(words) - len(head)], *steps[at][1:3], ";"))
        for value in values:
            out += opened([_written_out(step, head[1], value) for step in body], functions)
            if len(out) > MOST_COMMANDS:
                return steps
        out.append(steps[end])
        at = end + 1
    return out
