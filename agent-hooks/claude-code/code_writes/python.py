"""The parts of Python code that can name a file the code writes: area-guard.py's named() finds the
paths in what this returns (code_paths) instead of in the whole code.

The code is read as a syntax tree. What a call writes is its target: the file of an `open` in a
writing mode, the receiver of a method that writes the file it names (`Path.write_text`), and
every argument of a call this module does not know (`shutil.copy`, `subprocess.run`, a library's
`save`), since such a call may write whatever it is given. A call known to only read or to turn
values into other values (`os.path.relpath`, a string's methods, `Path.read_text`, `print`) has no
target: a path handed to it is text. A name is followed back to every value assigned to it (and a
local function's parameters to the arguments of its calls), so `p = Path("a"); p.write_text(x)`
gives the source of `p` and of `Path("a")`. Code that does not parse gives itself whole.

Calls that only make a value or run code of the file are no target either: making a value of a class the
file defines whose making runs no code of its own (a dataclass), calling a parameter that every call of
its function hands a function of the file (what that function writes is in its own body), and a
`replace` of a string or a date (a path's `replace` writes the file it names). A `copy` is a mapping's or
a sequence's unless its receiver can be read as a path: a path's `copy`, `copy_into`, `move` and
`move_into` write where they are given, and a move writes the path it takes away too. Nor is a call that runs a
lambda whose body only reads (called where it is written, by the one name it is given, or by `map` or
`filter`): each call in the body is pure, a pure method or an `open` that reads.

A call runs a lambda or a function of the file handed to it on values the reading does not bind to its
parameters (`sorted(files, key=lambda p: os.remove(p))`, `functools.reduce`, `list.sort`): when that one
makes a call known to write, what else the call is handed, and the receiver of a method, are targets too.

A name is read by what it stands for only while nothing rebinds it: a name the code loops over, takes
as a parameter or binds twice is a call this module does not know. A name one plain assignment alone
binds stands for what it is given (`esc = html.escape` is `html.escape`; `print = shutil.copy` is
`shutil.copy`, which this module does not know).
Code that hands on, other than by calling it, something of a module this module does not know as pure
(`key=shutil.copy`, `f = os.system`, `o = os`) or a method that writes its receiver (`key=p.write_text`)
gives itself whole too: a known call may call what it is handed.

A file of code is handed words by the command that runs it. `written_with_arguments` reads it with
those words as `sys.argv`: `sys.argv[n]` is the n-th word, as a string, wherever the code takes it. A name
a tuple of names takes from them (`_, rec, out = sys.argv`) stands for the word at its place, and so does an
option of an `argparse` parser built the plain way (`args.out`, `vars(args)["out"]`; see `_Arguments`), so
what the code writes through is the word it stands for and a word it only reads is none of its targets. An
option of `type=str` (or no type) is the word as text; one of `type=pathlib.Path` is the path made of it, so
its `replace` moves that file. Code that may change `sys.argv` before it takes them (binds it again, changes a
part of it, hands it on) is read with no word at any place. Code that takes them another way (a name that
takes the rest of them, `parse_known_args`, a parser it hands on, a loop over `sys.argv`) and writes where it
cannot be told from the code alone is taken to write every word.

The same reading tells outgoing.py whether code reaches past this machine (stays_here): code whose
every call is known as above holds its URLs as text and sends nothing.
"""

from __future__ import annotations

import ast
import functools
import itertools
import os
import path_values
import posixpath
import re
import shlex
import text_reads

from calls import run_values
from calls.languages import language_of
from collections.abc import Callable, Iterator
from syntax_trees import own_tree, parsed, walked, walked_of
from code_writes.python_matched import blanked, without_matched_globs  # noqa: F401 -- given out here
from code_writes.python_argv import (  # noqa: F401
    _ARGUMENT_ACTIONS, _ARGUMENT_KEYWORDS, _ARGV_READS, _Arguments, _PARSER_KEYWORDS, _REACHES_UNSEEN_ATTRIBUTES,
    _REACHES_UNSEEN_MODULES, _Walked, _WordsRefused, _refuse_words)
from code_writes.python_commands import _Commands  # noqa: F401
from code_writes.python_read_calls import _ReadCalls  # noqa: F401
from code_writes.python_tables import (  # noqa: F401
    APPLIERS, ARGUMENT_ALONE, ARGUMENT_REFERENCE, ASKS_OF_ANY_ENVIRONMENT, ASKS_THE_HOOK, BASE_FOLDERS,
    BEYOND_THE_CODE_CALLS, BUILT_OF, DATA_DUNDERS, DATA_LISTING_CALLS, DATA_LISTING_METHODS, DATE_PARTS, DOT_NAMES,
    DYNAMIC, ENTRY_FIELDS, ENTRY_GIVERS, ENTRY_HOOK, ENTRY_HOOK_LINK,
    EXCEPTION_CLASS, FOLDER_CALLS, FOLDER_MOVES, GIT_SKIP, GIT_WORD,
    GIVES_A_MODULE, GROWS, JOINED_PIECES, LOCAL_MODULES, MEMBER_LISTINGS, MODULE_VALUES, NOT_PLAIN_SHELL, PATH_CLASSES,
    PATH_MAKERS, PATH_MOVES, PATH_TRANSFERS, PLAIN_BASES, PURE_FUNCTIONS, PURE_METHODS, PYTHON_PROGRAM, READ_IN_CALLS,
    READ_IN_VALUES, REPLACED_MODULES, RUNS_COMMAND, RUNS_COMMAND_TOO, RUNS_ON_MAKING, RUN_MODULES, SAME_ENTRIES,
    SHELL_CODE_OPTION, SHELL_PROGRAMS, SHOWN_SOURCE_LENGTH, STAT_FIELD, SYSTEM_PYTHON, SYSTEM_SHELL_FOLDERS, TAKES_OUT,
    TEXT_OR_DATE_CALLS, TEXT_OR_DATE_METHODS, TREE_MAKERS, UNTAKEN_FOLDER, VALUE_ATTRIBUTES, WRAPPING_DECORATORS,
    _COPYING_CALLS, _EXCEPTIONS, _FILE_READS, _FILE_WRITES, _KEEPS_PATHS, _LINK_KEYWORDS, _LISTING_METHODS,
    _LOGGER_METHODS, _MODULE_FUNCTIONS, _NAME_REACHERS, _OPENERS, _PATH_CLASS_MAKERS, _PATH_FUNCTIONS, _PATH_PARTS,
    _PATH_READS, _PATH_STEPS, _PATH_TARGET_KEYWORDS, _PATH_WRITES, _PLAIN_LOGGING, _PLAIN_METHOD_DECORATORS,
    _READ_PATH_KEYWORDS, _RUNS_A_FILE, _SAME_PATH, _SIBLING_METHODS, _SOURCE_KEYWORDS, _SPELLING_CALLS,
    _TEMPORARY_MAKERS, _TESTS, _VALUE_BUILTINS, _command_writers, _local_links, _local_takes_away, _local_writes,
    _only_writes, _opens, _reading_calls, _reading_methods, _reading_prefixes, _receiver_links, _receiver_moves,
    _receiver_takes_away, _receiver_writes, _words_only)
