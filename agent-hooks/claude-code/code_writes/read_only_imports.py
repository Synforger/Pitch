"""The calls of imported functions that only read, in the code of the command line's Python call.
code_writes.python asks: what such a call is handed is not written.

It answers with none unless the whole case is plain: the code is the one Python call of a line that can put no
file in place (line_call), the code itself makes no call known to write, hands nothing on that it does not know,
cannot change what a name or an import stands for (import_folders), takes every local module before it does
anything but read, every local module it takes can be read (module_proof), and no class of the code may run
something unseen (class_hands).
"""

from __future__ import annotations

import ast

import text_reads
from calls.line import current
from code_writes import import_folders, line_call, module_proof, python
from syntax_trees import parsed, walked_of


def of(reader: python._Reader) -> frozenset[str]:
    """The dotted names (`module.function`) of the imported functions that only read, among those `reader`'s code
    calls."""
    judged = current()
    # a reading of a module's text is kept for later calls, when the files it imports may have changed
    if judged is None or reader._code in text_reads._digests:
        return frozenset()
    call = line_call.of(judged.command, judged.here)
    if call is None or not _same_code(call.code, reader._tree):
        return frozenset()
    if reader._hands_on_unknown() is not None or _writes(reader) or not _imports_first(reader):
        return frozenset()
    added = import_folders.of(reader, call.file, call.here)
    if added is None:
        return frozenset()
    proof = module_proof.ModuleProof([*call.folders, *added], call.here)
    modules, symbols = module_proof.local_imports(walked_of(reader._tree, ast.Import, ast.ImportFrom))
    if not all(map(proof.load, [*modules.values(), *(source for source, _ in symbols.values())])) \
            or proof.may_run_unseen(reader, modules, symbols):
        return frozenset()
    names = {reader._dotted(node.func) for node in reader._calls}
    taken = {*modules.values(), *(source for source, _ in symbols.values())}
    reading = frozenset(name for name in names - {None}
                        if (parts := name.rpartition("."))[0] in taken and proof.only_reads(parts[0], parts[2]))
    return reading if proof.settled() else frozenset()


def _same_code(code: str, tree: ast.Module) -> bool:
    try:
        return ast.dump(parsed(code)) == ast.dump(tree)
    except (SyntaxError, ValueError, RecursionError):
        return False


def _writes(reader: python._Reader) -> bool:
    """Whether the code makes a call known to write, itself or through what it hands a function to."""
    return any(reader._targets(node, known_writes_only=True)
               or reader._dotted(node.func) in python.BEYOND_THE_CODE_CALLS for node in reader._calls)


def _imports_first(reader: python._Reader) -> bool:
    """Whether every import of a local module stands at the top level, and what runs ahead of the last one only
    reads or adds to `sys.path`: nothing can have changed the files before they are taken."""
    body = reader._tree.body
    local = [node for node in walked_of(reader._tree, ast.Import, ast.ImportFrom)
             if any(module_proof.local_imports([node]))]
    if any(node not in body for node in local):
        return False
    last = max((body.index(node) for node in local), default=0)
    for statement in body[:last]:
        ran: ast.AST = statement
        if isinstance(statement, ast.ClassDef):
            return False
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if statement.decorator_list:
                return False
            ran = statement.args        # its body runs when it is called, its defaults as it is defined
        for node in ast.walk(ran):
            if isinstance(node, ast.Call) and not (
                    reader._only_reads(node) or reader._dotted(node.func) in python.BASE_FOLDERS
                    or reader._dotted(node.func) == "sys.path.remove"
                    or isinstance(node.func, ast.Attribute) and node.func.attr in ("resolve", "expanduser")):
                return False
    return True
