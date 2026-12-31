"""The words a command line's shell takes as assignments, and what may move the shell between them, in the order they
run, read by the reader of shell_commands. An assignment is what stands before the program of a command (past keywords
and the programs that run the next words, `env` and `sudo` with their options included) and the operands of `export`,
`declare` and the like. A word anywhere else -- an argument, a quoted string handed to a program, the text an `echo`
writes -- sets nothing and is none.

The shell writes a variable in other ways than an assignment, and each is a step too, with the value left unread (a
word the line does not spell): the names a builtin takes to write into (`printf -v`, `read`, `mapfile`, `readarray`,
`getopts`, `wait -p`, `unset`), the name of a `for` or `select` loop and of a `coproc`, a `{name}` that a redirection
fills with a file descriptor, an arithmetic that assigns (`let`, `(( ))`, `$(( ))`, `$[ ]`, the subscript of an
assigned array element, the value of a variable declared `-i`), a `${name:=word}` expansion, and the callback of
`mapfile -C`, which the shell runs as a command line. A name the line does not spell (`read "$n"`, `declare -n`)
or an expansion that assigns to one is an opaque step: what it writes cannot be followed.

A value that spells the folder it was set in (`$PWD`) is filled there, so the moves are told beside the assignments.

What each variable may hold as the commands of a line are read in order is kept by HeldValues, over the commands as
area-guard.py cuts them, for its readers of what a line writes, hands to a script and reads.

Every command line the line runs is read: a substitution, `eval` and `env -S`, what `find -exec` runs, a shell's
`-c` string, the text a shell is fed on standard input, and a file the line writes and then has a shell run. Asked
by the imports of a Python call (calls/python_imports.py).
"""

from __future__ import annotations

import itertools
import os
import re
import shlex
from collections.abc import Callable, Iterable, Iterator, Sequence
from typing import NamedTuple

import code_options
import opened_loops
from calls import line as judged_line
from calls import texts
from calls.languages import SHELL
from shell_commands import ASSIGNMENT, HEADERS, LEADS, NESTED, RUNTIME, WRITES, Word, _tokens, program_of

#: The builtins whose operands are assignments.
DECLARING = frozenset({"declare", "export", "local", "readonly", "typeset"})
#: The builtins that run a file in the shell itself.
SOURCING = frozenset({".", "source"})
#: The programs whose words are the text they write out.
ECHOES = frozenset({"echo", "printf"})
#: The builtins that move the shell to a folder their words name.
MOVING = frozenset({"cd", "popd", "pushd"})


#: The value a step gives a variable a builtin writes: not spelled, for `startup_files` reads a `$` as a name the
#: line does not spell out.
UNREAD_VALUE = "$value"
#: A name a word spells; the word `UNSPELLED_NAME` stands for one an expansion makes.
NAME = re.compile(r"[A-Za-z_]\w*")
UNSPELLED_NAME = ""
#: The options of a builtin that take a value (a letter of a bundle, with the value attached or the next word).
READ_VALUED = "adinNptu"
MAPFILE_VALUED = "dnOsuCc"
WAIT_VALUED = "p"
#: The builtins that run a callback as a command line (`mapfile -C`), by the option that gives it.
CALLBACK_OPTION = "C"
#: An arithmetic expression that assigns: `name = `, `name op= `, `name++`, `++name`, with an optional subscript.
ARITHMETIC_OPERATOR = r"(?:(?:<<|>>|[-+*/%&^|])?=(?!=)|\+\+|--)"
ARITHMETIC_TARGET = re.compile(rf"(?<![\w$\]])({NAME.pattern})\s*(?:\[[^\]]*\]\s*)?{ARITHMETIC_OPERATOR}"
                               rf"|(?:\+\+|--)\s*({NAME.pattern})")
#: The same for a target an expansion spells (`$n = 1`, `${a}++`, `` `cmd` = 1 ``).
ARITHMETIC_UNSPELLED = re.compile(rf"(?:\$\w+|\$\{{[^}}]*\}}|`[^`]*`)\s*(?:\[[^\]]*\]\s*)?{ARITHMETIC_OPERATOR}")
#: An expansion that assigns: `${name:=word}`, `${name=word}`, `${name[sub]:=word}`; `${!name:=word}` assigns to
#: the variable `name` holds the name of.
EXPANSION_TARGET = re.compile(rf"\$\{{(!?)({NAME.pattern})(?:\[[^\]]*\])?:?=")
#: A word that assigns an element of an array (`name[sub]=value`, `name[sub]+=value`).
ELEMENT_ASSIGNMENT = re.compile(rf"({NAME.pattern})\[(.*)\]\+?=.*", re.S)
#: What may stand before a loop's variable or a coprocess's name: the words that begin a compound command.
LOOPS = frozenset({"for", "select"})


class Step(NamedTuple):
    """One thing a command line does that bears on what a variable holds."""

    kind: str           # "set", "move" (a builtin of MOVING), "opaque" (`eval`, `source`) or "function" (one is defined)
    word: str           # the assignment; the folder a move names, "~" where it names none; the file `source` runs
    handed: bool        # in a command line the line hands on: a substitution, `-c`, `eval`, a heredoc, a file
    before: str = ""    # for an assignment that stands before a program (`X=1 git push`): that program's words, as a line
    removes: bool = False   # a "set" that takes the name away (`unset`): it gives it no value


