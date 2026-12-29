"""Ends the command line a refused send stands in, so that nothing behind the send runs.

Called by send_gate.py as it refuses. A refusal of the hook runs nothing of a command. One at the gate comes in the
middle of it, and to the line it looks as a send that failed: `ssh h "test -d x" || ssh h "make x anew"` would go on to
its second half, and `until ssh h ...` would ask for ever.

What is ended is every process from the shell that was started with the line, which holds the ticket's path among its
words, down to the one that started the gate. Without such a shell nothing is ended: the gate took its place, and there is
nothing left of the line, or somebody else started the gate.
"""

from __future__ import annotations

import os
import signal
import subprocess


def line_processes(rows: list[tuple[int, int, str]], start: int, ticket: str) -> list[int]:
    """The processes of the line, from its shell down to `start`. `rows` are (process, its parent, its words)."""
    parents = {pid: (parent, words) for pid, parent, words in rows}
    chain: list[int] = []
    last = 0
    pid = start
    while pid > 1 and pid in parents and pid not in chain:
        chain.append(pid)
        parent, words = parents[pid]
        if ticket in words:
            last = len(chain)
        pid = parent
    return chain[:last][::-1]


def end(ticket: str) -> None:
    """End the line the gate that calls this stands in."""
    listed = subprocess.run(["/bin/ps", "-axww", "-o", "pid=,ppid=,command="], capture_output=True, text=True, errors="replace", check=False)
    rows = []
    for line in listed.stdout.splitlines():
        pid, parent, *words = line.split(None, 2)
        rows.append((int(pid), int(parent), words[0] if words else ""))
    for pid in line_processes(rows, os.getppid(), ticket):
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
