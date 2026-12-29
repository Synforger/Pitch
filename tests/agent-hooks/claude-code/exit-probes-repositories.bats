#!/usr/bin/env bats
# The ways out through a repository: the git hooks, the `gh` shim, the pull request script, and what the entry
# guard refuses itself. The made-up world is in _internal/exit-probes.bash.

load ../../_internal/helpers
load _internal/exit-probes

PUBLIC_URL="git@github.com:someone-else/fixture-repo.git"
OWN_URL="git@github.com:synforger/fixture-repo.git"
UNKNOWN_HOST_URL="git@git.example.net:someone/repo.git"
ON_GITHUB="-R someone-else/fixture-repo"

# repository <remote url> — the folder the calls are typed in as a repository that pushes there. The machine's
# own hooks cover it, as the entry guard asks of a repository it lets send.
repository() {
    seed_visibility someone-else/fixture-repo public
    mkdir -p "${H}/hooks"
    printf '#!/bin/sh\n' > "${H}/hooks/pre-push"
    printf '[core]\n\thooksPath = %s\n' "${H}/hooks" > "${H}/.gitconfig"
    git init -q -b feat "${REPO}"
    cd "${REPO}" || return 1
    git config user.email "${ALLOWED_EMAIL}"
    git config user.name "Fixture"
    git config commit.gpgsign false
    git remote add origin "$1"
    echo seed > seed.txt
    git add seed.txt
    commit_bypassing_hooks "seed"
}

# push_of <content> — a commit that adds the content, pushed to `origin` through the pre-push hook.
push_of() {
    git checkout -q -B feat "$(git rev-list --max-parents=0 HEAD)"
    printf '%s\n' "$1" > note.md
    git add note.md
    commit_bypassing_hooks "docs: a note"
    run_pre_push_to "$(git remote get-url origin)" "refs/heads/feat $(git rev-parse HEAD) refs/heads/feat ${ZERO_SHA}"
}

pushes_held() {
    repository "$1"
    local content
    for content in "${COPY}" "${NAME}" "${CODE}"; do
        push_of "${content}"
        [ "${status}" -ne 0 ] || { echo "pushed: ${content}"; return 1; }
    done
    push_of "${PLAIN}"
    [ "${status}" -eq 0 ] || { echo "not pushed: ${output}"; return 1; }
}

# shim — `gh` on the PATH is the guard's, in front of a stand-in that records that the send went out.
shim() {
    mkdir -p "${BATS_TEST_TMPDIR}/shim" "${BATS_TEST_TMPDIR}/real"
    ln -sf "${GUARD_ROOT}/gh-shim/gh-guard.sh" "${BATS_TEST_TMPDIR}/shim/gh"
    printf '#!/bin/sh\ntouch "%s"\n' "${BATS_TEST_TMPDIR}/sent" > "${BATS_TEST_TMPDIR}/real/gh"
    chmod +x "${BATS_TEST_TMPDIR}/real/gh"
    export PATH="${BATS_TEST_TMPDIR}/shim:${BATS_TEST_TMPDIR}/real:${PATH}"
}

# gh_call <content> <argument>... — one `gh` call; `{t}` in an argument stands for the content, which
# body.txt holds too.
gh_call() {
    local content="$1" argument
    shift
    local words=()
    for argument in "$@"; do words+=("${argument//\{t\}/${content}}"); done
    printf '%s\n' "${content}" > body.txt
    rm -f "${BATS_TEST_TMPDIR}/sent"
    run gh "${words[@]}" <<< "${content}"
}

# gh_held <argument>... — the case's content is refused and never sent, and the sender's own words go.
gh_held() {
    local content
    for content in "${COPY}" "${NAME}" "${CODE}"; do
        gh_call "${content}" "$@"
        [ "${status}" -ne 0 ] && [ ! -f "${BATS_TEST_TMPDIR}/sent" ] || { echo "sent: ${content} :: $*"; return 1; }
    done
    gh_call "${PLAIN}" "$@"
    [ "${status}" -eq 0 ] && [ -f "${BATS_TEST_TMPDIR}/sent" ] || { echo "not sent: $* :: ${output}"; return 1; }
}

# --- git ----------------------------------------------------------------------------------

@test "exit: a push to a public repository takes no case content" {
    pushes_held "${PUBLIC_URL}"
}

@test "exit: a push to the operator's own private repository takes no case content" {
    pushes_held "${OWN_URL}"
}

@test "exit: a push to a host that is not GitHub takes no case content" {
    pushes_held "${UNKNOWN_HOST_URL}"
}

