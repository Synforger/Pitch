#!/usr/bin/env bash
# Counts the Bash lines of the last days' conversations that the send gate's head may be put ahead of
# (gated_words.catchable of the version counted), and the ssh, scp, sftp and rsync calls in them by how the machine's
# settings hold the other machine and by what feeds the call.
#
# A reviewer runs it on a change of the gate before it is merged, on each machine. The version is exported from git
# into a folder removed at the end; its reader of command lines, its table of destinations and its reader of records
# are the ones used (scripts/_internal/count_gated_lines.py). Nothing is run or sent. The screen holds numbers only,
# never a machine's name or a command; `--lines` writes the lines a person has to read to a file, which holds their
# commands and stays on the machine. In an agent's session the guard is asked first whether the session may write there
# (`area-guard.py may-write`).
#
# Usage: bash scripts/count-gated-lines.sh <version> [--days 10] [--records unmarked|<folder or file of records>...]
#          [--lines <file>] [--repo <repository>]
set -euo pipefail

exec python3 "$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_internal/count_gated_lines.py" "$@"
