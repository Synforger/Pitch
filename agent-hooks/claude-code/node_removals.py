"""The paths the removing and moving calls of Node code take away, where a call writes its path out from the home
folder (`fs.rmSync(os.homedir())`, `rm(path.join(process.env.HOME, ".claude"), ...)`). Called by area-guard.py for
code handed to node, deno or bun. Node code is not parsed: only a path written out whole is read, and one with a name
or a call of the code in it is left unread, so that `path.join(os.homedir(), name)` is not taken for the home."""

from __future__ import annotations

import posixpath
import re
from pathlib import Path
from later import later_pattern

#: The programs that run Node code.
RUNNERS = frozenset({"node", "nodejs", "bun", "deno"})

_CALL = later_pattern(r"(?<![\w$])(?:rmSync|rm|rmdirSync|rmdir|renameSync|rename|rimrafSync|rimraf)\s*\(\s*")
#: The home folder as Node code says it, the module required in place included (`require('os').homedir()`).
_HOME = later_pattern(r"""(?:(?:\brequire\(\s*['"](?:node:)?os['"]\s*\)\.|\bos\.)?\bhomedir\(\s*\)"""
                   r"""|\bprocess\.env\.HOME\b|\bprocess\.env\[\s*['"]HOME['"]\s*\])""")
_JOIN = re.compile(r"(?:\bpath\.(?:posix\.)?)?\b(?P<name>join|resolve)\(\s*")
_DIRNAME = re.compile(r"(?:\bpath\.(?:posix\.)?)?\bdirname\(\s*")
_LITERAL = r"""(?:'(?P<single>[^'\\]*)'|"(?P<double>[^"\\]*)"|`(?P<template>[^`\\$]*)`)"""
_NEXT_PART = re.compile(r"\s*,\s*" + _LITERAL)
_ADDED = later_pattern(r"\s*\+\s*" + _LITERAL)
_FILLED = later_pattern(r"`\$\{\s*(?:" + _HOME.pattern + r")\s*\}(?P<rest>[^`\\$]*)`")
_CLOSE = re.compile(r"\s*,?\s*\)")
_ARGUMENT_END = re.compile(r"\s*[,)]")
#: Code that moves its home (a test in a throwaway one) no longer says the real one by these names.
_HOME_MOVED = re.compile(r"""process\.env(?:\.HOME\b|\[\s*['"]HOME['"]\s*\])\s*=(?!=)""")


def taken_away_paths(code: str) -> list[str]:
    """The paths the removing and moving calls of `code` take away, of those written out from the home folder."""
    if _HOME_MOVED.search(code):
        return []
    found: list[str] = []
    for call in _CALL.finditer(code):
        read = _written_path(code, call.end())
        if read is not None and _ARGUMENT_END.match(code, read[1]):
            found.append(read[0])
    return list(dict.fromkeys(found))


def _literal(match: re.Match[str]) -> str:
    return next(part for part in match.group("single", "double", "template") if part is not None)


def _written_path(code: str, at: int) -> tuple[str, int] | None:
    """(the path the expression at `at` of `code` writes out, where it ends), or None."""
    read: tuple[str, int] | None = None
    if home := _HOME.match(code, at):
        read = str(Path.home()), home.end()
    elif filled := _FILLED.match(code, at):
        read = posixpath.normpath(str(Path.home()) + filled.group("rest")), filled.end()
    elif call := (_JOIN.match(code, at) or _DIRNAME.match(code, at)):
        inner = _written_path(code, call.end())
        if inner is None:
            return None
        path, end = inner
        if call.re is _DIRNAME:
            path = posixpath.dirname(path)
        while part := (call.re is _JOIN and _NEXT_PART.match(code, end)):
            # `join` puts an absolute part under what stands before it; `resolve` starts over from it
            added = _literal(part)
            path = posixpath.normpath(posixpath.join(path, added if call["name"] == "resolve" else added.lstrip("/")))
            end = part.end()
        close = _CLOSE.match(code, end)
        read = (path, close.end()) if close else None
    while read is not None and (added := _ADDED.match(code, read[1])):
        read = posixpath.normpath(read[0] + _literal(added)), added.end()
    return read
