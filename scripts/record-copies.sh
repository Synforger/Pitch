#!/usr/bin/env bash
# Copies the folders of Claude Code's conversation records once a day and says which records are gone
# since the day before (scripts/_internal/record_copies.py). Meant for a resident patrol or a start-up
# check; ends red when someone removed a record.
exec python3 "$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_internal/record_copies.py" "$@"
