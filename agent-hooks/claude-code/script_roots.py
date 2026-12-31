"""The folders a `$(…)` gives a variable of a shell text, where they can be told: a new temporary folder
(`$(mktemp -d …)`), and a folder taken from the place of the script being read (`$(cd "$(dirname "$0")/.." && pwd)`,
the same by `${BASH_SOURCE[0]}`). Asked by area-guard.py as it reads what a command line or a script writes, so that
a path under such a folder is judged there and not under the folder the command stands in.

A name is given a root only where every assignment of it in the text is one of those forms or spells a path under a
name that is: a name set any other way, one `read` or a `for` fills, and any name of a text that runs `eval`, makes a
name reference, redefines a program of the forms or moves where they are found, is read as before. What follows the
root may stay unread (`$ROOT/${p%/}`): the path is then somewhere under the root. Which folders may be taken for a
root is the caller's to say. Nothing here judges a boundary.

A `cd` into a root is followed only where it is sure to move this shell (`enters`): a `cd` that fails leaves the shell
where it was, and what follows writes there. That is told from where each command stands in the text as written
(shell_outline), and everything not shown to be so counts as not."""

from __future__ import annotations

import functools
import os
import re
from collections.abc import Callable, Sequence
from typing import NamedTuple

from calls.shell_assignments import DECLARING, SOURCING, steps
from fresh_folders import FRESH_FOLDER_NAME
from shell_commands import ASSIGNMENT, _tokens

#: What stands for the script's own path in the forms.
_SELF = r"(?:\$0(?!\d)|\$\{0\}|\$\{BASH_SOURCE(?:\[0\])?\}|\$BASH_SOURCE(?!\w))"
#: `$(dirname "$0")`.
_OWN_FOLDER = rf'\$\(\s*dirname\s+(?:--\s+)?"?{_SELF}"?\s*\)'
#: `$(cd <folder> && pwd)`, the folder spelled out or taken from the script's own.
FOLDER = re.compile(
    rf'\$\(\s*cd\s+(?P<physical>-P\s+)?(?:--\s+)?'
    rf'(?:"(?P<quoted>(?:{_OWN_FOLDER}|[^"$`\\])*)"|(?P<bare>(?:{_OWN_FOLDER}|[^\s"\'$`();&|<>\\*?\[{{])+))'
    rf'(?:\s*>\s*/dev/null(?:\s+2>&1)?)?\s*(?:&&|;)\s*pwd(?:\s+-P)?\s*\)')
#: An assignment whose value is that form, quoted or not.
ASSIGNED_FOLDER = re.compile(rf'(?<![\w$.-])(?P<name>[A-Za-z_]\w*=)(?P<quote>"?)(?P<form>{FOLDER.pattern})(?P=quote)')
#: `$(mktemp …)`, and what is spelled after it.
MKTEMP = re.compile(
    r"""(?P<made>\$\(\s*mktemp(?:\s+(?:"[^"`$\\]*"|[^\s()`$;&|<>"'\\]+))*\s*\)|`\s*mktemp(?:\s+[^\s()`$;&|<>"'\\]+)*\s*`)"""
    r"""(?P<rest>(?:/[\w.+@-]+)*/?)""")
#: A path under a name: the name, then nothing or a `/`.
UNDER_NAME = re.compile(r"\$(?:([A-Za-z_]\w*)|\{([A-Za-z_]\w*)\})(?=/|$)")
#: The programs the forms are made of, and those a move into a root is told by.
_FORM_PROGRAMS = r"(?:mktemp|cd|pwd|dirname|mkdir|set|exit|trap)"
#: What makes a form run something else, or sets a name the text does not show.
REDEFINED = re.compile(
    rf"\b{_FORM_PROGRAMS}\s*\(\s*\)|\bfunction\s+{_FORM_PROGRAMS}\b|\balias\s+{_FORM_PROGRAMS}="
    r"|(?<![\w$])(?:PATH|TMPDIR|BASH_ARGV0|CDPATH)\+?=|\beval\b|\benable\b|\b(?:declare|local|typeset)[ \t]+-[A-Za-z]*n")
