"""The simple commands of a Bash command line, read as the shell runs them.

The hooks judge what a Bash call does from its simple commands: which program runs, with which
words, fed by which standard input (outgoing.py reads every send from them). A command the reader
does not see is a send the guard does not judge, so this reads the line the way Bash does:

- quotes: a `$` inside single quotes is a character, sent as it is written; one outside them, or
  inside double quotes, is filled in by this machine's shell as the command runs (`Word.expands`)
- a command substitution (`$( ... )`, backticks) and a process substitution (`<( ... )`,
  `>( ... )`) is a command line of its own and is read in turn, wherever it stands, inside double
  quotes too; the word that holds one is only known when the command runs
- what stands before the program: shell keywords (`do`, `then`, `!`, `{`), assignments (`A=1`) and
  the programs that run the words after them (`sudo`, `env`, `timeout 10`, `nohup`, `xargs`, ...);
  `eval` and `trap` read their words as a command line, and `find -exec` and `fd -x` the words up to their `;`;
  `function f` and `coproc` stand before what they run; the header of `for`, `case` and `select`
  runs nothing
- a name the shell expands into file names (`*`, `?`, `[a]`, `{a,b}`, `{1..3}` outside quotes) is
  marked (`Word.globs`): which files it names is only known when the command runs
- a heredoc's body is the standard input of its command: text, when its delimiter is quoted or it
  holds nothing the shell fills in or changes (a `$`, a backtick, or a backslash before one of
  them, before itself or before a line break)
- control operators glued to a word (`);`), line breaks that end a command, and comments

A file the line feeds a command (`< f`) is named as the line sets its variables to a literal before
(`S=/a; ssh h < $S/x`). One the line writes (`> f`) is only known when it runs.
"""

from __future__ import annotations

import functools
import itertools
import os
import re
import shlex
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent-hooks" / "claude-code"))
from programs import registry  # noqa: E402
import glob_qualifiers  # noqa: E402
import git_program_settings  # noqa: E402
from path_forms import base_name  # noqa: E402
from command_inputs import (A_PIPE, GROUPS, HEADS, LEADS, NUMBERED, PIPES, UNFILLED, Input, descriptors_of, fed_groups,
                            held_by, innermost, joined, piped_from, program_at, read_input)

# The words that begin or end a compound command and run nothing themselves (those that lead into a program are
# command_inputs.LEADS).
HEADERS = frozenset({"for", "select", "case"})
ENDS = frozenset({"fi", "done", "esac", "}"})


@functools.cache
def _runs_next() -> dict[str, tuple[frozenset[str], int]]:
    """The programs that run the words after their own options: (options that take a value, how many
    words after the options are theirs before the program), from the program table."""
    return {name: (registry.words_of(name, "runs_rest", "options_with_value"),
                   max((entry.get("words_before", 0) for entry in registry.entries(name, "runs_rest")), default=0))
            for name in registry.names_with("runs_rest", form=None, option=None)}


@functools.cache
def _script_runners() -> dict[str, str]:
    """The files such a program is started by as a script (`heavy_run.py`): the name of its row for each."""
    return {file: name for name in _runs_next() for file in registry.words_of(name, "runs_rest", "started_as")}


def _run_by_script(name: str, words: list[Word]) -> list[list[Word]]:
    """The command a program that runs the next words is handed when a script starts it (`./heavy_run.py -- cmd`,
    `python3 heavy_run.py -- cmd`), as the words of that program."""
    at = 0
    if name in registry.names_with("code_file"):
        at = 1
        takes = registry.words_of(name, "code_file", "options_with_value")
        while at < len(words) and words[at].startswith("-"):
            at += 2 if words[at] in takes else 1
    runner = _script_runners().get(words[at][words[at].rfind("/") + 1:]) if at < len(words) else None
    return [[Word(runner), *words[at + 1:]]] if runner else []


@functools.cache
def _verb_runners() -> dict[str, tuple[str, int]]:
    """The programs that run the words after a verb of theirs (`direnv exec DIR cmd`): (the verb, how
    many words after it are theirs before the command), from the program table."""
    return {name: (entry["verb"], entry["words_taken"])
            for name in registry.names_with("runs_rest", form="leading")
            for entry in registry.entries(name, "runs_rest") if entry.get("form") == "leading"}


def verb_words(words: list[str]) -> int:
    """How many words from the start of `words` stand before the command a program runs after its verb
    (see _verb_runners); 0 where it runs none."""
    verb, taken = _verb_runners().get(base_name(words[0]), (None, 0))
    before = 2 + taken
    return before if words[1:2] == [verb] and len(words) > before else 0


@functools.cache
def _subcommand_runners() -> frozenset[str]:
    """The programs that run a command after a subcommand of theirs (`uv run`, `npm exec`) or as the
    program of a package (`npx`), but for those that run it in a container, from the program table."""
    return registry.names_with("runs_rest", form=("subcommand", "package")) \
        - registry.names_with("runs_rest", container=True)


@functools.cache
def _line_takers() -> frozenset[str]:
    """The programs that run no word of theirs, but hand the value of an option, wherever it stands, to
    a shell (`su -c`)."""
    return registry.names_with("code", anywhere=True)


def _past_options(name: str, words: list[str], at: int, lines: list[str]) -> tuple[int, bool]:
    """(the word after the options from `at`, whether `--` ended them) of a program that runs other
    words; the command lines its options hand over are added to `lines`."""
    handing = _line_options(name)
    takes = registry.words_of(name, "runs_rest", "options_with_value") | handing
    while at < len(words) and words[at].startswith("-") and words[at] != "-":
        if words[at] == "--":
            return at + 1, True
        flag, value = runner_option(name, words[at])
        at += 1
        if flag in takes and value is None and at < len(words):
            value = words[at]
            at += 1
        if flag in handing and value is not None:
            lines.append(value)
    return at, False


def subcommand_words(words: list[str]) -> tuple[int, list[str]]:
    """(how many words from the start of `words` stand before the command a program runs after its
    subcommand or as a package, the command lines its options hand over). 0 where the program stays:
    another subcommand, no command, or a file it runs itself (`runs_files`: `uv run x.py`)."""
    name = base_name(words[0])
    if name not in _subcommand_runners():
        return 0, []
    lines: list[str] = []
    at, dashed = _past_options(name, words, 1, lines)
    subcommands = registry.words_of(name, "runs_rest", "subcommands")
    if subcommands:
        if at >= len(words) or words[at] not in subcommands:
            return 0, []
        at, dashed = _past_options(name, words, at + 1, lines)
    if not dashed and name in registry.names_with("runs_rest", dashes=True):
        # What stands before `--` is the program's own (`mise exec node@20 -- cmd`), options among it.
        end = words.index("--", at) if "--" in words[at:] else len(words)
        for place in range(at, end):
            _past_options(name, words[:end], place, lines)
        if end < len(words):
            at = end + 1
        elif lines:
            return 0, list(dict.fromkeys(lines))
    own = tuple(registry.words_of(name, "runs_rest", "runs_files"))
    if at >= len(words) or words[at] == "-" or words[at].endswith(own):
        at = 0
    return at, list(dict.fromkeys(lines))


@functools.cache
def _joins() -> dict[str, tuple[frozenset[str], frozenset[str], frozenset[str]]]:
    """The programs that join the words after their options into one command line for a shell: (options
    that take a value, the options that run the words as they are instead, the words that end the
    command), from the program table. GNU parallel writes what it reads where a `{...}` stands."""
    return {name: tuple(registry.words_of(name, "code", key) for key in ("options_with_value", "direct_options", "ends"))
            for name in registry.names_with("code", operand="rest")}


@functools.cache
def _line_options(name: str) -> frozenset[str]:
    """The options of a program that runs other words whose value is a command line of its own
    (`env -S`, `script -c`)."""
    return registry.words_of(name, "code", "option")


@functools.cache
def env_split() -> frozenset[str]:
    """env's options whose value is a command line of its own."""
    return registry.words_of("env", "code", "option")


@functools.cache
def xargs_replace() -> frozenset[str]:
    """xargs's options that name the string it replaces with what it reads."""
    return registry.words_of("xargs", "runs_rest", "replace_options")


@functools.cache
def find_runs() -> frozenset[str]:
    """find's actions that run the words after them up to a `;` (or `+`), with `{}` the file found."""
    return registry.words_of("find", "runs_rest", "option")


PARALLEL_SLOT = re.compile(r"\{[^{}\s]*\}")
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\+?=.*", re.S)
# The same for an item of an array: it may stand before a program too (`a[1]=x cmd`).
ITEM_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\[[^\]]*\]\+?=.*", re.S)
# An item of an array given a value (`a[1<<3]=x`, `a=([1<<3]=x)`) whose place is reckoned with a shift.
SHIFTED_ITEM = re.compile(r"\[[^\]\n]*<<[^\]\n]*\]\+?=")
# A program zsh finds by its name behind a `=` (`=ssh`).
FOUND_BY_ZSH = re.compile(r"=[A-Za-z0-9_.+-]+")
# What a backslash makes in `$'...'`: a character by its number, or by a letter. Any other the shells take apart.
ANSI_ESCAPE = re.compile(rb"\\(?:x([0-9A-Fa-f]{1,2})|([0-7]{1,3})|u([0-9A-Fa-f]{1,4})|U([0-9A-Fa-f]{1,8})|(.))", re.S)
ANSI_LETTERS = {b"a": b"\a", b"b": b"\b", b"e": b"\x1b", b"E": b"\x1b", b"f": b"\f", b"n": b"\n", b"r": b"\r", b"t": b"\t",
                b"v": b"\v", b"\\": b"\\", b"'": b"'", b'"': b'"', b"?": b"?"}
