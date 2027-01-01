"""A command line with each command or process substitution kept in its word, for the readers that split
a line with shlex (outgoing.shell_words, area-guard.py's line_tokens, children/rules.py).

shlex ends a word at the `(` of `$(…)` and at its `)`: in `git -C $(pwd) push` and `X=$(pwd)/x git push`
the words after the `)` were read as a command of their own, and the call they belong to was not seen. A
line of that kind is handed over twice: first as written, not a character of it changed, so that whatever
that reading stops is still stopped (`env $(cat .env) git push` is seen by it alone), and after it, in a
subshell, with each such substitution quoted. What a substitution runs is read from the first.

shlex also ends a quoted string at the first `"` inside a substitution of it: in `X="$(grep "a|b" f)"` the
`|` was read as a pipe, and in `git commit -m "$(echo "a; b")" -n` the `-n` as a word of another command.
Such a line is handed over once more, in a subshell, with those quotes escaped, so that the string is one word.
The reading that cuts there stays before it: code a program is handed inside such a substitution
(`X="$(python3 -c "print(open('f').read())")"`) is seen by it alone among the readers of shlex's words.
area-guard.py's steps of a line are read as the shell reads them where a string is cut so (cuts_a_string), since
the cut reading makes a `|` of a quoted pattern a pipe.

A heredoc body bash expands is text but for the substitutions in it, which substituted_commands gives."""

from __future__ import annotations

import re
import shlex
from collections.abc import Callable

from shell_commands import _backticks, _closing, _double
from later import later_pattern

#: What ends a word, or a part of one, for shlex: a substitution holding none of these stays whole as it is.
SPLITS = re.compile(r"[\s;&|()<>]")
#: The command goes on past this place: what stands next, blanks aside, ends no command.
GOES_ON = re.compile(r"[ \t]*[^ \t;&|)]")
#: A `"` no backslash stands before: one shlex takes for the end of the string around it.
BARE_QUOTE = re.compile(r'''(?<!\\)"''')
#: What, standing outside the quotes shlex pairs up, ends a word or changes what it gives of the word.
CHANGES_WORD = re.compile(r"[\s;&|()<>'#]")
#: What can put a `)` that closes nothing before the end of a substitution: a label of `case`, a comment, a
#: `$'…'` string, the body of a heredoc.
MAY_END_EARLY = re.compile(r"\bcase\b|(?:^|[\s;&|(])#|\$'|<<")
#: An assignment of what `mktemp` makes, as the copy spells its value.
MADE = later_pattern(r"""(?<![\w$])[A-Za-z_]\w*=(?:"\$\(\s*mktemp\b[^"]*\)"|'(?:\$\(|`)\s*mktemp\b[^']*'"""
                  r"""|\$\(\s*mktemp\b[^()]*\)|`\s*mktemp\b[^`]*`)""")


def _held_already(made: re.Match) -> str:
    """What a copy puts for an assignment of MADE: nothing (`:`), for the name holds what the line as written gave
    it, but the assignment itself for a name declared ahead of it (`local d`): what a function body declares its
    own is not carried out of the body, so the copy takes it from `mktemp` again."""
    name = made[0].partition("=")[0]
    declared = rf"(?:^|(?<=[\s;&|(){{]))(?:local|declare|typeset)(?=[ \t])[^;&|\n]*?[ \t]{name}(?![\w])"
    return made[0] if re.search(declared, made.string[:made.start() + len(name)]) else ":"


def substituted_commands(body: str) -> list[str]:
    """The command line of each command substitution bash runs in a heredoc body it expands: `$( … )` and
    backticks wherever they stand, a quote in the body being a character like any other, a `\\` escaping the
    next one. Raises ValueError where the end of one cannot be told."""
    found: list[str] = []
    at = 0
    while at < len(body):
        if body[at] == "\\":
            at += 2
        elif body.startswith("$(", at):
            end = _closing(body, at + 2)
            found.append(body[at + 2:end])
            if MAY_END_EARLY.search(found[-1]):
                raise ValueError("A substitution whose closing bracket cannot be told")
            at = end + 1
        elif body[at] == "`":
            at = _backticks(body, at, found)[1]
        else:
            at += 1
    return found


