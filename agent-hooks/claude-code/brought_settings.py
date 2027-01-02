"""What a command line puts into a git config of its own from somewhere else, and whether that may move where git
sends.

new_repositories.py asks, for a line that pushes between the repositories it makes. A file that `cp`, `mv`, `ln`,
`install`, `rsync` or `cat >` brings into such a config is read as the hook judges; one that another program puts
there, and a file that cannot be read, count as one that may move the send. What a program writes on its own, naming
the config in its code alone, is not seen. area-guard.py asks carried_by of the files git reads its settings from.
"""
from __future__ import annotations

import os
import re
from collections import namedtuple
from collections.abc import Callable, Sequence
from pathlib import Path

from path_forms import compared_names, holds_below

#: Programs that put the files they name where their last operand says.
COPIERS = frozenset({"cp", "mv", "ln", "install", "rsync"})
#: Their options whose value is the next word, which is no file they copy.
VALUED_OPTIONS = {"install": frozenset({"-m", "-o", "-g"}),
                  "rsync": frozenset({"-e", "-f", "--rsh", "--filter", "--exclude", "--include", "--exclude-from",
                                      "--include-from", "--chmod", "--chown"})}
#: Programs that may name a config file without bringing text into it.
NO_BRINGING = frozenset({"", ":", "true", "[", "[[", "test", "ls", "rm", "stat", "wc", "head", "grep", "diff", "chmod",
                         "touch", "mkdir", "cat", "echo", "printf", "cd", "export", "declare", "local", "readonly",
                         "typeset", "unset"})
#: Programs that fill a folder with files no word of the line names.
FOLDER_FILLERS = frozenset({"tar", "unzip", "cpio", "pax", "ditto", "curl", "wget"})
#: Programs that write text the line spells: what they write into a config is read with the rest of the line.
SPELLED = frozenset({"", ":", "true", "echo", "printf"})
#: A config larger than this is not read.
LARGEST_CONFIG_BYTES = 1 << 20
SUBSTITUTED = re.compile(r"\$\(|`")
#: A word whose path follows a `=` (`of=…`, `--output=…`).
VALUED_WORD = re.compile(r"(?:of|--[\w-]+)=(.*)", re.DOTALL)

# program: the name of a command whose output is redirected ("()" for a `( … )`). args: its words. inputs: what `<`
# feeds it. target: the file it is redirected to. piped: whether a pipe feeds it. folder: where it stands.
Redirected = namedtuple("Redirected", "program args inputs target piped folder")


def carried_by(output: Redirected) -> str | None:
    """The program of an output whose text the line does not spell, or None where the words and the heredocs of the
    line are what is written."""
    program, args, inputs, _, piped, _ = output
    if any(SUBSTITUTED.search(word) for word in args):
        return program or "a substitution"
    if program in SPELLED:
        return None
    reads_nothing = not inputs and not piped and all(word.startswith("-") for word in args)
    return None if program == "cat" and reads_nothing else program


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
            if self._own(path) and program not in NO_BRINGING:
                return f"`{program}` names {word}, a git config of the command's own"
            if filled and self._holds_one(path):
                return f"`{program}` fills {word}, which holds a git config of the command's own"
        return None

    def brought_by_redirect(self, output: Redirected) -> str | None:
        """Why what a command's output puts into a config may move the send, or None."""
        program, args, inputs, target, piped, folder = output
        written = self._resolve(target, folder)
        # a relative name written from a folder only known as the line runs may be any config of that name
        adrift = SUBSTITUTED.search(folder) is not None or "$" in folder
        if not self._own(written) and not (adrift and target.casefold() in {file.name.casefold() for file in self._files}):
            return None
        if carried_by(output) is None:
            return None
        if program != "cat" or any(SUBSTITUTED.search(word) for word in args):
            return f"`{program or 'a substitution'}` writes {target}, a git config of the command's own"
        operands = [word for word in args if not word.startswith("-")]
        if piped and (not operands or "-" in args):
            return f"`cat` writes what a pipe feeds it into {target}, a git config of the command's own"
        for source in [*inputs, *operands]:
            if why := self._unsafe(self._resolve(source, folder)):
                return f"`cat` brings {source} into a git config of the command's own, {why}"
        return None

    def _holds_one(self, folder: Path) -> bool:
        return any(holds_below(folder, file) for file in self._files)

    def _own(self, path: Path) -> bool:
        """Whether the path is one of the command's own configs, in whatever case and composition it is spelled."""
        return compared_names(path) in map(compared_names, self._files)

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
        operands, excluded, valued = [], set(), ""
        for word in args:
            if valued:
                if valued == "--exclude":
                    excluded.add(word.rstrip("/"))
                valued = ""
            elif word in VALUED_OPTIONS.get(program, ()):
                valued = word
            elif word.startswith("--exclude="):
                excluded.add(word.partition("=")[2].rstrip("/"))
            elif not word.startswith("-"):
                operands.append(word)
        if program != "rsync" and any(word.startswith(("-t", "--target-directory")) for word in args):
            paths = [self._resolve(word.rpartition("=")[2], folder) for word in [*operands, *args]]
            if any(self._own(path) or self._holds_one(path) for path in paths):
                return f"`{program} -t` fills a folder that holds a git config of the command's own"
            return None
        if len(operands) == 1 and program == "ln":
            operands.append(".")
        if len(operands) < 2:
            return None
        *sources, destination = operands
        into = self._resolve(destination, folder)
        for file in self._files:
            if compared_names(into) == compared_names(file):
                landing = [(source, self._resolve(source, folder)) for source in sources]
            elif holds_below(into, file) and file.parts[len(into.parts)] not in excluded:
                below = Path(*file.parts[len(into.parts):])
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
