"""A command line of several lines, read as the shell reads it: each line ends a command.

The guard splits a Bash command into its simple commands with `shlex`, which reads a line break
as a space: `cd /b` on the second line became words of the first line's command, and a relative
name after it was judged from the folder the session started in. The readers of the hooks
(outgoing.py, area-guard.py, children/rules.py) hand the command through `with_line_breaks` first.

A heredoc's body stays as it was: words of the command it feeds, read by whatever reads that
command's input. Only the line break after its closing line ends a command. A body that does not
split into shell words on its own (python with a quote the shell would leave open: `'a\\'b'`) is
kept as its words, each quoted: left as it was, its open quote ran on over the rest of the command
line, and the readers fell back to splitting the whole line on spaces, a commit message among it.
"""

from __future__ import annotations

import functools

import re
import shlex

from shell_commands import BEFORE_WORD, arithmetic_end, begins_word, known_program

# A heredoc's opening: `<<` or `<<-`, an optional quote and the delimiter (not a `<<<` here-string).
HEREDOC = re.compile(r"<<(-?)[ \t]*(['\"]?)([A-Za-z_][\w.-]*)\2")
# What a line may end with and still go on to the next line: a control operator that waits for
# the command after it, or the opening of a subshell.
CONTINUES = set("&|(;")
# A program as zsh finds it by its name (`=rm`), up to the end of the word.
FOUND_BY_ZSH = re.compile(r"=([A-Za-z0-9_.+-]+)(?=[\s;&|()<>]|$)")


#: What split_punctuated takes at once: blanks, a run of punctuation (the second group), or a word (the third), which
#: is plain characters, quoted stretches and escaped characters with nothing between them.
PUNCTUATED = re.compile(r"""([ \t\r\n]+)|([();<>&|]+)|((?:[^ \t\r\n();<>&|'"\\]+|'[^']*'|"[^"\\]*(?:\\.[^"\\]*)*"|\\.)+)""", re.S)
#: What of a word is quoted or escaped: in '…', in "…", or the character behind a backslash.
SPELLED = re.compile(r"""'([^']*)'|"([^"\\]*(?:\\.[^"\\]*)*)"|\\(.)""", re.S)
#: In "…" a backslash is taken away only ahead of another one or of the quote.
ESCAPED_IN_DOUBLE = re.compile(r"""\\(["\\])""")


@functools.lru_cache(maxsize=None)
def _punctuated(text: str) -> tuple[str, ...]:
    """split_punctuated, read once for a text."""
    tokens: list[str] = []
    at, size, take = 0, len(text), PUNCTUATED.match
    while at < size:
        found = take(text, at)
        if found is None:
            raise ValueError(_left_open(text[at:]))
        at = found.end()
        if found.lastindex == 2:
            tokens.append(found[2])
        elif found.lastindex == 3:
            word = found[3]
            tokens.append(SPELLED.sub(_meant, word) if "'" in word or '"' in word or "\\" in word else word)
    return tuple(tokens)


def split_punctuated(text: str) -> list[str]:
    """The tokens shlex gives of `text` with `posix=True, punctuation_chars=True`, `whitespace_split` on and no
    comment character, and its ValueError where a quote or an escape is left open. shlex reads one character at a
    time in Python, which on a long line is one of the larger costs of a judgement."""
    return list(_punctuated(text))


def _meant(found: re.Match[str]) -> str:
    """The characters a quoted or escaped stretch of a word (SPELLED) stands for."""
    single, double, escaped = found.groups()
    if double is not None:
        return ESCAPED_IN_DOUBLE.sub(r"\1", double)
    return escaped if single is None else single


def _left_open(rest: str) -> str:
    """What shlex says of `rest`, which begins with a quote or a backslash that nothing closes."""
    trailing = len(rest) - len(rest.rstrip("\\"))
    return "No escaped character" if rest[0] != "'" and trailing % 2 else "No closing quotation"


#: A character with_line_breaks looks at. What stands between two of them goes over as it is, in one piece.
LOOKED_AT = re.compile(r"""['"\\#($\[=<\n]""")


