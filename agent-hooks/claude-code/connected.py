"""Where a curl, wget or HTTPie call connects when that is not where its URL says. outgoing.py asks it twice:

`addresses` for what it asks local_names about. Like those names they close only what a line blocks. Every place
the call may connect is paired with every path it asks for. Which URL an option applies to is not worked out: a
pair counts only where the operator closed that port and path.

`machines` for the machines a curl, wget, HTTPie, `git push` or gh call is told to go through or to connect to,
which take what it sends as the machine it names does. One a file holds (`-x "$(cat file)"`, `--alt-svc file`) is
read with what the caller reads files by; where the line itself makes that file, in the words the line writes there.
"""

from __future__ import annotations

import functools
import re
import shlex
from collections.abc import Callable, Iterator
from urllib.parse import urlsplit

import destination_words
import given_variables
import send_program_variables
from programs import registry

PROXY_OPTIONS = frozenset({"-x", "--proxy", "--proxy1.0", "--preproxy", "--socks4", "--socks4a", "--socks5",
                           "--socks5-hostname"})
# A proxy set as a variable (before the command, exported, or as wget's `-e`).
PROXY_VARIABLE = re.compile(r"(?i)(?<!\w)(?:https?|all)_proxy\s*=\s*[\"']?([^\s\"';&|<>]+)")
# The same variables by the names a line sets them, for the machines they name.
PROXY_NAMES = frozenset(name for lower in ("http_proxy", "https_proxy", "all_proxy") for name in (lower, lower.upper()))
# A substitution: `$(…)` or backticks, with no other one inside it.
SUBSTITUTION = re.compile(r"\$\(\s*([^()`]*?)\s*\)|`([^`]*)`")
# What stands quoted, and holds nothing the shell fills in; and what makes a command more than one that prints files.
QUOTED = re.compile(r"'[^']*'|\"[^\"$`\\]*\"")
MORE_THAN_A_PRINT = re.compile(r"[|;&<>$]")
# The options of a program that prints files whose value is the next word, and so is no file.
VALUE_NEXT = {"head": frozenset({"-n", "-c", "--lines", "--bytes"}),
              "tail": frozenset({"-n", "-c", "--lines", "--bytes"}),
              "sed": frozenset({"-e", "-f", "--expression", "--file"}),
              "cut": frozenset({"-d", "-f", "-c", "-b", "--delimiter", "--fields", "--characters", "--bytes"}),
              "fold": frozenset({"-w", "--width"})}
# Where a statement of a line ends: a pipe goes on, since what it carries may be what a file is made of.
STATEMENT_ENDS = re.compile(r"[;\n]|&&|\|\|")
# What a text names a machine by: an address with a scheme or a name with a port, and a dotted name or a
# number with neither.
WRITTEN_ADDRESS = re.compile(r"(?i)\b[a-z][a-z0-9+.-]*://[^\s'\"`(){}<>|;&$]+"
                             r"|(?<![\w.$/@])(?:[a-z0-9_][a-z0-9_-]*\.)+[a-z0-9-]+\.?:\d+")
WRITTEN_NAME = re.compile(r"(?i)(?<![\w.$/@])(?:(?:[a-z0-9_][a-z0-9_-]*\.)+[a-z]{2,}|(?:\d{1,3}\.){3}\d{1,3})\.?(?![\w.:/-])")
# Where one command of a line ends and the next begins, as far as the text alone tells.
COMMAND_ENDS = re.compile(r"[;\n|]|&&|(?<![<>])&(?![>&])")
# A command that puts a value into a variable it names by a word.
SETS_BY_WORD = re.compile(r"\s*(?:(?:do|then|else|\{|\()\s*)*(?:for|select|read|readarray|mapfile|getopts|printf\s+-v|"
                          r"declare|typeset|local|export)\b")
