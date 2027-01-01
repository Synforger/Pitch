"""What curl and wget take from files of their own, written out as the words of the command.

outgoing.py asks it before it reads what a command sends: a config file (`curl -K`, `wget --config`), a wgetrc
command (`wget -e`), a list of addresses (`wget -i`) and the files each reads by itself say where a call goes and
what it sends, as its words do. The files are read by the caller's `read`, which answers None for one it cannot
tell; what cannot be read stays as the command wrote it, for the caller to take as unknown.
"""

from __future__ import annotations

import os
from collections.abc import Callable

import curl_options
import given_variables

#: The text of a file a command reads (`-` for its standard input), None where it cannot be told.
Read = Callable[[str], str | None]
#: How many configs one config may lead through.
NESTED_CONFIGS = 5
CONFIG_OPTIONS = ("-K", "--config")
#: The variables that move the file curl reads by itself, and the one wget reads.
CURL_FOLDERS = frozenset({"CURL_HOME", "XDG_CONFIG_HOME", "HOME"})
#: The files curl looks for in such a folder: the last one in the home folder alone, looked for in each.
CURL_FILES = (".curlrc", "curlrc", ".config/curlrc")
WGET_FILES = frozenset({"WGETRC", "HOME"})
#: The wgetrc commands that say what is sent or where, by their names without `_` and `-`: the option that does
#: the same.
WGETRC_OPTIONS = {"postdata": "--post-data", "postfile": "--post-file", "bodydata": "--body-data",
                  "bodyfile": "--body-file", "header": "--header", "method": "--method", "referer": "--referer",
                  "useragent": "--user-agent"}
#: The wgetrc commands that name a host everything goes through.
WGETRC_PROXIES = frozenset({"httpproxy", "httpsproxy", "ftpproxy"})
#: The short options of wget that take a value: the rest of the word, or the next one.
WGET_VALUED = frozenset("aoitOTwQPlARDIXUeB")
QUOTED_ESCAPES = {"t": "\t", "n": "\n", "r": "\r", "v": "\v"}


