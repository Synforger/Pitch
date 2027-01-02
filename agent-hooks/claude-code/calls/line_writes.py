"""What a command line writes from text it holds, and what it feeds a program on standard input, for
the readers of a file the command runs.

A command can write a file and run it in the same line (`cat > fix.py <<'EOF' ... EOF`, then
`python3 fix.py`), copy one and run the copy, or hand a shell its code on standard input
(`bash <<'EOF'`). The guard reads a file it runs from the disk (calls.texts), so what the same
command writes first, and what it feeds a shell, has to be read in its place. This reads the command
line, in order, for:

- the text `cat` (a heredoc or here-string given to it), `echo` and `printf` print, written to a file
  by `>` or `>>`, or through `tee`, which also passes it on (`printf` with `%s`, `%b`, `%d` and `%%`; any other
  conversion leaves the text unread), and what the commands of a `( )` or `{ }` print, as one;
- a file `cp`, `mv`, `install`, `ditto` or `rsync` puts under another name, and the files `cat` prints into a
  file: the content is the source's, read where calls.texts reads (the disk, and what this command writes first).
  A destination the line takes away first (`rm -rf out; cp -R pkg out`) is read under its own name too, as the
  copy may make it anew;
- the files any other command but an interpreter is handed, reads with `<` or gets through a pipe, `( )` or `{ }`,
  into the file that gets its output: each is read there as all of it (_taken_from). An interpreter that runs code
  of the line over each line of its files (`perl -pe`, `ruby -ne`) counts among them;
- the text a program is fed on standard input: a heredoc, a here-string, or what `cat`, `echo` or
  `printf` print into a pipe to it;
- when asked (`shells`), all of the above in the code the line starts: a shell's code, and the command
  lines Python code runs (`subprocess.run(["cp", a, b])`).

Where a file is, is where the command stands when it writes: `cd`, `pushd`, `popd` and a `( ... )`
subshell move it as the other readers' Standing does (area-guard.py, which cannot be imported from
here), and a variable the line sets to a literal is filled in. The line is cut by shell_commands. A
word of `echo` or `printf` the shell fills in as the command runs, with something this line does not set,
is not text this reads; a heredoc's body and a here-string are read as the line writes them, the variables the
line set to a literal written out where the shell fills them in, and the rest standing as it is. The disk is
looked at once: whether a `cp` destination is a folder.

A file is a key of its real path (of its name as spelled, where the line does not set what fills it in: spelled);
its texts are all the texts the command writes there. `>` and
`>>` give the same: the readers read what the file holds and what is written, since a write may fail
and the old file then runs.

A file the line writes, copies or reads by a name the shell fills in (`> "$F"`, `cp "$S" x`, `< "$S"`, a relative name
after a `cd` to such a folder) is listed as unplaced: which file that is may not be what the line reads as. Whether
the line settles it all the same is for its reader to ask (gated_words.told).

What is written without text in the line (`curl -o`, `wget -O`, `rsync`, `ditto`, `ln`, `sed -i`, a
copy of something this cannot name, a redirection of any other command's output, `tee` of a pipe it
cannot read) is listed as unread, with how it writes: those files run as the disk holds them, and with the
files _taken_from names beside it.
"""

from __future__ import annotations

import collections
import functools
import os
import re
from pathlib import Path
from typing import NamedTuple

import cdpath
import code_options
import relative_links
from calls import edit_texts
from calls.languages import SHELL, language_of
from calls.shell_assignments import BEFORE_COMMAND
from calls.source import Source
from destination_words import HERE_SPELLED
from path_forms import real_path
from programs import registry
from shell_commands import ASSIGNMENT, PIPES, RUNTIME, VARIABLE, WRITES, Word, _tokens, program_of
from shell_lines import HEREDOC

#: How many starts deep (a shell, Python code) the code a line starts is read for what it writes.
SHELL_DEPTH = 3
#: The head of the keys that stand for a name the line does not settle (spelled).
SPELLED = "/$spelled"
#: The head of the keys that stand for a file by its last name alone, its folder not settled (by_last_name).
NAMED = "/$named"
#: The head of the keys that stand for what an edit in place puts into a file (edit_texts), before its real path.
EDITED = "/$edited"
#: The most sets of words a script is read with, for the values the loops of a line hand it.
LOOP_READINGS = 16
#: The operators that write a command's standard output into a file.
STDOUT_FILES = WRITES - {"<>"}
#: What `printf` is read to print: its conversions of a word (`%s`, `%b`, `%d`, `%i`) and `%%`.
CONVERSION = re.compile(r"%[-+ #0]*\d*(?:\.\d+)?([a-zA-Z%])")
READABLE_CONVERSIONS = frozenset("sbdi%")
ESCAPE = re.compile(r"\\(?:([ntra\\e])|(0[0-7]{0,3})|x([0-9a-fA-F]{1,2}))")
ESCAPED = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "e": "\x1b", "\\": "\\"}
#: A variable in a text the shell fills in, and a backslash with what it escapes, which stands as written.
FILLED_IN = re.compile(r"\\.|\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*))", re.S)
#: What else the shell fills into a text: a substitution, `${X:-y}`, `$1`.
FILLS = re.compile(r"`|\$[\w({\[@*#?$!-]")
#: The names a line escapes somewhere (`\$X`), for a here-string, whose word no longer shows which were.
ESCAPED_NAMES = re.compile(r"\\\$\{?([A-Za-z_]\w*)")
#: The words that may stand before assignments that are the whole of a command.
DECLARES = frozenset({"declare", "export", "readonly", "typeset"})
#: The programs that read a `host:` ahead of a path as the machine it is on.
REMOTE_COPIES = frozenset({"rsync", "scp"})
#: The programs after which what they are given may be gone (`mv`: all but where it moves to).
TAKES_AWAY = frozenset({"mv", "rm", "rmdir", "trash"})
#: The names of standard input as a file: what comes by them is not in the line.
STDIN_NAMES = frozenset({"-", "/dev/stdin", "/dev/fd/0"})
#: The options of `echo` that change what it prints.
ECHO_OPTIONS = re.compile(r"-[neE]+")


