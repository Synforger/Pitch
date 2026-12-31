"""A reader of the YAML a compose file is written in, for compose_files.py: the standard library has none. It judges the
text it is handed and reads no file.

Read: block mappings and sequences, `[a, b]` and `{a: b}`, quoted and plain strings (over several lines too), `|` and
`>` blocks, comments, anchors, aliases and `<<`, one level (what an alias names may hold no alias itself).
Not read, and the whole text is then `Unreadable`: tags (`!reset`, `!!str`), a second document, a tab in an indentation,
an escape of double quotes other than those of ESCAPES, an indentation figure on a block, and whatever else it does not
know. A value is a string, a list, a mapping or None: `true` and `3` stay the words written.
"""

from __future__ import annotations

import re
from typing import Any

#: A mapping's line: its key (quoted or plain), then what follows `: `.
KEY = re.compile(r"""^("(?:[^"\\]|\\.)*"|'(?:[^']|'')*'|(?!- )[^\s"'#\[\]{}&*!|>?][^#]*?):(?=[ \t]|$)[ \t]*(.*)$""")
COMMENT = re.compile(r"(?:^|[ \t])#.*$")
#: A plain scalar inside `[...]` or `{...}`, up to what ends it.
FLOW_PLAIN = re.compile(r"(?:[^,\[\]{}\n:# \t]|:(?![ \t\n,\]}])|(?<![ \t])#|[ \t]+(?![#,\[\]{}\n \t]|:[ \t\n]))+")
FLOW_BLANK = re.compile(r"(?:\s|(?<=\s)#[^\n]*)*")
ESCAPES = {'"': '"', "\\": "\\", "/": "/", "n": "\n", "t": "\t", "r": "\r", " ": " "}
#: The plain words that stand for no value.
NULLS = ("", "~", "null", "Null", "NULL")
#: The most lines one `[...]`, `{...}` or quoted string is read over.
MOST_FLOW_LINES = 200


class Unreadable(ValueError):
    """The text holds a form this reader does not know."""


def load(text: str) -> Any:
    """The value of a YAML document; raises Unreadable where it cannot tell it."""
    lines = text.replace("\r\n", "\n").removesuffix("\n").split("\n")
    first = next((at for at, line in enumerate(lines) if line.strip() and not line.lstrip().startswith("#")), None)
    if first is not None and lines[first].rstrip() == "---":
        lines[first] = ""
    reader = _Reader(lines)
    try:
        value = reader.node(0)
        if reader.peek() is not None:
            raise Unreadable("a line no form takes")
    except (IndexError, TypeError, ValueError, RecursionError) as error:
        raise Unreadable(str(error)) from error
    return value


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _is_item(body: str) -> bool:
    return body == "-" or body.startswith("- ")


