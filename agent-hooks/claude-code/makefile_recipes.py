"""The recipes of the makefile a `make` call reads, as shell scripts, for the entry guard (`area-guard.py`, bypass):
a recipe runs as shell, so its lines are held to what a script's lines are, with the variables the call hands it.

The makefile is the one `-f` / `--file` / `--makefile` names, or the first of GNUmakefile, makefile and Makefile in the
folder the call runs in. Every recipe line of the file is read, and a file that cannot be read (not there, too large, not
text) gives none. A caller that asks for the reached recipes only (`reached_only`) gets those of the targets the call
names and of what they need, and all of them again where that cannot be told (`_reached`).

`include`, `-include` and `sinclude` are followed to a file named as written, or to the files a pattern names in the
folder the call runs in. A variable given a literal value, by the makefile, a file it includes or a word of the call
(`make GIT=git`) or a variable set in front of it (`GIT=git make`), is put where the recipes name it: they are read once
as written and once with those values. Where a branch (`ifdef`) sets a variable again, or the line sets it twice, each
of its values is read; with `make -e` a value of the line stands over the makefile's. A variable the makefile exports is
read once more as `export`ed ahead of the recipes.

`$(MAKE)` is `make`, what `define` holds is put where a recipe names it, and a value that only looks a program up
(`$(shell command -v git)`) is that program.

`make` runs in the folder `-C` / `--directory` leads to. A caller that asks which folders to read (`folders_of`)
gets the one the call is made from as well: the line may put the makefile in the other before `make` runs. A variable whose value is not read may be `make` itself (`M := $(shell echo make)`): where a reached
recipe calls it for a target, or its value names make, which recipes run cannot be told.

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
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import NamedTuple

from destination_words import HERE_SPELLED
from programs import registry
from later import later_pattern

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
ASSIGNMENT = later_pattern(r"^[ \t]*(?:(?:export|override|private)[ \t]+)*([A-Za-z_][\w.-]*)[ \t]*"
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
#: A rule's line with its `$( )` masked: the targets, `:` (`::`, `&:`), and what stands after it.
RULE = re.compile(r"([^#=:\t]+?)[ \t]*&?::?(?![:=])(.*)$")
#: The directives that make no rule and change none.
DIRECTIVES = frozenset({"export", "unexport", "override", "private", "undefine", "vpath", "load", "else"})
#: A function at the head of a line that only prints.
ONLY_PRINTS = re.compile(r"\$\((?:info|warning|error)[ \t]")
DEFAULT_GOAL = re.compile(r"\.DEFAULT_GOAL[ \t]*:{0,3}=[ \t]*([^\s$#]+)[ \t]*$")
#: `.PHONY`, `.DEFAULT` and the other names make gives a meaning of its own, and an old suffix rule (`.c.o`, `.sh`).
SPECIAL_TARGET = re.compile(r"\.[A-Z_]+")
SUFFIX_RULE = re.compile(r"(\.[A-Za-z0-9]+)(\.[A-Za-z0-9]+)?")
#: `make` standing as a word in a recipe line.
MAKE_WORD = re.compile(r"(?<![\w.-])g?make(?![\w.-])")
#: A value that only looks a program up: `$(shell command -v git)`, `$(shell which git)`. Group 1: the program.
LOOKED_UP = later_pattern(r"\$\(shell[ \t]+(?:command[ \t]+-v|which)[ \t]+([\w./-]+)(?:[ \t]+2>[ \t]*/dev/null)?[ \t]*\)")
#: `$(shell ... make ...)` written where a recipe runs it: a make whose targets are not read.
SHELLED_MAKE = re.compile(r"\$[({]shell\b[^)}]*\bg?make\b")
#: A value that names make: `make`, `gmake`, `$(MAKE)`.
NAMES_MAKE = re.compile(rf"{MAKE_WORD.pattern}|\$[({{]MAKE[)}}]")
#: What stands before a word that is a command's name: nothing, or what ends the command before it.
AT_COMMAND = re.compile(r"(?:^|[;&|(])[ \t]*$")
ENDS_DEFINE = re.compile(r"^[ \t]*endef\b")
COMMENT = re.compile(r"(?<!\\)#.*$")

#: What a variable may hold: one value, or one for each branch that sets it.
Variables = dict[str, tuple[str, ...]]


def programs() -> frozenset[str]:
    """The programs that read a makefile (`make`, `gmake`): those whose row names the options that give its file."""
    return registry.names_with("reads", file_options="-f")


def _arguments(words: Sequence[str]) -> Iterator[tuple[str, str]]:
    """The words of a `make` call as (option, value) for each option that takes a value, and ("", word) for each word
    that is no option. A long option cut short is given whole, but one that names a makefile stays as typed, so that it
    names none (`named_files`)."""
    file_options = registry.words_of("make", "reads", "file_options")
    valued = file_options | registry.words_of("make", "reads", "options_with_value") \
        | registry.words_of("make", "reads", "chdir_options")
    at = 1
    while at < len(words):
        word = words[at]
        at += 1
        if word.startswith("--"):
            option, equals, value = word.partition("=")
            whole = option
            if option not in valued and len(option) > 2:
                whole = next((long for long in sorted(valued) if long.startswith(option)), option)
            next_word = not equals
        elif word.startswith("-") and len(word) > 1:
            option, value, next_word = next(((f"-{letter}", word[place:], not word[place:])
                                             for place, letter in enumerate(word[1:], 2) if f"-{letter}" in valued),
                                            ("", "", False))
            whole = option
        else:
            yield "", word
            continue
        if whole not in valued:
            continue
        if next_word:
            value, at = (words[at] if at < len(words) else ""), at + 1
        yield option if whole in file_options else whole, value


def folders_of(words: Sequence[str], here: str) -> tuple[str, ...]:
    """The folders whose makefile a `make` call made from `here` is read in: `here`, and the one `-C` / `--directory`
    lead to, each in turn, where every one of them is spelled. `make` runs in the latter, and `here` is read too since
    what stands in the other as the call is judged may not be what stands there as it runs. A spelling of the folder
    (`$(pwd)/sub`) is `here`: the shell fills it before `make` runs, so no earlier `-C` moves it."""
    moves = registry.words_of("make", "reads", "chdir_options")
    folder = here
    for option, value in _arguments(words):
        if option in moves:
            value = HERE_SPELLED.sub(lambda spelled: os.path.realpath(here) if any(spelled.groups()) else here, value)
            if not value or "$" in value or "`" in value:
                return (here,)
            folder = os.path.join(folder, os.path.expanduser(value))
    return (here,) if folder == here else (here, folder)


def named_files(words: Sequence[str]) -> list[str]:
    """The makefiles the words of a `make` call name (`-f x`, `-fx`, `--file=x`, `--file x`, `-kf x`), in order. The
    value of another option that takes one (`-C dir`, `-o file`) is passed over."""
    file_options = registry.words_of("make", "reads", "file_options")
    return [value for option, value in _arguments(words) if option in file_options and value]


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


class _Untold(Exception):
    """Which recipes a call runs cannot be told."""


class _Rules(NamedTuple):
    """The rules of one makefile; a line is told by its place in `lines`."""

    lines: list[str]
    of_target: dict[str, set[int]]          # the lines of each target's rules, their recipes among them
    needs: dict[str, dict[str, None]]       # what each target's rules need
    has_recipe: set[str]
    patterns: set[str]                      # the targets of pattern rules and of old suffix rules
    defines: dict[int, str]                 # the lines `define` holds, each with its name
    firsts: list[str]                       # the targets `make` with no target may run


def _words(text: str, variables: Variables) -> list[str]:
    """The words of the targets or prerequisites of a rule, with the variables put in."""
    from untold_writes import UNREAD    # only where a makefile is read: a call that passes loads no such part
    found = [word for reading in _readings(text, variables) for word in reading.split()]
    if any(UNREAD.search(word) or "*" in word or "?" in word or "[" in word for word in found):
        raise _Untold
    return found


def _rules(text: str, variables: Variables) -> _Rules:
    rules = _Rules(text.splitlines(), {}, {}, set(), set(), {}, [])
    owners: list[str] = []          # the targets a recipe line here belongs to
    branches: list[tuple[list[str], list[str]]] = []    # of each open branch: the owners ahead of it, at its arms' ends
    defining, held, at_lines, in_recipe, default_met = "", "", [], False, False
    for at, raw in enumerate(rules.lines):
        if in_recipe or (not held and not defining and raw.startswith("\t") and owners):
            for target in owners:
                rules.of_target[target].add(at)
                rules.has_recipe.add(target)
            in_recipe = _continues(raw)
            continue
        at_lines.append(at)
        if _continues(raw):
            held += raw[:-1].strip() + " "
            continue
        line, held, mine, at_lines = (held + raw.strip()).strip(), "", at_lines, []
        if defining:
            if ENDS_DEFINE.match(line):
                defining = ""
            else:
                rules.defines.update(dict.fromkeys(mine, defining))
            continue
        if found := DEFINES.match(line):
            defining = found.group(1)
        elif not line or line.startswith("#"):
            pass
        elif OPENS_BRANCH.match(line):
            branches.append((owners, []))
        elif line.split()[0] == "else":
            if branches:
                branches[-1][1].extend(owners)
                owners = branches[-1][0]
        elif CLOSES_BRANCH.match(line):
            if branches:                # a line after the branch may belong to the rule of any arm
                before, ends = branches.pop()
                owners = list(dict.fromkeys((*before, *ends, *owners)))
        elif found := DEFAULT_GOAL.match(line):
            rules.firsts.append(found.group(1))
        elif INCLUDE.match(line) or ASSIGNMENT.match(line) or line.split()[0] in DIRECTIVES:
            pass
        elif line.startswith("$"):
            if not ONLY_PRINTS.match(line) or "eval" in line:
                raise _Untold
        else:
            bare = COMMENT.sub("", line)
            while SPAN.search(bare):
                bare = SPAN.sub(lambda span: "_" * len(span.group()), bare)
            found = RULE.match(bare)
            if not found:
                if bare.startswith("."):
                    continue            # `.ONESHELL`, `.DEFAULT_GOAL` set to what is not a word
                raise _Untold
            rest, semicolon, _ = found.group(2).partition(";")
            if ASSIGNMENT.match(rest.strip()):
                continue                # a variable of one target
            targets = _words(line[:found.end(1)], variables)
            if all(SPECIAL_TARGET.fullmatch(target) and target != ".DEFAULT" for target in targets):
                continue                # `.PHONY`, `.PRECIOUS`: what they name is not run for them
            if ":" in rest or "%" in rest:
                raise _Untold           # a static pattern rule
            needed = line[found.start(2):found.start(2) + len(rest)]
            needed_words = [word for word in _words(needed, variables) if word != "|"]
            owners = targets
            for target in targets:
                rules.of_target.setdefault(target, set()).update(mine)
                rules.needs.setdefault(target, {}).update(dict.fromkeys(needed_words))
                if semicolon:
                    rules.has_recipe.add(target)
                if "%" in target:
                    rules.patterns.add(target)
                elif suffixes := SUFFIX_RULE.fullmatch(target):       # `.c.o` is `%.o`, `.sh` needs `name.sh`
                    rules.patterns.add(f"%{suffixes.group(2)}" if suffixes.group(2) else target)
            plain = [target for target in targets if "%" not in target and (not target.startswith(".") or "/" in target)]
            if plain and not default_met:
                rules.firsts.append(plain[0])
                default_met = not branches
    return rules


def _matches(pattern: str, name: str, here: str) -> bool:
    """Whether a pattern rule may make `name`; a pattern with no `%` is a suffix, whose rule makes `name` from `name.sh`."""
    if "%" not in pattern:
        return Path(here, name + pattern).is_file()
    shape = re.escape(pattern).replace("%", ".+")
    return bool(re.fullmatch(shape, name) or ("/" not in pattern and re.fullmatch(shape, os.path.basename(name))))


def _goals(words: Sequence[str], known: set[str]) -> list[str]:
    """The targets a `make` call names; a number no rule makes is the value of `-j 4` or part of `2>&1`. A call told
    to change folder, to take more makefile text or another option with a value is not told."""
    file_options = registry.words_of("make", "reads", "file_options")
    goals: list[str] = []
    for option, value in _arguments(words):
        if not option:
            if not ASSIGNMENT.match(value) and (value in known or not value.isdigit()):
                goals.append(value)
        elif option not in file_options:
            raise _Untold
    return goals


def _calls_unread_make(line: str, known: set[str], unread: dict[str, str]) -> bool:
    """Whether a recipe line may run `make` by a word that is not read: a `$(shell ... make ...)`, or a variable of
    `unread` (its value as written) that names make, or that stands as a command ahead of a target's name."""
    if SHELLED_MAKE.search(line):
        return True
    for found in REFERENCE.finditer(line):
        name = next((group for group in found.groups() if group is not None), None)
        if name not in unread:
            continue
        if NAMES_MAKE.search(unread[name]):
            return True
        handed = re.split(r"[;&|<>]", line[found.end():])[0].split()
        if AT_COMMAND.search(line[:found.start()]) and any(word in known for word in handed):
            return True
    return False


