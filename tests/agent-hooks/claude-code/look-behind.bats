#!/usr/bin/env bats
# agent-hooks/claude-code/{handed,after_queue,after_worker,after_found,after_settle}.py — the looks after a call are
# made by a worker apart from the tab: the call returns without them, and what they find is told after a later call,
# as the conversation stops, before a call that takes something out, or to the tab's next conversation.

load ../../_internal/helpers
load ../../_internal/secret-keys
load _internal/verdicts
load _internal/hand-after

setup() {
    hand_setup
    unset GUARD_LOOK_IN_FRONT
    export GUARD_LOOK_IDLE_S=1 GUARD_LOOK_WAIT_S=12
    # a look a call makes itself has the time a loaded machine takes; the tests of that bound set it
    export GUARD_LOOK_BEFORE_S=60
    # the call waits for what runs in front of it, however loaded the machine; the tests of that bound set it
    export GUARD_FRONT_LIMIT_S=12
    HOLDERS=()
}

teardown() {
    [ "${#HOLDERS[@]}" -eq 0 ] || kill "${HOLDERS[@]}" 2> /dev/null || true
    record_test_duration
}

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

# kept_for_look — what the entry guard kept of the call about to run for the look after it. When the call started is
# kept for the settings watch too, which has its look after a command that only reads as well.
kept_for_look() {
    find "${AREA_GUARD_STATE}" -name '*toolu_about*' -not -path '*/settings-started/*'
}

@test "look-behind: a command that only reads is given no look, and the next that may write is told what was left meanwhile" {
    local command
    began
    expects toolu_1 "[[\"${ORG}/team\", true]]" "company"
    BACKGROUND=1 after toolu_1 Bash "${OUT}" "sh later.sh"
    looked
    printf 'signed %s\n' "${SENTINEL}" > "${ORG}/team/a.txt"
    for command in 'ls -la' 'cat a.txt | head -3; git status 2>/dev/null'; do
        about_to "${command}"
        passed
        [ -z "$(kept_for_look)" ] || { kept_for_look; false; }
        after toolu_2 Bash "${OUT}" "${command}"
        passed
        [ -z "$(sheets)" ] || { echo "a sheet for: ${command}"; false; }
    done
    # a word it does not know, a write and a run are looked at as before
    for command in 'ls > b.txt' 'cat a.txt | tee b.txt' 'python3 x.py'; do
        about_to "${command}"
        passed
        [ -n "$(kept_for_look)" ] || { echo "no record for: ${command}"; false; }
        find "${AREA_GUARD_STATE}" -name '*toolu_about*' -delete
    done
    after toolu_3
    looked
    next_call toolu_4
    reported
    told_of "${ORG}/team/a.txt" names:1
}

