"""Run the main() of a module of the guard with a command run once in the middle of it, so that a test makes what
another check writes between two steps of this one, in that order, however busy the machine is.

Run by `meanwhile` of handed_fixture.bash: `meanwhile.py <code folder> <module> <function> <command>`. The command is
run when the module first comes back from <function>, a dotted name seen from the module. Standard input is the
module's: the command reads its own.
"""

from __future__ import annotations

import contextlib
import importlib
import subprocess
import sys
from typing import Any


def main(code: str, name: str, function: str, command: str) -> int:
    sys.path.insert(0, code)
    module = importlib.import_module(name)
    *owners, last = function.split(".")
    owner: Any = module
    for part in owners:
        owner = getattr(owner, part)
    real = getattr(owner, last)
    ran: list[bool] = []

    def interrupted(*args: Any, **kwargs: Any) -> Any:
        result = real(*args, **kwargs)
        if ran:
            return result
        ran.append(True)
        if function == "os.scandir":        # read now, or the listing would show what the command makes
            with result as entries:
                result = contextlib.nullcontext(list(entries))
        subprocess.run(["bash", "-ec", command], check=True, stdin=subprocess.DEVNULL)
        return result

    setattr(owner, last, interrupted)
    status = module.main()
    if not ran:
        sys.exit(f"meanwhile: {name} never came to {function}")
    return status


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
