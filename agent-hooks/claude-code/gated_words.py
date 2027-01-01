"""A command line with something put ahead of each `ssh`, `scp`, `sftp` and `rsync` it runs, at the very place each is typed.

What such a program is handed is often known only as the line runs (`ssh h "ls $T"`). The guard then puts its gate
(send_gate.py) ahead of the program, so that the gate is handed the words as the shell has filled them in and judges
those. Called by outgoing.py, which asks whether every send it cannot tell can be put behind the gate, and by
area-guard.py, which writes the line that runs. Only the text of the line is read here.

The gate has to be what the shell runs, so a line is given back only where that is certain from its words: the
program is typed plainly, the words ahead of it are the shell's own or of programs that start the next word on this
machine as this user (STARTS_HERE), and the line reads as it did but for the words put in. A program named in a
line inside a quoted word (`bash -c '...'`, `eval`) is not reached: its send stays as it is judged without the gate.

A script in a file is not rewritten. The gate is put ahead of the `bash` that runs it (`scripts`), and gives that bash
functions of the programs' names; `called` asks whether each program of the script's text is one a function takes the
place of: it is the first word of its command, and the text does nothing to a function of its name. Where the script a
bash runs is only known as the line runs, the reading of the call says so (`want`), for outgoing.py to put the gate
there whatever it could read.

A program fed by a pipe that may not leave its text as it was, or may never end, gets the gate only where the caller
asks for one that leaves the input alone (INPUT_UNREAD), and so judges the words alone.

The same goes for a `bash -c` and a pipe into a `bash` where the shell around fills what the line does not settle into
code that sends (`takes_gate`). Such code, and that of an `eval` or a script, is read once more with an unknown word in
each filled place (`marked`), as the shell that runs it gets a value there and not the variable's name.
"""

from __future__ import annotations

import contextlib
import contextvars
import functools
import os
import re
from collections.abc import Iterator
from typing import NamedTuple

import written_loops
from destination_words import known_values
from programs import registry
from shell_commands import (ASSIGNMENT, LEADS, NESTED, PIPES, RUNTIME, VARIABLE, Word, _commands, _tokens, expands,
                            filled_parts, globs, program_of, simple_commands)
from later import later_pattern

GATED = frozenset({"ssh", "scp", "sftp", "rsync"})
SCRIPT_SHELL = "bash"
#: The options of a bash that runs a script which leave it reading the file the gate gives it (`--posix`, `-p` do not).
#: With `n` it runs nothing of the script.
PLAIN_OPTION = re.compile(r"-[enuvx]+")
SET_OPTIONS = frozenset({"errexit", "nounset", "pipefail", "xtrace", "verbose"})
#: The options of a bash that runs the string handed to it (`-c`, `-ec`).
STRING_OPTION = re.compile(r"-[enuvx]*c[enuvx]*")
#: How a word the reading cannot tell is spelled (outgoing.handed_forms, `marked`), and where `marked` starts counting:
#: past the `$1`, `$2` ... handed_forms writes.
UNTOLD_WORD = "untold_word_"
MARKS_FROM = 100
#: The word that tells the gate, ahead of a program's name, to leave its standard input alone (send_gate.py).
INPUT_UNREAD = "--input-unread"
_NAMES = "|".join(sorted(GATED))
#: What takes a function of a gated program's name away, or puts another in its place.
UNDOES_FUNCTIONS = later_pattern(rf"\b(?:unset|alias|function|declare|typeset|enable)\b[^\n;&|]*(?:\b(?:{_NAMES})\b|[$`])"
                              rf"|(?<![\w./-])(?:{_NAMES})\s*\(\s*\)|\bset\s+-o\s+posix\b")
#: The programs that start the word after their own as this user, on this machine.
STARTS_HERE = frozenset({"caffeinate", "command", "env", "exec", "find", "gtimeout", "nice", "nohup", "stdbuf", "time",
                         "timeout", "xargs"})
#: The programs whose output holds the text they read as it stands: what one of them pipes into a send can be scanned.
KEEPS_TEXT = frozenset({"awk", "cat", "column", "comm", "cut", "date", "diff", "echo", "find", "git", "grep", "head", "jq",
                        "join", "ls", "paste", "printf", "rg", "sed", "seq", "sort", "tail", "tr", "uniq", "wc"})
