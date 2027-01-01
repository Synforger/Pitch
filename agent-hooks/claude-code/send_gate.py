#!/usr/bin/env python3
"""The gate the guard puts ahead of an `ssh`, `scp`, `sftp` or `rsync` whose words are only known as the line runs.

    python -I send_gate.py <ticket> ssh h "ls /srv/run"
    python -I send_gate.py <ticket> bash run.sh <words>
    python -I send_gate.py <ticket> bash -c <code>
    <code> | python -I send_gate.py <ticket> bash

area-guard.py writes it into the line (gated_words.placed), in the place of a refusal, so the shell hands it every word
as it has filled it in. It takes in the whole of the standard input, asks the guard about the call those words and that
input make -- as if an agent had typed them, for the same session, in the folder this process stands in -- and only
then becomes the program, with the input it has judged. What the guard refuses, and anything that goes wrong here,
ends without a send, and the line ends with it (stop_line.py): the reason is on the standard error, and is told again
once the call has run (gate_after.py).

An input that is a file is judged as that file, by its path: where it lies says whose it is. Any other is taken in whole.

A script is a file that holds the same for whoever opens it: one that is the input, or a pipe, holds nothing here that
the bash would run, and is refused. A script is asked about once with the words it is handed, all but what it sends by
itself, and then run by a bash whose `ssh`, `scp`, `sftp` and `rsync` are functions that come back here. So is the
string of a `bash -c`, and what is piped into a bash, which is taken in whole and put back. The bash reads them
from the file BASH_ENV names, as does every bash the script starts; a variable that would keep it from reading that file
is taken away.

A program fed by a pipe that may not leave its text as it was, or may never end, is handed to the gate with
`--input-unread` (gated_words.placed): the input is not touched, the guard is asked about the words as fed by a
program it does not know, so a machine a line names is refused and at any other the words alone are judged.

The environment is the line's own, so nothing of it decides how the call is judged: that comes from the ticket
(send_tickets.py). The program gets the environment as it is; what of it may not go is looked for in gate_checks.py.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from fnmatch import fnmatchcase
from pathlib import Path
from typing import BinaryIO, NoReturn

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "_common"), str(HERE)]
import gate_after  # noqa: E402
import gate_checks  # noqa: E402
import send_tickets  # noqa: E402
import stop_line  # noqa: E402
from gated_words import CAUGHT, GATED, INPUT_UNREAD, SCRIPT_SHELL, code_at  # noqa: E402

REFUSED = 126
#: The most an input may hold: what is larger is not read by the guard either (outgoing.MAX_FILE).
MOST_BYTES = 8 * 1024 * 1024
#: The longest the guard is waited for: its own deadline (fail_closed.DEADLINE_S), and a little more.
WAIT_S = 560.0
#: What stands for the program that feeds an input left unread: a name no program has, so the guard reads the input as
#: one it cannot know.
UNREAD_FEED = "input-the-send-gate-left-unread"
#: What bash reads as it starts that turns BASH_ENV off, or puts a function in place of those of the gate.
STARTUP = ("BASH_ENV", "ENV", "POSIXLY_CORRECT", "SHELLOPTS", "BASHOPTS",
           *(f"BASH_FUNC_{name}{end}" for name in sorted(GATED) for end in ("%%", "()")))


class Refused(Exception):
    """The send does not go, and why."""


def main(argv: list[str]) -> int:
    try:
        input_unread, caught = argv[1:2] == [INPUT_UNREAD], argv[1:2] == [CAUGHT]
        run = argv[1 + (input_unread or caught):]
        if not run or run[0] not in (GATED if input_unread else GATED | {SCRIPT_SHELL}):
            raise Refused("it is run by the guard alone, as part of a call it let run")
        ticket = send_tickets.read(Path(argv[0]))
        if ticket is not None:
            gate_after.ran(Path(argv[0]))
        if ticket is None and caught:
            run_unnoted(run)
        if ticket is None or run[0] not in ticket.programs:
            raise Refused("the guard's note about this call is gone, so the send cannot be judged: run the call again")
        if run[0] == SCRIPT_SHELL:
            run_script(ticket, Path(argv[0]), run)
        tool, words = run[0], run[1:]
        beside = goes_beside(run, ticket.environment, caught=caught)
        fed_nothing = caught and feeds_nothing()
        # What ssh runs on the other machine is in its words, so its input may be left alone; what sftp runs comes on
        # its input, which is read.
        if caught and not fed_nothing and tool != "sftp":
            pass_unread(ticket, run, beside)
        reads = not fed_nothing and reads_input(tool, words) and not input_unread
        path = file_fed() if reads else None
        before = as_it_was(path)
        fed = b"" if not reads else taken_in() if path is None else head_of(path)
        # A caught line runs as it was typed: what ssh takes beside the words is judged by its value, not refused.
        if why := carried_secret(words, beside, fed) or (None if caught else gate_checks.carried_aside(words, os.environ)):
            raise Refused(why)
        ask_the_guard(ticket, run, fed, path=path, input_unread=input_unread, beside=beside)
        if as_it_was(path) != before:
            raise Refused("the file it is fed changed as it was judged: run the call again")
        if path is None and not input_unread:
            give_back(fed)
        become(program_of_the_line(ticket, tool) if caught else ticket.programs[tool], run, os.environ)
    except Refused as refused:
        why = str(refused)
    except Exception as error:  # noqa: BLE001 -- a gate that breaks sends nothing
        why = f"the send gate broke ({type(error).__name__}: {error}). Tell the guard's tab with the command"
    print(f"send-gate: not sent: {why}", file=sys.stderr, flush=True)
    if argv and send_tickets.read(Path(argv[0])) is not None:
        gate_after.refused(Path(argv[0]), why)
        stop_line.end(argv[0])
    elif argv[1:2] == [CAUGHT]:
        stop_line.end(argv[0])
    return REFUSED


def handed_on(run: list[str], environment: Mapping[str, str]) -> list[tuple[str, str]]:
    """The variables of the environment ssh may take to the other machine beside the words, as a line would set them
    ahead of the program: a `LANG` or `LC_*` that holds something else than the name of a language, each a `SendEnv`
    names, and the remote shell of an rsync where it sets or sends one."""
    shell = environment.get("RSYNC_RSH", "") if run[0] == "rsync" else ""
    named: list[str] = []
    tokens = [token for word in [*run[1:], shell] for token in word.split()]
    for before, token in zip(["", *tokens], tokens):
        value = token if before == "-o" else token[2:] if token.startswith("-o") else ""
        if (found := gate_checks.HANDS_ON.match(value)) and found.group().strip().lower() == "sendenv":
            named += value[found.end():].lstrip(" \t=").replace('"', "").split()
    beside = [(name, value) for name, value in environment.items() if name.isidentifier()
              and (gate_checks.LOCALE_NAME.fullmatch(name) and not gate_checks.LOCALE.fullmatch(value)
                   or any(fnmatchcase(name, pattern) for pattern in named))]
    if re.search(r"(?i)setenv|sendenv", shell):
        beside.append(("RSYNC_RSH", shell))
    return beside


def goes_beside(run: list[str], noted: Mapping[str, str], *, caught: bool) -> list[tuple[str, str]]:
    """The variables the guard is asked with, set ahead of the program: for a caught line what handed_on finds, and for
    an rsync the RSYNC_RSH the line set, a command line rsync runs and no word of the program. `noted` is the
    environment the call was judged in, whose own RSYNC_RSH is not the line's."""
    beside = handed_on(run, os.environ) if caught else []
    shell = os.environ.get("RSYNC_RSH", "") if run[0] == "rsync" else ""
    if shell and shell != noted.get("RSYNC_RSH") and ("RSYNC_RSH", shell) not in beside:
        beside.append(("RSYNC_RSH", shell))
    return beside


