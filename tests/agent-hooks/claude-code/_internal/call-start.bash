# shellcheck shell=bash
# The start of a call a test makes up, kept for the check after it (call_start.py). Sourced by the fixtures that hand
# that check an event.

# keep_start [session] [call id] [started at, epoch seconds] — keep that the call starts now, or at that time, unless
# the entry guard kept its start.
keep_start() {
    python3 "${GUARD_ROOT}/tests/agent-hooks/claude-code/_internal/call_start.py" \
        "${GUARD_ROOT}" "${1:-s1}" "${2:-toolu_1}" "${3:-}"
}
