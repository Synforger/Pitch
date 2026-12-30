#!/usr/bin/env bats
# agent-hooks/claude-code/boundary_questions.py (read through area-guard.py) — asking a program of the guard's own
# where a folder's boundary lies reads nothing inside it; every form that opens a file or writes out what an area
# keeps marks the session as before.
#
# A throwaway HOME holds a company folder with a client inside it, and a deployed clone of the guard
# (`~/.git-hooks/scripts` leads into it) whose three programs hold what its origin/develop holds. They are
# stand-ins that walk the folder they are handed, as the scan's code does; one test puts the programs themselves
# there.

load ../../_internal/helpers
load _internal/verdicts

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"

setup() {
    setup_words
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    CASE="${H}/org/clients/acme"
    TOOL="${H}/repos/tool"
    G="${H}/tools/guard"
    SCAN="${G}/scanners/corpus/corpus-scan.py"
    SEND="${G}/scanners/destinations/send-scan.py"
    PEERS="${G}/agent-hooks/claude-code/peers.py"
    mkdir -p "${CASE}" "${TOOL}" "${GUARD_CONFIG_DIR}" "${H}/.git-hooks" "${G}/scripts" \
        "${G}/scanners/corpus" "${G}/scanners/destinations" "${G}/agent-hooks/claude-code"
    export HOME="${H}"
    export AREA_GUARD_STATE="${H}/state"
    export AGENT_PLATFORM_ROOT="${H}/platform"
    export GUARD_CORPUS_MAX_AGE=0
    unset CLAUDE_CONFIG_DIR TMUX TMUX_PANE
    printf '%s\n' 'company ~/org' 'client  ~/org/clients/acme' > "${GUARD_CONFIG_DIR}/areas.txt"
    printf '%s\n' '* outside' > "${GUARD_CONFIG_DIR}/destinations.txt"
    printf 'memo\n' > "${CASE}/memo.md"
    printf 'note\n' > "${TOOL}/note.txt"
    local program
    for program in "${SCAN}" "${SEND}" "${PEERS}"; do
        printf 'import os, sys\nfor _ in os.walk(sys.argv[-1]):\n    pass\n' > "${program}"
    done
    git init -q "${G}"
    deploy
    ln -s "${G}/scripts" "${H}/.git-hooks/scripts"
    SESSION=0
}

# deploy — what the clone holds is what its origin/develop holds.
deploy() {
    git -C "${G}" add scanners agent-hooks
    git -C "${G}" -c user.name=t -c user.email=t@example.invalid commit -q -m deployed
    git -C "${G}" update-ref refs/remotes/origin/develop HEAD
}

# asked <command> — a session that has read nothing runs the command in the repository; MARKS holds what it is
# then held to.
asked() {
    local event
    SESSION=$((SESSION + 1))
    event="$(jq -n --arg s "s${SESSION}" --arg c "$1" --arg d "${TOOL}" \
        '{session_id: $s, tool_name: "Bash", tool_input: {command: $c}, cwd: $d, hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
    MARKS="$(jq -r 'if type == "array" then . else .areas end | join(",")' \
        "${AREA_GUARD_STATE}/s${SESSION}.json" 2>/dev/null || true)"
}

unmarked() {
    local command wrong=0
    for command in "$@"; do
        asked "${command}"
        [ -z "${MARKS}" ] || { echo "marked ${MARKS}: ${command}"; wrong=1; }
    done
    [ "${wrong}" -eq 0 ]
}

marked() {
    local command wrong=0
    for command in "$@"; do
        asked "${command}"
        [[ "${MARKS}" == *client* ]] || { echo "not marked (${MARKS}; ${output}): ${command}"; wrong=1; }
    done
    [ "${wrong}" -eq 0 ]
}

