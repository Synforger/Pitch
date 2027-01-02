"""The links a command line makes, as far as the line and the disk tell them. Where a name leads through a link the
line itself makes before it (`ln -s <target> zz && echo x >> zz`): the link is not on disk when the line is judged,
so the file system does not follow it there; area-guard.py tells LineLinks the links of each command it steps
through, and judges a name that goes through one as where it leads too, beside the name as written. And which
copies, moves and code of other languages put a link down (carried, code_makes_links)."""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Sequence

import path_forms

#: The most places one name is followed to (a link made twice may lead to either).
MOST_PLACES = 16
PWD = re.compile(r"\$\{PWD\}|\$PWD(?![A-Za-z0-9_])")

#: A call that makes a link, in the code of a language whose calls are not told apart (Python's are read from its
#: syntax), by the program that runs the code.
_NODE_LINKS = re.compile(r"\b(?:symlink|symlinkSync|linkSync)\b|\b(?:fs|promises)(?:\.promises)?\.link\b")
CODE_LINKS = {
    **dict.fromkeys(("node", "nodejs", "bun", "deno"), _NODE_LINKS),
    "perl": re.compile(r"""\bsymlink\b|(?<![\w$@%>-])link\s*\(?\s*['"$]"""),
    "ruby": re.compile(r"\bFile\.(?:sym)?link\b|\b(?:symlink|make_link|make_symlink|link_entry|cp_lr)\b"
                       r"|\bln(?:_s|_sf|_sr)?\b"),
    "php": re.compile(r"\b(?:symlink|link)\s*\("),
}
#: The options with which a copy puts a link it is handed down as a link, by program: (letters, long options), and
#: those with which it follows the link after all.
_KEEPS_LINKS = {"cp": ("PRrad", frozenset({"--no-dereference", "--archive", "--recursive"})),
                "gcp": ("PRrad", frozenset({"--no-dereference", "--archive", "--recursive"})),
                "rsync": ("la", frozenset({"--links", "--archive"}))}
_FOLLOWS_LINKS = {"cp": ("LH", frozenset({"--dereference"})), "gcp": ("LH", frozenset({"--dereference"})),
                  "rsync": ("L", frozenset({"--copy-links"}))}
#: The programs that always put a link down as the link it is.
_MOVES_LINKS = frozenset({"mv", "gmv", "ditto"})


def code_makes_links(program: str, code: str) -> bool:
    """Whether `code`, run by `program`, holds a call that makes a link (CODE_LINKS)."""
    found = CODE_LINKS.get(program.rstrip("0123456789."))
    return found is not None and found.search(code) is not None


def _holds(args: Sequence[str], options: tuple[str, frozenset[str]]) -> bool:
    letters, long_options = options
    return any(word in long_options
               or (re.fullmatch(r"-[A-Za-z]+", word) is not None and bool(set(letters) & set(word)))
               for word in args)


def carried(program: str, args: Sequence[str], stood: str) -> list[str]:
    """The links on disk that a copy or move run from `stood` hands on as links, as the absolute paths they lie at:
    what is put down leads where they lead."""
    if program not in _MOVES_LINKS and (program not in _KEEPS_LINKS or not _holds(args, _KEEPS_LINKS[program])
                                        or _holds(args, _FOLLOWS_LINKS[program])):
        return []
    words = [word for word in args if not word.startswith("-")]
    if not any(word.startswith(("-t", "--target-directory")) for word in args):
        words = words[:-1]
    # a name ending as a folder does (`zz/`) is the folder the link leads to, not the link
    placed = [os.path.join(stood, os.path.expanduser(word)) for word in words if not word.endswith("/")]
    return [path for path in placed if os.path.islink(path)]


def _key(path: str) -> str:
    """One spelling of the place `path`: its folder through the links on disk, in the case a file system that
    folds it would take."""
    return os.path.join(path_forms.real_path(os.path.dirname(path)), os.path.basename(path)).casefold()


