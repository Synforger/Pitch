#!/usr/bin/env bats
# area-guard.py, hand_after.py and left_outside.py together, where `hand-writes.txt` says `tell`: a write the guard
# lets run before the call is told after it, and what was left outside is kept from the other sessions.

load ../../_internal/helpers
load _internal/verdicts
load _internal/hand-after

setup() { hand_setup; }

# before <session> <tool> <tool_input json> [call id] — the entry guard on one call.
before() {
    local event
    event="$(jq -n --arg s "$1" --arg t "$2" --argjson i "$3" --arg c "${OUT}" --arg id "${4:-toolu_9}" \
        '{session_id: $s, tool_name: $t, tool_input: $i, cwd: $c, tool_use_id: $id, hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
}
shell() { before "$1" Bash "$(jq -n --arg c "$2" '{command: $c}')" "${3:-toolu_9}"; }
read_file() { before "$1" Read "$(jq -n --arg f "$2" '{file_path: $f}')"; }

@test "hand writes watched: a write that runs is told by its place, and the file is kept from other sessions until its tab removes it" {
    local file="${PUBLIC}/a.md" command
    read_in "${ACME}/received/notes.md"
    command="printf '%s' '${PARAPHRASE}' > ${file}"
    began
    shell s1 "${command}" toolu_1; passed
    printf '%s' "${PARAPHRASE}" > "${file}"
    after toolu_1 Bash "${OUT}" "${command}"
    reported
    told_of "${file}" place
    listed "${file}"
    read_file s2 "${file}"; denied "put there by a tab that read another boundary"
    read_file s1 "${file}"; passed
    shell s1 "rm ${file}"; passed
    rm "${file}"
    unlisted "${file}"
}

@test "hand writes watched: with stop the same write is refused before the call, and nothing is listed" {
    printf 'stop\n' > "${GUARD_CONFIG_DIR}/hand-writes.txt"
    read_in "${ACME}/received/notes.md"
    shell s1 "printf '%s' '${PARAPHRASE}' > ${PUBLIC}/a.md" toolu_1; denied
    unlisted "${PUBLIC}/a.md"
}

@test "hand writes watched: a listed file stays unread by another session when the setting goes back to stop" {
    local file="${PUBLIC}/a.md" command
    read_in "${ACME}/received/notes.md"
    command="printf '%s' '${PARAPHRASE}' > ${file}"
    began
    shell s1 "${command}" toolu_1; passed
    printf '%s' "${PARAPHRASE}" > "${file}"
    after toolu_1 Bash "${OUT}" "${command}"
    listed "${file}"
    # a command is held to the paths it names inside a boundary, so the one read that way is left in one
    local other="${BOLT}/a.md"
    began
    expects toolu_2 "[[\"${other}\", false]]" acme    # a write the guard did not see into another boundary
    printf '%s' "${PARAPHRASE}" > "${other}"
    after toolu_2
    listed "${other}"
    printf 'stop\n' > "${GUARD_CONFIG_DIR}/hand-writes.txt"
    read_file s2 "${file}"; denied "put there by a tab that read another boundary"
    shell s2 "cat ${other}"; denied "put there by a tab that read another boundary"
    read_file s1 "${file}"; passed
    shell s1 "cat ${other}"; passed
    rm "${GUARD_CONFIG_DIR}/hand-writes.txt"
    read_file s2 "${file}"; denied "put there by a tab that read another boundary"
    read_file s1 "${file}"; passed
}

@test "hand writes watched: with stop and nothing listed, reads are judged as before" {
    printf 'stop\n' > "${GUARD_CONFIG_DIR}/hand-writes.txt"
    printf 'a\n' > "${PUBLIC}/a.md"
    read_file s2 "${PUBLIC}/a.md"; passed
    shell s2 "cat ${PUBLIC}/a.md"; passed
    read_file s2 "${ACME}/received/notes.md"; passed
    [ ! -e "${AREA_GUARD_STATE}/left-outside" ]
}
