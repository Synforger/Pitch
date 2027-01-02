#!/usr/bin/env python3
"""Judge a payload sent to a named destination the way a push is judged.

A service or a host has no folder to tell which area it sits in, so where each destination sits
is declared per machine in `$GUARD_CONFIG_DIR/destinations.txt`, one line per destination, the
first match winning:

    <pattern>   <area> [+<area>]... | outside | block | unmarked   [order]

The pattern is a glob over the destination's name: a tool name (`mcp__*drive*`, `Artifact`) or
`host:<host name>` for a network send (`host:*.example.com`). `block` refuses every send to it,
whatever it carries; a call that only reads through it still passes, except at an endpoint of this
machine (`local:`), where a block refuses reads too. A line naming an unknown area stops every send until it is fixed.

A `+<area>` word after the line's area lets the destination take that area's text too: an area
within the line's own, whose text is then judged there as it would be at a destination inside it
(its documents and its identifier shapes pass; those of every other area within still do not). It
widens what may be sent there and nothing else: who reads inside by reaching the destination, and
which word list it gets, stay the line's area's. One naming anything but an area within the line's
own, standing after `order`, or on an `outside`, `block`, `unmarked` or `repo:` line stops every
send until it is fixed. In an area's own destinations.txt such a word is left out and named
(`corpus-scan.py --settings`), and the rest of its line is read.

An endpoint of this machine may be given to someone instead. `local:<port><path> <area>` is the area's:
besides the scan of what a call sends there, the entry guard counts every call that reaches it, a read
or a send, as reading inside the area, as it counts a file read in the area's folder.
`local:<port><path> unmarked` is written only by a session that has read inside no area, counting the
call itself: what it holds is read by everyone and marks nobody. `unmarked` stands only on a `local:`
line, and nothing sent there is scanned. The entry guard judges both (agent-hooks' local_doors.py).

A third word `order` holds the destination's sends until the operator orders each one: the entry
point that sees the call decides whether it was ordered (agent-hooks' order.py). Reading through it
and drafting in it need no order. What reaches people there passes the operator's eyes first (the
shown call, or the draft the operator sends), so its payload gets the word list and not the
private-document scan: the operator reads the text that goes, and the words the agent may write
without knowing (a handle, a name) are still stopped. `block order` and any other third
word stop every send until the line is fixed.

On a `repo:` line `order` means something else: a push that rewrites that repository's history
(`--force`, `--force-with-lease`, `+<refspec>`, a force set in a config) passes only on the
operator's approval, shown in a ```guard block; every other push goes as before. Both entry points
see it: area-guard.py before the command runs, and the pre-push hook for a force it did not see.

A host written as a number (a decimal IPv4 address, an IPv6 one in any spelling) is also read as
the address it is, and so is a `host:` line written as one. That reading only blocks: where the
first line naming the address is a `block`, the send is blocked; it never places a send in an area.

A destination no line names is undeclared and passes unscanned: the guard stops what it knows
leaves an area, and a server or a service at work (a build machine, an internal API) is not
stopped for being unlisted. What publishes to the internet or to a personal account is outside
every area without a line (DEFAULTS: the Artifact tools, the same tools served over MCP
(`mcp__claude-artifacts__*`), WebFetch, WebSearch, claude.ai's connectors, RemoteTrigger, DesignSync and
SendToProject); a line in the file overrides it. A WebFetch is named by the host it reads
(`host:<host>`) when a `host:` line names that host, so a site sits where its line puts it: the
company's own pages take the company's words (`host:*.example.com company`).

The pattern `browser:<host>` names the page a browser tool types into (see agent-hooks'
outgoing.py): `browser:*.example.com company`. The pattern `app:<name>` names an application an
`osascript` script sends Apple events to, in lower case: `app:calendar personal`.

The pattern `file:<path>` names a file the agent leaves on this machine for the operator to hand to
people (`file:~/handout/* company`; `~` stands for the home folder, and `*` reaches into
subfolders). The entry point judges a file tool's write there before it is made, and every file
there that changed during any other call after it (agent-hooks' handed.py). What lands there
reaches people through the operator's hands, so it gets the destination's word list and not the
private-document scan, as a send held to `order` does.

A `file:` line ending with `copies` is held to the private documents and the identifier shapes as
well: `file:<path> <area> copies`. The area is who the files are handed to: its text and that of the
areas around it pass, the text of every other area does not. `@here` in the area's place
(`file:~/org/*/handout/* @here copies`) stands for the innermost area holding the file's folder, so
one line serves a folder of the same name in every area; a file it matches that no area holds is
refused until the line is fixed. A refusal under such a line names the file and the line numbers,
never the words, the text or another area. `@here` and `copies` are read in the machine's own
destinations.txt only.

The payload is compared by the private-document scan (`corpus-scan.py --dest-area`) with the
areas the destination sits outside of; a destination outside every area also gets the word-list
scan (`anon-scan.sh`), as a public repository does, and one inside an area gets that area's own
word list when the machine keeps one next to the master (`company.txt` beside `master.txt`).

A company's name is public, and is on the word list all the same. In a web search and a fetch
(`--web-lookup`) a hit of the word list whose whole text is a line of public-names.txt, beside
destinations.txt, is not counted. A longer hit, a hit of any other word and the private-document
scan stand as for every other send.

The ids a call names objects of the service by (`--handles`: the file to read, the page to write
to) are not text it carries there: the service already holds what they name. They get the word
list and not the private-document scan, which would take an id a private document links to for a
run of that document.

Usage:
    send-scan.py --dest NAME --text FILE [--handles FILE] [--reading] [--web-lookup]
                                           exit 0 passes, 1 refuses (one line why), 2 cannot judge
    send-scan.py --where NAME              print where NAME sits: an area, outside, block or undeclared
                                           (followed by ` order` when its sends need one)
    send-scan.py --file-patterns           print the `file:` patterns of the lines, one per line

Another session of the operator's agents is a destination too, and no line declares it: it sits in
the areas it has read inside, which the entry point that knows the sessions passes
(`--session-areas`, see agent-hooks' peers.py). Its payload gets the private-document scan and no
word list, since only the operator's agents read it:

    send-scan.py --dest NAME --text FILE --session-areas AREAS   AREAS joined by commas, empty for none
                 [--session-takes AREAS]   of them, the areas whose text it takes though they lie around the one it sits in
"""

from __future__ import annotations

import fnmatch
import importlib.util
import os
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "_common"))
# Where the settings the entry guard owns are read (intake.txt, loaded where a `copies` file is judged).
sys.path.append(str(HERE.parents[1] / "agent-hooks/claude-code"))
import guard_places  # noqa: E402
import host_numbers  # noqa: E402
import words_file  # noqa: E402
sys.path.insert(0, str(HERE))
from name_scan import NameScan  # noqa: E402
from later import later_pattern  # noqa: E402

DESTINATIONS = guard_places.setting("destinations.txt")
# Names anyone may read, one a line: not counted by the word list in a web search or a fetch.
PUBLIC_NAMES = guard_places.setting("public-names.txt")
CORPUS = HERE.parent / "corpus/corpus-scan.py"
ANON = HERE.parent / "words/anon-scan.sh"
# The operator's word lists: master.txt, and one per area that has its own readers (`company.txt`
# for the company, which works under real names but keeps the operator's handles out).
WORD_LISTS = guard_places.words_folder()
OUTSIDE = "outside"
BLOCK = "block"
UNMARKED = "unmarked"
UNDECLARED = "undeclared"
ORDER = "order"
# The tool that notifies the operator's own devices.
OPERATOR_NOTICE = "PushNotification"
#: How a sample reaches a session outside the area it is about, said where a message to one is refused.
SAMPLE_WAY = ("A sample is written from the start outside the area, by a session that has read nothing of it; a real "
              "file with its content taken out goes only after the operator has looked at it and said it may")
