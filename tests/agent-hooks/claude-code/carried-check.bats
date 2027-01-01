#!/usr/bin/env bats
# agent-hooks/claude-code/carried_check.py — a `tabs` send whose words tell every file it carries does not wait for
# the looks of its own session where those files, checked there and then, are held for nothing. Each test leaves a
# sheet that no worker takes, with a finding in a file the send does not carry: a send that waited is stopped to be
# told it, one that did not goes while the sheet still waits.

load ../../_internal/helpers
load ../../_internal/secret-keys
load _internal/verdicts
load _internal/hand-after
load _internal/look-behind

setup() {
    hand_setup
    unset GUARD_LOOK_IN_FRONT
    # a call that waits for a sheet no worker takes makes the look itself after this long
    export GUARD_LOOK_IDLE_S=1 GUARD_LOOK_WAIT_S=0.3
    # the check of the carried files has the time a loaded machine takes, so a call that waits did not run out of it
    export GUARD_LOOK_BEFORE_S=60 GUARD_LOOK_CARRIED_S=12
    export GUARD_FRONT_LIMIT_S=12
    HOLDERS=()
    ROUND=0
}

teardown() {
    [ "${#HOLDERS[@]}" -eq 0 ] || kill "${HOLDERS[@]}" 2> /dev/null || true
    record_test_duration
}

STOPPED_ONCE="looked at before this call takes anything out"

# waiting — a sheet of the session that no worker takes, standing at ${OUT} and ${PUBLIC}, whose look will find a
# word in FOUND_FILE, a file of its own each time.
waiting() {
    ROUND=$((ROUND + 1))
    FOUND_FILE="${ORG}/team/found-${ROUND}.txt"
    [ "${#HOLDERS[@]}" -gt 0 ] || hold s1
    began
    printf 'signed %s\n' "${SENTINEL}" > "${FOUND_FILE}"
    expects "toolu_${ROUND}" "[[\"${FOUND_FILE}\", false], [\"${PUBLIC}\", true]]" "company"
    after "toolu_${ROUND}"
}
# waited <command> — the send was held for the sheet: it is made then, and the call stopped to be told.
waited() {
    about_to "$1"
    denied "${STOPPED_ONCE}" && [[ "${output}" == *"${FOUND_FILE}"* ]] && return 0
    echo "did not wait: $1 -> ${output}"
    return 1
}
# each_waits <command>... — each is held for a sheet of its own. report.md is written after the sheet, so that the
# sheet may list it, and so is a/report.md, which a `cd a` names; linked.md, here/ and sub/ are there for the
# commands that name them.
each_waits() {
    local command
    ln -s report.md "${OUT}/linked.md"
    ln -s . "${OUT}/here"
    mkdir "${OUT}/sub" "${OUT}/a"
    for command in "$@"; do
        # the sheet of the round before would be looked at again by this one
        find "${AREA_GUARD_STATE}/behind/jobs" -type f -delete 2> /dev/null || true
        waiting
        printf 'all done\n' > "${OUT}/report.md"
        printf 'all done\n' > "${OUT}/a/report.md"
        waited "${command}"
    done
}
# went <command> — the send was let go with the sheet still waiting.
went() {
    about_to "$1"
    [[ "${output}" != *"${STOPPED_ONCE}"* && "${output}" != *"still being looked at"* && -n "$(sheets)" ]] \
        && return 0
    echo "waited: $1 -> ${output}"
    return 1
}

@test "carried-check: a report whose file is clean goes while the sheet waits, and what the sheet finds is told after" {
    waiting
    printf 'all done\n' > "${OUT}/report.md"
    went "tabs report done report.md"
    passed
    release
    looked
    next_call toolu_next
    reported
    told_of "${FOUND_FILE}" names:1
}

@test "carried-check: a send and a new child go the same way, after a cd and with their output piped" {
    waiting
    printf 'all done\n' > "${OUT}/report.md"
    local command
    mkdir "${OUT}/a"
    printf 'all done\n' > "${OUT}/a/report.md"
    for command in "tabs send AP report.md" "tabs new child report.md" \
        "cd a && tabs report done report.md 2>&1 | tail -1" \
        "cd ${OUT} && tabs report stuck ${OUT}/report.md 2>&1 | tail -1" "tabs send AP report.md 2>/dev/null"; do
        went "${command}"
    done
}

@test "carried-check: a carried file that holds a key waits as before" {
    waiting
    mk_key
    printf 'token %s\n' "${FAKE_KEY}" > "${OUT}/report.md"
    waited "tabs report done report.md"
}