#: What is spelled after a use of a name, up to the end of its word.
_TAIL = r"((?:\$\{[^}]*\}|[^\s;|&<>()`])*)"
#: A `$(cd … && pwd)` whatever names its folder: `cd` and `pwd` alone, so a `..` in it is worked out by the shell.
WORKED_OUT = re.compile(r"\$\(\s*cd\s(?:[^;&|\n]|>&)*?(?:&&|;)\s*pwd(?:\s+-P)?\s*\)")
#: What turns off ending at the first command that fails, wherever the text spells it.
GOES_ON = re.compile(r"\bset[ \t]+(?:[^\n;|&]*[ \t])?(?:\+[A-Za-z]*e|\+o[ \t]+errexit|[\"']?\$)|\bshopt\b[^\n;]*\berrexit\b")
#: The programs that take no folder away, so that a folder there before them is there after them. A function the text
#: defines is one too: what it runs stands in the text and is looked at there.
KEEPS_FOLDERS = frozenset({
    ":", "[", "[[", "basename", "cat", "cd", "cp", "date", "declare", "dirname", "echo", "exit", "export", "false",
    "grep", "head", "local", "ls", "mkdir", "mktemp", "popd", "printf", "pushd", "pwd", "read", "readonly", "return",
    "set", "shift", "test", "true", "typeset", "wc", "}", "]]"})
#: The `git` subcommands among them.
GIT_KEEPS = frozenset({"clone", "config", "init"})
#: The signals a `trap` may wait for and still run nothing while the script goes on.
AT_THE_END = frozenset({"0", "EXIT", "HUP", "INT", "QUIT", "TERM", "SIGHUP", "SIGINT", "SIGQUIT", "SIGTERM"})
#: The options of a `cd` that still moves this shell to the folder it names, and of a `mkdir` that makes what it names.
CD_OPTIONS = frozenset({"-L", "-P", "--"})
MKDIR_OPTIONS = frozenset({"-p", "-v", "-pv", "-vp", "--parents", "--verbose", "--"})
#: The options of `mktemp` with which it makes its folder or fails for a reason of the disk alone.
MKTEMP_FLAGS = re.compile(r"-[dqt]+|--directory|--quiet|--tmpdir=.+")


#: The words that open a compound, those that close one, and those that stand before a command.
OPENERS = frozenset({"case", "for", "if", "select", "until", "while", "{"})
CLOSERS = frozenset({"done", "esac", "fi", "}"})
PREFIXES = frozenset({"!", "do", "elif", "else", "then", "time"})
#: The compounds whose commands wait on how another command came out.
WAITING = frozenset({"case", "if", "select", "until", "while"})
#: The operators that put a command in a pipe or behind, and those of a list that goes on to the next line.
APART = frozenset({"|", "|&", "&"})
GOES_TO_NEXT = frozenset({"&&", "||", "|", "|&"})
#: The redirections that write a file.
WRITING = frozenset({">", ">>", ">|", "&>", "&>>", ">&"})


class Command(NamedTuple):
    """One command of a shell text, and where it stands in it."""

    words: tuple[str, ...]      # from its program on; none for assignments alone
    assigned: tuple[str, ...]   # the names it assigns in this shell
    writes: bool                # a redirection of it writes a file
    redirected: bool            # a redirection of it may fail, and then it does not run
    grouped: bool               # inside a compound other than `( )`, or a function
    follows: bool               # runs without waiting on how another came out, and not in a pipe or behind
    sure: bool                  # `follows`, and outside every compound and function, with no `!` or `time`
    level: int                  # the `( )` open around it
    substituted: bool           # inside a `$( )` or `<( )`
    ended: str                  # the operator after it, "" for the last
    defines: bool = False       # `words` names a function the text defines


