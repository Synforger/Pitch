"""What a piece of code hands to the addresses it calls, as far as the code shows it.

`outgoing.py` asks this of code that sends to a destination no line names. Such code is not judged by its whole
text: a script that names a client in a comment and fetches a page, or writes a page that links to one, sends
neither. What counts is the text, and the files, that reach a call handed an address (`https://...`): its
arguments, followed through assignments, `with`, loops, and the functions the code defines. A client made with an
address (`Client(base_url=...)`) is followed to the calls made on it. A machine named alone, not in an address
(`HTTPSConnection(host)`, `create_connection((host, port))`), counts as one (`machines`), but for this one.

Only the code's text is judged here; no file is read. What cannot be followed is not told: it passes. Code that is
not Python is not parsed: typed in the command and written to call out, it counts as a whole; out of a file, it
does not.
"""

from __future__ import annotations

import ast
import functools
import re
import sys
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
import code_opens  # noqa: E402
from syntax_trees import own_tree, parsed, walked_of  # noqa: E402
from later import later_pattern  # noqa: E402

#: Code that holds none of these calls out by no way known here.
PYTHON_CALLS_OUT = later_pattern(r"\b(?:urllib\w*|urlopen|requests|httpx|aiohttp|http\.client|HTTPS?Connection|httplib2?|"
                              r"websockets?|socket|smtplib|ftplib|playwright|selenium|boto3|slack_sdk|googleapiclient|"
                              r"huggingface_hub|curl|wget)\b")
OTHER_CALLS_OUT = later_pattern(r"\bfetch\s*\(|\baxios\b|\bXMLHttpRequest\b|\bWebSocket\b|\bhttps?\.(?:request|get)\b|"
                             r"Net::HTTP|open-uri|\bLWP\b|file_get_contents|\bcurl(?:_\w+)?\b|\bwget\b")
#: A string that is an address, or a command line that is handed one.
ADDRESS = later_pattern(r"\s*(?:(?:https?|wss?)://|(?:curl|wget)\s.*https?://)", re.IGNORECASE | re.DOTALL)
#: Calls handed the name of a machine as it is, no address: those that make a connection to it, and those handed it
#: in a pair with a port. `connect` also takes a name alone on what one of the first kind made.
TAKE_A_MACHINE = frozenset({"HTTPConnection", "HTTPSConnection", "SMTP", "SMTP_SSL", "LMTP", "FTP", "FTP_TLS"})
TAKE_A_PAIR = frozenset({"create_connection", "connect", "connect_ex"})
#: A string that may name a machine, with or without its port: no path, no blank.
MACHINE = re.compile(r"[\w.:\[\]-]+")
#: Methods that sign the sender in with what they are handed, on a client of one of SIGNS_IN_BY_LOGIN, and the
#: calls whose words past the machine do.
SIGNING_IN = frozenset({"login", "auth"})
SIGNS_IN_BY_LOGIN = ("smtplib.", "ftplib.", "imaplib.", "poplib.")
SIGN_IN_AFTER_THE_MACHINE = frozenset({"ftplib.FTP", "ftplib.FTP_TLS"})
#: Calls that keep an address on this machine: what stands beside it goes nowhere.
KEEPS_HERE = frozenset({
    "print", "write", "writelines", "write_text", "append", "extend", "add", "insert", "setdefault", "update", "format",
    "join", "replace", "startswith", "endswith", "split", "strip", "compile", "sub", "match", "search", "findall",
    "dict", "list", "set", "tuple", "str", "repr", "dump", "dumps", "debug", "info", "warning", "error", "exception",
    "add_argument", "urlparse", "urlsplit", "urljoin", "quote"})
