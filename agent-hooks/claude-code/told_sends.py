"""Which files a Bash command may hand on, where its words alone tell all of them: a send then waits for no look
that cannot list one of those (after_settle). None wherever they do not tell, and the send waits as before.

Only a closed list of programs is read, and each file that any word of the line names counts, whichever program
reads it: what `cat` feeds a pipe or writes for a later send is so among them. A word the shell fills in, a
pattern, a folder, a heredoc it fills in and any program not listed here leave the line untold. The one substitution
read is `"$(cat <paths>)"` as a value of `tabs deck`, which takes a value for a file only where it starts with `@`.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import NamedTuple

from shell_commands import WRITES, _tokens

#: Programs that hand nothing on of their own; FOLDERS of them may name a folder, whose names alone they read.
PLAIN = frozenset({"cd", "echo", "printf", "cat", "head", "tail", "grep", "wc", "ls", "date", "sleep", "true", "mkdir"})
FOLDERS = frozenset({"cd", "ls", "mkdir"})
#: Those that take something out, given the files their words name.
SENDERS = frozenset({"tabs", "gh", "scp"})
#: The `gh` commands read: those that only ask GitHub, and those that hand it the text of a file named.
GH_NOUNS = frozenset({"issue", "label", "pr", "release", "repo", "run", "workflow"})
GH_ASKS = frozenset({"view", "list", "status", "checks", "diff"})
GH_HANDS = frozenset({"comment", "create", "edit"})
GH_FLAGS = frozenset({"--body-file", "--body", "--title", "--repo", "-R", "--base", "--head", "--draft", "--label",
                      "--add-label", "--remove-label", "--assignee"})
#: The git commands that send nothing; SHOWS print what files hold that no word of theirs names.
GIT = frozenset({"add", "commit", "status", "log", "diff", "show", "rev-parse"})
SHOWS = frozenset({"status", "log", "diff", "show"})
#: The sed scripts that print lines by number or change text, and name no other file and no command.
SED_SCRIPT = re.compile(r"(?:\d+(?:,(?:\d+|\$))?p)(?:;\d+(?:,(?:\d+|\$))?p)*|s([|#/])(?:(?!\1).)*\1(?:(?!\1).)*\1[g\d]*")
_PATH = r"[^\s\"'`$\\;&|<>(){}\[\]*?!=-][^\s\"'`$\\;&|<>(){}\[\]*?!]*"
SUBSTITUTED = re.compile(rf"\$\((cat(?: +{_PATH})+)\)")
#: A word that is one double-quoted string whose only filled parts are such substitutions.
QUOTED = re.compile(rf'"(?:[^"$`\\]|\$\(cat(?: +{_PATH})+\))*"')
SEPARATORS = frozenset({";", "&&", "||", "|"})
WRITING = WRITES - {"<>"}
SCP_VALUED = frozenset({"-P", "-i", "-F", "-l"})
SCP_SWITCHES = frozenset({"-q", "-p", "-C", "-B", "-4", "-6"})


class _Untold(Exception):
    """The words do not tell all the line hands on."""


class _Command(NamedTuple):
    before: str     # what separates it from the command in front, "" for the first
    words: list[tuple[str | None, str]]     # (the word, None where the shell fills it in; the text it is written with)
    written: list[str]     # the files its redirections write


def files_sent(command: str, cwd: str) -> list[Path] | None:
    """The files the words of `command`, run in `cwd`, name or write, resolved; None where they may not be all
    it hands on."""
    try:
        commands, inner = _commands(command)
        return _files(commands, inner, cwd)
    except (_Untold, ValueError, OSError):
        return None


def _commands(line: str) -> tuple[list[_Command], list[str]]:
    """The simple commands of the line, and the command lines inside its words."""
    spots: list[tuple[int, int]] = []
    tokens = _tokens(line, places=spots)
    commands, inner = [_Command("", [], [])], []
    redirect = ""
    for token, (start, end) in zip(tokens, spots):
        kind = token[0]
        if kind == "inner":
            inner.append(token[1])
        elif kind == "redirect":
            redirect = token[1]
        elif kind == "heredoc":
            body = token[1][0]
            if body is None or body.expands:
                raise _Untold
            redirect = ""
        elif kind == "word":
            word = token[1]
            if word.globs or word.found or ("{" in word.bare and ("," in word.bare or ".." in word.bare)):
                raise _Untold
            if redirect in WRITING:
                if word.expands:
                    raise _Untold
                commands[-1].written.append(str(word))
            elif redirect in (">&", "<&"):
                if not (word.isdigit() or word == "-"):
                    raise _Untold
            elif redirect not in ("", "<", "<<<"):
                raise _Untold
            else:
                commands[-1].words.append((None if word.expands else str(word), line[start:end]))
            redirect = ""
        elif kind == "break" and not (commands[-1].words or commands[-1].written):
            continue     # a `|` or `&&` at the end of a line goes on to the next
        elif kind == "break" or token[1] in SEPARATORS:
            commands.append(_Command("\n" if kind == "break" else token[1], [], []))
            redirect = ""
        else:
            raise _Untold
    return commands, inner


def _files(commands: list[_Command], inner: list[str], cwd: str) -> list[Path]:
    folders = [Path(cwd)]
    written: set[Path] = set()
    found: list[Path] = []
    substituted: list[str] = []
    pipelines: list[set[str]] = []
    for at, command in enumerate(commands):
        if command.before != "|":
            pipelines.append(set())
        if not command.words:
            if command.written:
                raise _Untold
            continue
        program, *rest = (word for word, _ in command.words)
        follows = commands[at + 1].before if at + 1 < len(commands) else ""
        if program == "git" and rest[:1] == ["-C"] and len(rest) > 2:
            folders += [_at(folder, rest[1]) for folder in list(folders)]
            rest = rest[2:]
            del command.words[1:3]
        written |= {_at(folder, name) for folder in folders for name in command.written if name != "/dev/null"}
        for word, raw in command.words:
            if word is not None:
                continue
            if program != "tabs" or rest[:1] != ["deck"] or not QUOTED.fullmatch(raw):
                raise _Untold
            substituted += SUBSTITUTED.findall(raw)
            found += _substituted(raw, folders, written)
        if program == "cd":
            if len(rest) != 1 or command.before in ("|", "||") or follows == "|" or os.environ.get("CDPATH"):
                raise _Untold
            moved = [_at(folder, rest[0]) for folder in folders]
            if not (moved := [folder for folder in moved if folder.is_dir()]):
                raise _Untold
            folders += moved
            continue
        _known(program, rest, folders, written)
        if program == "git" and rest[0] in SHOWS:
            pipelines[-1].add("shows")
        if program in SENDERS:
            pipelines[-1].add("leaves")
        if any(name != "/dev/null" for name in command.written):
            pipelines[-1].add("leaves")
        for word in filter(None, rest):     # what a substitution reads is counted above
            for path in (_at(folder, spelled) for spelled in _spellings(word) for folder in folders):
                if path.is_dir():
                    if program not in FOLDERS:
                        raise _Untold
                elif path.exists() or path in written:
                    found.append(path)
    if sorted(inner) != sorted(substituted) or any({"shows", "leaves"} <= pipeline for pipeline in pipelines):
        raise _Untold
    return list(dict.fromkeys([*found, *written]))


def _known(program: str, rest: list[str], folders: list[Path], written: set[Path]) -> None:
    """Raise _Untold unless what this command hands on is among what its words name."""
    def there(name: str) -> bool:
        return any((path := _at(folder, name)).is_file() or path in written for folder in folders)

    if program in PLAIN:
        flags = [word for word in rest if word.startswith("-")]
        if program == "grep" and any(flag.startswith(("--rec", "--der", "--dir")) if flag.startswith("--")
                                     else set("rRd") & set(flag) for flag in flags):
            raise _Untold
    elif program == "sed":
        scripts = [word for word in rest if not word.startswith("-")]
        if set(rest) - set(scripts) - {"-n", "-E"} or not scripts or not SED_SCRIPT.fullmatch(scripts[0]):
            raise _Untold
    elif program == "git":
        if not rest or rest[0] not in GIT or any(word.startswith("--output") for word in rest):
            raise _Untold
    elif program == "tabs":
        if rest[:1] == ["deck"]:
            return
        # the file is the third word of each of these; a message of another tab's is not taken from the line
        if rest[:1] not in (["send"], ["report"], ["new"]) or len(rest) < 3 \
                or rest[1].startswith("-") or not there(rest[2]):
            raise _Untold
    elif program == "gh":
        if len(rest) < 2 or rest[0] not in GH_NOUNS:
            raise _Untold
        if rest[1] in GH_ASKS:
            return
        flags = {word.partition("=")[0] for word in rest if word.startswith("-")}
        if rest[1] not in GH_HANDS or flags - GH_FLAGS or "--body-file" not in rest[:-1] \
                or not there(rest[rest.index("--body-file") + 1]):
            raise _Untold
    elif program == "scp":
        plain, words = [], iter(rest)
        for word in words:
            if word in SCP_VALUED:
                next(words, None)
            elif not word.startswith("-"):
                plain.append(word)
            elif word not in SCP_SWITCHES:
                raise _Untold
        if len(plain) < 2 or ":" not in plain[-1] or not all(":" not in name and there(name) for name in plain[:-1]):
            raise _Untold
    else:
        raise _Untold


def _substituted(raw: str, folders: list[Path], written: set[Path]) -> list[Path]:
    """The files the substitutions of a value of `tabs deck` read. Untold where one may not be there as the line
    reads it, or where the value may start with `@`, which would name one more file."""
    found: list[Path] = []
    head = raw[1:raw.index("$(")]
    for code in SUBSTITUTED.findall(raw):
        for name in code.split()[1:]:
            paths = [path for folder in folders if (path := _at(folder, name)).is_file()]
            if not paths or set(paths) & written:
                raise _Untold
            if not head and not found and any(path.read_bytes()[:1] in (b"", b"@") for path in paths):
                raise _Untold
            found += paths
    if head.startswith("@"):
        raise _Untold
    return found


def _spellings(word: str) -> list[str]:
    """What of a word may name a file: the word, what follows `=`, what an option's letters may have stuck to them,
    each also without `@`."""
    letters = range(2, len(word)) if word.startswith("-") and not word.startswith("--") else ()
    parts = [word, *word.split("=", 1)[1:], *(word[at:] for at in letters)]
    return [spelled for part in parts for spelled in (part, part.removeprefix("@")) if spelled]


def _at(folder: Path, name: str) -> Path:
    path = folder / os.path.expanduser(name)
    try:
        return path.resolve()
    except RuntimeError as error:     # a loop of links
        raise _Untold from error
