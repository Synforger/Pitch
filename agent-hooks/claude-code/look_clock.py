"""How long each stage of a look took and how much it went through: one line of JSON for each look of a worker that
took long, kept beside the workers' log. after_worker.py keeps one clock for each look it makes and saves it;
hand_after.py tells it the stages and the counts. A line holds numbers, the names of the stages and an extension of
KNOWN_SUFFIXES: no path, command, file content, area or session."""

from __future__ import annotations

import contextlib
import json
import os
import resource
import time
from collections.abc import Iterable, Iterator
from pathlib import Path

#: A look is written down where it took longer than this. The variable sets it for the tests.
LINE_OVER_S = float(os.environ.get("GUARD_LOOK_CLOCK_S", "2"))
#: The file the lines go to, in the folder of the workers' log. One that has grown past LINES_BYTES is set aside as
#: `<name>.old`, in place of the one set aside before it. A line is under 0.5 KB and a day is taken to hold 2,000 slow
#: looks at most, so the two files hold a day at the least.
LINES_NAME = "looks.jsonl"
LINES_BYTES = 1 << 20
#: The stages of a look. A stage inside another takes its time from the outer one, so that no second is counted
#: twice; what is in none of them is `other`.
STAGES = ("walk", "git", "words", "keys", "copies", "told", "handed")
OTHER = "other"
#: The files of the walks and git (`found`), those the checks went through (`judged`), those taken over from earlier
#: looks (`carried`), the repositories with a commit at no remote whose files were all judged and how many those were,
#: and the files a key was found in.
COUNTS = ("found", "judged", "carried", "local_commit_repos", "local_commit_files", "key_files")
#: The extensions a line may name. Any other is `other`: an extension is a word of a file's name.
KNOWN_SUFFIXES = frozenset("""
    .bash .bats .bin .c .cjs .cpp .css .csv .db .docx .dylib .gif .go .gz .h .h5 .html .ipynb .java .jpeg .jpg .js
    .json .jsonl .jsx .lock .log .md .mjs .mov .mp4 .npy .npz .onnx .parquet .pdf .pkl .plist .png .pptx .pt .py
    .pyc .rs .sh .so .sql .sqlite .sqlite3 .swift .tar .toml .ts .tsv .tsx .txt .wav .webp .xlsx .xml .yaml .yml
    .zip
""".split())


class LookClock:
    """The clock of one look, started as it is made."""

    def __init__(self, kind: str, put_ns: int | None) -> None:
        """`kind` is `look` for the look at one sheet and `ahead` for the checks run for several before their looks;
        `put_ns` is when the sheet was put, or None where that is not known."""
        self._kind, self._put_ns = kind, put_ns
        self._began, self._used = time.perf_counter(), _cpu_s()
        self._spent = dict.fromkeys(STAGES, 0.0)
        self._counts = dict.fromkeys(COUNTS, 0)
        self._judged: set[Path] = set()
        self._open: list[str] = []
        self._since = self._began

    @contextlib.contextmanager
    def stage(self, name: str) -> Iterator[None]:
        """Count what runs inside as the stage `name`, one of STAGES."""
        self._charge()
        self._open.append(name)
        try:
            yield
        finally:
            self._charge()
            self._open.pop()

    def count(self, name: str, number: int) -> None:
        """Add `number` to the count `name`, one of COUNTS."""
        self._counts[name] += number

    def judged(self, files: Iterable[Path]) -> None:
        """Take the files the checks went through; the largest of them is named by its size and extension."""
        files = set(files)
        self._counts["judged"] += len(files - self._judged)
        self._judged |= files

    def save(self, folder: Path) -> None:
        """Add the line of the look to the file in `folder`, where it took longer than LINE_OVER_S. Nothing is said
        where it cannot be written: the clock must not break the look it times."""
        with contextlib.suppress(Exception):
            wall = time.perf_counter() - self._began
            if wall <= LINE_OVER_S:
                return
            path = folder / LINES_NAME
            with contextlib.suppress(OSError):
                if path.stat().st_size > LINES_BYTES:
                    path.replace(folder / f"{LINES_NAME}.old")
            with path.open("a", encoding="utf-8") as out:
                out.write(json.dumps(self._line(wall)) + "\n")

    def _line(self, wall: float) -> dict:
        spent = {**self._spent, OTHER: max(wall - sum(self._spent.values()), 0.0)}
        size, suffix = self._largest()
        return {"kind": self._kind, "put": None if self._put_ns is None else round(self._put_ns / 1e9, 3),
                "wall": round(wall, 3), "cpu": round(_cpu_s() - self._used, 3),
                **{name: round(seconds, 3) for name, seconds in spent.items()}, **self._counts,
                "largest_bytes": size, "largest_suffix": suffix, "longest": max(spent, key=spent.__getitem__)}

    def _charge(self) -> None:
        """Give the time since the last change of stage to the stage that was open."""
        now = time.perf_counter()
        if self._open:
            self._spent[self._open[-1]] += now - self._since
        self._since = now

    def _largest(self) -> tuple[int, str]:
        """(bytes, extension) of the largest judged file still there; (0, "none") where there is none."""
        size, suffix = 0, "none"
        for path in self._judged:
            with contextlib.suppress(OSError):
                if (held := path.stat().st_size) >= size:
                    size, ending = held, path.suffix.lower()
                    suffix = ending if ending in KNOWN_SUFFIXES else OTHER if ending else "none"
        return size, suffix


def _cpu_s() -> float:
    """The CPU seconds of this process and of the programs it has waited for."""
    return sum(used.ru_utime + used.ru_stime
               for used in (resource.getrusage(who) for who in (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN)))
