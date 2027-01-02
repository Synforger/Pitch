#!/usr/bin/env bats
# tests/_internal/helpers.bash — what every test file loads: a run with a failed test ends as soon as its tests have.

load helpers

@test "helpers: a run with a failed test returns without waiting for the limit, and leaves the test's own jobs alone" {
    printf '%s\n' "load '${GUARD_ROOT}/tests/_internal/helpers'" \
        "@test \"red\" { sleep 60 > /dev/null 2>&1 3>&- & echo \"\$!\" > '${BATS_TEST_TMPDIR}/own'; false; }" \
        > "${BATS_TEST_TMPDIR}/red.bats"
    SECONDS=0
    BATS_TEST_TIMEOUT=12 run bats "${BATS_TEST_TMPDIR}/red.bats"
    local took="${SECONDS}"
    kill "$(cat "${BATS_TEST_TMPDIR}/own")" || { echo "the test's own job is gone: ${output}"; return 1; }
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"not ok 1 red"* ]]
    [ "${took}" -lt 8 ] || { echo "the run took ${took} s of a limit of 12"; return 1; }
}
