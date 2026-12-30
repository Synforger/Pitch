"""What the kept judgements of a count depend on, told as one hash for each conversation and version.

Used by `new_stops.py`. A kept judgement is read again only under the same hash, which takes in: the version's commit,
the settings, word lists and tiers' boundary.txt files of the machine, the settings `--after-settings` lays over them
(for the version after alone, so that a changed version after reads the judgements of the version before again), the
variables the guard is pointed by, the interpreter, the count's own files that shape a judgement, what is replayed
of the conversation, and the scripts its commands name. The other files the guard looks at (a script a script runs
among them) and the tables it makes of private documents are in no hash: the first cannot be listed, and the second are
written again while a count runs.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scanners/corpus/_internal"))
import guard_places  # noqa: E402
import new_stops_replay  # noqa: E402
import new_stops_settings  # noqa: E402
import tier_files  # noqa: E402

#: The files of the count whose change may change what is kept of a judgement.
COUNT_FILES = ("hook_verdicts.py", "new_stops_cache.py", "new_stops_keys.py", "new_stops_match.py",
               "new_stops_replay.py", "new_stops_settings.py", "new_stops_store.py")
#: Folders of the machine's settings no judgement reads: set aside files, and the weekly audit's.
UNREAD_FOLDERS = frozenset({"_archive", "audit"})
#: The variables that point the guard at its places or change what it does.
VARIABLE_PREFIXES = ("GUARD_", "ANON_", "AREA_GUARD_")
VARIABLES = ("AGENT_PLATFORM_ROOT", "CLAUDE_CONFIG_DIR", "HOME", "XDG_CONFIG_HOME")
#: The variables that name a word list by its own path.
WORD_LIST_VARIABLES = ("ANON_TRUTH_PATH", "ANON_WORDS_FILE")
#: A word of a command that names a script, as far as it is spelled out: the guard reads what such a file holds.
SCRIPT_WORD = re.compile(r"[^\s'\"`;|&<>()$=]+\.(?:sh|bash|zsh|py|js|mjs|cjs|ts|rb|pl)(?![\w.])")
#: The folders a command changes to, as far as they are spelled out.
CHANGED_FOLDER = re.compile(r"\b(?:cd|pushd)\s+['\"]?([^\s'\"`;|&<>()$]+)")


class Keys(NamedTuple):
    """The keys of a count: for each conversation the one of the version before and the one of the version after, and
    the state of the settings they were made under."""

    pairs: list[tuple[str, str]]
    settings_state: tuple[str, str]


def digest_of(value: object) -> str:
    """The hash of a value JSON writes."""
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode("ascii")).hexdigest()


def file_digest(path: Path) -> str:
    """The hash of a file's content; '' for one that cannot be read."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def files_under(folder: Path, skipped: frozenset[str] = frozenset()) -> Iterator[Path]:
    """Every file of a folder and of the folders below it, links followed, each folder entered once; the folders
    named in `skipped` and the files a file browser leaves are left out."""
    entered: set[str] = set()
    for here, folders, files in os.walk(folder, followlinks=True):
        real = os.path.realpath(here)
        if real in entered:
            folders.clear()
            continue
        entered.add(real)
        folders[:] = sorted(name for name in folders if name not in skipped)
        for name in sorted(set(files) - new_stops_settings.IGNORED_NAMES):
            yield Path(here) / name


def boundary_files() -> list[Path]:
    """The boundary.txt files of the agents' tiers. The guard's own list of them is not asked for: asking writes it."""
    agents = guard_places.agents_folder()
    if agents is None or not agents.is_dir():
        return []
    return sorted(file for agent in agents.iterdir() if agent.is_dir() and not agent.name.startswith((".", "_"))
                  for file in tier_files.brought_by(agent))


def machine_files() -> Iterable[Path]:
    """The files of the machine's settings and word lists."""
    yield from files_under(guard_places.settings_folder(), UNREAD_FOLDERS)
    yield from sorted(guard_places.words_folder().glob("*.txt"))
    yield guard_places.master_words()
    yield from (Path(os.environ[name]).expanduser() for name in WORD_LIST_VARIABLES if os.environ.get(name))
    yield from boundary_files()


def settings_state(after_settings: Path | None) -> tuple[str, str]:
    """The hashes of the machine's settings, and of the folder laid over them for the version after ('' for none, or
    one that holds nothing)."""
    machine = digest_of([(str(path), file_digest(path)) for path in machine_files()])
    if after_settings is None:
        return machine, ""
    laid = [(str(path.relative_to(after_settings)), file_digest(path)) for path in files_under(after_settings)]
    return machine, digest_of(laid) if laid else ""


def count_digest() -> str:
    """The hash of the count's own files and of the interpreter the guard runs in."""
    own = Path(__file__).resolve().parent
    return digest_of([sys.version, [file_digest(own / name) for name in COUNT_FILES]])


def variables() -> dict[str, str]:
    """The variables of this run that the guard is pointed by; the work folder is each conversation's own."""
    return {name: value for name, value in new_stops_replay.trial_environment(None).items()
            if (name in VARIABLES or name.startswith(VARIABLE_PREFIXES))}


def named_scripts(command: str, folder: str) -> set[Path]:
    """The script files a command names, each looked for from the folder of the call and from those it changes to."""
    folders = [folder, *(os.path.join(folder, os.path.expanduser(word)) for word in CHANGED_FOLDER.findall(command))]
    return {path for word in SCRIPT_WORD.findall(command) for start in folders
            if (path := Path(start, os.path.expanduser(word))).is_file()}


def conversation_digest(conversation: new_stops_replay.Conversation) -> str:
    """The hash of what is replayed of a conversation, and of the scripts its commands name as they are now."""
    calls = [[call.tool, call.arguments, new_stops_replay.folder_of(call)] for call in conversation.calls]
    scripts = set().union(*(named_scripts(command, folder) for _, arguments, folder in calls
                            if isinstance(command := arguments.get("command"), str)))
    return digest_of([conversation.work_folder, calls, [(str(path), file_digest(path)) for path in sorted(scripts)]])


def keys_of(commits: tuple[str, str], conversations: list[new_stops_replay.Conversation],
            after_settings: Path | None) -> Keys:
    """The keys of the conversations for the commits of the version before and of the one after."""
    state = settings_state(after_settings)
    machine, laid = state
    common = [count_digest(), machine, variables()]
    pairs = []
    for conversation in conversations:
        replayed = conversation_digest(conversation)
        pairs.append((digest_of([common, commits[0], "", replayed]),
                      digest_of([common, commits[1], laid, replayed])))
    return Keys(pairs, state)
