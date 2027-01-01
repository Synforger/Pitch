"""What a call runs, read: the code of its file, as the disk holds it and as the command line being judged
writes it (see calls.readings and calls.program_runs)."""

from __future__ import annotations

import dataclasses
import functools
import os
from pathlib import Path

import agent_tooling
import guard_places
from calls import arguments, line, program_runs, python_imports, readings, startup_files, texts
from calls.call import Call
from calls.languages import language_of
from calls.source import Source
from shell_commands import Word


def is_deployed(path: Path) -> bool:
    """Whether a file is the guard's own as its deployment placed it. area-guard.py, which asks git about the
    clone, puts its answer in place of this one; no file is where it is not asked."""
    return False


class CallReading:
    """The answer of `read`: each part is looked for when it is first asked."""

    def __init__(self, call: Call) -> None:
        self._call = call

    @functools.cached_property
    def file(self) -> Path | None:
        """The one file the code is read from, even where it holds no code (a file that is not there);
        None for no file, and for several fed."""
        return readings.file_named(self._call, line.current())

    @functools.cached_property
    def on_disk(self) -> Source | None:
        """The code as the disk alone holds it, what the command line writes and feeds left out; None when
        the disk holds no such code."""
        return self._source(self._on_disk_reading, written=False)

    @functools.cached_property
    def sources(self) -> tuple[Source, ...]:
        """The code of the file the call runs: the disk's reading, then the one with what the command
        line writes or feeds, where that reads otherwise. A shell script whose own place written out reads
        otherwise is read that way, and also as it stands where that is not sure to say all it does
        (arguments.with_own_place). None when the call runs no file of code."""
        return (*(source for source, own in self._forms if own is None or not own[1]),
                *(own[0] for _, own in self._forms if own is not None))

    @functools.cached_property
    def every_form(self) -> tuple[Source, ...]:
        """`sources` with every script as it stands as well, sure or not: what a judgement of what is sent reads, so
        that nothing written out of its own place can let a send by."""
        return (*(source for source, _ in self._forms), *(own[0] for _, own in self._forms if own is not None))

    @functools.cached_property
    def _forms(self) -> tuple[tuple[Source, tuple[Source, bool] | None], ...]:
        """Each reading of the file, with its shell script's own place written out where that reads otherwise."""
        written = readings.reading_of(self._call, line.current())
        reading = written if written != self._on_disk_reading else None
        found = [source for source in (self.on_disk, self._source(reading, written=True)) if source is not None]
        if not found:
            return ()
        named = self._runs_by_name()
        return tuple((source, _placed(source, named=named)) for source in found)

    @functools.cached_property
    def imports(self) -> python_imports.Imported:
        """What a Python call runs beside its own code: the local modules it imports and what its startup runs."""
        # most calls of a line start no Python: they are told before anything more is read for them
        if python_imports.invocation(self._call.words) is None \
                and not any(language_of(source.program) == "python" for source in self.sources):
            return python_imports.NOTHING
        judged = line.current()
        found = program_runs.run_of(list(self._call.words), self._call.cwd, judged)
        script = None if found is None or found[1] == program_runs.STDIN else self.file
        codes = [source.text for source in self.sources if language_of(source.program) == "python"]
        # `sources` leaves out what a heredoc or a pipe feeds a Python (the readers of code on the line take it).
        if judged is not None and found is not None and found[1] == program_runs.STDIN:
            codes += [fed for program, fed in judged.writes.fed if language_of(program) == "python"]
        return python_imports.of(self._call.words, self._call.cwd, script, tuple(codes),
                                 "" if judged is None else judged.command, self._call.environment)

    @functools.cached_property
    def imported(self) -> tuple[Source, ...]:
        """The files of `imports`, as code the call runs. A module an agent keeps among its tools, as that agent
        committed it, is left out: it holds the paths of the guard's own programs it calls. One of the template's
        tools is read."""
        return tuple(Source("python3", code, (), path, False, self._call.environment)
                     for path, code in self.imports.files
                     if not agent_tooling.is_committed_by_agent(path, code, guard_places.agents_folder()))

    @functools.cached_property
    def startup(self) -> tuple[Source, ...]:
        """The code a shell the call starts runs before its own: the file `BASH_ENV` or `ENV` names in the line
        being judged (startup_files), read as the file a shell is handed is. A file that is not there, `/dev/null` and
        an empty file hold no code: the shell runs none."""
        found = [source for name in startup_files.named_for(self._call) if name is not None
                 for source in read(Call(("source", name), self._call.cwd)).sources]
        return tuple(source for source in found if source.text.strip())

    @functools.cached_property
    def startup_unread(self) -> bool:
        """Whether a shell the call starts may run code that is not read: a name for `BASH_ENV` or `ENV` that the
        line does not spell out, or a file that is there and holds no text the guard reads (a binary, a file too large).
        A script with a NUL is read for a shell that is handed it; one that runs unasked is not let by on that reading."""
        for name in startup_files.named_for(self._call):
            if name is None:
                return True
            path = texts.resolved(name, self._call.cwd)
            if path.is_file() and (texts.disk_text(path) is None
                                   or not read(Call(("source", name), self._call.cwd)).sources):
                return True
        return False

    @functools.cached_property
    def _on_disk_reading(self) -> readings.Reading | None:
        return readings.reading_of(self._call, None)

    def _runs_by_name(self) -> bool:
        """Whether the call runs its file by the file's name, so that the script's `$0` is that file: not by
        `source`, and not fed on standard input."""
        found = program_runs.run_of(list(self._call.words), self._call.cwd, line.current())
        return found is not None and found[1] != program_runs.STDIN \
            and os.path.basename(self._call.words[0]) not in ("source", ".")

    def _source(self, reading: readings.Reading | None, *, written: bool) -> Source | None:
        if reading is None:
            return None
        program, text, arguments = reading
        return Source(program, text, arguments, self.file, written and self.file is not None,
                      self._call.environment)