def steps(line: str, depth: int = 0, written: dict[str, list[str]] | None = None) -> Iterator[Step]:
    """Each Step of `line`, in the order it is read. A line with an unclosed quote gives none: the shell runs no such
    line. `written` is the text the line around this one has written to files, by file name."""
    if depth > NESTED:
        return
    try:
        tokens = _tokens(line)
    except ValueError:
        return
    written = {} if written is None else written
    words: list[Word] = []
    fed: list[str] = []
    targets: list[str] = []     # the files the command's output goes to
    at = 0
    while at <= len(tokens):
        token = tokens[at] if at < len(tokens) else ("control", ";")
        if token[0] == "word":
            words.append(token[1])
        elif token[0] == "inner":
            yield from steps(token[1], depth + 1, written)
        elif token[0] == "redirect":
            if words and (opened := re.fullmatch(r"\{(\w+)\}", words[-1])):
                # `exec {name}>file` opens the file on a descriptor of the shell's choosing and puts its number in `name`
                yield from _written([opened.group(1)], depth)
            target = tokens[at + 1] if at + 1 < len(tokens) else None
            if target is not None and target[0] in ("word", "heredoc"):
                at += 1
                if target[0] == "word":
                    yield from _expanded(target[1], depth)
                elif target[1] and target[1][0] is not None:
                    # an unquoted heredoc's body is expanded as the command runs (the token does not say whether it was quoted)
                    yield from _expanded(str(target[1][0]), depth)
                # a heredoc's body and a here-string are what the command reads; another target is a file's name
                if target[0] == "heredoc" and target[1][0] is not None:
                    fed.append(str(target[1][0]))
                elif token[1] == "<<<":
                    fed.append(str(target[1]))
                elif token[1] in WRITES:
                    targets.append(str(target[1]))
                elif token[1] == "<":
                    fed += written.get(os.path.basename(str(target[1])), [])
        elif token[0] == "control" or words:    # an operator, or a line break that ends a command
            if token == ("control", "(") and tokens[at + 1:at + 2] == [("control", "(")]:
                yield from _written(_arithmetic_targets(_arithmetic_text(tokens[at + 2:])), depth)
            if words and (str(words[0]) == "function" or tokens[at:at + 2] == [("control", "("), ("control", ")")]):
                yield Step("function", "", depth > 0)
            yield from _of_command(words, fed, depth, written)
            _keep(words, fed, targets, written)
            words, fed, targets = [], [], []
        at += 1


def _keep(words: list[Word], fed: list[str], targets: list[str], written: dict[str, list[str]]) -> None:
    """Keep the text one command writes to files: what it is fed (`cat > f <<EOF`, `tee f <<EOF`), and the words
    an `echo` or a `printf` writes out. A file is known by its name alone, whatever folder it is spelled from."""
    program = program_of(words)[0] if words else []
    name = os.path.basename(program[0]) if program else ""
    if name == "tee":
        targets = [*targets, *(str(word) for word in program[1:] if not word.startswith("-"))]
    texts = [*fed, " ".join(map(str, program[1:]))] if name in ECHOES else fed
    for target in targets:
        written.setdefault(os.path.basename(target), []).extend(texts)


def _of_command(words: list[Word], fed: list[str], depth: int, written: dict[str, list[str]]) -> Iterator[Step]:
    """The steps of one simple command and of the command lines it hands on."""
    if not words or depth > NESTED:
        return
    program, lines, nested = program_of(words)
    start = next((place for place, word in enumerate(words) if program and word is program[0]), len(words))
    # A word handed on as a command line (`eval "X=1 y"`) is that line, read below, not an assignment here.
    running = shlex.join(map(str, program))
    yield from (Step("set", str(word), depth > 0, running) for word in words[:start]
                if word not in lines and ASSIGNMENT.fullmatch(word))
    codes = list(lines)
    yield from _written_around(words, depth)
    if program:
        name = os.path.basename(program[0])
        yield from _builtin_steps(name, program[1:], depth)
        codes += _callbacks(name, program[1:])
        if name in DECLARING:
            yield from (Step("set", str(word), depth > 0) for word in program[1:] if ASSIGNMENT.fullmatch(word))
        elif name in MOVING:
            named = (str(word) for word in program[1:] if word == "-" or not word.startswith("-"))
            yield Step("move", "~" if name == "popd" else next(named, "~"), depth > 0)
        elif name == "eval" or name in SOURCING:
            yield Step("opaque", str(program[1]) if name in SOURCING and program[1:] else "", depth > 0)
        ran = [program[0]]      # a file run by its own path
        if SHELL.fullmatch(name):
            codes += code_options.first_code("bash", program[1:])
            codes += fed
        if SHELL.fullmatch(name) or name in SOURCING:
            ran += program[1:]
        codes += [text for word in ran for text in written.get(os.path.basename(word), [])]
    for code in codes:
        yield from steps(str(code), depth + 1, written)
    for inner in nested:
        yield from _of_command(list(inner), [], depth + 1, written)


# --- what the shell's own commands write: the builtins, the loops, the arithmetic and the expansions ----------------