@functools.lru_cache(maxsize=None)
def commands_of(text: str) -> tuple[Command, ...]:
    """The commands of a shell text in the order they are written, those of a function's body where it is defined
    and those of a substitution ahead of the command that holds it. None for a text that cannot be cut."""
    try:
        tokens = _tokens(text)
    except ValueError:
        return ()
    found: list[Command] = []
    compounds: list[tuple[str, bool, int]] = []     # (the opener, whether it waits on another, where it starts)
    words: list[str] = []
    writes = redirected = waits = piped = negated = header = pattern = body_next = False
    start = 0           # the first command of the list being read
    last = ""           # the last operator, "" once a word follows it
    at = 0

    def close(ended: str) -> None:
        nonlocal words, writes, redirected, negated, header
        if words or writes or redirected:
            program = 0
            while program < len(words) and ASSIGNMENT.fullmatch(words[program]):
                program += 1
            run = words[program:]
            given = words if not run else run[1:] if run[0] in DECLARING else []
            assigned = tuple(word.partition("=")[0].rstrip("+") for word in given if ASSIGNMENT.fullmatch(word))
            waiting = any(kind in WAITING or held for kind, held, _ in compounds)
            follows = not (waits or piped or waiting or ended in APART)
            grouped = any(kind != "(" for kind, _, _ in compounds)
            level = sum(kind == "(" for kind, _, _ in compounds)
            found.append(Command(tuple(run), assigned, writes, redirected, grouped, follows,
                                 follows and not negated and not grouped, level, False, ended))
        words, writes, redirected, negated, header = [], False, False, False, False

    def behind(first: int) -> None:
        """What was read since `first` runs in a pipe or behind."""
        found[first:] = [command._replace(follows=False, sure=False) for command in found[first:]]

    while at < len(tokens):
        kind = tokens[at][0]
        value = str(tokens[at][1]) if len(tokens[at]) > 1 else ""
        after = tokens[at + 1] if at + 1 < len(tokens) else ("",)
        at += 1
        if kind == "word":
            last = ""
            if pattern:
                if value == "esac" and compounds:
                    pattern = False
                    compounds.pop()
            elif header:
                if value == "in" and compounds and compounds[-1][0] == "case":
                    header, pattern = False, True
            elif not words and value in OPENERS:
                compounds.append(("function" if body_next else value, waits or piped, len(found)))
                header = value in ("case", "for", "select")
                waits = piped = body_next = False
            elif not words and value in CLOSERS:
                if compounds:
                    compounds.pop()
            elif not words and value in PREFIXES:
                negated = negated or value in ("!", "time")
            elif not words and value == "[[":
                while at < len(tokens) and tokens[at][:2] != ("word", "]]"):
                    at += 1
                at += 1
                words = ["[["]
            elif value.endswith("=") and after[:2] == ("control", "("):
                words.append(value)     # an array: its elements are no command
                while at < len(tokens) and tokens[at][:2] != ("control", ")"):
                    at += 1
                at += 1
            else:
                words.append(value)
        elif kind == "redirect":
            if after[0] in ("word", "heredoc"):
                at += 1
                if after[0] != "word" or not re.fullmatch(r"\d+|-|/dev/null", str(after[1])):
                    redirected = True
                    writes = writes or after[0] == "word" and value in WRITING
        elif kind == "inner":
            found.extend(command._replace(follows=False, sure=False, substituted=True)
                         for command in commands_of(value))
        elif kind in ("break", "control"):
            operator = ";" if kind == "break" else value
            if kind == "break" and last in GOES_TO_NEXT:
                continue
            if pattern:
                pattern = operator != ")"
                continue
            if operator == "(" and after[:2] == ("control", ")") and len(words) == 1:
                found.append(Command((words[0],), (), False, False, False, False, False, 0, False, "", defines=True))
                words, body_next = [], True
                at += 1
                continue
            if operator == "(":
                close("")
                compounds.append(("function" if body_next else "(", waits or piped, len(found)))
                waits = piped = body_next = False
                start = len(found)
            elif operator == ")":
                close("")
                if compounds:
                    _, _, first = compounds.pop()
                    if len(after) > 1 and str(after[1]) in APART:
                        behind(first)
            else:
                close(operator)
                if operator == "&":
                    behind(start)
                if operator in ("&&", "||"):
                    waits, piped = True, False
                elif operator in ("|", "|&"):
                    piped = True
                else:
                    waits = piped = False
                    start = len(found)
                    pattern = operator.startswith(";;") and bool(compounds) and compounds[-1][0] == "case"
            last = operator
    close("")
    return tuple(found)