# The names of the host this machine is.
LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1", "0.0.0.0"})
# On a `file:` line alone: the third word that holds its files to the private documents too, and the
# word in the area's place that stands for the innermost area holding the file.
COPIES = "copies"
HERE_AREA = "@here"
# Pictures, video and sound: what they show and say is not read, so one with no text to take out is
# handed on under a `copies` line too. Every other file with none is refused there.
MEDIA_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic", ".heif", ".tif", ".tiff",
                            ".bmp", ".ico", ".mp4", ".mov", ".m4v", ".webm", ".avi", ".mkv", ".wav",
                            ".mp3", ".m4a", ".aac", ".flac", ".ogg"})
# How many word-list hits a refusal shows; the rest are counted.
SHOWN_HITS = 5
# How a zip starts: the word-list scan reads a file that does as an archive, and one with a NUL as bytes.
ZIP_START = "PK\x03\x04"
# The seconds the private-document scan is given: corpus-scan.py waits for a walk only in what is
# left of them (--budget), so a scan that first reads many changed documents still answers in time.
DOCUMENT_SCAN_SECONDS = 120
# Destinations outside every area with no line in destinations.txt: they publish to the internet
# (a search, a fetched URL) or to the operator's personal account on claude.ai. The Artifact tools
# reach a session either built in or through an MCP server of their own, under either spelling.
# word_table.py names the same patterns.
class Line(NamedTuple):
    """One destination line: its pattern, where it sits, whether its sends need the operator's order,
    the areas within that place whose text it takes too, and whether it ends with `copies`."""
    pattern: str
    target: str
    ordered: bool = False
    taken: tuple[str, ...] = ()
    copies: bool = False


DEFAULTS = [Line(pattern, OUTSIDE) for pattern in (
    "Artifact*", "mcp__claude[-_]artifacts__*", "WebFetch", "WebSearch", "mcp__claude_ai_*",
    "RemoteTrigger", "DesignSync", "SendToProject")]


# Names for what stays on this machine: a service on the loopback host (`local:<port><path>`), a
# tmux session typed into (`tmux:<session>`) and a file left for the operator (`file:<path>`).
# Nothing leaves the machine through them, so a catch-all line (`* outside`) does not reach them:
# only a line that names the kind does.
FILE = "file:"
HOST = "host:"
LOCAL = "local:"
# The host of a `host:` or `browser:` name that ends in the dot of the DNS root.
ROOT_DOT = later_pattern(r"(?i)^((?:host|browser):(?:\[[^\]]*\]|[^:/]*?))\.+(?=$|[:/])")
ON_THIS_MACHINE = (LOCAL, "tmux:", FILE)


def file_name(path: Path) -> str:
    """The destination name of a file: `file:` and its path, the home folder spelled `~`."""
    home = Path.home()
    return f"{FILE}~/{path.relative_to(home)}" if home in path.parents else f"{FILE}{path}"


def lines_as_written() -> list[list[str]]:
    """The words of each line of the machine's destinations.txt and of every area's own, without
    judging them: a cheap look, made on every call, for whether the call has to be read at all."""
    files = [DESTINATIONS]
    areas = guard_places.setting("areas")
    if areas.is_dir():
        files += [d / "destinations.txt" for d in areas.iterdir() if d.is_dir() and not d.name.startswith((".", "_"))]
    found = []
    for path in files:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        found += [words for line in lines if (words := line.split("#", 1)[0].split())]
    return found


def file_patterns() -> list[str]:
    """The `file:` patterns of the lines, as written: whether any file is a destination at all, asked
    before every call's writes are looked at. Where a matching file sits is decided by find()."""
    return [words[0] for words in lines_as_written() if words[0].lower().startswith(FILE)]


def gives_local_endpoints() -> bool:
    """Whether any line gives an endpoint of this machine to an area or to `unmarked`."""
    return any(len(words) > 1 and words[0].lower().startswith(LOCAL) and words[1] not in (BLOCK, OUTSIDE)
               for words in lines_as_written())


def file_matches(name: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(name.lower(), p.lower()) for p in patterns)


def may_hold_files(folder: Path, patterns: list[str]) -> bool:
    """Whether a file under `folder` can match one of the `file:` patterns, told by each pattern's
    text up to its first wildcard: a cheap look before a folder is walked."""
    under = f"{file_name(folder)}/".lower()
    fixed = (re.split(r"[*?\[]", pattern.lower(), maxsplit=1)[0] for pattern in patterns)
    return any(under.startswith(start) or start.startswith(under) for start in fixed)


def has_copies_lines() -> bool:
    """Whether any `file:` line ends with `copies`: a cheap look before a command is read for it."""
    return any(words[0].lower().startswith(FILE) and COPIES in words[2:] for words in lines_as_written())


def compares_copies(name: str) -> bool:
    """Whether the line a destination matches ends with `copies`. A declaration that cannot be read
    says True: nothing is known to pass there."""
    try:
        return placed(name)[3]
    except Broken:
        return True


def refuses_unread(name: str, path: Path) -> bool:
    """Whether a file with no text to take out may not be handed on as `name`."""
    return path.suffix.lower() not in MEDIA_SUFFIXES and compares_copies(name)


class Broken(Exception):
    """destinations.txt (or areas.txt) cannot be read as written."""


_CORPUS = None


def corpus_module():
    """corpus-scan.py, loaded once: it reads the areas and their own settings."""
    global _CORPUS
    if _CORPUS is None:
        spec = importlib.util.spec_from_file_location("corpus_scan", CORPUS)
        _CORPUS = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_CORPUS)
    return _CORPUS


def area_roots() -> dict[str, list[Path]]:
    """The folders of each area, by name; none when the machine has no areas.txt."""
    areas = guard_places.setting("areas.txt")
    try:
        return corpus_module().load_areas(areas) if areas.is_file() else {}
    except ValueError as error:
        raise Broken(str(error)) from error


def area_names() -> set[str]:
    return set(area_roots()) - corpus_module().UNSCANNED


def words_hint() -> str:
    """The line a word-list refusal shows under its hits: the word table to read (words_file.hint)."""
    try:
        named = corpus_module().load_areas(guard_places.setting("areas.txt"))
    except Exception:  # noqa: BLE001 — areas that cannot be read place no session; the line names the folder
        named = None
    return words_file.hint(named)


def rules() -> list[Line]:
    """The destination lines, in the order they are tried."""
    areas = area_roots()
    module = corpus_module()
    known = set(areas) - module.UNSCANNED
    out = []
    machine = DESTINATIONS.read_text(encoding="utf-8").splitlines() if DESTINATIONS.is_file() else []
    for n, line in enumerate(machine, start=1):
        words = line.split("#", 1)[0].split()
        if not words:
            continue
        words, taken, refused = module.destination_takes(words, areas)
        if len(words) not in (2, 3) or words[1] not in {OUTSIDE, BLOCK, UNMARKED, HERE_AREA, *known}:
            raise Broken(f"{DESTINATIONS}:{n} is not `<pattern> <area|outside|block|unmarked> [+<area>]... [order]` "
                         f"with a known area")
        if refused:
            raise Broken(f"{DESTINATIONS}:{n}: {refused[0]}")
        copies = words[2:] == [COPIES]
        if (copies or words[1] == HERE_AREA) and not (
                copies and words[0].lower().startswith(FILE) and words[1] not in (OUTSIDE, BLOCK, UNMARKED)):
            raise Broken(f"{DESTINATIONS}:{n}: `{COPIES}` ends only a `{FILE}` line naming an area or `{HERE_AREA}`, "
                         f"and `{HERE_AREA}` stands only on such a line")
        ordered = len(words) == 3 and not copies
        if words[1] == UNMARKED and (ordered or not words[0].lower().startswith(LOCAL)):
            raise Broken(f"{DESTINATIONS}:{n}: `unmarked` stands only on a `local:` line, with no third word")
        if ordered and words[2] != ORDER:
            raise Broken(f"{DESTINATIONS}:{n} ends with `{words[2]}`: the only third word is `order`")
        if ordered and words[1] == BLOCK:
            raise Broken(f"{DESTINATIONS}:{n} is `block order`: a blocked destination takes no send to order")
        out.append(Line(words[0], words[1], ordered, taken, copies))
    # Then the lines each area keeps for itself (areas/<area>/destinations.txt): a destination it
    # places inside itself or blocks, ahead of the defaults. A line reaching outside is not read.
    if module.area_folders():
        try:
            out += [Line(*row) for row in
                    module.kept_destinations(module.load_areas(guard_places.setting("areas.txt")))]
        except ValueError as error:
            raise Broken(str(error)) from error
    return out