#: Methods that give an address back, changed.
SAME_ADDRESS = frozenset({"format", "strip", "rstrip", "replace"})
#: Methods that put what they are handed into the value they are called on.
FILLS = frozenset({"append", "extend", "add", "insert", "update", "write"})
#: Calls whose value holds what they are handed. Of any other call only the strings written in it count: what it
#: works out of a name is not told.
CARRIES = frozenset({
    "bytes", "bytearray", "str", "dict", "list", "tuple", "set", "sorted", "reversed", "zip", "map", "filter",
    "enumerate", "join", "format", "replace", "dumps", "encode", "quote", "quote_plus", "urlencode", "dedent", "indent",
    "StringIO", "BytesIO", "Request", "FormData", "deepcopy", "copy"})
#: Calls handed the name of a file: the name is not what goes.
NAMES_A_FILE = code_opens.OPENERS | code_opens.PATH_MAKERS | {"os.path.join", "os.path.expanduser"}
#: One word that is a path (`/x`, `~/x`, `./x`, `a/b`): a place on this machine, or a media type.
PATH = later_pattern(r"(?:~|\.{1,2})?/\S*|(?!\S*://)[!-~]*/[!-~]*")
#: How many expressions are followed in one piece of code.
FOLLOWED_AT_MOST = 2000
#: Arguments that hold what a request carries; calls whose second argument does; calls on a client whose first does.
BODY_KEYWORDS = frozenset({"data", "json", "files", "body", "content", "params"})
BODY_SECOND = frozenset({"urlopen", "Request", "post", "put", "patch"})
BODY_FIRST = frozenset({"send", "sendall", "send_json", "send_str", "send_text", "send_bytes", "sendmail",
                        "send_message", "storbinary", "storlines"})


#: A keyword that hands a call what signs the sender in, not what is sent.
SIGNS_IN = later_pattern(r"(?i)auth|cookies|credentials|(?:\w+_)?(?:password|passwd|api_?key|token|secret|access_key|private_key)")


class Handed(NamedTuple):
    text: str       # the strings that reach a call handed an address, one a line
    code: str       # the expressions that do, as code: what they open is what goes


NOTHING = Handed("", "")
Function = ast.FunctionDef | ast.AsyncFunctionDef


def handed(code: str, *, python: bool, typed: bool) -> Handed:
    """What `code` hands to addresses. `typed`: it stands in the command itself, not in a file."""
    if python:
        if not PYTHON_CALLS_OUT.search(code):
            return NOTHING
        try:
            return _Reader(parsed(code)).handed()
        except (SyntaxError, ValueError, RecursionError):
            return Handed(code, code) if typed else NOTHING
    return Handed(code, code) if typed and OTHER_CALLS_OUT.search(code) else NOTHING


