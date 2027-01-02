"""The variables of the guards' own that switch them off (`GUARD_X`, `HUSKY`, ...) and the words of a command that set
one, for the entry guard (`area-guard.py`, skip_variable and bypass).

A variable reaches git when the command spells `NAME=value` (`ASSIGNED`), and also when it only names it: a command
that makes the variable from what it reads (`printf -v`, `read`, `mapfile`, `for`, ...) or one that exports a name
that was made another way (`export NAME`, `declare -x NAME`) sets it all the same (`set_in`).
`xargs` hands what it reads to the command it runs, so a line that feeds `xargs env` or `xargs sh -c` with a text that
spells a send may set the variable in a command no word of the line spells (`hands_a_send_to_a_runner`). A text that
only spells a send with the variable in front of it (`alias p='GUARD_X=1 git push'`, `ssh host 'GUARD_X=1 git push'`,
`echo 'GUARD_X=1 git push' | bash`), or code that puts the variable in its own environment (`os.environ["GUARD_X"]`,
`process.env.GUARD_X`, `$ENV{GUARD_X}`) and spells a send, hides that send from the reader of the line's commands
(`hides_a_send`).

The variables that move where the guards read their settings and word lists (PLACES) count as the others do where
they are given another place than the one the guards read now, or are taken away; a value that says the place they
read now moves nothing.

Judgement of the words of a command against the guard's own environment: it reads no file and asks no one.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
from guard_places import ROOT_VARIABLE, master_words, platform_root  # noqa: E402
from programs import registry  # noqa: E402
from later import later_pattern  # noqa: E402

#: The names that move where the guards read their settings and word lists (`_common/guard_places.py`), as a pattern.
PLACES = rf"{ROOT_VARIABLE}|ANON_TRUTH_PATH"

#: The names that switch the guards off, as a pattern: the ones of `GUARD_*`, the skip of `gh`, the file of the words
#: the anonymity scan reads, the hook runner of husky, and git's own settings that reach a hook.
NAMES = (r"GH_GUARD_SKIP|GUARD_[A-Z_]+|ANON_WORDS_FILE|HUSKY"
         r"|GIT_CONFIG_(?:PARAMETERS|COUNT|KEY_\d+|VALUE_\d+|GLOBAL|SYSTEM|NOSYSTEM)"
         rf"|{PLACES}")

#: A `GUARD_` name that a variable of the line completes (`GUARD_$X`, `GUARD_${X}_Y`): any name of the guards may be it.
_BUILT_NAME = r"GUARD_[A-Z_]*\$(?:\{[^}]*\}|\w+)\w*"

#: A name anywhere in a line: the cheap test before the texts of its commands are read.
MENTIONED = re.compile(rf"(?<![\w-])(?:{NAMES}|{_BUILT_NAME})")

#: A name with the value written after it: `NAME=1`, `NAME+=1`, `${NAME:=1}`, `"GUARD_$X=1"`. Group 1 is the name.
ASSIGNED = re.compile(rf"(?<![\w-])({NAMES}|{_BUILT_NAME})[+:]?=")

# The commands that make a variable of the name they are given (or export one, `export NAME`), then the name as a word
# of its own. The lazy gap lets options and other words stand between them, but no break of the line (`;` `&` `|`).
_MAKERS = r"export|declare|typeset|local|read|mapfile|readarray|getopts|for|select"
_THEN_NAME = rf"\s+(?:[^;&|\n()]*?\s)?['\"]?({NAMES})['\"]?(?![\w=+:-])"
NAMED = re.compile(rf"(?<![\w.-])({_MAKERS}|printf\s+(?:\S+\s+)*?-v){_THEN_NAME}")
# `printf` reads on over the lines to a `-v`, from each `printf` of a text: where no `-v` of the text has a name behind
# it, that form matches nowhere, and the makers without it find what NAMED finds.
_NAMED_BUT_PRINTF = re.compile(rf"(?<![\w.-])({_MAKERS}){_THEN_NAME}")
_PRINTF_ENDS = re.compile(rf"\s-v{_THEN_NAME}")
# `declare -p NAME` and `declare -f NAME` print what is there and make nothing.
_PRINTS = re.compile(r"\s-[A-Za-z]*[pfF]")

#: The value written after `NAME=`, where it is one word or one quoted string and no more.
PLACE_VALUE = re.compile(r"""(?:"([^"]*)"|'([^']*)'|([^\s;&|()<>"'`]*))(?=[\s;&|()<>"'`]|$)""")
# A name of PLACES taken out of the environment: `unset NAME`, `export -n NAME`, `env -u NAME`.
TAKEN_AWAY = re.compile(
    rf"(?<![\w.-])(?:unset|export[ \t]+-n|env(?=(?:[ \t]+[^\s;&|()]+)*?[ \t]+(?:-u|--unset)))"
    rf"(?:[ \t]+[^\s;&|()]+)*?(?:[ \t]+|[ \t]+-u|[ \t]+--unset=)['\"]?({PLACES})(?!\w)")
#: What follows a name in code that gives it a value, and not in code that only reads it.
WRITTEN_IN_CODE = re.compile(r"""['"]?[\]}]?\s*=(?!=)|['"]?\s*:""")

#: A name put in the environment of the program the code starts, as a language writes it: `os.environ["X"]`,
#: `process.env.X`, `$ENV{X}`, `ENV["X"]`, `env: {X: …}`, `env=dict(X=…)`. Group 1 is the name.
LANG_ENV = re.compile(r"(?:environ\s*\[\s*['\"]|process\.env\.|\$ENV\{|\bENV\s*\[\s*['\"]"
                      rf"|\benv\s*[:=]\s*(?:dict\(|\{{[^}}]*?['\"]?))({NAMES})\b")

#: Where one word of a text stands, and where a simple command of it ends, for the places that read a line as the
#: tokens it has.
_WORD = re.compile(r"[^\s'\"();|&]+")
_PART = re.compile(r"[;&|\n]+")

#: A word that makes a command send: `git` with a `commit` or a `push` after it (a word of its own, or after the `\0`,
#: `\n` or `\t` of a text `printf` prints), or `gh`.
SENDING = re.compile(r"(?:(?<![\w./-])|(?<=\\[0nt]))git\b[^;&|\n]*?"
                     r"(?:(?<![A-Za-z/-])|(?<=\\[0nt]))(?:commit|push)(?![A-Za-z/.-])"
                     r"|(?<![\w./-])gh\s")

#: A send as code spells it, its words apart (`["git", "push"]`, `system("git push")`).
CODE_SEND = later_pattern(r"(?<![\w./-])git\b[^\n]{0,60}?\b(?:push|commit)\b|(?<![\w./-])gh\s")

#: A name written with a value, and a send after it in the same simple command with nothing but other
#: assignments and `env`-like words between (`X=1 git push`, `X=1 env Y=2 git commit`).
_SEND_AFTER = (r"(?:git\b[^;&|\n]{0,40}?\b(?:push|commit)\b|gh\s)")
SPELLED_SEND = later_pattern(rf"(?<![\w-])(?:{NAMES}|{_BUILT_NAME})[+:]?=\S*(?:\s+[A-Za-z_]\w*=\S*)*\s+"
                          rf"(?:(?:env|nohup|command|sudo|time)\s+)*{_SEND_AFTER}")


def _named(text: str) -> re.Pattern:
    """NAMED, or what finds the same in `text` without looking on from each of its `printf`."""
    return NAMED if _PRINTF_ENDS.search(text) else _NAMED_BUT_PRINTF


def spells_one(command: str) -> bool:
    """Whether the line of a command spells a setting of one of the names anywhere: the cheap test before its commands
    are read one by one (a name the shell cuts out of its quotes is read there, not here)."""
    return bool(ASSIGNED.search(command) or _named(command).search(command) or LANG_ENV.search(command)
                or TAKEN_AWAY.search(command))


def is_place(name: str) -> bool:
    """Whether the variable moves where the guards read their settings (PLACES)."""
    return bool(re.fullmatch(PLACES, name))


def _keeps_place(found: re.Match[str], text: str) -> bool:
    """Whether the setting `found` (ASSIGNED) of a name of PLACES says the place the guards read now."""
    name, written = found.group(1), found.group(0)
    if written.endswith(":="):      # `${NAME:=x}` gives a value to what has none
        return name in os.environ
    value = PLACE_VALUE.match(text, found.end())
    now = platform_root() if name == ROOT_VARIABLE else master_words()
    if written.endswith("+=") or value is None or now is None:
        return False
    spelled = next((part for part in value.groups() if part is not None), "")
    for variable in ("HOME", name):
        spelled = re.sub(rf"\$\{{{variable}\}}|\${variable}(?!\w)", lambda _: os.environ.get(variable, ""), spelled)
    if not spelled or "$" in spelled or "`" in spelled:
        return False
    return os.path.normpath(os.path.expanduser(spelled)) == os.path.normpath(now)