#: Commands that set no variable of the shell that runs them, whatever words they are handed: programs of their own,
#: and of the shell's only `cd` and `echo`. `printf -v` sets one. sftp is left out though it sets none: its commands
#: come on its input, which the words of a loop's rounds do not tell, so a loop with one in it asks for the gate.
SETS_NOTHING = GATED - {"sftp"} | KEEPS_TEXT - {"printf"} | {"basename", "cd", "dirname", "mkdir", "sleep", "true"}
LOOP_NAME = re.compile(r"\bfor\s+(\S+)")
#: A name the text of a line sets, wherever it does.
SET_NAME = re.compile(r"(?<![\w$.-])([A-Za-z_]\w*)\+?=")
#: Every word bash or zsh takes as its own: `compgen -b` and `compgen -k` of bash, `${(k)builtins}` and `$reswords` of
#: zsh. A program of another name is run apart and sets nothing of the shell's; one of these may, but for those below.
SHELL_OWN = frozenset("""
! - . : [ [[ ]] alias autoload bg bind bindkey break builtin bye caller case cd chdir command compadd comparguments
compcall compctl compdescribe compfiles compgen compgroups complete compopt compquote compset comptags comptry
compvalues continue coproc declare dirs disable disown do done echo echotc echoti elif else emulate enable end esac
eval exec exit export false fc fg fi float for foreach function functions getln getopts hash help history if in integer
jobs kill let limit local log logout mapfile nocorrect noglob popd print printf private pushd pushln pwd r read
readarray readonly rehash repeat return sched select set setopt shift shopt source suspend test then time times trap
true ttyctl type typeset ulimit umask unalias unfunction unhash unlimit unset unsetopt until vared wait whence where
which while zcompile zformat zle zmodload zparseopts zregexparse zstyle { }
""".split())
#: Those of SHELL_OWN that set no variable a line names, whatever words they are handed. `printf`, `set` and `wait` do
#: with some words (_may_set).
LEAVES_VARIABLES = frozenset("""
! : [ { } break case cd chdir continue do done echo elif else end esac exit false fi for if in jobs kill pwd return
shift shopt test then time true type ulimit umask until while
""".split())
#: The names bash or zsh gives values of its own, so that what a line sets one to may not be what it holds, and what
#: the hook reads for one may not be what the run does (`$PWD` after a `cd`). Those the manuals list as set by the
#: shell (bash "Shell Variables", zshparam "PARAMETERS SET BY THE SHELL"), those a zsh match or its datetime module
#: sets, and those of the other listed names that do not read back what was put in (bash 5.3, zsh 5.9).
SHELL_SETS = frozenset("""
_ ARGC BASH BASHOPTS BASHPID BASH_ALIASES BASH_ARGC BASH_ARGV BASH_ARGV0 BASH_CMDS BASH_COMMAND BASH_EXECUTION_STRING
BASH_LINENO BASH_LOADABLES_PATH BASH_MONOSECONDS BASH_REMATCH BASH_SOURCE BASH_SUBSHELL BASH_TRAPSIG BASH_VERSINFO
BASH_VERSION COLUMNS COMP_CWORD COMP_KEY COMP_LINE COMP_POINT COMP_TYPE COMP_WORDBREAKS COMP_WORDS COPROC CPUTYPE
DIRSTACK EGID EPOCHREALTIME EPOCHSECONDS ERRNO EUID FUNCNAME FUNCNEST GID GROUPS HISTCHARS HISTCMD HISTSIZE HOST
HOSTNAME HOSTTYPE KEYBOARD_HACK KEYTIMEOUT LINENO LINES LISTMAX LOGNAME MACHTYPE MAILCHECK MAPFILE MATCH MBEGIN MEND
OLDPWD OPTARG OPTIND OSTYPE PIPESTATUS PPID PWD RANDOM READLINE_ARGUMENT READLINE_LINE READLINE_MARK READLINE_POINT
REPLY SAVEHIST SECONDS SHELLOPTS SHLVL SRANDOM TRY_BLOCK_ERROR TRY_BLOCK_INTERRUPT TTY TTYIDLE UID USERNAME VENDOR
ZLE_RPROMPT_INDENT ZSH_ARGZERO ZSH_EVAL_CONTEXT ZSH_EXECUTION_STRING ZSH_NAME ZSH_PATCHLEVEL ZSH_SCRIPT ZSH_SUBSHELL
ZSH_VERSION argv epochtime histchars match mbegin mend pipestatus reply signals status zsh_eval_context
zsh_scheduled_events
""".split())
#: What sets a variable in the grammar, with no word of the shell's own where a program stands: arithmetic, a default
#: that assigns, a redirection that names its descriptor (`{S}>x`), and the headers no command is read from.
SETS_BY_GRAMMAR = later_pattern(r"\(\(|\$\[|\$\{[A-Za-z_]\w*(?:\[[^\]]*\])?:?="
                             r"|(?<!\$)\{[A-Za-z_]\w*\}[<>]"
                             r"|(?:^|[;&|\n(){}]|\b(?:then|do|else)\b)\s*(?:function|select|coproc)\b")
