"""The commands the services of a compose project run, for the entry guard (`area-guard.py`, bypass): the entrypoint and
command of each service a `docker compose up`, `run`, `create` or `start` starts (those it depends on too), read from the
project's files.

The files are those `-f` names, else those COMPOSE_FILE names (on the line or in `.env`), else the first of
DEFAULT_NAMES in the project folder or one above it, with the first of OVERRIDE_NAMES beside it. `extends` and `include`
are followed one file deep, to a file under the folder of the file that names it. `${X}` takes the value the line, `.env` or `--env-file` writes out, else the default the file gives.

A command that names a variable of the service's `environment` or `env_file` is read with its value. Where the call
builds the images, the Dockerfile each service's `build` names is read too (built).

A file that is not there, is larger than LARGEST_BYTES or is written in a form compose_yaml.py does not read gives no
service. Not read: what `healthcheck` and `post_start` of a service run, and the values `docker run -e` or `--env-file`
gives a container.
"""

from __future__ import annotations

import os
import re
import shlex
from collections.abc import Sequence
from pathlib import Path
from typing import Any, NamedTuple

import compose_yaml
import container_commands
import dockerfile_runs

#: The names compose looks for, in order, when no file is named, and those it lays over the one it finds.
DEFAULT_NAMES = ("compose.yaml", "compose.yml", "docker-compose.yml", "docker-compose.yaml")
OVERRIDE_NAMES = ("compose.override.yml", "compose.override.yaml",
                  "docker-compose.override.yml", "docker-compose.override.yaml")
#: A file larger than this (256 KiB) is not read.
LARGEST_BYTES = 256 * 1024
#: A variable whose value the line writes out.
WRITTEN_OUT = re.compile(r"""(?:^|(?<=[\s;&|(]))([A-Za-z_]\w*)=("[^"$`\\]*"|'[^']*'|[^\s;&|<>()"'$`\\]*)(?=$|[\s;&|)])""")
#: A line of an environment file.
SET_IN_FILE = re.compile(r"""\s*(?:export\s+)?([A-Za-z_]\w*)\s*=\s*(?:"([^"]*)"|'([^']*)'|(.*))""")
#: A variable as the shell inside a container reads it: `$X`, `${X}`.
INNER_VARIABLE = re.compile(r"\$\{?([A-Za-z_]\w*)\}?")
#: The compose subcommands after which an image a service builds may be built.
BUILDING = frozenset({"build", "create", "run", "up"})
#: `$$`, `${X}`, `${X:-word}` and its kin, `$X`.
VARIABLE = re.compile(r"\$(?:(\$)|\{([A-Za-z_]\w*)(?:(:?[-?+])([^{}]*))?\}|([A-Za-z_]\w*))")

#: A service as its files give it.
Service = dict[str, Any]


class _Read(NamedTuple):
    """What a compose call reads of its project."""

    call: container_commands.ComposeCall
    paths: list[Path]                   # its files
    services: dict[str, Service]
    variables: dict[str, str]           # what `${X}` in the files takes
    started: list[tuple[str, tuple[str, ...] | None, tuple[str, ...]]]      # as _started gives it


def _read_project(words: Sequence[str], here: str, line: str) -> _Read | None:
    """The project the compose call `words`, made in the folder `here` by the line `line`, works on; None for a call
    that starts and builds nothing, or whose files give no service."""
    call = container_commands.compose_call(words)
    if call is None:
        return None
    folder = Path(os.path.normpath(Path(here, call.project_directory).expanduser()))
    written = {found.group(1): found.group(2).strip("\"'") for found in WRITTEN_OUT.finditer(line)}
    named = written.get("COMPOSE_FILE") or _env_file(folder / ".env").get("COMPOSE_FILE")
    if call.files:
        paths = [Path(here, name).expanduser() for name in call.files if name != "-"]
    elif named:
        paths = [Path(here, name).expanduser() for name in named.split(os.pathsep) if name]
    else:
        paths = _default_files(folder)
    services = _project(paths)
    if not services:
        return None
    variables: dict[str, str] = {}
    beside = folder if call.project_directory else paths[0].parent
    for path in [Path(here, name).expanduser() for name in call.env_files] or [beside / ".env"]:
        variables.update(_env_file(path))
    variables.update(written)
    profiles = {*call.profiles, *filter(None, variables.get("COMPOSE_PROFILES", "").split(","))}
    return _Read(call, paths, services, variables, _started(call, services, profiles))


