#!/usr/bin/env bats
# scripts/record-copies.sh — the daily copies of the conversation records, what it says of the records that are
# gone, and the entry guard holding a copy as the record it is (records.py, area-guard.py).
#
# A throwaway HOME with a platform root holds two config folders, the record of a session that read a client,
# and nothing of the machine's own.

load ../_internal/helpers

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"
RECORD_ID="0b1c2d3e-4f50-4a6b-8c7d-9e0f1a2b3c4d"
OTHER_ID="1b1c2d3e-4f50-4a6b-8c7d-9e0f1a2b3c4d"

setup() {
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    WORK="${H}/work"
    mkdir -p "${H}/client" "${WORK}" "${H}/.claude/projects/-work/memory" "${H}/.claude-work/projects/-other" \
        "${H}/agent-platform/tools"

    export HOME="${H}"
    export AGENT_PLATFORM_ROOT="${H}/agent-platform"
    export GUARD_CONFIG_DIR="${H}/.config/guard"
    export GUARD_CORPUS_CACHE="${H}/.cache/guard-corpus"
    export AREA_GUARD_STATE="${H}/marks"
    unset GIT_CONFIG_GLOBAL CLAUDE_CONFIG_DIR
    mkdir -p "${GUARD_CONFIG_DIR}" "${AREA_GUARD_STATE}"
    printf 'client ~/client\n' > "${GUARD_CONFIG_DIR}/areas.txt"

    RECORD="${H}/.claude/projects/-work/${RECORD_ID}.jsonl"
    OTHER="${H}/.claude-work/projects/-other/${OTHER_ID}.jsonl"
    printf '{"type": "user"}\n' > "${RECORD}"
    printf '{"type": "user"}\n' > "${OTHER}"
    printf 'a note\n' > "${H}/.claude/projects/-work/memory/note.jsonl"
    printf '{"areas": ["client"], "tabs": {}}\n' > "${AREA_GUARD_STATE}/${RECORD_ID}.json"

    COPIES="${H}/agent-platform/state/guard/record-copies"
    TODAY="$(date +%Y-%m-%d)"
    COPY="${COPIES}/${TODAY}/.claude/projects/-work/${RECORD_ID}.jsonl"
    export GUARD_WORK_FOLDER="${WORK}"
}

copy_records() { run "${GUARD_ROOT}/scripts/record-copies.sh"; }

# as_of_yesterday — today's copy becomes an earlier day's, so the next run compares with it.
as_of_yesterday() { mv "${COPIES}/${TODAY}" "${COPIES}/2000-01-01"; }

# age <days> <file> — date the file that many days back.
age() { python3 -c 'import os, sys, time; t = time.time() - int(sys.argv[1]) * 86400; os.utime(sys.argv[2], (t, t))' "$@"; }

mode_of() { python3 -c 'import os, sys; print(oct(os.stat(sys.argv[1]).st_mode & 0o777))' "$1"; }

# call <tool> <tool_input as JSON> — run the hook on one call from the work folder.
call() {
    local event
    event="$(jq -n --arg tool "$1" --argjson input "$2" --arg cwd "${GUARD_WORK_FOLDER}" \
        '{session_id: "s1", tool_name: $tool, tool_input: $input, cwd: $cwd,
          hook_event_name: "PreToolUse", transcript_path: null}')"
    run hook_entry "${HOOK}" <<< "${event}"
}
bash_call() { call Bash "$(jq -n --arg command "$1" '{command: $command}')"; }

passed() { [ "${status}" -eq 0 ] && [ -z "${output}" ] || { echo "not passed: ${output}"; return 1; }; }
# refused_for <words> — the call is denied and the reason has these words.
refused_for() {
    [ "${status}" -eq 0 ] && [[ "${output}" == *'"permissionDecision": "deny"'* ]] && [[ "${output}" == *"$1"* ]] \
        || { echo "not refused for '$1': ${output}"; return 1; }
}

