# The fixtures of hand-after.bats and left-outside.bats: a throwaway HOME with a company boundary and two clients
# inside it (one with a word list of its own, one without), a public repository outside every boundary, and a
# folder outside them that is no repository. The guard's setting says local writes run (`tell`).

# shellcheck source=call-start.bash
source "${GUARD_ROOT}/tests/agent-hooks/claude-code/_internal/call-start.bash"

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"
AFTER="${GUARD_ROOT}/agent-hooks/claude-code/handed.py"
LEFT="${GUARD_ROOT}/agent-hooks/claude-code/left_outside.py"
CLIENT_TEXT="the calibration table reads seventeen at dawn"
# a sentence of nobody's document, for a paraphrase that no word list and no comparison can find
PARAPHRASE="we met and agreed on a later start"

hand_setup() {
    setup_words
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    ORG="${H}/org"
    ACME="${H}/org/clients/acme"
    BOLT="${H}/org/clients/bolt"
    PUBLIC="${H}/repos/public"
    OUT="${H}/out"
    mkdir -p "${ORG}/team" "${ACME}/received" "${BOLT}" "${PUBLIC}" "${OUT}" "${GUARD_CONFIG_DIR}" \
        "${H}/.config/anon-words"
    export HOME="${H}"
    # the tab the tests run in is not the fixtures': a test that wants one names it
    unset PWA_SID AGENT_CHILD
    export GIT_CEILING_DIRECTORIES="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)"
    export AREA_GUARD_STATE="${H}/state"
    export GUARD_CORPUS_MAX_AGE=0
    export GUARD_CALL_SLACK_S=0
    export GUARD_AREA_WALK_LIMIT_S=10 GUARD_AREA_CHECK_LIMIT_S=30 GUARD_HAND_BROAD_LIMIT_S=10
    export GUARD_HAND_LIST_LIMIT_S=10
    printf 'company ~/org\nacme ~/org/clients/acme\nbolt ~/org/clients/bolt\n' > "${GUARD_CONFIG_DIR}/areas.txt"
    export ANON_TRUTH_PATH="${H}/.config/anon-words/master.txt"
    cp "${ANON_WORDS_FILE}" "${ANON_TRUTH_PATH}"
    printf '%s\n' "${SENTINEL}" > "${H}/.config/anon-words/company.txt"
    printf '%s\n' '* outside' > "${GUARD_CONFIG_DIR}/destinations.txt"
    printf 'tell\n' > "${GUARD_CONFIG_DIR}/hand-writes.txt"
    printf '%s\n' "${CLIENT_TEXT}" > "${ACME}/received/notes.md"
    git init -q "${PUBLIC}"
    git -C "${PUBLIC}" remote add origin "${OTHER_URL}"
    # the remote is a public repository: what is pushed there is outside every boundary
    seed_visibility someone-else/fixture-repo public
}