def _written_around(words: list[Word], depth: int) -> Iterator[Step]:
    """The steps of what a command's own words write besides its program's operands: an array element assigned in
    front of the program, the variable a `for` or a `select` loop runs through, the name a `coproc` gives, and a
    `${name:=word}` or an arithmetic expansion in any word the shell expands."""
    head = []
    for at, word in enumerate(words):
        if word in LEADS or ASSIGNMENT.fullmatch(word):
            continue
        if element := ELEMENT_ASSIGNMENT.fullmatch(word):
            yield from _written([element.group(1), *_arithmetic_targets(element.group(2))], depth)
            continue
        head = words[at:]
        break
    if head[:1] and head[0] in LOOPS and len(head) > 1:
        yield from _written(_named(head[1:2]), depth)
    elif head[:1] == ["coproc"] and len(head) > 1 and (len(head) == 2 or head[2] == "{"):
        yield from _written(_named(head[1:2]), depth)
    for word in words:
        yield from _expanded(word, depth)
    if any(word.startswith("$[") for word in words):
        # `$[ name=3 ]`: the lexer cuts it at its spaces, so the arithmetic is read from the words put together
        yield from _expanded(Word(" ".join(words), expands=True), depth)


def _builtin_steps(name: str, arguments: list[Word], depth: int) -> Iterator[Step]:
    """The steps of a builtin that writes the variables its arguments name (or, for `let`, the arithmetic they are)."""
    if name == "printf":
        yield from _written(_named(_printf_targets(arguments)), depth)
    elif name == "read":
        positionals, values, _ = _options(arguments, READ_VALUED)
        yield from _written(_named([*positionals, *(value for option, value in values if option == "a")] or ["REPLY"]),
                            depth)
    elif name in ("mapfile", "readarray"):
        positionals, _, _ = _options(arguments, MAPFILE_VALUED)
        yield from _written(_named(positionals[:1] or ["MAPFILE"]), depth)
    elif name == "getopts":
        yield from _written(_named(arguments[1:2]), depth)
    elif name == "wait":
        yield from _written(_named(value for option, value in _options(arguments, WAIT_VALUED)[1] if option == "p"), depth)
    elif name == "unset":
        positionals, _, letters = _options(arguments, "")
        if "f" not in letters:
            yield from _written(_named(positionals), depth, unread=False)
    elif name == "let":
        for argument in arguments:
            yield from _written(_arithmetic_targets(argument), depth)
    elif name in DECLARING:
        positionals, _, letters = _options(arguments, "")
        if "n" in letters and name != "export":
            yield Step("opaque", "", depth > 0)       # a name reference writes whatever it refers to
        for operand in positionals:
            if element := ELEMENT_ASSIGNMENT.fullmatch(operand):
                yield from _written([element.group(1), *_arithmetic_targets(element.group(2))], depth)
            elif "i" in letters and "=" in operand:
                yield from _written(_arithmetic_targets(operand), depth)


def _callbacks(name: str, arguments: list[Word]) -> list[str]:
    """The command lines `mapfile` runs as its callbacks (`-C`)."""
    if name not in ("mapfile", "readarray"):
        return []
    return [str(value) for option, value in _options(arguments, MAPFILE_VALUED)[1] if option == CALLBACK_OPTION]


def _options(arguments: list[Word], valued: str) -> tuple[list[Word], list[tuple[str, Word]], str]:
    """(the operands, the (letter, value) of each option that takes a value, every option letter) of a builtin's
    arguments. Options stand before the first operand; a bundle ends at a letter that takes a value, which is the rest
    of the word or the next word."""
    operands: list[Word] = []
    values: list[tuple[str, Word]] = []
    letters = ""
    at = 0
    while at < len(arguments):
        word = arguments[at]
        at += 1
        if word == "--":
            operands += arguments[at:]
            break
        if not word.startswith(("-", "+")) or len(word) == 1:
            operands += [word, *arguments[at:]]
            break
        for place, letter in enumerate(word[1:], 1):
            letters += letter
            if letter in valued:
                rest = word[place + 1:]
                if not rest and at < len(arguments):
                    rest, at = arguments[at], at + 1
                values.append((letter, Word(rest)))
                break
    return operands, values, letters


def _printf_targets(arguments: list[Word]) -> list[Word]:
    """The variable `printf -v` writes (`-v name`, `-vname`): printf takes its options before its format."""
    options = []
    at = 0
    while at < len(arguments) and arguments[at].startswith("-") and len(arguments[at]) > 1:
        word = arguments[at]
        at += 1
        if word == "--":
            break
        if word.startswith("-v"):
            if not word[2:] and at < len(arguments):
                options.append(arguments[at])
                at += 1
            else:
                options.append(Word(word[2:]))
    return options


def _named(words: Iterable[Word]) -> list[str]:
    """The variables the words name as targets: `name` or `name[subscript]`, and UNSPELLED_NAME for a word an
    expansion makes. A word that is neither names none (the builtin would refuse it)."""
    names = []
    for word in words:
        base, _, rest = word.partition("[")
        if NAME.fullmatch(base) and (not rest or word.endswith("]")):
            names += [base, *_arithmetic_targets(rest[:-1])]       # the subscript is an arithmetic expression
        elif RUNTIME.search(word) or getattr(word, "expands", False):
            names.append(UNSPELLED_NAME)
    return names


def _written(names: Iterable[str], depth: int, *, unread: bool = True) -> Iterator[Step]:
    """A step for each name a builtin writes: an opaque one for a name the line does not spell, else the name set to
    a value the line does not spell (`unset` leaves it empty: no value)."""
    for name in names:
        if name == UNSPELLED_NAME:
            yield Step("opaque", "", depth > 0)
        else:
            yield Step("set", f"{name}={UNREAD_VALUE if unread else ''}", depth > 0, removes=not unread)