class Roots:
    """The roots of one shell text, found as its assignments are read in order (`value`)."""

    def __init__(self, text: str, script: str, own_names: Sequence[str], *,
                 mktemp: Callable[[str], str | None], may_root: Callable[[str], bool]) -> None:
        """`script` is the file the text was read from, "" for a command line, and `own_names` what holds its path
        there (`0`, `BASH_SOURCE`). `mktemp` gives the folder a `$(mktemp -d …)` makes, None where it cannot; with
        `may_root` the caller says whether a folder may be taken for a root."""
        self._text = text
        self._script = script
        self._own_names = frozenset(own_names)
        self._mktemp = mktemp
        self._may_root = may_root
        self.bases: set[str] = set()        # the roots given so far

    # --- the values ---------------------------------------------------------------------------------------------

    def value(self, name: str, value: str, *, beside: Sequence[str] = ()) -> str | None:
        """What `name=value` gives where that is a root or a path under one, else None. `value` is the assignment's
        with the values held written out. A root is given only where every assignment of the name is sure to run, a
        path under one only where none waits on how another command came out. `beside` are the texts around this one
        and of the files sourced so far: a name one of them sets is read as before."""
        if ("$(" not in value and "`" not in value and not self.bases and not self._script) \
                or name not in _eligible(self._text, self._script) or self._climbs(name) \
                or any(REDEFINED.search(text) or any(found == name for found, _ in _assigned(text)) for text in beside):
            return None
        if self._under(value):
            return value if self._assigned_where(name, lambda command: command.follows) else None
        root, rest = self._formed(value)
        if root is None:
            root, rest = _written_out(self._script, value) or (None, "")
        if root is None or ".." in rest.split("/"):
            return None
        if root not in self.bases:
            if not self._assigned_where(name, lambda command: command.sure) or not self._may_root(root):
                return None
            self.bases.add(root)
        return root + rest.rstrip("/")

    def _formed(self, value: str) -> tuple[str | None, str]:
        """(the root a form spells, what is spelled after it)."""
        if found := MKTEMP.fullmatch(value):
            made = self._mktemp(found["made"]) if _surely_makes(found["made"]) else None
            there = made is not None and os.path.isabs(made) and os.path.isdir(os.path.dirname(made)) \
                and os.access(os.path.dirname(made), os.W_OK | os.X_OK)
            return (made if there else None), found["rest"]
        if not (self._script and (found := FOLDER.fullmatch(value))):
            return None, ""
        spelled = found["quoted"] if found["quoted"] is not None else found["bare"]
        for own in re.findall(_SELF, spelled):
            if ("0" if own in ("$0", "${0}") else "BASH_SOURCE") not in self._own_names:
                return None, ""
        folder = re.sub(_OWN_FOLDER, lambda _: os.path.dirname(self._script), spelled)
        if not folder.startswith("/"):
            return None, ""
        folder = os.path.realpath(folder) if found["physical"] else os.path.normpath(folder)
        return (folder if os.path.isdir(folder) else None), ""

    def _under(self, value: str) -> bool:
        """Whether a value lies under a root, with no `..` after the root."""
        return any(value == base or value.startswith(f"{base}/") and ".." not in value[len(base):]
                   for base in self.bases)

    def _assigned_where(self, name: str, holds: Callable[[Command], bool]) -> bool:
        """Whether the text's commands that assign `name` are there to see, and `holds` says yes to each."""
        assigning = [command for command in commands_of(self._text) if name in command.assigned]
        return bool(assigning) and all(map(holds, assigning))

    def _climbs(self, name: str) -> bool:
        """Whether the text uses `name` in a path that goes back up, but in a form, which is worked out."""
        spelled = WORKED_OUT.sub("", self._text).replace('"', "").replace("'", "")
        return any(".." in tail or any(self._goes_up(other) for other in re.findall(r"\$\{?([A-Za-z_]\w*)", tail))
                   for tail in re.findall(rf"\$(?:{name}(?!\w)|\{{{name}\}}){_TAIL}", spelled))

    def _goes_up(self, name: str) -> bool:
        """Whether the text spells a `..` among what `name` may hold: a value given to it, or a loop's words."""
        return any(found == name and ".." in value for found, value in _assigned(self._text)) \
            or re.search(rf"\bfor[ \t]+{name}[ \t]+in\b[^;\n]*\.\.", self._text) is not None

    # --- moving into a root -------------------------------------------------------------------------------------

    def relies(self, target: str) -> bool:
        """Whether a folder a `cd` names is spelled from a root."""
        return any(target == base or target.startswith(f"{base}/") for base in self.bases)

    def enters(self, word: str, folder: str, around: Sequence[str] = ()) -> bool:
        """Whether the `cd` the text spells with `word` is sure to move this shell to `folder`, or to end it:
        every `cd` of the text with that word stands where it runs and moves this shell, and there the folder is
        there, `set -e` ends the shell where it fails, or `|| exit` does. `around` are the lines this text is read
        from.

        The reader that cuts commands writes a function's body out where it is called and a loop's once a word, so
        its `cd` may not be the one the text spells with the same word: a text with any `cd` to a variable that does
        not surely run follows none."""
        commands = commands_of(self._text)
        named = [(at, command) for at, command in enumerate(commands)
                 if command.words[:1] == ("cd",) and not command.substituted]
        if any(not command.sure and any("$" in each for each in command.words[1:]) for _, command in named):
            return False
        moves = [at for at, command in named if word in command.words[1:]]
        return bool(moves) and all(self._moves(commands, at, word, folder, around) for at in moves)

    def _moves(self, commands: Sequence[Command], at: int, word: str, folder: str, around: Sequence[str]) -> bool:
        command = commands[at]
        operands = [each for each in command.words[1:] if each not in CD_OPTIONS]
        if not command.sure or operands != [word] or command.redirected or command.ended in ("|", "|&", "&") \
                or ".." in folder.split("/") or re.search(r"[*?\[{]", folder):
            return False
        if self._there(commands, at, word, folder, around):
            return True
        if command.ended == "&&":
            return False
        if command.ended == "||":
            after = commands[at + 1] if at + 1 < len(commands) else None
            return after is not None and after.words[:1] == ("exit",) and after.level == command.level \
                and not after.grouped and not after.redirected and after.ended in (";", "")
        return self._ends_on_failure(commands, at)

    def _ends_on_failure(self, commands: Sequence[Command], at: int) -> bool:
        """Whether a command that fails at `at` ends the shell: `set -e` stands before it in a script run as a
        program (a line typed or a file sourced may stand where the shell ignores it), and nothing spells it off."""
        if "0" not in self._own_names or GOES_ON.search(self._text) \
                or any(command.words[:1] and command.words[0] in SOURCING for command in commands):
            return False
        return any(command.words[:1] == ("set",) and command.sure and command.level == 0
                   and command.ended not in ("&&", "||", "|", "|&", "&") and _sets_errexit(command.words[1:])
                   for command in commands[:at])

    def _there(self, commands: Sequence[Command], at: int, word: str, folder: str, around: Sequence[str]) -> bool:
        """Whether the folder is there when the command at `at` runs: nothing before it may have taken it away,
        and it is a new folder mktemp made, one the disk holds, or one a `mkdir` that surely runs has made."""
        before = commands[:at]
        functions = {command.words[0] for command in commands if command.defines}
        if not all(_keeps_folders(command, functions) for command in before):
            return False
        named = _name_and_below(word)
        once = named is not None and sum(1 for found, _ in _assigned(self._text) if found == named[0]) == 1
        if once and not named[1] and os.path.basename(folder) == FRESH_FOLDER_NAME and folder in self.bases:
            return True
        if os.path.isdir(folder) and os.access(folder, os.X_OK) and all(map(self._only_runs, around)):
            return True
        return once and self._made_before(before, named)

    def _only_runs(self, line: str) -> bool:
        """Whether a line around the script takes no folder away: each of its commands runs this script or keeps
        folders where they are."""
        script = os.path.basename(self._script)
        commands = commands_of(line)
        return bool(commands) and all(
            _keeps_folders(command, set()) or script != "" and any(os.path.basename(word) == script
                                                                  for word in command.words)
            for command in commands)

    def _made_before(self, before: Sequence[Command], wanted: tuple[str, str]) -> bool:
        """Whether a `mkdir` among `before` has surely made the folder `wanted` (a name and what is spelled below
        it), or one below it with `-p`. A file written before the `mkdir` may stand where the folder would."""
        made = {(wanted[0], "")}        # the root itself is there: mktemp made it
        for command in before:
            if command.writes or command.words[:1] == ("cp",):
                return False
            options = {word for word in command.words[1:] if word.startswith("-")}
            if command.words[:1] != ("mkdir",) or not command.sure or not options <= MKDIR_OPTIONS:
                continue
            parents = any(option == "--parents" or "p" in option for option in options if option != "--")
            for operand in command.words[1:]:
                named = None if operand.startswith("-") else _name_and_below(operand)
                if named is None or named[0] != wanted[0]:
                    continue
                if parents and (named[1] == wanted[1] or named[1].startswith(f"{wanted[1]}/")):
                    return True
                if (named[0], named[1].rpartition("/")[0]) in made:
                    made.add(named)
                    if named == wanted:
                        return True
        return False


