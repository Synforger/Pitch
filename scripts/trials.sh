#!/usr/bin/env bash
# One line for each check on trial: whether it stops or records only on this machine, and what its
# record holds. Exit 1 when one has recorded only for more than 3 days (_common/trials.py).
set -eu

exec python3 "$(cd -P "$(dirname "$0")/.." && pwd)/_common/trials.py" report
