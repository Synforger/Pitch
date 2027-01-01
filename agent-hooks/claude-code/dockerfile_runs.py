"""The shell lines the RUN instructions of a Dockerfile run, for the entry guard (`area-guard.py`, bypass), which holds
them to what leaves the image being built (leaves_the_image).

The Dockerfile of a `docker build` (buildx's and podman's too) is the one `-f` names, else Dockerfile or Containerfile of
the context folder; where the call reads standard input, it is what the line feeds it (a heredoc, a here-string, `<`,
a `cat`, `echo` or `printf` piped into it).
Only the stages the build makes are read: the last, or the one `--target` names, and those it is made from.

A file that is not there or is larger than LARGEST_BYTES, a context that is an address, and a Dockerfile with an
`escape` directive give no line. Not read: the values of `ENV` and `ARG`, `ONBUILD`, what any other program piped into
the call writes, and a script of the context a RUN line runs.
"""

from __future__ import annotations

import json
import re
import shlex
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import NamedTuple

import container_commands

#: The names a build looks for in its context folder, in order, when no file is named.
DEFAULT_NAMES = ("Dockerfile", "Containerfile")
#: A Dockerfile larger than this (256 KiB) is not read.
LARGEST_BYTES = 256 * 1024
#: A directive that changes what continues a line.
ESCAPE_DIRECTIVE = re.compile(r"\A(?:#[^\n]*\n)*?#[ \t]*escape[ \t]*=", re.IGNORECASE)
HEREDOC = re.compile(r"""(?:^|(?<=\s))<<(-?)(["']?)([A-Za-z_]\w*)\2""")
#: What stands before a heredoc whose body a shell runs: nothing, or a shell and its options.
SHELL_FED = re.compile(r"(?:(?:\S*/)?(?:ba|da|z|k|a)?sh(?:\s+-\w+)*)?\s*")
RUN_FLAG = re.compile(r"--[\w-]+(?:=\S*)?\s+")
#: A stage that another takes files from.
FROM_REFERENCE = re.compile(r"(?:--from=|[=,]from=)([^\s,\"']+)")


class _Stage(NamedTuple):
    name: str               # what `AS` calls it, or ""
    needs: list[str]        # the stages (or images) it is made from and takes files from
    runs: list[str]         # the shell lines of its RUN instructions


def command_lines(words: Sequence[str], here: str, texts: Sequence[str], files: Sequence[str]) -> list[str]:
    """The shell lines the build `words` runs, made in the folder `here`; `texts` and `files` are what the line feeds its
    standard input. Empty for a call that is no build."""
    call = container_commands.build_call(words)
    if call is None:
        return []
    if call.dockerfile == "-" or (not call.dockerfile and call.context == "-"):
        sources = [*texts, *(_read(Path(here, name).expanduser()) for name in files)]
    elif is_address(call.context):
        sources = []
    elif call.dockerfile:
        sources = [_read(Path(here, call.dockerfile).expanduser())]
    else:
        sources = [_of_folder(Path(here, call.context).expanduser())]
    return [line for text in sources if text for line in _run_lines(text, call.target)]


def lines_of(folder: Path, dockerfile: str, target: str, inline: str = "") -> list[str]:
    """The shell lines a build of the context `folder` runs, by the Dockerfile `dockerfile` names in it (the default
    one when "") or the text `inline`."""
    text = inline or (_read(folder / dockerfile) if dockerfile else _of_folder(folder))
    return _run_lines(text, target) if text else []


def is_address(context: str) -> bool:
    """Whether a build's context is an address, whose files are not here to read."""
    return "://" in context or context.startswith("git@")


def _of_folder(folder: Path) -> str | None:
    """The Dockerfile a build finds in its context folder when none is named."""
    found = (_read(folder / name) for name in DEFAULT_NAMES)
    return next((text for text in found if text is not None), None)


def _read(path: Path) -> str | None:
    try:
        if not path.is_file() or path.stat().st_size > LARGEST_BYTES:
            return None
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _instructions(text: str) -> Iterator[tuple[str, str, list[str]]]:
    """(the instruction, what follows it, the bodies of its heredocs) for each instruction, its continued lines joined
    and the comment lines among them left out."""
    lines = text.splitlines()
    at = 0
    while at < len(lines):
        line = lines[at].strip()
        at += 1
        if not line or line.startswith("#"):
            continue
        while line.endswith("\\"):
            line = line[:-1]
            while at < len(lines) and lines[at].lstrip()[:1] in ("", "#"):
                at += 1
            if at < len(lines):
                line += lines[at].rstrip()
                at += 1
        keyword, rest = [*line.split(None, 1), "", ""][:2]
        keyword = keyword.upper()
        bodies: list[str] = []
        for dash, _, delimiter in HEREDOC.findall(rest) if keyword in ("RUN", "COPY", "ADD") else []:
            body: list[str] = []
            while at < len(lines) and (each := lines[at].lstrip("\t") if dash else lines[at]) != delimiter:
                body.append(each)
                at += 1
            at += 1
            bodies.append("\n".join(body))
        yield keyword, rest, bodies


def _run(rest: str, bodies: list[str]) -> list[str]:
    """The shell lines of one RUN instruction: its shell form, its exec form, or the heredocs a shell is fed."""
    while flag := RUN_FLAG.match(rest):
        rest = rest[flag.end():]
    if rest.startswith("["):
        try:
            return [shlex.join(str(word) for word in json.loads(rest))]
        except ValueError:
            pass
    found = HEREDOC.search(rest)
    if bodies and found and SHELL_FED.fullmatch(rest[:found.start()]):
        return bodies
    return [rest]


def _run_lines(text: str, target: str) -> list[str]:
    """The shell lines of the stages a build of `target` (the last stage when "") makes."""
    if ESCAPE_DIRECTIVE.match(text):
        return []
    stages: list[_Stage] = []
    for keyword, rest, bodies in _instructions(text):
        if keyword == "FROM":
            words = [word.lower() for word in rest.split() if not word.startswith("--")]
            name = words[2] if len(words) > 2 and words[1] == "as" else ""
            stages.append(_Stage(name, words[:1], []))
        elif stages and keyword in ("RUN", "COPY", "ADD"):
            stages[-1].needs.extend(found.lower() for found in FROM_REFERENCE.findall(rest))
            if keyword == "RUN":
                stages[-1].runs.extend(_run(rest, bodies))
    places = {str(at): at for at in range(len(stages))}
    places.update({stage.name: at for at, stage in enumerate(stages) if stage.name})
    last = places.get(target.lower()) if target else len(stages) - 1 if stages else None
    built = [] if last is None else [last]
    for at in built:
        built += [places[name] for name in stages[at].needs
                  if name in places and places[name] < at and places[name] not in built]
    return [line for at in sorted(built) for line in stages[at].runs]
