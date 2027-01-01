"""A shell or an interpreter handed a process substitution as its script (`bash <(cat run.sh)`,
`python3 <(sed ... f.py)`, `source <(curl ...)`), written once more as the pipe that runs the same code
(`cat run.sh | bash -s`), so that every reader of a command line judges the one as it judges the other. area-guard.py's in_run_order, the writes of the line judged (calls.line) and the sends
(sent_programs) ask.

The command stays as it is and the pipe stands ahead of its pipeline, in a subshell: what a reader takes from the line
as written (a `source`, a redirection) it still takes, and a `cd` inside the substitution stays there. It stands
ahead, not after: these readers take the `)` of a `<( ... )` for the end of a subshell, and lose the folder after it.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

from calls import program_runs
from calls.languages import language_of
from command_inputs import HEADS, PIPES
from shell_commands import Word, _tokens, program_of
from shell_lines import with_line_breaks

#: What a substitution opens with where a command reads it as a file.
OPENING = "<("

#: A word of a command: (the word, where it starts in the line, where it ends).
Spot = tuple[Word, int, int]


def with_scripts_piped(line: str) -> str:
    """`line` with, ahead of each pipeline in which a shell or an interpreter is handed `<(X)` as its script,
    `( X | bash -s -- args )` (`( X | python3 - args )`). As it is where none is, where it cannot be split, and for a substitution that holds a
    heredoc, whose body is read where it stands."""
    if OPENING not in line:
        return line
    places: list[tuple[int, int]] = []
    try:
        tokens = _tokens(line, places=places)
    except ValueError:
        return line
    added: list[tuple[int, str]] = []
    for words, start in _commands(tokens, places):
        if piped := _as_pipe(line, words):
            addition = f"( {piped} ); "
            if not line[:start].endswith(addition):     # a line read a second time holds it already
                added.append((start, addition))
    for start, addition in sorted(added, reverse=True):
        line = line[:start] + addition + line[start:]
    return line


def _commands(tokens: list[tuple], places: list[tuple[int, int]]) -> Iterator[tuple[list[Spot], int]]:
    """(the words of each command, redirections left out; where its pipeline starts, past the keywords that open
    it)."""
    words: list[Spot] = []
    target, opened = False, None
    for token, (start, end) in zip(tokens, places):
        kind = token[0]
        if kind in ("control", "break"):
            if words:
                yield words, opened
                words = []
            if kind == "break" or token[1] not in PIPES:
                opened = None
            continue
        if opened is None and not (kind == "word" and token[1] in HEADS):
            opened = start
        if kind == "word":
            if not target:
                words.append((token[1], start, end))
            target = False
        elif kind == "redirect":
            target = token[1] not in ("<<", "<<-")      # a heredoc's delimiter is no token of its own
    if words:
        yield words, opened


def _as_pipe(line: str, words: list[Spot]) -> str:
    """The pipe that runs what the command runs, where it is a shell or an interpreter handed `<(X)` as its script;
    "" where it is not."""
    program = program_of([word for word, _, _ in words])[0]
    first = len(words) - len(program)
    if not program or [word for word, _, _ in words[first:]] != list(program):
        return ""
    found = program_runs.run_of(list(program), ".", None)
    # `source` and `.` are read as a shell by program_runs and stand in no language table
    if found is None or found[0] != "shell" and language_of(program[0]) is None or not found[1].startswith(OPENING):
        return ""
    at = len(words) - len(found[2]) - 1
    raw = [line[start:end] for _, start, end in words]
    if not raw[at].startswith(OPENING):
        return ""                       # quoted: the name of a file
    code = raw[at][len(OPENING):-1]
    if "<<" in code.replace("<<<", ""):
        return ""
    code = with_line_breaks(code).strip(" \t\n;&")
    if not code:
        return ""
    if os.path.basename(program[0]) in ("source", "."):
        shell = [*raw[:first], "bash", "-s", "--"]
    else:
        before = raw[:at - 1] if raw[at - 1] == "--" else raw[:at]
        shell = [*before, *(["-s", "--"] if found[0] == "shell" else ["-"])]
    return f"{code} | {' '.join([*shell, *raw[at + 1:]])}"
