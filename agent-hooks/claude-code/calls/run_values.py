"""Which calls of Python code run a command through a value: a runner kept in a name, a dict or an attribute, got by
`getattr`, built into a `partial`, called by a lambda or a def with what that is handed, or handed to a call that
runs it (`map`, `submit`, a thread). Asked beside the
calls that name a runner themselves, by code_git.py (the command lines the code runs) and code_writes/python.py (the
ways to skip the hooks).

What a value may be is read from the whole tree, whatever the order and the scope: every assignment of a name counts,
so a value is taken to hold every runner any of them gives it. Only what such a value would run is added to what is
read; nothing is taken for a run because it cannot be told.
"""

from __future__ import annotations

import ast
import functools
import itertools
import re
from collections.abc import Callable, Hashable, Iterable, Iterator
from typing import NamedTuple

from syntax_trees import walked, walked_of

#: The functions that run a command. A name of `subprocess` beside these (`PIPE`, `CalledProcessError`) is none.
RUNNER = re.compile(r"subprocess\.(?:run|call|check_call|check_output|Popen|getoutput|getstatusoutput)"
                    r"|os\.(?:system|popen|exec\w*|spawn\w*|posix_spawnp?)|pty\.\w*spawn|asyncio\.create_subprocess_\w+")
#: A module `getattr` is asked of -> the runner it is taken to give where the code does not write the name.
GOT_FROM = {"subprocess": "subprocess.run", "os": "os.system", "pty": "pty.spawn",
            "asyncio": "asyncio.create_subprocess_shell"}
#: The methods of a dict or a list that give one of what it holds.
GIVE_ONE = frozenset({"get", "pop", "setdefault"})
#: How many names, containers and calls are followed to reach a runner.
MAX_DEPTH = 8
#: How many runs through a value one code is read for with each runner a call may be handed paired with everything else
#: it is handed: a long file that hands its own functions round has millions of pairs. The most a file of the standard
#: library has is 506. Past it each runner and each word is read once (_EachOnce).
MOST_RUNS = 2000
#: The calls every pair of which is read past that too: those of few pairs, and those that hand on one word, by itself
#: or in a list (the list and its word are two), which makes no more runs than there are runners.
FEW_PAIRS = 16
FEW_WORDS = 2
#: A function the code writes: one whose body may call a runner with what it is handed.
Function = ast.Lambda | ast.FunctionDef | ast.AsyncFunctionDef
#: The forms of code a runner is looked for in, and those what a container holds is.
MAY_BE_A_RUNNER = (ast.Name | ast.Attribute | ast.Subscript | ast.IfExp | ast.BoolOp | ast.NamedExpr | ast.Call
                   | Function)
MAY_HOLD = ast.Name | ast.Attribute | ast.List | ast.Tuple | ast.Set | ast.Dict | ast.Call


class Held(NamedTuple):
    """A runner a value may be, with what a `partial` already handed it, and, where the value is a function of the
    code, the call of its body that runs the command."""

    name: str
    args: tuple[ast.expr, ...] = ()
    keywords: tuple[ast.keyword, ...] = ()
    inside: Inside | None = None


class Inside(NamedTuple):
    """The call of a function's body that hands a runner what the function is handed."""

    function: Function
    parameters: ast.arguments       # those a value of the function is handed: a method's without its `self`
    call: ast.Call
    held: Held


#: A runner a call may be handed, and a word it is handed with it.
Pair = tuple[Held, ast.expr]


class ValueRun(NamedTuple):
    """One way `call` of the code runs a command through a value: the runner, and what it is handed. Where functions
    of the code stand between the two, `bound` is what their parameters hold, one group for each from the outermost
    in, and `within` the calls of their bodies."""

    call: ast.Call
    name: str
    args: list[ast.expr]
    keywords: list[ast.keyword]
    bound: tuple[tuple[tuple[str, ast.expr], ...], ...] = ()
    within: tuple[ast.Call, ...] = ()