def config_words(text: str) -> list[str]:
    """The words a curl config file stands for: one option a line, its name cut at a blank, `=` or `:` (a name
    written with dashes, at a blank only), its value a word or a text in double quotes; a line that starts with
    `#` is a comment. A name without dashes is the long option of that name. A value is a
    curl_options.FromConfig: curl takes it as the file writes it."""
    words: list[str] = []
    for line in text.split("\n"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        ends = " \t" if line.startswith("-") else " \t=:"
        at = next((place for place, letter in enumerate(line) if letter in ends), len(line))
        name, rest = line[:at], line[at:].lstrip(ends)
        words.append(name if name.startswith("-") else f"--{name}")
        if rest.startswith('"'):
            words.append(curl_options.FromConfig(_quoted(rest[1:])))
        elif rest:
            words.append(curl_options.FromConfig(rest.split()[0]))
    return words


def _quoted(text: str) -> str:
    """The value a double quote opens, up to the quote that closes it; a backslash keeps the letter after it."""
    out, at = [], 0
    while at < len(text) and text[at] != '"':
        if text[at] == "\\" and at + 1 < len(text):
            at += 1
            out.append(QUOTED_ESCAPES.get(text[at], text[at]))
        else:
            out.append(text[at])
        at += 1
    return "".join(out)


def curl_config(text: str, read: Read, odd: list[str], depth: int = 0) -> list[str]:
    """The words of a curl config's text, as curl_options.curl_words gives those of a command, with each config it
    names in turn written out where it can be read. Why a config's words cannot be read (an option curl_words does
    not know) is added to `odd`."""
    words, why = curl_options.curl_words(["curl", *config_words(text)])
    if why:
        odd.append(why)
    return curl_configs(words, read, odd, depth + 1)[1:]


def curl_configs(words: list[str], read: Read, odd: list[str], depth: int = 0) -> list[str]:
    """`words` of a curl command (curl_options.curl_words) with each config option whose file can be read replaced
    by what the file says. One that cannot be read stays. `odd` is as for curl_config."""
    out, at = words[:1], 1
    while at < len(words):
        word, value = words[at], words[at + 1] if at + 1 < len(words) else None
        name, equals, inline = word.partition("=")
        named, value, taken = (name, inline, 1) if equals and name == "--config" else (word, value, 2)
        if named in CONFIG_OPTIONS and value is not None and depth < NESTED_CONFIGS \
                and (text := read(value)) is not None:
            out += curl_config(text, read, odd, depth)
            at += taken
            continue
        out.append(word)
        at += 1
    return out


def names_an_address(words: list[str]) -> bool:
    """Whether the words of a curl command (curl_options.curl_words) name an address themselves."""
    at = 1
    while at < len(words):
        word = words[at]
        if word == "--url" or not word.startswith("-"):
            return True
        at += 2 if word in curl_options.valued() else 1
    return False


def as_read(tool: str, words: list[str], command: str, read: Read,
            there: Callable[[str], bool]) -> tuple[list[str], str | None]:
    """The words of a curl or wget with what its configs, wgetrc commands, lists of addresses and the files it
    reads by itself say written out, and why that cannot all be told. `there` says whether a file it reads by
    itself may be there as it runs."""
    if tool == "wget":
        unknown = None
        for file in wgetrc(words, command):
            if not there(file):
                continue
            if (text := read(file)) is None:
                unknown = unknown or "options read from a config file"
                continue
            told, why = wgetrc_words(text.split("\n"), read)
            words = [words[0], *told, *words[1:]]
            unknown = unknown or why
        words, why = wget_files(words, read)
        return words, unknown or why
    config = curl_options.default_config(words, everywhere=True)
    moved, unspelled = curl_own_files(words, command)
    words, unknown = curl_options.curl_words(words)
    # an address on the command beside a config stays unknown, whatever the config says
    addressed = names_an_address(words)
    odd: list[str] = []
    written_out = curl_configs(words, read, odd)
    if written_out != words and addressed:
        unknown = unknown or "options read from a config file"
    own: list[str] = []
    defaults = [str(config)] if config is not None else []
    for file in dict.fromkeys(defaults + [name for name in moved if there(name)]):
        if (text := read(file)) is not None:
            own += curl_config(text, read, odd)
        unknown = f"options curl reads from {file}"
    if unspelled:
        unknown = "options curl reads from a folder the command sets"
    return [written_out[0], *own, *written_out[1:]], unknown or next(iter(odd), None)


def curl_own_files(words: list[str], command: str) -> tuple[list[str], bool]:
    """The names of the files curl may read by itself for a command whose words are `words`, beside the one of the
    hook's own environment, as the command line moves them (`CURL_HOME=dir curl …`), to be looked for from the folder
    of the command; and whether the line sets such a folder that it does not spell."""
    first = words[1] if len(words) > 1 else ""
    if first == "--disable" or (first.startswith("-q") and not first.startswith("--")):
        return [], False
    values = list(given_variables.values_set(command, CURL_FOLDERS))
    unspelled = any(given_variables.UNSPELLED.search(value) for value in values)
    return [os.path.join(value, name) for value in values for name in CURL_FILES], unspelled


def wgetrc(words: list[str], command: str) -> list[str]:
    """The names of the wgetrc files wget may read by itself for a command: the one WGETRC names and the one of the
    home folder, as this environment and the command line have them."""
    if "--no-config" in words:
        return []
    named = [os.environ.get("WGETRC", ""), os.path.join(os.path.expanduser("~"), ".wgetrc")]
    for value in given_variables.values_set(command, WGET_FILES):
        named += [value, os.path.join(value, ".wgetrc")]
    return [name for name in dict.fromkeys(named) if name]


def wgetrc_words(commands: list[str], read: Read, depth: int = 0) -> tuple[list[str], str | None]:
    """The words that wgetrc commands (`post_file = body.txt`) stand for, and why they cannot all be told."""
    words: list[str] = []
    unknown = None
    for command in commands:
        name, equals, value = command.strip().partition("=")
        name, value = name.strip().lower().replace("_", "").replace("-", ""), value.strip()
        if not equals or name.startswith("#"):
            continue
        if option := WGETRC_OPTIONS.get(name):
            words.append(f"{option}={value}")
        elif name in WGETRC_PROXIES and value:
            words.append(value)         # what is sent reaches this host too
        elif name == "input":
            listed, why = _listed(value, read)
            words += listed
            unknown = unknown or why
    return words, unknown


def _listed(name: str, read: Read) -> tuple[list[str], str | None]:
    """The addresses a list names (`wget -i`), and why they cannot be told."""
    if (text := read(name)) is None:
        return [], "addresses read from a file"
    return [line.strip() for line in text.split("\n") if line.strip() and not line.strip().startswith("#")], None


def wget_files(words: list[str], read: Read) -> tuple[list[str], str | None]:
    """`words` of a wget command with what its config, its wgetrc commands and its lists of addresses say written
    out in their places, and why that cannot all be told."""
    out, unknown, at = words[:1], None, 1
    html = "--force-html" in words or "-F" in words
    while at < len(words):
        word = words[at]
        at += 1
        kind = value = None
        if word.startswith("--"):
            name, equals, inline = word.partition("=")
            if name in ("--input-file", "--execute", "--config"):
                kind, value = name, inline if equals else None
        elif word.startswith("-") and len(word) > 1:
            place = next((place for place, letter in enumerate(word) if place and letter in WGET_VALUED), None)
            if place is not None and word[place] in "ie":
                kind, value = {"i": "--input-file", "e": "--execute"}[word[place]], word[place + 1:] or None
                if place > 1:
                    out.append(word[:place])        # the flags bundled ahead of it
        if kind is None:
            out.append(word)
            continue
        if value is None:
            if at >= len(words):
                out.append(word)
                continue
            value = words[at]
            at += 1
        if kind == "--input-file":
            listed, why = ([], "addresses read from a file") if html else _listed(value, read)
        elif kind == "--execute":
            listed, why = wgetrc_words([value], read)
        elif (text := read(value)) is None:
            listed, why = [], "options read from a config file"
        else:
            listed, why = wgetrc_words(text.split("\n"), read)
        out += listed
        unknown = unknown or why
    return out, unknown
