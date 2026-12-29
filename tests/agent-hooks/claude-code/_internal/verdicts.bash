# shellcheck shell=bash
# What a test file asks of the hook's answer. Every file under tests/agent-hooks/claude-code takes it from
# here, by `load _internal/verdicts` or through a fixture file that loads it.

# Whether the hook refused the call. With a word, the refusal must say it too.
denied() { [ "${status}" -eq 0 ] && [[ "${output}" == *'"permissionDecision": "deny"'* && "${output}" == *"${1:-}"* ]]; }

# Whether the hook let the command go with the send gate in it: what it sends is judged as it goes.
gated() {
    [ "${status}" -eq 0 ] && jq -e '.hookSpecificOutput | .permissionDecision == null and
        (.updatedInput.command | contains("send_gate.py"))' <<< "${output}" > /dev/null
}

# not_told <reason> <command line>... — the reader cannot tell what the last ssh, scp or rsync of the line sends: it is
# left to the gate, and is refused for the reason where the gate cannot stand ahead of it (a program named by its path).
not_told() {
    local reason="$1" line
    shift
    for line in "$@"; do
        bash_call "${line}"
        gated || { echo "not left to the gate: ${line} :: ${output}"; return 1; }
        [[ "${line}" =~ ^((.*[^a-z/])?)((ssh|scp|rsync)\ .*)$ ]] || { echo "sends nothing: ${line}"; return 1; }
        bash_call "${BASH_REMATCH[1]}/usr/bin/${BASH_REMATCH[3]}"
        denied "${reason}" || { echo "not refused for '${reason}': ${line} :: ${output}"; return 1; }
    done
}
