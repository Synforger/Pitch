"""Which areas a work folder reaches, which named roles a session may see and ask, and which of a
session's marks a place it writes is not around.

The entry guard (`area-guard.py`) refuses a read outside what the session's work folder reaches and
names, in the refusal, the roles that could read it instead; the relay between sessions (`peers.py
--roles`) shows a session the roles it may address. A role is a line an area keeps in `roles.txt`
(`corpus-scan.py` `kept_roles`): the name the session working in a folder goes by among the sessions
that read inside that area. Nothing here touches a file: the callers read the settings.
"""

from __future__ import annotations

import fnmatch
from collections.abc import Callable, Iterable
from pathlib import Path

from path_forms import holds_as_written, holds_below, line_holds

EXEMPT = "_exempt"
NO_AREA = "_outside"

Areas = list[tuple[str, Path]]
Role = tuple[str, Path, str]


def holds_around(name: str, inner: str, areas: Areas) -> bool:
    """A root of `name` holds a root of `inner`, whatever `_outside` folder lies between them. For a
    caller that asks the negation (`not holds_around(...)`): there a narrower answer would let more through."""
    return any(n == name and m == inner and holds_below(r, i) for n, r in areas for m, i in areas)


def outer(name: str, inner: str, areas: Areas) -> bool:
    """A root of `name` holds a root of `inner` and no `_outside` folder cuts the two apart (the company
    around one of its clients, not around a client's folder the company has cut out of itself). The cut is
    the one `innermost` makes: an `_outside` folder that holds the inner root and is no shallower than the
    root of `name`."""
    return any(n == name and m == inner and holds_below(r, i) and not _cut_between(r, i, areas)
               for n, r in areas for m, i in areas)


def _cut_between(root: Path, inner_root: Path, areas: Areas) -> bool:
    """An `_outside` folder holds `inner_root` and lies no shallower than `root`, which holds it too."""
    return any(n == NO_AREA and len(r.parts) >= len(root.parts) and line_holds(n, r, inner_root) for n, r in areas)


def innermost(place: Path, areas: Areas) -> set[str]:
    """The areas a place lies in most closely: those whose root holding it is the deepest (a client
    inside the company: the client), `_exempt` and `_outside` left out, and no area whose root an
    `_outside` folder holding the place cuts it off from. Only the roots that hold this place count,
    so two areas that each hold a root of the other elsewhere still leave the place its owner."""
    holding = [(n, r) for n, r in areas if line_holds(n, r, place)]
    cut = max((len(r.parts) for n, r in holding if n == NO_AREA), default=0)
    depth: dict[str, int] = {}
    for name, root in holding:
        if name not in (EXEMPT, NO_AREA) and len(root.parts) > cut:
            depth[name] = max(depth.get(name, 0), len(root.parts))
    deepest = max(depth.values(), default=0)
    return {name for name, d in depth.items() if d == deepest}


def innermost_marks(marks: set[str], areas: Areas) -> set[str]:
    """The marks that no other of the marks lies inside: the client, of a client and its company.
    A removal asks this; a write asks innermost_marks_for_write."""
    return {m for m in marks if not any(holds_around(m, other, areas) for other in marks)}


def innermost_marks_for_write(marks: set[str], areas: Areas) -> set[str]:
    """The innermost marks as a write takes them, where innermost_marks would leave a client out and so
    open the other one. A mark is outside another when it holds a root of it and either is not held back
    or has the shallower of their shallowest roots (the company with a folder of its own inside a client
    is still the outer one; two that hold each other from one depth both stay innermost). A mark with one
    root inside another of its own is not outside itself."""
    return {m for m in marks if not any(_is_outside_for_write(m, other, areas) for other in marks)}


def _is_outside_for_write(name: str, inner: str, areas: Areas) -> bool:
    return holds_around(name, inner, areas) and (
        not holds_around(inner, name, areas) or _shallowest_depth(name, areas) < _shallowest_depth(inner, areas))


def _shallowest_depth(name: str, areas: Areas) -> int:
    return min(len(root.parts) for n, root in areas if n == name)


def wraps_for_write(name: str, inner: str, areas: Areas) -> bool:
    """`name` is around `inner` as a write takes it: its roots hold every root of `inner` that lies inside
    an area other than `inner`. One held root is not enough (`outer`): an area that holds only a folder
    made for `inner` somewhere inside the company is not around it. A root of `inner` in no other area
    (a project kept outside every boundary) does not count, and with none that counts nothing is around."""
    placed = [root for n, root in areas if n == inner and _lies_in_another(inner, root, areas)]
    return bool(placed) and all(
        any(n == name and holds_below(r, root) and not _cut_between(r, root, areas) for n, r in areas)
        for root in placed)


def _lies_in_another(name: str, root: Path, areas: Areas) -> bool:
    """A root of an area other than `name` holds `root`, with no `_outside` folder between them."""
    return any(n not in (name, EXEMPT, NO_AREA) and holds_below(r, root) and not _cut_between(r, root, areas)
               for n, r in areas)


def unmet_marks(place: Path, marks: set[str], areas: Areas) -> set[str]:
    """The innermost marks for which the areas `place` lies in most closely are not all that very area
    or one around it: a session that read two clients has one at least for either client's folder,
    and none for a folder of the company around both."""
    owners = innermost(place, areas)
    return {mark for mark in innermost_marks_for_write(marks, areas)
            if not all(owner == mark or wraps_for_write(owner, mark, areas) for owner in owners)}


def reach_from(home: Path, areas: Areas, named: Iterable[str]) -> set[str]:
    """The areas a session working in `home` may read inside: the areas holding the folder, the
    areas around them, and the names the folder's reads file gives (`named`). A name written as a
    glob (`client-*`) reaches every area it matches, so an area made later needs no line of its own.
    An area holds the folder only as its line spells it, as this widens what is read: a folder that
    differs in case, on a file system that tells the two apart, reaches nothing by it."""
    names = {n for n, _ in areas if n not in (EXEMPT, NO_AREA)}
    held = {n for n, r in areas if n in names and holds_as_written(r, home)}
    around = {n for n in names if any(outer(n, h, areas) for h in held)}
    words = set(named)
    globbed = {n for n in names if any(fnmatch.fnmatchcase(n, w) for w in words)}
    return held | around | words | globbed


def visible(roles: list[Role], seen: set[str], within: Callable[[str, str], bool],
            outward: Iterable[Role] = ()) -> list[Role]:
    """The roles a session that reads inside `seen` may see: those an area it reads inside, or an
    area around one of them, keeps, and the `outward` ones (marked to be shown outside their area)
    after them. `within(name, owner)` says an area lies within another."""
    shown = [role for role in roles if any(within(name, role[2]) for name in seen)]
    return shown + [role for role in outward if role not in shown]


def asked(roles: list[Role], wanted: set[str], reach_of: Callable[[Path], set[str]]) -> list[str]:
    """The names of the roles whose folder reaches every area in `wanted`, in the order kept."""
    names = []
    for name, folder, _ in roles:
        if wanted <= reach_of(folder) and name not in names:
            names.append(name)
    return names
