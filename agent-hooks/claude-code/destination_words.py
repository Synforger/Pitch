"""How an address is read for the machine it names: the judgments outgoing.py's destination names rest on.
Nothing here touches a file, the network or the destination lines.

The scheme of an address is what its head says (`://` after letters), not any `://` the address
holds. The host of an address urlsplit refuses (a character in its user information that a client
takes for itself, a bracket) is read by hand, user information dropped; an address whose host cannot
be read at all gives None, so that the caller counts it as a destination that is not known and not
as no destination. The patterns curl expands in an address (`[1-3]`, `{a,b}`) stand for every
address they expand to; the shell's own expansions (`${…}`, `$(…)`) and a lone `{}` after the host
(the placeholder of `xargs -I{}`, which curl itself refuses) are text and no pattern.
"""

from __future__ import annotations

import functools
import itertools
import math
import os
import re
import unicodedata
from collections import Counter
from typing import NamedTuple
from urllib.parse import urlsplit

from shell_commands import Word, expands, globs
from later import later_pattern

# Addresses one word may stand for before they are no longer listed: more is read by what stands
# before the first pattern.
MAX_ADDRESSES = 1000
SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
# Where the host of an address ends.
AFTER_HOST = "/?#"
RANGE = re.compile(r"(?:(\d+)-(\d+)|([A-Za-z])-([A-Za-z]))(?::(\d+))?")
# What an IPv6 address in brackets is written with, a zone included.
IPV6 = re.compile(r"[0-9A-Za-z:.%_~-]+")
# What a backslash takes the pattern meaning from.
ESCAPED = "{}[],\\"
PATTERN_START = re.compile(r"[\[\]{}\\]")


class Parts(NamedTuple):
    scheme: str
    host: str
    port: int | None
    path: str
    plain: str      # the address with its scheme written out and its user information dropped


class Expansion(NamedTuple):
    urls: list[str]
    exact: bool     # False: only what stands before the first pattern, the rest of the address is not read


def with_scheme(url: str) -> str:
    """The address with a scheme: the one at its head, else `http://`."""
    return url if SCHEME.match(url) else f"http://{url}"


def read(url: str) -> list[Parts] | None:
    """The readings of the machine an address names, one or two. An empty list: it names none
    (`file:///x`). None: it names one that cannot be read."""
    address = with_scheme(url)
    try:
        parts = urlsplit(address)
        host = parts.hostname or ""
    except ValueError:
        return _by_hand(address)
    if not host:
        return []
    try:
        port = parts.port
    except ValueError:
        port = None
    return [Parts(parts.scheme, host, port, parts.path, address)]


def path_of(url: str) -> str:
    """The path of an address, as `read` finds it, or what urlsplit finds when the host names none."""
    address = with_scheme(url)
    try:
        return urlsplit(address).path
    except ValueError:
        return next((reading.path for reading in read(url) or []), "")


def _by_hand(address: str) -> list[Parts] | None:
    """The host of an address urlsplit refuses, read as the text says and as the text reads once a
    client prepares it (NFKC): both are machines the address may name."""
    scheme, _, rest = address.partition("://")
    found = []
    for text in dict.fromkeys([rest, unicodedata.normalize("NFKC", rest)]):
        end = next((i for i, char in enumerate(text) if char in AFTER_HOST), len(text))
        hostport, after = text[:end].rpartition("@")[2], text[end:]
        host, port = _host_and_port(hostport)
        if host:
            path = re.split(r"[?#]", after, maxsplit=1)[0]
            found.append(Parts(scheme.lower(), host, port, path, f"{scheme}://{hostport}{after}"))
    return found or None


def _host_and_port(hostport: str) -> tuple[str, int | None]:
    if hostport.startswith("["):
        close = hostport.find("]")
        if close < 0:
            return "", None
        host, port = hostport[1:close], hostport[close + 1:].removeprefix(":")
    else:
        host, _, port = hostport.partition(":")
    return host.lower(), int(port) if port.isascii() and port.isdigit() else None


def expand(word: str) -> Expansion | None:
    """Every address curl expands the word to. A pattern curl does not expand (an IPv6 address in
    brackets, a backslash before a bracket) is the text it is. None when the word cannot be listed
    and what stands before the first pattern does not hold the host."""
    if not PATTERN_START.search(word):
        return Expansion([word], True)
    parsed = _parse(word)
    if isinstance(parsed, list) and math.prod(len(part) for part in parsed) <= MAX_ADDRESSES:
        return Expansion(["".join(chosen) for chosen in itertools.product(*parsed)], True)
    head = word[:_first_pattern(word)]
    if "/" in SCHEME.sub("", head) or any(char in head for char in "?#"):
        return Expansion([head], False)
    return None