BARE_PROXY_NAME = re.compile(r"(?<![\w$\{])(?:https?_proxy|all_proxy|HTTPS?_PROXY|ALL_PROXY)(?![\w=])")
USED = re.compile(r"\$\{?([A-Za-z_]\w*)")
# A command that sends: what stands in it is where it sends, not what a variable is given.
SENDS = re.compile(r"(?<![\w./-])(?:curl|wget|http|https|xh)\s")
# The settings of git whose value is a proxy: `http.proxy`, `http.<url>.proxy` and `remote.<name>.proxy`.
GIT_PROXY_SETTING = re.compile(r"(?i)(?:http|remote)\.(?:.*\.)?proxy")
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


def git_proxies(words: list[str], line_words: list[list[str]]) -> list[str]:
    """The proxies git is told to use by a setting: one the call of `words` is given (`-c`, `--config-env`), or one a
    `git config` among the commands of its line (`line_words`, the words of each) writes."""
    values = [value for _, value in send_program_variables.swapping_settings(words, GIT_PROXY_SETTING)]
    for other in line_words:
        if not other or other[0].rpartition("/")[2] != "git":
            continue
        sub, after = send_program_variables.subcommand(other)
        if sub == "config":
            values += [value for key, value in zip(after, after[1:]) if GIT_PROXY_SETTING.fullmatch(key)]
    return values


def machines(tool: str, words: list[str], lines: tuple[str, ...], settings: list[str] | None = None,
             read: Callable[[str], str | None] | None = None) -> tuple[list[str], list[str]]:
    """The machines a call is told to go through, to connect to in place of the one it names or to ask for that
    one's address: by the options of `words` and by the proxy variables that `lines` set, the command lines the
    call stands in, outermost first, and by the proxies its `settings` name (git_proxies). A variable the session
    already has is none of theirs. `read` gives the text of a file as the command will read it, None where that
    cannot be told; without it no file is read. What cannot be told of a file is looked for in the statements of
    `lines` that name it.

    Gives the addresses, as URLs, and the dotted names found only as text for a value no line spells out, which
    count where a destination line names them."""
    ends: list[tuple[str, str]] = []
    unspelled: list[str] = []
    held: list[str] = []        # what is looked through as text beside the values: files, substitutions of them
    unread: list[str] = []      # the files whose text cannot be told
    for flag, value in _options(words):
        if tool == "curl" and flag == "--alt-svc" and read:
            name = _filled(destination_words.with_line_values(value, lines[-1]), read, held, unread)
            if (text := read(name)) is None:
                unread.append(name)
            ends += _alternatives(text)
            continue
        if not _elsewhere(tool, flag):
            continue
        value = _filled(destination_words.with_line_values(value, lines[-1]), read, held, unread)
        if given_variables.UNSPELLED.search(value):
            unspelled.append(value)
            continue
        ends += _ends_of(tool, flag, value, NO_URL)
        if flag == "--doh-url":
            ends.append(_end(value))
    named = [(value, line) for line in lines for value in given_variables.values_set(line, PROXY_NAMES)]
    named += [(value, lines[-1]) for value in settings or []]
    for value, line in named:
        value = _filled(destination_words.with_line_values(value, line), read, held, unread)
        if given_variables.UNSPELLED.search(value):
            unspelled.append(value)
        else:
            ends.append(_end(value, PROXY_PORT))
    texts = [_filled(text, read, held, unread) for text in _put_into(unspelled, lines)]
    written = [statement for name in dict.fromkeys(unread) for line in lines for statement in _naming(line, name)]
    texts += _put_into(written, lines) + held
    addresses = [f"http://{_bracketed(host)}:{port}/" for host, port in ends if host and str(port).isdecimal()]
    addresses += [found for text in texts for found in WRITTEN_ADDRESS.findall(text)]
    names = [found.rstrip(".") for text in texts for found in WRITTEN_NAME.findall(text)]
    return list(dict.fromkeys(addresses)), list(dict.fromkeys(names))