#: `$HOME`, the one variable a value the line sets may be built from and still be what the line reads.
HOME_REFERENCE = re.compile(r"\$(?:HOME(?!\w)|\{HOME\})")
#: A name the shell gives no value of its own, as it does `_` and `PWD`.
PLAIN_NAME = re.compile(r"[a-z][a-z0-9_]*")
#: The programs that write a text in another form, in which no scan knows it again: a line that runs one is not left to
#: the gate. What the second set makes is read inside when it is sent as a file, so only its output is meant there.
HIDES_TEXT = frozenset({"age", "base32", "base64", "basenc", "gpg", "hexdump", "od", "openssl", "rev", "uuencode", "xxd"})
PACKS = frozenset({"bzip2", "compress", "cpio", "gzip", "iconv", "lz4", "pigz", "tar", "xz", "zip", "zstd"})


#: The word that tells the gate it was reached through a function put at the head of a line (send_gate.py).
CAUGHT = "--caught"
NAMES_GATED = re.compile(rf"(?<![\w.-])(?:{_NAMES})(?![\w.-])")
#: A sign that a shell runs text the line hands it: a shell named, or text read into the line's own.
_RUNS_SHELL = (r"(?<![\w.-])(?:bash|zsh|sh|dash|ksh|eval|source|alias)(?![\w.-])"
               r"|(?:^|[;&|(){}\n]|\b(?:then|do|else)\b)\s*\.\s")
#: A sign that the line hands its environment on.
_HANDS_ENVIRONMENT = (r"(?<![\w.-])export(?![\w.-])|(?<![\w.-])(?:declare|typeset)\s+-[A-Za-z]*x"
                      r"|(?<![\w.-])set\s+(?:-[A-Za-z]*a|-o\s+allexport)\b")
#: Code handed to another interpreter.
_INTERPRETS = r"(?<![\w.-])(?:python[\d.]*|perl|ruby|node)\s+(?:-\S+\s+)*-[A-Za-z]*[ce](?![\w-])"
#: A sign that a line hands code, or its environment, to another shell or program.
HANDS_ON_CODE = later_pattern("|".join((_RUNS_SHELL, _HANDS_ENVIRONMENT, _INTERPRETS)))
RUNS_SHELL = later_pattern(_RUNS_SHELL)
HANDS_ENVIRONMENT = later_pattern(_HANDS_ENVIRONMENT)
INTERPRETS = later_pattern(_INTERPRETS)
#: A stretch between quotes: what stands there is a word handed on, no command of the line.
QUOTED = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"")
#: A sign that something goes to another machine: `ssh` or `sftp`, or a word such as `host:path` of an `scp` or `rsync`.
REACHES_MACHINE = later_pattern(r"(?<![\w.-])(?:ssh|sftp)(?![\w.-])|(?<![\w.-])(?:scp|rsync)(?![\w.-])[^;&|\n]*?[\w}\]\"']:")


