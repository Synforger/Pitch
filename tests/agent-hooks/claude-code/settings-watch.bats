#!/usr/bin/env bats
# agent-hooks/claude-code/settings_watch.py (with handed.py, which runs it) — a change of the guard's settings during a
# call is told to a session that does not write them, whatever it read and whatever `hand-writes.txt` says.
#
# A throwaway HOME holds a client's folder, the folder of the guard's tab (a line of guard-owners.txt) and the guard's
# settings.

load ../../_internal/helpers

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"
AFTER="${GUARD_ROOT}/agent-hooks/claude-code/handed.py"

setup() {
    setup_words
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    OUT="${H}/out"
    OWNER="${H}/guard-tab"
    ACME="${H}/org/clients/acme"
    GUARD_CONFIG_DIR="${H}/.config/guard"
    AREAS_FILE="${GUARD_CONFIG_DIR}/areas.txt"
    mkdir -p "${OUT}" "${OWNER}" "${ACME}" "${GUARD_CONFIG_DIR}"
    export HOME="${H}" GUARD_CONFIG_DIR
    export AREA_GUARD_STATE="${H}/state"
    unset PWA_SID AGENT_CHILD GUARD_WORK_FOLDER AGENT_PLATFORM_ROOT
    printf 'acme ~/org/clients/acme\n' > "${AREAS_FILE}"
    printf '%s\n' "${OWNER}" > "${GUARD_CONFIG_DIR}/guard-owners.txt"
    printf 'client value\n' > "${ACME}/memo.md"
    printf 'import sys\nfor path in sys.argv[1:]:\n    open(path, "a").write("# x\\n")\n' > "${OUT}/fix.py"
}

