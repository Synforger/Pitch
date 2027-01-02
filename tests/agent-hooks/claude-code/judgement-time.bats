#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard.py — how long the check in front of a long command line takes, in CPU seconds,
# judged as an installed hook judges it: a folder changed into, a heredoc of Python that rewrites a file, four scripts
# run side by side and what git says of the tree after them.

bats_require_minimum_version 1.5.0

load ../../_internal/helpers
load _internal/verdicts
load _internal/hand-after

#: CPU seconds the check of the long line may take.
LIMIT_S=2.0
# the judgement is cut at 60 s by judgement_cpu.py: the wall time of the test is left room over that, so a slow check is
# told by its CPU seconds and not by the run being stopped
BATS_TEST_TIMEOUT=90

setup() {
    hand_setup
    REPO_OF_LINE="${H}/repos/template"
    git init -q "${REPO_OF_LINE}"
    mkdir -p "${REPO_OF_LINE}/src/rules"
    printf 'one two\nthree four\nfive six\n' > "${REPO_OF_LINE}/src/rules/base.md"
    python3 "${BATS_TEST_DIRNAME}/_internal/long_line_scripts.py" "${REPO_OF_LINE}"
    # the clone an installed guard runs from is compiled: compiling it is no part of a judgement
    python3 -m compileall -q "${GUARD_ROOT}/agent-hooks" "${GUARD_ROOT}/_common" "${GUARD_ROOT}/scanners" > /dev/null
}

# judged_in <command line> — sets `output` to the CPU seconds the check of the line took and what it answered.
judged_in() {
    run --separate-stderr python3 "${BATS_TEST_DIRNAME}/_internal/judgement_cpu.py" "${HOOK%/*}" "${H}" "$2" "$1"
    [ "${status}" -eq 0 ] || { echo "${stderr}"; return 1; }
}

@test "judgement time: a long line of scripts run side by side is checked within two CPU seconds" {
    local line short long answered
    line="cd ${REPO_OF_LINE}; python3 - <<'E'
from pathlib import Path
p=Path(\"src/rules/base.md\"); t=p.read_text()
for o,n in [(\"one two\",\"one 2\"),(\"three four\",\"three 4\"),(\"five six\",\"five 6\")]:
    assert t.count(o)==1,o; t=t.replace(o,n)
p.write_text(t); print(len(t.encode()),\"/ 24576\")
E
(bash .tooling/local-ci/synced-paths-check.sh 2>&1 | tail -3) & (bash .tooling/local-ci/shipped-text-check.sh 2>&1 | tail -15) & (bash src/.tooling/docs-check/docs-check.sh 2>&1 | grep -E 'FAIL|WARN|error|OK' | head -20) & (python3 .tooling/runners/select_tests.py --line 2>&1 | tail -3) & wait; git status --short; git diff | grep '^+' | grep -v '^+++' | cut -c1-600"
    judged_in "touch a.txt" short
    short="${output%% *}"
    judged_in "${line}" long
    long="${output%% *}" answered="${output##* }"
    echo "# long line ${long} s (${answered}), a short one ${short} s" >&3
    [ "${answered}" = passed ] || { echo "the long line was ${answered}, not judged to its end: ${stderr}"; return 1; }
    awk -v took="${long}" -v limit="${LIMIT_S}" 'BEGIN { exit !(took <= limit) }' \
        || { echo "the long line took ${long} s of CPU, over ${LIMIT_S}; a short line took ${short} s"; return 1; }
}