@functools.lru_cache(maxsize=None)
def with_line_breaks(command: str) -> str:
    """The command with each line break that ends a command written as `;`.

    A break inside quotes, one escaped with a backslash (the line goes on), one after a control
    operator (`&&`, `|`) and the lines of a heredoc's body are not. A comment is left out up to its
    line break, as the shell leaves it out, and so is the `=` zsh finds a program by (`=rm`)."""
    out: list[str] = []
    pending: list[tuple[bool, str]] = []        # the heredocs opened on this line: (tabs stripped, delimiter)
    at, size = 0, len(command)
    last, settled = "", 0       # the last character that is no blank among out[:settled]
    while at < size:
        char = command[at]
        if char == "'":
            end = command.find("'", at + 1)
            end = size if end < 0 else end + 1
            out.append(command[at:end])
            at = end
        elif char == '"':
            end = at + 1
            while end < size and command[end] != '"':
                end += 2 if command[end] == "\\" else 1
            end = min(end + 1, size)
            out.append(command[at:end])
            at = end
        elif char == "\\":
            if command[at + 1:at + 2] != "\n":
                out.append(command[at:at + 2])
            at += 2
        elif char == "#" and begins_word(command, at):
            end = command.find("\n", at)
            at = size if end < 0 else end
        elif char in "($[" and (end := arithmetic_at(command, at)):
            out.append(command[at:end])      # a `<<` in it is a shift
            at = end
        elif char == "=" and (at == 0 or command[at - 1] in BEFORE_WORD) and (m := FOUND_BY_ZSH.match(command, at)) \
                and known_program(m.group(1)):
            at += 1     # the program itself is what runs
        elif char == "<" and (m := HEREDOC.match(command, at)) and not command.startswith("<<<", at) \
                and (at == 0 or command[at - 1] != "<"):
            pending.append((bool(m.group(1)), m.group(3)))
            out.append(m.group(0))
            at = m.end()
        elif char == "\n":
            if pending:
                at = _body_end(command, at + 1, pending, out)
                pending = []
                continue
            for piece in out[settled:]:
                if kept := piece.rstrip(" \t"):
                    last = kept[-1]
            settled = len(out)
            out.append(" " if not last or last in CONTINUES else " ; ")
            at += 1
        else:
            found = LOOKED_AT.search(command, at + 1)
            end = found.start() if found else size
            out.append(command[at:end])
            at = end
    return "".join(out)


def arithmetic_at(command: str, at: int) -> int | None:
    """arithmetic_end, or None where what opens there cannot be read."""
    try:
        return arithmetic_end(command, at)
    except ValueError:
        return None


def closing_line(command: str, at: int, delimiter: str, stripped: bool) -> re.Match[str] | None:
    """The closing line of a heredoc whose body starts at `at`: the delimiter alone, or, where no line is that, the
    delimiter with the bracket that ends the substitution around it (`$(cat <<EOF ... EOF)`)."""
    start = (r"^\t*" if stripped else "^") + re.escape(delimiter)
    return re.compile(rf"{start}[ \t]*$", re.M).search(command, at) or re.compile(rf"{start}(?=\))", re.M).search(command, at)


def _body_end(command: str, at: int, pending: list[tuple[bool, str]], out: list[str]) -> int:
    """Copy the bodies of the heredocs opened on the line before `at`, each through its closing line,
    as words of that line's command; return where the line after the last closing line begins."""
    for stripped, delimiter in pending:
        close = closing_line(command, at, delimiter, stripped)
        if close is None:
            out.append(" " + as_words(command[at:]))
            return len(command)
        out.append(" " + as_words(command[at:close.start()]) + command[close.start():close.end()])
        at = close.end()
    if at < len(command) and command[at] == "\n":
        out.append(" ; ")
        at += 1
    return at


def as_words(body: str) -> str:
    """A heredoc's body as the shell words it stands for: as it is when it splits into words on its
    own, else each of its words quoted, line by line, so that it opens no quote past its end."""
    lexer = shlex.shlex(body, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        list(lexer)
    except ValueError:
        return "\n".join(" ".join(shlex.quote(word) for word in line.split()) for line in body.split("\n"))
    return body
