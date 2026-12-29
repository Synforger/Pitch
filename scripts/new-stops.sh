#!/usr/bin/env bash
# Counts the tool calls a change of the guard would start to stop (or stop stopping), over the calls of the last days.
#
# A reviewer runs it on a pull request that tightens the guard: both versions are exported from git, each conversation
# record's tool calls are replayed in order through each version's area-guard.py (scripts/_internal/new_stops.py), and
# the pairs of verdicts of the calls a `--match` pattern picks are counted. No call is run, and no command or path is
# printed unless `--show` asks for the head of it. The verdicts of each conversation are kept as it ends, so a run that
# was stopped goes on where it was when started again, and `--partial` prints the count so far from another terminal.
#
# Usage: bash scripts/new-stops.sh <version before> <version after> --match <regex> [--match <regex> ...]
#          [--with <regex>] [--tool <glob> ...] [--days 14] [--records unmarked|<folder or file of records>...]
#          [--after-settings <folder>] [--count-only] [--partial] [--workers N] [--show] [--repo <repository>]
set -euo pipefail

exec python3 "$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_internal/new_stops.py" "$@"