from code_writes.python_targets import _Targets  # noqa: F401
from code_writes.python_tree import (  # noqa: F401
    ENVIRONS, ENVIRON_READS, ENVIRON_SETTERS, EVERY_NAME, FOLDER_CHANGERS, FRAME_FIELD, KIND_QUESTIONS, LIST_RUNNERS,
    MOST_PARENTS, OTHER_MODULES, PLAIN_DUNDERS, PLAIN_IMPORTS, PLAIN_RUN_KEYWORDS, SIGHT_IMPORTS, SYS_DATA, UNFILED,
    _PathWord, _aliases, _binding_counts, _body_nodes, _canonical, _chooses, _constant_of, _data_attribute, _given_in,
    _given_once, _held_alone, _held_by_module, _import_names, _is_an_interpreter, _is_name, _is_new, _joins_text,
    _lines_of, _local_module, _matched_all_of, _may_give_itself, _member_names, _outside_standard_library,
    _part_of_module_value, _path_source, _plain_commands, _plain_targets, _plain_text, _pure, _reaches_in,
    _rebound_names, _self_name, _slice_of, _spelled_list, _string_annotations, _tells_apart, _with_handed, _written_out)
from code_writes.python_values import _Values  # noqa: F401

#: The calls of BEYOND_THE_CODE_CALLS that write through a descriptor: they are handed the path they open themselves,
#: so module_code counts them as the calls of a module from outside.
_DESCRIPTOR_CALLS = frozenset({"os.open", "os.write"})
#: The modules whose functions write files: one handed on by its name may be called where no call says so.
_WRITING_MODULES = frozenset({"io", "os", "shutil"})


def _not_the_guard_hook(path: str) -> bool:
    """The check the guard replaces: no path is the hook, so a command that names it counts its words."""
    return False


#: Whether `path` is the guard's hook as the deployment placed it. area-guard.py sets it once, as it is loaded.
is_the_guard_hook = _not_the_guard_hook


def _may_be_swapped(reads: frozenset[str]) -> bool:
    """The check the guard replaces: the call may put something else in the hook's place."""
    return False


#: Whether the call being judged leaves a run of the hook as its code spells it, `reads` being the variables of the
#: environment the hook's path is read from. area-guard.py sets it once, as it is loaded.
question_stands = _may_be_swapped


def _may_write(words: list[str], own_environment: bool) -> bool:
    """The check the guard replaces: any command may write what it is handed."""
    return False


#: Whether the words of a command the code runs as a list, its program first, only read (a `git config` of one
#: key, `otool -L`, a `git rev-parse`), told whether to take only what reads whatever its variables are: its
#: words then name no file it writes. area-guard.py sets it once, as it is loaded.
only_reads = _may_write


def _may_stand_in() -> bool:
    """The check the guard replaces: a file of this machine may run where the code imports a standard module."""
    return False


#: Whether every standard module a Python call of the line imports is the standard one, no file of the folders it
#: looks in standing under its name. area-guard.py sets it once, as it is loaded.
standard_imports_hold = _may_stand_in


#: Whether a removal read at one folder may lose a place the guard keeps. area-guard.py sets it once, as it is loaded;
#: until then every folder may, and a removal is read with all its names.
folder_holds_kept_place: Callable[[str], bool] = lambda folder: True


@functools.lru_cache(maxsize=None)
def _reader(code: str) -> _Reader:
    """The one reading of `code`: every question of a call of the hook is asked of it, so each code is parsed and
    its names read once, however many files a call runs and however often it asks. No question changes the tree.
    Raises what parsing raises for code that does not parse."""
    return _Reader(code, parsed(code))


def _splits_written_out(code: str) -> str:
    """`code` with each split of a string it holds written as the list it makes (`"rm x".split()` as `["rm", "x"]`),
    so that what is done with the words is read as for a list written so. Each list is written over the text where its
    call stands, its lines kept: a long expression is read as before, as no tree is walked down or written out."""
    if "split" not in code:
        return code
    reader = _reader(code)
    found = [(call, words) for call in reader._calls if (words := reader._split_string(call)) is not call]
    if not found:
        return code
    lines = [line.encode("utf-8", "surrogatepass") for line in _lines_of(code)]    # a column counts bytes
    starts = list(itertools.accumulate(map(len, lines), initial=0))
    text = b"".join(lines)
    spans = [(starts[call.lineno - 1] + call.col_offset, starts[call.end_lineno - 1] + call.end_col_offset, words)
             for call, words in found]
    parts: list[bytes] = []
    kept = 0        # how far the text is taken up
    for start, end, words in sorted(spans, key=lambda span: (span[0], -span[1])):
        if start < kept:        # a call inside one already written over
            continue
        listed = ", ".join(repr(word.value) for word in words.elts)
        below = "\n" * len(_lines_of(text[start:end].decode("utf-8", "surrogatepass"))[1:])
        parts += [text[kept:start], f"[{listed}{below}]".encode("utf-8", "surrogatepass")]
        kept = end
    return b"".join([*parts, text[kept:]]).decode("utf-8", "surrogatepass")


def _writes_reader(code: str) -> _Reader:
    """The reader of what `code` writes. A command that asks the guard's hook names no file it writes (see
    ASKS_THE_HOOK), so it is read as the command without the hook, the words and the options of the run: they are
    dropped from the call, and the code is read again as the tree is written out, so that no part of what the result of
    the command is given to (`answer = subprocess.run(...)`) carries them back. What is dropped is still code that
    runs, so each stands at the end as a statement of its own, and what it writes is read."""
    reader = _reader(code)
    if not reader.asking_lists():
        return reader
    tree = own_tree(code)       # a tree of its own: the words are dropped from it
    dropped = []
    asking = _Reader(code, tree)
    for line in asking.asking_lists():
        dropped += [line.elts[1], *line.elts[3:]]
        line.elts = [line.elts[0], line.elts[2]]
    for call in asking.asking_calls:
        dropped += [keyword.value for keyword in call.keywords]
        call.keywords = []
    tree.body += [ast.Expr(word.value if isinstance(word, ast.Starred) else word) for word in dropped]
    return _reader(ast.unparse(ast.fix_missing_locations(tree)))


def holds_for_this_call(code: str) -> bool:
    """Whether a reading made of `code` went by the call being judged (a question to the hook, whether the standard
    modules are the standard ones), so that another call may read it otherwise: such a reading is not kept."""
    try:
        readers = (_reader(code), _writes_reader(code))
    except (SyntaxError, ValueError, RecursionError):
        return False
    return any(reader.asked_the_call or reader.asked_the_line for reader in readers)


