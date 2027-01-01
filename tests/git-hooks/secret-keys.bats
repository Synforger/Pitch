#!/usr/bin/env bats
# git-hooks/pre-commit and pre-push — a secret key in what is committed or pushed, in every
# repository whatever its scope.

load ../_internal/helpers
load ../_internal/secret-keys
load ../_internal/zips

setup() {
    setup_words
    mk_key
}

add_key() {
    printf 'line\nkey = "%s"\n' "${FAKE_KEY}" > "${1:-config.txt}"
    git add -- "${1:-config.txt}"
}

# push_of <base> — a ref line for pushing HEAD over <base>, which the remote holds.
push_of() {
    git update-ref refs/remotes/origin/feature/x "$1"
    run_pre_push "refs/heads/feature/x $(git rev-parse HEAD) refs/heads/feature/x $1"
}

# mk_halves — two lines that are one key when read as one text, neither a key alone: a curl in CALL and another
# command's user and password in SIGN. Put together as the test runs: written out, they are read as a key.
mk_halves() {
    local program="cu""rl" flag="-""u"
    PLAIN="$(python3 -c 'import random, string; print("".join(random.Random(4).sample(string.ascii_letters + string.digits, 40)))')"
    CALL="${program} https://x.example/a"
    SIGN="other ${flag} alice:${PLAIN}"
}

# mk_kept <file>... — a repository whose <file>s hold four kept lines, the third of them empty.
mk_kept() {
    mk_repo synforger
    for file in "$@"; do printf 'one\ntwo\n\nfour\n' > "${file}"; done
    git add -- "$@"
    commit_bypassing_hooks "kept"
}

# staged <line>... — config.txt as the lines, staged, and pre-commit run over it.
staged() {
    printf '%s\n' "$@" > config.txt
    git add config.txt
    run_pre_commit
}

@test "pre-commit: a key in what is staged stops the commit, in an exempt and a corpus repository too" {
    for scope in other exempt corpus; do
        mk_repo synforger
        [ "${scope}" = other ] || git config guard.scope "${scope}"
        add_key
        run_pre_commit
        [ "$status" -ne 0 ]
        stopped_for_key
        [[ "${output}" == *"config.txt:2:"* ]]
    done
}

@test "pre-commit and pre-push: an integer constant in hexadecimal is committed and pushed" {
    mk_repo synforger
    echo base > base.txt
    git add base.txt
    commit_bypassing_hooks "base"
    base="$(git rev-parse HEAD)"
    mk_constant
    printf '%s\n' "${CONSTANT_LINES}" > hash.cpp
    git add hash.cpp
    run_pre_commit
    [ "$status" -eq 0 ]
    [[ "${output}" != *"secret"* ]]
    commit_bypassing_hooks "hash"
    push_of "${base}"
    [ "$status" -eq 0 ]
    [[ "${output}" != *"secret"* ]]
}

@test "pre-commit: what the repository holds turns nothing off" {
    mk_repo synforger
    printf '*.dat binary\n*.dat -diff\n' > .gitattributes
    printf '[extend]\nuseDefault = true\n[allowlist]\npaths = [".*"]\n' > .gitleaks.toml
    printf 'k = "%s" # gitleaks:allow\n' "${FAKE_KEY}" > "a key.dat"
    git add .
    run_pre_commit
    [ "$status" -ne 0 ]
    stopped_for_key
}

@test "pre-commit: a merge is not stopped for a key the other branch already holds, only for one of its own" {
    mk_repo synforger
    git checkout -q -b other
    add_key theirs.txt
    commit_bypassing_hooks "theirs"
    git checkout -q -
    echo mine > mine.txt
    git add mine.txt
    commit_bypassing_hooks "mine"
    git -c core.hooksPath=/dev/null merge -q --no-commit other
    run_pre_commit
    [ "$status" -eq 0 ]
    add_key resolved.txt
    run_pre_commit
    [ "$status" -ne 0 ]
    [[ "${output}" == *"resolved.txt:2:"* ]]
    [[ "${output}" != *"theirs.txt"* ]]
}

