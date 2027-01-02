"""The operation a call asks of the operator's phone, as a send destination of its own:
`local:<port>/device/ops/<op>`. The client takes `POST /device/ops` with the operation in the body's `op`, and
`cpc device <type> <operation>` asks the same thing, so a line of destinations.txt can hold one operation to the
operator's order and leave the others as they are. An operation that is not written where it can be read (a
variable, a file, a pipe) is `?`.

Such a name is added only where a line says of it what it does not say of `/device/ops` itself, or holds it to an
order or closes it: a machine with no such line judges every call as it did before.

Called by outgoing.py. Judging only: it is handed the line or the code, what CPC_URL holds, and send-scan's module.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence
from types import ModuleType

import apart_addresses
import destination_words
import handed_to_addresses
import local_names
from shell_commands import expands, globs

#: The variable `cpc` takes the backend's address from, and the address it takes without it.
URL_VARIABLE = "CPC_URL"
DEFAULT_URL = "http://127.0.0.1:8765"
DOOR = "/device/ops"
UNTOLD = "?"
#: The words after `cpc device` that ask the app for nothing: help, and what the backend holds itself.
NO_OPERATION = frozenset({"-h", "--help", "screen", "screenshot"})
HELP = frozenset({"-h", "--help"})
#: The widget's words the backend answers itself; any other (`widget reload`) is an operation of the app.
HELD_BY_BACKEND = frozenset({"set", "clear"})
OPERATION = re.compile(r"[\w.-]+")

HOLDS_DOOR = re.compile(r"/device/+ops(?![\w.-])")
#: A word of a command line; a `${...}` stays whole.
WORD = re.compile(r"(?:\$\{[^}]*\}|[^\s'\"`;|&<>()])+")
NAMED_BY = re.compile(r"^(?:-[\w-]*|\w+)=")
#: Where `op` is given a value: a key of an object, a keyword argument, a subscript or a name set.
KEY = re.compile(r"(?<![\w.$-])([\"']?)op\1\s*\]?\s*[:=](?!=)\s*")
#: A value written out whole: quoted, and nothing joined to it.
VALUE = re.compile(r"([\"'])([\w.-]+)\1(?=\s*(?:[,})\]]|$))", re.M)
ESCAPES = re.compile(r"\\+(?=[\"'])")
QUOTING = str.maketrans("", "", "\\\"'")


def cpc_names(words: Sequence[str], assigned: Iterable[str], inherited: str | None,
              judged: ModuleType) -> list[str]:
    """The names `cpc <words>` sends to. `assigned` are the values the line gives CPC_URL, `inherited` the one
    it is run with."""
    if not (operation := _cpc_operation(words)):
        return []
    urls = [*assigned, inherited or DEFAULT_URL]
    bases = _bases(url.rstrip("/") + DOOR for url in urls if not _filled_in(url))
    return _held(bases or _bases([DEFAULT_URL + DOOR]), [operation], judged)


def line_names(sends: Iterable, line: str, inherited: str | None, runtime_word: str,
               judged: ModuleType) -> list[tuple]:
    """(send, name) for each operation the sends of a command line ask for: a send to `/device/ops`, or one
    whose address the line writes with a variable ahead of that path. `runtime_word` is what a send says of a
    body or an address the shell fills in."""
    sending = [send for send in sends if not send.reading]
    written = _line_bases(line, inherited)
    found = []
    for send in sending:
        bases = _bases([f"http://127.0.0.1:{send.dest[len('local:'):]}"]) if send.dest.startswith("local:") else []
        if not bases and send.unknown:
            bases = written
        if not bases:
            continue
        # The body is read where the command itself holds it: what a file or a pipe feeds is not.
        if not send.unknown and _is_written(send.payload, line):
            operations = _operations(send.payload)
        else:
            operations = _operations(line) if send.unknown == runtime_word else [UNTOLD]
        found += [(send, name) for name in _held(bases, operations, judged)]
    return found


def code_names(code: str, python: bool, inherited: str | None, judged: ModuleType) -> list[str]:
    """The names that code which calls out sends to, where it writes the path: its address may be put together
    as it runs, so each port of this machine it writes is taken, and the one `cpc` would use."""
    calls_out = handed_to_addresses.PYTHON_CALLS_OUT if python else handed_to_addresses.OTHER_CALLS_OUT
    if not (HOLDS_DOOR.search(code) and calls_out.search(code)):
        return []
    url = inherited if inherited and not _filled_in(inherited) else DEFAULT_URL
    addresses = apart_addresses.in_code(code, python=python, decided=("*",))
    return _held(_bases([*addresses, url.rstrip("/") + DOOR]), _operations(code), judged)


def _cpc_operation(words: Sequence[str]) -> str:
    """The operation `cpc <words>` asks the app for, "" where it asks for none."""
    if not words or words[0] != "device" and not expands(words[0]):
        return ""
    if expands(words[0]):
        return UNTOLD
    rest = words[1:]
    if not rest or rest[0] in NO_OPERATION:
        return ""
    if rest[0] == "widget" and (len(rest) == 1 or rest[1] in HELD_BY_BACKEND):
        return ""
    if len(rest) == 1:
        return UNTOLD if expands(rest[0]) else ""     # a filled word may be both the type and the operation
    if rest[1] in HELP:
        return ""
    if any(expands(word) or globs(word) for word in rest[:2]):
        return UNTOLD
    operation = f"{rest[0]}.{rest[1]}"
    return operation if OPERATION.fullmatch(operation) else UNTOLD


def _operations(text: str) -> list[str]:
    """The operations a body or a piece of code names, `?` for one it does not write out."""
    try:
        body = json.loads(text)
    except (ValueError, RecursionError):
        body = None
    if isinstance(body, dict):
        operation = body.get("op")
        return [operation if isinstance(operation, str) and OPERATION.fullmatch(operation) else UNTOLD]
    plain = ESCAPES.sub("", text)
    values = [VALUE.match(plain, key.end()) for key in KEY.finditer(plain)]
    return list(dict.fromkeys(value[2] if value else UNTOLD for value in values)) or [UNTOLD]


def _is_written(payload: str, line: str) -> bool:
    """Whether the command line holds the body itself, however it quotes it."""
    held = line.translate(QUOTING)
    lines = [each.translate(QUOTING).strip() for each in payload.splitlines()]
    return any(lines) and all(each in held for each in lines)


def _filled_in(url: str) -> bool:
    return "$" in url or "`" in url


def _line_bases(line: str, inherited: str | None) -> list[str]:
    """The doors the words of a command line name. One with a variable the line does not settle is taken as the
    backend `cpc` would ask."""
    urls = []
    for word in WORD.findall(line):
        if not HOLDS_DOOR.search(word):
            continue
        url = destination_words.with_line_values(NAMED_BY.sub("", word), line)
        if _filled_in(url):
            url = (inherited if inherited and not _filled_in(inherited) else DEFAULT_URL).rstrip("/") + DOOR
        urls.append(url)
    return _bases(urls)


def _bases(urls: Iterable[str]) -> list[str]:
    """`local:<port>/device/ops` for each of the addresses that is that path on this machine."""
    return list(dict.fromkeys(name for url in urls for name in local_names.names(url) if name.endswith(DOOR)))


def _held(bases: Sequence[str], operations: Sequence[str], judged: ModuleType) -> list[str]:
    """The names of the operations at `bases` that a line has something of their own to say about."""
    names = []
    for base in bases:
        for operation in operations:
            name = f"{base}/{operation}"
            try:
                where, ordered = judged.find(name)
                if not (ordered or where == judged.BLOCK or (where, ordered) != judged.find(base)):
                    continue
            except judged.Broken:
                pass        # the check then refuses for the file that cannot be read
            names.append(name)
    return names