def _first_pattern(word: str) -> int:
    match = PATTERN_START.search(word)
    return match.start() if match else len(word)


def _parse(word: str) -> list[tuple[str, ...]] | None:
    """The word as a list of what each place takes (a text outside a pattern takes only itself), or
    None when a pattern is one curl does not take or lists too much."""
    parts: list[tuple[str, ...]] = []
    text: list[str] = []
    at = 0
    while at < len(word):
        char = word[at]
        if char == "\\" and word[at + 1:at + 2] and word[at + 1] in ESCAPED:
            text.append(word[at + 1])
            at += 2
        elif (end := expansion_end(word, at)) is not None:
            text.append(word[at:end + 1])
            at = end + 1
        elif word.startswith("{}", at) and _past_host(word[:at]):
            text.append("{}")
            at += 2
        elif char == "[":
            close = word.find("]", at)
            if close < 0:
                return None
            body = word[at + 1:close]
            if RANGE.fullmatch(body):
                values = _range(body)
                if values is None:
                    return None
                parts += [("".join(text),), values]
                text = []
            elif ":" in body and IPV6.fullmatch(body):
                text.append(word[at:close + 1])
            else:
                return None
            at = close + 1
        elif char == "{":
            items, at = _set(word, at)
            if items is None:
                return None
            parts += [("".join(text),), tuple(items)]
            text = []
        elif char in "]}":
            return None
        else:
            text.append(char)
            at += 1
    return [*parts, ("".join(text),)]


def _past_host(head: str) -> bool:
    """Whether the text of an address up to here has passed its host."""
    return any(char in AFTER_HOST for char in SCHEME.sub("", head))


def _set(word: str, at: int) -> tuple[list[str] | None, int]:
    """The items of the set that opens at `at`, and where it ends: no item when it never closes or
    holds a pattern of its own (curl does not nest them)."""
    items, item = [], []
    at += 1
    while at < len(word):
        char = word[at]
        if char == "\\" and word[at + 1:at + 2] and word[at + 1] in ESCAPED:
            item.append(word[at + 1])
            at += 1
        elif char == "}":
            items.append("".join(item))
            return (None if items == [""] else items), at + 1
        elif char == ",":
            items.append("".join(item))
            item = []
        elif char in "{[":
            return None, at
        else:
            item.append(char)
        at += 1
    return None, at


def _range(body: str) -> tuple[str, ...] | None:
    """What `[1-3]`, `[01-10]`, `[a-e]` and a step (`[1-9:2]`) stand for; None when curl refuses it
    or it stands for more than MAX_ADDRESSES."""
    match = RANGE.fullmatch(body)
    first, last, from_letter, to_letter, step_text = match.groups()
    step = int(step_text) if step_text else 1
    if step < 1:
        return None
    if first is not None:
        start, end = int(first), int(last)
        if start > end or (end - start) // step >= MAX_ADDRESSES:
            return None
        width = len(first) if first.startswith("0") and len(first) > 1 else 0
        return tuple(f"{number:0{width}d}" for number in range(start, end + 1, step))
    if from_letter.isupper() != to_letter.isupper() or from_letter > to_letter:
        return None
    return tuple(chr(code) for code in range(ord(from_letter), ord(to_letter) + 1, step))


# --- the variables whose value a command line leaves in no doubt ------------------------------------

VARIABLE = re.compile(r"\$\{([A-Za-z_]\w*)\}|\$([A-Za-z_]\w*)")
# What a value may be written with to be put in a word as it stands: no space, glob, `~` or quote.
PLAIN_VALUE = re.compile(r"[\w@%+=,./:-]+")
CHANGES_FOLDER = re.compile(r"\b(?:cd|pushd|popd)\b")
# What closes a shell expansion that opens `$` and this character.
CLOSERS = {"{": "}", "(": ")"}
# A variable at the head of a value, the one place a value may be built from another: `$HOME`, `$PWD`, or a name the
# line set before.
VALUE_HEAD = re.compile(r"^\$(?:([A-Za-z_]\w*)|\{([A-Za-z_]\w*)\})")
_HEAD = r"(?:\$[A-Za-z_]\w*|\$\{[A-Za-z_]\w*\})?"
LITERAL_ASSIGNMENT = re.compile(
    r"(?:^|(?<=[;&|(\n]))[ \t]*(?:(?:export|local|readonly)[ \t]+)?([A-Za-z_]\w*)="
    rf"('[^'\n]*'|\"{_HEAD}[^\"$`\\\n]*\"|{_HEAD}[^\s;&|<>()$`\"'\\]*)(?=[ \t]*(?:[;&|)\n]|$))")
