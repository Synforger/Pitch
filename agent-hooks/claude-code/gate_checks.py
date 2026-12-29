"""What the send gate asks of a send by itself, beside what the guard asks of the call it makes.

Called by send_gate.py with the words the shell has filled in, the input and the environment. Nothing is read or run here.
Each check answers with why the send does not go, or None.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping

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
    for before, word in zip(["", *words], words):
        value = word if before == "-o" else word[2:] if word.startswith("-o") else ""
        if HANDS_ON.match(value):
            return "it hands a variable on with SetEnv or SendEnv, which is not scanned: write the value in the command"
    for name, value in environment.items():
        if LOCALE_NAME.fullmatch(name) and not LOCALE.fullmatch(value):
            return f"${name} holds something else than the name of a language, and ssh may hand it on"
    return None


def reads_nothing(words: list[str]) -> bool:
    """Whether ssh, handed these words, is told to leave its standard input alone (`-n`, `-f`), which a loop around it
    may still read. ssh takes options behind the machine's name too, up to the command."""
    valued = registry.letters_of("ssh", "sends", "short_options_with_value")
    at, machine = 0, False
    while at < len(words):
        word = words[at]
        if word == "--" or not word.startswith("-"):
            if machine:
                return False        # the command starts here
            at += word == "--"
            machine = True
            at += 1
            continue
        for place, letter in enumerate(word[1:], 1):
            if letter in "nf":
                return True
            if letter in valued:
                at += place == len(word) - 1       # its value is the next word
                break
        at += 1
    return False
