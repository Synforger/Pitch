"""How one reading of the file a call runs is taken: the code of the file, with the words handed to it.

A reading is (the program the readers read the code as, the code, the words after the file). The code is the
file as the disk holds it, or, when a command line is being judged (calls.line), with what that line
writes there added. A shell given its code on standard input by a heredoc, a here-string or a pipe from
`cat`, `echo` or `printf` runs that text. A file the line writes in a way that holds no text in it (a
download, `sed -i`) is read as the disk holds it. What is not read: a file larger than texts.MAX_BYTES,
one that is not text (a compiled AppleScript), and what the code imports or starts in turn.
"""

from __future__ import annotations

import functools
import os
from pathlib import Path

import code_options
from calls import program_runs, texts
from calls.call import Call
from calls.languages import kind_row
from calls.line import Line, current
from shell_commands import for_shell

Reading = tuple[str, str, tuple[str, ...]]


def reading_of(call: Call, line: Line | None) -> Reading | None:
    """The reading of the file `call` runs with what `line` writes and feeds (as the disk alone holds it
    when `line` is None), or None when no such code is found.

    Read once a call of the hook (see texts.text)."""
    # beside its letters, a word of the reader of shell_commands says whether the shell fills it in, which decides
    # what is written out of it (destination_words.with_line_values); a plain word counts as filled
    filled = tuple(getattr(word, "expands", True) for word in call.words)
    found = _reading(call.words, call.cwd, call.fed, filled, line, current())
    if found is None:
        return None
    program, text, handed = found
    # the caller's own words: two that are spelled alike may differ in how the shell fills them in
    return program, text, tuple(call.words[len(call.words) - handed:])


@functools.lru_cache(maxsize=None)
def _reading(words: tuple[str, ...], cwd: str, fed: tuple[str, ...], _filled: tuple[bool, ...], line: Line | None,
             _judged: Line | None) -> tuple[str, str, int] | None:
    """reading_of, with how many of the last words are handed to the file in the place of the words. `_filled` and
    `_judged` are what program_runs reads beside its arguments: which words the shell fills in (words that are
    spelled alike are equal as keys) and the line being judged."""
    call = Call(words, cwd, fed)
    found = program_runs.run_of(list(call.words), call.cwd, line)
    if found is None:
        return None
    kind, name, arguments = found
    if name == program_runs.STDIN or texts.closes_heredoc(name, call.cwd, line):
        if call.fed:    # a word among them that is no file (`sed s/a/a/ f`) hides none of the files beside it
            fed = [read for file in call.fed
                   if (read := texts.text(file, call.cwd, line, kind == "shell")) is not None]
        else:
            fed = texts.fed_texts(kind, line)
        text = None if not fed or None in fed else "\n".join(fed)
    else:
        text = texts.text(name, call.cwd, line, kind == "shell")
    if text is None or code_options.takes_program(kind) and not code_options.calls_shell(kind, text):
        return None
    if kind == "shell":
        text = for_shell(_shell_of(call.words[0], name, text), text)
    return (kind_row(kind)["read_as"], text, len(arguments))


def _shell_of(program: str, name: str, text: str) -> str:
    """The shell that runs `text`: `program`, which the call starts, or zsh where that is the file itself, run by its
    name, and its first line asks for it."""
    first = text.partition("\n")[0]
    if program == name and first.startswith("#!") and any(os.path.basename(word) == "zsh" for word in first[2:].split()):
        return "zsh"
    return program


def file_named(call: Call, line: Line | None) -> Path | None:
    """The one file the code `call` runs is read from -- the file handed to the program, or the one
    fed on its standard input -- or None for no file, and for several fed."""
    found = program_runs.run_of(list(call.words), call.cwd, line)
    if found is None:
        return None
    name = found[1]
    if name == program_runs.STDIN or texts.closes_heredoc(name, call.cwd, line):
        if len(call.fed) != 1:
            return None
        name = call.fed[0]
    return texts.resolved(name, call.cwd)
