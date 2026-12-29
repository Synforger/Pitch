"""The variables a command line has given a value written out, for certain, by the time one of its commands runs: what
a send says with them is read as if it were typed (`T=/srv/run; ssh h "python $T/recv.py"`). Asked by outgoing.py and
told_inputs.py.

What a send carries has to be known, not likely, so this reads the line in order and tells a name only while nothing
could have left it with another value. The burden is on the line: a step this does not follow leaves nothing told from
there on, not the names as they were. In a step, the words a shell runs a command behind (`A=1`, `command`, `builtin`)
are taken off first, and then:

- what may set any name (SETS_ANY), and what sets a name it is handed (NAMES_ONE) but is handed one the line does not
  write out (`read $N`), or takes an option that makes a name stand for another, leave nothing told;
- a name such a command is handed as written, and one an assignment sets that may not run (after `||`, in an `if`, a
  loop, or after `&&` once that chain has ended) or runs in a shell of its own (a pipe, `&`, a subshell, a group or a
  list that ends in one of them), is dropped;
- in a loop, every step of the loop is taken before each of its commands, as the next round runs them all again.

A variable the line does not set comes from outside it and is never told, HOME apart; nor is one the shell writes by
itself (OWN). bash and zsh differ in places (`T=x && a &` sets T in zsh alone): what either leaves open is not told.
"""

from __future__ import annotations

import itertools
import os
import re
from collections.abc import Iterable

from shell_commands import ASSIGNMENT, ENDS, PIPES, RUNTIME, VARIABLE, Word, _tokens, expands

#: What may set any name, or change what the words after it mean.
SETS_ANY = frozenset({"eval", "source", ".", "function", "case", "trap", "coproc", "alias", "autoload", "bind", "emulate",
                      "compgen", "enable", "fc", "float", "foreach", "functions", "integer", "repeat", "strftime",
                      "sysread", "vared", "zformat", "zmodload", "zparseopts", "zselect", "zstat", "zstyle"})
#: The name of a command as a shell reads it: nothing in it left to be spelled out (`{source,x}`), no option.
PLAIN_NAME = re.compile(r"[A-Za-z0-9_./~+][A-Za-z0-9_./~+-]*|\[\[?|:")
#: Commands of the shell that set the names they are handed.
NAMES_ONE = frozenset({"read", "mapfile", "readarray", "getln", "let", "getopts", "unset", "private"})
#: Those that do with an option alone, by its letter.
NAMES_WITH = {"printf": "v", "print": "v", "set": "A", "wait": "p"}
#: Those that may run a command of their own as they read (`mapfile -C`).
CALLS_BACK = frozenset({"mapfile", "readarray"})
#: Those that take `NAME=value`, and the letters of their options that leave the value as it is written.
GIVES = frozenset({"export", "readonly", "local", "declare", "typeset"})
PLAIN_OPTION = re.compile(r"-[grx]+")
#: Names the shell writes by itself, or that are told from outside the line (HOME): one the line sets is not told.
OWN = re.compile(r"_|HOME|PWD|OLDPWD|REPLY|MAPFILE|OPTARG|OPTIND|OPTERR|RANDOM|SRANDOM|SECONDS|LINENO|EPOCH\w+|BASH\w*"
                 r"|FUNCNAME|DIRSTACK|PIPESTATUS|GROUPS|E?UID|E?GID|PPID|SHLVL|COLUMNS|LINES|HISTCMD|COMP_\w+|COPROC\w*"
                 r"|READLINE_\w+|TTY\w*|ERRNO|ARGC|argv|status|pipestatus|reply|match|mbegin|mend|MATCH|MBEGIN|MEND"
                 r"|signals|options|commands|functions|aliases|parameters|dirstack|func\w+|path|cdpath|fpath|manpath")
#: What opens a block whose commands may not run, or run more than once.
OPENS = frozenset({"if", "while", "until", "for", "select"})
REPEATS = OPENS - {"if"}
#: Words before the command of a step: those of the shell's grammar, and the commands that run the one after them here.
PASSED = frozenset({"then", "do", "else", "elif", "!", "time"})
RUNS_HERE = frozenset({"command", "builtin", "noglob", "nocorrect", "exec", "-"})
#: An expansion that may set a name it does not write out: `${!N:=x}`, `${(P)N::=x}`, and `${ cmd; }` and `${| cmd; }`,
#: which run a command in this shell.
SETS_BY_EXPANSION = re.compile(r"\$\{(?:[!(][^}]*=|[\s|]|$)")
ASSIGNED = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\+?=")


