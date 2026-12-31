"""The scheme, host, owner and repository a git remote address names.

Read by the trust of a repository's own hooks (git-hooks/_internal/hook_trust.py) and by the deep
audit's GitHub sources (scanners/words/_internal/audit_repository.py). Which hosts count, and which
names, is for each of them to say: this file takes an address apart, and holds the host names both know.

An address is a URL (`scheme://[user@]host[:port]/owner/repository`) or `[user@]host:owner/repository`.
One leading `/`, one closing `/` and one `.git` of the path are dropped.
"""

from __future__ import annotations

import re
from typing import NamedTuple

GITHUB_HOST = "github.com"
# The name of an ssh host entry for one more GitHub account.
GITHUB_ALIAS_HOST = re.compile(r"github-[a-z0-9_-]+")

_UNREADABLE_CHARACTERS = re.compile(r"[\s\\\x00-\x1f\x7f]")


class RemoteAddress(NamedTuple):
    scheme: str  # the lower-cased scheme of a URL, or "scp" for `host:path`
    host: str  # as written, without the user and the port
    owner: str
    repository: str


def read(url: str) -> RemoteAddress | None:
    """The parts of `url`, or None when it is not an address of one repository of one owner."""
    if not url or _UNREADABLE_CHARACTERS.search(url):
        return None
    if "://" in url:
        scheme, _, rest = url.partition("://")
        authority, _, path = rest.partition("/")
        host, has_port, port = authority.rpartition("@")[2].partition(":")
        if has_port and not port.isdigit():
            return None
        scheme = scheme.lower()
    else:
        authority, has_colon, path = url.partition(":")
        if not has_colon or "/" in authority:
            return None
        host = authority.rpartition("@")[2]
        scheme = "scp"
    segments = path.removeprefix("/").removesuffix("/").split("/")
    if len(segments) != 2:
        return None
    return RemoteAddress(scheme, host, segments[0], segments[1].removesuffix(".git"))