def _expanded(text: str, depth: int) -> Iterator[Step]:
    """The steps of what the shell writes as it expands a word: a `${name:=word}` and an arithmetic expansion
    (`$(( ))`, `$[ ]`). A word with no expansion in it (single quotes) writes nothing."""
    if isinstance(text, Word) and not text.expands:
        return
    targets = [UNSPELLED_NAME if indirect else name for indirect, name in EXPANSION_TARGET.findall(str(text))]
    for span in _arithmetic_spans(str(text)):
        targets += _arithmetic_targets(span)
    yield from _written(targets, depth)


def _arithmetic_spans(text: str) -> Iterator[str]:
    """The arithmetic inside each `$(( ))` and `$[ ]` of a text, the brackets matched."""
    for opener, up, down in (("$((", "(", ")"), ("$[", "[", "]")):
        start = text.find(opener)
        while start != -1:
            depth = 0
            for place in range(start + len(opener) - 1, len(text)):
                depth += text[place] == up
                depth -= text[place] == down
                if depth == 0:
                    break
            else:
                place = len(text)
            end = place - 1 if opener == "$((" else place
            yield text[start + len(opener):end]
            start = text.find(opener, start + 1)


def _arithmetic_text(tokens: list[tuple]) -> str:
    """The text of the arithmetic a `((` opens, from the tokens after it up to its `))`: words keep a space between
    them, an operator the lexer made a token of (`<<`, `|`, `&`) is glued to what stands by it."""
    depth = 2
    text = ""
    previous_word = False
    for token in tokens:
        if token[0] == "control" and token[1] in "()":
            depth += 1 if token[1] == "(" else -1
            if depth == 0:
                break
        if token[0] == "word":
            text += (" " if previous_word else "") + str(token[1])
            previous_word = True
        elif token[0] in ("control", "redirect"):
            text += str(token[1])
            previous_word = False
    return text


def _arithmetic_targets(text: str) -> list[str]:
    """The variables an arithmetic expression assigns (`=`, `+=`, `<<=`, `++`, ...; not a comparison), and
    UNSPELLED_NAME once for a target an expansion spells."""
    names = [first or second for first, second in ARITHMETIC_TARGET.findall(text)]
    return [*names, UNSPELLED_NAME] if ARITHMETIC_UNSPELLED.search(text) else names


# --- what each variable may hold, command by command ----------------------------------------------------------------

#: A command as area-guard.py cuts one: (words, redirections as (operator, word), here-string, the operator ending it).
Command = tuple[list[str], list[tuple[str, str]], "str | None", str]
#: The operators after which a command runs only as the one before came out, those that put the command after them
#: in a shell of its own, and those that put the command before them there.
CONDITIONAL = frozenset({"&&", "||"})
PIPED_AFTER = frozenset({"|", "|&"})
APART_BEFORE = PIPED_AFTER | {"&"}
#: The words that may stand before the first word of a command, a `{` aside.
BEFORE_COMMAND = frozenset({"!", "do", "then", "else", "elif", "if", "time", "while", "until"})
#: The words that open and close a block whose commands may not run, or run over again.
BLOCKS_OPEN = frozenset({"case", "for", "if", "select", "until", "while"})
BLOCKS_CLOSE = frozenset({"done", "esac", "fi"})
#: A use of a variable in a word: `$name`, `${name}`, `${name[0]}`, `${name[@]}`.
HELD_USE = re.compile(r"\$\{([A-Za-z_]\w*)(?:\[(\d+|[@*])\])?\}|\$([A-Za-z_]\w*)")
#: An array set to a list of words written out, as the line spells it.
ARRAY_LITERAL = re.compile(r"(?<![\w$.-])([A-Za-z_]\w*)=\(([^()]*)\)")
#: What stands in a value the line does not show.
NOT_SPELLED = re.compile(r"[$`]")
#: A `%` conversion of a printf format, and what ends a line of what echo and printf write.
CONVERSION = re.compile(r"%[-+ #0-9.*]*[bdiqsu]")
WRITTEN_BREAK = re.compile(r"\\n|\n")
#: The options of `xargs` that hand its input over a round at a time, and those that put it where a word stands.
XARGS_ROUNDS = ("-n", "-L", "-l", "--max-args", "--max-lines")
XARGS_REPLACE = ("-I", "-J", "-i", "--replace")


def printed_lines(words: Sequence[str]) -> list[str]:
    """The lines an `echo` or a `printf` of these words writes out, as far as the words spell them."""
    name = os.path.basename(words[0]) if words else ""
    args = list(words[1:])
    if name == "echo":
        while args and re.fullmatch(r"-[neE]+", args[0]):
            args.pop(0)
        text = " ".join(args)
    elif name == "printf":
        args = args[1:] if args[:1] == ["--"] else args
        if not args or args[0] == "-v":
            return []
        template, given = args[0], args[1:]
        takes = len(CONVERSION.findall(template))
        if not takes:
            text = template
        else:
            rounds = []
            for at in range(0, max(len(given), 1), takes):
                handed = iter(given[at:at + takes])
                rounds.append(CONVERSION.sub(lambda _: next(handed, ""), template))
            text = "".join(rounds)
    else:
        return []
    return [line for line in WRITTEN_BREAK.split(text) if line.strip()]


