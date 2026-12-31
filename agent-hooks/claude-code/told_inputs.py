"""What a sending command reads on its standard input, where the line tells it though a command makes it as the line
runs (outgoing.other_sends): the files a plain `cat` pipes in (`cat a.cpp | ssh h ...`), and a file the line itself
writes from text it holds (`cat > x.ps1 <<'E' ... E`, then `ssh h ... < x.ps1`).

The line may be run by bash or by zsh, so a form either of them reads as more than this does is not told: zsh gives a
command every input written for it, one after another, where bash gives the last.

An input is told only where nothing before the command could have put something else there: every command that comes
before is one of QUIET, writes only to files the line names, and defines no function. Anything else (a program that
may write files, a name the shell fills in, a substitution that writes) leaves the input as it was: unknown.
"""

from __future__ import annotations

import functools
import os
import re
from pathlib import Path
from typing import NamedTuple

import cdpath
import path_checks
import replaced_files
from calls import line_writes
from command_folder import CommandFolder
from replaced_files import REPEATS, lines_of, same_file
from shell_commands import ASSIGNMENT, ENDS, HEADERS, LEADS, PIPES, WRITES, Command, Input, Word, _tokens
from written_loops import READ_BY_SHELL
from later import later_pattern

#: Commands that write no file by themselves; what one of them prints goes where the line says.
QUIET = frozenset({"cat", "cd", "chmod", "date", "diff", "echo", "false", "file", "grep", "head", "hostname", "ls",
                   "md5", "mkdir", "printf", "pwd", "read", "rm", "rmdir", "set", "shasum", "sleep", "ssh", "stat",
                   "tail", "test", "true", "wc", "which", "[", "[[", ":"})
CAT = frozenset({"cat", "/bin/cat"})
#: The option after which a program takes the name of a variable it sets.
NAMED_AFTER = {"printf": "-v", "set": "-A"}
NOWHERE = "/dev/null"
READS = frozenset({"<", "<<", "<<-", "<<<", "<>", "<&"})
#: A name the shell may read as another: `~name/x`, `~-/x`, and `=name` in zsh.
OTHER_NAME = re.compile(r"~[^/]|=")
#: Options of ssh that run a command here, write a log, or read settings that may do either.
SSH_RUNS = later_pattern(r"(?i).*(?:Local|Proxy|KnownHosts)Command.*|-[A-Za-z0-9]*[EF].*", re.S)


class Told(NamedTuple):
    """What an input holds: the files read, and the texts the line writes."""

    paths: tuple[Path, ...]
    texts: tuple[str, ...]


def told(command: Command, start: CommandFolder, folder: CommandFolder, *, typed: bool) -> tuple | None:
    """The standard input of `command`, each of its inputs as ("told", Told) where its line tells it, else as it is.
    The line starts in `start` and the command stands in `folder`. `typed` is whether the line is the call itself:
    only there does a file that is not there, and that nothing before could have made, feed nothing."""
    stdin = command.stdin
    if not stdin or not command.places:
        return stdin
    line, _ = command.places[0]
    writes = _written(line, start.paths, cdpath.judged_line(), os.environ.get(cdpath.OFF))
    inputs = (stdin, *getattr(stdin, "also", ()))
    read, *also = [_told_one(each, command.places, writes, folder, typed) for each in inputs]
    if read is stdin and all(new is old for new, old in zip(also, inputs[1:])):
        return stdin
    return Input(*read, also=tuple(also), inherited=getattr(stdin, "inherited", False))


@functools.lru_cache(maxsize=None)
def _written(line: str, paths: tuple[str, ...], *_told: object) -> tuple[line_writes.Writes, ...]:
    """What `line` and each line inside it write, from each folder of `paths`: found once a call of the hook, as
    every command of a script asks it of the whole script. `_told` is what the answer reads beside its own
    arguments: what CDPATH is told (calls.line_writes)."""
    return tuple(line_writes.of(each, here) for each in lines_of(line) for here in paths)