# A name as a line writes it with `=` or `+=`, the commands that give the names they take a value, where one command of
# a line ends, the word after `-v`, and a word.
WRITTEN_AT = re.compile(r"(?<![\w$.-])(\w+)\+?=")
TAKES_NAMES = re.compile(r"\b(?:read|for|select|unset|getopts|mapfile|readarray)\b")
COMMAND_END = re.compile(r"[\n;&|]")
NAMED_AFTER_V = re.compile(r"-v\s+(\w+)")
WHOLE_WORD = re.compile(r"\w+")


def known_values(command: str) -> dict[str, str]:
    """The variables whose value a command line leaves in no doubt: those it sets to a literal and
    nowhere else (each written once as `NAME=value` on a command of its own, or twice with the same
    value), and, where it does not set them itself, HOME and PWD (`.`, unless the line changes
    folder). A value may begin with either of those two (`D=$HOME/x`), or with a name the line set that
    way before it (`W=$R/x`), outside single quotes. A name
    that is set another way too (`NAME+=`, `read NAME`, a loop, a substitution, ahead of one command)
    is left out, as the value it has at a word cannot be told."""
    return dict(_known_values(command))


@functools.lru_cache(maxsize=None)
def _known_values(command: str) -> tuple[tuple[str, str], ...]:
    """known_values, found once a call of the hook for each line: every file a script runs by a name with a
    variable asks it of the whole line. It reads nothing but the line and HOME, which a call does not change."""
    given = _given(command)
    assigned = LITERAL_ASSIGNMENT.findall(command)
    texts: dict[str, list[str]] = {}
    for name, written in assigned:
        texts.setdefault(name, []).append(written)
    once = {name for name, written in texts.items()
            if _set_at(command, name) == len(written) and not _rebound(command, name)}
    head = dict(given)          # what a value's head stands for, as far as the line has been read
    found: dict[str, list[str]] = {}
    for name, written in assigned:
        value = written[1:-1] if written[:1] in "'\"" else written
        if not written.startswith("'"):
            value = VALUE_HEAD.sub(lambda m: head.get(m.group(1) or m.group(2), m.group(0)), value)
        found.setdefault(name, []).append(value)
        if name in once and len(set(texts[name])) == 1 and PLAIN_VALUE.fullmatch(value) \
                and set_before_use(name, command) and not _set_in_a_block(name, command):
            head[name] = value
    values = {name: written[0] for name, written in found.items()
              if name in once and len(set(written)) == 1 and PLAIN_VALUE.fullmatch(written[0])}
    return tuple({**given, **values}.items())


def _given(command: str) -> dict[str, str]:
    """HOME and PWD, each where the line does not set it itself."""
    given = {"HOME": os.path.expanduser("~")}
    if not CHANGES_FOLDER.search(command):
        given["PWD"] = "."
    return {name: value for name, value in given.items()
            if not _set_at(command, name) and not _rebound(command, name) and PLAIN_VALUE.fullmatch(value)}


def _set_at(command: str, name: str) -> int:
    """How many places of the line write `name=` or `name+=`."""
    return _names_written(command)[0][name]


def _rebound(command: str, name: str) -> bool:
    """Whether the line gives `name` a value by a command that takes names (`read`, a loop, `-v`)."""
    return name in _names_written(command)[1]


@functools.lru_cache(maxsize=None)
def _names_written(command: str) -> tuple[Counter[str], frozenset[str]]:
    """How many places of the line write each name with `=` or `+=`, and the names a command that takes names may
    give a value: the words after it up to the end of its command, and the word after `-v`. Found in one pass for a
    line, which is asked of one name after another."""
    taken = set(NAMED_AFTER_V.findall(command))
    for part in COMMAND_END.split(command):
        if found := TAKES_NAMES.search(part):
            taken.update(WHOLE_WORD.findall(part, found.end()))
    return Counter(WRITTEN_AT.findall(command)), frozenset(taken)


