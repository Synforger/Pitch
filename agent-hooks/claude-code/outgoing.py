"""What an agent sends out through a tool: the Claude Code side of the send guard.

Called by `area-guard.py` before each tool call. This file only reads Claude Code's calls: it
finds the sends in them and what each carries, and hands each (destination, payload) to the
judgement in `scanners/destinations/send-scan.py`, which decides as for a push (see there for
`destinations.txt`).

- A tool that sends to a service (an MCP tool, the Artifact tools) is named by the tool; its
  payload is every string of the call and the contents of the local files it uploads (the text
  of an Office document or a PDF is taken out of it). A file whose text cannot be taken out
  (too large, or not text) is refused once the session has read inside an area or when the file
  sits inside one; otherwise it passes unscanned.
- RemoteTrigger, DesignSync, SendToProject and PushNotification are named by the tool; their
  payload is every string of the call. PushNotification goes to the operator's own devices and has
  no default line: it is judged once a line of destinations.txt names it. A DesignSync upload
  names its files by a `localPath` under the plan's `localDir`, which the upload does not repeat:
  the guard reads them from the folder the call is typed in, so a plan with another `localDir`, an
  upload whose file is not there and encoded contents are bodies it cannot know. The `paths` of a
  DesignSync call name remote files.
- WebFetch and WebSearch are named by the tool; their payload is the URL, the prompt and the query.
  A WebFetch whose host a `host:` line of destinations.txt names is named `host:<host>` instead, as
  a `curl` reading it is: a site sits where its line puts it.
- A browser tool (an MCP call naming a `tabId`) types into the page its tab shows, so it is named
  `browser:<host>` once this session has opened that tab at a page (an MCP call carrying both the
  `tabId` and an http(s) `url`, a navigate); until then it is named by the tool. The tab keeps the
  host it was opened at: a page reached later by a click inside it is not seen.
- A `curl` / `wget` with a body or an upload (`-d`, `--data*`, `--json`, `-F`, `-T`, `--post-*`,
  or `-X POST|PUT|PATCH`) is named `host:<host>`; its payload is the body and the files it sends.
  One without a body is a reading call whose payload is its URLs (a query string reaches the host).
- Code written into the command (`python -c`, `node -e`, a heredoc fed to an interpreter) is named
  `host:<host>` for each URL it names and, in Python, for each machine a call is handed by name
  alone (`HTTPSConnection(host)`, `create_connection((host, port))`; handed_to_addresses.machines),
  and its payload is the code. Python code that can only
  compute and read or write this machine's files (code_writes.python.stays_here: every call one the
  reader knows) sends nothing, and a URL in it is text. A shell's `-c` string is read as a command
  line of its own. A file of code the command hands to a program (`python3 fix.py`, `bash run.sh`,
  `./run.sh`, `osascript x.applescript`; calls.read) is read as that code written into the command.
- A script for `osascript` (its `-e` lines, standard input, or the text file it names) sends
  Apple events to each application it names, `app:<name>` in lower case (`tell application
  "Calendar"`, `Application("com.apple.iCal")`); its payload is the script.

A secret key in what a send carries stops it wherever it goes, declared or not, except for what stays
on this machine (`local:`, `tmux:`; scanners/secrets/secret_check.py). What a send carries holds the
text of the files that Python code opens and hands to its addresses, but for what only signs the
sender in (handed_to_addresses.without_sign_in). Past that, only a destination
declared in destinations.txt (or outside by send-scan's defaults) is judged: an undeclared one passes,
with nothing else scanned or refused (see send-scan.py).

A destination declared with `order` takes a send only on the operator's order (`order.py`, next to
this file): the call must be one the agent showed and the operator then ordered. A reading call
and a tool that drafts need none. A command (`curl` and the like) cannot be matched against what
was shown, so it never sends there. What a send there carries gets the word list and not the
private-document scan: the operator reads it before it reaches people (see send-scan.py).

A reading call (a tool whose name says it reads: the first verb among its words is get / list /
search / read / fetch / query / view / find / export / ..., not create / update / send / ...; or a
reading action of the Artifact tools, RemoteTrigger or DesignSync) still hands the service its own
strings -- a search term, a query, a URL -- so those are scanned, but the files it names are not
read, and a destination blocked for sending still takes reads. A local path in a call's arguments
(a file to upload, a folder to save into) is not what the service receives: the files' text is. A network command without a body
is not a send.

An argument whose name says id (`id`, `file_id`, `fileId`, `ids`) names an object the service
already holds -- the file to read, the page to write to. Its value, when it is one word of ASCII,
is that object's name and not text the call carries: an id a private document links to is long
enough to be a run of that document, and reading the file by it would be refused as a copy. It is
left out of the private-document scan and still read against the word list. The same id as a
search term, and the link it was taken from, are text like any other.

What stays on this machine is named apart: `local:<port><path>` for a call to the loopback host,
`tmux:<session>` for tmux typing into a pane. Neither leaves the machine, so both pass unless a
line of destinations.txt names the kind (see send-scan.py): the operator blocks the endpoints that
type into a terminal as the operator would, and those that serve what an agent must not read
without the guard (a list of every area's requests). A blocked `local:` name is closed to reads
too: a fetch, a client that only listens, a WebFetch of the address. A `local:` line may instead give
the endpoint to an area, or to the sessions that have read inside none (local_doors.py judges who may
use it; see send-scan.py).

A file tool's write (Write, Edit, MultiEdit, NotebookEdit) into a file left for the operator to
hand to people is named `file:<path>` when a line names such files (`file:~/handout/*`); its
payload is the text written, and for an edit the file's text too. Other calls write there in ways
a command line does not tell (a program writes its own output), so the files they leave are
judged after the call (handed.py, next to this file). Where the line ends with `copies`, the files a
`cp`, `mv`, `ditto`, `rsync` or `install` would put there are judged before the command runs too
(placed_copies.py). There a program, a disk image, an installer, an archive or a file of an app bundle
is read by handed_gate.py: its documents in full, the rest for names and identifiers alone.

An `rclone` command that takes files or a listing from a remote is a reading call to `rclone:<remote>`
(service_reads/rclone_reads.py): the id or the path it names is the argument a line of an area's
reads.txt can match (`id=@meetings`), as an MCP call's argument is. A copy toward a remote is a send.

A message to another agent session (`SendMessage`) is named `session:<receiver>` and judged by
where that session has read, not by a line of destinations.txt (`peers.py`, next to this file).
"""

from __future__ import annotations

import contextlib
import contextvars
import dataclasses
import functools
import importlib.util
import itertools
import os
import re
import shlex
import sys
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple
from urllib.parse import unquote, unquote_plus, urlsplit

# This file is loaded by path (area-guard.py, handed.py): the parts beside it are found from here.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scanners/secrets"))
import calls  # noqa: E402
import cdpath  # noqa: E402
import code_opens  # noqa: E402
import code_options  # noqa: E402
import code_writes  # noqa: E402
import destination_words  # noqa: E402
import escaped_dollars  # noqa: E402
import gated_words  # noqa: E402
import handed_to_addresses  # noqa: E402
import makefile_recipes  # noqa: E402
import path_checks  # noqa: E402
import placed_copies  # noqa: E402
import remote_writes  # noqa: E402
import replaced_files  # noqa: E402
import text_reads  # noqa: E402
import rsync_excluded  # noqa: E402
import send_program_variables  # noqa: E402
import sent_programs  # noqa: E402
import tailscale_words  # noqa: E402
import told_inputs  # noqa: E402
import written_loops  # noqa: E402
from calls.function_calls import DEFINES as DEFINES_FUNCTION  # noqa: E402
from calls.shell_assignments import steps as assignment_steps  # noqa: E402
from calls import fed_code  # noqa: E402
from programs import registry  # noqa: E402
from command_folder import CommandFolder  # noqa: E402
from command_inputs import held_by  # noqa: E402
from path_forms import resolved  # noqa: E402
from shell_commands import NESTED, Command, Input, Word, expands, globs, program_of, simple_commands  # noqa: E402
from shell_lines import split_punctuated, with_line_breaks  # noqa: E402
from substitution_words import with_read_files_held, with_substitutions_held  # noqa: E402
from later import later_part, later_pattern  # noqa: E402

# Parts the judging of most calls uses nothing of: each is loaded at its first use (_common/later.py).
apart_addresses = later_part("apart_addresses")
apple_events = later_part("apple_events")
beside = later_part("beside")
bucket_copies = later_part("bucket_copies")
connected = later_part("connected")
curl_options = later_part("curl_options")
device_orders = later_part("device_orders")
client_files = later_part("client_files")
gate_checks = later_part("gate_checks")
jump_hosts = later_part("jump_hosts")
local_names = later_part("local_names")
rclone_reads = later_part("service_reads.rclone_reads")
rclone_writes = later_part("service_reads.rclone_writes")

# The words of a tool's own name (`mcp__server__slack_read_channel` -> slack, read, channel), however
# they are joined: `_`, `-` (`notion-get-users`) or case (`getUsers`). The first word that is a verb
# says what the call does: READING only reads, WRITING changes or sends. The words before it name
# the service (`slack`, `notion-calendar`), the words after it the object: `slack_update_list`
# writes a list, `notion-update-view` a view. A name with neither verb sends.
TOOL_WORD = re.compile(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])")
READING = frozenset({"get", "list", "search", "read", "fetch", "query", "view", "find", "describe", "lookup",
                     "guide", "export", "download", "authenticate", "authentication", "open", "status",
                     "whoami", "help"})
WRITING = frozenset({"create", "update", "delete", "remove", "add", "send", "post", "put", "patch", "set",
                     "move", "duplicate", "copy", "restore", "upload", "share", "edit", "write", "insert",
                     "append", "archive", "unarchive", "spawn", "stop", "start", "invite", "reply", "react",
                     "schedule", "draft", "publish", "rename", "modify", "replace", "mark", "assign",
                     "resolve", "submit", "trigger", "run", "execute", "cancel", "close", "merge", "enable",
                     "disable", "apply", "import", "save", "label", "unlabel", "star", "unstar", "trash",
                     "untrash", "respond", "forward", "accept", "decline", "sync", "push", "commit", "pin",
                     "unpin", "subscribe", "unsubscribe", "transfer", "approve", "reject", "comment"})
# Verbs that read only when every word after them in the name is one of their objects that reads:
# `suggest_time` returns free slots, while `suggest_edits`, `suggest_insertion` or `suggest_fix`
# put a suggestion into what the service holds. A word not listed, or no word, is a send.
READS_WITH = {"suggest": frozenset({"time", "times", "slot", "slots", "availability"})}
# The calls that look something up on the web: a public name in them is not counted by the word list
# (send-scan's `--web-lookup`). By the tool alone: a command that reaches the same host is not one.
WEB_LOOKUPS = frozenset({"WebFetch", "WebSearch"})
# Tools of the host (not MCP) that send to a service. WebFetch and WebSearch fetch, but the URL,
# the prompt and the query they carry reach the search or fetch service, so they are sends.
HOST_SENDERS = {"Artifact", "ArtifactData", "ArtifactComments", "WebFetch", "WebSearch", "RemoteTrigger",
                "DesignSync", "SendToProject", "PushNotification"}
# The file tools that write, and the input keys holding the text they write (MultiEdit's is a list).
FILE_WRITES = {"Write": ("content",), "Edit": ("new_string",), "MultiEdit": (), "NotebookEdit": ("new_source",)}
ARTIFACT_READING = {"read", "list", "open", "quickstart"}
# A tool of the host whose call says what it does in one argument: (that argument, its values that
# only read). A call without one of them sends.
READING_VALUES = {
    "ArtifactData": ("action", frozenset({"get", "list", "query"})),
    "ArtifactComments": ("action", frozenset({"read", "list", "watch", "unwatch"})),
    "RemoteTrigger": ("action", frozenset({"list", "get", "list_runs", "get_run_log"})),
    "DesignSync": ("method", frozenset({"list_projects", "get_project", "list_files", "get_file"})),
}
# Why a DesignSync call's files cannot be known, and what to do about it.
UPLOAD_ELSEWHERE = "an upload's localPath is not a file under the folder the call is typed in, so the plan's " \
                   "localDir is not known"
PLAN_ELSEWHERE = "the plan's localDir is not the folder the call is typed in, and its uploads do not repeat it"
UPLOAD_ENCODED = "a file's contents are given encoded"
UPLOAD_REMEDY = "Run from the folder that holds the files, leave localDir out, and name each file by localPath"
# The name of an argument whose value names an object the service holds: its last word is `id`
# or `ids` (`id`, `file_id`, `file-ID`, `fileId`, `documentIDs`). A name that only ends in those
# letters (`valid`, `android`) is not one.
ID_KEY = re.compile(r"(?:^|[_-])(?i:ids?)$|[a-z0-9]I[Dd]s?$")
# The name of an argument that takes a place on this machine, whether or not anything is there yet.
PLACE_KEY = re.compile(r"path|file|dir|folder|root|dest|cwd|out|target|save|location", re.I)
# What such a name looks like: one word of printable ASCII. A sentence holds a space, or Japanese.
HANDLE = re.compile(r"[!-~]+")
# Keys of a tool's input that name local files whose contents are uploaded.
FILE_KEYS = {"file_path", "file_paths", "files", "path", "paths", "attachment", "attachments", "localPath",
             "filePath"}
MAX_FILE = 8 * 1024 * 1024
# git's own test of a binary: a NUL in this many bytes at the head of the file.
TEXT_PROBE = 8192
# A zip that is sent is opened in memory, member by member, and counts as unreadable past any of these.
# How many zips deep inside the one sent a zip is still opened: a delivery holds an archive of data or of
# sources, and that one at most one more; a zip that holds itself ends here.
ZIP_DEPTH = 2
# How many members, over every zip opened for one file: a source delivery is some hundreds of files, and
# each PDF among them takes five runs of poppler.
ZIP_MEMBERS = 2000
# How many bytes the members open to, over every level and images included: room for eight files of the largest
# size that is read alone (MAX_FILE), and a bound on the memory a small zip can take.
ZIP_BYTES = 8 * MAX_FILE
# How much text a zip gives the send scan: what one file read alone can (MAX_FILE). The private-document scan
# takes about 4s a MB and stops at 120s: 8 MB took 33s, 32 MB 119s. A reading added beside another (cp932, the
# strings of the files macOS writes) counts too, but never stops the reading of what follows.
ZIP_TEXT = MAX_FILE
# How long one zip is read for: about 0.1s a PDF, and well inside the 180s the send scan is given and the 540s
# the entry guard gives one call (fail_closed.DEADLINE_S).
ZIP_SECONDS = 60
# What separates two strings in a file macOS writes of itself: control bytes, and what a reading cannot decode.
BETWEEN_STRINGS = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\ufffd]+")
# Where a record of a `.DS_Store` goes on after the name it is kept under: a code, then the type of its value.
STORE_RECORD = re.compile(rb"(?=[ -~]{4}(long|shor|bool|blob|type|ustr|comp|dutc))")
# The extra fields of a zip entry that hold numbers alone, by id, each with the form it must have to be one:
# any other is read for what it says.
EXTRA_NUMBERS = {
    0x0001: lambda body: len(body) in (8, 16, 24, 28),                                   # zip64 sizes and offset
    0x000A: lambda body: len(body) == 32 and body[:8] == b"\0\0\0\0\1\0\x18\0",          # NTFS times
    0x5455: lambda body: len(body) in (1, 5, 9, 13) and body[0] < 8,                     # Unix times
    0x5855: lambda body: len(body) in (8, 12),                                           # older Unix times and ids
    0x7855: lambda body: len(body) in (0, 4),                                            # Unix ids
    0x7875: lambda body: (len(body) > 2 and body[0] == 1 and body[1] <= 8 and len(body) > 2 + body[1]  # Unix ids
                          and body[2 + body[1]] <= 8 and len(body) == 3 + body[1] + body[2 + body[1]]),
}
# The extra fields that spell a name or a comment again, in UTF-8, after a version and a checksum (5 bytes).
EXTRA_SPELLINGS = {0x7075, 0x6375}
# How much of a zip can follow its central directory: the zip64 records, the end record and the longest comment.
END_ROOM = 1 << 17
# How much of a file in a zip is opened at a time when its compressed bytes are checked.
INFLATE_CHUNK = 1 << 16
# How many of the files that could not be read a refusal names; it counts the rest.
UNREAD_SHOWN = 3
NOT_TEXT = "not a text file"
NOT_TAKEN_OUT = "its text could not be taken out"
BROKEN_ZIP = "a zip that cannot be opened"
OUTSIDE_ZIP = "with bytes outside its structure"
OVERNAMED = "with a macOS file that names more than it holds"
LOOPBACK = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}
# curl options whose value reaches the destination besides the body: a header, the user, the agent,
# the referer, a cookie, the URL. A substitution or a variable there sends what is only known when
# the command runs, except in a credential (`-u`, an `Authorization:` header), which the service
# takes and keeps nowhere.
CREDENTIAL_HEADER = "authorization:"
# The options that give a header, each with the headers a value the shell fills in may stand in: the sender's sign-in.
HEADER_OPTIONS = {"-H": (CREDENTIAL_HEADER,), "--header": (CREDENTIAL_HEADER,),
                  "--proxy-header": (CREDENTIAL_HEADER, "proxy-authorization:")}
# curl options that read more options (a body, headers, the URL) from a file.
SENDING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
# Words of a shell command that end one command and start the next.
SHELL_BREAK = {"&&", "||", ";", "|", "&", "|&", ";;", "(", ")"}


# The destination of an address that cannot be listed or read: judged like a send whose destination
# the command only names as it runs, which it takes no body to.
UNREAD = "host:?"
UNREAD_WHY = "an address with more hosts than can be listed, or with a host that cannot be read"
RUNTIME_WORD = "a substitution or a variable"
# What to do about one in the command ssh runs there: the body is no file that could be sent instead.
VALUE_REMEDY = "Write the value itself in the command, in place of the variable or the substitution"
# What stands for the host of a browser call's address that cannot be read. Where such a call
# sends cannot be told, so it is refused whatever the destinations declare.
UNREAD_HOST = "?"
UNREAD_PAGE = f"browser:{UNREAD_HOST}"
#: What stands for the destination of a command line the reader cannot split (unread_line).
UNREAD_LINE = "line:?"
MACHINE_UNKNOWN = "the machine it names is only known when the command runs"


def place_of(url: str, send_scan: Path) -> str:
    """The first of `places_of` the address names, or "" when it names none or cannot be read."""
    return next((name for name in places_of(url, send_scan) if name != UNREAD), "")


def places_of(word: str, send_scan: Path, *, globbing: bool = False) -> list[str]:
    """The destination names an address stands for: `host:<host>`, or `local:<port><path>` when it
    names this machine. A service on this machine is not a send out of it, so no line of
    destinations.txt reaches a `local:` name unless it names one (see send-scan.py): the operator
    declares the local endpoints an agent must not reach, such as one that types into a terminal as
    the operator would. Those it blocks are blocked by every name the endpoint answers to
    (local_names); an address no line blocks keeps the name it is written with.

    With `globbing` the patterns curl expands stand for every address they expand to. UNREAD stands
    for an address that cannot be read; so does one on this machine whose path cannot be listed."""
    expansion = destination_words.expand(word) if globbing else destination_words.Expansion([word], True)
    if expansion is None:
        return [UNREAD]
    names = []
    for url in expansion.urls:
        for name in names_of(url, send_scan):
            names.append(UNREAD if name.startswith("local:") and not expansion.exact else name)
    return list(dict.fromkeys(names))


def addresses_of(word: str, *, globbing: bool) -> list[str]:
    """The addresses a word stands for: with `globbing`, those curl expands it to as far as they can be
    listed, else the word as it is written."""
    expansion = destination_words.expand(word) if globbing else None
    return expansion.urls if expansion else [word]


def names_of(url: str, send_scan: Path) -> list[str]:
    """The destination names of one address, one for each way its host reads. Where a line closes or
    gives away an endpoint of this machine that the address answers to, that name stands for it."""
    here = lines_here(url, send_scan)
    readings = destination_words.read(url)
    if here and destinations_read_once(send_scan).BLOCK in here.values():
        return list(here)
    if readings is None:
        return [*here, UNREAD]
    if here:
        # A reading that may be another machine's is still judged as a send to it: a host written
        # outside ASCII may be any name, so it counts as both.
        return [*here, *(f"host:{reading.host}" for reading in readings if reading.host not in LOOPBACK
                         and not (reading.host.isascii() and local_names.names(reading.plain)))]
    return [f"host:{reading.host}" if reading.host not in LOOPBACK else
            f"local:{reading.port or (443 if reading.scheme in ('https', 'wss') else 80)}{reading.path or '/'}"
            for reading in readings]


@functools.cache
def lines_here(url: str, send_scan: Path) -> dict[str, str]:
    """The names, of those the address answers to on this machine, that a line decides, each with what
    its line says: the blocked one alone, else one for each area the endpoint is given to, and one for
    `unmarked`. A line that only declares an endpoint outside decides nothing here. Each address, and
    the destination lines, are read once a call of the hook."""
    readings = destination_words.read(url) or []
    if not (candidates := tuple(dict.fromkeys(
            [*local_names.names(url), *(name for reading in readings for name in local_names.names(reading.plain))]))):
        return {}
    judged = destinations_read_once(send_scan)
    try:
        placed = [(name, judged.where(name)) for name in candidates]
    except judged.Broken:
        return {candidates[0]: judged.BLOCK}        # the check then refuses it for the file that cannot be read
    if blocked := next((name for name, where in placed if where == judged.BLOCK), None):
        return {blocked: judged.BLOCK}
    given: dict[str, str] = {}
    for name, where in placed:
        if where not in (judged.UNDECLARED, judged.OUTSIDE) and where not in given.values():
            given[name] = where
    return given


def connections_here(tool: str, words: list[str], command: str, urls: list[str], send_scan: Path) -> list[str]:
    """The names a line decides, of where a call is told to connect other than its addresses (connected)."""
    return list(dict.fromkeys(name for address in connected.addresses(tool, words, command, urls)
                              for name in lines_here(address, send_scan)))


#: The command lines being read, outermost first: what one sets holds in the lines it hands on.
_command_lines: contextvars.ContextVar[tuple[str, ...]] = contextvars.ContextVar("outgoing_lines", default=())


def machines_on_the_way(tool: str, words: list[str], command: str, send_scan: Path,
                        settings: list[str] | None = None, folder: CommandFolder | None = None) -> list[str]:
    """The names of the other machines a call is told to go through or to connect to (connected.machines): each
    takes what is sent as the machine the URL names does. A file that names one is read from `folder`."""
    read = functools.partial(client_text, folder=folder, stdin=None) if folder is not None else None
    addresses, names = connected.machines(tool, words, (*_command_lines.get(), command), settings, read)
    found = [name for address in addresses for name in places_of(address, send_scan) if name.startswith("host:")]
    judged = destinations_read_once(send_scan)
    try:
        found += [f"host:{name}" for name in names if judged.host_named(f"host:{name}")]
    except judged.Broken:
        found += [f"host:{name}" for name in names]     # the check then refuses for the file that cannot be read
    return list(dict.fromkeys(found))


def filled_in_here(urls: list[str], command: str, send_scan: Path) -> list[str]:
    """The names a line decides, of the URLs of a call that a variable is in (apart_addresses.in_url)."""
    return list(dict.fromkeys(
        name for url in urls if expands(url)
        for address in apart_addresses.in_url(destination_words.with_line_values(url, command), command,
                                              decided_ports(send_scan))
        for name in lines_here(address, send_scan)))


def socket_sends(host: str, port: str, sent: str, command: str, send_scan: Path) -> list[Send]:
    """What is written to a raw socket of this machine, where a line decides the port and path it asks for."""
    addresses = apart_addresses.at_socket(host, port, sent, command, decided_ports(send_scan))
    return [Send(place, sent, [], because="a request written to a socket counts as asking for each path the line names")
            for place in dict.fromkeys(name for address in addresses for name in lines_here(address, send_scan))]