# Control operators and redirections, longest first.
CONTROLS = (";;", "&&", "||", "|&", ";", "|", "&", "(", ")")
REDIRECTS = ("<<<", "<<-", "<<", "<>", "<&", ">>", ">&", ">|", "&>>", "&>", "<", ">")
WRITES = frozenset({">", ">>", ">|", "&>", "&>>", "<>"})
# Characters that end a word outside quotes.
WORD_END = frozenset(" \t\n;&|()<>")
SPECIAL_PARAMETER = frozenset("@*#?$!-0123456789")
# Runs of characters a word outside quotes, and a double-quoted string, take as they are: each is taken at once.
PLAIN_IN_WORD = re.compile(r"""[^ \t\n;&|()<>\['"\\$`]+""")
PLAIN_IN_DOUBLE = re.compile(r"""[^"\\$`]+""")
# What opens a command line inside a word.
INNER_OPENS = re.compile(r"\$\(|`|[<>]\(|[^ \t\r\n;&|(<>$=]\(|-\d*>\(")
# How deep a command line inside a command line is followed.
NESTED = 4
# What makes a word known only as the command runs, for a word whose quoting is not known, and a
# variable as a word spells it (`$S`, `${S}`).
RUNTIME = re.compile(r"[`$]")
VARIABLE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")
# A variable as zsh alone reads it, with what it does to the value ahead of its name (`$=T`, `$~T`, `$^T`, `$+T`).
FLAGGED_BY_ZSH = re.compile(r"\$[=~^+]+(?:[A-Za-z_][A-Za-z0-9_]*|[0-9]+)")
# A variable zsh alone spells otherwise than `$T` and fills with the same text, or with that text settled as an absolute
# path: a flag ahead of the name (`$=T`, `${~T}`, `${(e)T}`) or `:a`, `:A`, `:P` behind it. `$+T` is none: it is 0 or 1.
_NAME = r"[A-Za-z_][A-Za-z0-9_]*"
# What stands behind the `$` of such a variable.
ZSH_RESPELLED = (rf"(?:\{{(?:\(e\))?[=~^]*(?P<braced>{_NAME})(?::[aAP])*\}}"
                 rf"|[=~^]+(?P<flagged>{_NAME})(?::[aAP])*|(?P<modified>{_NAME})(?::[aAP])+)")
# A pattern the shell expands into file names, in a word's unquoted characters (a quoted or
# filled-in character is a NUL there); the same, for a word whose quoting is not known.
GLOB = re.compile(r"[*?]|\[[^\]\0]+\]|\{[^{}\0]*(?:,|\.\.)[^{}\0]*\}")
# Backslashes the shell takes out of an unquoted heredoc body (before `$`, a backtick, itself or a line break).
BODY_ESCAPE = frozenset("$`\\\n")


class Word(str):
    """A word of a command as the program gets it, with whether this machine's shell fills part of
    it in as the command runs (a variable or a substitution outside single quotes), whether it
    is a pattern the shell expands into the names of the files that match it, and whether zsh takes
    it for the path of the program it names (`=ssh`, with no quote). `bare` is the word with a
    NUL for each character that is quoted or filled in (empty for a word no line spells): a word of the
    shell's grammar, or the name of an assignment, is one only where it is bare."""

    expands: bool
    globs: bool
    found: bool
    bare: str

    def __new__(cls, text: str, *, expands: bool = False, globs: bool = False, found: bool = False, bare: str = "") -> Word:
        word = super().__new__(cls, text)
        word.expands = expands
        word.globs = globs
        word.found = found
        word.bare = bare
        return word


def whole_words(words: Sequence[str]) -> tuple | None:
    """All a reader can tell of `words`, as a key to keep an answer by, a Word being more than its letters; None where
    one is of another kind of string, which may hold more."""
    told: list[object] = []
    for word in words:
        if type(word) is str:
            told.append(word)
        elif type(word) is Word:
            told.append((str(word), word.expands, word.globs, word.found, word.bare))
        else:
            return None
    return tuple(told)


class _CommandFields(NamedTuple):
    words: list[Word]
    stdin: tuple[str, str] | None   # ("file", path) / ("text", text) / ("unknown", why)


class Command(_CommandFields):
    """A simple command: its words and its standard input (a pair, as a reader that only needs those
    unpacks it), and whether it stands inside a substitution (`$( ... )`, backticks, `<( ... )`,
    `>( ... )`), which runs in a shell of its own: what it changes (a `cd`) is not seen by the line
    around it. What `eval` or `env -S` inside the substitution runs is inside it too. `places` says where it stands:
    the line and which of its tokens the command begins at, after that of the command whose words hold that line."""

    in_substitution: bool
    places: tuple[tuple[str, int], ...]

    def __new__(cls, words: list[Word], stdin: tuple[str, str] | None, *, in_substitution: bool = False,
                places: tuple[tuple[str, int], ...] = ()) -> Command:
        command = super().__new__(cls, words, stdin)
        command.in_substitution, command.places = in_substitution, places
        return command


def expands(word: str) -> bool:
    """Whether a word is only known when the command runs. A word cut out of a Word (an option's
    value after `=`) has lost its quoting, and is judged by its characters."""
    return word.expands if isinstance(word, Word) else bool(RUNTIME.search(word))


def globs(word: str) -> bool:
    """Whether a word names files by a pattern the shell expands. A word cut out of a Word is judged
    by its characters."""
    return word.globs if isinstance(word, Word) else bool(GLOB.search(word))


def simple_commands(line: str, depth: int = 0, values: dict[str, str] | None = None,
                    *, in_substitution: bool = False, around: tuple[tuple[str, int], ...] = (),
                    fed: Input | None = None) -> list[Command]:
    """Every simple command the line runs, each command line inside it (a substitution, `eval`,
    `env -S`) read in turn, each starting at its program. `values` are the variables the line
    around this one set to a literal before it; `in_substitution` is whether the line is itself
    inside a substitution (Command.in_substitution), and `around` where the command that holds it stands
    (Command.places). `fed` is what that command reads: a command with no input of its own reads that of
    the innermost group it stands in, of the calls of the function it stands in, or `fed`. Raises ValueError
    on an unclosed quote or substitution, as the shell refuses to run the line.

    A line asked from outside (no line around it) is read once a process and fed input; each caller gets lists of
    its own."""
    if not depth and values is None and not in_substitution and not around:
        return [Command(list(each.words), each.stdin, in_substitution=each.in_substitution, places=each.places)
                for each in _outer_commands(line, fed, held_by(fed))]
    return _commands_within(line, depth, values, in_substitution, around, fed)


@functools.lru_cache(maxsize=None)
def _outer_commands(line: str, fed: Input | None, *_told: object) -> tuple[Command, ...]:
    """simple_commands of a line with no line around it. `_told` is what `fed` holds beside the pair it is compared
    by (command_inputs.held_by); beside those the reading takes only the program table."""
    return tuple(_commands_within(line, 0, None, False, (), fed))


def _commands_within(line: str, depth: int, values: dict[str, str] | None, in_substitution: bool,
                     around: tuple[tuple[str, int], ...], fed: Input | None) -> list[Command]:
    if depth > NESTED:
        return []
    called: dict[str, list[Input]] = {}
    # A call may stand after the body it feeds, or in a body another call feeds: the line is read again until no
    # call brings a function anything it was not read with.
    for _ in range(NESTED):
        out, functions = _read_line(line, depth, values, in_substitution, around, fed, called)
        heard = _fed_to_calls(out, functions)
        if heard == called:
            break
        called = heard
    return out


