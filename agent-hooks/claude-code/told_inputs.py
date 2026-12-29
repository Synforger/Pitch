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

import os
import re
from pathlib import Path
from typing import NamedTuple

import path_checks
import replaced_files
import told_values
from calls import line_writes
from command_folder import CommandFolder
from replaced_files import same_file
from shell_commands import ASSIGNMENT, ENDS, HEADERS, LEADS, PIPES, WRITES, Command, Input, Word, _tokens, expands
from written_loops import READ_BY_SHELL

#: Commands that write no file by themselves; what one of them prints goes where the line says.
QUIET = frozenset({"cat", "cd", "chmod", "date", "diff", "echo", "false", "file", "grep", "head", "hostname", "ls",
                   "md5", "mkdir", "printf", "pwd", "read", "rm", "rmdir", "set", "shasum", "sleep", "ssh", "stat",
                   "tail", "test", "true", "wc", "which", "[", "[[", ":"})
CAT = frozenset({"cat", "/bin/cat"})
NOWHERE = "/dev/null"
READS = frozenset({"<", "<<", "<<-", "<<<", "<>", "<&"})
REPEATS = frozenset({"for", "while", "until", "select"})
#: A name the shell may read as another: `~name/x`, `~-/x`, and `=name` in zsh.
OTHER_NAME = re.compile(r"~[^/]|=")
#: Options of ssh that run a command here, write a log, or read settings that may do either.
SSH_RUNS = re.compile(r"(?i).*(?:Local|Proxy|KnownHosts)Command.*|-[A-Za-z0-9]*[EF].*", re.S)


class Told(NamedTuple):
    """What an input holds: the files read, and the texts the line writes."""

    paths: tuple[Path, ...]
    texts: tuple[str, ...]


def told(command: Command, start: CommandFolder, folder: CommandFolder, *, typed: bool) -> tuple | None:
    """The standard input of `command`, each of its inputs as ("told", Told) where its line tells it, else as it is.
    The line starts in `start` and the command stands in `folder`. `typed` is whether the line is the call itself:
    only there does a file that is not there, and that nothing before could have made, feed nothing."""
    stdin = command.stdin
    if not isinstance(stdin, Input) or not command.places:
        return stdin
    read, *also = [_told_one(each, command.places, start, folder, typed) for each in (stdin, *stdin.also)]
    if read is stdin and all(new is old for new, old in zip(also, stdin.also)):
        return stdin
    return Input(*read, also=tuple(also), inherited=stdin.inherited)


def _told_one(stdin: Input, places: tuple[tuple[str, int], ...], start: CommandFolder, folder: CommandFolder,
              typed: bool) -> tuple:
    """One input of a command that stands at `places`, as ("told", Told) where its line tells it, else as it is."""
    if stdin.fed_by:
        values = told_values.at(places)
        names = _cat_names([told_values.filled(word, values) for word in stdin.fed_by])
    elif stdin.file is not None:
        names = [stdin.file]
    else:
        return stdin
    if not names:
        return stdin
    writes = [line_writes.of(line, here) for line, _ in places for here in start.paths]
    found = [_content(name, folder, writes) for name in names]
    if stdin[0] == "file" and _there(names[0], folder):
        # The disk holds it; what the line writes there from its own text is read with it.
        if _put_there(names[0], folder, writes, but_copies=True):
            return "unknown", "a file the command line writes"
        return ("told", found[0]) if found[0] is not None and found[0].texts else stdin
    if None in found or any(map(OTHER_NAME.match, names)) or not _stands_told(places):
        return stdin
    if stdin[0] == "file" and not any(each.paths or each.texts for each in found) and not typed:
        return stdin
    if stdin[0] != "file" and not all(each.paths or each.texts for each in found):
        return stdin
    return "told", Told(tuple(path for each in found for path in each.paths),
                        tuple(text for each in found for text in each.texts))


