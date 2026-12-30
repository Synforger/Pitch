"""What an `rclone` command line takes from a remote: the remotes it reads, and the file or path each read names.

Called by outgoing.py, which hands the words of an rclone command and gets back one reading call
for each remote: its remote, and the argument that names what it reads, `id` for a command that
takes a Drive file's id (`copyid`, `backend copyid`) and `path` for one that takes a path
(`cat remote:folder/file`). A command that lists a remote names no file and has no argument. A call
that names the folder it starts from (`root_argument`) has its id as the argument `root` as well.
A direction toward a remote (a copy from this machine) is a write and not read here.

A remote may be given on the spot (`:http,url='https://…':path`) or settings written beside a configured one
(`drive,host=…:path`), and a flag may hand an address over (`--http-url https://…`). `flag_addresses` and
`names_place` say which addresses a command spells, `stays_on_machine` whether a remote set up on the spot
is on this machine.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from programs import registry
from service_reads import rules

#: `rclone backend <command>`: the table lists the ones that read a Drive (the rest change settings or list nothing).
BACKEND = "backend"
#: The flag that makes a Drive folder the root of the remote for one call.
ROOT_OPTION = "--drive-root-folder-id"
#: The same said in the settings of a remote, and by a variable of the environment, for every Drive or one remote.
ROOT_SETTING = "root_folder_id"
ROOT_VARIABLE = re.compile(r"RCLONE_\w*ROOT_FOLDER_ID(?:=([\w-]*)(?=[\s;&|)\"']|$))?")


def _takes_id() -> frozenset[str]:
    """The subcommands that take a Drive file's id after the remote, as `rclone copyid remote: ID dest`."""
    return registry.words_of("rclone", "reads", "subcommands", takes_id=True)


def _backend_lists() -> frozenset[str]:
    return registry.words_of("rclone", "reads", "lists", subcommand=BACKEND)


def _root_commands() -> frozenset[str]:
    """The subcommands that read a remote: the ones that read every remote argument, those that copy
    from their first arguments into their last (the last one is written, not read), those that take an
    id, and `backend`."""
    return (registry.words_of("rclone", "reads", "subcommands", every_remote=True)
            | registry.words_of("rclone", "writes", "subcommands", subcommands_copy_to="last") | _takes_id() | {BACKEND})


#: One setting written into a remote: `,key`, `,key=value`, `,key='a value: with its signs'`.
SETTING = r""",[^,:=]+(?:=(?:'(?:[^']|'')*'|"(?:[^"]|"")*"|[^,:'"][^,:]*)?)?"""
#: `<remote>:<path>`, the remote named by letters that are no path (`http://host` is no remote), with the
#: settings written beside it; a name that opens with `:` is a kind of storage set up on the spot.
REMOTE_WORD = re.compile(rf"^(:?[^/:\\\-,][^/:\\,]*)((?:{SETTING})*):(?!//)")
#: The settings that say where a remote is.
PLACE_SETTINGS = frozenset({"url", "endpoint", "host"})
#: The settings that say nothing of where a remote is or what is run for it. Any other may (`ssh`, `socks_proxy`).
QUIET_SETTINGS = frozenset({"user", "pass", "port", "vendor", "type", "description", "shell_type", "disable_hashcheck",
                            "no_check_certificate", "provider", "region", "access_key_id", "secret_access_key"})
LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1", "0.0.0.0"})


def remote_of(word: str) -> str | None:
    """The remote a word names (`drive:folder/file` -> `drive`, `:http,url=…:x` -> `:http`; settings after a
    comma are not part of the name), or None for a local path or a flag."""
    found = REMOTE_WORD.match(word)
    return found.group(1) if found else None


def without_settings(word: str) -> str:
    """`<remote>:<path>` as a line of the readers or the senders spells it, the settings beside the remote left out."""
    found = REMOTE_WORD.match(word)
    return f"{found.group(1)}:{word[found.end():]}" if found else word


def settings_of(word: str) -> dict[str, str]:
    """{key: value} of the settings written into the remote a word names, quotes taken off."""
    found = REMOTE_WORD.match(word)
    held: dict[str, str] = {}
    for setting in re.findall(SETTING, found.group(2)) if found else []:
        key, _, value = setting[1:].partition("=")
        if value[:1] in ("'", '"'):
            value = value[1:-1].replace(value[0] * 2, value[0])
        held[key.strip().lower()] = value
    return held


def _loopback(value: str) -> bool:
    try:
        return urlsplit(value if "://" in value else f"//{value}").hostname in LOOPBACK
    except ValueError:
        return False