def _read_line(line: str, depth: int, values: dict[str, str] | None, in_substitution: bool,
               around: tuple[tuple[str, int], ...], fed: Input | None,
               called: dict[str, list[Input]]) -> tuple[list[Command], set[str]]:
    """simple_commands of the line with the calls of its functions feeding them what `called` says, and the names
    of the functions it defines."""
    spots: list[tuple[int, int]] = []
    tokens = _tokens(line, places=spots)
    numbers = {at: int(found[0]) for at, token in enumerate(tokens) if token[0] == "redirect"
               and (found := NUMBERED.search(line, max(0, spots[at][0] - 8), spots[at][0]))}
    groups, bodies = fed_groups(tokens, frozenset(numbers))
    descriptors = descriptors_of(tokens, numbers)
    out: list[Command] = []
    written = {str(after[1]) for token, after in zip(tokens, tokens[1:])
               if token[0] == "redirect" and token[1] in WRITES and after[0] == "word"}
    values = dict(values or {})

    def one(pair: tuple[str, str], fed_by: tuple[Word, ...]) -> Input:
        if pair[0] == "named":
            path = VARIABLE.sub(lambda m: values.get(m.group(1) or m.group(2), m.group(0)), pair[1])
            pair = ("unknown", "a file named as the command runs") if RUNTIME.search(path) else ("file", path)
        file = pair[1] if pair[0] == "file" else None
        if file is not None and file in written and file != "/dev/null":
            pair = ("unknown", "a file the command line writes")
        return Input(*pair, fed_by=fed_by, file=file)

    def placed(reads: list[tuple[tuple[str, str], tuple[Word, ...]]]) -> list[Input]:
        held = []
        for pair, fed_by in reads:
            held += (descriptors.get(int(pair[1])) or [(UNFILLED, ())]) if pair[0] == "descriptor" else [(pair, fed_by)]
        return [one(pair, fed_by) for pair, fed_by in held]

    for words, stdin, inner, start, fed_by, others in _commands(tokens, frozenset(numbers)):
        places = (*around, (line, start))
        at = program_at(tokens, start)
        group = innermost(groups, at)
        body = innermost(bodies, at)
        # What feeds a group around a function's definition does not reach into its body: only its calls do.
        if body and (group is None or group.first < body.first):
            feeds = called.get(body.name, [])
        elif group:
            feeds = placed(group.reads) + (called.get(body.name, []) if body and group.first == body.first else [])
        else:
            feeds = [fed] if fed is not None else []
        inherited = joined(feeds, inherited=True) if feeds else None
        for code in inner:
            out += simple_commands(code, depth + 1, values, in_substitution=True, around=places, fed=inherited)
        if words and all(ASSIGNMENT.fullmatch(w) for w in words):
            for word in words:
                name, _, value = word.partition("=")
                if word.expands:
                    values.pop(name.rstrip("+"), None)
                else:
                    values[name] = value
        # A pipe feeds the command itself only where it stands right before it: before a group, it feeds the group.
        direct = bool(words) and words[0] not in GROUPS and piped_from(tokens, start) is not None
        if stdin is not None and (stdin != A_PIPE or direct):
            beside = [(pair, by) for pair, by in others if pair != A_PIPE or direct]
            stdin = joined(placed([*beside, (stdin, fed_by)]))
        elif inherited is not None:
            stdin = inherited
        elif stdin is not None:
            stdin = one(stdin, fed_by)
        out += _run(words, stdin, depth, values, in_substitution, places)
    return out, {body.name for body in bodies}


def _fed_to_calls(commands: list[Command], functions: set[str]) -> dict[str, list[Input]]:
    """What the calls of each of `functions` among `commands` are fed."""
    heard: dict[str, list[Input]] = {}
    seen = set()
    for command in commands if functions else []:
        name = str(command.words[0])
        if name not in functions or command.stdin is None:
            continue
        for read in (*command.stdin.also, command.stdin):
            if (mark := (name, tuple(read), read.fed_by)) not in seen:
                seen.add(mark)
                heard.setdefault(name, []).append(Input(*read, fed_by=read.fed_by, file=read.file))
    return heard


#: Stands behind the `(` of each command line with_inner_first writes ahead: blanks the shell passes over, in an
#: order drawn by this process, so no command and no script holds it before the guard writes it.
WRITTEN_MARK = "".join(" \t"[byte >> bit & 1] for byte in os.urandom(3) for bit in range(8))


def with_inner_first(line: str, depth: int = 0) -> str:
    """The line with each command line inside its words (a substitution that runs, also within double
    quotes and an unquoted heredoc body) written once more, in parentheses, ahead of the command that
    holds it: for a reader that takes quoted text as one word. Nothing of the line is left out, and
    the parentheses give back the folder and the variables, as a substitution does. What this wrote ahead
    of a command already (WRITTEN_MARK), running as the line reaches it (_runs_as_reached), is not written
    again: a line read through here twice holds each command line once. The same words typed ahead run a
    second time, on what the first run left, so they are no stand-in. A line this reader cannot read is
    returned as it is."""
    if depth >= NESTED or not INNER_OPENS.search(line):
        return line
    held: list[tuple[int, str]] = []
    places: list[tuple[int, int]] = []
    try:
        tokens = _tokens(line, held, places)
    except ValueError:
        return line
    out, done, brackets = [], 0, None
    # in the order of the commands that hold them
    for start, codes in itertools.groupby(held, key=lambda each: each[0]):
        written = "".join(f" ( {WRITTEN_MARK}{with_inner_first(code, depth + 1)}\n); " for _, code in codes)
        if line.endswith(written, 0, start):
            if brackets is None:     # where each `(` read as one stands, by its place in the line
                brackets = {begin: at for at, ((begin, _), token) in enumerate(zip(places, tokens))
                            if token == ("control", "(")}
            at = brackets.get(start - len(written) + 1)
            if at is not None and _runs_as_reached(tokens, at):
                continue
        out += [line[done:start], written]
        done = start
    return "".join(out) + line[done:]


def holds_inner(line: str) -> bool:
    """Whether a command line stands inside a word of the line: what with_inner_first writes ahead."""
    held: list[tuple[int, str]] = []
    try:
        _tokens(line, held)
    except ValueError:
        return False
    return bool(held)


#: The reserved words a command follows at once, on the same line.
AHEAD_OF_A_COMMAND = frozenset({"!", "{", "do", "elif", "else", "if", "then", "until", "while"})


def _runs_as_reached(tokens: list[tuple], at: int) -> bool:
    """Whether the subshell the `(` at token `at` opens runs as the line reaches it, bound to nothing ahead of it: at the
    start of the line, after `;`, `&` or a reserved word a command follows, and on a new line after one that ended in a
    word or a redirection. Not after `&&`, `||` or a pipe, where it runs on a condition or is fed, and not where it may be
    a function's body or stand where a `case` takes a pattern. A `(` ahead of it is looked past."""
    before, new_line = at - 1, False
    while before >= 0 and (tokens[before][0] in ("break", "inner") or tokens[before] == ("control", "(")):
        new_line = new_line or tokens[before][0] == "break"
        before -= 1
    if before < 0:
        return True
    kind = tokens[before][0]
    if kind == "control":
        # `;&` and `;;&` are read as two operators, and a `case` pattern follows them
        ends_a_case = tokens[before][1] == "&" and tokens[max(before - 1, 0)] in (("control", ";"), ("control", ";;"))
        return tokens[before][1] in (";", "&") and not ends_a_case
    if kind == "word" and (tokens[before][1] == "in" or ("word", "function") in tokens[max(before - 1, 0):before + 1]):
        return False
    return new_line or (kind == "word" and tokens[before][1] in AHEAD_OF_A_COMMAND)


def _run(words: list[Word], stdin: tuple[str, str] | None, depth: int, values: dict[str, str],
         in_substitution: bool, places: tuple[tuple[str, int], ...]) -> list[Command]:
    """The command these words run, after the command lines and the commands its leading words hand on."""
    program, lines, nested = program_of(words)
    out: list[Command] = []
    # A line or a command handed on reads what the command that hands it on reads.
    handed = None if stdin is None else joined([stdin], inherited=True)
    for code in lines:
        out += simple_commands(code, depth + 1, values, in_substitution=in_substitution, around=places, fed=handed)
    for inner_words in nested if depth < NESTED else []:
        out += _run(inner_words, handed, depth + 1, values, in_substitution, places)
    if program:
        out.append(Command(program, stdin, in_substitution=in_substitution, places=places))
    return out


# --- tokens ------------------------------------------------------------------------------------
# A token is ("word", Word), ("control", operator), ("redirect", operator) or ("break",) for a
# line break; a heredoc's redirect is followed by ("heredoc", [body]), filled when its line ends.
# Each command line inside a word or a heredoc body follows it as ("inner", code).

def _tokens(line: str, held: list[tuple[int, str]] | None = None,
            places: list[tuple[int, int]] | None = None) -> list[tuple]:
    """The line's tokens. `held` takes each command line inside, with where the command holding it starts;
    `places` takes, for each token, where the text it was read from starts and ends."""
    tokens, inside, spans = _split(line)
    if held is not None:
        held.extend(inside)
    if places is not None:
        places.extend(spans)
    return list(tokens)


class _Stretch(NamedTuple):
    """What a split read from one line start it can be gone on from to the next such start: its text, its tokens, the
    command lines inside and where each token stands (both counted from the stretch's own start), and the `{` open
    after it."""

    text: str
    tokens: tuple[tuple, ...]
    held: tuple[tuple[int, str], ...]
    places: tuple[tuple[int, int], ...]
    braces: int


#: The stretches read, by the `{` open where one starts, whether it heads its text, and its first line. A stretch is
#: kept only where nothing but its own text and that state decided what it gave (_split), so any line that holds it in
#: the same state takes it as read.
_stretches: dict[tuple[int, bool, str], list[_Stretch]] = {}
#: The characters of text kept as stretches, and how many are kept before all are dropped: a process that outlives one
#: call does not grow without end. The longest command met keeps about half a million.
_kept_size = [0]
STRETCHES_KEPT_CHARS = 2_000_000
#: How far into the text of the split under way the looking for the closing of an arithmetic has read, one past its
#: end where none was found. A line start before there ends no stretch: what another text holds behind it may make
#: another thing of what was opened.
_looked = [0]
#: Whether the split under way has asked of the whole text before a place (begins_word): what it read since the last
#: line start then hangs on what stands before the stretch.
_looked_behind = [False]


