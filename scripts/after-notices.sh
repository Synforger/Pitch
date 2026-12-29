#!/usr/bin/env bash
# Counts the notices a version of the guard's after-call watch would give over the file writes of the last days.
#
# The companion of new-stops.sh, which counts only the verdicts given before a call. The Write, Edit, MultiEdit and
# NotebookEdit calls of the conversation records are written again, in order, into a disposable copy of the places
# the guard judges by (scripts/_internal/after_notices.py), each judged by the version's area-guard.py before and its
# handed.py after. Prints counts and times only: never a path, a word or a line of what was written. No file,
# setting or mark of the machine is changed.
#
# Usage: bash scripts/after-notices.sh <version> [--days 14] [--records unmarked|<folder or file of records>...]
#          [--after-settings <folder>] [--count-only] [--repo <repository>]
set -euo pipefail

exec python3 "$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_internal/after_notices.py" "$@"