def as_one_word(line: str) -> str:
    """The line with each assignment of a `$(cd … && pwd)` form written as one quoted word with no quote inside it:
    the reader that cuts commands does not follow quotes within a substitution, and cuts the value in pieces."""
    if "pwd" not in line:
        return line
    return ASSIGNED_FOLDER.sub(lambda found: f'{found["name"]}"{found["form"].replace(chr(34), "")}"', line)


def _surely_makes(made: str) -> bool:
    """Whether a `$(mktemp …)` makes a folder unless the disk refuses: a folder is asked for, with options this
    machine's mktemp takes, and a template holds the letters it replaces (or `-t` names a prefix)."""
    words = made.strip("`").removeprefix("$(").removesuffix(")").replace('"', "").split()[1:]
    templates, prefix, at = [], False, 0
    while at < len(words):
        word = words[at]
        at += 1
        if word == "-p":
            at += 1
        elif word.startswith("-"):
            if not MKTEMP_FLAGS.fullmatch(word):
                return False
            prefix = prefix or not word.startswith("--") and "t" in word
        else:
            templates.append(word)
    return len(templates) <= 1 and (prefix or all("XXX" in template for template in templates))


def _name_and_below(word: str) -> tuple[str, str] | None:
    """(the name, what is spelled below it) of a word that is one variable or a path under one."""
    found = re.fullmatch(r"\$(?:([A-Za-z_]\w*)|\{([A-Za-z_]\w*)\})((?:/[\w.+@-]+)*)/?", word)
    return (found[1] or found[2], found[3]) if found else None