class Names(dict[str, str]):
    """The names told, with their values; `fixed` are those a `readonly` holds, which no later assignment changes."""

    fixed: frozenset[str] = frozenset()

    def copy(self) -> Names:
        out = Names(self)
        out.fixed = self.fixed
        return out


def outside() -> Names:
    """The names told where the call begins."""
    return Names(HOME=os.path.expanduser("~"))


def at(places: tuple[tuple[str, int], ...]) -> Names:
    """The names told at the command that stands at `places` (Command.places), with their values: those of the line
    around it are told in a line inside it too."""
    told: Names | None = outside() if places else None
    for depth, (line, start) in enumerate(places):
        tokens = _tokens(line)
        told = before(tokens, start, told)
        if told is not None and depth + 1 < len(places):
            told = _inside(tokens, start, told, places[depth + 1][0])
        elif told is not None:
            for token in _command_from(tokens, start):      # `ssh -p $((T=22)) h "echo $T"`
                if token[0] == "word" and token[1].expands:
                    for name in [name for name in told if _expansion_sets(token[1], name)]:
                        del told[name]
    return told if told is not None else Names()


def before(tokens: list[tuple], start: int, given: Names | None) -> Names | None:
    """The names told at the command that begins at the token `start` of one line, `given` those told where the line
    begins; None when nothing can be told there, nor in a line inside the command."""
    if given is None:
        return None
    reader = _Reader(given)
    for at in range(start):
        if not reader.take(tokens, at):
            return None
    told = reader.names.copy()
    if reader.in_a_loop or _opens_a_loop(tokens, start):
        # What stands after the command runs before it in the next round.
        reader.touched.clear()
        if not all(reader.take([*tokens, ("break",)], at) for at in range(start, len(tokens) + 1)):
            return None
        for name in reader.touched:
            told.pop(name, None)
        told.fixed = reader.names.fixed
    return told


def filled(word: str, values: dict[str, str] | None) -> str:
    """The word with the told variables written out; the word as it was when the shell fills in anything else."""
    if not values or not (word.expands if isinstance(word, Word) else RUNTIME.search(word)):
        return word
    text = VARIABLE.sub(lambda m: values.get(m.group(1) or m.group(2), m.group(0)), word)
    return word if RUNTIME.search(text) else Word(text, globs=isinstance(word, Word) and word.globs)


def _command_from(tokens: list[tuple], start: int) -> list[tuple]:
    """The tokens of the command that begins at `start`."""
    end = next((at for at in range(start, len(tokens)) if tokens[at][0] in ("control", "break")), len(tokens))
    return tokens[start:end]


def _opens_a_loop(tokens: list[tuple], start: int) -> bool:
    """Whether the command at `start` is the first of a loop's own (`while ssh ...; do`)."""
    first = max((at + 1 for at in range(start) if tokens[at][0] in ("control", "break")), default=0)
    return any(token[0] == "word" and _is_grammar(token[1], REPEATS | {"repeat"}) for token in _command_from(tokens, first))


def _is_grammar(word: str, words: frozenset[str]) -> bool:
    """Whether a word is one of these of the shell's grammar: a quoted one is the name of a command."""
    return word in words and getattr(word, "bare", "") == word


def _is_assignment(word: str) -> bool:
    return bool(ASSIGNED.match(getattr(word, "bare", "")))


def _inside(tokens: list[tuple], start: int, told: Names, line: str) -> Names | None:
    """The names told in `line`, which stands inside the command at `start`: what is assigned in front of the command
    holds for it (`T=x eval '...'`), and one assignment is made before the next is read (`T=x U=$(...)`). A line the
    command hands to a shell of its own (`env -S`, `watch`) is given variables this does not follow: none is told."""
    held = _command_from(tokens, start)
    words = [token[1] for at, token in enumerate(held) if token[0] == "word" and not _is_target(held, at)]
    if ("inner", line) not in held and "eval" not in words or any(SETS_BY_EXPANSION.search(word) for word in words):
        return None
    if len(words) == 1 and _is_assignment(words[0]):
        return told                         # `T=$(... $T ...)`: the line inside runs first
    out = told.copy()
    for name in [name for name in out if any(_sets(word, name) for word in words)]:
        del out[name]
    return out


def _is_target(tokens: list[tuple], at: int) -> bool:
    return bool(at) and tokens[at - 1][0] == "redirect"