@test "pre-commit: a file left_outside.py holds goes into no commit" {
    # a copy of the guard with a stand-in for that part
    copy="${BATS_TEST_TMPDIR}/guard"
    mkdir -p "${copy}/agent-hooks/claude-code"
    cp -R "${GUARD_ROOT}/git-hooks" "${GUARD_ROOT}/scanners" "${GUARD_ROOT}/_common" "${copy}/"
    printf 'import sys\nsys.exit("held: " + " ".join(sys.argv[1:]) if "held.txt" in sys.argv else 0)\n' \
        > "${copy}/agent-hooks/claude-code/left_outside.py"
    mk_repo synforger
    git config guard.scope exempt
    echo a > free.txt
    git add free.txt
    run bash "${copy}/git-hooks/pre-commit"
    [ "$status" -eq 0 ]
    echo b > held.txt
    git add held.txt
    run bash "${copy}/git-hooks/pre-commit"
    [ "$status" -ne 0 ]
    [[ "${output}" == *"held: --before-commit"* ]]
}

@test "pre-commit: with no gitleaks the commit goes on and says why nothing was looked for" {
    mk_repo synforger
    add_key
    PATH="$(without_gitleaks)" run_pre_commit
    [ "$status" -eq 0 ]
    [[ "${output}" == *"brew install gitleaks"* ]]
}

@test "pre-push: a key the outgoing commits add stops the push, one taken out again too" {
    mk_repo synforger
    base="$(git rev-parse HEAD)"
    add_key
    commit_bypassing_hooks "add"
    git rm -q config.txt
    commit_bypassing_hooks "take it out"
    push_of "${base}"
    [ "$status" -ne 0 ]
    stopped_for_key
    [[ "${output}" == *"config.txt:2:"* ]]
}

@test "pre-push: a key the remote already holds does not stop a push that adds other lines" {
    mk_repo synforger
    add_key
    commit_bypassing_hooks "old"
    base="$(git rev-parse HEAD)"
    echo more >> config.txt
    git add config.txt
    commit_bypassing_hooks "more"
    push_of "${base}"
    [ "$status" -eq 0 ]
}

@test "pre-push: an exempt and a corpus repository are held to it too" {
    for scope in exempt corpus; do
        mk_repo synforger
        git config guard.scope "${scope}"
        base="$(git rev-parse HEAD)"
        add_key
        commit_bypassing_hooks "add"
        push_of "${base}"
        [ "$status" -ne 0 ]
        stopped_for_key
    done
}

@test "pre-push: with no gitleaks the push is refused and says how to install it" {
    mk_repo synforger
    base="$(git rev-parse HEAD)"
    echo clean > ok.txt
    git add ok.txt
    commit_bypassing_hooks "clean"
    PATH="$(without_gitleaks)" push_of "${base}"
    [ "$status" -ne 0 ]
    [[ "${output}" == *"brew install gitleaks"* ]]
}

@test "pre-commit: lines added apart are not read as one key" {
    mk_halves
    mk_kept config.txt
    local name=api_key
    # kept lines between them, one kept empty line between them, the first and the last line of the file
    for case in between empty ends value; do
        case "${case}" in
            between) staged "${CALL}" one two "" "${SIGN}" four ;;
            empty) staged one two "${CALL}" "" "${SIGN}" four ;;
            ends) staged "${CALL}" one two "" four "${SIGN}" ;;
            value) staged "${name} =" one "\"${PLAIN}\"" two "" four ;;
        esac
        [ "$status" -eq 0 ] || { echo "stopped: ${case}"; return 1; }
        [[ "${output}" != *"secret key"* ]]
    done
}

@test "pre-commit: what one file adds and what the next adds are not read as one key" {
    mk_halves
    mk_kept a.txt b.txt
    printf '%s\n' "${CALL}" >> a.txt
    printf '%s\n' "${SIGN}" >> b.txt
    git add a.txt b.txt
    run_pre_commit
    [ "$status" -eq 0 ]
    [[ "${output}" != *"secret key"* ]]
}

