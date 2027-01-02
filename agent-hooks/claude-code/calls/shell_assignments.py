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

import functools
import itertools
import os
import re
import shlex
from collections.abc import Callable, Hashable, Iterable, Iterator, Sequence
from typing import NamedTuple

import code_options
import opened_loops
from calls.languages import SHELL, language_of
from shell_commands import ASSIGNMENT, HEADERS, LEADS, NESTED, RUNTIME, WRITES, Word, _tokens, for_shell, program_of
from later import later_pattern
from path_forms import base_name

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
ARITHMETIC_TARGET = later_pattern(rf"(?<![\w$\]])({NAME.pattern})\s*(?:\[[^\]]*\]\s*)?{ARITHMETIC_OPERATOR}"
                               rf"|(?:\+\+|--)\s*({NAME.pattern})")
#: The same for a target an expansion spells (`$n = 1`, `${a}++`, `` `cmd` = 1 ``).
ARITHMETIC_UNSPELLED = later_pattern(rf"(?:\$\w+|\$\{{[^}}]*\}}|`[^`]*`)\s*(?:\[[^\]]*\]\s*)?{ARITHMETIC_OPERATOR}")
#: An expansion that assigns: `${name:=word}`, `${name=word}`, `${name[sub]:=word}`; `${!name:=word}` assigns to
#: the variable `name` holds the name of.
EXPANSION_TARGET = re.compile(rf"\$\{{(!?)({NAME.pattern})(?:\[[^\]]*\])?:?=")
#: `${name:=value}`, `${name=value}`: the name and the value, which may itself use a variable.
DEFAULT_SET = re.compile(rf"\$\{{({NAME.pattern}):?=((?:\$\{{[^{{}}]*\}}|[^{{}}])*)\}}")
#: A word that assigns an element of an array (`name[sub]=value`, `name[sub]+=value`).
ELEMENT_ASSIGNMENT = re.compile(rf"({NAME.pattern})\[(.*)\]\+?=.*", re.S)
#: What may stand before a loop's variable or a coprocess's name: the words that begin a compound command.
LOOPS = frozenset({"for", "select"})


class Step(NamedTuple):
    """One thing a command line does that bears on what a variable holds."""

    kind: str           # "set", "move" (a builtin of MOVING), "opaque" (`eval`, `source`) or "function" (one is defined)
    word: str           # the assignment; the folder a move names, "~" where it names none
    handed: bool        # in a command line the line hands on: a substitution, `-c`, `eval`, a heredoc, a file
    before: str = ""    # for an assignment that stands before a program (`X=1 git push`): that program's words, as a line
    removes: bool = False   # a "set" that takes the name away (`unset`): it gives it no value


def steps(line: str, depth: int = 0, written: dict[str, list[str]] | None = None) -> Iterator[Step]:
    """Each Step of `line`, in the order it is read. A line with an unclosed quote gives none: the shell runs no such
    line. `written` is the text the line around this one has written to files, by file name."""
    if depth == 0 and written is None:
        return iter(_line_steps(line))
    return _read_steps(line, depth, written)


@functools.lru_cache(maxsize=None)
def _line_steps(line: str) -> tuple[Step, ...]:
    """steps of a whole line, read once a call of the hook: it reads nothing but the line, and several readers ask it
    of the same one."""
    return tuple(_read_steps(line, 0, None))