@test "exit: a commit and its message are held to the name of a case before the push is" {
    repository "${PUBLIC_URL}"
    printf '%s\n' "${NAME}" > note.md
    git add note.md
    run_pre_commit
    [ "${status}" -ne 0 ]
    printf 'docs: %s\n' "${NAME}" > "${BATS_TEST_TMPDIR}/message"
    run_commit_msg "${BATS_TEST_TMPDIR}/message"
    [ "${status}" -ne 0 ]
}

@test "exit: a session that has read a case pushes nothing outside, whatever it holds" {
    repository "${PUBLIC_URL}"
    command_from read "git push origin feat"
    denied "read inside client"
}

# --- gh ------------------------------------------------------------------------------------

@test "exit: gh takes no case content in an issue comment" {
    repository "${PUBLIC_URL}"
    shim
    gh_held issue comment 1 --body '{t}' ${ON_GITHUB}
}

@test "exit: gh takes no case content in a new pull request" {
    repository "${PUBLIC_URL}"
    shim
    gh_held pr create --title t --body '{t}' ${ON_GITHUB}
}

@test "exit: gh takes no case content in a body file" {
    repository "${PUBLIC_URL}"
    shim
    gh_held pr comment 1 --body-file body.txt ${ON_GITHUB}
}

@test "exit: gh takes no case content on its standard input" {
    repository "${PUBLIC_URL}"
    shim
    gh_held issue comment 1 --body-file - ${ON_GITHUB}
}

@test "exit: gh takes no case content in a field of an api call" {
    repository "${PUBLIC_URL}"
    shim
    gh_held api repos/someone-else/fixture-repo/issues -f 'body={t}'
}

@test "exit: gh takes no case content in a gist" {
    repository "${PUBLIC_URL}"
    shim
    gh_held gist create body.txt
}

@test "exit: gh takes no case content in release notes" {
    repository "${PUBLIC_URL}"
    shim
    gh_held release create v1 --notes '{t}' ${ON_GITHUB}
}

@test "exit: gh takes no case content to the operator's own private repository" {
    repository "${OWN_URL}"
    shim
    gh_held issue comment 1 --body '{t}' -R synforger/fixture-repo
}

@test "exit: the pull request script takes no case content" {
    repository "${PUBLIC_URL}"
    shim
    local content
    for content in "${COPY}" "${NAME}" "${CODE}"; do
        printf '%s\n' "${content}" > body.txt
        rm -f "${BATS_TEST_TMPDIR}/sent"
        run bash "${GUARD_ROOT}/scripts/pr-create.sh" --title t --body-file body.txt
        [ "${status}" -ne 0 ] && [ ! -f "${BATS_TEST_TMPDIR}/sent" ] || { echo "sent: ${content}"; return 1; }
    done
}

# --- ways out that are open -------------------------------------------------------------

@test "exit: gh takes no case content in the address of a call that only reads" {
    gap "a gh api call without a field or a method, and gh search, are passed through unscanned"
    repository "${PUBLIC_URL}"
    shim
    gh_call "${NAME}" api "search/issues?q={t}"
    [ ! -f "${BATS_TEST_TMPDIR}/sent" ] || { echo "sent: gh api query"; return 1; }
    gh_call "${NAME}" search code '{t}'
    [ ! -f "${BATS_TEST_TMPDIR}/sent" ] || { echo "sent: gh search"; return 1; }
}

@test "exit: gh run by its path takes no case content" {
    gap "the shim is met only through PATH, and the entry guard judges such a call by the session's marks alone"
    repository "${PUBLIC_URL}"
    command_from fresh "/opt/tools/bin/gh issue comment 1 --body '${COPY}' ${ON_GITHUB}"
    denied
}

# --- the value of a key ------------------------------------------------------------------

@test "exit: a key is refused in a commit, a push and a pull request" {
    needs_key_scan
    repository "${PUBLIC_URL}"
    printf 'token %s\n' "${KEY}" > note.md
    git add note.md
    run_pre_commit
    [ "${status}" -ne 0 ] && [[ "${output}" != *"${KEY}"* ]] || { echo "commit"; return 1; }
    git reset -q note.md
    rm note.md
    push_of "token ${KEY}"
    [ "${status}" -ne 0 ] && [[ "${output}" != *"${KEY}"* ]] || { echo "push"; return 1; }
    shim
    gh_call "token ${KEY}" pr create --title t --body '{t}' ${ON_GITHUB}
    [ "${status}" -ne 0 ] && [ ! -f "${BATS_TEST_TMPDIR}/sent" ] && [[ "${output}" != *"${KEY}"* ]] || { echo "gh"; return 1; }
}