def _stretch_at(line: str, at: int, braces: int) -> _Stretch | None:
    """The stretch kept that stands at the line start `at` of `line`, `braces` being open there; None where none does."""
    end = line.find("\n", at)
    if end < 0:
        return None
    for stretch in _stretches.get((braces, at == 0, line[at:end + 1]), ()):
        if line.startswith(stretch.text, at):
            return stretch
    return None


def _keep_stretch(stretch: _Stretch, braces: int, heads: bool) -> None:
    """Keep what was read of a stretch that `braces` were open ahead of and that `heads` its text or not."""
    if _kept_size[0] > STRETCHES_KEPT_CHARS:
        _stretches.clear()
        _kept_size[0] = 0
    _kept_size[0] += len(stretch.text)
    first = stretch.text[:stretch.text.index("\n") + 1]
    _stretches.setdefault((braces, heads, first), []).append(stretch)


@functools.lru_cache(maxsize=None)
def _split(line: str) -> tuple[tuple[tuple, ...], tuple[tuple[int, str], ...], tuple[tuple[int, int], ...]]:
    """What _tokens gives of a line: its tokens, the command lines inside and where each token stands. A line is
    split once, however many readers ask: none of them changes a token. The readers ask for the same script again with
    commands of it changed, moved or written ahead, so what stands between two line starts is read once for all the
    lines that hold it (_Stretch)."""
    size = len(line)
    tokens: list[tuple] = []
    held: list[tuple[int, str]] = []
    places: list[tuple[int, int]] = []
    at = braces = 0
    cases = 0       # the `case`s open: no stretch ends inside one
    _looked[0] = 0
    inner: list[str] = []
    pending: list[tuple[bool, str, bool, list]] = []   # (tabs stripped, delimiter, quoted, body)
    word_end = -1
    head, target = True, False   # a command begins here; a redirection's word comes
    reckoned = 0      # where the arithmetic being read ends: a `<<` in it is a shift, a `#` no comment
    opened: int | None = None     # where the simple command being read starts
    fed: int | None = None        # where the command starts that opened the first heredoc still waiting for its body

    def hold(codes: list[str]) -> None:
        if opened is not None:
            held.extend((opened, code) for code in codes)

    # where the simple command starts, for what the qualifiers of its globs run: their parentheses end no command
    whole: int | None = None
    parens: list[bool] = []       # for each `(` open, whether it is glued to a pattern, as a glob's is

    def hold_qualified(paren: int) -> None:
        held.extend((whole if whole is not None else paren, code) for code in _qualifier_codes(line, paren))

    # a line start where a stretch may begin: (the place, how many tokens, held and places stand there, the `{` open)
    begins = (0, 0, 0, 0, 0)
    _looked_behind[0] = False
    while stretch := _stretch_at(line, at, braces):
        tokens.extend(stretch.tokens)
        held.extend((at + where, code) for where, code in stretch.held)
        places.extend((at + start, at + end) for start, end in stretch.places)
        at, braces = at + len(stretch.text), stretch.braces
        begins = (at, len(tokens), len(held), len(places), braces)
    while at < size:
        char = line[at]
        if char in " \t":
            at += 1
            continue
        if char == "\\" and line[at + 1:at + 2] == "\n":
            at += 2
            continue
        if opened is None and char not in "\n#":
            opened = at
        if whole is None and char not in "\n#;&|()":
            whole = at
        begun = at
        if char == "\n":
            at = _bodies(line, at + 1, pending, inner) if pending else at + 1
            # a body's substitutions run before the command that opened it, whatever follows on that line
            opened = opened if fed is None else fed
            hold(inner)
            opened = fed = whole = None
            pending = []
            tokens += [*(("inner", code) for code in inner), ("break",)]   # the bodies' command is still open
            inner.clear()
            head, target = True, False
        elif char == "#" and at >= reckoned and not glob_qualifiers.opens_flags(line, at):
            end = line.find("\n", at)
            at = size if end < 0 else end
        elif at < reckoned and line.startswith("<<", at):
            tokens.append(("control", "<<"))
            at += 2
        elif char in "<>" and line[at + 1:at + 2] == "(":
            end = _closing(line, at + 2)
            hold_qualified(at + 1)      # `f<1-9>(e:cmd:)`: the `>` of the range stands ahead of the `(`
            tokens += [("word", Word(line[at:end + 1], expands=True)), ("inner", line[at + 2:end])]
            hold([line[at + 2:end]])
            at = end + 1
            head = head and target          # a redirection's word leaves the head where it was
            target = False
        elif char in "<>&" and (op := next((r for r in REDIRECTS if line.startswith(r, at)), None)) and \
                (char != "&" or op.startswith("&>")):
            if tokens and tokens[-1][0] == "word" and word_end == at and tokens[-1][1].isdigit():
                tokens.pop()   # the fd of `2>`
                places.pop()
            at += len(op)
            if op in ("<<", "<<-"):
                while at < size and line[at] in " \t":
                    at += 1
                start = at
                delimiter, at = _word(line, at, [])
                body: list = [None]
                pending.append((op == "<<-", str(delimiter), bool(set(line[start:at]) & set("'\"\\")), body))
                fed = opened if fed is None else fed
                tokens += [("redirect", op), ("heredoc", body)]
            else:
                tokens.append(("redirect", op))
                target = True
        elif char in ";&|()" and (op := next((c for c in CONTROLS if line.startswith(c, at)), None)):
            if op == "(" and at >= reckoned:
                reckoned = arithmetic_end(line, at) or reckoned
                if reckoned <= at:
                    hold_qualified(at)
            if op == "(":
                parens.append(glob_qualifiers.may_open(line, at))
                in_word = parens[-1]
            else:
                in_word = op == ")" and bool(parens) and parens.pop()
            if not in_word:
                whole = None
            tokens.append(("control", op))
            at += len(op)
            opened = None
            head, target = True, False
        else:
            word, at = _word(line, at, inner)
            parts, braces = _braced(word, head and not target, braces)
            front, back = begun, at - sum(closes for _, closes in parts)
            for part, closes in parts:
                if closes and next((token[0] for token in reversed(tokens) if token[0] != "inner"), "") == "word":
                    tokens.append(("break",))       # what a `}` closes ends before it
                    places.append((back, back))
                tokens.append(("word", part))
                if len(parts) == 1:
                    places.append((begun, at))
                elif closes:
                    places.append((back, back + 1))
                    back += 1
                else:
                    places.append((front, front + 1) if part == "{" else (front, back))
                    front += 1
                if head and not target and part.bare in ("case", "esac"):
                    cases = cases + 1 if part.bare == "case" else max(cases - 1, 0)
                if not target:
                    # `function f {` and `repeat 3 {`: the head stands past the word after theirs.
                    head = part in HEADS or tokens[-2:-1] in ([("word", "function")], [("word", "repeat")])
            tokens += [("inner", code) for code in inner]
            target = False
            hold(inner)
            inner.clear()
            word_end = at
        places += [(begun, at)] * (len(tokens) - len(places))
        # A line start where a stretch ends and the next begins: past every look ahead, out of every arithmetic and
        # `case`, and short of the end of the text, where a heredoc's body that is not closed ends. Every other thing the
        # loop carries is back where it began: no command is open, no heredoc waits and no command line is held aside.
        if char == "\n" and _looked[0] <= at < size and reckoned <= at and not cases:
            if not _looked_behind[0]:
                where, first_token, first_held, first_place, open_before = begins
                _keep_stretch(_Stretch(
                    line[where:at], tuple(tokens[first_token:]),
                    tuple((opening - where, code) for opening, code in held[first_held:]),
                    tuple((start - where, end - where) for start, end in places[first_place:]), braces),
                    open_before, where == 0)
            _looked_behind[0] = False
            while stretch := _stretch_at(line, at, braces):
                tokens.extend(stretch.tokens)
                held.extend((at + opening, code) for opening, code in stretch.held)
                places.extend((at + start, at + end) for start, end in stretch.places)
                at, braces = at + len(stretch.text), stretch.braces
            begins = (at, len(tokens), len(held), len(places), braces)
    return tuple(tokens), tuple(sorted(held, key=lambda each: each[0])), tuple(places)


def _unquoted(text: str) -> str:
    """`text` as the shell leaves it once it takes the quotes out, blanks and operators kept."""
    out: list[str] = []
    at = 0
    while at < len(text):
        word, end = _word(text, at, [])
        out.append(str(word))
        if end == at:       # a blank or an operator, where no word goes on
            out.append(text[at])
            end += 1
        at = end
    return "".join(out)


def _qualifier_codes(line: str, at: int) -> list[str]:
    """The command lines zsh runs where the `(` at `at` opens the qualifiers of a glob (glob_qualifiers)."""
    if not glob_qualifiers.may_open(line, at):
        return []
    try:
        end = _closing(line, at + 1, code=False)
        codes = glob_qualifiers.codes(_unquoted(line[at + 1:end]))
    except ValueError:
        _looked[0] = max(_looked[0], len(line) + 1)     # `line` may be a part of the text being split
        return []
    _looked[0] = max(_looked[0], end + 1)
    return codes