def asks_the_hook(code: str) -> bool:
    """Whether `code` asks the guard's hook a question held to its call, as its lists are written
    (_Reader.question_lists)."""
    try:
        reader = _reader(_splits_written_out(code))
        return any(not reader._asks_anywhere(line) for _, line in reader.question_lists()[0])
    except (SyntaxError, ValueError, RecursionError):
        return False


def hook_names_asked(code: str) -> frozenset[str]:
    """The variables `code` reads the guard's hook from, for a question whose words are not held to what the call sets
    (ASKS_OF_ANY_ENVIRONMENT): what the line puts there does not decide whether it is a question."""
    if not any(word in code for word in ASKS_OF_ANY_ENVIRONMENT):
        return frozenset()
    try:
        reader = _reader(_splits_written_out(code))
        return frozenset().union(*(reader._asks_the_hook(line) or () for _, line in reader.question_lists()[0]
                                   if reader._asks_anywhere(line)))
    except (SyntaxError, ValueError, RecursionError):
        return frozenset()


def environment_given(code: str, *, by_its_runs: bool = True) -> frozenset[str] | None:
    """The names of the environment `code` sets for what it runs, in its own (`os.environ[…] = …`) and, with
    `by_its_runs`, by an `env=`, which reaches that child alone; None where that cannot be told, as for code that does
    not parse."""
    try:
        return _reader(code).environment_given(by_its_runs=by_its_runs)
    except (SyntaxError, ValueError, RecursionError):
        return None


@functools.lru_cache(maxsize=None)
@text_reads.kept("written_code", variants=({}, {"known_writes_only": True}), unless=holds_for_this_call)
def written_code(code: str, *, known_writes_only: bool = False, operands: bool = True) -> str:
    """The source of every part of `code` that can name a file it writes, one part a line, or the
    whole code when it does not parse. Without `operands`, the words a call that runs a command this module
    does not know as one that only reads is handed (`subprocess.run(["flake8", "scripts"])`) are not parts: they
    are where the command may write, not where the code does, and the command line it runs is read as a line of its
    own (commands_run), where a program the table knows as a writer names what it writes. A code that spells the name
    of such a program (`cp`) anywhere keeps them: it may hand the words to it by a list it builds. With
    `known_writes_only`, only the names a call known to
    write the file it is given (an `open` in a writing mode, a path's method that writes, one of
    a local write of the program table, a call that runs a command, a move to another folder: `os.chdir`) is handed, each as a string literal on a line of its own:
    every string its target is made of, through the values its names were given and the calls known
    to only turn values into others (`os.path.join("d", "a")`, `Path("d", "a")`, `d + "/" + n`), and
    a path made of strings joined by `/` as one name too (`Path("d") / "a"` is also `d/a`). A string
    handed to a call this module does not know is that call's to place (`setting("areas.txt")` may
    join it to a folder of its own), even inside a target (`open(setting("state.json"), "w")`).

    A call of the hook reads each code once, though it asks of it more than once."""
    try:
        reader = _writes_reader(_splits_written_out(code))
    except (SyntaxError, ValueError):
        return code
    return reader.written(known_writes_only=known_writes_only, operands=operands)


def module_code(code: str, read: frozenset[str]) -> str | None:
    """The source of the parts of a module a call imports that can reach a file it writes: what a call known to write,
    a call of a module that is none of `read` (the names of the files the call was read to import), or a method of what
    such a call gave is handed, through the values its names were given and the arguments of the module's own functions.
    A string the module only keeps, or hands among what is its own, is none. None where the whole module is to be read:
    it does not parse, hands on something that writes other than by calling it, or runs code that is not in it."""
    try:
        reader = _writes_reader(code)
    except (SyntaxError, ValueError, RecursionError):
        return None
    return reader.reaching_writes(read)


def taken_away_code(code: str) -> str:
    """The source of every part of `code` that names a path a call moves away or removes (`os.rename(src, dst)`:
    `src`; `shutil.rmtree(folder)`: `folder`; `Path(p).rename(dst)`: `Path(p)`), one part a line. Where what is removed
    stays in folders the code holds, those folders are given and not the names on the way to them; where one of them
    holds a place the guard keeps (folder_holds_kept_place), every name on the way is given instead, with the strings
    it was given (as `written_code` gives them). Nothing for code that does not parse: it runs nothing."""
    narrowed, folders = _taken_away_in_folders(code)
    return _taken_away_by_names(code) if any(map(folder_holds_kept_place, folders)) else narrowed


@functools.lru_cache(maxsize=None)
@text_reads.kept("taken_away_paths", encode=list, decode=tuple, unless=holds_for_this_call)
def taken_away_paths(code: str) -> tuple[str, ...]:
    """The paths `code` moves away or removes that it composes whole, no string of it naming them (`Path.home()`,
    `os.environ["HOME"]`, the words of a listed `rm` or `mv`), and the folders what is removed stays in (a caller that
    asks about a folder above another takes those too). Nothing for code that does not parse."""
    try:
        reader = _writes_reader(code)
        return tuple(dict.fromkeys(reader.taken_away_paths()))
    except (SyntaxError, ValueError, RecursionError):
        return ()


@functools.lru_cache(maxsize=None)
@text_reads.kept("taken_away_in_folders", decode=lambda kept: (kept[0], tuple(kept[1])), unless=holds_for_this_call)
def _taken_away_in_folders(code: str) -> tuple[str, tuple[str, ...]]:
    """taken_away_code read in the folders what is removed stays in, and those folders."""
    try:
        reader = _writes_reader(code)
    except (SyntaxError, ValueError, RecursionError):
        return "", ()
    folders: set[str] = set()
    return reader.taken_away_targets(folders), tuple(sorted(folders))


@functools.lru_cache(maxsize=None)
@text_reads.kept("taken_away_by_names", unless=holds_for_this_call)
def _taken_away_by_names(code: str) -> str:
    """taken_away_code read with every name on the way."""
    try:
        reader = _writes_reader(code)
    except (SyntaxError, ValueError, RecursionError):
        return ""
    return reader.taken_away_targets()


@functools.lru_cache(maxsize=None)
@text_reads.kept("linked_code", unless=holds_for_this_call)
def linked_code(code: str) -> str:
    """The source of every part of `code` that names what a call makes a link to (`os.symlink(src, dst)` and
    `os.link(src, dst)`: `src`; `Path(dst).symlink_to(target)` and `hardlink_to(target)`: `target`), one part a line, with
    the strings its names were given (as `written_code` gives them). Nothing for code that does not parse."""
    try:
        reader = _writes_reader(code)
    except (SyntaxError, ValueError, RecursionError):
        return ""
    return reader.linked_targets()


@functools.lru_cache(maxsize=None)
def takes_away_where_unknown(code: str) -> bool:
    """Whether `code` moves away or removes a path it does not hold (`os.rename(os.environ["SRC"], dst)`): a
    path the program takes in as it runs. Code that does not parse runs nothing, so it does not."""
    try:
        reader = _writes_reader(code)
    except (SyntaxError, ValueError, RecursionError):
        return False
    return reader.takes_away_where_unknown()


