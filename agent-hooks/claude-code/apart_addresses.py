"""The addresses of this machine a call writes in parts: a host here, a port there, a path in a third place. Called by
outgoing.py for code (`HTTPConnection("127.0.0.1", 8766)`, `base + "/x"`), for a URL a variable is in, and for what is
written to a raw socket (`nc`).

How the parts are put together is not worked out: every host of this machine is paired with every port and every path
written beside it. Like the addresses of connected.py, a pair counts only where a `local:` line decides that port and
path, so it closes what the operator closed and nothing else.
"""

from __future__ import annotations

import ast
import functools
import re
from collections.abc import Iterable, Sequence
from fnmatch import fnmatchcase
from typing import NamedTuple
from urllib.parse import urlsplit

import local_names
import text_reads
from syntax_trees import parsed, walked_of

DEFAULT_PORTS = ("80", "443")
#: A number below it is a count or a time (`timeout=10`), so a host beside it alone is asked at the default ports.
LOWEST_PORT = 80
PORT = re.compile(r"(?<![\w.])\d{2,5}(?![\w.]*\w)")
#: A string that is a host, with or without its port. A bare number is a port, a count or a time, not a host.
HOST = re.compile(r"(?=[^\s]*[A-Za-z.:])(\[[\da-fA-F:.]+\]|[\w.-]+|[\da-fA-F:]*::[\da-fA-F:.]*)(?::(\d{1,5}))?")
#: A path where it begins: not in the middle of a word, an address or another path.
PATH = re.compile(r"(?<![\w/:.~\\-])/[^\s'\"`<>{}]*")
#: A path written without its first slash (`f"{base}/{path}"`).
PATH_WITHOUT_SLASH = re.compile(r"[\w-]+/[\w./-]*")
QUOTED = re.compile(r"'((?:\\.|[^'\\\n])*)'|\"((?:\\.|[^\"\\\n])*)\"|`((?:\\.|[^`\\])*)`")
SHELL_WORD = re.compile(r"[^\s'\"`;|&<>()=]+")
#: What a shell fills in: `${x}`, `$x`, `$(...)`, `` `...` ``.
EXPANSION = re.compile(r"\$\{[^}]*\}|\$\w+|\$\([^)]*\)|`[^`]*`")
FILLED_IN = "\0"
SCHEME = re.compile(r"(?i)^(?:https?|wss?):/*")
AUTHORITY_AND_PATH = re.compile(r"([^/?#]*)(.*)", re.S)


class Parts(NamedTuple):
    hosts: Sequence[str]
    ports: Sequence[str]
    paths: Sequence[str]


def in_code(code: str, *, python: bool, decided: Sequence[str]) -> list[str]:
    """The addresses the strings and numbers of `code` make. `decided` are the port patterns of the `local:` lines."""
    if not decided:
        return []
    parts = _python_parts(code) if python else _written_parts(*_quoted_literals(code))
    return paired(_reaching(parts), decided)


def in_url(url: str, line: str, decided: Sequence[str]) -> list[str]:
    """The addresses a URL of the command line `line` may be, once the shell has filled it in. What the URL says itself
    is taken from it, and only what it leaves to a variable from the rest of the line."""
    if not EXPANSION.search(url):
        return [url]
    if not decided:
        return []
    authority, path = AUTHORITY_AND_PATH.fullmatch(SCHEME.sub("", EXPANSION.sub(FILLED_IN, url))).groups()
    beside = in_line(line)
    host, port = _split(authority)
    known = path.split("/")[1:2]
    return paired(Parts([host] if host and FILLED_IN not in host else beside.hosts,
                        [port] if port.isdecimal() else beside.ports,
                        [path] if known and known[0] and FILLED_IN not in known[0] else beside.paths), decided)


def in_line(line: str) -> Parts:
    """The parts of addresses a command line holds."""
    words = SHELL_WORD.findall(EXPANSION.sub(" ", line))
    return _parts([*words, *(text for match in QUOTED.finditer(line) for text in match.groups() if text)],
                  PORT.findall(line))


def at_socket(host: str, port: str, sent: str, line: str, decided: Sequence[str]) -> list[str]:
    """The addresses a request written to a socket may ask for: `sent` is what the call is known to write there."""
    paths = [*PATH.findall(sent), *in_line(line).paths]
    return paired(Parts([host], [port], paths), decided)


