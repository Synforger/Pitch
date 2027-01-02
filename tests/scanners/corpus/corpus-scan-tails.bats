#!/usr/bin/env bats
# scanners/corpus/corpus-scan: what follows the path of a link, behind `#` or `?`, is compared as any other
# text, though the path itself names a place of the destination's own area. The fixtures are in
# _internal/corpus-scan.bash.

load ../../_internal/helpers
load _internal/corpus-scan

SENTENCE_JA="四半期の計画は毎週の席の予定を必ず守ること"
SENTENCE_EN="quarterly_planning_keeps_the_bench_schedule_every_week"

# records — the client's repository, beside a deck of the client's that its links name.
records() {
    mkdir -p "${CLIENT}/slides"
    echo "a deck" > "${CLIENT}/slides/deck.md"
    printf '%s\n%s\n' "${SENTENCE_JA}" "${SENTENCE_EN}" >> "${WORK}/meetings/plan.md"
    mk_repo_at "${CLIENT}/records"
}

# staged_scan <line> — scan what a commit of <line> would add, as the commit hook does, then commit it.
staged_scan() {
    printf '%s\n' "$1" >> staged.txt
    git add staged.txt
    git diff --cached --no-prefix > "${BATS_TEST_TMPDIR}/added.diff"
    run python3 "${SCAN}" --diff "${BATS_TEST_TMPDIR}/added.diff" --repo . --commit
    commit_bypassing_hooks "add a line"
}

@test "corpus: words behind a path of the area, after # or ?, stop a commit and a push" {
    records
    local line
    for line in "[x](../slides/deck.md#${SENTENCE_JA})" "[x](../slides/deck.md#${SENTENCE_EN})" \
        "[x](../slides/deck.md?q=${SENTENCE_JA})" "see ../slides/deck.md?note=${SENTENCE_EN}"; do
        staged_scan "${line}"
        [ "$status" -eq 1 ] || { echo "a commit passed: ${line}: ${output}"; return 1; }
        commit_line "${line}"
        scan_last
        [ "$status" -eq 1 ] || { echo "a push passed: ${line}: ${output}"; return 1; }
        [[ "$output" == *"company text"* ]]
    done
}

@test "corpus: a link to a heading or a line of the area's own file passes" {
    records
    local line
    for line in "[x](../slides/deck.md#概要)" "[x](../slides/deck.md#L12)" "[x](../slides/deck.md?plain=1)" \
        "[x](../slides/deck.md)"; do
        staged_scan "${line}"
        [ "$status" -eq 0 ] || { echo "a commit stopped: ${line}: ${output}"; return 1; }
        commit_line "${line}"
        scan_last
        [ "$status" -eq 0 ] || { echo "a push stopped: ${line}: ${output}"; return 1; }
    done
}

@test "corpus: what follows a carriage return or a line separator in an added line stops a commit and a push" {
    records
    local separator line
    for separator in $'\r' $'\xe2\x80\xa8'; do
        line="nothing of note${separator}${SENTENCE_EN}"
        staged_scan "${line}"
        [ "$status" -eq 1 ] || { echo "a commit passed: ${output}"; return 1; }
        commit_line "${line}"
        scan_last
        [ "$status" -eq 1 ] || { echo "a push passed: ${output}"; return 1; }
    done
}

@test "corpus: a file with CRLF line ends and nothing of an area passes a commit" {
    records
    staged_scan $'nothing of note\r\nanother line of ours\r'
    [ "$status" -eq 0 ] || { echo "${output}"; return 1; }
}
