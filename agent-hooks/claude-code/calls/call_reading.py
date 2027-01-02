"""What a call runs, read: the code of its file, as the disk holds it and as the command line being judged
writes it (see calls.readings and calls.program_runs)."""

from __future__ import annotations

import dataclasses
import functools
import os
import re
from collections.abc import Sequence
from pathlib import Path

import agent_tooling
import code_options
import guard_places
from calls import arguments, line, program_runs, python_imports, readings, spelled_files, startup_files, texts
from calls.call import Call
from calls.function_calls import defined_names, moves_past_definitions, with_script_calls
from calls.languages import kind_row, language_of
from calls.source import Source
from shell_commands import Word
from later import later_pattern


#: The first line of a script that bash or a plain shell runs.
SHELL_LINE = later_pattern(r"#!\s*(?:\S*/env\s+(?:-S\s+)?)?(?:\S*/)?(bash|sh|dash)(?:\s|$)")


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
        that nothing written out of its own place can let a send by. Where a send runs from is read in
        `sent_forms`."""
        return (*(source for source, _ in self._forms), *(own[0] for _, own in self._forms if own is not None))

    @functools.cached_property
    def sent_forms(self) -> tuple[Source, ...]:
        """`every_form`, with the script as it stands read with the folder it takes from its own path written out
        where that is one value (arguments.with_own_folder_told): what send_places reads, so that a script sending
        from its own folder is judged there."""
        return (*(self._own_folder_told(source) for source, _ in self._forms),
                *(own[0] for _, own in self._forms if own is not None))

    @functools.cached_property
    def sending_forms(self) -> tuple[Source, ...]:
        """`every_form`, with the script as it stands read with its own path written out where that says all it
        sends (arguments.with_own_folder_told): what the destinations and content of its sends are read from."""
        return (*(self._own_folder_told(source, sends=True) for source, _ in self._forms),
                *(own[0] for _, own in self._forms if own is not None))

    @functools.cached_property
    def _forms(self) -> tuple[tuple[Source, tuple[Source, bool] | None], ...]:
        """Each reading of the file, with its shell script's own place written out where that reads otherwise."""
        written = readings.reading_of(self._call, line.current())
        reading = written if written != self._on_disk_reading else None
        found = [source for source in (self.on_disk, self._source(reading, written=True)) if source is not None]
        found += self._spelled_sources()
        if not found:
            return ()
        named = self._runs_by_name()
        # zsh sets no BASH_SOURCE: a script it runs is not at the place that word would be written out to
        named_so = any("BASH_SOURCE" in source.text for source in found)
        run = program_runs.run_of(list(self._call.words), self._call.cwd, line.current()) if named_so else None
        zsh = run is not None and readings._shell_of(self._call.words[0], run[1], found[0].text) == "zsh"
        return tuple((source, None if zsh and "BASH_SOURCE" in source.text else _placed(source, named=named))
                     for source in found)

    @functools.cached_property
    def option_code(self) -> tuple[Source, ...]:
        """The code an option hands the program (`-c`, `-e`), with the words after it, which the code is handed;
        none where no word is. A shell and a Python take one string, another program each one it is given."""
        words = list(self._call.words)
        tool = os.path.basename(words[0]) if words else ""
        kind = language_of(tool)
        found = code_options.code_words(tool, words[1:]) if kind else []
        if not found:
            return ()
        if kind in ("shell", "python"):
            found = found[:1]
        handed = words[found[-1].at + 2:]
        if kind == "shell":
            handed = handed[1:]         # the word `$0` takes
        return self._line_held(kind, ["\n".join(each.text for each in found)], handed)

    def stdin_code(self, own: Sequence[str] = ()) -> tuple[Source, ...]:
        """The code a program that is no shell reads on its standard input and is handed words with (`- <words>`):
        `own`, what the command's heredocs and here-string feed it, or, with none and no file fed, what the line
        feeds a program of that language (a pipe). A shell's, and a file that is fed, are in `sources`."""
        judged = line.current()
        run = program_runs.run_of(list(self._call.words), self._call.cwd, judged)
        if run is None or run[1] != program_runs.STDIN or run[0] == "shell":
            return ()
        kind, _, handed = run
        texts = list(own)
        if not texts and judged is not None and not self._call.fed:
            texts = [text for program, text in judged.writes.fed if language_of(program) == kind]
        return self._line_held(kind, texts, handed, fed=True)

    def _line_held(self, kind: str, texts: list[str], handed: list[str], *, fed: bool = False) -> tuple[Source, ...]:
        if not handed:
            return ()
        return tuple(Source(kind_row(kind)["read_as"], text, tuple(handed), None, True, self._call.environment, fed,
                            True) for text in texts)

    @functools.cached_property
    def handed_lines(self) -> tuple[str, ...]:
        """The command lines that run a file the call's Python takes from the words it is handed
        (code_writes.python.handed_runs), for a file of code, a `-c` string and what it is fed: each is read as a line
        typed where the call stands. None of one of the guard's own programs, which run the guard's scripts alone."""
        handed = [(source.text, list(source.arguments))
                  for source in (*self.sources, *self.option_code, *self.stdin_code())
                  if language_of(source.program) == "python"
                  and not (source.file is not None and not source.written_by_command and is_deployed(source.file))]
        if not any(given for _, given in handed):
            return ()
        import code_writes.python   # only a call that hands Python words

        return tuple(dict.fromkeys(found for code, given in handed
                                   for found in code_writes.python.handed_runs(code, given)))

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
                                 "" if judged is None else judged.command, self._call.environment,
                                 () if judged is None else judged.scripts)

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

    def _spelled_sources(self) -> list[Source]:
        """The code of each file the run file's name may stand for, where the line does not settle it
        (calls.spelled_files)."""
        judged = line.current()
        run = program_runs.run_of(list(self._call.words), self._call.cwd, judged)
        if run is None:
            return []
        kind, name, words = run
        if texts.line_holds(name, self._call.cwd, judged):     # what the line puts under that spelling is what runs
            return []
        return [Source(kind_row(kind)["read_as"], text, tuple(words), Path(path), False, self._call.environment)
                for path in spelled_files.fitting(name, kind, self._call.cwd)
                if (text := texts.text(path, self._call.cwd, judged)) is not None]

    def _runs_by_name(self) -> bool:
        """Whether the call runs its file by the file's name, so that the script's `$0` is that file: not by
        `source`, and not fed on standard input."""
        found = program_runs.run_of(list(self._call.words), self._call.cwd, line.current())
        return found is not None and found[1] != program_runs.STDIN \
            and os.path.basename(self._call.words[0]) not in ("source", ".")

    def _own_folder_told(self, source: Source, *, sends: bool = False) -> Source:
        """The script with its own folder told, where `bash` or `sh` runs it by the file's name and reads no other
        file ahead of it; as it is otherwise. With `sends`, as a reading of what it sends. Their `$0` is the file all
        through the script, which another shell's need not be (zsh names a function there)."""
        if language_of(source.program) != "shell" or source.file is None or not self._runs_by_name() \
                or self.startup or self.startup_unread:
            return source
        judged = line.current()
        _, name, _ = program_runs.run_of(list(self._call.words), self._call.cwd, judged)
        runner = os.path.basename(self._call.words[0])
        if runner not in ("bash", "sh", "dash"):
            found = SHELL_LINE.match(source.text) if "/" in self._call.words[0] else None
            if found is None:
                return source
            runner = found[1]
        command = "" if judged is None else judged.command
        if any(arguments.TAKES_OVER.search(text) or defined_names(text) & arguments.TAKES_FOLDER
               for text in (source.text, command)):
            return source
        if arguments.remaps(source.text, source.file, sends=sends, sourced=_sourced):
            return source
        # a script that is a link has two folders, the link's and its own; and `dirname` is whatever PATH finds
        if sends and os.path.islink(source.file) or "dirname" in source.text and (
                any(arguments.SETS_PATH.search(text) for text in (source.text, command))
                or any(given == "PATH" for given, _ in self._call.environment)):
            return source
        absolute = os.path.isabs(os.path.expanduser(name))
        # a relative folder is looked for along CDPATH first, wherever that is set
        spoken = (source.text, command, *(given for given, _ in self._call.environment))
        if not absolute and ("CDPATH" in os.environ or any("CDPATH" in text for text in spoken)):
            return source
        text = arguments.with_own_folder_told(source.text, source.file, absolute=absolute, bash=runner == "bash",
                                              stands=_stands, leads=_leads if sends else None)
        return source if text == source.text else dataclasses.replace(source, text=text)

    def _source(self, reading: readings.Reading | None, *, written: bool) -> Source | None:
        if reading is None:
            return None
        program, text, arguments = reading
        found = program_runs.run_of(list(self._call.words), self._call.cwd, line.current())
        return Source(program, text, arguments, self.file, written and self.file is not None,
                      self._call.environment, found is not None and found[1] == program_runs.STDIN)