def catchable(line: str, split: tuple[str, list[tuple[str, str]]] | None = None) -> bool:
    """Whether a line the gate is not put into may still send from code it hands on: it names a program that sends,
    and a shell may run what it hands on, or something goes to a machine and the line hands its environment on, or
    hands code to another interpreter beside a sender typed in the line. Its shell, and every bash under it, then get
    the programs as functions of the gate. Where no bash is started and nothing goes to a machine, the functions
    would have nothing to see, and they reach no sender an interpreter starts by itself.

    `split` is the line without the bodies of its heredocs and each body with the program it feeds (area-guard's
    split_heredocs): the signs are then looked for where something may run them, not in a text only written down."""
    if not NAMES_GATED.search(line):
        return False
    if split is not None:
        shells = registry.names_with("code", shell_option="-c")
        # a body a shell reads runs; one another program reads may hand a sender it names on to a shell
        line = "\n".join([split[0], *(body for program, body in split[1] if program in shells
                                      or program not in ("cat", "tee") and NAMES_GATED.search(body))])
    if RUNS_SHELL.search(line):
        return True
    handed = HANDS_ENVIRONMENT.search(line) or INTERPRETS.search(line) and NAMES_GATED.search(QUOTED.sub("", line))
    return bool(handed and REACHES_MACHINE.search(line))


class _Unplaced(Exception):
    """A gated program stands where nothing can be put ahead of it for certain."""


_wanted: contextvars.ContextVar[list[bool] | None] = contextvars.ContextVar("gate_wanted", default=None)


@contextlib.contextmanager
def noting() -> Iterator[list[bool]]:
    """Collect what `want` is told while a call is read; the list stays empty where nothing asks for the gate."""
    wanted: list[bool] = []
    token = _wanted.set(wanted)
    try:
        yield wanted
    finally:
        _wanted.reset(token)


def want() -> None:
    """Ask for the gate ahead of each bash that runs a script: what one of them runs is only known as the line runs."""
    if (wanted := _wanted.get()) is not None:
        wanted.append(True)


def placed(line: str, ahead: tuple[str, ...], *, scripts: bool = False, called: bool = False,
           unread: tuple[str, ...] = ()) -> str | None:
    """The line with the words `ahead` before each gated program that is handed something, and with `scripts` before
    each bash that runs a script in a file; None where it runs none, or one of them cannot be placed. The words are
    put in as they are: they hold nothing a shell reads. `called` takes only programs a function takes the place of.
    With `unread`, a gated program fed what is not scanned is placed too, with those words behind `ahead`."""
    if called and UNDOES_FUNCTIONS.search(line):
        return None
    try:
        if hides_text(line):
            return None
        starts = sorted(set(_starts(line, 0, 0, scripts, called, bool(unread))))
        if not starts:
            return None
        put, left_alone = " ".join(ahead) + " ", " ".join((*ahead, *unread)) + " "
        out, done = [], 0
        for start, input_unread in starts:
            out += [line[done:start], left_alone if input_unread else put]
            done = start
        text = "".join(out) + line[done:]
        # the line may say the words itself (`true`), so they are left out of both readings
        return text if _read(text.replace(left_alone, put), ahead) == _read(line, ahead) else None
    except (_Unplaced, ValueError):
        return None


def hides_text(line: str) -> bool:
    """Whether a command of the line writes a text in a form no scan knows it in."""
    for command in simple_commands(line):
        program = os.path.basename(command.words[0]) if command.words else ""
        if program in HIDES_TEXT or program in PACKS and command.in_substitution:
            return True
    return False


def _fed_as_it_is(tokens: list[tuple], commands: list[tuple], at: int) -> bool:
    """Whether what a pipe feeds the command at `at` is text the programs before it leave as it was, and that ends."""
    while commands[at][1] == ("unknown", "a pipe"):
        at -= 1
        program = program_of(commands[at][0])[0] if at >= 0 else []
        if not program or os.path.basename(program[0]) not in KEEPS_TEXT:
            return False
        if os.path.basename(program[0]) == "tail" and any(re.fullmatch(r"-\w*[fF]\w*|--follow.*", word) for word in program[1:]):
            return False
    # behind a `)` the commands of the group are not told apart from the one that feeds the pipe
    return not any(token[:2] == ("control", ")") and after[0] == "control" and after[1] in PIPES
                   for token, after in zip(tokens, tokens[1:]))