class Code(NamedTuple):
    """Python code a command line starts."""

    text: str
    words: tuple[str, ...]             # what it is handed, its `sys.argv[1:]`
    here: str                          # the folder it runs in
    of_the_line: bool                  # held by the line itself, not by a file it runs


class Writes(NamedTuple):
    """What a command line writes and feeds (see the module's docstring)."""

    texts: dict[str, list[str]]        # real path -> the texts written there, in the order they are written
    copies: dict[str, list[str]]       # real path -> the real paths whose content is put there
    fed: list[tuple[str, str]]         # (program, the text it is fed on standard input)
    delimiters: frozenset[str]         # the words that close the command's heredocs
    unread: list[tuple[str, str]]      # (how it is written, real path)
    unplaced: list[Word]               # the names it writes, copies or reads by that are filled in as it runs
    codes: list[Code]                  # the Python code it starts (with `shells`), for who asks what that writes


class _Step(NamedTuple):
    words: list[Word]
    redirects: list[tuple[str, Word]]   # (operator, file) of its redirections of standard output
    stdin: str | None | bool            # the text fed in; None when the line holds none; False when it is not known
    infile: Word | None = None          # the file `<` feeds it


class Untold(str):
    """A text of the line part of which the shell fills in as it runs (`$X`, `$(cat key)`).
    It reads as the line writes it: what runs it as code reads the lines around that part, and what is sent is not told."""


class _Body(str):
    """The body of a heredoc the shell fills in. It keeps the backslashes it was written with."""


class _HereString(str):
    """A here-string the shell fills in. Its word no longer shows which `$` of it was escaped."""


def of(command: str, cwd: str, home: str | None = None, shells: int = 0) -> Writes:
    """The writes of a command line, standing in `cwd` (see the module's docstring). An unclosed
    quote leaves nothing read: the shell refuses to run such a line.

    With `shells`, the texts and copies the shell code the line starts writes are given too, that many
    starts deep (_shell_code): a script, or Python code, that copies a file and runs the copy reads it as the
    line does.

    Read once a call of the hook for each line and folder: every command that is fed, and every file
    the line runs, asks again. The readers share the answer and change nothing of it."""
    return _read(command, cwd, home, shells, cdpath.judged_line(), os.environ.get(cdpath.OFF))


