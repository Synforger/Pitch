"""The recipes of the makefile a `make` call reads, as shell scripts, for the entry guard (`area-guard.py`, bypass):
a recipe runs as shell, so its lines are held to what a script's lines are, with the variables the call hands it.

The makefile is the one `-f` / `--file` / `--makefile` names, or the first of GNUmakefile, makefile and Makefile in the
folder the call runs in. The target is not solved: every recipe line of the file is read, and a file that cannot be read
(not there, too large, not text) gives none.

`include`, `-include` and `sinclude` are followed to a file named as written, or to the files a pattern names in the
folder the call runs in. A variable given a literal value, by the makefile, a file it includes or a word of the call
(`make GIT=git`) or a variable set in front of it (`GIT=git make`), is put where the recipes name it: they are read once
as written and once with those values. Where a branch (`ifdef`) sets a variable again, or the line sets it twice, each
of its values is read; with `make -e` a value of the line stands over the makefile's. A variable the makefile exports is
read once more as `export`ed ahead of the recipes.

`$(MAKE)` is `make`, what `define` holds is put where a recipe names it, and a value that only looks a program up
(`$(shell command -v git)`) is that program.

Not read: a variable whose value `$(shell ...)`, `!=` or another function otherwise makes, a substitution
(`$(X:.c=.o)`), a name made of another variable (`$($(X))`), a variable of one target, one the environment held before
the line, the folders of `-I` and MAKEFILES, an exported PATH, `e` in MAKEFLAGS, a pattern with a folder of its own
(`mk/*.mk`), and pattern rules.
"""

from __future__ import annotations

import glob
import itertools
import os
import re
import shlex
from collections.abc import Sequence
from pathlib import Path

from programs import registry

#: The names make looks for, in order, when no makefile is named.
DEFAULT_NAMES = ("GNUmakefile", "makefile", "Makefile")
#: A makefile larger than this (1 MiB) is not read.
LARGEST_MAKEFILE_BYTES = 1 << 20
#: What stands before a recipe line's command and is not part of it: `@` (not echoed), `-` (errors ignored), `+`.
RECIPE_PREFIX = re.compile(r"^[ \t@+-]+")
#: The most files one call's includes lead to.
MOST_INCLUDED = 32
#: The most values kept for one variable, and the most readings made of one line that names such variables.
MOST_VALUES = 4
MOST_READINGS = 8
#: A value longer than this once its own variables are put in is left as the variable's name.
LONGEST_VALUE = 4096
#: The long option that lets the environment win over the makefile (`-e`), which make also takes cut short.
ENVIRONMENT_WINS = "--environment-overrides"
#: A backslash that continues a line in the next.
CONTINUED = re.compile(r"(?<!\\)\\\n")
INCLUDE = re.compile(r"^ *(?:-include|sinclude|include)[ \t]+(.*)$")
ASSIGNMENT = re.compile(r"^[ \t]*(?:(?:export|override|private)[ \t]+)*([A-Za-z_][\w.-]*)[ \t]*"
                        r"(:::=|::=|:=|\+=|\?=|!=|=)[ \t]*(.*)$")
#: `$$` (a dollar handed to the shell), then `$(NAME)`, `${NAME}` and `$N`.
REFERENCE = re.compile(r"\$\$|\$\(([^\s$(){}:=#,]+)\)|\$\{([^\s$(){}:=#,]+)\}|\$([^\s$(){}])")
OPENS_BRANCH = re.compile(r"^[ \t]*(?:ifeq|ifneq|ifdef|ifndef)\b")
CLOSES_BRANCH = re.compile(r"^[ \t]*endif\b")
EXPORTS = re.compile(r"^[ \t]*(?:(?:override|private)[ \t]+)*export(?:[ \t]+(.*))?$")
#: A `$( )` or `${ }` with none inside it.
SPAN = re.compile(r"\$\([^()]*\)|\$\{[^{}]*\}")
#: A rule up to the `;` its recipe follows on the same line; `push: X = a;b` sets a variable of one target and is none.
INLINE_RECIPE = re.compile(r"(?![\t#])[^:#;=]+::?(?!=)[^;#=]*;")
DEFINES = re.compile(r"^[ \t]*(?:(?:export|override)[ \t]+)*define[ \t]+([\w.-]+)")
#: A value that only looks a program up: `$(shell command -v git)`, `$(shell which git)`. Group 1: the program.
LOOKED_UP = re.compile(r"\$\(shell[ \t]+(?:command[ \t]+-v|which)[ \t]+([\w./-]+)(?:[ \t]+2>[ \t]*/dev/null)?[ \t]*\)")
ENDS_DEFINE = re.compile(r"^[ \t]*endef\b")
COMMENT = re.compile(r"(?<!\\)#.*$")

