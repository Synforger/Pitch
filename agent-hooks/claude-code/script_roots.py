"""The folders a `$(…)` gives a variable of a shell text, where they can be told: a new temporary folder
(`$(mktemp -d …)`), and a folder taken from the place of the script being read (`$(cd "$(dirname "$0")/.." && pwd)`,
the same by `${BASH_SOURCE[0]}`). Asked by area-guard.py as it reads what a command line or a script writes, so that
a path under such a folder is judged there and not under the folder the command stands in.

A name is given a root only where every assignment of it in the text is one of those forms or spells a path under a
name that is: a name set any other way, one `read` or a `for` fills, and any name of a text that runs `eval`, makes a
name reference, redefines a program of the forms or moves where they are found, is read as before. What follows the
root may stay unread (`$ROOT/${p%/}`): the path is then somewhere under the root. Which folders may be taken for a
root is the caller's to say. Nothing here judges a boundary.

A form's value rests on more than the text, and no name is given a root where what it rests on is in doubt: a file
the text reads with `.` or `source` whose text is not read, `IFS` set for more than one command and a link to a
place the text does not spell leave the text no root; where a builtin is given the name it sets through a variable,
a name spelled anywhere besides its assignment and uses is given none; and a script named by a relative path, which
may move or has CDPATH set before it takes its own place, takes none from it.

A `cd` into a root is followed only where it is sure to move this shell (`enters`): a `cd` that fails leaves the shell
where it was, and what follows writes there. That is told from where each command stands in the text as written
(shell_outline), and everything not shown to be so counts as not."""

from __future__ import annotations

import functools
import os
import re
from collections.abc import Callable, Iterator, Sequence
from typing import NamedTuple

import code_options
from calls import line as judged_line
from calls import texts
from calls.languages import SHELL
from calls.shell_assignments import DECLARING, MOVING, SOURCING, steps
from fresh_folders import FRESH_FOLDER_NAME
from shell_commands import _tokens
from shell_outline import Command, commands_of

#: What stands for the script's own path in the forms.
_SELF = r"(?:\$0(?!\d)|\$\{0\}|\$\{BASH_SOURCE(?:\[0\])?\}|\$BASH_SOURCE(?!\w))"
#: The same by what holds it.
_OWN_SPELLINGS = {"0": r"(?:\$0(?!\d)|\$\{0\})",
                  "BASH_SOURCE": r"(?:\$\{BASH_SOURCE(?:\[0\])?\}|\$BASH_SOURCE(?!\w))"}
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
    r"|(?<![\w$])(?:PATH|TMPDIR|BASH_ARGV0|BASH_ENV|CDPATH)\+?=|\beval\b|\benable\b"
    r"|\b(?:declare|local|typeset)[ \t]+-[A-Za-z]*n"
    r"|\bset[ \t]+(?:[^\n;|&]*[ \t])?(?:-[A-Za-z]*P|-o[ \t]+physical)")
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
#: What splits or globs a path written without quotes: a folder that holds one is no root.
SPLITS = re.compile(r"[\s*?\[]")
#: The programs that make a link, and what in a word of one only the run of the line tells.
LINKING = frozenset({"link", "ln"})
UNTOLD_LINK = re.compile(r"[`*?\[{]|^~[-+\d]")
#: The programs that run the program a later word of theirs names.
RUNNERS = frozenset({"env", "find", "nice", "nohup", "sudo", "timeout", "xargs"})
#: The builtins that set the names their words hold.
NAMING = frozenset({"getopts", "let", "mapfile", "printf", "read", "readarray", "unset", "wait"})
#: The options of `read` and of `mapfile` whose next word is no name.
VALUED_READ = frozenset({"-d", "-i", "-n", "-N", "-p", "-t", "-u"})
VALUED_MAPFILE = frozenset({"-C", "-O", "-c", "-d", "-n", "-s", "-u"})
#: A loop that fills `IFS`.
LOOPS_IFS = re.compile(r"\bfor[ \t]+IFS\b")
#: How many files, one sourcing the next, are read: as many as their assignments are (shell_assignments).
SOURCED_DEEP = 2
#: What a name may stand in without being handed on: a comment, a bare `export` or `readonly` of it, and a quoted
#: line that `echo` or `printf` only prints.
UNHANDED = r"""(?m)^[ \t]*#.*$|\b(?:export|readonly)[ \t]+{name}(?![\w=])|\b(?:echo|printf(?![ \t]+-v))[ \t]+"[^"`\n]*\""""


