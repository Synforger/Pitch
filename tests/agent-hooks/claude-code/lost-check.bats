#!/usr/bin/env bats
# agent-hooks/claude-code/{handed,after_queue,after_worker,hand_after}.py — a check after a call that is killed before
# it has handed its looks over, as one is when its conversation is closed and opened anew, is made again by a later
# call. Only one that cannot be made again is told as not made.

load ../../_internal/helpers
load _internal/verdicts
load _internal/hand-after
load _internal/look-behind

setup() {
    hand_setup
    unset GUARD_LOOK_IN_FRONT
    export GUARD_LOOK_IDLE_S=1 GUARD_LOOK_WAIT_S=0.3
    export GUARD_LOOK_BEFORE_S=60
    export GUARD_FRONT_LIMIT_S=12
    HOLDERS=()
    WORDED="${ORG}/team/left.txt"
    ALL=""
}

teardown() {
    [ "${#HOLDERS[@]}" -eq 0 ] || kill "${HOLDERS[@]}" 2> /dev/null || true
    record_test_duration
}

# killed <marked|noted|handed> <call id> — the check after a call that `began` is killed: right as it has said it is
# under way, before it does anything; once it has taken what was kept of the call and before it hands the looks over;
# or once it has handed them over and before it takes its mark down.
killed() {
    local event ms ended
    # the call ends here: the hook is told when, as `after` tells it
    read -r ms ended <<< "$(python3 -c 'import sys, time; now = time.time()
print(int((now - float(sys.argv[1])) * 1000) + 100, now)' "${CALL_STARTED}")"
    event="$(jq -n --arg id "$2" --arg c "${OUT}" --argjson d "${ms}" \
        '{session_id: "s1", tool_name: "Bash", tool_input: {command: "make"}, tool_response: {}, tool_use_id: $id,
          cwd: $c, hook_event_name: "PostToolUse", duration_ms: $d}')"
    keep_start s1 "$2" "${CALL_STARTED}"
    # where the look starts, as `after` sets it: a hook slow to start would else take the call to begin too late
    mkdir -p "${AREA_GUARD_STATE}"
    [ -e "${AREA_GUARD_STATE}/s1.hand" ] || printf '%s\n' "${CALL_STARTED}" > "${AREA_GUARD_STATE}/s1.hand"
    run python3 -c 'import os, signal, sys
sys.path.insert(0, sys.argv[1]); import after_found, after_queue, handed
handed.ENDED = float(sys.argv[3])
def die(*words, **named):
    os.kill(os.getpid(), signal.SIGKILL)
if sys.argv[2] == "marked":
    mark = after_queue.front_mark
    after_queue.front_mark = lambda *words: (mark(*words), die())
elif sys.argv[2] == "noted":
    handed.queued = die
else:
    after_found.keep = die
sys.exit(handed.main())' "${AFTER%/*}" "$1" "${ended}" <<< "${event}"
    local _
    for _ in $(seq 100); do python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import after_queue
sys.exit(any(after_queue.lock(after_queue.TAKEN / name) is None for name in after_queue.names(after_queue.TAKEN)))' \
        "${AFTER%/*}" && return 0; sleep 0.1; done
    echo "the check is still there"
    return 1
}

# leaves_a_word <call id> — a call writes a word of the company's list into a file of the company.
leaves_a_word() {
    began
    printf 'signed %s\n' "${SENTINEL}" > "${WORDED}"
    expects "$1" "[[\"${WORDED}\", false]]" "company"
}

# later_calls — two calls come after, and what they are told is gathered in ALL.
later_calls() {
    next_call toolu_next
    ALL+="${output}"
    looked
    next_call toolu_last
    ALL+="${output}"
    looked
}

made_again() {
    [[ "${ALL}" == *"[names] ${WORDED}"* ]] || { echo "not told: ${ALL}"; return 1; }
    [[ "${ALL}" != *"ended half way"* ]] || { echo "${ALL}"; return 1; }
    [ -z "$(sheets)" ] || { echo "left: $(sheets)"; return 1; }
}

@test "lost-check: a check killed as it began is made again by a later call, which is told what it finds" {
    leaves_a_word toolu_lost
    killed marked toolu_lost
    later_calls
    made_again
}

@test "lost-check: one killed after it read what was kept of the call is made again with the same places" {
    leaves_a_word toolu_lost
    killed noted toolu_lost
    later_calls
    made_again
}

@test "lost-check: one killed once it had handed its looks over is not told as not made" {
    leaves_a_word toolu_lost
    killed handed toolu_lost
    later_calls
    made_again
}

@test "lost-check: nothing is left kept of a call once its check ends, made in time or cut off" {
    leaves_a_word toolu_made
    next_call toolu_made
    looked
    leaves_a_word toolu_cut
    run python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import handed, hand_after
def late(sheet):
    raise handed._Late
handed.queued = late
try:
    handed.front({"session_id": "s1", "tool_name": "Bash", "tool_input": {"command": "make"}, "tool_use_id": "toolu_cut",
                  "cwd": sys.argv[2], "duration_ms": 500}, "s1")
except handed._Late:
    pass
sys.exit(any(hand_after._expected_file("s1", call).exists() for call in ("toolu_made", "toolu_cut")))' \
        "${AFTER%/*}" "${OUT}"
    [ "${status}" -eq 0 ] || { echo "${output}"; false; }
}

@test "lost-check: a command right after the killed check is not refused for good" {
    leaves_a_word toolu_lost
    killed marked toolu_lost
    # a call is refused where what it waits for does not come in this time
    export GUARD_LOOK_BEFORE_S=8
    about_to "make"
    passed || { echo "${output}"; false; }
}

# mended <python> — what the mark of the killed check says is changed by the statement, on `sheet`.
mended() {
    python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "$1" <<'PY'
import sys

sys.path.insert(0, sys.argv[1])
import after_queue
import private_files

(name,) = after_queue.names(after_queue.TAKEN)
sheet = after_queue.read(after_queue.TAKEN / name)
exec(sys.argv[2])
private_files.write(after_queue.TAKEN / name, after_queue._written(sheet))
PY
}

@test "lost-check: one that was made again and is lost once more is told as not made" {
    leaves_a_word toolu_lost
    killed marked toolu_lost
    mended 'sheet["tries"] = after_queue.TRIES - 1'
    later_calls
    [[ "${ALL}" == *"(toolu_lost, in ${OUT}) could not be looked at: the check ended half way"* ]] || { echo "${ALL}"; false; }
}

@test "lost-check: a mark that does not keep the call is told as not made" {
    leaves_a_word toolu_lost
    killed marked toolu_lost
    mended 'sheet["event"].pop("ended_at", None)'
    later_calls
    [[ "${ALL}" == *"(toolu_lost, in ${OUT}) could not be looked at: the check ended half way"* ]] || { echo "${ALL}"; false; }
}
