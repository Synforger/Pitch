#!/usr/bin/env bats
# What is published beside the added lines -- the texts of commits and annotated tags, who made a tag -- and
# pre-push judges it: a tag's text as a commit's, a tagger as an author.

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

@test "push text: a secret key in a commit's message is refused, on a commit no hook saw" {
    key="ghp_$(printf 'a1B2c3D4e5F6%.0s' 1 2 3)"
    made="$(git commit-tree -p "${BASE}" -m "docs: a note" -m "token = ${key}" "$(git rev-parse "${BASE}^{tree}")")"
    git update-ref refs/heads/feature/x "${made}"
    refused "refs/heads/feature/x ${made} refs/heads/feature/x ${BASE}"
    [[ "${output}" == *"commit message"* ]]
    git config guard.scope exempt
    refused "refs/heads/feature/x ${made} refs/heads/feature/x ${BASE}"
}

@test "push text: a key in the message of a commit the destination holds is not judged again" {
    commit_bypassing_hooks_empty() { git -c core.hooksPath=/dev/null commit -q --allow-empty -m "$1"; }
    commit_bypassing_hooks_empty "token = ghp_$(printf 'a1B2c3D4e5F6%.0s' 1 2 3)"
    git update-ref refs/remotes/origin/feature/x HEAD
    published="$(git rev-parse HEAD)"
    echo "clean" > ok.txt && git add ok.txt && commit_bypassing_hooks "docs: a note"
    passes "refs/heads/feature/x $(git rev-parse HEAD) refs/heads/feature/x ${published}"
}

@test "push tagger: an annotated tag made under an identity that is not allowed is refused, one inside another too" {
    GIT_COMMITTER_EMAIL=someone@example.org git tag -a v1 -m "release one" "${BASE}"
    refused "$(tag_line v1)"
    [[ "${output}" == *"someone@example.org"* ]]
    git tag -a v2 -m "release two" v1
    refused "$(tag_line v2)"
    GIT_COMMITTER_EMAIL='1+helper[bot]@users.noreply.github.com' git tag -a v3 -m "release three" "${BASE}"
    passes "$(tag_line v3)"
}

@test "push tagger: a flagged word in the tagger's name is refused" {
    GIT_COMMITTER_NAME="${SENTINEL}" git tag -a v1 -m "release" "${BASE}"
    refused "$(tag_line v1)"
}

@test "push tagger: a tagger the destination already holds is not judged again" {
    GIT_COMMITTER_EMAIL=someone@example.org git tag -a old -m "release" "${BASE}"
    held="${BATS_TEST_TMPDIR}/held"
    python3 "${GUARD_ROOT}/scanners/destinations/dest-known.py" build "${held}" refs/tags/old
    GIT_COMMITTER_EMAIL=someone@example.org git tag -a new -m "release again" "${BASE}"
    run python3 "${GUARD_ROOT}/scanners/destinations/dest-known.py" addresses "${held}" "${SYNFORGER_URL}" "${BASE}..$(git rev-parse new)"
    [ "${status}" -eq 0 ] && [ -z "${output}" ]
    run python3 "${GUARD_ROOT}/scanners/destinations/dest-known.py" addresses "" "${SYNFORGER_URL}" "${BASE}..$(git rev-parse new)"
    [ "${output}" = "someone@example.org" ]
}