class Ground(NamedTuple):
    """What the roots of a text rest on beside the text itself."""

    sourced: tuple[str, ...]    # the texts of the files it reads with `.` or `source`
    named: bool                 # whether a builtin is given a name it sets through a variable


class Roots:
    """The roots of one shell text, found as its assignments are read in order (`value`)."""

    def __init__(self, text: str, script: str, own_names: Sequence[str], relative: bool, *, cwd: str,
                 mktemp: Callable[[str], str | None], may_root: Callable[[str], bool]) -> None:
        """`script` is the file the text was read from, "" for a command line, `own_names` what holds its path
        there (`0`, `BASH_SOURCE`), `relative` whether the call names it from the folder it stands in, and `cwd`
        that folder. `mktemp` gives the folder a `$(mktemp -d …)` makes, None where it cannot; with `may_root` the
        caller says whether a folder may be taken for a root."""
        self._text = text
        self._script = script
        self._own_names = frozenset(own_names)
        self._relative = relative
        self._cwd = cwd
        self._grounds: dict[tuple[str, ...], Ground | None] = {}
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
        if beside not in self._grounds:
            self._grounds[beside] = self._ground(beside)
        ground = self._grounds[beside]
        if ground is None or any(REDEFINED.search(text) or _mentions(name, text) for text in ground.sourced) \
                or ground.named and not (_written_once(name, self._text) and not any(_mentions(name, text)
                                                                                   for text in beside)):
            return None
        if self._under(value):
            return value if self._assigned_where(name, lambda command: command.follows) else None
        root, rest = self._formed(value)
        own = re.search(_SELF, value) is not None
        if root is None:
            root, rest = _written_out(self._script, value) or (None, "")
            own = True
        if root is None or ".." in rest.split("/") or SPLITS.search(root) or own and not self._placed(name):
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

    # --- what a form rests on -----------------------------------------------------------------------------------

    def _placed(self, name: str) -> bool:
        """Whether the script's own path, as `name` takes its place from it, leads where the call named it: it is
        named from the root of the disk, or nothing before the assignment may move the shell and no CDPATH sends a
        `cd` elsewhere."""
        if not self._relative:
            return True
        commands = commands_of(self._text)
        last = max((at for at, command in enumerate(commands) if name in command.assigned), default=len(commands))
        return not os.environ.get("CDPATH") and not any(map(_may_move, commands[:last]))

    def _ground(self, beside: Sequence[str]) -> Ground | None:
        """What the text's roots rest on, or None where what it, a file it sources or a line around it does leaves
        every root in doubt."""
        if not self._script:
            top = {}
        else:
            top = {"0": self._script if "0" in self._own_names else "",
                   "BASH_SOURCE": self._script if "BASH_SOURCE" in self._own_names else ""}
        sourced = self._sourced(self._text, top, self._relative, moved=False, depth=0)
        if sourced is not None and self._script and "0" not in self._own_names:     # read into the shell around
            for line in beside:
                around = self._sourced(line, {}, False, moved=False, depth=0)
                sourced = None if around is None else [*sourced, *around]
                if sourced is None:
                    break
        if sourced is None:
            return None
        named = False
        for text in (self._text, *beside, *sourced):
            if LOOPS_IFS.search(text):
                return None
            commands = tuple(_every_command(text))
            functions = {command.words[0] for command in commands if command.defines}
            for command in commands:
                if _sets_ifs(command, functions) or self._links_unread(command, text):
                    return None
                named = named or _names_unread(command)
        return Ground(tuple(sourced), named)

    def _sourced(self, text: str, own: dict[str, str], relative: bool, *, moved: bool,
                 depth: int, known: str = "") -> list[str] | None:
        """The texts of the files `text` sources, and those they source, or None where one is not read. `own` is what
        `$0` and `BASH_SOURCE` hold in the text, `moved` whether the shell may have moved before it runs, and `known`
        the texts it was sourced from, whose names it has."""
        found: list[str] = []
        for command in commands_of(text):
            words = _run(command)
            if words[:1] and words[0] in MOVING:
                moved = True
            if not words or words[0] not in SOURCING:
                continue
            if depth >= SOURCED_DEEP or len(words) < 2:
                return None
            elsewhere = relative and (moved or os.environ.get("CDPATH"))     # the script's own path is in doubt
            name = self._spelled(words[1], known + text, {} if elsewhere else own)
            if name is None or moved and not os.path.isabs(name):
                return None
            path = _searched(name, self._cwd)
            read = texts.text(path, self._cwd, judged_line.current())
            if read is None or not _cuts(read):
                return None
            inner = self._sourced(read, {**own, "BASH_SOURCE": path}, not os.path.isabs(name),
                                  moved=moved, depth=depth + 1, known=f"{known}{text}\n")
            if inner is None:
                return None
            found += [read, *inner]
            moved = moved or any(_run(each)[:1] and _run(each)[0] in MOVING for each in commands_of(read))
        return found

    def _spelled(self, word: str, text: str, own: dict[str, str], seen: frozenset[str] = frozenset()) -> str | None:
        """A word with its variables written out, where the text tells each: the script's own path and folder, the
        home folder, and a name the text assigns once to a folder of a form or to words it spells. None where a part
        is left that only the run tells."""
        def variable(found: re.Match[str]) -> str:
            name = found[1] or found[2]
            if name == "BASH_SOURCE":
                return found[0]
            values = [value for each, value in _assigned(text) if each == name]
            if not values and name == "HOME":
                return os.path.expanduser("~")
            if len(values) != 1 or name in seen or not _written_once(name, text):
                return found[0]
            spelled = self._spelled(values[0], text, own, seen | {name})
            return found[0] if spelled is None else spelled

        word = re.sub(r"\$(?:([A-Za-z_]\w*)|\{([A-Za-z_]\w*)\})", variable, word)
        if formed := MKTEMP.fullmatch(word):
            made = self._mktemp(formed["made"])
            return None if made is None else made + formed["rest"]
        for held, path in own.items():
            if path:
                spelling = _OWN_SPELLINGS[held]
                folder_of = rf'\$\(\s*dirname\s+(?:--\s+)?"?{spelling}"?\s*\)|\$\{{{held}(?:\[0\])?%/\*\}}'
                word = re.sub(folder_of, lambda _: os.path.dirname(path), word)
                word = re.sub(spelling, lambda _: path, word)
        if formed := FOLDER.fullmatch(word):
            folder = formed["quoted"] if formed["quoted"] is not None else formed["bare"]
            return os.path.normpath(folder) if folder.startswith("/") else None
        word = os.path.expanduser(word) if word.startswith("~/") else word
        return None if "$" in word or "`" in word or re.match(r"~[-+\d]", word) else word

    def _links_unread(self, command: Command, text: str) -> bool:
        """Whether a command makes a link from or at a place the text does not spell: a name through it may lead
        anywhere."""
        words = _run(command)
        runs = words[:1] and os.path.basename(words[0]) in RUNNERS
        at = next((place for place, word in enumerate(words if runs else words[:1])
                   if os.path.basename(word) in LINKING), None)
        if at is None:
            return False
        operands = [word for word in words[at + 1:] if not word.startswith("-")]
        own = {held: self._script for held in self._own_names}
        return not operands or any(os.path.basename(word) == "xargs" for word in words[:at]) \
            or any(UNTOLD_LINK.search(word.replace("${", "$")) or self._spelled(word, text, own) is None
                   for word in operands)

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


