"""Where a curl, wget or HTTPie call connects when that is not where its URL says. outgoing.py asks it twice:

`addresses` for what it asks local_names about. Like those names they close only what a line blocks. Every place
the call may connect is paired with every path it asks for. Which URL an option applies to is not worked out: a
pair counts only where the operator closed that port and path.

`machines` for the machines a curl or wget is told to go through or to connect to, which take what it sends as
the machine its URL names does.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from urllib.parse import urlsplit

import destination_words
import given_variables

PROXY_OPTIONS = frozenset({"-x", "--proxy", "--proxy1.0", "--preproxy", "--socks4", "--socks4a", "--socks5",
                           "--socks5-hostname"})
# A proxy set as a variable (before the command, exported, or as wget's `-e`).
PROXY_VARIABLE = re.compile(r"(?i)(?<!\w)(?:https?|all)_proxy\s*=\s*[\"']?([^\s\"';&|<>]+)")
# The same variables by the names a line sets them, for the machines they name.
PROXY_NAMES = frozenset(name for lower in ("http_proxy", "https_proxy", "all_proxy") for name in (lower, lower.upper()))
HTTPIE_PROXY = re.compile(r"(?i)^(?:https?|all):(?=.)")
OUTSIDE_BRACKETS = re.compile(r":(?![^\[]*\])")
BEFORE_PATH = re.compile(r"^(?:[A-Za-z][\w+.-]*:)?/*[^/?#]*")
PROXY_PORT = 1080       # curl's, for a proxy written without one
# In place of the URLs of a call where only the host counts: `--connect-to ::host:` then still names its host.
NO_URL = [("", "443")]


def addresses(tool: str, words: list[str], command: str, urls: list[str]) -> list[str]:
    """The addresses the call may connect to other than those it is given, as URLs."""
    ends: list[tuple[str, str]] = []
    targets: list[str] = []
    asked = [_end(url) for url in urls]
    for flag, value in _options(words):
        if tool == "curl" and flag == "--request-target":
            targets.append(value)
            ends += asked
        else:
            ends += _ends_of(tool, flag, value, asked)
    ends += [_end(value, PROXY_PORT) for value in PROXY_VARIABLE.findall(command)]
    paths = [BEFORE_PATH.sub("", url, count=1) or "/" for url in urls] + targets
    return list(dict.fromkeys(f"http://{_bracketed(host)}:{port}{path if path.startswith('/') else '/' + path}"
                              for host, port in ends if host and str(port).isdecimal() for path in paths))


def machines(tool: str, words: list[str], command: str) -> list[str]:
    """The machines a curl or wget is told to go through, to connect to in place of the one it names or to ask
    for that one's address, as URLs: by the options of `words` and by the proxy variables `command` sets. A
    variable the session already has is none of the line's, and a host the line does not spell out is left out."""
    ends: list[tuple[str, str]] = []
    for flag, value in _options(words):
        value = destination_words.with_line_values(value, command)
        ends += _ends_of(tool, flag, value, NO_URL)
        if tool == "curl" and flag == "--doh-url":
            ends.append(_end(value))
    ends += [_end(destination_words.with_line_values(value, command), PROXY_PORT)
             for value in given_variables.values_set(command, PROXY_NAMES)]
    return list(dict.fromkeys(f"http://{_bracketed(host)}:{port}/" for host, port in ends
                              if host and str(port).isdecimal() and not given_variables.UNSPELLED.search(host)))


def _options(words: list[str]) -> Iterator[tuple[str, str]]:
    """Each word of a call with the value it would take as an option: what follows its `=`, else the next word."""
    for at, word in enumerate(words):
        flag, joined, value = word.partition("=") if word.startswith("--") else (word, "", "")
        if not joined:
            value = words[at + 1] if at + 1 < len(words) else ""
        if value:
            yield flag, value


def _ends_of(tool: str, flag: str, value: str, asked: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """The hosts and ports one option tells the call to connect to; `asked` are those of its URLs, which a
    `--connect-to` that leaves a host or a port empty keeps."""
    if tool == "curl" and flag == "--resolve":
        fields = value.lstrip("+").split(":", 2)
        if len(fields) == 3:
            return [(address, fields[1]) for address in fields[2].split(",") if address]
    elif tool == "curl" and flag == "--connect-to":
        fields = OUTSIDE_BRACKETS.split(value)
        if len(fields) == 4:
            hosts = [fields[2]] if fields[2] else [host for host, _ in asked]
            ports = [fields[3]] if fields[3] else [port for _, port in asked]
            return [(host, port) for host in hosts for port in ports]
    elif tool == "curl" and flag in PROXY_OPTIONS:
        return [_end(value, PROXY_PORT)]
    elif tool == "http" and flag == "--proxy":
        return [_end(HTTPIE_PROXY.sub("", value, count=1), PROXY_PORT)]
    return []


def _end(url: str, default: int | None = None) -> tuple[str, str]:
    """The host and port an address connects to; no host when it cannot be read."""
    try:
        parts = urlsplit(url if "://" in url else f"http://{url}")
        port = parts.port or default or (443 if parts.scheme in ("https", "wss") else 80)
        return parts.hostname or "", str(port)
    except ValueError:
        return "", ""


def _bracketed(host: str) -> str:
    return f"[{host}]" if ":" in host and not host.startswith("[") else host
