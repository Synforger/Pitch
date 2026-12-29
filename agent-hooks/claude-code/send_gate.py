#!/usr/bin/env python3
"""The gate the guard puts ahead of an `ssh`, `scp` or `rsync` whose words are only known as the line runs.

    python -I send_gate.py <ticket> ssh h "ls /srv/run"
    python -I send_gate.py <ticket> bash run.sh <words>

area-guard.py writes it into the line (gated_words.placed), in the place of a refusal, so the shell hands it every word
as it has filled it in. It takes in the whole of the standard input, asks the guard about the call those words and that
input make -- as if an agent had typed them, for the same session, in the folder this process stands in -- and only
then becomes the program, with the input it has judged. What the guard refuses, and anything that goes wrong here,
ends without a send: exit code REFUSED, the reason on the standard error.

A script is asked about once with the words it is handed, all but what it sends by itself, and then run by a bash whose
`ssh`, `scp` and `rsync` are functions that come back here. The bash reads them from the file BASH_ENV names, as does
every bash the script starts; a variable that would keep it from reading that file is taken away.

The environment is the line's own, so nothing of it decides how the call is judged: that comes from the ticket
(send_tickets.py). The program gets the environment as it is. A value of it that a name marks as a secret is looked
for in what goes, as such a value may have no shape a scan would know.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import BinaryIO, NoReturn

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "_common"), str(HERE)]
import gate_after  # noqa: E402
import send_tickets  # noqa: E402
from credentials import SECRET_NAME  # noqa: E402
from gated_words import GATED, SCRIPT_SHELL, runs_script  # noqa: E402
from programs import registry  # noqa: E402

REFUSED = 126
#: The most an input may hold: what is larger is not read by the guard either (outgoing.MAX_FILE).
MOST_BYTES = 8 * 1024 * 1024
#: The longest the guard is waited for: its own deadline (fail_closed.DEADLINE_S), and a little more.
WAIT_S = 560.0
#: What bash reads as it starts that turns BASH_ENV off, or puts a function in place of those of the gate.
STARTUP = ("BASH_ENV", "ENV", "POSIXLY_CORRECT", "SHELLOPTS", "BASHOPTS",
           *(f"BASH_FUNC_{name}{end}" for name in sorted(GATED) for end in ("%%", "()")))
#: A shorter value of a variable is as likely a word of its own (`TOKEN=x`).
SHORTEST_SECRET = 8


class Refused(Exception):
    """The send does not go, and why."""


def main(argv: list[str]) -> int:
    try:
        if len(argv) < 3 or argv[1] not in GATED | {SCRIPT_SHELL}:
            raise Refused("it is run by the guard alone, as part of a call it let run")
        ticket = send_tickets.read(Path(argv[0]))
        if ticket is not None:
            gate_after.ran(Path(argv[0]))
        if ticket is None or argv[1] not in ticket.programs:
            raise Refused("the guard's note about this call is gone, so the send cannot be judged: run the call again")
        if argv[1] == SCRIPT_SHELL:
            run_script(ticket, Path(argv[0]), argv[1:])
        fed = taken_in(argv[1], argv[2:])
        ask_for_secrets(argv[1:], fed)
        ask_the_guard(ticket, argv[1:], fed)
        with tempfile.TemporaryFile() as again:
            again.write(fed)
            again.flush()
            again.seek(0)
            os.dup2(again.fileno(), 0)
        os.execve(ticket.programs[argv[1]], argv[1:], os.environ)
    except Refused as refused:
        why = str(refused)
    except Exception as error:  # noqa: BLE001 -- a gate that breaks sends nothing
        why = f"the send gate broke ({type(error).__name__}: {error}). Tell the guard's tab with the command"
    print(f"send-gate: not sent: {why}", file=sys.stderr)
    return REFUSED


def run_script(ticket: send_tickets.Ticket, note: Path, words: list[str]) -> NoReturn:
    """Become the bash that runs the script, with its programs that send behind the gate."""
    if not runs_script(words):
        raise Refused("it is no bash that runs a script from its file")
    if os.environ.get("BASH_ENV"):
        raise Refused("BASH_ENV names a file of its own, which the gate would take the place of")
    ask_the_guard(ticket, words, b"", asks="script")
    environment = {name: value for name, value in os.environ.items() if name not in STARTUP}
    environment["BASH_ENV"] = str(send_tickets.functions(note, [sys.executable, "-I", str(HERE / "send_gate.py"), str(note)]))
    os.execve(ticket.programs[SCRIPT_SHELL], words, environment)


def taken_in(tool: str, words: list[str]) -> bytes:
    """What the program would read on its standard input. scp reads none; rsync reads one only where a word asks."""
    if tool == "rsync" and any(word == "-" or word.endswith("=-") for word in words):
        raise Refused("rsync is told to read a list on its standard input: write it to a file and name the file")
    if tool != "ssh" or reads_nothing(words):
        return b""
    try:
        fed: BinaryIO = os.fdopen(os.dup(0), "rb")
    except OSError:
        return b""      # closed: there is nothing to read
    with fed:
        if fed.isatty():
            raise Refused("ssh would read a terminal, and what is typed there cannot be judged")
        held = fed.read(MOST_BYTES + 1)
    if len(held) > MOST_BYTES:
        raise Refused(f"its input is larger than {MOST_BYTES >> 20} MB, which is not scanned")
    return held


def reads_nothing(words: list[str]) -> bool:
    """Whether ssh is told to leave its standard input alone (`-n`, `-f`), which a loop around it may still read."""
    valued = registry.letters_of("ssh", "sends", "short_options_with_value")
    at = 0
    while at < len(words) and words[at].startswith("-") and words[at] != "--":
        for place, letter in enumerate(words[at][1:], 1):
            if letter in "nf":
                return True
            if letter in valued:
                at += place == len(words[at]) - 1       # its value is the next word
                break
        at += 1
    return False


def ask_for_secrets(words: list[str], fed: bytes) -> None:
    """Refuse a send that carries the value of a variable whose name says it holds a secret. The path of a file that
    is there (`SSH_KEY=~/.ssh/id`) is none."""
    going = "\n".join(words).encode("utf-8", "surrogateescape") + b"\n" + fed
    for name, value in os.environ.items():
        if SECRET_NAME.search(name) and len(value) >= SHORTEST_SECRET and os.fsencode(value) in going \
                and not os.path.exists(os.path.expanduser(value)):
            raise Refused(f"it carries the value of ${name}, whose name says it is a secret")


def ask_the_guard(ticket: send_tickets.Ticket, words: list[str], fed: bytes, asks: str = "send") -> None:
    """Refuse a send, or a script, the guard would refuse had it been typed out."""
    line, held = shlex.join(words), None
    environment = {**ticket.environment, "PYTHONDONTWRITEBYTECODE": "1"}
    try:
        if fed:
            with tempfile.NamedTemporaryFile("wb", suffix=".txt", delete=False, dir=environment.get("TMPDIR")) as held:
                held.write(fed)
            line += f" < {shlex.quote(held.name)}"
        event = {"session_id": ticket.session, "tool_name": "Bash", "tool_input": {"command": line}, "cwd": os.getcwd(),
                 "hook_event_name": "PreToolUse", "tool_use_id": f"send-gate-{os.getpid()}", "send_gate": asks}
        asked = subprocess.run([sys.executable, str(HERE / "area-guard.py")], input=json.dumps(event), text=True,
                               capture_output=True, env=environment, timeout=WAIT_S, check=False)
    except subprocess.TimeoutExpired:
        raise Refused("the guard did not finish judging it in time") from None
    finally:
        if held is not None:
            os.unlink(held.name)
    if asked.returncode != 0:
        raise Refused(f"the guard could not judge it (it ended with {asked.returncode})")
    if asked.stdout.strip():
        raise Refused(reason_of(asked.stdout))


def reason_of(answer: str) -> str:
    """What the guard says of a call it does not let run as it is."""
    try:
        return json.loads(answer)["hookSpecificOutput"]["permissionDecisionReason"]
    except (ValueError, KeyError, TypeError):
        return "the guard did not let it run as it is"


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
