"""Say whether the guard still stands on this machine. scripts/guard-alive.sh runs it.

For each Claude Code config folder, the hook command its settings register is handed a call the guard refuses on
every machine (a Write into the folder of the guard's marks: the hook is only asked, nothing is written), with the
`env` of those settings, and must refuse it in the guard's own words: a guard that broke refuses too, but says so.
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
#: How long a clone may be behind: its update runs every 10 minutes, and six rounds that took nothing are no lag.
BEHIND_GRACE_S = 3600
DOCTOR_TIMEOUT_S = 300
#: The parts of the clone that run as the guard.
GUARD_PARTS = ("agent-hooks", "git-hooks", "scanners", "_common")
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


def hook_commands(settings: dict) -> list[str]:
    """The commands of the guard's entry hook that run for every tool."""
    groups = (settings.get("hooks") or {}).get("PreToolUse") or []
    return [hook.get("command", "") for group in groups if group.get("matcher") in ("*", "", None)
            for hook in group.get("hooks", []) if guard_registration.ENTRY_HOOK in hook.get("command", "")]


def probe(command: str, environment: dict[str, str], folder: str) -> str | None:
    """Hand the probe call to one hook command. None when the guard refuses it, else what it did instead."""
    event = {"session_id": PROBE_SESSION, "hook_event_name": "PreToolUse", "transcript_path": None,
             "cwd": folder, "tool_name": "Write",
             "tool_input": {"file_path": str(guard_places.marks_folder() / PROBE_FILE), "content": ""}}
    try:
        said = subprocess.run(["/bin/sh", "-c", command], input=json.dumps(event), capture_output=True, text=True,
                              env=environment, cwd=folder, timeout=HOOK_TIMEOUT_S, check=False)
    except subprocess.TimeoutExpired:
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


def hook_faults(path: Path, folder: str, switched_off: bool) -> list[str]:
    """What is cut about the entry hook of one settings file."""
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
        commands, environment = hook_commands(settings), probe_environment(settings)
    except (OSError, ValueError, AttributeError, TypeError):
        return [f"hook line: {path} cannot be read"]
    if settings.get("disableAllHooks"):
        return [f"hook line: {path} sets disableAllHooks"]
    if not commands:
        return [f"hook line: {path} registers no guard hook for every tool"]
    answers = dict.fromkeys(probe(command, environment, folder) for command in commands)
    if None in answers or switched_off:     # one command that refuses is enough; the switch is told on its own
        return []
    return [f"hook line: {path}: {answer}" for answer in answers]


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
