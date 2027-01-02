"""Whether what is about to leave carries a secret key: the judgement every way out asks.

Called by secret-scan.py (the git hooks and the PR scripts) and imported by outgoing.py, handed.py,
placed_copies.py and peers.py. The rules are the default rules of gitleaks. What is told of a key is
where it stands, its kind and a print of the line, never its value.
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "_internal"))
import commit_numbers  # noqa: E402
import dated_names  # noqa: E402
import emptied_members  # noqa: E402
import empty_assignments  # noqa: E402
import gitleaks_run  # noqa: E402
import integer_constants  # noqa: E402
import key_exchange_names  # noqa: E402
import printable_runs  # noqa: E402
import secret_allow  # noqa: E402
import shown_folders  # noqa: E402
import stored_names  # noqa: E402

CannotScan = gitleaks_run.CannotScan
SHOWN = 5                      # findings a refusal names; it counts the rest
# Names of destinations that stay on this machine (send-scan.py): a service on the loopback host and a
# tmux pane. A file left for the operator (`file:`) is on its way to people, so it is not one of them.
STAYS_HERE = ("local:", "tmux:", "browser:localhost", "browser:127.0.0.1", "browser:[::1]", "browser:::1")


class Part(NamedTuple):
    name: str                              # what a finding in it is told under
    data: bytes
    path: str | None = None                # the file a pattern of secret-allow.txt is held against
    numbers: list[int] | None = None       # the line number of each line in that file, when not 1, 2, ...
    new_lines: frozenset[int] | None = None   # lines of data, from 1: a key counts only with its value on one


class Finding(NamedTuple):
    name: str
    line: int
    kind: str
    print_: str

    def told(self) -> str:
        return f"{self.name}:{self.line}: {self.kind}"


def findings(parts: list[Part], *, binaries_as_runs: bool = False) -> list[Finding]:
    """Every key in the parts that secret-allow.txt does not let through. Raises CannotScan. With `binaries_as_runs`
    a part that is no text is read by its printable runs alone (printable_runs.py): for the look after a call, which
    has only its time. Whatever leaves the machine is read whole."""
    # Parts that hold lines beside the new ones are read after all the others: what the others are read as is then
    # the same with them as without.
    parts = sorted((part for part in parts if part.data.strip()), key=lambda part: part.new_lines is not None)
    shown, files = [_shown(part, binaries_as_runs) for part in parts], [part.name for part in parts]
    if not parts or not (hits := gitleaks_run.hits(shown, files, filled_lines=binaries_as_runs)):
        return []
    allowed = secret_allow.load()
    found: dict[tuple[str, int, str], Finding] = {}
    for hit in hits:
        part = parts[hit.block]
        if part.new_lines is not None and part.new_lines.isdisjoint(range(hit.value_first, hit.value_last + 1)):
            continue
        lines = part.data.split(b"\n")
        stands_on = b"\n".join(line.strip() for line in lines[hit.first_line - 1:hit.last_line])
        print_ = "fp:" + hashlib.sha256(hit.rule.encode() + b"\n" + stands_on).hexdigest()[:16]
        if secret_allow.allows(allowed, print_, part.path):
            continue
        line = part.numbers[min(hit.first_line, len(part.numbers)) - 1] if part.numbers else hit.first_line
        found.setdefault((part.name, line, hit.rule), Finding(part.name, line, hit.rule, print_))
    return list(found.values())


def _shown(part: Part, binaries_as_runs: bool) -> bytes:
    """What of the part the scanner is shown: what only reads as a key is blanked, byte for byte."""
    data = printable_runs.shown(part.data) if binaries_as_runs else part.data
    for reads_as_no_key in (emptied_members, empty_assignments, dated_names, integer_constants, shown_folders,
                            commit_numbers, key_exchange_names):
        data = reads_as_no_key.blanked(data)
    return stored_names.blanked(data, part.path)


def why_parts(parts: list[Part]) -> tuple[int, str]:
    """(0, "") when nothing is found; (1, why) for a key; (2, why) when nothing could be looked through.
    The why is one line that starts with `it`, for the caller to say what was not sent."""
    try:
        found = findings(parts)
    except CannotScan as error:
        return 2, f"it cannot be looked through for secret keys: {error}"
    if not found:
        return 0, ""
    shown = "; ".join(f"{one.told()} [{one.print_}]" for one in found[:SHOWN])
    more = f"; and {len(found) - SHOWN} more" if len(found) > SHOWN else ""
    return 1, (f"it carries what looks like a secret key ({shown}{more}). The value is not shown: take it "
               f"out, and name the key by where it is kept")


def why(name: str, text: str | bytes, *, path: str | None = None) -> tuple[int, str]:
    """why_parts for one text."""
    data = text.encode("utf-8", "replace") if isinstance(text, str) else text
    return why_parts([Part(name, data, path)])


def send_why(name: str, sent: str, signing: str, command: str | None, cwd: str) -> tuple[int, str]:
    """why for a send to the destination `name`, `sent` its text and `signing` the text of the files a curl
    reads to sign in (`-b`, `-H @file`): nothing is looked for in what stays on this machine, nor in the lines
    of `signing` that a curl of `command` reads only to sign in (curl_parts.py). No line of `sent` is left out."""
    if name.startswith(STAYS_HERE):
        return 0, ""
    if command and "curl" in command:
        import curl_parts   # loaded only for a curl: most calls have none
        curls = curl_parts.read(command, cwd)
        if name.startswith("host:") and name[len("host:"):] in curls.socket_hosts:
            return 0, ""
        if curls.signing_in:
            signing = "\n".join("" if line.rstrip("\r") in curls.signing_in else line for line in signing.split("\n"))
    return why(name, "\n".join(filter(None, (sent, signing))))
