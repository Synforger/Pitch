# shellcheck shell=bash
# What the tests of the looks made apart share (look-behind.bats, carried-check.bats): a session whose sheets
# no worker takes, a call that leaves a finding, and the entry guard asked about the next call.

# A worker outlives the test that started it by its idle time, and one that still writes as the runner removes the
# folder of the run makes that removal, and with it the file, fail.
teardown_file() {
    local _
    for _ in $(seq 200); do
        pgrep -f "(${GUARD_ROOT}|${BATS_RUN_TMPDIR}).*/(after_worker|handed)[.]py" > /dev/null || return 0
        sleep 0.1
    done
}

# hold <session> — no worker looks at a sheet of the session until `release`.
hold() {
    python3 -c 'import fcntl, os, sys, time
os.makedirs(os.path.dirname(sys.argv[1]), exist_ok=True)
held = open(sys.argv[1], "a")
fcntl.flock(held, fcntl.LOCK_EX)
open(sys.argv[2], "w").close()
time.sleep(60)' "${AREA_GUARD_STATE}/behind/locks/$1" "${BATS_TEST_TMPDIR}/held.$1" > /dev/null 2>&1 3>&- &
    HOLDERS+=($!)
    until [ -e "${BATS_TEST_TMPDIR}/held.$1" ]; do sleep 0.05; done
}
release() {
    kill "${HOLDERS[@]}"
    HOLDERS=()
    rm -f "${BATS_TEST_TMPDIR}"/held.*
}
sheets() { find "${AREA_GUARD_STATE}/behind/jobs" "${AREA_GUARD_STATE}/behind/taken" -type f ! -name '.*' 2> /dev/null || true; }
# looked — every sheet was looked at.
looked() {
    local _
    for _ in $(seq 140); do
        [ -n "$(sheets)" ] || return 0
        sleep 0.1
    done
    echo "not looked at: $(sheets); log: $(cat "${AREA_GUARD_STATE}/behind/worker.log" 2> /dev/null)"
    return 1
}
# worded <call id> [file] — a call that left a word of the company's list in a file of the company.
worded() {
    local file="${2:-${ORG}/team/a.txt}"
    began
    printf 'signed %s\n' "${SENTINEL}" > "${file}"
    expects "$1" "[[\"${file}\", false]]" "company"
    after "$1"
}
next_call() { began; after "${1:-toolu_next}"; }
# stops — the conversation is about to stop; ACTIVE=true while it goes on because of the hook.
stops() {
    run python3 "${AFTER}" <<< "$(jq -n --arg s "${SESSION:-s1}" --argjson a "${ACTIVE:-false}" --arg c "${OUT}" \
        '{session_id: $s, hook_event_name: "Stop", stop_hook_active: $a, cwd: $c}')"
}
# about_to <command> [cwd] — the entry guard is asked about the command.
about_to() {
    run hook_entry "${HOOK}" <<< "$(jq -n --arg x "$1" --arg s "${SESSION:-s1}" --arg c "${2:-${OUT}}" \
        '{session_id: $s, tool_name: "Bash", tool_input: {command: $x}, cwd: $c, hook_event_name: "PreToolUse",
          tool_use_id: "toolu_about"}')"
}
