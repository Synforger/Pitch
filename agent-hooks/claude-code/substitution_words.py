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

An input substitution in the words of a program that only reads its files (`diff <(…) file`) makes that reading wrong:
the shell makes a file's name of it, so what stands after it is one more argument and no command. A reader that takes
what stands there for one to run quotes such a substitution first (with_read_files_held), on a plain line only.

A heredoc body bash expands is text but for the substitutions in it, which substituted_commands gives."""

from __future__ import annotations

import functools

import re
import shlex
from collections.abc import Callable

from shell_commands import _backticks, _closing, _double
from later import later_pattern
from shell_lines import with_line_breaks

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


#: The programs that run none of their words and none of their input, whatever they read or print, and write no file
#: they are named (`sort -o f`, `uniq in out` do).
_READERS = r"(?:cat|cmp|comm|cut|diff|echo|grep|head|join|paste|tail|tr|wc)"
#: The start of a simple command of one of them.
READS_ITS_FILES = re.compile(rf"\s*{_READERS}(?=\s)")
#: The start of a command that can neither change what a name stands for nor run what it is handed: a reader, `cd`,
#: `ls`, `pwd`, `true`, `tabs`, `sort` on a line where it writes no file (SORT_WRITES), or a git that only reads.
PLAIN_COMMAND = later_pattern(rf"\s*(?:{_READERS}|cd|ls|pwd|true|tabs|sort|git(?:\s+-C\s+[^\s-]\S*)*"
                           r"\s+(?:diff|log|rev-parse|show|status))(?!\S)")
SORT = re.compile(r"(?<![\w./-])sort(?![\w./-])")
SORT_WRITES = re.compile(r"(?:^|\s)-(?:[A-Za-z]*o|-(?:o|co))")
QUOTING = re.compile(r"""['"\\]""")
#: A redirection that keeps nothing: to /dev/null, or to another descriptor.
KEEPS_NOTHING = re.compile(r"(?:\d*|&)>\s*/dev/null(?![^\s;&|])|\d*>&[\d-](?![^\s;&|])")
#: What runs, writes or sets where no command of the line shows it: a substitution in backticks or `>( )`, and any
#: `$`, which may run a command, assign, or spell an option (`--out${unset}put`, `$'\x2do'`).
WRITES_OR_SETS = re.compile(r"[$`]|>\(")
#: Where a pipeline ends.
PIPELINE_END = re.compile(r";|&&|\|\||(?<![<>|])&(?![<>&\d])")
#: A pipe into a program that is no reader.
PRINTS_ON = re.compile(rf"(?<!\|)\|(?!\|)(?!\s*{_READERS}(?![\w./-]))")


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


@functools.lru_cache(maxsize=None)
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


def with_read_files_held(line: str, judged: str | None) -> str:
    """`line` with each `<( … )` in the words of a program of READS_ITS_FILES quoted into its word, and what it runs
    after the line, in a subshell. Only where `line`, and the line being judged that runs it (`judged`, None where
    none is), are plain (_plain) and no pipe takes what that program prints to another program than a reader
    (PRINTS_ON); as it is otherwise, and where its quotes and brackets cannot be followed.

    The caller hands `judged` in: an import of `calls` here would have the guard read every module of `calls` in a
    program that imports this one."""
    try:
        held = _read_files_held(line)
        if held == line or judged is None:
            return held
        return held if _plain(with_line_breaks(judged)) else line
    except ValueError:
        return line


def _scanned(line: str) -> tuple[list[tuple[int, int, int]], str]:
    """(each `<( … )` in the words of a reader as (where its command starts, where it starts and ends), `line` with
    what is quoted, escaped or substituted left as `_`). Raises ValueError where the quotes and brackets of `line`
    cannot be followed."""
    found: list[tuple[int, int, int]] = []
    bare = ["_"] * len(line)
    at = start = 0                    # `start`: where the simple command being read begins
    while at < len(line):
        if line[at] == "\\":
            at += 2
        elif line[at] == '"':
            at = _double(line, at + 1, [])[2]
        elif line[at] == "'" or line.startswith("$'", at):
            at = _single_quoted(line, at)
        elif line.startswith(("$(", "<(", ">("), at):
            end = _closing(line, at + 2) + 1
            if line[at] == "<" and READS_ITS_FILES.match(line, start, at) \
                    and not MAY_END_EARLY.search(line[at + 2:end - 1]):
                found.append((start, at, end))
            elif line[at] == "<":
                bare[at] = "<"        # in the words of no reader: no plain line holds it
            at = end
        elif line.startswith("${", at):
            at = _closing(line, at + 2, opening="{", closing="}") + 1
        elif line[at] == "`":
            at = _backticks(line, at, [])[1]
        else:
            bare[at] = line[at]
            if line[at] in ";&|":
                start = at + 1
            at += 1
    return found, "".join(bare)


def _plain(line: str) -> bool:
    """Whether `line` is simple commands joined by `;`, `&&`, `||`, `|`, `&`, line breaks or the brackets of a
    subshell (the hook reads what a `<( )` runs in one, ahead of the line), each a PLAIN_COMMAND, with no redirection
    that keeps anything, and what each of its `<( )` runs is so too. Raises ValueError where its quotes and brackets
    cannot be followed."""
    found, shape = _scanned(line)
    rest = KEEPS_NOTHING.sub(" ", shape)
    spelled = QUOTING.sub("", line)
    if WRITES_OR_SETS.search(line) or re.search(r"[<>{}]", rest) or "--output" in spelled:
        return False
    if SORT.search(spelled) and SORT_WRITES.search(spelled):
        return False
    return all(PLAIN_COMMAND.match(part) for part in re.split(r"[;&|()\n]", rest) if part.strip()) \
        and all(_plain(line[begin + 2:end - 1]) for _, begin, end in found)


def _read_files_held(line: str) -> str:
    """with_read_files_held for `line` alone, raising ValueError where its quotes and brackets cannot be followed."""
    if "<(" not in line:
        return line
    found, shape = _scanned(line)
    if not found or not _plain(line):
        return line
    read = []
    for command_start, begin, end in found:
        stop = PIPELINE_END.search(shape, end)
        if not PRINTS_ON.search(shape, command_start, stop.start() if stop else len(shape)):
            read.append((begin, end))
    out, done = [], 0
    for begin, end in read:
        out += [line[done:begin], shlex.quote(line[begin:end])]
        done = end
    run = (f" ; ( {_read_files_held(line[begin + 2:end - 1])} )" for begin, end in read)
    return "".join([*out, line[done:], *run])


def with_substitutions_quoted(line: str) -> str:
    """`line` as its writer would wrap it: each unquoted `$( … )` that shlex would split in double quotes, where a
    command goes on past one. As it is otherwise, and where its quotes and brackets cannot be followed."""
    try:
        held = _held(line, lambda span: f'"{span}"' if span.startswith("$(") else span)
    except ValueError:
        return line
    return line if held is None else held


#: A character that may open what _held quotes: an escape, a quote, a substitution. It passes the rest in one step.
MAY_OPEN = re.compile(r"""[\\"'$<>`]""")
#: The same for _inner_quotes_escaped, which looks at quoted strings alone.
MAY_QUOTE = re.compile(r"""[\\'"$]""")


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
        elif line[at] in "$<>":
            at += 1
        else:
            found = MAY_OPEN.search(line, at + 1)
            at = found.start() if found else len(line)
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


@functools.lru_cache(maxsize=None)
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
            found = MAY_QUOTE.search(line, at + 1)
            at = found.start() if found else len(line)
    return "".join([*out, line[done:]]) if cut else line


def cuts_a_string(line: str) -> bool:
    """Whether shlex would cut a `"…"` of `line` at the quotes of a substitution in it, and so read words of the
    string as commands. False where the quotes and brackets cannot be followed."""
    try:
        return _inner_quotes_escaped(line) != line
    except ValueError:
        return False


def cuts_a_string_past(cut_before: bool, rest: str) -> bool:
    """cuts_a_string of a line whose head left nothing open, `cut_before` where that head is cut, and ends with
    `rest`: quotes and brackets that cannot be followed make it False for the whole line."""
    try:
        return _inner_quotes_escaped(rest) != rest or cut_before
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