def with_arguments(code: str, words: list[str], *, looking: bool = False, ungiven: str = "") -> str:
    """`code` with `sys.argv[n]` (and a slice of it) written out as the word of `words` it stands for, or
    `code` as it is when it does not parse. `looking` and `ungiven` are _Arguments'."""
    return _with_arguments(code, tuple(words), looking, ungiven)


@functools.lru_cache(maxsize=None)
def _with_arguments(code: str, given: tuple[str, ...], looking: bool, ungiven: str) -> str:
    """with_arguments, read once for the same words."""
    words = list(given)
    try:
        return ast.unparse(_Arguments(words, looking=looking, ungiven=ungiven).visit(own_tree(code)))
    except (SyntaxError, ValueError, RecursionError):
        return code


#: The calls that load the file at a path as a module, the path their second argument.
_LOADERS = frozenset({"SourceFileLoader", "spec_from_file_location"})
#: The calls that give the file they are handed, spelled another way.
_SAME_FILE_CALLS = PATH_MAKERS | _SPELLING_CALLS | {"posixpath.abspath", "posixpath.realpath", "posixpath.normpath"}
#: A word the shell fills in, which names no file as it stands.
_FILLED_IN = re.compile(r"[$`*?\[]")
#: Code that drops the script's own name from its words, so that each word moves one place down.
_DROPS_A_WORD = re.compile(r"\bdel\s+(?:sys\.)?argv\[(?:0|:1)\]|\bargv\.pop\(0\)|\bargv(?:\[:\])?\s*=\s*(?:sys\.)?argv\[1:\]")


def handed_runs(code: str, words: list[str]) -> list[str]:
    """The command lines that run a file `code` takes from the `words` it is handed (`runpy.run_path(sys.argv[1])`,
    `exec(open(sys.argv[1]).read())`), which it runs only with the words written out: each file named by a word as it
    stands, with the words after it."""
    return list(_handed_runs(code, tuple(words)))


@functools.lru_cache(maxsize=None)
def _handed_runs(code: str, given: tuple[str, ...]) -> tuple[str, ...]:
    """handed_runs, read once for the same code and words: a command line asks it again for every reading it is given."""
    words = list(given)
    named = {word for word in words if word and not _FILLED_IN.search(word)}
    if not named or "argv" not in code and "argparse" not in code:
        return ()
    lines: list[str] = []
    before = set(commands_run(code))
    for shifted in (False, True) if _DROPS_A_WORD.search(code) else (False,):
        try:
            filled = ast.unparse(_Arguments(words, running=True, shifted=shifted).visit(own_tree(code)))
            files = _reader(filled).files_run_of(named)
        except (SyntaxError, ValueError, RecursionError):
            continue
        lines += [shlex.join(["python3", file, *words[words.index(file) + 1:]]) for file in files]
        lines += [line for line in commands_run(filled) if line not in before and _starts_one_of(line, named)]
    return tuple(dict.fromkeys(lines))


def _starts_one_of(line: str, named: set[str]) -> bool:
    """Whether the program of `line`, or the file an interpreter there is handed first, is one of `named`."""
    try:
        parts = shlex.split(line)
    except ValueError:
        return False
    while parts and "=" in parts[0]:
        parts = parts[1:]
    return bool(parts) and (parts[0] in named
                            or len(parts) > 1 and parts[1] in named and language_of(parts[0]) in ("python", "shell"))


def written_with_arguments(code: str, words: list[str], *, operands: bool = True) -> str:
    """`written_code` for a file of code handed `words` as its arguments: the source of every part that
    can name a file it writes, with `sys.argv[n]` (and a slice of it) written out as the word it stands
    for. When the code also writes where the code alone does not say (a target that is not made of what
    the code holds: `open(args.out, "w")`), or does not parse, every word is a part too. `operands` is
    written_code's."""
    quoted = "\n".join(repr(word) for word in words)
    try:
        tree = _Arguments(words).visit(own_tree(code))
        filled = ast.unparse(tree)
        reader = _writes_reader(filled)
    except (SyntaxError, ValueError, RecursionError):
        return quoted
    parts = reader.written_targets(operands=operands)
    return f"{parts}\n{quoted}" if reader.writes_where_unknown() else parts


def writes_where_unknown(code: str, words: list[str] | None = None) -> bool:
    """Whether `code` writes somewhere the code alone does not say (`written_with_arguments` then
    takes every word it is handed for a part): a target made of what it does not hold, or a function
    that writes handed on, or a target made of a value the program takes in as it runs (the
    environment, standard input, what a file holds). `words` are the arguments of a file of code, read
    as `sys.argv`. Code that does not parse counts: where it writes cannot be told. So does code that
    hands its writing to what was not read (`writes_beyond_the_code`)."""
    try:
        filled = code if words is None else with_arguments(code, words)
        reader = _writes_reader(filled)
    except (SyntaxError, ValueError, RecursionError):
        return True
    return reader.writes_where_unknown() or reader.writes_where_read() or reader.writes_beyond_the_code()


def commands_run(code: str) -> list[str]:
    """The command lines `code` runs through a call that runs a command (RUNS_COMMAND): a list of words
    joined as a shell would read them (`subprocess.run(["git", "push", "--no-verify"])`), a string the
    shell runs as it stands (`os.system("git push -n")`, `shell=True`), and the variables an `env=`
    mapping sets written before it (`GIT_CONFIG_COUNT=1 git push`). A word made of what the code holds
    is written out; one it does not hold is `_`. Code that does not parse runs nothing it can tell."""
    return list(_commands_run(code))


@functools.lru_cache(maxsize=None)
@text_reads.kept("commands_run", encode=list, decode=tuple)
def _commands_run(code: str) -> tuple[str, ...]:
    try:
        return tuple(_reader(code).commands_run())
    except (SyntaxError, ValueError):
        return ()


def put_lines(code: str, words: list[str] | None = None) -> list[str]:
    """The command lines that put files where `code` puts them, with `sys.argv[n]` written out as the word of `words`
    it stands for: what it runs (commands_run), from the folder `cwd=` names, and a `cp`, `mv` or `ln` for what it
    copies, moves, links or writes from a file itself. For the reader of what a line writes (calls.line_writes)."""
    try:
        return _reader(with_arguments(code, words) if words else code).put_lines()
    except (SyntaxError, ValueError, RecursionError):
        return []


def read_nodes(code: str) -> list[tuple[ast.Call, ast.expr]]:
    """(the call, what names the file) for each call of `code` that reads one, as nodes of syntax_trees.parsed(code)."""
    try:
        return _reader(code).read_nodes()
    except (SyntaxError, ValueError, RecursionError):
        return []


def written_nodes(code: str) -> list[tuple[ast.Call, ast.AST]]:
    """(the call, what it writes) for each call of `code` known to write, as nodes of syntax_trees.parsed(code)."""
    try:
        return _reader(code).written_nodes()
    except (SyntaxError, ValueError, RecursionError):
        return []


