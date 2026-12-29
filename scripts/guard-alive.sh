#!/usr/bin/env bash
# Says whether the guard still stands on this machine, by asking the hook the settings register about a
# call it must refuse (scripts/_internal/guard_alive.py). Meant for a resident patrol or a start-up
# check; ends red with one line when it is cut.
exec python3 "$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_internal/guard_alive.py" "$@"
