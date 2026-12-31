#!/usr/bin/env bats
# agent-hooks/claude-code/{handed,after_queue,after_worker,after_found,after_settle}.py — the looks after a call are
# made by a worker apart from the tab: the call returns without them, and what they find is told after a later call,
# as the conversation stops, before a call that takes something out, or to the tab's next conversation.

load ../../_internal/helpers
load _internal/verdicts
load _internal/hand-after

setup() {
    hand_setup
    unset GUARD_LOOK_IN_FRONT
    export GUARD_LOOK_IDLE_S=1 GUARD_LOOK_WAIT_S=12
    HOLDERS=()
}

teardown() {
    [ "${#HOLDERS[@]}" -eq 0 ] || kill "${HOLDERS[@]}" 2> /dev/null || true
    record_test_duration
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

@test "look-behind: the call returns without its look, and the next call is told what it found, once" {
    hold s1
    worded toolu_1
    passed
    # the sheet is its owner's alone, and holds neither what the call printed nor its command
    sheet="$(sheets)"
    [ "$(python3 -c 'import os, sys; print(oct(os.stat(sys.argv[1]).st_mode & 0o777))' "${sheet}")" = 0o600 ]
    jq -e '(.event | has("tool_input") or has("tool_response")) | not' "${sheet}"
    ! grep -q '"make"' "${sheet}"
    release
    looked
    next_call toolu_2
    reported
    told_of "${ORG}/team/a.txt" names:1
    looked
    next_call toolu_3
    passed
}

@test "look-behind: a conversation that ends with no other call is told as it stops, once, and not while it goes on" {
    worded toolu_1
    passed
    ACTIVE=true stops
    passed
    stops
    [ "${status}" -eq 0 ]
    jq -e '.decision == "block"' <<< "${output}"
    told_of "${ORG}/team/a.txt" names
    stops
    passed
}

@test "look-behind: after the conversation was replaced, the next one of the tab is told, and no other tab" {
    export PWA_SID=ses_aaaaaaaaaaaa
    worded toolu_1
    looked
    SESSION=s9 PWA_SID=ses_bbbbbbbbbbbb next_call toolu_2
    passed
    SESSION=s2 next_call toolu_3
    reported
    [[ "${output}" == *"an earlier conversation of this tab"* ]]
    told_of "${ORG}/team/a.txt" names
}

@test "look-behind: what nobody was told in time goes to a conversation of the same work folder, with the tab named" {
    export PWA_SID=ses_aaaaaaaaaaaa GUARD_WORK_FOLDER="${ORG}/team"
    worded toolu_1
    looked
    export PWA_SID=ses_bbbbbbbbbbbb
    SESSION=s2 next_call toolu_2
    passed
    GUARD_WORK_FOLDER="${OUT}" GUARD_LOOK_HANDOVER_S=0 SESSION=s3 next_call toolu_3
    [[ "${output}" != *"a.txt"* ]]
    GUARD_LOOK_HANDOVER_S=0 SESSION=s4 next_call toolu_4
    reported
    [[ "${output}" == *"tab ses_aaaaaaaaaaaa, which was not told"* ]]
}

@test "look-behind: a file another tab wrote after a call ended is told to its writer alone, once" {
    printf '%s\n' 'file:~/out/* company' >> "${GUARD_CONFIG_DIR}/destinations.txt"
    hold s1
    hold s2
    # s2's call ends, and its look waits
    began
    SESSION=s2 after toolu_b
    sleep 0.3
    began
    printf 'built by %s\n' "${SENTINEL}" > "${OUT}/report.md"
    after toolu_a
    release
    looked
    SESSION=s2 next_call toolu_b2
    passed
    looked
    next_call toolu_a2
    reported
    [[ "${output}" == *"file:~/out/report.md"* ]]
}

@test "look-behind: a send waits for the look, makes it where no worker does, and is stopped once to be told" {
    hold s1
    worded toolu_1
    GUARD_LOOK_WAIT_S=0.3 about_to "tabs send AP 'hello'"
    denied "looked at before this call takes anything out"
    [[ "${output}" == *"a.txt"* ]]
    about_to "tabs send AP 'hello'"
    [[ "${output}" != *"looked at before this call"* ]]
}

@test "look-behind: a commit does not run before what an earlier call left outside is listed" {
    read_in "${ACME}/received/notes.md"
    hold s1
    began
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/a.md"
    expects toolu_1 "[[\"${PUBLIC}/a.md\", false]]" "acme company"
    after toolu_1
    unlisted "${PUBLIC}/a.md"
    GUARD_LOOK_WAIT_S=0.3 about_to "git add a.md && git commit -m a" "${PUBLIC}"
    denied "looked at before this call takes anything out"
    listed "${PUBLIC}/a.md"
}

@test "look-behind: a read of a file another tab's look may list waits for that look" {
    read_in "${ACME}/received/notes.md"
    hold s1
    began
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/a.md"
    expects toolu_1 "[[\"${PUBLIC}/a.md\", false]]" "acme company"
    after toolu_1
    SESSION=s2 GUARD_LOOK_WAIT_S=0.3 about_to "cat ${PUBLIC}/a.md" "${OUT}"
    denied "put there by a tab that read another boundary"
}

@test "look-behind: a file taken away before the look is neither told nor listed" {
    read_in "${ACME}/received/notes.md"
    hold s1
    began
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/a.md"
    after toolu_1 Bash "${PUBLIC}"
    rm "${PUBLIC}/a.md"
    release
    looked
    next_call toolu_2
    passed
}

@test "look-behind: twenty calls in a row are all looked at, by two workers at most, and no sheet stays" {
    hold s1
    worded toolu_1
    # the other nineteen calls, each the same short event
    for n in $(seq 2 20); do
        run python3 "${AFTER}" <<< "{\"session_id\": \"s1\", \"tool_name\": \"Bash\", \"tool_input\": {\"command\": \"true\"}, \"tool_use_id\": \"toolu_${n}\", \"cwd\": \"${OUT}\", \"hook_event_name\": \"PostToolUse\", \"duration_ms\": 1}"
        passed
    done
    [ "$(sheets | wc -l)" -eq 20 ]
    python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import after_queue
assert after_queue.workers_running() <= after_queue.WORKERS == 2
held = [after_queue.slot() for _ in range(3)]
assert held[2] is None' "${GUARD_ROOT}/agent-hooks/claude-code"
    release
    looked
    next_call toolu_next
    reported
    told_of "${ORG}/team/a.txt" names
}

# die_looking — a process takes the oldest waiting sheet and is killed while it holds it.
die_looking() {
    python3 -c 'import os, signal, sys; sys.path.insert(0, sys.argv[1]); import after_queue
assert after_queue.claim(after_queue.names(after_queue.JOBS)[0]) is not None
os.kill(os.getpid(), signal.SIGKILL)' "${GUARD_ROOT}/agent-hooks/claude-code" || true
}

@test "look-behind: a sheet whose looker was killed is looked at again after the next call" {
    hold s1
    worded toolu_1
    die_looking
    [ -n "$(find "${AREA_GUARD_STATE}/behind/taken" -type f)" ]
    release
    next_call toolu_2
    looked
    next_call toolu_3
    reported
    told_of "${ORG}/team/a.txt" names
}

@test "look-behind: a sheet two lookers died with is told to its session as not looked at" {
    hold s1
    worded toolu_1
    die_looking
    next_call toolu_2
    die_looking
    next_call toolu_3
    reported
    [[ "${output}" == *"toolu_1"*"could not be looked at"* ]]
}

@test "look-behind: where no sheet can be kept, the call makes its look itself" {
    mkdir -p "${AREA_GUARD_STATE}/behind/jobs"
    chmod 500 "${AREA_GUARD_STATE}/behind/jobs"
    worded toolu_1
    chmod 700 "${AREA_GUARD_STATE}/behind/jobs"
    reported
    told_of "${ORG}/team/a.txt" names
}

@test "look-behind: a worker that cannot fork makes the look itself" {
    run python3 -c 'import os, sys; sys.path.insert(0, sys.argv[1]); import after_worker
def refuse(): raise OSError("no more processes")
os.fork = refuse
import handed
handed.look = lambda sheet, **how: (["found"], [])
assert after_worker.look_apart({"session": "s1", "env": {}}, wide=False)
import after_found
with after_found.telling("s1") as (refused, notes):
    print(refused)' "${GUARD_ROOT}/agent-hooks/claude-code"
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
    [ "${output}" = "['found']" ]
}

@test "look-behind: what a command left running wrote later is told, and after a failed call too" {
    began
    BACKGROUND=1 after toolu_1 Bash "${ORG}/team" "make &"
    looked
    began
    printf 'signed %s\n' "${SENTINEL}" > "${ORG}/team/late.txt"
    sleep 0.3
    EXTRA_MS=2000 after toolu_2
    looked
    run python3 "${AFTER}" <<< "$(jq -n --arg c "${OUT}" '{session_id: "s1", tool_name: "Bash",
        tool_input: {command: "false"}, tool_use_id: "toolu_3", cwd: $c, hook_event_name: "PostToolUseFailure",
        duration_ms: 1}')"
    reported
    told_of "${ORG}/team/late.txt" names
}
