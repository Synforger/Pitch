"""Which numbers of commits the key scanner is not shown. Called by secret_check.py; touches no file.

A token of Sourcegraph may be 40 hexadecimal digits and nothing else, so gitleaks reads every such number as one where
the word `sourcegraph` stands near (gitleaks.toml): in a list of plugins, the commit of the entry of that name. So
the value of a JSON field named for a commit is blanked, byte for byte: every line and every other byte stays where it
was.

Only one like that is blanked:
- the field's name is in quotes and ends in `commit`, with `sha`, `id` or `hash` behind it at most, or is `sha`, alone or
  as its last word (`source_sha`), and holds no word a key goes by (`token`, `key`, `secret`, `auth`, `pass`, `cred`);
- the value is a string of 40 small hexadecimal digits and nothing more, as git writes a commit;
- `,` or `}` comes after it, as after a field: a user and a password a command is handed in quotes of their own
  (`-u "auto-commit":"…"`) are written the same up to there."""

from __future__ import annotations

import re

_NAMED_FOR_A_KEY = rb"(?![\w-]{0,60}(?i:token|key|secret|auth|pass|cred))"
COMMIT = re.compile(rb'(?<=")' + _NAMED_FOR_A_KEY + rb'(?P<name>(?:[\w-]{0,40}[cC]ommit(?:[_-]?(?:[sS]ha|SHA|[iI]d|[hH]ash))?'
                    rb'|(?:[\w-]{0,40}[_-])?sha)'
                    rb'"[ \t]{0,8}:[ \t]{0,8}")[0-9a-f]{40}(?="\s{0,80}[,}])')


def blanked(data: bytes) -> bytes:
    """The data with each such number replaced by as many spaces."""
    if b"ommit" not in data and b'sha"' not in data:
        return data
    return COMMIT.sub(lambda found: found["name"] + b" " * 40, data)