# refused_to_change — the call is denied as a write or removal of the records or their copies.
refused_to_change() {
    refused_for "an agent does not write or remove" \
        && [[ "${output}" == *"session's transcripts"* || "${output}" == *"a copy of the conversation records"* ]] \
        || { echo "not refused as a change of the records: ${output}"; return 1; }
}

# --- the copies -----------------------------------------------------------------

@test "record copies: every config folder is cloned into today's folder, for its owner alone" {
    copy_records
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"2 records of 2 folders copied"* ]]
    cmp "${RECORD}" "${COPY}"
    cmp "${OTHER}" "${COPIES}/${TODAY}/.claude-work/projects/-other/${OTHER_ID}.jsonl"
    [ "$(mode_of "${COPIES}")" = "0o700" ]
    [ "$(mode_of "${COPIES}/${TODAY}")" = "0o700" ]
}

@test "record copies: a second run of the day copies nothing and says what the first said" {
    copy_records
    printf 'more\n' >> "${RECORD}"
    copy_records
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"(already made today)"* ]]
    ! cmp -s "${RECORD}" "${COPY}"
}

@test "record copies: a record someone removed since the day before ends red, on the second run of the day too" {
    copy_records
    as_of_yesterday
    rm "${RECORD}"
    copy_records
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"1 removed, 0 aged out"* ]]
    copy_records
    [ "${status}" -eq 1 ]
    [ -f "${COPIES}/2000-01-01/.claude/projects/-work/${RECORD_ID}.jsonl" ]
}

@test "record copies: a record older than Claude Code keeps it is counted as its cleanup, not as a removal" {
    age 40 "${RECORD}"
    printf '{"cleanupPeriodDays": 5}\n' > "${H}/.claude-work/settings.json"
    age 10 "${OTHER}"
    copy_records
    as_of_yesterday
    rm "${RECORD}" "${OTHER}"
    copy_records
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"0 removed, 2 aged out"* ]]
}

@test "record copies: a record that moved to another folder is not gone, and a project's notes are not counted" {
    copy_records
    as_of_yesterday
    mkdir -p "${H}/.claude-work/projects/-work"
    mv "${RECORD}" "${H}/.claude-work/projects/-work/"
    rm "${H}/.claude/projects/-work/memory/note.jsonl"
    copy_records
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"0 removed, 0 aged out (Claude Code's own cleanup), 1 moved"* ]]
}

@test "record copies: a whole folder of records that is gone counts each of its records" {
    copy_records
    as_of_yesterday
    rm -r "${H}/.claude-work/projects"
    copy_records
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"1 removed"* ]]
}

@test "record copies: fourteen days are kept and the older ones go" {
    local day
    for day in $(seq -w 1 20); do
        mkdir -p "${COPIES}/2000-01-${day}"
        printf '{"folders": [], "status": 0, "line": ""}\n' > "${COPIES}/2000-01-${day}/result.json"
    done
    copy_records
    [ "${status}" -eq 0 ]
    [ "$(ls "${COPIES}" | wc -l | tr -d ' ')" -eq 14 ]
    [ ! -e "${COPIES}/2000-01-07" ]
    [ -d "${COPIES}/2000-01-08" ]
    [ -d "${COPIES}/${TODAY}" ]
}

@test "record copies: a folder named in the settings is copied too, and a linked folder of records once" {
    mkdir -p "${H}/elsewhere" "${H}/.claude-second"
    printf 'x\n' > "${H}/elsewhere/${RECORD_ID}.jsonl"
    ln -s "${H}/.claude/projects" "${H}/.claude-second/projects"
    printf '# more folders of records\n~/elsewhere\n' > "${GUARD_CONFIG_DIR}/record-folders.txt"
    copy_records
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"of 3 folders"* ]]
    [ -f "${COPIES}/${TODAY}/elsewhere/${RECORD_ID}.jsonl" ]
    [ ! -e "${COPIES}/${TODAY}/.claude-second" ]
}

@test "record copies: with no folder of records at all it ends red" {
    rm -r "${H}/.claude" "${H}/.claude-work"
    copy_records
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"nothing is copied"* ]]
}