@functools.lru_cache(maxsize=None)
def _read(command: str, cwd: str, home: str | None, shells: int, *_told: object) -> Writes:
    """`of`. `_told` is what the answer reads beside its own arguments: what CDPATH is told."""
    out = Writes({}, {}, [], frozenset(m.group(3) for m in HEREDOC.finditer(command)), [], [], [])
    try:
        tokens = _tokens(command)
    except ValueError:
        return out
    out.unplaced.extend(after[1] for token, after in zip(tokens, tokens[1:])
                        if token[0] == "redirect" and token[1] in ("<", "<>") and after[0] == "word"
                        and _named_by_the_run(after[1]))
    place = _Place(cwd, command)
    values = {"HOME": home or str(Path.home())}
    saved: list[dict[str, str]] = []
    piped: list[str] | None = None          # what the command before a pipe prints
    rough: list[str] = []                   # the same as written, where a part of it is not told
    piped_from: list[str] = []              # the files whose content that may be (_taken_from)
    groups: list[tuple[list[str], list[str]]] = []          # the two for each open `( )` or `{ }`
    closed: tuple[list[str], list[str]] | None = None       # and for the group that has just closed
    escaped = frozenset(ESCAPED_NAMES.findall(command))
    loops: dict[str, list[str]] = {}        # the name of each `for` and `read` of the line -> the words it takes
    steps = list(_steps(tokens))
    for at, (step, ended_by) in enumerate(steps):
        if isinstance(step.stdin, _Body):
            step = step._replace(stdin=_written_out(step.stdin, values))
        elif isinstance(step.stdin, _HereString):
            unescaped = {name: value for name, value in values.items() if name not in escaped}
            step = step._replace(stdin=_written_out(step.stdin, unescaped))
        words = list(step.words)
        while words[:1] == ["{"]:
            groups.append(([], []))
            del words[0]
        if words[:1] == ["}"]:
            closed = groups.pop() if groups else None
            del words[0]
        words = _past_assignments(words, values)
        bare = words[next((at for at, word in enumerate(words) if word not in BEFORE_COMMAND), len(words)):]
        if bare[:1] == ["for"] and bare[2:3] == ["in"]:
            loops[str(bare[1])] = [filled for word in bare[3:] if (filled := _filled(word, values)) is not None]
        elif bare[:1] == ["read"] and len(names := [str(word) for word in bare[1:] if not word.startswith("-")]) == 1:
            # the lines it is given here, or at the `done` of the loop it is the condition of
            given = step.stdin if isinstance(step.stdin, str) else next(
                (each.stdin for each, _ in steps[at + 1:] if each.words[:1] == ["done"]), None) \
                if words[:1] == ["while"] else None
            if isinstance(given, str):
                loops[names[0]] = [line.strip() for line in given.splitlines() if line.strip()]
        printed, taken = None, []
        if words:
            if not place.move(os.path.basename(words[0]), words[1:]):
                place.note_taken(os.path.basename(words[0]), words[1:], values)
                # a shell fed a line with a part not told still runs what the line spells of it
                if SHELL.fullmatch(os.path.basename(words[0])) and _fed(step.stdin, piped) is None:
                    out.fed.extend((os.path.basename(words[0]), Untold(text)) for text in rough)
                printed, taken = _written_by(words, step, piped, piped_from, place, values, out)
                for code in _shell_code(words, _fed(step.stdin, piped), place, values, loops, out) if shells else ():
                    inner = _read(code, place.here, home, shells - 1, *_told)
                    # each text and source once: a script started many times writes the same each time, and
                    # every later reader reads each one it is given
                    for held, more in ((out.texts, inner.texts), (out.copies, inner.copies)):
                        for path, each in more.items():
                            there = held.setdefault(path, [])
                            there.extend(dict.fromkeys(one for one in each if one not in there))
                    out.codes.extend(one for one in inner.codes if one not in out.codes)
        elif closed is not None:            # `( … ) > file`, `{ …; } | sh`: the group's output goes on as one
            texts, holds = closed
            holds = holds + _there([step.infile], place, values, out)         # `{ cat; } < file`
            printed, taken = None if step.redirects else texts, holds
            _note_unplaced([target for _, target in step.redirects], place, values, out)
            for _, target in step.redirects:
                if (path := _written_to(target, place.here, values)) is not None:
                    out.texts.setdefault(path, []).extend(texts)
                    _carry(out, path, holds)
        closed = None
        rough = _as_written(words, values) if ended_by in PIPES and printed is None and not step.redirects else []
        if ended_by in PIPES:
            piped, piped_from = printed, taken
        else:
            if groups:
                groups[-1][0].extend(printed or [])
                groups[-1][1].extend(taken)
            if words or ended_by != "(":    # `echo x | ( sh )`: what is piped in reaches the commands inside
                piped, piped_from = None, []
        if ended_by == "(":
            saved.append(dict(values))
            place.open()
            groups.append(([], []))
        elif ended_by == ")":
            values = saved.pop() if saved else values
            place.close()
            closed = groups.pop() if groups else None
    return out


def _written_by(words: list[Word], step: _Step, piped: list[str] | None, piped_from: list[str], place: _Place,
                values: dict[str, str], out: Writes) -> tuple[list[str] | None, list[str]]:
    """Take what one command writes and is fed into `out`. What it prints on its standard output: the text, when the
    line holds it and no redirection takes it away, and the files whose content it may be (kept whatever it redirects:
    `2>log` leaves standard output where it was)."""
    program, args = os.path.basename(words[0]), words[1:]
    fed = _fed(step.stdin, piped)
    printed = printed_by(program, args, fed, values)
    catted = _catted(program, args, place, values)
    # a `<` takes the place of what is piped in, so a text the pipe holds is then not what is printed
    taken = [] if printed is not None and step.infile is None \
        else _taken_from(program, args, step, piped_from, place, values, out)
    if fed is not None:
        out.fed.extend((program, text) for text in fed)
    _note_unplaced([target for _, target in step.redirects], place, values, out)
    if catted and any(target != os.devnull for _, target in step.redirects):
        _note_unplaced(args, place, values, out)
    for _, target in step.redirects:
        if (path := _written_to(target, place.here, values)) is None:
            continue
        if catted:
            out.copies.setdefault(path, []).extend(catted)
        elif printed is None:
            out.unread.append((program if program in ("echo", "printf", "cat") else "redirect", path))
        else:
            out.texts.setdefault(path, []).extend(printed)
        _carry(out, path, taken)
    _file_writes(program, args, fed, taken, place, values, out)
    return None if step.redirects else printed, taken


def _taken_from(program: str, args: list[Word], step: _Step, piped_from: list[str], place: _Place,
                values: dict[str, str], out: Writes) -> list[str]:
    """The files whose content the output of one command may be, in whole or in part: each it is handed or reads with
    `<` (`dd`: by `if=`), and what is piped into it. Which program passes on what is not asked, but of an interpreter,
    which runs the file it is handed: none for one that does (_filters_lines). Read as all of each file."""
    if language_of(program) is not None and not _filters_lines(program, args):
        return []
    names = [word for word in args if not word.startswith("-")]
    if program == "dd":
        names = [Word(word[3:], expands=word.expands, globs=word.globs) for word in args if word.startswith("if=")]
    return list(dict.fromkeys(_there([*names, step.infile], place, values, out) + piped_from))


