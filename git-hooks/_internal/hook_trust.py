"""Whether a repository is one whose own `.githooks/<hook>` the dispatcher runs: the dispatcher's
`run_local_hook` (dispatcher-common.sh) calls it once per hook that a repository ships.

A repository hook runs with the operator's rights, so it runs only for a repository the machine
trusts. What the machine trusts comes from the machine's git settings, the guard's own settings and
the repository's remote, never from a file the repository's own tree carries:

- `guard.localHooks` is true (the repository's `.git/config`, or the machine's config, for example
  a `[includeIf "gitdir:..."]` file);
- a line of the guard's `hook-repos.txt` is the folder of the repository: that one alone, not a
  repository inside it or beside it;
- the fetch address of `origin` names a GitHub repository of an owner in the built-in list or in
  `guard.hookOwners` (comma-separated), and a branch of `origin` (`refs/remotes/origin/*`) carries
  the same hook. A branch fetched from someone else and checked out in such a repository, or a hook
  edited and not yet pushed, does not run until a branch of `origin` carries it.

A repository with no `origin`, or an address this file cannot read as `<GitHub host>/<owner>/<repo>`,
is not trusted. The host of an address is the part after its last `@` up to its port; it is
`github.com` or, for an ssh address (`ssh://` or `user@host:path`), `github-<alias>`, the name of an
ssh host entry on this machine. An https address is trusted only on `github.com`.

    hook_trust.py --local-hooks <true|false|unset> --repository <folder> --owners <list>
                  --url <fetch address> --hook-object <object id> --origin-objects <ids, one per line or comma-separated>

The caller gives the object id of the hook in the working tree and the ids the same path has on the
branches of `origin` (a branch without the path gives a line that is not an id).

Exit 0: trusted. Exit 1: the repository is not trusted. Exit 2: the repository's owner is trusted,
but no branch of `origin` carries this hook.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
import guard_places  # noqa: E402

BUILTIN_OWNERS = ("synforger",)
GITHUB_HOST = "github.com"

_ALIAS_HOST = re.compile(r"github-[a-z0-9_-]+")
_OWNER_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?")
_REPO_NAME = re.compile(r"[A-Za-z0-9._-]+")
_UNREADABLE_CHARACTERS = re.compile(r"[\s\\\x00-\x1f\x7f]")
_COMMENT = re.compile(r"(?:^|\s)#")
_OBJECT_ID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")

TRUSTED = 0
NOT_TRUSTED = 1
HOOK_NOT_ON_ORIGIN = 2


def github_owner(url: str) -> str | None:
    """The lower-cased owner of the GitHub repository `url` names, or None when it names none."""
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
    if not _is_github_host(host.lower(), scheme):
        return None
    return _owner_of_path(path)


def hook_owners(setting: str) -> set[str]:
    """The owners `guard.hookOwners` names: lower-cased, with the built-in ones, empty entries dropped."""
    named = (entry.strip().lower() for entry in re.split(r"[,\n]", setting))
    return {owner for owner in named if owner} | set(BUILTIN_OWNERS)


def is_listed(repository: str) -> bool:
    """Whether a line of `hook-repos.txt` is the folder of this repository. A line that cannot be read names none."""
    try:
        text = guard_places.setting("hook-repos.txt").read_text(encoding="utf-8", errors="surrogateescape")
    except OSError:
        return False
    return bool(repository) and any(_is_folder_of(line, repository) for line in text.splitlines())


def _is_folder_of(line: str, repository: str) -> bool:
    """Whether one line (`~` is the home folder, a `#` at its start or behind a blank starts a comment) is a full path
    to this folder on the disk. A path from the current folder names none: git runs a hook at the root of whatever
    repository it is in, so `.` would be every one."""
    folder = os.path.expanduser(_COMMENT.split(line, maxsplit=1)[0].strip())
    try:
        return os.path.isabs(folder) and os.path.samefile(folder, repository)
    except (OSError, ValueError):
        return False


def is_trusted(local_hooks: str, owners_setting: str, url: str) -> bool:
    """Whether the repository with this `guard.localHooks` value, owner list and fetch address is trusted."""
    if local_hooks == "true":
        return True
    owner = github_owner(url)
    return owner is not None and owner in hook_owners(owners_setting)


def origin_objects(listing: str) -> set[str]:
    """The object ids in the listing of the hook's path on the branches of `origin`, other lines dropped."""
    entries = (entry.strip().lower() for entry in re.split(r"[,\n]", listing))
    return {entry for entry in entries if _OBJECT_ID.fullmatch(entry)}


def hook_verdict(local_hooks: str, owners_setting: str, url: str, hook_object: str, listing: str) -> int:
    """Whether a repository's own hook runs: `TRUSTED`, `NOT_TRUSTED` or `HOOK_NOT_ON_ORIGIN`.

    `guard.localHooks` trusts the repository whatever its branches hold. A trusted owner trusts only
    a hook that a branch of `origin` carries, so a branch of someone else does not bring its own.
    """
    if not is_trusted(local_hooks, owners_setting, url):
        return NOT_TRUSTED
    if local_hooks == "true":
        return TRUSTED
    if hook_object.strip().lower() in origin_objects(listing):
        return TRUSTED
    return HOOK_NOT_ON_ORIGIN


def _is_github_host(host: str, scheme: str) -> bool:
    if host == GITHUB_HOST:
        return scheme in ("https", "ssh", "scp")
    return scheme in ("ssh", "scp") and _ALIAS_HOST.fullmatch(host) is not None


def _owner_of_path(path: str) -> str | None:
    segments = path.removeprefix("/").removesuffix("/").split("/")
    if len(segments) != 2:
        return None
    owner, repo = segments[0], segments[1].removesuffix(".git")
    if _OWNER_NAME.fullmatch(owner) is None or _REPO_NAME.fullmatch(repo) is None or repo in (".", ".."):
        return None
    return owner.lower()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--local-hooks", choices=("true", "false", "unset"), default="unset")
    parser.add_argument("--repository", default="")
    parser.add_argument("--owners", default="")
    parser.add_argument("--url", default="")
    parser.add_argument("--hook-object", default="")
    parser.add_argument("--origin-objects", default="")
    arguments = parser.parse_args()
    if is_listed(arguments.repository):
        return TRUSTED
    return hook_verdict(
        arguments.local_hooks, arguments.owners, arguments.url, arguments.hook_object, arguments.origin_objects
    )


if __name__ == "__main__":
    sys.exit(main())
