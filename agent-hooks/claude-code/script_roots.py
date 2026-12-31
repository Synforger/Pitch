"""The folders a `$(…)` gives a variable of a shell text, where they can be told: a new temporary folder
(`$(mktemp -d …)`), and a folder taken from the place of the script being read (`$(cd "$(dirname "$0")/.." && pwd)`,
the same by `${BASH_SOURCE[0]}`). Asked by area-guard.py as it reads what a command line or a script writes, so that
a path under such a folder is judged there and not under the folder the command stands in.

A name is given a root only where every assignment of it in the text is one of those forms or spells a path under a
name that is: a name set any other way, one `read` or a `for` fills, and any name of a text that runs `eval`, makes a
name reference, redefines a program of the forms or moves where they are found, is read as before. What follows the
root may stay unread (`$ROOT/${p%/}`): the path is then somewhere under the root. Which folders may be taken for a
root is the caller's to say. Nothing here judges a boundary."""

from __future__ import annotations

import functools
import os
import re
from collections.abc import Callable, Sequence

from calls.shell_assignments import steps
from fresh_folders import FRESH_FOLDER_NAME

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
#: The options of mktemp that make no folder.
MAKES_NOTHING = re.compile(r"(?<!\S)(?:--dry-run|-[A-Za-z]*u[A-Za-z]*)(?!\S)")
#: A path under a name: the name, then nothing or a `/`.
UNDER_NAME = re.compile(r"\$(?:([A-Za-z_]\w*)|\{([A-Za-z_]\w*)\})(?=/|$)")
#: The programs the forms are made of.
_FORM_PROGRAMS = r"(?:mktemp|cd|pwd|dirname)"
#: What makes a form run something else, or sets a name the text does not show.
REDEFINED = re.compile(
    rf"\b{_FORM_PROGRAMS}\s*\(\s*\)|\bfunction\s+{_FORM_PROGRAMS}\b|\balias\s+{_FORM_PROGRAMS}="
    r"|(?<![\w$])(?:PATH|TMPDIR|BASH_ARGV0|CDPATH)\+?=|\beval\b|\b(?:declare|local|typeset)[ \t]+-[A-Za-z]*n")
