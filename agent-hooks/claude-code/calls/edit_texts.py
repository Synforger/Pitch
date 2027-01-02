"""What an edit in place puts into the files it is handed (`sed -i`, `perl -i -pe`), for the reading of a file the
same command line runs (calls.line_writes): the replacement of each `s`, and the text `a`, `i` and `c` put in.
Whether the edit finds anything to change is not asked, so each is a text the file may hold. What a script in a file
(`sed -f`) or other Perl (`print`, `.=`) puts in is not read."""

from __future__ import annotations

import re
from collections.abc import Iterator

import code_options
from shell_commands import Word

SEDS = frozenset({"sed", "gsed"})
SED_IN_PLACE = re.compile(r"--in-place.*|-[A-Za-z]*i.*")
#: `-i` in a bundle of Perl's: behind its letters that take no word (`-pi`, `-0pi`), so that `-Mstrict` is none.
PERL_IN_PLACE = re.compile(r"-[pnlaswW0-9]*i.*")
#: A `-e` of sed's, with the script in the same word where one follows it.
SED_SCRIPT = re.compile(r"-[nErsz]*e(.*)", re.S)
#: A suffix for the copy BSD's `sed -i` keeps, handed as a word of its own.
SUFFIX = re.compile(r"\.[\w~-]+")
PERL_SUBSTITUTION = re.compile(r"(?<![\w$@%&>-])s([^\w\s;,)=])")
PAIRS = {"{": "}", "(": ")", "[": "]", "<": ">"}
#: The flags of sed's `s`; `w` takes the rest of the line for a file's name.
FLAGS = re.compile(r"[0-9gpiIemM]*(?:w[^\n]*)?")
#: The text of `a`, `i` and `c`, past the backslash and the newline it may stand behind.
TEXT = re.compile(r"[ \t]*\\?\n?[ \t]*((?:\\[\s\S]|[^\\\n])*)")
END_OF_COMMAND = re.compile(r"[;\n}]")


def put_by(program: str, args: list[Word]) -> tuple[list[str], list[Word]]:
    """(the texts the command puts in, the files it edits); neither for a command that edits nothing in place."""
    if program in SEDS:
        return _of_sed(args)
    return _of_perl(program, args) if program == "perl" else ([], [])


def _of_sed(args: list[Word]) -> tuple[list[str], list[Word]]:
    if not any(SED_IN_PLACE.fullmatch(word) for word in args):
        return [], []
    scripts: list[str] = []
    operands: list[Word] = []
    from_file = False
    words = iter(args)
    for word in words:
        if found := SED_SCRIPT.fullmatch(word):
            scripts.append(found[1] or str(next(words, "")))
        elif word == "--expression":
            scripts.append(str(next(words, "")))
        elif word.startswith("--expression="):
            scripts.append(word.partition("=")[2])
        elif word in ("-f", "--file"):
            from_file = True
            next(words, None)
        elif word and not word.startswith("-"):     # an empty word is the suffix of no copy
            operands.append(word)
    if operands and SUFFIX.fullmatch(operands[0]):
        del operands[0]
    if not scripts and not from_file and operands:
        scripts = [str(operands.pop(0))]
    return [text for script in scripts for text in _sed_texts(script)], operands


def _of_perl(program: str, args: list[Word]) -> tuple[list[str], list[Word]]:
    if not any(PERL_IN_PLACE.fullmatch(word) for word in args):
        return [], []
    code = code_options.code_words(program, args)
    separate = {handed.at for handed in code if not handed.attached}
    files = [word for at, word in enumerate(args) if at not in separate and not word.startswith("-")]
    return [text for handed in code for text in _perl_texts(handed.text)], files


def _sed_texts(script: str) -> Iterator[str]:
    at = 0
    while at < len(script):
        char = script[at]
        if char in "/\\":       # an address: `/re/`, `\%re%`
            at += char == "\\"
            _, at = _field(script, at + 1, script[at:at + 1])
        elif char in "sy" and at + 1 < len(script):
            delimiter = script[at + 1]
            _, at = _field(script, at + 2, delimiter)
            text, at = _field(script, at, delimiter)
            if char == "s":
                yield text
            at = FLAGS.match(script, at).end()
        elif char in "aic":
            found = TEXT.match(script, at + 1)
            yield re.sub(r"\\([\s\S])", lambda escape: _escaped(escape[1]), found[1])
            at = found.end()
        elif char in " \t\r\n;{}!,+~$IM" or char.isdigit():
            at += 1
        else:                   # another command: to its end
            found = END_OF_COMMAND.search(script, at + 1)
            at = found.start() if found else len(script)


def _perl_texts(code: str) -> Iterator[str]:
    for found in PERL_SUBSTITUTION.finditer(code):
        delimiter = found[1]
        _, at = _field(code, found.end(), delimiter)
        if delimiter in PAIRS:      # `s{…}{…}`: the replacement opens its own
            at = len(code) - len(code[at:].lstrip())
            delimiter, at = code[at:at + 1], at + 1
        if delimiter:
            yield _field(code, at, delimiter)[0]


def _escaped(char: str) -> str:
    return "\n" if char in "n\n" else "\t" if char == "t" else char


def _field(script: str, at: int, delimiter: str) -> tuple[str, int]:
    """(the field that starts at `at` and ends at `delimiter`, or at what closes it; where what follows it starts)."""
    closing = PAIRS.get(delimiter, delimiter)
    taken: list[str] = []
    depth = 0
    while at < len(script):
        char = script[at]
        if char == "\\" and at + 1 < len(script):
            taken.append(_escaped(script[at + 1]))
            at += 2
            continue
        if char == closing and not depth:
            return "".join(taken), at + 1
        if closing != delimiter:
            depth += (char == delimiter) - (char == closing)
        taken.append(char)
        at += 1
    return "".join(taken), at