def without_printed_text(code: str) -> str:
    """`code` with every string it only prints written as an empty one: what `print` (to a standard
    stream), a write to one or `sys.exit` is handed as a plain string or an f-string that calls
    nothing. A path in such a sentence is told to the reader, not opened. Code that does not parse is
    given as it is."""
    try:
        reader = _reader(code)
    except (SyntaxError, ValueError):
        return code
    return reader.without_printed_text()


@text_reads.kept("git_skip")
def git_skip(code: str) -> str | None:
    """The way to run git without its hooks that a call running a command is handed together with git,
    or None. Every string the call's arguments are made of counts, through the values their names
    were given, however the code puts them together (`" ".join(...)`, `"git push " + flag`, an
    f-string). A call made by name (`exec`, `getattr(subprocess, "run")`, `__import__`) counts as one
    that runs a command. A variable set for the whole program (`os.environ[...]`, `os.putenv`) counts
    with any such call that is handed git. Strings cut so that no one of them holds the word
    (`"--no-" + "verify"`) are not seen."""
    try:
        reader = _reader(code)
    except (SyntaxError, ValueError):
        return None
    found = reader.git_skip()
    return found[1] if found else None


def skip_line(code: str, line: str | None) -> int | None:
    """The line of `code` whose call runs the command line `line` (commands_run), or else whose call is handed git
    with a way to skip its hooks (git_skip); None where no call tells. For a refusal that names the place."""
    try:
        reader = _reader(code)
    except (SyntaxError, ValueError):
        return None
    if line is not None and (number := reader.line_running(line)):
        return number
    found = reader.git_skip()
    return found[0].lineno if found else None


def stays_here(code: str) -> bool:
    """Whether `code` can do nothing but compute and read or write this machine's files (reaches_out
    finds nothing)."""
    return reaches_out(code) is None


@text_reads.kept("reaches_out")
def reaches_out(code: str) -> str | None:
    """Why `code` may reach past this machine, in a few words naming the first part that does, or None
    when it can do nothing but compute and read or write this machine's files: it parses,
    imports only LOCAL_MODULES, names no DYNAMIC builtin and no dunder, hands on nothing it does not
    know (see the module's docstring), and every call in it is one this module knows (a pure one, an
    `open`, a path's method, one of the local writes of the program table, a function the code defines and does not rebind). A
    URL in such code is text it holds, not a place it reaches."""
    try:
        reader = _reader(code)
    except (SyntaxError, ValueError):
        return "it does not parse as Python"
    return reader.reaches_out()


