#!/usr/bin/env bats
# scripts/trials.sh: one line for each check on trial, and exit 1 once one has recorded only for
# more than 3 days. And the line scripts/doctor.sh says of a trials.txt it cannot take.
#
# The settings and the state are fixtures under $BATS_TEST_TMPDIR.

load ../_internal/helpers

setup() {
    export GUARD_CONFIG_DIR="${BATS_TEST_TMPDIR}/guard-config"
    export AREA_GUARD_STATE="${BATS_TEST_TMPDIR}/state/marks"
    RECORDS="${BATS_TEST_TMPDIR}/state/trials/same-files.jsonl"
    mkdir -p "${GUARD_CONFIG_DIR}" "$(dirname "${RECORDS}")"
}

# line <hours ago> <answer> <seconds> — one push of the record, its pushed path included.
line() {
    python3 - "$@" >> "${RECORDS}" <<'PY'
import json, sys
from datetime import datetime, timedelta, timezone
at = datetime.now(timezone.utc) - timedelta(hours=float(sys.argv[1]))
print(json.dumps({"at": at.isoformat(timespec="seconds"), "push": "", "answer": sys.argv[2], "hits": 1,
                  "paths": ["site/logo.png"], "seconds": float(sys.argv[3]), "error": None}))
PY
}

report() {
    run bash "${GUARD_ROOT}/scripts/trials.sh"
}

@test "trials.sh: with no push yet it says so, and does not count days" {
    report
    [ "$status" -eq 0 ]
    [ "$output" = "trials: same-files records only, no push yet" ]
    printf 'same-files stop\n' > "${GUARD_CONFIG_DIR}/trials.txt"
    report
    [ "$output" = "trials: same-files stops, no push yet" ]
}

@test "trials.sh: counts what would have stopped and how long it took, and names no file" {
    line 60 pass 0.1
    line 50 stop 2.1
    line 2 unknown 0.3
    report
    [ "$status" -eq 0 ]
    [ "$output" = "trials: same-files records only, for 3 day(s): 1 of 3 pushes would have stopped, 1 not compared, median 0.3 s, longest 2.1 s" ]
}

@test "trials.sh: exit 1 once a check has recorded only for more than 3 days, and not when it stops" {
    line 84 pass 0.2
    report
    [ "$status" -eq 1 ]
    [ "$output" = "trials: same-files records only, for 4 day(s): 0 of 1 pushes would have stopped, 0 not compared, median 0.2 s, longest 0.2 s" ]
    printf 'same-files stop\n' > "${GUARD_CONFIG_DIR}/trials.txt"
    report
    [ "$status" -eq 0 ]
    [[ "$output" == "trials: same-files stops, for 4 day(s): "* ]]
}

@test "trials.sh: a setting that cannot be taken is said, and a record that cannot be read is not passed over" {
    printf 'same-files watch\n' > "${GUARD_CONFIG_DIR}/trials.txt"
    report
    [ "$status" -eq 0 ]
    [[ "$output" == *"trials.txt: line 1 is not "*"so every check on trial stops"* ]]
    [[ "$output" == *"trials: same-files stops, no push yet"* ]]
    mkdir "${RECORDS}"
    report
    [ "$status" -eq 2 ]
    [[ "$output" == *"trials: same-files the record cannot be read (IsADirectoryError)"* ]]
}

@test "doctor: says the line of a trials.txt it cannot take, and nothing of one it can" {
    export HOME="${BATS_TEST_TMPDIR}/home"
    mkdir -p "${HOME}"
    export GUARD_CORPUS_CACHE="${BATS_TEST_TMPDIR}/guard-cache"
    printf 'same-files watch\n' > "${GUARD_CONFIG_DIR}/trials.txt"
    run bash "${GUARD_ROOT}/scripts/doctor.sh" "${BATS_TEST_TMPDIR}"
    [[ "$output" == *"trials.txt: line 1 is not "*"so every check on trial stops"* ]]
    printf 'same-files record\n' > "${GUARD_CONFIG_DIR}/trials.txt"
    run bash "${GUARD_ROOT}/scripts/doctor.sh" "${BATS_TEST_TMPDIR}"
    [[ "$output" != *"trials.txt"* ]]
}
