"""Judges one Bash call as an installed hook does (fail_closed.py handed the guard) and prints the CPU seconds it took,
of the hook and of what it ran, then what it answered: `passed`, `refused` or `gated`. Called by judgement-time.bats.

usage: judgement_cpu.py <folder of the hooks> <cwd> <session> <command line>
"""
from __future__ import annotations

import json
import resource
import subprocess
import sys

#: A judgement still running after this is cut: its CPU is then told as that many seconds.
CUT_S = 60


def main(hooks: str, cwd: str, session: str, command: str) -> int:
    event = {"session_id": session, "hook_event_name": "PreToolUse", "tool_name": "Bash",
             "tool_input": {"command": command}, "cwd": cwd, "tool_use_id": "toolu_1"}
    try:
        done = subprocess.run([sys.executable, f"{hooks}/fail_closed.py", f"{hooks}/area-guard.py"],
                              input=json.dumps(event), text=True, capture_output=True, cwd=cwd, timeout=CUT_S)
    except subprocess.TimeoutExpired:
        print(f"{CUT_S:.2f} cut")
        return 0
    used = resource.getrusage(resource.RUSAGE_CHILDREN)
    if done.returncode:
        print(done.stderr, file=sys.stderr)
        return 1
    answered = "refused" if '"deny"' in done.stdout else "gated" if "updatedInput" in done.stdout else "passed"
    if answered == "refused":
        print(done.stdout, file=sys.stderr)
    print(f"{used.ru_utime + used.ru_stime:.2f} {answered}")
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
