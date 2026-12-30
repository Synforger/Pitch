"""The words a call hands a file of code, put into the code: the reading of a script that writes where its
arguments say (area-guard.py's script_argument_orders). Pure: it reads no file.

The guard reads a script as the code written into the command, and a word handed to it is no path
that code names. A script given what the agent may not write (the guard's settings, a session's
transcript, the folder of transcripts) is read again with its arguments in place: a shell script's
`$1`..`$9`, `$@`, `$*`, `${1:-x}`, a loop over them and a `shift` (`shell_variants`), a Python file's
`sys.argv` (`python_written`, `python_runs`, `python_writes_where_unknown`; code_writes.python reads
the code). The code of an interpreter the guard has no reading of (`writes_where_told`) writes the
words when it uses its arguments and spells a call that writes.

A shell script is also read with its own place and the words it was handed written out
(`with_own_place`), so that what it runs by them (`python3 "$(dirname "$0")/x.py"`, `python3 "$1/x.py"`)
is read as the same call typed.
"""

from __future__ import annotations

import os
import re
import shlex
from collections.abc import Sequence
from pathlib import Path

import code_options
import code_writes
import opened_loops
from calls.shell_assignments import HeldValues
from calls.source import Source
from programs import registry

#: A positional parameter of a shell script: `$1` `${1}` `${1:-x}` `${1=x}` `$@` `${@}` `$*` `${@:2}`.
POSITIONAL = re.compile(
    r"\$(?:(?P<digit>[1-9])|\{(?P<braced>[1-9])(?::?(?P<operator>[-=])(?P<default>[^}]*))?\}"
    r"|(?P<all>[@*])|\{(?P<every>[@*])(?::(?P<from>\d+))?\})")
#: A `$` kept from the shell that reads the text: an odd number of `\\` stands before it.
ESCAPED_DOLLAR = re.compile(r"(?<!\\)(?:\\\\)*\\\$")
#: `"$@"`: each word is a word of its own, whatever it holds.
QUOTED_EACH = re.compile(r'"\$(?:@|\{@\})"')
#: A word that needs no quoting wherever it stands in a command line.
PLAIN_WORD = re.compile(r"[\w@%+=:,./~-]+")
#: `shift` or `shift 2` standing alone on a line.
SHIFT_LINE = re.compile(r"\s*shift(?:\s+(\d+))?\s*;?\s*")
#: `for f in <list>; do` and `for f; do` (a loop over the arguments themselves).
FOR_LOOP = re.compile(r"\bfor\s+(?P<variable>\w+)(?:\s+in\s+(?P<list>[^;\n]*?))?\s*(?:;|\n)\s*do\b")
#: What takes a shell script's words where they cannot be read from the text.
UNREADABLE = re.compile(r"\bgetopts?\b|\bset\s+--|\$\{!|\beval\b")
#: Words that open and close a block of shell: a `shift` inside one runs a number of times the text does not say.
BLOCK_OPENS = re.compile(r"\b(?:do|then|case)\b|\{|\(\)")
BLOCK_CLOSES = re.compile(r"\b(?:done|fi|esac)\b|\}")


#: A shell script's own path (`$0`, `${BASH_SOURCE[0]}`) and its folder (`${0%/*}`).
OWN_PATH = re.compile(r"\$(?:0(?!\d)|BASH_SOURCE\b|\{(?:0|BASH_SOURCE(?:\[0\])?)(?P<folder>%/\*)?\})")
#: A folder written as one word, quoted or not, that nothing is left to fill in.
_WRITTEN = r'''(?:"(?P<quoted>[^"$`]*)"|(?P<bare>[^\s"'$`();&|<>]+))'''
#: `$(dirname <written>)`.
DIRNAME = re.compile(r"\$\(\s*dirname\s+(?:--\s+)?" + _WRITTEN + r"\s*\)")
#: `$(cd <written> && pwd)`: the folder itself.
ENTERED = re.compile(r"\$\(\s*cd\s+(?:-P\s+)?(?:--\s+)?" + _WRITTEN
                     + r"(?:\s*>\s*/dev/null(?:\s+2>&1)?)?\s*(?:&&|;)\s*pwd(?:\s+-P)?\s*\)")
#: A line that sets one variable and does nothing else: its name and the value, quoted or not.
SETS = re.compile(r'''\s*(?:(?:export|readonly|local)\s+)?(?P<name>[A-Za-z_]\w*)=''' + _WRITTEN + r"\s*;?\s*")
#: What moves a script's words on, or takes them where the text does not say.
MOVES_WORDS = re.compile(r"\bshift\b")
#: A function a script defines: its `$1` is the function's own.
DEFINES_FUNCTION = re.compile(r"\(\s*\)\s*[{(]|\bfunction\s+\w")