def _made_by(script: str, words: Sequence[str], known: set[str], unread: dict[str, str]) -> list[str]:
    """The targets the `make` calls of a recipe script name in the same makefile ("" for the default one). A `make`
    that is not a call of its own, runs elsewhere or reads another file is not told."""
    found: list[str] = []
    # `xargs make`, `parallel make`: the targets are what it is fed
    handers = registry.names_with_any(("runs_rest", "code"), hands_input=True)
    for line in CONTINUED.sub("", script).split("\n"):
        if _calls_unread_make(line, known, unread):
            raise _Untold
        if not MAKE_WORD.search(line):
            continue
        lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        try:
            tokens = list(lexer)
        except ValueError:
            raise _Untold from None
        moved = False
        for breaks, group in itertools.groupby(tokens, lambda token: bool(token) and set(token) <= set(lexer.punctuation_chars)):
            if breaks:
                continue
            command = list(group)
            at = next((at for at, word in enumerate(command) if os.path.basename(word) in programs()), None)
            if at is not None:
                fed = any(os.path.basename(word) in handers for word in command[:at])
                if moved or fed or named_files(command[at:]) != named_files(words):
                    raise _Untold
                found += _goals(command[at:], known) or [""]
            elif command[0] not in ("echo", "printf") and any(MAKE_WORD.search(word) for word in command):
                raise _Untold
            moved = moved or command[0] == "cd"
    return found


