"""A session's children, as the entry guard holds them (see `registry.py`, `rules.py`, `command.py`). `command` is
loaded at its first use: most calls ask nothing of it."""

from children import registry, rules
from later import later_part

command = later_part("children.command")      # only `child` and what a child is held to ask for it

__all__ = ["command", "registry", "rules"]