def filled_in(line: str) -> bool:
    """Whether a gated program the line runs is handed a word the shell fills in. What the text of the line says such a
    word is may not be what the shell makes of it (`N=T; read -r $N`), so the gate is asked for it all the same. A loop
    over words written out is told by its text where nothing in the line could set its name: each round would wait for
    the gate, and the text of every round is judged already."""
    try:
        return _handed_a_variable(line) and not _told_by_its_loops(line)
    except ValueError:
        return True


def handed(line: str, depth: int = 0) -> list[str]:
    """Every word a gated program the line runs is handed, the machine's name among them; those in the code of a bash
    the gate goes ahead of too."""
    try:
        commands = list(simple_commands(line))
        found = [str(word) for command in commands for run in _runs(command.words, 0)
                 if os.path.basename(run[0]) in GATED for word in run[1:]]
        for place, command in enumerate(commands):
            for run in _runs(command.words, 0):
                piped = piped_words(commands, place)
                if depth < NESTED and takes_gate(run, command.stdin, piped, line) and (code := code_at(run)).held != "file":
                    for word in run[code.at:] if code.held == "string" else piped:
                        found += handed(str(word), depth + 1)
        return found
    except ValueError:
        return []


def _handed_a_variable(line: str) -> bool:
    return any(os.path.basename(run[0]) in GATED and any(map(expands, run[1:]))
               for command in simple_commands(line) for run in _runs(command.words, 0))


def _told_by_its_loops(line: str) -> bool:
    rounds = written_loops.opened(line)
    return rounds != line and all(map(PLAIN_NAME.fullmatch, LOOP_NAME.findall(line))) and not _handed_a_variable(rounds) \
        and all(os.path.basename(run[0]) in SETS_NOTHING
                for command in simple_commands(rounds) for run in _runs(command.words, 0))


def told(name: Word, line: str, *, inherited: bool = False) -> bool:
    """Whether the shell is sure to hold for a filled word what the line says: nothing of the line can set a variable
    behind its text (`_held`), no variable of the word is one the shell sets itself (SHELL_SETS), and each is set to a
    literal ahead of every command and nowhere otherwise, or not set by the line at all, which counts for HOME and, with
    `inherited`, for any."""
    if not name.expands or name.globs or RUNTIME.search(VARIABLE.sub("", name)) or (held := _held(line)) is None:
        return False
    ahead, values, somewhere = held
    for found in VARIABLE.finditer(name):
        variable = found[1] or found[2]
        if variable in SHELL_SETS or _counted(variable, line):
            return False
        if variable in somewhere:
            if variable not in ahead or variable not in values:
                return False
        elif not (inherited or variable == "HOME"):
            return False
    return True


@functools.lru_cache(maxsize=64)
def _held(line: str) -> tuple[set[str], dict[str, str], set[str]] | None:
    """For `told`, read once for a line: the names it sets ahead of everything, the values it leaves in no doubt, and
    every name it sets anywhere. None where a command or the grammar of it can set a variable whose name it need not
    show (`read`, `eval`, `source`, a function, a program the shell fills in), where it changes how words are cut
    (`IFS`), or where it cannot be read."""
    somewhere = {*SET_NAME.findall(line), *LOOP_NAME.findall(line)}
    if "IFS" in somewhere or SETS_BY_GRAMMAR.search(line):
        return None
    try:
        if _defines_function(line) \
                or any(_may_set(run) for command in simple_commands(line) for run in _runs(command.words, 0)):
            return None
        return _set_ahead(line), known_values(line), somewhere
    except ValueError:
        return None


def _may_set(run: list[Word]) -> bool:
    """Whether a command may set a variable of the shell that runs the line: a program the shell fills in may be any,
    and a word of the shell's own may but for those that are known not to."""
    if run[0].expands or run[0].globs:
        return True
    name, words = os.path.basename(run[0]), run[1:]
    if name == "printf":        # `-v name`, or a first word that may be `-v`
        return any(word.startswith("-v") for word in words) or any(word.expands for word in words[:1])
    if name == "set":           # zsh's `set -A name`
        return any(word.expands or re.match(r"[-+]\w*A", word) for word in words)
    if name == "wait":          # `-p name`
        return any(word.expands or word.startswith("-") for word in words)
    return name in SHELL_OWN and name not in LEAVES_VARIABLES