def values_of(beside: list[tuple[str, str]]) -> list[str]:
    return [f"{name}={value}" for name, value in beside]


def carried_secret(words: list[str], beside: list[tuple[str, str]], fed: bytes) -> str | None:
    """gate_checks.secret_carried of the words, what goes beside them and the input. The password in an address the
    RSYNC_RSH beside them holds is its own, and is not looked for in itself."""
    own = any(name == "RSYNC_RSH" for name, _ in beside)
    environment = {name: value for name, value in os.environ.items() if not (own and name == "RSYNC_RSH")}
    return gate_checks.secret_carried([*words, *values_of(beside)], fed, environment)


def feeds_nothing() -> bool:
    """Whether the standard input is the null device, where reading it and leaving it alone come to the same."""
    try:
        return os.path.samestat(os.fstat(0), os.stat(os.devnull))
    except OSError:
        return False


def pass_unread(ticket: send_tickets.Ticket, run: list[str], beside: list[tuple[str, str]]) -> None:
    """Become the program, its input untouched, where the guard lets these words go fed by what it does not know: at
    a machine no line names. Returns where it does not, for the send to be judged with its input."""
    if why := carried_secret(run[1:], beside, b""):
        raise Refused(why)
    try:
        ask_the_guard(ticket, run, b"", input_unread=True, beside=beside)
    except Refused:
        return
    become(program_of_the_line(ticket, run[0]), run, os.environ)


