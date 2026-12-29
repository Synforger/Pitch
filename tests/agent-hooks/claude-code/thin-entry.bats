#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard.py and area_guard.py — the hook file is a thin entry and the guard is the module
# beside it: it judges through the entry, from bytecode or without, and never by the bytecode of an earlier version.
#
# Each test judges with a throwaway copy of this checkout's guard, which it may change.

load ../../_internal/helpers
load _internal/verdicts

WHY="an agent does not write or remove the guard's settings"

setup() {
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    CLONE="${H}/tool/guard"
    HOOK="${CLONE}/agent-hooks/claude-code/area-guard.py"
    BODY="${CLONE}/agent-hooks/claude-code/area_guard.py"
    mkdir -p "${H}/.config/guard" "${H}/org" "${CLONE}"
    export HOME="${H}" GUARD_CONFIG_DIR="${H}/.config/guard" GUARD_CORPUS_CACHE="${H}/.cache/guard-corpus"
    export AREA_GUARD_STATE="${H}/state"
    unset GIT_CONFIG_GLOBAL CLAUDE_CONFIG_DIR PYTHONPYCACHEPREFIX PYTHONDONTWRITEBYTECODE
    printf 'company ~/org\n' > "${GUARD_CONFIG_DIR}/areas.txt"
    ( cd "${GUARD_ROOT}" && git ls-files -z --cached --others --exclude-standard \
        -- agent-hooks _common git-hooks scanners gh-shim | tar --null -T - -cf - ) | tar -xf - -C "${CLONE}"
    cd "${H}" || return 1
}

teardown() {
    chmod -R u+w "${CLONE}" 2> /dev/null || true
    record_test_duration
}

# event <tool> <key> <value> — the JSON Claude Code sends before a tool runs.
event() {
    jq -cn --arg tool "$1" --arg key "$2" --arg value "$3" --arg cwd "${H}" \
        '{session_id: "s1", tool_name: $tool, tool_input: {($key): $value}, cwd: $cwd,
          hook_event_name: "PreToolUse", transcript_path: null}'
}

# writes_a_setting — ask the hook file, as an entry that names it does, about a write of one of its settings.
writes_a_setting() { run python3 "${HOOK}" <<< "$(event Write file_path "${GUARD_CONFIG_DIR}/destinations.txt")"; }

# kept_bytecode — how many files of bytecode of the guard there are.
kept_bytecode() { find "${CLONE}/agent-hooks/claude-code" -maxdepth 2 -name 'area_guard.*.pyc' | wc -l | tr -d ' '; }

@test "thin entry: the hook file judges by the guard beside it, and the guard's bytecode is kept" {
    [ "$(kept_bytecode)" -eq 0 ]
    writes_a_setting; denied "${WHY}"
    [ "$(kept_bytecode)" -eq 1 ]
    run python3 "${HOOK}" <<< "$(event Bash command ls)"
    [ "${status}" -eq 0 ]
    [ -z "${output}" ]
}

@test "thin entry: the copy of fail_closed.py, which loads the hook file under the guard's own name, judges by it" {
    run python3 "${CLONE}/agent-hooks/claude-code/fail_closed.py" "${HOOK}" \
        <<< "$(event Write file_path "${GUARD_CONFIG_DIR}/destinations.txt")"
    denied "${WHY}"
}

@test "thin entry: a changed guard of the same size judges the next call, whatever bytecode is left" {
    touch -t 202001010000 "${BODY}"
    writes_a_setting; denied "${WHY}"
    local size; size="$(wc -c < "${BODY}")"
    sed -i.before "s/an agent does not write or remove/an agent does NOT write or remove/" "${BODY}"
    [ "$(wc -c < "${BODY}")" -eq "${size}" ]
    writes_a_setting; denied "an agent does NOT write or remove"
}

@test "thin entry: in a folder no bytecode can be written to, it judges all the same" {
    chmod a-w "${CLONE}/agent-hooks/claude-code"
    writes_a_setting; denied "${WHY}"
    [ "$(kept_bytecode)" -eq 0 ]
}

@test "thin entry: the guard's file run by itself does nothing, so its commands are run through the hook file alone" {
    run python3 "${HOOK}" may-write s1 "${GUARD_CONFIG_DIR}/destinations.txt"
    [ -n "${output}" ]
    run python3 "${BODY}" may-write s1 "${GUARD_CONFIG_DIR}/destinations.txt"
    [ "${status}" -eq 0 ]
    [ -z "${output}" ]
}

@test "thin entry: a call that went where CDPATH took it is judged again through the hook file" {
    mkdir -p "${H}/far/sub"
    local call; call="$(event Bash command "CDPATH=${H}/far; cd sub && ls")"
    # In place of the hook file, one that refuses the second judgement: its answer is heard if it is the one asked.
    printf '%s\n' 'import os' 'if os.environ.get("GUARD_CDPATH_NO_SAY"):' \
        '    print("{\"hookSpecificOutput\": {\"permissionDecision\": \"deny\"}}")' > "${HOOK}"
    run python3 -c 'import sys
sys.path.insert(0, sys.argv[1])
sys.argv = sys.argv[:1]
import area_guard
sys.exit(area_guard.main())' "${CLONE}/agent-hooks/claude-code" <<< "${call}"
    [ "${status}" -eq 0 ]
    denied
}

@test "thin entry: what loads the guard by its file gets it: the check after a call and the list of files left outside" {
    run python3 -c 'import sys
sys.path[:0] = [sys.argv[1], sys.argv[2]]
import hand_after
guard = hand_after._guard()
print(callable(guard.may_write), callable(guard.load_areas))' "${CLONE}/agent-hooks/claude-code" "${CLONE}/_common"
    [ "${output}" = "True True" ]
    run python3 "${CLONE}/agent-hooks/claude-code/left_outside.py" --clear "${H}/nothing"
    [ "${status}" -eq 1 ]
    [[ "${output}" == "left_outside: "* ]]
}
