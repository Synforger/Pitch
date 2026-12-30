"""A command line with something put ahead of each `ssh`, `scp` and `rsync` it runs, at the very place each is typed.

What such a program is handed is often known only as the line runs (`ssh h "ls $T"`). The guard then puts its gate
(send_gate.py) ahead of the program, so that the gate is handed the words as the shell has filled them in and judges
those. Called by outgoing.py, which asks whether every send it cannot tell can be put behind the gate, and by
area-guard.py, which writes the line that runs. Only the text of the line is read here.

The gate has to be what the shell runs, so a line is given back only where that is certain from its words: the
program is typed plainly, the words ahead of it are the shell's own or of programs that start the next word on this
machine as this user (STARTS_HERE), and the line reads as it did but for the words put in. A program named in a
line inside a quoted word (`bash -c '...'`, `eval`) is not reached: its send stays as it is judged without the gate.

A script in a file is not rewritten. The gate is put ahead of the `bash` that runs it (`scripts`), and gives that bash
functions of the programs' names; `called` asks whether each program of the script's text is one a function takes the
place of: it is the first word of its command, and the text does nothing to a function of its name. Where the script a
bash runs is only known as the line runs, the reading of the call says so (`want`), for outgoing.py to put the gate
there whatever it could read.
"""

from __future__ import annotations

import contextlib
import contextvars
import functools
import os
import re
from collections.abc import Iterator

import written_loops
from destination_words import known_values
from programs import registry
from shell_commands import (ASSIGNMENT, LEADS, NESTED, PIPES, RUNTIME, VARIABLE, Word, _commands, _tokens, expands, globs,
                            program_of, simple_commands)

GATED = frozenset({"ssh", "scp", "rsync"})
SCRIPT_SHELL = "bash"
#: The options of a bash that runs a script which leave it reading the file the gate gives it (`--posix`, `-p` do not).
#: With `n` it runs nothing of the script.
PLAIN_OPTION = re.compile(r"-[enuvx]+")
SET_OPTIONS = frozenset({"errexit", "nounset", "pipefail", "xtrace", "verbose"})
_NAMES = "|".join(sorted(GATED))
#: What takes a function of a gated program's name away, or puts another in its place.
UNDOES_FUNCTIONS = re.compile(rf"\b(?:unset|alias|function|declare|typeset|enable)\b[^\n;&|]*(?:\b(?:{_NAMES})\b|[$`])"
                              rf"|(?<![\w./-])(?:{_NAMES})\s*\(\s*\)|\bset\s+-o\s+posix\b")
#: The programs that start the word after their own as this user, on this machine.
STARTS_HERE = frozenset({"caffeinate", "command", "env", "exec", "find", "gtimeout", "nice", "nohup", "stdbuf", "time",
                         "timeout", "xargs"})
#: The programs whose output holds the text they read as it stands: what one of them pipes into a send can be scanned.
KEEPS_TEXT = frozenset({"awk", "cat", "column", "comm", "cut", "date", "diff", "echo", "find", "git", "grep", "head", "jq",
                        "join", "ls", "paste", "printf", "rg", "sed", "seq", "sort", "tail", "tr", "uniq", "wc"})
#: Commands that set no variable of the shell that runs them, whatever words they are handed: programs of their own,
#: and of the shell's only `cd` and `echo`. `printf -v` sets one.
SETS_NOTHING = GATED | KEEPS_TEXT - {"printf"} | {"basename", "cd", "dirname", "mkdir", "sleep", "true"}
LOOP_NAME = re.compile(r"\bfor\s+(\S+)")
#: A name the text of a line sets, wherever it does.
SET_NAME = re.compile(r"(?<![\w$.-])([A-Za-z_]\w*)\+?=")
#: A name the shell gives no value of its own, as it does `_` and `PWD`.
PLAIN_NAME = re.compile(r"[a-z][a-z0-9_]*")
#: The programs that write a text in another form, in which no scan knows it again: a line that runs one is not left to
#: the gate. What the second set makes is read inside when it is sent as a file, so only its output is meant there.
HIDES_TEXT = frozenset({"age", "base32", "base64", "basenc", "gpg", "hexdump", "od", "openssl", "rev", "uuencode", "xxd"})
PACKS = frozenset({"bzip2", "compress", "cpio", "gzip", "iconv", "lz4", "pigz", "tar", "xz", "zip", "zstd"})