def undotted(name: str) -> str:
    """The name without the dot of the DNS root at the end of its host: `host:example.com.` is the machine
    `host:example.com` is."""
    return ROOT_DOT.sub(r"\1", name)


def remote_place(name: str) -> tuple[str, str | None]:
    """For `host:<host>:<path>` (a send to a path on another machine): (`host:<host>`, the area of
    the innermost root on that machine holding the path, or None). Anything else: (name, None)."""
    if not name.lower().startswith("host:") or name.count(":") < 2:
        return name, None
    host, _, path = name[len("host:"):].partition(":")
    spec = importlib.util.spec_from_file_location("corpus_scan", CORPUS)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    areas = guard_places.setting("areas.txt")
    try:
        remote = module.load_remote_areas(areas) if areas.is_file() else []
    except ValueError as error:
        raise Broken(str(error)) from error
    return f"host:{host}", module.remote_area(host, path, remote)


def find(name: str) -> tuple[str, bool]:
    """(where name sits, whether its sends need the operator's order), as placed() decides them."""
    return placed(name)[:2]


def placed(name: str) -> tuple[str, bool, tuple[str, ...], bool]:
    """(where name sits, whether its sends need the operator's order, the areas within that place
    whose text it takes too, whether its line ends with `copies`): the first line that matches.
    A path on another machine sits in the area of the root holding it; its order, and where a path
    in no root sits, come from the machine's own line (`host:<host>`). What that leaves open is
    blocked when the address the name is a spelling of is (blocked_by_number)."""
    name = undotted(name)
    machine, area = remote_place(name)
    lines = rules() + DEFAULTS
    line = first_line(machine, lines)
    target = area_holding(name) if line.target == HERE_AREA else line.target
    if area is not None:
        # The line's `+` words are about the line's own area: a root in another one takes none.
        return area, line.ordered, line.taken if area == target else (), False
    if target != BLOCK and blocked_by_number(name, lines):
        return BLOCK, False, (), False
    return target, line.ordered, line.taken, line.copies


def area_holding(name: str) -> str:
    """The area `@here` stands for: the innermost one holding the folder of the file `name`."""
    module = corpus_module()
    folder = Path(os.path.expanduser(name[len(FILE):])).parent
    found = module.innermost(folder, area_roots()) - module.UNSCANNED
    if len(found) != 1:
        count = "no area holds" if not found else "more than one area holds"
        raise Broken(f"{DESTINATIONS}: a `{HERE_AREA}` line matches {name}, but {count} its folder")
    return found.pop()


def first_line(name: str, lines: list[Line]) -> Line:
    """The first line matching name as it is written; an undeclared one when none does."""
    kind = next((k for k in ON_THIS_MACHINE if name.lower().startswith(k)), None)
    for line in lines:
        if kind and not line.pattern.lower().startswith(kind):
            continue
        if fnmatch.fnmatchcase(name.lower(), line.pattern.lower()):
            return line
    return Line("", UNDECLARED)


def blocked_by_number(name: str, lines: list[Line]) -> bool:
    """Whether a name is a spelling of an address whose first line is a block (host_numbers)."""
    if not name.lower().startswith(HOST):
        return False

    def names_it(pattern: str, number) -> bool:
        if pattern.lower().startswith(HOST):
            return host_numbers.matches(pattern[len(HOST):], number)
        return fnmatch.fnmatchcase(f"{HOST}{number}", pattern.lower())

    return any(next((target for pattern, target, *_ in lines if names_it(pattern, number)), None) == BLOCK
               for number in host_numbers.of_destination(name[len(HOST):]))


def host_named(name: str) -> bool:
    """Whether a `host:` line names this host (`host:<host>`). A fetch is named by the host it
    reads only then: a line for every destination (`*`) or for the tool itself does not move it."""
    name, lines = undotted(name), rules()
    return any(p.lower().startswith(HOST) and fnmatch.fnmatchcase(name.lower(), p.lower()) for p, *_ in lines) \
        or blocked_by_number(name, lines)


def where(name: str) -> str:
    return find(name)[0]


def stays_here(name: str) -> bool:
    """Whether a name no line places reaches no one but this machine and its operator: a local endpoint, an
    application an `osascript` drives, the loopback host, or a notification to the operator's own devices."""
    if name == OPERATOR_NOTICE:
        return True
    kind, _, rest = name.lower().partition(":")
    if kind in ("local", "app"):
        return True
    return kind in ("host", "browser") and rest.split(":", 1)[0] in LOOPBACK


def named_above(name: str) -> tuple[str, str] | None:
    """For a host under one a line names (`host:<labels>.<host>`, `browser:` alike) that no line places
    itself: (the named host's name, the labels above it). The labels are words sent to that host."""
    kind, _, host = undotted(name).partition(":")
    parts = host.split(".")
    if kind not in ("host", "browser") or ":" in host or all(part.isdigit() for part in parts):
        return None
    patterns = [line.pattern.lower() for line in rules() if line.pattern.lower().startswith(f"{kind}:")]
    for at in range(1, len(parts) - 1):
        parent = f"{kind}:{'.'.join(parts[at:])}"
        if any(fnmatch.fnmatchcase(parent.lower(), pattern) for pattern in patterns):
            return parent, ".".join(parts[:at])
    return None


def machine_areas(name: str, read_inside: list[str]) -> str:
    """The areas of `read_inside` that have a folder on the machine `host:<host>` names (areas.txt), joined
    by commas: a send there is judged as one into them, not out of every area."""
    areas = guard_places.setting("areas.txt")
    if not (name.lower().startswith(HOST) and areas.is_file()):
        return ""
    host = name[len(HOST):].split(":", 1)[0].lower()
    try:
        roots = corpus_module().load_remote_areas(areas)
    except ValueError as error:
        raise Broken(str(error)) from error
    return ",".join(sorted({area for area, machine, _ in roots if machine == host and area in read_inside}))


def other_boundaries(read_inside: list[str], text: str) -> list[int]:
    """The lines of a text that carry a name, or an identifier shape, of a boundary its reader has not read
    inside: what a file handed on may not say, whether or not a word list holds it."""
    module = corpus_module()
    source = guard_places.setting("areas.txt")
    if not source.is_file() or not (areas := module.load_areas(source)):
        return []
    unknown = module.unknown_areas(read_inside, areas)
    known = {shape.pattern for name in areas if name not in unknown and name not in module.UNSCANNED
             for shape in module.patterns(name, areas)}
    shapes = [shape for name in unknown for shape in module.patterns(name, areas) if shape.pattern not in known]
    shapes += [module.name_shape(word) for _, word in module.named_areas(text, read_inside)]
    return [number for number, line in enumerate(text.splitlines(), start=1)
            if any(shape.search(line) for shape in shapes)]


def needs_order(name: str) -> bool:
    return find(name)[1]


