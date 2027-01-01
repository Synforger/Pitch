"""The scheme, user, host, owner and repository a git remote address names.

Read by the trust of a repository's own hooks (git-hooks/_internal/hook_trust.py), by the deep audit's
GitHub sources (scanners/words/_internal/audit_repository.py), by the private-document scan
(scanners/corpus/corpus-scan.py) and by pre-push (git-hooks/_internal/pr_host.py). Which hosts count, and which names, is not said here: this file takes
an address apart, and holds the host names its readers share.

An address is a URL (`scheme://[user@]host[:port]/owner/repository`) or `[user@]host:owner/repository`.
One leading `/`, one closing `/` and one `.git` of the path are dropped.
"""

from __future__ import annotations

import re
from collections import namedtuple

GITHUB_HOST = "github.com"
# The name of an ssh host entry for one more GitHub account.
GITHUB_ALIAS_HOST = re.compile(r"github-[a-z0-9_-]+")

_UNREADABLE_CHARACTERS = re.compile(r"[\s\\\x00-\x1f\x7f]")


# scheme: the lower-cased scheme of a URL, or "scp" for `host:path`. host: as written, without the user and
# the port. user: as written, without a password, "" where the address names none. A named tuple of `collections`, not of `typing`: every hook call loads this file.
RemoteAddress = namedtuple("RemoteAddress", "scheme host owner repository user")


def is_folder_here(url: str) -> bool:
    """Whether git reads `url` as a folder of this machine: a `file:` URL, or a path (no `://`, and no colon before
    the first slash)."""
    return url.startswith("file:") or "://" not in url and ":" not in url.split("/", 1)[0]


def split(url: str) -> tuple[str, str, str, str] | None:
    """(scheme, user, host, path) of `url`, or None when it is not written as an address of a host."""
    if not url or _UNREADABLE_CHARACTERS.search(url):
        return None
    if "://" in url:
        scheme, _, rest = url.partition("://")
        authority, _, path = rest.partition("/")
        user, _, place = authority.rpartition("@")
        host, has_port, port = place.partition(":")
        if has_port and not port.isdigit():
            return None
        scheme = scheme.lower()
    else:
        authority, has_colon, path = url.partition(":")
        if not has_colon or "/" in authority:
            return None
        user, _, host = authority.rpartition("@")
        scheme = "scp"
    return scheme, user.partition(":")[0], host, path


def read(url: str) -> RemoteAddress | None:
    """The parts of `url`, or None when it is not an address of one repository of one owner."""
    parts = split(url)
    if parts is None:
        return None
    scheme, user, host, path = parts
    segments = path.removeprefix("/").removesuffix("/").split("/")
    if len(segments) != 2:
        return None
    return RemoteAddress(scheme, host, segments[0], segments[1].removesuffix(".git"), user)