class _Unplaced(Exception):
    """A gated program stands where nothing can be put ahead of it for certain."""


_wanted: contextvars.ContextVar[list[bool] | None] = contextvars.ContextVar("gate_wanted", default=None)


@contextlib.contextmanager
def noting() -> Iterator[list[bool]]:
    """Collect what `want` is told while a call is read; the list stays empty where nothing asks for the gate."""
    wanted: list[bool] = []
    token = _wanted.set(wanted)
    try:
        yield wanted
    finally:
        _wanted.reset(token)


def want() -> None:
    """Ask for the gate ahead of each bash that runs a script: what one of them runs is only known as the line runs."""
    if (wanted := _wanted.get()) is not None:
        wanted.append(True)


def placed(line: str, ahead: tuple[str, ...], *, scripts: bool = False, called: bool = False) -> str | None:
    """The line with the words `ahead` before each gated program that is handed something, and with `scripts` before
    each bash that runs a script in a file; None where it runs none, or one of them cannot be placed. The words are
    put in as they are: they hold nothing a shell reads. `called` takes only programs a function takes the place of."""
    if called and UNDOES_FUNCTIONS.search(line):
        return None
    try:
        if hides_text(line):
            return None
        starts = sorted(set(_starts(line, 0, 0, scripts, called)))
        if not starts:
            return None
        put = " ".join(ahead) + " "
        out, done = [], 0
        for start in starts:
            out += [line[done:start], put]
            done = start
        text = "".join(out) + line[done:]
        return text if _read(text, ahead) == _read(line, ()) else None
    except (_Unplaced, ValueError):
        return None


def hides_text(line: str) -> bool:
    """Whether a command of the line writes a text in a form no scan knows it in."""
    for command in simple_commands(line):
        program = os.path.basename(command.words[0]) if command.words else ""
        if program in HIDES_TEXT or program in PACKS and command.in_substitution:
            return True
    return False


def _fed_as_it_is(tokens: list[tuple], commands: list[tuple], at: int) -> bool:
    """Whether what a pipe feeds the command at `at` is text the programs before it leave as it was, and that ends."""
    while commands[at][1] == ("unknown", "a pipe"):
        at -= 1
        program = program_of(commands[at][0])[0] if at >= 0 else []
        if not program or os.path.basename(program[0]) not in KEEPS_TEXT:
            return False
        if os.path.basename(program[0]) == "tail" and any(re.fullmatch(r"-\w*[fF]\w*|--follow.*", word) for word in program[1:]):
            return False
    # behind a `)` the commands of the group are not told apart from the one that feeds the pipe
    return not any(token[:2] == ("control", ")") and after[0] == "control" and after[1] in PIPES
                   for token, after in zip(tokens, tokens[1:]))


def filled_in(line: str) -> bool:
    """Whether a gated program the line runs is handed a word the shell fills in. What the text of the line says such a
    word is may not be what the shell makes of it (`N=T; read -r $N`), so the gate is asked for it all the same. A loop
    over words written out is told by its text where nothing in the line could set its name: each round would wait for
    the gate, and the text of every round is judged already."""
    try:
        return _handed_a_variable(line) and not _told_by_its_loops(line)
    except ValueError:
        return True


def handed(line: str) -> list[str]:
    """Every word a gated program the line runs is handed, the machine's name among them."""
    try:
        return [str(word) for command in simple_commands(line) for run in _runs(command.words, 0)
                if os.path.basename(run[0]) in GATED for word in run[1:]]
    except ValueError:
        return []


