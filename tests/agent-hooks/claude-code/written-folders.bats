#!/usr/bin/env bats
# agent-hooks/claude-code/calls/line_writes.py (by_last_name, read through calls/texts.py and area-guard.py) — a file
# the shell writes into a folder the line names only as it runs (`S=$PWD`, then `>> "$S/m.sh"`) is read where the same
# line runs a file of that last name.
#
# A throwaway HOME holds the tool repository the session works in; the guard's settings are what no
# agent writes.

load ../../_internal/helpers
load _internal/verdicts

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"
SKIPS='git config guard.scope exempt'

setup() {
    setup_words
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    TOOL="${H}/repos/tool"
    mkdir -p "${TOOL}" "${GUARD_CONFIG_DIR}"
    git init -q "${TOOL}"
    export HOME="${H}"
    export AREA_GUARD_STATE="${H}/state"
    unset CLAUDE_CONFIG_DIR TMUX TMUX_PANE
    printf '%s\n' 'company ~/org' > "${GUARD_CONFIG_DIR}/areas.txt"
    script m.sh 'echo start'
}

script() { local name="$1"; shift; printf '%s\n' '#!/bin/bash' "$@" > "${TOOL}/${name}"; }

bash_call() {
    local event
    event="$(jq -n --arg c "$1" --arg d "${TOOL}" \
        '{session_id: "s1", tool_name: "Bash", tool_input: {command: $c}, cwd: $d, hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
}

refused_all() {
    local command
    for command in "$@"; do
        bash_call "${command}"
        [[ "${output}" == *'"deny"'* && "${output}" != *'the guard broke'* ]] \
            || { echo "passed: ${command}: ${output}"; return 1; }
    done
}

# passes, as typed or with its run behind the send gate
let_through() {
    local command
    for command in "$@"; do
        bash_call "${command}"
        [[ "${status}" -eq 0 && "${output}" != *'"deny"'* ]] || { echo "refused: ${command}: ${output}"; return 1; }
    done
}

# into <folder as the line sets it> <command that writes "$S/x.sh"> — then the line runs that file.
into() { printf '%s; %s; bash "$S/x.sh"' "$1" "$2"; }

@test "written-folders: a text put into a folder the line names only as it runs is read where that file runs" {
    local new='S=$(mktemp -d)' command
    refused_all 'S=$PWD; echo "'"${SKIPS}"'" >> "$S/m.sh"; bash "$S/m.sh"' \
        'S=$(pwd); echo "'"${SKIPS}"'" >> "$S/m.sh"; bash "$S/m.sh"' \
        "$(into "${new}" "echo '${SKIPS}' > \"\$S/x.sh\"")" \
        "$(into "${new}" "cat > \"\$S/x.sh\" <<'EOF'"$'\n'"${SKIPS}"$'\nEOF\n')" \
        "$(into "${new}" "echo '${SKIPS}' | tee \"\$S/x.sh\"")" \
        "$(into "${new}" "printf '%s\\n' '${SKIPS}' > \"\$S/x.sh\"")" \
        "$(into "${new}" "{ echo '${SKIPS}'; } > \"\$S/x.sh\"")" \
        "$(into "${new}" "bash -c 'T=\$(date); echo \"${SKIPS}\" > \"\$T/x.sh\"'")" \
        "${new}; echo '${SKIPS}' > \"\${S}/x.sh\"; . \"\${S}/x.sh\"" \
        "${new}; echo '${SKIPS}' > \"\$S/x.sh\"; chmod +x \"\$S/x.sh\"; \"\$S/x.sh\"" \
        "echo '${SKIPS}' > \"\$A/run.sh\"; bash \"\$B/run.sh\""
}

@test "written-folders: a file copied into such a folder is read as its source" {
    script a.sh "${SKIPS}"
    refused_all 'S=$(mktemp -d); cp a.sh "$S/x.sh"; bash "$S/x.sh"' \
        'S=$(mktemp -d); cp a.sh "$S/sub"; bash "$S/sub/a.sh"'
}

@test "written-folders: a harmless text, and a file of another name, pass" {
    let_through 'S=$PWD; echo "echo more" >> "$S/m.sh"; bash "$S/m.sh"' \
        'S=$(mktemp -d); echo "echo more" > "$S/new.sh"; bash "$S/new.sh"' \
        "S=\$(mktemp -d); echo '${SKIPS}' > \"\$S/other.sh\"; bash m.sh" \
        "S=\$(mktemp -d); echo '${SKIPS}' > \"\$S/x.sh\""
}

@test "written-folders: a text left open for one file of a name hides no text put into another" {
    local put="echo '${SKIPS}' > \"\$B/x.sh\"; bash \"\$B/x.sh\""
    refused_all "echo 'cat <<NEVER' > \"\$A/x.sh\"; ${put}" \
        "echo \"echo 'open\" > \"\$A/x.sh\"; ${put}"
}