#: What a variable may hold: one value, or one for each branch that sets it.
Variables = dict[str, tuple[str, ...]]


def programs() -> frozenset[str]:
    """The programs that read a makefile (`make`, `gmake`): those whose row names the options that give its file."""
    return registry.names_with("reads", file_options="-f")


def named_files(words: Sequence[str]) -> list[str]:
    """The makefiles the words of a `make` call name (`-f x`, `-fx`, `--file=x`, `--file x`, `-kf x`), in order. The
    value of another option that takes one (`-C dir`, `-o file`) is passed over."""
    file_options = registry.words_of("make", "reads", "file_options")
    valued = file_options | registry.words_of("make", "reads", "options_with_value") \
        | registry.words_of("make", "reads", "chdir_options")
    found: list[str] = []
    at = 1
    while at < len(words):
        word = words[at]
        at += 1
        if word.startswith("--"):
            option, equals, value = word.partition("=")
            next_word = not equals
        elif word.startswith("-") and len(word) > 1:
            option, value, next_word = next(((f"-{letter}", word[place:], not word[place:])
                                             for place, letter in enumerate(word[1:], 2) if f"-{letter}" in valued),
                                            ("", "", False))
        else:
            continue
        if option not in valued:
            continue
        if next_word:
            value, at = (words[at] if at < len(words) else ""), at + 1
        if option in file_options and value:
            found.append(value)
    return found


def makefiles(words: Sequence[str], here: str) -> list[Path]:
    """The makefiles a `make` call run in the folder `here` reads: those it names, or the first default that is a file."""
    names = named_files(words)
    if names:
        return [Path(here, name).expanduser() if name != "-" else Path(os.devnull) for name in names]
    return [path for name in DEFAULT_NAMES if (path := Path(here, name)).is_file()][:1]


def recipe_script(text: str) -> str:
    """The recipe lines of a makefile's text as one shell script: the lines that begin with a tab, without the tab and the
    `@` `-` `+` that follow it, a line continued by a backslash with its continuation. A comment line is left out."""
    script: list[str] = []
    inline: list[str] = []      # recipes on the line of their rule, after the others so a `cd` of theirs moves none
    continued_by: str | None = None     # "recipe", "inline" or "other": what the last line's backslash continues
    for raw in text.splitlines():
        if continued_by is not None:
            body = raw[1:] if raw.startswith("\t") else raw
            if continued_by != "other":
                (script if continued_by == "recipe" else inline).append(body)
            continued_by = continued_by if _continues(raw) else None
        elif raw.startswith("\t"):
            body = RECIPE_PREFIX.sub("", raw[1:], count=1)
            if body and not body.lstrip().startswith("#"):
                script.append(body)
            continued_by = "recipe" if _continues(raw) else None
        elif (body := _inline_recipe(raw)) is not None:
            inline.append(body)
            continued_by = "inline" if _continues(raw) else None
        elif _continues(raw):
            continued_by = "other"
    return "\n".join(script + inline)


def _inline_recipe(line: str) -> str | None:
    """The command a rule's line holds after its `;`, or None."""
    bare = line
    while SPAN.search(bare):
        bare = SPAN.sub(lambda found: "_" * len(found.group()), bare)
    found = INLINE_RECIPE.match(bare)
    return RECIPE_PREFIX.sub("", line[found.end():], count=1) if found else None


def _continues(line: str) -> bool:
    """Whether a line ends in a backslash that continues it (an odd number of them)."""
    return (len(line) - len(line.rstrip("\\"))) % 2 == 1


