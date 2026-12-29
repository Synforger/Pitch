"""What a file holds once a file tool's call of a record has written it.

Used by after_notices_replay.py. Nothing here reads a file, so a test calls it as it is.
"""
from __future__ import annotations

import json
import os

NOTEBOOK_TOOL = "NotebookEdit"
#: The argument of each tool that writes a file, naming the file.
PLACE_ARGUMENTS = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path", NOTEBOOK_TOOL: "notebook_path"}


def place_of(tool: str, arguments: dict, cwd: str) -> str | None:
    """The file a call writes, from the folder of the call; None for a call that names none."""
    place = arguments.get(PLACE_ARGUMENTS.get(tool, ""))
    return os.path.join(cwd, os.path.expanduser(place)) if isinstance(place, str) and place else None


def content_after(tool: str, arguments: dict, before: str | None, updated: str | None) -> str | None:
    """The file's content after the call, or None when the record does not tell: `before` is what the file held
    (None when not known), `updated` what the record says it held afterwards."""
    if tool == "Write":
        content = arguments.get("content")
        return content if isinstance(content, str) else None
    if tool == "Edit":
        return _edited(before, arguments)
    if tool == "MultiEdit":
        content = before
        edits = arguments.get("edits")
        for edit in edits if isinstance(edits, list) else [None]:
            content = _edited(content, edit) if isinstance(edit, dict) else None
            if content is None:
                return None
        return content
    return updated if updated is not None else _cells_edited(before, arguments)


def fragments_of(tool: str, arguments: dict) -> tuple[str, str] | None:
    """(what an edit takes out, what it puts in), the only text of the file a call tells by itself: of a MultiEdit,
    those of its edits joined by line breaks. None for another tool, or an edit that does not give both."""
    edits = arguments.get("edits") if tool == "MultiEdit" else [arguments] if tool == "Edit" else None
    if not isinstance(edits, list) or not edits:
        return None
    pairs = [(edit.get("old_string"), edit.get("new_string")) for edit in edits if isinstance(edit, dict)]
    if len(pairs) != len(edits) or not all(isinstance(text, str) for pair in pairs for text in pair):
        return None
    return "\n".join(old for old, _ in pairs), "\n".join(new for _, new in pairs)


def _edited(before: str | None, edit: dict) -> str | None:
    old, new = edit.get("old_string"), edit.get("new_string")
    if not isinstance(old, str) or not isinstance(new, str):
        return None
    if not old:
        # An edit of nothing makes a file.
        return new if not before else None
    if before is None or old not in before:
        return None
    return before.replace(old, new) if edit.get("replace_all") else before.replace(old, new, 1)


def _cells_edited(before: str | None, arguments: dict) -> str | None:
    """A notebook after one cell of it was replaced, put in or taken out."""
    try:
        notebook = json.loads(before or "")
        cells = notebook["cells"]
        mode = arguments.get("edit_mode") or "replace"
        wanted = arguments.get("cell_id")
        at = next((index for index, cell in enumerate(cells)
                   if wanted in (cell.get("id"), f"cell-{index}")), None)
        if mode == "insert":
            cells.insert(0 if at is None else at + 1,
                         {"cell_type": arguments.get("cell_type") or "code", "metadata": {},
                          "source": arguments["new_source"]})
        elif at is None:
            return None
        elif mode == "delete":
            del cells[at]
        else:
            cells[at]["source"] = arguments["new_source"]
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    return json.dumps(notebook, ensure_ascii=False, indent=1)
