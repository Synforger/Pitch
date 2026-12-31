"""What the program table says a call of Python's code does with the names it is handed, where that is not "it may
write any of them". python.py asks while it reads what code writes: the calls that open a file and write it only in a
writing mode (`[[writes]] opens`), those that only read what they are handed (`[[reads]] only`) and those that open
an archive into a folder (`[[unpacks_into]]`). A call is named by its dotted name, a method by `.name`."""

from __future__ import annotations

import ast
import re
from collections.abc import Callable

from programs import registry

PYTHON = "python"
#: A mode of opening that writes.
WRITING_MODE = re.compile(r"[wax+]")
#: A folder as a path that names something: the guard takes no file from a string with no name in it (`.`, `..`),
#: and this one is read as the folder itself.
FOLDER_ITSELF = "{}/-/.."
#: What keeps a string from being taken as one path.
NOT_ONE_WORD = re.compile(r"""['"`\s]""")


def mode_writes(call: ast.Call, position: int, ends: tuple[str, ...] = ()) -> bool:
    """Whether a call that opens opens for writing: its mode (at `position`, or `mode=`) holds w, a, x or +, before
    the first of `ends`. A mode that is not a literal may be any of them."""
    mode = next((k.value for k in call.keywords if k.arg == "mode"),
                call.args[position] if len(call.args) > position else None)
    if mode is None:
        return False
    if isinstance(mode, ast.Constant) and isinstance(mode.value, str):
        opened = mode.value
        for end in ends:
            opened = opened.partition(end)[0]
        return bool(WRITING_MODE.search(opened))
    return True


def opens_to_write(name: str, call: ast.Call) -> bool:
    """Whether a call of a function the table says opens a file (`name`, its mode second) may open it for writing.
    With `splat_writes`, a call that spreads its arguments (`*args`, `**kwargs`) may: its mode is not in sight."""
    entry = _opening(name)
    if entry.get("splat_writes") and _spread(call):
        return True
    return mode_writes(call, 1, tuple(entry.get("mode_ends", ())))


def opened_targets(name: str, call: ast.Call) -> list[ast.AST]:
    """What a call of a function that opens a file writes: the file it is handed (first, or by the table's
    `keyword`) when it opens for writing, nothing when it reads. With `splat_writes`, a call that spreads its
    arguments may write any of them."""
    if not opens_to_write(name, call):
        return []
    entry = _opening(name)
    if entry.get("splat_writes") and _spread(call):
        return [*call.args, *(k.value for k in call.keywords)]
    keyword = entry.get("keyword", "file")
    return [*call.args[:1], *(k.value for k in call.keywords if k.arg == keyword)]


#: The keywords by which a function that reads a file is handed its path.
READ_PATH_KEYWORDS = ("file", "path", "filename", "filepath_or_buffer", "path_or_buf", "io", "database", "src")


def read_path(name: str | None, call: ast.Call) -> ast.expr | None:
    """The path of the file a call reads, by the table's `reads_file` rows and those that open a file: what a function
    is handed (first, or by READ_PATH_KEYWORDS), what `.read_text` or `.open` is a method of (`name` None). None for
    any other call, and for one that opens only to write."""
    if name is None:
        if not isinstance(call.func, ast.Attribute) \
                or call.func.attr not in registry.methods_with(["reads"], language=PYTHON, reads_file=True) \
                or call.func.attr == "open" and _only_writes(call, 0):
            return None
        return call.func.value
    opens = registry.calls_with(["writes"], language=PYTHON, opens=True)
    if name not in opens | registry.calls_with(["reads"], language=PYTHON, reads_file=True) and not any(
            name.startswith(prefix)
            for prefix in registry.calls_with(["reads"], language=PYTHON, reads_file=True, prefix=True)):
        return None
    if name in opens and _only_writes(call, 1):
        return None
    given = next((k.value for k in call.keywords if k.arg in READ_PATH_KEYWORDS), None)
    return given if given is not None else _argument(call, 0, READ_PATH_KEYWORDS[0])


def _only_writes(call: ast.Call, position: int) -> bool:
    """Whether the mode written at `position` or as `mode=` reads nothing of what is there (`w`, `x`, `a` with no `+`)."""
    mode = _argument(call, position, "mode")
    if not (isinstance(mode, ast.Constant) and isinstance(mode.value, str)):
        return False
    return "w" in mode.value or "x" in mode.value or "a" in mode.value and "+" not in mode.value


def member_mode_place(name: str) -> int:
    """Where `.open` takes its mode on what a call of `name` makes: first, as a path's does, unless the table says
    that object opens its members by name (`member_mode_at`)."""
    return max((entry.get("member_mode_at", 0) for entry in registry.entries(name, "writes", language=PYTHON)),
               default=0)


def only_reads(name: str, call: ast.Call) -> bool:
    """Whether the table says a call of `name` only reads what it is handed: the row of that name, else one of a
    name it begins with (`pandas.read_`). Handed an argument with which it may do more (`writes_with`, by those
    keywords or at the places of `writes_at`), or spread arguments that may hold one, it is not."""
    if registry.row(name, language=PYTHON) is None:
        name = next((prefix for prefix in registry.calls_with(["reads"], language=PYTHON, only=True, prefix=True)
                     if name.startswith(prefix)), name)
    return any(entry.get("only") and not _may_write_too(entry, call)
               for entry in registry.entries(name, "reads", language=PYTHON))


def unpacked_into(name: str, call: ast.Call, spelled: Callable[[ast.expr], str | None]) -> list[ast.AST]:
    """The folder a call that opens an archive puts it into, besides what it is handed: the one it is handed, as far
    as the code spells it (`spelled`), else the current folder (`default`), also when it is handed none. Empty for any
    other call, and for a folder spelled from the root or the home folder, which is read from what it is handed. A
    method read through an attribute of `not_through` (a column's `.str.extract`) opens no archive."""
    receiver = call.func.value if isinstance(call.func, ast.Attribute) else None
    through = receiver.attr if isinstance(receiver, ast.Attribute) else None
    for entry in registry.entries(name, "unpacks_into", language=PYTHON):
        if through in entry.get("not_through", ()):
            continue
        given = _argument(call, entry["argument"], entry["keyword"])
        empty = given is None or isinstance(given, ast.Constant) and not given.value
        folder = None if empty else spelled(given)
        if folder is not None and folder.startswith(("/", "~")):
            return []
        if folder is None or NOT_ONE_WORD.search(folder):
            folder = entry["default"]
        return [ast.Constant(value=FOLDER_ITSELF.format(folder))]
    return []


def _opening(name: str) -> dict:
    return next((entry for entry in registry.entries(name, "writes", language=PYTHON) if entry.get("opens")), {})


def _spread(call: ast.Call) -> bool:
    return any(isinstance(arg, ast.Starred) for arg in call.args) or any(k.arg is None for k in call.keywords)


def _argument(call: ast.Call, position: int, keyword: str) -> ast.expr | None:
    """The argument of a call at `position` or by `keyword`, or None when the code does not show it there."""
    for given in call.keywords:
        if given.arg == keyword:
            return given.value
    if len(call.args) <= position or any(isinstance(arg, ast.Starred) for arg in call.args[:position + 1]):
        return None
    return call.args[position]


def _may_write_too(entry: dict, call: ast.Call) -> bool:
    keywords = entry.get("writes_with", ())
    if not keywords:
        return False
    return _spread(call) or any(given.arg in keywords for given in call.keywords) \
        or any(len(call.args) > place for place in entry.get("writes_at", ()))