def _filled(value: str, read: Callable[[str], str | None] | None, held: list[str], unread: list[str]) -> str:
    """`value` with each substitution that only prints files (_printed) written as the word they hold, where `read`
    tells them. One of more or fewer words stays. Added to `held`: what those files hold then, and the substitution
    as written, so that a machine named in it counts still; to `unread`, the files `read` tells nothing of."""
    def written(match: re.Match[str]) -> str:
        files = _printed(match[1] if match[1] is not None else match[2])
        if not files:
            return match[0]
        texts = [read(name) for name in files]
        unread.extend(name for name, text in zip(files, texts) if text is None)
        known = "\n".join(text for text in texts if text is not None)
        held.append(match[0])
        found = known.split()
        if len(found) != 1 or None in texts:
            held.append(known)
            return match[0]
        return found[0]

    return SUBSTITUTION.sub(written, value) if read else value


def _printed(command: str) -> list[str]:
    """The files a command only prints the text of: `< file`, or a program of the table that prints what files hold
    (`cat a b`, `head -1 file`, `sed -n 1p file`). None for any other command, and for one with a pipe, a
    redirection or a word the shell fills."""
    if command.startswith("<"):
        command = f"cat {command[1:]}"
    if MORE_THAN_A_PRINT.search(QUOTED.sub("", command)):
        return []
    try:
        words = shlex.split(command)
    except ValueError:
        return []
    if not words or words[0] not in registry.names_with("reads", prints=("all", "one")):
        return []
    program, files, script_next = words[0], [], words[0] == "sed"
    at = 1
    while at < len(words):
        word = words[at]
        at += 1
        if word.startswith("-") and len(word) > 1:
            if word in VALUE_NEXT.get(program, ()):
                at += 1
                script_next = script_next and word not in ("-e", "-f", "--expression", "--file")
        elif script_next:
            script_next = False
        else:
            files.append(word)
    return files


def _naming(line: str, name: str) -> list[str]:
    """The statements of `line` that name the file `name` and send nothing: what may put its text there. A heredoc's
    body stands on lines of its own, so a line that holds one is taken whole."""
    base = re.escape(name.rstrip("/").rpartition("/")[2])
    named = re.compile(rf"(?<![\w.-]){base}(?![\w.-])")
    found = [each for each in STATEMENT_ENDS.split(line) if named.search(each) and not SENDS.search(each)]
    return [line] if found and "<<" in line else found


def _alternatives(text: str | None) -> list[tuple[str, str]]:
    """The hosts and ports a file of alternative services (`curl --alt-svc`) sends requests to: the fifth and sixth
    word of each line that is no comment. None for a file that is not there or cannot be told."""
    lines = [line.split() for line in (text or "").split("\n") if not line.lstrip().startswith("#")]
    return [(fields[4].strip("[]"), fields[5]) for fields in lines if len(fields) > 5]


def _elsewhere(tool: str, flag: str) -> bool:
    """Whether an option of `tool` tells it to go another way than to the machine its address names."""
    if tool == "curl":
        return flag in PROXY_OPTIONS or flag in ("--resolve", "--connect-to", "--doh-url")
    return tool == "http" and flag == "--proxy"


def _put_into(values: list[str], lines: tuple[str, ...]) -> list[str]:
    """The text a machine may be named in where a value is not spelled out: each such value, and the commands of
    `lines` that put something into a variable it uses, or into a proxy variable by another word than
    `NAME=value` (`for`, `read`)."""
    read = [_commands_of(line) for line in lines]
    texts = [*values, *(command for _, by_word in read for command in by_word)]
    waiting = [name for text in texts for name in USED.findall(text)]
    commands = [command for every, _ in read for command in every] if waiting else []
    asked: set[str] = set()
    while waiting:
        if (name := waiting.pop()) in asked:
            continue
        asked.add(name)
        named = re.compile(rf"(?<![\w$\{{]){name}(?!\w)")
        for command in commands:
            if named.search(command) and not SENDS.search(command):
                texts.append(command)
                waiting += USED.findall(command)
    return texts


@functools.lru_cache(maxsize=64)
def _commands_of(line: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(the commands of `line`, those of them that put a value into a proxy variable by a word). Kept: each call that
    sends asks it of every line it stands in."""
    commands = tuple(COMMAND_ENDS.split(line))
    return commands, tuple(command for command in commands
                           if SETS_BY_WORD.match(command) and BARE_PROXY_NAME.search(command))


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