def _told_one(stdin: tuple, places: tuple[tuple[str, int], ...], writes: tuple[line_writes.Writes, ...],
              folder: CommandFolder, typed: bool) -> tuple:
    """One input of a command that stands at `places`, as ("told", Told) where its line tells it, else as it is."""
    if stdin[0] == "file" and _there(stdin[1], folder):
        return _as_rewritten(stdin, folder, writes)
    if not isinstance(stdin, Input) or len(places) != 1:
        return stdin
    if stdin.fed_by:
        names = _cat_names(stdin.fed_by)
    elif stdin.file is not None:
        names = [stdin.file]
    else:
        return stdin
    if not names:
        return stdin
    line, begins = places[0]
    tokens = _tokens(line)
    # A command after this one comes before it too, where a loop runs both again.
    before = tokens if any(token[0] == "word" and token[1] in REPEATS for token in tokens) else tokens[:begins]
    if any(map(OTHER_NAME.match, names)) or not quiet(before):
        return stdin
    found = [_content(name, folder, writes) for name in names]
    if None in found:
        return stdin
    if stdin[0] == "file" and not any(each.paths or each.texts for each in found) and not typed:
        return stdin
    if stdin[0] != "file" and not all(each.paths or each.texts for each in found):
        return stdin
    return "told", Told(tuple(path for each in found for path in each.paths),
                        tuple(text for each in found for text in each.texts))


def _as_rewritten(stdin: tuple, folder: CommandFolder, writes: tuple[line_writes.Writes, ...]) -> tuple:
    """A file that is there, as the line leaves it for the command: what the line writes into it from its own text is
    read with what the disk holds, and one the line puts something else into cannot be told. A copy's sources are
    read in its place (replaced_files), and nothing is ever read back from /dev/null."""
    if stdin[1] == NOWHERE:
        return stdin
    if _put_there(stdin[1], folder, writes, but_copies=True):
        return "unknown", "a file the command line writes"
    found = _content(stdin[1], folder, writes)
    return ("told", found) if found is not None and found.texts else stdin


def _put_there(name: str, folder: CommandFolder, writes: tuple[line_writes.Writes, ...], *,
               but_copies: bool = False) -> bool:
    """Whether the line puts into the file `name` what it does not hold itself, in part or as a whole. With `but_copies`, what
    replaced_files reads in its place is left out: the sources of a copy, where the line writes no text of its own
    there too."""
    read_there = replaced_files.copiers() if but_copies else frozenset()
    for path in folder.paths_of(name) or ():
        real = Path(os.path.realpath(path))
        for each in writes:
            if any(same_file(made, real) for how, made in each.unread if how not in read_there):
                return True
            if any(isinstance(text, line_writes.Untold) for made, held in each.texts.items() if same_file(made, real) for text in held):
                return True
            if any(same_file(made, real) for made in each.copies) \
                    and (not but_copies or any(same_file(made, real) for made in each.texts)):
                return True
    return False


def _cat_names(words: tuple[Word, ...]) -> list[str]:
    """The files a `cat` of files written out prints; none for any other command, or one that reads its own input."""
    rest = list(words)
    while rest and rest[0] in LEADS:
        rest.pop(0)
    if not rest or rest[0] not in CAT or any(word.expands or word.globs or word == "-" for word in rest):
        return []
    names = rest[1:]
    while names and names[0].startswith("-"):
        if names.pop(0) == "--":
            return [str(word) for word in names]
    # A `-x` after the first file is an option to one `cat` and a file to another.
    return [] if any(word.startswith("-") for word in names) else [str(word) for word in names]