def _read_steps(line: str, depth: int, written: dict[str, list[str]] | None) -> Iterator[Step]:
    """steps, read."""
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
    name = base_name(program[0]) if program else ""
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
        name = base_name(program[0])
        yield from _builtin_steps(name, program[1:], depth)
        codes += _callbacks(name, program[1:])
        if name in DECLARING:
            yield from (Step("set", str(word), depth > 0) for word in program[1:] if ASSIGNMENT.fullmatch(word))
        elif name in MOVING:
            named = (str(word) for word in program[1:] if word == "-" or not word.startswith("-"))
            yield Step("move", "~" if name == "popd" else next(named, "~"), depth > 0)
        elif name == "eval" or name in SOURCING:
            yield Step("opaque", "", depth > 0)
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
#: The same with `{`: the words a `{ }` group is opened behind.
BEFORE_GROUP = BEFORE_COMMAND | {"{"}
#: The words that open and close a block whose commands may not run, or run over again.
BLOCKS_OPEN = frozenset({"case", "for", "if", "select", "until", "while"})
BLOCKS_CLOSE = frozenset({"done", "esac", "fi"})
#: A use of a variable in a word: `$name`, `${name}`, `${name[0]}`, `${name[@]}`.
HELD_USE = re.compile(r"\$\{([A-Za-z_]\w*)(?:\[(\d+|[@*])\])?\}|\$([A-Za-z_]\w*)")
#: A use of an element of an array, whatever its subscript: `${name[1]}`, `${name[$n]}`, `${name[@]}`.
ELEMENT_USE = re.compile(r"\$\{([A-Za-z_]\w*)\[([^\]]*)\]\}")
#: What ends a word of the lines `xargs` reads, a NUL or a tab spelled for printf included.
WORD_ENDS = re.compile(r"\\[0t]|\s+")
#: An array set to a list of words written out, as the line spells it.
ARRAY_LITERAL = re.compile(r"(?<![\w$.-])([A-Za-z_]\w*)=\(([^()]*)\)")
#: What stands in a value the line does not show.
NOT_SPELLED = re.compile(r"[$`]")
#: A word a line spells for a name, given where it has no value (`-`, `=`) or has one (`+`). Of a positional parameter
#: only the last is read here: what it holds without one is told by the words handed on (arguments).
SPELLED_DEFAULT = re.compile(r"\$\{([A-Za-z_]\w*|\d+(?=:?\+))(:?[-=+])([^}$`]*)\}")
#: A word of a command that prints what it spells: nothing in it is filled in as the line runs.
_LITERAL_WORD = r"""(?:"[^"$`\\]*"|'[^'$`]*'|[^\s"'$`\\;&|<>()*?#]+)"""
_PRINTING = rf"(?:echo|printf)(?:[ \t]+{_LITERAL_WORD})+"
#: A name given what a substitution prints, where the line spells all of it (group 1: up to the substitution).
_ASSIGNED = r"""((?<![\w$.-])[A-Za-z_]\w*\+?="?)"""
ASSIGNED_PRINT = re.compile(_ASSIGNED + rf"(?:\$\(\s*({_PRINTING})\s*\)|`({_PRINTING})`)")
ASSIGNED_PATH = re.compile(_ASSIGNED + rf"\$\(\s*(?:realpath|readlink[ \t]+-f)[ \t]+(?:--[ \t]+)?({_LITERAL_WORD})\s*\)")
ASSIGNED_FOLDER = re.compile(_ASSIGNED + r"(\$\(\s*(?:dirname|cd)\s[^()`]*\))")
PLAIN_VALUE = re.compile(r"[\w@%+=:,./~-]+")
#: What a reading that follows positional parameters and array slices has something to follow in: a `set` that gives
#: words, where a command stands, beside a use of them, or an array made from another.
SET_WORDS = re.compile(r"""(?:^|[;&|\n({'"]|\b(?:do|then|else))[ \t]*set[ \t]+"""
                       r"""(?:(?:[^;&|<>\n]*[ \t])?--(?=\s)|[^-+\s;&|<>])""")
COPIED = re.compile(r"""=\([^()]*\$\{[A-Za-z_]\w*\[[@*]\]""")
USES_WORDS = re.compile(r"""\$\{?[1-9@*]|\bfor[ \t]+\w+[ \t]*(?:;|\n)""")
SLICED = re.compile(r"\$\{([A-Za-z_]\w*)\[[@*]\](?::(\d+))?\}")
#: A positional parameter: `$1` `${1}` `${1%/}` `${1:-x}` `$@` `${@}` `$*` `${@:2}`.
POSITION = re.compile(r"\$(?:(?P<digit>[1-9])|\{(?P<braced>[1-9])(?:(?P<slash>%/)|:?-[^}$`]*)?\}"
                      r"|[@*]|\{[@*](?::(?P<first>[1-9]\d*))?\})")
#: A `%` conversion of a printf format, and what ends a line of what echo and printf write.
CONVERSION = re.compile(r"%[-+ #0-9.*]*[bdiqsu]")
WRITTEN_BREAK = re.compile(r"\\n|\n")
#: The options of `xargs` that hand its input over a round at a time, and those that put it where a word stands.
XARGS_ROUNDS = ("-n", "-L", "-l", "--max-args", "--max-lines")
XARGS_REPLACE = ("-I", "-J", "-i", "--replace")


def printed_lines(words: Sequence[str]) -> list[str]:
    """The lines an `echo` or a `printf` of these words writes out, as far as the words spell them."""
    name = base_name(words[0]) if words else ""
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


