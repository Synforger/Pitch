#!/usr/bin/env bats
# agent-hooks/claude-code/left_outside.py — the list of files left outside where they belong: what takes a file off it,
# who may take one off by hand, and that no session writes the list.

load ../../_internal/helpers
load _internal/verdicts
load _internal/hand-after

setup() { hand_setup; }

# note <file> [session] [mark] — put the file on the list, as hand_after.py does.
note() {
    python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "$1" "${2:-s1}" "${3:-acme}" <<'PY'
import sys

sys.path.insert(0, sys.argv[1])
import left_outside

left_outside.note(sys.argv[2], sys.argv[3], [sys.argv[4]], born_here=True, was_there=False, untold=False)
PY
}
# changed_by <file> <session> — a call of the session changed the file, as hand_after.py says it.
changed_by() {
    python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "$1" "$2" <<'PY'
import sys

sys.path.insert(0, sys.argv[1])
import left_outside

left_outside.changed_by(sys.argv[2], sys.argv[3])
PY
}
# owns <file> <session>
owns() {
    python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "$1" "$2" <<'PY'
import sys

sys.path.insert(0, sys.argv[1])
import left_outside

sys.exit(0 if left_outside.own(sys.argv[2], sys.argv[3]) else 1)
PY
}
records() { find "${AREA_GUARD_STATE}/left-outside" -name '*.json' | wc -l | tr -d ' '; }

@test "left-outside: a noted file is found by --check, among others, and belongs to the session that left it" {
    printf 'a\n' > "${PUBLIC}/a.md"
    printf 'b\n' > "${PUBLIC}/b.md"
    note "${PUBLIC}/a.md"
    run python3 "${LEFT}" --check "${PUBLIC}/b.md" "${PUBLIC}/a.md"
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"${PUBLIC}/a.md"* && "${output}" != *"b.md"* ]]
    run python3 "${LEFT}" --check "${PUBLIC}/b.md"
    [ "${status}" -eq 0 ]
    owns "${PUBLIC}/a.md" s1
    ! owns "${PUBLIC}/a.md" s2
}

@test "left-outside: the tab that left it owns it after a rollover, and another tab does not" {
    printf 'a\n' > "${PUBLIC}/a.md"
    PWA_SID=tab1 note "${PUBLIC}/a.md" s1
    PWA_SID=tab1 owns "${PUBLIC}/a.md" s2
    ! PWA_SID=tab2 owns "${PUBLIC}/a.md" s2
    ! owns "${PUBLIC}/a.md" s2
    owns "${PUBLIC}/a.md" s1
}

@test "left-outside: a file changed since it was listed is nobody's own, and stays so where another changed it" {
    printf 'a\n' > "${PUBLIC}/a.md"
    note "${PUBLIC}/a.md" s1
    printf 'and more\n' >> "${PUBLIC}/a.md"
    ! owns "${PUBLIC}/a.md" s1
    listed "${PUBLIC}/a.md"
    changed_by "${PUBLIC}/a.md" s2
    note "${PUBLIC}/a.md" s1
    ! owns "${PUBLIC}/a.md" s1
    ! owns "${PUBLIC}/a.md" s2
}

@test "left-outside: listed by a second tab, a file is nobody's own and asks for what both had read" {
    printf 'a\n' > "${PUBLIC}/a.md"
    note "${PUBLIC}/a.md" s1
    note "${PUBLIC}/a.md" s2 bolt
    ! owns "${PUBLIC}/a.md" s1
    ! owns "${PUBLIC}/a.md" s2
    run jq -c '.marks' "${AREA_GUARD_STATE}"/left-outside/*.json
    [ "${output}" = '["acme","bolt"]' ]
}

@test "left-outside: a path relative to the folder it is asked from is the same file" {
    printf 'a\n' > "${PUBLIC}/a.md"
    note "${PUBLIC}/a.md"
    cd "${PUBLIC}"
    run python3 "${LEFT}" --check a.md
    [ "${status}" -eq 1 ]
}

@test "left-outside: removing the file takes its record off" {
    printf 'a\n' > "${PUBLIC}/a.md"
    note "${PUBLIC}/a.md"
    [ "$(records)" -eq 1 ]
    rm "${PUBLIC}/a.md"
    unlisted "${PUBLIC}/a.md"
    [ "$(records)" -eq 0 ]
}

@test "left-outside: a tracked file back to what git holds comes off, one committed as it was listed stays" {
    printf 'as before\n' > "${PUBLIC}/a.md"
    git -C "${PUBLIC}" add a.md
    git -C "${PUBLIC}" -c user.email="${ALLOWED_EMAIL}" -c user.name=t commit -qm one
    printf 'left here\n' > "${PUBLIC}/a.md"
    note "${PUBLIC}/a.md"
    listed "${PUBLIC}/a.md"
    printf 'as before\n' > "${PUBLIC}/a.md"
    unlisted "${PUBLIC}/a.md"
    printf 'left here\n' > "${PUBLIC}/a.md"
    note "${PUBLIC}/a.md"
    git -C "${PUBLIC}" -c user.email="${ALLOWED_EMAIL}" -c user.name=t commit -qam two
    listed "${PUBLIC}/a.md"
}

@test "left-outside: nothing in an agent's folder or in the settings is listed" {
    export AGENT_PLATFORM_ROOT="${H}/platform"
    mkdir -p "${H}/platform/agents/one" "${H}/platform/config/deck"
    printf 'a\n' > "${H}/platform/agents/one/a.md"
    printf 'a\n' > "${H}/platform/config/deck/a.txt"
    printf 'a\n' > "${GUARD_CONFIG_DIR}/mine.txt"
    note "${H}/platform/agents/one/a.md"
    note "${H}/platform/config/deck/a.txt"
    note "${GUARD_CONFIG_DIR}/mine.txt"
    unlisted "${H}/platform/agents/one/a.md"
    unlisted "${H}/platform/config/deck/a.txt"
    unlisted "${GUARD_CONFIG_DIR}/mine.txt"
}

@test "left-outside: only the guard's own tab takes a wrong entry off" {
    printf 'a\n' > "${PUBLIC}/a.md"
    note "${PUBLIC}/a.md"
    printf '%s\n' "${ORG}/team" > "${GUARD_CONFIG_DIR}/guard-owners.txt"
    GUARD_WORK_FOLDER="${PUBLIC}" run python3 "${LEFT}" --clear "${PUBLIC}/a.md"
    [ "${status}" -eq 1 ]
    GUARD_WORK_FOLDER="${ORG}/team" AGENT_CHILD=1 run python3 "${LEFT}" --clear "${PUBLIC}/a.md"
    [ "${status}" -eq 1 ]
    listed "${PUBLIC}/a.md"
    GUARD_WORK_FOLDER="${ORG}/team" AGENT_CHILD= run python3 "${LEFT}" --clear "${PUBLIC}/a.md"
    [ "${status}" -eq 0 ]
    unlisted "${PUBLIC}/a.md"
}

@test "left-outside: no session writes or removes the list" {
    printf 'a\n' > "${PUBLIC}/a.md"
    note "${PUBLIC}/a.md"
    local record
    record="$(find "${AREA_GUARD_STATE}/left-outside" -name '*.json')"
    local event
    event="$(jq -n --arg f "${record}" --arg c "${OUT}" \
        '{session_id: "s2", tool_name: "Write", tool_input: {file_path: $f, content: "{}"}, cwd: $c,
          hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
    denied
    event="$(jq -n --arg x "rm ${record}" --arg c "${OUT}" \
        '{session_id: "s2", tool_name: "Bash", tool_input: {command: $x}, cwd: $c, hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
    denied
}