def class_gives(node: ast.ClassDef) -> Iterator[tuple[str, ast.expr]]:
    """(name, value) for each name the body of a class gives a value, annotated or not."""
    for item in node.body:
        if isinstance(item, (ast.Assign, ast.AnnAssign)) and item.value is not None:
            for target in item.targets if isinstance(item, ast.Assign) else [item.target]:
                if isinstance(target, ast.Name):
                    yield target.id, item.value


def runs_by_value(tree: ast.Module, read: Callable[[ast.Call], bool]) -> tuple[list[ValueRun], bool]:
    """The runs of `tree` through a value, for each call the reader does not already `read` as a run, and whether
    these are all of them: past MOST_RUNS, a call handed many is read for each runner and each word, not each pair."""
    values = _values_let_go(tree)
    if values is None:
        return [], True
    found = _runs_through(values, read, lambda _, runners, words: itertools.product(runners, words))
    runs = list(itertools.islice(found, MOST_RUNS))
    if next(found, None) is None:
        return runs, True
    return [*runs, *_runs_through(values, read, _EachOnce(tree))], False


def _runs_through(values: _Values, read: Callable[[ast.Call], bool],
                  paired: Callable[[ast.Call, list[Held], list[ast.expr]], Iterable[Pair]]) -> Iterator[ValueRun]:
    """The runs of the code through a value, where `paired` says which runner is read with which word."""
    for call in values.calls:
        yield from () if read(call) else _called(values, call)
        for runners, others in _handed_on(values, call):
            words = [each for other in others for each in (other, *values.elements(other))]
            yield from (_run_of(call, held, [word], []) for held, word in paired(call, runners, words))


class _EachOnce:
    """The pairs that hold each runner and each word of a code once, and every pair of a call that has few. A runner
    read once is not read again with the words of another call that has many."""

    def __init__(self, tree: ast.Module) -> None:
        self._around = {call: function for function in walked_of(tree, ast.FunctionDef, ast.AsyncFunctionDef)
                        for call in _calls_in(function)}
        self._seen: set[Hashable] = set()

    def __call__(self, call: ast.Call, runners: list[Held], words: list[ast.expr]) -> Iterator[Pair]:
        if len(words) <= FEW_WORDS or len(runners) * len(words) <= FEW_PAIRS:
            yield from itertools.product(runners, words)
            return
        first = runners[0]
        for held in runners:
            if self._is_new(held):
                yield held, words[0]
        for word in words:
            # a number or a flag spells no command: what the runner itself writes is read with the runner
            if isinstance(word, ast.Constant) and not isinstance(word.value, str | bytes):
                continue
            name = word.value if isinstance(word, ast.Starred) else word
            # a name holds the same wherever it stands in one function
            if self._is_new((first, word)) and not (isinstance(name, ast.Name) and not self._is_new(
                    (first, type(word), name.id, self._around.get(call)))):
                yield first, word

    def _is_new(self, read: Hashable) -> bool:
        new = read not in self._seen
        self._seen.add(read)
        return new


def reached_by_value(tree: ast.Module, read: Callable[[ast.Call], bool]) -> Iterator[tuple[ast.Call, list[ast.AST]]]:
    """(call, what else of the code reaches the command it runs) for each call of runs_by_value: the calls of the
    functions between and what their parameters hold, put together for a call and not one list for each run."""
    values = _values_let_go(tree)
    if values is None:
        return
    for call in values.calls:
        for run in () if read(call) else _called(values, call):
            yield call, _between(run)
        for runners, others in _handed_on(values, call):
            through = [_run_of(call, held, others[:1], []) for held in runners]
            reached = [node for run in through for node in _between(run)]
            if any(run.within for run in through):
                reached += [words for other in others for words in (other, *values.elements(other))]
            yield call, reached


def _between(run: ValueRun) -> list[ast.AST]:
    return [*run.within, *(value for group in run.bound for _, value in group)]


