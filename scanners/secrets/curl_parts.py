"""What of a command's curls is not looked through for secret keys: called by secret_check.py.

- A header or a cookie read from a file (`-H @file`, `--proxy-header @file`, `-b file`) keeps a token off the command line; it is
  how the sender signs in, not what is sent. Only credential headers are taken out of a header file: any
  other line of it is looked through as the body is. The same header written in the command
  (`-H "Authorization: ..."`) is in no payload to begin with. Those lines are left out only of what that
  option reads: the same file sent as a body, by this call or another of the command, is looked through.
- A call through a unix socket (`--unix-socket`) stays on this machine, whatever host its address names.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
from command_folder import CommandFolder  # noqa: E402
from shell_commands import simple_commands  # noqa: E402

CREDENTIAL = re.compile(r"(?i)^\s*(?:authorization|proxy-authorization|cookie|x-api-key|api-key|x-goog-api-key|"
                        r"x-auth-token|private-token)\s*:")
HEADER_OPTION = re.compile(r"(--(?:proxy-)?header=|--(?:proxy-)?header$|-[A-Za-z]*H)")
COOKIE_OPTION = re.compile(r"(--cookie=|--cookie$|-[A-Za-z]*b)")
SOCKET_OPTION = re.compile(r"--(?:abstract-)?unix-socket(?:=|$)")
ADDRESS = re.compile(r"(?i)^(?:https?://)?[A-Za-z0-9._-]+(?::\d+)?(?:/.*)?$")


class Curls(NamedTuple):
    signing_in: set[str]       # lines of files read to sign the sender in
    socket_hosts: set[str]     # hosts every curl of the command reaches through a unix socket


def read(command: str, cwd: str | CommandFolder) -> Curls:
    """The curl commands of `command`, as far as they keep something from being looked through."""
    try:
        commands = simple_commands(command)
    except ValueError:
        return Curls(set(), set())
    signing_in: set[str] = set()
    through_socket: set[str] = set()
    over_network: set[str] = set()
    for (words, _), folder in zip(commands, CommandFolder.along(commands, cwd, command)):
        if os.path.basename(words[0]) != "curl":
            continue
        signing_in |= signing_in_lines(words, folder)
        hosts = {urlsplit(word if "://" in word else f"http://{word}").hostname or ""
                 for word in words[1:] if ADDRESS.match(word) and ("://" in word or "/" in word)}
        is_socket = any(SOCKET_OPTION.match(word) for word in words[1:])
        (through_socket if is_socket else over_network).update(hosts)
    return Curls(signing_in, through_socket - over_network)


def signing_in_lines(words: list[str], folder: CommandFolder) -> set[str]:
    """The lines of the files one curl reads its credential headers and cookies from."""
    found: set[str] = set()
    for at, word in enumerate(words[1:], 1):
        for option, is_cookie in ((HEADER_OPTION, False), (COOKIE_OPTION, True)):
            if not (match := option.match(word)):
                continue
            value = word[match.end():] or (words[at + 1] if at + 1 < len(words) else "")
            # `-H @file` names a file by its `@`; `-b` names one by holding no `=`.
            if is_cookie and "=" not in value:
                found.update(lines_of(value.lstrip("@"), folder))
            elif not is_cookie and value.startswith("@"):
                found.update(line for line in lines_of(value[1:], folder) if CREDENTIAL.match(line))
    return found


def lines_of(ref: str, folder: CommandFolder) -> list[str]:
    """The lines of the file `ref` names from the folders the command may stand in."""
    out: list[str] = []
    for path in folder.paths_of(ref) or []:
        try:
            out += Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
    return out