def _defines_function(line: str) -> bool:
    """Whether the line, or a line inside it, defines a function (`name ()`). Raises ValueError as _tokens does."""
    tokens = _tokens(line)
    return any(word[0] == "word" and opens[:2] == ("control", "(") and closes[:2] == ("control", ")")
               for word, opens, closes in zip(tokens, tokens[1:], tokens[2:])) \
        or any(token[0] == "inner" and _defines_function(token[1]) for token in tokens)


def _counted(variable: str, line: str) -> bool:
    """Whether the line writes the name as arithmetic writes one where no command shows it (an array's index, the
    offset of a `${x:...}`): `S++`, `--S`, `S-=1`. `S=` and `S+=` are assignments, which `known_values` counts."""
    return bool(re.search(rf"(?<![\w$.-]){variable}\s*(?:\+\+|--|(?:[-*/%&|^]|<<|>>)=)"
                          rf"|[\[(:]\s*(?:\+\+|--)\s*{variable}\b", line))


def _set_ahead(line: str) -> set[str]:
    """The names the line sets before it runs anything, each by a command that is assignments alone in this shell, to
    a value the shell takes as the line writes it (`$HOME` in it too)."""
    names: set[str] = set()
    words: list[Word] = []
    for token in [*_tokens(line), ("break",)]:
        if token[0] == "word":
            words.append(token[1])
        elif token[0] != "inner":
            end = token[1] if token[0] == "control" else ";" if token[0] == "break" else ""
            if words:
                if end not in (";", "&&") or not all(map(ASSIGNMENT.fullmatch, words)):
                    break
                names |= {word.partition("=")[0] for word in words
                          if not (word.expands and RUNTIME.search(HOME_REFERENCE.sub("", word)))}
            if end != ";":
                break
            words = []
    return names


class Code(NamedTuple):
    """What a bash runs: where its file's name or its string stands in the words (their end for its input), and which
    of the three it is."""

    at: int
    held: str           # "file", "string" (`-c`), "input" (its standard input)


def runs_script(words: list[str]) -> bool:
    """Whether a command is a bash that runs code the gate can stand ahead of, and that reads what BASH_ENV names."""
    return code_at(words) is not None


def code_at(words: list[str]) -> Code | None:
    """What a bash runs, by its words; None for any other command, a `<( )` included, which is no file and is not there
    to read ahead of the run. A variable may stand in a file's name (`bash "$D/run.sh"`): the gate is handed what it
    came to, asks this again of those words, and has the guard read the file that is there."""
    if words[:1] != [SCRIPT_SHELL]:
        return None
    at, string = 1, False
    while at < len(words) and words[at].startswith("-"):
        if words[at] == "-o" and words[at + 1:at + 2] and words[at + 1] in SET_OPTIONS:
            at += 2
        elif PLAIN_OPTION.fullmatch(words[at]):
            at += 1
        elif STRING_OPTION.fullmatch(words[at]):
            at, string = at + 1, True
        else:
            return None
    if at >= len(words):
        return None if string else Code(at, "input")
    if string:
        return Code(at, "string")
    name = words[at]
    return Code(at, "file") if name and not name.startswith(("+", "<(")) and not globs(name) else None


def piped_words(commands: list, at: int) -> list[Word]:
    """The words of the commands whose output is piped into the command at `at` (each a pair of words and input)."""
    words: list[Word] = []
    while at > 0 and commands[at][1] == ("unknown", "a pipe"):
        at -= 1
        words += commands[at][0]
    return words