def _filters_lines(program: str, args: list[Word]) -> bool:
    """Whether an interpreter is handed code of the line to run over each line of its input (`perl -pe`,
    `ruby -n -e`): the files it is handed are then that input, not code it runs."""
    switches = registry.words_of(program, "code", "line_options")
    code = code_options.code_words(program, args) if switches else []
    if not code:
        return False
    # past a letter that takes a value the rest of a bundle is that value (`-Mstrict`, `-i.bak`)
    valued = registry.words_of(program, "code", "option") | {"-i"} \
        | registry.words_of(program, "code_file", "options_with_value")
    separate = {handed.at for handed in code if not handed.attached}
    return any(code_options.bundle_holds(word, switches, valued)
               for at, word in enumerate(args) if at not in separate)


def _there(names: list[Word | None], place: _Place, values: dict[str, str], out: Writes) -> list[str]:
    """The real paths of those names that are files now, or that the line has put something into."""
    paths = [_real(name, place.here, values) for name in names if name is not None]
    return [path for path in paths if path is not None and not path.startswith("/dev/")
            and (os.path.isfile(path) or path in out.copies or path in out.texts)]


def _carry(out: Writes, path: str, sources: list[str]) -> None:
    """`path` gets the content of `sources`, beside what else is known of it. Added only: a file whose text the line
    does not hold stays listed as one."""
    held = out.copies.get(path, ())
    new = [source for source in dict.fromkeys(sources) if source != path and source not in held]
    if new and path != os.devnull:
        out.copies.setdefault(path, []).extend(new)


def _shell_code(words: list[Word], fed: list[str] | None, place: _Place, values: dict[str, str],
                loops: dict[str, list[str]], out: Writes) -> list[str]:
    """The shell code one command starts, past what stands before its program (`timeout`, `env`, `nice`): the command
    line `eval` and its like hand on, what a shell is handed with `-c` or fed, and the script a shell, `source` or its
    own path runs, with the words it is handed written out (_with_words), as the disk holds it and as the line has
    written it. Of Python code handed, fed or run the same ways, the command lines it runs and those that put files
    where it puts them (code_writes.python.put_lines)."""
    # here, not above: these ask calls.line, which asks this module
    import code_writes
    from calls import arguments, program_runs
    from calls.texts import disk_text, script_text
    program, lines, nested = program_of(list(words))
    codes = list(lines)
    for command in ([program] if program else []) + nested:
        name = os.path.basename(command[0])
        language = language_of(name)
        if language in ("shell", "python") and (handed := code_options.code_words(name, command[1:])[:1]):
            if language == "python":
                after = command[handed[0].at + 2:]          # `sys.argv[1]` on
                codes += code_writes.python.put_lines(handed[0].text, [str(word) for word in after])
                out.codes.append(Code(handed[0].text, tuple(map(str, after)), place.here, True))
                continue
            after = command[handed[0].at + 2:]          # the word `$0` takes, then `$1` on
            codes += _with_words(handed[0].text, None, after[1:], place, values, loops) if after[1:] else [handed[0].text]
            continue
        found = program_runs.run_of(list(command), place.here, None)
        if found is None and "/" in command[0] and command[0].endswith(".sh"):
            found = ("shell", command[0], command[1:])
        if found is None or found[0] not in ("shell", "python"):
            continue
        kind, script, handed = found
        if script == program_runs.STDIN:
            out.codes.extend(Code(code, tuple(map(str, handed)), place.here, True)
                             for code in (fed or []) if kind == "python")
            codes += (fed or []) if kind == "shell" \
                else [line for code in fed or [] for line in code_writes.python.put_lines(code, [*map(str, handed)])]
            continue
        if (path := _real(script, place.here, values)) is None:
            continue
        texts = list(out.texts.get(path, []))
        if (held := (script_text if kind == "shell" else disk_text)(Path(path))) is not None:
            texts.insert(0, held)
        for each in texts:
            if kind == "shell":
                codes += _with_words(each, Path(path), handed, place, values, loops)
                continue
            words_handed = tuple(str(word) if (filled := _filled(word, values)) is None else filled for word in handed)
            codes += code_writes.python.put_lines(each, list(words_handed))
            out.codes.append(Code(each, words_handed, place.here, False))
    return codes


def _with_words(code: str, file: Path | None, handed: list[Word], place: _Place, values: dict[str, str],
                loops: dict[str, list[str]]) -> list[str]:
    """The shell code with the words it is handed written in, once for each word a `for` of the line gives one that
    is its name (`for f in a b; do x.sh "$f"`); a script of a `file` with the folder it takes from its own path
    (`here="$(cd "$(dirname "$0")" && pwd)"`), and as it stands too where that is not sure (arguments.with_own_place)."""
    # here, not above: this asks calls.line, which asks this module
    from calls import arguments
    sets: list[tuple[str, ...]] = [()]
    for word in handed:
        looped = VARIABLE.fullmatch(word)
        taken = (looped and loops.get(looped[1] or looped[2])) \
            or [str(word) if (filled := _filled(word, values)) is None else filled]
        sets = [(*before, each) for before in sets for each in taken][:LOOP_READINGS]
    out: list[str] = []
    for words in sets:
        texts = [code]
        if file is not None and arguments.OWN_PATH.search(code):
            placed, sure = arguments.with_own_place(code, file, words, named=True)
            texts = [placed] if sure or placed == code else [code, placed]      # as the other readers read it
        for text in texts:
            out += arguments.shell_variants(Source("bash", text, words, file or Path(place.here), False))[0]
    return list(dict.fromkeys(out))


