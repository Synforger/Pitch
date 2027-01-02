"""The commands of a line with its loops run through: `opened`, each `for` loop over words written out as one run of
its body a word, and `gone_round`, each loop's body a second time and each call of the line's functions as its body.

Called by area-guard.py. `opened` serves the reading of what a command walks, and no other. `gone_round` serves a
second reading of what a command writes and removes, beside the reading of the line as it stands; where it sends and
reads is judged on the line as it stands alone. A loop is opened only where the run can be told from its words: the list is
plain words (no variable, pattern or substitution) and no more than MOST_WORDS of them, and the body names the
variable only as `$name` or `${name}`: a command handed the bare name (`read d`, `printf -v d`, `local d`, `((d++))`)
may set it again, and so may one that runs code the words do not show (`eval`, `source`, a function the line
defines). A body that leaves a round early (`break`, `continue`, `return`, `exit`) is not opened either. Any other
loop stands as it is, as does a line too long once opened.

A command is (its words, its redirections, its here-string, the operator that ends it), as area-guard.py's Step.

written_loops.py opens loops for the reading of what a line sends, and stays apart: it gives back a line of text,
which the send readers cut again, and it leaves a loop that stands in a group, is fed, or whose name is read after it.
The readings here work on steps already cut, and take a loop wherever it stands.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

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



# --- a second time round -------------------------------------------------------------------------------------------

Fed = tuple[str, str]       # (the program a heredoc feeds, its body)
# a command, the heredocs fed to it, and whether the second reading reads what it names (else it only carries state)
Item = tuple[Step, list[Fed], bool]

#: The most commands a second reading is made of; a line longer once run through is read as it stands alone.
MOST_RUN_COMMANDS = 1500
#: What leaves the shell that runs it changed for the commands after it: where it stands, or what a name holds.
CHANGES = frozenset({"cd", "pushd", "popd", "read", "mapfile", "readarray", "shift", "set", "unset", "getopts", "let",
                     "eval", "source", "."})
#: What the second reading keeps whole where it does not read a command: what opens and closes a block, and what
#: makes a link or a folder a later name goes through.
CARRIES = LOOPS | {"done", "fi", "esac", "case", "{", "}", "function", "ln", "mkdir", "mv"}
SETS = re.compile(r"[A-Za-z_]\w*(?:\[[^\]]*\])?\+?=")
DECLARING = frozenset({"export", "declare", "typeset", "local", "readonly"})
DEFAULT_SETS = re.compile(r"\$\{[A-Za-z_]\w*:?=")      # `${name:=word}` gives the name a value
#: The programs that write no file but by a redirection, which is asked by itself.
WRITES_NOTHING = frozenset({"echo", "printf", "test", "[", "[[", "true", "false", ":", "cat", "grep", "ls", "head",
                            "tail", "wc", "sleep", "done", "fi", "esac", "}", "break", "continue", "return", "exit"}
                           ) | CHANGES - {"eval", "source", "."} | DECLARING


def _program(words: list[str]) -> list[str]:
    """The words of a command from its program on: past the words that stand before it and its assignments."""
    at = 0
    while at < len(words) and (words[at] in BEFORE or words[at] == "if" or SETS.match(words[at])):
        at += 1
    return words[at:]


def _changes(items: list[Item]) -> bool:
    for (words, _, _, _), _, _ in items:
        head = _program(words)
        given = words if not head or head[0] in DECLARING else words[:len(words) - len(head)]
        if head[:1] and head[0] in CHANGES or head[:2] == ["printf", "-v"] or any(map(SETS.match, given)) \
                or any(map(DEFAULT_SETS.search, words)):
            return True
    return False


def _writes(items: list[Item]) -> bool:
    for (words, redirects, _, _), _, _ in items:
        if any(">" in operator and target != "/dev/null" and not target.isdigit() for operator, target in redirects):
            return True
        head = _program(words)
        if head[:1] and head[0] not in WRITES_NOTHING and head[0] not in LOOPS:
            return True
    return False


def _body_end(items: list[Item], start: int) -> int | None:
    """Where the function body that opens at `start` (its `{`) closes."""
    depth = 0
    for at in range(start, len(items)):
        words = _head_keeping_braces(items[at][0][0])
        depth += sum(1 for word in words[:3] if word == "{")
        if words[:1] == ["}"]:
            depth -= 1
        if depth <= 0:
            return at
    return None


def _head_keeping_braces(words: list[str]) -> list[str]:
    return words[2:] if words[:1] == ["function"] else words


def _defined(items: list[Item], at: int) -> tuple[str, int, int] | None:
    """(the name, where its body opens, where it closes) of the function defined by the command `at`."""
    words, _, _, ended_by = items[at][0]
    head = _head(words)
    if head[:1] == ["function"] and head[2:3] == ["{"]:
        name, start = head[1], at
    elif head and ended_by == "(" and at + 2 < len(items) and not items[at + 1][0][0] and items[at + 1][0][3] == ")" \
            and items[at + 2][0][0][:1] == ["{"]:
        name, start = head[-1], at + 2
    else:
        return None
    end = _body_end(items, start)
    return None if end is None else (name, start, end)


def _with_words(item: Item, words: list[str], ended_by: str | None = None) -> Item:
    (_, redirects, here, operator), fed, read = item
    return (words, redirects, here, operator if ended_by is None else ended_by), fed, read


def _to_read(items: list[Item]) -> list[Item]:
    return [(step, fed, True) for step, fed, _ in items]


def _carried(item: Item) -> Item:
    """A command the second reading does not read, as far as it bears on what is read after it: whole where it changes
    the shell, feeds the next one or carries a block, else the words before its program alone."""
    (words, _, _, ended_by), _, read = item
    head = _program(words)
    if read or not head or head[0] in CHANGES | DECLARING | CARRIES or head[:2] == ["printf", "-v"] \
            or ended_by in ("|", "|&"):
        return item
    return (words[:len(words) - len(head)], [], None, ended_by), [], read


class _Run:
    """The commands of a line in the order they run, a loop gone round twice."""

    def __init__(self) -> None:
        self.functions: dict[str, list[Item]] = {}
        self.count = 0
        self.differs = False
        self.moved = False      # a call has changed the shell: what follows is not where the line as it stands has it

    def through(self, items: list[Item], *, twice: bool, inside: frozenset[str] = frozenset()) -> list[Item]:
        """`items` as they run; with `twice`, each loop that changes something and writes goes round again."""
        out: list[Item] = []
        at = 0
        while at < len(items):
            if defined := _defined(items, at):
                name, start, end = defined
                body = items[start:end + 1]
                if start == at:      # `function f {`: the body is the words after the name
                    body = [_with_words(body[0], _head(body[0][0][0])[2:]), *body[1:]]
                self.functions[name] = body
                at = end + 1
                continue
            words = items[at][0][0]
            head = _head(words)
            if head[:1] and head[0] in LOOPS:
                end = _done_at([step for step, _, _ in items], at)
                opens = next((each for each in range(at + 1, end or at) if "do" in items[each][0][0][:1]), None)
                if end is not None and opens is not None:
                    out += self._loop(items, at, opens, end, twice=twice, inside=inside)
                    at = end + 1
                    continue
            program = _program(words)
            if program[:1] and program[0] in self.functions and program[0] not in inside:
                # the body runs where the call stands, and what ended the call ends the body
                body = _to_read(self.through(self.functions[program[0]], twice=twice, inside=inside | {program[0]}))
                self.differs = self.differs or _writes(body) or _changes(body)
                self.moved = self.moved or _changes(body)
                ended_by = items[at][0][3]
                if body:
                    out.append(self._placed(_with_words(items[at], words, ";")))
                    out += [*body[:-1], _with_words(body[-1], body[-1][0][0], ended_by or ";")]
                    self._counted(len(body))
                    at += 1
                    continue
            out.append(self._placed(items[at]))
            self._counted(1)
            at += 1
        return out

    def _loop(self, items: list[Item], at: int, opens: int, end: int, *, twice: bool,
              inside: frozenset[str]) -> list[Item]:
        head, body = items[at:opens], items[opens:end]
        first = self.through(body, twice=twice, inside=inside)
        round_two: list[Item] = []
        if twice and _changes(first) and _writes(first):
            self.differs = True
            # a loop inside goes round once here: a body is read three times at most, not once more for each level
            again = self.through(body, twice=False, inside=inside)
            keyword = _head(head[0][0][0])[0]
            if keyword in ("while", "until"):      # the condition is asked before each round
                condition = _head(head[0][0][0])[1:]
                again = [_with_words(head[0], condition), *head[1:], *again]
            round_two = _to_read([_with_words(item, item[0][0][1:] if item[0][0][:1] == ["do"] else item[0][0])
                                  for item in again])
        return [*head, *first, *round_two, items[end]]

    def _placed(self, item: Item) -> Item:
        return (item[0], item[1], True) if self.moved else item

    def _counted(self, more: int) -> None:
        self.count += more
        if self.count > MOST_RUN_COMMANDS:
            raise _TooLong


class _TooLong(Exception):
    pass


def gone_round(steps: list[Step], fed: Sequence[Fed], *, whole: bool = False
               ) -> tuple[list[Step], list[Fed]] | None:
    """The commands of a line, and the heredocs fed to them in order, as they run when each loop goes round a second
    time and each call of a function the line defines runs its body there: what the first round left behind (where the
    shell stands, what a name holds) is then there for the second. A loop goes round again only where its body both
    changes that and writes. Only the second rounds and the calls, and what follows a call that changes the shell, are
    whole: the rest is read as the line stands already, and is cut to what bears on them (_carried) -- but for
    `whole`, for a reading that writes values out where the first does not. None where no command would be run
    otherwise than the line stands."""
    waiting = list(fed)
    items: list[Item] = []
    for step in steps:
        count = min(sum(operator in ("<<", "<<-") for operator, _ in step[1]), len(waiting))
        items.append((step, waiting[:count], False))
        del waiting[:count]
    run = _Run()
    try:
        through = run.through(items, twice=True)
    except (_TooLong, RecursionError):
        return None
    if not run.differs:
        return None
    # a command cut to nothing that only stands between two others is left out
    if not whole:
        through = [item for item in map(_carried, through) if item[0][0] or item[0][1] or item[0][3] != ";"]
    return [step for step, _, _ in through], [each for _, bodies, _ in through for each in bodies] + waiting