def _handed_a_variable(line: str) -> bool:
    return any(os.path.basename(run[0]) in GATED and any(map(expands, run[1:]))
               for command in simple_commands(line) for run in _runs(command.words, 0))


def _told_by_its_loops(line: str) -> bool:
    rounds = written_loops.opened(line)
    return rounds != line and all(map(PLAIN_NAME.fullmatch, LOOP_NAME.findall(line))) and not _handed_a_variable(rounds) \
        and all(os.path.basename(run[0]) in SETS_NOTHING
                for command in simple_commands(rounds) for run in _runs(command.words, 0))


def told(name: Word, line: str, *, inherited: bool = False) -> bool:
    """Whether the shell is sure to hold for a filled word what the line says: no command of the line can set a
    variable (SETS_NOTHING, and a bash, which sets none of this shell's), and each variable of the word is set to a
    literal ahead of every command and nowhere otherwise, or not set by the line at all, which counts for HOME and PWD
    and, with `inherited`, for any."""
    if not name.expands or name.globs or RUNTIME.search(VARIABLE.sub("", name)) or (held := _held(line)) is None:
        return False
    ahead, values, somewhere = held
    for found in VARIABLE.finditer(name):
        variable = found[1] or found[2]
        if variable in somewhere:
            if variable not in ahead or variable not in values:
                return False
        elif not (inherited or variable in ("HOME", "PWD")):
            return False
    return True


@functools.lru_cache(maxsize=64)
def _held(line: str) -> tuple[set[str], dict[str, str], set[str]] | None:
    """For `told`, read once for a line: the names it sets ahead of everything, the values it leaves in no doubt, and
    every name it sets anywhere. None where a command of it can set a variable, or it cannot be read."""
    try:
        if any(os.path.basename(run[0]) not in SETS_NOTHING | {SCRIPT_SHELL}
               for command in simple_commands(line) for run in _runs(command.words, 0)):
            return None
        return _set_ahead(line), known_values(line), {*SET_NAME.findall(line), *LOOP_NAME.findall(line)}
    except ValueError:
        return None


def _set_ahead(line: str) -> set[str]:
    """The names the line sets before it runs anything, each by a command that is assignments alone in this shell."""
    names: set[str] = set()
    words: list[Word] = []
    for token in [*_tokens(line), ("break",)]:
        if token[0] == "word":
            words.append(token[1])
        elif token[0] != "inner":
            end = token[1] if token[0] == "control" else ";" if token[0] == "break" else ""
            if words:
                if end not in (";", "&&") or not all(map(ASSIGNMENT.fullmatch, words)):
                    break
                names |= {word.partition("=")[0] for word in words}
            if end != ";":
                break
            words = []
    return names


def runs_script(words: list[str]) -> bool:
    """Whether a command is a bash that runs a script in a file, and that reads what BASH_ENV names."""
    return script_at(words) is not None


def script_at(words: list[str]) -> int | None:
    """Where the name of the script stands in the words of a bash that runs one in a file (`runs_script`); None for
    any other command, a `<( )` included, which is no file and is not there to read ahead of the run. A variable may
    stand in the name (`bash "$D/run.sh"`): the gate is handed what it came to, asks this again of those words, and has
    the guard read the file that is there."""
    if words[:1] != [SCRIPT_SHELL]:
        return None
    at = 1
    while at < len(words) and words[at].startswith("-"):
        if words[at] == "-o" and words[at + 1:at + 2] and words[at + 1] in SET_OPTIONS:
            at += 2
        elif PLAIN_OPTION.fullmatch(words[at]):
            at += 1
        else:
            return None
    name = words[at] if at < len(words) else ""
    return at if name and not name.startswith(("+", "<(")) and not globs(name) else None