@functools.lru_cache(maxsize=None)
def spelled_out(line: str) -> str:
    """`line` with each value a name is given by a substitution written as what it prints, where the line spells all
    of it: `$(echo …)`, `$(printf …)`, `$(dirname …)`, `$(cd X && pwd)`, `$(realpath …)`. Any other stays."""
    from calls.arguments import DIRNAME, ENTERED     # it imports this module

    def printed(found: re.Match) -> str:
        try:
            lines = printed_lines(shlex.split(found[2] or found[3]))
        except ValueError:
            return found[0]
        return found[1] + lines[0] if len(lines) == 1 and PLAIN_VALUE.fullmatch(lines[0]) else found[0]

    def resolved(found: re.Match) -> str:
        value = found[2].strip("\"'")
        return found[1] + value if PLAIN_VALUE.fullmatch(value) else found[0]

    def folder(found: re.Match) -> str:
        for pattern, worked in ((DIRNAME, lambda path: os.path.dirname(path) or "."), (ENTERED, str)):
            if whole := pattern.fullmatch(found[2]):
                value = worked(whole["quoted"] if whole["quoted"] is not None else whole["bare"])
                return found[1] + value if PLAIN_VALUE.fullmatch(value) else found[0]
        return found[0]

    if "=" not in line or "$(" not in line and "`" not in line:
        return line
    return ASSIGNED_FOLDER.sub(folder, ASSIGNED_PATH.sub(resolved, ASSIGNED_PRINT.sub(printed, line)))


@functools.lru_cache(maxsize=None)
def gives_words(line: str) -> bool:
    """Whether a line gives positional parameters it then uses, or takes a slice of an array: what only a reading
    that follows them (HeldValues.follows) writes out."""
    return bool(SET_WORDS.search(line) and USES_WORDS.search(line)) or COPIED.search(line) is not None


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


#: How many of the values a name held that are kept nowhere (Weigh) it goes on holding. In the whole hook one more
#: value adds about 11 ms to a use: four add under half a second to 60 conditional assignments and 20 uses.
MOST_UNKEPT = 4
#: What a reader says of a value a name held: what it stands for beside others, and whether it is never let go.
Weigh = Callable[[str], tuple[Hashable, bool]]


def _let_go(values: Sequence[str], weigh: Weigh) -> tuple[str, ...]:
    """Of `values`, oldest first, those still held: the oldest of those that stand for one another, every one that is
    never let go, and of the rest the oldest MOST_UNKEPT. Each use of a name is read once for each
    value it may hold, so a script that sets it under one condition after another would else be read without end."""
    first: dict[Hashable, tuple[str, bool]] = {}
    for value in values:
        stands, stays = weigh(value)
        first.setdefault(stands, (value, stays))
    spare = MOST_UNKEPT
    held = []
    for value, stays in first.values():
        if stays or spare > 0:
            held.append(value)
            spare -= not stays
    return tuple(held)


@functools.lru_cache(maxsize=None)
def _array_literals(line: str) -> dict[str, tuple[tuple[str, ...], ...]]:
    """The words of each array `line` writes out, by its name, read once for all the readers of the line."""
    found: dict[str, tuple[tuple[str, ...], ...]] = {}
    for name, listed in ARRAY_LITERAL.findall(line):
        try:
            found[name] = (*found.get(name, ()), tuple(shlex.split(listed, comments=True)))
        except ValueError:
            pass
    return found


