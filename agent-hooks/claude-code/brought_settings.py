"""What a command line puts into a git config of its own from somewhere else, and whether that may move where git
sends.

new_repositories.py asks, for a line that pushes between the repositories it makes. A file that `cp`, `mv`, `ln`,
`install` or `cat >` brings into such a config is read as the hook judges; one that another program puts there, and a
file that cannot be read, count as one that may move the send. What a program writes on its own, naming the config
in its code alone, is not seen.
"""
from __future__ import annotations

import os
import re
from collections import namedtuple
from collections.abc import Callable, Sequence
from pathlib import Path

#: Programs that put the files they name where their last operand says.
COPIERS = frozenset({"cp", "mv", "ln", "install"})
#: Programs that may name a config file without bringing text into it.
NO_BRINGING = frozenset({"", ":", "true", "[", "[[", "test", "ls", "rm", "stat", "wc", "head", "grep", "diff", "chmod",
                         "touch", "mkdir", "cat", "echo", "printf", "cd", "export", "declare", "local", "readonly",
                         "typeset", "unset"})
#: Programs that fill a folder with files no word of the line names.
FOLDER_FILLERS = frozenset({"rsync", "tar", "unzip", "cpio", "pax", "ditto", "curl", "wget"})
#: Programs that write text the line spells: what they write into a config is read with the rest of the line.
SPELLED = frozenset({"", ":", "true", "echo", "printf"})
#: A config larger than this is not read.
LARGEST_CONFIG_BYTES = 1 << 20
SUBSTITUTED = re.compile(r"\$\(|`")
#: A word whose path follows a `=` (`of=…`, `--output=…`).
VALUED_WORD = re.compile(r"(?:of|--[\w-]+)=(.*)", re.DOTALL)

# program: the name of a command whose output is redirected. args: its words. inputs: what `<` feeds it. target:
# the file it is redirected to. piped: whether a pipe feeds it.
Redirected = namedtuple("Redirected", "program args inputs target piped")


class Configs:
    """The config files of a command line's own, and what brings text into them."""

    def __init__(self, files: set[Path], resolve: Callable[[str, str], Path], moves: re.Pattern) -> None:
        """`files` are the configs as they lead; `resolve(path, base)` gives a path as it leads; `moves` finds what
        in a config may move where git sends."""
        self._files = files
        self._resolve = resolve
        self._moves = moves

    def brought_by_command(self, program: str, args: Sequence[str], folder: str) -> str | None:
        """Why a command run in `folder` may move the send by what it puts into a config, or None."""
        if program in COPIERS:
            return self._brought_by_copy(program, args, folder)
        filled = program in FOLDER_FILLERS
        if filled and self._holds_one(self._resolve(folder, folder)):
            return f"`{program}` runs in a folder that holds a git config of the command's own"
        for word in args:
            valued = VALUED_WORD.fullmatch(word)
            path = self._resolve(valued.group(1) if valued else word, folder)
            if path in self._files and program not in NO_BRINGING:
                return f"`{program}` names {word}, a git config of the command's own"
            if filled and self._holds_one(path):
                return f"`{program}` fills {word}, which holds a git config of the command's own"
        return None

    def brought_by_redirect(self, redirected: Redirected, folder: str) -> str | None:
        """Why what a command's output puts into a config may move the send, or None."""
        program, args, inputs, target, piped = redirected
        written = self._resolve(target, folder)
        if written not in self._files and (os.path.isabs(target) or target not in {f.name for f in self._files}):
            return None
        if any(SUBSTITUTED.search(word) for word in args):
            return f"a substitution writes {target}, a git config of the command's own"
        if program in SPELLED:
            return None
        if program != "cat":
            return f"`{program}` writes {target}, a git config of the command's own"
        operands = [word for word in args if not word.startswith("-")]
        if piped and (not operands or "-" in args):
            return f"`cat` writes what a pipe feeds it into {target}, a git config of the command's own"
        for source in [*inputs, *operands]:
            if why := self._unsafe(self._resolve(source, folder)):
                return f"`cat` brings {source} into a git config of the command's own, {why}"
        return None

    def _holds_one(self, folder: Path) -> bool:
        return any(folder in file.parents for file in self._files)

    def _unsafe(self, source: Path) -> str | None:
        """Why the file at `source` may move a send that reads it as config, or None."""
        try:
            if not source.is_file() or source.stat().st_size > LARGEST_CONFIG_BYTES:
                return "which cannot be read before the command runs"
            text = source.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return "which cannot be read before the command runs"
        found = self._moves.search(text)
        return f"which holds `{found.group(0)}`" if found else None

    def _brought_by_copy(self, program: str, args: Sequence[str], folder: str) -> str | None:
        operands = [word for word in args if not word.startswith("-")]
        if any(word.startswith(("-t", "--target-directory")) for word in args):
            paths = [self._resolve(word.rpartition("=")[2], folder) for word in [*operands, *args]]
            if any(path in self._files or self._holds_one(path) for path in paths):
                return f"`{program} -t` fills a folder that holds a git config of the command's own"
            return None
        if len(operands) == 1 and program == "ln":
            operands.append(".")
        if len(operands) < 2:
            return None
        *sources, destination = operands
        into = self._resolve(destination, folder)
        for file in self._files:
            if into == file:
                landing = [(source, self._resolve(source, folder)) for source in sources]
            elif into in file.parents:
                below = file.relative_to(into)
                landing = [(source, path) for source in sources for path in self._landing(source, below, folder)]
            else:
                continue
            for source, path in landing:
                if why := self._unsafe(path):
                    return f"`{program}` brings {source} into a git config of the command's own, {why}"
        return None

    def _landing(self, source: str, below: Path, folder: str) -> list[Path]:
        """The files of `source` that would lie at `below` in the folder it is copied into."""
        path = self._resolve(source, folder)
        named = os.path.basename(source)
        if path.is_dir():
            # its contents (`dir/.`), or the folder itself under its name
            found = [path / below]
            if below.parts[0] == path.name:
                found.append(path.joinpath(*below.parts[1:]))
            return [file for file in found if file.exists()]
        if below.parts == (named,):
            return [path]
        # not there yet: it may turn out a folder that holds the file
        unknown = not path.exists() and (source.endswith(("/", "/.")) or named == below.parts[0])
        return [path] if unknown else []
