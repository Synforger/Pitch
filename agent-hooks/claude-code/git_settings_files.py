"""The files git and ssh read their settings from, for the entry guard (`area-guard.py`, settings_change): a setting in
one of them moves where a send goes (`url.*.insteadOf`, `remote.*`) or what it connects with (`core.sshCommand`,
`http.proxy`, a `Host` of `~/.ssh/config` with a `ProxyCommand`), whatever the line of the call says. Git's own are
the files of the operator (`~/.gitconfig`, `~/.config/git/config`, `$XDG_CONFIG_HOME/git/config`) and of the machine
(`/etc/gitconfig`, Homebrew's and the command line tools'); a write of one is refused where the key it puts is one that
moves a send (`MOVING_KEY`), and a write of ssh's file is refused whole.

Judgement of paths and of the text of a setting: it reads no file and asks no one.
"""

from __future__ import annotations

import re
from pathlib import Path
from later import later_pattern
from path_forms import compared_names, holds

#: Git's system-wide files, where the machine keeps them: the system's, Homebrew's (both prefixes) and the command
#: line tools'. `git config --system --list --show-origin` names the one a machine reads; the prefix of a Homebrew
#: elsewhere is the caller's (`system_files`).
SYSTEM_FILES = (
    "/etc/gitconfig", "/opt/homebrew/etc/gitconfig", "/usr/local/etc/gitconfig",
    "/Library/Developer/CommandLineTools/usr/etc/gitconfig",
    "/Applications/Xcode.app/Contents/Developer/usr/etc/gitconfig",
)

#: The sections whose every key moves a send, and the keys of the others that do (git's names: a section may carry a
#: subsection after it, `url "x"`, `http "https://host/"`).
MOVING_SECTIONS = frozenset({"url", "remote", "include", "includeif", "credential"})
MOVING_KEYS = {
    "core": re.compile(r"sshcommand|gitproxy", re.I),
    "http": re.compile(r"\w*proxy\w*|sslverify|sslcainfo|sslcapath", re.I),
}
#: A key that stands in a text with no section before it (the part of a file an `Edit` writes): the keys no other
#: section has.
LOOSE_KEY = later_pattern(r"insteadof|pushinsteadof|url|pushurl|sshcommand|gitproxy|\w*proxy\w*|sslverify|sslcainfo"
                       r"|sslcapath|helper", re.I)

#: A section header (`[url "x"]`, `[core]`) or a key with a value after it, in the order a text has them.
_PIECE = re.compile(r"\[\s*(?P<section>[A-Za-z][\w.-]*)(?:\s+\"[^\"]*\")?\s*\]|(?P<key>[A-Za-z][\w-]*)\s*=\s*(?P<value>[^\n]*)")
#: What `\n` written as two characters may stand for, each read on its own: a blank, inside a value of a file, which
#: keeps the value whole, and the end of a line, as `printf`, `echo -e` and `$'…'` write it, which keeps a value from
#: taking in the settings after it. `\t` is a blank either way.
LINE_BREAKS = (" ", "\n")

#: The keys a `git config` writes, as it is given them on the command line: `url.<x>.insteadOf`, `remote.<x>.url`,
#: `include.path`, `core.sshCommand`, `http.<url>.proxy`, `credential.helper`.
MOVING_KEY = re.compile(
    r"(?:url|remote|include|includeif|credential)\..+|core\.(?:sshcommand|gitproxy)"
    r"|http\.(?:.*\.)?(?:\w*proxy\w*|sslverify|sslcainfo|sslcapath)", re.I)

#: The programs that put a file, or what they are fed, in the place of a file of settings: what lands there is not in the
#: words of the command, so the place alone is refused (`dd` only with an `of=`).
PLACING = frozenset({"cp", "mv", "ln", "install", "rsync", "ditto", "dd", "tee"})

#: The keys of a repository's own settings that move what a send connects with where the guard does not read them
#: again: the proxy commands. The address of a remote, its rewriting (`url.*.insteadOf`) and `core.sshCommand` are not
#: among them: the guard reads them back from the repository when it judges the send (push_urls resolves the address,
#: swapped_send holds `core.sshCommand` to routes.txt), so a test repository may set them.
REPO_MOVING_KEY = re.compile(r"core\.gitproxy|http\.(?:.*\.)?\w*proxy\w*", re.I)
#: The same for the text of such a file: the sections and the keys of them, as MOVING_SECTIONS and MOVING_KEYS say it.
REPO_SECTION_KEYS = {
    "core": re.compile(r"gitproxy", re.I),
    "http": re.compile(r"\w*proxy\w*", re.I),
}
REPO_LOOSE_KEY = re.compile(r"gitproxy|\w*proxy\w*", re.I)

#: The files of ssh: every write is refused, whatever it holds.
SSH_FILES = (".ssh/config",)


def moving_settings(text: str, *, repository: bool = False) -> set[str]:
    """The settings _moving_as_read finds in `text` under either reading of its `\\n` (LINE_BREAKS)."""
    return set().union(*(_moving_as_read(text, line_break, repository) for line_break in LINE_BREAKS))