def with_substitutions_held(line: str) -> str:
    """`line`, comments out and line breaks written as `;` (shell_lines.with_line_breaks), and after it, each in a
    subshell of its own, the other ways to read it: with each unquoted substitution quoted, where a command goes on
    past one, and with the quotes inside the substitutions of a quoted string escaped, where there are any
    (_inner_quotes_escaped). As it is where its quotes and brackets cannot be followed, or shlex finds no end of a
    quoted string in it: what is put after such a line would be read as more of that string.

    The copies set no name from `mktemp` that holds the value the line as written gave (_held_already): a second
    `mktemp` to a name that holds one is read as a folder not told."""
    try:
        held = _held(line)
    except ValueError:
        return line
    copies = [] if held is None else [held]
    read = line if held is None else held
    try:
        escaped = _inner_quotes_escaped(read)
    except ValueError:
        escaped = read
    if escaped != read and _closes(line):
        copies.append(escaped)
    return "".join([line, *(f" ; ( {MADE.sub(_held_already, copy)} )" for copy in copies)])


def with_substitutions_quoted(line: str) -> str:
    """`line` as its writer would wrap it: each unquoted `$( … )` that shlex would split in double quotes, where a
    command goes on past one. As it is otherwise, and where its quotes and brackets cannot be followed."""
    try:
        held = _held(line, lambda span: f'"{span}"' if span.startswith("$(") else span)
    except ValueError:
        return line
    return line if held is None else held


def _held(line: str, quoted: Callable[[str], str] = shlex.quote) -> str | None:
    """`line` with each unquoted substitution that shlex would split quoted into its word (`quoted`), or None when
    no command goes on past one of them."""
    out: list[str] = []
    done = at = 0
    goes_on = False
    while at < len(line):
        start = at
        if line[at] == "\\":
            at += 2
        elif line[at] == '"':
            at = _double(line, at + 1, [])[2]
        elif line[at] == "'" or line.startswith("$'", at):
            at = _single_quoted(line, at)
        elif line.startswith(("$(", "<(", ">("), at):
            at = _closing(line, at + 2) + 1
        elif line.startswith("${", at):
            at = _closing(line, at + 2, opening="{", closing="}") + 1
        elif line[at] == "`":
            at = _backticks(line, at, [])[1]
        else:
            at += 1
        span = line[start:at]
        if span[:1] in ("$", "<", ">", "`") and span[1:2] != "'" and SPLITS.search(span[1:]):
            out += [line[done:start], quoted(span)]
            done = at
            goes_on = goes_on or GOES_ON.match(line, at) is not None
    return "".join([*out, line[done:]]) if goes_on else None


def _closes(line: str) -> bool:
    """Whether shlex finds the end of every quoted string of `line`."""
    try:
        shlex.split(line)
    except ValueError:
        return False
    return True


def _inner_quotes_escaped(line: str) -> str:
    """`line` with the text of each substitution that stands in a `"…"` and holds a bare `"` escaped, so that shlex
    gives the string as one word, the substitution in it as it is written. As it is where shlex already gives each
    such string as one word (_cuts). Raises ValueError where its quotes and brackets cannot be followed."""
    cut = False
    out: list[str] = []
    done = at = 0
    while at < len(line):
        if line[at] == "\\":
            at += 2
        elif line[at] == "'" or line.startswith("$'", at):
            at = _single_quoted(line, at)
        elif line[at] == '"':
            filled: list[tuple[int, int]] = []
            at = _double(line, at + 1, [], filled)[2]
            for start, end in filled:
                span = line[start:end]
                if span.startswith(("$(", "`")) and BARE_QUOTE.search(span):
                    out += [line[done:start], span.replace("\\", "\\\\").replace('"', '\\"')]
                    done = end
                    cut = cut or _cuts(span)
        else:
            at += 1
    return "".join([*out, line[done:]]) if cut else line


def cuts_a_string(line: str) -> bool:
    """Whether shlex would cut a `"…"` of `line` at the quotes of a substitution in it, and so read words of the
    string as commands. False where the quotes and brackets cannot be followed."""
    try:
        return _inner_quotes_escaped(line) != line
    except ValueError:
        return False


def _cuts(span: str) -> bool:
    """Whether shlex, taking each bare `"` of a substitution in a `"…"` for the end or the start of that string,
    gives other words than the string with the substitution in it. It does not where the quotes pair up, nothing
    between an odd and an even one ends a word or is taken away and no backslash is in it (what shlex takes of one
    differs with the quotes around it): the quotes alone are then gone from the word."""
    parts = BARE_QUOTE.split(span)
    return "\\" in span or len(parts) % 2 == 0 or any(CHANGES_WORD.search(part) for part in parts[1::2])


def _single_quoted(line: str, at: int) -> int:
    """Where the `'…'` or `$'…'` that opens at `at` ends; a backslash escapes in the second alone."""
    escapes = line[at] == "$"
    end = at + (2 if escapes else 1)
    while end < len(line) and line[end] != "'":
        end += 2 if escapes and line[end] == "\\" else 1
    if end >= len(line):
        raise ValueError("No closing quotation")
    return end + 1