def _starts(line: str, base: int, depth: int, scripts: bool, called: bool) -> list[int]:
    """Where each gated program of the line begins, counted from `base`, those of the lines inside it too."""
    if depth > NESTED:
        return []
    places: list[tuple[int, int]] = []
    tokens = _tokens(line, places=places)
    at_word = {id(token[1]): at for at, token in enumerate(tokens) if token[0] == "word"}
    found = []
    commands = _commands(tokens)
    for place, (words, stdin, *_) in enumerate(commands):
        for run in _runs(words, 0):
            if not (os.path.basename(run[0]) in GATED and len(run) > 1 or scripts and runs_script(run)):
                continue        # `case $x in ssh)` reads as the word alone: nothing is handed to it
            if "]]" in run or stdin == ("unknown", "a pipe") and not _fed_as_it_is(tokens, commands, place):
                raise _Unplaced        # it is a word of a test (`[[ $a || ssh == b ]]`), or fed what is not scanned
            at = at_word.get(id(run[0]))
            if at is None or line[slice(*places[at])] not in GATED | {SCRIPT_SHELL} or _is_listed(tokens, at) \
                    or not (_is_first(words, run[0]) if called else _starts_here(words, run[0])):
                raise _Unplaced
            found.append(base + places[at][0])
    for token, (start, end) in zip(tokens, places):
        if token[0] != "inner":
            continue
        if line[start:end].count(token[1]) == 1:
            found += _starts(token[1], base + start + line[start:end].index(token[1]), depth + 1, scripts, called)
        elif _starts(token[1], 0, depth + 1, scripts, called):
            raise _Unplaced
    return found


def _runs(words: list[Word], depth: int) -> list[list[Word]]:
    """The commands these words run, those a program among them runs from its own words too (`find -exec`)."""
    program, _, nested = program_of(words)
    inside = [run for each in (nested if depth < NESTED else []) for run in _runs(each, depth + 1)]
    return [*inside, *([program] if program else [])]


def _is_listed(tokens: list[tuple], at: int) -> bool:
    """Whether the word is the first of an array's list (`A=(ssh h)`) or the name of a function (`ssh () {`)."""
    follows = tokens[at + 1] if at + 1 < len(tokens) else ("break",)
    first = at
    while first and tokens[first - 1][0] in ("word", "inner"):
        first -= 1
    listed = first > 1 and tokens[first - 1][:2] == ("control", "(") and tokens[first - 2][0] == "word" \
        and tokens[first - 2][1].endswith("=")
    return listed or follows[:2] == ("control", "(")


def _before(words: list[Word], program: Word) -> list[Word]:
    return words[:next((at for at, word in enumerate(words) if word is program), len(words))]


def _is_first(words: list[Word], program: Word) -> bool:
    """Whether the shell itself looks `program` up: nothing but its grammar and assignments stand before it."""
    return all(word in LEADS or word == "time" or ASSIGNMENT.fullmatch(word) for word in _before(words, program))


def _starts_here(words: list[Word], program: Word) -> bool:
    """Whether each program that hands on the words up to `program` starts it here, as this user."""
    before = map(os.path.basename, _before(words, program))
    runners = registry.names_with("runs_rest", form=None) | registry.names_with("code")
    return not (runners & set(before)) - STARTS_HERE


def _read(line: str, ahead: tuple[str, ...]) -> list[tuple]:
    """The line's tokens in a form two readings are compared in, without the words `ahead` wherever they stand."""
    put = " ".join(ahead) + " " if ahead else ""
    out: list[tuple] = []

    def text_of(word: Word | None) -> tuple:
        text = str(word or "")
        return text.replace(put, "") if put else text, getattr(word, "expands", None), getattr(word, "globs", None)

    for token in _tokens(line):
        if token[0] == "word":
            out.append(("word", *text_of(token[1])))
        elif token[0] == "heredoc":
            out.append(("heredoc", *text_of(token[1][0])))
        elif token[0] == "inner":
            out.append(("inner", tuple(_read(token[1], ahead))))
        else:
            out.append(token)
        if ahead and tuple(each[1] for each in out[-len(ahead):] if each[0] == "word") == ahead:
            del out[-len(ahead):]
    return out
