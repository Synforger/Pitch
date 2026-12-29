#!/usr/bin/env bats
# A large send is judged in parts (corpus-scan.py's _internal/shared_out.py and table_lookup.py,
# scan_files.pl) and by two scans side by side (send-scan.py): what is found, where it is told and
# which refusal is given are those of the lines read one after another. The areas are the fixtures
# shared with the corpus-scan test files.

load ../../_internal/helpers
load _internal/corpus-scan

SCAN="${GUARD_ROOT}/scanners/corpus/corpus-scan.py"

# large <file> <lines> <line number>=<text>... — a file of unlike lines that hold nothing of any area,
# with the given texts at the given line numbers. 42000 lines are read by four processes.
large() {
    python3 - "$@" <<'PY'
import sys
path, count, *placed = sys.argv[1:]
lines = [f"{n},{n * 7919 % 100003},sensor,frame" for n in range(1, int(count) + 1)]
for one in placed:
    number, _, text = one.partition("=")
    lines[int(number) - 1] = text
open(path, "w", encoding="utf-8").write("\n".join(lines) + "\n")
PY
}

# told — the line numbers the scan of sent.txt named, in the order it named them.
told() { grep -o 'sent.txt:[0-9]*' <<< "${output}" | cut -d: -f2 | tr '\n' ' '; }

@test "a copy is told at its line wherever in a large send it lies, rows of code across two parts too" {
    client_code "${CODE_LINE}"
    printf '%s\n%s\n' "${CODE_LINE}" "    frames_after_offset = subtract_dark_level(calibrated, acme_dark)" \
        > "${CLIENT}/repos/pipeline/stage.py"
    git -C "${CLIENT}/repos/pipeline" add stage.py
    git -C "${CLIENT}/repos/pipeline" -c core.hooksPath=/dev/null commit -qm stage
    large "${BATS_TEST_TMPDIR}/sent.txt" 42000 \
        "1=${CLIENT_TEXT}" \
        "10500=${CODE_LINE}" "10501=    frames_after_offset = subtract_dark_level(calibrated, acme_dark)" \
        "21000=${CLIENT_JA}" "42000=noted: ${CLIENT_TEXT}"
    run python3 "${SCAN}" --text "${BATS_TEST_TMPDIR}/sent.txt" --dest-area OUTSIDE
    [ "${status}" -eq 1 ]
    [ "$(told)" = "1 10500 10501 21000 42000 " ]
}

@test "a large send with no copy in it is clean" {
    large "${BATS_TEST_TMPDIR}/sent.txt" 42000
    run python3 "${SCAN}" --text "${BATS_TEST_TMPDIR}/sent.txt" --dest-area OUTSIDE
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"clean (42000 lines"* ]]
}

@test "a phrase one area allows is taken out of a line for that area alone" {
    local other="${BATS_TEST_TMPDIR}/work/clients/other"
    mkdir -p "${other}" "${GUARD_CONFIG_DIR}/areas/other"
    printf 'the other bench reads seventeen at dawn every single morning\nevery crate of lamps is counted twice before the gate closes\n' \
        > "${other}/notes.md"
    printf 'other %s\n' "${other}" >> "${GUARD_CONFIG_DIR}/areas.txt"
    printf 'reads seventeen at dawn\nsealed-today\n' > "${GUARD_CONFIG_DIR}/areas/other/allow.txt"
    # The third line is a line of the area's only once the area's phrase is out of it.
    printf '%s\n' "${CLIENT_TEXT}" "the other bench reads seventeen at dawn every single morning" \
        "every crate of lamps is counted sealed-today twice before the gate closes" > "${BATS_TEST_TMPDIR}/sent.txt"
    run python3 "${SCAN}" --text "${BATS_TEST_TMPDIR}/sent.txt" --dest-area OUTSIDE
    [ "${status}" -eq 1 ]
    [ "$(grep -o 'sent.txt:[0-9]*: [a-z]* text' <<< "${output}" | tr '\n' ' ')" = "sent.txt:1: client text sent.txt:3: other text " ]
}

@test "a send the word list and the documents both refuse is refused by the word list alone" {
    printf 'host:demo outside\n' > "${GUARD_CONFIG_DIR}/destinations.txt"
    printf '%s %s\n' "${SENTINEL}" "${CLIENT_TEXT}" > "${BATS_TEST_TMPDIR}/sent.txt"
    run python3 "${GUARD_ROOT}/scanners/destinations/send-scan.py" --dest host:demo --text "${BATS_TEST_TMPDIR}/sent.txt"
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"(word list)"* ]]
    [[ "${output}" != *"private area"* ]]
    printf '%s\n' "${CLIENT_TEXT}" > "${BATS_TEST_TMPDIR}/sent.txt"
    run python3 "${GUARD_ROOT}/scanners/destinations/send-scan.py" --dest host:demo --text "${BATS_TEST_TMPDIR}/sent.txt"
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"text from a private area"* ]]
}

@test "a large text file read in parts names every word hit in the order of its lines" {
    large "${BATS_TEST_TMPDIR}/sent.txt" 30000 \
        "1=${SENTINEL}" "7500=a ${SENTINEL} b" "7501=${SENTINEL}" "22000=校正の${SENTINEL}を" "30000=${SENTINEL}"
    ANON_SCAN_PATHS="${BATS_TEST_TMPDIR}/sent.txt" run bash "${GUARD_ROOT}/scanners/words/anon-scan.sh"
    [ "${status}" -eq 1 ]
    [ "$(told)" = "1 7500 7501 22000 30000 " ]
    large "${BATS_TEST_TMPDIR}/sent.txt" 30000
    ANON_SCAN_PATHS="${BATS_TEST_TMPDIR}/sent.txt" run bash "${GUARD_ROOT}/scanners/words/anon-scan.sh"
    [ "${status}" -eq 0 ]
}

@test "a part of the work that ends with no answer fails the whole of it" {
    run python3 - "${GUARD_ROOT}/scanners/corpus/_internal" <<'PY'
import os, sys
sys.path.insert(0, sys.argv[1])
import shared_out
items = list(range(40))
assert shared_out.over(lambda part: [n * 2 for n in part], items, 10) == [n * 2 for n in items]
here = os.getpid()
def lost(part):
    if os.getpid() != here:
        os._exit(3)
    return part
try:
    shared_out.over(lost, items, 10)
except shared_out.Unfinished:
    print("unfinished")
PY
    [ "${status}" -eq 0 ]
    [ "${output}" = "unfinished" ]
}

@test "the prints a table holds are found whether the table is walked or searched" {
    run python3 - "${GUARD_ROOT}/scanners/corpus/_internal" <<'PY'
import sys
from array import array
sys.path.insert(0, sys.argv[1])
import table_lookup
small, large = array("Q", [3, 9]), array("Q", range(100, 1100, 2))
wanted = {3, 4, 100, 101, 1098, 2000}
print(sorted(table_lookup.held(wanted, [small, large])))
print(sorted(table_lookup.held({0, 99}, [large])), sorted(table_lookup.held(wanted, [])))
PY
    [ "${output}" = $'[3, 100, 1098]\n[] []' ]
}