class _Reader(_Values, _ReadCalls, _Targets, _Commands):
    def __init__(self, code: str, tree: ast.Module) -> None:
        self._code = code
        self._tree = tree
        self._modules: dict[str, str] = {}       # a name bound by an import -> the dotted name it stands for
        self._values: dict[str, list[ast.AST]] = {}
        self._assigned: dict[str, list[tuple[ast.AST, ast.AST]]] = {}        # name -> (the target, the value) given
        # what _values_at works out, each only for a name it is asked about
        self._bodies: list[tuple[tuple[int, int], tuple[int, int], ast.FunctionDef | ast.AsyncFunctionDef]] | None = None
        self._standing: dict[tuple[int, int], ast.FunctionDef | ast.AsyncFunctionDef | None] = {}   # _function_at
        self._own_names: dict[int, set[str]] = {}                           # a function -> names it alone holds
        self._own_values: dict[tuple[int, str], list[ast.AST]] = {}          # (function, name) -> values given there
        self._functions: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
        self._classes: dict[str, ast.ClassDef] = {}
        self._writing_members: frozenset[str] = frozenset()     # settled by _reading_classes
        self._judging_classes = False
        self._class_gives: dict[str, list[ast.AST]] | None = None      # _given_by_a_class, once asked
        self._used_up_names: set[str] = set()    # loop names every read of which goes no further (_used_up)
        self._counts: dict[str, int] = {}        # name -> how many bindings it has (_binding_counts)
        self._splatted = False                   # some call is handed `*arguments` or `**options`
        self._bound = False                      # the parameters were bound to the arguments of the calls
        self._held_in: path_values.PathFolders | None = None                 # _folders
        self.asked_the_call = False              # a question in it was judged by the call (question_stands)
        self.asked_the_line = False              # an answer went by the line judged (standard_imports_hold)
        self.asking_calls: list[ast.Call] = []   # the calls that run a list of question_lists
        # whether a put-together value is one the code holds (_is_held), by node and by shape: asked only once the
        # names have their values (_read_bindings, below), which no later question changes
        self._held_nodes: dict[ast.AST, bool] = {}
        self._held_shapes: dict[int, bool] = {}
        self._shape_numbers: dict[ast.AST, int] = {}     # shape_number's, for the nodes of this tree
        self._shapes: dict[tuple, int] = {}
        self._handed: dict[str, list[ast.FunctionDef | ast.AsyncFunctionDef]] = {}   # _handed_functions, once bound
        self._rebound: set[str] = set()          # names something other than one def or one import binds
        self._aliases: dict[str, ast.expr] = {}  # a name one plain assignment alone binds -> what it is given
        self._given_once: dict[str, ast.expr] = {}   # the same, whatever the value is (_joined)
        self._resolving: set[str] = set()        # the aliases being followed, so a cycle stops
        self._nodes = walked(tree)               # the tree, walked once for every reading of it
        self._calls = walked_of(tree, ast.Call)
        self._read_bindings()
        self._called = {id(node.func) for node in self._calls}

    def written(self, *, known_writes_only: bool = False, operands: bool = True) -> str:
        if not known_writes_only and self._hands_on_unknown() is not None:
            # a folder spelled by dots or a bare name is no name in the code itself: it is put beside it as one
            return "\n".join([self._code, *(repr(folder.value) for call in self._calls
                                            for folder in self._folder_destination(call))])
        if known_writes_only:
            names: list[str] = []
            for target in self._every_target(known_writes_only=True, operands=operands):
                self._as_written(target, set(), names)
                self._known_strings(target, set(), names)
            return "\n".join(repr(name) for name in dict.fromkeys(names))
        return self.written_targets(operands=operands)

    def _every_target(self, **how: bool) -> Iterator[ast.AST]:
        """What the code writes: the targets of its calls (_targets, by `how`), and what its subscripts hand a
        `__getitem__` of its own."""
        for node in self._calls:
            yield from self._targets(node, **how)
        yield from self._indexed

    def written_targets(self, *, operands: bool = True) -> str:
        """The source of the targets of the calls that write, and of the values their names were given."""
        targets = list(self._every_target(operands=operands))
        seen: set[int] = set()
        parts: list[str] = []
        for target in targets:
            self._sources(target, seen, parts, joined=True)
        return "\n".join(parts)

    def reaching_writes(self, read: frozenset[str]) -> str | None:
        """What module_code gives for the code read."""
        if self._may_write_unseen():
            return None
        outside = {module.partition(".")[0] for module in self._modules.values()} - read - {""}

        def from_outside(node: ast.AST) -> bool:
            return isinstance(node, ast.Call) and (self._dotted(node.func) or "").partition(".")[0] in outside

        given = {name.id for node in self._nodes if isinstance(node, (ast.Assign, ast.AnnAssign, ast.withitem))
                 and from_outside(getattr(node, "value", None) or getattr(node, "context_expr", None))
                 for bound in getattr(node, "targets", None) or [getattr(node, "target", None),
                                                                 getattr(node, "optional_vars", None)]
                 if bound is not None for name in ast.walk(bound) if isinstance(name, ast.Name)}

        def on_given(call: ast.Call) -> bool:
            """Whether it is a method of what a call from outside gave: under a name, or called on at once."""
            held: ast.AST = call.func
            while isinstance(held, ast.Attribute):
                held = held.value
                if from_outside(held) or isinstance(held, ast.Name) and held.id in given:
                    return True
                held = held.func if isinstance(held, ast.Call) else held
            return False

        seen: set[int] = set()
        parts: list[str] = []
        for call in self._calls:
            if not (on_given(call) or from_outside(call) or self._targets(call, known_writes_only=True)):
                continue
            for target in self._targets(call):
                self._sources(target, seen, parts, joined=True)
                for value, name in self._given_to_parameters(call, target):
                    self._sources(value, seen, parts, name, joined=True)
        return "\n".join(parts)

    def _may_write_unseen(self) -> bool:
        """Whether the code may write by what no call of it names: it hands on, other than by calling it, a function or
        a method that writes, or a module that holds such, or it runs code it makes or finds."""
        writers = _local_writes() | FOLDER_MOVES | {"open"}
        for node in self._nodes:
            if isinstance(node, ast.Call) and self._dotted(node.func) in BEYOND_THE_CODE_CALLS - _DESCRIPTOR_CALLS:
                return True
            if not isinstance(node, (ast.Name, ast.Attribute)) or not isinstance(node.ctx, ast.Load) \
                    or id(node) in self._called:
                continue
            name = self._dotted(node)
            if name in writers:
                return True
            if name is None and isinstance(node, ast.Attribute) and node.attr in _receiver_writes() - {"replace"}:
                return True
            if isinstance(node, ast.Name) and self._modules.get(node.id) in _WRITING_MODULES \
                    and not isinstance(self._parents.get(id(node)), ast.Attribute):
                return True
        return False

    def taken_away_targets(self, folders: set[str] | None = None) -> str:
        """The source of what the calls move away or remove, and of the values their names were given. With `folders`,
        what stays in folders the code holds is given as those folders, which are put into `folders` too."""
        seen: set[int] = set()
        parts: list[str] = []
        for call in self._calls:
            for target in self._taken_away(call):
                self._sources(target, seen, parts, joined=True, folders=folders)
                for value, name in self._given_to_parameters(call, target):
                    self._sources(value, seen, parts, name, joined=True, folders=folders)
        for index in self._indexed:
            self._sources(index, seen, parts, joined=True, folders=folders)
        return "\n".join(parts)

    def taken_away_paths(self) -> Iterator[str]:
        """Each path what a call moves away or removes stands for, where all of it composes."""
        for call in self._calls:
            targets = [*self._listed_removal(call)]
            for target in self._taken_away(call):
                targets += [target, *(value for value, _ in self._given_to_parameters(call, target))]
            for target in targets:
                yield from self._whole_paths(target)
        yield from self._emptied_folders()

    def linked_targets(self) -> str:
        """The source of what the calls make a link to, and of the values their names were given."""
        seen: set[int] = set()
        parts: list[str] = []
        for target in (t for node in self._calls for t in self._linked(node)):
            self._sources(target, seen, parts, joined=True)
        return "\n".join(parts)

    def read_nodes(self) -> list[tuple[ast.Call, ast.expr]]:
        return [(call, path) for call in self._calls for path in self._read_from(call)]

    def written_nodes(self) -> list[tuple[ast.Call, ast.AST]]:
        return [(call, target) for call in self._calls if not self._runs_command(call)
                for target in self._targets(call, known_writes_only=True)]

    def _linked(self, call: ast.Call) -> list[ast.AST]:
        """What `call` makes a link to: the first argument of a function of the program table that links local files
        (`os.symlink`, `os.link`) and of a path's method that does (`symlink_to`, `hardlink_to`)."""
        if self._defined_call(call):
            return []
        name = self._dotted(call.func)
        if name is None and isinstance(call.func, ast.Attribute):
            if call.func.attr not in _receiver_links():
                return []
        elif name not in _local_links():
            return []
        return [*call.args[:1], *(k.value for k in call.keywords if k.arg in _LINK_KEYWORDS)]

    def takes_away_where_unknown(self) -> bool:
        """Whether a call moves away or removes a path the code does not hold (a name an unknown call gave, a
        value the program takes in as it runs: the environment, standard input, what a file holds)."""
        return any(not self._held(target, frozenset()) or self._reads_in(target, frozenset())
                   for node in self._calls for target in self._taken_away(node))

    def _taken_away(self, call: ast.Call) -> list[ast.AST]:
        """What `call` takes away from where it is: the path a function of the program table that moves or removes
        local files is handed first (`os.rename`, `shutil.move`, `shutil.rmtree`, `os.remove`), and the receiver of a
        path's method that does (`rename`, `replace`, `unlink`). What a move puts somewhere is no part of it."""
        if self._defined_call(call):
            return []
        name = self._dotted(call.func)
        # `map(shutil.rmtree, folders)` removes what the list holds: the function is handed on, not called. A list
        # whose elements the code does not show is left unread, so its names on the way are not read as removed
        if name == "map" and len(call.args) == 2 and self._dotted(call.args[0]) in _local_takes_away():
            return self._folders().elements(call.args[1])
        if name is None and isinstance(call.func, ast.Attribute):
            method, receiver = call.func.attr, call.func.value
            replaces_text = method == "replace" and self._replaces_text_or_date(call, receiver)
            return [receiver] if method in _receiver_takes_away() and not replaces_text else []
        if name in _local_takes_away():
            return [*call.args[:1], *(k.value for k in call.keywords if k.arg in _SOURCE_KEYWORDS)]
        return []

    def writes_where_unknown(self) -> bool:
        """Whether a call writes a target the code does not hold (a value of `sys.argv` the reading
        could not write out, a name an unknown call gave), or the code hands on a function or a method
        that writes (`functools.reduce(open, [path, "w"])`: the call that writes is not in the code)."""
        handed = self._hands_on_unknown()
        if handed is not None and (not isinstance(handed, ast.Attribute) or self._dotted(handed) is not None
                                   or handed.attr in _receiver_writes() or handed.attr == "open"
                                   or self._transfers_path(handed)):
            return True
        return any(not self._held(target, frozenset()) for target in self._every_target())

    def writes_where_read(self) -> bool:
        """Whether a call writes a target made of a value the program takes in as it runs (the
        environment, standard input, what a file holds): the code holds the target as a name, and
        `_held` takes `os.environ` for one of its own values."""
        return any(self._reads_in(target, frozenset()) for target in self._every_target())

    def writes_beyond_the_code(self) -> bool:
        """Whether the code may write through what this reading did not read: it brings in a module
        that is not of the standard library (a file of the folder, an installed package: what its
        functions write is in a file that was not read), or calls what writes through a file
        descriptor or runs code it builds (BEYOND_THE_CODE_CALLS). Code that uses the standard library
        alone and names where it writes is not."""
        for node in walked_of(self._tree, ast.Import, ast.ImportFrom, ast.Call):
            if isinstance(node, ast.Import) and any(_outside_standard_library(alias.name) for alias in node.names):
                return True
            if isinstance(node, ast.ImportFrom) and (node.level or _outside_standard_library(node.module or "")):
                return True
            if isinstance(node, ast.Call) and self._dotted(node.func) in BEYOND_THE_CODE_CALLS:
                return True
        return False

    def reaches_out(self) -> str | None:
        if (handed := self._hands_on_unknown()) is not None:
            return f"it hands on `{self._source(handed)}` without calling it"
        for node in walked_of(self._tree, ast.Import, ast.ImportFrom, ast.Name, ast.Attribute, ast.Call):
            if isinstance(node, ast.Import):
                if names := [alias.name for alias in node.names if not _local_module(alias.name)]:
                    return f"it imports `{names[0]}`"
            elif isinstance(node, ast.ImportFrom):
                if node.level or not _local_module(node.module or ""):
                    return f"it imports from `{'.' * node.level}{node.module or ''}`"
            elif isinstance(node, ast.Name):
                if node.id in DYNAMIC or node.id.startswith("__"):
                    return f"it names `{node.id}`"
            elif isinstance(node, ast.Attribute):
                if node.attr.startswith("__"):
                    return f"it names `{node.attr}`"
            elif (isinstance(node, ast.Call) and not self._known(node)
                  and self._dotted(node.func) not in BASE_FOLDERS):
                return f"it calls `{self._source(node.func)}`, a call the guard does not know"
        return None

    def without_printed_text(self) -> str:
        texts = [arg for node in self._calls if self._prints(node) for arg in node.args if _plain_text(arg)]
        return blanked(self._code, texts)

    def _runs_reading_list(self, call: ast.Call, *, known_writes_only: bool) -> bool:
        """Whether `call` runs a command handed as a list that only reads (only_reads). Where only the calls known
        to write are counted, a list written there with no `shell=` or `**` is one only_reads takes with variables
        of its own (a `git config`). Any other counts only in a plain code (_plain): one of LIST_RUNNERS handed the
        list alone, written there or by a name one statement gives it and nothing else uses, and no option but
        PLAIN_RUN_KEYWORDS."""
        first = call.args[0] if call.args else None
        if known_writes_only and _spelled_list(first) and not any(k.arg in ("shell", None) for k in call.keywords) \
                and only_reads([self._word(each) for each in first.elts], True):
            return True
        if isinstance(first, ast.Name):
            first = self._given_alone(first.id)
        return _spelled_list(first) and self._dotted(call.func) in LIST_RUNNERS and len(call.args) == 1 \
            and all(k.arg in PLAIN_RUN_KEYWORDS for k in call.keywords) \
            and (only_reads([self._held_word(each) for each in first.elts], False) or self._shell_only_reads(first)) \
            and self._runs_as_spelled()    # last: it walks the whole code, and few lists only read

    def _shell_only_reads(self, line: ast.List | ast.Tuple) -> bool:
        """Whether `line` runs a shell's code handed words, that code is plain commands in a row (_plain_commands),
        and each of them only reads (only_reads): what it is handed is then read and nothing more."""
        if not self._words_handed_to_shell(line) \
                or posixpath.dirname(self._held_word(line.elts[0])) not in SYSTEM_SHELL_FOLDERS:
            return False
        commands = _plain_commands(self._held_word(line.elts[2]))
        return bool(commands) and all(only_reads(words, False) for words in commands)

    def _runs_as_spelled(self) -> bool:
        """Whether a call of the code does what its words say: the code is plain (_plain) and what it imports of
        the standard library is what runs (standard_imports_hold, asked each time: it depends on the line)."""
        if not self._plain:
            return False
        self.asked_the_line = True
        return standard_imports_hold()

    def asking_lists(self) -> list[ast.List | ast.Tuple]:
        """The lists of words that only ask the guard's hook (ASKS_THE_HOOK): one handed alone to a call that runs
        what a list spells (LIST_RUNNERS), or given by name to it and used nowhere else. None of them where the code
        can put another program or hook in the run's way; nor, for a word held to the call (all but
        ASKS_OF_ANY_ENVIRONMENT), where it or the call being judged may put another variable there (question_stands)."""
        found, reads = self.question_lists()
        if not found or "str" in self._counts or self._environment_put is None or self._replaces_the_run():
            return []
        held = [line for _, line in found if not self._asks_anywhere(line)]
        if held:
            self.asked_the_call = True
            if self.environment_given() is None or not all(map(_words_only, self._environment_put)) \
                    or not question_stands(reads):
                found = [(call, line) for call, line in found if line not in held]
        self.asking_calls = [call for call, _ in found]
        return [line for _, line in found]

    def _hook_path(self, node: ast.expr) -> frozenset[str] | None:
        """The variables `node` is read from, where it can only be the hook as the deployment placed it: a path
        written whole or put together under the home folder (_spelled_folder), or that as the default of a
        variable of the environment. Any other way of making it (a cut or a replacement of its text, a choice, a
        word the code takes in) gives None."""
        made: list[str] = []
        self._sources(node, set(), made)
        source = "\n".join(made)        # as it is written, with what the names in it were given
        followed: set[str] = set()
        while True:
            if isinstance(node, ast.Name) and node.id not in followed and node.id in self._given_once:
                followed.add(node.id)
                node = self._given_once[node.id]
            elif isinstance(node, ast.Call) and len(node.args) == 1 and not node.keywords \
                    and self._dotted(node.func) in PATH_MAKERS | _SPELLING_CALLS:
                node = node.args[0]
            else:
                break
        reads: frozenset[str] = frozenset()
        if isinstance(node, ast.Call) and len(node.args) == 2 and not node.keywords \
                and self._dotted(node.func) in ("os.environ.get", "os.getenv"):
            reads, node = frozenset({self._held_word(node.args[0])}), node.args[1]
        path = self._spelled_folder(node, whole=True)
        if "_" in reads or path is None or not path.startswith(("/", "~")) or "$" in path:
            return None
        if re.search(r"""["']~""", source) and "expanduser" not in source:      # a folder named `~`
            return None
        return reads if is_the_guard_hook(path) else None

    def git_skip(self) -> tuple[ast.Call, str] | None:
        # each call that runs a command -> what else is handed to it, where lambdas stand between
        handed: dict[ast.Call, list[ast.AST]] = {call: [] for call in self._calls if self._runs_command(call)}
        for call, reached in run_values.reached_by_value(self._tree, self._runs_command):
            handed.setdefault(call, []).extend(reached)
        if not handed:
            return None
        program_wide = self._environment_settings()
        for call, also in handed.items():
            strings: list[str] = []
            seen: set[int] = set()
            for node in (call, *also):
                self._all_strings(node, seen, strings)
            if not any(GIT_WORD.search(text) for text in strings):
                continue
            if found := next((m.group(0) for text in strings if (m := GIT_SKIP.search(text))), None):
                return call, found
            if program_wide:
                return call, program_wide
        return None

    def files_run_of(self, named: set[str]) -> list[str]:
        """Those of `named` that the code runs as a file: what `runpy.run_path` or a loader of a module is handed, and
        what is read for `exec`, where the path is that word itself (_file_named)."""
        found: list[str | None] = []
        for call in self._calls:
            name = self._dotted(call.func) or ""
            if name == "runpy.run_path":
                found += map(self._file_named, call.args[:1])
            elif name in _RUNS_A_FILE:
                found += map(self._file_named, self._paths_read_for(call.args[:1]))
            elif name.rpartition(".")[2] in _LOADERS:
                named_so = (each.value for each in call.keywords if each.arg in ("path", "location"))
                found += map(self._file_named, [*call.args[1:2], *named_so])
        return [file for file in dict.fromkeys(found) if file in named]

    def _paths_read_for(self, nodes: list[ast.expr]) -> list[ast.expr]:
        """The paths opened or read to make `nodes`, through the values their names were given."""
        paths: list[ast.expr] = []
        pending, seen = list(nodes), set()
        while pending:
            for part in ast.walk(pending.pop()):
                if isinstance(part, ast.Name) and part.id not in seen:
                    seen.add(part.id)
                    pending += self._values.get(part.id, [])
                elif isinstance(part, ast.Call):
                    if self._dotted(part.func) in ("open", "io.open"):
                        paths += part.args[:1]
                    elif isinstance(part.func, ast.Attribute) and part.func.attr in (*_PATH_READS, "open"):
                        paths.append(part.func.value)
        return paths

    def _file_named(self, node: ast.expr) -> str | None:
        """The string `node` is, through the one value of a name and the calls that only spell the same file another way
        (`Path(p)`, `os.path.abspath(p)`, `p.resolve()`); None for anything put together, a file under a folder too."""
        for _ in range(JOINED_PIECES):
            node = self._value(node)
            if not isinstance(node, ast.Call):
                return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None
            if len(node.args) == 1 and not node.keywords and self._dotted(node.func) in _SAME_FILE_CALLS:
                node = node.args[0]
            elif not node.args and isinstance(node.func, ast.Attribute) and node.func.attr in _SAME_PATH:
                node = node.func.value
            else:
                return None
        return None

    def commands_run(self) -> list[str]:
        lines = [line for call in self._calls for line in self._lines_of(call)]
        return self._with_pythonpath([*lines, *self._hook_runs()])

    def line_running(self, line: str) -> int | None:
        """The line of the first call that runs the command line `line`, or None."""
        return next((call.lineno for call in self._calls
                     if line in self._with_pythonpath(self._lines_of(call))), None)

    def _lines_of(self, call: ast.Call) -> list[str]:
        name = self._dotted(call.func)
        if name and RUNS_COMMAND.fullmatch(name):
            return self._lines_run(name, call)
        return self._lines_of_a_file(name, call) if name in _RUNS_A_FILE else []

    def _with_pythonpath(self, lines: list[str]) -> list[str]:
        return [" ".join([*self._given_pythonpath, line]) for line in lines]

    def _hook_runs(self) -> list[str]:
        """The command line that starts the hook for each question put to it. A question writes no file it names, but
        what the line or its `env=` sets decides which files the imports of the hook run, so they are read as for any
        run of Python."""
        hook = shlex.quote(os.path.expanduser(ENTRY_HOOK_LINK))
        return [" ".join([*self._settings(call), "python3", hook, shlex.quote(self._held_word(line.elts[2]))])
                for call, line in self.question_lists()[0]]

    def put_lines(self) -> list[str]:
        """See put_lines of the module."""
        lines: list[str] = []
        for call in self._calls:
            name = self._dotted(call.func)
            if name and RUNS_COMMAND.fullmatch(name):
                cwd = next((k.value for k in call.keywords if k.arg == "cwd"), None)
                folder = None if cwd is None else self._path(cwd)
                before = f"cd {shlex.quote(folder)} && " if folder else ""
                lines += [before + line for line in self._lines_run(name, call)]
            elif name in _RUNS_A_FILE:
                lines += self._lines_of_a_file(name, call)
            else:       # a file read and written back is no file put under another name
                lines += [shlex.join([*program, source, target])
                          for program, source, target in self._puts(name, call)
                          if source and target and source != target]
        return lines

    def _taken_whole(self, call: ast.Call) -> list[ast.Call]:
        """`call`, or, where what it runs is all a `*name` takes (`lambda *a: run(list(a))`) or a parameter of a
        lambda (`lambda c: run(c)`), such a call for each call of that lambda or function, with what that call
        hands it."""
        line = call.args[0] if call.args else None
        if isinstance(line, ast.Call) and self._dotted(line.func) in ("list", "tuple") and len(line.args) == 1:
            line = line.args[0]
        if not isinstance(line, ast.Name):
            return [call]
        for node in self._nodes:
            if not (isinstance(node, (ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef))
                    and any(inner is call for inner in ast.walk(node))):
                continue
            positional = [each.arg for each in (*node.args.posonlyargs, *node.args.args)]
            starred = node.args.vararg is not None and node.args.vararg.arg == line.id
            at = positional.index(line.id) if isinstance(node, ast.Lambda) and line.id in positional else None
            if not starred and at is None:
                continue
            names = {name for name, values in self._values.items() if values == [node]} \
                if isinstance(node, ast.Lambda) else {node.name}
            made = [each for each in self._calls if isinstance(each.func, ast.Name) and each.func.id in names]
            handed = [ast.List(elts=[word for given in each.args for word in self._unstarred(given)], ctx=ast.Load())
                      for each in made] if starred else [each.args[at] for each in made if len(each.args) > at]
            return [ast.Call(func=call.func, args=[words, *call.args[1:]], keywords=call.keywords)
                    for words in handed] or [call]
        return [call]

    def _unstarred(self, node: ast.expr) -> list[ast.expr]:
        """The words `*node` hands on where the code spells them (`*"a b".split()`), else `node` as it stands."""
        if isinstance(node, ast.Starred):
            words = self._split_string(self._value(node.value))
            if isinstance(words, (ast.List, ast.Tuple)):
                return list(words.elts)
        return [node]