def _braced(word: Word, head: bool, opened: int) -> tuple[list[tuple[Word, bool]], int]:
    """(each word zsh reads in `word`, whether it closes a group) and the `{` open after it. zsh takes braces that
    stick to a word: a `{` before one at the head of a command opens a group (`{ssh`), and a `}` after one, with no `{`
    of its own, closes an open group (`key}`). `{}`, and a word that may be a brace expansion (`{a,b}`, `{1..3}`),
    stay whole. A line bash reads another way is so read as zsh runs it, which shows the commands it holds."""
    bare, text = word.bare, str(word)
    lead = 0
    if head and bare != "{}" and "," not in bare and ".." not in bare:
        lead = len(bare) - len(bare.lstrip("{"))
    bare, text = bare[lead:], text[lead:]
    opened += lead
    if lead and not bare:
        return [(Word("{", bare="{"), False)] * lead, opened
    if head and bare == "{}":
        return [(word, False)], opened
    trail = max(0, min(len(bare) - len(bare.rstrip("}")), bare.count("}") - bare.count("{"), opened))
    if not lead and not trail:
        return [(word, False)], opened
    parts = [(Word("{", bare="{"), False)] * lead
    if rest := text[:len(text) - trail]:
        kept = bare[:len(bare) - trail]
        parts.append((Word(rest, expands=word.expands, globs=bool(GLOB.search(kept)), bare=kept), False))
    return parts + [(Word("}", bare="}"), True)] * trail, opened - trail


def filled_parts(word: str) -> list[tuple[int, int]]:
    """Where in a word, as a line writes it, the shell fills a part in as the command runs: (start, end) of each
    variable and substitution outside single quotes."""
    spots: list[tuple[int, int]] = []
    _word(word, 0, [], spots)
    return spots


def _word(line: str, at: int, inner: list[str], spots: list[tuple[int, int]] | None = None) -> tuple[Word, int]:
    """The word that starts at `at`, and where it ends; `spots` gets where each filled part of it stands."""
    text: list[str] = []
    bare: list[str] = []   # the unquoted characters, each other one a NUL (GLOB)
    runtime = False
    size = len(line)
    while at < size and line[at] not in WORD_END:
        char = line[at]
        if char == "[" and (end := arithmetic_end(line, at)):
            part = line[at:end]
            if _fills_in(part, inner):
                runtime = True
                if spots is not None:
                    spots.append((at, end))
            at = end
        elif char == "'":
            end = line.find("'", at + 1)
            if end < 0:
                raise ValueError("No closing quotation")
            part = line[at + 1:end]
            at = end + 1
        elif char == '"':
            part, filled, at = _double(line, at + 1, inner, spots)
            runtime |= filled
        elif char == "\\":
            part = line[at + 1:at + 2] if line[at + 1:at + 2] != "\n" else ""
            at += 2
        elif char == "$":
            start = at
            part, filled, at = _dollar(line, at, inner, quoted=False)
            runtime |= filled
            if filled and spots is not None:
                spots.append((start, at))
        elif char == "`":
            start = at
            part, at = _backticks(line, at, inner)
            runtime = True
            if spots is not None:
                spots.append((start, at))
        elif run := PLAIN_IN_WORD.match(line, at):
            text.append(part := run.group())
            bare.append(part)
            at = run.end()
            continue
        else:       # a `[` that opens no arithmetic
            text.append(char)
            bare.append(char)
            at += 1
            continue
        text.append(part)
        bare.append("\0" * len(part))
    unquoted = "".join(bare)
    return Word("".join(text), expands=runtime, globs=bool(GLOB.search(unquoted)),
                found=bool(FOUND_BY_ZSH.fullmatch(unquoted)), bare=unquoted), at


def _double(line: str, at: int, inner: list[str], spots: list[tuple[int, int]] | None = None) -> tuple[str, bool, int]:
    """The text of a double-quoted string whose body starts at `at`, whether the shell fills part
    of it in, and where it ends (past the closing quote)."""
    text: list[str] = []
    runtime = False
    size = len(line)
    while at < size:
        char = line[at]
        if char == '"':
            return "".join(text), runtime, at + 1
        if char == "\\":
            follows = line[at + 1:at + 2]
            if follows in ('$', '`', '"', "\\"):
                text.append(follows)
            elif follows != "\n":
                text.append(line[at:at + 2])
            at += 2
        elif char == "$":
            start = at
            part, filled, at = _dollar(line, at, inner, quoted=True)
            text.append(part)
            runtime |= filled
            if filled and spots is not None:
                spots.append((start, at))
        elif char == "`":
            start = at
            part, at = _backticks(line, at, inner)
            text.append(part)
            runtime = True
            if spots is not None:
                spots.append((start, at))
        else:
            run = PLAIN_IN_DOUBLE.match(line, at)
            text.append(run.group())
            at = run.end()
    raise ValueError("No closing quotation")


def for_shell(program: str, code: str, dollar: str = "$") -> str:
    """`code` as the readers take it when `program` runs it: where zsh does, each variable it alone spells otherwise
    (ZSH_RESPELLED) is written `$T`, by which its value is followed. Code another shell runs stays as it is. `dollar`
    is what stands for the `$` in `code`, where a reader has marked it, and is kept."""
    if os.path.basename(program) != "zsh" or dollar not in code:
        return code

    def plain(found: re.Match[str]) -> str:
        name = found["braced"] or found["flagged"] or found["modified"]
        follows = code[found.end():found.end() + 1]
        return f"{dollar}{{{name}}}" if follows.isalnum() or follows == "_" else f"{dollar}{name}"

    return re.sub(rf"(?<!\$){re.escape(dollar)}{ZSH_RESPELLED}", plain, code)


def _dollar(line: str, at: int, inner: list[str], quoted: bool) -> tuple[str, bool, int]:
    """What a `$` at `at` stands for: (its text as written, whether the shell fills it in, where it ends)."""
    follows = line[at + 1:at + 2]
    if end := arithmetic_end(line, at):
        _fills_in(line[at + 2:end - 1], inner)   # a substitution inside the arithmetic runs
        return line[at:end], True, end
    if follows == "(":
        end = _closing(line, at + 2)
        inner.append(line[at + 2:end])
        return line[at:end + 1], True, end + 1
    if follows == "{":
        end = _closing(line, at + 2, opening="{", closing="}")
        if quoted and end != _closing(line, at + 2, opening="{", closing="}", quotes=False):
            raise ValueError("A quote in ${...} that one shell takes for a letter and another does not")
        _fills_in(line[at + 2:end], inner)   # `${x:-$(cmd)}`: the substitution in a default runs
        return line[at:end + 1], True, end + 1
    if follows == "'" and not quoted:
        end = _ansi_end(line, at)
        made = ansi_text(line[at + 2:end - 1])
        return (line[at:end], True, end) if made is None else (made, False, end)
    if follows == '"' and not quoted:
        part, filled, end = _double(line, at + 2, inner)
        return part, filled, end
    if follows and (follows.isalpha() or follows == "_"):
        end = at + 1
        while end < len(line) and (line[end].isalnum() or line[end] == "_"):
            end += 1
        return line[at:end], True, end
    if follows and follows in SPECIAL_PARAMETER:
        return line[at:at + 2], True, at + 2
    if flagged := FLAGGED_BY_ZSH.match(line, at):
        return flagged.group(), True, flagged.end()
    return "$", False, at + 1


def ansi_text(written: str) -> str | None:
    """The text `$'...'` makes of what is written in it, or None where one shell makes something else of it than
    another (`\\c`, an unknown letter, a NUL), or no text."""
    told = True

    def made(escape: re.Match[bytes]) -> bytes:
        nonlocal told
        byte, octal, short, long, letter = escape.groups()
        if letter is not None:
            told = told and letter in ANSI_LETTERS
            return ANSI_LETTERS.get(letter, b"")
        number = int(octal, 8) & 0xFF if octal else int(byte or short or long, 16)
        told = told and 0 < number <= 0x10FFFF and not 0xD800 <= number < 0xE000
        if not told:
            return b""
        return bytes([number]) if octal or byte else chr(number).encode()

    try:
        text = ANSI_ESCAPE.sub(made, written.encode()).decode()
    except UnicodeError:
        return None
    return text if told else None


def _ansi_end(line: str, at: int) -> int:
    """Where the `$'...'` at `at` ends (past its closing quote): a backslash in it keeps the character behind it."""
    end = at + 2
    while end < len(line) and line[end] != "'":
        end += 2 if line[end] == "\\" else 1
    if end >= len(line):
        raise ValueError("No closing quotation")
    return end + 1


def _backticks(line: str, at: int, inner: list[str]) -> tuple[str, int]:
    """The command line of a backtick substitution at `at` (read in turn), and where it ends."""
    end = at + 1
    while end < len(line) and line[end] != "`":
        end += 2 if line[end] == "\\" else 1
    if end >= len(line):
        raise ValueError("No closing backtick")
    inner.append(re.sub(r"\\([`$\\])", r"\1", line[at + 1:end]))
    return line[at:end + 1], end + 1