def _stands_told(places: tuple[tuple[str, int], ...]) -> bool:
    """Whether nothing before the command at `places` could have put something else into what it reads."""
    given: told_values.Names | None = told_values.outside()
    for line, start in places:
        tokens = _tokens(line)
        # A command after this one comes before it too, where a loop runs both again.
        loops = any(token[0] == "word" and token[1] in REPEATS for token in tokens)
        if not quiet(tokens if loops else tokens[:start], given):
            return False
        given = told_values.before(tokens, start, given)
    return True


def _cat_names(words: list[Word]) -> list[str]:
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


def _content(name: str, folder: CommandFolder, writes: list[line_writes.Writes]) -> Told | None:
    """What the file `name` holds as the command reads it; None when that cannot be told."""
    if (paths := folder.paths_of(name)) is None:
        return None
    there, texts = [], []
    for path in paths:
        real = Path(os.path.realpath(path))
        if _put_there(name, folder, writes):
            return None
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


def _put_there(name: str, folder: CommandFolder, writes: list[line_writes.Writes], *, but_copies: bool = False) -> bool:
    """Whether the line puts into the file `name` what it does not hold itself. With `but_copies`, what
    replaced_files reads in its place is left out: the sources of a copy, where the line writes no text of its own
    there too."""
    read_there = replaced_files.copiers() if but_copies else frozenset()
    for path in folder.paths_of(name) or ():
        real = Path(os.path.realpath(path))
        for each in writes:
            if any(same_file(made, real) for how, made in each.unread if how not in read_there):
                return True
            if any(same_file(made, real) for made in each.copies) \
                    and (not but_copies or any(same_file(made, real) for made in each.texts)):
                return True
    return False


def quiet(tokens: list[tuple], given: told_values.Names | None, *, inside: bool = False) -> bool:
    """Whether the commands of these tokens can have written no file but those the line names, `given` the variables
    told where they begin (told_values). `inside` is for a substitution, whose writes nothing else reads."""
    words: list[Word] = []
    begins = True
    for at, token in enumerate([*tokens, ("break",)]):
        if begins and token[0] != "break" and _many_inputs(tokens, at):
            return False
        begins = token[0] in ("control", "break")
        if token[0] == "word":
            if at and tokens[at - 1][0] == "redirect":
                if not _told_target(tokens, at, given, inside):
                    return False
                continue
            words.append(token[1])
        elif token[0] == "inner":
            if not quiet(_tokens(token[1]), given, inside=True):
                return False
        elif token[0] in ("control", "break"):
            if words and token[1:] == ("(",) or not _quiet_command(words):
                return False
            words = []
    return True


def _told_target(tokens: list[tuple], at: int, given: told_values.Names | None, inside: bool) -> bool:
    """Whether the redirection to the word `at` writes no file, or one line_writes finds by its name."""
    operator, target = tokens[at - 1][1], tokens[at][1]
    if operator == ">&":
        return target.isdigit() or target == "-"
    if operator not in WRITES or target == NOWHERE:
        return True
    if target.expands:
        target = told_values.filled(target, told_values.before(tokens, at, given))
    return not (inside or expands(target) or target.globs or target.startswith("!") or OTHER_NAME.match(target))


def _quiet_command(words: list[Word]) -> bool:
    rest = list(words)
    while rest and (rest[0] in LEADS or ASSIGNMENT.fullmatch(rest[0])):
        if READ_BY_SHELL.fullmatch(rest.pop(0).partition("=")[0].rstrip("+")):
            return False
    if rest and rest[0] in HEADERS and len(rest) > 1 and READ_BY_SHELL.fullmatch(rest[1]):
        return False
    if not rest or rest[0] in HEADERS or rest[0] in ENDS:
        return True
    name = os.path.basename(rest[0])
    if name == "read" and "PATH" in rest[1:]:
        return False
    return name in QUIET and not (name == "ssh" and any(SSH_RUNS.fullmatch(word) for word in rest[1:]))