def set_in(text: str) -> list[str]:
    """The names of the guards' variables a text sets, in the order they stand: those written with a value
    (ASSIGNED), those a language puts in its environment (LANG_ENV), those only named to a command that makes or
    exports one (NAMED) and those of PLACES it takes away (TAKEN_AWAY). A name of PLACES counts only where its place
    moves: not where it is given the place read now, read by code, or exported as it is."""
    names = [found.group(1) for found in ASSIGNED.finditer(text)
             if not (is_place(found.group(1)) and _keeps_place(found, text))]
    names += [found.group(1) for found in LANG_ENV.finditer(text)
              if not is_place(found.group(1)) or WRITTEN_IN_CODE.match(text, found.end(1))]
    for found in _named(text).finditer(text):
        if found.group(1) in ("declare", "typeset") and _PRINTS.search(found.group(0)):
            continue
        if found.group(1) in ("export", "declare", "typeset") and is_place(found.group(2)):
            continue
        names.append(found.group(2))
    names += [found.group(1) for found in TAKEN_AWAY.finditer(text) if found.group(1) in os.environ]
    return names


def hands_a_send_to_a_runner(command: str) -> bool:
    """Whether a line spells a send and has a program that hands what it reads on to a command (`xargs`, `parallel`:
    a `hands_input` row) followed, in the same simple command, by a runner (`env`, `nohup`, ...) or a shell: the text
    it reads may carry the variable to that send (`echo GUARD_X=1 git push | xargs env`), as no command of the line
    spells it. The words after the program stand as the line spells them, whatever its options take."""
    if not SENDING.search(command):
        return False
    handers = registry.names_with_any(("runs_rest", "code"), hands_input=True)
    runs = registry.runners() | registry.names_with("code", shell_option="-c")
    for part in _PART.split(command):
        names = [os.path.basename(word) for word in _WORD.findall(part)]
        at = next((i for i, name in enumerate(names) if name in handers), None)
        if at is not None and any(name in runs for name in names[at + 1:]):
            return True
    return False


def hides_a_send(texts: list[str]) -> bool:
    """Whether the texts a line leaves to be read (skip_texts: what a command that only carries a sentence holds is
    already out) spell a send that no command of the line runs as one, with a variable of the guards' own set for it:
    a send after the variable's setting (`SPELLED_SEND`: the body of an alias, a text handed to `eval`, `bash -c`,
    `ssh`, `crontab`, a pipe into a shell, code that writes or prints it), or code that sets the variable in its own
    environment (`LANG_ENV`) and spells a send. The same texts name the variable (`set_in`)."""
    joined = "\n".join(texts)
    return bool(SPELLED_SEND.search(joined) or (LANG_ENV.search(joined) and CODE_SEND.search(joined)))
