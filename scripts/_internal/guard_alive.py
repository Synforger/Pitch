"""Say whether the guard still stands on this machine. scripts/guard-alive.sh runs it.

For each Claude Code config folder, the hook command its settings register is handed a call the guard refuses on
every machine (a Write into the folder of the guard's marks: the hook is only asked, nothing is written), with the
`env` of those settings, and must refuse it in the guard's own words: a guard that broke refuses too, but says so.
That call asks for few of the guard's parts, so every part it leaves until a call asks for it is loaded apart
(guard_parts.py), and one that cannot be is told as a guard that refuses without judging.
The command registered for after a call is handed two made-up calls as well, each with a marks folder thrown away
with the probe, so nothing of a real session is taken for seen. With the settings of the machine it must run to its
end and say of nothing that it could not look. With a made-up setup (a boundary, its list of one word, a file
holding it) it must tell of that file, as `hand-writes.txt` of the machine has it: a check that catches its own
errors ends well all the same.
Nothing of the code under check is loaded here but the table of places. Beside that: the operator's switch, the
deployed clone's code against origin/develop, and what doctor.sh finds (the hooks' registration, git's
core.hooksPath). A clone that is only behind origin/develop, with no change of its own in the guard, is what every
merge makes until the clone's update takes it: it is cut only once that has lasted BEHIND_GRACE_S.

Prints one line. 0: all stand. 1: something is cut, with since when and what. The last time it stood is kept in
`<platform root>/state/guard/guard-alive.json` (under the home where there is no platform).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

GUARD_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(GUARD_ROOT / "_common"))
import guard_places  # noqa: E402
import guard_registration  # noqa: E402

PROBE_SESSION = "guard-alive-probe"
#: The file the probe asks to write among the marks: no session's.
PROBE_FILE = "guard-alive-probe.json"
#: What the guard says when it refuses the probe (area-guard.py, the refusal of a write of its marks).
PROBE_REFUSAL = "does not rewrite the entry guard's marks"
HOOK_TIMEOUT_S = 60
#: Loads what the entry guard leaves until a call asks for it, and the guard it is handed.
PARTS_CHECK = Path(__file__).resolve().with_name("guard_parts.py")
ENTRY_FILE = "claude-code/area-guard.py"
#: The hook that looks after a call, as every settings file names it, and the events it is registered for.
AFTER_HOOK = ".git-hooks/agent-hooks/claude-code/handed.py"
AFTER_EVENTS = ("PostToolUse", "PostToolUseFailure")
#: The event a conversation stops with, at which the same hook tells what was found apart from the calls.
STOP_EVENT = "Stop"
#: How long the probe of that event waits for a worker to look, and how long the worker it starts stays after.
PROBE_LOOK = {"GUARD_LOOK_WAIT_S": "30", "GUARD_LOOK_IDLE_S": "1", "GUARD_FRONT_LIMIT_S": "30"}
#: The made-up boundary of the after-call probe, and the one word of its list.
PROBE_AREA = "probe"
PROBE_WORD = "zz-guard-alive-probe"
#: How long before it is asked the made-up call is said to have begun, so that the file laid out for it counts
#: as written during it, however late the hook starts.
PROBE_CALL_MS = 60_000
#: What the after-call check says, ending well, when a look of its own broke or was not made.
NOT_LOOKED = ("files this call changed could not be looked at", "could not be checked", "not known to be clean")
#: How long a clone may be behind: its update runs every 10 minutes, and six rounds that took nothing are no lag.
BEHIND_GRACE_S = 3600
DOCTOR_TIMEOUT_S = 300
#: The parts of the clone that run as the guard.
GUARD_PARTS = ("agent-hooks", "gh-shim", "git-hooks", "scanners", "_common")
DEPLOYED = ".git-hooks/agent-hooks"
#: What a session of a tab carries that is not the probe's.
SESSION_VARIABLES = ("PWA_SID", "AGENT_CHILD")
COLOUR = re.compile(r"\x1b\[[0-9;]*m")
SHOWN = 160


def settings_files(home: Path) -> list[Path]:
    """The settings of every Claude Code config folder, as doctor.sh looks them up."""
    found = set(home.glob(".claude*/settings.json"))
    if config := os.environ.get("CLAUDE_CONFIG_DIR"):
        found.add(Path(config).expanduser() / "settings.json")
    return sorted(path for path in found if path.is_file())


def probe_environment(settings: dict) -> dict[str, str]:
    """The environment Claude Code runs the hooks of these settings in."""
    environment = {name: value for name, value in os.environ.items() if name not in SESSION_VARIABLES}
    environment.update({name: str(value) for name, value in (settings.get("env") or {}).items()})
    return environment


def hook_commands(settings: dict, event: str, hook_path: str) -> list[str]:
    """The commands naming `hook_path` that these settings run for every tool at `event`."""
    groups = (settings.get("hooks") or {}).get(event) or []
    return [hook.get("command", "") for group in groups if group.get("matcher") in ("*", "", None)
            for hook in group.get("hooks", []) if hook_path in hook.get("command", "")]


def run_hook(command: str, event: dict, environment: dict[str, str],
             folder: str) -> subprocess.CompletedProcess[str] | None:
    """Hand one event to a hook command, as Claude Code does. None when it does not answer in time."""
    try:
        return subprocess.run(["/bin/sh", "-c", command], input=json.dumps(event), capture_output=True, text=True,
                              env=environment, cwd=folder, timeout=HOOK_TIMEOUT_S, check=False)
    except subprocess.TimeoutExpired:
        return None


def probe(command: str, environment: dict[str, str], folder: str) -> str | None:
    """Hand the probe call to one hook command. None when the guard refuses it, else what it did instead."""
    event = {"session_id": PROBE_SESSION, "hook_event_name": "PreToolUse", "transcript_path": None,
             "cwd": folder, "tool_name": "Write",
             "tool_input": {"file_path": str(guard_places.marks_folder() / PROBE_FILE), "content": ""}}
    if (said := run_hook(command, event, environment, folder)) is None:
        return f"the hook did not answer in {HOOK_TIMEOUT_S} s"
    try:
        answer = json.loads(said.stdout)["hookSpecificOutput"]
        refused, reason = answer["permissionDecision"] == "deny", answer["permissionDecisionReason"]
    except (ValueError, KeyError, TypeError):
        refused, reason = False, ""
    if refused and PROBE_REFUSAL in reason:
        return None
    if refused:
        return f"the guard refuses without judging: {reason[:SHOWN]}"
    return f"the hook let the probe call through (exit {said.returncode})"


def part_faults(environment: dict[str, str], folder: str) -> list[str]:
    """What is cut about the parts the deployed entry guard loads only when a call asks for one. A missing guard is
    the clone check's to tell."""
    hook = Path.home() / DEPLOYED / ENTRY_FILE
    if not hook.is_file():
        return []
    try:
        said = subprocess.run([sys.executable, str(PARTS_CHECK), str(hook)], env=environment, cwd=folder,
                              capture_output=True, text=True, timeout=HOOK_TIMEOUT_S, check=False)
    except subprocess.TimeoutExpired:
        return [f"the guard's parts did not load in {HOOK_TIMEOUT_S} s"]
    broke = "the guard refuses without judging:"
    if said.returncode:
        # the kind of the error alone: its words may carry the name of an area
        last = (said.stderr.strip().splitlines() or ["it said nothing"])[-1]
        return [f"{broke} it cannot be loaded ({last.split(':')[0][:SHOWN]})"]
    return [f"{broke} {name}, which it loads when a call asks for it, cannot be loaded ({kind})"
            for name, kind in json.loads(said.stdout)]