@functools.lru_cache(maxsize=4)
def _values_let_go(tree: ast.Module) -> _Values | None:
    """What the values of `tree` are, None where none of them can be a runner. Kept: one code is asked of by both
    readers, and by each more than once."""
    modules = _imported(tree)
    return _Values(tree, modules) if _lets_a_runner_go(tree, modules) else None


def _called(values: _Values, call: ast.Call) -> Iterator[ValueRun]:
    """The runs `call` makes as a call of a value."""
    for held in values.held(call.func):
        if not _called_by_its_name(call, held):
            yield _run_of(call, held, call.args, call.keywords)


def _handed_on(values: _Values, call: ast.Call) -> Iterator[tuple[list[Held], list[ast.expr]]]:
    """(the runners it may be, what else `call` is handed) for each value `call` is handed that may be one."""
    if values.dotted(call.func) == "functools.partial":      # it runs nothing until the value it gives is called
        return
    handed = [*call.args, *(keyword.value for keyword in call.keywords)]
    for at, value in enumerate(handed):
        others = [*handed[:at], *handed[at + 1:]]
        if others and (runners := values.held(value)):
            yield runners, others


def _called_by_its_name(call: ast.Call, held: Held) -> bool:
    """Whether `call` is a def or a method called by the name it was written with, which the reader of the calls
    binds itself."""
    if held.inside is None or isinstance(held.inside.function, ast.Lambda):
        return False
    called = call.func.id if isinstance(call.func, ast.Name) \
        else call.func.attr if isinstance(call.func, ast.Attribute) else None
    return called == held.inside.function.name


def _run_of(call: ast.Call, held: Held, args: list[ast.expr], keywords: list[ast.keyword]) -> ValueRun:
    """The run `call` makes of `held` handed `args` and `keywords`, followed through the functions between."""
    args, keywords = [*held.args, *args], [*held.keywords, *keywords]
    bound, within = [], []
    while held.inside is not None:
        _, parameters, inner, held = held.inside
        bound.append(_bound_to(parameters, args, keywords))
        within.append(inner)
        handed, named = _spread(inner, parameters, args, keywords)
        args, keywords = [*held.args, *handed], [*held.keywords, *named]
    return ValueRun(call, held.name, args, keywords, tuple(bound), tuple(within))


def _bound_to(parameters: ast.arguments, args: list[ast.expr],
              keywords: list[ast.keyword]) -> tuple[tuple[str, ast.expr], ...]:
    """What each parameter holds where a function of `parameters` is handed `args` and `keywords`."""
    positional = [each.arg for each in (*parameters.posonlyargs, *parameters.args)]
    bound = dict(zip(reversed(positional), reversed(parameters.defaults)))
    bound.update({each.arg: value for each, value in zip(parameters.kwonlyargs, parameters.kw_defaults)
                  if value is not None})
    bound.update(zip(positional, args))
    if parameters.vararg:
        bound[parameters.vararg.arg] = ast.Tuple(args[len(positional):], ast.Load())
    bound.update({keyword.arg: keyword.value for keyword in keywords if keyword.arg})
    return tuple(bound.items())


def _spread(inner: ast.Call, parameters: ast.arguments, args: list[ast.expr],
            keywords: list[ast.keyword]) -> tuple[list[ast.expr], list[ast.keyword]]:
    """What `inner`, a call in the body of a function of `parameters`, is handed where the function is handed `args`
    and `keywords`: its `*rest` and `**options` replaced by what those took."""
    positional = len(parameters.posonlyargs) + len(parameters.args)
    taken = {each.arg for each in (*parameters.posonlyargs, *parameters.args, *parameters.kwonlyargs)}
    rest = parameters.vararg.arg if parameters.vararg else None
    options = parameters.kwarg.arg if parameters.kwarg else None
    handed, named = [], []
    for each in inner.args:
        spreads = isinstance(each, ast.Starred) and isinstance(each.value, ast.Name) and each.value.id == rest
        handed += args[positional:] if spreads else [each]
    for each in inner.keywords:
        spreads = each.arg is None and isinstance(each.value, ast.Name) and each.value.id == options
        named += [keyword for keyword in keywords if keyword.arg not in taken] if spreads else [each]
    return handed, named