@test "record copies: a second run while one copies leaves it alone, and the first copy comes out whole" {
    # A `cp` that waits before it copies holds the first run in the middle of its copy.
    mkdir -p "${H}/slow"
    cat > "${H}/slow/cp" <<SH
#!/bin/sh
touch "${H}/copying"
n=0
while [ ! -e "${H}/go" ] && [ \$n -lt 100 ]; do sleep 0.1; n=\$((n + 1)); done
exec $(command -v cp) "\$@"
SH
    chmod +x "${H}/slow/cp"
    PATH="${H}/slow:${PATH}" "${GUARD_ROOT}/scripts/record-copies.sh" > "${H}/first" 2>&1 3>&- &
    local first=$! n=0
    while [ ! -e "${H}/copying" ] && [ "${n}" -lt 100 ]; do sleep 0.1; n=$((n + 1)); done
    [ -e "${H}/copying" ]
    copy_records
    local second_status="${status}" second="${output}"
    touch "${H}/go"
    wait "${first}" || { cat "${H}/first"; return 1; }
    [ "${second_status}" -eq 0 ]
    [[ "${second}" == *"another run is copying"* ]] || { echo "${second}"; return 1; }
    [[ "$(cat "${H}/first")" == *"2 records of 2 folders copied"* ]]
    cmp "${RECORD}" "${COPY}"
}

@test "record copies: what a run that was cut off left half made goes with the next run" {
    mkdir -p "${COPIES}/.partial-999999/.claude"
    copy_records
    [ "${status}" -eq 0 ]
    [ ! -e "${COPIES}/.partial-999999" ]
}

# --- what cannot be read is left out, and said ------------------------------------

@test "record copies: a record that cannot be read is left out and named, the others are copied, and the run ends red" {
    chmod 000 "${OTHER}"
    copy_records
    chmod 600 "${OTHER}"
    [ "${status}" -eq 1 ] || { echo "${output}"; return 1; }
    [[ "${output}" == *"1 records of 2 folders copied"* ]] || { echo "${output}"; return 1; }
    [[ "${output}" == *"NOT all: 1 left out as unreadable: .claude-work/projects/-other/${OTHER_ID}.jsonl"* ]] \
        || { echo "${output}"; return 1; }
    cmp "${RECORD}" "${COPY}"
    [ "$(jq -r '.skipped[0].name' "${COPIES}/${TODAY}/result.json")" = "-other/${OTHER_ID}.jsonl" ]
    copy_records
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"NOT all"*"(already made today)"* ]]
}

@test "record copies: a record left out as unreadable is not gone that day, and is once it is removed" {
    copy_records
    as_of_yesterday
    chmod 000 "${OTHER}"
    copy_records
    chmod 600 "${OTHER}"
    [[ "${output}" == *"0 removed, 0 aged out"* ]] || { echo "${output}"; return 1; }
    mv "${COPIES}/${TODAY}" "${COPIES}/2000-01-02"
    rm "${OTHER}"
    copy_records
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"gone since 2000-01-02: 1 removed"* ]] || { echo "${output}"; return 1; }
}

@test "record copies: a folder that cannot be read is named, its records are not counted as removed, and its day is pruned" {
    local shut="${H}/.claude/projects/-shut" day
    mkdir "${shut}"
    printf '{}\n' > "${shut}/2b1c2d3e-4f50-4a6b-8c7d-9e0f1a2b3c4d.jsonl"
    copy_records
    as_of_yesterday
    chmod 000 "${shut}"
    copy_records
    chmod 700 "${shut}"
    [ "${status}" -eq 1 ] || { echo "${output}"; return 1; }
    [[ "${output}" == *"0 removed"*"NOT all: 1 left out as unreadable: .claude/projects/-shut/"* ]] \
        || { echo "${output}"; return 1; }
    mv "${COPIES}/${TODAY}" "${COPIES}/1999-01-01"
    for day in $(seq -w 2 15); do
        mkdir -p "${COPIES}/2000-01-${day}"
        printf '{"folders": [], "status": 0, "line": ""}\n' > "${COPIES}/2000-01-${day}/result.json"
    done
    copy_records
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
    [ ! -e "${COPIES}/1999-01-01" ]
}