#: What is spelled after a use of a name, up to the end of its word.
_TAIL = r"((?:\$\{[^}]*\}|[^\s;|&<>()`])*)"
#: A `$(cd … && pwd)` whatever names its folder: `cd` and `pwd` alone, so a `..` in it is worked out by the shell.
WORKED_OUT = re.compile(r"\$\(\s*cd\s(?:[^;&|\n]|>&)*?(?:&&|;)\s*pwd(?:\s+-P)?\s*\)")
#: A shell that ends at the first command that fails.
ENDS_ON_FAILURE = re.compile(r"(?:^|[;\n])[ \t]*set[ \t]+(?:-[A-Za-z]*e[A-Za-z]*\b|-o[ \t]+errexit\b)")
#: The words that leave a shell where a `cd` failed (`cd "$D" || exit`).
LEAVING = frozenset({"exit", "return"})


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
        self._eligible: frozenset[str] | None = None
        self.bases: set[str] = set()        # the roots given so far
        self._made: set[str] = set()        # the folders the text makes, and those above them

    @functools.cached_property
    def _assignments(self) -> list[tuple[str, str]]:
        """(name, value) of each assignment of the text."""
        return _assigned(self._text)

    # --- the values ---------------------------------------------------------------------------------------------

    def value(self, name: str, value: str, *, sure: bool, beside: Sequence[str] = ()) -> str | None:
        """What `name=value` gives where that is a root or a path under one, else None. `value` is the assignment's
        with the values held written out. A root is given only where `sure`, the command being one that runs.
        `beside` are the texts of the files sourced so far: a name one of them sets is read as before."""
        if ("$(" not in value and "`" not in value and not self.bases and not self._script) \
                or name not in self._names() or self._climbs(name) \
                or any(REDEFINED.search(text) or any(found == name for found, _ in _assigned(text)) for text in beside):
            return None
        if self._under(value):
            return value
        root, rest = self._formed(value)
        if root is None:
            root, rest = self._written_out(value) or (None, "")
        if root is None or ".." in rest.split("/"):
            return None
        if root not in self.bases:
            if not sure or self._conditioned(name) or not self._may_root(root):
                return None
            self.bases.add(root)
        return root + rest.rstrip("/")

    def _formed(self, value: str) -> tuple[str | None, str]:
        """(the root a form spells, what is spelled after it)."""
        if found := MKTEMP.fullmatch(value):
            made = None if MAKES_NOTHING.search(found["made"]) else self._mktemp(found["made"])
            there = made is not None and os.path.isabs(made) and os.path.isdir(os.path.dirname(made))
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

    def _written_out(self, value: str) -> tuple[str, str] | None:
        """(the root, what is spelled after it) of a value that begins with the script's folder or one above it,
        written out: as the reading of a script with its own place written out spells what a form gives, `..` and all."""
        if not (self._script and value.startswith("/")):
            return None
        head, dollar, _ = value.partition("$")
        spelled = head.rpartition("/")[0] if dollar else head.rstrip("/")
        folder = os.path.realpath(spelled) if ".." in spelled.split("/") else os.path.normpath(spelled)
        own = os.path.dirname(self._script)
        if not any(f"{each}/".startswith(f"{folder.rstrip('/')}/") for each in (own, os.path.realpath(own))):
            return None
        return folder, value[len(spelled):]

    def _under(self, value: str) -> bool:
        """Whether a value lies under a root, with no `..` after the root."""
        return any(value == base or value.startswith(f"{base}/") and ".." not in value[len(base):]
                   for base in self.bases)

    def _conditioned(self, name: str) -> bool:
        """Whether the text assigns `name` after `&&` or `||`: the reader that cuts commands runs a substitution's
        ahead of the list it stands in, and may not tell it."""
        return re.search(rf"(?:&&|\|\|?)[\s{{(]*(?:(?:export|local|readonly|declare)\s+)?(?:\w+=\S*\s+)*{name}=",
                         self._text) is not None

    def _climbs(self, name: str) -> bool:
        """Whether the text uses `name` in a path that goes back up, but in a form, which is worked out."""
        spelled = WORKED_OUT.sub("", self._text).replace('"', "").replace("'", "")
        return any(".." in tail or any(self._goes_up(other) for other in re.findall(r"\$\{?([A-Za-z_]\w*)", tail))
                   for tail in re.findall(rf"\$(?:{name}(?!\w)|\{{{name}\}}){_TAIL}", spelled))

    def _goes_up(self, name: str) -> bool:
        """Whether the text spells a `..` among what `name` may hold: a value given to it, or a loop's words."""
        return any(found == name and ".." in value for found, value in self._assignments) \
            or re.search(rf"\bfor[ \t]+{name}[ \t]+in\b[^;\n]*\.\.", self._text) is not None

    def _names(self) -> frozenset[str]:
        """The names every assignment of the text gives a root or a path under one."""
        if self._eligible is None:
            values: dict[str, list[str]] = {}
            for name, value in [] if REDEFINED.search(self._text) else self._assignments:
                values.setdefault(name, []).append(value)
            names = set(values)
            while True:
                kept = {name for name in names if all(self._rooted(value, names) for value in values[name])
                        and not re.search(rf"(?<![\w$]){name}='", self._text)}
                if kept == names:
                    break
                names = kept
            self._eligible = frozenset(names)
        return self._eligible

    def _rooted(self, value: str, names: set[str]) -> bool:
        """Whether an assignment's value, as the text spells it, is a form or lies under a name of `names`."""
        if MKTEMP.fullmatch(value) or FOLDER.fullmatch(value) or self._written_out(value):
            return True
        if under := UNDER_NAME.match(value):
            return (under[1] or under[2]) in names
        # a form that names another root (`$(cd "$HERE/.." && pwd)`)
        inner = re.sub(r"\$\{?([A-Za-z_]\w*)\}?", lambda m: "/held" if m[1] in names else m[0], value)
        return inner != value and FOLDER.fullmatch(inner) is not None

    # --- moving into a root -------------------------------------------------------------------------------------

    def made(self, folder: str) -> None:
        """Say that the text makes `folder`."""
        folder = os.path.normpath(folder)
        while folder not in self._made and folder != os.path.dirname(folder):
            self._made.add(folder)
            folder = os.path.dirname(folder)

    def relies(self, target: str) -> bool:
        """Whether a folder a `cd` names is spelled from a root."""
        return any(target == base or target.startswith(f"{base}/") for base in self.bases)

    def enters(self, target: str, ended_by: str, following: Sequence[str]) -> bool:
        """Whether a `cd` to `target` is sure to move the shell, or to end it: a `cd` that fails leaves the shell
        where it was, and what follows writes there. `ended_by` is the operator after the `cd` and `following` the
        words of the next command."""
        if ".." in target.split("/"):
            return False
        folder = os.path.normpath(target)
        if folder in self._made or os.path.isdir(folder) \
                or (os.path.basename(folder) == FRESH_FOLDER_NAME and folder in self.bases):
            return True
        if ended_by == "||":
            return following[:1] != [] and following[0] in LEAVING
        return ended_by not in ("&&", "|", "&") and ENDS_ON_FAILURE.search(self._text) is not None


def as_one_word(line: str) -> str:
    """The line with each assignment of a `$(cd … && pwd)` form written as one quoted word with no quote inside it:
    the reader that cuts commands does not follow quotes within a substitution, and cuts the value in pieces."""
    if "pwd" not in line:
        return line
    return ASSIGNED_FOLDER.sub(lambda found: f'{found["name"]}"{found["form"].replace(chr(34), "")}"', line)


def _assigned(text: str) -> list[tuple[str, str]]:
    """(name, value) of each assignment a shell text makes; a value the text does not show is kept as it is."""
    return [(name.rstrip("+"), "$appended" if name.endswith("+") else value)
            for name, _, value in (step.word.partition("=") for step in steps(text) if step.kind == "set")]