def _run(command: Command) -> tuple[str, ...]:
    """The words of a command past `builtin` and `command`; none for a `command` that only asks."""
    words = command.words
    while words[:1] and words[0] in ("builtin", "command"):
        words = words[1:]
        while words[:1] and words[0].startswith("-"):
            if words[0] in ("-v", "-V"):
                return ()
            words = words[1:]
    return words


def _may_move(command: Command) -> bool:
    """Whether a command may move this shell: `cd` and the like, a file sourced, a program a variable names, and a
    trap that waits for more than the end and moves."""
    words = _run(command)
    if command.substituted or not words:
        return False
    if words[0] == "trap":
        return not set(words[2:]) <= AT_THE_END and re.search(r"\b(?:cd|pushd|popd)\b|\$", words[1]) is not None
    return words[0] in MOVING or words[0] in SOURCING or words[0].startswith("$")


def _every_command(text: str) -> Iterator[Command]:
    """The commands of a text, and those of the code it hands a shell by `-c` or a heredoc."""
    for command in commands_of(text):
        yield command
        words = _run(command)
        if words and SHELL.fullmatch(os.path.basename(words[0])):
            for code in code_options.code_words(os.path.basename(words[0]), list(words[1:])):
                yield from _every_command(code.text)
    if "<<" in text and _cuts(text):
        for token in _tokens(text):
            if token[0] == "heredoc" and token[1][0]:
                yield from _every_command(str(token[1][0]))