def run_unnoted(run: list[str]) -> NoReturn:
    """Become the program of a line whose note is gone (it has run for longer than one is kept), where the look for a
    secret that needs no note lets these words, and what goes beside them, go."""
    # with no note there is no telling whose the RSYNC_RSH is, so it is looked at as the line's
    if why := carried_secret(run[1:], goes_beside(run, {}, caught=True), b""):
        raise Refused(why)
    if run[0] not in GATED or (program := shutil.which(run[0])) is None:
        raise Refused(f"there is no {run[0]} to run")
    become(program, run, os.environ)


def program_of_the_line(ticket: send_tickets.Ticket, tool: str) -> str:
    """The program the line itself would have run: the first on its own PATH."""
    return shutil.which(tool) or ticket.programs[tool]


def run_script(ticket: send_tickets.Ticket, note: Path, words: list[str]) -> NoReturn:
    """Become the bash that runs the code -- a script file, a `-c` string or its input -- with its programs that send
    behind the gate."""
    code = code_at(words)
    if code is None:
        raise Refused("it is no bash that runs a script, a string or its input")
    if code.held == "file" and not stands_alone(words[code.at]):
        raise Refused(f"the script {words[code.at]} is no file of its own that can be read ahead of its run (it is the "
                      f"input, a pipe or a device, or it is not there): write it to a file and name that file")
    if (inherited := os.environ.get("BASH_ENV")) and not send_tickets.own_functions(inherited, note.parent):
        raise Refused("BASH_ENV names a file of its own, which the gate would take the place of")
    fed = taken_in() if code.held == "input" else b""
    ask_the_guard(ticket, words, fed, asks="script")
    if code.held == "input":
        give_back(fed)
    environment = {name: value for name, value in os.environ.items() if name not in STARTUP}
    environment["BASH_ENV"] = str(send_tickets.functions(note, [sys.executable, "-I", str(HERE / "send_gate.py"), str(note)]))
    become(ticket.programs[SCRIPT_SHELL], words, environment)


def become(program: str, words: list[str], environment: Mapping[str, str]) -> NoReturn:
    """Become the program, with the signals Python set aside as it started given back: they are handed on ignored, and
    a program writing into a pipe that was closed would then go on for ever."""
    for signal_ignored in (signal.SIGPIPE, signal.SIGXFSZ):
        signal.signal(signal_ignored, signal.SIG_DFL)
    os.execve(program, words, environment)