def judge(name: str, payload: Path, reading: bool = False, handles: Path | None = None,
          web_lookup: bool = False, read_inside: tuple[str, ...] = (), attached: Path | None = None) -> tuple[int, str]:
    """(exit status, the line why) for a payload bound for `name`. A reading call to a destination
    blocked for sending is judged as outside every area: reading through it still works, except at
    an endpoint of this machine (`local:`), which a block closes to reads as well. `handles`
    holds the ids the call names the service's objects by: read against the word list only.
    `web_lookup` says the call is a web search or a fetch: the public names pass the word list.
    `read_inside` are the areas the sending session has read inside: with one, a name no line places is
    judged as outside every area (or as into the areas with a folder on that machine)."""
    try:
        destination, held, taken, copies = placed(name)
    except Broken as broken:
        return 2, f"{broken}; nothing is sent until it is fixed"
    if copies:
        return judge_copies([(name, payload)])
    unnamed = ""
    if destination == UNDECLARED and read_inside and not stays_here(name):
        known = [n for n in read_inside if n in area_names()]
        if known:
            try:
                destination = machine_areas(name, known) or OUTSIDE
            except Broken as broken:
                return 2, f"{broken}; nothing is sent until it is fixed"
            unnamed = f" (no line names {name}, and this session has read inside {', '.join(known)})"
    if destination in (UNDECLARED, UNMARKED):
        return 0, ""      # who may write an `unmarked` one is the entry guard's to judge: it knows the session
    if destination == BLOCK and name.lower().startswith(LOCAL):
        # An endpoint of this machine answers whatever it holds: a list it serves, a screen it
        # streams. Reading it is an action there, so a blocked one is closed to reads too.
        return 1, f"{name} is blocked for sending and reading ({DESTINATIONS}): it is an endpoint of this machine"
    if destination == BLOCK and reading:
        destination = OUTSIDE
    if destination == BLOCK:
        return 1, f"{name} is blocked for sending ({DESTINATIONS}); reading through it still works"
    place = place_named(destination)
    env = dict(os.environ)
    words = word_env(destination)
    if destination != OUTSIDE:
        env.update(words or {})      # the document scan reads an area's own list too
    # What the operator reads before it reaches people (a call shown for an order, a draft the operator
    # sends, a file the operator hands over) is not compared with the documents. A reading call passes
    # without an order and nobody sees it first, so it is.
    seen_first = (held and not reading) or name.lower().startswith(FILE)
    dest_area = "OUTSIDE" if destination == OUTSIDE else destination
    # The private-document scan runs beside the word list, so a send waits for the slower of the two and
    # not for both. Its answer is read after the word list's, which is the one told when both refuse.
    beside = None if seen_first else DocumentScan(dest_area, payload, env, taken)
    if words is not None:
        master = guard_places.master_words()
        passed = ["--pass-words", str(PUBLIC_NAMES)] if web_lookup and PUBLIC_NAMES.is_file() else []
        # Where no line names the destination only a hit refuses: a machine that keeps no list has none to give.
        has_list = Path({**env, **words}.get("ANON_WORDS_FILE") or master).is_file()
        status, printed = word_list(name, [payload, handles], {**env, **words}, passed) \
            if has_list or not unnamed else (0, "")
        if status and beside:
            beside.drop()
        if status == 2:
            return status, printed
        if status:
            # Which word was hit, ahead of the one line why, as the private-document scan does: the
            # agent that wrote it rewrites that word, not a guess at it.
            for line in word_hits(printed, payload, handles):
                print(f"    {line}", file=sys.stderr)
            print(f"    {words_hint()}", file=sys.stderr)
            return 1, flagged_why(name, place) + unnamed
    if seen_first:
        # The operator's eyes hold the documents for the words of the call, and the word list is checked above. What
        # a file of it holds is on no screen, so that is compared; a `file:` place takes files the operator hands on.
        if attached is None or name.lower().startswith(FILE):
            return 0, ""
        payload = attached
    status, why = documents(name, place, dest_area, payload, env,
                            f"Replace the text, or declare where it sits in {DESTINATIONS}", taken, scan=beside)
    return status, why + unnamed if why else why


def place_named(destination: str) -> str:
    return "outside every area" if destination == OUTSIDE else f"in {destination}"


def flagged_why(name: str, place: str) -> str:
    """The line why of a word-list hit at a destination its line places."""
    return f"not sent to {name} ({place}): it carries a flagged identifier (word list)"


def word_env(destination: str) -> dict[str, str] | None:
    """What the word-list scan of a send to `destination` takes from the environment beyond this process's own,
    or None where no list is read there. A destination outside every area gets the operator's word list; one
    inside an area gets that area's own list when the machine has one (a service the company reads takes real
    names, not the operator's handles), and none otherwise."""
    area_words = WORD_LISTS / f"{destination}.txt" if destination != OUTSIDE else None
    given = os.environ.get("ANON_WORDS_FILE")
    if area_words is not None and area_words.is_file():
        return {"ANON_WORDS_FILE": str(area_words)}
    if destination != OUTSIDE:
        return {} if given == str(area_words) else None
    # Outside, the folder the call is typed in does not choose the list (its `guard.wordlist` would).
    master = guard_places.master_words()
    return {"ANON_WORDS_FILE": str(master)} if not given and master.is_file() else {}


def word_list(name: str, paths: list[Path | None], env: dict, passed: list[str] = (),
              unread: list[str] | None = None) -> tuple[int, str]:
    """The word-list scan of `paths` (the None ones left out): (0, "") clean or no scanner here,
    (1, what it printed) a hit or a file it could not read, (2, the line why) when it could not judge. With `unread`,
    the lines in which it says what it could not read are added to it."""
    if not ANON.is_file():
        return 0, ""
    import subprocess   # loaded where it is used: the agent's entry guard reads this file on every call
    try:
        r = subprocess.run(["bash", str(ANON), *passed], capture_output=True, text=True, timeout=60,
                           env={**env, "ANON_SHOW_MATCH": "1",
                                "ANON_SCAN_PATHS": "\n".join(map(str, filter(None, paths)))})
    except subprocess.TimeoutExpired:
        return 2, (f"not sent to {name}: the word-list scan did not finish within 60s -- refused "
                   f"because it could not be judged in time, not because of what it found")
    except OSError as error:
        return 2, f"not sent to {name}: the word-list scan could not run ({error})"
    if r.returncode not in (0, 1):
        why = (r.stderr.strip().splitlines() or ["no reason given"])[-1].removeprefix("anon-scan: ")
        return 2, f"not sent to {name}: the word-list scan could not judge it ({why})"
    if r.returncode and unread is not None:
        unread += [line for line in r.stderr.splitlines() if "NOT scanned" in line]
    return r.returncode, r.stdout if r.returncode else ""


def word_hits(printed: str, payload: Path, handles: Path | None) -> list[str]:
    """The word-list scan's hits (`<file>:<line>:<word>\t<text around it>`, ANON_SHOW_MATCH) as
    lines naming the word and where it sits in what is sent, the first SHOWN_HITS of them."""
    found = []
    for line in printed.splitlines():
        for label, source in ((f"{payload}:", "line"), (f"{handles}:", "id on line") if handles else (None, None)):
            if label and line.startswith(label):
                where, _, rest = line[len(label):].partition(":")
                word, _, around = rest.partition("\t")
                found.append(f"{source} {where}: word list {word!r} in {around[:80]!r}")
                break
    shown = found[:SHOWN_HITS]
    return shown + ([f"... and {len(found) - SHOWN_HITS} more"] if len(found) > SHOWN_HITS else [])


def scan_said(printed: str, unread: list[str], payload: Path) -> tuple[list[str], bool]:
    """(the word-list scan's hits in the payload, each from the place it names on, and whether the scan did not read
    it as the text it is: it said it could not, or it hit a part of it as of an archive)."""
    text, part = f"{payload}:", f"{payload}!"
    lines = printed.splitlines()
    hits = [line[len(text):] for line in lines if line.startswith(text)]
    return hits, any(line.startswith(part) for line in lines) or any(line.startswith((text, part)) for line in unread)