def _steps(tokens: list[tuple]):
    """(the simple command, the operator that ends it) for each simple command of the tokens, in
    order. `(` and `)` end a command too, so the reader can open and close its subshell."""
    words: list[Word] = []
    redirects: list[tuple[str, Word]] = []
    stdin: str | None | bool = None
    infile: Word | None = None
    piped = False
    at = 0
    while at < len(tokens):
        token = tokens[at]
        if token[0] == "word":
            words.append(token[1])
        elif token[0] == "redirect":
            target = tokens[at + 1] if at + 1 < len(tokens) else None
            if target is not None and target[0] in ("word", "heredoc"):
                at += 1
                operator = token[1]
                if operator in STDOUT_FILES and target[0] == "word":
                    redirects.append((operator, target[1]))
                elif operator in ("<<", "<<-") and target[0] == "heredoc":
                    stdin = _body(target[1][0])
                elif operator == "<<<" and target[0] == "word":
                    stdin = _HereString(target[1] + "\n") if target[1].expands else str(target[1]) + "\n"
                elif operator in ("<", "<>"):
                    stdin, infile = False, target[1] if target[0] == "word" else None
        elif token[0] in ("control", "break"):
            operator = token[1] if token[0] == "control" else ";"
            yield _Step(words, redirects, False if stdin is None and piped else stdin, infile), operator
            piped = operator in PIPES
            words, redirects, stdin, infile = [], [], None, None
        at += 1
    yield _Step(words, redirects, False if stdin is None and piped else stdin, infile), ""


def _body(body: Word | None) -> str | bool:
    """The text of a heredoc's body as the line writes it, or False where it has none. What the shell fills in as the
    command runs (`$(date)`, `$X`) stands as written here: the lines around it are the ones that run."""
    if body is None:
        return False
    return _Body(body + "\n") if body.expands else str(body) + "\n"


def _past_assignments(words: list[Word], values: dict[str, str]) -> list[Word]:
    """The words from the program on. A command of assignments only sets the variables whose value is a literal."""
    rest = list(words)
    while rest and ASSIGNMENT.fullmatch(rest[0]):
        rest.pop(0)
    declared = words[1:] if words[:1] and str(words[0]) in DECLARES else []
    if declared and all(ASSIGNMENT.fullmatch(word) for word in declared):   # `export X=…`: a variable of the line
        words, rest = declared, []
    if not rest:
        for word in words:
            name, _, value = word.partition("=")
            filled = _filled(Word(value, expands=word.expands), values)
            if filled is None:
                values.pop(name.rstrip("+"), None)
            else:
                values[name] = filled
    return rest


def _filled(word: str, values: dict[str, str]) -> str | None:
    """The word as the command runs it, or None when it holds what this line does not set."""
    text = str(word)
    if not (word.expands if isinstance(word, Word) else RUNTIME.search(text)):
        return text
    text = VARIABLE.sub(lambda m: values.get(m.group(1) or m.group(2), m.group(0)), text)
    return None if RUNTIME.search(text) else text


def _written_out(text: str, values: dict[str, str]) -> str:
    """A text the shell fills in with each variable `values` holds written out: one the line set to a literal. An
    escaped `$`, a variable the line does not set and a substitution stand as written. Any variable or substitution
    makes the text Untold: an assignment may not have run (`[ -n "$T" ] || T=none`), and `read` may have set it since."""
    left = FILLED_IN.sub(lambda m: m[0] if m[1] or m[2] else "", text)
    out = FILLED_IN.sub(lambda m: values.get(m[1] or m[2], m[0]) if m[1] or m[2] else m[0], text)
    return Untold(out) if FILLS.search(left) else out


def _as_written(words: list[Word], values: dict[str, str]) -> list[str]:
    """What an `echo` or a `printf` prints with each part the line does not tell left as it is written."""
    program = os.path.basename(words[0]) if words else ""
    if program not in ("echo", "printf"):
        return []
    return printed_by(program, [Word(_written_out(str(word), values)) for word in words[1:]], None, values) or []


def _fed(stdin: str | None | bool, piped: list[str] | None) -> list[str] | None:
    """The texts a command reads from its standard input, or None when the line does not hold them."""
    if isinstance(stdin, str):
        return [stdin]
    return piped if stdin is False and piped is not None else None


def printed_by(program: str, args: list[Word], fed: list[str] | None, values: dict[str, str]) -> list[str] | None:
    """The texts a command prints on its standard output when the line holds them, else None."""
    words = [_filled(word, values) for word in args]
    if program == "echo":
        return None if None in words else _marked(_echoed([str(w) for w in words]), args)
    if program == "printf":
        if None in words or not words:
            return None
        return _marked(_formatted(str(words[0]), [str(w) for w in words[1:]]), args)
    if program == "tee" or (program == "cat" and not [a for a in args if a != "-"]):
        return fed
    return None


def _marked(printed: list[str] | None, args: list[Word]) -> list[str] | None:
    """The texts, Untold where a word they are printed from holds a variable, as `_written_out` marks a body."""
    filled = any(word.expands and VARIABLE.search(word) for word in args)
    return [Untold(text) for text in printed] if printed and filled else printed