def takes_gate(words: list[Word], stdin, piped: list[Word], line: str) -> bool:
    """Whether the gate goes ahead of this command: a bash that runs a script file; one whose `-c` string, or what is
    piped into it, names a program that sends and is filled in by the shell around it with what the line does not
    settle -- the sends of that code are then judged as the run makes them."""
    code = code_at(words)
    if code is None:
        return False
    if code.held == "file":
        return True
    # of a pipe, only the texts the line holds: what another program prints into a bash is not scanned before it runs
    if code.held == "input" and not {"echo", "printf"} & {os.path.basename(word) for word in piped}:
        return False
    held = words[code.at:] if code.held == "string" else piped
    return any(_holds_sender(word) for word in held) \
        and any(word.expands and not told(word, line) for word in held if isinstance(word, Word))


@functools.cache
def _senders() -> re.Pattern:
    names = registry.names_with("sends") - {"git", "gh"} | GATED
    return re.compile(rf"(?<![\w-])(?:{'|'.join(map(re.escape, sorted(names)))})(?![\w-])")


def _holds_sender(text: str) -> bool:
    return bool(_senders().search(text))


@functools.cache
def _hands_code_on() -> frozenset[str]:
    """The programs whose words may come to be run as code: what an `eval` or a shell's `-c` runs, and what is printed
    into a pipe or a file that a shell reads."""
    return frozenset({"eval", "echo", "printf"}) | registry.names_with("code", shell_option="-c")


def marked(line: str, *, behind_gate: bool = False) -> str | None:
    """The line with an unknown word (UNTOLD_WORD) in the place of each part the shell fills into a word that may come
    to be run as code and names a program that sends, so that the code is read as the shell that runs it gets it:
    `bash -c "ssh h 'echo $T'"` hands that shell what `T` holds, not the name `$T`. A part whose variables the line
    settles (`told`) stays as written. None where there is no such part. `behind_gate` leaves the words of a bash the
    gate goes ahead of, and what is piped into it: the gate judges those as they come out."""
    if "$" not in line and "`" not in line or not _holds_sender(line):
        return None
    try:
        spots = sorted(_filled_code(line, line, 0, 0, behind_gate))
    except ValueError:
        return None
    out, done = [], 0
    for count, (start, end) in enumerate(spots):
        if start >= done:       # one inside another went with the outer one
            out += [line[done:start], f"{UNTOLD_WORD}{MARKS_FROM + count}"]
            done = end
    return "".join(out) + line[done:] if done else None


def _filled_code(whole: str, line: str, base: int, depth: int, behind_gate: bool) -> list[tuple[int, int]]:
    """For `marked`: where the filled parts of the code words stand in `line`, counted from `base`, those of the lines
    inside it too."""
    if depth > NESTED:
        return []
    places: list[tuple[int, int]] = []
    tokens = _tokens(line, places=places)
    at_word = {id(token[1]): at for at, token in enumerate(tokens) if token[0] == "word"}
    commands = _commands(tokens)
    gated: set[int] = set()
    for place, (words, stdin, *_) in enumerate(commands if behind_gate else []):
        piped = piped_words(commands, place)
        for run in _runs(words, 0):
            if takes_gate(run, stdin, piped, whole):
                gated |= {id(word) for word in [*run, *(piped if code_at(run).held == "input" else [])]}
    found = []
    for words, *_ in commands:
        names = [os.path.basename(word) for word in words]
        first = next((at for at, name in enumerate(names) if name in _hands_code_on()), None)
        if first is None or GATED & set(names[:first]) or not any(map(_holds_sender, words[first + 1:])):
            continue
        for word in words[first + 1:]:
            at = at_word.get(id(word))
            if at is None or not word.expands or id(word) in gated:
                continue
            start, end = places[at]
            found += [(base + start + begin, base + start + stop) for begin, stop in filled_parts(line[start:end])
                      if not told(Word(line[start + begin:start + stop], expands=True), whole)]
    for token, (start, end) in zip(tokens, places):
        if token[0] == "inner" and line[start:end].count(token[1]) == 1:
            at = base + start + line[start:end].index(token[1])
            found += _filled_code(whole, token[1], at, depth + 1, behind_gate)
    return found