class DocumentScan:
    """The private-document scan (corpus-scan's `--text`) of a payload bound for `dest_area`, started
    at once. `answer()` waits for it, up to DOCUMENT_SCAN_SECONDS from its start."""

    def __init__(self, dest_area: str, payload: Path, env: dict, taken: tuple[str, ...] = (),
                 apart: Path | None = None, into: Path | None = None) -> None:
        import subprocess
        import time
        takes = ["--takes", ",".join(taken)] if taken else []
        takes += ["--apart", str(apart)] if apart else []
        takes += ["--into", str(into)] if into else []
        self.ends = time.monotonic() + DOCUMENT_SCAN_SECONDS
        self.error: OSError | None = None
        try:
            self.process = subprocess.Popen(
                ["python3", str(CORPUS), "--text", str(payload), "--dest-area", dest_area,
                 *takes, "--budget", str(DOCUMENT_SCAN_SECONDS)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        except OSError as error:
            self.process, self.error = None, error

    def answer(self) -> tuple[int, str]:
        """(exit status, what it said on stderr). Raises TimeoutExpired or OSError."""
        import subprocess
        import time
        if self.process is None:
            raise self.error
        try:
            _, said = self.process.communicate(timeout=max(0.0, self.ends - time.monotonic()))
        except BaseException:
            self.process.kill()
            self.process.communicate()
            raise
        return self.process.returncode, said

    def drop(self) -> None:
        """Lets the scan finish and leaves its answer unread: it may be writing the tables."""
        import subprocess
        try:
            self.answer()
        except (OSError, subprocess.TimeoutExpired):
            pass


def documents(name: str, place: str, dest_area: str, payload: Path, env: dict, remedy: str,
              taken: tuple[str, ...] = (), hits: list[str] | None = None,
              apart: Path | None = None, scan: DocumentScan | None = None,
              into: Path | None = None) -> tuple[int, str]:
    """The private-document scan of a payload bound for a place in `dest_area` (corpus-scan's
    `--dest-area`: an area, several joined by commas, or OUTSIDE), which takes the text of the
    areas `taken` too (`--takes`). `apart` lists the files of the payload that go into an intake box
    (corpus-scan's `--apart`), `into` the folders its lines are written into (`--into`). With a list in `hits`, the lines the scan found go there and
    nothing it says is shown: they name the words and the areas. `scan` is the scan of this payload
    where it was started already."""
    import subprocess
    try:
        status, printed = (scan or DocumentScan(dest_area, payload, env, taken, apart, into)).answer()
    except subprocess.TimeoutExpired:
        return 2, (f"not sent to {name}: the private-document scan did not finish within {DOCUMENT_SCAN_SECONDS}s -- "
                   f"refused because it could not be judged in time (often many documents "
                   f"changed since the last look, read first), not because of what it found")
    except OSError as error:
        return 2, f"not sent to {name}: the private-document scan could not run ({error})"
    if status == 1:
        # Which run was hit, as the scan found it, ahead of the one line why: whoever wrote the
        # payload rewrites that run, not a guess at it.
        for line in printed.splitlines():
            if line.startswith("    "):
                if hits is None:
                    print(line, file=sys.stderr)
                else:
                    hits.append(line)
        return 1, (f"not sent to {name} ({place}): it carries text from a private area the destination "
                   f"is outside of. {remedy}")
    if status != 0:
        said = (printed.strip().splitlines() or [""])[-1].removeprefix("[corpus] ") if hits is None else ""
        return 2, f"not sent to {name}: the private-document scan could not judge it" + (f" ({said})" if said else "")
    return 0, ""


def box_compared(folder: Path, boundary: str) -> bool:
    """Whether a `copies` line holds what goes into the folder and hands it to `boundary`. True for a
    destinations.txt that cannot be read: nothing is written or sent then, and what judges a file says why."""
    try:
        target, _, _, copies = placed(file_name(folder / "any-file"))
    except Broken:
        return True
    return copies and target == boundary


def area_places() -> list[tuple[str, Path]]:
    """(name, root) for every root of the areas."""
    return [(name, root) for name, roots in area_roots().items() for root in roots]


def box_globs(name: str, boundary: str) -> tuple[str, ...] | None:
    """Where the file `name` goes into an intake box of `boundary` that takes files (intake.txt), the globs of
    the documents that are nobody's own work; else None. None for a table that cannot be read too: nothing is
    left out of a comparison on its word."""
    table = guard_places.setting("intake.txt")
    if not table.exists():
        return None
    import intake_boxes
    try:
        boxes = intake_boxes.IntakeBoxes.load(table)
    except intake_boxes.IntakeBroken:
        return None
    takes = boxes.takes(Path(os.path.expanduser(name[len(FILE):])), boundary, area_places(), box_compared)
    return tuple(boxes.not_own) if takes else None


def unusable_boxes() -> list[str]:
    """Why, for each line of intake.txt that takes nothing (corpus-scan.py --settings)."""
    table = guard_places.setting("intake.txt")
    if not table.exists():
        return []
    import intake_boxes
    try:
        return intake_boxes.IntakeBoxes.load(table).faults(area_places(), box_compared)
    except (intake_boxes.IntakeBroken, Broken) as broken:
        return [str(broken)]


def around_areas(target: str, areas: dict[str, list[Path]]) -> list[str]:
    """The areas lying around `target`, whose text and names what is handed to it may carry."""
    module = corpus_module()
    return [n for n in areas if n != target and n not in module.UNSCANNED and module.outer(n, target, areas)]


_NAME_SCANS: dict[tuple[str, tuple[str, ...]], NameScan] = {}


def recipient_scan(name: str) -> NameScan:
    """The names and identifier shapes a file handed on as `name` may not carry: those of every area
    but its recipient's, the areas around it and those its line takes. A name a `_shows` line tells
    any session is none of them."""
    target, _, taken, _ = placed(name)
    if (target, taken) not in _NAME_SCANS:
        module = corpus_module()
        areas = area_roots()
        passing = {target, *taken, *around_areas(target, areas)}
        checked = [n for n in areas if n not in module.UNSCANNED and n not in passing]
        words = module.area_words(areas)
        shown = module.load_shown(words)
        names = [(word, module.name_shape(word))
                 for area in checked for word in sorted(words.get(area, set()) - shown.get(area, set()))]
        try:
            shapes = [re.compile(shape.pattern, shape.flags | re.MULTILINE)
                      for area in checked for shape in module.patterns(area, areas)]
        except SystemExit:
            raise Broken("an identifier shape of patterns/ does not compile") from None
        allowed = module.read_lines(guard_places.setting("allow.txt")) \
            + [phrase for area in checked for phrase in module.kept_allowed(area, areas)]
        _NAME_SCANS[target, taken] = NameScan(names, shapes, allowed)
    return _NAME_SCANS[target, taken]


def wrong_place_hint() -> str:
    """What a refusal adds about where the file belongs: the folder a `copies` line keeps for each
    area (`@here`), by the name the line gives it; nothing when no line has one."""
    for words in lines_as_written():
        if not (words[0].lower().startswith(FILE) and words[1:2] == [HERE_AREA] and COPIES in words[2:]):
            continue
        parts = words[0][len(FILE):].split("/")
        folder = parts[-2].strip("*") if len(parts) > 1 else ""
        if folder and not re.search(r"[*?\[]", folder):
            return f" -- put it in the `{folder}` folder of your own tier"
    return ""


def folder_written(name: str) -> str:
    """The folder the file of a destination name is written into, which its relative paths are read from; ""
    for a name that is no file of this machine."""
    written = os.path.expanduser(name[len(FILE):]) if name.lower().startswith(FILE) else ""
    return os.path.dirname(written) if os.path.isabs(written) else ""


def judge_copies(files: list[tuple[str, Path]], sources: dict[Path, Path] | None = None) -> tuple[int, str]:
    """(exit status, the line why) for files a `copies` line holds, each as (destination name, a file
    holding its text). `sources` names, by that text file, the file a `cp`, `mv`, `ditto` or `install`
    takes it from. The line why names the files and their line numbers only."""
    return judge_texts([(name, name, payload.read_text(encoding="utf-8", errors="replace"),
                         (sources or {}).get(payload)) for name, payload in files])


def judge_texts(texts: list[tuple[str, str, str, Path | None]], *, every_name: bool = False) -> tuple[int, str]:
    """judge_copies for texts at hand, each as (destination name, how the line why names it, the text,
    the file a copy takes it from). Those handed to one area are scanned together, so a copied folder
    costs one scan. Every file refused is named, whichever area it is handed to; with `every_name`, each
    one that could not be judged too."""
    groups: dict[tuple, list[tuple[str, list[str], Path | None]]] = {}
    folders: dict[tuple, list[str]] = {}
    # hand-over gives thousands of files of one destination: its lines are read once
    places: dict[str, tuple] = {}
    status, said = 0, []
    for name, shown, text, source in texts:
        try:
            if name not in places:
                places[name] = placed(name)
            target, _, taken, _ = places[name]
        except Broken as broken:
            why = f"{broken}; nothing is sent until it is fixed"
            status = 2
            said.append(f"not sent to {shown}: {why}" if every_name else why)
            continue
        lines = text.splitlines()
        key = (target, taken, box_globs(name, target))
        groups.setdefault(key, []).append((shown, lines, source))
        folders.setdefault(key, []).append(folder_written(name))
    hint = ""
    for (target, taken, not_own), members in groups.items():
        found, why = judge_handed(target, taken, members, not_own, folders[target, taken, not_own],
                                  every_name=every_name)
        if found:
            status = max(status, found)
            # where the files belong is said once, after all of them
            if why.endswith(wrong := wrong_place_hint()) and wrong:
                why, hint = why[:-len(wrong)], wrong
            said.append(why)
    return status, "; ".join(dict.fromkeys(said)) + hint


def judge_handed(target: str, taken: tuple[str, ...], members: list[tuple[str, list[str], Path | None]],
                 not_own: tuple[str, ...] | None, folders: list[str] | None = None, *,
                 every_name: bool = False) -> tuple[int, str]:
    """judge_copies for the files handed to the area `target`: its word list, then the documents and
    shapes of every area but it, those around it and those its line takes (`taken`). A file that goes
    into an intake box (`not_own` is then the globs of box_globs) is not compared with itself where it
    already lies (corpus-scan's `--apart`). `folders` is where each file is written (folder_written), in the
    order of `members`.

    Each file is named for what the first scan that hits it says, as it would be judged alone. Status 2
    where a scan could not judge: the line why holds the hits before it all the same, and says why it could
    not, with `every_name` once for each file it left."""
    found = handed_findings(target, taken, members, not_own, folders)
    told: dict[tuple[str, str], list[int]] = {}
    for at, (name, _, _) in enumerate(members):
        if at in found.hits:
            lines, what = found.hits[at]
            told.setdefault((name, what), []).extend(lines)
        elif at in found.unread:
            told.setdefault((name, ""), [])
    said = [told_line(name, what, lines) for (name, what), lines in told.items()]
    if found.unjudged:
        if not said and not every_name:
            return 2, found.why
        label = payload_label([members[at][0] for at in found.unjudged])
        names = dict.fromkeys(members[at][0] for at in found.unjudged)
        said += [found.why.replace(f"not sent to {label}", f"not sent to {name}", 1) for name in names] \
            if every_name else [found.why]
    if not said:
        return 0, ""
    return 2 if found.unjudged else 1, "; ".join(dict.fromkeys(said)) + found.hint


class Findings(NamedTuple):
    """What the scans of files handed to one area say of each, by its place in the list."""
    hits: dict[int, tuple[list[int], str]]  # its lines hit and what it carries, from the first scan that hit it
    unread: set[int]                        # those the word list did not read as the text they are
    unjudged: list[int]                     # those a scan could not judge
    why: str = ""                           # the line why it could not
    hint: str = ""                          # what follows the lines of the hits


def handed_findings(target: str, taken: tuple[str, ...], members: list[tuple[str, list[str], Path | None]],
                    not_own: tuple[str, ...] | None, folders: list[str] | None = None) -> Findings:
    """One scan after another of the files (handed_scans), each on those no scan before it has hit."""
    starts = joined_payload([(name, lines) for name, lines, _ in members])[1]
    done: set[int] = set()
    hits: dict[int, tuple[list[int], str]] = {}
    unread: set[int] = set()
    hint = ""
    for scanned in handed_scans(target, taken, members, not_own, done, folders):
        if scanned.status == 2:
            left = [at for at in range(len(members)) if at not in done]
            return Findings(hits, unread, left, scanned.why, hint)
        unread.update(scanned.unread)
        numbers: dict[int, list[int]] = {}
        for number in sorted({int(line.split(":", 1)[0]) for line in scanned.lines}):
            at = max(index for index, (start, _) in enumerate(starts) if start <= number)
            numbers.setdefault(at, []).append(number - starts[at][0] + 1)
        for at, lines in numbers.items():
            hits[at] = (lines, scanned.what)
            hint = hint or scanned.hint
            done.add(at)
    return Findings(hits, unread, [], "", hint)


class Scanned(NamedTuple):
    """What one scan of handed files says."""
    status: int                 # 0 nothing found, 1 a hit, 2 it cannot judge
    why: str = ""               # the line why it cannot
    lines: list[str] = []       # the payload's lines hit, each from its number on
    what: str = ""              # what a hit says the file carries
    hint: str = ""              # and what follows that
    unread: list[int] = []      # the places in the list of the files not read as the text they are


class Words(NamedTuple):
    """What the word-list scan says of files joined in one payload."""
    status: int                 # 0 nothing found, 1 a hit or something unread, 2 it cannot judge
    why: str = ""               # the line why it cannot
    lines: list[str] = []       # the lines of the joined payload hit, each from its number on
    unread: list[int] = []      # the places in the list of the files not read as the text they are


def reads_otherwise(lines: list[str]) -> bool:
    """Whether a text would be read by the word-list scan as something else than lines: as bytes, where only long
    runs count, or as a zip. Joined with others, it would have them read so too."""
    text = "\n".join(lines)
    return "\0" in text or text.startswith(ZIP_START)


def as_lines(lines: list[str]) -> list[str]:
    """`lines` as the word-list scan reads line by line: a NUL made a space, the start of a zip broken. Every hit then
    has a line, and a short word beside a NUL is found, which a reading as bytes passes over."""
    cleared = [line.replace("\0", " ") for line in lines]
    if cleared and cleared[0].startswith(ZIP_START):
        cleared[0] = "PK  " + cleared[0][len(ZIP_START):]
    return cleared


def scan_words(label: str, members: list[list[str]], words: Path, scratch: Path) -> Words:
    """The word-list scan of the lines of each file, joined in one payload (joined_payload) whose line numbers the
    hits are given in. A file that would be read otherwise than as lines is left blank there and put in a payload of
    its own, read as lines there (as_lines)."""
    joined, starts = joined_payload([("", lines) for lines in members])
    apart = [at for at, lines in enumerate(members) if reads_otherwise(lines)]
    for at in apart:
        first = starts[at][0] - 1
        joined[first:first + len(members[at])] = [""] * len(members[at])
    payloads = [scratch / "words.txt", *(scratch / f"words-{at}.txt" for at in apart)]
    for payload, lines in zip(payloads, [joined, *(as_lines(members[at]) for at in apart)]):
        payload.write_text("\n".join(lines) + "\n", encoding="utf-8", errors="replace")
    complaints: list[str] = []
    status, printed = word_list(label, payloads, {**os.environ, "ANON_WORDS_FILE": str(words)}, unread=complaints)
    if status != 1:
        return Words(status, printed)
    everyone = list(range(len(members)))
    lines, unread = scan_said(printed, complaints, payloads[0])
    unread = everyone if unread else []
    for at, payload in zip(apart, payloads[1:]):
        hits, odd = scan_said(printed, complaints, payload)
        unread += [at] if odd else []
        for hit in hits:
            number, _, rest = hit.partition(":")
            lines.append(f"{int(number) + starts[at][0] - 1}:{rest}")
    # the scan found something and names no file: none of them is judged
    return Words(status, "", lines, unread if lines or unread else everyone)


def payload_label(names: list[str]) -> str:
    """How a scan names the files it was given in one payload."""
    return names[0] + (f" and {len(names) - 1} more" if len(names) > 1 else "")


def handed_scans(target: str, taken: tuple[str, ...], members: list[tuple[str, list[str], Path | None]],
                 not_own: tuple[str, ...] | None, done: set[int],
                 folders: list[str] | None = None) -> Iterator[Scanned]:
    """One scan after another of the files handed to the area `target`, joined in one payload
    (joined_payload): the word list, the names of other boundaries, the documents. The places in `done`,
    which the caller adds to between two scans, are left blank in the scans after, so that the lines keep
    their numbers; each scan is made only when asked for, and none once every file is done."""
    import json
    import tempfile
    module = corpus_module()
    areas = area_roots()
    around = around_areas(target, areas)
    starts = joined_payload([(name, lines) for name, lines, _ in members])[1]
    parts = [(start, start + len(lines) - 1, str(source or ""))
             for (start, _), (_, lines, source) in zip(starts, members)]
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR") or None) as scratch:
        payload = Path(scratch) / "handed.txt"

        def written() -> str:
            """Write the payload of the files not yet done, and say how a scan names them."""
            rest = [(name, [""] * len(lines) if at in done else lines)
                    for at, (name, lines, _) in enumerate(members)]
            payload.write_text("\n".join(joined_payload(rest)[0]) + "\n", encoding="utf-8", errors="replace")
            return payload_label([name for at, (name, _, _) in enumerate(members) if at not in done])

        label = written()
        env = dict(os.environ)
        words = recipient_words(target, around, areas)
        if words is not None:
            env["ANON_WORDS_FILE"] = str(words)
            said = scan_words(label, [lines for _, lines, _ in members], words, Path(scratch))
            if said.status == 2:
                yield Scanned(said.status, why=said.why)
            elif said.status:
                yield Scanned(said.status, lines=said.lines, what=WORD_HIT, unread=said.unread)
        # What goes into an intake box is left to its documents: the box's sender names its own boundary there.
        if not_own is None and len(done) < len(members):
            written()
            if lines := other_boundaries([target, *taken], payload.read_text(encoding="utf-8")):
                yield Scanned(1, lines=[f"{number}:" for number in lines],
                              what="a name of a boundary other than the one it is handed to")
        if len(done) >= len(members):
            return
        label = written()
        apart = None
        if not_own is not None:
            apart = Path(scratch) / "apart.json"
            apart.write_text(json.dumps({"parts": parts, "not_own": not_own}), encoding="utf-8")
        into = None
        if rows := [[first, last, folder] for (first, last, _), folder in zip(parts, folders or []) if folder]:
            into = Path(scratch) / "into.json"
            into.write_text(json.dumps(rows), encoding="utf-8")
        hits: list[str] = []
        status, why = documents(label, f"in {target}", target, payload, env, "", (*taken, *around), hits, apart, into=into)
        if status == 1:
            yield Scanned(status, lines=[line.strip().removeprefix(f"{payload.name}:") for line in hits],
                          what=DOCUMENT_HIT, hint=wrong_place_hint())
        elif status:
            yield Scanned(status, why=why)


def judge_each(files: list[tuple[str, str]]) -> tuple[dict[int, str], set[int]]:
    """What `--dest NAME --text` says of each of these (destination name, text), by one scan of each kind for
    all the files of a destination: ({the file's place in the list: the lines refusing it}, as a caller of the
    command tells them, and the places of the files these scans could not judge, which are to be asked one at a
    time). The rest pass."""
    refused: dict[int, str] = {}
    unjudged: set[int] = set()
    boxes: dict[tuple, list[tuple[int, str, list[str]]]] = {}
    listed: dict[str, list[tuple[int, str, str]]] = {}
    for at, (name, text) in enumerate(files):
        try:
            destination, _, taken, copies = placed(name)
            if copies:
                key = (destination, taken, box_globs(name, destination))
                boxes.setdefault(key, []).append((at, name, text.splitlines()))
                continue
        except Broken:
            unjudged.add(at)
            continue
        if destination == BLOCK or not name.lower().startswith(FILE):
            unjudged.add(at)      # only a file left for the operator is read by its word list alone
        elif destination not in (UNDECLARED, UNMARKED):
            listed.setdefault(destination, []).append((at, name, text))
    for (target, taken, not_own), members in boxes.items():
        _each_copy(target, taken, not_own, members, refused, unjudged)
    for destination, members in listed.items():
        _each_listed(destination, members, refused, unjudged)
    return refused, unjudged


def _each_copy(target: str, taken: tuple[str, ...], not_own: tuple[str, ...] | None,
               members: list[tuple[int, str, list[str]]], refused: dict[int, str], unjudged: set[int]) -> None:
    """judge_each for the files handed to one area."""
    found = handed_findings(target, taken, [(name, lines, None) for _, name, lines in members], not_own,
                            [folder_written(name) for _, name, _ in members])
    for member, (at, name, _) in enumerate(members):
        if member in found.unread or (member in found.unjudged):
            unjudged.add(at)
        elif member in found.hits:
            lines, what = found.hits[member]
            refused[at] = told_line(name, what, lines) + (found.hint if what == DOCUMENT_HIT else "")


def _each_listed(destination: str, members: list[tuple[int, str, str]], refused: dict[int, str],
                 unjudged: set[int]) -> None:
    """judge_each for the files a line without `copies` holds: the word list alone."""
    import tempfile
    words = word_env(destination)
    if words is None:
        return
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR") or None) as scratch:
        payloads = []
        for at, _, text in members:
            payloads.append(Path(scratch) / f"{at}.txt")
            payloads[-1].write_text(text, encoding="utf-8", errors="replace")
        complaints: list[str] = []
        status, printed = word_list(members[0][1], payloads, {**os.environ, **words}, unread=complaints)
        if not status:
            return
        hits = [word_hits(printed, payload, None) if status == 1 else [] for payload in payloads]
        # one the scan says it could not read is asked about by itself, whatever it found in the others
        unread = [status == 1 and scan_said(printed, complaints, payload)[1] for payload in payloads]
    if not any(hits) and not any(unread):
        unjudged.update(at for at, _, _ in members)     # no file is named: none of them is judged
        return
    hint = words_hint()
    for (at, name, _), lines, not_read in zip(members, hits, unread):
        if not_read:
            unjudged.add(at)
        elif lines:
            shown = "\n".join(f"    {line}" for line in [*lines, hint]).splitlines()
            refused[at] = flagged_why(name, place_named(destination)) \
                + "".join(f"\n    {line.strip()}" for line in shown if line.startswith("    "))


WORD_HIT = "a word it may not carry to its recipient (word list)"
DOCUMENT_HIT = "what belongs to a boundary other than the one it is handed to"


def joined_payload(members: list[tuple[str, list[str]]]) -> tuple[list[str], list[tuple[int, str]]]:
    """(the lines of one payload of all the files, a blank line between two so that no run of hit lines spans
    both, and the payload's line each file begins at, with its name)."""
    joined, starts = [], []
    for name, lines in members:
        starts.append((len(joined) + 1, name))
        joined += [*lines, ""]
    return joined, starts


def recipient_words(target: str, around: list[str], areas: dict[str, list[Path]]) -> Path | None:
    """The word list of the area handed to, or of the nearest area around it that keeps one."""
    innermost_first = sorted(around, key=lambda n: max(len(r.parts) for r in areas[n]), reverse=True)
    return next((p for n in [target, *innermost_first] if (p := WORD_LISTS / f"{n}.txt").is_file()), None)


def judge_written(texts: list[tuple[str, str, str]]) -> list[str]:
    """Why each of these texts may not be handed on by the word list of its recipient alone, each as
    (destination name, how the line why names it, the text): the path written in a link, which names no document.
    Those of one list are scanned together."""
    import tempfile
    areas = area_roots()
    groups: dict[Path, list[tuple[str, list[str]]]] = {}
    found = []
    for name, shown, text in texts:
        try:
            target = placed(name)[0]
        except Broken as broken:
            found.append(f"not sent to {shown}: {broken}; nothing is sent until it is fixed")
            continue
        if words := recipient_words(target, around_areas(target, areas), areas):
            groups.setdefault(words, []).append((shown, text.splitlines()))
    for words, members in groups.items():
        starts = joined_payload(members)[1]
        label = payload_label([shown for shown, _ in members])
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR") or None) as scratch:
            said = scan_words(label, [lines for _, lines in members], words, Path(scratch))
        if said.status == 2:
            found += [said.why.replace(f"not sent to {label}", f"not sent to {shown}", 1) for shown, _ in members]
        elif said.status:
            found.append(handed_why(starts, said.lines, WORD_HIT, [starts[at][1] for at in said.unread]))
    return list(dict.fromkeys(found))


def told_line(name: str, what: str, lines: list[int]) -> str:
    """What is said of one file: what it carries and on which of its lines; with no `what`, that the word-list scan
    could not read it."""
    if not what:
        return f"not sent to {name}: the word-list scan could not read it"
    more = f" and {len(lines) - SHOWN_HITS} more" if len(lines) > SHOWN_HITS else ""
    return f"not sent to {name}: it carries {what}, on line {', '.join(map(str, lines[:SHOWN_HITS]))}{more}"


def handed_why(starts: list[tuple[int, str]], found: list[str], what: str, unread: list[str] = ()) -> str:
    """The refusal of handed files: each file hit and the lines hit in it, from scan lines that open
    with the payload's line number (`<n>:...`). `unread` names the files the word-list scan could not read."""
    hit: dict[str, list[int]] = {}
    for number in sorted({int(line.split(":", 1)[0]) for line in found}):
        start, name = max((start, name) for start, name in starts if start <= number)
        hit.setdefault(name, []).append(number - start + 1)
    said = [told_line(name, what, numbers) for name, numbers in hit.items()]
    said += [told_line(name, "", []) for name in unread if name not in hit]
    return "; ".join(dict.fromkeys(said))


def judge_session(name: str, payload: Path, read_inside: list[str], taken: tuple[str, ...] = ()) -> tuple[int, str]:
    """(exit status, the line why) for a payload bound for another session of the operator's
    agents, which has read inside `read_inside` (none: it sits outside every area). `taken` names
    areas among them whose text the destination takes although they lie around the one it sits in
    (a place that an area's `_carries` line lets hold them: peers.py), as a destination line's
    `+<area>` word does.

    The session sits where it has read: text of those areas, and of an area around them, tells
    it nothing new, and it can write only inside them. Text of any other area would be carried
    to wherever that session may write, so it is refused, and so is a name of an area it has not
    read inside, nor around (the folders' names the area goes by: corpus-scan's `area_words`).
    The operator's word list does not apply: only the operator's agents read the message, and what
    one of them sends on is judged where it leaves."""
    try:
        known = area_names()
    except Broken as broken:
        return 2, f"{broken}; nothing is sent until it is fixed"
    if stale := sorted(set(read_inside) - known):
        return 2, (f"not sent to {name}: it has read inside {', '.join(stale)}, which {guard_places.setting('areas.txt')} "
                   f"no longer names, so where it sits cannot be judged")
    place = f"a session that has read inside {', '.join(sorted(read_inside))}" if read_inside \
        else "a session that has read inside no area"
    status, why = documents(name, place, ",".join(sorted(read_inside)) or "OUTSIDE", payload,
                            dict(os.environ),
                            f"Replace the text with words of your own. {SAMPLE_WAY}", taken)
    if status:
        return status, why
    # The names of the areas it does not know are not told it either: a client's name in a message
    # to a session that has not read the client says where the sender works.
    text = payload.read_text(encoding="utf-8", errors="replace")
    try:
        named = corpus_module().named_areas(text, read_inside)
    except ValueError as error:
        return 2, f"{error}; nothing is sent until it is fixed"
    if named:
        # Where each name stands, as its writer wrote it: the writer finds it without cutting the text
        # down, and learns no area's own name (a word only says that it names one, as the refusal does).
        places = corpus_module().name_places(text, [word for _, word in named])
        shown = ", ".join(f"line {line} {written!r}" for line, written in places[:SHOWN_HITS])
        more = f" and {len(places) - SHOWN_HITS} more" if len(places) > SHOWN_HITS else ""
        for line, written in places:
            print(f"    line {line}: {written!r}", file=sys.stderr)
        return 1, (f"not sent to {name} ({place}): it names {corpus_module().areas_count({a for a, _ in named})} "
                   f"that session has not read inside ({shown}{more}). Write it without the name")
    return 0, ""


def main() -> int:
    import argparse   # the entry guard loads this file on every call, for its functions alone
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--dest", help="the destination's name (a tool name, or host:<name>)")
    parser.add_argument("--text", type=Path, help="a file holding the payload")
    parser.add_argument("--where", metavar="NAME", help="print where NAME sits")
    parser.add_argument("--handles", type=Path, help="a file holding the ids the call names the service's "
                        "objects by: read against the word list, not against the private documents")
    parser.add_argument("--attached", type=Path, help="a file holding the text of the files the call uploads: compared "
                        "with the private documents also where the operator reads the call first")
    parser.add_argument("--reading", action="store_true", help="the payload is a reading call's own strings")
    parser.add_argument("--read-inside", metavar="AREAS", default="", help="the areas the sending session has read "
                        "inside (joined by commas): a destination no line names is then judged for them")
    parser.add_argument("--web-lookup", action="store_true", help="the call is a web search or a fetch: "
                        "the names public-names.txt lists pass the word list")
    parser.add_argument("--session-areas", metavar="AREAS", help="the destination is another agent session that "
                        "has read inside these areas (joined by commas; empty for none)")
    parser.add_argument("--session-takes", metavar="AREAS", default="", help="with --session-areas: the areas "
                        "among them whose text the destination takes although they lie around the one it sits in "
                        "(joined by commas)")
    parser.add_argument("--file-patterns", action="store_true", help="print the `file:` patterns of the "
                        "destination lines, one per line")
    args = parser.parse_args()
    if args.file_patterns:
        for pattern in file_patterns():
            print(pattern)
        return 0
    if args.session_areas is not None:
        if not (args.dest and args.text):
            parser.error("give --dest and --text with --session-areas")
        status, why = judge_session(args.dest, args.text, [n for n in args.session_areas.split(",") if n],
                                    tuple(n for n in args.session_takes.split(",") if n))
        if why:
            print(f"send-scan: {why}", file=sys.stderr)
        return status
    if args.where:
        try:
            target, ordered = find(args.where)
            print(f"{target} {ORDER}" if ordered else target)
        except Broken as broken:
            print(f"send-scan: {broken}", file=sys.stderr)
            return 2
        return 0
    if not (args.dest and args.text):
        parser.error("give --dest and --text, or --where")
    status, why = judge(args.dest, args.text, args.reading, args.handles, args.web_lookup,
                        tuple(n for n in args.read_inside.split(",") if n), args.attached)
    if why:
        print(f"send-scan: {why}", file=sys.stderr)
    return status


if __name__ == "__main__":
    sys.exit(main())
