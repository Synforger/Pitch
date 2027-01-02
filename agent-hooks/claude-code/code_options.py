"""The words of a command that an interpreter or a shell is handed as code, read as the program reads its options:
outgoing.py and area-guard.py ask it which words of `python3 -c ...`, `node -pe ...` or `bash -ec ...` are code.

The options that hand a program its code (`-c`, `-e`, `--eval`) are the program's row of the table (`option` of a
`[[code]]` entry for an interpreter, `shell_option` for a shell), and the short options that take a value (`-W` of
Python, `-r` of Node) are `options_with_value` of its `[[code_file]]` or `[[code]]` entry. A program that takes its
code after a subcommand (`deno eval <code>`) names it as `subcommand`: the code is the next word that is no option
and no option's value.

An interpreter reads a short option as getopt does: the word of one dash is a bundle of letters, read one by one. A
letter that hands code takes what follows it in the word as the code (`python3 -c'print(1)'`), or the next word when
nothing follows (`python3 -Ec '...'`); a letter that takes a value takes the same, and the letters after it are no
more options (`python3 -Wc x`: `c` is the value of `-W`). Where only letters follow a letter that hands code
(`node -pe '...'`, where Node reads two flags), both readings are made: the letters as the code, and as more options.
A word that is a code option on its own hands the next word wherever it stands (after `--`, after an option that
takes a value), as it always did.

A shell is not getopt: the letters of a bundle are flags, and `c` among them makes the first word after the options
the command line (`bash -ec '...'`, `bash -ce '...'`). An option that takes a value (`-o`, `-O`, `--rcfile`) takes the
next word, whatever the letters around it. A `--` or a lone `-` ends the options: the word after it is the command line
(`bash -c -- '...'`), as bash, sh and zsh run it.
"""

from __future__ import annotations

import functools
from collections.abc import Sequence
from typing import NamedTuple

from listed_names import AWK_LITERAL
from programs import registry
from shell_commands import for_shell


class HandedCode(NamedTuple):
    """A word of the command that holds code a program is handed."""

    at: int             # its place among the words asked about
    text: str           # the code: the word, or what stands after the option's letter in it
    attached: bool      # whether the code stands in the word of the option itself (`-c'print(1)'`)


class _Options(NamedTuple):
    """What the table says of the options of a program that hand it code."""

    shell: bool
    short: frozenset[str]       # the letters of the options that hand it code (`c` of `-c`)
    long: frozenset[str]        # the long ones (`--eval`)
    valued: frozenset[str]      # its options that take a value, as written (`-W`, `+o`, `--rcfile`)
    subcommands: frozenset[str]     # the subcommands whose first operand is code (`eval` of `deno`)


def _name_of(tool: str) -> str:
    """The name the table knows a program by: every `python3.12` is `python`."""
    return "python" if tool.startswith("python") else tool


@functools.cache
def _options_of(tool: str) -> _Options | None:
    """The options of `tool` that hand it code, or None for a program whose row lists none."""
    name = _name_of(tool)
    shell = registry.words_of(name, "code", "shell_option")
    handing = shell or registry.words_of(name, "code", "option", interpreter=True)
    subcommands = registry.words_of(name, "code", "subcommand", interpreter=True)
    if not handing and not subcommands:
        return None
    valued = registry.words_of(name, "code_file", "options_with_value") | registry.words_of(name, "code", "options_with_value")
    return _Options(bool(shell),
                    frozenset(word[1] for word in handing if len(word) == 2 and word[0] == "-"),
                    frozenset(word for word in handing if word.startswith("--")),
                    valued, subcommands)


@functools.cache
def takes_program(tool: str) -> bool:
    """Whether `tool` takes its code as an operand of its own (`program_operand`: `awk '...'`), which is read only
    where that code hands a command to a shell (calls_shell)."""
    return any(entry.get("program_operand") for entry in registry.entries(tool, "code"))


def calls_shell(tool: str, code: str) -> bool:
    """Whether the code of a `tool` that takes_program hands a command to a shell: a call or a pipe outside its
    strings, comments and regular expressions."""
    return bool(registry.regex(tool, "code", "shell_calls").search(AWK_LITERAL.sub(" ", code)))