@test "carried-check: a carried file that holds a word of the list waits as before" {
    waiting
    printf 'signed %s\n' "${SENTINEL}" > "${PUBLIC}/report.md"
    waited "tabs report done ${PUBLIC}/report.md"
}

@test "carried-check: a carried file that holds the text of another boundary waits as before" {
    read_in "${ACME}/received/notes.md"
    waiting
    printf '%s\n' "${CLIENT_TEXT}" > "${PUBLIC}/report.md"
    waited "tabs report done ${PUBLIC}/report.md"
}

@test "carried-check: a link, or a file under a folder that is a link, waits as before" {
    each_waits "tabs report done linked.md" \
        "tabs report done here/report.md"
}

@test "carried-check: a folder, or a file that is not there, waits as before" {
    each_waits "tabs send AP sub" \
        "tabs report done absent.md"
}

@test "carried-check: a name the shell fills in waits as before" {
    each_waits 'tabs report done "$F"' \
        'tabs send AP *.md'
}

@test "carried-check: a line that writes a file waits as before" {
    each_waits "echo more >> report.md && tabs report done report.md" \
        "tabs report done report.md > out.log"
}

@test "carried-check: a line that runs git or closes a row of the Deck waits as before" {
    each_waits "git -C ${PUBLIC} add . && tabs report done report.md" \
        "cat report.md && tabs send AP report.md && tabs deck done 5"
}

@test "carried-check: a file handed to the Deck waits as before" {
    each_waits "tabs deck set 5 --conclusion @report.md"
}

@test "carried-check: a cd that a pipe ends in another shell waits as before" {
    each_waits "cd a | cat; tabs report done report.md" \
        "cd a |& cat; tabs report done report.md"
}

@test "carried-check: a cd sent to the background waits as before" {
    each_waits "cd a & tabs report done report.md" \
        "cd a && echo x & tabs report done report.md"
}

@test "carried-check: a cd in a subshell or behind a condition waits as before" {
    each_waits "(cd a && ls); tabs report done report.md" \
        "false && cd a; tabs report done report.md"
}

@test "carried-check: a cd that may not take the folder it names waits as before" {
    each_waits "cd -P a && tabs report done report.md" \
        "cd a || tabs report done report.md"
}

@test "carried-check: a sheet whose call ran with other settings of the guard is waited for" {
    waiting
    printf 'all done\n' > "${OUT}/report.md"
    GUARD_HAND_BROAD_LIMIT_S=9 waited "tabs report done report.md"
}

@test "carried-check: a file that changes while it is checked is not sent early, nor one the check did not finish" {
    printf 'all done\n' > "${OUT}/report.md"
    run python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "${OUT}/report.md" <<'PY'
import sys
import time

sys.path.insert(0, sys.argv[1])
import after_queue
import carried_check
import hand_after

path = carried_check.Path(sys.argv[2]).resolve()
sheets = [{"env": after_queue.environment(), "marks": [], "hand": {"marks": []}}]


def passes() -> bool:
    return carried_check.passes([path], "s1", sheets, cwd=str(path.parent),
                                told=lambda: ([["tabs", "report", "done", str(path)]], []), marks=set,
                                deadline=time.monotonic() + 30)


def rewritten(*words: object) -> bool:
    path.write_text("another text\n")
    return True


def broken(*words: object) -> bool:
    raise OSError("the check broke")


for check, expected in ((lambda *words: True, True), (rewritten, False), (lambda *words: False, False),
                        (broken, False)):
    hand_after.finds_nothing = check
    assert passes() is expected, (check, expected)
print("held")
PY
    [ "${status}" -eq 0 ] && [ "${output}" = held ] || { echo "${output}"; false; }
}

# A send may not go on a check that never began: the folder is renamed as the word scan is about to start in it.
@test "carried-check: a file whose folder goes before its word scan starts is not said to hold nothing" {
    git init -q "${H}/repos/wt"
    printf 'all done\n' > "${H}/repos/wt/report.md"
    run python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "${H}/repos/wt" "${H}/repos/wt-renamed" <<'PY'
import sys
import time
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import area_after
import hand_after

tree, away = Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve()
plain = area_after.run_scan


def nothing_found() -> bool:
    return hand_after.finds_nothing([tree / "report.md"], "s1", set(), time.monotonic() + 60)


def renamed_first(*words: object, **more: object) -> object:
    tree.rename(away)
    return plain(*words, **more)


area_after.run_scan = renamed_first
assert nothing_found() is False
area_after.run_scan = plain
away.rename(tree)
assert nothing_found() is True
print("held")
PY
    [ "${status}" -eq 0 ] && [ "${output}" = held ] || { echo "${output}"; false; }
}