class _Reader:
    """The lines of one document and how far they are read."""

    def __init__(self, lines: list[str]) -> None:
        self.lines = lines
        self.at = 0
        self.anchors: dict[str, tuple[Any, bool]] = {}      # name -> (value, whether it holds an alias)
        self.aliases = 0

    def peek(self) -> tuple[int, str] | None:
        """(the indentation, the text) of the next line that holds more than a comment."""
        while self.at < len(self.lines):
            line = self.lines[self.at]
            body = line.strip()
            if body and not body.startswith("#"):
                indent = _indent(line)
                if line[indent] == "\t" or (not indent and (body[:3] in ("---", "...") or body[0] == "%")):
                    raise Unreadable(body)
                return indent, line[indent:].rstrip()
            self.at += 1
        return None

    def node(self, least: int) -> Any:
        """The value that begins on the next line, indented `least` or more."""
        found = self.peek()
        if found is None or found[0] < least:
            return None
        indent, body = found
        if _is_item(body):
            return self.sequence(indent)
        if KEY.match(body):
            return self.mapping(indent)
        self.at += 1
        return self.value(body, least - 1)

    def sequence(self, indent: int) -> list[Any]:
        items: list[Any] = []
        while (found := self.peek()) and found[0] == indent and _is_item(found[1]):
            rest = found[1][1:].lstrip(" ")
            column = indent + len(found[1]) - len(rest)
            if rest and (_is_item(rest) or KEY.match(rest)):    # `- key: value` begins a mapping at the key's column
                self.lines[self.at] = " " * column + rest
                items.append(self.node(column))
            else:
                self.at += 1
                items.append(self.value(rest, indent))
        return items

    def mapping(self, indent: int) -> dict[str, Any]:
        found_keys: dict[str, Any] = {}
        merged: list[Any] = []
        while (found := self.peek()) and found[0] == indent and (match := KEY.match(found[1])):
            key = match.group(1).rstrip()
            key = self.flow_value(key, 0)[0] if key[0] in "\"'" else key
            self.at += 1
            value = self.value(match.group(2), indent, keyed=True)
            if key == "<<":
                merged += value if isinstance(value, list) else [value]
            else:
                found_keys[key] = value
        for each in merged:
            found_keys = {**dict(each), **found_keys}
        return found_keys

    def value(self, text: str, indent: int, *, keyed: bool = False) -> Any:
        """The value `text` begins, on a line indented `indent`; `keyed` where it follows a key, whose list may stand at
        the key's own indentation."""
        anchor = ""
        if text.startswith("&"):
            anchor, _, text = text[1:].partition(" ")
            text = text.lstrip()
        used = self.aliases
        if not text or text.startswith("#"):
            found = self.peek()
            listed = keyed and found is not None and found[0] == indent and _is_item(found[1])
            result = self.sequence(indent) if listed else self.node(indent + 1)
        elif text[0] == "*":
            result = self.alias(COMMENT.sub("", text[1:]).strip())
        elif text[0] == "!":
            raise Unreadable(text)
        elif text[0] in "|>":
            result = self.block(COMMENT.sub("", text).strip(), indent)
        elif text[0] in "[{\"'":
            result = self.flow(text, indent)
        else:
            result = self.plain(text, indent)
        if anchor:
            self.anchors[anchor] = (result, self.aliases > used)
        return result

    def alias(self, name: str) -> Any:
        if name not in self.anchors or self.anchors[name][1]:
            raise Unreadable(f"*{name}")
        self.aliases += 1
        return self.anchors[name][0]

    def plain(self, text: str, indent: int) -> str | None:
        parts = [COMMENT.sub("", text).strip()]
        while self.at < len(self.lines):
            line = self.lines[self.at]
            body = line.strip()
            if not body or body.startswith("#") or _indent(line) <= indent:
                break
            if KEY.match(body):
                raise Unreadable(body)
            parts.append(COMMENT.sub("", body).strip())
            self.at += 1
        result = " ".join(parts)
        return None if result in NULLS else result

    def block(self, header: str, indent: int) -> str:
        if header[1:] not in ("", "-", "+"):
            raise Unreadable(header)
        lines: list[str] = []
        width = 0
        while self.at < len(self.lines):
            line = self.lines[self.at]
            if line.strip():
                if _indent(line) <= indent or _indent(line) < width:
                    break
                width = width or _indent(line)
            lines.append(line[width:] if width else "")
            self.at += 1
        return _block_text(lines, folds=header[0] == ">", chomping=header[1:])

    def flow(self, text: str, indent: int) -> Any:
        """A `[...]`, `{...}` or quoted value, with the lines it goes on in."""
        for _ in range(MOST_FLOW_LINES):
            try:
                value, end = self.flow_value(text, 0)
            except IndexError:          # it goes on in the next line
                line = self.lines[self.at]
                body = line.strip()
                if body and _indent(line) <= indent and body[0] not in "]}":
                    raise Unreadable(text) from None
                text += "\n" + body
                self.at += 1
                continue
            if COMMENT.sub("", text[end:]).strip():
                raise Unreadable(text)
            return value
        raise Unreadable("a value too long")

    def flow_value(self, text: str, at: int) -> tuple[Any, int]:
        """(the value that begins at `at`, the place after it); IndexError where the text ends inside it."""
        at = FLOW_BLANK.match(text, at).end()
        opening = text[at]
        if opening in "\"'":
            return _quoted(text, at)
        if opening in "[{":
            closing = "]" if opening == "[" else "}"
            items: list[Any] = []
            at = FLOW_BLANK.match(text, at + 1).end()
            while text[at] != closing:
                item, at = self.flow_value(text, at)
                at = FLOW_BLANK.match(text, at).end()
                if opening == "{":
                    second = None
                    if text[at] == ":":
                        at = FLOW_BLANK.match(text, at + 1).end()
                        if text[at] not in ",}":
                            second, at = self.flow_value(text, at)
                    item = (item, second)
                    at = FLOW_BLANK.match(text, at).end()
                items.append(item)
                if text[at] == ",":
                    at = FLOW_BLANK.match(text, at + 1).end()
                elif text[at] != closing:
                    raise Unreadable(text)
            return (items if opening == "[" else dict(items)), at + 1
        found = FLOW_PLAIN.match(text, at)
        if not found or opening in "&!|>":
            raise Unreadable(text)
        word = found.group().strip()
        if opening == "*":
            return self.alias(word[1:]), found.end()
        return (None if word in NULLS else word), found.end()


def _block_text(lines: list[str], *, folds: bool, chomping: str) -> str:
    """The text of a `|` or `>` block: `>` takes the break between two lines that are not indented further for a blank,
    and `-` and `+` say what becomes of the breaks at the end."""
    text, before, blanks = "", "", 0
    for line in lines:
        if not line:
            blanks += 1
            continue
        if not before:
            text = "\n" * blanks
        elif folds and before[0] not in " \t" and line[0] not in " \t":
            text += "\n" * blanks or " "
        else:
            text += "\n" * (blanks + 1)
        text += line
        before, blanks = line, 0
    if chomping == "+":
        return text + "\n" * (blanks + bool(before))
    return text + "\n" if before and not chomping else text


def _quoted(text: str, at: int) -> tuple[str, int]:
    """(the string quoted at `at`, the place after its closing quote); a line break inside it is a blank."""
    quote = text[at]
    at += 1
    found: list[str] = []
    while True:
        letter = text[at]
        if letter == quote:
            if quote != "'" or text[at + 1:at + 2] != "'":
                return "".join(found), at + 1
            at += 1
        elif letter == "\\" and quote == '"':
            at += 1
            if text[at] == "\n":
                at += 1
                continue
            if text[at] not in ESCAPES:
                raise Unreadable(f"\\{text[at]}")
            letter = ESCAPES[text[at]]
        elif letter == "\n":       # one break is a blank, and each empty line after it a break
            breaks = len(text[at:]) - len(text[at:].lstrip("\n"))
            letter = "\n" * (breaks - 1) or " "
            at += breaks - 1
        found.append(letter)
        at += 1
