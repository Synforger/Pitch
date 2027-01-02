#!/usr/bin/env bats
# agent-hooks/claude-code/look_clock.py (kept by after_worker.py, told by hand_after.py) — a look of a worker that
# takes long leaves one line of the seconds of its stages and of what it went through, and nothing else changes.

load ../../_internal/helpers
load _internal/verdicts
load _internal/hand-after
load _internal/look-behind

setup() {
    hand_setup
    unset GUARD_LOOK_IN_FRONT
    export GUARD_LOOK_IDLE_S=1 GUARD_LOOK_WAIT_S=12 GUARD_LOOK_BEFORE_S=60 GUARD_FRONT_LIMIT_S=12
    # every look of a worker is over this line; the test of the line sets its own
    export GUARD_LOOK_CLOCK_S=0
    HOLDERS=()
    LINES_FILE="${AREA_GUARD_STATE}/behind/looks.jsonl"
}

teardown() {
    [ "${#HOLDERS[@]}" -eq 0 ] || kill "${HOLDERS[@]}" 2> /dev/null || true
    record_test_duration
}

@test "look-clock: a look that takes longer than the line leaves one line, and one that does not leaves none" {
    GUARD_LOOK_CLOCK_S=600 worded toolu_1
    looked
    [ ! -e "${LINES_FILE}" ]
    worded toolu_2 "${ORG}/team/b.txt"
    looked
    [ "$(wc -l < "${LINES_FILE}")" -eq 1 ]
    jq -e '.kind == "look" and .put > 0 and .wall > 0 and .cpu > 0 and .words > 0 and .keys >= 0
        and .found >= 1 and .judged >= 1 and .largest_bytes > 0 and .largest_suffix == ".txt"
        and .local_commit_repos == 0 and (.longest | IN("walk", "git", "words", "keys", "copies", "told", "handed", "other"))' \
        "${LINES_FILE}" || { cat "${LINES_FILE}"; false; }
}

@test "look-clock: a line holds numbers, the names of stages and a known extension, no path, command or word" {
    # the name of the file, its extension included, is the word of the company's list
    local file="${ORG}/team/${SENTINEL}.${SENTINEL}"
    began
    printf 'signed %s\n' "${SENTINEL}" > "${file}"
    expects toolu_1 "[[\"${file}\", false]]" "company"
    after toolu_1 Bash "${OUT}" "make unspoken"
    looked
    [ "$(wc -l < "${LINES_FILE}")" -eq 1 ]
    jq -e '[to_entries[] | select(.value | type == "string") | .key] == ["kind", "largest_suffix", "longest"]
        and .largest_suffix == "other"' "${LINES_FILE}" || { cat "${LINES_FILE}"; false; }
    ! grep -qiF -e "${SENTINEL}" -e "${H}" -e team -e unspoken -e company -e toolu_ "${LINES_FILE}" \
        || { cat "${LINES_FILE}"; false; }
}

@test "look-clock: where the line cannot be written, what the look finds is told as before" {
    mkdir -p "${LINES_FILE}"
    worded toolu_1
    looked
    next_call toolu_2
    reported
    told_of "${ORG}/team/a.txt" names:1
    [ -d "${LINES_FILE}" ] && [ -z "$(ls -A "${LINES_FILE}")" ]
    # no look broke on it: one that did would be made again, and tell the same
    [ ! -s "${LINES_FILE%/*}/worker.log" ] || { cat "${LINES_FILE%/*}/worker.log"; false; }
}

@test "look-clock: a file of lines grown past its size is set aside, and the next line starts a new one" {
    mkdir -p "${LINES_FILE%/*}"
    chmod 700 "${LINES_FILE%/*}"
    head -c 1100000 /dev/zero > "${LINES_FILE}"
    printf 'the one before\n' > "${LINES_FILE}.old"
    worded toolu_1
    looked
    [ "$(wc -c < "${LINES_FILE}.old")" -eq 1100000 ]
    [ "$(wc -l < "${LINES_FILE}")" -eq 1 ]
}

@test "look-clock: the files judged because their repository holds a commit at no remote are counted" {
    git -C "${PUBLIC}" -c user.name=t -c user.email=t@example.invalid commit -q --allow-empty -m local
    began
    printf 'one\n' > "${PUBLIC}/a.md"
    printf 'two\n' > "${PUBLIC}/b.md"
    expects toolu_1 "[[\"${PUBLIC}\", true]]" ""
    after
    looked
    jq -e -s 'map(select(.local_commit_repos == 1 and .local_commit_files == 2)) | length == 1' "${LINES_FILE}" \
        || { cat "${LINES_FILE}"; false; }
}

@test "look-clock: a look a call makes itself before it takes something out is not timed" {
    hold s1
    worded toolu_1
    # no worker takes the sheet, so the entry guard looks at it in front of the send
    GUARD_LOOK_WAIT_S=0.3 about_to "tabs send AP 'hello'"
    denied "looked at before this call takes anything out"
    [ ! -e "${LINES_FILE}" ]
}

@test "look-clock: a stage inside another takes its time from the outer one" {
    run python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "${BATS_TEST_TMPDIR}" <<'PY'
import json
import pathlib
import sys
import time

sys.path.insert(0, sys.argv[1])
import look_clock

clock = look_clock.LookClock("look", None)
with clock.stage("walk"):
    time.sleep(0.05)
    with clock.stage("git"):
        time.sleep(0.3)
clock.save(pathlib.Path(sys.argv[2]))
line = json.loads((pathlib.Path(sys.argv[2]) / look_clock.LINES_NAME).read_text())
assert line["git"] >= 0.3 and line["walk"] < 0.3 and line["longest"] == "git" and line["put"] is None, line
assert abs(sum(line[name] for name in (*look_clock.STAGES, look_clock.OTHER)) - line["wall"]) < 0.01, line
PY
    [ "${status}" -eq 0 ] || { echo "${output}"; false; }
}