def without_sign_in(code: str) -> str:
    """Python `code` with what only signs the sender in taken out, as curl_parts takes it from a curl: a keyword that
    names a credential (`auth=`, `api_key=`), what `login` is handed on a client of a mail or file library and the words
    of `ftplib.FTP(machine, user, password)`, and a credential header, written in a dictionary, set by `h[...] =` or by
    `add_header`. Nothing is taken from a call of a name the code makes its own (a function, a method or a value it
    gives the name to): that may send what it is handed. Code that does not parse is given as it is."""
    try:
        tree = own_tree(code)
    except (SyntaxError, ValueError, RecursionError):
        return code
    names = _Names(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if names.is_own(node.func):
                continue
            name = _last_name(node.func)
            node.keywords = [each for each in node.keywords if not (each.arg and SIGNS_IN.fullmatch(each.arg))]
            if name in SIGNING_IN and names.is_of_a_library_client(node.func) \
                    or name in ("add_header", "putheader") and node.args and _names_a_credential(node.args[0]):
                node.args, node.keywords = [], []
            elif names.origin(node.func) in SIGN_IN_AFTER_THE_MACHINE:
                node.args = node.args[:1]
        elif isinstance(node, ast.Dict):
            rest = [(key, value) for key, value in zip(node.keys, node.values) if not _names_a_credential(key)]
            node.keys, node.values = [key for key, _ in rest], [value for _, value in rest]
        elif isinstance(node, ast.Assign) and any(isinstance(to, ast.Subscript) and _names_a_credential(to.slice)
                                                  for to in node.targets):
            node.value = ast.Constant("")
    return ast.unparse(tree)


class _Names:
    """What the names of one code stand for, as far as telling a call of a library from one of the code's own."""

    def __init__(self, tree: ast.Module) -> None:
        self._imported: dict[str, str] = {}             # a name -> what it was imported as (`ftplib.FTP`)
        self._own: set[str] = set()                     # names of functions, classes and values the code gives
        self._given: dict[str, list[ast.expr]] = {}     # a name -> what `=` and `with` give it
        self._parameters: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for each in node.names:
                    self._imported[each.asname or each.name.partition(".")[0]] = \
                        each.name if each.asname else each.name.partition(".")[0]
            elif isinstance(node, ast.ImportFrom):
                for each in node.names:
                    self._imported[each.asname or each.name] = f"{node.module}.{each.name}"
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                self._own.add(node.name)
            elif isinstance(node, ast.arg):
                self._parameters.add(node.arg)
            elif isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Store):
                self._own.add(_last_name(node))
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
                for target in getattr(node, "targets", None) or [node.target]:
                    self._given.setdefault(code_opens.dotted(target), []).append(node.value)
            elif isinstance(node, ast.withitem) and node.optional_vars is not None:
                self._given.setdefault(code_opens.dotted(node.optional_vars), []).append(node.context_expr)

    def origin(self, function: ast.expr) -> str:
        """What a called name was imported as, written out (`ftplib.FTP`); "" for a name no import gave."""
        head, _, rest = code_opens.dotted(function).partition(".")
        base = self._imported.get(head)
        return f"{base}.{rest}" if base and rest else base or ""

    def is_own(self, function: ast.expr) -> bool:
        """Whether a call is of something the code made: by the name alone, or a method of what is no module."""
        if isinstance(function, ast.Attribute) and self.origin(function.value) and \
                code_opens.dotted(function.value).partition(".")[0] not in self._own:
            return False        # `requests.post`, whatever the code names `post`
        return _last_name(function) in self._own

    def is_of_a_library_client(self, function: ast.expr) -> bool:
        """Whether a method is called on a client made by a library of SIGNS_IN_BY_LOGIN, and nothing else."""
        if not isinstance(function, ast.Attribute):
            return False
        owner = function.value
        name = code_opens.dotted(owner)
        made = [owner] if isinstance(owner, ast.Call) else \
            [] if name in self._parameters else self._given.get(name, [])
        return bool(made) and all(isinstance(each, ast.Call) and self.origin(each.func).startswith(SIGNS_IN_BY_LOGIN)
                                  for each in made)


def _names_a_credential(header: ast.AST | None) -> bool:
    import curl_parts   # of scanners/secrets, on the path of the send judgement that asks this

    return isinstance(header, ast.Constant) and isinstance(header.value, str) \
        and curl_parts.CREDENTIAL.match(f"{header.value}:") is not None


@functools.lru_cache(maxsize=None)
def machines(code: str) -> tuple[str, ...]:
    """The machines the calls of Python `code` are handed by their names alone (`HTTPSConnection("example.org")`),
    this machine left out. An address in a string is not one of them."""
    if not PYTHON_CALLS_OUT.search(code):
        return ()
    try:
        return _Reader(parsed(code)).machines()
    except (SyntaxError, ValueError, RecursionError):
        return ()


@functools.lru_cache(maxsize=None)
def sends_a_body(code: str) -> bool:
    """Whether Python `code` has a call that says both where it sends and what: one handed an address, or made on a
    client that was, that is handed a body too."""
    if not PYTHON_CALLS_OUT.search(code):
        return False
    try:
        return _Reader(parsed(code)).sends_a_body()
    except (SyntaxError, ValueError, RecursionError):
        return False


