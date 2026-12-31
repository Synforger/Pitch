#!/usr/bin/env bats
# _common/trials.py — the checks on trial: what a machine says of them, and the record they keep.
#
# The settings and the state are fixtures under $BATS_TEST_TMPDIR.

load ../_internal/helpers

setup() {
    export GUARD_CONFIG_DIR="${BATS_TEST_TMPDIR}/guard-config"
    export AREA_GUARD_STATE="${BATS_TEST_TMPDIR}/state/marks"
    export PYTHONPATH="${GUARD_ROOT}/_common"
    RECORDS="${BATS_TEST_TMPDIR}/state/trials/same-files.jsonl"
    mkdir -p "${GUARD_CONFIG_DIR}"
}

# py <program> [arg...] — run it with the module imported as `trials`.
py() {
    local program="$1"
    shift
    run python3 -c "import sys, trials
${program}" "$@"
}

# mode_is <check> <mode> — what the machine's setting makes of the check.
mode_is() {
    py 'print(trials.load_mode(sys.argv[1])[0])' "$1"
    [ "$status" -eq 0 ]
    [ "$output" = "$2" ]
}

# keep <answer> <push> [path...] — one judgement of one push.
keep() {
    py 'trials.add_record("same-files", answer=sys.argv[1], paths=sys.argv[3:], seconds=0.25,
                          error=None, push=sys.argv[2])' "$@"
    [ "$status" -eq 0 ]
}

@test "trials: with no setting, or no line for it, a check on trial records only" {
    mode_is same-files record
    printf '# nothing yet\n\n' > "${GUARD_CONFIG_DIR}/trials.txt"
    mode_is same-files record
    printf '# counted\n  same-files   stop\n' > "${GUARD_CONFIG_DIR}/trials.txt"
    mode_is same-files stop
    printf 'same-files record\n' > "${GUARD_CONFIG_DIR}/trials.txt"
    mode_is same-files record
}

@test "trials: a check that is not on trial stops, whatever the setting says" {
    printf 'corpus-scan record\n' > "${GUARD_CONFIG_DIR}/trials.txt"
    mode_is corpus-scan stop
    printf 'same-files record\n' > "${GUARD_CONFIG_DIR}/trials.txt"
    mode_is corpus-scan stop
}

@test "trials: ending a trial is taking its line out of the list: it then stops with no setting" {
    py 'trials.ON_TRIAL = ()
print(trials.load_mode("same-files")[0])'
    [ "$output" = stop ]
}

@test "trials: a bad line is told by its number, and its words are not repeated" {
    printf 'same-files record\nacme-secret record\n' > "${GUARD_CONFIG_DIR}/trials.txt"
    run python3 "${GUARD_ROOT}/_common/trials.py" settings
    [ "$status" -eq 0 ]
    [ "$output" = "${GUARD_CONFIG_DIR}/trials.txt: line 2 names no check on trial, so every check on trial stops" ]
    mode_is same-files stop
    printf 'same-files stop\n' > "${GUARD_CONFIG_DIR}/trials.txt"
    run python3 "${GUARD_ROOT}/_common/trials.py" settings
    [ -z "$output" ]
}

@test "trials: a setting that cannot be taken as written makes a check on trial stop" {
    local lines
    for lines in 'same-files watch' 'same-files' 'same-files record now' $'same-files record\nsame-files record'; do
        printf '%s\n' "${lines}" > "${GUARD_CONFIG_DIR}/trials.txt"
        mode_is same-files stop
    done
    rm "${GUARD_CONFIG_DIR}/trials.txt"
    mkdir "${GUARD_CONFIG_DIR}/trials.txt"
    run python3 "${GUARD_ROOT}/_common/trials.py" settings
    [[ "$output" == *"trials.txt: it cannot be read ("*"), so every check on trial stops" ]]
    mode_is same-files stop
    rmdir "${GUARD_CONFIG_DIR}/trials.txt"
    ln -s "${BATS_TEST_TMPDIR}/gone" "${GUARD_CONFIG_DIR}/trials.txt"
    mode_is same-files stop
    # A settings folder that cannot be looked into is not one with no file.
    rm "${GUARD_CONFIG_DIR}/trials.txt"
    chmod 000 "${GUARD_CONFIG_DIR}"
    mode_is same-files stop
    chmod 700 "${GUARD_CONFIG_DIR}"
}

@test "trials: the record keeps 20 paths, counts them all and drops lines older than 30 days" {
    mkdir -p "$(dirname "${RECORDS}")"
    printf '{"at": "2000-01-01T00:00:00+00:00", "push": "old", "answer": "pass", "hits": 0, "paths": [], "seconds": 1, "error": null}\nnot a line\n' > "${RECORDS}"
    keep stop one $(seq -f 'file-%02g' 1 25)
    [ "$(grep -c . "${RECORDS}")" -eq 1 ]
    jq -e '.hits == 25 and (.paths | length) == 20 and .push == "one"' "${RECORDS}" > /dev/null
}

@test "trials: a second judgement of a push joins its line, the heavier answer kept" {
    keep stop one logo.png
    keep pass one
    keep unknown two
    [ "$(grep -c . "${RECORDS}")" -eq 2 ]
    jq -se '.[0].answer == "stop" and .[0].paths == ["logo.png"] and .[0].hits == 1 and .[0].seconds == 0.5
            and .[1].answer == "unknown"' "${RECORDS}" > /dev/null
}

@test "trials: pushes that write at the same moment each leave a whole line" {
    py 'import os
for _ in range(8):
    if os.fork() == 0:
        for turn in range(5):
            trials.add_record("same-files", answer="pass", paths=["x" * 2000], seconds=0.1,
                              error=None, push=f"{os.getpid()}.{turn}")
        os._exit(0)
failed = sum(os.wait()[1] != 0 for _ in range(8))
print(failed, len(trials.load_records("same-files")))'
    [ "$output" = "0 40" ]
    [ "$(jq -s length "${RECORDS}")" -eq 40 ]
}

@test "trials: a record another push holds is given up on, not waited for without end" {
    py 'trials.LOCK_WAIT_S = 0.1
trials.record_file("same-files").parent.mkdir(parents=True)
with trials.locked(trials.record_file("same-files").with_suffix(".lock")):
    try:
        trials.add_record("same-files", answer="pass", paths=[], seconds=0.1, error=None, push="p")
    except OSError as error:
        print(type(error).__name__)'
    [ "$output" = TimeoutError ]
    [ ! -e "${RECORDS}" ]
}