def give_back(fed: bytes) -> None:
    """Put what was taken in of the standard input in its place, for the program that runs next."""
    with tempfile.TemporaryFile() as again:
        again.write(fed)
        again.flush()
        again.seek(0)
        os.dup2(again.fileno(), 0)


def stands_alone(path: str) -> bool:
    """Whether the guard, another process, reads at `path` what a bash started here would: a regular file that is none
    of those this process holds open (`/dev/stdin`, `/dev/fd/3`), which the guard is not handed."""
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):     # a pipe is not opened: that waits for its other end
            return False
        with open(path, "rb") as script:        # opened, a name of a descriptor is the file it holds
            found = os.fstat(script.fileno())
            held = [int(name) for name in os.listdir("/dev/fd") if int(name) != script.fileno()]
    except OSError:
        return False
    for number in held:
        try:
            if os.path.samestat(os.fstat(number), found):
                return False
        except OSError:
            continue        # the one the listing itself used, closed by now
    return True


def reads_input(tool: str, words: list[str]) -> bool:
    """Whether the program reads its standard input. scp never does; rsync does only where a word asks; sftp does
    unless `-b` names a file for it."""
    if tool == "rsync" and any(word == "-" or word.endswith("=-") for word in words):
        raise Refused("rsync is told to read a list on its standard input: write it to a file and name the file")
    if tool == "sftp":
        return gate_checks.batch_file(gate_checks.sftp_words(words)[0]) is None
    return tool == "ssh" and not gate_checks.reads_nothing(words)


def file_fed() -> str | None:
    """The path of the file the standard input reads from its beginning; None when it is no such file, or one that has
    no name any more (the shell's own file for a heredoc)."""
    try:
        opened = os.fstat(0)
        if not stat.S_ISREG(opened.st_mode) or os.lseek(0, 0, os.SEEK_CUR):
            return None
        path = os.readlink("/proc/self/fd/0") if sys.platform == "linux" \
            else os.fsdecode(fcntl.fcntl(0, fcntl.F_GETPATH, bytes(1024)).rstrip(b"\0"))
        return path if os.path.samestat(os.stat(path), opened) else None
    except OSError:
        return None


def head_of(path: str) -> bytes:
    """The file's bytes, up to as many as the guard reads of one."""
    with open(path, "rb") as file:
        return file.read(MOST_BYTES)


def as_it_was(path: str | None) -> tuple[int, ...] | None:
    """What a change of the file changes: its size and the times of its content and of itself."""
    if path is None:
        return None
    now = os.stat(path)
    return now.st_ino, now.st_size, now.st_mtime_ns, now.st_ctime_ns


def taken_in() -> bytes:
    """The whole of the standard input."""
    try:
        fed: BinaryIO = os.fdopen(os.dup(0), "rb")
    except OSError:
        return b""      # closed: there is nothing to read
    with fed:
        if fed.isatty():
            raise Refused("it would read a terminal, and what is typed there cannot be judged")
        held = fed.read(MOST_BYTES + 1)
    if len(held) > MOST_BYTES:
        raise Refused(f"its input is larger than {MOST_BYTES >> 20} MB, which is not scanned: send it as a file (scp)")
    return held


def ask_the_guard(ticket: send_tickets.Ticket, words: list[str], fed: bytes, *, path: str | None = None,
                  input_unread: bool = False, asks: str = "send", beside: Sequence[tuple[str, str]] = ()) -> None:
    """Refuse a send, or a script, the guard would refuse had it been typed out, fed from the file at `path`, `fed`,
    or, with `input_unread`, a program the guard cannot know. `beside` are variables set ahead of the program."""
    line, held = " ".join([*(f"{name}={shlex.quote(value)}" for name, value in beside), shlex.join(words)]), None
    environment = {**ticket.environment, "PYTHONDONTWRITEBYTECODE": "1"}
    try:
        if input_unread:
            line = f"{UNREAD_FEED} | {line}"
        elif path is not None:
            line += f" < {shlex.quote(path)}"
        elif fed:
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