def named_here(word: str) -> bool:
    """Whether the settings of the remote a word names say it is on this machine: a setting that says where it
    is names the loopback host, and no other value spells an address or another remote elsewhere. Only the
    settings that say where count: an address of this machine in any other value says nothing."""
    settings = settings_of(word)
    return any(_loopback(value) for key, value in settings.items() if key in PLACE_SETTINGS) \
        and all(_loopback(value) for key, value in settings.items() if key in PLACE_SETTINGS or ":" in value)


def stays_on_machine(word: str) -> bool:
    """Whether what the command does with the remote a word names stays on this machine: one set up on the
    spot whose settings say so, and hold nothing that may say otherwise. A configured remote is never taken to: its kind of storage may not use the
    setting at all, and the guard does not know the kind."""
    return word.startswith(":") and named_here(word) and set(settings_of(word)) <= PLACE_SETTINGS | QUIET_SETTINGS


def names_place(word: str) -> bool:
    """Whether the remote a word names says, in its own settings, where it goes."""
    settings = settings_of(word)
    return any(key in PLACE_SETTINGS or "://" in value for key, value in settings.items()) \
        and not named_here(word)


def flag_addresses(words: list[str]) -> tuple[list[str], list[str]]:
    """(the command's words less the flags that hand an address over, the addresses elsewhere they hand over).
    A flag is told by its value holding `://`, not by its name; one of this machine is not listed."""
    kept: list[str] = []
    found: list[str] = []
    at = 0
    while at < len(words):
        word = words[at]
        value = None
        if word.startswith("-") and "://" in word:
            value = word.partition("=")[2] or word
        elif word.startswith("-") and "=" not in word and at + 1 < len(words) and "://" in words[at + 1] \
                and not words[at + 1].startswith("-") and remote_of(words[at + 1]) is None:
            value = words[at + 1]
            at += 1
        if value is None:
            kept.append(word)
        elif not _loopback(value):
            found.append(value)
        at += 1
    return kept, found


def root_argument(words: list[str], line: str = "") -> dict[str, list[str]]:
    """{"root": ids} for a command that names the folder its remotes start from: by `--drive-root-folder-id`, in the
    settings of a remote, or by a variable `line`, the command line it stands in, sets. All of them where several do,
    and rules.ANY_ROOT for one that is not written out. {} where none does."""
    found: list[str] = []
    for at, word in enumerate(words):
        if word == ROOT_OPTION and at + 1 < len(words):
            found.append(words[at + 1])
        elif word.startswith(f"{ROOT_OPTION}="):
            found.append(word.partition("=")[2])
        elif (setting := settings_of(word).get(ROOT_SETTING)) is not None:
            found.append(setting)
    found += [match[1] or "" for match in ROOT_VARIABLE.finditer(line)]
    told = [value if re.fullmatch(r"[\w-]+", value) else rules.ANY_ROOT for value in found]
    return {rules.ROOT: list(dict.fromkeys(told))} if told else {}


def reads(words: list[str], line: str = "") -> list[tuple[str, dict]]:
    """(remote, arguments) for each remote the rclone command `words` reads from; none when it reads none. `line` is the
    command line it stands in."""
    words = flag_addresses(words)[0]     # an address a flag hands over is no file the command names
    root = root_argument(words, line)
    return [(remote, {**arguments, **root}) for remote, arguments in _reads(words)]


def _reads(words: list[str]) -> list[tuple[str, dict[str, str]]]:
    rest = words[1:]
    verb_at = next((i for i, w in enumerate(rest) if w in _root_commands()), None)
    if verb_at is None:
        return []
    verb, after = rest[verb_at], rest[verb_at + 1:]
    if verb == BACKEND:
        verb_at = next((i for i, w in enumerate(after) if not w.startswith("-")), None)
        if verb_at is None or after[verb_at] not in _takes_id() | _backend_lists():
            return []
        verb, after = after[verb_at], after[verb_at + 1:]
    if verb in _takes_id() | _backend_lists():
        return _by_id(verb, after)
    positional = [w for w in after if not w.startswith("-")]
    sources = positional[:-1] if verb in registry.words_of("rclone", "writes", "subcommands", subcommands_copy_to="last") else positional
    return [(remote, {"path": word}) for word in sources if (remote := remote_of(word))]


def _by_id(verb: str, after: list[str]) -> list[tuple[str, dict[str, str]]]:
    """`copyid remote: ID dest` names the file by its id; `backend query remote: expression` lists the remote."""
    for index, word in enumerate(after):
        if (remote := remote_of(word)) is None:
            continue
        if verb not in _takes_id():
            return [(remote, {})]
        file_id = next((w for w in after[index + 1:] if not w.startswith("-")), None)
        return [(remote, {"id": file_id} if file_id else {})]
    return []
