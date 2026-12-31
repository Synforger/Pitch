#!/usr/bin/env python3
"""The GitHub repository an origin address names, for the sources of the deep audit that ask GitHub.

Called by anon-audit-deep.sh with the fetch address of `origin` on standard input (not as an argument:
an address can carry a token). Prints `<owner>/<repository>`, or nothing when the address names no
GitHub repository.

An address names one when it is

    https, http   on github.com or www.github.com
    ssh           (`ssh://`, `user@host:path`) on github.com, on `github-<alias>`, or on a host that
                  `ssh -G <host>` resolves to github.com or ssh.github.com

A host that ssh cannot be asked about (no ssh, or it fails) is taken as GitHub: a repository asked for
without need fails loudly when GitHub does not hold it, one passed over is called clean. So is an alias
`ssh -G` does not know where git is set to connect by an ssh command of its own (`core.sshCommand`), which
may read other settings (`ssh -F FILE`).
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "_common"))
import remote_address  # noqa: E402

WEB_SCHEMES = ("https", "http")
WEB_HOSTS = (remote_address.GITHUB_HOST, "www.github.com")
SSH_SCHEMES = ("ssh", "scp")
SSH_HOSTNAMES = (remote_address.GITHUB_HOST, "ssh.github.com")
SSH_ANSWER_TIMEOUT_S = 10


def ssh_hostname(host: str) -> str | None:
    """The machine ssh connects to for `host`, lower-cased, or None when ssh does not say."""
    try:
        asked = subprocess.run(["ssh", "-G", "--", host], stdin=subprocess.DEVNULL, capture_output=True,
                               text=True, errors="replace", timeout=SSH_ANSWER_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if asked.returncode != 0:
        return None
    for line in asked.stdout.splitlines():
        key, _, value = line.partition(" ")
        if key == "hostname":
            return value.strip().lower()
    return None


def has_own_ssh_command() -> bool:
    """Whether git connects from here by an ssh command that is set for it."""
    if os.environ.get("GIT_SSH_COMMAND") or os.environ.get("GIT_SSH"):
        return True
    asked = subprocess.run(["git", "config", "--get", "core.sshCommand"], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, errors="replace")
    return bool(asked.stdout.strip())


def is_github(address: remote_address.RemoteAddress) -> bool:
    host = address.host.lower()
    if address.scheme in WEB_SCHEMES:
        return host in WEB_HOSTS
    if address.scheme not in SSH_SCHEMES or not host:
        return False
    if host == remote_address.GITHUB_HOST or remote_address.GITHUB_ALIAS_HOST.fullmatch(host):
        return True
    # As written: the Host entries of an ssh configuration tell upper case from lower.
    hostname = ssh_hostname(address.host)
    if hostname is None or hostname in SSH_HOSTNAMES:
        return True
    # A name with no dot that ssh leaves as it is names no machine out there: it is an alias of other settings.
    return hostname == host and "." not in host and has_own_ssh_command()


def main() -> int:
    address = remote_address.read(sys.stdin.read().strip())
    if address is not None and address.owner and address.repository and is_github(address):
        print(f"{address.owner}/{address.repository}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