def _catted(program: str, args: list[Word], place: _Place, values: dict[str, str]) -> list[str]:
    """The real paths of the files a `cat` prints, when the line names every one of them: its output written to a
    file puts their content there, as a copy does. None of them for any other command, nor where it prints its
    standard input beside them."""
    whole = program == "cat" and not STDIN_NAMES.intersection(args)
    names = [a for a in args if not a.startswith("-")] if whole else []
    paths = [_real(name, place.here, values) for name in names]
    return [] if None in paths else [path for path in paths if path is not None]


def _echoed(words: list[str]) -> list[str]:
    """What `echo` prints, in each way a shell prints it: a backslash is kept, and read as an escape."""
    options = 0
    while options < len(words) and ECHO_OPTIONS.fullmatch(words[options]):
        options += 1
    flags = "".join(words[:options])
    text = " ".join(words[options:])
    end = "" if "n" in flags else "\n"
    readings = [text] + ([_unescaped(text)] if "\\" in text and "E" not in flags else [])
    return [reading + end for reading in dict.fromkeys(readings)]


def _formatted(fmt: str, arguments: list[str]) -> list[str] | None:
    """What `printf fmt arguments` prints, or None when a conversion is not one this reads."""
    conversions = [m.group(1) for m in CONVERSION.finditer(fmt)]
    if any(c not in READABLE_CONVERSIONS for c in conversions):
        return None
    takes = len([c for c in conversions if c != "%"])
    rounds = max(1, -(-len(arguments) // takes)) if takes else 1
    given = iter(arguments)

    def fill(match: re.Match) -> str:
        if match.group(1) == "%":
            return "%"
        word = next(given, "")
        return _unescaped(word) if match.group(1) == "b" else word

    return ["".join(CONVERSION.sub(fill, _unescaped(fmt)) for _ in range(rounds))]


def _unescaped(text: str) -> str:
    """The text with the backslash escapes `echo -e` and `printf` read written out."""
    def one(match: re.Match) -> str:
        if match.group(1):
            return ESCAPED[match.group(1)]
        return chr(int(match.group(2), 8) if match.group(2) else int(match.group(3), 16))
    return ESCAPE.sub(one, text)


def _file_writes(program: str, args: list[Word], fed: list[str] | None, taken: list[str], place: _Place,
                 values: dict[str, str], out: Writes) -> None:
    """The files a program writes by its own operands: `tee`'s, from its input; a copy's, from its
    source; and those whose text the line does not hold."""
    operands = [a for a in args if not a.startswith("-") or a == "-"]
    options = registry.words_of(program, "writes", "output_options") \
        if program in registry.names_with("reads", prints=("all", "one")) else ()      # `sort -o made.py file`
    outputs = [args[at + 1] for at, word in enumerate(args[:-1]) if word in options]
    outputs += [Word(word[3:], expands=word.expands, globs=word.globs) for word in args
                if program == "dd" and word.startswith("of=")]
    for name in outputs:
        if (path := _written_to(name, place.here, values)) is not None:
            out.unread.append((program, path))      # as for `>`: its text is not in the line
            _carry(out, path, taken)
    _edited(program, args, place, values, out)
    # a program that reads `host:path` puts nothing here when its destination is another machine's
    given = _operands(program, args)
    copies = program in registry.names_with("writes", copies_content=True) \
        and not (program in REMOTE_COPIES and given and _on_another_machine(given[-1]))
    fetches = program in registry.names_with("writes", fetch=True)
    if program == "tee" or copies:
        _note_unplaced([a for a in args if not (program in REMOTE_COPIES and _on_another_machine(a))],
                       place, values, out)
    if program == "tee":
        for name in operands:
            if (path := _written_to(name, place.here, values)) is not None:
                if fed is None:
                    out.unread.append(("tee", path))
                else:
                    out.texts.setdefault(path, []).extend(fed)
                _carry(out, path, taken)
    elif copies or fetches:
        # `rsync` and `ditto` are both: what they write may come from elsewhere, and may be a source named here
        if copies and (not fetches or len(given) > 1):      # put a file under another name, with the source's content
            args = registry.long_forms(program, "writes", args)     # `ln --sy` is `ln --symbolic`
            _copied(program, args, _operands(program, args), taken, place, values, out)
        if fetches:      # write a file whose text the line does not hold
            options = registry.words_of(program, "writes", "fetch_options")
            names = [args[at + 1] for at, word in enumerate(args[:-1]) if word in options] \
                or ([] if options else operands[-1:])
            _note_unplaced([name for name in names if not (program in REMOTE_COPIES and _on_another_machine(name))],
                           place, values, out)
            out.unread.extend((program, path) for name in names if (path := _real(name, place.here, values)))
    elif program == "sed" and any(a == "--in-place" or re.fullmatch(r"-[A-Za-z]*i.*", a) for a in args):
        _note_unplaced(operands[1:], place, values, out)
        out.unread.extend(("sed", path) for name in operands[1:] if (path := _real(name, place.here, values)))


def _edited(program: str, args: list[Word], place: _Place, values: dict[str, str], out: Writes) -> None:
    """What an edit in place puts into each file, under keys of its own: it is read with a run file and tells no other
    reader what that file holds."""
    texts, files = edit_texts.put_by(program, args)
    for name in files if texts else ():
        path = _real(name, place.here, values)
        if (key := by_last_name(name, values) if path is None else EDITED + path) is not None:
            out.texts.setdefault(key, []).extend(texts)


def _operands(program: str, args: list[Word]) -> list[Word]:
    """The files a copy is given: its words that are no option and no option's value."""
    valued = registry.words_of(program, "writes", "options_with_value") \
        | registry.words_of(program, "walks", "options_with_value") \
        | registry.words_of(program, "sends", "long_options_with_value")
    operands, skip = [], False
    for word in args:
        if skip:
            skip = False
        elif word in valued:
            skip = True
        elif not word.startswith("-") or word == "-":
            operands.append(word)
    return operands


def _copied(program: str, args: list[Word], operands: list[Word], taken: list[str], place: _Place,
            values: dict[str, str], out: Writes) -> None:
    """A copy puts each source's content at the destination (the last operand; under it when it is a folder, and one
    that is not on the disk is read both ways: the line may make it a folder before the copy runs, as `mkdir` does).
    A symbolic link reads its source from the folder the link stands in, as the system resolves it; it takes
    the folder a `-t` option names too."""
    folder_options = registry.words_of(program, "writes", "folder_options")
    symbolic = _is_symbolic(program, args)
    named = _target_folder(args, folder_options) if symbolic else None
    if named is not None:
        destination_name, sources = named[0], _operands(program, named[1])
    elif len(operands) < 2 or any(a in folder_options or a.startswith("--target-directory=") for a in args):
        out.unread.extend((program, path) for name in operands[-1:] if (path := _real(name, place.here, values)))
        return
    else:
        destination_name, sources = operands[-1], operands[:-1]
    destination = _written_to(destination_name, place.here, values)
    if destination is None:
        return
    there = os.path.isdir(destination)
    # `rm -rf out; cp -R pkg out`: what is on the disk is gone by the time of the copy, which may make it anew
    gone = any(destination == taken or destination.startswith(taken + os.sep) for taken in place.removed)
    folder = named is not None or there or destination_name.endswith("/")
    link_folder = destination if folder else os.path.dirname(destination)
    contents = program in registry.names_with("writes", copies_folder_contents=True)
    relative = symbolic and relative_links.is_relative(program, args)
    for name in sources:
        if program in REMOTE_COPIES and _on_another_machine(name):
            continue        # another machine's file: what comes of it is not in the line
        for stood in ([link_folder, place.here] if relative else [link_folder if symbolic else place.here]):
            source = _real(name, stood, values)
            if source is None:
                out.unread.append((program, destination))
                break
            under = os.path.join(destination, os.path.basename(source))
            target = under if folder else destination
            lands = [target]
            if not there and not folder:        # `mkdir out && cp x out`; `rsync -a pkg out` makes `out/pkg` itself
                lands.append(under)
            # what is in a folder, not the folder, is put there: `pkg/`, `pkg/.`, a destination not made yet
            if folder and (contents or os.path.basename(name) in ("", ".") or not there) \
                    and not os.path.isfile(source):
                lands.append(destination)
            elif gone and folder:       # taken away first: the copy may be made under the very name
                lands.append(destination)
            for landed in lands:
                out.copies.setdefault(landed, []).append(source)
            # `mkdir out && ln -s ../pkg out`: a link put into a folder not there yet is read from inside that folder
            if symbolic and not relative and not there and not folder \
                    and (inner := _real(name, destination, values)) not in (None, source):
                out.copies.setdefault(os.path.join(destination, os.path.basename(inner)), []).append(inner)
            if name in STDIN_NAMES:             # `cp /dev/stdin made.py < file`
                out.unread.append((program, target))
                _carry(out, target, taken)


def _is_symbolic(program: str, args: list[Word]) -> bool:
    """Whether the command makes symbolic links (`ln -s`, `-sf`, `--symbolic`), whose source is read from the link's folder."""
    letters = registry.letters_of(program, "writes", "symbolic_letters")
    long_options = registry.words_of(program, "writes", "symbolic_long")
    return any(a in long_options or (re.fullmatch(r"-[A-Za-z]+", a) and letters & set(a[1:])) for a in args)


def _target_folder(args: list[Word], options: frozenset[str]) -> tuple[str, list[Word]] | None:
    """The folder a `-t` / `--target-directory` option names, with the words that are left; None when none does."""
    for at, word in enumerate(args):
        if word in options and at + 1 < len(args):
            return args[at + 1], args[:at] + args[at + 2:]
        if word.startswith("--target-directory="):
            return word.partition("=")[2], args[:at] + args[at + 1:]
    return None


def _named_by_the_run(name: Word) -> bool:
    """Whether the shell fills in which file the word names."""
    return name.expands or name.globs


def _on_another_machine(name: Word) -> bool:
    """Whether the place a program of REMOTE_COPIES writes is one of another machine (`h:/d/`, `[h]:/d/`): a `:` stands
    before any `/`, in the part the shell fills nothing into, and what its brackets match keeps it there."""
    head, colon, _ = name.partition(":")
    return bool(colon) and "/" not in head and not re.search(r"[$`]", head)


def _note_unplaced(names: list[Word], place: _Place, values: dict[str, str], out: Writes) -> None:
    """Keep the names of files written or copied whose place the line does not tell: filled in as it runs, or
    relative to a folder that is. One whose value this reading does not hold is kept as a bare word, which no reader
    takes for settled: nothing of what is written there is read."""
    for name in names:
        if _named_by_the_run(name):
            out.unplaced.append(name if _filled(name, values) is not None else Word(name))
        elif place.lost and not os.path.isabs(os.path.expanduser(name)):
            out.unplaced.append(name)


def spelled(name: str, here: str, values: dict[str, str]) -> str | None:
    """What stands for a file whose own name the shell fills in with something the line does not set (`F=$(date).py`,
    then `> "$F"` and `python3 "$F"`): the name as spelled, what `values` holds written out, so that the same
    spelling reads as the same file. A name that begins with a variable may be absolute, and is the same in every
    folder. It is under SPELLED, which no path is: only what reads a run file asks for it (calls.texts), and no other
    reader of the writes takes it for a file. None for a name with a substitution or a pattern in it, and for one
    whose last part holds no variable (`"$T/lib/x.py"`: a script's own test tree, run from files it copies there)."""
    if isinstance(name, Word) and name.globs:
        return None
    text = VARIABLE.sub(lambda m: values.get(m[1] or m[2], f"${m[1] or m[2]}"), str(name))
    if "$" not in os.path.basename(text) or "$(" in text or "`" in text:
        return None
    return os.path.normpath(f"{SPELLED}/{os.path.join('/$' if text.startswith('$') else here, text)}")


def by_last_name(name: str, values: dict[str, str]) -> str | None:
    """What stands for a file whose folder the shell fills in with something the line does not set (`S=$PWD`, then
    `>> "$S/m.sh"`): its last name, which the reading of a run file takes for the file of that name in any folder
    (calls.texts). It is under NAMED, which no path is. None where the last name is filled in too, the folder is not,
    or the word is a pattern."""
    if isinstance(name, Word) and name.globs:
        return None
    folder, last = os.path.split(VARIABLE.sub(lambda m: values.get(m[1] or m[2], m[0]), str(name)))
    if not last or any(sign in last for sign in "$`\0") or not any(sign in folder for sign in "$`"):
        return None
    return f"{NAMED}/{last}"


def _written_to(name: str, here: str, values: dict[str, str]) -> str | None:
    """The key the text or the copy put into `name` is kept under: its real path, else what stands for it (spelled,
    by_last_name)."""
    path = _real(name, here, values)
    if path is not None or not _named_by_the_run(name):
        return path
    return spelled(name, here, values) or by_last_name(name, values)


def _real(name: str, here: str, values: dict[str, str]) -> str | None:
    """The real path a file name written in the command names from `here`, or None when it is only known as the command
    runs, or names no file (it holds a NUL). `$PWD` and `$(pwd)` in it are `here`, unless the line sets PWD."""
    if isinstance(name, Word) and name.expands and "PWD" not in values and HERE_SPELLED.search(name):
        name = Word(HERE_SPELLED.sub(lambda _: here, name), expands=True, globs=name.globs)
    filled = _filled(name, values)
    if filled is None or "\0" in filled or (isinstance(name, Word) and name.globs):
        return None
    filled = os.path.expanduser(filled)
    return real_path(filled if os.path.isabs(filled) else os.path.join(here, filled))


class _Place:
    """Where the command line stands as it is read in order (`cd`, `pushd`, `popd`, a subshell).

    A `cd` to a word that is only known as the command runs leaves the place where it was, as the
    other readers do."""

    def __init__(self, cwd: str, line: str) -> None:
        self.here = self.previous = real_path(cwd)
        self.lost = False       # whether a `cd` went to a folder only known as the command runs
        self.removed: list[str] = []        # what the line has taken away so far (note_taken)
        self._line = line
        self._moves: collections.Counter[str] = collections.Counter()    # the `cd`s to each word so far
        self._dirs: list[str] = []
        self._subshells: list[tuple[str, str, list[str]]] = []

    def move(self, program: str, args: list[Word]) -> bool:
        """Follow `cd` / `pushd` / `popd` (True when the command was one of them)."""
        if program in ("cd", "pushd"):
            target = next((a for a in args if not a.startswith("-") or a == "-"), None)
            if target is not None and (RUNTIME.search(target) or target.expands):
                self.lost = True
                return True
            if program == "pushd":
                self._dirs.append(self.here)
            if target == "-":
                new = self.previous
            else:
                searched = cdpath.moved(str(target or ""), self.here, self._line, self._moves[str(target)])
                self._moves[str(target)] += 1
                if searched == cdpath.UNREAD:
                    searched = None
                new = real_path(os.path.join(self.here, os.path.expanduser(searched or target or "~")))
            self.previous, self.here = self.here, new
            return True
        if program == "popd":
            if self._dirs:
                self.previous, self.here = self.here, self._dirs.pop()
            return True
        return False

    def note_taken(self, program: str, args: list[Word], values: dict[str, str]) -> None:
        """Keep what a command takes away from where it stands: what stands there on the disk may not when a later
        command of the line runs."""
        if program in TAKES_AWAY:
            names = [word for word in args if not word.startswith("-")]
            self.removed += [path for name in (names[:-1] if program == "mv" else names)
                             if (path := _real(name, self.here, values)) is not None]

    def open(self) -> None:
        """A subshell opens: its place is given back when it closes."""
        self._subshells.append((self.here, self.previous, list(self._dirs)))

    def close(self) -> None:
        """A subshell closes."""
        if self._subshells:
            self.here, self.previous, self._dirs = self._subshells.pop()
