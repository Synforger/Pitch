"""The files a `cp`, `mv`, `ditto`, `rsync` or `install` of a command line would put on this machine,
judged before it runs when they land in a file left for the operator that a `copies` line holds
(send-scan.py). Called by outgoing.py on every Bash call. The source of each is told along, so that a
file going into an intake box is not compared with the file it is copied from.

Only what can be told before the command runs is judged here: a source that is there now, named by
words whose value the line leaves in no doubt. A file a program writes, a source the same line makes
first, one on another machine or inside an archive being made is judged after the call (handed.py),
as is a command another command runs (`bash -c`, a script).

A file that is no single document (a program, a zip or another packed file, the files of a folder of an
app bundle) is read and judged by handed_gate.py, with the readers outgoing.py hands over as READERS.
A link named as a source is judged by the file it leads to, and a file named by itself as that file
anywhere else: the app bundle it lies in does not go with it."""

from __future__ import annotations

import glob
import os
import re
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType

import destination_words
from command_folder import CommandFolder
from path_forms import resolved
from programs import registry
from shell_commands import expands, globs, simple_commands

# The names each program goes by here, and the name its options are looked up under.
PLACERS = {"cp": "cp", "gcp": "cp", "mv": "mv", "gmv": "mv", "install": "install", "ditto": "ditto",
           "rsync": "rsync"}
# The options that name the folder to put into, of the programs that have one (`rsync -t` keeps times).
FOLDER_OPTIONS = frozenset({"-t", "--target-directory"})
HAS_FOLDER_OPTION = frozenset({"cp", "mv", "install"})
# The short letters and long options with which a program copies no file as it is: a dry run, an
# archive made or taken apart, folders made.
NO_COPY = {"rsync": ("n", {"--dry-run", "--list-only"}), "ditto": ("cx", set()),
           "install": ("d", {"--directory"})}
# A path on another machine, as rsync reads one: a `:` before the first `/`.
REMOTE = re.compile(r"^[^/]*:")
# The programs whose source is told to the check as the file that is being put: an intake box does not
# compare what goes in with it.
NAMES_SOURCE = frozenset({"cp", "mv", "ditto", "install"})
# Written by the Finder into every folder it shows: names of the files beside it, no one's content.
FOLDER_LITTER = ".DS_Store"

READERS = None

SplitOptions = Callable[[list[str], frozenset[str], frozenset[str]], tuple[list, list[str]]]


def refusal(command: str, cwd: str | CommandFolder, judged: ModuleType, split_options: SplitOptions,
            text_of: Callable[[Path], tuple[str | None, list]], held_unread: Callable[..., str | None]) -> str | None:
    """Why the files the command would place may not be handed on, or None. `judged` is send-scan.py;
    `text_of` takes a file's text out, and `held_unread` says why what it could not take out keeps
    the file from being handed on (both outgoing.py)."""
    if not judged.has_copies_lines():
        return None
    import tempfile   # loaded only when there is a `copies` line: most hook calls never get here

    import handed_contents
    import handed_gate
    import secret_check
    patterns = judged.file_patterns()
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR") or None) as scratch, \
            handed_gate.HandedGate(judged, READERS) as gate:
        files, sources, parts = [], {}, []
        for program, source, landing, alone in placed_files(
                command, cwd, split_options, lambda folder: judged.may_hold_files(resolved(folder), patterns)):
            # the kind and the content are those of the file a link leads to, not of the link
            read_from = resolved(source) if source.is_symlink() else source
            landing = resolved(landing)
            name = judged.file_name(landing)
            if not (judged.file_matches(name, patterns) and judged.compares_copies(name)):
                continue
            if handed_contents.takes(read_from, alone=alone):
                told = resolved(source) if program in NAMES_SOURCE else None
                text, unread = None, gate.add(name, read_from, source=told, alone=alone)
            else:
                text, unread = text_of(read_from)
            if why := held_unread(judged, name, read_from, landing, unread):
                return f"outgoing: not sent to {name}: what would be placed there cannot be scanned ({why})"
            if text is None:
                continue
            payload = Path(scratch) / str(len(files))
            payload.write_text(text, encoding="utf-8", errors="replace")
            files.append((name, payload))
            parts.append(secret_check.Part(name, text.encode("utf-8", "replace"), str(landing)))
            if program in NAMES_SOURCE:
                sources[payload] = resolved(source)
        found, keys = secret_check.why_parts(parts)
        if found:
            return f"outgoing: not sent to {parts[0].name if len(parts) == 1 else 'the folder'}: {keys}"
        status, why = judged.judge_copies(files, sources)
        found = [why] if status else gate.judge()
    return f"outgoing: {'; '.join(found)}" if found else None


