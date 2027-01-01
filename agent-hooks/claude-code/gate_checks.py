"""What the send gate asks of a send by itself, beside what the guard asks of the call it makes, what ssh carries
beside a command, and how the words of ssh and sftp are told apart.

The checks are called by send_gate.py with the words the shell has filled in, the input and the environment; each
answers with why the send does not go, or None. carried_beside, ssh_words, sftp_words and batch_file are asked by
outgoing.py of a send as the line writes it.
Nothing is read or run here.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Mapping
from fnmatch import fnmatchcase

from programs import registry

#: A name of a variable whose value is a secret: one of its parts says so (`DB_PASSWORD`, not `KEYBOARD_LAYOUT`).
SECRET_PART = re.compile(r"(?:^|_)(?:\w*TOKEN|(?:API|ACCESS|PRIVATE)?KEY|\w*SECRET|\w*PASSW(?:OR)?D|PASS|CREDENTIALS?)(?:_|$)", re.IGNORECASE)
#: The password in an address (`postgres://user:password@host/`).
PASSWORD_IN_ADDRESS = re.compile(r"://[^/\s:@]*:([^@/\s]+)@")
#: A shorter value of a variable is as likely a word of its own (`TOKEN=x`).
SHORTEST_SECRET = 8
#: Where a file is, there already or not yet: such a value of `SSH_KEY` names the key and is not it.
PLACE = re.compile(r"(?:~|\.{0,2}/)[^\s]*")
#: What ssh hands on of the environment by itself, as many a machine's settings ask it to, and what a value of it is.
LOCALE_NAME = re.compile(r"LANG(?:UAGE)?|LC_\w+")
_LANGUAGE = r"(?:C|POSIX|UTF-8|[a-z]{2,3}(?:_[A-Z]{2})?)(?:\.[A-Za-z0-9-]{1,12})?(?:@[a-z]{1,10})?"
LOCALE = re.compile(rf"(?:{_LANGUAGE}(?::{_LANGUAGE})*)?")
#: The options of ssh by which a value of the line's own travels to the other machine beside the command.
HANDS_ON = re.compile(r"\s*(?:setenv|sendenv)\b", re.IGNORECASE)
#: The options of sftp that take a value (`man sftp`): its letters are neither scp's nor ssh's.
SFTP_VALUED = frozenset("BDFJPRSXbcilos")
#: The names by which sftp's `-b` takes the standard input for its file.
STANDARD_INPUT = frozenset({"-", "/dev/stdin", "/dev/fd/0"})


def secret_carried(words: list[str], fed: bytes, environment: Mapping[str, str]) -> str | None:
    """A value of the environment that is a secret and goes in the words or the input: it may have no shape a scan for
    keys knows."""
    going = "\n".join(words).encode("utf-8", "surrogateescape") + b"\n" + fed
    for name, value in environment.items():
        named = [value] if SECRET_PART.search(name) and not PLACE.fullmatch(value) else []
        for secret in (*named, *PASSWORD_IN_ADDRESS.findall(value)):
            if len(secret) >= SHORTEST_SECRET and os.fsencode(secret) in going:
                return f"it carries the value of ${name}, which is a secret by its name or its form"
    return None


def carried_aside(words: list[str], environment: Mapping[str, str]) -> str | None:
    """What would go to the other machine in a place the guard's scan of a call does not look at."""
    shell = environment.get("RSYNC_RSH", "").split()     # the words of the ssh an rsync starts
    for before, word in zip(["", *words, *shell], [*words, *shell]):
        value = word if before == "-o" else word[2:] if word.startswith("-o") else ""
        if HANDS_ON.match(value):
            return "it hands a variable on with SetEnv or SendEnv, which is not scanned: write the value in the command"
    for name, value in environment.items():
        if LOCALE_NAME.fullmatch(name) and not LOCALE.fullmatch(value):
            return f"${name} holds something else than the name of a language, and ssh may hand it on"
    return None


def carried_beside(options: Iterable[tuple[str, str | None]], assignments: Iterable[str]) -> list[str]:
    """What ssh takes to the other machine beside the command and its input, of what the line writes: the text of each
    SetEnv, each variable the line sets that a SendEnv names, and a `LANG` or `LC_*` it sets to something else than the
    name of a language. `options` are ssh's, each with its value; `assignments` are the line's (`NAME=value`)."""
    beside, sent_names = [], []
    for option, value in options:
        if option == "-o" and value and (found := HANDS_ON.match(value)):
            rest = value[found.end():].lstrip(" \t=")
            if found.group().strip().lower() == "setenv":
                beside.append(rest)
            else:
                sent_names += rest.replace('"', "").split()
    for assignment in assignments:
        name, _, value = assignment.partition("=")
        name = name.rstrip("+")
        if any(fnmatchcase(name, pattern) for pattern in sent_names) \
                or LOCALE_NAME.fullmatch(name) and not LOCALE.fullmatch(value):
            beside.append(assignment)
    return beside


def ssh_words(words: list[str]) -> tuple[list[tuple[str, str | None]], str | None, list[str]]:
    """(options, machine, command) of the words handed to ssh, each option with its value as outgoing.split_options
    tells them, and each letter of a bundle an option of its own. ssh takes options behind the machine's name too; the
    command starts at the next word that is no option, or behind a `--`, and every word of it is the command's. Behind a
    `--` that stands before the name, no word is an option."""
    return _around_machine(words, registry.letters_of("ssh", "sends", "short_options_with_value"))


def sftp_words(words: list[str]) -> tuple[list[tuple[str, str | None]], str | None, list[str]]:
    """(options, destination, the words behind it) of the words handed to sftp, told apart as ssh_words does."""
    return _around_machine(words, SFTP_VALUED)


def batch_file(options: list[tuple[str, str | None]]) -> str | None:
    """The file sftp, with these options, takes its commands from in place of its standard input (`-b`); None where
    it takes them from the input. sftp refuses a second `-b`, so the first is the one."""
    named = next((value for option, value in options if option == "-b" and value), None)
    return None if named in STANDARD_INPUT else named


def _around_machine(words: list[str],
                    valued: frozenset[str]) -> tuple[list[tuple[str, str | None]], str | None, list[str]]:
    """ssh_words for a program whose letters that take a value are `valued`."""
    options: list[tuple[str, str | None]] = []
    machine, at = None, 0
    while at < len(words):
        word = words[at]
        if word == "--":
            at += 1
            if machine is None and at < len(words):
                machine, at = words[at], at + 1
            break
        if not word.startswith("-") or word == "-":
            if machine is not None:
                break
            machine = word
            at += 1
            continue
        for place, letter in enumerate(word[1:], 1):
            if letter not in valued:
                options.append((f"-{letter}", None))
                continue
            value = word[place + 1:] or None
            if value is None and at + 1 < len(words):
                at += 1
                value = words[at]
            options.append((f"-{letter}", value))
            break
        at += 1
    return options, machine, words[at:]


def reads_nothing(words: list[str]) -> bool:
    """Whether ssh, handed these words, is told to leave its standard input alone (`-n`, `-f`), which a loop around it
    may still read."""
    return any(option in ("-n", "-f") for option, _ in ssh_words(words)[0])
