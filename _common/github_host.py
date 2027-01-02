"""Whether the host of a git remote address is GitHub: yes, no, or it cannot be told.

Asked by the deep audit's GitHub sources (scanners/words/_internal/audit_repository.py), by the
private-document scan (scanners/corpus/corpus-scan.py) and by pre-push (git-hooks/_internal/pr_host.py).
Which way an address that cannot be told falls is for each caller: one that would call unread text clean, or
let a push skip a review, takes it as GitHub, one that would place a send by its repository does not. The trust of a repository's own hooks (git-hooks/_internal/hook_trust.py)
takes no answer from ssh and keeps a rule of its own.

GitHub is

    https, http   github.com, www.github.com
    ssh           (`ssh://`, `host:path`) on github.com, on `github-<alias>`, or on a host that
                  `ssh -G <user>@<host>` resolves to github.com or ssh.github.com

ssh is asked with the user of the address, as git connects: an entry may hold for one user alone (`Match user`).
A dot that closes a host's name is dropped. It cannot be told where ssh does not say (no ssh, or it fails), for a
user written with other characters than names have, which is not handed to ssh, and for an alias `ssh -G` does not know
(a name with no dot, or `github.com-<name>`) where git is set to connect by an ssh command of its own
(`core.sshCommand`, `GIT_SSH_COMMAND`), which may read other settings (`ssh -F FILE`).

A hook call loads this file, so what only a question needs is imported where it is asked.
"""

from __future__ import annotations

import functools
import os
import re

import judging_git
import remote_address

WEB_SCHEMES = ("https", "http")
WEB_HOSTS = (remote_address.GITHUB_HOST, "www.github.com")
SSH_SCHEMES = ("ssh", "scp", "git+ssh", "ssh+git")
SSH_HOSTNAMES = (remote_address.GITHUB_HOST, "ssh.github.com")
SSH_ANSWER_TIMEOUT_S = 10
# A user ssh is asked with. Its settings may write the name into a command of the shell (`Match exec "... %r"`).
USER_NAME = re.compile(r"[\w.+-]+", re.ASCII)
# The alias GitHub's help gives for one more key on the same host (`Host github.com-<name>`).
KEYED_ALIAS = re.compile(rf"{re.escape(remote_address.GITHUB_HOST)}-[a-z0-9_-]+")


@functools.lru_cache(maxsize=None)
def ssh_hostname(host: str, user: str = "") -> str | None:
    """The machine ssh connects to for `user` at `host`, lower-cased, or None when ssh does not say."""
    if user and not USER_NAME.fullmatch(user):
        return None
    import subprocess
    try:
        asked = subprocess.run(["ssh", "-G", "--", f"{user}@{host}" if user else host], stdin=subprocess.DEVNULL, capture_output=True,
                               text=True, errors="replace", timeout=SSH_ANSWER_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if asked.returncode != 0:
        return None
    for line in asked.stdout.splitlines():
        key, _, value = line.partition(" ")
        if key == "hostname":
            return value.strip().lower().removesuffix(".")
    return None


@functools.lru_cache(maxsize=None)
def has_own_ssh_command(folder: str | None) -> bool:
    """Whether git connects from `folder` (the current one for None) by an ssh command that is set for it."""
    if os.environ.get("GIT_SSH_COMMAND") or os.environ.get("GIT_SSH"):
        return True
    import subprocess
    asked = judging_git.run(["config", "--get", "core.sshCommand"], cwd=folder, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, errors="replace")
    # ends 1 for a setting nobody made: a git that failed has not said there is none
    return asked.returncode not in (0, 1) or bool(asked.stdout.strip())


def on_github(scheme: str, host: str, folder: str | None = None, *, user: str = "") -> bool | None:
    """Whether an address of this scheme, user and host, used from `folder`, goes to GitHub; None when it cannot be
    told."""
    name = host.lower().removesuffix(".")
    if scheme in WEB_SCHEMES:
        return name in WEB_HOSTS
    if scheme not in SSH_SCHEMES or not name:
        return False
    if name == remote_address.GITHUB_HOST or remote_address.GITHUB_ALIAS_HOST.fullmatch(name):
        return True
    # As written: the Host entries of an ssh configuration tell upper case from lower.
    hostname = ssh_hostname(host, user)
    if hostname is None:
        return None
    if hostname in SSH_HOSTNAMES:
        return True
    # A name ssh leaves as it is, with no dot or written as KEYED_ALIAS, names no machine out there: it is an alias of
    # other settings.
    if hostname == name and ("." not in name or KEYED_ALIAS.fullmatch(name)) and has_own_ssh_command(folder):
        return None
    return False
