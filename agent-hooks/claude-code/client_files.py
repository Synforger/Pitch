"""What curl and wget take from files of their own, written out as the words of the command.

outgoing.py asks it before it reads what a command sends: a config file (`curl -K`, `wget --config`), a wgetrc
command (`wget -e`), a list of addresses (`wget -i`) and the files each reads by itself say where a call goes and
what it sends, as its words do. The files are read by the caller's `read`, which answers None for one it cannot
tell; what cannot be read stays as the command wrote it, for the caller to take as unknown.
"""

from __future__ import annotations

import os
from collections.abc import Callable

import connected
import curl_options
import given_variables
import read_only
from programs import registry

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
#: How a wgetrc command that is on may be written.
WGETRC_ON = frozenset({"on", "1", "yes"})
QUOTED_ESCAPES = {"t": "\t", "n": "\n", "r": "\r", "v": "\v"}
#: The options of curl that send a request somewhere its addresses do not name.
ELSEWHERE = connected.PROXY_OPTIONS | {"--connect-to", "--resolve", "--doh-url", "--dns-servers", "--alt-svc",
                                       "--unix-socket", "--abstract-unix-socket", "--ipfs-gateway"}
#: How an address of curl starts that does not say where the request goes: a file that lists the addresses, and
#: the schemes that go through a gateway named elsewhere (an option, the environment, a file of the home folder).
UNNAMED_PLACES = ("@", "ipfs:", "ipns:")
#: The wgetrc commands that send nothing and name no place.
WGETRC_PLAIN = frozenset({"robots", "timeout", "tries", "wait", "quiet", "verbose"})
#: The options of wget that change neither where it sends nor what, or are read here: the short ones by letter,
#: those of them that take a value apart, and the long ones by their whole names.
WGET_PLAIN_FLAGS = frozenset("qvncSN")
WGET_PLAIN_VALUED = frozenset("eiOTtPU")
WGET_PLAIN_LONG = frozenset({"--execute", "--input-file", "--config", "--quiet", "--method", "--header",
                             "--post-data", "--post-file", "--body-data", "--body-file", "--timeout", "--tries"})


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


def addresses(words: list[str]) -> list[str]:
    """The addresses the words of a curl command (curl_options.curl_words) name themselves."""
    found, at = [], 1
    while at < len(words):
        word = words[at]
        if word == "--url":
            found.append(words[at + 1] if at + 1 < len(words) else "")
        elif not word.startswith("-"):
            found.append(word)
        at += 2 if word in curl_options.valued() else 1
    return found


def as_read(tool: str, words: list[str], command: str, read: Read,
            there: Callable[[str], bool]) -> tuple[list[str], str | None, bool]:
    """The words of a curl or wget with what its configs, wgetrc commands, lists of addresses and the files it
    reads by itself say written out, why that cannot all be told, and whether they may be judged in place of the
    command's own: the command names the file, and it says nothing this does not carry over. `there` says
    whether a file it reads by itself may be there as it runs."""
    if tool == "wget":
        unknown, typed, own_files = None, words, False
        passed_over: list[str] = []
        words = [words[0], *registry.long_forms("wget", "sends", words[1:])]
        for file in wgetrc(words, command):
            if not there(file):
                continue
            own_files = True
            if (text := read(file)) is None:
                unknown = unknown or "options read from a config file"
                continue
            told, why = wgetrc_words(text.split("\n"), read, passed_over)
            words = [words[0], *told, *words[1:]]
            unknown = unknown or why
        words, why = wget_files(words, read, passed_over)
        stands = (not own_files and words != typed and set(passed_over) <= WGETRC_PLAIN
                  and all(_plain_wget_word(word) for word in typed[1:]))
        return words, unknown or why, stands
    config = curl_options.default_config(words, everywhere=True)
    moved, unspelled = curl_own_files(words, command)
    words, unknown = curl_options.curl_words(words)
    # an address on the command beside a config stays unknown, whatever the config says
    addressed = bool(addresses(words))
    odd: list[str] = []
    written_out = curl_configs(words, read, odd)
    if written_out != words and addressed:
        unknown = unknown or "options read from a config file"
    own: list[str] = []
    defaults = [str(config)] if config is not None else []
    moved = [name for name in moved if there(name)]
    stands = (written_out != words and not addressed and not defaults and not moved and not unspelled
              and not any(word.partition("=")[0] in ELSEWHERE for word in written_out)
              and not any(address.strip().lower().startswith(UNNAMED_PLACES) for address in addresses(written_out)))
    for file in dict.fromkeys(defaults + moved):
        if (text := read(file)) is not None:
            own += curl_config(text, read, odd)
        unknown = f"options curl reads from {file}"
    if unspelled:
        unknown = "options curl reads from a folder the command sets"
    return [written_out[0], *own, *written_out[1:]], unknown or next(iter(odd), None), stands