def _many_inputs(tokens: list[tuple], start: int) -> bool:
    """Whether the command that begins at `start` is given more than one input, a pipe into it included."""
    earlier = next((token for token in reversed(tokens[:start]) if token[0] != "break"), ("break",))
    count = int(earlier[0] == "control" and earlier[1] in PIPES)
    for token in tokens[start:]:
        if token[0] in ("control", "break"):
            break
        count += token[0] == "redirect" and token[1] in READS
    return count > 1


def _there(name: str, folder: CommandFolder) -> bool:
    paths = folder.paths_of(name)
    return paths is None or any(path_checks.exists(path, untold=True) for path in paths)


def _content(name: str, folder: CommandFolder, writes: tuple[line_writes.Writes, ...]) -> Told | None:
    """What the file `name` holds as the command reads it; None when that cannot be told."""
    if (paths := folder.paths_of(name)) is None:
        return None
    if _put_there(name, folder, writes):
        return None
    there, texts = [], []
    for path in paths:
        real = Path(os.path.realpath(path))
        for each in writes:
            texts += [text for made, held in each.texts.items() if same_file(made, real) for text in held]
        try:
            kind = path_checks.kind(path)
        except path_checks.Unjudged:
            return None
        if kind == path_checks.FILE:
            there.append(path)
        elif kind is not None:
            return None      # a device or a folder: what it gives is not a file's text
    return Told(tuple(there), tuple(texts))


def quiet(tokens: list[tuple], *, inside: bool = False) -> bool:
    """Whether the commands of these tokens can have written no file but those the line names. `inside` is for a
    substitution, whose writes nothing else reads."""
    words: list[Word] = []
    begins = True
    for at, token in enumerate([*tokens, ("break",)]):
        if begins and token[0] != "break" and _many_inputs(tokens, at):
            return False
        begins = token[0] in ("control", "break")
        if token[0] == "word":
            if at and tokens[at - 1][0] == "redirect":
                if not _told_target(tokens[at - 1][1], token[1], inside):
                    return False
                continue
            words.append(token[1])
        elif token[0] == "inner":
            if not quiet(_tokens(token[1]), inside=True):
                return False
        elif token[0] in ("control", "break"):
            if words and token[1:] == ("(",) or not _quiet_command(words):
                return False
            words = []
    return True


def _told_target(operator: str, target: Word, inside: bool) -> bool:
    """Whether a redirection writes no file, or one line_writes finds by its name."""
    if operator == ">&":
        return target.isdigit() or target == "-"
    if operator not in WRITES or target == NOWHERE:
        return True
    return not (inside or target.expands or target.globs or target.startswith("!") or OTHER_NAME.match(target))


def _shell_reads(name: str) -> bool:
    """Whether the shell reads the variable itself, so that setting it may change what a later command is."""
    return name.startswith("PATH") or bool(READ_BY_SHELL.fullmatch(name))


def _sets_by_name(program: str, args: list[Word]) -> bool:
    """Whether the command may set a variable the shell reads by handing it the name: `read` (zsh takes a prompt
    after a `?` in it), `printf -v`, zsh's `set -A`. A name only known as the command runs may be any."""
    named = args if program == "read" else [word for flag, word in zip(args, args[1:]) if flag == NAMED_AFTER.get(program)]
    return any(word.expands or _shell_reads(word.partition("?")[0]) for word in named)


def _quiet_command(words: list[Word]) -> bool:
    rest = list(words)
    while rest and (rest[0] in LEADS or ASSIGNMENT.fullmatch(rest[0])):
        if _shell_reads(rest.pop(0).partition("=")[0].rstrip("+")):
            return False
    if rest and rest[0] in HEADERS and len(rest) > 1 and _shell_reads(rest[1]):
        return False
    if not rest or rest[0] in HEADERS or rest[0] in ENDS:
        return True
    name = os.path.basename(rest[0])
    if (name == "read" or name in NAMED_AFTER) and _sets_by_name(name, rest[1:]):
        return False
    return name in QUIET and not (name == "ssh" and any(SSH_RUNS.fullmatch(word) for word in rest[1:]))