def _reached(words: Sequence[str], here: str, texts: list[tuple[str, str]], variables: Variables) -> list[tuple[str, str]]:
    """`texts` cut down to the recipes the call runs: those of the targets it names, of what they need, of what their
    recipes call `make` for, and of a rule that makes a makefile over. Where that cannot be told, `_Untold`."""
    rules = [_rules(text, variables) for _, text in texts]
    known = {target for each in rules for target in each.of_target}
    patterns = {pattern for each in rules for pattern in each.patterns}
    defaults = [name for each in rules for name in each.firsts]
    named = _goals(words, known)
    if any(goal not in known for goal in named):
        raise _Untold
    remade = [name for name, _ in texts]
    for _, text in texts:
        for line in _rule_lines(text):
            if found := INCLUDE.match(line):
                for name in _words(COMMENT.sub("", found.group(1)), variables):
                    if Path(here, name).exists() and _read(Path(here, name)) is None:
                        raise _Untold
                    remade.append(name)
    # the variables make sets to what is not read, each with its value as written
    unread = {found.group(1): found.group(3) for _, text in texts for line in _rule_lines(text)
              if (found := ASSIGNMENT.match(line)) and found.group(1) not in variables}
    kept: list[set[int]] = [set() for _ in texts]
    done: set[str] = set()
    queue = [*(named or defaults), *(name for name in remade if name in known or any(_matches(p, name, here) for p in patterns))]
    while queue:
        name = queue.pop()
        if name in done:
            continue
        done.add(name)
        if not any(name in each.has_recipe for each in rules) and any(_matches(p, name, here) for p in patterns):
            raise _Untold
        if name not in known and ".DEFAULT" in known:
            raise _Untold
        added: list[str] = []
        for each, mine in zip(rules, kept):
            if new := each.of_target.get(name, set()) - mine:
                mine |= new
                added.append(_filled(recipe_script("\n".join(each.lines[at] for at in sorted(new))), variables))
            queue += each.needs.get(name, {})
        for made in [made for script in added for made in _made_by(script, words, known, unread)]:
            if made and made not in known:
                raise _Untold
            queue += [made] if made else defaults
    # what `define` holds is kept where a reached recipe, or a value it names, names it
    mentioned = "\n".join(each.lines[at] for each, mine in zip(rules, kept) for at in mine)
    names: set[str] = set()
    while new := {name for name in variables if name not in names and re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w.-])", mentioned)}:
        names |= new
        mentioned = "\n".join([mentioned, *(value for name in new for value in variables[name])])
    for each, mine in zip(rules, kept):
        mine |= {at for at, name in each.defines.items() if name in names}
    return [(name, "\n".join(each.lines[at] for at in sorted(mine))) for (name, _), each, mine in zip(texts, rules, kept)]


def recipes_of(words: Sequence[str], here: str, line: str, *, reached_only: bool = False) -> list[tuple[str, str]]:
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
    if reached_only:
        try:
            texts = _reached(words, here, texts, variables)
        except (_Untold, RecursionError):
            pass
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