def alone(line: str) -> bool:
    """Whether a typed line runs one curl or wget and beside it only commands that change nothing
    (read_only.py): what a file holds as the hook reads it is then what the program finds in it."""
    if (found := read_only.simple_commands(line)) is None:
        return False
    others = [words for words in found if not read_only.command_reads(words)]
    return len(others) == 1 and not others[0][0].open and others[0][0].text in ("curl", "wget")


def _plain_wget_word(word: str) -> bool:
    """Whether a word of a wget command is no option, or one of those named plain."""
    if word.startswith("--"):
        return word.partition("=")[0] in WGET_PLAIN_LONG
    if not word.startswith("-"):
        return True
    for letter in word[1:]:
        if letter in WGET_VALUED:
            return letter in WGET_PLAIN_VALUED      # the rest of the word is its value
        if letter not in WGET_PLAIN_FLAGS and letter != "-":
            return False
    return True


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


def wgetrc_words(commands: list[str], read: Read, passed_over: list[str]) -> tuple[list[str], str | None]:
    """The words that wgetrc commands (`post_file = body.txt`) stand for, and why they cannot all be told. To
    `passed_over` are added the names of the commands whose words do not say all they do."""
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
            passed_over.append(name)
        elif name == "base" and value:
            words.append(value)         # what the lines of a list are sent to may be under it
            passed_over.append(name)
        elif name == "forcehtml" and value.lower() in WGETRC_ON:
            unknown = unknown or "addresses read from a file as a page"
            passed_over.append(name)
        elif name == "input":
            listed, why = _listed(value, read, passed_over)
            words += listed
            unknown = unknown or why
        else:
            passed_over.append(name)
    return words, unknown


def _listed(name: str, read: Read, passed_over: list[str]) -> tuple[list[str], str | None]:
    """The addresses a list names (`wget -i`), and why they cannot be told. A line that reads as an option is
    noted in `passed_over`."""
    if (text := read(name)) is None:
        return [], "addresses read from a file"
    listed = [line.strip() for line in text.split("\n") if line.strip() and not line.strip().startswith("#")]
    passed_over += [line for line in listed if line.startswith("-")]
    return listed, None


def wget_files(words: list[str], read: Read, passed_over: list[str]) -> tuple[list[str], str | None]:
    """`words` of a wget command with what its config, its wgetrc commands and its lists of addresses say written
    out in their places, and why that cannot all be told. `passed_over` is as for wgetrc_words."""
    out, unknown, at = words[:1], None, 1
    html = "--force-html" in words or "-F" in words
    while at < len(words):
        word = words[at]
        at += 1
        kind = value = None
        if word.startswith("--"):
            name, equals, inline = word.partition("=")
            if name == "--base" and inline:
                out += [word, inline]
                continue
            if name in ("--input-file", "--execute", "--config"):
                kind, value = name, inline if equals else None
        elif word.startswith("-") and len(word) > 1:
            place = next((place for place, letter in enumerate(word) if place and letter in WGET_VALUED), None)
            if place is not None and word[place] == "B" and word[place + 1:]:
                out += [word, word[place + 1:]]
                continue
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
            listed, why = ([], "addresses read from a file") if html else _listed(value, read, passed_over)
        elif kind == "--execute":
            listed, why = wgetrc_words([value], read, passed_over)
        elif (text := read(value)) is None:
            listed, why = [], "options read from a config file"
        else:
            listed, why = wgetrc_words(text.split("\n"), read, passed_over)
        out += listed
        unknown = unknown or why
    return out, unknown