def command_lines(words: Sequence[str], here: str, line: str) -> list[str]:
    """The command of each service the call `words`, made in the folder `here` by the line `line`, starts, as a shell
    line; empty for a call that starts none."""
    read = _read_project(words, here, line)
    if read is None or read.call.subcommand == "build":
        return []
    lines: list[str] = []
    for name, entrypoint, command in read.started:
        service = read.services[name]
        if argv := _argv(service, entrypoint, command, read.variables):
            if inside := _environment(service, read.paths[0].parent, read.variables):
                argv = [INNER_VARIABLE.sub(lambda found: inside.get(found[1], found[0]), word) for word in argv]
            lines.append(shlex.join(argv))
    return lines


def built(words: Sequence[str], here: str, line: str) -> list[str]:
    """The shell lines the RUN instructions run where the call `words` builds the images of its services."""
    read = _read_project(words, here, line)
    if read is None or read.call.subcommand not in BUILDING:
        return []
    lines: list[str] = []
    for name, _, _ in read.started:
        build = read.services[name].get("build")
        if isinstance(build, str):
            build = {"context": build}
        if not isinstance(build, dict):
            continue
        context, dockerfile, target, inline = (_filled(str(build.get(key) or ""), read.variables)
                                               for key in ("context", "dockerfile", "target", "dockerfile_inline"))
        if dockerfile_runs.is_address(context):
            continue
        folder = Path(read.paths[0].parent, context or ".").expanduser()
        lines += dockerfile_runs.lines_of(folder, dockerfile, target, inline)
    return lines


def _environment(service: Service, folder: Path, variables: dict[str, str]) -> dict[str, str]:
    """What a container of the service finds in its environment, as its `env_file` and `environment` write it out."""
    found: dict[str, str] = {}
    files = service.get("env_file")
    for item in files if isinstance(files, list) else [files]:
        named = item.get("path") if isinstance(item, dict) else item
        if isinstance(named, str):
            found.update(_env_file(Path(folder, _filled(named, variables)).expanduser()))
    written = service.get("environment")
    pairs = written.items() if isinstance(written, dict) else \
        [str(each).partition("=")[::2] for each in written] if isinstance(written, list) else []
    found.update({str(name): _filled(str(value), variables) for name, value in pairs if value is not None})
    return found


def _read(path: Path) -> str | None:
    try:
        if not path.is_file() or path.stat().st_size > LARGEST_BYTES:
            return None
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _document(path: Path) -> dict[str, Any]:
    text = _read(path)
    if text is None:
        return {}
    try:
        return _mapping(compose_yaml.load(text))
    except compose_yaml.Unreadable:
        return {}


def _env_file(path: Path) -> dict[str, str]:
    """The variables an environment file writes out; a value that names another variable is left out."""
    found: dict[str, str] = {}
    for line in (_read(path) or "").splitlines():
        if match := SET_IN_FILE.match(line):
            value = next((group for group in match.groups()[1:3] if group is not None), None)
            if value is None:       # unquoted: a ` #` begins a comment
                value = match.group(4).partition(" #")[0].strip()
            if "$" not in value:
                found[match.group(1)] = value
    return found


def _default_files(folder: Path) -> list[Path]:
    for each in (folder, *folder.parents):
        for name in DEFAULT_NAMES:
            if (each / name).is_file():
                override = next((each / other for other in OVERRIDE_NAMES if (each / other).is_file()), None)
                return [each / name, *([override] if override else [])]
    return []


def _under(named: str, path: Path) -> Path | None:
    """The file `named` from the folder of `path`, when it lies under that folder."""
    folder = os.path.realpath(path.parent)
    found = os.path.realpath(os.path.join(folder, named))
    return Path(found) if found.startswith(folder + os.sep) else None