def _sets_errexit(words: Sequence[str]) -> bool:
    """Whether the words of a `set` turn on ending at the first command that fails: among its options, which end at
    `--` and at the first word that is none (what stands there are the positional parameters)."""
    at = 0
    while at < len(words) and re.fullmatch(r"[-+][A-Za-z]+", words[at]):
        word, at = words[at], at + 1
        if word[0] == "-" and "e" in word:
            return True
        if word.endswith("o"):      # the option's name is the next word
            if word[0] == "-" and words[at:at + 1] == ("errexit",):
                return True
            at += 1
    return False


def _keeps_folders(command: Command, functions: set[str]) -> bool:
    """Whether a command takes no folder away, as far as its words show."""
    if not command.words or command.words[0] in DECLARING:
        return True
    program = command.words[0]
    if program == "trap":
        return set(command.words[2:]) <= AT_THE_END
    if program == "git":
        words = command.words[3:] if command.words[1:2] == ("-C",) else command.words[1:]
        return words[:1] != () and words[0] in GIT_KEEPS
    return program in KEEPS_FOLDERS or program in functions


def _written_out(script: str, value: str) -> tuple[str, str] | None:
    """(the root, what is spelled after it) of a value that begins with the script's folder or one above it, written
    out: as the reading of a script with its own place written out spells what a form gives, `..` and all."""
    if not (script and value.startswith("/")):
        return None
    head, dollar, _ = value.partition("$")
    spelled = head.rpartition("/")[0] if dollar else head.rstrip("/")
    folder = os.path.realpath(spelled) if ".." in spelled.split("/") else os.path.normpath(spelled)
    own = os.path.dirname(script)
    if not any(f"{each}/".startswith(f"{folder.rstrip('/')}/") for each in (own, os.path.realpath(own))):
        return None
    return folder, value[len(spelled):]


@functools.lru_cache(maxsize=None)
def _eligible(text: str, script: str) -> frozenset[str]:
    """The names every assignment of the text gives a root or a path under one. Worked out once a call of the hook."""
    values: dict[str, list[str]] = {}
    for name, value in () if REDEFINED.search(text) else _assigned(text):
        values.setdefault(name, []).append(value)
    names = {name for name in values if not re.search(rf"(?<![\w$]){name}='", text)}
    while True:
        kept = {name for name in names if all(_rooted(value, names, script) for value in values[name])}
        if kept == names:
            return frozenset(names)
        names = kept


def _rooted(value: str, names: set[str], script: str) -> bool:
    """Whether an assignment's value, as the text spells it, is a form or lies under a name of `names`."""
    if MKTEMP.fullmatch(value) or FOLDER.fullmatch(value) or _written_out(script, value):
        return True
    if under := UNDER_NAME.match(value):
        return (under[1] or under[2]) in names
    # a form that names another root (`$(cd "$HERE/.." && pwd)`)
    inner = re.sub(r"\$\{?([A-Za-z_]\w*)\}?", lambda m: "/held" if m[1] in names else m[0], value)
    return inner != value and FOLDER.fullmatch(inner) is not None


@functools.lru_cache(maxsize=None)
def _assigned(text: str) -> tuple[tuple[str, str], ...]:
    """(name, value) of each assignment a shell text makes; a value the text does not show is kept as it is. A call
    of the hook cuts each text once, however often it is read."""
    return tuple((name.rstrip("+"), "$appended" if name.endswith("+") else value)
                 for name, _, value in (step.word.partition("=") for step in steps(text) if step.kind == "set"))