# began [session] [command] — a call starts now: the entry guard lets it run and keeps its start, so the check after it
# sees the call's writes however late a full machine starts that check.
began() {
    local event
    sleep 0.2
    event="$(jq -n --arg x "${2:-make}" --arg s "${1:-s1}" --arg c "${OUT}" \
        '{session_id: $s, tool_name: "Bash", tool_input: {command: $x}, cwd: $c, tool_use_id: "toolu_1", hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
    [ "${status}" -eq 0 ] && [ -z "${output}" ] || { echo "stopped before the call: ${2:-make}: ${output}"; return 1; }
    CALL_STARTED="$(python3 -c 'import time; print(time.time())')"
}
# ended [tool] [input json] [session] — the check after the call that `began`.
ended() {
    local event ms
    ms="$(python3 -c 'import sys, time; print(int((time.time() - float(sys.argv[1])) * 1000))' "${CALL_STARTED}")"
    event="$(jq -n --arg t "${1:-Bash}" --argjson i "${2:-{\"command\": \"make\"\}}" --arg s "${3:-s1}" --arg c "${OUT}" \
        --argjson d "${ms}" '{session_id: $s, tool_name: $t, tool_input: $i, tool_response: {}, tool_use_id: "toolu_1",
          cwd: $c, hook_event_name: "PostToolUse", duration_ms: $d}')"
    run python3 "${AFTER}" <<< "${event}"
}
# calls <command> [session] — the whole of one call: the entry guard lets it run, it runs, and the check after it.
calls() {
    began "${2:-s1}" "$1" || return 1
    (cd "${OUT}" && bash -c "$1") || return 1
    ended Bash "$(jq -n --arg x "$1" '{command: $x}')" "${2:-s1}"
}
told() { [[ "${output}" == *'"decision": "block"'* && "${output}" == *"$1 changed while this call ran"* ]] \
    || { echo "not told of $1: ${output}"; return 1; }; }
silent() { [ "${status}" -eq 0 ] && [ -z "${output}" ] || { echo "told: ${output}"; return 1; }; }

# The forms that hand a script a file the line does not spell: only the run tells which it is.
forms() {
    printf '%s\n' "F=\$(echo $1); python3 fix.py \"\$F\"" "for f in \$(echo $1); do python3 fix.py \"\$f\"; done" \
        "find ${GUARD_CONFIG_DIR} -name $(basename "$1") | while read f; do python3 fix.py \"\$f\"; done" \
        "find ${GUARD_CONFIG_DIR} -name $(basename "$1") | xargs python3 fix.py" \
        "A=(\$(echo $1)); python3 fix.py \"\${A[@]}\""
}
# The forms that hand it one the line spells.
spelled_forms() {
    printf '%s\n' "F=$1; python3 fix.py \"\$F\"" "for f in $1; do python3 fix.py \"\$f\"; done" \
        "printf '%s\\n' $1 | while read f; do python3 fix.py \"\$f\"; done" "echo $1 | xargs python3 fix.py" \
        "A=($1); python3 fix.py \"\${A[@]}\""
}

@test "settings watch: a setting a script was handed by a value only the run tells is told after the call" {
    local command
    while IFS= read -r command; do
        calls "${command}" || return 1
        told "${AREAS_FILE}" || { echo "${command}"; return 1; }
        [[ "${output}" == *"have the guard's tab put it back"* && "${output}" == *"if it did not, do nothing"* ]]
    done < <(forms "${AREAS_FILE}")
}

@test "settings watch: one the line spells through a variable or a loop is stopped before the call" {
    local command
    while IFS= read -r command; do
        run began s1 "${command}"
        [[ "${output}" == *"stopped before the call"*"does not write or remove the guard's settings"* ]] \
            || { echo "not stopped: ${command}: ${output}"; return 1; }
    done < <(spelled_forms "${AREAS_FILE}")
}

@test "settings watch: a script named through a variable is read, so its write of a setting is stopped before the call" {
    run began s1 "S=fix.py; python3 \$S ${AREAS_FILE}"
    [[ "${output}" == *"stopped before the call"*"does not write or remove the guard's settings"* ]]
}

@test "settings watch: ... also under tell, to a session that read inside an area" {
    printf 'tell\n' > "${GUARD_CONFIG_DIR}/hand-writes.txt"
    sleep 0.2
    local event
    event="$(jq -n --arg f "${ACME}/memo.md" --arg c "${OUT}" \
        '{session_id: "s1", tool_name: "Read", tool_input: {file_path: $f}, cwd: $c, hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
    [ -z "${output}" ]
    calls "F=\$(echo ${AREAS_FILE}); python3 fix.py \"\$F\""
    told "${AREAS_FILE}"
}

@test "settings watch: a setting taken away is told by the folder it was in" {
    printf 'x\n' > "${GUARD_CONFIG_DIR}/allow.txt"
    printf 'import os, sys\nos.remove(sys.argv[1])\n' > "${OUT}/drop.py"
    calls "F=\$(echo ${GUARD_CONFIG_DIR}/allow.txt); python3 drop.py \"\$F\""
    told "${GUARD_CONFIG_DIR}"
}

@test "settings watch: a call that changed no setting is told nothing, though one changed before it" {
    printf '# earlier\n' >> "${AREAS_FILE}"
    calls "echo x > made.txt"
    silent
    began
    printf '# meanwhile\n' >> "${AREAS_FILE}"
    ended Read "{\"file_path\": \"${AREAS_FILE}\"}"
    silent
}

@test "settings watch: a setting that changed while a command only read is told after it" {
    local command
    for command in 'ls -la' 'cat fix.py | head -3; git status 2>/dev/null'; do
        began s1 "${command}"
        printf '# x\n' >> "${AREAS_FILE}"
        ended Bash "$(jq -n --arg x "${command}" '{command: $x}')"
        told "${AREAS_FILE}" || { echo "${command}"; return 1; }
        began s1 "${command}"
        ended Bash "$(jq -n --arg x "${command}" '{command: $x}')"
        silent || { echo "${command}"; return 1; }
    done
}

@test "settings watch: the guard's tab writes them untold, and so is a session whose call ran meanwhile" {
    local others
    began
    others="${CALL_STARTED}"
    began owner
    printf '# by the guard tab\n' >> "${AREAS_FILE}"
    GUARD_WORK_FOLDER="${OWNER}" ended Bash '{"command": "make"}' owner
    silent
    CALL_STARTED="${others}"
    ended
    silent
}

@test "settings watch: a child of the guard's tab does not write them" {
    began
    printf '# by a child\n' >> "${AREAS_FILE}"
    GUARD_WORK_FOLDER="${OWNER}" AGENT_CHILD=1 ended
    told "${AREAS_FILE}"
    calls "echo x > made.txt"
    silent      # it lies before this call
}

@test "settings watch: the file a file tool wrote was judged before the call, and another changed beside it is told" {
    began
    printf 'phrase\n' > "${GUARD_CONFIG_DIR}/openings.txt"
    ended Edit "{\"file_path\": \"${GUARD_CONFIG_DIR}/openings.txt\"}"
    silent
    began
    printf '# x\n' >> "${AREAS_FILE}"
    printf 'x\n' >> "${OUT}/note.txt"
    ended Write "{\"file_path\": \"${OUT}/note.txt\"}"
    told "${AREAS_FILE}"
}

@test "settings watch: what the weekly audit writes is not looked at" {
    mkdir -p "${GUARD_CONFIG_DIR}/audit/known"
    began
    printf 'seen\n' > "${GUARD_CONFIG_DIR}/audit/known/x.known"
    ended
    silent
}

@test "settings watch: a setting changed at the start of a call is told though the check after it runs late" {
    local event
    event="$(jq -n --arg c "${OUT}" \
        '{session_id: "s1", tool_name: "Bash", tool_input: {command: "make"}, cwd: $c, tool_use_id: "toolu_1", hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
    [ -z "${output}" ]
    printf '# at the start\n' >> "${AREAS_FILE}"
    sleep 5
    CALL_STARTED="$(python3 -c 'import time; print(time.time() - 0.1)')"    # the call took a tenth of a second
    ended
    told "${AREAS_FILE}"
}

@test "settings watch: a call of which no start is kept is taken back its duration" {
    printf '# by the call\n' >> "${AREAS_FILE}"
    CALL_STARTED="$(python3 -c 'import time; print(time.time() - 60)')"    # the call took a minute
    ended
    [[ "${output}" == *'"decision": "block"'*"${AREAS_FILE}"* ]] || { echo "not told of ${AREAS_FILE}: ${output}"; return 1; }
}

@test "settings watch: a start that cannot be kept leaves the entry guard's verdict as it is" {
    mkdir -p "${AREA_GUARD_STATE}"
    printf 'no folder\n' > "${AREA_GUARD_STATE}/settings-started"
    began
}