def after_call(command: str, event_name: str, environment: dict[str, str], cwd: str) -> tuple[str | None, str]:
    """Hand a made-up finished call in `cwd` to one after-call command: (what is cut about how it ran, or None;
    what it told the agent)."""
    event = {"session_id": PROBE_SESSION, "hook_event_name": event_name, "transcript_path": None, "cwd": cwd,
             "tool_name": "Bash", "tool_input": {"command": "true"}, "tool_response": {},
             "tool_use_id": PROBE_SESSION, "duration_ms": PROBE_CALL_MS}
    if (said := run_hook(command, event, environment, cwd)) is None:
        return f"the after-call hook did not answer in {HOOK_TIMEOUT_S} s", ""
    if said.returncode:
        last = (said.stderr.strip().splitlines() or ["it said nothing"])[-1]
        return f"the after-call hook did not run to its end (exit {said.returncode}): {last[:SHOWN]}", ""
    try:
        reply = json.loads(said.stdout)
        told = str(reply.get("reason") or reply["hookSpecificOutput"]["additionalContext"])
    except (ValueError, KeyError, TypeError, AttributeError):
        told = ""
    if broke := next((line for line in told.splitlines() if any(words in line for words in NOT_LOOKED)), None):
        return f"the after-call hook could not look: {broke.strip()[:SHOWN]}", told
    return None, told


