#!/usr/bin/env bash
# scripts/hand-over.sh <file or folder> <folder> — place what is to be handed to people in a folder a
# `copies` line of destinations.txt holds, after looking through all of it, however large it is. A check
# that runs before or after a call stops at its limits; this one does not. See _internal/hand_over.py.
set -euo pipefail

exec python3 "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/_internal/hand_over.py" "$@"