def _has_body(call: ast.Call) -> bool:
    name = _last_name(call.func)
    return any(each.arg in BODY_KEYWORDS and not (isinstance(each.value, ast.Constant) and each.value.value is None)
               for each in call.keywords) \
        or name in BODY_SECOND and len(call.args) > 1 or name == "request" and len(call.args) > 2 \
        or name in BODY_FIRST and bool(call.args)


class _Value(NamedTuple):
    node: ast.AST
    scope: Function | None      # the function it stands in, None at the top


class _Reader:
    def __init__(self, tree: ast.Module) -> None:
        self._functions: dict[str, list[Function]] = {}
        for function in walked_of(tree, ast.FunctionDef, ast.AsyncFunctionDef):
            self._functions.setdefault(function.name, []).append(function)
        self._calls: list[_Value] = []
        self._outer: dict[Function, Function | None] = {}
        # (the function a name belongs to, the name) -> what it is given; a dotted name (`self.x`) belongs to none
        self._given: dict[tuple[Function | None, str], list[_Value]] = {}
        for function in walked_of(tree, ast.FunctionDef, ast.AsyncFunctionDef):
            every = function.args
            for each in (*every.posonlyargs, *every.args, *every.kwonlyargs):
                self._given[function, each.arg] = []
        pending: list[_Value] = [_Value(tree, None)]
        while pending:
            node, scope = value = pending.pop()
            self._bind(value)
            if isinstance(node, ast.Call):
                self._calls.append(value)
            if isinstance(node, Function):
                self._outer[node] = scope
                scope = node
            pending += [_Value(child, scope) for child in ast.iter_child_nodes(node)]

    def handed(self) -> Handed:
        texts: dict[str, None] = {}
        lines: list[str] = []
        pending: list[tuple[_Value, bool]] = []        # an expression, and whether it only names a file
        for call in self._calls:
            if self._reaches_out(call):
                pending += [(value, False) for value in _arguments(call)]
        followed: set[tuple[str, Function | None, bool]] = set()
        for _ in range(FOLLOWED_AT_MOST):
            if not pending:
                break
            value, names_file = pending.pop()
            lines.append(ast.unparse(value.node))
            for name, is_file in self._strings(value.node, names_file, texts):
                if (name, value.scope, is_file) in followed:
                    continue
                followed.add((name, value.scope, is_file))
                for given in self._values(name, value.scope):
                    lines.append(f"{name} = {ast.unparse(given.node)}")
                    pending.append((given, is_file))
                for function in self._functions.get(name, ()):
                    pending += [(_Value(each.value, function), is_file)
                                for each in walked_of(function, ast.Return, ast.Yield) if each.value is not None]
        return Handed("\n".join(texts), "\n".join(lines))

    def machines(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(name for call in self._calls for name in self._machines(call)))

    def _machines(self, call: _Value) -> list[str]:
        """The machines one call is handed by name, this one left out."""
        node, scope = call
        name = _last_name(node.func)
        if name in TAKE_A_MACHINE:
            given = [*node.args[:1], *(each.value for each in node.keywords if each.arg == "host")]
        elif name in TAKE_A_PAIR:
            first = [*node.args[:1], *(each.value for each in node.keywords if each.arg == "address")]
            held = [each for value in first for each in self._held(_Value(value, scope), set())]
            given = [each.node.elts[0] for each in held if isinstance(each.node, ast.Tuple) and len(each.node.elts) == 2]
            if not given and name != "create_connection" and isinstance(node.func, ast.Attribute) \
                    and self._was_made_for_a_machine(_Value(node.func.value, scope)):
                given = first
        else:
            return []
        texts = [each.node.value.strip() for value in given for each in self._held(_Value(value, scope), set())
                 if isinstance(each.node, ast.Constant) and isinstance(each.node.value, str)]
        if not (named := [text for text in texts if MACHINE.fullmatch(text)]):
            return []
        import local_names      # only here: a call that names no machine does not pay for it
        return [text for text in named if not local_names.reaches_here(_without_port(text))]

    def _held(self, value: _Value, seen: set[tuple[str, Function | None]]) -> list[_Value]:
        """What an expression may be: itself, or what the names it is spelled as are given."""
        node, scope = value
        if isinstance(node, (ast.BoolOp, ast.IfExp)):
            parts = node.values if isinstance(node, ast.BoolOp) else [node.body, node.orelse]
            return [each for part in parts for each in self._held(_Value(part, scope), seen)]
        name = code_opens.dotted(node)
        if not name:
            return [value]
        if (name, scope) in seen:
            return []
        seen.add((name, scope))
        return [each for given in self._values(name, scope) for each in self._held(given, seen)]

    def _was_made_for_a_machine(self, value: _Value) -> bool:
        return any(isinstance(each.node, ast.Call) and _last_name(each.node.func) in TAKE_A_MACHINE
                   for each in self._held(value, set()))

    def sends_a_body(self) -> bool:
        return any(_has_body(call.node) and self._reaches_out(call) for call in self._calls)

    def _values(self, name: str, scope: Function | None) -> list[_Value]:
        """What a name read in `scope` is given: in the innermost function around it that binds the name."""
        if "." in name:
            return self._given.get((None, name), [])
        while (scope, name) not in self._given and scope is not None:
            scope = self._outer.get(scope)
        return self._given.get((scope, name), [])

    def _strings(self, value: ast.AST, names_file: bool, texts: dict[str, None]) -> list[tuple[str, bool]]:
        """Adds the strings of an expression to `texts`, and gives the names to follow from it."""
        names: list[tuple[str, bool]] = []
        pending = [(value, names_file)]
        while pending:
            node, is_file = pending.pop()
            if isinstance(node, ast.Constant):
                text = node.value.decode("utf-8", "replace") if isinstance(node.value, bytes) else node.value
                if isinstance(text, str) and text.strip() and not is_file and not PATH.fullmatch(text):
                    texts[text] = None
                continue
            if dotted := code_opens.dotted(node):
                names.append((dotted, is_file))
                if "." in dotted:       # `d.x` holds what `d` was given too
                    names.append((dotted.split(".", 1)[0], is_file))
                continue
            is_file = is_file or isinstance(node, ast.Call) and code_opens.dotted(node.func) in NAMES_A_FILE
            pending += [(child, is_file) for child in _parts_carried(node, is_file)]
        return names

    def _reaches_out(self, call: _Value) -> bool:
        function = call.node.func
        name = _last_name(function)
        if name in KEEPS_HERE or isinstance(function, ast.Name) and name in self._functions:
            return False        # what a function of the code does with an address is read in its body
        return self._is_handed_address(call) \
            or isinstance(function, ast.Attribute) and self._is_client(_Value(function.value, call.scope))

    def _is_handed_address(self, call: _Value) -> bool:
        if self._machines(call):
            return True
        for value, scope in _arguments(call):
            each = value.elts if isinstance(value, (ast.List, ast.Tuple)) else [value]
            if any(self._is_address(_Value(one, scope), set()) for one in each):
                return True
        return False

    def _is_client(self, value: _Value) -> bool:
        """Whether a value is what a call handed an address gave, such as a client or a connection."""
        values = [value] if isinstance(value.node, ast.Call) else \
            self._values(code_opens.dotted(value.node), value.scope)
        return any(isinstance(each.node, ast.Call) and _last_name(each.node.func) not in KEEPS_HERE
                   and self._is_handed_address(each) for each in values)

    def _is_address(self, value: _Value, seen: set[tuple[str, Function | None]]) -> bool:
        """Whether an expression spells an address from its start."""
        node, scope = value
        if isinstance(node, ast.Constant):
            return isinstance(node.value, str) and ADDRESS.match(node.value) is not None
        starts = node.values[0] if isinstance(node, ast.JoinedStr) and node.values \
            else node.value if isinstance(node, ast.FormattedValue) \
            else node.left if isinstance(node, ast.BinOp) \
            else self._address_of_call(node) if isinstance(node, ast.Call) else None
        if starts is not None:
            return self._is_address(_Value(starts, scope), seen)
        name = code_opens.dotted(node)
        if not name or (name, scope) in seen:
            return False
        seen.add((name, scope))
        return any(self._is_address(each, seen) for each in self._values(name, scope))

    @staticmethod
    def _address_of_call(call: ast.Call) -> ast.expr | None:
        """The address a call gives back changed: `base.format(...)`, `urljoin(base, ...)`."""
        if isinstance(call.func, ast.Attribute) and call.func.attr in SAME_ADDRESS:
            return call.func.value
        return call.args[0] if _last_name(call.func) == "urljoin" and call.args else None

    def _bind(self, value: _Value) -> None:
        node, scope = value
        if isinstance(node, ast.Assign):
            for target in node.targets:
                self._give(target, _Value(node.value, scope), scope)
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)) and node.value is not None:
            self._give(node.target, _Value(node.value, scope), scope)
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            self._give(node.optional_vars, _Value(node.context_expr, scope), scope)
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
            self._give(node.target, _Value(node.iter, scope), scope)
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute) and node.func.attr in ("connect", "connect_ex"):
                self._give(node.func.value, value, scope)       # what is sent on it goes where it was connected
            if isinstance(node.func, ast.Attribute) and node.func.attr in FILLS:
                for each in _arguments(value):
                    self._give(node.func.value, each, scope)
            for function in self._functions.get(_last_name(node.func), ()):
                self._give_parameters(function, value)

    def _give(self, target: ast.AST, value: _Value, scope: Function | None) -> None:
        if isinstance(target, (ast.Tuple, ast.List)):
            for each in target.elts:
                self._give(each, value, scope)
        elif isinstance(target, (ast.Subscript, ast.Starred)):
            self._give(target.value, value, scope)
        elif name := code_opens.dotted(target):
            self._given.setdefault((None if "." in name else scope, name), []).append(value)

    def _give_parameters(self, function: Function, call: _Value) -> None:
        names = [each.arg for each in (*function.args.posonlyargs, *function.args.args)]
        if isinstance(call.node.func, ast.Attribute) and names[:1] in (["self"], ["cls"]):
            names = names[1:]
        given = [*zip(names, call.node.args), *((each.arg, each.value) for each in call.node.keywords)]
        for name, value in given:
            if (function, name) in self._given:
                self._given[function, name].append(_Value(value, call.scope))


def _without_port(machine: str) -> str:
    """`host:port` and `[address]:port` as the host alone; an address with colons of its own as it is."""
    if machine.startswith("["):
        return machine[1:].partition("]")[0]
    return machine.partition(":")[0] if machine.count(":") == 1 else machine


def _arguments(call: _Value) -> list[_Value]:
    return [_Value(each, call.scope) for each in (*call.node.args, *(keyword.value for keyword in call.node.keywords))]


def _parts_carried(node: ast.AST, is_file: bool) -> list[ast.AST]:
    """The parts of an expression whose strings its value holds."""
    if isinstance(node, ast.Subscript):
        return [node.value]
    if isinstance(node, ast.IfExp):
        return [node.body, node.orelse]
    if isinstance(node, ast.Compare):
        return []
    if isinstance(node, ast.comprehension):
        return [node.iter]
    if isinstance(node, ast.Call):
        handed = [*node.args, *(keyword.value for keyword in node.keywords)]
        if not is_file and _last_name(node.func) not in CARRIES:
            handed = [each for each in handed if isinstance(each, (ast.Constant, ast.JoinedStr))]
        return [node.func, *handed]
    return list(ast.iter_child_nodes(node))


def _last_name(node: ast.expr) -> str:
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""