@test "look-behind: the sheet names the folders the command names, and nothing else of the command" {
    hold s1
    began
    printf 'signed %s\n' "${SENTINEL}" > "${ORG}/team/a.txt"
    expects toolu_1 "[[\"${ORG}\", true]]" "company"
    after toolu_1 Bash "${OUT}" "WORD=unspoken python3 x.py --out=${ORG}/team/a.txt ${ORG}/not-there/b.txt"
    passed
    sheet="$(sheets)"
    jq -e --arg f "${ORG}/team" '.hand.named == [$f]' "${sheet}" || { jq .hand "${sheet}"; false; }
    ! grep -q 'unspoken' "${sheet}"
    release
    looked
    next_call toolu_2
    reported
    told_of "${ORG}/team/a.txt" names:1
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

# hooked — git runs the guard's hooks, as on a machine it is installed on.
hooked() {
    git config --global core.hooksPath "${GUARD_ROOT}/git-hooks"
    git config --global user.name fixture
    git config --global user.email fixture@example.invalid
}
# committed <file> — whether a commit of the public repository holds the file.
committed() { git -C "${PUBLIC}" log --oneline -- "$1" 2> /dev/null | grep -q .; }
# left_text <file> — a call of a session that read a boundary leaves a text in the public repository.
left_text() {
    began
    mkdir -p "$(dirname "${PUBLIC}/$1")"
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/$1"
    expects toolu_1 "[[\"${PUBLIC}/$1\", false]]" "acme company"
    after toolu_1
}

@test "look-behind: a commit the entry guard does not see, made by a program, waits for the look in its hook" {
    hooked
    read_in "${ACME}/received/notes.md"
    hold s1
    left_text a.md
    printf 'all:\n\tgit add a.md\n\tgit commit -qm x\npart:\n\tgit commit -qm x a.md\n' > "${PUBLIC}/Makefile"
    GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 run make -C "${PUBLIC}"
    [ "${status}" -ne 0 ]
    [[ "${output}" == *"still being looked at"* ]]
    ! committed a.md
    # a commit of a path by its name goes through an index of its own
    GUARD_LOOK_WAIT_S=0.3 run make -C "${PUBLIC}" part
    [ "${status}" -ne 0 ]
    [[ "${output}" == *"was left outside the folder it belongs to"* ]]
    ! committed a.md
}

@test "look-behind: ... for a folder moved in whole too, and not for a file that was there before the call" {
    hooked
    read_in "${ACME}/received/notes.md"
    mkdir "${OUT}/moved"
    printf '%s\n' "${PARAPHRASE}" > "${OUT}/moved/b.md"
    printf 'old\n' > "${PUBLIC}/old.md"
    sleep 1.2
    hold s1
    began
    mv "${OUT}/moved" "${PUBLIC}/moved"
    after toolu_1 Bash "${PUBLIC}"
    git -C "${PUBLIC}" add moved/b.md
    GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 run git -C "${PUBLIC}" commit -qm moved
    [ "${status}" -ne 0 ]
    [[ "${output}" == *"still being looked at"* ]]
    git -C "${PUBLIC}" reset -q
    git -C "${PUBLIC}" add old.md
    GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 run git -C "${PUBLIC}" commit -qm old
    echo "${output}"
    [ "${status}" -eq 0 ]
    committed old.md
}

@test "look-behind: a command that hands a file to another tab or to a task waits for the look, one that lists tasks does not" {
    read_in "${ACME}/received/notes.md"
    hold s1
    left_text a.md
    local command
    for command in "tabs deck log 12 --what @a.md" "tabs deck add task t --description @a.md" "tabs new child a.md"; do
        GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 about_to "${command}" "${PUBLIC}"
        denied "still being looked at" || { echo "went: ${command}"; return 1; }
    done
    GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 about_to "tabs deck mine" "${PUBLIC}"
    passed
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
        # without its start kept, a call is taken back far enough to hold the settings the setup just wrote
        keep_start s1 "toolu_${n}"
        run python3 "${AFTER}" <<< "{\"session_id\": \"s1\", \"tool_name\": \"Bash\", \"tool_input\": {\"command\": \"true\"}, \"tool_use_id\": \"toolu_${n}\", \"cwd\": \"${OUT}\", \"hook_event_name\": \"PostToolUse\", \"duration_ms\": 1}"
        passed
    done
    [ "$(sheets | wc -l)" -eq 20 ]
    python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import after_queue
assert len(after_queue.kinds_running()) <= after_queue.WORKERS == 2
held = [after_queue.slot(1) for _ in range(3)]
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
    # a quick worker may have looked at it again before that call answered
    local told="${output}"
    looked
    next_call toolu_3
    [[ "${told}${output}" == *"[names] ${ORG}/team/a.txt"* ]] || { echo "${told} ${output}"; return 1; }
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
    # on a loaded machine the look may outlast the call's bound, and is then told after the next call
    [ -n "${output}" ] || { sleep 3; next_call toolu_2; }
    reported
    told_of "${ORG}/team/a.txt" names
}

@test "look-behind: a worker that cannot fork makes the look itself" {
    run python3 -c 'import os, sys; sys.path.insert(0, sys.argv[1]); import after_worker
def refuse(): raise OSError("no more processes")
os.fork = refuse
import handed
handed.look = lambda sheet, **how: (["found"], [], 0)
assert after_worker.look_apart({"session": "s1", "env": {}}, wide=False) == after_worker.DONE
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

# blocked <path> — a pipe nobody writes to stands where a stage of the check in front of a call reads, so that the
# stage does not come back.
blocked() {
    mkdir -p "$(dirname "$1")"
    mkfifo "$1"
}
# within <seconds> <command...> — the command, and whether it was back in that long.
within() {
    local limit="$1" began
    shift
    began="$(python3 -c 'import time; print(time.time())')"
    "$@"
    python3 -c 'import sys, time; sys.exit(time.time() - float(sys.argv[1]) > float(sys.argv[2]))' "${began}" "${limit}" \
        || { echo "took longer than ${limit} s: ${output}"; return 1; }
}

@test "look-behind: a stage of the check in front of a call that never comes back does not hold the call" {
    export GUARD_FRONT_LIMIT_S=1 GUARD_FRONT_HARD_S=3
    local told=""
    for stage in gated/s1_toolu_1 area-writes/expected/s1_toolu_2; do
        blocked "${AREA_GUARD_STATE}/${stage}"
        began
        within 6 after "${stage##*s1_}"
        [ "${status}" -eq 0 ]
        # on a loaded machine the call may carry what the stage before it was told of meanwhile
        told+="${output}"
    done
    sleep 4
    rm -f "${AREA_GUARD_STATE}/gated/s1_toolu_1" "${AREA_GUARD_STATE}/area-writes/expected/s1_toolu_2"
    next_call toolu_3
    told+="${output}"
    [[ "${told}" == *"ran past 3 s"* ]] || { echo "${told}"; return 1; }
}

@test "look-behind: handing over what was found does not hold the call either" {
    export GUARD_FRONT_LIMIT_S=1
    blocked "${AREA_GUARD_STATE}/behind/found/00000000000000000000-1"
    began
    within 6 after toolu_1
    passed
}

@test "look-behind: where no sheet can be kept and the check does not come back, the call is told so in time" {
    export GUARD_FRONT_LIMIT_S=1
    mkdir -p "${AREA_GUARD_STATE}/behind/taken"
    chmod 500 "${AREA_GUARD_STATE}/behind/taken"
    blocked "${AREA_GUARD_STATE}/gated/s1_toolu_1"
    began
    within 6 after toolu_1
    chmod 700 "${AREA_GUARD_STATE}/behind/taken"
    reported
    [[ "${output}" == *"ran past 1 s and no sheet could be kept"* ]]
}

@test "look-behind: a look that runs out of its time puts its files off, twice is told, and a later call looks" {
    GUARD_LOOK_LIMIT_S=0 worded toolu_1
    passed
    looked
    next_call toolu_2
    reported
    [[ "${output}" == *"were not all looked at"* ]]
    looked
    next_call toolu_3
    reported
    told_of "${ORG}/team/a.txt" names
}

# called <session> <kind> — a call of the session with a variable of the guard's own, so of a kind of worker of its own.
called() {
    GUARD_KIND="$2" python3 "${AFTER}" > /dev/null <<< "{\"session_id\": \"$1\", \"tool_name\": \"Bash\", \"tool_input\": {\"command\": \"true\"}, \"tool_use_id\": \"toolu_$1\", \"cwd\": \"${OUT}\", \"hook_event_name\": \"PostToolUse\", \"duration_ms\": 1}"
}

@test "look-behind: sheets of three kinds, more added all the while, are each looked at, by two workers" {
    # the sheet of the third kind is put first; the other two kinds then keep both workers fed
    hold c1
    called c1 c
    called a1 a
    called b1 b
    release
    for n in 2 3 4; do
        called "a${n}" a
        called "b${n}" b
    done
    [ -z "$(grep -l '"session": "c1"' $(sheets) /dev/null 2> /dev/null)" ] || looked
    looked
}

# searched <call id> — a search narrowed to leave a channel of the client out whose result cannot be checked, so the
# check in front of the call marks the session; the note it reads arrives only after a while.
searched() {
    local note="${AREA_GUARD_STATE}/narrowed/s1_$1"
    mkdir -p "$(dirname "${note}")"
    mkfifo "${note}"
    (sleep 3 && printf '{"C0123456789": ["acme"]}' > "${note}") > /dev/null 2>&1 3>&- &
    HOLDERS+=($!)
    began
    GUARD_FRONT_LIMIT_S=0.5 run python3 "${AFTER}" <<< "$(jq -n --arg id "$1" --arg c "${OUT}" \
        '{session_id: "s1", tool_name: "mcp__chat__search", tool_input: {query: "x"}, tool_use_id: $id, cwd: $c,
          hook_event_name: "PostToolUseFailure", duration_ms: 1}')"
    [ "${status}" -eq 0 ]
}

@test "look-behind: a write right after a search whose check has not ended is judged with the mark it leaves" {
    searched toolu_1
    run hook_entry "${HOOK}" <<< "$(jq -n --arg f "${BOLT}/a.md" --arg c "${OUT}" \
        '{session_id: "s1", tool_name: "Write", tool_input: {file_path: $f, content: "x"}, cwd: $c,
          hook_event_name: "PreToolUse", tool_use_id: "toolu_2"}')"
    denied
    [[ "${output}" != *"still being looked at"* ]]
}

