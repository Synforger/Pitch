"""A module that is loaded when something of it is first used, for the files that are read before every
tool call: each call pays for what they load, and most use little of it.

`later` is for what a scan uses (corpus-scan.py): a module that cannot be loaded raises what an import
raises. `later_part` is for the entry guard and what it loads: a part that cannot be loaded raises
PartNotLoaded, which no check that goes on past a failure catches, so the call is not judged without it --
as none is where a part loaded at the start cannot be. `later_pattern` is the same for a regular expression.
"""

from __future__ import annotations

import importlib
import re
from types import ModuleType
from typing import Any


class later:
    """The module `name`, loaded at the first use of something of it."""

    def __init__(self, name: str) -> None:
        self.__dict__["_later_name"] = name

    def __getattr__(self, attribute: str) -> Any:
        value = getattr(self._later_load(), attribute)
        self.__dict__[attribute] = value    # the next use finds it here, at the cost of a plain attribute
        return value

    def _later_load(self) -> ModuleType:
        return importlib.import_module(self._later_name)


class PartNotLoaded(BaseException):
    """A part of the guard that is gone, half written or broken. Not an Exception (as fail_closed.Deadline
    is not): the judging ends here."""

    def __init__(self, name: str, error: Exception) -> None:
        line = f", line {error.lineno}" if isinstance(error, SyntaxError) else ""
        #: What fail_closed.py adds to the refusal.
        self.hint = f"{type(error).__name__} loading {name}{line}"
        super().__init__(self.hint)


class later_part(later):
    """A part of the entry guard, loaded at the first use of something of it."""

    def __getattr__(self, attribute: str) -> Any:
        if attribute.startswith("__"):
            raise AttributeError(attribute)     # looking a name over (`__wrapped__`) loads nothing
        try:
            return super().__getattr__(attribute)
        except AttributeError as error:     # a part of another version, met while the clone is being updated
            raise PartNotLoaded(self._later_name, error) from error

    def __setattr__(self, attribute: str, value: Any) -> None:
        """A stand-in set from outside is set on the module itself, where its own functions look it up."""
        setattr(self._later_load(), attribute, value)
        self.__dict__.pop(attribute, None)

    def _later_load(self) -> ModuleType:
        try:
            return super()._later_load()
        except Exception as error:
            raise PartNotLoaded(self._later_name, error) from error


class later_pattern:
    """A regular expression that is compiled when it is first applied, for one that costs much to compile and
    most calls never apply. Its methods and `pattern` are there; a function of `re` does not take it."""

    def __init__(self, pattern: str, flags: int = 0) -> None:
        self.pattern = pattern
        self._later_flags = flags

    def __getattr__(self, attribute: str) -> Any:
        if attribute.startswith("__"):
            raise AttributeError(attribute)
        value = getattr(re.compile(self.pattern, self._later_flags), attribute)
        self.__dict__[attribute] = value
        return value