def program_file(tool: str, args: Sequence[str]) -> tuple[str, list[str]] | None:
    """(the file a `tool` that takes_program reads its program from, the words after it), or None where it reads it
    from no file."""
    options = registry.words_of(tool, "code_file", "file_options")
    for at, word in enumerate(args):
        if word == "--":
            break
        if word in options:
            return (args[at + 1], list(args[at + 2:])) if at + 1 < len(args) else None
        if (file := _joined(word, options)) is not None:
            return file, list(args[at + 1:])
    return None


def assigned_values(tool: str, args: Sequence[str]) -> list[str]:
    """The values each `name=value` of `program_assigns` (`-v c=x`) hands the program of a `tool` that takes_program."""
    options = registry.words_of(tool, "code", "program_assigns")
    assigned = [args[at + 1] for at, word in enumerate(args[:-1]) if word in options]
    assigned += [joined for word in args if (joined := _joined(word, options)) is not None]
    return [value for each in assigned if (value := each.partition("=")[2])]


def _joined(word: str, options: frozenset[str]) -> str | None:
    """What an option of `options` carries in its own word (`-fx.awk`, `--file=x.awk`), or None."""
    for option in options:
        head = option + ("=" if option.startswith("--") else "")
        if word.startswith(head) and len(word) > len(head):
            return word[len(head):]
    return None


def _program_words(tool: str, args: Sequence[str]) -> list[HandedCode]:
    """The code a `tool` that takes_program is handed in a word, where that code calls a shell: each value of its
    `program_options`, else its first operand when no file holds the program."""
    handing = registry.words_of(tool, "code", "program_options")
    valued = registry.words_of(tool, "code_file", "options_with_value")
    handed: list[HandedCode] = []
    operand: int | None = None
    at = 0
    while at < len(args):
        word = args[at]
        at += 1
        if word == "--":
            operand = at if at < len(args) else None
            break
        if word in handing and at < len(args):
            handed.append(HandedCode(at, args[at], attached=False))
            at += 1
        elif word in valued:
            at += 1
        elif (code := _joined(word, handing)) is not None:      # `--source='…'`
            handed.append(HandedCode(at - 1, code, attached=True))
        elif not (len(word) > 1 and word[0] == "-"):
            operand = at - 1
            break
    if not handed and operand is not None and program_file(tool, args[:operand]) is None:
        handed = [HandedCode(operand, args[operand], attached=False)]
    return [each for each in handed if calls_shell(tool, each.text)]


def hands_code(tool: str) -> bool:
    """Whether the row of `tool` lists an option or a subcommand that hands it code."""
    return _options_of(tool) is not None


def code_words(tool: str, args: Sequence[str]) -> list[HandedCode]:
    """The words among `args` (the arguments of `tool`, not the program) that hold the code it is handed by an option,
    in the order they stand; none for a program whose row lists no such option."""
    options = _options_of(tool)
    if options is None:
        return _program_words(tool, args) if takes_program(tool) else []
    if options.shell:
        return [handed._replace(text=for_shell(tool, handed.text)) for handed in _shell_words(args, options)]
    found = _interpreter_words(args, options)
    return sorted([*found, *_subcommand_words(args, options)]) if options.subcommands else found


def bundle_holds(word: str, handing: frozenset[str], valued: frozenset[str]) -> bool:
    """Whether a bundle of short options (`-Ec`, `-Bm`, `-cprint(1)`) holds one of the options `handing` names, read
    letter by letter as getopt does: past a letter that takes a value (`valued`) the rest of the word is that value."""
    if len(word) < 2 or word[0] != "-" or word[1] == "-":
        return False
    for letter in word[1:]:
        if f"-{letter}" in handing:
            return True
        if f"-{letter}" in valued:
            return False
    return False


def stands(tool: str, args: Sequence[str]) -> bool:
    """Whether an option that hands `tool` code stands among `args`, though no word follows it (`xargs sh -c`, where
    the words come from elsewhere)."""
    return bool(code_words(tool, [*args, ""]))