def _starts(line: str, base: int, depth: int, scripts: bool, called: bool, unread: bool) -> list[tuple[int, bool]]:
    """Where each gated program of the line begins, counted from `base`, those of the lines inside it too, each with
    whether its input is to be left alone (only with `unread`)."""
    if depth > NESTED:
        return []
    places: list[tuple[int, int]] = []
    tokens = _tokens(line, places=places)
    at_word = {id(token[1]): at for at, token in enumerate(tokens) if token[0] == "word"}
    found = []
    commands = _commands(tokens)
    for place, (words, stdin, *_) in enumerate(commands):
        for run in _runs(words, 0):
            if not (os.path.basename(run[0]) in GATED and len(run) > 1
                    or scripts and takes_gate(run, stdin, piped_words(commands, place), line)):
                continue        # `case $x in ssh)` reads as the word alone: nothing is handed to it
            fed_unscanned = stdin == ("unknown", "a pipe") and not _fed_as_it_is(tokens, commands, place)
            if "]]" in run or fed_unscanned and not (unread and os.path.basename(run[0]) in GATED):
                raise _Unplaced        # it is a word of a test (`[[ $a || ssh == b ]]`), or fed what is not scanned
            at = at_word.get(id(run[0]))
            if at is None or line[slice(*places[at])] not in GATED | {SCRIPT_SHELL} or _is_listed(tokens, at) \
                    or not (_is_first(words, run[0]) if called else _starts_here(words, run[0])):
                raise _Unplaced
            found.append((base + places[at][0], fed_unscanned))
    for token, (start, end) in zip(tokens, places):
        if token[0] != "inner":
            continue
        if line[start:end].count(token[1]) == 1:
            found += _starts(token[1], base + start + line[start:end].index(token[1]), depth + 1, scripts, called, unread)
        elif _starts(token[1], 0, depth + 1, scripts, called, unread):
            raise _Unplaced
    return found


def _runs(words: list[Word], depth: int) -> list[list[Word]]:
    """The commands these words run, those a program among them runs from its own words too (`find -exec`)."""
    program, _, nested = program_of(words)
    inside = [run for each in (nested if depth < NESTED else []) for run in _runs(each, depth + 1)]
    return [*inside, *([program] if program else [])]


def _is_listed(tokens: list[tuple], at: int) -> bool:
    """Whether the word is the first of an array's list (`A=(ssh h)`) or the name of a function (`ssh () {`)."""
    follows = tokens[at + 1] if at + 1 < len(tokens) else ("break",)
    first = at
    while first and tokens[first - 1][0] in ("word", "inner"):
        first -= 1
    listed = first > 1 and tokens[first - 1][:2] == ("control", "(") and tokens[first - 2][0] == "word" \
        and tokens[first - 2][1].endswith("=")
    return listed or follows[:2] == ("control", "(")


def _before(words: list[Word], program: Word) -> list[Word]:
    return words[:next((at for at, word in enumerate(words) if word is program), len(words))]


def _is_first(words: list[Word], program: Word) -> bool:
    """Whether the shell itself looks `program` up: nothing but its grammar and assignments stand before it."""
    return all(word in LEADS or word == "time" or ASSIGNMENT.fullmatch(word) for word in _before(words, program))


def _starts_here(words: list[Word], program: Word) -> bool:
    """Whether each program that hands on the words up to `program` starts it here, as this user."""
    before = map(os.path.basename, _before(words, program))
    runners = registry.names_with("runs_rest", form=None) | registry.names_with("code")
    return not (runners & set(before)) - STARTS_HERE


def _read(line: str, ahead: tuple[str, ...]) -> list[tuple]:
    """The line's tokens in a form two readings are compared in, without the words `ahead` wherever they stand."""
    put = " ".join(ahead) + " " if ahead else ""
    out: list[tuple] = []

    def text_of(word: Word | None) -> tuple:
        text = str(word or "")
        return text.replace(put, "") if put else text, getattr(word, "expands", None), getattr(word, "globs", None)

    for token in _tokens(line):
        if token[0] == "word":
            out.append(("word", *text_of(token[1])))
        elif token[0] == "heredoc":
            out.append(("heredoc", *text_of(token[1][0])))
        elif token[0] == "inner":
            out.append(("inner", tuple(_read(token[1], ahead))))
        else:
            out.append(token)
        if ahead and tuple(each[1] for each in out[-len(ahead):] if each[0] == "word") == ahead:
            del out[-len(ahead):]
    return out