def arithmetic_end(line: str, at: int) -> int | None:
    """Where the arithmetic that opens at `at` ends (past its last bracket): `((...))`, `$((...))`, `$[...]`, or the
    place of an array's item given a value (SHIFTED_ITEM); None where none opens. A `<<` in it is a shift, and no
    heredoc. As in the shells, a `((` whose last two brackets do not stand together opens two subshells."""
    if line.startswith(("((", "$(("), at):
        start = at + (3 if line[at] == "$" else 2)
        try:
            end = _closing(line, start, code=False)
        except ValueError:
            _looked[0] = max(_looked[0], len(line) + 1)     # `line` may be a part of the text being split
            return None
        _looked[0] = max(_looked[0], end + 2)
        return end + 2 if line[end + 1:end + 2] == ")" else None
    if line.startswith("$[", at):
        return _closing(line, at + 2, opening="[", closing="]") + 1
    if line.startswith("[", at) and (at == 0 or line[at - 1] in "( \t\n;&|_" or line[at - 1].isalnum()):
        item = SHIFTED_ITEM.match(line, at)
        return item.end() if item else None
    return None


#: What a word may follow, and with it a comment: a blank, a line break, an operator, a bracket.
BEFORE_WORD = frozenset(" \t\n;&|()")
#: Where a comment begins on one line, as near as the line alone tells.
COMMENT_ON_LINE = re.compile(r"(?:^|(?<!\\)[\s;&|()])#")


def begins_word(line: str, at: int) -> bool:
    """Whether what stands at `at` in code begins a word, as a `#` must to begin a comment. It does behind one of
    BEFORE_WORD that is not escaped (`a\\ #b` is one word) and closes no bracket of a word (`$(a)#b` is one, `(a)#b`
    is not). A line break escaped with a backslash is no character: what stands before it counts."""
    while line[max(at - 2, 0):at] == "\\\n" and _escaped(line, at - 1):
        at -= 2
        if COMMENT_ON_LINE.search(line, line.rfind("\n", 0, at) + 1, at):
            return True         # a backslash at the end of a comment is a letter of it
    if at == 0:
        return True
    if line[at - 1] not in BEFORE_WORD or _escaped(line, at - 1) or glob_qualifiers.opens_flags(line, at):
        return False
    if line[at - 1] != ")":
        return True
    _looked_behind[0] = True        # the bracket that `)` closes is searched for in all that stands before
    return not _closes_in_word(line[:at])


def _escaped(line: str, at: int) -> bool:
    """Whether an odd run of backslashes stands right before `at`."""
    run = at
    while run and line[run - 1] == "\\":
        run -= 1
    return (at - run) % 2 == 1


@functools.lru_cache(maxsize=None)
def _closes_in_word(text: str) -> bool:
    """Whether the bracket that ends the text closes one opened inside a word: `$(`, `<(`, zsh's `=(`, a pattern's
    `a(`; not the `f()` that defines a function."""
    opened = text.rfind("(")
    while opened >= 0:
        try:
            if _closing(text, opened + 1) == len(text) - 1:
                before = text[max(opened - 1, 0):opened]
                return before in tuple("$<>=") or bool(before) and before not in BEFORE_WORD and opened + 2 != len(text)
        except ValueError:
            pass
        opened = text.rfind("(", 0, opened)
    return False


#: The words a `case` is made of, each where it ends as a word does.
CASE_WORD = re.compile(r"(case|esac|in)(?![^\s;&|()<>`])")
#: What ends a branch of a `case`.
BRANCH_END = re.compile(r";;&?|;&")
#: The words a reserved word may follow on its command.
RESERVED_FOLLOWS = frozenset({"then", "do", "else", "elif", "if", "while", "until", "time", "!", "fi", "done", "esac"})
#: The word that ends a stretch of code.
LAST_WORD = re.compile(r"[^\s;&|()]*\Z")
#: How far back the words before a reserved word are looked for.
WORDS_BEFORE = 80


def _at_command(line: str, opened: int, at: int) -> bool:
    """Whether a reserved word may stand at `at`, in the code that starts at `opened`: at its start, after an operator
    or a bracket that opens, after `f()`, or after reserved words that themselves stand so (`echo then` does not)."""
    before = line[max(opened, at - WORDS_BEFORE):at].replace("\\\n", "")
    while before := before.rstrip(" \t"):
        if before[-1] in ";&|({}\n`" or before.endswith("()"):
            return True
        word = LAST_WORD.search(before)[0]
        if word not in RESERVED_FOLLOWS:
            return False
        before = before[:-len(word)]
    return True


def _case_step(line: str, opened: int, at: int, cases: list[str]) -> int | None:
    """Where to go on from `at` when what stands there belongs to a `case` of the `(` whose text starts at `opened`,
    else None: the `)` that ends a pattern closes nothing. `cases` holds, for each `case` open, what comes next:
    its `in`, the `start` of a pattern, the rest of a `pattern`, the `first` word of a command (what stands there may
    be reserved), or the rest of the `body` of a branch."""
    char, state = line[at], cases[-1] if cases else None
    if char == "(" and at > opened and line[at - 1] == "=":      # the list an array is set to: words, no command
        return _closing(line, at + 1, words=True) + 1
    if state in ("start", "pattern") and char == ")":
        cases[-1] = "first"
        return at + 1
    if state == "start":
        if char == "(":         # the `(` a pattern may open with
            cases[-1] = "pattern"
            return at + 1
        if char not in " \t\n" and not (line.startswith("esac", at) and CASE_WORD.match(line, at)):
            cases[-1] = "pattern"
    elif state in ("in", "pattern") and char == "(":        # a substitution, or a group of a pattern
        return _closing(line, at + 1) + 1
    elif state in ("first", "body"):
        if ended := BRANCH_END.match(line, at):
            cases[-1] = "start"
            return ended.end()
        if char == "(" and (state == "first" or _at_command(line, opened, at)):     # a subshell
            cases[-1] = "first"
            return _closing(line, at + 1) + 1
        if char not in " \t\n":
            cases[-1] = "body"
    if char not in "cei" or not (found := CASE_WORD.match(line, at)) or not begins_word(line, at):
        return None
    word = found[1]
    reserved = state == "first" or _at_command(line, opened, at)
    if word == "in" and state == "in":
        cases[-1] = "start"
    elif word == "esac" and (state == "start" or state in ("first", "body") and reserved):
        cases.pop()
    elif word == "case" and state in (None, "first", "body") and reserved:
        cases.append("in")
    return found.end()


@functools.lru_cache(maxsize=None)
def _meaning(opening: str, closing: str) -> re.Pattern:
    """The characters _closing does something at while no `case` is open: a quote, an escape, a comment, arithmetic, a
    heredoc and its bodies, the bracket, and the `c` a `case` begins with. It passes any other one by."""
    return re.compile("[" + re.escape("\\$'\"`#(<\nc" + opening + closing) + "]")


def _closing(line: str, at: int, opening: str = "(", closing: str = ")", *, code: bool | None = None,
             quotes: bool = True, words: bool = False) -> int:
    """Where the bracket opened just before `at` closes, past the quotes and brackets inside. In a `(` with command
    lines in it (`code`) a comment and the body of a heredoc are passed over too, whatever quote they hold. Without
    `quotes`, a single quote is a letter. With `words` the bracket holds words, as an array's list does, and no
    `case`."""
    code = opening == "(" if code is None else code
    depth, size = 1, len(line)
    pending: list[tuple[bool, str, bool, list]] = []
    opened, cases = at, []
    meaning = _meaning(opening, closing).search
    while at < size:
        if not cases:
            if not (found := meaning(line, at)):
                break
            at = found.start()
        char = line[at]
        if char == "\\":
            at += 2
            continue
        if quotes and line.startswith("$'", at):
            at = _ansi_end(line, at)
            continue
        if char == "'" and quotes:
            end = line.find("'", at + 1)
            if end < 0:
                raise ValueError("No closing quotation")
            at = end + 1
            continue
        if char == '"':
            _, _, at = _double(line, at + 1, [])
            continue
        if char == "`":
            _, at = _backticks(line, at, [])
            continue
        if code and char == "#" and begins_word(line, at):
            end = line.find("\n", at)
            if end < 0:
                raise ValueError(f"No closing {closing}")
            at = end
            continue
        if code and char == "(" and (end := arithmetic_end(line, at)):
            at = end
            continue
        if code and line.startswith("<<", at):
            opener = next(op for op in ("<<<", "<<-", "<<") if line.startswith(op, at))
            at += len(opener)
            if opener != "<<<":
                while line[at:at + 1] in (" ", "\t"):
                    at += 1
                start = at
                delimiter, at = _word(line, at, [])
                pending.append((opener == "<<-", str(delimiter), bool(set(line[start:at]) & set("'\"\\")), [None]))
            continue
        if char == "\n" and pending:
            at = _bodies(line, at + 1, pending, [], within=closing)
            pending = []
            continue
        if code and not words and (step := _case_step(line, opened, at, cases)) is not None:
            at = step
            continue
        if char == opening:
            depth += 1
        elif char == closing:
            depth -= 1
            if depth == 0:
                return at
        at += 1
    raise ValueError(f"No closing {closing}")


