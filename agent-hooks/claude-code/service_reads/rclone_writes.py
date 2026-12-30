"""What an `rclone` command line changes on a remote: the remotes it writes into or takes from, and the
path of each.

Called by outgoing.py, which hands the words of an rclone command and gets back one call for each
remote and path, for the `senders.txt` lines (senders.py). The send itself is judged apart. Which
subcommand changes what is in the program table (`programs/rclone.toml`).
"""

from __future__ import annotations

from programs import registry
from service_reads import rclone_reads


def writes(words: list[str], line: str = "") -> list[tuple[str, dict]]:
    """(remote, arguments) for each remote path the rclone command `words` changes: `path`, the whole
    `<remote>:<path>` word, closed with a `/` where the command writes into or empties that folder, and
    `root` when it, or `line`, the command line it stands in, names a Drive root folder. None when it changes none."""
    rest = words[1:]
    at = next((i for i, word in enumerate(rest) if word in _subcommands()), None)
    if at is None:
        return []
    verb, after = rest[at], rest[at + 1:]
    key, folder_key = "changes", "into_folder"
    if verb == rclone_reads.BACKEND:
        at = next((i for i, word in enumerate(after) if not word.startswith("-")), None)
        if at is None:
            return []
        verb, after = after[at], after[at + 1:]
        key = "backend_changes"
    if verb in registry.words_of("rclone", "writes", "subcommands", **{key: "all"}):
        targets = [word for word in after if rclone_reads.remote_of(word)]
    elif verb in registry.words_of("rclone", "writes", "subcommands", **{key: "last"}):
        targets = _copied_into(after)
    else:
        return []
    folder = key == "changes" and verb in registry.words_of("rclone", "writes", "subcommands", **{folder_key: True})
    root = rclone_reads.root_argument(words, line)
    named = [(rclone_reads.remote_of(word), rclone_reads.without_settings(word)) for word in targets]
    return [(remote, {"path": path.rstrip("/") + "/" if folder else path, **root}) for remote, path in named]


def _subcommands() -> frozenset[str]:
    return (registry.words_of("rclone", "writes", "subcommands", changes=("all", "last"))
            | registry.words_of("rclone", "reads", "subcommands") | {rclone_reads.BACKEND})


def _copied_into(after: list[str]) -> list[str]:
    """The remote a copy goes into: the last word, stepping back over words that may be the value of a
    flag before them (`--transfers 4`). [] when it goes to this machine."""
    for at in range(len(after) - 1, -1, -1):
        word = after[at]
        if word.startswith("-"):
            continue
        if rclone_reads.remote_of(word):
            return [word]
        if not (at and after[at - 1].startswith("-") and "=" not in after[at - 1]):
            return []
    return []