@functools.cache
def decided_ports(send_scan: Path) -> tuple[str, ...]:
    """The port, or the pattern of ports, of each `local:` line; every port when the lines cannot be read, which
    lines_here then refuses."""
    judged = destinations_read_once(send_scan)
    try:
        patterns = [line.pattern.lower() for line in judged.rules()]
    except judged.Broken:
        return ("*",)
    return tuple(dict.fromkeys(p.removeprefix("local:").partition("/")[0] for p in patterns if p.startswith("local:")))


@functools.cache
def destinations_read_once(send_scan: Path):
    """send_scan_module's module, shared with the check, made to read the destination lines once: the
    hook is one process a call, and the lines do not change within it."""
    judged = send_scan_module(send_scan)
    judged.rules = functools.cache(judged.rules)
    return judged


def reads_by_path(url: str) -> bool:
    """Whether a POST to `url` only reads, as its path says: a word of the path is a verb that
    reads and none is a verb that writes, the words split as a tool's name is (`/v1/search`,
    `/v1/databases/<id>/query`, `search.messages`). An API that searches or queries with a body
    takes it by POST, so the method alone cannot tell. A path with no such verb sends
    (`/v1/pages`, `/graphql`), and so does one with a verb of both kinds."""
    words = [word.lower() for word in TOOL_WORD.findall(destination_words.path_of(url))]
    return any(word in READING for word in words) and not any(word in WRITING for word in words)


def shell_words(command: str) -> list[str]:
    """The words of a shell command, with each control operator (SHELL_BREAK) a word of its own
    and each redirection (`> f`, `2>&1`, `< f`) left out. `shlex.split` keeps `a;` as one word, so
    a break glued to a word was read as an argument of the command before it. Raises ValueError
    on an unclosed quote, as `shlex.split` does. A line break that ends a command is a `;`."""
    judged = calls.current()
    read = with_substitutions_held(with_read_files_held(with_line_breaks(escaped_dollars.as_split(command)),
                                                        None if judged is None else judged.command))
    words: list[str] = []
    target = False
    # with_line_breaks left the comments out: a `#` inside a word (`$#`) is no comment
    for word in split_punctuated(read):
        if target:
            target = False
            continue
        if word and set(word) <= set("<>&") and set(word) & set("<>"):
            if words and words[-1].isdigit():   # the fd of `2>`: split off by the lexer
                words.pop()
            target = True
            continue
        words.append(word)
    return words


def reads_only(tool: str, args: dict) -> bool:
    if tool == "Artifact":
        return (args.get("action") or "publish") in ARTIFACT_READING or args.get("action") in {"delete", "pin", "unpin"}
    if tool in READING_VALUES:
        argument, reading = READING_VALUES[tool]
        value = args.get(argument)
        return isinstance(value, str) and value in reading
    words = [word.lower() for word in TOOL_WORD.findall(tool.rsplit("__", 1)[-1])]
    for at, word in enumerate(words):
        if word in READING:
            return True
        if word in READS_WITH:
            objects = words[at + 1:]
            return bool(objects) and all(w in READS_WITH[word] for w in objects)
        if word in WRITING:
            return False
    return False


def strings(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in strings(v)]
    return []


def is_local_path(text: str, key: str) -> bool:
    """An absolute or ~ path on this machine, given under the argument `key`: a name for a local file, not text
    sent. Its folder exists, and either something is there or `key` says it takes a place -- a line that only
    opens with a slash (`/ and then ...`, `// a comment`) is text."""
    if not text.startswith(("/", "~")) or "\n" in text:
        return False
    path = Path(os.path.expanduser(text))
    if not path_checks.is_dir(path.parent, untold=False):
        return False
    return bool(PLACE_KEY.search(key)) or path_checks.exists(path, untold=False)


def carried(args: dict) -> tuple[list[str], list[str]]:
    """(texts, handles) of a call's arguments: the strings the service receives as text, and the
    ones that name an object it holds (one word of ASCII under an argument whose name says id; a
    list under such a name holds several). A local path is neither."""
    texts: list[str] = []
    handles: list[str] = []

    def walk(value, key: str = "") -> None:
        if isinstance(value, str):
            if not is_local_path(value, key):
                (handles if ID_KEY.search(key) and HANDLE.fullmatch(value) else texts).append(value)
        elif isinstance(value, dict):
            for k, v in value.items():
                walk(v, k if isinstance(k, str) else "")
        elif isinstance(value, list):
            for v in value:
                walk(v, key)

    walk(args)
    return texts, handles


def local_files(args: dict, cwd: str) -> list[Path]:
    """Existing local files the call names under a file key (the Artifact `files` map included). A relative
    name is looked for in the folder the call is typed in, and a source path also under the call's `root`,
    the base an Artifact's source paths resolve against."""
    found = []
    root = args.get("root")
    base = Path(cwd) / os.path.expanduser(root) if isinstance(root, str) and root else None
    for key, value in args.items():
        if key not in FILE_KEYS:
            continue
        sources, published = strings(value), []
        if isinstance(value, dict):
            published = [k for k in value if isinstance(k, str)]
        named = [(Path(cwd), c) for c in [*sources, *published]]
        if base:
            # a map's key is the name a file is published at, and its source too where the entry gives no `from`
            if isinstance(value, dict):
                sources = sources + [k for k, v in value.items() if isinstance(v, dict) and "from" not in v]
            named += [(base, c) for c in sources]
        for folder, c in named:
            p = Path(os.path.expanduser(c))
            p = p if p.is_absolute() else folder / p
            if p not in found and path_checks.is_file(p, untold=True):      # one that cannot be read goes unscanned
                found.append(p)
    return found


def sent_files(args: dict, cwd: str) -> list[Path]:
    """The files a call that sends may upload: those under a file key, and those any other argument is the path of,
    whatever the service calls the argument."""
    found = local_files(args, cwd)
    for value in strings(args):
        if value and "\n" not in value:
            p = Path(os.path.expanduser(value))
            p = p if p.is_absolute() else Path(cwd) / p
            if path_checks.is_file(p, untold=False) and p not in found:
                found.append(p)
    return found


def add_encoded(values: list[str], send_scan: Path, texts: list[str], unreadable: list[tuple[Path, str]]) -> None:
    """add_file for each of `values` that is a file handed over as base64."""
    import encoded_values   # loaded only when a call sends: most hook calls never get here
    for value in values:
        if (found := encoded_values.encoded_file(value)) is None:
            continue
        data, suffix = found
        import tempfile
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR") or None) as folder:
            path = Path(folder) / f"base64-content{suffix}"
            path.write_bytes(data)
            add_file(path, send_scan, texts, unreadable)


def design_uploads(args: dict, cwd: str) -> tuple[list[Path], str | None]:
    """(the local files a DesignSync call uploads, why they cannot all be known). Only `finalize_plan`
    names the folder uploads are read from (`localDir`); each `localPath` of a later upload is read
    from the folder the call is typed in, so a plan may read from that folder alone."""
    here = resolved(Path(cwd))
    folder = args.get("localDir")
    if isinstance(folder, str) and resolved(here / os.path.expanduser(folder)) != here:
        return [], PLAN_ELSEWHERE
    found: list[Path] = []
    entries = args.get("files")
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        if entry.get("encoding"):
            return found, UPLOAD_ENCODED
        if isinstance(local := entry.get("localPath"), str):
            if not path_checks.is_file(path := here / os.path.expanduser(local), untold=False):
                return found, UPLOAD_ELSEWHERE
            found.append(path)
    return found, None


class Send(NamedTuple):
    dest: str                            # the destination's name (a tool name, or host:<name>)
    payload: str                         # every text the send carries, files' text included
    unreadable: list[tuple[Path, str]]   # files it uploads whose text cannot be taken out, and why
    unknown: str | None = None          # why the body is only known when the command runs, if it is
    reading: bool = False                # a reading call: only its own strings reach the service
    handles: str = ""                    # the ids it names objects of the service by: not text it carries
    arguments: dict = {}                 # a reading call's arguments by name, matched by reads.txt (read only)
    because: str = ""                    # why the guard counts it as a send, when the call does not say it
    remedy: str = ""                     # what to do about an `unknown` body, when a command's advice is not it
    heads: str = ""                      # the headers, user agent and cookies written for it: not its body
    opens: tuple[Path, ...] = ()         # the files the code that sends opens to read
    untold: bool = False                 # that code also opens a file it does not name
    # What a place no line names is judged by, where that is less than the payload: a command typed there without
    # its path words, or what code hands to the addresses it calls, with the files it hands them.
    spoken: str | None = None
    spoken_opens: tuple[Path, ...] | None = None
    carried: tuple[Path, ...] = ()       # the files whose text goes with the send, looked through for keys
    held_only: bool = False              # named for the senders.txt lines alone: no send of its own to judge
    # The text of the files a tool call uploads, part of the payload too: a place whose words the operator reads first
    # still has these read against the documents, since no screen shows them what a file holds.
    attached: str = ""
    closed: str = ""                     # why no place a line names takes it, whatever it holds
    # Why what goes may not be what was read. It is scanned as it was read, and where that would let it go, it is not told.
    doubt: str = ""
    # What names who signs in at a machine and where a copy lands there, what an `echo` writes into the pipe of an
    # `ssh`, and a header of a curl that does not sign in: it reaches the machine and is looked at for a key only,
    # held to no word list here (a curl's headers are held to those as `heads`).
    addressed: str = ""
    keys_only: bool = False              # nothing else goes: a bare login
    of_shell: bool = False               # an ssh or an nc sends it
    # For the key look alone, where `payload` holds the text of files a curl reads to sign in (`-b`, `-H @file`):
    # (the rest of the payload, that text). A key only there stays with the sender; one in the rest does not.
    signed: tuple[str, str] | None = None