def _bodies(line: str, at: int, pending: list[tuple[bool, str, bool, list]], inner: list[str],
            within: str = "") -> int:
    """Read the bodies of the heredocs opened on the line that ended before `at`, each through its
    closing line, into their tokens; return where the line after the last closing line begins. Within
    a substitution a closing line may hold the bracket `within` that ends it too (`EOF)`)."""
    size = len(line)
    for stripped, delimiter, quoted, body in pending:
        lines: list[str] = []
        while at < size:
            end = line.find("\n", at)
            end = size if end < 0 else end
            text = line[at:end].lstrip("\t") if stripped else line[at:end]
            if within and text.startswith(delimiter + within):
                at = end - len(text) + len(delimiter)
                break
            at = min(end + 1, size)
            if text.rstrip(" \t") == delimiter:
                break
            lines.append(text)
        text = "\n".join(lines)
        body[0] = Word(text, expands=False if quoted else _fills_in(text, inner))
    return at


def _fills_in(text: str, inner: list[str]) -> bool:
    """Whether the shell fills part of a text in, or changes it, as it reads an unquoted heredoc
    body (or the inside of `$((...))` and `${...}`); its substitutions are read in turn."""
    runtime, at = False, 0
    while at < len(text):
        char = text[at]
        if char == "\\":
            runtime |= text[at + 1:at + 2] in BODY_ESCAPE and at + 1 < len(text)
            at += 2
        elif char == "$":
            _, filled, at = _dollar(text, at, inner, quoted=True)
            runtime |= filled
        elif char == "`":
            _, at = _backticks(text, at, inner)
            runtime = True
        else:
            at += 1
    return runtime


# --- commands ----------------------------------------------------------------------------------

def _commands(tokens: list[tuple], numbered: frozenset[int] = frozenset()) -> list[tuple[
        list[Word], tuple[str, str] | None, list[str], int, tuple[Word, ...],
        list[tuple[tuple[str, str], tuple[Word, ...]]]]]:
    """The tokens as (words, standard input, the command lines inside them, the token it begins at, the words of the
    command that pipes into it, the other inputs written for it with the words piping each), one per simple command.
    The standard input is the one bash gives; zsh gives the others too. A redirection in `numbered` is of another
    descriptor and is none of the others. A group that pipes into it (`( ... ) |`, `done |`) gives no words, or those
    of its last word: never those of one command in it."""
    out: list = []
    words: list[Word] = []
    inner: list[str] = []
    stdin = None
    given: list[tuple[str, str]] = []
    piped = False
    feeder: tuple[Word, ...] = ()
    start = at = 0

    def ended() -> tuple:
        alone = stdin is None and piped
        others = [(read, ()) for read in given if read is not stdin]
        if piped and stdin is not None:
            others.insert(0, (A_PIPE, feeder))
        return words, A_PIPE if alone else stdin, inner, start, feeder if alone else (), others

    while at < len(tokens):
        token = tokens[at]
        if token[0] == "word":
            words.append(token[1])
        elif token[0] == "inner":
            inner.append(token[1])
        elif token[0] == "redirect":
            target = tokens[at + 1] if at + 1 < len(tokens) else None
            if target is not None and target[0] in ("word", "heredoc"):
                if read := read_input(token[1], target):
                    stdin = read
                    if at not in numbered:
                        given.append(read)
                at += 1
        elif token[0] == "break" and not words and stdin is None:
            start = at + 1   # a line break after an operator that waits for the command after it
        else:
            operator = token[1] if token[0] == "control" else ";"
            if words or stdin is not None:
                out.append(ended())
                piped, inner, feeder = operator in PIPES, [], tuple(words)
            elif operator in PIPES:
                piped, feeder = True, ()
            words, stdin, given, start = [], None, [], at + 1
        at += 1
    if words or stdin is not None or inner:
        out.append(ended())
    return out



def _short_option(option: str, takes: frozenset[str]) -> tuple[str, str | None]:
    """(the option, the value glued to it) of one word of short options, as getopt takes it: the
    first letter that takes a value has the rest of the word. Only flags stand before it, letters or
    `0` (`-arm64e` is no bundle)."""
    for at in range(1, len(option)):
        if f"-{option[at]}" in takes:
            return f"-{option[at]}", option[at + 1:] or None
        if not (option[at].isalpha() or option[at] == "0"):
            break
    return option, None


def runner_option(name: str, word: str) -> tuple[str, str | None]:
    """(the option, the value glued to it) of one option word of a program that runs other words:
    `--user=root`, `-uroot`, and a bundle that ends in the option taking the value (`-Eu root`)."""
    if word.startswith("--"):
        flag, equals, value = word.partition("=")
        return flag, value if equals else None
    takes = registry.words_of(name, "runs_rest", "options_with_value") | _line_options(name)
    return (word, None) if word in takes else _short_option(word, takes)


def program_of(words: list[Word]) -> tuple[list[Word], list[str], list[list[Word]]]:
    """_program_of, read once for words that are all plain text: nothing but the words and the program table decides
    the answer then, and the readers of a long line ask it of the same command over and over. Each caller gets lists
    of its own."""
    if any(type(word) is not str for word in words):       # a Word holds more than its letters
        return _program_of(words)
    program, lines, nested = _program_of_plain(tuple(words))
    return list(program), list(lines), [list(each) for each in nested]


@functools.lru_cache(maxsize=None)
def _program_of_plain(words: tuple[str, ...]) -> tuple[list[Word], list[str], list[list[Word]]]:
    return _program_of(list(words))


def _program_of(words: list[Word]) -> tuple[list[Word], list[str], list[list[Word]]]:
    """(the words from the program on, the command lines its words hand on to run, the commands
    they hand on as words): past keywords, assignments and the programs that run the next words.
    A compound command's header or end runs nothing; `eval`, `trap` and `env -S` hand on a command
    line, and `find -exec` the words up to its `;`. zsh runs what follows a test (`if [[ -f a ]] cmd`)
    and the group after an `always`: the test is a command handed on as words."""
    lines: list[str] = []
    tests: list[list[Word]] = []
    replace: str | None = None
    fed = False
    # zsh ends a group with a `}` no `;` stands before (`{ : } always { cmd`)
    for at in range(1, len(words) - 3):
        if words[at:at + 3] == ["}", "always", "{"]:
            tests.append(words[at + 3:])
    at = 0
    while at < len(words):
        word = words[at]
        if getattr(word, "found", False) and known_program(word[1:]):      # one with no row is judged as it is spelled
            word = Word(word[1:], expands=expands(word))
            words = [*words[:at], word, *words[at + 1:]]
        name = word[word.rfind("/") + 1:]      # os.path.basename, without its cost: read for every word of a command
        if word in LEADS or ASSIGNMENT.fullmatch(word) or ITEM_ASSIGNMENT.fullmatch(word):
            at += 1
        elif word == "[[" and "]]" in words[at:-1]:
            end = words.index("]]", at) + 1
            tests.append(words[at:end])
            at = end
        elif word == "}" and words[at + 1:at + 3] == ["always", "{"]:
            at += 3
        elif word == "function":
            at += 2   # `function f { ...; }`: the name, then what the function runs
        elif word == "coproc":
            at += 2 if at + 2 < len(words) and words[at + 2] == "{" else 1   # `coproc NAME { ...; }`
        elif name in _verb_runners() and (before := verb_words(words[at:])):
            at += before
        elif name in _subcommand_runners():
            before, handed = subcommand_words(words[at:])
            lines += handed
            if not before:
                break
            at += before
        elif name in _line_takers():
            handed = []
            for place in range(at + 1, len(words)):
                _past_options(name, words, place, handed)
            lines += dict.fromkeys(handed)
            break
        elif name in _runs_next():
            valued, positional = _runs_next()[name]
            handing = _line_options(name)
            takes = valued | handing
            at += 1
            while True:
                while at < len(words) and words[at].startswith("-") and words[at] != "-":
                    option = words[at]
                    at += 1
                    if option == "--":
                        break
                    flag, value = runner_option(name, option)
                    if flag in takes and value is None and at < len(words) and words[at] not in handing:
                        value = words[at]
                        at += 1
                    if flag in handing and value is not None:
                        lines.append(value)
                        # env hands the words after its string to what the string starts: `env -S bash -c 'x'`
                        if name == "env" and flag in env_split() and at < len(words):
                            import shlex   # loaded where it is used: most calls split no such string
                            try:
                                split = shlex.split(value)
                            except ValueError:
                                split = value.split()
                            tests.append([Word("env"), *map(Word, split), *words[at:]])
                    if name == "xargs":
                        replace = value if flag in xargs_replace() else "{}" if flag == "-i" else replace
                if name == "env" and at < len(words) and words[at] == "-":
                    at += 1   # `env - cmd`: the same as `env -i cmd`
                if not positional:
                    break
                at, positional = at + positional, 0
                # One that hands on a line takes its options after its own words too (`script f -c cmd`).
                if not (handing and at < len(words) and words[at].startswith("-") and words[at] != "-"):
                    break
            fed |= name == "xargs"
            # `env` takes every word with an `=` after its first letter as an assignment, a name the shell would
            # not (`env 'BASH_FUNC_f%%=() { :; }' cmd`): the program is the word after them.
            while name == "env" and at < len(words) and "=" in words[at][1:]:
                at += 1
            # A word filled in may come to assignments (`env $(cat .env) cmd`): what stands behind it is read as the
            # program too.
            behind = at
            while name == "env" and behind < len(words) and (expands(words[behind]) or replace and replace in words[behind]):
                behind += 1
            if at < behind < len(words):
                tests.append(words[behind:])
        else:
            break
    rest = words[at:]
    if not rest or rest[0] in HEADERS or rest[0] in ENDS:
        return [], lines, tests
    name = base_name(rest[0])
    if name in ("eval", "trap"):
        code = rest[1:] if name == "eval" else _trap_action(rest[1:])
        if code and not any(expands(w) for w in code):
            return ([] if name == "eval" else rest), [*lines, " ".join(code)], tests
        if name == "eval":
            lines = [*lines, *_read_around(code)]
        return rest, lines, tests
    if name in _joins():
        return _joined(name, rest)
    if fed:
        # xargs adds what it reads to the words, or writes it where its replace string stands.
        rest = [Word(w, expands=True) if replace and replace in w else w for w in rest]
        rest += [] if replace else [Word("", expands=True)]
    tests += _run_by_script(name, rest)
    lines += run_lines(name, rest, words[:at])
    return rest, lines, [*tests, *(command for _, command in option_runs(name, rest) if command)]