def first_code(tool: str, args: Sequence[str]) -> list[str]:
    """The first code `tool` is handed by an option, as a list of one (or none): what a reader that follows one command
    line of a shell (`bash -c '...'`) asks."""
    return [handed.text for handed in code_words(tool, args)[:1]]


def takes_code_by_subcommand(tool: str, args: Sequence[str]) -> bool:
    """Whether `args` hand `tool` code after a subcommand (`deno eval <code>`), so that it runs no file."""
    options = _options_of(tool)
    return options is not None and bool(options.subcommands) and bool(_subcommand_words(args, options))


def _subcommand_words(args: Sequence[str], options: _Options) -> list[HandedCode]:
    """The code a program takes as the first operand of a subcommand: options and their values may stand before
    the subcommand and between it and the code."""
    operands: list[int] = []
    at = 0
    while at < len(args) and len(operands) < 2:
        word = args[at]
        if len(word) > 1 and word[0] == "-":
            at += 2 if word in options.valued else 1
            continue
        operands.append(at)
        at += 1
    if len(operands) < 2 or args[operands[0]] not in options.subcommands:
        return []
    return [HandedCode(operands[1], args[operands[1]], attached=False)]


def _is_option(word: str, shell: bool) -> bool:
    """Whether a word is an option (or, for a shell, a `+o`): it begins with a dash and has a letter."""
    return len(word) > 1 and (word[0] == "-" or (shell and word[0] == "+")) and word != "--"


def _shell_words(args: Sequence[str], options: _Options) -> list[HandedCode]:
    """The command lines of a shell: the first word after the options that follows a bundle with `c` in it."""
    found: list[HandedCode] = []
    wanting = False         # a `-c` was read, and the command line is the first word that is no option
    ended = False
    at = 0
    while at < len(args):
        word = args[at]
        at += 1
        if not ended and word in ("-", "--"):
            ended = True                # `bash -c -- '...'`: the options end, and the command line is the next word
            continue
        if ended or not _is_option(word, shell=True):
            if wanting:
                found.append(HandedCode(at - 1, word, attached=False))
                wanting = False
            continue
        if word.startswith("--"):
            at += word in options.valued          # `--rcfile FILE`
            continue
        for letter in word[1:]:
            wanting = wanting or (word[0] == "-" and letter in options.short)
            at += f"{word[0]}{letter}" in options.valued    # `-o NAME`, `+O NAME`
    return found


def _interpreter_words(args: Sequence[str], options: _Options) -> list[HandedCode]:
    """The code of an interpreter: in the word after an option that hands it code, or in the same word."""
    own = {code_option for code_option in (*options.long, *(f"-{letter}" for letter in options.short))}
    found = {at + 1: HandedCode(at + 1, args[at + 1], attached=False) for at, word in enumerate(args[:-1]) if word in own}
    at = 0
    ended = False
    while at < len(args):
        word = args[at]
        at += 1
        if word == "--":
            ended = True
        elif ended or not _is_option(word, shell=False):
            continue
        elif word.startswith("--"):
            name, equals, value = word.partition("=")
            if equals and name in options.long:
                found[at - 1] = HandedCode(at - 1, value, attached=True)
            elif not equals and (name in options.valued or name in options.long):
                at += 1
        else:
            at = _read_bundle(args, at - 1, options, found)
    return [found[at] for at in sorted(found)]


def _read_bundle(args: Sequence[str], place: int, options: _Options, found: dict[int, HandedCode]) -> int:
    """Read the bundle of short options `args[place]` letter by letter, put the code it hands in `found`, and say where
    the next option begins."""
    word = args[place]
    after = place + 1
    for index, letter in enumerate(word[1:], 1):
        rest = word[index + 1:]
        if letter in options.short:
            if not rest:
                if after < len(args):
                    found[after] = HandedCode(after, args[after], attached=False)
                return after + 1
            found[place] = HandedCode(place, rest, attached=True)
            if not rest.isalpha():
                return after
        elif f"-{letter}" in options.valued:
            return after + (not rest)
    return after