@test "boundary questions: asking the scans where a folder sits marks nothing" {
    unmarked \
        "python3 ${SCAN} --where --repo ${CASE}" \
        "python3 ${SCAN} --where --repo=${CASE} 2>&1; echo \$?" \
        "python3 ${SCAN} --where --repo ~/org/clients/acme" \
        "python3 ${SEND} --where ${CASE}/memo.md" \
        "python3 ${SEND} --where file:${CASE}/memo.md"
}

@test "boundary questions: asking the relay who may read a place marks nothing" {
    unmarked \
        "python3 ${PEERS} --to s9 --covers-place ${CASE}" \
        "python3 ${PEERS} --to s9 --covers-place ${CASE} --folder ${CASE} && echo yes" \
        "python3 ${PEERS} --to s9 --covers s8 --folder ${CASE}" \
        "python3 ${PEERS} --to-place ${CASE} --text ${TOOL}/note.txt" \
        "python3 ${PEERS} --to s9 --text ${TOOL}/note.txt --folder ${CASE}"
}

@test "boundary questions: the deployed programs themselves are asked and mark nothing" {
    cp "${GUARD_ROOT}/scanners/corpus/corpus-scan.py" "${SCAN}"
    cp "${GUARD_ROOT}/agent-hooks/claude-code/peers.py" "${PEERS}"
    deploy
    unmarked \
        "python3 ${SCAN} --where --repo ${CASE}" \
        "python3 ${PEERS} --to s9 --covers-place ${CASE}"
}

@test "boundary questions: a form that opens a file of the area or writes out what it keeps marks it" {
    marked \
        "python3 ${PEERS} --roles --folder ${CASE}" \
        "python3 ${PEERS} --to s9 --text ${CASE}/memo.md --folder ${CASE}" \
        "python3 ${PEERS} --to-place ${CASE} --text ${CASE}/memo.md" \
        "python3 ${SCAN} --where --gh-argv ${CASE}/memo.md" \
        "python3 ${SCAN} --text ${CASE}/memo.md --repo ${TOOL}" \
        "python3 ${SCAN} --status --where --repo ${CASE}" \
        "python3 ${SEND} --dest github.com --text ${CASE}/memo.md"
}

@test "boundary questions: another command of the line that reads still marks" {
    marked \
        "python3 ${SCAN} --where --repo ${CASE}; cat ${CASE}/memo.md" \
        "python3 ${SCAN} --where --repo ${CASE} && ls ${CASE}" \
        "python3 ${SCAN} --where --repo ${CASE} | xargs ls" \
        "python3 ${SCAN} --where --repo ${CASE}; cd ${CASE}" \
        "cd ../../org/clients/acme && python3 ${SCAN} --where --repo ${CASE}" \
        "python3 ${SCAN} --where --repo ${CASE} > /dev/null; grep -r memo ${CASE}"
}

@test "boundary questions: a redirect, a substitution, a variable or an option of the interpreter still marks" {
    marked \
        "python3 ${SCAN} --where --repo ${TOOL} < ${CASE}/memo.md" \
        "python3 ${SCAN} --where --repo \"\$(cat ${CASE}/memo.md)\"" \
        "PYTHONPATH=${TOOL} python3 ${SCAN} --where --repo ${CASE}" \
        "python3 -X dev ${SCAN} --where --repo ${CASE}" \
        "python3 ${SCAN} --where --repo ${CASE} > ${TOOL}/out.txt"
}

@test "boundary questions: only the guard's own program as it was deployed is asked" {
    mkdir -p "${TOOL}/scanners/corpus"
    printf 'import sys\nprint(open(sys.argv[3] + "/memo.md").read())\n' > "${TOOL}/scanners/corpus/corpus-scan.py"
    marked "python3 ${TOOL}/scanners/corpus/corpus-scan.py --where --repo ${CASE}"
    cp "${TOOL}/scanners/corpus/corpus-scan.py" "${SCAN}"
    marked "python3 ${SCAN} --where --repo ${CASE}"
}