def _rule_lines(text: str) -> list[str]:
    """The lines of a makefile that are no recipe lines, each with what a backslash continues it with. A line that
    begins with a tab ahead of the first rule is one of them (an assignment inside `ifdef`)."""
    found: list[str] = []
    held = ""
    ruled = False
    for raw in text.splitlines():
        if not held and raw.startswith("\t") and ruled:
            continue
        if _continues(raw):
            held += raw[:-1].strip() + " "
            continue
        line = held + (raw.strip() if held else raw)
        held = ""
        ruled = ruled or bool(line[:1].strip() and ":" in line and not ASSIGNMENT.match(line))
        found.append(line)
    return found


def _readings(text: str, variables: Variables, known: dict[str, tuple[str, ...]] | None = None,
              seen: frozenset[str] = frozenset()) -> list[str]:
    """`text` with each variable it names put in, one text for each way its values combine. A variable that is not known,
    that names itself, or whose value grows too long stays as written. `known` keeps each variable read once."""
    known = {} if known is None else known
    parts: list[tuple[str, ...]] = []
    at = 0
    for found in REFERENCE.finditer(text):
        name = next((group for group in found.groups() if group is not None), None)
        if name is None or name in seen or name not in variables:
            continue
        if name not in known:
            read = [each for value in variables[name] for each in _readings(value, variables, known, seen | {name})]
            known[name] = tuple(dict.fromkeys(read))[:max(MOST_READINGS, len(variables[name]))]
        if any(len(value) > LONGEST_VALUE for value in known[name]):
            continue
        parts += [(text[at:found.start()],), known[name]]
        at = found.end()
    parts.append((text[at:],))
    most = max(MOST_READINGS, *map(len, parts))
    return ["".join(each) for each in itertools.islice(itertools.product(*parts), most)]


def _assign(line: str, variables: Variables, given: frozenset[str], in_branch: bool) -> None:
    """Take the variable a line sets into `variables`. One the call gives (`given`) keeps the call's value, and one set
    to what a function or the shell makes stops being known (in a branch, the other values stay)."""
    found = ASSIGNMENT.match(line)
    if not found:
        return
    name, operator, value = found.groups()
    value = LOOKED_UP.sub(r"\1", COMMENT.sub("", value).rstrip())
    if name in given or (operator == "?=" and name in variables):
        return
    if operator == "!=" or "$" in REFERENCE.sub("", value):
        if not in_branch:
            variables.pop(name, None)
        return
    values = [value] if operator in ("=", "?=", "+=") else _readings(value, variables)
    if operator == "+=" and name in variables:
        values = [f"{before} {added}".strip() for before in variables[name] for added in values]
    elif in_branch and name in variables:
        values = [*variables[name], *values]
    variables[name] = tuple(dict.fromkeys(values))[-MOST_VALUES:]


def _included(named: str, here: str) -> list[Path]:
    """The files one word of an `include` names, from the folder the call runs in: a name, or a pattern of that folder."""
    if not any(letter in named for letter in "*?["):
        return [Path(here, named).expanduser()]
    if os.sep in named:
        return []
    return [Path(here, found) for found in sorted(glob.glob(named, root_dir=here))[:MOST_INCLUDED]]


def _read(path: Path) -> str | None:
    try:
        if not path.is_file() or path.stat().st_size > LARGEST_MAKEFILE_BYTES:
            return None
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _load(path: Path, here: str, variables: Variables, given: frozenset[str], texts: list[tuple[str, str]],
          seen: set[Path], exported: set[str], assigned: set[str]) -> None:
    """Add a makefile and, in the order it includes them, the files it includes to `texts` as (name, text), and the
    variables they set to `variables`."""
    text = _read(path)
    if text is None or path in seen or len(seen) > MOST_INCLUDED:
        return
    seen.add(path)
    texts.append((path.name, text))
    depth, defining, body = 0, "", []
    for line in _rule_lines(text):
        if defining:
            if not ENDS_DEFINE.match(line):
                body.append(line)
                continue
            if defining not in given:       # what `define` holds, put where a recipe names it
                variables[defining] = ("\n".join(body),)
            defining = ""
        elif found := DEFINES.match(line):
            defining, body = found.group(1), []
            variables.pop(defining, None)
        elif OPENS_BRANCH.match(line):
            depth += 1
        elif CLOSES_BRANCH.match(line):
            depth -= 1
        elif found := INCLUDE.match(line):
            for named in COMMENT.sub("", found.group(1)).split():
                for reading in _readings(named, variables):
                    for included in _included(reading, here):
                        _load(included, here, variables, given, texts, seen, exported, assigned)
        else:
            if found := EXPORTS.match(line):
                rest = found.group(1) or ""
                one = ASSIGNMENT.match(rest)
                exported.update([one.group(1)] if one else COMMENT.sub("", rest).split() or ["*"])
            elif line.startswith(".EXPORT_ALL_VARIABLES"):
                exported.add("*")
            if found := ASSIGNMENT.match(line):
                assigned.add(found.group(1))
            _assign(line, variables, given, depth > 0)