def _calls_in(function: Function) -> Iterator[ast.Call]:
    for part in [function.body] if isinstance(function, ast.Lambda) else function.body:
        yield from (node for node in ast.walk(part) if isinstance(node, ast.Call))


def _own_names(function: Function) -> set[str]:
    """The parameters of `function`, and the names its body gives a value, which may be made of them."""
    parameters = function.args
    names = {each.arg for each in (*parameters.posonlyargs, *parameters.args, *parameters.kwonlyargs,
                                   parameters.vararg, parameters.kwarg) if each}
    if names and not isinstance(function, ast.Lambda):
        names |= {node.id for part in function.body for node in ast.walk(part)
                  if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)}
    return names


def _takes(call: ast.Call, names: set[str]) -> bool:
    """Whether what `call` is handed names any of `names`."""
    return bool(names) and any(isinstance(node, ast.Name) and node.id in names
                               for part in (*call.args, *(keyword.value for keyword in call.keywords))
                               for node in ast.walk(part))


def _without_self(parameters: ast.arguments) -> ast.arguments:
    """`parameters` as a method read off an object is handed them: without the `self` or `cls` ahead."""
    for field in ("posonlyargs", "args"):
        places = getattr(parameters, field)
        if places:
            if places[0].arg not in ("self", "cls"):
                break
            return ast.arguments(**{**dict(ast.iter_fields(parameters)), field: places[1:]})
    return parameters


def _returns(function: Function) -> list[ast.expr]:
    """What a call of `function` may give."""
    if isinstance(function, ast.Lambda):
        return [function.body]
    return [node.value for part in function.body for node in ast.walk(part)
            if isinstance(node, ast.Return) and node.value is not None]


def _imported_name(node: ast.AST, modules: dict[str, str]) -> str:
    """The dotted name a name, or an attribute of one, stands for through the imports alone, "" for neither."""
    if isinstance(node, ast.Name):
        return modules.get(node.id, "")
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return f"{modules.get(node.value.id)}.{node.attr}"
    return ""


