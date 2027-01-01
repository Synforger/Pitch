#!/usr/bin/env bats
# pre-push runs the checks that use none of each other's answers side by side: one that refuses, dies or runs
# out of time still refuses the push, and what they say keeps its order.

load ../_internal/helpers

# One check of each lane is swapped, in a copy of the guard, for a stand-in that does what HOW_<lane> says.
setup() {
    setup_words
    COPY="${BATS_TEST_TMPDIR}/guard"
    mkdir -p "${COPY}"
    cp -R "${GUARD_ROOT}/git-hooks" "${GUARD_ROOT}/scanners" "${GUARD_ROOT}/_common" "${GUARD_ROOT}/agent-hooks" "${COPY}/"
    cat > "${BATS_TEST_TMPDIR}/stand-in.sh" <<'SH'
name="$1"
# MEET: each stand-in waits for the other two to have started, which only checks run side by side do.
if [ -n "${MEET:-}" ]; then
    : > "${MEET}/${name}"
    for _ in $(seq 60); do
        [ -e "${MEET}/secrets" ] && [ -e "${MEET}/documents" ] && [ -e "${MEET}/deep" ] && break
        sleep 0.05
    done
    if ! { [ -e "${MEET}/secrets" ] && [ -e "${MEET}/documents" ] && [ -e "${MEET}/deep" ]; }; then
        echo "${name}: ran alone"
        exit 1
    fi
fi
echo "${name}: said"
how="HOW_${name}"
case "${!how:-pass}" in
    refuse) exit 1 ;;
    die) kill -KILL $$ ;;
    timeout) exit 124 ;;
esac
SH
    local program
    for program in secrets:secrets/secret-scan.py documents:corpus/same_files.py; do
        printf 'import os\nos.execvp("bash", ["bash", "%s", "%s"])\n' "${BATS_TEST_TMPDIR}/stand-in.sh" "${program%%:*}" \
            > "${COPY}/scanners/${program#*:}"
    done
    printf 'exec bash "%s" deep\n' "${BATS_TEST_TMPDIR}/stand-in.sh" > "${COPY}/scanners/words/anon-audit-deep.sh"
    # the checks no test here is about answer at once, so that a push is quick on a loaded machine
    printf 'exit 0\n' > "${COPY}/scanners/words/anon-scan.sh"
    rm "${COPY}/agent-hooks/claude-code/left_outside.py"
    mk_repo synforger
    BASE="$(git rev-parse HEAD)"
    echo "more" > more.txt && git add more.txt && commit_bypassing_hooks "feat: clean"
    HEAD_SHA="$(git rev-parse HEAD)"
}

# push_copy — one ref pushed through the copy's pre-push.
push_copy() {
    run bash -c "printf '%s\n' \"\$1\" | bash '${COPY}/git-hooks/pre-push' origin '${SYNFORGER_URL}'" _ \
        "refs/heads/feature/x ${HEAD_SHA} refs/heads/feature/x ${BASE}"
}

# refused_when <lane> <how> — the push is refused when the check of that lane ends that way.
refused_when() {
    export "HOW_$1=$2"
    push_copy
    printf '%s\n' "${output}"
    [ "$status" -ne 0 ]
    [[ "${output}" == *"$1: said"* ]]
}

@test "push lanes: the secret scan that refuses refuses the push" {
    refused_when secrets refuse
}

@test "push lanes: a document scan that refuses refuses the push" {
    refused_when documents refuse
}

@test "push lanes: the deep audit that refuses refuses the push" {
    refused_when deep refuse
}

@test "push lanes: the secret scan that dies refuses the push" {
    refused_when secrets die
}

@test "push lanes: a document scan that dies refuses the push" {
    refused_when documents die
}

@test "push lanes: the deep audit that dies refuses the push" {
    refused_when deep die
}

@test "push lanes: the secret scan that runs out of time refuses the push" {
    refused_when secrets timeout
}

@test "push lanes: a document scan that runs out of time refuses the push" {
    refused_when documents timeout
}

@test "push lanes: the deep audit that runs out of time refuses the push" {
    refused_when deep timeout
}

@test "push lanes: a check whose words cannot be read refuses the push" {
    mkdir -p "${BATS_TEST_TMPDIR}/bin"
    printf '#!/bin/sh\ncase "$1" in */deep) exit 1 ;; esac\nexec %s "$@"\n' "$(command -v cat)" > "${BATS_TEST_TMPDIR}/bin/cat"
    chmod +x "${BATS_TEST_TMPDIR}/bin/cat"
    PATH="${BATS_TEST_TMPDIR}/bin:${PATH}" push_copy
    [ "$status" -ne 0 ]
}

@test "push lanes: the secret scan, the document scans and the deep audit run side by side" {
    export MEET="${BATS_TEST_TMPDIR}/meet"
    mkdir -p "${MEET}"
    push_copy
    printf '%s\n' "${output}"
    [ "$status" -eq 0 ]
}

@test "push lanes: every refusal is said, in the order of the checks" {
    git -c core.hooksPath=/dev/null -c user.email=intruder@example.com commit -q --allow-empty -m "feat: wrong identity"
    HEAD_SHA="$(git rev-parse HEAD)"
    export HOW_documents=refuse HOW_deep=refuse
    push_copy
    [ "$status" -eq 1 ]
    [[ "${output}" == *"unexpected author"*"documents: said"*"anon-audit-deep --range"*"deep: said"* ]]
}

# What a later check prints can quote the line a key is on, so a refused secret scan is all that is said.
@test "push lanes: a refused secret scan holds back what the other checks say" {
    export HOW_secrets=refuse HOW_deep=refuse
    push_copy
    [ "$status" -eq 1 ]
    [[ "${output}" == *"secrets: said"* ]]
    [[ "${output}" != *"documents: said"* ]]
    [[ "${output}" != *"deep: said"* ]]
}

@test "push lanes: a refusal is not followed by what a check that passed says" {
    export HOW_documents=refuse
    push_copy
    [ "$status" -eq 1 ]
    [[ "${output}" == *"documents: said"* ]]
    [[ "${output}" != *"deep: said"* ]]
}

@test "push lanes: a push of two refs is checked once over both" {
    run bash -c "printf '%s\n%s\n' \"\$1\" \"\$2\" | bash '${COPY}/git-hooks/pre-push' origin '${SYNFORGER_URL}'" _ \
        "refs/heads/feature/x ${HEAD_SHA} refs/heads/feature/x ${BASE}" \
        "refs/heads/second ${HEAD_SHA} refs/heads/second ${BASE}"
    printf '%s\n' "${output}"
    [ "$status" -eq 0 ]
    [[ "${output}" == *"(2 refs at once)"* ]]
}