def paired(parts: Parts, decided: Sequence[str]) -> list[str]:
    """Each host with each port a line decides, asked for each path and for the root, which stands for a whole port."""
    ends = [f"http://{_bracketed(host)}:{port}" for host in parts.hosts for port in parts.ports
            if _is_decided(f"http://{_bracketed(host)}:{port}", decided)]
    paths = dict.fromkeys(["/", *parts.paths])
    return [end + path for end in ends for path in paths]


def _is_decided(end: str, decided: Sequence[str]) -> bool:
    ports = {name.removeprefix("local:").partition("/")[0] for name in local_names.names(end)}
    return any(fnmatchcase(port, pattern) for port in ports for pattern in decided)


def _parts(strings: Iterable[str], numbers: Iterable[str]) -> Parts:
    return _reaching(_written_parts(strings, numbers))


def _reaching(parts: Parts) -> Parts:
    """`parts` with the hosts of this machine alone, asked at each call."""
    return parts._replace(hosts=[host for host in parts.hosts if local_names.reaches_here(host.strip("[]"))])


def _written_parts(strings: Iterable[str], numbers: Iterable[str]) -> Parts:
    """The parts of addresses strings and numbers hold, whosever the hosts are."""
    hosts: list[str] = []
    ports = list(numbers)
    bare = False        # a host is written with no port beside it
    paths: list[str] = []
    for text in strings:
        for address in local_names.in_code(text):
            host, port, path = _read(address)
            hosts.append(host)
            ports += [port] if port else DEFAULT_PORTS
            paths.append(path)
        if match := HOST.fullmatch(text.strip()):
            hosts.append(match[1])
            ports += [match[2]] if match[2] else []
            bare = bare or not match[2]
        ports += PORT.findall(text)
        paths += PATH.findall(text)
        if PATH_WITHOUT_SLASH.fullmatch(text):
            paths.append(f"/{text}")
    if bare and not any(int(port) >= LOWEST_PORT for port in ports):
        ports += DEFAULT_PORTS
    return Parts([host for host in dict.fromkeys(hosts) if host], list(dict.fromkeys(ports)),
                 list(dict.fromkeys(path for path in paths if path)))


@functools.cache
@text_reads.kept("address_parts", variants=(), late=True, encode=lambda parts: [list(each) for each in parts],
                 decode=lambda kept: Parts(*kept))
def _python_parts(code: str) -> Parts:
    """_written_parts of Python code, which its text alone tells: kept with a file a call imports."""
    return _written_parts(*python_literals(code))


@functools.cache
def python_literals(code: str) -> tuple[Sequence[str], Sequence[str]]:
    """The strings and the whole numbers Python code holds, but for the strings that stand alone (docstrings)."""
    try:
        tree = parsed(code)
    except (SyntaxError, ValueError, RecursionError):
        return _quoted_literals(code)
    alone = {id(node.value) for node in walked_of(tree, ast.Expr)}
    strings, numbers = [], []
    for node in walked_of(tree, ast.Constant):
        if type(node.value) is int:
            numbers.append(str(node.value))
        elif id(node) not in alone and isinstance(node.value, (str, bytes)):
            strings.append(node.value if isinstance(node.value, str) else node.value.decode("latin-1"))
    return tuple(strings), tuple(numbers)


def _quoted_literals(code: str) -> tuple[list[str], list[str]]:
    return [text for match in QUOTED.finditer(code) for text in match.groups() if text], PORT.findall(code)


def _read(address: str) -> tuple[str, str, str]:
    """The host, the port ("" when none is written) and the path of an address, as far as they can be read."""
    authority, path = AUTHORITY_AND_PATH.fullmatch(SCHEME.sub("", address)).groups()
    host, port = _split(authority)
    return host, port if port.isdecimal() else "", urlsplit(path).path


def _split(authority: str) -> tuple[str, str]:
    """The host and what is written as its port."""
    host, _, port = authority.rpartition("@")[2].partition(":") if "[" not in authority else \
        authority.rpartition("@")[2].partition("]:")
    return host.strip("[]"), port


def _bracketed(host: str) -> str:
    return f"[{host}]" if ":" in host and not host.startswith("[") else host
