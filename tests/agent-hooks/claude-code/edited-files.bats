#!/usr/bin/env bats
# agent-hooks/claude-code/calls/edit_texts.py (through area-guard.py) — what an edit in place puts into a file
# (`sed -i`, `perl -i -pe`) is read where the same line runs that file.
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
    printf '%s\n' '#!/bin/bash' 'echo start' 'echo end' > "${TOOL}/m.sh"
    printf '%s\n' 'print("start")' > "${TOOL}/m.py"
}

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

@test "edited-files: the replacement of a sed or perl edit in place is read where the file runs" {
    local swap="s/echo end/${SKIPS}/"
    refused_all "sed -i '' '${swap}' m.sh; bash m.sh" \
        "sed -i '' -e 's/echo start/echo begin/' -e '${swap}' m.sh; bash m.sh" \
        "sed -i '' 's/echo start/echo begin/; ${swap}' m.sh; bash m.sh" \
        "sed -i .bak '1,/echo end/ ${swap}' m.sh; bash m.sh" \
        "sed -i.bak -E 's/echo (end)/${SKIPS}/' m.sh; bash m.sh" \
        "gsed --in-place --expression='${swap}' m.sh; bash m.sh" \
        "sed -i '' 's|echo end|git config core.hooksPath /dev/null|' m.sh; bash m.sh" \
        "sed -i '' 's/echo end/&\\n${SKIPS}/' m.sh; bash m.sh" \
        "perl -pi -e '${swap}' m.sh; bash m.sh" \
        "perl -i -pe 's{echo end}{${SKIPS}}g' m.sh; bash m.sh" \
        "bash -c \"sed -i '' '${swap}' m.sh\"; bash m.sh" \
        "sed -i '' 's/print(\"start\")/import os; os.system(\"${SKIPS}\")/' m.py; python3 m.py"
}

@test "edited-files: the text a, i and c put in is read where the file runs" {
    local nl=$'\n'
    refused_all "sed -i '' '/echo end/a\\${nl}${SKIPS}${nl}' m.sh; bash m.sh" \
        "sed -i '' '/echo end/i\\${nl}${SKIPS}${nl}' m.sh; bash m.sh" \
        "sed -i '' '/echo end/c\\${nl}${SKIPS}${nl}' m.sh; bash m.sh" \
        "gsed -i '\$a ${SKIPS}' m.sh; bash m.sh" \
        "gsed -i '2i\\${SKIPS}' m.sh; bash m.sh"
}

@test "edited-files: a file in a folder the line names only as it runs is told by its last name" {
    refused_all "S=\$(mktemp -d); sed -i '' 's/echo end/${SKIPS}/' \"\$S/m.sh\"; bash \"\$S/m.sh\""
}

@test "edited-files: a harmless edit, an edit of another file and a file that is not run pass" {
    let_through "sed -i '' 's/echo start/echo begin/' m.sh; bash m.sh" \
        "sed -i '' '/echo start/d' m.sh; bash m.sh" \
        "perl -pi -e 's/echo start/echo begin/' m.sh; bash m.sh" \
        "sed -i '' 's/start/begin/' m.py; python3 m.py" \
        "sed -i '' 's/echo end/${SKIPS}/' other.sh; bash m.sh" \
        "sed 's/echo end/${SKIPS}/' m.sh; bash m.sh" \
        "sed -i '' 's/echo end/${SKIPS}/' m.sh; cat m.sh"
}

@test "edited-files: a replacement left open hides no text a later edit puts in" {
    refused_all "sed -i '' 's/x/cat <<NEVER/' m.sh; sed -i '' 's/echo end/${SKIPS}/' m.sh; bash m.sh"
}

@test "edited-files: a replacement of one word in a file of Python is a name there, not code of its own" {
    printf '%s\n' 'import json, sys' "G = \"${GUARD_CONFIG_DIR}/entry\"" 'rows = ["notes.txt", G]' \
        'json.dump(rows, open(sys.argv[1], "w"))' > "${TOOL}/rows.py"
    let_through "sed -i '' 's/notes\\.txt/guard-owners.txt/g' rows.py; python3 rows.py out.json"
}
