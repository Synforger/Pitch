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
import copy
import functools
import importlib
import os
import posixpath
import re
import shlex
import sys
import types
import typing
import warnings
from collections.abc import Callable, Iterable, Iterator

import path_values
import text_reads
from calls import run_values
from code_writes import handed_values, table_calls
from code_writes.file_text import READ_IN_METHODS, FileText
from escaped_dollars import as_split
from programs import registry
from syntax_trees import own_tree, parsed, shape_number, walked, walked_of

#: Standard modules whose import runs nothing but the module itself. Importing one names no function as
#: known: a module is not pure as a whole, since a function that runs a command
#: (`uuid._get_command_stdout`), evaluates a string (`typing.get_type_hints`) or takes an attribute by
#: its name (`operator.attrgetter`) sits beside the pure ones. Only PURE_FUNCTIONS are known.
LOCAL_MODULES = ("os", "posixpath", "sys", "io", "codecs", "pathlib", "shutil", "tempfile", "__future__", "re",
                 "fnmatch", "glob", "json", "shlex", "urllib.parse", "html", "textwrap", "string", "math",
                 "datetime", "time", "hashlib", "base64", "collections", "itertools", "functools", "difflib",
                 "unicodedata", "operator", "statistics", "decimal", "fractions", "uuid", "typing",
                 "dataclasses", "enum", "copy", "pprint", "csv", "bisect")
#: The path functions of `os.path`, which _canonical names `posixpath`.
_PATH_FUNCTIONS = ("join", "basename", "dirname", "exists", "lexists", "isfile", "isdir", "islink", "isabs", "abspath",
                   "realpath", "relpath", "normpath", "expanduser", "expandvars", "splitext", "split", "getsize",
                   "getmtime", "commonpath", "commonprefix", "samefile")
#: The functions of the standard modules that write no file they are handed a path for and run no
#: command or code, by module. No name that starts with `_` is listed.
_MODULE_FUNCTIONS = {
    "re": ("compile", "match", "search", "fullmatch", "sub", "subn", "split", "findall", "finditer", "escape"),
    "fnmatch": ("fnmatch", "fnmatchcase", "filter", "translate"),
    "glob": ("glob", "iglob", "escape"),
    "json": ("dumps", "loads", "dump", "load"),
    "shlex": ("split", "quote", "join", "shlex"),
    "dataclasses": ("dataclass", "field", "asdict", "astuple", "fields", "is_dataclass"),
    "urllib.parse": ("quote", "quote_plus", "unquote", "unquote_plus", "urlparse", "urlsplit", "urlunparse",
                     "urlunsplit", "urlencode", "urljoin", "urldefrag", "parse_qs", "parse_qsl"),
    "html": ("escape", "unescape"),
    "textwrap": ("dedent", "indent", "wrap", "fill", "shorten"),
    "string": ("capwords", "Template"),
    "math": ("floor", "ceil", "sqrt", "log", "log2", "log10", "exp", "fabs", "isclose", "isnan", "isinf", "gcd",
             "prod", "fsum"),
    "datetime": ("datetime", "date", "time", "timedelta", "timezone", "datetime.now", "datetime.utcnow",
                 "datetime.fromisoformat", "datetime.fromtimestamp", "datetime.strptime", "date.today",
                 "date.fromisoformat"),
    "time": ("time", "monotonic", "perf_counter", "strftime", "localtime", "gmtime", "sleep"),
    "hashlib": ("sha256", "sha1", "sha512", "md5"),
    "base64": ("b64encode", "b64decode", "urlsafe_b64encode", "urlsafe_b64decode"),
    "collections": ("Counter", "OrderedDict", "defaultdict", "deque"),
    "bisect": ("bisect", "bisect_left", "bisect_right"),
    "itertools": ("chain", "chain.from_iterable", "islice", "groupby", "product", "permutations", "combinations",
                  "count", "repeat", "zip_longest", "accumulate"),
    "functools": ("reduce", "cmp_to_key"),
    "operator": ("itemgetter",),
    "difflib": ("unified_diff", "ndiff", "SequenceMatcher", "get_close_matches"),
    "unicodedata": ("normalize", "category", "east_asian_width"),
    "statistics": ("mean", "median", "stdev", "pstdev", "variance"),
    "decimal": ("Decimal",),
    "fractions": ("Fraction",),
    "uuid": ("uuid4", "UUID"),
    "copy": ("copy", "deepcopy"),
    "pprint": ("pprint", "pformat"),
    "csv": ("reader", "writer", "DictReader", "DictWriter"),
    "io": ("StringIO", "BytesIO"),
}
#: The built-in exceptions: making one only makes the value a `raise` throws.
_EXCEPTIONS = ("BaseException", "Exception", "SystemExit", "KeyboardInterrupt", "ArithmeticError", "AssertionError",
               "AttributeError", "EOFError", "FileExistsError", "FileNotFoundError", "ImportError", "IndexError",
               "IsADirectoryError", "KeyError", "LookupError", "NotADirectoryError", "NotImplementedError",
               "OSError", "PermissionError", "RuntimeError", "StopIteration", "TimeoutError", "TypeError",
               "UnicodeDecodeError", "UnicodeEncodeError", "ValueError", "ZeroDivisionError")
#: Functions that write no file they are handed a path for and run no command or code, by the name
#: _canonical gives them.
PURE_FUNCTIONS = frozenset({
    *_EXCEPTIONS,
    *(f"{module}.{function}" for module in ("os.path", "posixpath") for function in _PATH_FUNCTIONS),
    *(f"{module}.{function}" for module, functions in _MODULE_FUNCTIONS.items() for function in functions),
    "print", "len", "str", "repr", "format", "int", "float", "bool", "list", "tuple", "dict", "set",
    "frozenset", "sorted", "reversed", "enumerate", "zip", "min", "max", "sum", "any", "all", "isinstance",
    "issubclass", "abs", "round", "range", "chr", "ord", "hex", "oct", "bin", "id", "hash", "type", "iter",
    "next", "divmod", "pow", "callable", "bytes", "bytearray",
    "pathlib.Path", "pathlib.PurePath", "pathlib.PosixPath", "pathlib.PurePosixPath",
    "os.getcwd", "os.listdir", "os.scandir", "os.walk", "os.stat", "os.lstat", "os.readlink", "os.getenv", "os.fspath",
    "os.fsdecode", "os.fsencode", "os.environ.get", "os.access", "os.cpu_count", "os.getpid", "sys.exit",
})
#: Calls that only tell where a relative or home-relative name lands (`Path.home()`, `Path.cwd()`): they send nothing
#: and write nothing, so code that makes them stays on this machine (`reaches_out`). They are not PURE_FUNCTIONS:
#: a value made of one is a path under the home or the working folder, so its strings are pieces, not names
#: (`_known_strings`).
BASE_FOLDERS = frozenset({"pathlib.Path.home", "pathlib.Path.cwd"})
#: Values of `os` and `sys` the code may use: data (also the interpreter's path, `sys.executable`) and the standard
#: streams, whose pure methods are pure (`sys.stdout.write`, `sys.path.insert`). The rest of `sys` is the
#: interpreter's machinery.
MODULE_VALUES = frozenset({
    "os.environ", "os.sep", "os.linesep", "os.pathsep", "os.curdir", "os.pardir", "os.name",
    "sys.argv", "sys.stdin", "sys.stdout", "sys.stderr", "sys.platform", "sys.version", "sys.version_info",
    "sys.maxsize", "sys.byteorder", "sys.path", "sys.executable",
    "math.pi", "math.e", "math.tau", "math.inf", "math.nan", "datetime.timezone.utc",
    *(f"string.{name}" for name in ("ascii_letters", "ascii_lowercase", "ascii_uppercase", "digits", "hexdigits",
                                    "octdigits", "punctuation", "whitespace", "printable")),
    *(f"typing.{name}" for name in ("Any", "Optional", "Union", "List", "Dict", "Tuple", "Set", "FrozenSet",
                                    "Iterable", "Iterator", "Callable", "Sequence", "Mapping", "Literal")),
    "typing.NamedTuple", "enum.Enum", "enum.IntEnum",
    *(f"collections.abc.{name}" for name in ("Iterable", "Iterator", "Callable", "Sequence", "Mapping",
                                             "MutableMapping", "MutableSequence", "Set", "Collection", "Generator")),
})
#: What hands a program text it did not hold when it was written: the environment, standard input,
#: and (by method name) what a file or a stream holds.
READ_IN_VALUES = frozenset({"os.environ", "sys.stdin", "sys.argv"})
READ_IN_CALLS = frozenset({"os.getenv", "input"})
#: Calls that write through a file descriptor, where no file is named at the write, and calls that
#: bring in or run code by a name the code builds: what they do is not in the code that was read.
BEYOND_THE_CODE_CALLS = frozenset({"os.open", "os.write", "__import__", "importlib.import_module",
                                   "runpy.run_path", "runpy.run_module", "exec", "eval"})
#: Builtins that call the function they are handed first, on what follows it, and write nothing of their own.
APPLIERS = frozenset({"map", "filter"})
#: The methods of an archive that give the names it holds.
MEMBER_LISTINGS = frozenset({"namelist", "infolist"})
#: The methods and the calls whose values are data, none of them a thing to call: names, paths, lines, numbers.
DATA_LISTING_METHODS = frozenset({"split", "splitlines", "readlines", "iterdir", "glob", "rglob"})
DATA_LISTING_CALLS = frozenset({"os.listdir", "glob.glob", "glob.iglob", "range"})
#: The methods of an archive that give its entries, the builtins that give the same entries in another order, and
#: the fields of an entry that hold data.
ENTRY_GIVERS = frozenset({"infolist", "getinfo"})
SAME_ENTRIES = frozenset({"sorted", "list", "tuple", "reversed"})
ENTRY_FIELDS = frozenset({"filename", "file_size", "compress_size", "date_time"})
#: What makes an XML tree, whose `write` is handed the file it writes.
TREE_MAKERS = frozenset(f"{module}.{name}" for module in ("xml.etree.ElementTree", "lxml.etree")
                        for name in ("ElementTree", "parse"))

#: Methods that write no file: a string's, a mapping's or a sequence's, a path's that read, a match's,
#: an open file's (what it writes was opened for writing, which the `open` already gives).
PURE_METHODS = frozenset({
    "replace", "split", "rsplit", "join", "strip", "lstrip", "rstrip", "startswith", "endswith", "format",
    "format_map", "lower", "upper", "encode", "decode", "splitlines", "partition", "rpartition", "find",
    "rfind", "index", "rindex", "count", "removeprefix", "removesuffix", "zfill", "title", "casefold",
    "center", "ljust", "rjust", "expandtabs", "translate", "maketrans", "capitalize", "swapcase",
    "get", "items", "keys", "values", "copy", "pop", "popitem", "sort", "reverse", "clear",
    "group", "groups", "groupdict", "span", "start", "end", "search", "match", "fullmatch", "findall",
    "finditer", "sub", "subn",
    "read", "readline", "readlines", "write", "writelines", "close", "flush", "seek", "tell", "fileno",
    "read_text", "read_bytes", "exists", "resolve", "absolute", "expanduser", "relative_to", "with_name",
    "with_suffix", "with_stem", "joinpath", "glob", "rglob", "iterdir", "stat", "lstat", "samefile",
    "as_posix", "as_uri", "owner", "is_relative_to",
    "hexdigest", "digest", "isoformat", "strftime", "timestamp",
    # what a text answers (`isdigit`, `isalpha`; a path's `is_file` is read by its `is_`) and what a set answers or
    # makes another of (`isdisjoint`, `issubset`, `union`: the methods of `frozenset`, which change nothing)
    *(name for name in dir(str) if name.startswith("is")),
    *(name for name in dir(frozenset) if not name.startswith("_")),
})
#: The methods of a `pathlib.Path` that write where they are given: a copy, and a move, which also takes the
#: path itself away. A mapping's and a sequence's `copy` share the name, so these are read as writing only on a
#: receiver that can be read as a path (`_Reader._is_path`). `_PATH_TARGET_KEYWORDS` name where they go.
PATH_MOVES = frozenset({"move", "move_into"})
PATH_TRANSFERS = PATH_MOVES | {"copy", "copy_into"}
_PATH_TARGET_KEYWORDS = ("target", "target_dir")
#: A folder spelled by dots alone (`.`, `..`, `../..`) or by a bare name with no `/` and no extension (`sub`): a
#: reader takes neither for a file while nothing of that name is there.
UNTAKEN_FOLDER = re.compile(r"(?:\.{1,2}/)*\.{1,2}/?|[^/.]+")
#: The names that stand for such a folder, and the calls that give the folder the code runs in.
DOT_NAMES = {"os.curdir": ".", "os.path.curdir": ".", "posixpath.curdir": ".",
             "os.pardir": "..", "os.path.pardir": "..", "posixpath.pardir": ".."}
FOLDER_CALLS = frozenset({"os.getcwd", "pathlib.Path.cwd"})
#: The classes of pathlib that have those methods (a pure path has none), and their methods that give one.
PATH_CLASSES = frozenset({"pathlib.Path", "pathlib.PosixPath", "Path", "PosixPath"})
_PATH_CLASS_MAKERS = frozenset({"home", "cwd", "from_uri"})
#: The methods of a path that give a path, or paths, and its attributes that do.
_PATH_STEPS = PATH_TRANSFERS | {"with_name", "with_suffix", "with_stem", "with_segments", "joinpath", "resolve",
                             "absolute", "expanduser", "relative_to", "readlink", "rename", "replace", "glob",
                             "rglob", "iterdir"}
_PATH_PARTS = ("parent", "parents")
#: Builtins that give back what they are handed, or one of it.
_KEEPS_PATHS = frozenset({"sorted", "list", "tuple", "set", "reversed", "iter", "next", "min", "max"})
#: Methods that take their arguments into the receiver: the receiver holds what they name.
GROWS = frozenset({"append", "extend", "add", "insert", "update", "setdefault", "appendleft"})
#: Methods that take an item out of a set or a list, which a path's and a connection's use to remove a file.
TAKES_OUT = frozenset({"remove", "discard"})
#: The decorators of a method that change only how it is called.
_PLAIN_METHOD_DECORATORS = frozenset({"property", "staticmethod", "classmethod"})
#: The methods that ask a string how it begins or ends.
_TESTS = frozenset({"startswith", "endswith"})
#: The methods of a logger that only hand a record to its handlers or set its level.
_LOGGER_METHODS = frozenset({"debug", "info", "warning", "warn", "error", "exception", "critical", "log", "setLevel",
                             "isEnabledFor"})
#: The options of `logging.basicConfig` that bring no handler and no stream of the code's own.
_PLAIN_LOGGING = frozenset({"level", "format", "datefmt", "style", "force", "encoding", "errors", "filename",
                            "filemode"})
#: The builtins that make text or a number of the value they are handed: they neither call it nor keep it.
_VALUE_BUILTINS = frozenset({"print", "str", "repr", "int", "float", "len", "bool", "format"})
#: The builtins through which a name is read by its spelling, where the tree shows no read of it.
_NAME_REACHERS = frozenset({"locals", "globals", "vars", "eval", "exec"})
#: The calls that give the path they are handed, spelled another way, and the methods of a path that give it.
_SPELLING_CALLS = frozenset({"str", "os.fspath", "posixpath.expanduser"})
_SAME_PATH = frozenset({"expanduser", "resolve", "absolute", "as_posix"})
#: The calls that put a file or folder under another name, source first, and the command that does the same.
_COPYING_CALLS = {"shutil.copy": ("cp",), "shutil.copy2": ("cp",), "shutil.copyfile": ("cp",),
                  "shutil.copytree": ("cp", "-R"), "shutil.move": ("mv",), "os.rename": ("mv",),
                  "os.renames": ("mv",), "os.replace": ("mv",), "os.symlink": ("ln", "-s"), "os.link": ("ln",)}
#: The calls that run a file by its path (`runpy.run_path`), or a text that may be read from one.
_RUNS_A_FILE = frozenset({"exec", "eval", "runpy.run_path"})
#: The calls that open a file by the path they are handed first.
_OPENERS = frozenset({"open", "io.open", "codecs.open"})
#: The methods of an open file that give what it holds, and that put what they are handed into it.
_FILE_READS = frozenset({"read", "readline", "readlines"})
_FILE_WRITES = frozenset({"write", "writelines"})
#: The methods of a path that give what its file holds, and that put what they are handed into it.
_PATH_READS = frozenset({"read_text", "read_bytes"})
_PATH_WRITES = frozenset({"write_text", "write_bytes"})
#: The methods of a path that list what is in its folder, and those that name a path beside it.
_LISTING_METHODS = frozenset({"glob", "rglob", "iterdir"})
_SIBLING_METHODS = frozenset({"with_name", "with_suffix", "with_stem"})
#: The calls that make a new file or folder and take the folder to make it in as `dir`.
_TEMPORARY_MAKERS = frozenset({"tempfile.mkstemp", "tempfile.mkdtemp"})
#: The calls that make a path of the one string they are given (`Path("out.json")`).
PATH_MAKERS = frozenset({"pathlib.Path", "pathlib.PurePath", "pathlib.PosixPath", "pathlib.PurePosixPath",
                         "Path", "PurePath", "PosixPath", "PurePosixPath"})
#: The bases of a class that add nothing to what making one runs (a class of values: `NamedTuple`, an `Enum`).
PLAIN_BASES = frozenset({"object", "typing.NamedTuple", "enum.Enum", "enum.IntEnum"})
#: The methods a class may define that run when one is made or when a value is put on it: a class that has one
#: runs the code of the method where it is made, which is not as a class of values is.
RUNS_ON_MAKING = frozenset({"__init__", "__new__", "__post_init__", "__init_subclass__", "__set_name__",
                            "__set__", "__get__", "__delete__", "__class_getitem__", "_missing_"})
#: The names of the parts of a date that its `replace` takes (a path's `replace` takes only where it goes).
DATE_PARTS = frozenset({"year", "month", "day", "hour", "minute", "second", "microsecond", "tzinfo", "fold"})
#: The calls that make text, a date or a number, and the methods that give text or a date: a value they give is no path.
TEXT_OR_DATE_CALLS = frozenset({"str", "repr", "format", "int", "float", "bool", "bytes", "len"}
                               | {f"datetime.{name}" for name in _MODULE_FUNCTIONS["datetime"]})
TEXT_OR_DATE_METHODS = frozenset({
    "format", "join", "strip", "lstrip", "rstrip", "lower", "upper", "title", "casefold", "capitalize", "swapcase",
    "zfill", "expandtabs", "center", "ljust", "rjust", "removeprefix", "removesuffix", "encode", "decode",
    "translate", "read_text", "read_bytes", "isoformat", "strftime", "hexdigest", "astimezone", "timestamp"})


# What the program table says of the calls of Python's code (programs/python/): the methods of a path that write the
# file it names (rename and replace also write their argument: `takes_target`), the calls that open a file, and the
# functions that write, make, move or remove only the files and folders of this machine they are handed: what they
# write is every argument (as for a call this module does not know), but they reach nothing past this machine, so
# code calling them stays here.
def _receiver_writes() -> frozenset[str]:
    return registry.methods_with(["writes", "removes", "moves", "links"], language="python", receiver=True)


def _receiver_moves() -> frozenset[str]:
    return registry.methods_with(["moves"], language="python", takes_target=True)


def _opens() -> frozenset[str]:
    return registry.calls_with(["writes"], language="python", opens=True)


def _reading_calls() -> frozenset[str]:
    return registry.calls_with(["reads"], language="python", reads_file=True, prefix=None)


def _reading_prefixes() -> tuple[str, ...]:
    return tuple(registry.calls_with(["reads"], language="python", reads_file=True, prefix=True))


def _reading_methods() -> frozenset[str]:
    return registry.methods_with(["reads"], language="python", reads_file=True)


def _only_writes(call: ast.Call, position: int) -> bool:
    """Whether the mode of an open (at `position`, or `mode=`) reads nothing of what is there: `w` or `x`, or `a` with
    no `+`."""
    mode = next((k.value for k in call.keywords if k.arg == "mode"),
                call.args[position] if len(call.args) > position else None)
    if not (isinstance(mode, ast.Constant) and isinstance(mode.value, str)):
        return False
    opened = mode.value.partition(":")[0]       # tarfile's `r:xz` reads
    return "w" in opened or "x" in opened or "a" in opened and "+" not in opened


def _local_writes() -> frozenset[str]:
    return registry.calls_with(["writes", "removes", "moves"], language="python", local=True)


def _command_writers() -> frozenset[str]:
    """The programs the table knows as ones that put files in place: copy, move, link, unpack or pack one."""
    return registry.names_with_any(["writes", "moves", "archive"])


def _receiver_takes_away() -> frozenset[str]:
    return registry.methods_with(["removes", "moves"], language="python", receiver=True)


def _local_takes_away() -> frozenset[str]:
    return registry.calls_with(["removes", "moves"], language="python", local=True)


def _receiver_links() -> frozenset[str]:
    return registry.methods_with(["links"], language="python", receiver=True)


def _local_links() -> frozenset[str]:
    return registry.calls_with(["links"], language="python", local=True)


#: The keywords by which a function that reads a file is handed its path.
_READ_PATH_KEYWORDS = ("file", "path", "filename", "filepath_or_buffer", "path_or_buf", "io", "database", "src")
#: The keywords of the calls that move or remove a path that name the path they take away.
_SOURCE_KEYWORDS = ("src", "path", "old")
#: The keywords of the calls that make a link that name what the link leads to.
_LINK_KEYWORDS = ("src", "target")
#: Calls that run a command besides RUNS_COMMAND: a terminal's child and asyncio's subprocesses.
RUNS_COMMAND_TOO = re.compile(r"pty\.\w*spawn|asyncio\.create_subprocess_\w+")
#: git, as a word, and the ways to run it without its hooks (an option, a setting given a value, a variable).
GIT_WORD = re.compile(r"(?<![\w-])git(?![\w-])")
GIT_SKIP = re.compile(r"--no-ver(?:i|if|ify)?\b|core\.hookspath=|GIT_CONFIG_(?:PARAMETERS|COUNT|GLOBAL|SYSTEM|KEY_\d+)"
                      r"|\bHUSKY\b", re.I)

#: What a value written out of strings is made of: strings, containers and operators, no name. A name is
#: followed to such a value only, one step, since names are read across the whole module.
BUILT_OF = (ast.Constant, ast.List, ast.Tuple, ast.Set, ast.Dict, ast.BinOp, ast.expr_context, ast.operator)

