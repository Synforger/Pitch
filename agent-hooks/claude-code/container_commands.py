"""The command a `docker run` / `exec` call (podman and docker-compose too) runs inside a container, for the entry guard
(`area-guard.py`, bypass): the words that stand after the image, the container or the service.

Judgement of the words of one call: it reads no file and asks no one. Where the image stands is told from the program
table (programs/docker.toml: the options that take a value and the ones that take none), so a word that is the value
of an option (`-e GUARD_X=1`, `-v "$PWD":/w`, `-w /w`) is not taken for the image. An option the table does not know
leaves the place of the image unknown, and the whole call is given back as the words to read (`Inside.readable`).
"""

from __future__ import annotations

import os
import shlex
from collections.abc import Sequence
from typing import NamedTuple

from programs import registry


class Inside(NamedTuple):
    """What a call runs in a container: its words, program first, as the shell inside reads them."""

    words: tuple[str, ...]
    readable: bool      # False: an option the table does not know stands before the image, `words` are all the call's


def programs() -> frozenset[str]:
    """The programs that run a command in a container (`container = true` in the program table)."""
    return registry.names_with("runs_rest", container=True)


def _table(key: str) -> frozenset[str]:
    return registry.words_of("docker", "runs_rest", key)


def _skip_option(words: Sequence[str], at: int, valued: frozenset[str], flags: frozenset[str]) -> tuple[int, bool]:
    """(the place after the option at `at` and its value, whether the table knows it). A bundle of letters (`-itv x`)
    is read letter by letter; an option that takes a value takes what follows its `=`, the rest of its bundle, or the
    next word."""
    word = words[at]
    if word.startswith("--"):
        name, equals, _ = word.partition("=")
        if name in valued:
            return at + (1 if equals else 2), True
        return at + 1, name in flags
    letters = word[1:]
    for place, letter in enumerate(letters, 1):
        option = f"-{letter}"
        if option in valued:
            return at + (1 if letters[place:] else 2), True
        if option not in flags:
            return at + 1, False
    return at + 1, True


def _is_option(word: str) -> bool:
    return word.startswith("-") and word not in ("-", "--")


class _Subcommand(NamedTuple):
    """The subcommand of a call and what stands before it."""

    at: int                     # its place among the words
    known: bool                 # every option before it is one the table knows
    groups: frozenset[str]      # the words of `groups` before it


def _subcommand(words: Sequence[str]) -> _Subcommand | None:
    """The first word that is no option and no word of `groups` (`container`, `compose`), or None when there is none."""
    valued, flags = _table("global_options_with_value"), _table("global_flag_options")
    groups = _table("groups")
    known, at, passed = True, 1, []
    while at < len(words) and words[at] != "--":
        if _is_option(words[at]):
            at, understood = _skip_option(words, at, valued, flags)
            known = known and understood
        elif words[at] in groups:
            passed.append(words[at])
            at += 1
        else:
            return _Subcommand(at, known, frozenset(passed))
    return None


def _is_compose(words: Sequence[str], subcommand: _Subcommand) -> bool:
    return os.path.basename(words[0]) in registry.names_with("runs_rest", compose=True) \
        or bool(subcommand.groups & _table("compose_groups"))


def with_image_program(image: str, command: Sequence[str]) -> tuple[str, ...]:
    """The command a container of `image` runs when nothing names an entrypoint: where the last part of the image's name
    is a program (`alpine/git`, `bitnami/git:2`) and the command does not begin with a program of its own, the image's
    program stands first."""
    name = image.partition("@")[0].rsplit("/", 1)[-1].partition(":")[0]
    if not command or name not in _table("image_programs"):
        return tuple(command)
    first = os.path.basename(command[0])
    if "=" in command[0] or registry.row(first) is not None:
        return tuple(command)
    return (name, *command)


def inside(words: Sequence[str]) -> Inside | None:
    """What the call `words` (its program first) runs in a container, or None when it is no call that runs one. The
    program that an `--entrypoint` names stands first among the words, as it is what the container runs."""
    if not words or os.path.basename(words[0]) not in programs():
        return None
    subcommand = _subcommand(words)
    if subcommand is None or words[subcommand.at] not in _table("subcommands"):
        return None
    at, known = subcommand.at, subcommand.known
    takes_image = words[at] in _table("image_subcommands") and not _is_compose(words, subcommand)
    valued, flags = _table("options_with_value"), _table("flag_options")
    entrypoints = _table("entrypoint_options")
    entrypoint: list[str] = []
    entrypoint_given = False
    at += 1
    while at < len(words) and _is_option(words[at]):
        name, equals, value = words[at].partition("=")
        if name in entrypoints:
            value = value if equals else (words[at + 1] if at + 1 < len(words) else "")
            entrypoint = _split(value)
            entrypoint_given = True
        at, understood = _skip_option(words, at, valued, flags)
        known = known and understood
    if not known:
        return Inside(tuple(words[1:]), False)
    at += 1 if at < len(words) and words[at] == "--" else 0
    command = tuple(words[at + 1:])
    if takes_image and not entrypoint_given and at < len(words):
        command = with_image_program(words[at], command)
    return Inside((*entrypoint, *command), True)


def _split(text: str) -> list[str]:
    try:
        return shlex.split(text)
    except ValueError:
        return [text]