def _read_around(code: list[Word]) -> list[str]:
    """The lines to read of an `eval` some of whose words are only known as it runs: each run of the words that can
    be read, as a line of its own, since a word filled in may end a command before it (`eval "$C" 'ssh h …'`); and
    all of them as they stand, where the words filled in are only part of a command. Nothing where no word can be read."""
    runs, run = [], []
    for word in (*code, None):
        if word is not None and not expands(word):
            run.append(str(word))
        elif run:
            runs.append(" ".join(run))
            run = []
    return list(dict.fromkeys([*runs, " ".join(code)])) if runs else []


def known_program(name: str) -> bool:
    """Whether the program table has a row for a program of this name."""
    return registry.row(name) is not None


def _trap_action(args: list[Word]) -> list[Word]:
    """The command line `trap` sets (its first word after `--`), or none for `-p` / `-l` or a reset."""
    if args[:1] == ["--"]:
        args = args[1:]
    elif args[:1] and args[0].startswith("-") and args[0] != "-":
        return []
    return args[:1] if args and args[0] != "-" else []


def _joined(name: str, words: list[Word]) -> tuple[list[Word], list[str], list[list[Word]]]:
    """watch / parallel: the words after their options are joined into one command line for a
    shell, unless an option runs them as they are (`watch -x`). What parallel writes into a
    `{...}` (or its `-I` string) is only known when it runs."""
    valued, as_words, ends = _joins()[name]
    at, slot, direct = 1, None, False
    while at < len(words) and words[at].startswith("-") and words[at] not in ends:
        option = words[at]
        at += 1
        if option == "--":
            break
        direct |= option in as_words
        if option in valued and at < len(words):
            slot = words[at] if option == "-I" else slot
            at += 1
    end = next((i for i in range(at, len(words)) if words[i] in ends), len(words))
    command = words[at:end]
    if not command:
        return words, [], []
    if name == "parallel":
        marked = [Word(PARALLEL_SLOT.sub("${PARALLEL_ARGUMENT}", w) if not slot else w.replace(slot, "${PARALLEL_ARGUMENT}"))
                  for w in command]
        return words, [] if direct else [" ".join(marked)], []
    return words, [] if direct else [" ".join(command)], [command] if direct else []


def run_lines(name: str, words: list[Word], before: list[Word]) -> list[str]:
    """The command lines a program that stays itself hands to a shell by words of its own (`git rebase -x <line>`,
    `git -c core.editor=<line>`, `git config core.editor <line>`, `GIT_EDITOR=<line> git commit`), from the
    `runs_lines` entries of the program table. `before` are the words in front of the program. A line run in a folder the program's options name is
    written behind a `cd` to it."""
    entries = registry.entries(name, "runs_lines")
    if not entries:
        return []
    always = next((entry for entry in entries if "subcommands" not in entry), {})
    idle = {"", *always.get("idle", ())}
    lines = [value for variable, _, value in (word.partition("=") for word in before)
             if variable in always.get("variables", ())]
    whole: list[str] = []               # lines that carry the call's own options, and so run where it stands
    folders, settings, own = [], [], []
    at = 1
    while at < len(words) and words[at].startswith("-"):
        start = at
        flag, equals, value = words[at].partition("=")
        option = always.get("setting_option")
        if option and flag.startswith(option) and len(flag) > len(option) and not flag.startswith("--"):
            flag, value = option, words[at][len(option):]
        elif flag in always.get("options_with_value", ()) and not equals:
            at += 1
            value = words[at] if at < len(words) else ""
        at += 1
        if flag in always.get("folder_options", ()) and value:
            folders.append(value)
        if flag == option:
            settings.append((value, words[start:at]))
        else:
            own += words[start:at]
    sub, rest = (words[at], words[at + 1:]) if at < len(words) else ("", [])
    for setting, _ in settings:
        key, _, value = setting.partition("=")
        named = bool(sub) and key.lower() == f"{always.get('alias_setting')}{sub}".lower()
        if (line := git_program_settings.line_of(always, key, value)) is not None:
            # The words after an alias the call runs are added to its line.
            bang = named and value.startswith("!")
            lines.append(f"{line} {shlex.join(rest)}".rstrip() if bang else line)
        elif named:
            # A plain alias is a subcommand of the program, which keeps the call's other options and settings.
            kept = [word for other, spelled in settings if other != setting for word in spelled]
            whole.append(f"{shlex.join([words[0], *own, *kept])} {value} {shlex.join(rest)}".rstrip())
    # A setting the call writes runs its line when git comes to it: the line is judged as this call's own.
    if sub and sub == always.get("setting_subcommand"):
        tables = (registry.words_of(name, "writes", key, subcommand=sub)
                  for key in ("read_words", "write_words", "options_with_value"))
        if written := git_program_settings.written_by_config(rest, *tables):
            if (line := git_program_settings.line_of(always, *written)) is not None:
                lines.append(line)
    for entry in entries:
        if sub in entry.get("subcommands", ()):
            lines += _entry_lines(entry, rest)
    moves = "".join(f"cd {shlex.quote(folder)}\n" for folder in folders)
    return [moves + line for line in lines if line not in idle] + whole


def _entry_lines(entry: dict, words: list[Word]) -> list[str]:
    """The lines one `runs_lines` entry finds in the words after its subcommand."""
    at = 0
    if verb := entry.get("verb"):
        while at < len(words) and words[at].startswith("-"):
            at += 1
        if words[at:at + 1] != [verb]:
            return []
        at += 1
        while at < len(words) and words[at].startswith("-"):
            at += 1
        command = words[at:]
        if len(command) < 2:
            return list(command)
        return [shlex.join(command) if entry["words"] == "argv" else " ".join(command)]
    options = entry["options"]
    letters = {option[1] for option in options if len(option) == 2}
    lines: list[str] = []
    while at < len(words) and words[at] != "--":
        word, value = words[at], None
        if word.startswith("--"):
            flag, equals, glued = word.partition("=")
            if len(flag) > 3 and any(option.startswith(flag) for option in options):
                value = glued if equals else None
                if not equals and not entry.get("glued_only") and at + 1 < len(words):
                    at += 1
                    value = words[at]
        elif word.startswith("-"):
            for place, letter in enumerate(word[1:], 1):
                if letter in letters:
                    value = word[place + 1:]
                    if not value and not entry.get("glued_only") and at + 1 < len(words):
                        at += 1
                        value = words[at]
                    break
                if letter in entry.get("valued_letters", ""):
                    break
        if value:
            lines.append(value)
        at += 1
    return lines


def option_runs(name: str, words: list[Word]) -> list[tuple[int, list[Word]]]:
    """(where the option stands, the words it runs) for each command a program runs by an option of its
    own (`find -exec ... ;`, `fd -x ...`): a word that holds a found path is only known when it runs,
    and every such mark is written `{}`, as find writes it."""
    runs = registry.words_of(name, "runs_rest", "option")
    if not runs:
        return []
    ends = registry.words_of(name, "runs_rest", "ends")
    placeholder = registry.regex(name, "runs_rest", "placeholder")
    appends = name in registry.names_with("runs_rest", appends_found=True)
    bundled = name in registry.names_with("runs_rest", bundled=True)
    out: list[tuple[int, list[Word]]] = []
    at = 1
    while at < len(words):
        flag, glued = words[at], None
        if bundled and flag.startswith("--"):
            flag, equals, value = flag.partition("=")
            glued = value if equals else None
        elif bundled and flag.startswith("-"):
            flag, glued = _short_option(flag, runs | registry.words_of(name, "walks", "options_with_value"))
        if flag in runs:
            end = at + 1
            while end < len(words) and words[end] not in ends:
                end += 1
            command = [*([Word(glued)] if glued else []), *words[at + 1:end]]
            marked = [Word(placeholder.sub("{}", w), expands=True) if placeholder.search(w) else w for w in command]
            if appends and command and not any(placeholder.search(w) for w in command):
                marked.append(Word("{}", expands=True))     # it adds the found path to the words
            out.append((at, marked))
            at = end
        at += 1
    return out


if __name__ == "__main__":
    # A command line on the first argument: one line per simple command, its words and its input.
    import json
    for command in simple_commands(sys.argv[1]):
        print(json.dumps({"words": list(command.words), "expands": [w.expands for w in command.words],
                          "globs": [w.globs for w in command.words], "stdin": command.stdin,
                          "in_substitution": command.in_substitution}, ensure_ascii=False))