def _extended(service: Service, beside: dict[str, Any], path: Path) -> Service:
    """A service laid over the one it `extends`; a base that extends another is not read."""
    extends = service.get("extends")
    if isinstance(extends, str):
        extends = {"service": extends}
    if not isinstance(extends, dict):
        return service
    if named := extends.get("file"):
        other = _under(str(named), path)
        beside = _mapping(_document(other).get("services")) if other else {}
    base = _mapping(beside.get(str(extends.get("service"))))
    return service if "extends" in base else {**base, **service}


def _services(path: Path, *, included: bool = False) -> dict[str, Service]:
    """The services of one file and of the files it includes."""
    document = _document(path)
    found: dict[str, Service] = {}
    include = document.get("include")
    for item in include if isinstance(include, list) and not included else []:
        named = item.get("path") if isinstance(item, dict) else item
        for each in named if isinstance(named, list) else [named]:
            if isinstance(each, str) and (other := _under(each, path)):
                found.update(_services(other, included=True))
    own = _mapping(document.get("services"))
    for name, service in own.items():
        found[name] = _extended(_mapping(service), own, path)
    return found


def _needs(service: Service) -> list[str]:
    needed = service.get("depends_on")
    return [str(name) for name in needed] if isinstance(needed, (list, dict)) else []


def _project(paths: Sequence[Path]) -> dict[str, Service]:
    """The services of the files laid over one another."""
    services: dict[str, Service] = {}
    for path in paths:
        for name, service in _services(path).items():
            before = services.get(name, {})
            services[name] = {**before, **service, "depends_on": [*_needs(before), *_needs(service)]}
    return services


def _started(call: container_commands.ComposeCall, services: dict[str, Service],
             profiles: set[str]) -> list[tuple[str, tuple[str, ...] | None, tuple[str, ...]]]:
    """(the service, the entrypoint the call gives it, the command the call gives it) for each service the call starts."""
    given: tuple[str, ...] = ()
    one = ""
    if call.subcommand == "run":
        at = next((at for at, word in enumerate(call.operands) if word in services), None)
        if at is None:
            return []
        one, given = call.operands[at], call.operands[at + 1:]
        names = [one]
    else:
        names = [word for word in call.operands if word in services] or [
            name for name, service in services.items()
            if not service.get("profiles") or "*" in profiles or profiles & set(map(str, service["profiles"]))]
    if not call.no_dependencies:
        for name in names:
            names += [needed for needed in _needs(services[name]) if needed in services and needed not in names]
    return [(name, call.entrypoint if name == one else None, given if name == one else ()) for name in names]


def _filled(text: str, variables: dict[str, str]) -> str:
    """`text` with each variable whose value is known put in; one with neither a value nor a default stays."""
    def put(found: re.Match[str]) -> str:
        dollar, name, operator, word, bare = found.groups()
        if dollar:
            return "$"
        value = variables.get(name or bare)
        if operator in ("-", ":-"):
            return value if value is not None and (value or operator == "-") else word
        if value is None:
            return found.group()
        if operator in ("+", ":+"):
            return word if value or operator == "+" else ""
        return value

    return VARIABLE.sub(put, text)


def _words(value: Any, variables: dict[str, str]) -> list[str] | None:
    """The words of an `entrypoint` or a `command`, a string cut as compose cuts it; None where there is none."""
    if isinstance(value, list):
        return [_filled(str(word), variables) for word in value if word is not None]
    if not isinstance(value, str):
        return None
    text = _filled(value, variables)
    try:
        return shlex.split(text)
    except ValueError:
        return [text]


def _argv(service: Service, entrypoint: tuple[str, ...] | None, command: tuple[str, ...],
          variables: dict[str, str]) -> list[str]:
    """What a container of the service runs: the call's entrypoint and command where it gives them, else the file's."""
    first = list(entrypoint) if entrypoint is not None else _words(service.get("entrypoint"), variables)
    rest = list(command) or _words(service.get("command"), variables) or []
    if first is None:
        image = _filled(str(service.get("image") or ""), variables)
        return list(container_commands.with_image_program(image, rest))
    return [*first, *rest]