def _placed(source: Source, *, named: bool) -> tuple[Source, bool] | None:
    """(a shell script with its own place and words written out, whether that reading says all the script as it
    stands does: arguments.with_own_place), where it reads otherwise; None where it does not. A script of an agent's
    tools, or of the template's, as its repository committed it, and one of the guard's own as its deployment placed it (is_deployed), are read
    as they are alone."""
    if language_of(source.program) != "shell" or source.file is None:
        return None
    text, sure = arguments.with_own_place(source.text, source.file, source.arguments, named=named)
    if text == source.text \
            or agent_tooling.is_committed_script(source.file, source.text, guard_places.agents_folder()) \
            or (not source.written_by_command and is_deployed(source.file)):
        return None
    return dataclasses.replace(source, text=text), sure


def read(call: Call) -> CallReading:
    """What the file `call` runs holds, as code; nothing when the call runs no file of code.

    A call of the hook answers the same call under the same judged line with the same object, so that each part is
    looked for once however many readers ask."""
    fed = tuple(program_runs.settled(name) for name in call.fed)
    call = call if fed == call.fed else dataclasses.replace(call, fed=fed)
    words = (*call.words, *call.fed, *(word for pair in call.environment for word in pair))
    return _answer(call, tuple(map(_said_beside_letters, words)), line.current())


def _said_beside_letters(word: str) -> tuple[object, ...] | None:
    """What a word of the reader of shell_commands says of itself beside its letters, which alone make two words equal
    as keys; None for a plain word."""
    return (word.expands, word.globs, word.found, word.bare) if isinstance(word, Word) else None


@functools.lru_cache(maxsize=None)
def _answer(call: Call, _said: tuple[object, ...], _judged: line.Line | None) -> CallReading:
    """The one object `read` answers with. `_said` and `_judged` are what the parts read beside the call."""
    return CallReading(call)