@functools.lru_cache(maxsize=None)
def corpus_module(send_scan: Path):
    """The private-document scan as a module: Office and PDF text is taken out in that one place."""
    spec = importlib.util.spec_from_file_location("corpus_scan", send_scan.parents[1] / "corpus/corpus-scan.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@functools.lru_cache(maxsize=None)
def order_module():
    """order.py as a module: whether the operator ordered a call is decided there, in one place."""
    spec = importlib.util.spec_from_file_location("order", Path(__file__).with_name("order.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@functools.lru_cache(maxsize=None)
def send_scan_module(send_scan: Path):
    """send-scan.py as a module: where a destination sits is decided there, in one place."""
    spec = importlib.util.spec_from_file_location("send_scan", send_scan)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Unread(NamedTuple):
    """Something of a file that is sent that could not be read."""
    name: str       # the file, or the path inside a zip of the file in it
    why: str
    wordless: bool  # a kind that holds no words, such as an image
    over: str = ""  # past a limit of what is read here: "zip" (of a whole zip) or "file"


class Limits(NamedTuple):
    """How far a zip is read."""
    members: float
    bytes: float
    text: float
    seconds: float
    depth: int


# hand-over reads to the end; how deep it goes is still bounded, for a zip that holds itself
UNBOUNDED = Limits(float("inf"), float("inf"), float("inf"), float("inf"), 16)


def bounded() -> Limits:
    """The limits of a check that runs before or after a call."""
    return Limits(ZIP_MEMBERS, ZIP_BYTES, ZIP_TEXT, ZIP_SECONDS, ZIP_DEPTH)


HAND_OVER = Path(__file__).resolve().parents[2] / "scripts/hand-over.sh"


class NoText(Exception):
    """Why a file, or a file in a zip, gives no text at all."""


class OverLimit(Exception):
    """A zip past one of the limits above: the whole of it counts as unreadable."""


class OverTime(OverLimit):
    """A zip that takes longer to read than it is given: what was read by then is still judged."""


def file_text(path: Path, send_scan: Path) -> tuple[str | None, list[Unread]]:
    """(text, unread) for a file a call uploads. The text of an Office document or a PDF is taken out
    of it, with what it says where no page shows it, and a zip is opened and each file in it read in
    the same way. text is what could be read, None when nothing could; unread holds what could not,
    and is empty when everything was read. A `.zip` that does not open as one is read as any file is,
    and counts as unread besides."""
    broken = False
    try:
        corpus = corpus_module(send_scan)
        if path.suffix.lower() == ".zip":
            import zipfile
            if zipfile.is_zipfile(path):
                return zip_text(path, corpus)
            broken = True
        text, parts = read_as(path.suffix.lower(), path, corpus)
    except NoText as none:
        if broken:
            return None, [Unread(str(path), BROKEN_ZIP, False)]
        return None, [Unread(str(path), str(none), str(none) == NOT_TEXT,
                             over="file" if str(none).startswith("larger than") else "")]
    except Exception:  # noqa: BLE001 — whatever stops the reading, the file counts as unscanned
        return None, [Unread(str(path), NOT_TAKEN_OUT, False)]
    if broken:
        return text, [Unread(str(path), BROKEN_ZIP, False)]
    return text, [Unread(str(path), parts_unread(parts), False)] if parts else []


def add_file(path: Path, send_scan: Path, texts: list[str], unreadable: list[tuple[Path, str]]) -> None:
    """Add to `texts` what can be read of a file that is sent, and to `unreadable` the file when
    something of it cannot."""
    text, unread = file_text(path, send_scan)
    if text is not None:
        texts.append(text)
    if unread:
        unreadable.append((path, why_unread(path, unread)))


def add_folder(folder: Path, send_scan: Path, texts: list[str],
               left_out: rsync_excluded.LeftOut | None = None, *, follows: bool = False) -> None:
    """Add to `texts` what can be read of the files under a folder that is sent, as far as the limits of one zip
    reach (`bounded`): past one, what was read by then is still judged. A link to a folder inside is followed only
    where the copy takes what it leads to (`follows`), and not into a folder that stands over itself, so a link back
    up ends. A folder two links lead to is read under each, since what the copy leaves behind (`left_out`, not read)
    goes by the name a file is taken under."""
    import time
    limits = bounded()
    until = time.monotonic() + limits.seconds
    members = opened = said_bytes = 0
    if left_out and left_out(folder, (), True):
        return
    over: dict[str, frozenset[tuple[int, int]]] = {}     # a folder walked: it and those it stands under
    for parent, folders, names in os.walk(folder, followlinks=follows):
        if time.monotonic() > until:    # folders with no file in them take time too
            return
        if follows:
            with contextlib.suppress(OSError):
                stands = os.stat(parent)
                above = over.get(os.path.dirname(parent), frozenset())
                if (stands.st_dev, stands.st_ino) in above:
                    folders[:] = []
                    continue
                over[parent] = above | {(stands.st_dev, stands.st_ino)}
        if left_out:
            at = Path(parent).relative_to(folder).parts
            folders[:] = [name for name in folders if not left_out(folder, (*at, name), True)]
            names = [name for name in names if not left_out(folder, (*at, name), False)]
        folders.sort(key=lambda name: (name == ".git", name))   # the history of a repository is read last
        for name in sorted(names):
            path = Path(parent, name)
            if not os.path.isfile(path):    # a pipe or a socket is never opened
                continue
            members += 1
            with contextlib.suppress(OSError):
                opened += size if (size := path.stat().st_size) <= MAX_FILE else 0    # a larger one is not read
            if members > limits.members or opened > limits.bytes or time.monotonic() > until:
                return
            if (text := file_text(path, send_scan)[0]) is None:
                continue
            length = len(text.encode("utf-8", "replace"))
            if said_bytes + length <= limits.text:     # one too long leaves room for those after it
                said_bytes += length
                texts.append(text)


def why_unread(path: Path, unread: list[Unread]) -> str:
    """What a refusal says of `unread`: the reason alone for the file itself (a zip as a whole
    comes first), else the first files in it by name, and how many more there are."""
    if unread[0].name == str(path):
        return unread[0].why
    named = ", ".join(f"{one.name} ({one.why})" for one in unread[:UNREAD_SHOWN])
    more = f" and {len(unread) - UNREAD_SHOWN} more" if len(unread) > UNREAD_SHOWN else ""
    return f"{len(unread)} of the files in it could not be read: {named}{more}"


def count_unread(path: Path, unread: list[Unread]) -> str:
    """why_unread with no name from inside the file: under a `copies` line a name there may be
    another area's."""
    if unread[0].name == str(path):
        return unread[0].why
    return f"{len(unread)} of the files in it could not be read"


def held_of(judged, name: str, source: Path, landing: Path, unread: list[Unread]) -> list[Unread]:
    """What of `unread` keeps `source`, handed on at `landing` under a `copies` line, from being handed
    on: pictures, video and sound pass, each known by its own name. A folder in a zip that holds bytes
    is none of them, whatever it is called."""
    return [one for one in unread
            if one.name.endswith("/")
            or judged.refuses_unread(name, landing if one.name == str(source) else Path(one.name))]


def held_unread(judged, name: str, source: Path, landing: Path, unread: list[Unread]) -> str | None:
    """Why `source`, handed on at `landing` under a `copies` line, is refused for what of it cannot
    be read (held_of), or None."""
    held = held_of(judged, name, source, landing, unread)
    if not held:
        return None
    instead = ""
    if any(one.over for one in held):
        stable = Path.home() / ".git-hooks/scripts/hand-over.sh"
        instead = (f"; hand it over with `{stable if stable.is_file() else HAND_OVER} <file or folder> <folder>`, "
                   f"which looks through all of it")
    return count_unread(source, held) + instead


def parts_unread(parts: list[str]) -> str:
    return f"{', '.join(parts)} could not be read"


# What UTF-16 text starts with where it says which way round it is written.
UTF16_MARKS = (b"\xff\xfe", b"\xfe\xff")


def from_utf16(data: bytes) -> bytes:
    """`data` as UTF-8 where it is UTF-16 text behind its mark, else as it is: bytes that only start so, and do not
    read as text all through, stay what they are."""
    if not data.startswith(UTF16_MARKS):
        return data
    try:
        text = data.decode("utf-16")
    except UnicodeError:
        return data
    return data if "\0" in text else text.encode("utf-8")


def read_as(suffix: str, source: Path | bytes, corpus, until: float | None = None) -> tuple[str, list[str]]:
    """(text, parts) of one document that is not a zip, by the kind its suffix names (`source`: its
    path, or its bytes); `parts` names what no page shows and could not be read. NoText when it gives
    no text. `until` (time.monotonic) is when the reading of a PDF is given up."""
    if suffix in corpus.OFFICE:
        import io
        return "\n".join(corpus.office_sent_units(io.BytesIO(source) if isinstance(source, bytes) else source)), []
    if suffix == ".pdf":
        units, parts = corpus.pdf_sent_units(source, until)
        return "\n".join(units), parts
    if isinstance(source, bytes):
        size, data = len(source), source
    elif (size := source.stat().st_size) > MAX_FILE:
        with source.open("rb") as fh:
            data = fh.read(TEXT_PROBE)
    else:
        data = source.read_bytes()
    data = from_utf16(data)
    if b"\0" in data[:TEXT_PROBE]:
        raise NoText(NOT_TEXT)
    if size > MAX_FILE:
        raise NoText(f"larger than {MAX_FILE // (1024 * 1024)} MB")
    return data.decode("utf-8", "replace"), []


def zip_text(path: Path, corpus, gate=None, *, packaged: bool = False,
             depth: int = 0) -> tuple[str | None, list[Unread]]:
    """(text, unread) of a zip: the names and comments in it and the text of every file that gives
    one, and the files that do not. A zip past a limit, or with bytes outside its structure, is one
    unread thing as a whole; what was read of it in time, or beside those bytes, is still in text.

    With a `gate` (handed_gate.HandedGate) the texts go to it, not to the text returned, and the
    members of a packed kind are read by it. `packaged`: the zip is part of a program as distributed."""
    import time
    limits = UNBOUNDED if gate is not None and gate.unlimited else bounded()
    # `text` counts the first reading of everything, `added` the readings beside those; `whole` says why
    # the zip as a whole is unread when the reading of it goes on.
    seen = {"members": 0, "bytes": 0, "text": 0, "added": 0, "whole": None, "until": time.monotonic() + limits.seconds,
            "limits": limits, "gate": gate, "packaged": packaged}
    texts = [] if gate is None else gate.zip_collector(gate.zip_label)
    seen["texts"] = texts
    unread: list[Unread] = []
    try:
        read_zip(path, corpus, "", depth, seen, texts, unread)
        in_time(seen)   # the reading of the last file counts too
    except OverTime as past:
        seen["whole"] = str(past)
    except OverLimit as past:
        return None, [Unread(str(path), f"a zip {past}", False, over="zip")]
    if seen["whole"]:
        # ahead of its files, which stay listed: under a `copies` line each is held by its own name
        over = "zip" if seen["whole"] not in (OUTSIDE_ZIP, OVERNAMED) else ""
        unread.insert(0, Unread(str(path), f"a zip {seen['whole']}", False, over=over))
    return "\n".join(texts) if gate is None else "", unread


def in_time(seen: dict) -> None:
    """Stop the reading of a zip that has taken its time."""
    import time
    if time.monotonic() > seen["until"]:
        raise OverTime(f"that takes more than {ZIP_SECONDS}s to read")


def opened_within(infos: list, seen: dict) -> None:
    """Count what these members of a zip open to, before any of them is read."""
    seen["bytes"] += sum(info.file_size for info in infos)
    if seen["bytes"] > seen["limits"].bytes:
        raise OverLimit(f"that opens to more than {ZIP_BYTES // (1024 * 1024)} MB")


def said(text: str, seen: dict, texts: list[str], *, added: bool = False) -> None:
    """Keep one text of a zip for the send scan. `added`: a reading beside another one, which is dropped
    when the text limit has no room for it, and leaves the zip unread as a whole."""
    if not text:
        return
    text = text.replace("\0", "\n")   # a NUL would have the word lists read the whole payload as a binary
    size = len(text.encode("utf-8", "replace"))
    seen["added" if added else "text"] += size
    too_much = f"that says more than {ZIP_TEXT // (1024 * 1024)} MB of text"
    if seen["text"] > seen["limits"].text:
        raise OverLimit(too_much)
    if seen["text"] + seen["added"] > seen["limits"].text:
        seen["whole"] = too_much
        if added:
            seen["added"] -= size
            return
    texts.append(text)


def cp932_reading(data: bytes) -> str:
    """The bytes read as cp932, as Windows in Japan writes a text, when they are not UTF-8; else nothing."""
    try:
        data.decode("utf-8")
    except UnicodeError:
        try:
            return data.decode("cp932")
        except UnicodeError:
            pass
    return ""


def beside_entries(archive) -> tuple[bool, list[str]]:
    """(outside, strings) of an open zip. `outside`: whether some byte of it belongs to no part of its
    structure, which is its entries (header, name, extra field, compressed bytes, data descriptor), one
    against the next from the first byte, then its central directory and end records up to the last.
    `strings`: what the structure keeps beside the names and comments zipfile gives, in the extra fields and
    in a name the two headers of an entry do not spell alike."""
    entries = sorted(archive.infolist(), key=lambda info: info.header_offset)
    ends = [info.header_offset for info in entries[1:]] + [archive.start_dir]
    outside = (entries[0].header_offset if entries else archive.start_dir) != 0
    kept: list[str] = []
    for info, end in zip(entries, ends):
        name = info.orig_filename.encode("utf-8" if info.flag_bits & 0x800 else "cp437")
        kept += extra_strings(info.extra)
        if b"\0" in name:   # zipfile gives a name up to its first NUL
            kept += field_strings(name)
        if (local := local_entry(archive.fp, info)) is None:
            outside = True
            continue
        local_name, extra, start = local
        kept += extra_strings(extra)
        if local_name != name:
            kept += field_strings(local_name)
        data_end = start + info.compress_size
        if data_end != end:
            # the longest descriptor is 24 bytes
            if not 0 < end - data_end <= 24:
                outside = True
                continue
            archive.fp.seek(data_end)
            outside = archive.fp.read(end - data_end) not in data_descriptors(info) or outside
    return outside or not ends_as_a_zip(archive), kept


def local_entry(stream, info) -> tuple[bytes, bytes, int] | None:
    """(name, extra field, where the compressed bytes start) as the header of a zip entry itself has them,
    None where there is no such header."""
    try:   # an offset a broken zip names can be one no file reaches
        stream.seek(info.header_offset)
    except (OSError, OverflowError, ValueError):
        return None
    head = stream.read(30)
    if len(head) < 30 or head[:4] != b"PK\x03\x04":
        return None
    name_length = int.from_bytes(head[26:28], "little")
    extra_length = int.from_bytes(head[28:30], "little")
    return stream.read(name_length), stream.read(extra_length), info.header_offset + 30 + name_length + extra_length


def data_descriptors(info) -> set[bytes]:
    """Every way the data descriptor of an entry can be written: with its signature or without, and with its
    two sizes in 4 bytes each or, for zip64, in 8."""
    found = set()
    for width in (4, 8):
        sizes = (info.compress_size, info.file_size)
        if max(sizes) >= 1 << (8 * width):
            continue
        body = info.CRC.to_bytes(4, "little") + b"".join(size.to_bytes(width, "little") for size in sizes)
        found |= {body, b"PK\x07\x08" + body}
    return found


def ends_as_a_zip(archive) -> bool:
    """Whether the central directory is followed by nothing but the end records and the comment."""
    stream, position = archive.fp, archive.start_dir
    for _ in archive.infolist():
        stream.seek(position)
        head = stream.read(46)
        if len(head) < 46 or head[:4] != b"PK\x01\x02":
            return False
        position += 46 + sum(int.from_bytes(head[at:at + 2], "little") for at in (28, 30, 32))
    stream.seek(position)
    tail = stream.read(END_ROOM)
    if tail.startswith(b"PK\x06\x06"):
        # the zip64 end record without the data some formats add to it (44 bytes after its size), its locator
        if tail[4:12] != (44).to_bytes(8, "little") or tail[56:60] != b"PK\x06\x07":
            return False
        tail = tail[76:]
    comment = len(archive.comment).to_bytes(2, "little") + archive.comment
    return tail[:4] == b"PK\x05\x06" and tail[20:] == comment


def fills_its_entry(archive, info, seen: dict) -> bool:
    """Whether the compressed bytes of an entry are its contents and no more: a deflate stream ends where they
    end, and opens to the size the zip names, past which it is not opened."""
    import zipfile
    import zlib
    if info.flag_bits & 1:
        return True
    if not info.compress_size:
        return not info.file_size   # no byte to hold anything, whatever method it names
    if info.compress_type == zipfile.ZIP_STORED:
        return info.compress_size == info.file_size
    if info.compress_type != zipfile.ZIP_DEFLATED:
        return True
    if (local := local_entry(archive.fp, info)) is None:
        return False
    archive.fp.seek(local[2])
    stream, left, opened = zlib.decompressobj(-zlib.MAX_WBITS), info.compress_size, 0
    try:
        while not stream.eof and opened <= info.file_size:
            in_time(seen)
            if not (piece := stream.unconsumed_tail):
                piece = archive.fp.read(min(left, INFLATE_CHUNK))
                left -= len(piece)
            out = stream.decompress(piece, INFLATE_CHUNK)
            opened += len(out)
            if not piece and not out:
                break
    except zlib.error:
        return False
    return stream.eof and not left and not stream.unused_data and opened == info.file_size


def read_zip(source, corpus, inside: str, depth: int, seen: dict, texts: list[str], unread: list[Unread]) -> None:
    """Add to `texts` what the zip `source` says, and to `unread` what of its files cannot be read,
    each named by its path from the zip that is sent (`inside`: the path of `source` there)."""
    import zipfile
    with zipfile.ZipFile(source) as archive:
        infos = archive.infolist()
        seen["members"] += len(infos)
        if seen["members"] > seen["limits"].members:
            raise OverLimit(f"of more than {ZIP_MEMBERS} files")
        opened_within(infos, seen)
        bundles = seen["gate"] and packaged_within(archive, infos)
        outside, kept = beside_entries(archive)
        if outside:
            seen["whole"] = OUTSIDE_ZIP
        said(archive.comment.decode("utf-8", "replace"), seen, texts)
        said(cp932_reading(archive.comment), seen, texts, added=True)
        for info in infos:
            in_time(seen)
            names = member_names(info)
            if seen["gate"]:
                # apart from what the file says, whose own lines a refusal counts
                seen["texts"].at(f"{inside}{names[min(1, len(names) - 1)]} (its name)")
            for text in (*names, info.comment.decode("utf-8", "replace")):
                said(text, seen, texts)
            said(cp932_reading(info.comment), seen, texts, added=True)
            # the second reading of an unmarked name is the one its writer meant
            name = inside + names[min(1, len(names) - 1)]
            if seen["gate"]:
                seen["texts"].at(name)
            if info.is_dir():
                # a folder holds nothing: an empty deflate stream takes two bytes
                if info.file_size or info.compress_size > 2:
                    unread.append(Unread(name, "a folder that holds bytes", False))
                    continue
            else:
                packaged = bool(bundles) and (bundles.distributed
                                              or name.removeprefix(inside).startswith(bundles.folders))
                if not read_member(archive, info, name, corpus, depth, seen, texts, unread,
                                   packaged=packaged or seen["packaged"]):
                    continue
            # after the file is judged, so that the time this takes never keeps one from being read
            if not fills_its_entry(archive, info, seen):
                seen["whole"] = OUTSIDE_ZIP
        for text in kept:
            said(text, seen, texts, added=True)


class Packaged(NamedTuple):
    """Which members of a zip are part of a program."""
    folders: tuple[str, ...]    # its app bundles that hold a program, each as `path/`
    distributed: bool           # it holds a library or an executable: all of it is one distribution


def packaged_within(archive, infos: list) -> Packaged:
    """Which of `infos`, the members of the zip `archive`, are part of a program: a name alone never
    says so, a member has to open as a program does."""
    import handed_contents
    names = [member_names(info)[:2][-1] for info in infos]
    found = set()
    for name in names:
        for info in handed_contents.BUNDLE_INFOS:
            folder = name.removesuffix(info)
            if folder != name and folder.endswith(tuple(f"{suffix}/" for suffix in handed_contents.BUNDLE_SUFFIXES)):
                found.add(folder)
    opens = handed_contents.member_is_program
    folders = tuple(folder for folder in found
                    if any(name.startswith(folder) and not handed_contents.is_fetched(name.removeprefix(folder))
                           and opens(archive, info) for name, info in zip(names, infos)))
    distributed = any(Path(name).suffix.lower() in handed_contents.PROGRAM_SUFFIXES
                      and not handed_contents.is_fetched(name) and opens(archive, info)
                      for name, info in zip(names, infos))
    return Packaged(folders, distributed)


def read_member(archive, info, name: str, corpus, depth: int, seen: dict, texts: list[str],
                unread: list[Unread], *, packaged: bool = False) -> bool:
    """read_zip for one file of the zip, `name` its path from the zip that is sent. Whether its compressed
    bytes could be opened."""
    import io
    import zipfile
    suffix = Path(info.filename).suffix.lower()
    data = None
    try:
        # bit 0: encrypted. Other methods than these two open a chunk to any size.
        if info.flag_bits & 1 or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise NoText(NOT_TAKEN_OUT)
        if gate := seen["gate"]:
            with archive.open(info) as stream:
                head = stream.read(TEXT_PROBE)
            if gate.reads_member(info.filename, head, info.file_size, packaged=packaged):
                with archive.open(info) as stream:
                    gate.member(stream, info.filename, f"{gate.zip_label}/{name}", packaged=packaged,
                                depth=depth + 1)
                return True
        data = archive.read(info)
        if written_by_macos(info.filename, data):
            for text in written_strings(data, seen):
                said(text, seen, texts, added=True)
            return True
        if suffix == ".zip":
            if zipfile.is_zipfile(io.BytesIO(data)):
                if depth >= seen["limits"].depth:
                    raise OverLimit(f"nested more than {ZIP_DEPTH} deep")
                read_zip(io.BytesIO(data), corpus, f"{name}/", depth + 1, seen, texts, unread)
                return True
            unread.append(Unread(name, BROKEN_ZIP, False))
            if b"\0" in data[:TEXT_PROBE]:
                return True   # nothing in it reads as text
        if suffix in corpus.OFFICE:
            with zipfile.ZipFile(io.BytesIO(data)) as document:
                opened_within(document.infolist(), seen)
        text, parts = read_as(suffix, data, corpus, seen["until"])
        said(text, seen, texts)
        if suffix not in corpus.OFFICE and suffix != ".pdf":
            said(cp932_reading(data), seen, texts, added=True)
        if parts:
            unread.append(Unread(name, parts_unread(parts), False))
    except OverLimit:
        raise
    except NoText as none:
        unread.append(Unread(name, str(none), str(none) == NOT_TEXT))
    except Exception:  # noqa: BLE001 — as for a file sent alone
        unread.append(Unread(name, NOT_TAKEN_OUT, False))
    return data is not None


def written_by_macos(member: str, data: bytes) -> bool:
    """Whether a file in a zip is one macOS writes of itself: a folder's `.DS_Store`, or the `._` file
    that keeps another's attributes (AppleDouble). It is no text, and its strings are read
    (written_strings). Told by the name and the first bytes together, so that no other file passes for one."""
    base = member.rsplit("/", 1)[-1]
    return (base == ".DS_Store" and data.startswith(b"\0\0\0\1Bud1")) or (
        base.startswith("._") and data.startswith(b"\0\x05\x16\x07"))


def written_strings(data: bytes, seen: dict | None = None) -> list[str]:
    """The strings of a file macOS writes of itself: what its bytes say read as UTF-8 and as UTF-16BE from
    an even and from an odd offset, and each name and attribute read from where the format puts it, since a
    length or a type lying against one would join it to the word next to it.

    What is cut out where the file says comes to no more than the file holds, so that offsets and lengths
    cannot have the same bytes taken again and again: the cutting stops there, and `seen` (of the zip that
    is read) has it unread as a whole. It stops too when the time of that zip is over."""
    import time
    exact: list[str] = []
    taken = 0
    for cut, string in store_strings(data) if data[4:8] == b"Bud1" else attribute_strings(data):
        taken += cut
        if taken > len(data):
            if seen is not None:
                seen["whole"] = OVERNAMED
            break
        if seen is not None and time.monotonic() > seen["until"]:
            break
        if string:
            exact.append(string)
    return as_strings([*byte_readings(data), *exact])


def byte_readings(data: bytes) -> list[str]:
    """Bytes that are no text read as UTF-8, and as UTF-16BE from an even and from an odd offset."""
    return [data.decode("utf-8", "replace"), data.decode("utf-16-be", "replace"),
            data[1:].decode("utf-16-be", "replace")]


def as_strings(readings: list[str]) -> list[str]:
    """Each reading of some bytes with its strings one a line, and no reading twice."""
    return list(dict.fromkeys("\n".join(filter(None, BETWEEN_STRINGS.split(reading))) for reading in readings))


def field_strings(data: bytes) -> list[str]:
    """What a field of a zip's structure says, as byte_readings, and as cp932 when it is not UTF-8."""
    return as_strings([*byte_readings(data), cp932_reading(data)])


def extra_strings(extra: bytes) -> list[str]:
    """What the extra field of a zip entry says, but for the records that hold numbers alone."""
    found: list[str] = []
    at = 0
    while at + 4 <= len(extra):
        kind = int.from_bytes(extra[at:at + 2], "little")
        size = int.from_bytes(extra[at + 2:at + 4], "little")
        if size > len(extra) - at - 4:
            break
        body = extra[at + 4:at + 4 + size]
        at += 4 + size
        if kind in EXTRA_NUMBERS and EXTRA_NUMBERS[kind](body):
            continue
        found += field_strings(body)
        if kind in EXTRA_SPELLINGS:
            found += field_strings(body[5:])
    return found + field_strings(extra[at:])


def store_strings(data: bytes) -> Iterator[tuple[int, str]]:
    """(bytes cut, text) for each record of a `.DS_Store`: the name it is kept under (a 4-byte count of
    characters, then UTF-16BE), also of a file that is gone, and the text of a record that holds one (`ustr`:
    a Finder comment). A text said to be longer than what is left of the file is passed over."""
    for record in STORE_RECORD.finditer(data):
        end = record.start()
        name = b""
        for count in range(1, 256):
            start = end - 2 * count
            if start >= 4 and data[start - 4:start] == count.to_bytes(4, "big"):
                name = data[start:end]
                break
        yield len(name), name.decode("utf-16-be", "replace")
        if record[1] == b"ustr":
            length = 2 * int.from_bytes(data[end + 8:end + 12], "big")
            if length <= len(data) - (end + 12):
                yield length, data[end + 12:end + 12 + length].decode("utf-16-be", "replace")


def attribute_strings(data: bytes) -> Iterator[tuple[int, str]]:
    """(bytes cut, text) for each extended attribute a `._` file keeps, read from the table that says where it
    lies (`ATTR`): the text of a comment, and every string of a binary property list, such as where a download
    came from."""
    if (table := data.find(b"ATTR")) < 0:
        return
    entry = table + 36
    for _ in range(int.from_bytes(data[table + 34:table + 36], "big")):
        if entry + 11 > len(data):
            break
        offset = int.from_bytes(data[entry:entry + 4], "big")
        value = data[offset:offset + int.from_bytes(data[entry + 4:entry + 8], "big")]
        if value.startswith(b"bplist00"):
            covered = len(value)   # the strings of a list lie among its bytes, which are counted once
            yield covered, ""
            for size, string in plist_strings(value):
                yield max(size - covered, 0), string
                covered = max(covered - size, 0)
        else:
            yield len(value), value.decode("utf-8", "replace")
        entry += (11 + data[entry + 10] + 3) & ~3   # entries start on 4 bytes


def plist_strings(value: bytes) -> Iterator[tuple[int, str]]:
    """(bytes cut, text) for each object of a binary property list, the text empty for one that is no string.
    An object is cut where the list's table of offsets puts it, once however often the list refers to it, and
    a table that puts many where one lies has it cut that often, which the count of what is cut stops."""
    if len(value) < 40:
        return
    width = value[-26]
    objects = int.from_bytes(value[-24:-16], "big")
    table = int.from_bytes(value[-8:], "big")
    if not width:
        return
    for index in range(min(objects, max(len(value) - 32 - table, 0) // width)):
        at = int.from_bytes(value[table + index * width:table + (index + 1) * width], "big")
        if at >= len(value) or value[at] >> 4 not in (5, 6):   # a string of ASCII, or of UTF-16BE
            yield 0, ""
            continue
        wide = value[at] >> 4 == 6
        length, start = value[at] & 0x0F, at + 1
        if length == 0x0F and start < len(value):   # a longer one has its length in an integer of its own
            size = 1 << (value[start] & 0x03)
            length, start = int.from_bytes(value[start + 1:start + 1 + size], "big"), start + 1 + size
        length *= 2 if wide else 1
        if length > len(value) - start:
            yield 0, ""
            continue
        yield length, value[start:start + length].decode("utf-16-be" if wide else "utf-8", "replace")


def member_names(info) -> list[str]:
    """A member's name, and what its bytes say when the zip does not mark them as UTF-8: zipfile reads
    them as cp437 then, while macOS writes UTF-8 and Windows in Japan cp932."""
    names = [info.filename]
    if not info.flag_bits & 0x800:
        for encoding in ("utf-8", "cp932"):
            try:
                names.append(info.filename.encode("cp437").decode(encoding))
            except UnicodeError:
                continue
    return list(dict.fromkeys(names))


def tab_ids(value) -> set[str]:
    """Every `tabId` a tool's input names, at any depth (a batch of browser actions names several)."""
    if isinstance(value, dict):
        found = {str(v) for k, v in value.items() if k == "tabId" and isinstance(v, (int, str))}
        return found.union(*(tab_ids(v) for k, v in value.items() if k != "tabId"))
    if isinstance(value, list):
        return set().union(*(tab_ids(v) for v in value))
    return set()


def opened_host(tool: str, args: dict) -> str | None:
    """The host a browser call opens its tab at (an MCP call with a `tabId` and an http(s) `url`);
    UNREAD_HOST when the address cannot be read."""
    url = args.get("url")
    if not tool.startswith("mcp__") or not isinstance(url, str) or not tab_ids(args):
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return UNREAD_HOST
    return parts.hostname if parts.scheme in ("http", "https") else None


def destination_of(tool: str, args: dict, tabs: dict | None) -> str:
    """A tool's destination name: `browser:<host>` for a browser call whose tabs this session has
    opened at one host (or that opens its tab now), else the tool's own name."""
    if not tool.startswith("mcp__") or not (ids := tab_ids(args)):
        return tool
    if host := opened_host(tool, args):
        return f"browser:{host}"
    hosts = {(tabs or {}).get(i) for i in ids}
    return f"browser:{hosts.pop()}" if len(hosts) == 1 and None not in hosts else tool


def fetched_host(args: dict, send_scan: Path) -> str | None:
    """`host:<host>` of a WebFetch's URL when a `host:` line names that host, `local:<port><path>`
    when its URL is on this machine and a `local:` line names it, else None. A destinations.txt
    that cannot be read leaves the tool's name, which then stops the call."""
    url = args.get("url")
    name = place_of(url, send_scan) if isinstance(url, str) else ""
    if not name.startswith(("host:", "local:")):
        return None
    judged = send_scan_module(send_scan)
    try:
        if name.startswith("local:"):
            return name if judged.where(name) != judged.UNDECLARED else None
        return name if judged.host_named(name) else None
    except judged.Broken:
        return None


# What Claude in Chrome's tools are told of an action for the operator's screen: the extension only asks for it,
# and no page is handed it.
SCREEN_NOTE = "action_summary"
CHROME = "mcp__claude-in-chrome__"


def without_note(args: dict) -> dict:
    """The input of a Claude in Chrome tool without the note of its action, or of each action of a batch. One
    deeper, inside a value the action is given, is not that note."""
    kept = {key: value for key, value in args.items() if key != SCREEN_NOTE}
    if isinstance(actions := kept.get("actions"), list):
        kept["actions"] = [{**each, "input": {k: v for k, v in each["input"].items() if k != SCREEN_NOTE}}
                           if isinstance(each, dict) and isinstance(each.get("input"), dict) else each
                           for each in actions]
    return kept


def tool_send(tool: str, args: dict, cwd: str, send_scan: Path, tabs: dict | None = None) -> Send | None:
    """The send of a tool call that sends, else None."""
    if not (tool.startswith("mcp__") or tool in HOST_SENDERS):
        return None
    name = fetched_host(args, send_scan) if tool == "WebFetch" else None
    name = name or destination_of(tool, args, tabs)
    given = without_note(args) if tool.startswith(CHROME) else args
    texts, handles = carried(given)
    named = "\n".join(handles)
    if reads_only(tool, args):
        # A search term, a query or a URL still reaches the service; the files named are not uploaded.
        return Send(name, "\n".join(texts), [], reading=True, handles=named)
    files, unknown = design_uploads(args, cwd) if tool == "DesignSync" else (sent_files(given, cwd), None)
    attached, unreadable = [], []
    for p in files:
        add_file(p, send_scan, attached, unreadable)
    add_encoded(texts, send_scan, attached, unreadable)
    return Send(name, "\n".join([*texts, *attached]), unreadable, unknown, handles=named,
                remedy=UPLOAD_REMEDY if unknown else "", attached="\n".join(attached))


def body_text(tool: str, flag: str, value: str, folder: CommandFolder,
              send_scan: Path) -> tuple[str, list[tuple[Path, str]], str | None]:
    """(text, unreadable, unknown) of what one body option sends: its text, or the contents of the
    file it points at, read from each folder the command may stand in that holds it (with the file
    itself when its text cannot be taken out; a relative name when the folders are not all known is
    unknown)."""
    def contents(ref: str) -> tuple[str, list[tuple[Path, str]], str | None]:
        if (paths := folder.paths_of(ref)) is None:
            return "", [], FOLDER_UNKNOWN
        texts, unreadable = [], []
        paths, replaced = replaced_files.with_sources(
            [path for path in paths if path_checks.exists(path, untold=True)] or paths)
        for path in paths:
            add_file(path, send_scan, texts, unreadable)
        return "\n".join(texts), unreadable, replaced
    if (tool, flag) in {("curl", "-T"), ("curl", "--upload-file"), ("wget", "--post-file"), ("wget", "--body-file")}:
        return contents(value)
    if flag == "--data-raw" or tool == "wget":
        return value, [], None
    # -d @file, --json @file, --data-urlencode [name]@file, -F name=@file / name=<file
    ref = value.split("=", 1)[1] if flag in ("-F", "--form") and "=" in value else value
    if flag == "--data-urlencode" and "@" in value and "=" not in value.split("@", 1)[0]:
        ref = "@" + value.split("@", 1)[1]
    if ref[:1] in ("@", "<") and ref[1:] != "-":
        return contents(form_file(ref[1:]) if flag in ("-F", "--form") else ref[1:])
    return value, [], None


def client_text(ref: str, folder: CommandFolder, stdin, told: str | None = None) -> str | None:
    """The text a curl or wget takes from `ref`, a file of its own or `-` for its standard input, as the command
    will read it; None where that cannot be told: not there, written or put in place by the line itself, named by
    what the shell fills in, or an input the line does not spell. `told` is what of the standard input the line tells, given for a
    curl, whose config is read as far as that goes: the words as typed still stand for what is not told."""
    if ref in STDIN_CONFIGS and told is not None:
        return told or None
    if ref == "-":
        inputs = (stdin, *getattr(stdin, "also", ())) if stdin is not None else ()
        if not inputs or any(kind != "text" for kind, _ in inputs):
            return None
        return "\n".join(source for _, source in inputs)
    if expands(ref) or globs(ref) or (paths := folder.paths_of(ref)) is None or replaced_files.changed_by_line(paths):
        return None
    there = [path for path in paths if path_checks.is_file(path, untold=True)]
    try:
        if not there or any(path.stat().st_size > CLIENT_FILE_LIMIT for path in there):
            return None
        return "\n".join(path.read_text(encoding="utf-8", errors="replace") for path in there)
    except OSError:
        return None


def client_file_there(name: str, folder: CommandFolder) -> bool:
    """Whether a file a curl or wget reads by itself may be there as the command runs."""
    paths = folder.paths_of(name)
    return paths is None or replaced_files.changed_by_line(paths, read=False) \
        or any(path_checks.is_file(path, untold=True) for path in paths)


#: The largest config or list of addresses read for a curl or wget.
CLIENT_FILE_LIMIT = 1 << 20


def form_file(ref: str) -> str:
    """The file name of a form part, as curl reads it: up to the first `;` that starts the part's
    attributes (`body.txt;type=text/plain`), or the text in double quotes when it opens with one."""
    if ref.startswith('"'):
        end = ref.find('"', 1)
        return ref[1:end] if end > 0 else ref[1:]
    return ref.split(";", 1)[0]


# The input that feeds a command nothing.
NOTHING_FED = "/dev/null"
# Names a curl config is given by for the command's standard input.
STDIN_CONFIGS = ("-", "/dev/stdin")
# Body values that send the command's standard input.
STDIN_REFS = {"@-", "-", "<-"}
# Why a file named by a pattern is not known.
EXPANDED_NAME = "a file name the shell expands"
# The options whose value goes to the host beside the body: a header, the user agent, a cookie, the referer.
HEAD_OPTIONS = {"curl": frozenset({"-H", "--header", "--proxy-header", "-A", "--user-agent", "-b", "--cookie",
                                   "-e", "--referer"}),
                "wget": frozenset({"--header", "-U", "--user-agent", "--referer"})}


def _file_body_options() -> frozenset[str]:
    """The options whose value is a file the command sends (`curl -T`, `wget --post-file`)."""
    return registry.words_of("curl", "sends", "file_body_options") | registry.words_of("wget", "sends", "file_body_options")

# Why a relative file name cannot be read: the folder a `cd` moved to is only known as the command
# runs, or the file is not there until the command line makes it.
FOLDER_UNKNOWN = "a file named from a folder only known when the command runs"
FILE_ABSENT = "a file that is not there before the command runs"
FOLDER_REMEDY = "Write the folder out in the command (`cd /path/to/folder`), or run the file by its absolute path"
# A folder nothing is in: a file the words run is relative when it is looked for there.
NOWHERE = "/nonexistent-guard-folder"
# What the shell fills in: a name holding it is not known until the command runs.
EXPANDED = re.compile(r"[$`]")
# A program named by a path from the folder: plain names joined by slashes (a word with a space, a colon or a
# star in it is text the reader took for a command, not a file to run).
RELATIVE_PROGRAM = re.compile(r"[\w.+@-]+(?:/[\w.+@-]+)+")
# The endings of a program's name that make it a file of code the reader would read when it is there; a
# program with none (a build's output, a `.venv/bin/python`) may be machine code, which is never read.
SCRIPT_SUFFIXES = frozenset({".sh", ".bash", ".zsh", ".command", ".py", ".rb", ".pl", ".php", ".js", ".cjs",
                             ".mjs", ".ts", ".applescript", ".scpt"})
# Bash's own sockets: a redirection to /dev/tcp/<host>/<port> (or udp) writes to that host.
DEV_SOCKET = re.compile(r"""[<>]&?\s*["']?/dev/(?:tcp|udp)/([^/\s"']+)/(\d+)""")


def curl_sends(command: str, cwd: str | CommandFolder, send_scan: Path, fed: Input | None = None, *,
               typed_line: str | None = None) -> list[Send]:
    """The send of each curl / wget in the command that sends a body or a file.

    Each is judged as its words say it, and once more with what its own files say written out in their places
    (client_files) where that differs. The second reading only adds, so that no file takes back a refusal of
    the words, but for a file the command names on a line that surely leaves it as it is (client_files.alone):
    there the second reading stands in place of the first. `typed_line` is the line as the agent typed it, None
    for a line inside another. `fed` is what the command that holds the line reads (simple_commands)."""
    try:
        commands = sent_programs.commands_of(command, str(cwd), fed)
    except ValueError:
        return []
    out = []
    for index, ((words, stdin), folder) in enumerate(zip(commands, CommandFolder.along(commands, cwd, command))):
        tool = os.path.basename(words[0])
        if tool not in ("curl", "wget"):
            continue
        typed, unknown = words, None
        piped = piped_text(stdin, commands[index - 1] if index else None, folder, send_scan)
        if tool == "curl":
            config = curl_options.default_config(words)
            typed, unknown = curl_options.curl_words(words)
            if config is not None:
                unknown = f"options curl reads from {config}"
        sends = transfer_sends(tool, typed, unknown, stdin, piped, folder, command, send_scan)
        # a config a pipe feeds is read as far as the line tells it too: what may be told in part only adds
        told = "\n".join(filter(None, (stdin_payload(stdin, folder, send_scan)[0], piped))) \
            if tool == "curl" else None
        written, why, stands = client_files.as_read(tool, words, command,
                                                    functools.partial(client_text, folder=folder, stdin=stdin, told=told),
                                                    functools.partial(client_file_there, folder=folder))
        if (written, why) != (typed, unknown):
            read_out = transfer_sends(tool, written, why, stdin, piped, folder, command, send_scan)
            if stands and not told and read_out and typed_line is not None and client_files.alone(typed_line):
                sends = read_out
            else:
                sends += [send for send in read_out if send not in sends]
        out += sends
    return out


def signed_apart(carried: list[str], signing_at: set[int]) -> tuple[str, str] | None:
    """`carried` as (what goes, what the files read to sign in hold), None where no such file is read."""
    if not signing_at:
        return None
    return ("\n".join(each for at, each in enumerate(carried) if at not in signing_at),
            "\n".join(carried[at] for at in sorted(signing_at)))


def transfer_sends(tool: str, words: list[str], unknown: str | None, stdin, piped: str, folder: CommandFolder,
                   command: str, send_scan: Path) -> list[Send]:
    """The sends of one curl or wget read as `words`; `unknown` is why those do not say all that goes, if they
    do not, and `piped` what a pipe feeds it as far as the line tells it (piped_text).

    A body known only when the command runs (a substitution or a variable, or standard input
    from a pipe or a heredoc) cannot be scanned; its send carries `unknown`, and when the shell
    split the substitution off and took the URL with it, the destination is `host:?`."""
    body_flags = registry.words_of(tool, "sends", "body_options")
    method_flags = ("-X", "--request") if tool == "curl" else ("--method",)
    takes_value = body_flags | (curl_options.valued() if tool == "curl" else frozenset(method_flags))
    j, body, unreadable, urls, method = 1, [], [], [], None
    heads: list[str] = []
    out: list[Send] = []
    keyed: list[str] = []            # what goes beside the body and is looked at for a key only (Send.addressed)
    signing_at: set[int] = set()     # where in `body` the text of a file read to sign in stands
    # A proxy header goes beside the request: it makes no send of a fetch, whose address is still looked through.
    proxy_at: set[int] = set()       # where in `body` the text of a proxy header's file stands
    proxy_unknown = None             # why what a proxy header says is only known when the command runs
    patterns_off = next_transfer = False
    while j < len(words):
        w = words[j]
        flag, eq, inline = w.partition("=") if w.startswith("--") else (w, "", "")
        takes = flag in takes_value and not eq
        value = inline if eq else (words[j + 1] if takes and j + 1 < len(words) else None)
        # what a config file holds is taken as written: no part of it is filled in as the command runs
        literal = tool == "curl" and value is not None and isinstance(value, curl_options.FromConfig)
        if flag in HEAD_OPTIONS[tool]:
            # wget's are not among the words that take a value, so theirs is read here and left where it is.
            head = value if tool == "curl" else inline if eq else "".join(words[j + 1:j + 2])
            # A value that names a file (`-H @f`, `-b jar`) is not what goes: the file's text is, as a body's.
            names_a_file = tool == "curl" and head is not None and (
                head.startswith("@") or (flag in ("-b", "--cookie") and "=" not in head))
            if head and not names_a_file:
                heads.append(head)
        if flag in body_flags and value is not None:
            ref = value.split("=", 1)[1] if flag in ("-F", "--form") and "=" in value else value
            if expands(value) and not literal:
                unknown = "a substitution or a variable"
            elif not literal and globs(value) and (flag in _file_body_options() or ref[:1] in ("@", "<")):
                unknown = EXPANDED_NAME
            elif ref in STDIN_REFS or (tool == "wget" and value == "-"):
                for kind, source in (stdin or ("text", ""), *getattr(stdin, "also", ())):
                    if kind == "unknown":
                        unknown = source
                        keyed.append(piped)
                    elif kind == "text":
                        body.append(source)
                    elif kind == "told":
                        text, files, why = stdin_payload((kind, source), folder, send_scan)
                        body.append(text)
                        unreadable += files
                        unknown = unknown or why
                    elif source != NOTHING_FED:
                        text, files, why = body_text(tool, "-T" if tool == "curl" else "--post-file", source,
                                                     folder, send_scan)
                        body.append(text)
                        unreadable += files
                        unknown = unknown or why
            else:
                text, files, why = body_text(tool, flag, value, folder, send_scan)
                body.append(text)
                unreadable += files
                unknown = unknown or why
        elif flag in method_flags and value:
            method = value.upper()
        elif tool == "curl" and flag in registry.words_of("curl", "sends", "config_options") and value is not None:
            # A config holds options as a command line does, and may name more files to send.
            unknown = "options read from a config file"
        elif tool == "curl" and flag in registry.words_of("curl", "sends", "sent_options") and value is not None:
            if flag == "--url":
                urls.append(value)
            before = unknown
            from_file = (flag in HEADER_OPTIONS and value.startswith("@")) or \
                (flag in ("-b", "--cookie") and "=" not in value)
            import curl_parts   # which headers sign in
            if flag in HEADER_OPTIONS and not from_file:
                # A header that signs in is how the sender is known there; any other reaches the destination
                # with whatever it holds, written on the line or in a config.
                keyed += [line for line in value.split("\n") if not curl_parts.CREDENTIAL.match(line)]
            if literal and (from_file or flag in HEADER_OPTIONS):
                # A header or a cookie of a config is taken as written. The lines of a file it reads a header
                # from are looked through as the body is, but those that sign in.
                if from_file and flag in HEADER_OPTIONS:
                    said = body_text(tool, "-T", value[1:], folder, send_scan)[0]
                    body += [line for line in said.split("\n") if not curl_parts.CREDENTIAL.match(line)]
            elif from_file and globs(value):
                unknown = EXPANDED_NAME
            elif from_file and value.lstrip("@") not in STDIN_REFS:
                text, files, why = body_text(tool, "-d", "@" + value.lstrip("@"), folder, send_scan)
                signing_at.add(len(body))
                if flag == "--proxy-header":
                    proxy_at.add(len(body))
                body.append(text)
                unreadable += files
                unknown = unknown or why
            elif from_file:
                unknown = "headers read from the standard input"
            elif not literal and expands(value) \
                    and flag not in registry.words_of("curl", "sends", "credential_options") and \
                    not value.strip().lower().startswith(HEADER_OPTIONS.get(flag, (CREDENTIAL_HEADER,))):
                unknown = "a substitution or a variable"
            if flag == "--proxy-header" and unknown != before:
                unknown, proxy_unknown = before, unknown
        elif tool == "curl" and w in registry.words_of("curl", "sends", "patterns_off_options"):
            patterns_off = True
        elif tool == "curl" and w == "--next":
            next_transfer = True
        elif not w.startswith("-"):
            urls.append(w)
            if expands(w):
                unknown = "a substitution or a variable"
        j += 2 if takes else 1
    # curl expands the patterns of an address unless told not to (and a later transfer of the
    # same command line may not be told): wget does not.
    readings = (False,) if tool != "curl" or (patterns_off and not next_transfer) else \
        (True,) if not patterns_off else (True, False)
    places = list(dict.fromkeys(name for u in urls for globbing in readings
                                for name in places_of(u, send_scan, globbing=globbing)))
    # The paths a call told to connect elsewhere asks for are those of its addresses as curl expands them.
    expanded = [address for u in urls for globbing in readings
                for address in addresses_of(u, globbing=globbing)]
    places += [name for name in [*connections_here(tool, words, command, expanded, send_scan),
                                 *filled_in_here(urls, command, send_scan)] if name not in places]
    # Beside `places`, not in them: a machine on the way does not tell where the call sends.
    onward = [name for name in machines_on_the_way(tool, words, command, send_scan, folder=folder)
              if name not in places]
    # A POST whose path reads (a search, a query) to a service out of this machine: its body
    # and its URL still reach the service and are scanned, but it changes nothing there. An
    # endpoint of this machine is an action here whatever its path says.
    reads = (method in (None, "POST") and bool(places) and UNREAD not in places
             and all(p.startswith("host:") for p in places) and all(reads_by_path(u) for u in urls))
    if not (len(body) > len(proxy_at) or unknown or method in SENDING_METHODS):
        # A fetch: its URL -- the path and the query -- still reaches the host.
        # Decoded as well: `+` and `%20` hide the words a query carries.
        text = "\n".join(urls + [unquote_plus(u) for u in urls])
        signed = (text, "\n".join(body)) if body else None
        text = "\n".join([text, *body])
        out += [Send(p, text, [], UNREAD_WHY if p == UNREAD else proxy_unknown, reading=True,
                     heads="\n".join(heads), signed=signed, addressed="\n".join(keyed)) for p in [*places, *onward]]
        return out
    unknown = unknown or proxy_unknown
    if unknown and not places:
        # what it does carry is judged, as for a send to an address the shell fills in
        out.append(Send("host:?", "\n".join(body), unreadable, unknown, heads="\n".join(heads),
                        signed=signed_apart(body, signing_at), addressed="\n".join(keyed)))
    for place in [*places, *onward]:
        carried = body + (urls + [unquote_plus(u) for u in urls] if reads else [])
        out.append(Send(place, "\n".join(carried), unreadable,
                        UNREAD_WHY if place == UNREAD and not unknown else unknown, reading=reads,
                        heads="\n".join(heads), signed=signed_apart(carried, signing_at),
                        addressed="\n".join(keyed)))
    return out


# --- network commands other than curl / wget --------------------------------------------------
# Each reader takes one simple command and returns its sends. What it sends is scanned like a
# curl body: the text it carries, the files it uploads (a folder counts as a file that cannot be
# scanned), and its standard input.

SOCKET_ADDRESS = re.compile(r"(?i)^(tcp|tcp4|tcp6|udp|udp4|udp6|ssl|openssl|sctp)[\w-]*:(\[[^\]/]*:[^\]/]*\]|[^:,]+)")
# An IPv6 host as scp, rsync and sftp take it, its colons in brackets (the brackets kept: see copy_sends).
SOCAT_PORT = re.compile(r":\d+")
BRACKETED_ADDRESS = re.compile(r"^(?:[^@/\[]*@)?(\[[^\]/]*:[^\]/]*\])")


def valued_letters(tool: str) -> frozenset[str]:
    """The short options of a command that take a value (the value is not a path or a destination)."""
    return registry.letters_of(tool, "sends", "short_options_with_value")


def valued_long(tool: str) -> frozenset[str]:
    """The long options of a command that take a value, where it has any that are not read as flags."""
    return registry.words_of(tool, "sends", "long_options_with_value")


def split_options(words: list[str], short_valued: frozenset[str], long_valued: frozenset[str] = frozenset()):
    """(options, positionals) of a command's arguments; an option's value is kept with it."""
    options, positional, j = [], [], 0
    while j < len(words):
        w = words[j]
        if w == "--":
            positional += words[j + 1:]
            break
        if w.startswith("--"):
            takes = w in long_valued
            options.append((w, words[j + 1] if takes and j + 1 < len(words) else None))
            j += 2 if takes else 1
        elif w.startswith("-") and len(w) > 1:
            # the first letter of a bundle that takes a value takes the rest of the word, or the next word when none is left
            at = next((at for at, letter in enumerate(w[1:], 1) if letter in short_valued), None)
            attached = w[at + 1:] if at is not None else ""
            takes = at is not None and not attached and j + 1 < len(words)
            value = words[j + 1] if takes else (attached or None)
            options.append((f"-{w[at]}" if at is not None else w[:2], value))
            j += 2 if takes else 1
        else:
            positional.append(w)
            j += 1
    return options, positional


def machine_unknown(arg: str) -> bool:
    """Whether the machine a remote argument names is only known when the command runs: it is written
    as a remote path (a `:` before the first `/`, as scp and rsync read one), and a variable or a
    substitution stands before that `:`. An argument with no such `:` (`"$d/"`, `"$DEST"`) is read
    as a path on this machine."""
    if not expands(arg):
        return False
    head, colon, _ = destination_words.without_expansions(arg).partition(":")
    return bool(colon) and "/" not in head and expands(head)


# A remote path whose host is written in brackets (`[host]:path`, `user@[host]:path`), as scp and rsync
# read one, so that an address with colons of its own can stand before the path's `:`.
BRACKETED_HOST = re.compile(r"^(?:[^@/\[\]]+@)?\[([^\[\]]+)\]:(.*)$", re.S)


#: The user of an address OpenSSH reads: all of it before the first `@`, a `/`, a `?` or a `#` too.
OPENSSH_USER = later_pattern(r"^((?:ssh|sftp|scp)://)[^@]*@", re.I)


def without_user(address: str) -> str:
    """An address without its user where OpenSSH reads it: `sftp://a/x@b/y` goes to `b`, not to `a`. Any other
    address as it stands."""
    return OPENSSH_USER.sub(r"\1", address)


def remote_host(arg: str) -> str | None:
    """The host of a remote path (`user@host:path`, `user@[host]:path`, `host::module`, `scp://`/`rsync://`
    URLs), or None for a local path. A `:` inside an expansion of the shell (`${d:-/tmp}/x`) is not the path's."""
    if destination_words.SCHEME.match(arg):
        return next((reading.host for reading in destination_words.read(without_user(arg)) or []), None)
    if bracketed := BRACKETED_HOST.match(arg):
        return bracketed.group(1)
    if expands(arg):
        shown, colon, _ = destination_words.without_expansions(arg).partition(":")
        if not colon or "/" in shown:
            return None
    head, colon, _ = arg.partition(":")
    if not colon or "/" in head or not head:
        return None
    return head.rsplit("@", 1)[-1] or None


def url_host(word: str) -> str | None:
    """The host of a machine written as an address (`ssh://[user@]host[:port]`, `sftp://host/path`); None for any
    other word, and for an address the shell has yet to fill in."""
    return remote_host(word) if destination_words.SCHEME.match(word) and not expands(word) else None


def jumped_by(options: list[tuple[str, str | None]], values: dict[str, str]) -> list[Send]:
    """A send of nothing to each jump host among `options` (`-J`, `-o ProxyJump`): the connection goes through it, so
    nothing goes by way of a machine that is blocked for sending. One only known as the line runs is left out."""
    hosts = [destination_words.filled(jump, values) for jump in jump_hosts.of(options)]
    return [Send(f"host:{host}", "", []) for host in hosts if not expands(host)]


def relayed_sends(words: list[str], line_words: list[list[str]], command: str, folder: CommandFolder,
                  send_scan: Path) -> list[Send]:
    """A send of nothing to each blocked machine a `git push` or a sending gh call is told to go through
    (connected). One no line blocks decides nothing here: what the call carries is judged by the guard's git hooks
    and its gh."""
    tool, settings = os.path.basename(words[0]), []
    if tool == "git":
        if send_program_variables.subcommand(words)[0] != "push":
            return []
        settings = connected.git_proxies(words, line_words)
    elif not send_program_variables.gh_sends(words[1:]):
        return []
    names = machines_on_the_way(tool, words[1:], command, send_scan, settings, folder)
    judged = destinations_read_once(send_scan)
    try:
        names = [name for name in names if judged.where(name) == judged.BLOCK]
    except judged.Broken:
        pass                # the check then refuses for the file that cannot be read
    return [Send(name, "", []) for name in names]


def remote_path(arg: str) -> str | None:
    """The path a remote argument names on its host: absolute (`host:/srv/x`, `scp://host/srv/x`), or
    under the remote home as `~/…` (`host:~/x`, and `host:x`, which scp and rsync read from the home),
    or None (an rsync module, a local path)."""
    if destination_words.SCHEME.match(arg):
        path = destination_words.path_of(without_user(arg))
    elif "::" in arg or remote_host(arg) is None:
        return None
    else:
        path = bracketed.group(2) if (bracketed := BRACKETED_HOST.match(arg)) else arg.partition(":")[2]
        if not path.startswith(("/", "~")):
            path = "~/" + path if path else "~"
    return path if path.startswith("/") or path == "~" or path.startswith("~/") else None


# An absolute path standing in a remote command or the script fed to it.
ABS_PATH = re.compile(r"(?<![\w.~$/-])/[^\s'\"`;|&<>(){}]+")
# A path under the home of the machine a command runs on (`~/data`): an ssh command's home is the
# remote one, and areas.txt names roots there the same way.
HOME_PATH = re.compile(r"(?<![\w.~$/-])~(?:/[^\s'\"`;|&<>(){}]*)?(?![\w.-])")


def remote_roots(send_scan: Path) -> list[tuple[str, str, str]]:
    """The roots on other machines areas.txt names (corpus-scan's load_remote_areas). A file that
    cannot be read gives none: the send is then judged by its machine's line, and the scan that
    reads the same file refuses."""
    try:
        return corpus_module(send_scan).load_remote_areas()
    except Exception:  # noqa: BLE001
        return []


def remote_paths(command: str, cwd: str, send_scan: Path) -> list[tuple[str, str]]:
    """(host, absolute path) for every path on another machine a command names: the remote
    arguments of scp / rsync, and the absolute paths of an ssh command and of what it is fed."""
    try:
        commands = simple_commands(command)
    except ValueError:
        return []
    found = []
    values = destination_words.known_values(command)
    for (words, stdin), folder in zip(commands, CommandFolder.along(commands, cwd, command)):
        tool, args = os.path.basename(words[0]), words[1:]
        if tool in ("scp", "rsync"):
            _, paths = split_options(args, valued_letters(tool), valued_long(tool) if tool == "rsync" else frozenset())
            paths = [destination_words.filled(a, values) for a in paths]
            found += [(h, p) for a in paths if (h := remote_host(a)) and (p := remote_path(a))]
        elif tool == "ssh":
            _, machine, carried = gate_checks.ssh_words(args)
            if machine is not None:
                text = stdin_payload(stdin, folder, send_scan)[0]
                host = destination_words.filled(machine, values).rsplit("@", 1)[-1]
                said = "\n".join([*carried, text])
                found += [(host, p) for p in ABS_PATH.findall(said) + HOME_PATH.findall(said)]
    return found


def local_payload(ref: str, folder: CommandFolder, send_scan: Path,
                  left_out: rsync_excluded.LeftOut | None = None, *,
                  follows: bool = False) -> tuple[str, list[tuple[Path, str]], str | None]:
    """(text, unreadable, unknown) of sending a local path, a relative one read from each folder the
    command may stand in: a file's text, or the path itself when it cannot be scanned (a folder, or a
    file whose text cannot be taken out). A path that is not there in any of them, or that folders not
    all known put out of reach, is a body that is only known when it runs: the command line may make
    the file before it sends it."""
    if (paths := folder.paths_of(ref)) is None:
        return "", [], FOLDER_UNKNOWN
    paths, replaced = replaced_files.with_sources(paths)
    text, unreadable, unknown = paths_payload(paths, send_scan, left_out, follows=follows)
    return text, unreadable, replaced or unknown


def paths_payload(paths: list[Path], send_scan: Path,
                  left_out: rsync_excluded.LeftOut | None = None, *,
                  follows: bool = False) -> tuple[str, list[tuple[Path, str]], str | None]:
    """(text, unreadable, unknown) of sending every one of `paths` that is there; FILE_ABSENT when none is."""
    texts: list[str] = []
    unreadable: list[tuple[Path, str]] = []
    for path in paths:
        try:
            found = path_checks.kind(path)
        except path_checks.Unjudged:
            unreadable.append((path, "a path that cannot be read"))
            continue
        if found == path_checks.FOLDER:
            # it stays unread, since what a copy takes of it is not told here; its files are read besides, so that
            # what they hold is judged as when each is named
            unreadable.append((path, "a folder"))
            add_folder(path, send_scan, texts, left_out, follows=follows)
        elif found == path_checks.FILE:
            add_file(path, send_scan, texts, unreadable)
    if not texts and not unreadable:
        return "", [], FILE_ABSENT
    return "\n".join(texts), unreadable, None


def stdin_payload(stdin, folder: CommandFolder, send_scan: Path) -> tuple[str, list[tuple[Path, str]], str | None]:
    """(text, unreadable, unknown) for a command's standard input, a file's name read from each folder
    the command may stand in. zsh gives a command every input written for it, so what the others hold
    (Input.also) goes with the one bash gives."""
    if stdin is None:
        return "", [], None
    read = [_input_payload(each, folder, send_scan) for each in (stdin, *getattr(stdin, "also", ()))]
    return ("\n".join(text for text, _, _ in read), [each for _, files, _ in read for each in files],
            next((unknown for _, _, unknown in read if unknown), None))


def _input_payload(stdin, folder: CommandFolder, send_scan: Path) -> tuple[str, list[tuple[Path, str]], str | None]:
    """stdin_payload of one input."""
    kind, source = stdin
    if kind == "unknown":
        return "", [], source
    if kind == "text":
        return source, [], None
    if kind == "told":
        paths, replaced = replaced_files.with_sources(list(source.paths))
        text, unreadable, unknown = paths_payload(paths, send_scan) if paths else ("", [], None)
        return "\n".join([text, *source.texts]), unreadable, replaced or unknown
    if source == NOTHING_FED:
        return "", [], None
    if (paths := folder.paths_of(source)) is None:
        return "", [], FOLDER_UNKNOWN
    # The shell cannot open a file that is not there, unless the command line makes it before this command runs.
    paths, replaced = replaced_files.with_sources([path for path in paths if path_checks.exists(path, untold=False)])
    text, unreadable, unknown = paths_payload(paths, send_scan)
    return text, unreadable, replaced or unknown


def reads_a_file(stdin) -> bool:
    """Whether any of a command's inputs is a file that holds something."""
    return stdin is not None and any(kind in ("file", "told") and source != NOTHING_FED
                                     for kind, source in (stdin, *getattr(stdin, "also", ())))


#: Why what a copy takes is not known: the send gate reads the file as the copy finds it.
WRITTEN_BY_LINE = "a file the command line writes before it is copied"
#: The same, where which file it is comes from the run: the gate reads the one that is sent.
UNPLACED = "a file the command line names, or writes beside, by a name it only has as it runs"


def line_assignments(command: str, values: dict[str, str]) -> list[str]:
    """Each `NAME=value` the line gives a variable (ahead of a program, in `env`, in `export`), with the variables of
    `values` written out."""
    return [destination_words.VARIABLE.sub(lambda m: values.get(m.group(1) or m.group(2), m.group(0)), step.word)
            for step in assignment_steps(command) if step.kind == "set" and not step.removes]


#: An option of ssh whose value names who signs in, at the machine or at a jump on the way to it.
NAMES_LOGIN = re.compile(r"\s*(?:user|proxyjump)\b", re.IGNORECASE)


def signed_in_as(options: list[tuple[str, str | None]], letters: tuple[str, ...]) -> list[str]:
    """The values of the options that name who signs in: those of `letters`, and `-o User=` or `-o ProxyJump=`."""
    return [value for option, value in options
            if value and (option in letters or option == "-o" and NAMES_LOGIN.match(value))]


def copy_follows(tool: str, words: list[str]) -> bool:
    """Whether a copy of `words` sends what a link to a folder leads to, by the program's table: always (`follows`:
    scp, aws) but with an option that keeps links as they are (`keep_options`), else with an option that says so
    (`follow_options`), alone or in a bundle of letters."""
    always = tool in registry.names_with("walks", follows=True)
    marks = registry.words_of(tool, "walks", "keep_options" if always else "follow_options")
    said = any(word in marks or re.fullmatch(r"-[A-Za-z]+", word) is not None and not marks.isdisjoint(word[1:])
               for word in words)
    return always != said


def copy_sends(tool: str, words: list[str], folder: CommandFolder, send_scan: Path, values: dict[str, str],
               command: str) -> list[Send]:
    """scp / rsync: local sources copied to a remote destination (the last path), and what ssh takes there beside them
    (gate_checks.carried_beside, of the line `command`). A copy from another machine sends that alone. `values` are the
    variables whose value the command line leaves in no doubt: they are written out in the paths."""
    options, paths = split_options(words, valued_letters(tool), valued_long(tool) if tool == "rsync" else frozenset())
    paths = [destination_words.filled(path, values) for path in paths]
    if len(paths) < 2:
        return []
    assignments = line_assignments(command, values)
    # rsync's own letters are not ssh's: its options for ssh are those of its remote shell
    ssh_options = options
    if tool == "rsync":
        ssh_options = []
        for shell in local_commands(tool, words, assignments):
            with contextlib.suppress(ValueError):
                program, *handed = shell_words(shell) or [""]
                if os.path.basename(program) == "ssh":
                    ssh_options += split_options(handed, valued_letters("ssh"))[0]
    beside = gate_checks.carried_beside(ssh_options, assignments)
    untold = RUNTIME_WORD if any(map(expands, beside)) else None
    unknown_machine = machine_unknown(paths[-1])
    # The words that name a place on another machine reach it: who signs in there, and the path.
    named = [path for path in paths if remote_host(path) is not None or machine_unknown(path)]
    # scp's own `-l` and rsync's are no login: rsync's ssh has its own
    signs_in = signed_in_as(ssh_options, ("-J",) if tool == "scp" else ("-l", "-J") if ssh_options is not options else ())
    handed = handed_beside(ssh_options)
    addressed = "\n".join([*named, *signs_in, *handed])
    if not unknown_machine and (host := remote_host(paths[-1])) is None:
        sources = dict.fromkeys(filter(None, map(remote_host, paths[:-1]))) if beside or handed else ()
        return [Send(f"host:{source}", "\n".join(beside), [], untold, addressed=addressed) for source in sources]
    texts, unreadable, unknown = [], [], None
    local = [source for source in paths[:-1] if remote_host(source) is None]
    excluded = ()
    if tool == "rsync":
        typed = split_options(words, valued_letters(tool), valued_long(tool))[1]     # as written, no value filled in
        excluded = rsync_excluded.patterns(words, options, typed[:-1], folder)
    follows = copy_follows(tool, words)
    for source in local:
        text, files, why = local_payload(source, folder, send_scan, rsync_excluded.for_source(excluded, source),
                                         follows=follows)
        if not why and replaced_files.written_by_line(folder.paths_of(source) or ()):
            why = WRITTEN_BY_LINE
        texts.append(text)
        unreadable += files
        unknown = unknown or why
    unknown = EXPANDED_NAME if any(globs(source) for source in local) else unknown
    unknown = unknown or (RUNTIME_WORD if any(expands(source) for source in local) else untold)
    doubt = UNPLACED if local and replaced_files.unplaced() else ""
    texts += beside
    if unknown_machine:
        return [Send(UNREAD, "\n".join(texts), unreadable, unknown or MACHINE_UNKNOWN, doubt=doubt, addressed=addressed)]
    # The path it lands at decides where it sits when a root on that machine holds it (send-scan)
    landing = remote_path(paths[-1])
    if bracketed := BRACKETED_ADDRESS.match(paths[-1]):
        # its colons are not the one before a path: the whole address is the machine, and no root is named so
        host, landing = bracketed.group(1), None
    place = f"host:{host}:{landing}" if landing else f"host:{host}"
    return [Send(place, "\n".join(texts), unreadable, unknown, doubt=doubt, addressed=addressed),
            *jumped_by(ssh_options, values)]


# A word that starts as a path does (`/x`, `~/x`, `./x`, `$D/x`, `name/x`, `--dir=/x`, `2>/x`). A sentence in
# another script that only holds a `/` is no path.
PATH_WORD = later_pattern(r"""^[0-9<>&("'`]*(?:~|\.{1,2}|\$\{?\w+\}?|[\w.+@=:,-]*)/""", re.ASCII)


def without_paths(typed: str) -> str:
    """A command line without the words that are paths: typed on another machine or into a terminal, they
    name folders there. An address (`://`) stays."""
    return "\n".join(" ".join(word for word in line.split() if "://" in word or not PATH_WORD.match(word))
                     for line in typed.splitlines())


#: Why a place a line names takes nothing from an sftp with no `-b`: what a session does there is only told as it runs.
SFTP_AS_IT_RUNS = "sftp takes its commands as it runs"
#: An escape `echo` or `printf` may turn into another character: what it prints is then not what the line writes.
OTHER_ESCAPE = re.compile(r"\\(?![nt])")


def written_into_pipe(stdin: tuple | None) -> tuple | None:
    """`stdin`, as the text it is where the line writes out all that a pipe feeds: a single `echo` of plain words, or a
    `printf` of one plain format. A group, a loop or any other program that feeds the pipe leaves it as it was."""
    feeder = getattr(stdin, "fed_by", ())
    if stdin != ("unknown", "a pipe") or stdin.also or not feeder:
        return stdin
    program, words = feeder[0], feeder[1:]
    if any(word.expands or word.globs or OTHER_ESCAPE.search(word) for word in feeder) \
            or not (program == "echo" or program == "printf" and len(words) == 1 and "%" not in words[0]):
        return stdin
    return Input("text", " ".join(words))


def words_fed(stdin: tuple | None) -> str:
    """The words of the `echo` or `printf` that feeds a pipe, where the line spells them all, else "". A key look goes
    by them; they are not what the pipe holds (written_into_pipe)."""
    feeder = getattr(stdin, "fed_by", ())
    if stdin != ("unknown", "a pipe") or stdin.also or not feeder or feeder[0] not in ("echo", "printf") \
            or any(word.expands or word.globs for word in feeder):
        return ""
    return " ".join(feeder[1:])


def sftp_sends(words: list[str], stdin: tuple | None, folder: CommandFolder, send_scan: Path, values: dict[str, str],
               command: str) -> list[Send]:
    """sftp destination: its commands -- the file `-b` names, else its standard input -- and what ssh takes there beside
    them (gate_checks.carried_beside, of the line `command`). With no `-b` a place a line names takes none of it
    (Send.closed). Otherwise it is judged by what it holds, and what the line does not tell is left to the send gate.
    The files its commands upload are not read."""
    options, machine, behind = gate_checks.sftp_words(words)
    if machine is None:
        return []
    batch = gate_checks.batch_file(options)
    if batch is None:
        text, unreadable, unknown = stdin_payload(written_into_pipe(stdin), folder, send_scan)
    else:
        name = destination_words.filled(batch, values)
        text, unreadable, unknown = local_payload(name, folder, send_scan)
        if not unknown and replaced_files.written_by_line(folder.paths_of(name) or ()):
            unknown = WRITTEN_BY_LINE
        unknown = RUNTIME_WORD if expands(name) else unknown
    beside = gate_checks.carried_beside(options, line_assignments(command, values))
    remedy = VALUE_REMEDY if not unknown and any(map(expands, beside)) else ""
    if remedy:
        unknown = RUNTIME_WORD
    doubt = UNPLACED if (batch or reads_a_file(stdin)) and replaced_files.unplaced() else ""
    machine = destination_words.filled(machine, values)
    # who signs in there and the paths named reach the machine too: looked at for a key only
    addressed = "\n".join([machine, *behind, *signed_in_as(options, ("-J",)), *handed_beside(options)])
    host = bracketed.group(1) if (bracketed := BRACKETED_ADDRESS.match(machine)) \
        else url_host(machine) or machine.rsplit("@", 1)[-1].split(":", 1)[0]
    payload = "\n".join([*beside, text]) if beside else text
    closed = "" if any(option == "-b" for option, _ in options) else SFTP_AS_IT_RUNS
    return [Send(f"host:{host}", payload, unreadable, unknown, remedy=remedy, doubt=doubt, closed=closed,
                 addressed=addressed), *jumped_by(options, values)]


def shell_sends(tool: str, words: list[str], stdin, folder: CommandFolder, send_scan: Path,
                values: dict[str, str], command: str) -> list[Send]:
    """ssh host [command] / nc host port: the command's words and standard input, and what ssh takes there beside them
    (gate_checks.carried_beside, of the line `command`). `values` are the variables whose value the command line leaves
    in no doubt: the host is written out."""
    if tool == "ssh":
        options, machine, carried = gate_checks.ssh_words(words)
    else:
        options, positional = split_options(words, valued_letters("nc"))
        machine, carried = positional[0] if positional else None, []
    flags = {o for o, _ in options}
    if machine is None or (tool != "ssh" and ("-l" in flags)):
        return []
    # `ssh -n` and `-f` read nothing but /dev/null, whatever the group they stand in is fed: options of ssh, not of
    # the command it runs there (`ssh h sed -n p`).
    if tool == "ssh" and gate_checks.reads_nothing(words) and getattr(stdin, "inherited", False):
        stdin = None
    host_word = destination_words.filled(machine, values)
    host = url_host(host_word) or host_word.rsplit("@", 1)[-1]
    host = host.rstrip(".") or host     # the roots on that machine are looked up by it below
    signs_in = [host_word.rsplit("@", 1)[0]] if "@" in host_word else []
    if tool == "ssh":
        signs_in += [*signed_in_as(options, ("-l", "-J")), *handed_beside(options)]
    # The words of an `echo` or a `printf` that feeds the pipe are on the line: a key there is looked for now, also
    # where the gate will leave this input unread (a `bash -c` to a machine no line names).
    if (written := words_fed(stdin)) and not (tool == "ssh" and gate_checks.reads_nothing(words)):
        signs_in.append(written)
    addressed = "\n".join(signs_in)
    text, unreadable, unknown = stdin_payload(stdin, folder, send_scan)
    doubt = UNPLACED if tool == "ssh" and reads_a_file(stdin) and replaced_files.unplaced() else ""
    if tool != "ssh" and ({"-e", "-c"} & flags):
        unknown = unknown or "a program nc runs"
    beside = gate_checks.carried_beside(options, line_assignments(command, values)) if tool == "ssh" else []
    remedy = VALUE_REMEDY if not unknown and any(expands(w) for w in [*carried, *beside]) else ""
    if remedy:
        unknown = RUNTIME_WORD
    if not (carried or stdin or beside):
        return [Send(f"host:{host}", "", [], addressed=addressed, keys_only=True)] if addressed else []
    # ssh sends its remote command as one line, its words joined by spaces.
    line = [" ".join(carried)] if carried else []
    said = [*line, *beside]
    payload = "\n".join([*said, text]) if said else text
    spoken = "\n".join([without_paths("\n".join(said)), text]) if said else None
    if expands(host):
        return [Send(UNREAD, payload, unreadable, unknown or MACHINE_UNKNOWN, remedy=remedy, spoken=spoken, doubt=doubt,
                     addressed=addressed)]
    # A command that names folders of areas on that machine is judged as sent into them; one that
    # names none, by the machine's own line. One that does not keep to those folders (remote_writes), and what
    # ssh takes there beside the command, are judged by the machine's line as well.
    roots = remote_roots(send_scan) if tool == "ssh" else []
    corpus = corpus_module(send_scan) if roots else None
    places = sorted({f"host:{host}:{p}" for p in ABS_PATH.findall("\n".join([*line, text]))
                     if corpus and corpus.remote_area(host, p, roots)})
    if not places or beside or not remote_writes.keeps_inside(
            " ".join(carried), text, lambda path: corpus.remote_area(host, path, roots) is not None):
        places.append(f"host:{host}")
    sends = [Send(place, payload, unreadable, unknown, remedy=remedy, spoken=spoken) for place in places]
    if len(places) > 1 and places[-1] == f"host:{host}":
        # the machine holds those folders: where they lie is no news to it, so its own line is not asked about a path
        beyond = ABS_PATH.sub(lambda path: "" if corpus.remote_area(host, path.group(), roots) else path.group(), text)
        sends[-1] = sends[-1]._replace(payload="\n".join([*map(without_paths, line), *beside, beyond]))
    for jump in jump_hosts.of(options) if tool == "ssh" else []:       # the connection is made to each jump host too
        jump = destination_words.filled(jump, values)
        sends.append(Send(UNREAD, payload, unreadable, unknown or MACHINE_UNKNOWN, remedy=remedy, spoken=spoken)
                     if expands(jump) else Send(f"host:{jump}", payload, unreadable, unknown, remedy=remedy, spoken=spoken))
    return [send._replace(doubt=doubt, addressed=addressed) for send in sends]


def mail_sends(tool: str, words: list[str], stdin, folder: CommandFolder, send_scan: Path) -> list[Send]:
    """mail / mailx / sendmail: each recipient's domain; the subject, attachments and body."""
    options, positional = split_options(words, valued_letters("mail"))
    recipients = [p for p in positional if "@" in p] + [v for o, v in options if o in ("-c", "-b") and v]
    text, unreadable, unknown = stdin_payload(stdin, folder, send_scan)
    texts = [v for o, v in options if o == "-s" and v] + [text]
    for o, v in options:
        if o == "-a" and v:
            t, files, why = local_payload(v, folder, send_scan)
            texts.append(t)
            unreadable += files
            unknown = unknown or why
    if not recipients:
        return [Send("mail:?", "\n".join(texts), unreadable, unknown or "recipients read from the message")]
    domains = dict.fromkeys(r.rsplit("@", 1)[-1].strip(">,").lower() for r in recipients)
    return [Send(f"mail:{d}", "\n".join(texts), unreadable, unknown) for d in domains]


def osascript_sends(words: list[str], stdin, command: str, folder: CommandFolder, send_scan: Path) -> list[Send]:
    """osascript: each application its script names; the script is the payload. The script is its
    `-e` lines, or standard input when there are none and no script file is named (a text file it
    names is read by code_sends). A script only known when it runs is sent to `app:?`."""
    options, positional = split_options(words, valued_letters("osascript"))
    codes = [v for o, v in options if o == "-e" and v]
    unknown = None
    # A heredoc's lines reach the shell reader as words after the command: they name no script file.
    if not codes and stdin and stdin[1] == "a heredoc":
        codes = [m.group(3) for m in HEREDOC.finditer(command)]
    elif not codes and not positional:
        text, _, unknown = stdin_payload(stdin, folder, send_scan)
        codes = [text]
    code = "\n".join(codes)
    if unknown:
        return [Send("app:?", code, [], unknown)]
    return [Send(f"app:{name}", code, []) for name in apple_events.applications(code)]


def http_sends(words: list[str], stdin, folder: CommandFolder, send_scan: Path, command: str = "") -> list[Send]:
    """HTTPie (`http` / `https` / `xh`): the request items after the URL, and standard input."""
    options, positional = split_options(words, valued_letters("http"), valued_long("http"))
    if positional and positional[0].isupper():
        method, positional = positional[0], positional[1:]
    else:
        method = None
    if not positional:
        return []
    url, items = positional[0], positional[1:]
    url_read = f"http://localhost{url}" if url.startswith(":") else url
    places = places_of(url_read, send_scan)
    places += [name for name in [*connections_here("http", words, command, [url_read], send_scan),
                                 *filled_in_here([url], command, send_scan)] if name not in places]
    texts, unreadable, unknown_file = [], [], None
    for item in items:
        m = re.match(r"^([^=:@]*)(:=@|=@|@|:=|==|=|:)(.*)$", item)
        if m and m.group(2) in (":=@", "=@", "@"):
            t, files, why = local_payload(m.group(3), folder, send_scan)
            texts.append(t)
            unreadable += files
            unknown_file = unknown_file or why
        else:
            texts.append(item)
    text, files, unknown = stdin_payload(stdin, folder, send_scan)
    unknown = unknown or unknown_file
    places += [name for name in machines_on_the_way("http", words, command, send_scan, folder=folder)
               if name not in places]
    unknown = unknown or ("a substitution or a variable" if any(expands(i) for i in items) else None)
    unknown = unknown or (EXPANDED_NAME if any(globs(i) and "@" in i for i in items) else None)
    if not (items or stdin or method in SENDING_METHODS):
        # A fetch, as curl's: its URL still reaches the host, and an endpoint of this machine
        # that a line closes is closed to it.
        return [Send(place, "\n".join([url, unquote_plus(url)]), [], UNREAD_WHY if place == UNREAD else None,
                     reading=True) for place in places]
    return [Send(place, "\n".join([*texts, text]), unreadable + files,
                 UNREAD_WHY if place == UNREAD and not unknown else unknown) for place in places]


def bucket_place(tool: str, word: str) -> str | None:
    """The destination a path of a copy names (`s3:<bucket>`, `rclone:<remote>`), or None for one on this machine."""
    if scheme := re.match(r"^(s3|gs)://([^/]+)", word):
        return f"{scheme.group(1)}:{scheme.group(2)}"
    if tool == "rclone" and ":" in word and not word.startswith(("/", ".", "~")):
        return f"rclone:{word.split(':', 1)[0]}"
    return None


#: The kind of place each tool copies to, for one whose place the line does not tell (`s3:?`).
UNTOLD_KINDS = {"aws": "s3", "gcloud": "gs", "gsutil": "gs", "rclone": "rclone"}


def untold_place_sends(kind: str, texts: list[str]) -> list[Send]:
    """The send of what can be read to a place of `kind` the line does not tell (`s3:?`): it is judged as a place no
    line names. Nothing is stopped for what cannot be told of it."""
    text = "\n".join(filter(None, texts))
    return [Send(f"{kind}:?", text, [], None)] if text else []


def object_sends(words: list[str], folder: CommandFolder, send_scan: Path, values: dict[str, str]) -> list[Send]:
    """aws s3api: the file a command uploads as the body of an object (programs/aws.toml says which commands and
    options), to the bucket `--bucket` names."""
    options = {command: frozenset(entry["file_body_options"]) for entry in registry.entries("aws", "sends")
               if "file_body_options" in entry for command in entry["subcommands"]}
    at = bucket_copies.api_at(words, frozenset(options))
    if at is None:
        return []
    after = words[at + 1:]
    sources = [destination_words.filled(word, values) for word in bucket_copies.option_values(after, options[words[at]])]
    if not sources:
        return []
    texts, unreadable, unknown = [], [], None
    for source in sources:
        text, files, why = local_payload(source, folder, send_scan)
        texts.append(text)
        unreadable += files
        unknown = unknown or why
    named = bucket_copies.option_values(after, frozenset({"--bucket"}))
    bucket = destination_words.filled(named[-1], values) if named else ""
    if not bucket or expands(bucket):
        return untold_place_sends("s3", texts)
    return [Send(f"s3:{bucket}", "\n".join(texts), unreadable,
                 EXPANDED_NAME if any(map(globs, sources)) else unknown)]


def copy_options(tool: str) -> bucket_copies.Options:
    """How `tool` reads the options of a copy (the `[[sends]]` rows of its file of the program table)."""
    rows = registry.entries(tool, "sends")
    return bucket_copies.Options(registry.words_of(tool, "sends", "options_with_value"),
                                 registry.words_of(tool, "sends", "flag_options"),
                                 takes_dashes=any(row.get("values_take_dashes") for row in rows),
                                 ahead_only=any(row.get("options_ahead_only") for row in rows))


def bucket_sends(tool: str, words: list[str], stdin, folder: CommandFolder, send_scan: Path,
                 values: dict[str, str]) -> list[Send]:
    """aws s3 / gcloud storage / gsutil / rclone: local sources copied to a bucket or a remote (bucket_copies.py says
    which word is which), a place the line keeps in a variable (`values`) written out. An rclone write to an address
    given on the spot carries the word it goes to and the address too. A word that begins with a variable or a
    substitution the line does not tell may be the place as well: what can be read is sent to `<kind>:?`. The value
    of a listed option is no source; it is read as text, as it may go with what is copied (a header, metadata)."""
    def place(word: str) -> str | None:
        return bucket_place(tool, destination_words.filled(word, values))

    def is_place(word: str) -> bool:
        return place(word) is not None

    def is_url(word: str) -> bool:
        return bool(re.match(r"^(s3|gs)://", destination_words.filled(word, values)))

    def untold(word: str) -> bool:
        written = destination_words.filled(word, values)
        return expands(written) and written.startswith(("$", "`"))

    def is_written(word: str) -> bool:
        # whole in the line, and nothing the tool opens: `aws` reads `file://x` as the content of x. `filled` drops the
        # mark of an expansion that holds no `$` or backtick (`<(cat x)`), so that one is asked of the word as typed.
        if expands(word) and not re.search(r"[$`]", word):
            return False
        written = destination_words.filled(word, values)
        return not (expands(written) or globs(written) or written.startswith(("file://", "fileb://"))
                    or place(word) is not None)

    at = bucket_copies.verb_at(tool, words)
    if at is None:
        return []
    fed, after = words[at] == "rcat", words[at + 1:]
    addresses: list[str] = []
    if tool == "rclone":
        _, before = rclone_reads.flag_addresses(words[1:at])
        after, addresses = rclone_reads.flag_addresses(after)     # `--s3-endpoint <url>` is no path it copies
        addresses = before + addresses
    # an address flag is taken out of the words above, so which word an option stands before is no longer as typed
    options = bucket_copies.Options() if addresses else copy_options(tool)
    given = bucket_copies.paths(after, options, is_written)
    if addresses and len(given) < (1 if fed else 2):
        given = bucket_copies.paths(words[at + 1:])   # the flag took no value: the word after it is a place
    out = []
    named = bucket_copies.targets(given, is_place, fed=fed)
    unnamed = [] if named else bucket_copies.untold_targets(given, is_place, untold, is_url, fed=fed)
    for target_at in named or unnamed:
        target = destination_words.filled(given[target_at].word, values)
        where: list[str] = []
        if tool == "rclone" and named:
            if not addresses and rclone_reads.stays_on_machine(target):
                continue
            if addresses or rclone_reads.names_place(target):
                where = [target, *addresses]
        elif addresses:
            where = [target, *addresses]
        texts, unreadable, unknown = [], [], None
        if fed:
            text, unreadable, unknown = stdin_payload(stdin, folder, send_scan)
            texts.append(text)
        else:
            before = [path for path in given[:target_at]
                      if not re.match(r"^(s3|gs)://", path.word) and not (tool == "rclone" and remote_host(path.word))]
            # a value is set aside only beside a file: with none there, one of these words may be what goes (`gsutil cp -I`)
            beside = [path for path in before if not path.aside]
            local = [path.word for path in beside or before]
            texts += [destination_words.filled(path.word, values) for path in before if beside and path.aside]
            for source in local:
                # `-` is the standard input: read where the place is untold, so that what it carries is looked at
                t, files, why = (stdin_payload(stdin, folder, send_scan) if unnamed and source == "-"
                                 else local_payload(source, folder, send_scan, follows=copy_follows(tool, words)))
                texts.append(t)
                unreadable += files
                unknown = unknown or why
            unknown = EXPANDED_NAME if any(globs(p) for p in local) else unknown
        if named:
            out.append(Send(place(given[target_at].word), "\n".join(filter(None, [*texts, *where])), unreadable, unknown))
        else:
            out += untold_place_sends(UNTOLD_KINDS[tool], [*texts, *where])
    return out


def rclone_read_sends(words: list[str], values: dict[str, str], line: str = "") -> list[Send]:
    """rclone: what it takes from a remote is a reading call to `rclone:<remote>` (service_reads.rclone_reads).
    The path it names is text the call carries, as is an address a flag hands over; the id of a Drive file
    names an object the remote holds. A remote set up on the spot on this machine is not sent to; a configured
    one is read by its lines, whatever its settings say. `line` is the command line the words stand in."""
    addresses = rclone_reads.flag_addresses([destination_words.filled(word, values) for word in words])[1]
    out = []
    for remote, arguments in rclone_reads.reads(words, line):
        path = arguments.get("path", "")
        if not addresses and rclone_reads.stays_on_machine(path):
            continue
        out.append(Send(f"rclone:{remote}", "\n".join(filter(None, [path, *addresses])), [],
                        reading=True, handles=arguments.get("id", ""),
                        arguments={**arguments, "path": rclone_reads.without_settings(path)} if path else arguments))
    return out


def rclone_write_sends(words: list[str], values: dict[str, str], line: str = "") -> list[Send]:
    """rclone: what it changes on a remote (service_reads.rclone_writes), a variable the line set written
    out, for the senders.txt lines alone (`held_only`): the send itself is bucket_sends'."""
    written = [destination_words.filled(word, values) for word in words]
    return [Send(f"rclone:{remote}", "", [], arguments=arguments, held_only=True)
            for remote, arguments in rclone_writes.writes(written, line)]


def socat_sends(words: list[str]) -> list[Send]:
    """socat relays whatever it reads to a network address: its payload cannot be named."""
    return [Send(f"host:{host}", "", [], "socat relays whatever it reads") for host, _ in socat_ends(words)
            if host not in LOOPBACK]


def socat_ends(words: list[str]) -> list[tuple[str, str]]:
    """The host and the port of each network address socat is given."""
    return [(m.group(2), (SOCAT_PORT.match(w[m.end():]) or [""])[0].lstrip(":")) for w in words[1:]
            if (m := SOCKET_ADDRESS.match(w))]


# WebSocket clients: a `ws://` or `wss://` address among the words, and wscat's message to send.
WS_ADDRESS = re.compile(r"(?i)^wss?://\S+$")


def ws_sends(words: list[str], stdin, folder: CommandFolder, send_scan: Path) -> list[Send]:
    """websocat / wscat: standard input, and the message wscat is given to send (`-x`), go to the
    address it connects to. With neither, the client only listens: a reading call, whose address
    still reaches the host."""
    addresses = [w for w in words if WS_ADDRESS.match(w)]
    places = list(dict.fromkeys(p for a in addresses for p in places_of(a, send_scan)))
    message_options = registry.words_of("websocat", "sends", "message_options") | registry.words_of("wscat", "sends", "message_options")
    said = [words[i + 1] for i, w in enumerate(words[:-1]) if w in message_options]
    text, unreadable, unknown = stdin_payload(stdin, folder, send_scan)
    if any(expands(w) for w in said):
        unknown = unknown or "a substitution or a variable"
    if not (said or stdin):
        return [Send(place, "\n".join(addresses), [], UNREAD_WHY if place == UNREAD else None, reading=True)
                for place in places]
    return [Send(place, "\n".join([*said, text]), unreadable,
                 UNREAD_WHY if place == UNREAD and not unknown else unknown) for place in places]


# tmux commands that type into a pane, as whoever sits at that terminal would.


def tmux_session(server: list[str], target: str | None) -> str:
    """The name of the tmux session a target is in, asked of tmux itself (a target may be a
    prefix, a pattern or a pane id; none is the pane the command runs in). `?` when tmux cannot
    say and the target does not spell a session's name."""
    import subprocess   # loaded where it is used: most calls run no other program
    target = target or os.environ.get("TMUX_PANE")
    try:
        r = subprocess.run(["tmux", *server, "display-message", "-p", *(["-t", target] if target else []),
                            "#{session_name}"], capture_output=True, text=True, timeout=5)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        pass
    if not target or target[0] in "%@${":
        return "?"
    return target.lstrip("=").split(":", 1)[0] or "?"


def tmux_sends(words: list[str]) -> list[Send]:
    """tmux typing into a pane (`send-keys`, `paste-buffer`, `pipe-pane`), named `tmux:<session>`:
    the keys land in that terminal as if typed there. Like a `local:` name it stays on this
    machine, so only a line of destinations.txt that names `tmux:` reaches it. A typing command
    wrapped in another (`run-shell`, `if-shell`) is named `tmux:?`. A `;` word (`\\;` to the shell)
    ends one tmux command and starts the next."""
    server, j = [], 0
    while j < len(words) and words[j].startswith("-"):
        take = 2 if words[j] in registry.words_of("tmux", "sends", "server_options_with_value") else 1
        server += words[j:j + take]
        j += take
    out, command = [], []
    for word in [*words[j:], ";"]:
        if word == ";":
            out += tmux_command(server, command) if command else []
            command = []
        else:
            command.append(word)
    return out


def tmux_command(server: list[str], words: list[str]) -> list[Send]:
    """The send of one tmux command, after the server's options (tmux_sends)."""
    verb, rest = words[0], words[1:]
    if verb not in registry.words_of("tmux", "sends", "subcommands"):
        inside = [w for w in rest if registry.regex("tmux", "sends", "inside_pattern").search(w)]
        return [Send("tmux:?", "\n".join(inside), [])] if inside else []
    target, keys, k = None, [], 0
    while k < len(rest):
        w = rest[k]
        if w in registry.words_of("tmux", "sends", "options_with_value") and k + 1 < len(rest):
            target = rest[k + 1] if w == "-t" else target
            k += 2
            continue
        if w.startswith("-t") and len(w) > 2:
            target = w[2:]
        elif not w.startswith("-") or keys:
            keys.append(w)
        k += 1
    typed = "\n".join(keys)
    return [Send(f"tmux:{tmux_session(server, target)}", typed, [], spoken=without_paths(typed))]


# The options read as handing code to a program whose row of the table lists neither an option nor a subcommand for it.
UNLISTED_CODE_FLAGS = frozenset({"-c", "-e", "--eval", "-E", "-r"})
# An address as far as a space or a quote ends it: its path and its query hold what a reading call says.
ADDRESS = later_pattern(r"(?i)\b(?:https?|wss?|ftp)://[^\s'\"`<>\\]+")
URL = re.compile(r"(?i)\b(?:https?|wss?|ftp)://[A-Za-z0-9.-]+(?::\d+)?(?:/[^\s'\"`\\)<>]*)?")
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n(.*?)\n\s*\2\s*(?:\n|$)", re.S)


# ssh options whose value is a command line ssh runs on this machine (`-o ProxyCommand=...`).
LOCAL_COMMAND = later_pattern(r"(?is)^\s*(?:ProxyCommand|LocalCommand|KnownHostsCommand)\s*[=\s]\s*(.+)$")


def local_commands(tool: str, args: list[str], assignments: Sequence[str] = ()) -> list[str]:
    """The command lines ssh, scp, sftp or rsync runs on this machine: an ssh option that runs one
    (`-o ProxyCommand=...`), and rsync's remote shell, itself a command line: `-e` / `--rsh`, and only where neither is
    there the RSYNC_RSH among the line's `assignments` (`NAME=value`)."""
    if tool == "rsync":
        options, _ = split_options(args, valued_letters("rsync"), valued_long("rsync"))
        named = [v for o, v in options if v and o in ("-e", "--rsh")] + \
            [o.split("=", 1)[1] for o, _ in options if o.startswith("--rsh=")]
        return named or [value for name, _, value in (one.partition("=") for one in assignments) if name == "RSYNC_RSH"]
    servers: list[str] = []
    if tool == "sftp":
        options = gate_checks.sftp_words(args)[0]
        servers = [server_line(v) for o, v in options if o == "-D" and v]
    else:
        options, _ = split_options(args, valued_letters("scp" if tool == "scp" else "ssh"))
    return servers + [m.group(1) for o, v in options if o == "-o" and v and (m := LOCAL_COMMAND.match(v))]


def server_line(value: str) -> str:
    """The command `sftp -D` runs, as a command line: sftp splits the value into words itself and starts the first,
    with no shell between, so a `;` or a `|` in it is a word. A value the shell has yet to fill in is read as written."""
    if expands(value):
        return value
    try:
        return shlex.join(shlex.split(value))
    except ValueError:
        return value


#: A command of sftp that runs on this machine, behind the `-` and `@` a line of a batch may start with.
SFTP_LOCAL = later_pattern(r"^[\s@-]*!(.*\S)")


def sftp_local_commands(args: list[str], stdin: Input | None, folder: CommandFolder, send_scan: Path) -> list[str]:
    """The `!<command>` lines of what sftp takes its commands from (the file `-b` names, else its standard input),
    which it runs on this machine; none where the line does not tell those commands."""
    batch = gate_checks.batch_file(gate_checks.sftp_words(args)[0])
    if batch is None:
        source = written_into_pipe(stdin)
        text, _, unknown = stdin_payload(source, folder, send_scan)
        if source is not stdin:
            text = text.replace("\\n", "\n")    # an `echo` or a `printf` wrote it: its `\n` ends a line
    else:
        text, _, unknown = local_payload(batch, folder, send_scan)
    return [] if unknown else [found.group(1) for line in text.split("\n") if (found := SFTP_LOCAL.match(line))]


def piped_text(stdin, previous, folder: CommandFolder, send_scan: Path) -> str:
    """What a pipe feeds a command, as far as the line tells it: the words of an `echo` or a `printf` (words_fed),
    or the files of a plain `cat` (fed_code.fed_files); "" for any other input."""
    if stdin != ("unknown", "a pipe"):
        return ""
    if written := words_fed(stdin):
        return written.replace("\\n", "\n")    # an `echo` or a `printf` wrote it: its `\n` ends a line
    files = fed_code.fed_files(input_files(stdin), previous[0] if previous else None, None, (), "")
    return "\n".join(stdin_payload(("file", name), folder, send_scan)[0] for name in files)


def fed_files(commands: list[Command], at: int, here: str) -> tuple[list[str], list[str]]:
    """fed_code.fed_files of the command `at`: the files its input is, and those that what writes into it names
    beside them. The second are read next to the input and never in its place: `T=$(cat f); echo "… $T" | bash` names
    `f` and runs what the echo writes. The members of a group stand flat here, so what a pipe feeds is read from every
    command before it."""
    words, stdin = commands[at]
    piped = stdin == ("unknown", "a pipe")
    feeding = line_words = None
    if piped and fed_code.takes_code_from_input(words, False) and not fed_code.parses_only(words):
        feeding = [str(word) for one in commands[:at] for word in [*one[0], *input_files(one[1])]]
        line_words = [str(word) for one in commands for word in one[0]]
    previous = commands[at - 1][0] if piped and at else None
    own = fed_code.fed_files(input_files(stdin), previous, None, (), here)
    if feeding is None:
        return own, []
    named = fed_code.fed_files(input_files(stdin), previous, feeding, line_words or (), here)
    return own, [name for name in named if name not in own]


def input_files(stdin: Input | None) -> list[str]:
    """The files a command's standard input is redirected from."""
    if stdin and stdin[0] == "file":
        return [stdin[1], *(source for kind, source in getattr(stdin, "also", ()) if kind == "file")]
    return []


def code_sends(command: str, cwd: str | CommandFolder, send_scan: Path, depth: int = 0,
               from_code: bool = False, fed: Input | None = None, *, behind: str = "") -> list[Send]:
    """Code written into the command line: a shell's `-c` string is a command line of its own; an
    interpreter's `-c` / `-e` code, or a heredoc fed to one, sends to each host a URL in it names,
    unless it is Python that stays on this machine. A file of code the command hands to a program
    (calls.read) is that code: a shell script is a command line of its own, an osascript file
    sends to the applications it names, and an interpreter's file is read as its `-c` code. A
    relative file is looked for in every folder the command may stand in after the `cd`s before it
    that are written out (CommandFolder), and each file found is read; a file run by a relative
    name after a `cd` to a folder only known as it runs is read in the folders known, and refused
    when none of them holds it. A file of that name in the folder the `cd` goes to, with other
    contents, is not read, and a name the shell fills in (`"$ROOT/lib.sh"`) is not taken as relative.
    A `cd` to the git root is a `cd` to the root of the repository the command stands in; in the code
    of a file read, a `cd` only known as it runs may go to the folder of the file or one above it up to
    its repository's root, so those folders are looked in too (CommandFolder.with_script_in).
    A command line handed to a shell or to ssh's own commands is read in those folders.

    With `from_code`, the command line is one that code runs: the code it starts counts as sending only where it says
    both where and what (handed_to_addresses.sends_a_body), and not for an address it merely holds.

    A shell script and a `-c` string read what the command that runs them reads (`fed`, input_handed_on).

    With `behind`, the code a bash runs is read as the send gate runs it: its own sends are judged as they go. "asked"
    is the gate asking about one bash, and "placed" a line the gate is put into, where only the bashes it goes ahead of
    are read so (gated_words.takes_gate)."""
    start = cwd if isinstance(cwd, CommandFolder) else CommandFolder((cwd,))
    try:
        commands = sent_programs.files_of(command, str(cwd), fed)
    except ValueError:
        return []
    bodies = [m.group(3) for m in HEREDOC.finditer(command)]
    out = []
    for index, ((words, stdin), folder) in enumerate(zip(commands, CommandFolder.along(commands, cwd, command))):
        # what a `cat` of no file passes on to an interpreter with no code of its own is what that is fed
        if index and stdin == ("unknown", "a pipe") and fed_code.takes_code_from_input(words, False):
            before, given = commands[index - 1]
            if os.path.basename(before[0]) == "cat" and all(word.startswith("-") for word in before[1:]) \
                    and given is not None and (given[0] == "text" or given[1] == "a heredoc"):
                stdin = given
        forms: list[tuple[str, str] | None] = [None]
        heard: list[Send] = []
        read_in = folder
        scripts: list[Path] = []
        run_files: list[Path] = []
        fed_by_line = False
        if depth < NESTED:
            found = [fed_files(commands, index, here) for here in folder.paths]
            own, beside = (tuple(dict.fromkeys(name for each in found for name in each[at])) for at in (0, 1))
            readings = [calls.read(calls.Call(tuple(words), here, own)) for here in folder.paths]
            read_beside = [calls.read(calls.Call(tuple(words), here, beside)) for here in folder.paths] if beside else []
            # what a substitution hands as the code of `-c` or `eval` is a command line that runs it
            forms = [("bash", line) for line in fed_code.files_handed(program_of(list(words))[0], [])]
            for reading in [*readings, *read_beside]:
                forms += [form for source in (*reading.sending_forms, *reading.imported, *reading.startup)
                          for form in ((source.program, source.text), *handed_forms(source)) if form not in forms]
                forms += [("bash", line) for line in reading.handed_lines if ("bash", line) not in forms]
            on_disk = [reading.on_disk for reading in readings]
            run_files = [reading.file for reading in [*readings, *read_beside] if reading.file is not None]
            fed_by_line = any(reading.file is None and reading.sources for reading in readings)
            # The words are read as they are typed unless the disk holds the file they run in every folder.
            if None in on_disk:
                forms.append(None)
            # After a `cd` to a folder only known as it runs, a file run by a relative name is read in the
            # folders known; where none of them holds it, nothing of it is read, and that is refused.
            if folder.is_unknown and all(reading is None for reading in on_disk) and runs_relative_file(words, [*own, *beside]):
                heard.append(Send(UNREAD, "", [], FOLDER_UNKNOWN, remedy=FOLDER_REMEDY))
            # The code of a file found is read where it is: a `cd` in it that is only known as it runs may go
            # to the folder of the file, or above it up to the root of its repository.
            scripts = [reading.file for reading, disk in zip(readings, on_disk)
                       if disk is not None and reading.file is not None]
            read_in = folder.with_script_in(scripts) if scripts else folder
        source = str(scripts[0]) if scripts else None
        if behind and gated_words.runs_script(list(words)) and (behind == "asked" or gated_words.takes_gate(
                words, stdin, gated_words.piped_words(commands, index), command)):
            forms = [form if form is None else (form[0], gated_words.placed(form[1], (NOT_A_SENDER,), called=True) or form[1])
                     for form in forms]
            words = behind_the_gate(words)      # a `-c` string is read from the words, not from a source
        handed = input_handed_on(commands[index], start, folder, typed=depth == 0 and not from_code)
        # the words each file of code is handed, which its `sys.argv[1:]` holds
        argv = {source.text: source.arguments for reading in readings
                for source in (*reading.sending_forms, *reading.imported, *reading.startup)} if depth < NESTED else {}
        for script in forms:
            # A send two readings of one file both find is one send.
            with replaced_files.script(scripts) if script is not None else contextlib.nullcontext():
                heard += [send for send in _code_form_sends(words, stdin, script, bodies, read_in, send_scan, depth,
                                                            command, source, from_code, handed,
                                                            argv.get(script[1], ()) if script else ())
                          if send not in heard]
        if os.path.basename(words[0]) in makefile_recipes.programs() and depth < NESTED:
            for here in folder.paths:
                for made_in in makefile_recipes.folders_of(words, here):
                    for _, recipe in makefile_recipes.recipes_of(list(words), made_in, command, reached_only=True):
                        if runs_a_copy(recipe, made_in, depth + 1):
                            stands = read_in if made_in == here else made_in
                            heard += [send for send in sends("Bash", {"command": recipe}, stands, send_scan,
                                                             depth=depth + 1, from_code=from_code)
                                      if send not in heard]
        out += as_it_runs(commands[index], heard, run_files, fed_by_line=fed_by_line,
                          typed=depth == 0 and not from_code, behind=behind)
    return out


#: A line that copies files to another host: what code or a recipe runs is read as typed where it holds one.
COPIES = re.compile(r"(?<![\w-])(?:scp|sftp|rsync)(?![\w-])")


def runs_a_copy(script: str, here: str, depth: int) -> bool:
    """Whether a shell script run in `here`, the code of a file it runs, or a recipe it has `make` run spells a copy to
    another host: what decides that a recipe is read as a typed line is (sends). The files are found and read as
    code_sends does."""
    if COPIES.search(script):
        return True
    if depth >= NESTED:
        return False
    try:
        commands = sent_programs.files_of(script, here)
    except ValueError:
        return False
    # the commands that may run a file: an interpreter, a file named by its path, `source`, `uv run`, `make`
    runs = {at for at, (words, _) in enumerate(commands) if os.sep in words[0] or calls.language_of(words[0]) is not None
            or words[0] in ("source", ".", "uv") or words[0] in makefile_recipes.programs()}
    if not runs:
        return False
    for at, ((words, _), folder) in enumerate(zip(commands, CommandFolder.along(commands, here, script))):
        for path in folder.paths if at in runs else ():
            reading = calls.read(calls.Call(tuple(words), path))
            for source in (*reading.every_form, *reading.imported, *reading.startup):
                if calls.language_of(source.program) == "shell":
                    if runs_a_copy(source.text, path, depth + 1):
                        return True
                elif COPIES.search(source.text):
                    return True
            if os.path.basename(words[0]) in makefile_recipes.programs():
                for made_in in makefile_recipes.folders_of(words, path):
                    recipes = makefile_recipes.recipes_of(list(words), made_in, script, reached_only=True)
                    if any(runs_a_copy(recipe, made_in, depth + 1) for _, recipe in recipes):
                        return True
    return False


def behind_the_gate(words: list[str]) -> list[str]:
    """The words of a bash behind the send gate, the programs of its `-c` string standing where nothing is sent."""
    code = gated_words.code_at(words)
    if code.held != "string":
        return words
    text = gated_words.placed(str(words[code.at]), (NOT_A_SENDER,), called=True)
    if text is None:
        return words
    word = Word(text, expands=expands(words[code.at]))
    return [*words[:code.at], word, *words[code.at + 1:]]


#: Why the sends of a script are not told: what the run holds is not what was read.
SCRIPT_UNTOLD = "code the command line writes, or fills in, with what it only has as it runs"


def as_it_runs(one: Command, heard: list[Send], files: list[Path], *, fed_by_line: bool, typed: bool,
               behind: str) -> list[Send]:
    """`heard`, the sends read in the code the command `one` runs, as the run may make them. A script the line writes
    with what it does not hold, or may write before it is run, and a shell's input the shell around it fills in, are
    not told. The send gate is asked for (gated_words.want) ahead of a bash whose script only the running line names or
    holds."""
    words = one.words
    gateable = words[0] == gated_words.SCRIPT_SHELL
    if typed:
        code = gated_words.code_at(words)
        named = words[code.at] if code is not None and code.held == "file" and expands(words[code.at]) \
            and not gated_words.told(words[code.at], one.places[0][0], inherited=True) else ""
    else:       # a script runs as code a word it was handed (`bash "$1"`)
        runs = calls.language_of(words[0]) is not None or words[0] in ("source", ".")
        operand = next((word for word in words[1:] if not word.startswith("-")), "") if runs else ""
        named = next((word for word in (words[0], operand) if gated_words.UNTOLD_WORD in word), "")
    if named:
        gated_words.want()
    written = files and (replaced_files.made_unknown(files)
                         or gateable and replaced_files.unplaced_before(one.places))
    filled = fed_by_line and calls.language_of(words[0]) == "shell" \
        and replaced_files.fed_unknown(registry.names_with("code", shell_option="-c"))
    if not (written or filled):
        return heard
    if gateable:
        gated_words.want()
    remedy = "Run it in a call of its own, after the one that writes what it holds"
    return [send._replace(doubt=SCRIPT_UNTOLD, remedy=send.remedy or remedy) for send in heard]


def input_handed_on(one: Command, start: CommandFolder, folder: CommandFolder, *, typed: bool) -> Input | None:
    """What the code `one` runs from its words or its file reads: the command's own input, where that is not where
    the code itself comes from (`bash < x.sh`, `bash -s`)."""
    if one.stdin is None:
        return None
    program, operands = one.words[0], one.words[1:]
    if calls.language_of(os.path.expanduser(program)) is not None \
            and ("-s" in operands or all(word.startswith("-") for word in operands)):
        return None
    read = told_inputs.told(one, start, folder, typed=typed)
    return Input(*read, fed_by=read.fed_by, file=read.file, also=read.also, inherited=True)


# How many `$1`, `$2` ... a script can write.
POSITIONALS = 9


def handed_forms(source: calls.Source) -> list[tuple[str, str]]:
    """A shell script once more, with the words the call hands it written in (calls.arguments): read beside the script
    as it stands, whose `ssh "$1" ... < "$2"` names no host and no file. A word only known as the call runs, or that is
    no plain word, stays one the script fills in, with every word after it, as it may stand for several. None for a
    script with functions, whose words are their own, or that takes its words in a way its text does not say."""
    if source.program not in registry.names_with("code", shell_option="-c") \
            or not calls.arguments.POSITIONAL.search(source.text) \
            or DEFINES_FUNCTION.search(destination_words.HEREDOC_BODY.sub(r"\1", source.text)):  # a body is no shell here
        return []
    plain = [str(word) for word in itertools.takewhile(
        lambda word: calls.arguments.PLAIN_WORD.fullmatch(word) and not expands(word) and not globs(word), source.arguments)]
    if len(plain) < len(source.arguments):
        plain += [f"{gated_words.UNTOLD_WORD}{at}" for at in range(len(plain), max(len(source.arguments), POSITIONALS))]
    texts, unreadable = calls.arguments.shell_variants(dataclasses.replace(source, arguments=tuple(plain)))
    return [] if unreadable else [(source.program, re.sub(rf"{gated_words.UNTOLD_WORD}\d+", r"${\g<0>}", texts[0]))]


def runs_relative_file(words: list[str], fed: list[str] | None) -> bool:
    """Whether the words run a file of code (calls.read) by a relative name: `bash run.sh`,
    `source env.sh`, `./run.sh`, `scripts/run.sh`. A name the shell expands (`"$ROOT/lib.sh"`) is not
    one: it is as likely to be absolute, and no folder can be searched for it. An interpreter named by a
    path (`.venv/bin/python`) runs the file handed to it, not itself, and a program named by a path
    counts only with the ending of a file of code (SCRIPT_SUFFIXES): one without may be machine code,
    which is not read wherever it is."""
    file = calls.read(calls.Call(tuple(words), NOWHERE, tuple(fed or ()))).file
    if file is not None and file.is_relative_to(NOWHERE):
        return not EXPANDED.search(str(file))
    program = os.path.expanduser(words[0])
    if calls.language_of(program) is not None:
        return False
    return RELATIVE_PROGRAM.fullmatch(program) is not None and Path(program).suffix in SCRIPT_SUFFIXES


MODULE_FLAG = re.compile(r"-[A-Za-z]*m")


def module_sends(words: list[str], send_scan: Path) -> list[Send]:
    """`python -m <module> <address>`: the module is not read, and the address it is handed reaches its host."""
    at = next((i for i, word in enumerate(words) if MODULE_FLAG.fullmatch(word)), None)
    if at is None:
        return []
    urls = [u for word in words[at + 2:] for u in URL.findall(word)]
    text = " ".join(words[at + 1:])
    return [Send(place, text, [], reading=True, because="a module run with -m is handed this address")
            for place in dict.fromkeys(place_of(u, send_scan) for u in urls) if place]


def opened_by(code: str, python: bool, script: str | None, command: str, folder: CommandFolder,
              part: str | None = None) -> tuple[tuple[Path, ...], bool]:
    """The files the sending code opens to read, in the folders it may run in, and whether it opens one it does
    not name. A file that is not there counts only where the command line names it outside the code (it is made
    on the way: `cp case.txt made.txt && python3 -c ...`). `part` is the part of the code to ask it of."""
    names, untold = _opened_by_text(code if part is None else part, python=python, script=script)
    paths = []
    for name in names:
        spelled = os.path.expanduser(name)
        there = [Path(spelled)] if os.path.isabs(spelled) else [Path(here) / spelled for here in folder.paths]
        real = [path for path in there if path_checks.is_file(path, untold=True)]
        inside = code.count(os.path.basename(spelled)) if code in command else 0
        made = python and command.count(os.path.basename(spelled)) > inside
        paths += real or (there if made else [])
    return tuple(dict.fromkeys(paths)), untold


@text_reads.kept("opened_to_read", variants=(), late=True, encode=lambda found: [list(found[0]), found[1]],
                 decode=lambda kept: (tuple(kept[0]), bool(kept[1])))
def _opened_by_text(code: str, *, python: bool, script: str | None) -> tuple[tuple[str, ...], bool]:
    """(the names the code opens to read, whether it opens one it does not name), as its text alone tells."""
    found = code_opens.opened(code, python=python, script=script)
    return tuple(found.paths), found.untold


def _code_form_sends(words: list[str], stdin, script: tuple[str, str] | None, bodies: list[str],
                     folder: CommandFolder, send_scan: Path, depth: int, command: str = "",
                     source: str | None = None, from_code: bool = False,
                     handed_on: Input | None = None,
                     argv: tuple[str, ...] = ()) -> list[Send]:
    """The sends of one command of code_sends read one way: as the file of code `script` (the program,
    its text) read in the folder the command stands in, or, with no script, as its words are typed."""
    tool = os.path.basename(words[0])
    out: list[Send] = []
    if script is not None:
        program, text = script
        if program in registry.names_with("code", shell_option="-c"):
            out += sends("Bash", {"command": text}, folder, send_scan, depth=depth + 1, from_code=from_code,
                         fed=handed_on)
            return out
        if program == "osascript":
            out += [Send(f"app:{name}", text, []) for name in apple_events.applications(text)]
            return out
        tool, codes = program, [text]
    else:
        if code_options.hands_code(tool) or code_options.takes_program(tool):
            codes = [handed.text for handed in code_options.code_words(tool, words[1:])]
        else:
            codes = [words[i + 1] for i, w in enumerate(words[:-1]) if w in UNLISTED_CODE_FLAGS]
    if tool in registry.names_with("code", shell_option="-c") and depth < NESTED:
        for code in codes:
            out += sends("Bash", {"command": code}, folder, send_scan, depth=depth + 1, from_code=from_code,
                         fed=handed_on)
        return out
    if tool in ("ssh", "scp", "sftp", "rsync") and depth < NESTED:
        assignments = line_assignments(command, destination_words.known_values(command)) if tool == "rsync" else []
        codes = local_commands(tool, words[1:], assignments)
        if tool == "sftp":
            codes += sftp_local_commands(words[1:], handed_on, folder, send_scan)
        for code in codes:
            out += sends("Bash", {"command": code}, folder, send_scan, depth=depth + 1, from_code=from_code)
        return out
    if tool not in registry.names_with("code", sends_in_code=True) and not tool.startswith("python"):
        return out
    if script is None and tool.startswith("python"):
        out += module_sends(words, send_scan)
    fed_data = code_options.takes_program(tool)     # what `awk` is fed is what it reads, not what it runs
    if stdin and stdin[0] == "text" and not fed_data:
        codes.append(stdin[1])
    elif stdin and stdin[1] == "a heredoc" and not fed_data:
        codes += bodies
    for code in codes:
        if tool.startswith("python") and depth < NESTED:
            # a copy the code starts names its files on the line it runs, whatever address the code holds
            filled = code
            if COPIES.search("\n".join((code, *argv))):
                filled = code_writes.python.with_arguments(code, list(argv)) if argv else code
            for line in code_writes.python.commands_run(filled) if COPIES.search(filled) else ():
                if COPIES.search(line):
                    out += sends("Bash", {"command": line}, folder, send_scan, depth=depth + 1, from_code=from_code)
        if from_code and not (tool.startswith("python") and handed_to_addresses.sends_a_body(code)):
            continue
        if tool.startswith("python"):
            why = code_writes.python.reaches_out(code)
            if why is None:
                continue
            because = f"the Python code counts as sending to each URL it names, because {why}"
        else:
            because = f"{tool}'s code counts as sending to each URL it names: only Python is read"
        found = [place_of(u, send_scan) for u in URL.findall(code)]
        if tool.startswith("python"):        # a machine named alone is where it sends, as an address is
            found += [place_of(f"https://{name}", send_scan) for name in handed_to_addresses.machines(code)]
        # An address URL cuts short or does not match counts only where a line decides what it reaches.
        found += [name for u in local_names.in_code(code) for name in lines_here(u, send_scan)]
        found += [name for u in apart_addresses.in_code(code, python=tool.startswith("python"),
                                                        decided=decided_ports(send_scan))
                  for name in lines_here(u, send_scan)]
        if places := list(dict.fromkeys(p for p in found if p)):
            python = tool.startswith("python")
            opens, untold = opened_by(code, python, source, command, folder)
            handed = handed_to_addresses.handed(code, python=python, typed=script is None)
            handed_opens, _ = opened_by(code, python, source, command, folder, handed.code)
            carried = handed_opens
            if python and carried:      # what a file only signs in with is not what goes
                sent = handed_to_addresses.handed(handed_to_addresses.without_sign_in(code), python=True,
                                                  typed=script is None)
                carried, _ = opened_by(code, python, source, command, folder, sent.code)
            out += [Send(place, code, [], because=because, opens=opens, untold=untold, spoken=handed.text,
                         spoken_opens=handed_opens, carried=carried) for place in places]
        if "device" in code and "ops" in code:       # the operations the code asks of the phone (device_orders.py)
            python = tool.startswith("python")
            if names := device_orders.code_names(code, python, os.environ.get(device_orders.URL_VARIABLE),
                                                 destinations_read_once(send_scan)):
                opens, untold = opened_by(code, python, source, command, folder)
                out += [Send(name, code, [], because=because, opens=opens, untold=untold) for name in names]
    return out


# The publishing programs whose command line names the files that go; the others (`npm publish`, `docker push`)
# pick them as they run.
TWINE_VALUED = frozenset({"-r", "--repository", "--repository-url", "-u", "--username", "-p", "--password",
                          "-c", "--comment", "-i", "--identity", "--sign-with", "--cert", "--client-cert",
                          "--config-file"})
HF_PROGRAMS = ("huggingface-cli", "hf")
HF_VALUED = frozenset({"--repo-type", "--revision", "--token", "--commit-message", "--commit-description",
                       "--include", "--exclude", "--delete", "--every"})


def publish_sends(tool: str, words: list[str], folder: CommandFolder, send_scan: Path) -> list[Send]:
    """`twine upload <files>` and `huggingface-cli upload <repo> <path>`: the files named, to the index."""
    if words[:1] != ["upload"]:
        return []
    host, valued = ("upload.pypi.org", TWINE_VALUED) if tool == "twine" else ("huggingface.co", HF_VALUED)
    files, at = [], 1
    while at < len(words):
        word = words[at]
        flag, eq, inline = word.partition("=")
        if word.startswith("-"):
            value = inline if eq else (words[at + 1] if flag in valued and at + 1 < len(words) else "")
            if flag == "--repository-url" and value:
                host = urlsplit(value).hostname or host
            at += 2 if flag in valued and not eq else 1
            continue
        files.append(word)
        at += 1
    if tool != "twine":
        files = files[1:2]      # after the repository's name: the local path (the one after names it there)
    texts, unreadable, unknown = [], [], None
    for name in files:
        text, unread, why = local_payload(name, folder, send_scan)
        texts.append(text)
        unreadable += unread
        unknown = unknown or why or (EXPANDED_NAME if globs(name) else None)
    return [Send(f"host:{host}", "\n".join(texts), unreadable, unknown)] if files else []


def taildrop_sends(sent: tailscale_words.TailscaleSend, stdin, folder: CommandFolder, send_scan: Path,
                   values: dict[str, str], command: str) -> list[Send]:
    """`tailscale file cp <file>... <machine>:`, read as scp copying those files there; `-` is the standard input,
    and the name given with --name goes along."""
    *sources, target = sent.args
    files = [source for source in sources if source != "-"]
    out = copy_sends("scp", [*files, target], folder, send_scan, values, command) if files else []
    if "-" in sources or sent.name:
        machine = destination_words.filled(target, values)
        host = remote_host(machine)
        place = UNREAD if machine_unknown(machine) or host is None else f"host:{host}"
        text, unreadable, unknown = stdin_payload(stdin if "-" in sources else None, folder, send_scan)
        out.append(Send(place, "\n".join(filter(None, (sent.name, text))), unreadable,
                        unknown or (MACHINE_UNKNOWN if place == UNREAD else None)))
    return out


def other_sends(command: str, cwd: str | CommandFolder, send_scan: Path, *, typed: bool = False,
                fed: Input | None = None) -> list[Send]:
    """The sends of network commands other than curl / wget. A command with no reader here is
    not seen (see the README). A script in a file is read by code_sends. A file a command names
    is looked for in the folder it stands in after the `cd`s before it (CommandFolder). An
    input that is made as the line runs, but that the line tells, is read (told_inputs); `typed` is
    whether the line is the call itself, and not one a script or code runs."""
    start = cwd if isinstance(cwd, CommandFolder) else CommandFolder((cwd,))
    try:
        commands = sent_programs.commands_of(command, str(cwd), fed)
    except ValueError:
        return []
    out = []
    values = destination_words.known_values(command)
    for one, folder in zip(commands, CommandFolder.along(commands, cwd, command)):
        words = one.words
        tool = os.path.basename(words[0])
        args = words[1:]
        stdin = told_inputs.told(one, start, folder, typed=typed)
        if tool in tailscale_words.NAMES and (sent := tailscale_words.tailscale_send(args)):
            tool, args = sent.tool, sent.args
            if tool == "file":
                out += taildrop_sends(sent, stdin, folder, send_scan, values, command)
        if tool in ("scp", "rsync"):
            out += copy_sends(tool, args, folder, send_scan, values, command)
        elif tool in ("ssh", "nc", "ncat", "netcat"):
            told = shell_sends("ssh" if tool == "ssh" else "nc", args, stdin, folder, send_scan, values, command)
            out += [send._replace(of_shell=True) for send in told]
            if tool != "ssh" and told:
                end = [destination_words.filled(word, values) for word in split_options(args, valued_letters("nc"))[1][:2]]
                out += socket_sends(*end, told[0].payload, command, send_scan) if len(end) == 2 else []
        elif tool in ("mail", "mailx", "sendmail"):
            out += mail_sends(tool, args, stdin, folder, send_scan)
        elif tool in ("http", "https", "xh", "xhs"):
            out += http_sends(args, stdin, folder, send_scan, command)
        elif tool in ("aws", "gcloud", "gsutil", "rclone"):
            out += bucket_sends(tool, words, stdin, folder, send_scan, values)
            if tool == "aws":
                out += object_sends(words, folder, send_scan, values)
            if tool == "rclone":
                out += rclone_read_sends(words, values, command) + rclone_write_sends(words, values, command)
        elif tool == "socat":
            out += socat_sends(words)
            for host, port in socat_ends(words):
                out += socket_sends(host, port, "", command, send_scan)
        elif tool in ("websocat", "wscat"):
            out += ws_sends(args, stdin, folder, send_scan)
        elif tool == "tmux":
            out += tmux_sends(args)
        elif tool == "cpc":
            out += cpc_sends(args, command, send_scan)
        elif tool == "sftp":
            out += sftp_sends(args, stdin, folder, send_scan, values, command)
        elif tool == "osascript":
            out += osascript_sends(args, stdin, command, folder, send_scan)
        elif tool in ("git", "gh"):
            out += relayed_sends(words, [each.words for each in commands], command, folder, send_scan)
        elif tool == "twine" or tool in HF_PROGRAMS:
            out += publish_sends(tool, args, folder, send_scan)
    for host, port in dict.fromkeys(DEV_SOCKET.findall(command)):
        out.append(Send(f"host:{host}", "", [], "what the shell writes to its socket"))
        out += socket_sends(host, port, "", command, send_scan)
    # `host:<host>` or `host:<host>:<path>`: the host is what is checked
    return [s for s in out
            if (s.dest.split(":", 2)[1] if s.dest.startswith("host:") else s.dest.split(":", 1)[-1]) not in LOOPBACK]


# A message to another agent session: named `session:<receiver>`, judged by where that session
# has read (peers.py), not by a line of destinations.txt.
SESSION = "session:"
PEER_SENDERS = {"SendMessage"}


def peers_module():
    spec = importlib.util.spec_from_file_location("peers", Path(__file__).with_name("peers.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def peer_send(args: dict) -> list[Send]:
    """The send of a `SendMessage`: its summary and every string of its message, a text or a structured one (all
    but its `type`, one of a fixed few)."""
    to, message = args.get("to"), args.get("message")
    if isinstance(message, dict):
        message = {key: value for key, value in message.items() if key != "type"}
    said = [text for text in (*strings(args.get("summary")), *strings(message)) if text.strip()]
    if not (isinstance(to, str) and to.strip() and said):
        return []   # no text travels: a subscription to the receiver going idle
    return [Send(SESSION + to.strip(), "\n".join(said), [])]


def file_send(tool: str, args: dict, cwd: str, send_scan: Path) -> Send | None:
    """The send of a file tool's write into a file left for the operator (a `file:` destination),
    else None. A write that edits the file carries the file's text as well: all of it is handed on.
    Under a `copies` line the file's text comes first, so that a refusal's line numbers are the file's."""
    judged = send_scan_module(send_scan)
    if not (patterns := judged.file_patterns()):
        return None
    raw = args.get("file_path") or args.get("notebook_path") or ""
    path = Path(os.path.expanduser(raw))
    path = resolved(path if path.is_absolute() else Path(cwd) / path)
    name = judged.file_name(path)
    if not judged.file_matches(name, patterns):
        return None
    if tool == "MultiEdit":
        texts = [str(e.get("new_string") or "") for e in args.get("edits") or [] if isinstance(e, dict)]
    else:
        texts = [str(args.get(k) or "") for k in FILE_WRITES[tool]]
    unreadable = []
    if tool != "Write" and path_checks.is_file(path, untold=True):
        text, unread = file_text(path, send_scan)
        copies = judged.compares_copies(name)
        if text is not None:
            texts.insert(0 if copies else len(texts), text)
        if unread:
            unreadable.append((path, (count_unread if copies else why_unread)(path, unread)))
    return Send(name, "\n".join(texts), unreadable)


def unread_line(command: str) -> bool:
    """Whether a command line that names a program that sends cannot be split into its commands. The shell may run such
    a line all the same, as the readers take a quote or a bracket otherwise than it does. git and gh are left out: what
    they send is judged as it goes, by the guard's git hooks and its gh."""
    try:
        simple_commands(command)
    except ValueError:
        return bool(_names_a_sender().search(command))
    return False


@functools.cache
def _names_a_sender() -> re.Pattern:
    names = registry.names_with("sends") - registry.names_with("sends", copies=True) - {"git", "gh"}
    return re.compile(rf"(?<![\w-])(?:{'|'.join(map(re.escape, sorted(names)))})(?![\w-])")


def sends(tool: str, args: dict, cwd: str | CommandFolder, send_scan: Path, tabs: dict | None = None,
          depth: int = 0, from_code: bool = False, fed: Input | None = None, *, behind: str = "") -> list[Send]:
    """Every send the call makes. A Bash call nested in another (a shell's `-c` string, a script file)
    comes with the folder the outer command stood in and with what that command reads (`fed`). A loop over words
    written out is read round by round. `behind`: see code_sends."""
    if tool in PEER_SENDERS:
        return peer_send(args)
    if tool in FILE_WRITES:
        s = file_send(tool, args, cwd, send_scan)
        return [s] if s is not None else []
    if tool == "Bash":
        command = args.get("command", "")
        if unread_line(command):
            return [Send(UNREAD_LINE, "", [])]
        found, gate_wanted = _line_sends(command, cwd, send_scan, depth, from_code, fed, behind,
                                         calls.current(), calls.read, replaced_files.judged(), cdpath.judged_line(),
                                         os.environ.get(cdpath.OFF), held_by(fed), _command_lines.get())
        if gate_wanted:
            gated_words.want()
        return list(found)
    s = tool_send(tool, args, cwd, send_scan, tabs)
    return [s] if s is not None else []


@functools.lru_cache(maxsize=None)
def _line_sends(command: str, cwd: str | CommandFolder, send_scan: Path, depth: int, from_code: bool,
                fed: Input | None, behind: str, *_told: object) -> tuple[tuple[Send, ...], bool]:
    """`sends` of a Bash command line, read once a call of the hook, and whether it asked for the send gate
    (gated_words.want): a script is reached from every command that runs it, at every level. `_told` is what the
    answer reads beside its own arguments: the judged line, whose writes are read with the files it runs
    (calls.current), how a call is read (calls.read, which hit_places puts its own in the place of), the lines
    around this one (replaced_files.judged), what CDPATH is told, and what the input it is fed holds beside the
    pair it is compared by."""
    rounds = written_loops.opened(command)
    typed = depth == 0 and not from_code
    start = cwd if isinstance(cwd, CommandFolder) else CommandFolder((cwd,))
    with gated_words.noting() as wanted:
        above = _command_lines.set((*_command_lines.get(), command))
        try:
            with replaced_files.reading(rounds, start.paths):
                found = (curl_sends(rounds, cwd, send_scan, fed, typed_line=command if typed else None)
                         + other_sends(rounds, cwd, send_scan, typed=typed, fed=fed))
                found += operation_sends(found, rounds, send_scan)
                found += code_sends(command, cwd, send_scan, depth, from_code, fed, behind=behind)
        finally:
            _command_lines.reset(above)
        if typed:
            found += filled_sends(command, cwd, send_scan, fed, behind)
            found += handed_key_sends(command, cwd, send_scan, fed)
    return tuple(found), bool(wanted)


#: What to do instead of handing filled words to code the gate cannot stand ahead of.
OUTSIDE_THE_CODE = ("Run the command that sends on a line of its own, outside the quoted code, the eval or the script "
                    "that holds it")


def filled_sends(command: str, cwd: str | CommandFolder, send_scan: Path, fed: Input | None, behind: str) -> list[Send]:
    """The sends of the code a typed line hands on that carry what its shell fills in: the line is read once more with
    an unknown word in each such place (gated_words.marked), and a send that holds one is not told."""
    text = gated_words.marked(command, behind_gate=behind == "placed")
    if text is None:
        return []
    with calls.judged_as(text, str(cwd)), gated_words.noting():
        found = sends("Bash", {"command": text}, cwd, send_scan, fed=fed, behind=behind)
    mark = gated_words.UNTOLD_WORD
    out = []
    for send in found:
        files = [str(path) for path in (*send.opens, *(path for path, _ in send.unreadable))]
        if any(mark in each for each in (send.dest, send.payload, send.heads, send.handles, *files)):
            # A name with the word in it is no file: what stands there is only there as the line runs.
            out.append(send._replace(doubt=SCRIPT_UNTOLD, remedy=send.remedy or OUTSIDE_THE_CODE,
                                     opens=tuple(path for path in send.opens if mark not in str(path)),
                                     unreadable=[each for each in send.unreadable if mark not in str(each[0])]))
    return out


# A line that starts another shell, or hands it code, and names a program whose input the gate may leave unread.
NAMES_SHELL_SENDER = re.compile(r"(?<![\w.-])(?:ssh|nc|ncat|netcat)(?![\w.-])")
# A value that can be written into a line in the place of its variable without changing how the line reads.
HANDED_VALUE = re.compile(r"[^'\"$`\\;&|<>()\n]+")
# A variable as code writes it, a `\` ahead of it where one shell hands it on for the next to fill.
HANDED_NAME = re.compile(r"\\?" + f"(?:{destination_words.VARIABLE.pattern})")


def handed_assignments(command: str) -> list[tuple[str, str]]:
    """(name, value) of each variable the line hands to a shell it starts: one it sets ahead of a program, one it
    exports, one set inside code it hands on."""
    found = []
    for step in assignment_steps(command):
        name, _, value = step.word.partition("=")
        if step.kind != "set" or step.removes:
            continue
        exported = re.search(rf"(?<![\w.-])(?:(?:export|(?:declare|typeset)[ \t]+-\w*x\w*)[ \t]+(?:[^;&|()\n]*[ \t])?"
                             rf"{re.escape(name)}(?!\w)|set[ \t]+(?:-\w*a|-o[ \t]+allexport))", command)
        if step.before or step.handed or exported or name in os.environ:
            found.append((name, value))
    return found


def handed_beside(options: list[tuple[str, str | None]]) -> list[str]:
    """What ssh takes beside the command (gate_checks.carried_beside, of `options`) of what the lines around the one
    being read hand to its shell (`LC_X=... sh -c 'ssh h'`). The code names no such variable, and a shell that is not
    bash is given no send gate, so it is looked at here, for a key only."""
    handed = []
    for line in _command_lines.get()[:-1]:
        names = {name for name, _ in handed_assignments(line)}
        if names:
            handed += [each for each in line_assignments(line, destination_words.known_values(line))
                       if each.partition("=")[0] in names]
    return gate_checks.carried_beside(options, handed)


def with_handed_values(command: str) -> str:
    """The line with each variable written out that it hands to a shell it starts: one it sets ahead of a program, one
    it exports, one set inside code it hands on. A value it does not spell stays a variable."""
    values: dict[str, list[str]] = {}
    for name, value in handed_assignments(command):
        if HANDED_VALUE.fullmatch(value):
            values.setdefault(name, []).append(value)

    def written(found: re.Match) -> str:
        held = values.get(found.group(1) or found.group(2))
        return ",".join(dict.fromkeys(held)) if held else found.group(0)
    return HANDED_NAME.sub(written, command)


def handed_key_sends(command: str, cwd: str | CommandFolder, send_scan: Path, fed: Input | None) -> list[Send]:
    """A key a variable of the line hands to a shell it starts, in what an ssh or an nc there sends: the line is read
    once more with those variables written out, and what such a send then holds is looked at for a key only. The send
    gate leaves the input of one unread at a machine no line names."""
    if not (NAMES_SHELL_SENDER.search(command) and gated_words.HANDS_ON_CODE.search(command)):
        return []
    text = with_handed_values(command)
    if text == command:
        return []
    with calls.judged_as(text, str(cwd)), gated_words.noting():
        found = sends("Bash", {"command": text}, cwd, send_scan, depth=1, fed=fed)
    return [Send(send.dest, "", [], addressed="\n".join(filter(None, (send.payload, send.addressed))), keys_only=True)
            for send in found if send.of_shell]


def cpc_sends(args: list[str], command: str, send_scan: Path) -> list[Send]:
    """`cpc device <type> <operation>`, which asks an operation of the operator's phone (device_orders.py)."""
    prefix = f"{device_orders.URL_VARIABLE}="
    assigned = [step.removeprefix(prefix).strip("'\"") for line in dict.fromkeys((*_command_lines.get(), command))
                for step in line_assignments(line, destination_words.known_values(line)) if step.startswith(prefix)]
    names = device_orders.cpc_names(args, assigned, os.environ.get(device_orders.URL_VARIABLE),
                                    destinations_read_once(send_scan))
    unknown = RUNTIME_WORD if any(map(expands, args)) else None
    return [Send(name, "\n".join(args), [], unknown) for name in names]


def operation_sends(found: list[Send], line: str, send_scan: Path) -> list[Send]:
    """The sends of a command line that ask the phone for an operation, once more under the operation's name."""
    # Asked in words of its own, so that a call that names no such path loads nothing of device_orders.
    if not ("device" in line and "ops" in line or any("/device/ops" in send.dest for send in found)):
        return []
    named = device_orders.line_names(found, line, os.environ.get(device_orders.URL_VARIABLE), RUNTIME_WORD,
                                     destinations_read_once(send_scan))
    return [send._replace(dest=name) for send, name in named]


def to_session(to: str, payload: str, event: dict | None) -> str | None:
    """The one-line refusal for a message to another session, or None. `main` and one of this
    session's own subagents (named by its agent id) are inside the session: nothing leaves it."""
    peers = peers_module()
    if to == "main" or peers.subagent(to, (event or {}).get("transcript_path")):
        return None
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8",
                                     dir=os.environ.get("TMPDIR") or None) as fh:
        fh.write(payload)
        path = fh.name
    try:
        status, why = peers.judge(to, Path(path))
    finally:
        os.unlink(path)
    return f"outgoing: {why}" if status else None


def written_in(payload: str, command: str) -> bool:
    """Whether every line a command sends is written in the command as it is, so the operator who
    reads the shown command reads what goes: a body read from a file or made as the command runs
    is not."""
    return all(line.strip() in command for line in payload.splitlines() if line.strip())


def decoded_addresses(text: str) -> str:
    """Each address in the text as the host reads it (`%20` and `+` hide the words a path or a query spells),
    one a line, where that differs from how it is written."""
    out: dict[str, None] = {}
    for url in ADDRESS.findall(text):
        for read in (unquote(url), unquote_plus(url)):
            if read != url:
                out[read] = None
    return "\n".join(out)


# Text that names a place of the network: a reading call handed one goes there, with all it is written with.
# An rclone remote written with settings of its own (`drive,host=x:path`) may name one.
NAMES_A_PLACE = later_pattern(r"://|^\s*(?:[\w.-]+\.[a-z]{2,}|\d{1,3}(?:\.\d{1,3}){3}|\[[\da-f:]+\])(?::\d+)?[/?#]"
                           r"|^:?[^:/\n]*,[^:\n]*=", re.I | re.M)


def names_url(value) -> bool:
    """Whether a tool's input has a `url` argument, at any depth."""
    if isinstance(value, dict):
        return any(k == "url" or names_url(v) for k, v in value.items())
    return isinstance(value, list) and any(names_url(v) for v in value)


def looked_up(send: Send, tool: str, args: dict) -> Send:
    """A reading call to a destination no line names, with what is judged of it. The path looked at in an
    rclone remote and the words looked for on the page a browser tab shows reach nobody else, so they are
    not; a call that names an address is judged whole. A connected service is not known to be the operator's
    own (one that searches public pages reads as well): a line names the ones that are."""
    on_a_page = tool.startswith("mcp__") and bool(tab_ids(args)) and not names_url(args)
    if not send.reading or not (on_a_page or send.dest.startswith("rclone:")):
        return send
    return send if NAMES_A_PLACE.search(f"{send.payload}\n{send.handles}") else send._replace(payload="", handles="")


class Gated(NamedTuple):
    """How the send gate is put into a command: before the programs that send, and before each bash that runs a
    script too where it is a script's own send that cannot be told. With `input_unread`, a program fed what is not
    scanned gets a gate that leaves that input alone."""

    scripts: bool
    input_unread: bool = False
    caught: bool = False        # nothing is put into the line: its shell is given the functions of the programs


class Untold(str):
    """A refusal for this alone: what goes is not known before the command runs."""


class GoesUntold(Untold):
    """What would be a refusal at a place a line names, of a send that goes as it stands: the gate has a look at it
    where it can be put in."""


#: What stands for a program behind the send gate as the rest of its line is judged.
NOT_A_SENDER = "true"
#: A command that prints a password or a token, which may have no shape the scan for keys knows: what a line that runs
#: one sends is not left to the gate.
PRINTS_A_SECRET = later_pattern(
    r"\bfind-(?:generic|internet)-password\b|\bauth\s+(?:\S+\s+)*(?:token|print-\S*token)\b|\bop\s+(?:read|item|document)\b"
    r"|\bpass\s+(?:show|\S+/)|\bvault\s+(?:read|kv)\b|\bsecretsmanager\b|\bget-(?:session-token|login-password)\b"
    r"|\bsecrets\s+versions\s+access\b|\bcredential(?:-\w+)?\s+(?:fill|get)\b|\bconfigure\s+get\b"
    r"|(?:^|[\s/'\"=<(])\.env(?:\.(?!example|sample|template)\w+)?(?![\w.])")


# The dots that end the host of a destination's name (`host:blocked.`, `host:blocked.:/x`).
ENDING_DOTS = later_pattern(r"^(host:[^:]*[^.:])\.+(?=:|$)")


def check(tool: str, args: dict, cwd: str, send_scan: Path,
          marks: frozenset[str] = frozenset(), area_of=lambda path: None, tabs: dict | None = None,
          event: dict | None = None, state: Path | None = None, *, shown: dict | None = None,
          call_reads=frozenset, run_by_code: tuple[tuple[str, str], ...] = (),
          gated: list[Gated] | None = None, behind: bool = False,
          split: Callable[[str], tuple[str, list[tuple[str, str]]]] | None = None) -> str | None:
    """The one-line refusal for this call, or None when every send in it passes.

    A file whose text cannot be taken out (too large, or not text) cannot be scanned. It is
    refused when the session has read inside an area (`marks`, and what `call_reads` says this call
    reads itself) or the file itself sits inside one (`area_of`); a file a session that read nothing
    private sends from outside the areas — an image it made — passes.

    A send to an undeclared destination passes before any of this from a session that has read inside
    no area. From one that has, its text is scanned as a send outside (send-scan.py): only a hit
    refuses it, and what cannot be read or told passes. What a reading call looks for in an
    rclone remote or on a tab's page is not judged (looked_up).

    A send to a destination declared with `order` is first held to the operator's order, read
    from the hook's `event` (its transcript); once everything else has passed it takes one of
    the order's shown blocks, kept under `state`. The order is held against `shown`, the call as it
    is typed, where `args` is the call as the guard reads it.

    `run_by_code` are the command lines code of a marked session's call runs, each with the folder it is run from
    (area-guard.py code_lines): their sends are judged as those of a typed line.

    A command refused only for what is not known before it runs passes where each such send can be put
    behind the send gate (gated_words.py), which judges it then: how it is put in is added to `gated`,
    and the caller puts the gate in. With no `gated`, it is refused. `behind` is how the gate asks about
    a script it is about to run: what the script sends by itself is asked about as it goes. A command that
    passes goes behind the gate too where a word of such a program holds a variable, if the gate can be put in."""
    judged = send_scan_module(send_scan)
    typed = args if shown is None else shown
    # What the session has read, counting this call: worked out only for a call that sends.
    read_inside = functools.cache(lambda: frozenset(marks) | frozenset(call_reads()))

    def scanned(name: str, text: str, *flags: str, handles: str = "", attached: str = "") -> str | None:
        """send-scan's answer on a text bound for `name`: the refusal, or None."""
        import subprocess
        import tempfile   # loaded only when a call sends: most hook calls never get here
        written, extra = [], [option for option, one in (("--handles", handles), ("--attached", attached)) if one]
        for one in (text, *filter(None, (handles, attached))):
            with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8",
                                             dir=os.environ.get("TMPDIR") or None) as fh:
                fh.write(one)
                written.append(fh.name)
        try:
            r = subprocess.run(["python3", str(send_scan), "--dest", name, "--text", written[0],
                                *(word for pair in zip(extra, written[1:]) for word in pair), *flags,
                                *(["--web-lookup"] if tool in WEB_LOOKUPS else [])],
                               capture_output=True, text=True, timeout=180)
        except subprocess.TimeoutExpired:
            return (f"outgoing: not sent to {name}: the send scan did not finish within 180s -- "
                    f"refused because it could not be judged in time, not because of what it found")
        except OSError:
            return f"outgoing: not sent to {name}: the send scan could not run"
        finally:
            for path in written:
                os.unlink(path)
        if r.returncode == 0:
            return None
        why = (r.stderr.strip().splitlines() or ["the send scan refused it"])[-1]
        if name == tool and tab_ids(args):
            why += (". The guard does not know which page this tab shows: open it with a navigate call "
                    "in this session first, so the page's host names the destination")
        hits = [line.strip() for line in r.stderr.splitlines() if line.startswith("    ")]
        return "outgoing: " + why.removeprefix("send-scan: ") + "".join(f"\n  {hit}" for hit in hits)

    def with_opened(send: Send, texts: list[str]) -> list[tuple[Path, str]]:
        """Adds to `texts` what the sending code reads of the files it opens -- every one of a session that
        has read inside an area, else those inside one -- and gives the ones with no text."""
        unreadable: list[tuple[Path, str]] = []
        for path in send.opens:
            if not (read_inside() or area_of(path)):
                continue
            if path_checks.is_file(path, untold=True):
                add_file(path, send_scan, texts, unreadable)
            else:
                unreadable.append((path, FILE_ABSENT))
        return unreadable

    def unlisted(send: Send) -> str | None:
        """A send to a destination no line names."""
        said = send.payload if send.spoken is None else send.spoken
        texts = [said, decoded_addresses(said), send.heads, unquote(send.heads)]
        # A name under a host a line names is a word sent to that host: it is judged as the line judges.
        if above := judged.named_above(send.dest):
            if why := scanned(above[0], above[1], "--reading"):
                return why + f"\n  ({send.dest} lies under {above[0]}, which a line names)"
        if not read_inside() or judged.stays_here(send.dest):
            return None
        with_opened(send if send.spoken_opens is None else send._replace(opens=send.spoken_opens), texts)
        if not any(texts):
            return None
        return scanned(send.dest, "\n".join(filter(None, texts)), "--read-inside", ",".join(sorted(read_inside())),
                       handles=send.handles)

    def refusal(send: Send) -> str | None:
        name, payload, unreadable, unknown, reading, handles = send[:6]
        if name == UNREAD_PAGE:
            return ("outgoing: not sent: the address this call opens cannot be read, so where it sends cannot "
                    "be told. Write an address that can be read")
        if name == UNREAD_LINE:
            return ("outgoing: not sent: this command, or a script it runs, cannot be split into its commands (a quote or "
                    "a bracket that does not close as it is read), so what it sends cannot be told. Write the send as a "
                    "command of its own, without that quote")
        if name.startswith(SESSION):
            if why := to_session(name[len(SESSION):], payload, event):
                return why
            return None
        import secret_check   # loaded only when a call sends, as the modules below are
        # A secret key is looked for wherever the send goes, a destination no line declares too: no place makes a key
        # safe to send. The look runs beside the rest, and a key it finds is what is told, whatever the rest says. A
        # message to a session is looked through by peers.py.
        carried: list[str] = []
        for path in () if name.startswith(secret_check.STAYS_HERE) else send.carried:
            if path_checks.is_file(path, untold=True):
                add_file(path, send_scan, carried, [])
        sent, signing = send.signed or (payload, "")
        keys = beside.Beside(lambda: secret_check.send_why(name, "\n".join(filter(None, (sent, handles, send.addressed, *carried))),
                                                    signing, args.get("command") if tool == "Bash" else None, cwd))

        def key_found() -> str | None:
            status, why = keys.answer()
            # A reading call is no send: it is stopped for a key that is found, not when nothing could look.
            return f"outgoing: not sent to {name}: {why}" if status == 1 or (status and not reading) else None

        if send.keys_only:
            return key_found()
        why = refused_there(send, key_found)
        return key_found() or why

    def refused_there(send: Send, key_found: Callable[[], str | None]) -> str | None:
        """Why the place a send goes to does not take it. An order is spent only on one that carries no key."""
        name, payload, unreadable, unknown, reading, handles = send[:6]
        try:
            where, needs_order = judged.find(name)
        except judged.Broken as broken:
            return f"outgoing: not sent to {name}: {broken}; nothing is sent until it is fixed"
        if where == judged.UNMARKED:
            return None      # who may write an `unmarked` endpoint is judged with what the call reads (local_doors)
        if where == judged.UNDECLARED:
            why = unlisted(looked_up(send, tool, args))
            untold_to = unknown or send.doubt
            return why or (GoesUntold(f"outgoing: not sent to {name}: {untold_to}") if untold_to and gated is not None else None)
        if where == judged.BLOCK and name.startswith("local:"):
            # closed whatever goes there, so what cannot be told of it is not what is said
            closed = scanned(name, "")
            return closed and f"outgoing: not sent to {name}: {closed.removeprefix('outgoing: ')}"
        ordered = None
        if needs_order and not reading and not order_module().is_draft(tool):
            if tool == "Bash" and (unreadable or not written_in(payload, typed.get("command") or "")):
                return (f"outgoing: not sent to {name}: a send there needs the operator's order, and a command "
                        f"is matched against a shown call only when what it sends is written in the command "
                        f"itself: put the body in the command (`-d '...'`, or a heredoc whose delimiter is quoted), not in a file")
            why, ordered = order_module().ordered(tool, typed, event)
            if why:
                return f"outgoing: not sent to {name}: {why}"
        if send.closed:
            # Not Untold: the gate could tell no more of it than the line does.
            return (f"outgoing: not sent to {name}: its body is only known when the command runs ({send.closed}), "
                    f"so it cannot be scanned. Write the body to a file and send that file instead")
        if unknown:
            instead = send.remedy or (
                "Write the body in the command (`-d '...'`), where the shown call holds it" if ordered
                else "Write the body to a file and send that file instead")
            why = (f"outgoing: not sent to {name}: its body is only known when the command runs ({unknown}), "
                   f"so it cannot be scanned. {instead}")
            return why if ordered else Untold(why)
        if send.untold and where in (judged.OUTSIDE, judged.BLOCK) and read_inside():
            return (f"outgoing: not sent to {name}: what goes is only known when the command runs (the code reads "
                    f"a file it does not name), so it cannot be scanned. Write the file's path out in the code")
        opened: list[str] = []
        unreadable = [*unreadable, *with_opened(send, opened)]
        for path, why in unreadable:
            if judged.refuses_unread(name, path):
                return f"outgoing: not sent to {name}: it cannot be scanned ({why})"
            area = area_of(path)
            held = read_inside()
            if held or area:
                because = (f"this session has read inside {', '.join(sorted(held))}" if held
                           else f"the file sits inside {area}")
                return f"outgoing: not sent to {name}: {path} cannot be scanned ({why}), and {because}"
        beside = [decoded_addresses(payload), send.heads, unquote(send.heads), *opened]
        text = "\n".join([payload, *filter(None, beside)])
        if why := scanned(name, text, *(["--reading"] if reading else []), handles=handles,
                          attached=send.attached if needs_order else ""):
            return why
        if send.doubt and not key_found():
            why = (f"outgoing: not sent to {name}: what goes is only known when the command runs ({send.doubt}), so it "
                   f"cannot be scanned. {send.remedy or VALUE_REMEDY}")
            return why if ordered else Untold(why)
        if ordered is not None and not key_found():
            why = order_module().spend(ordered, event, state) if state is not None \
                else "the guard has nowhere to keep what the order lets through"
            if why:
                return f"outgoing: not sent to {name}: {why}"
        return None

    if tool == "Bash" and (why := placed_copies.refusal(args.get("command", ""), cwd, judged, split_options,
                                                        lambda path: file_text(path, send_scan), held_unread)):
        return why
    # A script the code starts in a folder it does not hold is left unread, and that alone is no send: the line
    # the agent typed runs the code, not the script.
    made = [send for line, here in run_by_code
            for send in sends("Bash", {"command": line}, here, send_scan, from_code=True)
            if not (send.dest == UNREAD and send.unknown == FOLDER_UNKNOWN)]

    def every_send(typed_in: dict, behind: str) -> list[Send]:
        found = [*sends(tool, typed_in, cwd, send_scan, tabs, behind=behind), *made]
        # A host is named once here for every reader: with a dot at its end it is the same machine.
        return [send._replace(dest=ENDING_DOTS.sub(r"\1", send.dest)) for send in found if not send.held_only]

    def ordered_there(send: Send) -> bool:
        if send.keys_only:
            return False
        try:
            return bool(judged.find(send.dest)[1])
        except judged.Broken:
            return True

    untold = None
    unread: dict[str, str] = {}      # what would be said of each place no line names that is sent what cannot be told
    with gated_words.noting() as wanted:
        going = every_send(args, "asked" if behind else "")
    for send in going:
        if why := refusal(send):
            said = why + (f"\n  ({send.because})" if send.because else "")
            if isinstance(why, GoesUntold):
                unread[send.dest] = said
            elif gated is None or tool != "Bash" or not isinstance(why, Untold):
                return said
            else:
                untold = untold or said
    if tool != "Bash" or gated is None:
        return None
    def catch() -> None:
        """Give a line that passes with no gate in it the functions, where it may send from code it hands on."""
        line = args.get("command", "")
        import send_tickets   # loaded only for a line that may be given the functions
        inherited = os.environ.get("BASH_ENV")
        if gated_words.catchable(line, split and split(line)) \
                and not (inherited and not send_tickets.own_functions(inherited)) \
                and not any(map(ordered_there, going)) \
                and not (PRINTS_A_SECRET.search(line) or gated_words.hides_text(line)):
            gated.append(Gated(False, caught=True))

    if not (untold or unread):
        # Judged by what the line reads as. A copy on this machine is no send, and an order is spent by now: the gate
        # would ask for another.
        if any(map(ordered_there, going)) \
                or not (wanted or any(not send.keys_only for send in going)
                        and gated_words.filled_in(args.get("command", ""))):
            return catch()

    def stopped(send: Send) -> bool:
        why = refusal(send)
        return bool(why) and not isinstance(why, GoesUntold)

    # What is left once each gated program is another one is judged as it stands.
    command = args.get("command", "")

    def kept_back() -> str | None:
        """Why what `ssh`, `scp`, `sftp` or `rsync` hands to a machine no line names does not go, in a line the gate is not put
        into. A call of a service in the same line (`curl` with a token of its own) goes on as it did."""
        words = gated_words.handed(command)
        why = next((said for dest, said in unread.items() if any(dest.partition(":")[2] in word for word in words)), None)
        return why and (f"{why}, and this line prints a key or writes a text in another form (`base64`), so what goes cannot "
                        f"be scanned. Make what is to go in a call of its own, as a file, and send that file in the next")

    if PRINTS_A_SECRET.search(command) or gated_words.hides_text(command):
        return untold or kept_back()
    # Where the gate is wanted ahead of a script it is put there if it can be, else ahead of the programs alone.
    ways = [(scripts, ()) for scripts in ((True, False) if wanted else (False, True))]
    # Where nothing is refused ahead of the run, no machine a line names is fed what is not scanned, and a program so
    # fed may have the gate too: it leaves that input alone and judges the words. An order spent by now is not asked for
    # again.
    if not untold and not any(map(ordered_there, going)):
        ways += [(scripts, (gated_words.INPUT_UNREAD,)) for scripts, _ in ways]
    for scripts, leaving in ways:
        left = gated_words.placed(command, (NOT_A_SENDER,), scripts=scripts, unread=leaving)
        if left is None:
            continue
        if scripts:         # the scripts stay in the line, to be read as the gate runs them
            left = gated_words.placed(command, (NOT_A_SENDER,), unread=leaving) or command
        if not any(stopped(send) for send in every_send({**args, "command": left}, "placed" if scripts else "")):
            gated.append(Gated(scripts, bool(leaving)))
            return None
    return untold or catch()


# What handed_gate.HandedGate reads a file with, handed to placed_copies.py, which this file calls and
# which cannot import it back.
placed_copies.READERS = SimpleNamespace(
    Unread=Unread, NoText=NoText, read_as=read_as, zip_text=zip_text, parts_unread=parts_unread,
    cp932_reading=cp932_reading, written_by_macos=written_by_macos, written_strings=written_strings,
    MAX_FILE=MAX_FILE, NOT_TEXT=NOT_TEXT, NOT_TAKEN_OUT=NOT_TAKEN_OUT, BROKEN_ZIP=BROKEN_ZIP)