def _cuts(text: str) -> bool:
    """Whether a shell text can be cut into its words."""
    try:
        _tokens(text)
    except ValueError:
        return False
    return True


def _sets_ifs(command: Command, functions: set[str]) -> bool:
    """Whether a command changes `IFS` for more than itself: alone or declared, by a builtin that fills it, or ahead
    of a file sourced or a function, which run with it."""
    words = _run(command)
    if "IFS" in command.assigned \
            or words[:1] and words[0] in NAMING and any(word.partition("=")[0] == "IFS" for word in words[1:]):
        return True
    return "IFS" in command.prefixed and bool(words) and (words[0] in SOURCING or words[0] in functions)


def _names_unread(command: Command) -> bool:
    """Whether a builtin is given the name it sets through a variable or a substitution."""
    words = _run(command)
    if not words or words[0] not in DECLARING | NAMING:
        return False
    program, operands = words[0], words[1:]
    if program == "printf":
        names = [operands[1]] if operands[:1] == ("-v",) and len(operands) > 1 else \
            [word for word in operands[:1] if word.startswith("-v")]
    elif program == "wait":
        names = [word for before, word in zip(operands, operands[1:]) if before == "-p"]
    elif program == "getopts":
        names = list(operands[1:2])
    else:
        valued = {"read": VALUED_READ, "mapfile": VALUED_MAPFILE, "readarray": VALUED_MAPFILE}.get(program, frozenset())
        names = [word for at, word in enumerate(operands)
                 if not word.startswith("-") and not (at and _takes_next(operands[at - 1], valued))]
    return any("$" in base or "`" in base for base in (re.split(r"[=\[]", name)[0] for name in names))


def _takes_next(word: str, valued: frozenset[str]) -> bool:
    """Whether an option word (`-p`, `-rp`) takes the word after it as its value."""
    return word.startswith("-") and len(word) > 1 and f"-{word[-1]}" in valued


def _mentions(name: str, text: str) -> bool:
    """Whether a text spells `name` other than to use it: a file sourced may then set it or take it away."""
    return re.search(_naming(name), text) is not None


def _naming(name: str) -> str:
    """Where a text spells `name` other than to use it (`$name`) or as a part of a path (`/T/`)."""
    return rf"(?:(?<![\w$/.\-])|(?<=-[vp]))(?<!\$\{{){name}(?!\w)"


def _written_once(name: str, text: str) -> bool:
    """Whether `name` stands once in a text other than to use it (UNHANDED aside): nothing but its one assignment may
    then have given it its value."""
    spelled = re.sub(UNHANDED.replace("{name}", name), "", text)
    return len(re.findall(_naming(name), spelled)) == 1


def _searched(name: str, cwd: str) -> str:
    """The file `.` reads for `name`: a bare one is looked for along PATH before the folder the shell stands in."""
    if "/" not in name:
        for folder in os.environ.get("PATH", "").split(os.pathsep):
            if os.path.isfile(found := os.path.join(folder or cwd, name)):
                return found
    return os.path.join(cwd, name)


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