def _moving_as_read(text: str, line_break: str, repository: bool) -> set[str]:
    """The settings a text of a git config file puts that move a send, as `section.key = value` (the section's own name,
    lower-cased, without its subsection), with `\\n` of two characters read as `line_break`. A key before any section
    header counts by its name alone (LOOSE_KEY). With `repository`, the text is a repository's own file, and only the
    keys of REPO_MOVING_KEY count."""
    found: set[str] = set()
    section = ""
    for piece in _PIECE.finditer(text.replace("\\t", " ").replace("\\n", line_break)):
        if piece.group("section"):
            section = piece.group("section").lower()
            continue
        key, value = piece.group("key"), piece.group("value").strip()
        if repository:
            keys = REPO_SECTION_KEYS.get(section)
            moves = bool(keys.fullmatch(key)) if keys is not None else not section and bool(REPO_LOOSE_KEY.fullmatch(key))
        elif section:
            keys = MOVING_KEYS.get(section)
            moves = section in MOVING_SECTIONS or (keys is not None and bool(keys.fullmatch(key)))
        else:
            moves = bool(LOOSE_KEY.fullmatch(key))
        if moves:
            found.add(f"{section}.{key.lower()} = {value}")
    return found


def added_settings(new: str, old: str = "", *, repository: bool = False) -> list[str]:
    """The settings of `new` that move a send and that `old` (the text it takes the place of) did not hold, in order of
    their names: a file written back with the lines it already had adds none. The two are compared under each reading of
    `\\n` on its own, so a value changed past one is still a change."""
    return sorted(set().union(*(
        _moving_as_read(new, line_break, repository) - _moving_as_read(old, line_break, repository)
        for line_break in LINE_BREAKS)))


def spelled_keys(strings: list[str], *, repository: bool = False) -> list[str]:
    """What `strings`, those a code spells, name of the settings that move a send: a setting of a file's text
    (moving_settings), the header of a section every key of which moves one, a key as `git config` takes it
    (`credential.helper`), or a key's name alone, as a parser of such a file is handed it. With `repository`, the keys of
    a repository's own file (REPO_MOVING_KEY)."""
    loose = REPO_LOOSE_KEY if repository else LOOSE_KEY
    found: set[str] = set()
    for text in strings:
        found |= moving_settings(text, repository=repository)
        word = text.strip()
        if loose.fullmatch(word) or moves(word, repository=repository):
            found.add(word)
        if not repository:
            found |= {f"[{piece.group('section')}]" for piece in _PIECE.finditer(text)
                      if (piece.group("section") or "").lower() in MOVING_SECTIONS}
    return sorted(found)


def moves(key: str, *, repository: bool = False) -> bool:
    """Whether a key given to `git config` (`url.x.insteadOf`) moves a send; with `repository`, in a repository's own
    settings (REPO_MOVING_KEY)."""
    return bool((REPO_MOVING_KEY if repository else MOVING_KEY).fullmatch(key))


def system_files(prefix: str = "") -> frozenset[str]:
    """The files git reads as the machine's own: SYSTEM_FILES and `<prefix>/etc/gitconfig` for the prefix of a Homebrew
    elsewhere (`HOMEBREW_PREFIX`)."""
    return frozenset({*SYSTEM_FILES, *([f"{prefix.rstrip('/')}/etc/gitconfig"] if prefix else [])})


def kind(path: Path, home: Path, *, config_home: str = "", system: frozenset[str] = frozenset()) -> str | None:
    """What a file (resolved) is among the files of settings: "git" for one of git's own that is read whoever runs it
    (`system` is the machine's, as the links lead), "ssh" for ssh's, or None. The operator's `~/.config/git/config`
    counts whether or not `XDG_CONFIG_HOME` names it, as git reads it either way. The names are compared
    without case and composed: a file system that takes either opens the same file."""
    names = compared_names(path)
    if names in {compared_names(Path(file)) for file in system}:
        return "git"
    owned = [home / ".gitconfig", home / ".config" / "git" / "config",
             *([Path(config_home) / "git" / "config"] if config_home else [])]
    if names in map(compared_names, owned):
        return "git"
    if names[-1] in ("config", "config.worktree") and ".git" in names[:-1]:
        return "repository"
    if not holds(home, path):
        return None
    return "ssh" if "/".join(names[len(home.parts):]) in SSH_FILES else None


def target_of(args: list[str]) -> tuple[str, str]:
    """(the scope a `git config` writes to, the file it names) from the words after `config`: "global", "system", "file"
    with the path of `--file` / `-f`, or "local" (the repository's own, and the one a call that names nothing writes)."""
    scope, path = "local", ""
    for at, word in enumerate(args):
        if word in ("--global", "--system", "--local", "--worktree"):
            scope = word[2:] if word in ("--global", "--system") else "local"
        elif word in ("--file", "-f") and at + 1 < len(args):
            scope, path = "file", args[at + 1]
        elif word.startswith("--file="):
            scope, path = "file", word.partition("=")[2]
    return scope, path