def _bare(words: Sequence[str]) -> list[str]:
    """The words of a command past the keywords and the `{` before its first word."""
    at = 0
    while at < len(words) and (words[at] == "{" or words[at] in BEFORE_COMMAND):
        at += 1
    return list(words[at:])


class _Frame(NamedTuple):
    """A stretch of commands whose assignments stand apart: a function's body, or a `{ }` group."""

    function: str               # the function's name, "" for a group
    start: int                  # the command that opens it
    end: int                    # the command that closes it
    values: dict[str, str]      # what was held as it opened
    also: dict[str, tuple[str, ...]]
    own: set[str]               # the names the body declares its own


class HeldValues:
    """What each variable may hold as the commands of a line are read in order, as the shell keeps it: a function's
    definition sets nothing, and a call of it sets what its body does but for what the body declares its own; a
    `{ }` group sets for what follows unless it runs in a shell of its own. A `( )` subshell is the reader's to
    open and close (snapshot, restore).

    `values` holds the value of each name, `also` what else it may hold where that cannot be told: after a
    condition, after a `local` that may not run, for what a file sourced may set, and for the variable of a loop
    over words written out, of which opened_loops.MOST_WORDS are followed. A value the line does not spell is held by
    no name, but where a sourced file may have set the name: then `values` keeps the use itself (`${name}`).

    `begin(at)` before the command `at` is read, `end(at)` after it. A reader that works values out itself writes
    `values` and tells `writing` first; one that does not calls `read`."""

    def __init__(self, commands: Sequence[Command], line: str = "", fed: Sequence[tuple[str, str]] = ()) -> None:
        self.commands = commands
        self.values: dict[str, str] = {}
        self.also: dict[str, tuple[str, ...]] = {}
        self.arrays: dict[str, list[str]] = {}
        self.sourced_texts: list[str] = []      # the files sourced so far whose assignments were read
        self.sourced_names: set[str] = set()    # the names a sourced file may have set
        self._frames: list[_Frame] = []
        self._functions: dict[str, tuple[dict[str, str], dict[str, tuple[str, ...]], set[str]]] = {}
        self._opens: dict[int, list[tuple[str, int]]] = {}   # where a frame opens: (function's name or "", its end)
        self._loops: dict[int, int] = {}                    # where a loop opens: the command of its `done`
        self._inside: list[int] = []                        # of each command, how many blocks hold it
        self._heredocs: dict[int, list[str]] = {}           # the bodies fed to the command
        self._literals: dict[str, list[list[str]]] = {}
        for name, listed in ARRAY_LITERAL.findall(line):
            try:
                self._literals.setdefault(name, []).append(shlex.split(listed, comments=True))
            except ValueError:
                pass
        self._outline([body for _, body in fed])

    def _outline(self, bodies: list[str]) -> None:
        """Where the function bodies, the `{ }` groups and the loops of the commands open and close."""
        braces: list[tuple[int, str]] = []
        loops: list[int] = []
        named = ""          # the function whose `( )` was just read
        depth = 0
        for at, (words, redirects, _, ended_by) in enumerate(self.commands):
            for operator, _ in redirects:
                if operator in ("<<", "<<-") and bodies:
                    self._heredocs.setdefault(at, []).append(bodies.pop(0))
            self._inside.append(depth)
            keyword = next((word for word in words if word in BLOCKS_OPEN or word not in BEFORE_COMMAND | {"{"}), "")
            if keyword in BLOCKS_OPEN:
                depth += 1
                if keyword != "if" and keyword != "case":
                    loops.append(at)
            elif keyword in BLOCKS_CLOSE:
                depth = max(depth - 1, 0)
                if keyword == "done" and loops:
                    self._loops[loops.pop()] = at
            if words[:1] == ["function"] and words[2:3] == ["{"]:
                named, opened = words[1], 1
            else:
                opened = sum(1 for word in itertools.takewhile(lambda w: w == "{" or w in BEFORE_COMMAND, words)
                             if word == "{")
            for _ in range(opened):
                braces.append((at, named))
                named = ""
            if words[:1] == ["}"] and braces:
                start, function = braces.pop()
                self._opens.setdefault(start, []).append((function, at))
            if words and ended_by == "(" and at + 1 < len(self.commands) and not self.commands[at + 1][0] \
                    and self.commands[at + 1][3] == ")":
                named = words[-1]
            elif words and not opened:
                named = ""
        for frames in self._opens.values():
            frames.sort(key=lambda frame: -frame[1])     # the outer one opens first

    # --- the frames ---------------------------------------------------------------------------------------------

    def begin(self, at: int) -> None:
        for function, end in self._opens.get(at, []):
            self._frames.append(_Frame(function, at, end, dict(self.values), dict(self.also), set()))

    def end(self, at: int) -> None:
        while self._frames and self._frames[-1].end <= at:
            frame = self._frames.pop()
            if frame.function:
                made = {name: value for name, value in self.values.items()
                        if name not in frame.own and frame.values.get(name) != value}
                also = {name: each for name, each in self.also.items() if name in made}
                gone = {name for name in frame.values if name not in self.values and name not in frame.own}
                self._functions[frame.function] = (made, also, gone)
                self.restore((frame.values, frame.also))
            elif self._apart(at, frame.start):
                self.restore((frame.values, frame.also))
            elif self._conditional(frame.start):
                for name, value in frame.values.items():
                    if self.values.get(name) != value:
                        self._may_also(name, value)

    def _apart(self, at: int, start: int) -> bool:
        """Whether the commands from `start` to `at` ran in a shell of their own: in a pipe or in the background."""
        return self.commands[at][3] in APART_BEFORE or (start > 0 and self.commands[start - 1][3] in PIPED_AFTER)

    def _conditional(self, at: int) -> bool:
        """Whether the command `at` runs only as another came out: after `&&` or `||`, or inside a block. The `{ }`
        a call's body is written in (calls.function_calls) stands as the call does."""
        if self.commands[at][0][:2] == ["{", ":"] and at >= 2 and self.commands[at - 2][3] in CONDITIONAL:
            return True
        return self._inside[at] > 0 or (at > 0 and self.commands[at - 1][3] in CONDITIONAL)

    def snapshot(self) -> tuple[dict[str, str], dict[str, tuple[str, ...]]]:
        return dict(self.values), dict(self.also)

    def restore(self, held: tuple[dict[str, str], dict[str, tuple[str, ...]]]) -> None:
        """Hold again what `snapshot` gave, in the same dicts: a reader keeps them."""
        for kept, given in zip((self.values, self.also), held):
            kept.clear()
            kept.update(given)

    # --- the values ---------------------------------------------------------------------------------------------

    def may_not_run(self, at: int) -> bool:
        """Whether the command `at` may not run, or runs in a shell of its own."""
        return self._conditional(at) or self._apart(at, at)

    def _may_also(self, name: str, value: str) -> None:
        if name not in self.values:
            self.values[name] = value
        elif value != self.values[name] and value not in self.also.get(name, ()):
            self.also[name] = (*self.also.get(name, ()), value)[:opened_loops.MOST_WORDS - 1]

    def writing(self, at: int, name: str, *, own: bool = False, maybe: bool = False) -> None:
        """Say that the command `at` writes `name`, before the value is put in `values`. With `own` the body it
        stands in declares it its own (`local`). With `own` or `maybe`, a command that may not run keeps what the
        name held beside what it is given."""
        if own:
            body = next((frame for frame in reversed(self._frames) if frame.function), None)
            if body is not None:
                body.own.add(name)
        if (own or maybe) and self._conditional(at):
            if name in self.values:
                self.also[name] = tuple(dict.fromkeys((*self.also.get(name, ()), self.values[name])))
        else:
            self.also.pop(name, None)
        self.arrays.pop(name, None)

    def hold(self, at: int, name: str, given: Sequence[str], *, own: bool = False, maybe: bool = True) -> None:
        """The command `at` gives `name` one of the values of `given`; with none, one the line does not spell."""
        self.writing(at, name, own=own, maybe=maybe)
        kept = self.also.pop(name, ())
        values = list(dict.fromkeys([*given, *kept]))[:opened_loops.MOST_WORDS]
        if not values:
            self.values.pop(name, None)
            return
        self.values[name] = values[0]
        if values[1:]:
            self.also[name] = tuple(values[1:])

    def settle(self, name: str, others: Sequence[str] = ()) -> None:
        """After a reader wrote `name`: keep `others` as what it may hold besides, and where the reader spelled no
        value but the name may still hold one, hold that."""
        for other in others:
            self._may_also(name, other)
        if name not in self.values and name in self.also:
            first, *rest = self.also.pop(name)
            self.values[name] = first
            if rest:
                self.also[name] = tuple(rest)

    def other_fillings(self, text: str, fill: Callable[[str], str]) -> list[str]:
        """`fill(text)` for each other value a name `text` uses may hold."""
        out = []
        for round_at, _ in enumerate(self.each_value([text])):
            if round_at:
                out.append(fill(text))
        return out

    def each_value(self, texts: Sequence[str]) -> Iterator[None]:
        """Once with `values` as it is, and then once for each other value a name `texts` uses may hold, put in
        `values` for that round: one name at a time."""
        others = [(name, other) for name in self.also for other in self.also[name]
                  if any(re.search(rf"\$\{{?{name}(?!\w)", text) for text in texts)]
        yield
        for name, other in others:
            kept = self.values.get(name)
            self.values[name] = other
            try:
                yield
            finally:
                if kept is None:
                    self.values.pop(name, None)
                else:
                    self.values[name] = kept

    def called(self, at: int, program: str) -> None:
        """A call of a function of the line sets what its body set."""
        made, also, gone = self._functions.get(program, ({}, {}, set()))
        if not (made or gone) or self._apart(at, at):
            return
        conditional = self._conditional(at)
        for name, value in made.items():
            before = self.values.get(name)
            self.values[name] = value
            self.also.pop(name, None)
            for other in (*also.get(name, ()), *([before] if conditional and before is not None else [])):
                self._may_also(name, other)
        for name in () if conditional else gone:
            self.values.pop(name, None)
            self.also.pop(name, None)

    # --- the words written out ----------------------------------------------------------------------------------

    def sourced_fillings(self, word: str, fill: Callable[[str], str]) -> list[str]:
        """`fill(word)` for each other value, where `word` uses a name a sourced file may have set."""
        if not any(re.search(rf"\$\{{?{name}(?!\w)", word) for name in self.sourced_names):
            return []
        return self.other_fillings(word, fill)

    def holds(self, word: str) -> bool:
        """Whether `word` uses a variable whose value is held."""
        return "$" in word and any((found[1] or found[3]) in self.values or (found[1] or found[3]) in self.arrays
                                   for found in HELD_USE.finditer(word))

    def variants(self, words: Sequence[str], keep: Sequence[int] = ()) -> list[list[str]]:
        """`words` with the held values written out, once for each choice the held values leave, an array's `[@]`
        standing alone as its elements. The words at `keep` are left as they are."""
        used = [word for at, word in enumerate(words) if at not in keep and self.holds(word)]
        if not used:
            return [list(words)]
        names = list(dict.fromkeys(name for word in used for found in HELD_USE.finditer(word)
                                   if (name := found[1] or found[3]) in self.values))
        choices = itertools.product(*([self.values[name], *self.also.get(name, ())] for name in names))
        out = []
        for choice in itertools.islice(choices, opened_loops.MOST_COMMANDS):
            written = dict(zip(names, choice))
            filled: list[str] = []
            for at, word in enumerate(words):
                if at in keep or "$" not in word:
                    filled.append(word)
                elif (whole := HELD_USE.fullmatch(word)) and whole[2] in ("@", "*") and whole[1] in self.arrays:
                    filled += self.arrays[whole[1]]
                else:
                    filled.append(HELD_USE.sub(lambda found: self._used(found, written), word))
            out.append(filled)
        return out

    def _used(self, found: re.Match, written: dict[str, str]) -> str:
        name, place = found[1] or found[3], found[2]
        if name in self.arrays:
            elements = self.arrays[name]
            if place in ("@", "*"):
                return " ".join(elements)
            at = int(place or 0)
            return elements[at] if at < len(elements) else found[0]
        return written.get(name, found[0]) if place is None else found[0]

    def written_out(self, word: str) -> list[str]:
        """What `word` may stand for, as far as the line spells it."""
        return [each[0] for each in self.variants([word]) if len(each) == 1 and not NOT_SPELLED.search(each[0])]

    # --- what a command reads that the line spells ----------------------------------------------------------------

    def _printed(self, at: int) -> list[str]:
        """The lines the command `at` writes out, when it is an `echo` or a `printf`."""
        bare = _bare(self.commands[at][0])
        if bare[:1] == ["done"]:
            bare = bare[1:]             # `done < <(echo …)`: the words of the substitution stand on the `done`
        return [line for each in self.variants(bare) for line in printed_lines(each)]

    def input_of(self, at: int) -> list[str]:
        """The lines the command `at` reads on its standard input, where the line spells them: from a here-string,
        a heredoc, an `echo` or a `printf` piped or substituted into it, or into a loop or a group that holds it."""
        holders = {at: [at]}
        for start, end in self._loops.items():
            if start <= at <= end:
                holders[start] = [start, end]
        for start, frames in self._opens.items():
            for function, end in frames:
                if not function and start <= at <= end:
                    holders.setdefault(start, [start]).append(end)
        for start in sorted(holders, reverse=True):      # the innermost first
            if start > 0 and self.commands[start - 1][3] in PIPED_AFTER:
                return self._printed(start - 1)
            for each in dict.fromkeys(holders[start]):
                _, redirects, here, _ = self.commands[each]
                lines = [line for body in self._heredocs.get(each, []) for line in body.splitlines()]
                lines += here.splitlines() if here is not None else []
                lines += self._printed(each) if ("<", "<(") in redirects else []
                if lines:
                    return [filled for line in lines for filled in self.written_out(line)]
        return []

    def xargs_calls(self, at: int, before: Sequence[str], call: Sequence[str]) -> list[list[str]]:
        """The calls `xargs` (among `before`, the words ahead of the program) makes of `call` with the words it
        reads, where the line spells them."""
        start = next((place for place, word in enumerate(before) if os.path.basename(word) == "xargs"), None)
        lines = [] if start is None else self.input_of(at)
        given = [word for line in lines for word in line.split()]
        if not given:
            return []
        options = list(before[start + 1:])
        for place, option in enumerate(options):
            if option.startswith(XARGS_REPLACE):
                attached = option[2:] if option[:2] in ("-I", "-J") else ""
                after = options[place + 1] if option in ("-I", "-J") and place + 1 < len(options) else ""
                mark = attached or after or "{}"
                return [[word.replace(mark, line.strip()) for word in call]
                        for line in lines[:opened_loops.MOST_WORDS]]
        if any(option.startswith(XARGS_ROUNDS) for option in options):
            return [[*call, word] for word in given[:opened_loops.MOST_WORDS]]
        return [[*call, *given[:opened_loops.MOST_COMMANDS]]]

    # --- what a sourced file sets ---------------------------------------------------------------------------------

    def sourced(self, at: int, words: Sequence[str], here: str) -> None:
        """When the command `at`, whose words from its program on are `words`, sources a file from the folder `here`:
        hold what the file spells it may set beside what each name held before. The file is one the disk holds or the
        line writes, named by the line or by a value held; it is opened only where a later command uses a variable."""
        if len(words) < 2 or words[0] not in SOURCING or not self._uses_after(at):
            return
        for name in self.written_out(words[1]):
            for target, value in self._file_values(name, here, dict(self.values), followed=False):
                if target not in self.values:
                    self.values[target] = f"${{{target}}}"      # what it held before, which the line does not spell
                self._may_also(target, value)
                self.sourced_names.add(target)

    def _uses_after(self, at: int) -> bool:
        """Whether a command after `at` uses a variable."""
        return any("$" in word for words, redirects, here, _ in self.commands[at + 1:]
                   for word in (*words, *(target for _, target in redirects), here or "")) \
            or any("$" in body for place, bodies in self._heredocs.items() if place > at for body in bodies)

    def _file_values(self, name: str, here: str, known: dict[str, str], *,
                     followed: bool) -> Iterator[tuple[str, str]]:
        """(name, value) of each assignment the file `name` spells out, under a condition or in a function too, and
        those of a file it sources in turn (one step: not where `followed`). `known` is what is held as it runs."""
        text = texts.text(name, here, judged_line.current())
        if text is None:
            return
        self.sourced_texts.append(text)
        for step in steps(text):
            if step.handed:
                continue
            if step.kind == "opaque" and step.word and not followed:
                if not NOT_SPELLED.search(inner := _spelled_value(step.word, known)):
                    yield from self._file_values(inner, here, known, followed=True)
            elif step.kind == "set" and not step.before and not step.removes:
                target, _, value = step.word.partition("=")
                added, target = target.endswith("+"), target.rstrip("+")
                if not NAME.fullmatch(target):
                    continue
                value = _spelled_value(value, known)
                if added:
                    value = known.get(target, "$") + value
                if NOT_SPELLED.search(value):
                    known.pop(target, None)
                elif value:
                    known[target] = value
                    yield target, value

    # --- reading a command ----------------------------------------------------------------------------------------

    def read(self, at: int, here: str = "") -> None:
        """Hold what the command `at` sets: an assignment on its own or after `export` and the like, an array, the
        variable of a `for` loop, the names `read` takes; a name written another way is held no more. With `here`,
        the folder the command stands in, what a file it sources spells is held too (`sourced`). What `eval` sets is
        not read, so what was held before it is held after it."""
        words, _, _, ended_by = self.commands[at]
        bare = _bare(words)
        ahead = sum(1 for _ in itertools.takewhile(ASSIGNMENT.fullmatch, bare))
        if ahead < len(bare):
            bare = bare[ahead:]     # what stands before a program (`IFS= read`) sets nothing for what follows
        if not bare:
            return
        head = os.path.basename(bare[0])
        if head in SOURCING and here:
            self.sourced(at, bare, here)
        elif ended_by == "(" and bare[-1].endswith("=") and NAME.fullmatch(name := bare[-1].rstrip("+=")):
            listed = self._literals.get(name)
            self.writing(at, name)
            self.values.pop(name, None)
            if listed and not bare[-1].endswith("+="):
                self.arrays[name] = [filled for word in listed.pop(0) for filled in self.written_out(word)]
        elif head in LOOPS and len(bare) > 2 and bare[2] == "in":
            items: list[str] = []
            for word in bare[3:]:
                if "$" not in word:
                    items.append(word)
                    continue
                for each in self.variants([word]):
                    # what a variable holds is cut at its blanks, as an unquoted use of it is
                    items += [part for filled in each if not NOT_SPELLED.search(filled) for part in filled.split()]
            self.hold(at, bare[1], items, maybe=False)
        elif head == "read":
            self._read_builtin(at, bare[1:])
        elif head in ("unset", "printf", "mapfile", "readarray", "getopts", "let"):
            for step in _builtin_steps(head, [Word(word) for word in bare[1:]], 0):
                if step.kind == "set":
                    self.hold(at, step.word.partition("=")[0], [], maybe=False)
        else:
            self._assigned(at, bare)

    def _assigned(self, at: int, words: list[str]) -> None:
        declares = words[0] in DECLARING
        own = declares and words[0] not in ("export", "readonly") \
            and not any(word.startswith("-") and "g" in word for word in words[1:])
        operands = [word for word in words[declares:] if not (declares and word.startswith(("-", "+")))]
        if not operands or not all(ASSIGNMENT.fullmatch(word) or (declares and NAME.fullmatch(word))
                                   for word in operands):
            return
        for word in operands:
            name, equals, value = word.partition("=")
            added = name.endswith("+")
            name = name.rstrip("+").partition("[")[0]
            if equals:
                self.hold(at, name, [] if added else self.written_out(value), own=own)
            elif own:
                self.hold(at, name, [], own=True)

    def _read_builtin(self, at: int, arguments: list[str]) -> None:
        names, _, _ = _options([Word(word) for word in arguments], READ_VALUED)
        names = [str(name) for name in names if NAME.fullmatch(name)] or ["REPLY"]
        lines = self.input_of(at)
        for place, name in enumerate(names):
            if len(names) == 1:
                given = [line.strip() for line in lines]
            else:
                parts = [line.split(None, len(names) - 1) for line in lines]
                given = [each[place] for each in parts if place < len(each)]
            self.hold(at, name, [each for each in given if each], maybe=False)


def _spelled_value(value: str, known: dict[str, str]) -> str:
    """A value of a file's assignment with the home folder and the names of `known` written out."""
    value = os.path.expanduser(value) if value.startswith("~/") else value
    known = {"HOME": os.path.expanduser("~"), **known}
    return HELD_USE.sub(
        lambda found: known.get(found[1] or found[3], found[0]) if found[2] is None else found[0], value)
