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
A link that is copied as what it leads to is judged as that file, and one that lands as a link (`mv`,
`cp -R`, `rsync -a`) by the path written in it and by the file it leads to. A file named by itself is judged as
that file anywhere else: the app bundle it lies in does not go with it. A file of a folder being copied lies in an
app where it does once it has landed, as the check after the call finds it."""

from __future__ import annotations

import glob
import itertools
import os
import re
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import NamedTuple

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


class Placed(NamedTuple):
    """A file or a link a command would put somewhere."""
    program: str
    source: Path
    landing: Path
    walked: Path | None     # the folder being copied that it was met in; None: the line names it itself
    root: Path | None       # where that folder's files land
    as_link: bool           # a link that lands as a link, not as what it leads to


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
        for program, source, landing, walked, root, as_link in placed_files(
                command, cwd, split_options, lambda folder: judged.may_hold_files(resolved(folder), patterns)):
            # a link copied as what it leads to has that file's kind and content, not its own
            read_from = resolved(source) if source.is_symlink() and not as_link else source
            landing = resolved(landing)
            name = judged.file_name(landing)
            if not _held(judged, name, patterns):
                continue
            # a file named by itself goes without the app it lies in; one of a folder is in an app where it lands in one
            in_app = walked is not None and handed_contents.lands_in_bundle(source, walked, resolved(root))
            if handed_contents.takes(read_from, in_app=in_app):
                told = resolved(source) if program in NAMES_SOURCE else None
                # the file a link leads to in the folder copied is judged as itself, where a line holds it
                within = handed_contents.leads_within(read_from, walked) if walked is not None and as_link else None
                follow = within is None or not _held(judged, judged.file_name(resolved(root) / within), patterns)
                text, unread = None, gate.add(name, read_from, source=told, in_app=in_app, follow=follow)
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


def _held(judged: ModuleType, name: str, patterns: list[str]) -> bool:
    """Whether a `copies` line holds the destination `name`."""
    return judged.file_matches(name, patterns) and judged.compares_copies(name)


def placed_files(command: str, cwd: str | CommandFolder, split_options: SplitOptions,
                 is_wanted: Callable[[Path], bool]) -> list[Placed]:
    """Every file and link a command of the line would copy or move. A folder being copied is walked only when
    `is_wanted` says so of the folder it lands in."""
    try:
        commands = simple_commands(command)
    except ValueError:
        return []
    values = destination_words.known_values(command)
    found = []
    for (words, _), folder in zip(commands, CommandFolder.along(commands, cwd)):
        if program := PLACERS.get(os.path.basename(words[0])):
            args = [destination_words.filled(word, values) for word in words[1:]]
            found += _placed_by(program, args, folder, split_options, is_wanted)
    return found


def _placed_by(program: str, args: list[str], folder: CommandFolder, split_options: SplitOptions,
               is_wanted: Callable[[Path], bool]) -> list[Placed]:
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
    keeps_named, keeps_met = _links_kept(program, args, valued)
    for destination in folder.paths_of(target) or []:
        is_folder = into is not None or target.endswith("/") or len(sources) > 1 or os.path.isdir(destination)
        for word in sources:
            if expands(word) or (program == "rsync" and REMOTE.match(word)):
                continue
            for source in _sources(word, folder):
                landing = destination / source.name if is_folder else destination
                # `link/` names what the link leads to; which of the two `mv` then takes is not counted on
                as_link = keeps_named and source.is_symlink() \
                    and (program == "mv" or not word.endswith(("/", "/.")))
                if as_link:
                    found.append(Placed(program, source, landing, None, None, True))
                elif source.is_file():
                    found.append(Placed(program, source, landing, None, None, False))
                if source.is_dir():     # also a link to a folder: what it holds is judged as before
                    found += _inside(program, word, source, destination, is_wanted, keeps_met)
    return found


def _links_kept(program: str, args: list[str], valued: frozenset[str]) -> tuple[bool, bool]:
    """(whether a link the line names lands as a link, whether one met in a folder it copies does). Where the
    programs of one name differ (`cp -r`: GNU keeps a link, BSD copies what it leads to), it lands as a link."""
    if program in ("mv", "ditto", "install"):
        return {"mv": (True, True), "ditto": (False, True), "install": (False, False)}[program]
    letters = {word[1] for word in valued if len(word) == 2}
    flags = []
    for word in itertools.takewhile(lambda word: word != "--", args):
        if word.startswith("--"):
            flags.append(word.partition("=")[0])
        elif word.startswith("-"):
            flags += [f"-{letter}" for letter in itertools.takewhile(lambda one: one not in letters, word[1:])]
    if program == "rsync":
        kept = bool({"-l", "-a", "--links", "--archive"} & set(flags)) and not {"-L", "--copy-links"} & set(flags)
        return kept, kept

    def written(flag: str, *short: str, long: str) -> bool:
        # GNU takes a long option cut short
        return flag in short or (len(flag) > 3 and long.startswith(flag))

    # -L, -H and -P (also in -a and -d): the last one written wins
    follows, recursive = None, False
    for flag in flags:
        if written(flag, "-L", long="--dereference"):
            follows = "all"
        elif flag == "-H":
            follows = "named"
        elif written(flag, "-P", "-d", long="--no-dereference") or written(flag, "-a", long="--archive"):
            follows = "none"
        recursive = recursive or written(flag, "-R", "-r", long="--recursive") \
            or written(flag, "-a", long="--archive")
    follows = follows or ("none" if recursive else "all")
    return follows == "none", follows == "none" or (follows == "named" and recursive)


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


def _inside(program: str, word: str, source: Path, destination: Path, is_wanted: Callable[[Path], bool],
            keeps_links: bool) -> Iterator[Placed]:
    """The files and links of a folder being copied, and where each lands: under the folder's own name in a
    destination that is there, unless the command copies what the folder holds (`ditto`, `src/.`,
    `src/` to cp and rsync)."""
    holds_only = (program == "ditto" or (program in ("cp", "rsync") and word.endswith(("/", "/.")))
                  or os.path.basename(word.rstrip("/")) in ("", ".", ".."))
    root = destination if holds_only or not destination.is_dir() else destination / source.name
    if not is_wanted(root):
        return
    for where, folders, names in os.walk(source):
        for name in (*names, *folders):     # a link to a folder stands among the folders, and is not walked into
            file = Path(where) / name
            as_link = keeps_links and file.is_symlink()
            if name != FOLDER_LITTER and (as_link or (name in names and file.is_file())):
                yield Placed(program, file, root / file.relative_to(source), source, root, as_link)
