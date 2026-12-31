#!/usr/bin/env python3
"""The GitHub repository an origin address names, for the sources of the deep audit that ask GitHub.

Called by anon-audit-deep.sh with the fetch address of `origin` on standard input (not as an argument:
an address can carry a token). Prints `<owner>/<repository>`, or nothing when the address names no
GitHub repository.

Which hosts are GitHub's is _common/github_host.py's to say. A host it cannot tell of is taken as GitHub
here: a repository asked for without need fails loudly when GitHub does not hold it, one passed over is
called clean.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "_common"))
import github_host  # noqa: E402
import remote_address  # noqa: E402


def main() -> int:
    address = remote_address.read(sys.stdin.read().strip())
    if address is not None and address.owner and address.repository \
            and github_host.on_github(address.scheme, address.host, user=address.user) is not False:
        print(f"{address.owner}/{address.repository}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