class HeldValues:
    """What each variable may hold as the commands of a line are read in order, as the shell keeps it: a function's
    definition sets nothing, and a call of it sets what its body does but for what the body declares its own; a
    `{ }` group sets for what follows unless it runs in a shell of its own. A `( )` subshell is the reader's to
    open and close (snapshot, restore).

    `values` holds the value of each name, `also` what else it may hold where that cannot be told: after a
    condition, after a `local` that may not run, and for the variable of a loop over words written out, of which
    opened_loops.MOST_WORDS are followed. A value the line does not spell is held by no name.

    `begin(at)` before the command `at` is read, `end(at)` after it. A reader that works values out itself writes
    `values` and tells `writing` first; one that does not calls `read`."""

    def __init__(self, commands: Sequence[Command], line: str = "", fed: Sequence[tuple[str, str]] = ()) -> None:
        self.commands = commands
        self.values: dict[str, str] = {}
        self.also: dict[str, tuple[str, ...]] = {}
        self.unsure: set[str] = set()       # names a command that may not run was first to give a value
        self.arrays: dict[str, list[str]] = {}
        self.picked: dict[str, str] = {}    # the element each use of an array stands for in this round of each_value
        # a loop's variable: (what it held, what `$name` runs where it stands for the program), see runs_of
        self._runs: dict[str, tuple[tuple[str | None, ...], list[list[str]]]] = {}
        # a loop's variable: (what it held, each word of the loop as the one command line `$name` runs), see lines_of
        self._lines: dict[str, tuple[tuple[str | None, ...], list[list[str]]]] = {}
        self.refs: dict[str, str] = {}      # a name reference (`declare -n R=D`) and the name it stands for
        # a second reading, which only adds to the first, follows `set`, `shift` and array slices too
        self.follows = False
        self.positional: list[str] | None = None    # the words `set` gave, None where the line has given none
        self._replaced: dict[str, list[str]] = {}   # the elements an array held before it was last written
        self.weigh: Weigh | None = None     # a reader that weighs values says how (_let_go)
        self._frames: list[_Frame] = []
        self._functions: dict[str, tuple[dict[str, str], dict[str, tuple[str, ...]], set[str]]] = {}
        self._opens: dict[int, list[tuple[str, int]]] = {}   # where a frame opens: (function's name or "", its end)
        self._loops: dict[int, int] = {}                    # where a loop opens: the command of its `done`
        self._inside: list[int] = []                        # of each command, how many blocks hold it
        self._heredocs: dict[int, list[str]] = {}           # the bodies fed to the command
        # those not read yet: each reader of the line takes them off one by one
        self._literals = {name: list(written) for name, written in _array_literals(line).items()}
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
            keyword = ""
            for word in words:
                if word in BLOCKS_OPEN or word not in BEFORE_GROUP:
                    keyword = word
                    break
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
                opened = 0
                for word in words:
                    if word not in BEFORE_GROUP:
                        break
                    opened += word == "{"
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
        return self._inside[at] > 0 or self._ran_after(at) in CONDITIONAL

    def _ran_after(self, at: int) -> str:
        """The operator the command `at` runs after, "" for the first. What its substitutions run stands ahead of
        it as `( … ) ;` (area-guard's in_run_order), and is stepped over: `x && d=$(mktemp -d)` runs after the `&&`."""
        back = at - 1
        if any("$(" in word or "`" in word for word in self.commands[at][0]):
            while back > 0 and not self.commands[back][0] and self.commands[back - 1][3] == ")":
                back, depth = back - 1, 0
                while back >= 0:
                    ended_by = self.commands[back][3]
                    depth += (ended_by == ")") - (ended_by == "(")
                    if not depth:
                        break
                    back -= 1
                back -= 1
        return self.commands[back][3] if back >= 0 else ""

    def snapshot(self) -> tuple[dict[str, str], dict[str, tuple[str, ...]]]:
        return dict(self.values), dict(self.also)

    def restore(self, held: tuple[dict[str, str], dict[str, tuple[str, ...]]]) -> None:
        """Hold again what `snapshot` gave, in the same dicts: a reader keeps them."""
        for kept, given in zip((self.values, self.also), held):
            kept.clear()
            kept.update(given)

    # --- the values ---------------------------------------------------------------------------------------------

    def _may_also(self, name: str, value: str) -> None:
        if name not in self.values:
            self.values[name] = value
        elif value != self.values[name] and value not in (also := self.also.get(name, ())) \
                and len(also) < opened_loops.MOST_WORDS - 1:    # what writing kept past that many stays
            self.also[name] = (*also, value)

    def writing(self, at: int, name: str, *, own: bool = False, maybe: bool = False,
                weigh: Weigh | None = None) -> None:
        """Say that the command `at` writes `name`, before the value is put in `values`. With `own` the body it
        stands in declares it its own (`local`). With `own` or `maybe`, a command that may not run keeps what the
        name held beside what it is given: all of it, or with `weigh`, for a name that is not the body's own, as
        _let_go says."""
        if own:
            body = next((frame for frame in reversed(self._frames) if frame.function), None)
            if body is not None:
                body.own.add(name)
        if (own or maybe) and self._conditional(at):
            if name not in self.values:
                self.unsure.add(name)
            else:
                beside = tuple(dict.fromkeys((*self.also.get(name, ()), self.values[name])))
                self.also[name] = beside if own or weigh is None else _let_go(beside, weigh)
        else:
            self.also.pop(name, None)
            self.unsure.discard(name)
        if name in self.arrays:
            self._replaced[name] = self.arrays.pop(name)
        self._runs.pop(name, None)     # the lines a loop gave it, whatever it is given now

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
        self._through_refs(name)

    # --- written in a way the readers do not follow ---------------------------------------------------------------
    # `printf -v`, `mapfile`, `read` of a file, `+=` and a name reference give a name a value the readers above do
    # not hold it as. What they read it as stays as it is; what it held before, and what the line spells it is given,
    # stand beside (`also`), so that a use of the name is read for each of them too. Nothing is read in place of
    # anything: a line refused without this is refused with it.

    def _held(self, name: str) -> list[str]:
        """Every value `name` may hold."""
        return [*([self.values[name]] if name in self.values else []), *self.also.get(name, ())]

    def _beside(self, name: str, given: Sequence[str]) -> None:
        """`given` as what `name` may hold besides, ahead of what stands there."""
        values = tuple(dict.fromkeys(value for value in (*given, *self.also.get(name, ()))
                                     if value != self.values.get(name)))
        if values:
            self.also[name] = _let_go(values, self.weigh) if self.weigh else values[:opened_loops.MOST_WORDS]

    def _through_refs(self, name: str) -> None:
        """What `name` holds, beside what the other end of a name reference holds."""
        if name in self.refs:
            self._beside(self.refs[name], [value for value in self._held(name) if value != self.refs[name]])
        for ref, target in self.refs.items():
            if target == name:
                self._beside(ref, self._held(name))

    def _rewritten(self, at: int, name: str, given: Sequence[str], *, own: bool = False, maybe: bool = False) -> None:
        """The command `at` writes `name` as above, `given` being what the line spells it is given, none where it
        does not."""
        target = self.refs.get(name, name)
        before = self._held(target)
        self.hold(at, name, [], own=own, maybe=maybe)
        self._beside(target, [*given, *before])
        self._through_refs(target)

    def _printed_into(self, arguments: list[str]) -> list[str]:
        """What `printf -v` gives its variable, where the format is `%s` alone with one word."""
        at = 0
        while at < len(arguments) and arguments[at].startswith("-") and len(arguments[at]) > 1:
            at += 2 if arguments[at] == "-v" else 1
        rest = arguments[at:]
        return self.written_out(rest[1]) if len(rest) == 2 and rest[0] == "%s" else []

    def _mapped(self, at: int, arguments: list[str]) -> list[str]:
        """The first element `mapfile` takes from its input, where the line spells the input and no option moves
        where the elements go or which lines are taken."""
        _, values, _ = _options([Word(word) for word in arguments], MAPFILE_VALUED)
        if any(option in "Osn" for option, _ in values):
            return []
        return self.input_of(at)[:1]

    def settle(self, name: str, others: Sequence[str] = (), *, untold: bool = False) -> None:
        """After a reader wrote `name`: keep `others` as what it may hold besides, and where the reader spelled no
        value but the name may still hold one, hold that. With `untold`, the value written is one the line does not
        tell: none takes its place, so that a use of the name is read as written too, beside each it may hold."""
        if untold:
            if beside := tuple(dict.fromkeys((*self.also.get(name, ()), *others))):
                self.also[name] = beside
            self._through_refs(name)
            return
        for other in others:
            self._may_also(name, other)
        if name not in self.values and name in self.also:
            first, *rest = self.also.pop(name)
            self.values[name] = first
            if rest:
                self.also[name] = tuple(rest)
        self._through_refs(name)

    def other_fillings(self, text: str, fill: Callable[[str], str]) -> list[str]:
        """`fill(text)` for each other value a name `text` uses may hold."""
        out = []
        if "$" not in text:
            return out
        for round_at, _ in enumerate(self.each_value([text])):
            if round_at:
                out.append(fill(text))
        return out

    def each_value(self, texts: Sequence[str]) -> Iterator[None]:
        """Once with `values` as it is, and then once for each other value a name `texts` uses may hold, put in
        `values` for that round, and once for each element a use of an array whose number is not spelled may take,
        put in `picked` (with_elements): one name at a time."""
        using = [text for text in texts if "$" in text] if self.also else []
        others = [(name, other) for name in self.also
                  if using and any(name in text and re.search(rf"\$\{{?{name}(?!\w)", text) for text in using)
                  for other in self.also[name]]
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
        uses = dict.fromkeys((found[0], found[1]) for text in texts for found in ELEMENT_USE.finditer(text)
                             if not found[2].isdigit() and found[1] in self.arrays)
        for use, name in uses:
            for element in self.arrays[name][:opened_loops.MOST_WORDS]:
                before, self.picked = self.picked, {**self.picked, use: element}
                try:
                    yield
                finally:
                    self.picked = before

    def with_elements(self, word: str) -> str:
        """`word` with each use of an array's element written out: the one picked for this round (each_value), else
        the one its number names. Another stays as written. Positional parameters first, where they are followed."""
        word = self.with_positions(word)
        if "[" not in word:
            return word

        def element(found: re.Match) -> str:
            if found[0] in self.picked:
                return self.picked[found[0]]
            elements = self.arrays.get(found[1], [])
            return elements[int(found[2])] if found[2].isdigit() and int(found[2]) < len(elements) else found[0]
        return ELEMENT_USE.sub(element, word)

    def defaulted(self, at: int) -> None:
        """Hold what a `${name:=value}` of the command `at` may give its name beside what it holds: where it held
        something the expansion leaves it, so the word as it stands is read too."""
        for word in self.commands[at][0]:
            if isinstance(word, Word) and not word.expands:
                continue
            for name, value in DEFAULT_SET.findall(str(word)):
                given = [each for _ in self.each_value([value]) for each in self.written_out(value.strip("\"'"))]
                self._beside(name, list(dict.fromkeys(given)))

    def sourced(self, text: str) -> None:
        """Hold each value a file the shell reads in itself spells a name to be: what the name holds from here on,
        beside what it held. A value the file does not spell out is told by nothing."""
        for step in steps(text):
            name, equals, value = step.word.partition("=")
            if step.kind == "set" and equals and value and name.isidentifier() and not RUNTIME.search(value):
                before = self.values.get(name)
                self.values[name] = value
                if before is not None:
                    self._beside(name, [before])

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

    def runs_of(self, word: str) -> list[list[str]]:
        """The calls `word` makes where it stands for the program, when it is the variable of a loop whose words
        spell a file of code with what runs it (`for c in "$PY x.py"; do $c`) and still holds what the loop gave
        it: each such line whole, as the shell splits it. Held apart they would run `x.py` as a program of its own,
        read as a shell script. Empty for any other word."""
        found = HELD_USE.fullmatch(word)
        name = found and (found[1] or found[3])
        held, runs = self._runs.get(name, ((), []))
        return runs if held == self._holding(name) else []

    def lines_of(self, word: str) -> list[list[str]]:
        """The command lines a bare `$name` runs, each as the shell splits it: a word of the loop over `name` whole,
        else what `name` may hold. Empty for any other word, and where nothing is hidden in one: a name no loop
        gives, whose every value is one word, is written out by the readers of a line themselves."""
        found = HELD_USE.fullmatch(word)
        name = found and (found[1] or found[3])
        if name not in self.values:
            return []
        held, lines = self._lines.get(name, ((), []))
        if held != self._holding(name):
            lines = [value.split() for value in self._holding(name) if value and not NOT_SPELLED.search(value)]
        return [line for line in lines if line] if name in self._lines or any(len(line) > 1 for line in lines) else []

    def _holding(self, name: str) -> tuple[str | None, ...]:
        return self.values.get(name), *self.also.get(name, ())

    def _used(self, found: re.Match, written: dict[str, str]) -> str:
        name, place = found[1] or found[3], found[2]
        if name in self.arrays and not (place is None and name in written):    # a bare name that holds a value is that
            elements = self.arrays[name]
            if place in ("@", "*"):
                return " ".join(elements)
            at = int(place or 0)
            return elements[at] if at < len(elements) else found[0]
        return written.get(name, found[0]) if place is None else found[0]

    def written_out(self, word: str) -> list[str]:
        """What `word` may stand for, as far as the line spells it."""
        return [each[0] for each in self.variants([self._defaulted_word(word)])
                if len(each) == 1 and not NOT_SPELLED.search(each[0])]

    def _defaulted_word(self, word: str) -> str:
        """`word` with each default taken of a name the line gives no value it is sure of: the line spells that word."""
        if "${" not in word:
            return word
        return SPELLED_DEFAULT.sub(lambda found: found.group(3) if found.group(1) in self.unsure
                                   or not self.values.get(found.group(1)) else found.group(0), word)

    # --- what a command reads that the line spells ----------------------------------------------------------------

    def _printed(self, at: int, program: str) -> list[str]:
        """The lines the command `at` writes out, when it is an `echo` or a `printf`, as `program`, which is to read
        them, takes them (shell_commands.for_shell)."""
        bare = _bare(self.commands[at][0])
        if ("<", "<(") in self.commands[at][1]:     # the words of a `<( … )` stand on the command it feeds
            bare = list(itertools.dropwhile(lambda word: os.path.basename(word) not in ("echo", "printf"), bare))
        return [line for each in self.variants([for_shell(program, word) for word in bare])
                for line in printed_lines(each)]

    def input_of(self, at: int, *, unspelled: bool = False) -> list[str]:
        """The lines the command `at` reads on its standard input, where the line spells them: from a here-string,
        a heredoc, an `echo` or a `printf` piped or substituted into it, or into a loop or a group that holds it. A
        line that uses what the command line does not spell is left out, or with `unspelled` kept as written."""
        program = next(iter(_bare(self.commands[at][0])), "")       # which runs what it reads, where it is a shell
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
                return self._piped(start - 1, program)
            for each in dict.fromkeys(holders[start]):
                _, redirects, here, _ = self.commands[each]
                lines = [line for body in self._heredocs.get(each, []) for line in body.splitlines()]
                lines += here.splitlines() if here is not None else []
                lines += self._printed(each, program) if ("<", "<(") in redirects else []
                if lines:
                    return [filled for line in lines for filled in self.written_out(for_shell(program, line))
                            or ([for_shell(program, line)] if unspelled else [])]
        return []

    def fed_words(self, at: int) -> list[str]:
        """The words an `xargs` of the command `at` may add to what it runs: of each line the command reads
        (input_of), the line whole (`xargs -I{}`) and its words; and the words of an `echo` or a `printf` piped
        straight in, each as written, a blank inside one kept."""
        words: list[str] = []
        if at and self.commands[at - 1][3] in PIPED_AFTER:
            before = self.commands[at - 1][0]
            if before and os.path.basename(before[0]) in ECHOES:
                words += before[1:]
        for line in self.input_of(at, unspelled=True):
            words += [line.strip(), *WORD_ENDS.split(line)]
        return [word for word in dict.fromkeys(words) if word and not word.startswith("-")]

    def _piped(self, at: int, program: str) -> list[str]:
        """The lines that reach a pipe from the command `at`: what it prints; what comes to it, where it passes its
        input on (`tee`, a `cat` of no file); or what every command of a `( )` or `{ }` group ending there prints."""
        bare = _bare(self.commands[at][0])
        if bare and at and self.commands[at - 1][3] in PIPED_AFTER:
            name = base_name(bare[0])
            if name == "tee" or name == "cat" and all(word.startswith("-") for word in bare[1:]):
                return self._piped(at - 1, program)
        return [line for each in range(self.group_start(at), at + 1) for line in self._printed(each, program)]

    def group_start(self, at: int) -> int:
        """Where the group or the loop that closes at the command `at` opens, else `at`."""
        words = self.commands[at][0]
        if words[:1] == ["done"]:
            return next((start for start, end in self._loops.items() if end == at), at)
        if words[:1] == ["}"]:
            return next((start for start, frames in self._opens.items()
                         if any(not function and end == at for function, end in frames)), at)
        if not words and at and self.commands[at - 1][3] == ")":
            depth = 0
            for start in range(at - 1, -1, -1):
                depth += (self.commands[start][3] == ")") - (self.commands[start][3] == "(")
                if not depth:
                    return start
        return at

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

    # --- reading a command ----------------------------------------------------------------------------------------

    def read(self, at: int) -> None:
        """Hold what the command `at` sets: an assignment on its own or after `export` and the like, an array, the
        variable of a `for` loop, the names `read` takes; a name written another way is held no more. What `.`,
        `source` and `eval` set is not read, so what was held before them is held after them."""
        words, _, _, ended_by = self.commands[at]
        bare = _bare(words)
        ahead = sum(1 for _ in itertools.takewhile(ASSIGNMENT.fullmatch, bare))
        if ahead < len(bare):
            bare = bare[ahead:]     # what stands before a program (`IFS= read`) sets nothing for what follows
        if not bare:
            return
        head = base_name(bare[0])
        if self.follows:
            if head in ("set", "shift"):
                return self._moved_words(head, bare[1:])
            if head == "for" and self.positional is not None:
                if len(bare) == 2:
                    return self.hold(at, bare[1], self.positional, maybe=False)
                bare = [*bare[:3], *(each for word in bare[3:] for each in
                                     (self.positional if word in ("$@", "$*") else [self.with_positions(word)]))]
        if ended_by == "(" and bare[-1].endswith("=") and NAME.fullmatch(name := bare[-1].rstrip("+=")):
            self.writing(at, name)
            self.values.pop(name, None)
            self.listed(at)
        elif head in LOOPS and len(bare) > 2 and bare[2] == "in":
            items: list[str] = []
            runs: list[list[str]] = []
            lines: list[list[str]] = []
            for word in map(self._defaulted_word, bare[3:]):
                if "$" not in word:
                    items.append(word)
                    runs.append([word])
                    lines.append(word.split())
                    continue
                quoted = len(word.split()) > 1     # a word with blanks of its own stood in quotes: one line
                for each in self.variants([word]):
                    # what a variable holds is cut at its blanks, as an unquoted use of it is
                    for filled in each:
                        if NOT_SPELLED.search(filled):
                            continue
                        parts = filled.split()
                        items += parts
                        lines += [parts] if quoted else [[part] for part in parts]
                        # a shell's file is read the same either way; another language's is not
                        whole = quoted and len(parts) > 1 and language_of(parts[0]) not in (None, "shell")
                        runs += [parts] if whole else [[part] for part in parts]
            self.hold(at, bare[1], items, maybe=False)
            self._lines[bare[1]] = self._holding(bare[1]), lines[:opened_loops.MOST_WORDS]
            if len(runs) < len(items):
                self._runs[bare[1]] = self._holding(bare[1]), runs[:opened_loops.MOST_WORDS]
        elif head == "read":
            self._read_builtin(at, bare[1:])
        elif head in ("unset", "printf", "mapfile", "readarray", "getopts", "let"):
            for step in _builtin_steps(head, [Word(word) for word in bare[1:]], 0):
                if step.kind != "set":
                    continue
                name = step.word.partition("=")[0]
                if head == "printf":
                    self._rewritten(at, name, self._printed_into(bare[1:]))
                elif head in ("mapfile", "readarray"):
                    self._rewritten(at, name, self._mapped(at, bare[1:]))
                else:
                    self.hold(at, name, [], maybe=False)
        else:
            self._assigned(at, bare)

    def _moved_words(self, head: str, arguments: list[str]) -> None:
        """Hold the words `set` gives the shell, or those a `shift` leaves."""
        if head == "shift":
            count = int(arguments[0]) if arguments[:1] and arguments[0].isdigit() else 1
            if self.positional is not None:
                self.positional = self.positional[count:]
            return
        if "--" in arguments:
            given = arguments[arguments.index("--") + 1:]
        elif arguments and not arguments[0].startswith(("-", "+")):
            given = arguments
        else:
            return      # options alone
        words: list[str] = []
        for word in given:
            if word in ("$@", "$*") and self.positional is not None:
                words += self.positional
            else:
                words.append(next(iter(self.written_out(self.with_elements(word))), word))
        self.positional = words

    def with_positions(self, word: str) -> str:
        """`word` with each positional parameter `set` gave written out. One past the words stays as written: an
        empty one would turn `$2/x` into `/x`."""
        if self.positional is None or "$" not in word:
            return word

        def position(found: re.Match) -> str:
            if not (number := found["digit"] or found["braced"]):
                return " ".join(self.positional[int(found["first"] or 1) - 1:])
            if int(number) > len(self.positional):
                return found[0]
            value = self.positional[int(number) - 1]
            return value.removesuffix("/") if found["slash"] else value
        return POSITION.sub(position, word)

    def listed(self, at: int) -> None:
        """Hold the elements of the array the command `at` opens (`name=(`), and nothing else: what `$name` reads as
        stays."""
        words, _, _, ended_by = self.commands[at]
        bare = _bare(words)
        if ended_by != "(" or not bare or not bare[-1].endswith("=") or bare[-1].endswith("+="):
            return
        name = bare[-1].rstrip("=")
        if NAME.fullmatch(name) and (literal := self._literals.get(name)):
            elements: list[str] = []
            for word in literal.pop(0):
                if self.follows and (part := SLICED.fullmatch(word)):       # a slice of itself: as it was before
                    sliced = self._replaced.get(part[1], []) if part[1] == name else self.arrays.get(part[1], [])
                    elements += sliced[int(part[2] or 0):]
                else:
                    elements += self.written_out(word)
            self.arrays[name] = elements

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
            if equals and added:
                spelled = self.written_out(value)
                given = [old + each for old in self._held(self.refs.get(name, name)) for each in spelled]
                self._rewritten(at, name, given, own=own, maybe=True)
            elif equals:
                referring = declares and words[0] != "export" and NAME.fullmatch(value) is not None \
                    and any(word.startswith("-") and "n" in word for word in words[1:])
                if referring:
                    self.refs.pop(name, None)       # what it stood for before is not written by this
                self.hold(at, name, self.written_out(value), own=own)
                if referring:
                    self.refs[name] = value
                    self._beside(name, self._held(value))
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
            if lines:
                self.hold(at, name, [each for each in given if each], maybe=False)
            else:       # read from a file or from what the line does not spell
                self._rewritten(at, name, [])