# read_in <file> [session] — the session reads the file through the entry guard, which marks it.
read_in() {
    local event
    event="$(jq -n --arg f "$1" --arg s "${2:-s1}" --arg c "${OUT}" \
        '{session_id: $s, tool_name: "Read", tool_input: {file_path: $f}, cwd: $c, hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
    [ "${status}" -eq 0 ] && [ -z "${output}" ]
}
# expects <call id> <places json: [[path, deep]]> [marks, space separated] [cwd] — what area-guard.py hands over
# before a call that stands in <cwd>.
expects() {
    python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "${SESSION:-s1}" "$1" "$2" "${3:-}" "${4:-}" <<'PY'
import json
import sys

sys.path.insert(0, sys.argv[1])
import hand_after

hand_after.expect(sys.argv[2], sys.argv[3], json.loads(sys.argv[4]), sys.argv[5].split(), cwd=sys.argv[6] or None)
PY
}
# began — a call starts now; what is written from here on is the call's.
began() { sleep 0.3; CALL_STARTED="$(python3 -c 'import time; print(time.time())')"; }
# errored <call id> — the conversation record of the session says the call came back as an error just now, as one
# another hook or the operator refused does; the events of `after` name that record from here on.
errored() {
    TRANSCRIPT="${H}/conversation.jsonl"
    jq -cn --arg id "$1" --arg t "$(python3 -c 'import datetime as d; print(d.datetime.now(d.timezone.utc).isoformat())')" \
        '{type: "user", timestamp: $t,
          message: {content: [{type: "tool_result", tool_use_id: $id, is_error: true, content: "refused"}]}}' \
        >> "${TRANSCRIPT}"
}
# after [call id] [tool] [cwd] [command] — the check after the call that `began`; BACKGROUND=1 for a command the
# tool runs in the background.
after() {
    local event ms ended check stamp
    # where each look starts is set as a look before this call would have left it: a hook slow to start on a
    # loaded machine would else take the call to have begun after what it wrote
    mkdir -p "${AREA_GUARD_STATE}"
    for check in hand handed; do
        stamp="${AREA_GUARD_STATE}/${SESSION:-s1}.${check}"
        [ -e "${stamp}" ] || printf '%s\n' "${CALL_STARTED}" > "${stamp}"
    done
    # The call ends here: its length is measured with its end, and the hook is told that end, so that a hook slow to
    # start on a loaded machine does not take the call to have begun after what it wrote. EXTRA_MS: a call taken to
    # have begun that much before `began`
    read -r ms ended <<< "$(python3 -c 'import sys, time; now = time.time()
print(int((now - float(sys.argv[1])) * 1000) + int(sys.argv[2]), now)' "${CALL_STARTED}" "${EXTRA_MS:-100}")"
    event="$(jq -n --arg id "${1:-toolu_1}" --arg t "${2:-Bash}" --arg c "${3:-${OUT}}" --arg x "${4:-make}" \
        --argjson d "${ms}" --arg s "${SESSION:-s1}" --argjson b "${BACKGROUND:-0}" --arg r "${TRANSCRIPT:-}" \
        '{session_id: $s, tool_name: $t, tool_input: ({command: $x} + if $b == 1 then {run_in_background: true}
          else {} end), tool_response: {}, tool_use_id: $id, cwd: $c, hook_event_name: "PostToolUse",
          duration_ms: $d} + if $r == "" then {} else {transcript_path: $r} end')"
    keep_start "${SESSION:-s1}" "${1:-toolu_1}" "${CALL_STARTED}"
    run python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import handed; handed.ENDED = float(sys.argv[2])
sys.exit(handed.main())' "${AFTER%/*}" "${ended}" <<< "${event}"
}
passed() {
    [ "${status}" -eq 0 ] && [ -z "${output}" ] && return 0
    echo "status=${status} output=${output}"
    return 1
}
# a failing one shows what the check said
reported() {
    [ "${status}" -eq 0 ] && [[ "${output}" == *'"decision": "block"'* ]] && return 0
    echo "status=${status} output=${output}"
    return 1
}
noted() {
    [ "${status}" -eq 0 ] && [[ "${output}" == *'"hookEventName": "PostToolUse", "additionalContext"'* ]] \
        && [[ "${output}" != *'"decision"'* ]]
}
listed() { ! python3 "${LEFT}" --check "$1" 2> /dev/null; }
unlisted() { python3 "${LEFT}" --check "$1" 2> /dev/null; }
# told_of <file> <kind[:line]...> — the file's line of the notice is headed by each kind's tag, and says the line.
told_of() {
    local line file="$1" kind
    shift
    line="$(jq -r '.reason' <<< "${output}" | grep -F "] ${file}")" || { echo "output=${output}"; return 1; }
    for kind in "$@"; do
        [[ "${line%% /*} " == *"[${kind%%:*}] "* ]] || { echo "line=${line}"; return 1; }
        [ "${kind}" = "${kind#*:}" ] || [[ "${line}" == *"${kind%%:*} line ${kind#*:}"* ]] \
            || { echo "line=${line}"; return 1; }
    done
}
# unjudging — a `python3` ahead on PATH under which every private-document scan fails.
unjudging() {
    export REAL_PYTHON
    REAL_PYTHON="$(command -v python3)"
    mkdir -p "${BATS_TEST_TMPDIR}/unjudging"
    printf '#!/bin/sh\ncase "$1" in */corpus-scan.py) exit 3 ;; esac\nexec "${REAL_PYTHON}" "$@"\n' \
        > "${BATS_TEST_TMPDIR}/unjudging/python3"
    chmod +x "${BATS_TEST_TMPDIR}/unjudging/python3"
    export PATH="${BATS_TEST_TMPDIR}/unjudging:${PATH}"
}