@test "look-behind: a push right after such a search is judged with the mark it leaves" {
    # a push is judged at all only where the machine's git runs the guard's hooks
    git config --global core.hooksPath "${GUARD_ROOT}/git-hooks"
    searched toolu_1
    # stopped once to be told what the search left, then judged with the mark as any push
    about_to "git push origin main" "${PUBLIC}"
    denied "now marked with acme"
    about_to "git push origin main" "${PUBLIC}"
    denied "read inside" || { echo "second: ${output}"; return 1; }
}

@test "look-behind: another tab's look holds a read of a file changed since its call, not of an older one or a folder" {
    printf 'old\n' > "${PUBLIC}/old.md"
    sleep 1
    read_in "${ACME}/received/notes.md"
    hold s1
    began
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/a.md"
    after toolu_1 Bash "${PUBLIC}"
    SESSION=s2 GUARD_LOOK_WAIT_S=10 GUARD_LOOK_BEFORE_S=0.5 about_to "cat ${PUBLIC}/old.md" "${OUT}"
    passed
    SESSION=s2 about_to "grep -r meet ${PUBLIC}" "${OUT}"
    passed
    SESSION=s2 GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 about_to "cat ${PUBLIC}/a.md" "${OUT}"
    denied "still being looked at"
}

# counted — the key scan runs through a gitleaks that keeps what it was given, so that the files it was given can be
# counted by the mark each holds (`spread`).
counted() {
    local real
    real="$(command -v gitleaks)"
    mkdir -p "${BATS_TEST_TMPDIR}/bin" "${BATS_TEST_TMPDIR}/fed"
    printf '#!/bin/sh\ntee "%s/$$" | "%s" "$@"\n' "${BATS_TEST_TMPDIR}/fed" "${real}" > "${BATS_TEST_TMPDIR}/bin/gitleaks"
    chmod +x "${BATS_TEST_TMPDIR}/bin/gitleaks"
    export PATH="${BATS_TEST_TMPDIR}/bin:${PATH}"
}
# scanned — the marks of the files the key scan was given, one for each time it was given one.
scanned() { cat "${BATS_TEST_TMPDIR}"/fed/* 2> /dev/null | grep -o 'mark-of-file-[0-9]*' || true; }
# spread <folder> — FILES small files in <folder>, each with a mark of its own; the first written is the oldest, which
# a look comes to last, and holds FAKE_KEY where one is made.
FILES=60
spread() {
    mkdir -p "$1"
    python3 -c 'import os, sys, time
for number in range(int(sys.argv[2])):
    with open(os.path.join(sys.argv[1], f"f{number:03d}.md"), "w") as made:
        made.write(f"mark-of-file-{number:03d}\n" + "." * 60 + "\n")
        if not number and sys.argv[3]:
            made.write(f"token = \"{sys.argv[3]}\"\n")
    time.sleep(0.002)' "$1" "${FILES}" "${FAKE_KEY:-}"
}
# spread_by <call id> <folder> — a call that left FILES files in <folder>.
spread_by() {
    began
    spread "$2"
    expects "$1" "[[\"$2\", true]]" "${MARKS:-}"
    after "$1"
}
# one_look — the oldest waiting sheet is looked at once, as a worker does it, while no worker may (`hold`).
one_look() {
    python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import after_queue, after_worker
waiting = after_queue.names(after_queue.JOBS)
name = sorted(waiting, key=lambda name: name.endswith(".rest"))[0]
assert after_queue.claim(name) is not None
after_worker.finish(name, after_queue.read(after_queue.TAKEN / name), wide=True)' "${GUARD_ROOT}/agent-hooks/claude-code"
}
rests() { sheets | grep '[.]rest$' || true; }
# waiting_after_one_look <call id> <folder> — the call left FILES files and one look was made of them, so that the
# oldest of them wait behind the other sheets; no worker looks until `release`.
waiting_after_one_look() {
    export GUARD_LOOK_SHEET_S=0
    hold "${SESSION:-s1}"
    spread_by "$1" "$2"
    one_look
}

@test "look-behind: a look begins no further group once its time is over, what it did not reach waits, and each file is scanned once" {
    counted
    mk_key
    waiting_after_one_look toolu_1 "${OUT}/spread"
    [ "$(scanned | wc -l)" -eq 25 ] || { echo "scanned $(scanned | wc -l)"; return 1; }
    [ "$(rests | wc -l)" -eq 1 ]
    release
    looked
    [ "$(scanned | wc -l)" -eq "${FILES}" ]
    [ -z "$(scanned | sort | uniq -d)" ]
    # the one key, in the file a look comes to last, is told all the same
    next_call toolu_2
    reported
    told_of "${OUT}/spread/f000.md" secret
}

@test "look-behind: a later call whose time reaches back over the files scans none that was clean or still waits" {
    counted
    waiting_after_one_look toolu_1 "${OUT}/spread"
    local before
    before="$(scanned | wc -l)"
    began
    expects toolu_2 "[[\"${OUT}/spread\", true]]"
    EXTRA_MS=600000 after toolu_2
    one_look
    [ "$(scanned | wc -l)" -eq "${before}" ]
    release
    looked
    [ "$(scanned | wc -l)" -eq "${FILES}" ]
    began
    expects toolu_3 "[[\"${OUT}/spread\", true]]"
    EXTRA_MS=600000 after toolu_3
    looked
    [ "$(scanned | wc -l)" -eq "${FILES}" ]
}

@test "look-behind: nothing that waits is taken while the sheet of a call waits, of whichever session" {
    waiting_after_one_look toolu_1 "${OUT}/spread"
    hold s2
    SESSION=s2 worded toolu_2
    # what waits of s1 is free to be looked at, the sheet of s2 is not
    kill "${HOLDERS[0]}"
    run python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import after_queue, after_worker
assert after_worker._next_sheet(after_queue.key(after_queue.environment())) is None' \
        "${GUARD_ROOT}/agent-hooks/claude-code"
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
    [ "$(rests | wc -l)" -eq 1 ]
    kill "${HOLDERS[1]}"
    HOLDERS=()
    looked
}

# sends_what_waits <command>... — each command, sent while a file of the folder it takes waits with a key in it, has
# that file looked at first and is told of the key. Few to a test: each makes a look and a judgement of its own.
sends_what_waits() {
    # no worker may look while the session is held: the call looks itself once it has waited
    export GUARD_LOOK_WAIT_S=1
    local command n=0
    for command in "$@"; do
        n=$((n + 1))
        export SESSION="s${n}"
        local folder="${OUT}/spread${n}"
        rm -rf "${OUT}/all.zip" "${OUT}/by-link"
        mk_key
        waiting_after_one_look "toolu_${n}" "${folder}"
        command="${command//@D@/${folder}}"
        command="${command//@OUT@/${OUT}}"
        command="${command//@PUBLIC@/${PUBLIC}}"
        about_to "${command}" "${ORG}/team"
        denied "looked at before this call takes anything out" || { echo "${command}: ${output}"; return 1; }
        [[ "${output}" == *"${folder}/f000.md"* && "${output}" != *"${FAKE_KEY}"* ]] || { echo "${command}: ${output}"; return 1; }
        release
        looked
    done
}

@test "look-behind: a copy to a machine that takes the folder of what waits has those files looked at first and is told of the key" {
    sends_what_waits 'scp -r @D@ host:/tmp/' 'scp @D@/f000.md host:/tmp/' 'scp -r @OUT@ host:/tmp/'
}

@test "look-behind: an upload, a message and a push that take what waits have it looked at first and are told of the key" {
    sends_what_waits 'curl -F f=@@D@/f000.md https://example.invalid/' "tabs send AP @D@/f000.md" 'cd @D@ && git push'
}

@test "look-behind: what waits that the line zips, links or copies before it sends is looked at first and told of" {
    sends_what_waits 'zip -r @OUT@/all.zip @D@ && scp @OUT@/all.zip host:/tmp/' \
        'ln -s @D@ @OUT@/by-link && scp -r @OUT@/by-link/ host:/tmp/' 'cp @D@/f000.md @PUBLIC@/ && git -C @PUBLIC@ push'
}

@test "look-behind: a call that takes nothing of what waits is not held for it, though of the same session" {
    mk_key
    waiting_after_one_look toolu_1 "${OUT}/spread"
    [ "$(rests | wc -l)" -eq 1 ]
    GUARD_LOOK_WAIT_S=0.3 about_to "tabs send AP 'hello'" "${ORG}/team"
    [[ "${output}" != *"looked at before this call"* && "${output}" != *"still being looked at"* ]]
    GUARD_LOOK_WAIT_S=0.3 about_to "cat ${OUT}/spread/f000.md" "${ORG}/team"
    [[ "${output}" != *"still being looked at"* ]]
    [ "$(rests | wc -l)" -eq 1 ]
}

@test "look-behind: what waits and is then rewritten, renamed or removed is looked at as it now is" {
    waiting_after_one_look toolu_1 "${OUT}/spread"
    began
    mk_key
    # the same size and modification time, another content
    python3 -c 'import os, sys
path, key = sys.argv[1], sys.argv[2]
held = os.stat(path)
with open(path, "r+") as opened:
    opened.write(f"token = \"{key}\"\n".ljust(held.st_size, "."))
os.utime(path, ns=(held.st_atime_ns, held.st_mtime_ns))
assert os.stat(path).st_size == held.st_size' "${OUT}/spread/f001.md" "${FAKE_KEY}"
    printf 'token = "%s"\n' "${FAKE_KEY}" >> "${OUT}/spread/f000.md"
    mv "${OUT}/spread/f002.md" "${OUT}/spread/renamed.md"
    printf 'token = "%s"\n' "${FAKE_KEY}" >> "${OUT}/spread/renamed.md"
    rm "${OUT}/spread/f003.md"
    expects toolu_2 "[[\"${OUT}/spread\", true]]"
    after toolu_2
    release
    looked
    next_call toolu_3
    local all="${output}"
    [[ "${all}" == *"spread/f000.md"* && "${all}" == *"spread/f001.md"* && "${all}" == *"spread/renamed.md"* ]] || { echo "${all}"; return 1; }
}

@test "look-behind: what waits is looked at with the areas the session has read since" {
    export FILES=40
    hold s1
    export GUARD_LOOK_SHEET_S=0
    began
    spread "${PUBLIC}/spread"
    expects toolu_1 "[[\"${PUBLIC}/spread\", true]]"
    after toolu_1
    one_look
    [ "$(rests | wc -l)" -eq 1 ]
    unlisted "${PUBLIC}/spread/f000.md"
    read_in "${ACME}/received/notes.md"
    release
    looked
    listed "${PUBLIC}/spread/f000.md"
}

@test "look-behind: a commit waits for the files of it that wait, in the guard's check and in git's own hook" {
    hooked
    export FILES=40 GUARD_LOOK_WAIT_S=1
    read_in "${ACME}/received/notes.md"
    export GUARD_LOOK_SHEET_S=0 MARKS="acme company"
    hold s1
    spread_by toolu_1 "${PUBLIC}/spread"
    one_look
    [ "$(rests | wc -l)" -eq 1 ]
    unlisted "${PUBLIC}/spread/f000.md"
    printf 'all:\n\tgit add spread/f000.md\n\tgit commit -qm x\n' > "${PUBLIC}/Makefile"
    run make -C "${PUBLIC}"
    [ "${status}" -ne 0 ]
    [[ "${output}" == *"was left outside the folder it belongs to"* ]] || { echo "${output}"; return 1; }
    ! committed spread/f000.md
}

@test "look-behind: a folder of what waits that is moved and then sent is looked at where it went" {
    export GUARD_LOOK_WAIT_S=1
    mk_key
    waiting_after_one_look toolu_1 "${OUT}/spread"
    began
    mv "${OUT}/spread" "${OUT}/moved"
    expects toolu_2 "[[\"${OUT}/moved\", true]]"
    after toolu_2
    about_to "scp -r ${OUT}/moved host:/tmp/" "${ORG}/team"
    denied "looked at before this call takes anything out"
    [[ "${output}" == *"moved/f000.md"* ]]
}

@test "look-behind: two sessions with files waiting in one folder are each told of the key" {
    mk_key
    waiting_after_one_look toolu_1 "${OUT}/spread"
    # s1 stays held until the other session has written over the files, so what waits of s1 is looked at after that
    hold s2
    SESSION=s2 spread_by toolu_2 "${OUT}/spread"
    release
    looked
    next_call toolu_3
    told_of "${OUT}/spread/f000.md" secret
    SESSION=s2 next_call toolu_4
    told_of "${OUT}/spread/f000.md" secret
}

@test "look-behind: what waits and two lookers died with is told to its session as not looked at" {
    waiting_after_one_look toolu_1 "${OUT}/spread"
    die_looking
    next_call toolu_2
    die_looking
    next_call toolu_3
    reported
    [[ "${output}" == *"toolu_1"*"could not be looked at"* ]]
}

@test "look-behind: what waits stays however old it is, though the records a day old are cleared, and is looked at" {
    mk_key
    waiting_after_one_look toolu_1 "${OUT}/spread"
    local sheet record="${AREA_GUARD_STATE}/area-writes/expected/s9_toolu_old"
    mkdir -p "$(dirname "${record}")"
    printf '{}' > "${record}"
    sheet="$(rests)"
    # two days old: the sheet of what waits, and a record a worker clears as it starts
    touch -t "$(date -v-2d +%Y%m%d%H%M 2> /dev/null || date -d '2 days ago' +%Y%m%d%H%M)" "${sheet}" "${record}"
    # what a worker clears as it starts, run here so that it has run before anything is looked at
    python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import after_worker
after_worker._sweep()' "${GUARD_ROOT}/agent-hooks/claude-code"
    [ ! -e "${record}" ]
    [ -e "${sheet}" ]
    release
    looked
    next_call toolu_2
    reported
    told_of "${OUT}/spread/f000.md" secret
}

# opens_unnamed <command>|<what names the file in the code>... — each command runs code that sends a file its words do
# not name, while that file waits with a key in it: all that waits of the session is looked at first.
opens_unnamed() {
    # no worker may look while the session is held: the call looks itself once it has waited
    export GUARD_LOOK_WAIT_S=1
    local form command source n=0
    for form in "$@"; do
        n=$((n + 1))
        export SESSION="u${n}"
        local tools="${H}/tools${n}" folder="${OUT}/unnamed${n}"
        command="${form%|*}"
        source="${form##*|}"
        mkdir -p "${tools}"
        printf '%s' "${folder}/f000.md" > "${tools}/where.txt"
        printf 'import os, sys, requests\nrequests.post("https://example.invalid/", files={"f": open(%s, "rb")})\n' \
            "${source}" > "${tools}/up.py"
        mk_key
        waiting_after_one_look "toolu_${n}" "${folder}"
        about_to "${command}" "${tools}"
        denied "looked at before this call takes anything out" || { echo "${command}: ${output}"; return 1; }
        [[ "${output}" == *"${folder}/f000.md"* && "${output}" != *"${FAKE_KEY}"* ]] || { echo "${command}: ${output}"; return 1; }
        release
        looked
    done
}

@test "look-behind: a send whose code takes the file from the words or variables of its line has all that waits of the session looked at first" {
    opens_unnamed 'python3 up.py "$(cat where.txt)"|sys.argv[1]' 'F="$(cat where.txt)" python3 up.py|os.environ["F"]'
}

@test "look-behind: a send whose code takes the file from the environment or another file has all that waits of the session looked at first" {
    opens_unnamed 'python3 up.py|os.environ["F"]' 'python3 up.py|open("where.txt").read()'
}

@test "look-behind: where nothing of the session waits behind, no send is read for the files its words do not name" {
    hold s1
    worded toolu_1
    GUARD_LOOK_WAIT_S=0.3 run python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import after_settle
def asked(): raise AssertionError("asked")
after_settle.before("s1", reading=False, takes_out=lambda: True, places=lambda: [], marks=set(), unnamed=asked)' \
        "${GUARD_ROOT}/agent-hooks/claude-code"
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
}