@test "record copies: a day whose result cannot be read is passed over and named, and the day before it is compared with" {
    copy_records
    as_of_yesterday
    mkdir -p "${COPIES}/2000-01-02" "${COPIES}/2000-01-03"
    printf '{' > "${COPIES}/2000-01-02/result.json"
    printf '[]' > "${COPIES}/2000-01-03/result.json"
    rm "${RECORD}"
    copy_records
    [ "${status}" -eq 1 ] || { echo "${output}"; return 1; }
    [ -d "${COPIES}/${TODAY}" ]
    [[ "${output}" == *"gone since 2000-01-01: 1 removed"* ]] || { echo "${output}"; return 1; }
    [[ "${output}" == *"NOT all: 2 days passed over as their result cannot be read: 2000-01-02, 2000-01-03"* ]] \
        || { echo "${output}"; return 1; }
    mv "${COPIES}/${TODAY}" "${COPIES}/2000-01-04"
    copy_records
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
    [[ "${output}" != *"NOT all"* ]]
}

@test "record copies: today's result that cannot be read is said, and ends red" {
    copy_records
    printf '{' > "${COPIES}/${TODAY}/result.json"
    copy_records
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"${TODAY}/result.json cannot be read"* && "${output}" != *"Traceback"* ]] \
        || { echo "${output}"; return 1; }
}

@test "record copies: a readable record that did not arrive still means no copy today" {
    mkdir -p "${H}/short"
    cat > "${H}/short/cp" <<SH
#!/bin/sh
$(command -v cp) "\$@"
for last; do :; done
rm -f "\${last}/-work/${RECORD_ID}.jsonl"
SH
    chmod +x "${H}/short/cp"
    PATH="${H}/short:${PATH}" copy_records
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"no copy today"* ]] || { echo "${output}"; return 1; }
    [ ! -e "${COPIES}/${TODAY}" ]
}

@test "record copies: what an earlier version copied with a folder its owner may not write is still removed" {
    local day shut
    for day in 1999-01-01 .partial-999999; do
        shut="${COPIES}/${day}/.claude/projects/-shut"
        mkdir -p "${shut}"
        printf '{}\n' > "${shut}/x.jsonl"
        chmod 500 "${shut}"
    done
    printf '{"folders": [".claude/projects"], "status": 0, "line": ""}\n' > "${COPIES}/1999-01-01/result.json"
    for day in $(seq -w 1 14); do
        mkdir -p "${COPIES}/2000-01-${day}"
        printf '{"folders": [], "status": 0, "line": ""}\n' > "${COPIES}/2000-01-${day}/result.json"
    done
    copy_records
    local copied="${status}" said="${output}"
    find "${COPIES}" -type d -name -shut -exec chmod 700 {} +
    [ "${copied}" -eq 0 ] || { echo "${said}"; return 1; }
    [ ! -e "${COPIES}/1999-01-01" ]
    [ ! -e "${COPIES}/.partial-999999" ]
}

# kept_as <day> — make today's copy and set it aside as that day's.
kept_as() {
    copy_records
    mv "${COPIES}/${TODAY}" "${COPIES}/$1"
}

@test "record copies: a record removed while its folder could not be read is counted against the day that last read it" {
    local shut="${H}/.claude/projects/-work"
    kept_as 2000-01-01
    chmod 000 "${shut}"
    kept_as 2000-01-02
    kept_as 2000-01-03
    chmod 700 "${shut}"
    rm "${RECORD}"
    copy_records
    [ "${status}" -eq 1 ] || { echo "${output}"; return 1; }
    [[ "${output}" == *"gone since 2000-01-03: 1 removed"* && "${output}" != *"NOT all"* ]] \
        || { echo "${output}"; return 1; }
    mv "${COPIES}/${TODAY}" "${COPIES}/2000-01-04"
    copy_records
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
}