#: Functions that move the code to the folder they are handed: a relative name written after them lands
#: there, so that folder is counted as a call known to write counts its target.
FOLDER_MOVES = frozenset({"os.chdir", "contextlib.chdir"})
#: Functions that run a command. What they run is a command line, also read for what it writes as one
#: (commands_run); what they are handed is counted as a call known to write counts its target, since a
#: program the guard does not know may write any path it is given, but for the program itself (the
#: first word of a list) and the variables they set (`env=`), which name no file it writes.
RUNS_COMMAND = re.compile(r"subprocess\.\w+|os\.(?:system|popen|exec\w*|spawn\w*|posix_spawnp?)")
#: A command that asks the guard's hook what it only answers: `[<python>, <the hook>, "may-read", <paths>...]`,
#: `may-write` (the README's "A tool asks before it reads where the guard cannot see it walk") or `reach`. The hook is
#: a file the command runs and the words after it are what it is asked about, so neither is a place the command writes.
#: Whether a path is the hook as the deployment placed it (`is_the_guard_hook`), and whether the call leaves a run of
#: it as the code spells it (`question_stands`), is the guard's to tell (area-guard.py hands both in): any other command
#: counts as before, since a program the guard does not know may write any path it is given.
ASKS_THE_HOOK = frozenset({"may-read", "may-write", "reach"})
#: The words not held to what the call sets, so what the line or `env=` sets does not decide whether they are a
#: question: `reach` is asked with a copy of the environment that names the folder it is asked for
#: (`GUARD_WORK_FOLDER`), and `may-read` by the tools that walk folders, among them the checks run as a session starts
#: and closes, on lines that cannot be followed to the end (`source "$(…)"`), and by their tests with a hook of their
#: own. Holding `may-read` to it would stop those.
ASKS_OF_ANY_ENVIRONMENT = frozenset({"reach", "may-read"})
#: A Python interpreter's file name: `python`, `python3`, `python3.12`.
PYTHON_PROGRAM = re.compile(r"python(?:\d+(?:\.\d+)*)?")
#: The shells whose code the program table says an option hands them, and that option, alone or in a bundle (`-lc`).
SHELL_PROGRAMS = registry.names_with("code", shell_option="-c")
SHELL_CODE_OPTION = re.compile(r"-[A-Za-z]*c")
#: Where a shell the code names is the machine's own: found on the PATH, or in a system folder.
SYSTEM_SHELL_FOLDERS = frozenset({"", "/bin", "/usr/bin"})
#: `$1` `${2}` `$@` `$*`: a word the shell was handed.
ARGUMENT_REFERENCE = re.compile(r"\$(?:[1-9@*]|\{[1-9@*]\})")
#: What makes shell code more than plain commands in a row, once the words it was handed are out of it: a redirect,
#: a group, a substitution, a variable, an escape, or a command put behind with a single `&`.
NOT_PLAIN_SHELL = re.compile(r"[<>(){}`\\$]|(?<!&)&(?!&)")
#: `"$1"` standing as a word of its own: its quotes go with the reference, so that what `eval` or `.` is handed is
#: read as the word itself.
ARGUMENT_ALONE = re.compile(r'(?<![^\s;|&()<>=])"\$(?:([1-9])|\{([1-9])\})"(?![^\s;|&()<>])')
#: The interpreters of the machine, by their whole path: the system's and the package managers'.
SYSTEM_PYTHON = re.compile(r"/(?:usr/bin|usr/local/bin|opt/homebrew/bin)/python(?:\d+(?:\.\d+)*)?"
                           r"|/Library/Frameworks/Python\.framework/Versions/\d+(?:\.\d+)*/bin/python(?:\d+(?:\.\d+)*)?")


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


class _ForThisCall(str):
    """A reading that holds for the call being judged alone (a question's depends on its line): it is not kept for
    another one (text_reads)."""


def _kept_text(reading: str) -> str:
    if isinstance(reading, _ForThisCall):
        raise TypeError("read for one call")
    return reading


#: The modules a question is run through: code that hands one on as a value, or sets an attribute of one, may put
#: another run in its place.
RUN_MODULES = frozenset({"builtins", "importlib", "os", "subprocess", "sys"})
#: The calls that give a module by its spelling, so that what is put in its place does not show in the tree.
GIVES_A_MODULE = frozenset({"importlib.import_module", "importlib.reload"})
REPLACED_MODULES = ("builtins.", "os.", "pathlib.", "posixpath.", "subprocess.", "sys.executable")


def _words_only(name: str) -> bool:
    """Whether a variable a question is asked with changes the words of a message and nothing that runs."""
    return name == "LANG" or name.startswith("LC_")


#: The entry guard's file: a list that runs it is held to ASKS_THE_HOOK, not to being a file Python reads.
ENTRY_HOOK = "area-guard.py"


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
#: Decorators that hand a function on to be called as it is, and write nothing of their own.
WRAPPING_DECORATORS = frozenset({"functools.cache", "functools.lru_cache", "functools.cached_property"})
#: Attributes of the values known calls give (a path, a match, a date, a stat, an open file, a number,
#: what a command that ran gave back)
#: that hold data and run nothing: handed on as a value, they are not a method a known call may call.
VALUE_ATTRIBUTES = frozenset({
    "name", "stem", "suffix", "suffixes", "parent", "parents", "parts", "anchor", "root", "drive", "path",
    "string", "pos", "endpos", "lastindex", "lastgroup", "pattern", "flags", "groupindex",
    "year", "month", "day", "hour", "minute", "second", "microsecond", "tzinfo", "days", "seconds",
    "tm_year", "tm_mon", "tm_mday", "tm_hour", "tm_min", "tm_sec", "tm_wday", "tm_yday", "tm_isdst", "tm_zone",
    "tm_gmtoff",
    "mode", "closed", "encoding",
    "real", "imag", "numerator", "denominator", "stdout", "stderr", "returncode",
})
#: What names data by its shape, so that no attribute is added one at a time: every field of a stat result starts
#: `st_` (`st_uid`, `st_ino`, `st_mtime`: `os.stat_result` has no other attribute, but the two tuple methods), and
#: the dunders a name, a module or a text give hold text (`type(x).__name__`). Every other dunder (`__class__`,
#: `__dict__`, `__call__`) is a way into code, so it is not data here.
STAT_FIELD = re.compile(r"st_\w+")
DATA_DUNDERS = frozenset({"__name__", "__qualname__", "__module__", "__doc__"})
#: Builtins that run, or reach, code or objects the tree does not show: named anywhere (a call, or a
#: value handed on, `sorted(xs, key=eval)`), they make the code one this module does not know.
#: How much of a part of the code a refusal line shows.
SHOWN_SOURCE_LENGTH = 60
#: How many pieces a put-together path is read through. One made of more is taken as one the code does not settle
#: (a name put onto itself doubles at each step), so its pieces are counted each on its own.
JOINED_PIECES = 100
#: The name of an exception class (`json.JSONDecodeError`, `subprocess.TimeoutExpired`): handed on (`except`,
#: `isinstance`) it writes nothing, as a constant does not.
EXCEPTION_CLASS = re.compile(r"[A-Z]\w*(?:Error|Exception|Warning|Exit|Expired)")
DYNAMIC = frozenset({"eval", "exec", "compile", "getattr", "setattr", "delattr", "globals", "locals", "vars",
                     "breakpoint", "help"})


@functools.lru_cache(maxsize=None)
def _reader(code: str) -> _Reader:
    """The one reading of `code`: every question of a call of the hook is asked of it, so each code is parsed and
    its names read once, however many files a call runs and however often it asks. No question changes the tree.
    Raises what parsing raises for code that does not parse."""
    return _Reader(code, parsed(code))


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


def asks_the_hook(code: str) -> bool:
    """Whether `code` asks the guard's hook a question held to its call, as its lists are written
    (_Reader.question_lists)."""
    try:
        reader = _reader(code)
        return any(not reader._asks_anywhere(line) for _, line in reader.question_lists()[0])
    except (SyntaxError, ValueError, RecursionError):
        return False


def hook_names_asked(code: str) -> frozenset[str]:
    """The variables `code` reads the guard's hook from, for a question whose words are not held to what the call sets
    (ASKS_OF_ANY_ENVIRONMENT): what the line puts there does not decide whether it is a question."""
    if not any(word in code for word in ASKS_OF_ANY_ENVIRONMENT):
        return frozenset()
    try:
        reader = _reader(code)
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
@text_reads.kept("written_code", variants=({}, {"known_writes_only": True}), encode=_kept_text)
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
        reader = _writes_reader(code)
    except (SyntaxError, ValueError):
        return code
    parts = reader.written(known_writes_only=known_writes_only, operands=operands)
    return _ForThisCall(parts) if _reader(code).asked_the_call else parts


def taken_away_code(code: str) -> str:
    """The source of every part of `code` that names a path a call moves away or removes (`os.rename(src, dst)`:
    `src`; `shutil.rmtree(folder)`: `folder`; `Path(p).rename(dst)`: `Path(p)`), one part a line. Where what is removed
    stays in folders the code holds, those folders are given and not the names on the way to them; where one of them
    holds a place the guard keeps (folder_holds_kept_place), every name on the way is given instead, with the strings
    it was given (as `written_code` gives them). Nothing for code that does not parse: it runs nothing."""
    narrowed, folders = _taken_away_in_folders(code)
    return _taken_away_by_names(code) if any(map(folder_holds_kept_place, folders)) else narrowed


@functools.lru_cache(maxsize=None)
@text_reads.kept("taken_away_paths", encode=list, decode=tuple)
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
@text_reads.kept("taken_away_in_folders", decode=lambda kept: (kept[0], tuple(kept[1])))
def _taken_away_in_folders(code: str) -> tuple[str, tuple[str, ...]]:
    """taken_away_code read in the folders what is removed stays in, and those folders."""
    try:
        reader = _writes_reader(code)
    except (SyntaxError, ValueError, RecursionError):
        return "", ()
    folders: set[str] = set()
    return reader.taken_away_targets(folders), tuple(sorted(folders))


@functools.lru_cache(maxsize=None)
@text_reads.kept("taken_away_by_names")
def _taken_away_by_names(code: str) -> str:
    """taken_away_code read with every name on the way."""
    try:
        reader = _writes_reader(code)
    except (SyntaxError, ValueError, RecursionError):
        return ""
    return reader.taken_away_targets()


@functools.lru_cache(maxsize=None)
@text_reads.kept("linked_code")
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


def with_arguments(code: str, words: list[str]) -> str:
    """`code` with `sys.argv[n]` (and a slice of it) written out as the word of `words` it stands for, or
    `code` as it is when it does not parse."""
    try:
        return ast.unparse(_Arguments(words).visit(own_tree(code)))
    except (SyntaxError, ValueError, RecursionError):
        return code


def written_with_arguments(code: str, words: list[str]) -> str:
    """`written_code` for a file of code handed `words` as its arguments: the source of every part that
    can name a file it writes, with `sys.argv[n]` (and a slice of it) written out as the word it stands
    for. When the code also writes where the code alone does not say (a target that is not made of what
    the code holds: `open(args.out, "w")`), or does not parse, every word is a part too."""
    quoted = "\n".join(repr(word) for word in words)
    try:
        tree = _Arguments(words).visit(own_tree(code))
        filled = ast.unparse(tree)
        reader = _writes_reader(filled)
    except (SyntaxError, ValueError, RecursionError):
        return quoted
    parts = reader.written_targets()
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


def holds_for_this_call(code: str) -> bool:
    """Whether a reading made of `code` went by the call being judged, so that another call may read it otherwise."""
    try:
        reader = _reader(code)
    except (SyntaxError, ValueError, RecursionError):
        return False
    return reader.asked_the_call or reader.asked_the_line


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
    return reader.git_skip()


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