@test "pre-commit: lines added together are still read as one key, at their line in the new file" {
    mk_halves
    mk_kept config.txt
    # together; with a line added empty between them; where lines were only taken out; the last line unended
    for case in together empty taken unended; do
        case "${case}" in
            together) staged one two "" "${CALL}" "${SIGN}" four ;;
            empty) staged one two "" "${CALL}" "" "${SIGN}" four ;;
            taken) staged one two "" "${CALL}" "${SIGN}" ;;
            unended) printf 'one\ntwo\n\n%s\n%s' "${CALL}" "${SIGN}" > config.txt; git add config.txt; run_pre_commit ;;
        esac
        [ "$status" -ne 0 ] || { echo "not stopped: ${case}"; return 1; }
        [[ "${output}" == *"config.txt:4: curl-auth-user"* ]] || { echo "wrong place: ${case}"; return 1; }
    done
}

@test "pre-commit: a key in a later run of added lines is told at its line in the new file" {
    mk_halves
    mk_kept config.txt
    staged new one two "" "${CALL}" "${SIGN}" four
    [ "$status" -ne 0 ]
    [[ "${output}" == *"config.txt:5: curl-auth-user"* ]]
    staged new one two "" four "key = \"${FAKE_KEY}\""
    [ "$status" -ne 0 ]
    [[ "${output}" == *"config.txt:6:"* ]]
}

@test "pre-commit: an empty assignment added apart does not take the key behind it as its value" {
    mk_halves
    mk_kept config.txt
    local first="API_""KEY=" second="AUTH_""TOKEN="
    staged "${first}" one two "" "${second}${PLAIN}" four
    [ "$status" -ne 0 ]
    [[ "${output}" == *"config.txt:5:"* ]]
}

@test "pre-push: lines added apart or by two commits are not read as one key, lines added together are" {
    mk_halves
    mk_kept config.txt
    base="$(git rev-parse HEAD)"
    printf '%s\none\ntwo\n\n%s\nfour\n' "${CALL}" "${SIGN}" > config.txt
    git add config.txt
    commit_bypassing_hooks "apart"
    # the sign-in is committed first: the newer commit is read first, so the call stands ahead of it
    printf '%s\n' "${SIGN}" > later.txt
    git add later.txt
    commit_bypassing_hooks "a sign-in"
    printf '%s\n%s\n' "${CALL}" "${SIGN}" > later.txt
    git add later.txt
    commit_bypassing_hooks "its call"
    push_of "${base}"
    [ "$status" -eq 0 ]
    [[ "${output}" != *"secret key"* ]]
    printf '%s\n%s\n' "${CALL}" "${SIGN}" >> config.txt
    git add config.txt
    commit_bypassing_hooks "together"
    push_of "${base}"
    [ "$status" -ne 0 ]
    [[ "${output}" == *"config.txt:7: curl-auth-user"* ]]
}

@test "pre-push: a key in a file of a compressed zip the commits add stops the push, under the zip and the file" {
    mk_repo synforger
    mkdir made && (cd made && mk_zips "${FAKE_KEY}")
    cp made/clean.whl held.zip
    git add held.zip
    commit_bypassing_hooks "a zip with nothing in it"
    base="$(git rev-parse HEAD)"
    # written over: a zip a commit changes is read as one it adds is
    cp made/held.zip held.zip
    git add held.zip
    commit_bypassing_hooks "a key in the zip"
    push_of "${base}"
    [ "$status" -ne 0 ] || { echo "${output}"; return 1; }
    stopped_for_key
    [[ "${output}" == *"held.zip!conf/.env.sample:41:"* ]] || { echo "${output}"; return 1; }
}

@test "commit-msg: a key in the message stops the commit, in an exempt and a corpus repository too" {
    for scope in other exempt corpus; do
        mk_repo synforger
        [ "${scope}" = other ] || git config guard.scope "${scope}"
        printf 'docs: a note\n\nkey = "%s"\n' "${FAKE_KEY}" > "${BATS_TEST_TMPDIR}/msg"
        run_commit_msg "${BATS_TEST_TMPDIR}/msg"
        [ "$status" -ne 0 ]
        stopped_for_key
        [[ "${output}" == *"commit message:3:"* ]]
    done
}

@test "commit-msg: a message with no key passes, and what commit -v shows under the scissors is not read" {
    mk_repo synforger
    printf 'fix: take a key out\n# %s >8 %s\n-key = "%s"\n' "------------------------" "------------------------" \
        "${FAKE_KEY}" > "${BATS_TEST_TMPDIR}/msg"
    run_commit_msg "${BATS_TEST_TMPDIR}/msg"
    [ "$status" -eq 0 ]
}
