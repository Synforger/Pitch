#!/usr/bin/env bats
# gh-shim/gh-guard.sh and scripts/pr-create.sh — a secret key in the text of a pull request and in
# whatever else `gh` sends.

load ../_internal/helpers
load ../_internal/secret-keys

setup() {
    setup_words
    mk_key
    SHIM="${BATS_TEST_TMPDIR}/shim"
    REAL="${BATS_TEST_TMPDIR}/real"
    REACHED="${BATS_TEST_TMPDIR}/real-gh-ran"
    mkdir -p "${SHIM}" "${REAL}"
    ln -sf "${GUARD_ROOT}/gh-shim/gh-guard.sh" "${SHIM}/gh"
    printf '#!/usr/bin/env bash\n: > "%s"\n' "${REACHED}" > "${REAL}/gh"
    chmod +x "${REAL}/gh"
    printf '#!/usr/bin/env bash\nshift 2\nexec "$@"\n' > "${REAL}/direnv"
    chmod +x "${REAL}/direnv"
    export PATH="${SHIM}:${REAL}:${PATH}"
    mk_repo synforger
    printf 'what changed\nrun it with %s\n' "${FAKE_KEY}" > "${BATS_TEST_TMPDIR}/body.md"
}

@test "gh-guard: a key in a body is refused and never sent" {
    run gh pr create --title t --body-file "${BATS_TEST_TMPDIR}/body.md"
    [ "$status" -ne 0 ]
    stopped_for_key
    [ ! -f "${REACHED}" ]
}

@test "gh-guard: a secret set into a repository's secret store goes through" {
    run gh secret set TOKEN --body "${FAKE_KEY}"
    [ "$status" -eq 0 ]
    [ -f "${REACHED}" ]
}

@test "pr-create: a key in the body stops the pull request" {
    run bash "${GUARD_ROOT}/scripts/pr-create.sh" --title t --body-file "${BATS_TEST_TMPDIR}/body.md"
    [ "$status" -eq 1 ]
    stopped_for_key
    [ ! -f "${REACHED}" ]
}

# mktemp ignores TMPDIR on macOS, so a stand-in ahead of it says where the wrapper's files are made.
@test "pr-create: the title and body it scanned are not left in a temporary file" {
    mkdir -p "${BATS_TEST_TMPDIR}/temp"
    printf '#!/usr/bin/env bash\nexec "%s" "$@" "%s/XXXXXX"\n' "$(command -v mktemp)" "${BATS_TEST_TMPDIR}/temp" \
        > "${SHIM}/mktemp"
    chmod +x "${SHIM}/mktemp"
    printf 'body MARKER-IN-BODY\n' > "${BATS_TEST_TMPDIR}/plain.md"
    run bash "${GUARD_ROOT}/scripts/pr-create.sh" --title MARKER-IN-TITLE --body-file "${BATS_TEST_TMPDIR}/plain.md"
    [ "$status" -eq 0 ]
    [ -f "${REACHED}" ]
    run grep -r MARKER "${BATS_TEST_TMPDIR}/temp"
    [ "$status" -eq 1 ] || { echo "left: ${output}"; return 1; }
}