def _sourced(path: Path) -> str | None:
    """The text of a file a script sources, where it defines nothing that takes a folder over; None otherwise, and
    where it is not read."""
    text = texts.disk_text(path) if path.is_file() else None
    if text is None or arguments.TAKES_OVER.search(text) or defined_names(text) & arguments.TAKES_FOLDER:
        return None
    return text


def _leads(path: str) -> bool:
    """Whether a `..` after a link leads nowhere else than the text says: `cd` takes the text, a program the disk."""
    return os.path.realpath(os.path.normpath(path)) == os.path.realpath(path)


def _stands(folder: str) -> bool:
    """Whether the folder is there to be gone to, and leads where the text says (_leads)."""
    return os.path.isdir(folder) and _leads(folder)


def _placed(source: Source, *, named: bool) -> tuple[Source, bool] | None:
    """(a shell script with its own place and words written out and the calls of its functions filled, whether that
    reading says all the script as it stands does: arguments.with_own_place), where it reads otherwise; None where it
    does not. A script of an agent's
    tools, or of the template's, as its repository committed it, and one of the guard's own as its deployment placed it (is_deployed), are read
    as they are alone."""
    if language_of(source.program) != "shell" or source.file is None:
        return None
    text, sure = arguments.with_own_place(source.text, source.file, source.arguments, named=named)
    if (run_named := arguments.with_run_names(text, source.text)) != text:
        text, sure = run_named, False       # read beside the script, never in its place
    text = with_script_calls(text, source.arguments)  # what a function of the script is handed is what it writes
    sure = sure and not moves_past_definitions(source.text)
    if text == source.text \
            or agent_tooling.is_committed_script(source.file, source.text, guard_places.agents_folder()) \
            or (not source.written_by_command and is_deployed(source.file)):
        return None
    return dataclasses.replace(source, text=text), sure


#: The types of the words that say nothing beside their letters.
PLAIN_TYPES = frozenset({str})


def read(call: Call) -> CallReading:
    """What the file `call` runs holds, as code; nothing when the call runs no file of code.

    A call of the hook answers the same call under the same judged line with the same object, so that each part is
    looked for once however many readers ask."""
    fed = tuple(program_runs.settled(name) for name in call.fed)
    call = call if fed == call.fed else dataclasses.replace(call, fed=fed)
    words = (*call.words, *call.fed, *(word for pair in call.environment for word in pair))
    said = () if PLAIN_TYPES.issuperset(map(type, words)) else tuple(map(_said_beside_letters, words))
    return _answer(call, said, line.current())


def _said_beside_letters(word: str) -> tuple[object, ...] | None:
    """What a word of the reader of shell_commands says of itself beside its letters, which alone make two words equal
    as keys; None for a plain word."""
    return (word.expands, word.globs, word.found, word.bare) if isinstance(word, Word) else None


@functools.lru_cache(maxsize=None)
def _answer(call: Call, _said: tuple[object, ...], _judged: line.Line | None) -> CallReading:
    """The one object `read` answers with. `_said` and `_judged` are what the parts read beside the call."""
    return CallReading(call)