def with_own_place(code: str, file: Path, words: Sequence[str]) -> str:
    """The shell script read from `file` with its own path, the folder taken from it and, where the text says which
    is which, the words it was handed written out. A positional parameter no word was handed for stays as written:
    an empty one could turn `"$2"/*` into `/*`. An `awk` line keeps its own `$0` and `$1`."""
    lines = code.splitlines(keepends=True)
    handed = list(words)
    if MOVES_WORDS.search(code) or UNREADABLE.search(code) or DEFINES_FUNCTION.search(code):
        handed = []
    own = str(file)
    for number, line in enumerate(lines):
        if re.search(r"\bawk\b", line):
            continue
        if PLAIN_WORD.fullmatch(own):
            line = OWN_PATH.sub(lambda found: os.path.dirname(own) if found["folder"] else own, line)
        lines[number] = _given(line, handed)
    return _set_from_own_place(code, _folders_worked_out("".join(lines)))


def handed_calls(held: HeldValues, at: int, before: Sequence[str], call: Sequence[str]) -> list[list[str]]:
    """The calls the command `at` of a line makes of `call`, a program and its words, with what the line spells
    written out: a word that uses a variable as each value it may hold (the script's own path too), and the words
    `xargs` (among `before`, what stands ahead of the program) reads from an `echo` or a `printf`. Code handed by
    an option (`-c`) stays as typed: it is a command line of its own, or a language's."""
    code = {each.at + 1 for each in code_options.code_words(os.path.basename(call[0]), list(call[1:]))}
    out: list[list[str]] = []
    for made in held.xargs_calls(at, before, call) or [list(call)]:
        out += held.variants(made, keep=code)
    return out[:opened_loops.MOST_COMMANDS]


def shell_variants(source: Source) -> tuple[list[str], bool]:
    """(the script written out with the words in place, once for each word a loop over the arguments
    takes, whether the script uses its arguments in a way the text does not say).

    `$1`..`$9` are the n-th word (empty when there is none; `${1:-x}` is `x` then), `$@` and `$*` all of
    them, `${@:n}` those from the n-th. A `shift` on a line of its own at the top of the script moves the
    words on from there. A `shift` inside a block, `getopts`, `set --`, `${!n}` and `eval` take the
    words where the text does not say: the second value is True.

    A `\\$1` is not this shell's: it is handed on, and the script is written out with it kept. The shell
    it is handed to is often given the same words (`bash -c "rm \\$1" _ "$1"`), which no reading follows,
    so the script is also written out with it filled: what is written is not lost, and a send whose
    folder the other shell names stays untold."""
    code, words = source.text, list(source.arguments)
    texts: list[str] = []
    unreadable = False
    for keep_escaped in ([True, False] if ESCAPED_DOLLAR.search(code) else [True]):
        filled, shifted_in_a_block = _without_shifts(code, words, keep_escaped)
        texts.append(filled)
        unreadable = shifted_in_a_block or bool(UNREADABLE.search(code))
        for loop in FOR_LOOP.finditer(filled):
            listed = loop.group("list")
            if listed is not None and not _loops_over_words(listed, words):
                continue
            try:
                items = shlex.split(listed) if listed is not None else list(words)
            except ValueError:
                return texts, True
            variable = re.escape(loop.group("variable"))
            for item in items:
                texts.append(re.sub(rf"\$\{{{variable}\}}|\${variable}\b",
                                    lambda found: found[0] if keep_escaped and _escaped(found) else _spelled(item),
                                    filled))
    return texts, unreadable


def python_written(source: Source) -> str:
    """The source of every part of a Python file that can name a file it writes, with `sys.argv[n]` written
    out as the word the call hands it (code_writes.python.written_with_arguments)."""
    return code_writes.python.written_with_arguments(source.text, list(source.arguments))


def python_runs(source: Source) -> list[str]:
    """The command lines a Python file runs, with `sys.argv[n]` written out as the word the call hands it."""
    return code_writes.python.commands_run(code_writes.python.with_arguments(source.text, list(source.arguments)))


def python_writes_where_unknown(source: Source) -> bool:
    """Whether a Python file writes somewhere its code alone does not say, once handed the call's words."""
    return code_writes.python.writes_where_unknown(source.text, list(source.arguments))


def uses_arguments(source: Source) -> bool:
    """Whether code of an interpreter the guard has no reading of takes its arguments."""
    pattern = registry.regex(source.program, "code", "uses_arguments")      # how the interpreter's code takes its arguments
    return pattern is not None and bool(pattern.search(source.text))


def writes_where_told(source: Source) -> bool:
    """Whether code of an interpreter the guard has no reading of takes its arguments and spells a
    call that writes a file or runs a program: then it may write any word it is handed."""
    pattern = registry.regex(source.program, "code", "writes_calls")      # the spellings of a call that writes a file or runs a program
    return uses_arguments(source) and pattern is not None and bool(pattern.search(source.text))