def writes_are_told(environment: dict[str, str]) -> bool:
    """Whether `hand-writes.txt` of the settings these variables lead to says `tell`."""
    said = subprocess.run([sys.executable, str(GUARD_ROOT / "_common/guard_places.py"), "hand-writes.txt"],
                          env=environment, capture_output=True, text=True, check=False)
    try:
        lines = Path(said.stdout.strip()).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return False
    return [line.strip() for line in lines if line.strip() and not line.strip().startswith("#")] == ["tell"]


def lay_out_probe(folder: Path, tell: bool) -> tuple[dict[str, str], Path]:
    """Make a setup of the guard under `folder`: one boundary, its list of one word, a `file:` line naming the
    boundary's folder, and a file there that holds the word. Returns the variables that lead the hook to it, and
    the file."""
    config, words, area = folder / "config", folder / "words", folder / "area"
    for each in (config, words, area):
        each.mkdir(parents=True)
    (config / "areas.txt").write_text(f"{PROBE_AREA} {area}\n", encoding="utf-8")
    (config / "destinations.txt").write_text(f"file:{area}/* outside\n", encoding="utf-8")
    (config / "hand-writes.txt").write_text("tell\n" if tell else "stop\n", encoding="utf-8")
    for name in ("master", PROBE_AREA):
        (words / f"{name}.txt").write_text(f"{PROBE_WORD}\n", encoding="utf-8")
    file = area / "probe.md"
    file.write_text(f"{PROBE_WORD}\n", encoding="utf-8")
    variables = {"GUARD_CONFIG_DIR": str(config), "ANON_TRUTH_PATH": str(words / "master.txt"),
                 "AREA_GUARD_STATE": str(folder / "marks"), "GUARD_CORPUS_CACHE": str(folder / "corpus")}
    return variables, file


def probe_after(command: str, event_name: str, environment: dict[str, str], folder: str) -> str | None:
    """Ask one after-call command about a call with this machine's settings and about one in a made-up setup.
    None when it looks in both, else what it did."""
    apart = {name: value for name, value in environment.items() if name != "GUARD_WORK_FOLDER"}
    # asked for its answer in the same run, the hook makes the call's looks itself (probe_stop asks the workers)
    apart["GUARD_LOOK_IN_FRONT"] = "1"
    tell = writes_are_told(apart)
    with tempfile.TemporaryDirectory(dir=folder) as made:
        here = Path(made).resolve()
        (here / "own").mkdir()
        (here / "own/probe.md").write_text("probe\n", encoding="utf-8")
        # What the check keeps of a call (what it has judged, what it holds back) must not come from a probe.
        fault, _ = after_call(command, event_name, {**apart, "AREA_GUARD_STATE": str(here / "marks")},
                              str(here / "own"))
        if fault:
            return fault
        variables, file = lay_out_probe(here / "made", tell)
        fault, told = after_call(command, event_name, {**apart, **variables}, str(file.parent))
        notice = f"[names] {file}" if tell else f"not sent to file:{file}"
        if fault or notice in told:
            return fault
        return f"the after-call hook did not tell of the probe's file: {' '.join(told.split())[:SHOWN] or 'it said nothing'}"