def placed_files(command: str, cwd: str | CommandFolder, split_options: SplitOptions,
                 is_wanted: Callable[[Path], bool]) -> list[tuple[str, Path, Path, bool]]:
    """(program, source file, the path it lands at, whether the line names the file itself) for every file a
    command of the line would copy or move. A folder being copied is walked only when `is_wanted` says so of
    the folder it lands in."""
    try:
        commands = simple_commands(command)
    except ValueError:
        return []
    values = destination_words.known_values(command)
    found = []
    for (words, _), folder in zip(commands, CommandFolder.along(commands, cwd)):
        if program := PLACERS.get(os.path.basename(words[0])):
            args = [destination_words.filled(word, values) for word in words[1:]]
            found += [(program, *placed)
                      for placed in _placed_by(program, args, folder, split_options, is_wanted)]
    return found


def _placed_by(program: str, args: list[str], folder: CommandFolder, split_options: SplitOptions,
               is_wanted: Callable[[Path], bool]) -> list[tuple[Path, Path, bool]]:
    """placed_files for one command."""
    letters, longs = NO_COPY.get(program, ("", set()))
    short = "".join(word[1:] for word in args if word.startswith("-") and not word.startswith("--"))
    if set(letters) & set(short) or longs & set(args):
        return []
    valued = _valued_options(program)
    options, operands = split_options(args, frozenset(word[1] for word in valued if len(word) == 2),
                                      frozenset(word for word in valued if word.startswith("--")))
    into = None
    for option, value in options:
        name, equals, attached = option.partition("=")
        if program in HAS_FOLDER_OPTION and name in FOLDER_OPTIONS:
            into = attached if equals else value
    sources, target = operands, into
    if into is None:
        sources, target = operands[:-1], operands[-1] if operands else None
    if not sources or target is None or expands(target) or globs(target):
        return []
    if program == "rsync" and REMOTE.match(target):
        return []
    found = []
    for destination in folder.paths_of(target) or []:
        is_folder = into is not None or target.endswith("/") or len(sources) > 1 or os.path.isdir(destination)
        for word in sources:
            if expands(word) or (program == "rsync" and REMOTE.match(word)):
                continue
            for source in _sources(word, folder):
                if source.is_file():
                    found.append((source, destination / source.name if is_folder else destination, True))
                elif source.is_dir():
                    found += [(*inside, False) for inside in _inside(program, word, source, destination, is_wanted)]
    return found


def _valued_options(program: str) -> frozenset[str]:
    """The options of a program that take a value, from the program table."""
    if program == "rsync":
        return frozenset(f"-{letter}" for letter in registry.letters_of(
            program, "sends", "short_options_with_value")) \
            | registry.words_of(program, "sends", "long_options_with_value")
    if program == "ditto":
        return registry.words_of(program, "walks", "options_with_value")
    return registry.words_of(program, "writes", "options_with_value") \
        | registry.words_of(program, "writes", "folder_options")


def _sources(word: str, folder: CommandFolder) -> list[Path]:
    """The paths a source word names from the folders the command may stand in."""
    found = []
    for path in folder.paths_of(word) or []:
        matched = [Path(match) for match in glob.glob(str(path))] if globs(word) else []
        found += matched or [path]
    return found


def _inside(program: str, word: str, source: Path, destination: Path,
            is_wanted: Callable[[Path], bool]) -> Iterator[tuple[Path, Path]]:
    """The files of a folder being copied, and where each lands: under the folder's own name in a
    destination that is there, unless the command copies what the folder holds (`ditto`, `src/.`,
    `src/` to cp and rsync)."""
    holds_only = (program == "ditto" or (program in ("cp", "rsync") and word.endswith(("/", "/.")))
                  or os.path.basename(word.rstrip("/")) in ("", ".", ".."))
    root = destination if holds_only or not destination.is_dir() else destination / source.name
    if not is_wanted(root):
        return
    for where, _, names in os.walk(source):
        for name in names:
            file = Path(where) / name
            if name != FOLDER_LITTER and file.is_file():
                yield file, root / file.relative_to(source)
