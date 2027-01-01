#!/usr/bin/env bats
# The text of an annotated tag is published with the tag, and pre-push judges it as it judges a commit's.

load ../_internal/helpers

# A test here pushes up to twice, and one builds the tables of an area.
BATS_TEST_TIMEOUT=60

ZERO=0000000000000000000000000000000000000000

setup() {
    setup_words
    mk_repo synforger
    git switch -q -c feature/x
    BASE="$(git rev-parse HEAD)"
    git update-ref refs/remotes/origin/feature/x "${BASE}"
}

# tag_line <name> — the ref line of pushing a tag the remote does not have.
tag_line() {
    printf 'refs/tags/%s %s refs/tags/%s %s' "$1" "$(git rev-parse "$1")" "$1" "${ZERO}"
}

# tag_published <name> <text> — an annotated tag on a commit the remote already holds: nothing else goes out.
tag_published() {
    git tag -a "$1" -m "$2" "${BASE}"
}

passes() {
    run_pre_push "$@"
    [ "$status" -eq 0 ]
}

refused() {
    run_pre_push "$@"
    [ "$status" -ne 0 ]
}

@test "tag message: a clean annotated tag goes, on a published commit and on a new one" {
    tag_published v1 "release one"
    passes "$(tag_line v1)"
    echo "clean" > ok.txt && git add ok.txt && commit_bypassing_hooks "docs: a note"
    git tag -a v2 -m "release two"
    passes "$(tag_line v2)"
}

@test "tag message: a flagged word in a tag on a published commit is refused" {
    tag_published v1 "about ${SENTINEL}"
    refused "$(tag_line v1)"
}

@test "tag message: a flagged word in the body of a tag on a new commit is refused" {
    echo "clean" > ok.txt && git add ok.txt && commit_bypassing_hooks "docs: a note"
    git tag -a v1 -m "release" -m "notes about ${SENTINEL}"
    refused "$(tag_line v1)"
}

@test "tag message: a flagged word in a tag inside another tag is refused" {
    tag_published inner "about ${SENTINEL}"
    git tag -a outer -m "release" inner
    refused "$(tag_line outer)"
}

@test "tag message: a flagged tag sent beside a branch is refused" {
    echo "clean" > ok.txt && git add ok.txt && commit_bypassing_hooks "docs: a note"
    tag_published v1 "about ${SENTINEL}"
    refused "refs/heads/feature/x $(git rev-parse HEAD) refs/heads/feature/x ${BASE}" "$(tag_line v1)"
}

@test "tag message: a secret key in a tag is refused, in an exempt repository too" {
    tag_published v1 "token = ghp_$(printf 'a1B2c3D4e5F6%.0s' 1 2 3)"
    refused "$(tag_line v1)"
    [[ "${output}" == *"secret"* ]]
    git config guard.scope exempt
    refused "$(tag_line v1)"
}

@test "tag message: a line of a private document in a tag is refused" {
    mkdir -p "${BATS_TEST_TMPDIR}/area" "${GUARD_CONFIG_DIR}"
    line="the quarterly figures of the sample project are four hundred and twelve units"
    printf '%s\n' "${line}" > "${BATS_TEST_TMPDIR}/area/doc.md"
    printf 'sample %s\n' "${BATS_TEST_TMPDIR}/area" > "${GUARD_CONFIG_DIR}/areas.txt"
    tag_published v1 "${line}"
    refused "$(tag_line v1)"
    [[ "${output}" == *"[corpus]"* ]]
}

@test "tag message: a tag of a file is judged by its text" {
    blob="$(echo "plain" | git hash-object -w --stdin)"
    git tag -a clean -m "a file" "${blob}"
    passes "$(tag_line clean)"
    git tag -a flagged -m "about ${SENTINEL}" "${blob}"
    refused "$(tag_line flagged)"
}

@test "tag message: a text the destination already holds is not judged again" {
    tag_published v1 "about ${SENTINEL}"
    held="${BATS_TEST_TMPDIR}/held" out="${BATS_TEST_TMPDIR}/out"
    mkdir -p "${out}"
    python3 "${GUARD_ROOT}/scanners/destinations/dest-known.py" build "${held}" refs/tags/v1
    python3 "${GUARD_ROOT}/scanners/destinations/dest-known.py" sent "${held}" "${out}" "${BASE}..$(git rev-parse v1)"
    ! grep -q "${SENTINEL}" "${out}/messages"
    python3 "${GUARD_ROOT}/scanners/destinations/dest-known.py" sent "" "${out}" "${BASE}..$(git rev-parse v1)"
    grep -q "${SENTINEL}" "${out}/messages"
}