@test "record copies: a folder that no kept day could read is named as not compared with" {
    local shut="${H}/.claude/projects/-work"
    chmod 000 "${shut}"
    kept_as 2000-01-01
    chmod 700 "${shut}"
    copy_records
    [ "${status}" -eq 1 ] || { echo "${output}"; return 1; }
    [[ "${output}" == *"NOT all: 1 folders not compared, as no kept day read them: .claude/projects/-work/"* ]] \
        || { echo "${output}"; return 1; }
    mv "${COPIES}/${TODAY}" "${COPIES}/2000-01-02"
    copy_records
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
}

# --- a copy is the record it is -------------------------------------------------

@test "record copies guarded: a session that may not read the client reads no copy of its record" {
    copy_records
    call Read "$(jq -n --arg file "${COPY}" '{file_path: $file}')"
    refused_for "a conversation record holds"
    local command
    for command in "cat ${COPY}" "grep -r user ${COPIES}" "grep -r user ${H}/agent-platform" \
                   "cp -R ${COPIES} ${WORK}/x" "cat ${COPIES}/*/.claude/projects/*/*.jsonl"; do
        bash_call "${command}"
        refused_for "a conversation record holds"
    done
}

@test "record copies guarded: a session that may read the client is marked by reading a copy" {
    copy_records
    export GUARD_WORK_FOLDER="${H}/client"
    call Read "$(jq -n --arg file "${COPY}" '{file_path: $file}')"
    passed
    [ "$(jq -r '.areas[]' "${AREA_GUARD_STATE}/s1.json")" = "client" ]
}

@test "record copies guarded: listing the copies and reading beside them pass" {
    copy_records
    bash_call "ls -l ${COPIES}/${TODAY}/.claude/projects/-work"
    passed
    bash_call "grep -r user ${H}/agent-platform/tools"
    passed
}

@test "record copies guarded: no session writes, removes or moves a copy, or a folder that holds the copies" {
    copy_records
    local command
    for command in "rm ${COPY}" "rm -rf ${COPIES}/${TODAY}" "rm -rf ${COPIES}" "rm -rf ${H}/agent-platform/state" \
                   "mv ${COPY} ${WORK}/kept.jsonl" "mv ${COPIES} ${WORK}/copies" \
                   "mv ${H}/agent-platform ${WORK}/platform" "find ${COPIES} -type f -delete" \
                   "echo x > ${COPY}" "cp ${WORK}/y ${COPIES}/${TODAY}/y" "trash ${COPY}" \
                   "python3 -c 'import os; os.remove(\"${COPY}\")'" \
                   "python3 -c 'import shutil; shutil.rmtree(\"${COPIES}\")'"; do
        bash_call "${command}"
        refused_to_change || { echo "for: ${command}"; return 1; }
    done
    call Write "$(jq -n --arg file "${COPY}" '{file_path: $file, content: "x"}')"
    refused_for "a copy of the conversation records"
}

@test "record copies guarded: before any copy is made, the folders above their place are held by nothing new" {
    mkdir -p "${H}/.local/state" "${H}/agent-platform/state"
    local command
    for command in "rm -rf ${H}/.local/state" "rm -rf ${H}/agent-platform/state" \
                   "mv ${H}/agent-platform/state ${WORK}/state"; do
        bash_call "${command}"
        passed || { echo "for: ${command}"; return 1; }
    done
}

@test "record copies guarded: a copy a patrol with no platform root wrote under the home is held too" {
    local root="${AGENT_PLATFORM_ROOT}"
    unset AGENT_PLATFORM_ROOT
    copy_records
    export AGENT_PLATFORM_ROOT="${root}"
    local copy="${H}/.local/state/guard-dispatcher/record-copies/${TODAY}/.claude/projects/-work/${RECORD_ID}.jsonl"
    [ -f "${copy}" ]
    bash_call "cat ${copy}"
    refused_for "a conversation record holds"
    bash_call "rm ${copy}"
    refused_to_change
}
