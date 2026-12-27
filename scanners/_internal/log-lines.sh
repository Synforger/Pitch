# shellcheck shell=bash
# The log lines of the scanners and of the machine's setup. Sourced by scanners/words/anon-audit-deep.sh,
# scanners/words/anon-sync-truth.sh and scripts/bootstrap-machine.sh.
#
# A line opens with its level and a colon (`fail: branch names: 1 hit(s) = ...`): what reads the weekly audit's log
# finds the findings by that opening, so it carries no colour and no brackets. The lines go to standard error.

log_info() { printf 'info: %s\n' "$*" >&2; }
log_ok()   { printf 'ok: %s\n' "$*" >&2; }
log_warn() { printf 'warn: %s\n' "$*" >&2; }
log_fail() { printf 'fail: %s\n' "$*" >&2; }
