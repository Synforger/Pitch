#!/usr/bin/env python3
"""Whether a push to an address goes where merges happen through pull requests, which is GitHub.

Run by dispatcher::merges_through_prs (dispatcher-common.sh) for pre-push's refusal of a direct push to main or
develop: `pr_host.py <push URL>` prints `no` when the address is known not to be on GitHub, and `yes` when it is
there or that cannot be told. Which hosts are GitHub's is _common/github_host.py's to say.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
import github_host  # noqa: E402
import remote_address  # noqa: E402


def merges_through_prs(url: str) -> bool:
    """Whether `url` is on GitHub, or may be; False for a folder of this machine and for another host."""
    if remote_address.is_folder_here(url):
        return False
    parts = remote_address.split(url)
    if parts is None:
        return True
    scheme, user, host, _ = parts
    return github_host.on_github(scheme, host, user=user) is not False


if __name__ == "__main__":
    print("yes" if merges_through_prs(sys.argv[1].strip()) else "no")
