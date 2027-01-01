"""What a call refused for a look still to be made had waited for (after_settle.py), kept so that the cause of a
refusal can be found afterwards. The refusal itself names no file and no folder.

One line of JSON for each refusal, in `<marks folder>/behind/refused/<day>.log`, readable by its owner alone; a day's
file goes KEPT_S after its last line.

    at          when the call was refused
    session     whose call was refused
    sheets      the looks it waited for:
      call        the id of the tool call the look is after
      by, own     the session of that call, and whether it is the refused one
      age_s       seconds since the sheet was put
      files       how many files earlier looks of that session have listed and left for a later one (a first look has
                  listed none yet); null where a record of them does not read
      folder      the first folder of what is left, else of what the look looks at
"""

from __future__ import annotations

import contextlib
import json
import os
import time
from pathlib import Path

import after_queue

FOLDER = after_queue.FOLDER / "refused"
KEPT_S = 7 * 24 * 3600.0


def keep(session: str, sheets: dict[str, dict]) -> None:
    """Keep the line of one refusal of `session`, which waited for `sheets` (by name, the first line of each). Raises
    nothing: what cannot be kept changes no refusal."""
    with contextlib.suppress(Exception):
        now = time.time()
        today = time.localtime(now)
        line = json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z", today), "session": session,
                           "sheets": [_waited(name, sheet, session, now) for name, sheet in sheets.items()]})
        FOLDER.mkdir(mode=0o700, parents=True, exist_ok=True)
        _remove_old(now)
        record = FOLDER / f"{time.strftime('%Y-%m-%d', today)}.log"
        with open(os.open(record, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf-8") as out:
            out.write(f"{line}\n")


def _remove_old(now: float) -> None:
    for record in FOLDER.iterdir():
        with contextlib.suppress(OSError):
            if record.stat().st_mtime < now - KEPT_S:
                record.unlink()


def _waited(name: str, sheet: dict, session: str, now: float) -> dict:
    by = sheet.get("session")
    files, folder = _left(by)
    return {"call": (sheet.get("event") or {}).get("tool_use_id"), "by": by, "own": by == session,
            "age_s": round(now - int(name.partition("-")[0]) / 1e9), "files": files,
            "folder": folder or _looked_at(sheet)}


def _left(session: str) -> tuple[int | None, str | None]:
    """(how many listed files the looks of the session have left, the first folder of what they left)."""
    import area_marks
    import hand_after   # loaded where they are used: the entry guard imports little
    import walk_rests
    put_off, rests = area_marks.unlooked_known(session, hand_after.CARRIED), walk_rests.load_known(session)
    if put_off is None or rests is None:
        return None, None
    files = [*map(str, put_off), *(path for rest in rests for path, _ in rest.files)]
    if rests:
        return len(files), rests[0].folder
    return len(files), os.path.dirname(files[0]) if files else None


def _looked_at(sheet: dict) -> str | None:
    """The folder of the first place the sheet's look looks at; where the call stood for a sheet with none."""
    hand = sheet.get("hand")
    if not hand:
        return (sheet.get("event") or {}).get("cwd")
    places = [*(place for place, _, _ in hand["places"]), *(folder for folder, _ in hand["broad"])]
    return next((place if Path(place).is_dir() else os.path.dirname(place) for place in places), None)