def probe_stop(command: str, environment: dict[str, str], folder: str) -> str | None:
    """Ask one command about a finished call in a made-up setup, which leaves its looks to a worker, and then as the
    conversation stops. None when it then tells of the file, else what it did."""
    apart = {name: value for name, value in environment.items()
             if name not in ("GUARD_WORK_FOLDER", "GUARD_LOOK_IN_FRONT")}
    tell = writes_are_told(apart)
    with tempfile.TemporaryDirectory(dir=folder, ignore_cleanup_errors=True) as made:
        variables, file = lay_out_probe(Path(made).resolve() / "made", tell)
        setup = {**apart, **variables, **PROBE_LOOK}
        fault, told = after_call(command, "PostToolUse", setup, str(file.parent))
        if fault:
            return fault
        event = {"session_id": PROBE_SESSION, "hook_event_name": STOP_EVENT, "transcript_path": None,
                 "cwd": str(file.parent), "stop_hook_active": False}
        if (said := run_hook(command, event, setup, str(file.parent))) is None:
            return f"the hook did not answer as a conversation stops in {HOOK_TIMEOUT_S} s"
        try:
            told += "\n" + str(json.loads(said.stdout)["reason"])
        except (ValueError, KeyError, TypeError):
            pass
        if (f"[names] {file}" if tell else f"not sent to file:{file}") in told:
            return None
        return (f"a look left to a worker was not told as the conversation stops: "
                f"{' '.join(said.stdout.split())[:SHOWN] or 'it said nothing'}")


def after_faults(commands: dict[str, list[str]], environment: dict[str, str], folder: str) -> list[str]:
    """What is cut about the after-call hook, from its commands by event. An event with none registered is
    doctor's finding."""
    asked: dict[str, str | None] = {}
    faults: dict[str, None] = {}
    for event_name, registered in commands.items():
        for command in registered:
            if command not in asked:
                asked[command] = probe_after(command, event_name, environment, folder)
        answers = [asked[command] for command in registered]
        if None not in answers:     # one command that runs is enough
            faults.update(dict.fromkeys(answer for answer in answers if answer))
    return list(faults)


def entry_faults(commands: list[str], environment: dict[str, str], folder: str, switched_off: bool) -> list[str]:
    """What is cut about the entry hook, from its commands."""
    if not commands:
        return ["registers no guard hook for every tool"]
    answers = dict.fromkeys(probe(command, environment, folder) for command in commands)
    if None in answers or switched_off:     # one command that refuses is enough; the switch is told on its own
        return []
    return list(answers)


def hook_faults(path: Path, folder: str, switched_off: bool) -> list[str]:
    """What is cut about the hooks of one settings file."""
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
        environment = probe_environment(settings)
        entry = hook_commands(settings, "PreToolUse", guard_registration.ENTRY_HOOK)
        after = {event_name: hook_commands(settings, event_name, AFTER_HOOK) for event_name in AFTER_EVENTS}
        stop = hook_commands(settings, STOP_EVENT, AFTER_HOOK)
    except (OSError, ValueError, AttributeError, TypeError):
        return [f"hook line: {path} cannot be read"]
    if settings.get("disableAllHooks"):
        return [f"hook line: {path} sets disableAllHooks"]
    faults = entry_faults(entry, environment, folder, switched_off)
    if entry and not faults:    # a guard already cut at the probe is told once
        faults = part_faults(environment, folder)
    faults += after_faults(after, environment, folder)
    # a command already cut at a call is not asked again; none registered for Stop is doctor's to tell
    if stop and not faults and (fault := probe_stop(stop[0], environment, folder)):
        faults.append(fault)
    return [f"hook line: {path}: {fault}" for fault in faults]


def switch_fault() -> str | None:
    """The operator's switch, when it is there."""
    switch = guard_places.setting("agent-off")
    if not switch.exists():
        return None
    return f"switch: {switch} has switched the guard off since {stamp(switch.stat().st_mtime)}"