def _imported(tree: ast.Module) -> dict[str, str]:
    """Each name an import of `tree` binds, with the dotted name it stands for."""
    names: dict[str, str] = {}
    for node in walked_of(tree, ast.Import, ast.ImportFrom):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names[alias.asname or alias.name.split(".")[0]] = alias.name if alias.asname else alias.name.split(".")[0]
        elif node.module:
            for alias in node.names:
                names[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return names


def _lets_a_runner_go(tree: ast.Module, modules: dict[str, str]) -> bool:
    """Whether the code anywhere takes a runner for a value (`map(subprocess.run, ...)`), or a module that has one
    (`sp = subprocess`, `getattr(subprocess, name)`), or has a function that is a value and hands a runner what it is
    handed: a lambda, or a def or a method whose name is read other than to call it. Where it does none of these, no value can be
    a runner and nothing more is read. Asked of the imports and the names alone, before anything is bound: most code
    does none."""
    if not any(name.split(".")[0] in GOT_FROM for name in modules.values()):
        return False
    called = {id(node.func) for node in walked_of(tree, ast.Call)}
    bases = {id(node.value) for node in walked_of(tree, ast.Attribute)}
    for node in walked_of(tree, ast.Name, ast.Attribute):
        if not isinstance(node.ctx, ast.Load):
            continue
        name = _imported_name(node, modules)
        if isinstance(node, ast.Name) and name in GOT_FROM and id(node) not in bases:
            return True
        if id(node) not in called and RUNNER.fullmatch(name):
            return True
    read = {node.id for node in walked_of(tree, ast.Name) if isinstance(node.ctx, ast.Load) and id(node) not in called}
    read |= {node.attr for node in walked_of(tree, ast.Attribute)
             if isinstance(node.ctx, ast.Load) and id(node) not in called}
    handed_on = [*walked_of(tree, ast.Lambda),
                 *(node for node in walked_of(tree, ast.FunctionDef, ast.AsyncFunctionDef) if node.name in read)]
    return any(RUNNER.fullmatch(_imported_name(call.func, modules)) and _takes(call, _own_names(function))
               for function in handed_on for call in _calls_in(function))


class _Values:
    """What the names, attributes and parameters of one tree are given."""

    def __init__(self, tree: ast.Module, modules: dict[str, str]) -> None:
        nodes = walked(tree)
        self.calls = [node for node in nodes if isinstance(node, ast.Call)]
        self._modules = modules
        self._given: dict[str, list[tuple[str, ast.AST]]] = {}       # a name -> ("is" | "each" | "holds", node)
        self._attributes: dict[str, list[ast.AST]] = {}             # an attribute's name -> what it is given
        self._parameters: dict[str, list[tuple[str, int]]] = {}     # a parameter -> (its function, its place)
        # apart from _given, which says by its count whether a name stands for one module alone
        self._defaults: dict[str, list[ast.expr]] = {}              # a parameter -> its defaults
        self._defs: dict[str, list[ast.FunctionDef | ast.AsyncFunctionDef]] = {}
        self._methods: dict[str, list[ast.FunctionDef | ast.AsyncFunctionDef]] = {}
        self._sites: dict[str, list[ast.Call]] = {}                 # a function's or a method's name -> its calls
        methods = {id(item) for node in nodes if isinstance(node, ast.ClassDef) for item in node.body}
        self._method_ids = methods
        for node in nodes:
            self._bind(node, methods)
        for call in self.calls:
            if isinstance(call.func, (ast.Name, ast.Attribute)):
                name = call.func.id if isinstance(call.func, ast.Name) else call.func.attr
                self._sites.setdefault(name, []).append(call)
        # by what is read and the depth it is read at: what is read from deeper follows less, and is another answer
        self._found: dict[tuple[Hashable, int], list[Held]] = {}
        self._elements: dict[tuple[Hashable, int], list[ast.expr]] = {}
        self._values: dict[tuple[Hashable, int], list[ast.AST]] = {}
        self._handing: dict[int, tuple[ast.arguments, list[ast.Call]]] = {}

    def _bind(self, node: ast.AST, methods: set[int]) -> None:
        if isinstance(node, Function):
            parameters = node.args
            positional = [*parameters.posonlyargs, *parameters.args]
            for parameter, value in (*zip(reversed(positional), reversed(parameters.defaults)),
                                     *zip(parameters.kwonlyargs, parameters.kw_defaults)):
                if value is not None:
                    self._defaults.setdefault(parameter.arg, []).append(value)
        if isinstance(node, ast.Assign):
            for target in node.targets:
                self._give(target, "is", node.value)
                if isinstance(target, ast.Name) and isinstance(node.value, ast.Lambda):     # called by that name
                    for at, parameter in enumerate((*node.value.args.posonlyargs, *node.value.args.args)):
                        self._parameters.setdefault(parameter.arg, []).append((target.id, at))
        elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
            self._give(node.target, "is", node.value)
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
            self._give(node.target, "each", node.iter)
        elif isinstance(node, ast.ClassDef):
            for name, value in class_gives(node):   # `run = subprocess.run` in the body is read as `self.run`
                self._attributes.setdefault(name, []).append(value)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            (self._methods if id(node) in methods else self._defs).setdefault(node.name, []).append(node)
            places = [*node.args.posonlyargs, *node.args.args]
            if id(node) in methods and places and places[0].arg in ("self", "cls"):
                places = places[1:]
            for at, parameter in enumerate(places):
                self._parameters.setdefault(parameter.arg, []).append((node.name, at))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr in ("append", "insert") and isinstance(node.func.value, ast.Name) and node.args:
            self._given.setdefault(node.func.value.id, []).append(("holds", node.args[-1]))

    def _give(self, target: ast.AST, how: str, value: ast.AST) -> None:
        waiting = [(target, how, value)]
        while waiting:
            target, how, value = waiting.pop()
            if isinstance(target, ast.Name):
                self._given.setdefault(target.id, []).append((how, value))
            elif isinstance(target, ast.Attribute):
                self._attributes.setdefault(target.attr, []).append(value)
            elif isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name):
                self._given.setdefault(target.value.id, []).append(("holds", value))
            elif isinstance(target, (ast.Tuple, ast.List)):
                written = value.elts if isinstance(value, (ast.Tuple, ast.List)) \
                    and len(value.elts) == len(target.elts) else [value] * len(target.elts)
                waiting.extend((each, how, part) for each, part in zip(target.elts, written))

    def dotted(self, node: ast.AST) -> str | None:
        """The dotted name `node` stands for, through imports and a name given one module or attribute alone."""
        parts: list[str] = []
        followed: set[str] = set()
        while True:
            while isinstance(node, ast.Attribute):
                parts.append(node.attr)
                node = node.value
            if not isinstance(node, ast.Name):
                return None
            if (root := self._modules.get(node.id)) is None:
                given = self._given.get(node.id, [])
                alias = given[0][1] if len(given) == 1 and given[0][0] == "is" else None
                if node.id not in followed and (isinstance(alias, ast.Attribute)
                                                or isinstance(alias, ast.Name) and alias.id in self._modules):
                    followed.add(node.id)
                    node = alias
                    continue
            return ".".join([root or node.id, *reversed(parts)])

    def _read_as(self, node: ast.AST) -> Hashable:
        """What `node` is read by: a name and an attribute by how they are written, the same wherever they stand (a
        common name of a long file stands in hundreds of places and is given thousands of values), all else itself."""
        if isinstance(node, ast.Name):
            return ast.Name, node.id
        if isinstance(node, ast.Attribute):
            return ast.Attribute, node.attr, self.dotted(node)
        return node

    def held(self, node: ast.AST, depth: int = 0) -> list[Held]:
        """The runners `node` may be. Each step is read one deeper, so a value made of itself comes to an end."""
        if depth > MAX_DEPTH or not isinstance(node, MAY_BE_A_RUNNER):
            return []
        at = self._read_as(node), depth
        if at not in self._found:
            self._found[at] = list(dict.fromkeys(self._held(node, depth + 1)))
        return self._found[at]

    def _held(self, node: ast.AST, depth: int) -> Iterator[Held]:
        if isinstance(node, (ast.Name, ast.Attribute)):
            if RUNNER.fullmatch(name := self.dotted(node) or ""):
                yield Held(name)
                return
            for value in self._values_of(node, depth):
                yield from self.held(value, depth)
        elif isinstance(node, ast.Subscript):
            for value in self.elements(node.value, depth):
                yield from self.held(value, depth)
        elif isinstance(node, (ast.IfExp, ast.BoolOp, ast.NamedExpr)):
            parts = [node.body, node.orelse] if isinstance(node, ast.IfExp) \
                else node.values if isinstance(node, ast.BoolOp) else [node.value]
            for part in parts:
                yield from self.held(part, depth)
        elif isinstance(node, ast.Call):
            yield from self._given_by(node, depth)
        elif isinstance(node, Function):
            yield from self._run_inside(node, depth)

    def _run_inside(self, function: Function, depth: int) -> Iterator[Held]:
        """The runners a function of the code is: those its body hands what it is handed. A call of the body handed
        none of that runs what is written there, which is read where it stands."""
        if id(function) not in self._handing:
            names = _own_names(function)
            self._handing[id(function)] = (
                _without_self(function.args) if id(function) in self._method_ids else function.args,
                [call for call in _calls_in(function) if _takes(call, names)])
        parameters, calls = self._handing[id(function)]
        for call in calls:
            for held in self.held(call.func, depth):
                yield Held(held.name, inside=Inside(function, parameters, call, held))

    def _given_by(self, call: ast.Call, depth: int) -> Iterator[Held]:
        """The runners what `call` gives may be."""
        name = self.dotted(call.func)
        if name == "getattr" and len(call.args) > 1 and (module := self.dotted(call.args[0])) in GOT_FROM:
            written = call.args[1].value if isinstance(call.args[1], ast.Constant) else None
            if not isinstance(written, str):
                yield Held(GOT_FROM[module])
            elif RUNNER.fullmatch(f"{module}.{written}"):
                yield Held(f"{module}.{written}")
        elif name == "functools.partial" and call.args:
            for held in self.held(call.args[0], depth):
                yield held._replace(args=(*held.args, *call.args[1:]), keywords=(*held.keywords, *call.keywords))
        elif isinstance(call.func, ast.Attribute) and call.func.attr in GIVE_ONE:
            for value in self.elements(call.func.value, depth):
                yield from self.held(value, depth)
        elif isinstance(call.func, ast.Name):       # what a function of the code gives back
            for function in self._values_of(call.func, depth):
                if isinstance(function, Function):
                    for value in _returns(function):
                        yield from self.held(value, depth)

    def elements(self, node: ast.AST, depth: int = 0) -> list[ast.expr]:
        """What a container `node` is written to hold."""
        if depth > MAX_DEPTH or not isinstance(node, MAY_HOLD):
            return []
        at = self._read_as(node), depth
        if at not in self._elements:
            self._elements[at] = self._each_once(self._written_in(node, depth + 1))
        return self._elements[at]

    def _each_once(self, nodes: Iterator[ast.AST]) -> list[ast.AST]:
        """`nodes` without those that say the same as one before them. An attribute of what has no name
        (`f().path`, `g().path`) holds the same runners as another so called, and is still another word."""
        once: dict[Hashable, ast.AST] = {}
        for node in nodes:
            unnamed = isinstance(node, ast.Attribute) and self.dotted(node) is None
            once.setdefault(node if unnamed else self._read_as(node), node)
        return list(once.values())

    def _written_in(self, node: ast.AST, depth: int) -> Iterator[ast.expr]:
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            yield from node.elts
        elif isinstance(node, ast.Dict):
            yield from node.values
        elif isinstance(node, ast.Call) and self.dotted(node.func) == "dict":
            yield from (*node.args, *(keyword.value for keyword in node.keywords))
        elif isinstance(node, (ast.Name, ast.Attribute)):
            if isinstance(node, ast.Name):
                yield from (value for how, value in self._given.get(node.id, []) if how == "holds")
            for value in self._values_of(node, depth):
                yield from self.elements(value, depth)

    def _values_of(self, node: ast.Name | ast.Attribute, depth: int) -> list[ast.AST]:
        """What a name or an attribute is given: assigned, taken by a loop, or handed to a parameter of the name."""
        at = self._read_as(node), depth
        if at not in self._values:
            self._values[at] = self._each_once(self._given_to(node, depth))
        return self._values[at]

    def _given_to(self, node: ast.Name | ast.Attribute, depth: int) -> Iterator[ast.AST]:
        if isinstance(node, ast.Attribute):
            yield from self._attributes.get(node.attr, [])
            if not (self.dotted(node) or "").startswith(tuple(f"{module}." for module in self._modules.values())):
                yield from self._methods.get(node.attr, [])
            return
        for how, value in self._given.get(node.id, []):
            if how == "is":
                yield value
            elif how == "each":
                yield from self.elements(value, depth)
        yield from self._defs.get(node.id, [])
        yield from self._defaults.get(node.id, [])
        for function, place in self._parameters.get(node.id, []):
            for site in self._sites.get(function, []):
                if place < len(site.args):
                    yield site.args[place]
                yield from (keyword.value for keyword in site.keywords if keyword.arg == node.id)
