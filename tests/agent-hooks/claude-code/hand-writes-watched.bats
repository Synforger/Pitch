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

# left_in <file> — put the file on the list as session s1's, which had read inside acme.
left_in() {
    printf '%s\n' "${PARAPHRASE}" > "$1"
    python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "$1" <<'PY'
import sys

sys.path.insert(0, sys.argv[1])
import left_outside

left_outside.note(sys.argv[2], "s1", ["acme"])
PY
}

@test "hand writes watched: a command that names a listed file outside every boundary to read it is refused to another session" {
    local file="${PUBLIC}/a.md" command
    left_in "${file}"
    printf 'stop\n' > "${GUARD_CONFIG_DIR}/hand-writes.txt"
    for command in "cat ${file}" "head -1 ${file}" "grep meet ${file}" "cp ${file} ${OUT}/b.md" \
        "cd ${PUBLIC} && cat a.md" "python3 -c 'print(open(\"${file}\").read())'" "rm ${OUT}/none && cat ${file}"; do
        shell s2 "${command}"
        denied "put there by a tab that read another boundary" || { echo "passed: ${command}"; return 1; }
    done
    printf 'tell\n' > "${GUARD_CONFIG_DIR}/hand-writes.txt"
    shell s2 "cat ${file}"; denied "put there by a tab that read another boundary"
}

@test "hand writes watched: what reads nothing of a listed file passes, as does its own session" {
    local file="${PUBLIC}/a.md" command
    left_in "${file}"
    printf 'a\n' > "${PUBLIC}/other.md"
    printf 'stop\n' > "${GUARD_CONFIG_DIR}/hand-writes.txt"
    shell s1 "cat ${file}"; passed
    for command in "cat ${PUBLIC}/other.md" "test -f ${file}" "ls -l ${file}" "rm ${file}" \
        "python3 ${LEFT} --clear ${file}" "python3 ${LEFT} --check ${file}"; do
        shell s2 "${command}"
        passed || { echo "refused: ${command}"; return 1; }
    done
    printf 'more\n' >> "${file}"    # changed since it was listed: its tab still removes it
    shell s1 "rm ${file}"; passed
}
