#!/usr/bin/env python3
"""Whether a push to an address goes where merges happen through pull requests, which is GitHub.

Run by dispatcher-common.sh: for pre-push's refusal of a direct push to main or develop
(dispatcher::merges_through_prs), and for whether an address that does not spell `github` is the organisation's
(dispatcher::is_synforger_url). `pr_host.py <URL> [<owner>]` prints `no` when the address is known not to be on a
GitHub, or, with an owner, is not under that owner; and `yes` when it is or that cannot be told. Which hosts are
github.com's is _common/github_host.py's to say. A host with a label that begins `github` counts too: it may be a
GitHub Enterprise one, which has pull requests of its own.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
import github_host  # noqa: E402
import remote_address  # noqa: E402


# A label of a host name that begins `github` (`github.example.com`, `code.github.example.com`).
GITHUB_LABEL = re.compile(r"(^|\.)github")


def merges_through_prs(url: str, owner: str | None = None) -> bool:
    """Whether `url` is on a GitHub, or may be, and under `owner` where one is given; False for a folder of this
    machine and for another host."""
    if remote_address.is_folder_here(url):
        return False
    parts = remote_address.split(url)
    if parts is None:
        return True
    scheme, user, host, path = parts
    if owner is not None and path.removeprefix("/").split("/")[0].lower() != owner.lower():
        return False
    if GITHUB_LABEL.search(host.lower()):
        return True
    return github_host.on_github(scheme, host, user=user) is not False


if __name__ == "__main__":
    print("yes" if merges_through_prs(sys.argv[1].strip(), *sys.argv[2:3]) else "no")
