"""The words a file of Python is handed, written into its code as it takes them (code_writes.python)."""

from __future__ import annotations

import ast
import functools
import typing

from syntax_trees import walked
from code_writes.python_tables import DYNAMIC, PURE_FUNCTIONS
from code_writes.python_tree import _PathWord, _binding_counts, _constant_of, _import_names, _slice_of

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

#: The builtins that reach an attribute of the object they are handed, which reaches `sys.argv` only where `sys`,
#: its words or the name "argv" is handed to them, and each of those counts by itself.
_ATTRIBUTE_CALLS = frozenset({"getattr", "setattr", "delattr"})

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

    def __init__(self, words: list[str], *, running: bool = False, shifted: bool = False, looking: bool = False,
                 ungiven: str = "") -> None:
        """`running`: for which file the code runs, each word is written where it stands even where the code may
        change the words later (`exec`, `del sys.argv[0]`). `shifted`: as after such a `del`, the words from 0 on.
        `looking`: for where to look after the call, so a module the code registers by its name
        (`sys.modules[name] = module`) and an attribute it reaches on an object (`getattr`, `setattr`) change no
        word. `ungiven`: the string written for a word the command does not hand; with it, `sys.argv[0]`, which is
        no word of the command, is left as the code has it."""
        self._argv = list(words) if shifted else ["", *words]
        self._running = running
        self._looking = looking
        self._ungiven = ungiven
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
        if not self._running and self._words_may_change(walked):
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
        if self._is_argv(node.value) and isinstance(node.ctx, ast.Load):
            index = node.slice
            if isinstance(index, ast.Constant) and isinstance(index.value, int):
                if index.value == 0 and self._ungiven:
                    return node
                try:
                    return ast.Constant(self._argv[index.value])
                except IndexError:
                    return ast.Constant(self._ungiven)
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
                if not (self._looking and self._registers_a_module(node, parent, parents)):
                    return True
            elif isinstance(node, ast.Name) and node.id in self._modules:
                if not (isinstance(parent, ast.Attribute) and parent.value is node and not parent.attr.startswith("_")):
                    return True
            elif isinstance(node, ast.Name) and node.id in DYNAMIC and node.id not in counts \
                    and not (self._looking and node.id in _ATTRIBUTE_CALLS):
                handed = parent.args if isinstance(parent, ast.Call) and parent.func is node else []
                if not (node.id == "vars" and len(handed) == 1 and isinstance(handed[0], ast.Name)
                        and handed[0].id not in imported):
                    return True
            elif (isinstance(node, ast.Constant) and isinstance(node.value, str) and "argv" in node.value
                  and not isinstance(parent, ast.Expr)):
                return True
        return False

    def _registers_a_module(self, node: ast.Attribute, parent: ast.AST | None, parents: dict[int, ast.AST]) -> bool:
        """Whether `node` is the `sys.modules` of `sys.modules[name] = module`."""
        return (node.attr == "modules" and isinstance(node.value, ast.Name) and node.value.id in self._modules
                and isinstance(parent, ast.Subscript) and parent.value is node and isinstance(parent.ctx, ast.Store))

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