class _Reader:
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
            for target in (t for node in self._calls
                           for t in self._targets(node, known_writes_only=True, operands=operands)):
                self._as_written(target, set(), names)
                self._known_strings(target, set(), names)
            return "\n".join(repr(name) for name in dict.fromkeys(names))
        return self.written_targets(operands=operands)

    def written_targets(self, *, operands: bool = True) -> str:
        """The source of the targets of the calls that write, and of the values their names were given."""
        targets = [t for node in self._calls for t in self._targets(node, operands=operands)]
        seen: set[int] = set()
        parts: list[str] = []
        for target in targets:
            self._sources(target, seen, parts, joined=True)
        return "\n".join(parts)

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

    def _emptied_folders(self) -> Iterator[str]:
        """The folders a loop takes every entry away from (`for p in Path.home().iterdir(): shutil.rmtree(p)`, the
        same with `os.listdir`, `os.scandir`, a pattern that matches any name, and `os.walk`): the folder is emptied
        as `rm -rf folder/*` empties it. A loop that chooses what to remove by name or by what the entry holds is not
        one; asking only whether it is a file or a folder chooses nothing."""
        for call in self._calls:      # `map(shutil.rmtree, folder.iterdir())`
            if len(call.args) == 2 and self._dotted(call.func) == "map" \
                    and self._dotted(call.args[0]) in _local_takes_away() - {"os.rmdir", "os.removedirs"} \
                    and (listed := self._listed_entries(call.args[1])) is not None and listed[1]:
                yield from listed[0]
        for loop in walked_of(self._tree, ast.For, ast.AsyncFor, ast.ListComp, ast.SetComp, ast.GeneratorExp,
                              ast.DictComp):
            if isinstance(loop, (ast.For, ast.AsyncFor)):
                rounds = [(loop.target, loop.iter, loop.body)]
            else:
                parts = [loop.key, loop.value] if isinstance(loop, ast.DictComp) else [loop.elt]
                rounds = [(each.target, each.iter, parts) for each in loop.generators]
            for bound, over, body in rounds:
                if isinstance(bound, ast.Name) and (listed := self._listed_entries(over)) is not None:
                    yield from self._emptied_by(loop, body, bound.id, *listed, chosen_by={bound.id})
                elif isinstance(bound, ast.Tuple) and len(bound.elts) == 3 \
                        and all(isinstance(each, ast.Name) for each in bound.elts) \
                        and isinstance(over, ast.Call) and over.args and self._dotted(over.func) == "os.walk":
                    root, folders, files = (each.id for each in bound.elts)
                    walked = set(self._whole_paths(over.args[0]))
                    for inner in (node for part in body for node in ast.walk(part)):
                        if isinstance(inner, (ast.For, ast.AsyncFor)) and isinstance(inner.target, ast.Name) \
                                and isinstance(inner.iter, ast.Name) and inner.iter.id in (folders, files):
                            yield from self._emptied_by(loop, inner.body, inner.target.id, walked, False,
                                                        chosen_by={root, inner.target.id}, under=root)

    def _emptied_by(self, loop: ast.AST, body: list[ast.AST], entry: str, folders: set[str], whole: bool, *,
                    chosen_by: set[str], under: str | None = None) -> Iterator[str]:
        """`folders`, when a call in `body` takes away the entry named `entry` of them and `loop` does not choose
        which. `whole` says the entry is the path of the file and not its name alone; `under` is the name that holds
        the folder of the entry (`os.walk`'s root)."""
        for call in (node for part in body for node in ast.walk(part) if isinstance(node, ast.Call)):
            if self._takes_empty_folders_only(call):
                continue
            if any(self._is_entry(target, entry, folders, whole, under) for target in self._taken_away(call)) \
                    and not _chooses(loop, call, chosen_by):
                yield from folders
                return

    def _takes_empty_folders_only(self, call: ast.Call) -> bool:
        name = self._dotted(call.func)
        if name is None:
            return isinstance(call.func, ast.Attribute) and call.func.attr == "rmdir"
        return name in ("os.rmdir", "os.removedirs")

    def _listed_entries(self, node: ast.expr, followed: frozenset[str] = frozenset()) -> tuple[set[str], bool] | None:
        """(the folders `node` lists every entry of, whether an entry is a path and not a name alone), or None where
        it is no such listing."""
        if isinstance(node, ast.Name):
            if node.id in followed:
                return None
            given = self._given_once.get(node.id) or self._entered(node.id)
            return None if given is None else self._listed_entries(given, followed | {node.id})
        if isinstance(node, (ast.ListComp, ast.GeneratorExp)):
            only = node.generators[0]
            if len(node.generators) == 1 and not only.ifs and isinstance(node.elt, ast.Name) \
                    and isinstance(only.target, ast.Name) and node.elt.id == only.target.id:
                return self._listed_entries(only.iter, followed)
            return None
        if not isinstance(node, ast.Call):
            return None
        name = self._dotted(node.func)
        if name is None and isinstance(node.func, ast.Name):
            name = node.func.id
        if name in path_values.SAME_ELEMENTS and len(node.args) == 1:
            return self._listed_entries(node.args[0], followed)
        if name in ("os.listdir", "os.scandir") and node.args:
            folders = set(self._whole_paths(node.args[0]))
            # what `scandir` gives stands for the path of the file, as its `.path` does
            return (folders, name == "os.scandir") if folders else None
        if name in ("glob.glob", "glob.iglob") and node.args:
            folders = {folder for path in self._whole_paths(node.args[0]) if (folder := _matched_all_of(path))}
            return (folders, True) if folders else None
        if isinstance(node.func, ast.Attribute):
            method = node.func.attr
            every = method == "iterdir" and not node.args or method in ("glob", "rglob") and node.args \
                and isinstance(node.args[0], ast.Constant) and node.args[0].value in EVERY_NAME
            folders = set(self._whole_paths(node.func.value)) if every else set()
            return (folders, True) if folders else None
        return None

    def _entered(self, name: str) -> ast.expr | None:
        """What the one `with ... as name` of the code enters."""
        given = [item.context_expr for node in walked_of(self._tree, ast.With, ast.AsyncWith) for item in node.items
                 if isinstance(item.optional_vars, ast.Name) and item.optional_vars.id == name]
        return given[0] if len(given) == 1 else None

    def _is_entry(self, node: ast.expr, entry: str, folders: set[str], whole: bool, under: str | None) -> bool:
        """Whether `node` is the path of the entry `entry` of one of `folders`: the entry itself or its `.path` where
        it is a path, else its name put after the folder."""
        while isinstance(node, ast.Call) and len(node.args) == 1 and not node.keywords \
                and self._is_path_wrapper(node.func):
            node = node.args[0]
        if whole and (_is_name(node, entry) or isinstance(node, ast.Attribute) and node.attr == "path"
                      and _is_name(node.value, entry)):
            return True
        head, last = self._split_last(node)
        if head is None:
            return False
        named = isinstance(last, ast.Attribute) and last.attr == "name" and _is_name(last.value, entry) \
            if whole else _is_name(last, entry)
        if not named:
            return False
        if under is not None:
            return _is_name(head, under)
        return any(path.rstrip("/") in {folder.rstrip("/") for folder in folders} for path in self._whole_paths(head))

    def _is_path_wrapper(self, function: ast.expr) -> bool:
        name = self._dotted(function) or (function.id if isinstance(function, ast.Name) else None)
        return name == "str" or name == "os.fspath" or name in path_values.PATH_MAKERS

    def _split_last(self, node: ast.expr) -> tuple[ast.expr | None, ast.expr | None]:
        """(the folder, the last part) of a path put together (`os.path.join(a, b)`, `a / b`, `a.joinpath(b)`,
        `a + "/" + b`, `f"{a}/{b}"`), else (None, None)."""
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.Add)):
            return node.left, node.right
        if isinstance(node, ast.JoinedStr) and len(node.values) > 1 and isinstance(node.values[-1], ast.FormattedValue):
            return ast.JoinedStr(values=node.values[:-1]), node.values[-1].value
        if not isinstance(node, ast.Call) or not node.args or node.keywords:
            return None, None
        name = self._dotted(node.func)
        if name in path_values.JOINS or name in path_values.PATH_MAKERS:
            if len(node.args) == 2:
                return node.args[0], node.args[1]
            if len(node.args) > 2:
                return ast.Call(func=node.func, args=node.args[:-1], keywords=[]), node.args[-1]
        if name is None and isinstance(node.func, ast.Attribute) and node.func.attr == "joinpath" \
                and len(node.args) == 1:
            return node.func.value, node.args[0]
        return None, None

    def _whole_paths(self, node: ast.expr) -> Iterable[str]:
        """The paths `node` stands for, the folder above one included (`Path.home().parent`, `os.path.dirname(x)`);
        none where they cannot all be composed."""
        if isinstance(node, ast.Attribute) and node.attr == "parent":
            return [posixpath.dirname(path) for path in self._whole_paths(node.value)]
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr == "parents" \
                and isinstance(node.slice, ast.Constant) and type(node.slice.value) is int and node.slice.value >= 0:
            paths = list(self._whole_paths(node.value.value))
            for _ in range(min(node.slice.value + 1, MOST_PARENTS)):
                paths = [posixpath.dirname(path) for path in paths]
            return paths
        if isinstance(node, ast.Call) and len(node.args) == 1 and not node.keywords and self._is_path_wrapper(node.func):
            return self._whole_paths(node.args[0])
        if isinstance(node, ast.Call) and node.args and self._dotted(node.func) == "os.path.dirname":
            return [posixpath.dirname(path) for path in self._whole_paths(node.args[0])]
        return self._folders().of(node) or ()

    def _listed_removal(self, call: ast.Call) -> list[ast.expr]:
        """What a command `call` runs as a list takes away (`["rm", "-rf", folder]`; `["mv", source, dest]`)."""
        name = self._dotted(call.func)
        if not (name and RUNS_COMMAND.fullmatch(name) and call.args and isinstance(call.args[0], (ast.List, ast.Tuple))):
            return []
        words = call.args[0].elts
        if not (words and isinstance(words[0], ast.Constant) and words[0].value in ("rm", "mv")):
            return []
        operands = [word for word in words[1:]
                    if not (isinstance(word, ast.Constant) and str(word.value).startswith("-"))]
        return operands if words[0].value == "rm" else operands[:-1]

    def _given_to_parameters(self, call: ast.Call, target: ast.AST) -> Iterator[tuple[ast.expr, str]]:
        """(a value, the parameter's name) for each parameter `target` names that gets a value no call is bound to:
        its default where a call leaves it out or none is seen (`def drop(p=root / "state")` called as `drop()`), and
        what the calls of a lambda held by a name hand it (`drop = lambda p: shutil.rmtree(p)`). `call` is the
        removal, which tells the functions it stands in."""
        names = {inner.id for inner in ast.walk(target) if isinstance(inner, ast.Name)}
        for function in walked_of(self._tree, ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda):
            positional = [*function.args.posonlyargs, *function.args.args]
            if names.isdisjoint(each.arg for each in [*positional, *function.args.kwonlyargs]) \
                    or not any(inner is call for inner in ast.walk(function)):
                continue
            if isinstance(function, ast.Lambda):
                held = {each.id for node in walked_of(self._tree, ast.Assign) if node.value is function
                        for each in node.targets if isinstance(each, ast.Name)}
            else:
                held = {function.name}
            made = [each for each in self._calls if isinstance(each.func, ast.Name) and each.func.id in held]
            defaulted = [*zip(reversed(positional), reversed(function.args.defaults)),
                         *zip(function.args.kwonlyargs, function.args.kw_defaults)]
            for parameter, value in defaulted:
                at = positional.index(parameter) if parameter in positional else None
                bound = made and all(any(k.arg == parameter.arg for k in each.keywords)
                                     or at is not None and len(each.args) > at for each in made)
                if value is not None and parameter.arg in names and not bound:
                    yield value, parameter.arg
            if not isinstance(function, ast.Lambda):
                continue
            for each in made:
                yield from ((value, parameter.arg) for parameter, value in zip(positional, each.args)
                            if parameter.arg in names)
                yield from ((keyword.value, keyword.arg) for keyword in each.keywords if keyword.arg in names)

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

    def _read_from(self, call: ast.Call) -> list[ast.expr]:
        """What names the file `call` reads: what a function that opens, or one the program table says reads a file
        (`reads_file`), is handed first or by a keyword that names a file; what such a method is called on. Nothing for
        an open that only writes, nor for a call that runs a command (read as the line it runs)."""
        if self._defined_call(call):
            return []
        name = self._dotted(call.func)
        if name is None:
            if not isinstance(call.func, ast.Attribute) or call.func.attr not in _reading_methods():
                return []
            if call.func.attr == "open" and _only_writes(call, self._member_mode_place(call.func.value)):
                return []
            return [call.func.value]
        if name in self._functions or RUNS_COMMAND.fullmatch(name) or RUNS_COMMAND_TOO.fullmatch(name):
            return []
        opens = name in _opens()
        if not (opens or name in _reading_calls() or name.startswith(_reading_prefixes())) \
                or opens and _only_writes(call, 1):
            return []
        return [k.value for k in call.keywords if k.arg in _READ_PATH_KEYWORDS][:1] or call.args[:1]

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
        return any(not self._held(target, frozenset()) for node in self._calls for target in self._targets(node))

    def writes_where_read(self) -> bool:
        """Whether a call writes a target made of a value the program takes in as it runs (the
        environment, standard input, what a file holds): the code holds the target as a name, and
        `_held` takes `os.environ` for one of its own values."""
        return any(self._reads_in(target, frozenset()) for node in self._calls for target in self._targets(node))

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

    def _reads_in(self, node: ast.AST, active: frozenset[str]) -> bool:
        """Whether `node`, or a value one of its names was given, takes in a value as the program runs
        (`input`, a read of the environment, of standard input, of a file). A name being read (one of
        `active`, or one met before) is not read again: what it is given is read once, where it is
        first met, so a name that is given itself, or a long chain of names, ends. The parts are read
        with a stack of this function's own, so that how long a chain of names runs does not reach the
        depth of the program's."""
        pending: list[ast.AST] = [node]
        read: set[int] = set()              # the nodes whose parts were read
        names_read = set(active)            # the names whose values were taken up
        while pending:
            root = pending.pop()
            if id(root) in read:
                continue
            read.add(id(root))
            for part in ast.walk(root):
                if isinstance(part, ast.Name):
                    if part.id == "input":
                        return True
                    if part.id not in names_read:
                        names_read.add(part.id)
                        pending.extend(self._values.get(part.id, ()))
                elif isinstance(part, ast.Attribute) and (part.attr in READ_IN_METHODS
                                                          or self._dotted(part) in READ_IN_VALUES | READ_IN_CALLS):
                    return True
        return False

    def _held(self, node: ast.AST, active: frozenset[str]) -> bool:
        """Whether `node` is made of what the code holds: constants, names it gives a held value,
        and calls it knows. `sys.argv`, a call it does not know and a name nothing gives are not.

        It holds when every part `node` is made of, through the values of its names, is held; a name an
        import binds too holds only when what the import gives does (`from sys import argv` does not). A name
        being read (one of `active`, or one met before) holds as it stands: what it is given is read
        once, where it is first met, so a name that is given itself, or a long chain of names, ends.
        The parts are read with a stack of this function's own, so that how long an expression or a
        chain of names runs does not reach the depth of the program's; each node is read once. Where `node` is held,
        so is every sum and call read on the way (what they are made of was read too), and _is_held is told, so that
        a sum of thousands of terms asked level by level is not read as many times over."""
        put_together: list[ast.AST] = []    # the sums and calls read
        pending: list[ast.AST] = [node]
        read: set[int] = set()              # the nodes read
        names_read = set(active)            # the names whose values were taken up
        while pending:
            part = pending.pop()
            if id(part) in read:
                continue
            read.add(id(part))
            if isinstance(part, (ast.BinOp, ast.Call)):
                put_together.append(part)
            if isinstance(part, ast.Constant):
                continue
            if isinstance(part, ast.Name):
                if part.id in names_read:
                    continue
                names_read.add(part.id)
                if values := self._values.get(part.id):
                    if part.id in self._modules and not _held_by_module(_canonical(self._modules[part.id])):
                        return False
                    pending.extend(values)
                elif not (part.id in self._functions or (self._dotted(part) or "") in PURE_FUNCTIONS):
                    return False
            elif isinstance(part, ast.Attribute):
                name = self._dotted(part)
                if name is not None:
                    if not _held_by_module(name):
                        return False
                elif _data_attribute(part.attr):
                    pending.append(part.value)
                else:
                    return False
            elif isinstance(part, ast.Call):
                if not self._known(part):
                    return False
                receiver = part.func.value if isinstance(part.func, ast.Attribute) \
                    and self._dotted(part.func) is None else None
                pending.extend([*part.args, *(k.value for k in part.keywords),
                                *([receiver] if receiver is not None else [])])
            else:
                pending.extend(child.value if isinstance(child, ast.keyword) else child
                               for child in ast.iter_child_nodes(part)
                               if isinstance(child, (ast.expr, ast.keyword, ast.comprehension)))
        if not active:
            self._held_nodes.update(dict.fromkeys(put_together, True))
        return True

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

    def _source(self, node: ast.AST) -> str:
        """The node's source on one line, cut to a length a refusal line can show."""
        text = " ".join((ast.get_source_segment(self._code, node) or ast.dump(node)).split())
        return text if len(text) <= SHOWN_SOURCE_LENGTH else text[:SHOWN_SOURCE_LENGTH - 3] + "..."


    def _known(self, call: ast.Call) -> bool:
        """Whether `call` is one this module knows: pure, or writing only the files it names."""
        name = self._dotted(call.func)
        if name is None and isinstance(call.func, ast.Attribute):
            method = call.func.attr
            return (method in _receiver_writes() or method == "open" or method in PURE_METHODS
                    or method in GROWS or method.startswith("is_"))
        return self._defined_call(call) or (name is not None and (
            name in _opens() or name in _local_writes() or name in self._functions or _pure(name)))

    def _hands_on_unknown(self) -> ast.AST | None:
        """The first part of the code that names, other than as the function of a call, something of an
        imported module that is not pure, a known value or a constant (`key=os.system`, `o = os`), an
        `open` (`functools.reduce(open, [path, "w"])` opens for writing), or a method that is neither
        pure nor data (`key=p.write_text`); None when there is none. An attribute of a value that goes no further
        than where it stands (_used_up) is read as data, unless it is a method that writes."""
        called: set[int] = set()
        inner: set[int] = set()
        for node in walked_of(self._tree, ast.Call, ast.Attribute):
            if isinstance(node, ast.Call):
                function = node.func
                while isinstance(function, ast.Attribute):
                    called.add(id(function))
                    function = function.value
                called.add(id(function))
            elif isinstance(node, ast.Attribute):
                inner.add(id(node.value))
        handed_nowhere = self._never_handed()
        data = self._data_fields()
        for node in walked_of(self._tree, ast.Name, ast.Attribute):
            if id(node) in called or id(node) in inner or id(node) in handed_nowhere \
                    or not isinstance(getattr(node, "ctx", None), ast.Load):
                continue
            if (isinstance(node, ast.Name) and node.id not in self._rebound
                    and (node.id in self._modules or node.id in _opens())):
                name = self._dotted(node)
            elif isinstance(node, ast.Attribute):
                name = self._dotted(node)
                if name is None:
                    if node.attr in _receiver_writes() or node.attr == "open" or self._transfers_path(node) or not (
                            node.attr in PURE_METHODS or node.attr in GROWS or node.attr.startswith("is_")
                            or node.attr in data or _data_attribute(node.attr) or self._is_entry_field(node)
                            or self._used_up(node)):
                        return node
                    continue
            else:
                continue
            last = name.rpartition(".")[2]
            if not (_pure(name) or name in MODULE_VALUES or _part_of_module_value(name) or last.isupper()
                    or EXCEPTION_CLASS.fullmatch(last)):
                return node
        return None

    def _is_entry_field(self, node: ast.Attribute) -> bool:
        """Whether `node` is a field of data of an archive's entry: read off a name every binding of which gives it
        entries (`for entry in archive.infolist()`, `entry = archive.getinfo(name)`)."""
        if node.attr not in ENTRY_FIELDS or not isinstance(node.value, ast.Name):
            return False
        given = self._values.get(node.value.id, [])
        if not given or len(given) != self._counts.get(node.value.id):
            return False
        for value in given:
            while isinstance(value, ast.Call) and self._dotted(value.func) in SAME_ENTRIES and value.args:
                value = value.args[0]
            if not (isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute)
                    and value.func.attr in ENTRY_GIVERS):
                return False
        return True

    def _never_handed(self) -> set[int]:
        """The nodes that name something without handing it to anything that could call it: a type annotation,
        and a decorator that only wraps (WRAPPING_DECORATORS)."""
        found: list[ast.AST] = []
        for node in walked_of(self._tree, ast.arg, ast.AnnAssign, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef):
            if isinstance(node, (ast.arg, ast.AnnAssign)) and node.annotation is not None:
                found.append(node.annotation)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                found += [node.returns] if node.returns is not None else []
                found += [each for each in node.decorator_list if self._dotted(each) in WRAPPING_DECORATORS]
            elif isinstance(node, ast.ClassDef):
                found += [each for each in node.decorator_list if self._dotted(each) in WRAPPING_DECORATORS]
        return {id(each) for part in found for each in ast.walk(part)}

    def _used_up(self, node: ast.AST) -> bool:
        """Whether the value of `node` goes no further than where it stands: it is compared, written into an f-string,
        used as a subscript or handed by position to a builtin that only makes text or a number of it. What is taken out
        of it (by a subscript, a loop's name, an attribute or a method call on it) is followed to where that goes, and
        has to end the same way: handed to a call, given a name, returned or put into a list, it may be a method that is
        called later. The loop names a value of the answer yes was followed through are kept (_used_up_names), as
        many loops of one file give the same name."""
        pending = [node]
        walked_names: set[str] = set()      # the loop names whose reads were taken up
        while pending:
            part = pending.pop()
            while True:
                above = self._parents[id(part)]
                if isinstance(above, (ast.Compare, ast.FormattedValue, ast.Expr)) \
                        or isinstance(above, ast.Subscript) and part is above.slice \
                        or isinstance(above, ast.Call) and part in above.args and self._makes_a_value(above.func):
                    break
                if isinstance(above, ast.Subscript):
                    part = above
                elif isinstance(above, ast.Attribute):
                    call = self._parents[id(above)]
                    part = call if isinstance(call, ast.Call) and call.func is above else above
                elif isinstance(above, (ast.For, ast.AsyncFor, ast.comprehension)) and part is above.iter:
                    names = _plain_targets(above.target)
                    if names is None or self._reaches_names:
                        return False
                    for name in names - walked_names - self._used_up_names:
                        walked_names.add(name)
                        pending.extend(self._reads.get(name, ()))
                    break
                else:
                    return False
        self._used_up_names |= walked_names
        return True

    def _makes_a_value(self, function: ast.expr) -> bool:
        """Whether `function` is a builtin of _VALUE_BUILTINS under its own name: the code binds the name nowhere,
        takes no `import *` and reaches no names by their spelling (`globals()["print"] = run`), which could bind it
        unseen, and does not reach the module of the builtins to put another under it."""
        return (isinstance(function, ast.Name) and function.id in _VALUE_BUILTINS and function.id not in self._counts
                and "builtins" not in self._modules.values() and "__builtins__" not in self._reads
                and not self._takes_all_names and not self._reaches_names)

    @functools.cached_property
    def _takes_all_names(self) -> bool:
        """Whether the code has a `from x import *`, which binds names the tree does not show."""
        return any(alias.name == "*" for node in walked_of(self._tree, ast.ImportFrom) for alias in node.names)

    @functools.cached_property
    def _parents(self) -> dict[int, ast.AST]:
        return {id(child): node for node in self._nodes for child in ast.iter_child_nodes(node)}

    @functools.cached_property
    def _reads(self) -> dict[str, list[ast.Name]]:
        """Every place the code reads each name."""
        reads: dict[str, list[ast.Name]] = {}
        for node in self._nodes:
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                reads.setdefault(node.id, []).append(node)
        return reads

    @functools.cached_property
    def _reaches_names(self) -> bool:
        """Whether the code may read or bind a name by its spelling (`locals()["step"]`), where neither shows."""
        return not _NAME_REACHERS.isdisjoint(self._reads)

    def _data_fields(self) -> set[str]:
        """The names the code's own classes declare as fields and define no method of: an attribute of that name
        is data."""
        fields: set[str] = set()
        methods: set[str] = set()
        for node in walked_of(self._tree, ast.ClassDef):
            for each in node.body:
                if isinstance(each, ast.AnnAssign) and isinstance(each.target, ast.Name):
                    fields.add(each.target.id)
                elif isinstance(each, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    methods.add(each.name)
        return fields - methods

    def _read_bindings(self) -> None:
        bound = walked_of(self._tree, ast.Name, ast.arg, ast.Global, ast.Nonlocal, ast.ExceptHandler, ast.MatchAs, ast.MatchStar,
                        ast.MatchMapping, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef, ast.Import, ast.ImportFrom)
        self._rebound = _rebound_names(bound)
        self._counts = _binding_counts(bound)
        self._aliases = _aliases(walked_of(self._tree, ast.Assign), self._counts)
        self._given_once = _given_once(walked_of(self._tree, ast.Assign, ast.AnnAssign), self._counts)
        for node in walked_of(self._tree, ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
                              ast.Assign, ast.AugAssign, ast.AnnAssign, ast.NamedExpr, ast.For, ast.AsyncFor,
                              ast.comprehension, ast.With, ast.AsyncWith, ast.Match):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    bound = alias.asname or alias.name.split(".")[0]
                    self._modules[bound] = alias.name if alias.asname else bound
            elif isinstance(node, ast.ImportFrom) and node.module:
                for alias in node.names:
                    self._modules[alias.asname or alias.name] = f"{node.module}.{alias.name}"
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._functions[node.name] = node
            elif isinstance(node, ast.ClassDef):
                self._classes[node.name] = node
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    self._bind(target, node.value)
            elif isinstance(node, (ast.AugAssign, ast.AnnAssign)) and node.value is not None:
                self._bind(node.target, node.value)
            elif isinstance(node, ast.NamedExpr):
                self._bind(node.target, node.value)
            elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
                self._bind(node.target, node.iter)
            elif isinstance(node, (ast.With, ast.AsyncWith)):
                for item in node.items:
                    if item.optional_vars is not None:
                        self._bind(item.optional_vars, item.context_expr)
            elif isinstance(node, ast.Match):
                # `case str() as path`, `[*rest]`, `{**rest}` bind a part of what is matched: the whole of it is
                # read as their value, as a loop's target is read as what it walks
                for case in node.cases:
                    for pattern in ast.walk(case.pattern):
                        name = pattern.name if isinstance(pattern, (ast.MatchAs, ast.MatchStar)) \
                            else pattern.rest if isinstance(pattern, ast.MatchMapping) else None
                        if name:
                            self._bind(ast.copy_location(ast.Name(id=name, ctx=ast.Store()), pattern), node.subject)
        calls = self._calls
        for node in calls:
            if (function := self._function(node.func)) is not None:
                self._bind_parameters(function, node)
            elif isinstance(node.func, ast.Attribute) and node.func.attr in GROWS:
                for arg in [*node.args, *(k.value for k in node.keywords)]:
                    self._bind(node.func.value, arg)
        self._splatted = any(isinstance(arg, ast.Starred) for node in calls for arg in node.args) \
            or any(keyword.arg is None for node in calls for keyword in node.keywords)
        # A function a call hands to another may call it in turn, so each call of a name that stands for
        # functions binds their parameters; the arguments of one call can give another name its functions.
        bound: set[tuple[int, int]] = set()
        while True:
            grown = False
            for node in calls:
                for function in self._handed_functions(node.func):
                    if (id(node), id(function)) not in bound:
                        bound.add((id(node), id(function)))
                        self._bind_parameters(function, node)
                        grown = True
            if not grown:
                break
        self._bound = True

    def _bind(self, target: ast.AST, value: ast.AST) -> None:
        if isinstance(target, (ast.Tuple, ast.List)):
            for element in target.elts:
                self._bind(element, value)
        elif isinstance(target, ast.Starred):
            self._bind(target.value, value)
        elif isinstance(target, ast.Subscript):
            self._bind(target.value, value)
        elif (key := self._key(target)) is not None:
            self._values.setdefault(key, []).append(value)
            self._assigned.setdefault(key, []).append((target, value))

    def _bind_parameters(self, function: ast.FunctionDef | ast.AsyncFunctionDef, call: ast.Call) -> None:
        parameters = [*function.args.posonlyargs, *function.args.args]
        for parameter, arg in zip(parameters, call.args):
            self._values.setdefault(parameter.arg, []).append(arg)
        names = {p.arg for p in [*parameters, *function.args.kwonlyargs]}
        for keyword in call.keywords:
            if keyword.arg in names:
                self._values.setdefault(keyword.arg, []).append(keyword.value)
        rest = [*([function.args.vararg] if function.args.vararg else []),
                *([function.args.kwarg] if function.args.kwarg else [])]
        for parameter in rest:
            for arg in [*call.args[len(parameters):], *(k.value for k in call.keywords if k.arg not in names)]:
                self._values.setdefault(parameter.arg, []).append(arg)

    def _function_at(self, node: ast.AST) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
        """The innermost function in whose body `node` stands, told by where it is written; None outside one."""
        line = getattr(node, "lineno", None)
        if line is None:
            return None
        if self._bodies is None:
            self._bodies = sorted((((each.body[0].lineno, each.body[0].col_offset), (each.end_lineno, each.end_col_offset),
                                    each) for each in walked_of(self._tree, ast.FunctionDef, ast.AsyncFunctionDef)),
                                  key=lambda b: b[0])
        at = (line, node.col_offset)
        if at not in self._standing:        # asked for each read of a name: each place is looked up once
            self._standing[at] = next((function for first, last, function in reversed(self._bodies)
                                       if first <= at < last), None)
        return self._standing[at]

    def _values_at(self, node: ast.AST, key: str) -> list[ast.AST] | None:
        """The values the name `key`, read at `node`, may hold: in a function that alone holds it, those given
        there, as Python finds the name; for a parameter whose every call is in sight, those _values_handed gives;
        elsewhere every value the code gives a name of that spelling."""
        values = self._values.get(key)
        if values is None or len(values) < 2 or (function := self._function_at(node)) is None:
            return values
        if (names := self._own_names.get(id(function))) is None:
            names = self._own_names[id(function)] = _held_alone(function)
        if key not in names:
            return self._values_handed(function, key) or values
        if (own := self._own_values.get((id(function), key))) is None:
            own = self._own_values[id(function), key] = [
                value for target, value in self._assigned.get(key, ()) if self._function_at(target) is function]
        return own or values

    def _values_handed(self, function: ast.FunctionDef | ast.AsyncFunctionDef, name: str) -> list[ast.AST]:
        """The values of the parameter `name` of `function`: what its calls hand it, and every value the code gives a
        name of that spelling other than by a call (an `append` in another function may be to the list handed here).
        What is left out is what calls hand to a parameter of that name of another function. None at all where
        `name` is no parameter of it, a lambda in it takes the same name, or a call of it may be out of sight (a
        default, or code that may reach the function other than by its name: _shows_every_call)."""
        if (own := self._own_values.get((id(function), name))) is None:
            takers = [function, *(each for each in ast.walk(function) if isinstance(each, ast.Lambda))]
            taking = [each for each in takers if any(isinstance(arg, ast.arg) and arg.arg == name
                                                     for arg in ast.walk(each.args))]
            handed = None
            if taking == [function] and self._shows_every_call:
                handed = self._handed_values.handed_to(function, name)
            own = self._own_values[id(function), name] = \
                [] if handed is None else [*handed, *(value for _, value in self._assigned.get(name, ()))]
        return own

    def _key(self, node: ast.AST) -> str | None:
        """`name` or `name.attr...` for a name and the attributes read off it, else None."""
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute) and (base := self._key(node.value)) is not None:
            return f"{base}.{node.attr}"
        return None

    def _handed_functions(self, node: ast.AST) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
        """The functions the code defines that a name stands for when it is a parameter every call hands one
        of them to (`def apply(function, argument): function(argument)` and `apply(put, x)`), directly or
        through another parameter, else none. With a call handed `*arguments` or `**options` the parameter
        may be given what no call shows."""
        if not isinstance(node, ast.Name) or self._splatted or node.id not in self._rebound \
                or node.id in self._functions or node.id in self._classes or self._dotted(node) is not None:
            return []
        if self._bound and node.id in self._handed:
            return self._handed[node.id]
        found = self._functions_given(node.id)
        if self._bound:
            self._handed[node.id] = found
        return found

    def _functions_given(self, name: str) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
        """The functions the values of `name` are, or none when one of them is not a function the code defines
        or a name that stands for such functions. The names are followed with a stack of this function's own,
        and a name met again adds none."""
        found: list[ast.FunctionDef | ast.AsyncFunctionDef] = []
        met = {name}
        pending = [name]
        while pending:
            values = self._values.get(pending.pop(), [])
            if not values:
                return []
            for value in values:
                if not isinstance(value, ast.Name):
                    return []
                if (function := self._function(value)) is not None:
                    found.append(function)
                elif value.id not in met:
                    met.add(value.id)
                    pending.append(value.id)
        return list(dict.fromkeys(found))

    def _plain_class(self, node: ast.AST) -> bool:
        """Whether `node` is a class the code defines whose making runs no code of its own: no base but a
        plain one, no keyword (a metaclass), no decorator but `dataclass`, no method that runs when one
        is made (RUNS_ON_MAKING). Making one gives a value and writes nothing, as `dict(...)` does."""
        cls = self._classes.get(node.id) if isinstance(node, ast.Name) else None
        return (cls is not None and self._counts.get(cls.name) == 1 and not cls.keywords
                and all(self._dotted(base) in PLAIN_BASES for base in cls.bases)
                and all(self._dotted(item.func if isinstance(item, ast.Call) else item) == "dataclasses.dataclass"
                        for item in cls.decorator_list)
                and not any(isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name in RUNS_ON_MAKING
                            for item in cls.body))

    def _defined_call(self, call: ast.Call) -> bool:
        """Whether `call` makes the value of a plain class or of one whose methods only read, or calls a function the
        code defines that a parameter stands for: what it does is in code that was read, so what it is handed is not a
        target."""
        return (self._plain_class(call.func) or isinstance(call.func, ast.Name) and call.func.id in self._reading_classes
                or bool(self._handed_functions(call.func)))

    @functools.cached_property
    def _reading_classes(self) -> frozenset[str]:
        """The classes the code defines, once and with no parent, whose making and methods write nothing: every call in
        a method is one that only reads, a method keeps what it is handed nowhere but in its own value
        (_keeps_to_itself), the body holds nothing but methods and written-out values, and no function or lambda of
        the code that writes is handed on, which a method could be given to call."""
        if not self._classes or self._hands_on_a_writer():
            return frozenset()
        return frozenset(name for name, cls in self._classes.items()
                         if self._counts.get(name) == 1 and not cls.keywords
                         and all(self._dotted(base) == "object" for base in cls.bases)
                         and all(self._dotted(item.func if isinstance(item, ast.Call) else item) == "dataclasses.dataclass"
                                 for item in cls.decorator_list)
                         and all(map(self._reads_only_member, cls.body)) and self._keeps_to_itself(cls))

    def _reads_only_member(self, member: ast.stmt) -> bool:
        """Whether a statement of a class's body writes nothing when the class is made or used."""
        if isinstance(member, ast.Pass) or isinstance(member, ast.Expr) and isinstance(member.value, ast.Constant):
            return True
        if isinstance(member, (ast.Assign, ast.AnnAssign)):
            return member.value is None or all(isinstance(part, BUILT_OF) for part in ast.walk(member.value))
        return (isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef))
                and all(self._dotted(each) in _PLAIN_METHOD_DECORATORS for each in member.decorator_list)
                and self._calls_only_read(member))

    def _keeps_to_itself(self, cls: ast.ClassDef) -> bool:
        """Whether the methods of `cls` put what they are handed only where a reader of its value finds it: in an
        attribute of `self`, a name of the method, or a list or the like that the method or `self` was given new
        (`self.rows = []`). A list of the module, of the class or of the caller, a `global` and an attribute of
        anything else carry it out, to be written by code that never names the value."""
        methods = [item for item in cls.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))]
        own = {id(method): _self_name(method) for method in methods}
        attributes: dict[str, bool] = {}        # an attribute of `self` -> whether all it is given is new
        for method in methods:
            for target, value in _given_in(method):
                if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) \
                        and target.value.id == own[id(method)]:
                    attributes[target.attr] = attributes.get(target.attr, True) and _is_new(value)
        return all(self._method_keeps_to_itself(method, own[id(method)], attributes) for method in methods)

    def _method_keeps_to_itself(self, method: ast.FunctionDef | ast.AsyncFunctionDef, own: str | None,
                                attributes: dict[str, bool]) -> bool:
        """_keeps_to_itself of one method, whose value is named `own` in it (None where it has none)."""
        names: dict[str, bool] = {}             # a name of the method -> whether all it is given is new
        for target, value in _given_in(method):
            if isinstance(target, ast.Name):
                names[target.id] = names.get(target.id, True) and _is_new(value)
        names.update({arg.arg: False for arg in ast.walk(method) if isinstance(arg, ast.arg)})

        def is_new(holder: ast.AST) -> bool:
            if isinstance(holder, ast.Name):
                return names.get(holder.id, False)
            return isinstance(holder, ast.Attribute) and isinstance(holder.value, ast.Name) \
                and holder.value.id == own and attributes.get(holder.attr, False)

        for node in ast.walk(method):
            if isinstance(node, (ast.Global, ast.Nonlocal)):
                return False
            if isinstance(node, ast.AugAssign) and not is_new(node.target):
                return False
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in GROWS \
                    and not is_new(node.func.value):
                return False
            if not isinstance(getattr(node, "ctx", None), ast.Store):
                continue
            if isinstance(node, ast.Subscript) and not is_new(node.value) \
                    or isinstance(node, ast.Name) and node.id == own \
                    or isinstance(node, ast.Attribute) and not (isinstance(node.value, ast.Name) and node.value.id == own):
                return False
        return True

    def _calls_only_read(self, function: ast.AST) -> bool:
        """Whether every call written in `function` only reads (_only_reads), with no copy or move to somewhere: what
        a path's `copy` writes is named by its argument, whatever its receiver reads as."""
        return all(self._only_reads(node) and not (isinstance(node.func, ast.Attribute)
                                                   and node.func.attr in PATH_TRANSFERS and (node.args or node.keywords))
                   for node in ast.walk(function) if isinstance(node, ast.Call))

    def _hands_on_a_writer(self) -> bool:
        """Whether a function or a lambda of the code that does more than read is named other than to be called."""
        if any(isinstance(node, ast.Lambda) and not self._calls_only_read(node) for node in self._nodes):
            return True
        called = {id(node.func) for node in self._calls}
        return any(id(read) not in called and (function := self._function(read)) is not None
                   and not self._calls_only_read(function)
                   for reads in self._reads.values() for read in reads)

    def _replaces_text_or_date(self, call: ast.Call, receiver: ast.AST) -> bool:
        """Whether a `replace` is a string's or a date's: it is given the old and the new text, or only the
        parts of a date, or its receiver is a value that is no path. A path's takes the one place it goes to."""
        return self._replaces_by_arguments(call) or self._not_a_path(receiver)

    @staticmethod
    def _replaces_by_arguments(call: ast.Call) -> bool:
        """Whether the arguments of a `replace` are a string's (the old and the new text) or a date's (parts)."""
        return len(call.args) >= 2 or (not call.args and bool(call.keywords)
                                       and all(keyword.arg in DATE_PARTS for keyword in call.keywords))

    def _not_a_path(self, node: ast.AST) -> bool:
        """Whether `node` is text, a date or a number: a constant, a sum, a call that gives one of those, or
        a name that is given only such values. The parts are read with a stack of this function's own, and a
        name met again adds none."""
        pending = [node]
        met: set[str] = set()
        while pending:
            part = pending.pop()
            if isinstance(part, (ast.Constant, ast.JoinedStr)):
                continue
            if isinstance(part, ast.BinOp) and not isinstance(part.op, ast.Div):
                continue
            if isinstance(part, ast.Name) and part.id not in met and self._values.get(part.id):
                met.add(part.id)
                pending.extend(self._values[part.id])
            elif isinstance(part, ast.Name) and part.id in met:
                continue
            elif isinstance(part, ast.Call) and (name := self._dotted(part.func)) is not None:
                if name not in TEXT_OR_DATE_CALLS:
                    return False
            elif isinstance(part, ast.Call) and isinstance(part.func, ast.Attribute):
                if part.func.attr in TEXT_OR_DATE_METHODS or (
                        part.func.attr == "replace" and self._replaces_by_arguments(part)):
                    continue
                if part.func.attr != "replace":
                    return False
                pending.append(part.func.value)
            else:
                return False
        return True

    def _transfers_path(self, function: ast.Attribute) -> bool:
        """Whether `function` is a copy or a move of what can be read as a path."""
        return function.attr in PATH_TRANSFERS and self._is_path(function.value)

    def _is_path(self, node: ast.AST) -> bool:
        """Whether `node` can be read as a path of pathlib, or as holding one: a path class called, what a path's
        methods and attributes give of it, a `/` with a path on a side, a name that any of its values makes one,
        what a function the code defines returns. A dict, a string and what the code does not hold are not. The
        parts are read with a stack of this function's own, and a name met again adds none."""
        pending = [node]
        met: set[str] = set()
        while pending:
            part = pending.pop()
            if isinstance(part, ast.Call):
                name = self._dotted(part.func)
                if name is None:
                    if isinstance(part.func, ast.Attribute) and part.func.attr in _PATH_STEPS:
                        pending.append(part.func.value)
                    continue
                owner, _, method = name.rpartition(".")
                if name in PATH_CLASSES or (owner in PATH_CLASSES and method in _PATH_CLASS_MAKERS):
                    return True
                if name in _KEEPS_PATHS:
                    pending.extend(part.args)
                elif (function := self._function(part.func)) is not None and name not in met:
                    met.add(name)
                    pending.extend(each.value for each in ast.walk(function)
                                   if isinstance(each, ast.Return) and each.value is not None)
                continue
            if (key := self._key(part)) is not None and key not in met:
                met.add(key)
                pending.extend(self._values.get(key, ()))
            if isinstance(part, ast.Attribute) and part.attr in _PATH_PARTS:
                pending.append(part.value)
            elif isinstance(part, ast.BinOp) and isinstance(part.op, ast.Div):
                pending.extend((part.left, part.right))
            elif isinstance(part, (ast.List, ast.Tuple, ast.Set)):
                pending.extend(part.elts)
            elif isinstance(part, ast.IfExp):
                pending.extend((part.body, part.orelse))
            elif isinstance(part, ast.BoolOp):
                pending.extend(part.values)
            elif isinstance(part, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
                pending.append(part.elt)
            elif isinstance(part, (ast.Subscript, ast.Starred, ast.NamedExpr, ast.Await)):
                pending.append(part.value)
        return False

    def _function(self, node: ast.AST) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
        """The function the code defines that a name stands for, through its aliases (`g = f`)."""
        if not isinstance(node, ast.Name):
            return None
        return self._functions.get(self._dotted(node) or "")

    def _dotted(self, node: ast.AST) -> str | None:
        """The dotted name a call's function stands for when it reads off an imported module or is a
        plain name (`osp.relpath` -> `os.path.relpath`), else None (a method of a value).

        A name an alias gives is followed to what it is given, and the attributes read off a module
        are put on after, from the inside out. The two are followed with a stack of this function's
        own (the attributes still to put on, and the aliases being followed, so a cycle stops), so
        that how long a chain of aliases or attributes runs does not reach the depth of the program's."""
        attributes: list[str] = []      # to put on the name found, the last to put on first
        following: list[str] = []       # the aliases being followed
        try:
            while True:
                if isinstance(node, ast.Name):
                    if node.id in self._aliases and node.id not in self._resolving:
                        self._resolving.add(node.id)
                        following.append(node.id)
                        node = self._aliases[node.id]
                        continue
                    if node.id in self._rebound:
                        found = None
                    else:
                        found = _canonical(self._modules[node.id]) if node.id in self._modules else node.id
                    break
                chain: list[str] = []
                root = node
                while isinstance(root, ast.Attribute):
                    chain.append(root.attr)
                    root = root.value
                if (isinstance(root, ast.Name) and root.id in self._modules and root.id not in self._values
                        and root.id not in self._rebound):
                    attributes += chain
                    node = root
                    continue
                found = None
                break
            for attribute in reversed(attributes):
                found = _canonical(f"{found}.{attribute}")
            return found
        finally:
            self._resolving.difference_update(following)

    def without_printed_text(self) -> str:
        texts = [arg for node in self._calls if self._prints(node) for arg in node.args if _plain_text(arg)]
        source = self._code.encode("utf-8", "surrogatepass")
        starts = [0]        # where each line starts, in bytes, as the tree counts its columns
        for line in source.splitlines(keepends=True):
            starts.append(starts[-1] + len(line))
        for text in sorted(texts, key=lambda node: (node.lineno, node.col_offset), reverse=True):
            start = starts[text.lineno - 1] + text.col_offset
            end = starts[text.end_lineno - 1] + text.end_col_offset
            source = source[:start] + b'""' + source[end:]
        return source.decode("utf-8", "surrogatepass")

    def _prints(self, call: ast.Call) -> bool:
        """Whether what `call` is handed goes to a standard stream as text: `print` with no `file=` or
        with a standard stream for it, a write to one, `sys.exit`. A `print` the code defines is not."""
        name = self._dotted(call.func)
        if name in ("sys.stdout.write", "sys.stderr.write", "sys.exit"):
            return True
        return name == "print" and "print" not in self._functions and all(
            keyword.arg is not None
            and (keyword.arg != "file" or self._dotted(keyword.value) in ("sys.stdout", "sys.stderr"))
            for keyword in call.keywords)

    def _targets(self, call: ast.Call, *, known_writes_only: bool = False, operands: bool = True) -> list[ast.AST]:
        """What `call` writes (see the module's docstring): what it writes itself, and what a function handed
        to it may write when the call runs it."""
        return [*self._own_targets(call, known_writes_only=known_writes_only, operands=operands), *self._run_on(call),
                *self._folder_destination(call)]

    def _folder_destination(self, call: ast.Call) -> list[ast.AST]:
        """Where a copy or a move puts into, spelled so that no reader takes it for a file (UNTAKEN_FOLDER:
        `shutil.copytree("lib", ".")`, `Path(a).rename("..")`, `shutil.copytree("lib", "sub")`), written so that it
        is read as the folder itself (table_calls.FOLDER_ITSELF)."""
        name = self._dotted(call.func)
        if name in _local_writes():         # a function is handed where it goes second
            goes = table_calls.argument(call, 1, "dst")
        elif isinstance(call.func, ast.Attribute) and (
                name is None and call.func.attr in _receiver_moves() and len(call.args) == 1
                or self._transfers_path(call.func)):
            goes = next((k.value for k in call.keywords if k.arg in _PATH_TARGET_KEYWORDS),
                        call.args[0] if call.args else None)
        else:
            return []
        if goes is None:
            return []
        value = self._value(goes)
        if isinstance(value, ast.Call) and self._dotted(value.func) in FOLDER_CALLS:
            folder = "."
        else:
            folder = DOT_NAMES.get(self._dotted(value) or "") or self._spelled_folder(goes)
        if folder is None or not UNTAKEN_FOLDER.fullmatch(folder):
            return []
        return [ast.Constant(value=table_calls.FOLDER_ITSELF.format(folder.rstrip("/")))]

    def _own_targets(self, call: ast.Call, *, known_writes_only: bool, operands: bool = True) -> list[ast.AST]:
        """What `call` writes itself; with `known_writes_only`, nothing for a call this module does not know
        as one that writes."""
        args = [*call.args, *(k.value for k in call.keywords)]
        name = self._dotted(call.func)
        # A socket's address is opened, not written: that one argument is left out, every other one stays.
        called = f".{call.func.attr}" if name is None and isinstance(call.func, ast.Attribute) else name
        if called is not None and self._is_address(address := table_calls.address_of(called, call)):
            args = [each for each in args if each is not address]
        if name is None and isinstance(call.func, ast.Attribute):
            method, receiver = call.func.attr, call.func.value
            # A logger writes where its handlers were set up to, not where it is handed a word.
            if isinstance(receiver, ast.Name) and receiver.id in self._loggers and method in _LOGGER_METHODS:
                return []
            if method in TAKES_OUT and self._is_own_container(receiver):
                return []
            # A string's replace takes the old and the new text, a date's the parts of the date; a path's takes
            # where it goes.
            if method in _receiver_writes() and not (method == "replace"
                                                     and self._replaces_text_or_date(call, receiver)):
                return [receiver, *(call.args[:1] if method in _receiver_moves() else [])]
            if self._transfers_path(call.func):
                goes = [*call.args[:1], *(k.value for k in call.keywords if k.arg in _PATH_TARGET_KEYWORDS)]
                return [*([receiver] if method in PATH_MOVES and goes else []), *goes]
            if method == "open":
                return [receiver] if table_calls.mode_writes(call, self._member_mode_place(receiver)) else []
            if method == "write" and self._is_tree(receiver):
                return [*call.args[:1], *(k.value for k in call.keywords if k.arg == "file_or_filename")]
            if method in PURE_METHODS or method in GROWS or method.startswith("is_") or known_writes_only \
                    or table_calls.only_reads(f".{method}", call):
                return []
            return [*self._but_file_text(call, args), *table_calls.unpacked_into(f".{method}", call, self._spelled_folder)]
        if self._defined_call(call) or self._runs_reading_lambda(call) or self._runs_reading_function(call):
            return []
        if name in _opens():
            return table_calls.opened_targets(name, call)
        if name is not None and (name in self._functions or _pure(name) or table_calls.only_reads(name, call)):
            return []
        if name == "shutil.which" and self._runs_as_spelled():     # it only looks a program up
            return []
        if name is not None and (RUNS_COMMAND.fullmatch(name) or RUNS_COMMAND_TOO.fullmatch(name)):
            first = call.args[0] if call.args else None
            words = []
            for line in self._handed_lists(call) or ([first] if first is not None else []):
                each = line.elts[1:] if isinstance(line, (ast.List, ast.Tuple)) and line.elts else [line]
                words += each[1:] if self._runs_a_python_file(line) else each
            if (not operands and not self._names_a_writer) \
                    or self._runs_reading_list(call, known_writes_only=known_writes_only):
                return []
            return [*words, *call.args[1:], *(k.value for k in call.keywords if k.arg != "env")]
        # `Path.copy(source, target)`, called off the class, writes as the path's own method does
        owner, _, method = (name or "").rpartition(".")
        writes = name in _local_writes() | FOLDER_MOVES or (owner in PATH_CLASSES and method in PATH_TRANSFERS)
        if known_writes_only and not writes:
            return []
        if known_writes_only or name is None:
            return args
        if not writes:
            args = self._but_file_text(call, args)
        return [*args, *table_calls.unpacked_into(name, call, self._spelled_folder)]

    def _is_own_container(self, node: ast.expr) -> bool:
        """Whether `node` is a name the code gives only sets and lists it makes (`set(…)`, `{…}`, `[…]`, `list(…)`), so
        that what is taken out of it is an item and no file."""
        if not isinstance(node, ast.Name) or self._reaches_names or self._takes_all_names \
                or "builtins" in self._modules.values() or "__builtins__" in self._reads:
            return False
        made = 0
        for target, value in self._assigned.get(node.id, ()):
            above = self._parents[id(target)]
            if isinstance(above, ast.AugAssign) and above.target is target:
                made += 1       # `-=`, `|=`: the same container
            elif isinstance(above, (ast.Assign, ast.AnnAssign)):
                if not self._makes_a_container(value):
                    return False
                made += 1
        return made > 0 and made == self._counts.get(node.id)

    def _makes_a_container(self, node: ast.AST) -> bool:
        if isinstance(node, (ast.Set, ast.List, ast.SetComp, ast.ListComp)):
            return True
        return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("set", "list") \
            and node.func.id not in self._counts

    def _but_file_text(self, call: ast.Call, args: list[ast.expr]) -> list[ast.expr]:
        """`args` of `call`, one this module does not know, without those that are what a file holds (FileText): such a
        call is handed no path by them, so the file they were read from is not one it writes. All of them where the call
        runs what it is handed."""
        if self._file_text.runs_text(call):
            return args
        return [arg for arg in args if not self._file_text.holds(arg)]

    @functools.cached_property
    def _file_text(self) -> FileText:
        return FileText(nodes=self._nodes, parents=self._parents, reads=self._reads, values=self._values,
                        assigned=self._assigned, counts=self._counts, functions=self._functions, classes=self._classes,
                        modules=self._modules, dotted=self._dotted, makes_a_value=self._makes_a_value)

    def _handed_lists(self, run: ast.Call) -> list[ast.expr] | None:
        """The lists a function of the code is handed, where `run` is all that it does with them: `run` runs the one
        parameter of a function of one parameter, which nothing else reads, with no output sent to a file, and every
        use of the function is a call handing it a list written there. None otherwise."""
        if len(run.args) != 1 or not isinstance(run.args[0], ast.Name) or self._dotted(run.func) not in LIST_RUNNERS \
                or any(keyword.arg not in PLAIN_RUN_KEYWORDS
                       or keyword.arg in ("stdout", "stderr") and self._dotted(keyword.value) not in UNFILED
                       for keyword in run.keywords):
            return None
        name = run.args[0].id
        function = next((each for each in self._functions.values()
                         if [arg.arg for arg in ast.walk(each.args) if isinstance(arg, ast.arg)] == [name]
                         and not (each.args.vararg or each.args.kwarg or each.args.defaults or each.decorator_list)
                         and any(node is run for node in ast.walk(each))), None)
        if function is None or not self._used_once(name) or self._counts.get(function.name) != 1:
            return None
        calls = [each for each in self._calls if isinstance(each.func, ast.Name) and each.func.id == function.name]
        named = sum(isinstance(node, ast.Name) and node.id == function.name for node in self._nodes)
        if not calls or named != len(calls) \
                or any(len(each.args) != 1 or each.keywords or not _spelled_list(each.args[0]) for each in calls):
            return None
        return [each.args[0] for each in calls]

    def _runs_a_python_file(self, command: ast.expr) -> bool:
        """Whether `command`, the list a call runs, starts Python on a file, which it reads and does not write: the
        program is `sys.executable` or an interpreter (_is_an_interpreter), and the word after it is no option and
        nothing that makes it names the entry guard (ENTRY_HOOK). What the file writes is read in the file. Told
        from the code alone: a reading kept for an imported file is taken again as it is (text_reads)."""
        if not isinstance(command, (ast.List, ast.Tuple)) or len(command.elts) < 2:
            return False
        program, script = command.elts[:2]
        if isinstance(program, ast.Starred) or isinstance(script, ast.Starred) \
                or not self._is_this_python(program) and not _is_an_interpreter(self._word(program)):
            return False
        word = self._value(script)
        if isinstance(word, ast.Constant) and isinstance(word.value, str) and word.value.startswith("-"):
            return False
        parts: list[str] = []
        self._sources(script, set(), parts)
        return not any(ENTRY_HOOK in part.casefold() for part in parts)

    def _spelled_folder(self, node: ast.expr, *, whole: bool = False) -> str | None:
        """The one string `node` stands for as a path: written there, given to a name once, made a path or a string of,
        or put together as `_joined` settles it (with `whole`, also where no name takes part). None where the code
        does not spell it."""
        followed: set[str] = set()
        while True:
            if isinstance(node, ast.Name) and node.id not in followed and node.id in self._given_once:
                followed.add(node.id)
                node = self._given_once[node.id]
            elif isinstance(node, ast.Call) and len(node.args) == 1 and not node.keywords \
                    and self._dotted(node.func) in PATH_MAKERS | _SPELLING_CALLS:
                node = node.args[0]
            elif isinstance(node, ast.Constant):
                return node.value if isinstance(node.value, str) else None
            else:
                return self._joined(node, whole=whole)

    @functools.cached_property
    def _handed_values(self) -> handed_values.HandedValues:
        return handed_values.HandedValues(self._nodes)

    def _member_mode_place(self, receiver: ast.expr) -> int:
        """Where `.open` of `receiver` takes its mode (table_calls.member_mode_place). An archive is known only where
        the code makes it there, or where every binding of its name gives it one; any other receiver is read as a
        path."""
        made = [receiver]
        if isinstance(receiver, ast.Name) and not self._reaches_names and not self._takes_all_names:
            made = self._handed_values.of(receiver.id) or made
        places = set()
        for each in made:
            name = self._dotted(each.func) if isinstance(each, ast.Call) else None
            places.add(table_calls.member_mode_place(name) if name is not None else 0)
        return places.pop() if len(places) == 1 else 0

    @functools.cached_property
    def _loggers(self) -> frozenset[str]:
        """The names one plain assignment alone gives a logger of `logging.getLogger`, where the code does nothing with
        `logging` or with a logger that could make its method write what it is handed: of `logging` it takes only such
        loggers, `basicConfig` without a handler or a stream, and the levels, and it uses each logger only by calling
        its methods (_LOGGER_METHODS). A handler or a filter of the code's own, a method put on a logger and a
        `getLogger` put in the place of the real one leave no name here."""
        given = {name: value for name, value in self._given_once.items()
                 if isinstance(value, ast.Call) and self._dotted(value.func) == "logging.getLogger"}
        if not given:
            return frozenset()
        made = {id(value) for value in given.values()}
        for name, module in self._modules.items():
            if module != "logging" and not module.startswith("logging."):
                continue
            for read in self._reads.get(name, ()):
                part: ast.AST = read
                taken = module.partition(".")[2]        # `from logging import getLogger`: the name is the part
                if not taken:
                    part = self._parents[id(read)]
                    taken = part.attr if isinstance(part, ast.Attribute) else ""
                if taken.isupper():
                    continue
                call = self._parents[id(part)]
                if not (isinstance(call, ast.Call) and call.func is part and (
                        taken == "getLogger" and id(call) in made
                        or taken == "basicConfig" and not call.args
                        and all(keyword.arg in _PLAIN_LOGGING for keyword in call.keywords))):
                    return frozenset()
        for name in given:
            for read in self._reads.get(name, ()):
                method = self._parents[id(read)]
                if not (isinstance(method, ast.Attribute) and method.attr in _LOGGER_METHODS
                        and isinstance(call := self._parents[id(method)], ast.Call) and call.func is method):
                    return frozenset()
        return frozenset(given)

    @functools.cached_property
    def _names_a_writer(self) -> bool:
        """Whether a string of the code has a word that is the name of a program that puts files in place
        (_command_writers), with or without its folder (`cp`, `/bin/cp`): however the code builds the list it runs,
        the program is spelled somewhere in it, and what that program is handed is then a write of the code
        (`cp -R build/. scripts`)."""
        writers = _command_writers()
        return any(word.rpartition("/")[2] in writers for node in self._nodes
                   if isinstance(node, ast.Constant) and isinstance(node.value, str) for word in node.value.split())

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

    def _given_alone(self, name: str) -> ast.expr | None:
        """What the one statement that gives `name` a value gives it, where that statement gives it to `name` alone
        (`a = b = [...]` leaves the list a second name) and `name` is read once (_used_once)."""
        if not self._used_once(name):
            return None
        return next((node.value for node in self._nodes if isinstance(node, ast.Assign) and len(node.targets) == 1
                     and isinstance(node.targets[0], ast.Name) and node.targets[0].id == name), None)

    def _held_word(self, node: ast.expr) -> str:
        """The string `node` is: written there, or given alone to a name nothing else binds; else `_`."""
        if isinstance(node, ast.Name) and self._counts.get(node.id) == 1:
            node = next((given.value for given in self._nodes if isinstance(given, ast.Assign)
                         and any(isinstance(to, ast.Name) and to.id == node.id for to in given.targets)), node)
        return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else "_"

    @functools.cached_property
    def _plain(self) -> bool:
        """Whether nothing in the code can make a run of a list do other than the list spells: it reaches nothing
        it does not name (_names_all_it_reaches) and leaves the environment as it found it."""
        return self._names_all_it_reaches(PLAIN_IMPORTS) and not self._changes_environment

    @functools.cached_property
    def _shows_every_call(self) -> bool:
        """Whether no function of the code can be called but by its name: the code reaches nothing it does not
        name (_names_all_it_reaches)."""
        return self._names_all_it_reaches(SIGHT_IMPORTS)

    def _names_all_it_reaches(self, imports: frozenset[str]) -> bool:
        """Whether the code imports only `imports` and binds each imported name once, looks no name up by a string
        and runs none (DYNAMIC, a dunder, `sys.modules`), reads no frame, writes or removes no attribute and hands
        no module on as a value."""
        if any(self._counts.get(name) != 1 for name in self._modules):
            return False
        # the imports first: they tell most large modules apart before the whole of the code is walked
        for node in walked_of(self._tree, ast.Import, ast.ImportFrom):
            if isinstance(node, ast.Import):
                if any(alias.name not in imports for alias in node.names):
                    return False
            elif node.level or node.module not in imports or any(
                    alias.name == "*" or _reaches_in(alias.name)
                    or node.module == "sys" and alias.name not in SYS_DATA for alias in node.names):
                return False
        roots = {id(node.value) for node in self._nodes if isinstance(node, ast.Attribute)}
        for node in self._nodes:
            if isinstance(node, ast.Name):
                if node.id in DYNAMIC or node.id.startswith("__") and node.id not in PLAIN_DUNDERS:
                    return False
                if self._modules.get(node.id) in imports and id(node) not in roots:
                    return False
            elif isinstance(node, ast.Attribute):
                owner, _, rest = (self._dotted(node) or "").partition(".")
                if not isinstance(node.ctx, ast.Load) or _reaches_in(node.attr) \
                        or owner == "sys" and rest.partition(".")[0] not in SYS_DATA:
                    return False
        return True

    @functools.cached_property
    def _environment_put(self) -> frozenset[str] | None:
        """The names the code writes into the variables the commands it runs inherit (`os.environ["X"] = …`, `del`);
        None where it may change them any other way: it calls or hands on `os.putenv` or `os.unsetenv`, names
        `os.environ` in any way but one that only reads it or writes a name it spells (another name for it, handing it
        to a function), or takes every name of `os` (`from os import *`)."""
        if any(isinstance(node, ast.ImportFrom) and node.module in ("os", "posix")
               and any(alias.name == "*" for alias in node.names) for node in self._nodes):
            return None
        read: set[int] = set()              # the nodes standing where they are only read
        put: set[str] = set()
        for node in self._nodes:
            if isinstance(node, ast.Attribute) and node.attr in ENVIRON_READS:
                read.add(id(node.value))
            elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load):
                read.add(id(node.value))
            elif isinstance(node, ast.Subscript) and self._dotted(node.value) == "os.environ" \
                    and (name := self._held_word(node.slice)) != "_":
                read.add(id(node.value))
                put.add(name)
            elif isinstance(node, ast.Compare) and all(isinstance(op, (ast.In, ast.NotIn)) for op in node.ops):
                read.update(map(id, node.comparators))
            elif isinstance(node, ast.Call) and self._dotted(node.func) == "dict":
                read.update(map(id, node.args))
            elif isinstance(node, ast.Call) and RUNS_COMMAND.fullmatch(self._dotted(node.func) or ""):
                read.update(id(keyword.value) for keyword in node.keywords if keyword.arg == "env")      # a child's
            elif isinstance(node, ast.Dict):
                read.update(id(value) for key, value in zip(node.keys, node.values) if key is None)
            elif isinstance(node, (ast.For, ast.comprehension)):
                read.add(id(node.iter))
        if any(named in ENVIRON_SETTERS or named in ENVIRONS and id(node) not in read
               for node in self._nodes if isinstance(node, (ast.Name, ast.Attribute))
               for named in [self._dotted(node)]):
            return None
        return frozenset(put)

    @property
    def _changes_environment(self) -> bool:
        """Whether the code may change the variables the commands it runs inherit (_environment_put)."""
        return self._environment_put != frozenset()

    def _run_on(self, call: ast.Call) -> list[ast.AST]:
        """What a writing function handed to `call` may be run on: the other arguments and a method's receiver.
        Nothing for a call of a function of the code, which binds its parameters to the arguments."""
        if self._function(call.func) is not None or self._handed_functions(call.func):
            return []
        handed = [*call.args, *(k.value for k in call.keywords)]
        rest = [each for each in handed if not self._writes_when_run(each)]
        if len(rest) == len(handed):
            return []
        method = isinstance(call.func, ast.Attribute) and self._dotted(call.func) is None
        return [*([call.func.value] if method else []), *rest]

    def _writes_when_run(self, node: ast.AST) -> bool:
        """Whether `node` is a lambda or a function of the code that writes when it is run: written where it is
        handed, by a name, picked by a condition or wrapped by `functools.cmp_to_key`. It writes when its body
        makes a call known to write (what `known_writes_only` counts, and a write method called off a path's
        class), itself or in a function of the code it calls or hands on. A call this module does not know
        makes it no writer: a key or a replacement function calls many that write nothing. The parts are read
        with a stack of this function's own, each function once."""
        pending = [node]
        met: set[int] = set()
        while pending:
            part = pending.pop()
            if isinstance(part, ast.IfExp):
                pending.extend((part.body, part.orelse))
            elif isinstance(part, ast.BoolOp):
                pending.extend(part.values)
            elif isinstance(part, ast.Call) and self._dotted(part.func) == "functools.cmp_to_key":
                pending.extend(part.args)
            elif (function := self._lambda(part) or self._function(part)) is not None and id(function) not in met:
                met.add(id(function))
                for inner in ast.walk(function):
                    if not isinstance(inner, ast.Call):
                        continue
                    owner, _, method = (self._dotted(inner.func) or "").rpartition(".")
                    if (self._own_targets(inner, known_writes_only=True)
                            or owner in PATH_CLASSES and method in _receiver_writes()):
                        return True
                    pending.extend(each for each in (inner.func, *inner.args) if self._function(each) is not None)
        return False

    def _runs_reading_lambda(self, call: ast.Call) -> bool:
        """Whether `call` runs a lambda whose body only reads, on values that are no function: the lambda
        itself (`(lambda d: d.get("a"))(x)`), the one name it is given, or APPLIERS handed either."""
        function, handed = call.func, [*call.args, *(k.value for k in call.keywords)]
        if self._dotted(function) in APPLIERS and handed:
            function, *handed = handed
        if (function := self._lambda(function)) is None:
            return False
        if any(self._lambda(each) is not None or self._function(each) is not None for each in handed):
            return False        # what the body does with a function it is handed is not in the body
        return not any(isinstance(node, ast.NamedExpr)      # a name it binds carries a value out unseen
                       or isinstance(node, ast.Call) and not self._only_reads(node)
                       for node in ast.walk(function.body))

    def _runs_reading_function(self, call: ast.Call) -> bool:
        """Whether `call` is APPLIERS handed a function of the code and data to run it on (_is_data), where the
        function, the only one of its name, is one `return` of calls that only read, keep nothing and are handed no
        function. What it is run on is only read, and what is made of the result is traced to it as before. Run on
        anything but what an archive lists, its body also names nothing of the code that it could call
        (_names_what_it_could_call)."""
        if self._dotted(call.func) not in APPLIERS or len(call.args) != 2 or call.keywords:
            return False
        function, values = self._function(call.args[0]), call.args[1]
        if function is None or function.decorator_list or self._counts.get(function.name) != 1 \
                or not self._is_data(values, frozenset()):
            return False
        lists_members = isinstance(values, ast.Call) and isinstance(values.func, ast.Attribute) \
            and values.func.attr in MEMBER_LISTINGS
        if not lists_members and self._names_what_it_could_call(function):
            return False
        body = function.body
        if ast.get_docstring(function) is not None:
            body = body[1:]
        return len(body) == 1 and isinstance(body[0], ast.Return) and not any(
            isinstance(node, (ast.NamedExpr, ast.Lambda)) or self._function(node) is not None
            or isinstance(node, ast.Call) and (
                not self._only_reads(node) or isinstance(node.func, ast.Attribute) and node.func.attr in GROWS)
            for node in ast.walk(body[0]))

    def _names_what_it_could_call(self, function: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
        """Whether `function` may hand a call a value made elsewhere that the call runs (`sorted(paths, key=k)`, where
        `k` came from `operator.methodcaller`): its body reads a name the code binds other than a parameter, a name of
        its own or an imported module (also as the object of an attribute, `ks.get("a")`), or a parameter has a
        default. Arguments it spreads (`open(*a)`) are such values too."""
        if function.args.defaults or any(function.args.kw_defaults):
            return True
        nodes = [node for statement in function.body for node in ast.walk(statement)]
        own = {each.arg for each in (*function.args.posonlyargs, *function.args.args)}
        own |= {node.id for node in nodes if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)}
        return any(isinstance(node, ast.Starred) or isinstance(node, ast.keyword) and node.arg is None
                   or isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
                   and node.id not in own and node.id not in self._modules and self._counts.get(node.id)
                   for node in nodes)

    def _is_data(self, node: ast.AST, met: frozenset[str]) -> bool:
        """Whether `node` shows that it holds nothing that may be called, which a function run on it could call
        (`sorted(names, key=k)`): a text or a number written out, a list of such, a name one plain assignment alone
        gives one and nothing else reads, what an archive lists, or what a listing call gives, where the call is a
        builtin's or an imported module's and the code defines no class whose method it could be."""
        if isinstance(node, (ast.Constant, ast.JoinedStr)):
            return True
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            return all(self._is_data(each, met) for each in node.elts)
        if isinstance(node, ast.Name):
            return node.id in self._given_once and node.id not in met and self._used_once(node.id) \
                and not self._reaches_names and not self._takes_all_names \
                and self._is_data(self._given_once[node.id], met | {node.id})
        if not isinstance(node, ast.Call):
            return False
        if isinstance(node.func, ast.Attribute) and node.func.attr in MEMBER_LISTINGS:
            return True
        root = node.func
        while isinstance(root, ast.Attribute):
            root = root.value
        name = self._dotted(node.func)
        if name is not None and isinstance(root, ast.Name) and self._counts.get(root.id) \
                and not (self._counts[root.id] == 1 and root.id in self._modules):
            return False        # a name the code itself gives (`def range(x)`) says nothing of what it returns
        if name in SAME_ENTRIES | PATH_MAKERS:
            return bool(node.args) and all(self._is_data(each, met) for each in node.args)
        return not self._classes and (name in DATA_LISTING_CALLS
                                      or isinstance(node.func, ast.Attribute) and name is None
                                      and node.func.attr in DATA_LISTING_METHODS)

    def _lambda(self, node: ast.AST) -> ast.Lambda | None:
        """The lambda `node` is, or the one a name stands for that is bound once and given only that."""
        if isinstance(node, ast.Name) and self._counts.get(node.id) == 1:
            given = self._values.get(node.id, [])
            node = given[0] if len(given) == 1 else node
        return node if isinstance(node, ast.Lambda) else None

    def _is_tree(self, node: ast.AST) -> bool:
        """Whether `node` is an XML tree (`ET.ElementTree(root)`, `ET.parse(path)`), or a name one of whose values is."""
        values = self._values.get(node.id, []) if isinstance(node, ast.Name) else [node]
        return any(isinstance(value, ast.Call) and self._dotted(value.func) in TREE_MAKERS for value in values)

    def _only_reads(self, call: ast.Call) -> bool:
        """Whether `call` is known to write no file and run nothing it is handed: a pure function, a pure
        method (`replace` only as a string's or a date's) or an `open` that reads."""
        name = self._dotted(call.func)
        if name is None:
            if not isinstance(call.func, ast.Attribute):
                return False
            method = call.func.attr
            if method == "open":
                return not table_calls.mode_writes(call, self._member_mode_place(call.func.value))
            if method == "replace" and not self._replaces_by_arguments(call):
                return False
            if method == "write" and self._is_tree(call.func.value):
                return False
            if (call.args or call.keywords) and self._transfers_path(call.func):
                return False
            return method in PURE_METHODS or method in GROWS or method.startswith("is_")
        if name in _opens():
            return not table_calls.opens_to_write(name, call)
        return name not in self._functions and _pure(name)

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

    def _asks_anywhere(self, line: ast.List | ast.Tuple) -> bool:
        """Whether `line` asks a word of ASKS_OF_ANY_ENVIRONMENT."""
        return self._held_word(line.elts[2]) in ASKS_OF_ANY_ENVIRONMENT

    def question_lists(self) -> tuple[list[tuple[ast.Call, ast.List | ast.Tuple]], frozenset[str]]:
        """(the call, the list it runs) for each question as written alone, and the variables the hooks of the words
        held to the call are read from."""
        found: list[tuple[ast.Call, ast.List | ast.Tuple]] = []
        reads: set[str] = set()
        for call in self._calls:
            if self._dotted(call.func) not in LIST_RUNNERS or len(call.args) != 1:
                continue
            first = call.args[0]
            if isinstance(first, ast.Name):
                first = self._given_alone(first.id)
            if not isinstance(first, (ast.List, ast.Tuple)) or (read := self._asks_the_hook(first)) is None:
                continue
            anywhere = self._asks_anywhere(first)
            if all(anywhere and keyword.arg == "env" or self._keeps_the_question(keyword) for keyword in call.keywords):
                found.append((call, first))
                if not anywhere:
                    reads |= read
        return found, frozenset(reads)

    def _keeps_the_question(self, keyword: ast.keyword) -> bool:
        """Whether an option of the run leaves its program, its words and what they are read by as the list says."""
        if keyword.arg == "env":
            names = self._handed_names(keyword.value)
            return names is not None and all(map(_words_only, names))
        return keyword.arg in PLAIN_RUN_KEYWORDS - {"cwd"}

    def _handed_names(self, env: ast.expr) -> frozenset[str] | None:
        """The names an `env=` sets over `os.environ`; None where it is not that with names written beside it."""
        if self._dotted(env) == "os.environ":
            return frozenset()
        if not isinstance(env, ast.Dict) or None not in env.keys \
                or any(key is None and self._dotted(value) != "os.environ" for key, value in zip(env.keys, env.values)):
            return None
        names = frozenset(self._held_word(key) for key in env.keys if key is not None)
        return None if "_" in names else names

    def environment_given(self, *, by_its_runs: bool = True) -> frozenset[str] | None:
        """See the module's environment_given."""
        names = self._environment_put
        if names is None or self._replaces_the_run():
            return None
        if not by_its_runs:
            return names
        unheld = [call for call, line in self.question_lists()[0] if self._asks_anywhere(line)]
        for call in self._calls:
            name = self._dotted(call.func) or ""
            if call in unheld or not (RUNS_COMMAND.fullmatch(name) or RUNS_COMMAND_TOO.fullmatch(name)):
                continue
            if name.startswith("os.") and name.endswith(("e", "spawn", "spawnp")):      # handed one by place
                return None
            for keyword in call.keywords:
                if keyword.arg not in (None, "env"):
                    continue
                handed = None if keyword.arg is None else self._handed_names(keyword.value)
                if handed is None:
                    return None
                names |= handed
        return names

    def _replaces_the_run(self) -> bool:
        """Whether any node of the code may replace what a run of it does (_may_replace), or an import brings in what
        replaces one without naming it in the tree: a patch of a dotted name (`unittest.mock`), or every name of a file
        that is none of the standard library's."""
        if any(name.split(".")[0] == "mock" or name.startswith("unittest.mock") for name in self._modules.values()) \
                or any(isinstance(node, ast.Import) and any(alias.name == "unittest.mock" for alias in node.names)
                       or isinstance(node, ast.ImportFrom) and any(alias.name == "*" for alias in node.names)
                       and (node.level or _outside_standard_library(node.module or "")) for node in self._nodes):
            return True
        roots = {id(node.value) for node in self._nodes if isinstance(node, ast.Attribute)}
        return any(self._may_replace(node, id(node) in roots) for node in self._nodes)

    def _may_replace(self, node: ast.AST, is_root: bool) -> bool:
        """Whether `node` may put another run or another path in the place of the one the code spells: it runs or
        reaches what the tree does not show, hands a module of a run on as a value, writes an attribute of one or
        of a class, or reads what such a module hides."""
        if isinstance(node, ast.Name):
            module = self._modules.get(node.id)
            return node.id in ("eval", "exec", "setattr", "globals", "__import__") \
                or module in RUN_MODULES and not is_root or module in GIVES_A_MODULE
        if not isinstance(node, ast.Attribute):
            return False
        name, hidden = self._dotted(node) or "", node.attr.startswith("__")
        if not isinstance(node.ctx, ast.Load):
            return hidden or name.startswith(REPLACED_MODULES)
        return name == "sys.modules" or name in GIVES_A_MODULE or hidden and name.partition(".")[0] in RUN_MODULES

    def _used_once(self, name: str) -> bool:
        """Whether `name` is bound once and read once in the code, so what it holds goes to one place."""
        reads = sum(isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Load)
                    for node in self._nodes)
        return reads == 1 and self._counts.get(name) == 1

    def _asks_the_hook(self, line: ast.List | ast.Tuple) -> frozenset[str] | None:
        """The variables the hook's path is read from, where a command line (a list of words) asks the guard's hook:
        Python, then the hook as the deployment placed it, then a word of ASKS_THE_HOOK. The words
        after that are what is asked about. None for any other command line: one that does more than ask (`child
        add`, no command, a hook that was changed by hand)."""
        if len(line.elts) < 3 or any(isinstance(word, ast.Starred) for word in line.elts[:3]):
            return None
        program, hook, command = line.elts[:3]
        if self._held_word(command) not in ASKS_THE_HOOK or self._dotted(program) != "sys.executable" \
                and not _is_an_interpreter(self._held_word(program)):
            return None
        return self._hook_path(hook)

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

    def _as_written(self, node: ast.AST, seen: set[int], names: list[str]) -> None:
        """Add to `names` each string `node` stands for as it is: a string constant, a path made of one
        string constant (`Path("a")`), such a path with strings joined on by `/`, or what a name is
        given of those.

        The parts are read with a stack of this function's own, so that how long a chain of names or
        of `/` runs does not reach the depth of the program's; each node, and each name's values
        (however often the name is written), are read once. `seen` holds the nodes read and the
        lists of values read whole."""
        stack: list[tuple[Iterator[ast.AST], list[str], str | None, list[str]]] = []
        unread: dict[int, Iterator[ast.AST]] = {}   # a name's values not yet read, shared by its places

        def enter(part: ast.AST, into: list[str]) -> tuple[Iterator[ast.AST], list[str], str | None, list[str]] | None:
            """What follows `part` as the parts to read, where they add to, the string a `/` puts on
            what they gave, and where that goes; None when `part` was read or has no parts."""
            if id(part) in seen:
                return None
            seen.add(id(part))
            if isinstance(part, ast.Constant) and isinstance(part.value, str):
                into.append(part.value)
            elif (isinstance(part, ast.Call) and len(part.args) == 1 and not part.keywords
                  and self._dotted(part.func) in PATH_MAKERS):
                return iter([part.args[0]]), into, None, into
            elif (isinstance(part, ast.BinOp) and isinstance(part.op, ast.Div)
                  and isinstance(part.right, ast.Constant) and isinstance(part.right.value, str)):
                return iter([part.left]), [], part.right.value, into
            elif isinstance(part, ast.Name) and (values := self._values_at(part, part.id)) and id(values) not in seen:
                return read_whole(values), into, None, into
            return None

        def read_whole(values: list[ast.AST]) -> Iterator[ast.AST]:
            yield from unread.setdefault(id(values), iter(values))
            seen.add(id(values))

        if (frame := enter(node, names)) is not None:
            stack.append(frame)
        while stack:
            parts, into, suffix, outer = stack[-1]
            for part in parts:
                if (inner := enter(part, into)) is not None:
                    stack.append(inner)
                    break
            else:
                stack.pop()
                if suffix is not None:
                    outer += [f"{base.rstrip('/')}/{suffix}" for base in into]

    def git_skip(self) -> str | None:
        # each call that runs a command -> what else is handed to it, where lambdas stand between
        handed: dict[ast.Call, list[ast.AST]] = {call: [] for call in self._calls if self._runs_command(call)}
        for found in run_values.runs_by_value(self._tree, self._runs_command):
            handed.setdefault(found.call, []).extend(
                [*found.within, *(value for group in found.bound for _, value in group)])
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
                return found
            if program_wide:
                return program_wide
        return None

    def _runs_command(self, call: ast.Call) -> bool:
        """Whether `call` runs a command, or is made by name and may (`exec`, `getattr(...)(...)`)."""
        name = self._dotted(call.func)
        if name and (RUNS_COMMAND.fullmatch(name) or RUNS_COMMAND_TOO.fullmatch(name) or name in DYNAMIC):
            return True
        return any(isinstance(inner, ast.Call) and self._dotted(inner.func) in DYNAMIC | {"__import__"}
                   for inner in ast.walk(call.func))

    def _environment_settings(self) -> str | None:
        """A variable of GIT_SKIP the code sets for the whole program (`os.environ["GIT_CONFIG_COUNT"] = "1"`,
        `os.putenv`, `os.environ.update(...)` / `setdefault`), or None."""
        for node in self._nodes:
            keys: list[ast.AST] = []
            if isinstance(node, (ast.Assign, ast.AugAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                keys += [t.slice for t in targets
                         if isinstance(t, ast.Subscript) and self._dotted(t.value) == "os.environ"]
            elif isinstance(node, ast.Call):
                name = self._dotted(node.func)
                if name == "os.putenv" and node.args:
                    keys.append(node.args[0])
                elif name in ("os.environ.update", "os.environ.setdefault"):
                    keys += [*node.args[:1], *(ast.Constant(k.arg) for k in node.keywords if k.arg)]
            strings: list[str] = []
            for key in keys:
                self._all_strings(key, set(), strings)
            if found := next((m.group(0) for text in strings if (m := GIT_SKIP.search(text))), None):
                return found
        return None

    def _all_strings(self, node: ast.AST, seen: set[int], strings: list[str]) -> None:
        """Every string constant `node` holds, and those written out in the values its names and the attributes a
        class gives were given (_written_out): a name given a call or a name is not followed, so a large module's
        other constants under the same name stay out."""
        if id(node) in seen:
            return
        seen.add(id(node))
        for inner in ast.walk(node):
            if isinstance(inner, ast.Constant) and isinstance(inner.value, str):
                strings.append(inner.value)
            elif isinstance(inner, (ast.Name, ast.Attribute)):
                values = self._values.get(inner.id, []) if isinstance(inner, ast.Name) else self._given_by_a_class(inner)
                for value in values:
                    for part in _written_out(value):
                        self._all_strings(part, seen, strings)

    def _given_by_a_class(self, node: ast.Attribute) -> list[ast.AST]:
        """What a class of the code gives the attribute `node` reads, in its body or to `self.<name>`; none where it
        reads an imported module's."""
        root = node.value
        while isinstance(root, ast.Attribute):
            root = root.value
        if not self._classes or isinstance(root, ast.Name) and root.id in self._modules:
            return []
        if self._class_gives is None:
            self._class_gives = {}
            for each in walked_of(self._tree, ast.ClassDef):
                for name, value in run_values.class_gives(each):
                    self._class_gives.setdefault(name, []).append(value)
        return [*self._class_gives.get(node.attr, ()), *self._values.get(f"self.{node.attr}", ())]

    def commands_run(self) -> list[str]:
        lines: list[str] = []
        for call in self._calls:
            name = self._dotted(call.func)
            if name and RUNS_COMMAND.fullmatch(name):
                lines += self._lines_run(name, call)
            elif name in _RUNS_A_FILE:
                lines += self._lines_of_a_file(name, call)
        return lines

    def _lines_of_a_file(self, name: str, call: ast.Call) -> list[str]:
        """The command lines of a call that runs a file by its path, or the text it read from one: Python runs it."""
        if not call.args:
            return []
        files = [self._path(call.args[0])] if name == "runpy.run_path" else self._files_read_into(call.args[0])
        return [shlex.join(["python3", file]) for file in files if file]

    def _lines_run(self, name: str, call: ast.Call) -> list[str]:
        """The command lines a call that runs a command (RUNS_COMMAND) runs."""
        env = next((k.value for k in call.keywords if k.arg == "env"), None)
        settings = [f"{self._word(key)}={self._word(value)}" for key, value in
                    zip(env.keys, env.values) if key is not None] if isinstance(env, ast.Dict) else []
        return [" ".join([*map(shlex.quote, settings), words]) for each in self._taken_whole(call)
                if (words := self._command_words(name, each)) is not None]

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

    def _puts(self, name: str | None, call: ast.Call) -> list[tuple[tuple[str, ...], str | None, str | None]]:
        """(the command that does the same, the source, the destination) for what `call` puts under another name."""
        given = {keyword.arg: keyword.value for keyword in call.keywords}
        if name in _COPYING_CALLS:
            ends = [*call.args[:2], *(given[key] for key in ("src", "dst") if key in given)]
            if len(ends) < 2:
                return []
            source, target = self._path(ends[0]), self._path(ends[1])
            if name == "shutil.copytree" and source:
                source = posixpath.join(source, ".")        # what is in the folder, not the folder
            return [(_COPYING_CALLS[name], source, target)]
        if name == "shutil.copyfileobj" and len(call.args) >= 2:
            return [(("cp",), self._opened(call.args[0]), self._opened(call.args[1]))]
        if name is not None or not isinstance(call.func, ast.Attribute):
            return []
        method, receiver = call.func.attr, call.func.value
        if method in _PATH_WRITES and call.args:
            return [(("cp",), source, self._path(receiver)) for source in self._files_read_into(call.args[0])]
        if len(call.args) != 1:     # `text.replace(old, new)` takes two; a path's methods here take one
            return []
        other = call.args[0]
        if method in _FILE_WRITES:
            return [(("cp",), source, self._opened(receiver)) for source in self._files_read_into(other)]
        if method in ("rename", "replace"):
            return [(("mv",), self._path(receiver), self._path(other))]
        if method in ("symlink_to", "hardlink_to"):
            return [(("ln", "-s") if method == "symlink_to" else ("ln",), self._path(other), self._path(receiver))]
        return []

    def _path(self, node: ast.expr) -> str | None:
        """The path `node` stands for, where the code spells it."""
        return self._spelled_folder(node)

    def _opened(self, node: ast.expr) -> str | None:
        """The path of the file `node` is open on: an `open` call or a path's `.open()`, or a name given one."""
        node = self._value(node)
        if not isinstance(node, ast.Call):
            return None
        name = self._dotted(node.func)
        if name in _OPENERS and node.args:
            return self._path(node.args[0])
        if name is None and isinstance(node.func, ast.Attribute) and node.func.attr == "open":
            return self._path(node.func.value)
        return None

    def _given_last(self, name: ast.Name) -> list[ast.AST]:
        """The values `name` may hold where it stands, as far as the order of the text tells: the last one given
        before it, and those before that while each only adds to what was there (`s = s.replace(a, b)`, `s += t`).
        A name used again for another file holds the other file from there on. All its values where none is given
        before it."""
        values = ((key := self._key(name)) and self._values_at(name, key)) or []

        def place(node: ast.AST) -> tuple[int, int]:
            return getattr(node, "lineno", 0), getattr(node, "col_offset", 0)

        before = sorted((value for value in values if place(value) < place(name)), key=place)
        if not before:
            return values
        added = {id(node.value) for node in walked_of(self._tree, ast.AugAssign)}
        given: list[ast.AST] = []
        for value in reversed(before):
            given.append(value)
            if id(value) not in added \
                    and not any(isinstance(part, ast.Name) and part.id == name.id for part in ast.walk(value)):
                break
        return given

    def _files_read_into(self, node: ast.expr) -> list[str]:
        """The files whose content `node` may hold, through the values its names were given (_given_last)."""
        found: list[str | None] = []
        pending, seen = [node], set()
        while pending:
            for part in ast.walk(pending.pop()):
                if isinstance(part, ast.Name) and id(part) not in seen:
                    seen.add(id(part))
                    for value in self._given_last(part):
                        if id(value) not in seen:
                            seen.add(id(value))
                            pending.append(value)
                elif isinstance(part, ast.Call) and isinstance(part.func, ast.Attribute):
                    if part.func.attr in _PATH_READS:
                        found.append(self._path(part.func.value))
                    elif part.func.attr in _FILE_READS:
                        found.append(self._opened(part.func.value))
        return [path for path in dict.fromkeys(found) if path]

    def _taken_whole(self, call: ast.Call) -> list[ast.Call]:
        """`call`, or, where what it runs is all a `*name` takes (`lambda *a: run(list(a))`), such a call for each
        call of that lambda or function, with that call's words."""
        line = call.args[0] if call.args else None
        if isinstance(line, ast.Call) and self._dotted(line.func) in ("list", "tuple") and len(line.args) == 1:
            line = line.args[0]
        if not isinstance(line, ast.Name):
            return [call]
        for node in self._nodes:
            if not (isinstance(node, (ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef)) and node.args.vararg
                    and node.args.vararg.arg == line.id and any(inner is call for inner in ast.walk(node))):
                continue
            names = {name for name, values in self._values.items() if values == [node]} \
                if isinstance(node, ast.Lambda) else {node.name}
            return [ast.Call(func=call.func, args=[ast.List(elts=each.args, ctx=ast.Load()), *call.args[1:]],
                             keywords=call.keywords)
                    for each in self._calls if isinstance(each.func, ast.Name) and each.func.id in names] or [call]
        return [call]

    def _split_string(self, node: ast.AST | None) -> ast.AST | None:
        """The list `"a b".split()` or `shlex.split("a b")` makes of a string the program holds, else `node`."""
        if not isinstance(node, ast.Call) or node.keywords:
            return node
        by_shell = self._dotted(node.func) == "shlex.split" and len(node.args) == 1
        if by_shell:
            text = self._value(node.args[0])
        elif isinstance(node.func, ast.Attribute) and node.func.attr == "split" and not node.args:
            text = self._value(node.func.value)
        else:
            return node
        if not (isinstance(text, ast.Constant) and isinstance(text.value, str)):
            return node
        try:
            words = shlex.split(text.value) if by_shell else text.value.split()
        except ValueError:
            return node
        return ast.List(elts=[ast.Constant(word) for word in words], ctx=ast.Load())

    def _command_words(self, name: str, call: ast.Call) -> str | None:
        """The command line `call` runs, as a shell reads it, or None when it cannot be told."""
        method = name.rsplit(".", 1)[-1]
        args = list(call.args)
        given = next((k.value for k in call.keywords if k.arg == "args"), None)
        if name.startswith("subprocess."):
            line = args[0] if args else given
        elif method.startswith(("exec", "spawn", "posix_spawn")):
            skip = 2 if method.startswith("spawn") else 1
            if method.endswith(("v", "vp", "ve", "vpe")) or method.startswith("posix_spawn"):
                line = args[skip] if len(args) > skip else None
            else:
                line = ast.List(elts=args[skip:], ctx=ast.Load())
        else:
            line = args[0] if args else None
        line = self._split_string(self._value(line))
        if isinstance(line, (ast.List, ast.Tuple)):
            return " ".join(map(shlex.quote, self._list_words(line)))
        if isinstance(line, ast.Constant) and isinstance(line.value, str):
            return line.value
        return self._line_of_this_python(line)

    def _list_words(self, line: ast.List | ast.Tuple) -> list[str]:
        """The words of a command handed as a list, as a shell reads them: the program that is the interpreter the
        code runs under is `python3`, and the code of a shell stands with the words it is handed in place."""
        if not line.elts:
            return []
        words = ["python3" if self._is_this_python(line.elts[0]) else self._word(line.elts[0]),
                 *map(self._word, line.elts[1:])]
        if handed := self._words_handed_to_shell(line):
            words[2] = _with_handed(words[2], handed)
        return words

    def _is_this_python(self, node: ast.expr) -> bool:
        """Whether `node` names the interpreter the code runs under: `sys.executable`, or `shutil.which` of a Python."""
        node = self._value(node)
        if isinstance(node, ast.Call):
            return self._dotted(node.func) == "shutil.which" and len(node.args) == 1 and not node.keywords \
                and PYTHON_PROGRAM.fullmatch(self._word(node.args[0])) is not None
        return self._dotted(node) == "sys.executable"

    def _line_of_this_python(self, line: ast.AST | None) -> str | None:
        """`python3 …` for a command line written as `sys.executable + " …"` or `f"{sys.executable} …"` with the rest
        spelled there; else None."""
        if isinstance(line, ast.JoinedStr) and line.values and isinstance(line.values[0], ast.FormattedValue) \
                and line.values[0].conversion == -1 and line.values[0].format_spec is None:
            program, rest = line.values[0].value, line.values[1:]
        elif isinstance(line, ast.BinOp) and isinstance(line.op, ast.Add):
            program, rest = line.left, [line.right]
        else:
            return None
        spelled = [part.value for part in rest if isinstance(part, ast.Constant) and isinstance(part.value, str)]
        if len(spelled) != len(rest) or not self._is_this_python(program):
            return None
        arguments = "".join(spelled)
        return "python3" + arguments if arguments[:1].isspace() else None

    def _words_handed_to_shell(self, line: ast.List | ast.Tuple) -> list[str]:
        """The words a shell's code is handed as `$1` on (`["bash", "-c", code, name, word, …]`), where the code and
        every word are strings the program holds; else none."""
        if len(line.elts) < 5 or posixpath.basename(self._word(line.elts[0])) not in SHELL_PROGRAMS \
                or not SHELL_CODE_OPTION.fullmatch(self._word(line.elts[1])) or self._word(line.elts[2]) == "_":
            return []
        words = []
        for node in line.elts[4:]:
            value = self._value(node)
            if not isinstance(value, ast.Constant) or not isinstance(value.value, str):
                return []
            words.append(value.value)
        return words

    def _value(self, node: ast.AST | None) -> ast.AST | None:
        """`node`, or the one value a name standing for it was given."""
        seen: set[str] = set()
        while isinstance(node, ast.Name) and node.id not in seen and len(self._values.get(node.id, [])) == 1:
            seen.add(node.id)
            node = self._values[node.id][0]
        return node

    def _is_address(self, node: ast.AST | None) -> bool:
        """Whether `node`, or what a name one plain assignment alone binds was given, is an internet socket's address
        that brings no path: a tuple of a host, a port that is a number, and what follows them."""
        node = self._given_once.get(node.id, node) if isinstance(node, ast.Name) else node
        return isinstance(node, ast.Tuple) and len(node.elts) > 1 \
            and all(self._brings_no_path(part, set()) for part in node.elts) \
            and self._brings_no_path(node.elts[1], set(), number=True)

    def _brings_no_path(self, node: ast.AST, met: set[str], *, number: bool = False) -> bool:
        """Whether a part of an address can hold no path: a number, a text with neither `/` nor `~` (the words the
        command line hands the code are written out as such texts), `int()` of anything, `str()` of these, each also
        by a name one plain assignment alone binds. With `number`, only a number. A value of the environment is not
        one: the code may have written it."""
        if isinstance(node, ast.Name):
            return node.id in self._given_once and node.id not in met \
                and self._brings_no_path(self._given_once[node.id], met | {node.id}, number=number)
        if isinstance(node, ast.Constant):
            return isinstance(node.value, (int, float)) \
                or not number and isinstance(node.value, str) and not {"/", "~"} & set(node.value)
        if not isinstance(node, ast.Call) or node.keywords:
            return False
        called = self._dotted(node.func)
        if called not in ("int", "str") or called in self._functions:
            return False
        return called == "int" or not number and all(self._brings_no_path(each, met) for each in node.args)

    def _word(self, node: ast.AST) -> str:
        """The word `node` stands for when it is a string the code holds, else `_`."""
        node = self._value(node)
        return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else "_"

    def _known_strings(self, node: ast.AST, seen: set[int], names: list[str]) -> None:
        """Add to `names` every string constant `node` is made of, through the values its names were
        given, containers, operators and the calls known to only turn values into others. A call this
        module does not know places what it is handed itself, so its arguments are left out. A value
        put together (`a / "b"`, `os.path.join(a, "b")`) from something the code does not hold
        (`Path(__file__).parent`) is a path under that something: its strings are pieces, not names.

        The parts are read with a stack of its own, so that how deep the code nests, or how long a
        chain of names runs, does not reach the depth of the program's; each node, each value of a name
        (however often the name is written) and each shape of a put-together value (_is_held) is read once.
        `seen` holds the nodes read and the lists of values read whole."""
        stack: list[Iterator[ast.AST]] = []
        unread: dict[int, Iterator[ast.AST]] = {}   # a name's values not yet read, shared by its places
        def enter(part: ast.AST) -> Iterator[ast.AST] | None:
            """The parts `part` is made of that are read next, or None when it has none or was read."""
            if id(part) in seen:
                return None
            seen.add(id(part))
            if isinstance(part, (ast.BinOp, ast.Call)) and not self._is_held(part):
                return None
            if (path := self._joined(part)) is not None:
                names.append(path)
                return None
            if isinstance(part, ast.Constant):
                if isinstance(part.value, str):
                    names.append(part.value)
                return None
            if isinstance(part, ast.Name):
                return given(part)
            if isinstance(part, ast.Call):
                name = self._dotted(part.func)
                if name is None and isinstance(part.func, ast.Attribute) and part.func.attr in PURE_METHODS:
                    if part.args and part.args[0] in self._tested_for:
                        return iter([part.func.value])
                    # what `with_suffix` is handed is the end of a name, never a file of its own
                    return iter([part.func.value]) if part.func.attr == "with_suffix" else handed(part, part.func.value)
                if name is None or name in self._functions or not (name in PATH_MAKERS or _pure(name)):
                    return None
                return handed(part)
            return iter(list(ast.iter_child_nodes(part)))

        def given(name: ast.Name) -> Iterator[ast.AST] | None:
            values = self._values_at(name, name.id)
            if not values or id(values) in seen:
                return None
            return read_whole(values)

        def read_whole(values: list[ast.AST]) -> Iterator[ast.AST]:
            yield from unread.setdefault(id(values), iter(values))
            seen.add(id(values))

        def handed(call: ast.Call, receiver: ast.AST | None = None) -> Iterator[ast.AST]:
            if receiver is not None:
                yield receiver
            yield from (*call.args, *(k.value for k in call.keywords))

        if (parts := enter(node)) is not None:
            stack.append(parts)
        while stack:
            for part in stack[-1]:
                if (inner := enter(part)) is not None:
                    stack.append(inner)
                    break
            else:
                stack.pop()

    def _is_held(self, node: ast.AST) -> bool:
        """_held, asked once for each node and each shape however many targets reach it."""
        if (answer := self._held_nodes.get(node)) is None:
            shape = shape_number(node, self._shape_numbers, self._shapes)
            if (answer := self._held_shapes.get(shape)) is None:
                answer = self._held_shapes[shape] = self._held(node, frozenset())
            self._held_nodes[node] = answer
        return answer

    @functools.cached_property
    def _tested_for(self) -> frozenset[ast.AST]:
        """The first arguments of `startswith` and `endswith` that are a string, or a tuple of strings, written out: the
        value is asked whether it begins or ends so, and no path is made of them. None where the code gives either
        name a meaning of its own: a function, a name of a class's body or an attribute put on a value."""
        put_on = (node.attr for node in walked_of(self._tree, ast.Attribute) if isinstance(node.ctx, ast.Store))
        if not _TESTS.isdisjoint(self._counts) or not _TESTS.isdisjoint(put_on):
            return frozenset()
        found: list[ast.AST] = []
        for call in self._calls:
            if isinstance(call.func, ast.Attribute) and call.func.attr in _TESTS and call.args \
                    and self._dotted(call.func) is None:
                tested = call.args[0]
                words = tested.elts if isinstance(tested, ast.Tuple) else [tested]
                if all(isinstance(word, ast.Constant) and isinstance(word.value, (str, bytes)) for word in words):
                    found.append(tested)
        return frozenset(found)

    @functools.cached_property
    def _code_without_tests(self) -> str:
        """The code with each string of _tested_for written as an empty one, padded to the length it had, so that every
        node stands where the tree says. A string over more than one line stays as it is."""
        words = [word for tested in self._tested_for
                 for word in (tested.elts if isinstance(tested, ast.Tuple) else [tested])
                 if word.lineno == word.end_lineno]
        if not words:
            return self._code
        lines = _lines_of(self._code)
        for word in words:
            line = lines[word.lineno - 1].encode()
            blank = b'""'.ljust(word.end_col_offset - word.col_offset)
            lines[word.lineno - 1] = (line[:word.col_offset] + blank + line[word.end_col_offset:]).decode()
        return "".join(lines)

    def _joined(self, node: ast.AST, *, whole: bool = False) -> str | None:
        """The one path `node` puts together of names and strings where the code leaves no doubt of it
        (`ROOT / "config/x"` with `ROOT = Path.home() / "platform"` is `~/platform/config/x`): each name in it is
        given once, by a plain assignment, and each call only joins or spells a path. What such a path goes through on
        the way (`ROOT`) is then nothing the code writes. None for anything else (a name given twice, a parameter, a
        loop's name, a choice between two values, a value the program takes in), and for a node that puts no name
        together."""
        if not isinstance(node, (ast.BinOp, ast.JoinedStr, ast.Call)):
            return None
        pieces = 0
        named = False

        def text(part: ast.AST) -> str | None:
            nonlocal pieces, named
            pieces += 1
            if pieces > JOINED_PIECES:
                return None
            if isinstance(part, ast.Constant):
                return part.value if isinstance(part.value, str) else None
            if isinstance(part, ast.Name):
                named = True
                given = self._given_once.get(part.id)
                return None if given is None else text(given)
            if isinstance(part, ast.BinOp) and isinstance(part.op, (ast.Add, ast.Div)):
                if (left := text(part.left)) is None or (right := text(part.right)) is None:
                    return None
                return left + right if isinstance(part.op, ast.Add) else posixpath.join(left, right)
            if isinstance(part, ast.JoinedStr):
                return together(part.values, "".join)
            if isinstance(part, ast.FormattedValue):
                return text(part.value) if part.conversion == -1 and part.format_spec is None else None
            if not isinstance(part, ast.Call) or part.keywords:
                return None
            name = self._dotted(part.func)
            if name is None:
                if not isinstance(part.func, ast.Attribute):
                    return None
                if part.func.attr == "joinpath":
                    return together([part.func.value, *part.args], lambda found: posixpath.join(*found))
                return text(part.func.value) if part.func.attr in _SAME_PATH and not part.args else None
            if name in self._functions:      # a function the code defines under the name may give anything
                return None
            if name == "pathlib.Path.home" and not part.args:
                return "~"
            if name in _SPELLING_CALLS and len(part.args) == 1:
                return text(part.args[0])
            if (name in PATH_MAKERS or name == "posixpath.join") and part.args:
                return together(part.args, lambda found: posixpath.join(*found))
            return None

        def together(parts: list[ast.expr], join: Callable[[list[str]], str]) -> str | None:
            found: list[str] = []
            for each in parts:
                if (piece := text(each)) is None:
                    return None
                found.append(piece)
            return join(found)

        path = text(node)
        return path if named or whole else None

    def _folders(self) -> path_values.PathFolders:
        if self._held_in is None:
            self._held_in = path_values.PathFolders(self._tree, self._modules, self._values_in_sight)
        return self._held_in

    @functools.cached_property
    def _handed_on_names(self) -> set[str]:
        """The names of functions and methods the code names other than to call them (`map(wipe, places)`)."""
        return {node.id if isinstance(node, ast.Name) else node.attr
                for node in walked_of(self._tree, ast.Name, ast.Attribute)
                if isinstance(node.ctx, ast.Load) and id(node) not in self._called}

    def _values_in_sight(self, node: ast.expr) -> list[ast.AST] | None:
        """The values of the name or attribute `node` where the code shows them all: none for a parameter of a
        function the code also hands on, which whoever takes it may call with anything."""
        if (key := self._key(node)) is None:
            return None
        function = self._function_at(node)
        if function is not None and function.name in self._handed_on_names \
                and any(isinstance(each, ast.arg) and each.arg == key for each in ast.walk(function.args)):
            return None
        return self._values_at(node, key)

    def _is_listing(self, node: ast.AST, met: frozenset[int] = frozenset()) -> bool:
        """Whether `node` is a list of what is in a folder (`d.glob(p)`, sorted or sliced), so a part of it is still
        paths in the folder, where a part of a path's own text may be a folder above it."""
        if isinstance(node, (ast.Name, ast.Attribute)):
            values = (key := self._key(node)) and self._values_at(node, key)
            return bool(values) and id(values) not in met \
                and all(self._is_listing(value, met | {id(values)}) for value in values)
        if isinstance(node, ast.Subscript):
            return isinstance(node.slice, ast.Slice) and self._is_listing(node.value, met)
        if not isinstance(node, ast.Call):
            return False
        if isinstance(node.func, ast.Attribute) and node.func.attr in _LISTING_METHODS:
            return True
        return self._dotted(node.func) in path_values.SAME_ELEMENTS and bool(node.args) \
            and self._is_listing(node.args[0], met)

    def _stays_in(self, part: ast.AST, beside: bool) -> list[tuple[ast.AST, str | None, bool | None]] | None:
        """What to read for the folder of a target `part` that does not compose whole: the values of a name, each side
        of a choice, what a function of the code returns, or what `part` only goes down from (the left of a `/`, a
        listing of a folder, the same path spelled another way). Each comes with whether the folder holding it is what
        is taken (`p.parent`, `p.with_suffix(s)`), or None for a part put under a folder, which is read as written.
        None for anything else, which may go further up (`p.parent.parent`) and is read as written, with all it names."""
        if isinstance(part, (ast.Name, ast.Attribute)):
            if values := self._values_in_sight(part):
                return [(value, self._key(part), beside) for value in values]
            one_up = isinstance(part, ast.Attribute) and part.attr == "parent"
            return [(part.value, None, True)] if one_up and not beside else None
        if isinstance(part, ast.IfExp):
            # what the condition names is read as written: a string it holds to the value may be the one taken
            return [(part.test, None, None), (part.body, None, beside), (part.orelse, None, beside)]
        if isinstance(part, ast.Subscript):
            return [(part.value, None, beside)] if self._is_listing(part) else None
        if isinstance(part, ast.BinOp):
            # what is put under a folder, and the folder holding that, are both in the folder
            return [(part.left, None, False), (part.right, None, None)] if isinstance(part.op, ast.Div) else None
        if not isinstance(part, ast.Call):
            return None
        name = self._dotted(part.func)
        if name is None and isinstance(part.func, ast.Attribute):
            method, receiver = part.func.attr, part.func.value
            if method == "joinpath":
                return [(receiver, None, False), *((arg, None, None) for arg in part.args)]
            if method in _LISTING_METHODS:
                # A pattern that climbs has a `..` in the code, where no target is read this way at all.
                patterns = [*part.args, *(k.value for k in part.keywords if k.arg == "pattern")]
                if not all(isinstance(each, ast.Constant) and isinstance(each.value, str) for each in patterns):
                    return None
                if beside and method != "iterdir" and any(_may_give_itself(each.value) for each in patterns):
                    return None     # the folder holding what is the folder itself stands above it
                return [(receiver, None, False)]
            if method in _SIBLING_METHODS:
                return None if beside else [(receiver, None, True)]
            return [(receiver, None, beside)] if method in _SAME_PATH and not part.args else None
        if (function := self._function(part.func)) is not None:
            returned = [each.value for each in ast.walk(function) if isinstance(each, ast.Return) and each.value]
            return None if function.decorator_list or not returned else [(each, None, beside) for each in returned]
        if name in _TEMPORARY_MAKERS and (folder := next((k.value for k in part.keywords if k.arg == "dir"), None)):
            # what it makes is in `dir`
            return [(folder, None, False), *((k.value, None, None) for k in part.keywords if k.arg != "dir")]
        if part.args and (name == "posixpath.join" or name in PATH_MAKERS and len(part.args) > 1):
            return [(part.args[0], None, False), *((arg, None, None) for arg in part.args[1:])]
        if len(part.args) == 1 and (name in _SPELLING_CALLS | PATH_MAKERS
                                    or name in path_values.SAME_ELEMENTS and self._is_listing(part.args[0])):
            return [(part.args[0], None, beside)]
        return None

    def _sources(self, node: ast.AST, seen: set[int], parts: list[str], name: str | None = None, *,
                 joined: bool = False, folders: set[str] | None = None) -> None:
        """Add the source of `node`, and of every value its names were given, to `parts`. A value is
        given as `name = value`, so a reader of the parts still sees which name stands for it (`h =
        Path.home()` and `h / "a"`). A function the code defines, handed on without being called, adds
        its whole definition: what it is handed to may read its annotations and defaults or run its body
        (`typing.get_type_hints(f)`). With `joined`, for the targets of calls, a path put together that the code settles
        (_joined) is given as that one path, and what it was put together from is not followed; and a string that is
        only tested for (_tested_for) is left out of the source. With `folders`, `node` is itself what is removed or
        moved away: where it stays in folders the code holds, those folders are given and the names on the way are not,
        so removing what is under `root / "state" / "x"` is not removing `root`, and `folders` gets them.

        The parts are read with a stack of its own, so that how long a chain of names runs does not
        reach the depth of the program's; each node, each value of a name (however often the name is
        written) and each returned value of a function is read once. `seen` holds the nodes read, the
        lists of values read whole, the arguments of a function whose annotations were added and the
        body of one whose returned values were read."""
        # each entry is a node, the name it was given to, and for a target whether the folder holding it is taken
        # (None: the node is read as written)
        stack: list[Iterator[tuple[ast.AST, str | None, bool | None]]] = []
        read_as_target: set[tuple[int, bool]] = set()
        unread: dict[int, Iterator[tuple[ast.AST, str | None]]] = {}   # values not yet read, shared by the places
        lines: list[str] = []                                          # the code's lines, split on the first use

        def source_of(part: ast.AST) -> str | None:
            """`ast.get_source_segment` for the code split into lines once (it splits the whole code at
            each call)."""
            end_line, end_column = getattr(part, "end_lineno", None), getattr(part, "end_col_offset", None)
            if end_line is None or end_column is None:      # a folder the table gives, written nowhere in the code
                return repr(part.value) if isinstance(part, ast.Constant) else None
            if not lines:
                lines.extend(_lines_of(self._code_without_tests if joined else self._code))
            first, last = part.lineno - 1, end_line - 1
            if first == last:
                return lines[first].encode()[part.col_offset:end_column].decode()
            return (lines[first].encode()[part.col_offset:].decode() + "".join(lines[first + 1:last])
                    + lines[last].encode()[:end_column].decode())

        def add(source: str | None, label: str | None) -> None:
            if source:
                parts.append(f"{label} = {source}" if label else source)

        def enter(part: ast.AST, label: str | None, beside: bool | None,
                  ) -> Iterator[tuple[ast.AST, str | None, bool | None]] | None:
            """The parts that follow `part`, or None when `part` was read or is a path the code settles."""
            if id(part) in seen or (id(part), beside) in read_as_target:
                return None
            path = self._joined(part) if joined else None
            if beside is not None and not isinstance(part, ast.Constant):
                read_as_target.add((id(part), beside))
                if path is not None:
                    found = frozenset({path})
                elif (composed := self._folders()).goes_up:
                    return enter(part, label, None)
                else:
                    found = composed.of(part)
                if found is not None:
                    stays = sorted({posixpath.dirname(folder) or folder if beside else folder for folder in found})
                    folders.update(stays)
                    for folder in stays:
                        add(_path_source(folder), label)
                    return iter(())
                if (onward := self._stays_in(part, beside)) is not None:
                    add(source_of(part), label)
                    return iter(onward)
            seen.add(id(part))
            add(source_of(part) if path is None else _path_source(path), label)
            return ((inner, key, None) for inner, key in follow(part)) if path is None else None

        def follow(part: ast.AST) -> Iterator[tuple[ast.AST, str | None]]:
            for inner in ast.walk(part):
                key = self._key(inner) if isinstance(inner, (ast.Name, ast.Attribute)) else None
                if key and (values := self._values_at(inner, key)) and id(values) not in seen:
                    if id(values) not in unread:
                        unread[id(values)] = iter([(value, key) for value in values])
                    yield from unread[id(values)]
                    seen.add(id(values))
                if id(inner) not in self._called and (function := self._function(inner)) is not None:
                    yield function, None
                    if id(function.args) not in seen:
                        seen.add(id(function.args))
                        parts.extend(_string_annotations(function))
                if (isinstance(inner, ast.Call) and (function := self._function(inner.func)) is not None
                        and id(function.body) not in seen):
                    if id(function.body) not in unread:
                        unread[id(function.body)] = iter([(sub.value, None) for sub in ast.walk(function)
                                                          if isinstance(sub, ast.Return) and sub.value is not None])
                    yield from unread[id(function.body)]
                    seen.add(id(function.body))

        if (follows := enter(node, name, None if folders is None else False)) is not None:
            stack.append(follows)
        while stack:
            for part, label, beside in stack[-1]:
                if (follows := enter(part, label, beside)) is not None:
                    stack.append(follows)
                    break
            else:
                stack.pop()


#: The keywords of `ArgumentParser(...)` that change nothing in how the words are taken.
_PARSER_KEYWORDS = frozenset({"prog", "description", "epilog", "usage", "formatter_class", "add_help",
                              "allow_abbrev"})
#: The keywords of `add_argument(...)` the reading of a parser follows (`help` and `metavar` change nothing
#: in how the words are taken; `type` is followed for `str`, which leaves a word as the text it is, and for
#: `pathlib.Path`, which makes a path of it).
_ARGUMENT_KEYWORDS = frozenset({"dest", "nargs", "action", "default", "const", "required", "choices", "type",
                                "help", "metavar"})
_ARGUMENT_ACTIONS = ("store", "store_const", "store_true", "store_false", "append", "count")
#: The methods of a list that only read it: the words stay where they are after them.
_ARGV_READS = frozenset({"index", "count", "copy"})
#: Modules and attributes that reach a value without naming it (every object the interpreter holds, a frame's
#: names, a namespace): through them the code may change `sys.argv` where the reading does not see it.
_REACHES_UNSEEN_MODULES = frozenset({"gc", "ctypes", "inspect"})
_REACHES_UNSEEN_ATTRIBUTES = frozenset({"__dict__", "__globals__", "__builtins__", "f_globals", "f_locals",
                                        "f_back", "modules"})


class _PathWord(typing.NamedTuple):
    """A word an option of `type=pathlib.Path` took out: the path `maker` (the code's own name for the type)
    makes of `word`, which is how argparse hands it to the code."""

    maker: ast.expr
    word: str


class _WordsRefused(Exception):
    """The parser the reading built would have refused the words it was given (argparse exits)."""


def _refuse_words(message: str) -> typing.NoReturn:
    """What a parser the words are tried on does with an error, in place of printing it and exiting."""
    raise _WordsRefused(message)


class _Walked:
    """A tree of code read for its arguments, walked once: its nodes in the order `ast.walk` gives them, the parent
    of each (by `id`), how many bindings each name has and what each import binds."""

    def __init__(self, tree: ast.Module) -> None:
        self.nodes = list(ast.walk(tree))
        self.parents = {id(child): parent for parent in self.nodes for child in ast.iter_child_nodes(parent)}
        self.counts = _binding_counts(self.nodes)
        self.imported = _import_names(self.nodes)


class _Arguments(ast.NodeTransformer):
    """Writes the words a command hands the code out as the strings they stand for: `sys.argv[n]` and
    `sys.argv[a:b]` (also `argv` taken from `sys`), the names a tuple of names takes from them
    (`_, rec, out = sys.argv`), and the options of an `argparse` parser (`args.out`, `vars(args)["out"]`).
    `sys.argv[0]` is the script's name, which is none of the words. What the reading cannot follow
    (a name that takes the rest of the words, a parser built another way or passed on) is left as it is."""

    def __init__(self, words: list[str]) -> None:
        self._argv = ["", *words]
        self._modules: set[str] = set()
        self._names: set[str] = set()
        self._spaces: dict[str, dict[str, ast.expr]] = {}   # a name given parse_args() -> option name -> its word

    def visit_Module(self, node: ast.Module) -> ast.AST:
        walked = _Walked(node)
        for found in walked.nodes:
            if isinstance(found, ast.Import):
                self._modules.update(alias.asname or alias.name for alias in found.names if alias.name == "sys")
            elif isinstance(found, ast.ImportFrom) and found.module == "sys":
                self._names.update(alias.asname or alias.name for alias in found.names if alias.name == "argv")
        if self._words_may_change(walked):
            return node
        self._spaces = self._parsed_options(walked)
        return self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> ast.AST | list[ast.stmt]:
        """`a, b = sys.argv[1:]` as an assignment for each name, with the word at its place. A name that
        takes the rest (`_, *rest = sys.argv`) is given what the whole was given, which no word is told from."""
        target = node.targets[0] if len(node.targets) == 1 else None
        words = self._words_of(node.value)
        if not isinstance(target, (ast.Tuple, ast.List)) or words is None or not all(
                isinstance(element.value if isinstance(element, ast.Starred) else element, ast.Name)
                for element in target.elts):
            return self.generic_visit(node)
        starred = [at for at, element in enumerate(target.elts) if isinstance(element, ast.Starred)]
        before = starred[0] if starred else len(target.elts)
        after = len(target.elts) - before - 1 if starred else 0
        if len(starred) > 1 or (len(words) < before + after if starred else len(words) != before):
            return self.generic_visit(node)
        given: list[tuple[ast.expr, ast.expr]] = [
            *((element, ast.Constant(words[at])) for at, element in enumerate(target.elts[:before])),
            *(((target.elts[before].value, node.value),) if starred else ()),
            *((element, ast.Constant(words[len(words) - after + at]))
              for at, element in enumerate(target.elts[before + 1:]))]
        return [ast.copy_location(ast.Assign(targets=[ast.Name(name.id, ast.Store())], value=value), node)
                for name, value in given]

    def visit_Attribute(self, node: ast.Attribute) -> ast.AST:
        if (isinstance(node.ctx, ast.Load) and isinstance(node.value, ast.Name)
                and node.attr in self._spaces.get(node.value.id, {})):
            return self._spaces[node.value.id][node.attr]
        return self.generic_visit(node)

    def visit_Subscript(self, node: ast.Subscript) -> ast.AST:
        if (named := self._vars_name(node)) is not None:
            return self._spaces[named[0]][named[1]]
        if self._is_argv(node.value):
            index = node.slice
            if isinstance(index, ast.Constant) and isinstance(index.value, int):
                try:
                    return ast.Constant(self._argv[index.value])
                except IndexError:
                    return ast.Constant("")
            if (words := self._words_of(node)) is not None:
                return ast.List([ast.Constant(word) for word in words], ast.Load())
        return self.generic_visit(node)

    def _is_argv(self, node: ast.AST) -> bool:
        if isinstance(node, ast.Name):
            return node.id in self._names
        return (isinstance(node, ast.Attribute) and node.attr == "argv"
                and isinstance(node.value, ast.Name) and node.value.id in self._modules)

    def _words_may_change(self, walked: _Walked) -> bool:
        """Whether the code may change `sys.argv` (or a name it takes from `sys`), so that no word can be told by
        its place: it binds such a name again, uses it any way but to read it (`_only_read`: an assignment to
        it or to a part of it, `del`, `+=`, a method of a list that changes it, handing it on), names `argv`
        another way (`os.sys.argv`, `setattr(sys, "argv", ...)`, `from sys import *`), hands `sys` itself on,
        or reaches values without naming them (`globals()`, `sys.modules`, `__dict__`, `gc`, `inspect`)."""
        parents, counts, imported = walked.parents, walked.counts, walked.imported
        import_counts: dict[str, int] = {}      # a name bound to `sys` or `sys.argv` -> how many imports bind it
        for node in walked.nodes:
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
                taken = [alias.asname or alias.name for alias in node.names if alias.name == "sys"]
            elif isinstance(node, ast.ImportFrom):
                if node.module == "sys" and any(alias.name == "*" for alias in node.names):
                    return True
                modules = [node.module or ""]
                taken = [alias.asname or alias.name for alias in node.names
                         if node.module == "sys" and alias.name == "argv"]
            else:
                continue
            if any(module.split(".")[0] in _REACHES_UNSEEN_MODULES for module in modules):
                return True
            for name in taken:
                import_counts[name] = import_counts.get(name, 0) + 1
        if any(counts.get(name) != import_counts.get(name) for name in self._modules | self._names):
            return True
        for node in walked.nodes:
            parent = parents.get(id(node))
            if self._is_argv(node):
                if not self._only_read(node, parents, counts):
                    return True
            elif isinstance(node, ast.Attribute) and (node.attr == "argv" or node.attr in _REACHES_UNSEEN_ATTRIBUTES):
                return True
            elif isinstance(node, ast.Name) and node.id in self._modules:
                if not (isinstance(parent, ast.Attribute) and parent.value is node and not parent.attr.startswith("_")):
                    return True
            elif isinstance(node, ast.Name) and node.id in DYNAMIC and node.id not in counts:
                handed = parent.args if isinstance(parent, ast.Call) and parent.func is node else []
                if not (node.id == "vars" and len(handed) == 1 and isinstance(handed[0], ast.Name)
                        and handed[0].id not in imported):
                    return True
            elif (isinstance(node, ast.Constant) and isinstance(node.value, str) and "argv" in node.value
                  and not isinstance(parent, ast.Expr)):
                return True
        return False

    def _only_read(self, node: ast.AST, parents: dict[int, ast.AST], counts: dict[str, int]) -> bool:
        """Whether this use of `sys.argv` (or a name taken from it) reads the words and hands on nothing that
        could change them: an index or a slice of it read, a tuple of names it is unpacked into, a loop over it,
        a test of what it holds, a text made of it, a method of a list that only reads (`index`, `count`,
        `copy`), or a builtin known to only read what it is handed (`len`, `sorted`, `print`, `" ".join`)."""
        if not isinstance(getattr(node, "ctx", None), ast.Load):
            return False
        parent = parents.get(id(node))
        if isinstance(parent, ast.Starred):
            node, parent = parent, parents.get(id(parent))
        if isinstance(parent, ast.Subscript):
            return parent.value is node and isinstance(parent.ctx, ast.Load)
        if isinstance(parent, ast.Assign):
            return parent.value is node and all(isinstance(target, (ast.Tuple, ast.List)) for target in parent.targets)
        if isinstance(parent, (ast.For, ast.AsyncFor, ast.comprehension)):
            return parent.iter is node
        if isinstance(parent, (ast.Compare, ast.FormattedValue)):
            return True
        if isinstance(parent, ast.Attribute):
            call = parents.get(id(parent))
            return parent.attr in _ARGV_READS and isinstance(call, ast.Call) and call.func is parent
        if isinstance(parent, ast.Call) and any(argument is node for argument in parent.args):
            function = parent.func
            return (isinstance(function, ast.Name) and function.id in PURE_FUNCTIONS and function.id not in counts) \
                or (isinstance(function, ast.Attribute) and function.attr == "join"
                    and isinstance(function.value, ast.Constant) and isinstance(function.value.value, str))
        return False

    def _words_of(self, node: ast.AST) -> list[str] | None:
        """The words `node` stands for when it is `sys.argv` or a slice of it with literal bounds, else None."""
        if self._is_argv(node):
            return list(self._argv)
        if isinstance(node, ast.Subscript) and self._is_argv(node.value) and isinstance(node.slice, ast.Slice) \
                and (bounds := _slice_of(node.slice)) is not None:
            return self._argv[bounds]
        return None

    def _vars_name(self, node: ast.Subscript) -> tuple[str, str] | None:
        """The name and the option of `vars(name)["option"]` when the reading knows that option's word."""
        call, key = node.value, node.slice
        if (isinstance(node.ctx, ast.Load) and isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                and call.func.id == "vars" and len(call.args) == 1 and not call.keywords
                and isinstance(call.args[0], ast.Name) and isinstance(key, ast.Constant)
                and key.value in self._spaces.get(call.args[0].id, {})):
            return call.args[0].id, key.value
        return None

    def _parsed_options(self, walked: _Walked) -> dict[str, dict[str, ast.expr]]:
        """The word each option of an `argparse` parser takes from the words, by the name of the result of its
        `parse_args()`. The parser must be built the plain way: made once, given its options by `add_argument`
        statements of literal arguments that stand in the same body as the `parse_args()` and are not
        inside a branch, a loop or a `try`, and used for nothing else; the result must be used only for its
        options (`args.out`, `vars(args)["out"]`) and never bound again. The words are tried on a parser
        built from those calls, which is what argparse takes from them (a default, a flag, an
        abbreviation). Empty when any of that is not so, or the parser would refuse the words."""
        parents, counts, imported = walked.parents, walked.counts, walked.imported

        def imports(node: ast.AST) -> str | None:
            """The dotted name of the module's thing `node` reads off an import bound once."""
            if isinstance(node, ast.Name):
                return imported.get(node.id) if counts.get(node.id) == 1 else None
            if isinstance(node, ast.Attribute) and (owner := imports(node.value)) is not None:
                return f"{owner}.{node.attr}"
            return None

        def text_type(node: ast.AST) -> bool:
            """Whether `node` is `str`, the type that leaves a word as the text it is."""
            return isinstance(node, ast.Name) and node.id == "str" and "str" not in counts

        makers = [call for call in walked.nodes
                  if isinstance(call, ast.Call) and imports(call.func) == "argparse.ArgumentParser"]
        if len(makers) != 1:
            return {}
        maker = makers[0]
        made = parents[id(maker)]
        scope = parents[id(made)]
        if not (isinstance(made, ast.Assign) and len(made.targets) == 1 and isinstance(made.targets[0], ast.Name)
                and isinstance(scope, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef))) \
                or maker.args or any(keyword.arg not in _PARSER_KEYWORDS for keyword in maker.keywords):
            return {}
        parser_name = made.targets[0].id
        abbreviations = next((k.value for k in maker.keywords if k.arg == "allow_abbrev"), ast.Constant(True))
        if counts.get(parser_name) != 1 or not (isinstance(abbreviations, ast.Constant)
                                                and isinstance(abbreviations.value, bool)):
            return {}
        additions: list[ast.Call] = []
        parses: list[ast.Call] = []
        for use in (n for n in walked.nodes if isinstance(n, ast.Name) and n.id == parser_name):
            method, call = parents[id(use)], parents.get(id(parents[id(use)]))
            if isinstance(use.ctx, ast.Store):
                if made.targets[0] is not use:
                    return {}
            elif (isinstance(method, ast.Attribute) and method.attr in ("add_argument", "parse_args")
                  and isinstance(call, ast.Call) and call.func is method):
                (additions if method.attr == "add_argument" else parses).append(call)
            else:
                return {}
        if len(parses) != 1 or not additions:
            return {}
        parse = parses[0]
        result = parents[id(parse)]
        if not (isinstance(result, ast.Assign) and len(result.targets) == 1 and isinstance(result.targets[0], ast.Name)
                and parents[id(result)] is scope and counts.get(result.targets[0].id) == 1 and not parse.keywords
                and (not parse.args or (len(parse.args) == 1 and self._words_of(parse.args[0]) == self._argv[1:]))):
            return {}
        position = [(node.lineno, node.col_offset) for node in (made, *(parents[id(add)] for add in additions), result)]
        if position != sorted(position) or any(
                not isinstance(parents[id(add)], ast.Expr) or parents[id(parents[id(add)])] is not scope
                for add in additions):
            return {}
        import argparse   # only code that builds a parser asks for it; the entry guard loads this file on every call
        parser = argparse.ArgumentParser(add_help=False, allow_abbrev=abbreviations.value)
        parser.error = _refuse_words
        for add in additions:
            names = [argument.value for argument in add.args if isinstance(argument, ast.Constant)
                     and isinstance(argument.value, str)]
            keywords: dict[str, object] = {}
            try:
                for keyword in add.keywords:
                    if keyword.arg not in _ARGUMENT_KEYWORDS:
                        return {}
                    if keyword.arg == "type":
                        if imports(keyword.value) == "pathlib.Path":
                            keywords["type"] = functools.partial(_PathWord, keyword.value)
                        elif not text_type(keyword.value):
                            return {}
                    elif keyword.arg not in ("help", "metavar"):
                        keywords[keyword.arg] = ast.literal_eval(keyword.value)
                if len(names) != len(add.args) or keywords.get("action", "store") not in _ARGUMENT_ACTIONS:
                    return {}
                parser.add_argument(*names, **keywords)
            except (LookupError, ValueError, TypeError, AttributeError, SyntaxError, RecursionError,
                    argparse.ArgumentError):
                return {}
        try:
            values = {option: _constant_of(value) for option, value in vars(parser.parse_args(self._argv[1:])).items()}
        except (_WordsRefused, SystemExit, LookupError, ValueError, TypeError, AttributeError):
            return {}
        name = result.targets[0].id
        if any(node is None for node in values.values()):
            return {}

        def only_an_option(use: ast.Name) -> bool:
            """Whether `use` of the result is the binding itself, `name.option` or `vars(name)["option"]`."""
            owner = parents[id(use)]
            if isinstance(use.ctx, ast.Store):
                return result.targets[0] is use
            if isinstance(owner, ast.Attribute):
                return isinstance(owner.ctx, ast.Load) and owner.attr in values
            keyed = parents.get(id(owner))
            return (isinstance(owner, ast.Call) and isinstance(owner.func, ast.Name) and owner.func.id == "vars"
                    and "vars" not in counts and len(owner.args) == 1 and not owner.keywords
                    and isinstance(keyed, ast.Subscript) and keyed.value is owner and isinstance(keyed.ctx, ast.Load)
                    and isinstance(keyed.slice, ast.Constant) and keyed.slice.value in values)

        if not all(only_an_option(use) for use in walked.nodes if isinstance(use, ast.Name) and use.id == name):
            return {}
        return {name: {option: node for option, node in values.items() if node is not None}}


def _slice_of(index: ast.Slice) -> slice | None:
    """The slice a slice of literal integers (or none) stands for, else None."""
    bounds = (index.lower, index.upper, index.step)
    if not all(bound is None or (isinstance(bound, ast.Constant) and isinstance(bound.value, int)) for bound in bounds):
        return None
    try:
        return slice(*(bound.value if bound is not None else None for bound in bounds))
    except ValueError:
        return None


def _constant_of(value: object) -> ast.expr | None:
    """The node that writes a value an option took out (text, a number, a flag, `None`, a path its `type` made of a
    word, a list of those), else None."""
    if isinstance(value, _PathWord):
        return ast.Call(copy.deepcopy(value.maker), [ast.Constant(value.word)], [])
    if value is None or isinstance(value, (str, int, float, bool)):
        return ast.Constant(value)
    if isinstance(value, list):
        items = [_constant_of(part) for part in value]
        return ast.List(items, ast.Load()) if None not in items else None
    return None


def _import_names(nodes: list[ast.AST]) -> dict[str, str]:
    """The dotted name each import binds its name to (`import a.b as c`: `c` is `a.b`; `from a import b`:
    `b` is `a.b`)."""
    names: dict[str, str] = {}
    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                first = alias.name.split(".")[0]
                names[alias.asname or first] = alias.name if alias.asname else first
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                names[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return names


def _outside_standard_library(module: str) -> bool:
    """Whether a module's name is none of the standard library's: a file beside the code or a package."""
    return module.split(".")[0] not in sys.stdlib_module_names


@functools.lru_cache(maxsize=None)
def _canonical(name: str) -> str:
    """The dotted name as the modules it passes through name themselves: each step that lands on a
    module starts the name again at that module's own name (`glob.os.system` is `os.system`,
    `os.path.join` is `posixpath.join`), the name PURE_FUNCTIONS is read by.
    Only LOCAL_MODULES are imported, all of the standard library; a name under none of them is kept.
    A step this Python does not have is unknown (`?.` in front), since the code's Python may have it; a path's
    copy and move, which came with 3.14, are known to every Python."""
    parts = name.split(".")
    owner, _, method = name.rpartition(".")
    if owner in PATH_CLASSES and method in PATH_TRANSFERS:
        return name
    module = None
    for size in range(len(parts), 0, -1):
        prefix = ".".join(parts[:size])
        if _local_module(prefix):
            try:
                module = importlib.import_module(prefix)
                break
            except ImportError:
                continue
    if module is None:
        return name
    value: object = module
    canonical = [module.__name__]
    for part in parts[size:]:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            if (not hasattr(value, part) and isinstance(value, types.ModuleType)
                    and _local_module(value.__name__)):
                try:
                    importlib.import_module(f"{value.__name__}.{part}")
                except ImportError:
                    pass
            if not hasattr(value, part):
                return f"?.{name}"
            value = getattr(value, part)
        canonical = [value.__name__] if isinstance(value, types.ModuleType) else [*canonical, part]
    return ".".join(canonical)


def _plain_text(node: ast.AST) -> bool:
    """Whether the expression is a string as written, or an f-string that calls and binds nothing."""
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str)
    return isinstance(node, ast.JoinedStr) \
        and not any(isinstance(inner, (ast.Call, ast.NamedExpr)) for inner in ast.walk(node))


def _pure(name: str) -> bool:
    """Whether the dotted name is a function or a method of a known value that writes no file."""
    owner, _, method = name.rpartition(".")
    return (name in PURE_FUNCTIONS
            or (owner in MODULE_VALUES and (method in PURE_METHODS or method in GROWS)))


def _held_by_module(name: str) -> bool:
    """Whether the dotted name of a module's thing is a value the code holds: a pure function or a module's data
    (or a part of one, `sys.version_info.major`), but not `sys.argv`, the words the command hands the code."""
    return name != "sys.argv" and (_pure(name) or name in MODULE_VALUES or _part_of_module_value(name))


#: What of `os.environ` only reads it. Its other methods (`update`, `setdefault`, `pop`, `clear`) change the
#: environment the later subprocesses run in (`GIT_CONFIG_GLOBAL`, a `GUARD_*` switch), so they stay calls the guard
#: does not know.
ENVIRON_READS = frozenset({"get", "keys", "items", "values", "copy", "__contains__"})
#: The names of the environment a program's commands inherit, and of the calls that set it past them.
ENVIRONS = frozenset({"os.environ", "os.environb", "posix.environ"})
ENVIRON_SETTERS = frozenset({"os.putenv", "os.unsetenv", "posix.putenv", "posix.unsetenv"})
#: The calls whose run of a list is taken for what the list spells, and the options that leave it so.
LIST_RUNNERS = frozenset({"subprocess.run", "subprocess.check_output", "subprocess.check_call", "subprocess.call",
                          "subprocess.Popen"})
PLAIN_RUN_KEYWORDS = frozenset({"capture_output", "text", "universal_newlines", "encoding", "errors", "check",
                                "stdout", "stderr", "stdin", "input", "timeout", "cwd"})
#: Where an output of a run may go without going to a file.
UNFILED = frozenset({"subprocess.PIPE", "subprocess.DEVNULL", "subprocess.STDOUT"})
#: What a plain code imports (_Reader._plain): modules that hand it no frame, no loader and no memory.
PLAIN_IMPORTS = frozenset({"collections", "datetime", "fnmatch", "glob", "hashlib", "itertools", "json", "os",
                           "os.path", "pathlib", "re", "shutil", "subprocess", "sys", "textwrap", "time"})
#: What a code that shows every call imports (_Reader._shows_every_call): none of these calls a function by its name.
SIGHT_IMPORTS = PLAIN_IMPORTS | {"__future__", "tempfile"}
#: What of `sys` a plain code reads: data and the streams.
SYS_DATA = frozenset({"argv", "executable", "exit", "maxsize", "platform", "prefix", "stderr", "stdin", "stdout",
                      "version", "version_info"})
#: The names a module keeps another under that reaches what a plain code may not (`os.sys`, `shutil.os`).
OTHER_MODULES = frozenset({"builtins", "ctypes", "gc", "importlib", "inspect", "modules", "os", "shutil",
                           "subprocess", "sys"})
PLAIN_DUNDERS = frozenset({"__doc__", "__file__", "__name__"})
#: What moves the code to another folder, where an import then looks.
FOLDER_CHANGERS = frozenset({"chdir", "fchdir"})
#: The attributes that lead to a frame and what it holds (`gen.gi_frame.f_back.f_locals`).
FRAME_FIELD = re.compile(r"(?:f|gi|cr|ag|tb)_\w+")


def _reaches_in(name: str) -> bool:
    """Whether an attribute or a name imported from a module leads to another module or to what a module hides."""
    return name in OTHER_MODULES | FOLDER_CHANGERS or name.startswith("_") and name not in PLAIN_DUNDERS \
        or FRAME_FIELD.fullmatch(name) is not None


def _spelled_list(node: ast.AST | None) -> bool:
    """Whether `node` is a list or tuple written out, with no `*` in it."""
    return isinstance(node, (ast.List, ast.Tuple)) and not any(isinstance(each, ast.Starred) for each in node.elts)


def _written_out(value: ast.AST) -> Iterator[ast.AST]:
    """What of a value is written out: the parts made of BUILT_OF, reached through lists, tuples, sums and
    f-strings, with what a `*` spreads or a sum adds by name. Each node is looked at once, without recursion, so a
    sum of thousands of terms neither takes long nor breaks."""
    waiting = [(value, False)]      # (a node, whether a sum adds it)
    while waiting:
        node, added = waiting.pop()
        if isinstance(node, ast.Starred):
            yield node.value
        elif isinstance(node, (ast.List, ast.Tuple)):
            waiting.extend((each, False) for each in reversed(node.elts))
        elif isinstance(node, ast.JoinedStr):
            waiting.extend((each, False) for each in reversed(node.values))
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            waiting.extend([(node.right, True), (node.left, True)])
        elif added and isinstance(node, ast.Name) or all(isinstance(part, BUILT_OF) for part in ast.walk(node)):
            yield node


def _part_of_module_value(name: str) -> bool:
    """Whether the dotted name is an attribute of one of MODULE_VALUES (`sys.version_info.major`). Those values
    are data and the standard streams, and what they hold is data or one of their pure methods; of `os.environ`,
    only what reads it (ENVIRON_READS)."""
    owner, _, attribute = name.rpartition(".")
    if owner == "os.environ":
        return attribute in ENVIRON_READS
    return owner != "sys.argv" and owner in MODULE_VALUES


def _data_attribute(attribute: str) -> bool:
    """Whether the attribute of a value is data, which handed on is not a method a known call may call: one of
    VALUE_ATTRIBUTES, a field of a stat result (STAT_FIELD) or a dunder that holds text (DATA_DUNDERS)."""
    return attribute in VALUE_ATTRIBUTES or attribute in DATA_DUNDERS or STAT_FIELD.fullmatch(attribute) is not None


def _with_handed(code: str, words: list[str]) -> str:
    """A shell's code with `$1`, `$@` and the like written out from the words it is handed."""
    from calls.arguments import shell_variants   # loaded here: calls reads Python through this module
    from calls.source import Source

    def alone(match: re.Match[str]) -> str:
        number = int(match[1] or match[2])
        return shlex.quote(words[number - 1]) if number <= len(words) else match[0]

    source = Source("bash", ARGUMENT_ALONE.sub(alone, code), tuple(words), None, True)
    return "\n".join(shell_variants(source)[0])


def _plain_commands(code: str) -> list[list[str]]:
    """The commands of shell code that is nothing but commands joined by `;`, `&&`, `||`, `|` and line ends, each as
    its words, a word it was handed written `_`; none when the code holds anything more (NOT_PLAIN_SHELL)."""
    code = ARGUMENT_REFERENCE.sub("_", code)
    if NOT_PLAIN_SHELL.search(code):
        return []
    commands: list[list[str]] = [[]]
    for line in code.split("\n"):
        lexer = shlex.shlex(as_split(line), posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        try:
            for token in lexer:
                if token in (";", "&&", "||", "|"):
                    commands.append([])
                else:
                    commands[-1].append(token)
        except ValueError:
            return []
        commands.append([])
    return [words for words in commands if words]


def _is_an_interpreter(word: str) -> bool:
    """Whether a word that names the program of a command line is an interpreter the command does not bring: a
    name with no `/` (the PATH finds it, as `python3`), a system interpreter by its whole path (SYSTEM_PYTHON), or
    one of the platform's environments, `<root>/envs/<tool>/bin/python`. A word with any other `/` (`./python`,
    `bin/python3`) is a file of the folder the command stands in, which the command may have written."""
    if "/" not in word:
        return PYTHON_PROGRAM.fullmatch(word) is not None
    if SYSTEM_PYTHON.fullmatch(word):
        return True
    try:
        import guard_places
    except ImportError:
        return False
    root = guard_places.platform_root()
    if root is None:
        return False
    prefixes = {str(root), str(root.resolve())}
    return any(re.fullmatch(re.escape(prefix) + r"/envs/(?!\.)[\w.-]+/bin/" + PYTHON_PROGRAM.pattern, word)
               for prefix in prefixes)


def _rebound_names(nodes: list[ast.AST]) -> set[str]:
    """The names something binds other than one `def` or one import: an assignment, a loop, a `with`,
    an `except`, a parameter, `global`, `del`, a pattern, a class, or a second def or import."""
    names: set[str] = set()
    defined: dict[str, int] = {}
    imported: dict[str, set[str]] = {}
    for node in nodes:
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            names.add(node.id)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            names.update(node.names)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            names.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            names.add(node.rest)
        elif isinstance(node, ast.ClassDef):
            names.add(node.name)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defined[node.name] = defined.get(node.name, 0) + 1
        elif isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.name.split(".")[0]
                imported.setdefault(alias.asname or bound, set()).add(alias.name if alias.asname else bound)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                imported.setdefault(alias.asname or alias.name, set()).add(f"{node.module}.{alias.name}")
    names.update(name for name, count in defined.items() if count > 1 or name in imported)
    names.update(name for name, sources in imported.items() if len(sources) > 1)
    return names


def _string_annotations(function: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    """The text of the function's annotations written as strings, which `typing.get_type_hints` and the
    like evaluate as code: a path quoted inside one is a path that code names, not a word of a string."""
    arguments = function.args
    annotations = [a.annotation for a in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs,
                                          *([arguments.vararg] if arguments.vararg else []),
                                          *([arguments.kwarg] if arguments.kwarg else []))]
    return [a.value for a in (*annotations, function.returns)
            if isinstance(a, ast.Constant) and isinstance(a.value, str)]


def _body_nodes(function: ast.FunctionDef | ast.AsyncFunctionDef) -> Iterator[ast.AST]:
    """The nodes of a function's body that read and give names as the function does: a function, class or lambda
    inside it is given as it stands, its body left out."""
    pending: list[ast.AST] = list(function.body)
    while pending:
        node = pending.pop()
        yield node
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            pending.extend(ast.iter_child_nodes(node))


def _held_alone(function: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    """The names a function's body gives values to that nothing outside the body reaches: not a parameter (a
    caller the reading does not follow may hand one anything), not `global` or `nonlocal`, not named by a
    function, class or lambda inside it, and not bound by a comprehension."""
    given: set[str] = set()
    shared = {each.arg for each in ast.walk(function.args) if isinstance(each, ast.arg)}
    for node in _body_nodes(function):
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            given.add(node.id)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            shared.update(node.names)
        elif isinstance(node, ast.comprehension):
            shared.update(each.id for each in ast.walk(node.target) if isinstance(each, ast.Name))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            for inner in ast.walk(node):
                if isinstance(inner, ast.Name):
                    shared.add(inner.id)
                elif isinstance(inner, ast.Nonlocal):
                    shared.update(inner.names)
    return given - shared


def _binding_counts(nodes: list[ast.AST]) -> dict[str, int]:
    """How many bindings each name has: an assignment, a loop, a parameter, `global` (counted twice, since
    it reaches another scope), `del`, an `except`, a pattern, a class, a def or an import."""
    bindings: dict[str, int] = {}

    def bind(name: str) -> None:
        bindings[name] = bindings.get(name, 0) + 1

    for node in nodes:
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            bind(node.id)
        elif isinstance(node, ast.arg):
            bind(node.arg)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            for name in node.names:
                bind(name)
                bind(name)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            bind(node.name)
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            bind(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            bind(node.rest)
        elif isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            bind(node.name)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                bind(alias.asname or alias.name.split(".")[0])
    return bindings


#: The patterns that match every name of a folder (`glob`, `rglob`, the last part of what `glob.glob` is given).
EVERY_NAME = frozenset({"*", "**", ".*", "**/*", "**/.*"})
#: The questions that tell what kind of entry a path is and nothing of which one it is.
KIND_QUESTIONS = frozenset({"is_dir", "is_file", "is_symlink", "exists", "isdir", "isfile", "islink", "lexists"})
#: The most folders `parents[N]` is followed up: no path goes deeper.
MOST_PARENTS = 64


def _is_name(node: ast.AST, name: str) -> bool:
    return isinstance(node, ast.Name) and node.id == name


def _matched_all_of(pattern: str) -> str:
    """The folder every entry of which `pattern` matches (`/a/*`, `/a/**/*`), or "" for one that chooses."""
    folder, last = posixpath.split(pattern)
    if last not in EVERY_NAME:
        return ""
    while posixpath.basename(folder) == "**":
        folder = posixpath.dirname(folder)
    return folder


def _tells_apart(test: ast.AST, names: set[str]) -> bool:
    """Whether `test` asks something of one of `names` that tells one entry from another: more than its kind."""
    of_kind = {id(inner) for node in ast.walk(test)
               if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in KIND_QUESTIONS
               for inner in ast.walk(node)}
    return any(isinstance(node, ast.Name) and node.id in names and id(node) not in of_kind for node in ast.walk(test))


def _chooses(loop: ast.AST, call: ast.Call, names: set[str]) -> bool:
    """Whether `loop` runs `call` for the entries it picks by what `names` hold and not for every one: a condition
    the call stands under, one that skips or leaves the round before it, or the condition of a comprehension."""
    nodes = list(ast.walk(loop))
    held = set(names)
    for node in nodes:
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and node.value is not None \
                and any(isinstance(each, ast.Name) and each.id in held for each in ast.walk(node.value)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            held.update(each.id for target in targets for each in ast.walk(target) if isinstance(each, ast.Name))

    def holds(node: ast.AST) -> bool:
        return any(inner is call for inner in ast.walk(node))

    for node in nodes:
        if isinstance(node, (ast.If, ast.IfExp, ast.While)):
            skips = isinstance(node, ast.If) and node.lineno <= call.lineno \
                and any(isinstance(inner, (ast.Continue, ast.Break, ast.Return)) for inner in ast.walk(node))
            if (skips or holds(node)) and _tells_apart(node.test, held):
                return True
        elif isinstance(node, ast.comprehension):
            if any(_tells_apart(test, held) for test in node.ifs):
                return True
        elif isinstance(node, ast.BoolOp):
            if holds(node.values[-1]) and any(_tells_apart(value, held) for value in node.values[:-1]):
                return True
        elif isinstance(node, ast.Match) and holds(node) and _tells_apart(node.subject, held):
            return True
    return False


def _aliases(nodes: list[ast.AST], bindings: dict[str, int]) -> dict[str, ast.expr]:
    """The names one plain assignment of a name or an attribute binds and nothing else binds
    (`esc = html.escape`): such a name stands for what it is given, wherever it is called. A name any
    other binding also touches (a second assignment, a loop, a parameter, `global`, `del`, a def, an
    import) is not one. `bindings` are the counts of `_binding_counts` of the same nodes."""
    return {node.targets[0].id: node.value for node in nodes
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, (ast.Name, ast.Attribute)) and bindings.get(node.targets[0].id) == 1}


def _given_once(nodes: list[ast.AST], bindings: dict[str, int]) -> dict[str, ast.expr]:
    """The names one plain assignment (`name = value`, annotated or not) binds and nothing else binds, with the value.
    `bindings` are the counts of `_binding_counts` of the same nodes."""
    given: dict[str, ast.expr] = {}
    for node in nodes:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        if len(targets) == 1 and isinstance(targets[0], ast.Name) and bindings.get(targets[0].id) == 1 \
                and node.value is not None:
            given[targets[0].id] = node.value
    return given


def _plain_targets(target: ast.AST) -> set[str] | None:
    """The names a loop's target binds, or None when it also puts a value elsewhere (`for self.x in ...`)."""
    if isinstance(target, ast.Name):
        return {target.id}
    if isinstance(target, ast.Starred):
        return _plain_targets(target.value)
    if not isinstance(target, (ast.Tuple, ast.List)):
        return None
    found: set[str] = set()
    for element in target.elts:
        if (names := _plain_targets(element)) is None:
            return None
        found |= names
    return found


def _self_name(method: ast.FunctionDef | ast.AsyncFunctionDef) -> str | None:
    """What a method calls the value it is called on, or None for one that is called on the class or on nothing."""
    first = [*method.args.posonlyargs, *method.args.args][:1]
    if not first or any(isinstance(each, ast.Name) and each.id in ("staticmethod", "classmethod")
                        for each in method.decorator_list):
        return None
    return first[0].arg


def _given_in(function: ast.AST) -> Iterator[tuple[ast.AST, ast.AST | None]]:
    """Each name, attribute and place a function gives a value, with the value; None for one that is a part of what it
    is given (a loop's name, an unpacking, a `with`)."""
    plain: set[int] = set()
    for node in ast.walk(function):
        targets = node.targets if isinstance(node, ast.Assign) else \
            [node.target] if isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value is not None else []
        for target in targets:
            plain.add(id(target))
            yield target, node.value
        if isinstance(node, ast.AugAssign):
            plain.add(id(node.target))          # what it adds to is judged where it stands
    for node in ast.walk(function):
        if isinstance(getattr(node, "ctx", None), ast.Store) and id(node) not in plain:
            yield node, None


def _is_new(value: ast.AST | None) -> bool:
    """Whether a value is made where it stands, so nothing else of the code holds it: a constant, a list or the like
    written out or built by a comprehension, or an empty call of `list`, `dict` or `set`."""
    return isinstance(value, (ast.Constant, ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp)) \
        or isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id in ("list", "dict", "set") \
        and not value.args and not value.keywords


def _path_source(path: str) -> str:
    """`path` as code spells it. One under the home folder is spelled from `Path.home()`: in a string of code a `~`
    is a name like any other, and the readers of the source take no home folder from it."""
    if path == "~":
        return "Path.home()"
    return f"Path.home() / {path[2:]!r}" if path.startswith("~/") else repr(path)


def _may_give_itself(pattern: str) -> bool:
    """Whether a pattern of `glob` or `rglob` may give the folder it is asked of (`**`, `**/`, an empty one)."""
    parts = [part for part in pattern.split("/") if part not in ("", ".")]
    return not parts or parts[-1] == "**"


def _lines_of(code: str) -> list[str]:
    """The lines of `code` with their ends, split where the tree counts a new line."""
    return re.findall(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+", code)


def _local_module(name: str) -> bool:
    return any(name == m or name.startswith(f"{m}.") for m in LOCAL_MODULES)
