"""What a setting of git that names a program hands to a shell, however the setting is written: `-c`, `git config`,
`--config-env`, the GIT_CONFIG_KEY_n pairs, or the text of a config file. `shell_commands.run_lines` and the entry
guard (`area-guard.py`) ask it, and judge each line as a command of the call. Which keys name a program is the
`runs_lines` entry of git in the program table.

Judgement of words and of text: it reads no file and asks no one.

Not seen: a key that names a program by its path alone (`mergetool.<tool>.path`), and a config file written by a
program whose text the line does not spell (`sed -i`, a copy).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

#: The words of `git config` under which the words after the key are written; the other writing ones take away or open.
PUTTING = frozenset({"set", "--add", "--replace-all"})
ASSIGNMENT = re.compile(r"([A-Za-z_]\w*)=(.*)", re.DOTALL)
GIVEN_KEY = re.compile(r"GIT_CONFIG_KEY_(\d+)")
CONFIG_ENV = "--config-env"

HEADER = re.compile(r'\[\s*([A-Za-z][\w-]*)(?:\.([^\]"\s]+))?(?:\s+"((?:[^"\\]|\\.)*)")?\s*\]')
KEY_LINE = re.compile(r"([A-Za-z][\w-]*)\s*=\s*(.*)")
ESCAPES = {"n": "\n", "t": "\t", "b": "\b"}
#: What a key with no section before it (a part of a file, as an Edit writes it) is read as.
LOOSE_KEYS = {
    "askpass": "core.askpass", "clean": "filter.x.clean", "cmd": "difftool.x.cmd", "command": "diff.x.command",
    "driver": "merge.x.driver", "editor": "core.editor", "external": "diff.external", "fsmonitor": "core.fsmonitor",
    "pager": "core.pager", "process": "filter.x.process", "program": "gpg.program", "smudge": "filter.x.smudge",
    "sshcommand": "core.sshcommand", "textconv": "diff.x.textconv",
}

#: A place in the format of `printf` that takes a word.
FORMAT_SLOT = re.compile(r"%[-+ #0-9.]*[bsq]")


def line_of(entry: Mapping[str, object], key: str, value: str) -> str | None:
    """The line git hands to a shell for `key = value`, by the `runs_lines` entry of git, or None where it hands
    none (a plain alias is git's own subcommand line and is not one)."""
    if re.fullmatch(str(entry.get("setting", "(?!)")), key, re.I):
        return value
    if value.startswith(("!", "/")) and re.fullmatch(str(entry.get("helper_setting", "(?!)")), key, re.I):
        if re.fullmatch(str(entry.get("idle_helper", "(?!)")), value.removeprefix("!")):
            return None
        return f"{value.removeprefix('!')} {entry.get('helper_word')}"
    if value.startswith("!") and re.fullmatch(str(entry.get("bang_setting", "(?!)")), key, re.I):
        return value[1:]
    return None


def written_by_config(words: Sequence[str], read_words: frozenset[str], write_words: frozenset[str],
                      valued: frozenset[str]) -> tuple[str, str] | None:
    """(the key, the value) the words after `git config` write, or None for a read, a removal or an edit. The
    tables are git's in the program table."""
    positional: list[str] = []
    flags: set[str] = set()
    at = 0
    while at < len(words):
        word = words[at]
        # an option stands before the key and its value; a value may start with `-` itself
        if word.startswith("-") and word != "--" and len(positional) < (2 if positional[:1] == ["set"] else 1):
            flag, equals, _ = word.partition("=")
            flags.add(flag)
            at += 1 if flag in valued and not equals else 0
        elif word != "--":
            positional.append(word)
        at += 1
    if (flags | set(positional[:1])) & (read_words | (write_words - PUTTING)):
        return None
    if positional[:1] == ["set"]:
        positional = positional[1:]
    return (positional[0], positional[1]) if len(positional) > 1 else None


def given_by_words(words: Sequence[str]) -> list[tuple[str, str]]:
    """(the key, the value) of each setting the words of a whole line give by variables: the GIT_CONFIG_KEY_n and
    GIT_CONFIG_VALUE_n pairs, and `--config-env key=VAR` with the value the line sets VAR to."""
    assigned = {found[1]: found[2] for word in words if (found := ASSIGNMENT.fullmatch(word))}
    settings = [(key, assigned.get(f"GIT_CONFIG_VALUE_{found[1]}", "")) for name, key in assigned.items()
                if (found := GIVEN_KEY.fullmatch(name))]
    for at, word in enumerate(words):
        if word == CONFIG_ENV and at + 1 < len(words):
            spelled = words[at + 1]
        elif word.startswith(CONFIG_ENV + "="):
            spelled = word.partition("=")[2]
        else:
            continue
        key, _, variable = spelled.rpartition("=")
        if variable in assigned:
            settings.append((key, assigned[variable]))
    return settings


def written_text(program: str, args: Sequence[str]) -> str | None:
    """The text `echo`, `printf` or `cat` (of a heredoc, its body a word) puts out, or None for another program."""
    if program == "cat":
        return "\n".join(word for word in args if not word.startswith("-"))
    if program == "echo":
        words = list(args)
        while words[:1] in (["-n"], ["-e"], ["-E"]):
            del words[0]
        return _spelled_breaks(" ".join(words))
    if program != "printf":
        return None
    words = list(args[1:] if args[:1] == ["--"] else args)
    if not words:
        return ""
    shape, values = words[0], words[1:]
    out = []
    while True:
        taken = len(values)
        out.append(FORMAT_SLOT.sub(lambda _: values.pop(0) if values else "", shape))
        # the format is used again while words are left, and once where it takes none
        if not values or len(values) == taken:
            break
    return _spelled_breaks("".join(out))


def in_text(text: str) -> list[tuple[str, str]]:
    """(the key, the value) of each setting the text of a git config file writes."""
    found: list[tuple[str, str]] = []
    section = ""
    for raw in text.replace("\\\n", "").split("\n"):
        line = raw.strip()
        while header := HEADER.match(line):
            section = ".".join(part for part in (header[1].lower(), header[2] or header[3]) if part)
            line = line[header.end():].strip()
        if not (pair := KEY_LINE.match(line)):
            continue
        name = pair[1].lower()
        key = f"{section}.{name}" if section else LOOSE_KEYS.get(name, "")
        if key:
            found.append((key, _value(pair[2])))
    return found


def _value(spelled: str) -> str:
    """A value as git reads it from a file: quotes taken off, escapes read, a comment left out."""
    out, quoted, at = [], False, 0
    while at < len(spelled):
        letter = spelled[at]
        if letter == "\\" and at + 1 < len(spelled):
            at += 1
            out.append(ESCAPES.get(spelled[at], spelled[at]))
        elif letter == '"':
            quoted = not quoted
        elif letter in "#;" and not quoted:
            break
        else:
            out.append(letter)
        at += 1
    return "".join(out).strip()


def _spelled_breaks(text: str) -> str:
    """`\\n` and `\\t` written as two letters, as the blanks they print."""
    return text.replace("\\n", "\n").replace("\\t", "\t")
