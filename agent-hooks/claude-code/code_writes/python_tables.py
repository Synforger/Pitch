"""The tables of names the reading of Python code goes by (code_writes.python)."""

from __future__ import annotations

import ast
import re

from programs import registry
from later import later_pattern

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
    # what an XML element answers, beside its `find` and `findall`
    "findtext", "iter", "iterfind",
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
SYSTEM_PYTHON = later_pattern(r"/(?:usr/bin|usr/local/bin|opt/homebrew/bin)/python(?:\d+(?:\.\d+)*)?"
                           r"|/Library/Frameworks/Python\.framework/Versions/\d+(?:\.\d+)*/bin/python(?:\d+(?:\.\d+)*)?")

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
#: Where the deployment links that file, under the home folder.
ENTRY_HOOK_LINK = f"~/.git-hooks/agent-hooks/claude-code/{ENTRY_HOOK}"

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
