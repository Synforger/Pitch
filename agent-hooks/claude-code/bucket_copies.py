"""Where the words of a copy to a bucket or a remote stand: `aws s3`, `gcloud storage`, `gsutil`, `rclone`, and of an
upload by `aws s3api`.

Called by outgoing.py (bucket_sends, object_sends), which reads what is sent. These tools take their options anywhere, before the
subcommand (`gsutil -m cp`) and after the last path (`rclone copy a b:x --transfers 4`), and have too many of them to
list. So a word after an option may be its value or a path, and the place a copy goes to is found by how it is written
(`s3://…`, `<remote>:…`), not by standing last.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import NamedTuple

#: The word before the subcommand, for the tools that have one, and the words that may stand before it.
GROUPS = {"aws": "s3", "gcloud": "storage"}
CHANNELS = frozenset({"alpha", "beta"})
VERBS = frozenset({"cp", "mv", "sync", "rsync", "copy", "copyto", "move", "moveto", "rcat"})


class Path(NamedTuple):
    word: str
    sure: bool      # no option stands right before it that may have taken it as its value


def _is_option(word: str) -> bool:
    return word.startswith("-") and len(word) > 1


def _may_take_next(word: str) -> bool:
    return _is_option(word) and "=" not in word


def verb_at(tool: str, words: list[str]) -> int | None:
    """Where the subcommand that copies stands in the words of the command, options before it stepped over; None
    when the command is another one."""
    return _subcommand_at(words, GROUPS.get(tool), VERBS)


def api_at(words: list[str], commands: frozenset[str]) -> int | None:
    """Where one of `commands` of `aws s3api` stands; None when the command is another one."""
    return _subcommand_at(words, "s3api", commands)


def option_values(words: list[str], options: frozenset[str]) -> list[str]:
    """The values the words hand to any of `options`, as the next word or behind `=`."""
    found: list[str] = []
    for at, word in enumerate(words):
        name, equals, value = word.partition("=")
        if name in options and (equals or at + 1 < len(words)):
            found.append(value if equals else words[at + 1])
    return found


def _subcommand_at(words: list[str], group: str | None, commands: frozenset[str]) -> int | None:
    for at, word in enumerate(words[1:], 1):
        if _is_option(word):
            continue
        if group is None and word in commands:
            return at
        if word == group:
            group = None
        elif not (word in CHANNELS or _may_take_next(words[at - 1])):
            return None
    return None


def paths(after: list[str]) -> list[Path]:
    """The words after the subcommand that are, or may be, paths."""
    found: list[Path] = []
    for at, word in enumerate(after):
        if word == "--":
            return found + [Path(rest, True) for rest in after[at + 1:]]
        if not _is_option(word):
            found.append(Path(word, not (at and _may_take_next(after[at - 1]))))
    return found


def targets(given: list[Path], is_place: Callable[[str], bool], *, fed: bool) -> list[int]:
    """Where in `given` the places the copy may go to stand; none when it is a download to this machine. `fed`: the
    subcommand sends its standard input, and names no source."""
    places = [at for at, path in enumerate(given) if is_place(path.word)]
    return places if fed else [at for at in places if _goes_into(given, at, is_place)]


def untold_targets(given: list[Path], is_place: Callable[[str], bool], is_untold: Callable[[str], bool],
                   is_url: Callable[[str], bool], *, fed: bool) -> list[int]:
    """For a copy with no place written as its destination: where the words stand that the shell fills with what the
    line does not tell (`is_untold`) and that the copy may go to. None for a download, whose first path is a place:
    the first word that is surely a path, or is a URL (`is_url`) wherever it stands."""
    first = next((path.word for path in given if path.sure or is_url(path.word)), None)
    if not fed and first is not None and is_place(first):
        return []
    return targets(given, is_untold, fed=fed)


def _goes_into(given: list[Path], at: int, is_place: Callable[[str], bool]) -> bool:
    if at == len(given) - 1:
        return True
    sources = [path for path in given[:at] if not is_place(path.word)]
    # `cp <maybe a value> s3://b/x ./out`: what surely is a path after the place is where a download goes
    return any(path.sure for path in sources) or bool(sources) and not any(path.sure for path in given[at + 1:])