def _filled(script: str, variables: Variables) -> str:
    """A script with the variables of each line put in, as far as LARGEST_MAKEFILE_BYTES; a line a backslash continues
    is joined first, so each reading of it stays one command."""
    whole = CONTINUED.sub("", script).split("\n")
    lines: list[str] = []
    size = 0
    known: dict[str, tuple[str, ...]] = {}
    for line in whole:
        for reading in _readings(line, variables, known):
            lines.append(reading)
            size += len(reading)
        if size > LARGEST_MAKEFILE_BYTES:
            break
    return script if lines == whole else "\n".join(lines)


def _exports(variables: Variables, exported: set[str], assigned: set[str]) -> str:
    """The `export` lines for the variables the makefile sets and exports (`*`: all it sets), one for each value."""
    names = (assigned if "*" in exported else assigned & exported) - {"PATH"}     # ordinary in a makefile
    return "".join(f"export {name}={shlex.quote(value)}\n" for name in sorted(names) if name.isidentifier()
                   for value in (_readings(f"$({name})", variables) if name in variables else [""]))


def _set_around(line: str) -> Variables:
    """The variables the line sets, which its `make` may get in its environment: each with every value the line gives
    it, in whatever order."""
    from calls import shell_assignments

    found: dict[str, dict[str, None]] = {}
    for step in shell_assignments.steps(line):
        name, equals, value = step.word.partition("=")
        if step.kind == "set" and equals and not step.removes:
            found.setdefault(name, {})[value] = None
    return {name: tuple(values) for name, values in found.items()}


def _environment_wins(words: Sequence[str]) -> bool:
    """Whether a `make` call is told to let its environment win over the makefile: `-e`, alone or in a bundle of
    letters, or ENVIRONMENT_WINS."""
    options = frozenset().union(*(registry.words_of("make", "reads", key)
                                  for key in ("file_options", "options_with_value", "chdir_options")))
    valued = {option[1] for option in options if len(option) == 2} | {"O"}      # `-Otarget` holds an `e` of its value
    for word in words[1:]:
        if word.startswith("--"):
            if len(word) > 3 and ENVIRONMENT_WINS.startswith(word):
                return True
        elif word.startswith("-"):
            for letter in word[1:]:
                if letter == "e":
                    return True
                if letter in valued:
                    break
    return False


def recipes_of(words: Sequence[str], here: str, line: str) -> list[tuple[str, str]]:
    """(the makefile's name, its recipes as a script) for each makefile a `make` call reads whose recipes hold a line,
    the files it includes among them; a file that cannot be read is left out. A file whose recipes name variables with
    known values comes a second time with them put in, and, where the makefile exports variables, once more with them
    ahead of it. `line` is the command line that makes the call."""
    given: Variables = {}
    for word in words[1:]:
        if found := ASSIGNMENT.match(word):
            given[found.group(1)] = (found.group(3),)
    around = _set_around(line)
    if _environment_wins(words):
        given = {**around, **given}
    variables = {"MAKE": ("make",), **around, **given}     # make gives `$(MAKE)` itself
    exported: set[str] = set()
    assigned: set[str] = set()
    texts: list[tuple[str, str]] = []
    seen: set[Path] = set()
    for path in makefiles(words, here):
        _load(path, here, variables, frozenset(given), texts, seen, exported, assigned)
    ahead = _exports(variables, exported, assigned)
    found_scripts: list[tuple[str, str]] = []
    for name, text in texts:
        script = recipe_script(text)
        if not script.strip():
            continue
        found_scripts.append((name, script))
        filled = _filled(script, variables)
        if filled != script:
            found_scripts.append((name, filled))
        if ahead:
            found_scripts.append((name, ahead + filled))
    return found_scripts
