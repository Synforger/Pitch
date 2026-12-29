#!/usr/bin/env python3
"""Feed PreToolUse inputs to one copy of area-guard.py under a fixed trial session id, and print each verdict.

Run by `scripts/hook-verdicts.sh`, by a reviewer who wants the verdict of a tree of the guard on a list
of commands, without installing it. One line per command: the verdict, the time it took, the kind of
its reason (never the reason, which may name an area) and the command. Nothing is written.

usage: hook-verdicts.sh <tree of the guard> <cwd> <file of commands, one per line>
"""
import ast
import json
import os
import subprocess
import sys
import time
from pathlib import Path

#: A trial session id of this run: a fixed one keeps the marks of every earlier run, so its verdicts become those of a
#: session that has read every area.
TRIAL_SESSION = f"hook-verdicts-{os.getpid()}"
TIMEOUT_SECONDS = 120
HOOK_PARTS = ("agent-hooks", "claude-code", "area-guard.py")

# The words that tell one kind of reason from another, taken from the sentences area-guard.py builds
# its refusals from: a module constant by name, or a string the refusal is made of by its first words.
KIND_CONSTANTS = {"records": "TRANSCRIPT_WHY", "settings": "SETTINGS_WHY"}
KIND_SENTENCES = {"records": "a conversation record holds", "area": "this session reads only inside"}
# The first kind a reason fits is its kind: a refusal for an area may carry the note of a record.
KIND_ORDER = ("records", "area", "settings")


def hook_of(tree: str) -> Path:
    """The area-guard.py of the guard's tree."""
    return Path(tree).joinpath(*HOOK_PARTS)


def reason_words(hook: Path) -> dict[str, list[str]]:
    """The words of each kind of reason, found in the hook's source; the program stops when one is missing,
    so that a changed sentence cannot leave every reason without a kind."""
    # A version from before the guard had a file of its own holds all of it in the hook file.
    beside = hook.with_name("area_guard.py")
    hook = beside if beside.is_file() else hook
    syntax = ast.parse(hook.read_text(encoding="utf-8"))
    strings = [node.value for node in ast.walk(syntax) if isinstance(node, ast.Constant) and isinstance(node.value, str)]
    constants = {target.id: node.value.value
                 for node in syntax.body if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
                 and isinstance(node.value.value, str)
                 for target in node.targets if isinstance(target, ast.Name)}
    words: dict[str, list[str]] = {kind: [] for kind in KIND_ORDER}
    for kind, name in KIND_CONSTANTS.items():
        if name not in constants:
            sys.exit(f"hook-verdicts: {hook} has no constant {name}, which tells a reason of kind '{kind}'")
        words[kind].append(constants[name])
    for kind, sentence in KIND_SENTENCES.items():
        if not any(sentence in text for text in strings):
            sys.exit(f"hook-verdicts: {hook} has no string with '{sentence}', which tells a reason of kind '{kind}'")
        words[kind].append(sentence)
    return words


def kind_of(reason: str, words: dict[str, list[str]]) -> str:
    """The kind of a reason ('' when it fits none), by the words reason_words found."""
    return next((kind for kind in KIND_ORDER if any(word in reason for word in words[kind])), "")


def verdict_of(hook: Path, cwd: str, tool: str, tool_input: dict, *, session: str = TRIAL_SESSION,
               environment: dict[str, str] | None = None) -> tuple[str, str, float]:
    """(verdict, reason, seconds) of the hook on one tool call. A trial session id stands in for the
    caller's, so that the trial leaves no mark in the state of a real session; a caller that wants
    its trial kept apart from the trial of another run names its own. The hook runs in `environment`,
    else in this process's but for the tab's id."""
    if environment is None:
        environment = {name: value for name, value in os.environ.items() if name != "PWA_SID"}
    event = {"session_id": session, "tool_name": tool, "tool_input": tool_input,
             "cwd": cwd, "hook_event_name": "PreToolUse", "transcript_path": None}
    started = time.time()
    done = subprocess.run([sys.executable, str(hook)], input=json.dumps(event), capture_output=True, text=True,
                          env=environment, timeout=TIMEOUT_SECONDS)
    seconds = time.time() - started
    text = (done.stdout + done.stderr).strip()
    if not text:
        # A hook that was killed or failed without a word gave no answer: it is not a pass.
        return ("pass" if done.returncode == 0 else f"exit {done.returncode}"), "", seconds
    try:
        specific = json.loads(done.stdout).get("hookSpecificOutput", {})
    except ValueError:
        return f"exit {done.returncode}", text, seconds
    return specific.get("permissionDecision", "said"), specific.get("permissionDecisionReason", ""), seconds


def commands_of(listing: str) -> list[str]:
    """The commands of a file, one per line; a blank line and a line that starts with # are left out."""
    lines = Path(listing).read_text(encoding="utf-8").splitlines()
    return [line for line in lines if line.strip() and not line.startswith("#")]


def main(arguments: list[str]) -> int:
    if len(arguments) != 3:
        sys.exit(__doc__)
    tree, cwd, listing = arguments
    hook = hook_of(tree)
    words = reason_words(hook)
    for command in commands_of(listing):
        verdict, reason, seconds = verdict_of(hook, cwd, "Bash", {"command": command})
        # The reason may name areas: print only the kind of it.
        print(f"{verdict:5} {seconds:5.1f}s {kind_of(reason, words):8} {command}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