def expansion_end(word: str, at: int) -> int | None:
    """Where the shell expansion that opens at `at` (`${…}`, `$(…)`) closes, or None when none opens
    there or it does not close."""
    opener = word[at + 1:at + 2]
    if word[at:at + 1] != "$" or opener not in CLOSERS:
        return None
    depth = 0
    for end in range(at + 1, len(word)):
        depth += (word[end] == opener) - (word[end] == CLOSERS[opener])
        if depth == 0:
            return end
    return None


def without_expansions(word: str) -> str:
    """The word with each `${…}` and `$(…)` written as a lone `$`, so that what stands inside one is
    not taken for the word's own text."""
    text, at = [], 0
    while at < len(word):
        end = expansion_end(word, at)
        text.append(word[at] if end is None else "$")
        at = at + 1 if end is None else end + 1
    return "".join(text)


def filled(word: str, values: dict[str, str]) -> str:
    """The word with each variable `values` holds written out, a pattern of file names where it was
    one as typed. The word as it was when the shell fills nothing into it (single quotes), or when it
    holds another variable or a substitution that is only known as the command runs."""
    if not expands(word):
        return word
    text = VARIABLE.sub(lambda m: values.get(m.group(1) or m.group(2), m.group(0)), word)
    return word if "$" in text or "`" in text else Word(text, globs=globs(word))


# --- a file named through a variable the line sets ---------------------------------------------------

#: The body of a heredoc with its closing line: it sets no variable of the shell that runs the line.
HEREDOC_BODY = later_pattern(r"(<<-?[ \t]*(['\"]?)([A-Za-z_][\w.-]*)\2[^\n]*\n)(?:[^\n]*\n)*?[ \t]*\3[ \t]*(?=\n|$)")
#: A quoted stretch of a line, double or single: told apart so that only what stands between single quotes goes.
QUOTED_STRETCH = re.compile(r'"(?:\\.|[^"\\])*"' + r"|'[^']*'")
#: What opens and what closes a block whose commands may not run, or run over again.
BLOCK_OPENS = re.compile(r"(?<![\w$.-])(?:case|for|if|select|until|while)(?![\w.-])")
BLOCK_CLOSES = re.compile(r"(?<![\w$.-])(?:done|esac|fi)(?![\w.-])")
#: An assignment as it is typed: a value bare or in double quotes, variables and all, or in single quotes.
TYPED_ASSIGNMENT = later_pattern(
    r"(?:^|(?<=[;&|(\n]))[ \t]*(?:(?:export|local|readonly)[ \t]+)?([A-Za-z_]\w*)="
    r"('[^'\n]*'|\"[^\"`\\\n]*\"|[^\s;&|<>()`\"'\\]*)(?=[ \t]*(?:[;&|)\n]|$))")


#: The folder a command stands in, as the shell spells it; with `-P` (a group), as it is with its links followed.
HERE_SPELLED = re.compile(r"\$\{PWD\}|\$PWD\b|\$\(\s*pwd(\s+-P)?\s*\)|`\s*pwd(\s+-P)?\s*`")


def with_here(word: str, line: str) -> str:
    """with_line_values of the name of a file a command runs, with `$PWD` and `$(pwd)` read as the folder the command
    stands in (`.`): in the name itself, and in what the line sets after its last `cd`, which holds that folder still.
    A line that sets PWD itself is left to with_line_values."""
    if "$" not in word and "`" not in word:
        return word                         # nothing to write out, so the line is not read
    held = _here_written_out(line)
    if held is not None and not (isinstance(word, Word) and not word.expands):
        word, line = HERE_SPELLED.sub(".", word), held
    return with_line_values(word, line)


@functools.lru_cache(maxsize=None)
def _here_written_out(line: str) -> str | None:
    """`line` with the folder it stands in written as `.` after its last `cd`, or None for a line that sets PWD itself.
    Kept for a call of the hook, as _known_values is: every word a script runs asks it of the whole line."""
    if _set_at(line, "PWD") or _rebound(line, "PWD"):
        return None
    moved = max((found.end() for found in CHANGES_FOLDER.finditer(line)), default=0)
    return line[:moved] + HERE_SPELLED.sub(".", line[moved:])