def _sets(word: str, name: str) -> bool:
    """Whether a word may set the name it holds: an assignment, an item, arithmetic, an expansion that assigns."""
    return name in word and (word == name or _expansion_sets(word, name) or bool(re.search(
        rf"(?<![\w$]){name}(?:\[[^\]]*\])?\s*(?:[-+*/%&|^]|<<|>>)?=|(?:\+\+|--){name}\b|\b{name}(?:\+\+|--)", word)))


def _expansion_sets(text: str, name: str) -> bool:
    """Whether an expansion in the text may give the name a value (`${name:=x}`, `$((name = 1))`)."""
    return bool(re.search(rf"\{{(?:\([^)]*\))?{name}:{{0,2}}=", text)
                or re.search(rf"\$(?:\(\(|\[).*(?<!\w){name}(?!\w)", text, re.S))


class _Level:
    """A block that is open, or the line itself: what opened it, whether it surely runs, once, in this shell, the names
    given a value in it, and those given one in the list (`a && b`) that is being read."""

    def __init__(self, opened: str, sure: bool) -> None:
        self.opened, self.sure = opened, sure
        self.given: set[str] = set()
        self.listed: set[str] = set()


class _Reader:
    """The names told so far, as the tokens of a line are taken in order."""

    def __init__(self, given: Names) -> None:
        self.names = given.copy()
        self.touched: set[str] = set()          # each name a step has set, or may have
        self._words: list[Word] = []
        self._redirected = False                # whether the step has a redirection, which may fail before it runs
        self._chained: set[str] = set()         # told only while the `&&` they stand behind goes on
        self._after = ";"                       # the operator before the step
        self._levels = [_Level("", True)]

    @property
    def in_a_loop(self) -> bool:
        return any(level.opened in REPEATS for level in self._levels)

    def take(self, tokens: list[tuple], at: int) -> bool:
        """Take one token in; False when nothing can be told of the line from here on."""
        token = tokens[at]
        if token[0] == "heredoc" or token[0] == "word" and _is_target(tokens, at):
            text = str(token[1] if token[0] == "word" else token[1][0] or "")
            self._redirected = True
            self._drop(name for name in list(self.names) if _expansion_sets(text, name))
            return not SETS_BY_EXPANSION.search(text)
        if token[0] == "word":
            if token[1].expands and SETS_BY_EXPANSION.search(token[1]):
                return False
            self._words.append(token[1])
        if token[0] not in ("control", "break"):
            return True
        operator = token[1] if token[0] == "control" else ";"
        if token[0] == "break" and not self._words:
            return True                     # a line break after an operator that waits for the command after it
        words, self._words = self._words, []
        redirected, self._redirected = self._redirected, False
        if operator == "(":
            if words and not words[-1].endswith("="):
                return False                # a function
            self._drop_set_in(words)        # the items of a list
            self._levels.append(_Level("(", False))
        elif not self._step(words, operator, redirected):
            return False
        elif operator == ")":
            if self._levels.pop().opened != "(":
                return False
        self._after = operator
        return True

    def _step(self, words: list[Word], operator: str, redirected: bool) -> bool:
        """Take one command in, `operator` the one after it. What a step with a redirection sets is not told: where the
        redirection fails, neither shell runs a group, nor zsh an assignment."""
        while words and _is_grammar(words[0], OPENS | PASSED | {"{"}):
            word = str(words.pop(0))
            if word == "{" or word in OPENS:
                self._levels.append(_Level(word, word == "{" and self._surely()))
            if word in ("for", "select"):   # zsh takes several names
                self._drop(itertools.takewhile(lambda name: name != "in", map(str, words)))
                words = []
            while word == "time" and words and words[0].startswith("-"):
                words.pop(0)
        held = dict(self.names)
        if words and _is_grammar(words[0], ENDS):
            if len(words) > 1 or len(self._levels) == 1:
                return False                # `} always {` of zsh
            self._close(operator, redirected)
        elif "}" in words and any(level.opened == "{" for level in self._levels):
            return False                    # zsh ends the group there, where bash hands the command a word
        elif not self._command(words, operator):
            return False
        if redirected:
            self._drop(name for name in list(self.names) if self.names[name] != held.get(name))
        if operator != "&&":
            self._drop(self._chained)
            self._chained = set()
        level = self._levels[-1]
        if operator == "&":                 # bash runs the whole list before it in a shell of its own
            self._drop(level.listed)
        if operator not in PIPES | {"&&", "||"}:
            level.listed = set()
        return True

    def _close(self, operator: str, redirected: bool) -> None:
        """Close the innermost block; one that `operator` puts in a shell of its own leaves nothing it set."""
        given = self._levels.pop().given
        if redirected or operator in PIPES | {"&"}:
            self._drop(given)
        self._levels[-1].given |= given
        self._levels[-1].listed |= given

    def _command(self, words: list[Word], operator: str) -> bool:
        """Take in what one command, its block words taken off, does to the names."""
        if words and all(map(_is_assignment, words)):
            return all(self._give(word, operator, self.names) for word in words)
        self._drop_set_in(words)
        typed, words = words, self._run_here(words)
        if not words:
            return words is not None
        if not PLAIN_NAME.fullmatch(words[0]):
            return False
        if words[0] in GIVES:
            # Behind another word (`builtin export A=$V`) bash splits what is filled in into more words.
            if words[0] is not typed[0] and any(word.expands or word.globs for word in words[1:]):
                return False
            return self._declare(str(words[0]), words[1:], operator)
        name, rest = words[0], [filled(word, self.names) for word in words[1:]]
        if name in SETS_ANY:
            return False
        if name in NAMES_WITH:
            if name != "wait" and any(map(expands, rest[:1])):
                return False
            options = list(itertools.takewhile(lambda word: word[:1] in ("-", "+") and word != "--", rest))
            found = next((at for at, word in enumerate(options) if NAMES_WITH[name] in word), None)
            rest = [] if found is None else rest[:found + 2]
        elif name not in NAMES_ONE:
            return True
        if any(expands(word) or getattr(word, "globs", False) for word in rest) or name in CALLS_BACK and any(re.match(r"-\w*C", word) for word in rest):
            return False
        self._drop(told for told in list(self.names)
                   if any(re.search(rf"(?:(?<!\w)|^-\w+){told}(?!\w)", word) for word in rest))
        return True

    def _run_here(self, words: list[Word]) -> list[Word] | None:
        """The words from the command this shell runs, those before it taken off; None where it cannot be told."""
        words = list(words)
        while words:
            if _is_assignment(words[0]):
                words.pop(0)
            elif words[0] in RUNS_HERE:
                words.pop(0)
                while words and words[0].startswith("-"):
                    words.pop(0)
            elif expands(words[0]):
                if expands(word := filled(words[0], self.names)):
                    return None
                words[:1] = [Word(part) for part in word.split()]
            else:
                break
        return words

    def _declare(self, command: str, words: list[Word], operator: str) -> bool:
        """`export T=x` and its like: every word is filled in before the first name is set."""
        before, fixes = self.names.copy(), command == "readonly"
        for word in words:
            if word[:1] in ("-", "+"):
                if not PLAIN_OPTION.fullmatch(word):
                    return False            # a name for another name, a number, a changed case
                fixes = fixes or "r" in word
                continue
            name = word.partition("=")[0].rstrip("+")
            if ASSIGNMENT.fullmatch(word):
                if not self._give(word, operator, before):
                    return False
            elif not re.fullmatch(r"[A-Za-z_]\w*", word) or expands(word):
                return False
            elif command not in ("export", "readonly"):
                self._drop([name])
            if fixes:
                self.names.fixed |= {name}
        return True

    def _surely(self) -> bool:
        """Whether a step here runs whatever the steps before it did, in the shell that goes on."""
        return self._after in (";", "&") and all(level.sure for level in self._levels)

    def _give(self, word: Word, operator: str, values: dict[str, str]) -> bool:
        """Take one assignment in, `values` those its text is filled in with; False when nothing can be told after."""
        name, _, value = word.partition("=")
        if name.rstrip("+") == "IFS":
            return False
        text = VARIABLE.sub(lambda m: values.get(m.group(1) or m.group(2), m.group(0)), value) if word.expands else value
        self._drop(told for told in list(self.names) if told != name and _sets(value, told))
        chained = self._after == "&&" and all(level.sure for level in self._levels)
        self._drop([name.rstrip("+")])
        if name.endswith("+") or word.expands and RUNTIME.search(text) or OWN.fullmatch(name) or name in self.names.fixed:
            return True
        if operator not in PIPES | {"&"} and (self._surely() or chained):
            self.names[name] = text
            self._levels[-1].given.add(name)
            self._levels[-1].listed.add(name)
            if not self._surely():
                self._chained.add(name)
        return True

    def _drop_set_in(self, words: Iterable[str]) -> None:
        """Drop each name a word may set."""
        self._drop(name for name in list(self.names) if any(_sets(word, name) for word in words))

    def _drop(self, names: Iterable[str]) -> None:
        for name in list(names):
            self.names.pop(name, None)
            self.touched.add(name)