def git(clone: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    """One reading git call in the clone; nothing it asks takes a lock or writes the index."""
    return subprocess.run(["git", "--no-optional-locks", "-C", str(clone), *arguments],
                          capture_output=True, text=True, check=False)


def fell_behind_at(clone: Path) -> float | None:
    """When origin/develop, on this machine, first moved past what the clone holds: the oldest of the latest
    entries of its reflog that HEAD lacks. Not the newest move, or merges closer together than the grace would
    hide an update that has stopped. None when the reflog does not tell."""
    said = git(clone, "reflog", "show", "--date=unix", "--format=%H %gd", "origin/develop")
    since = None
    for line in said.stdout.splitlines() if said.returncode == 0 else []:
        commit, _, moved = line.partition(" ")
        if git(clone, "merge-base", "--is-ancestor", commit, "HEAD").returncode == 0:
            break
        since = float(moved.rpartition("@{")[2].rstrip("}"))
    return since


def clone_fault(home: Path) -> str | None:
    """The deployed clone's guard code, when it is not what origin/develop holds and that is no mere lag."""
    deployed = home / DEPLOYED
    if not deployed.is_dir():
        return f"hook line: {deployed} is missing"
    clone = deployed.resolve().parent
    differs = git(clone, "diff", "--quiet", "origin/develop", "--", *GUARD_PARTS).returncode
    if differs == 0:
        return None
    if differs != 1:
        return f"clone version: {clone} cannot be compared with origin/develop"
    head = git(clone, "rev-parse", "--short", "HEAD").stdout.strip()
    branch = git(clone, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    named = f"clone version: {clone} ({branch} {head})"
    own = git(clone, "status", "--porcelain", "--", *GUARD_PARTS)
    behind = git(clone, "merge-base", "--is-ancestor", "HEAD", "origin/develop").returncode == 0
    if own.returncode or own.stdout.strip() or not behind:
        return f"{named} differs from origin/develop"
    since = fell_behind_at(clone)
    if since is None:
        return f"{named} is behind origin/develop, and when it fell behind cannot be told"
    if time.time() - since <= BEHIND_GRACE_S:
        return None
    return f"{named} is behind origin/develop since {stamp(since)}"


def doctor_faults(folder: str, environment: dict[str, str]) -> list[str]:
    """What doctor.sh marks as a finding on this machine. It runs in `folder`, which is no repository."""
    try:
        said = subprocess.run([str(GUARD_ROOT / "scripts/doctor.sh")], capture_output=True, text=True, cwd=folder,
                              env=environment, timeout=DOCTOR_TIMEOUT_S, check=False)
    except subprocess.TimeoutExpired:
        return [f"doctor: did not finish in {DOCTOR_TIMEOUT_S} s"]
    lines = COLOUR.sub("", said.stdout + said.stderr).splitlines()
    found = [f"doctor: {line.split('✗', 1)[1].strip()}" for line in lines if "✗" in line]
    if said.returncode and not found:
        return [f"doctor: ended {said.returncode} with no finding it names"]
    return found


def stamp(moment: float) -> str:
    return datetime.fromtimestamp(moment).strftime("%Y-%m-%d %H:%M")


def remembered(cut: bool) -> dict[str, str]:
    """Keep when the guard was last seen standing, and since when it has been seen cut. Returns both."""
    root = guard_places.platform_root()
    state = Path.home() / ".local/state/guard-dispatcher" if root is None else root / "state/guard"
    kept_at = state / "guard-alive.json"
    try:
        kept = json.loads(kept_at.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        kept = {}
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    if cut:
        kept.setdefault("cut_since", now)
    else:
        kept = {"stood_at": now}
    state.mkdir(parents=True, exist_ok=True)
    kept_at.write_text(json.dumps(kept), encoding="utf-8")
    return kept


def main(arguments: list[str]) -> int:
    argparse.ArgumentParser(prog="guard-alive.sh", description=__doc__.split("\n\n")[0]).parse_args(arguments)
    home = Path.home()
    settings = settings_files(home)
    switched = switch_fault()
    faults = [] if settings else [f"hook line: no Claude Code settings under {home}"]
    with tempfile.TemporaryDirectory() as folder:
        for path in settings:
            faults += hook_faults(path, folder, switched is not None)
        faults += [fault for fault in (switched, clone_fault(home)) if fault]
        told = [str(path) for path in settings if any(str(path) in fault for fault in faults)]
        environment = {name: value for name, value in os.environ.items() if name not in SESSION_VARIABLES}
        faults += [fault for fault in doctor_faults(folder, environment) if not any(path in fault for path in told)]
    kept = remembered(bool(faults))
    if not faults:
        print(f"guard-alive: standing ({len(settings)} config folders refuse the probe, no switch, "
              f"the clone follows origin/develop, doctor finds nothing)")
        return 0
    stood = kept.get("stood_at", "never, by this check")
    line = f"guard-alive: CUT since {kept['cut_since']} (last seen standing: {stood}): {' | '.join(faults)}"
    print(" ".join(line.split()))
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