class LineLinks:
    """The links a line has made so far: the place of each, and the paths it may lead to."""

    def __init__(self, made: Iterable[tuple[str, str]] = ()) -> None:
        self._targets: dict[str, list[str]] = {}
        self._made: list[tuple[str, str]] = []
        self._folders: set[str] = set()
        for place, target in made:
            self.add(place, target)

    def made(self) -> tuple[tuple[str, str], ...]:
        """The links made so far, for a reading of code the line hands on."""
        return tuple(self._made)

    def add_folder(self, path: str) -> None:
        """A folder the line makes at the absolute `path`."""
        self._folders.add(_key(path.rstrip("/")))

    def is_folder(self, path: str) -> bool:
        """Whether the absolute `path` is a folder, on disk or made by the line."""
        return os.path.isdir(path) or _key(path.rstrip("/")) in self._folders

    def add(self, place: str, target: str) -> None:
        """A link at the absolute `place` that leads to the absolute `target`."""
        place = place.rstrip("/")
        self._made.append((place, target))
        targets = self.led(target) or [target]
        for each in [place, *self.led(place, final=False)]:     # a link made through a link lies where that leads
            held = self._targets.setdefault(_key(each), [])
            held += [one for one in targets if one not in held]

    def quoted_in(self, code: str, stood: str) -> list[str]:
        """The links of the folder `stood` whose bare name `code` holds as a whole string. A name with nothing of a
        path to it is read as one only where it is there to find, and a link the line makes is not yet."""
        folder = path_forms.real_path(stood)
        names = [os.path.basename(place) for place, _ in self._made
                 if path_forms.real_path(os.path.dirname(place)) == folder]
        return [name for name in dict.fromkeys(names) if f"'{name}'" in code or f'"{name}"' in code]

    def led(self, path: str, *, final: bool = True) -> list[str]:
        """Where the absolute `path` leads through the links made, walked as the system walks it (`..` goes up
        from where a link led); none where it goes through none of them. Without `final`, a link that is the last
        name is not followed, as what is done to it is done to the link (`rm zz`), unless the path ends as a
        folder does (`zz/`)."""
        if not self._targets:
            return []
        parts = [part for part in path.split("/") if part not in ("", ".")]
        follow_last = final or path.endswith(("/", "/."))
        places, through = ["/"], False
        for at, part in enumerate(parts):
            if part == "..":
                places = [os.path.dirname(os.path.realpath(place)) for place in places]
                continue
            stepped: list[str] = []
            for place in places:
                here = os.path.join(place, part)
                targets = self._targets.get(_key(here)) if follow_last or at + 1 < len(parts) else None
                through = through or bool(targets)
                stepped += targets or [here]
            places = list(dict.fromkeys(stepped))[:MOST_PLACES]
        return places if through else []

    def led_name(self, name: str, stood: str, *, final: bool = True) -> list[str]:
        """`led`, of a name as a command writes it from the folder `stood`."""
        if not self._targets:
            return []
        name = os.path.expanduser(PWD.sub(lambda _: stood, name))
        return self.led(name if os.path.isabs(name) else os.path.join(stood, name), final=final)

    def calls(self, call: Sequence[str], stood: str) -> list[list[str]]:
        """`call`, a program and its words run from `stood`, and where a word leads through a link made, the call
        with each such word written as where it leads: once for each place a link made twice may lead to."""
        if not self._targets:
            return [list(call)]
        led: list[tuple[str, str, list[str]]] = []      # each word: what stands ahead of the name, the name, its places
        for word in call[1:]:
            head, equals, value = word.partition("=") if word.startswith("-") else ("", "", word)
            led.append((head + equals, value, self.led_name(value, stood) if value else []))
        return [list(call), *([*call[:1], *(ahead + (places[min(at, len(places) - 1)] if places else value)
                                           for ahead, value, places in led)]
                              for at in range(max((len(places) for _, _, places in led), default=0)))]