def candidates(words: Sequence[str]) -> list[str]:
    """What each word may name: the word, and what follows an `=` in it (`--out=<path>`)."""
    return [part for word in words for part in (word, word.partition("=")[2]) if part]


def _spelled(word: str) -> str:
    """The word as one shell word. An apostrophe is written `'\\''`, not `'"'"'`: the double quote of that spelling
    would end a string the word is put into (`echo "stopped: $1"`), and the line after it would be read wrongly."""
    return word if PLAIN_WORD.fullmatch(word) else "'" + word.replace("'", "'\\''") + "'"


def _escaped(match: re.Match[str]) -> bool:
    """Whether the `$` the match starts at is kept from the shell reading the text: an odd number of `\\` before
    it. It stays for whatever reads it next (`bash -c "cd \\$1"` hands its own shell a `$1`)."""
    before = match.string[:match.start()]
    return (len(before) - len(before.rstrip("\\"))) % 2 == 1


def _filled(text: str, words: list[str], keep_escaped: bool) -> str:
    """The text with each positional parameter written out from `words`; with `keep_escaped`, a `\\$1` stays."""
    def fill(match: re.Match[str]) -> str:
        if keep_escaped and _escaped(match):
            return match[0]
        number = match["digit"] or match["braced"]
        if number:
            given = words[int(number) - 1] if int(number) <= len(words) else ""
            if match["operator"] and not given:
                return match["default"]
            return _spelled(given) if given else ""
        start = int(match["from"] or 1) - 1 if match["every"] else 0
        return " ".join(_spelled(word) for word in words[start:])

    return POSITIONAL.sub(fill, QUOTED_EACH.sub(lambda _: " ".join(_spelled(word) for word in words), text))


def _given(text: str, words: list[str]) -> str:
    """The text with the positional parameters that `words` hold written out, and every other one as it was, one kept
    from this shell (`\\$1`) too."""
    if not words:
        return text

    def fill(match: re.Match[str]) -> str:
        if _escaped(match):
            return match[0]
        number = int(match["digit"] or match["braced"] or 0)
        if not number:
            return _filled(match.group(0), words, keep_escaped=True)
        return _spelled(words[number - 1]) if number <= len(words) and words[number - 1] else match.group(0)

    return POSITIONAL.sub(fill, QUOTED_EACH.sub(lambda _: " ".join(_spelled(word) for word in words), text))


def _folders_worked_out(text: str) -> str:
    """The text with each `$(dirname <path>)` and `$(cd <folder> && pwd)` of a written path replaced by the folder,
    the inner ones first."""
    def written(match: re.Match[str]) -> str:
        return match["quoted"] if match["quoted"] is not None else match["bare"]

    while True:
        worked = DIRNAME.sub(lambda match: _spelled(os.path.dirname(written(match)) or "."), text)
        worked = ENTERED.sub(lambda match: _spelled(written(match)), worked)
        if worked == text:
            return text
        text = worked


def _set_from_own_place(code: str, written: str) -> str:
    """`written` (the script `code` with its place and words written out) with the variables set from them written
    out too: `HERE=<folder>` and then `$HERE/x.py`. Only a variable the script sets once, on a line of its own, whose
    value the writing out changed: every other one is read as the script spells it."""
    lines = written.splitlines(keepends=True)
    as_spelled = code.splitlines(keepends=True)
    values: dict[str, str] = {}
    for number, line in enumerate(lines):
        for name, value in values.items():
            line = re.sub(rf"\$\{{{name}\}}|\${name}(?!\w)", lambda _: value, line)
        lines[number] = line
        found = SETS.fullmatch(line.rstrip("\n"))
        if found is None or (number < len(as_spelled) and lines[number] == as_spelled[number]):
            continue
        name = found["name"]
        if len(re.findall(rf"(?<![\w$]){name}=", code)) == 1:
            values[name] = found["quoted"] if found["quoted"] is not None else found["bare"]
    return "".join(lines)


def _without_shifts(code: str, words: list[str], keep_escaped: bool) -> tuple[str, bool]:
    """(the script with each `shift` at its top level applied to what follows it, and whether one sits
    inside a block). The words of each stretch are written out here; the rest of the text is not touched."""
    depth, left, out, inside = 0, list(words), [], False
    for line in code.splitlines():
        shift = SHIFT_LINE.fullmatch(line)
        if shift and depth == 0:
            left = left[int(shift.group(1) or 1):]
            continue
        inside = inside or bool(re.search(r"\bshift\b", line))
        out.append(_filled(line, left, keep_escaped))
        depth += len(BLOCK_OPENS.findall(line)) - len(BLOCK_CLOSES.findall(line))
        depth = max(depth, 0)
    return "\n".join(out), inside


def _loops_over_words(listed: str, words: list[str]) -> bool:
    """Whether the list a loop runs over (with the words already written in) holds one of them."""
    try:
        return any(item in words for item in shlex.split(listed))
    except ValueError:
        return True