def with_line_values(word: str, line: str) -> str:
    """`word`, the name of a file a command runs, with each variable written out that `line`, the command line it
    stands in, both uses and sets to one value that surely holds there: set by a command of its own at the top of
    the line, or earlier in the same `&&` chain, and outside every condition and loop. The value is a literal, one
    from the home folder (`~/x`, outside quotes), or one built from variables settled the same way before it. A word
    the shell fills nothing into (single quotes), and every other variable, stay as written."""
    if "$" not in word or isinstance(word, Word) and not word.expands:
        return word
    line = HEREDOC_BODY.sub(r"\1", line)
    spelled = _values_spelled_out(line)
    values = known_values(spelled)

    def written_out(match: re.Match[str]) -> str:
        name = match[1] or match[2]
        return values[name] if name in values and _surely_set(name, line, spelled) else match[0]

    return VARIABLE.sub(written_out, word)


@functools.lru_cache(maxsize=32)
def _values_spelled_out(line: str) -> str:
    """`line` with each value set from `~/` or from variables written as what it stands for, as far as the line
    settles that: `A=t; B=$A/x` reads as `A=t; B=t/x`. `~/` is `$HOME/`, and HOME and PWD stand for what
    known_values gives them."""
    spelled, done = "", 0
    for made in TYPED_ASSIGNMENT.finditer(line):
        value = made[2]
        if value.startswith("'"):
            continue
        if value.startswith("~/"):
            value = "$HOME" + value[1:]
        if "$" in value:
            so_far = spelled + line[done:]
            values = known_values(so_far)

            def written_out(match: re.Match[str]) -> str:
                name = match[1] or match[2]
                holds = name in values and (not _set_at(line, name) or _surely_set(name, line, so_far))
                return values[name] if holds else match[0]

            value = VARIABLE.sub(written_out, value)
        spelled += line[done:made.start(2)] + value
        done = made.end(2)
    return spelled + line[done:]


def _set_in_a_block(name: str, line: str) -> bool:
    """Whether `line` first sets `name` inside an `if`, a `case` or a loop, whose commands may not run."""
    made = next((each for each in TYPED_ASSIGNMENT.finditer(line) if each[1] == name), None)
    if made is None:
        return False
    before = QUOTED_STRETCH.sub("", line[:made.start()])
    return len(BLOCK_OPENS.findall(before)) > len(BLOCK_CLOSES.findall(before))


def _surely_set(name: str, line: str, spelled: str) -> bool:
    """Whether `line` itself sets `name` before it uses it, where the value set surely holds at that use.
    `spelled` is the line with its built values written out (_values_spelled_out)."""
    made = next((each for each in TYPED_ASSIGNMENT.finditer(line) if each[1] == name), None)
    shown = QUOTED_STRETCH.sub(lambda match: match[0] if match[0][0] == '"' else "''", line)
    used = re.search(rf"\$\{{?{name}(?!\w)", shown)
    if made is None or used is None:
        return False
    first_use = re.search(rf"\$\{{?{name}(?!\w)", line)
    if _set_in_a_block(name, line):
        return False
    chain = not re.search(r"[;|\n]", line[made.end():first_use.start()])
    return set_before_use(name, spelled, chained=chain)


def set_before_use(name: str, line: str, chained: bool = False) -> bool:
    """Whether what `line` sets `name` to holds where it is used: it is set by a command of its own at the
    top of the line, before the first use. One set in a subshell, in a pipe, after `&&` or `||`, or after
    its use may leave the variable empty there; with `chained`, one set after `&&` counts, for a reader to whom
    an empty variable is no danger. True when the line does not set it (HOME, PWD)."""
    made = next((m for m in LITERAL_ASSIGNMENT.finditer(line) if m.group(1) == name), None)
    if made is None:
        return True
    use = re.search(rf"\$\{{?{name}(?!\w)", line)
    before, after = line[:made.start()].rstrip(" \t"), line[made.end():].lstrip(" \t")
    return (use is None or made.end() <= use.start()) and nesting(before) == 0 \
        and (not before or before.endswith((";", "\n", "&&") if chained else (";", "\n"))) \
        and (not after or after.startswith((";", "\n", "&&", "||")))


def nesting(text: str) -> int:
    """How many subshells, substitutions and groups are open at the end of `text`, quotes left out."""
    depth, quote = 0, None
    for char in text:
        if quote:
            quote = None if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char in "({":
            depth += 1
        elif char in ")}":
            depth = max(0, depth - 1)
    return depth

