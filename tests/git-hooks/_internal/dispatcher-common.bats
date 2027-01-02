#!/usr/bin/env bats
# Unit tests for git-hooks/_internal/dispatcher-common.sh helpers.

load ../../_internal/helpers

setup() {
    setup_words
    . "${GUARD_ROOT}/git-hooks/_internal/dispatcher-common.sh"
}

@test "detect_repo_kind: synforger org URL (ssh)" {
    mk_repo synforger
    [ "$(dispatcher::detect_repo_kind)" = "synforger" ]
}

@test "detect_repo_kind: synforger via custom host alias" {
    mk_repo no-remote
    git remote add origin "git@github-synforger:Synforger/x.git"
    [ "$(dispatcher::detect_repo_kind)" = "synforger" ]
}

@test "detect_repo_kind: the org by an ssh alias of github.com, or on a host that cannot be told; not the same path on another host" {
    stub_ssh
    unset GIT_SSH_COMMAND GIT_SSH
    mk_repo no-remote
    git remote add origin git@work:Synforger/x.git
    local url
    for url in git@work:Synforger/x.git ssh://git@over443:443/synforger/x.git git@broken:Synforger/x.git; do
        git remote set-url origin "${url}"
        [ "$(dispatcher::detect_repo_kind)" = "synforger" ] || { echo "not the org: ${url}"; return 1; }
    done
    for url in git@gitlab.com:synforger/x.git git@work:someone/x.git git@work:team/synforger/x.git \
        /srv/synforger/x.git; do
        git remote set-url origin "${url}"
        [ "$(dispatcher::detect_repo_kind)" = "other" ] || { echo "taken for the org: ${url}"; return 1; }
    done
}

@test "detect_repo_kind: https form" {
    mk_repo no-remote
    git remote add origin "https://github.com/Synforger/x.git"
    [ "$(dispatcher::detect_repo_kind)" = "synforger" ]
}

@test "detect_repo_kind: other org" {
    mk_repo other
    [ "$(dispatcher::detect_repo_kind)" = "other" ]
}

@test "detect_repo_kind: no remote is fail-safe" {
    mk_repo no-remote
    [ "$(dispatcher::detect_repo_kind)" = "no-remote" ]
}

@test "merges_through_prs: GitHub URLs and aliases, and an unknown URL, count as PR hosts" {
    stub_ssh
    dispatcher::merges_through_prs "git@github.com:org/repo.git"
    dispatcher::merges_through_prs "https://github.com/org/repo"
    dispatcher::merges_through_prs "github-work:org/repo.git"
    dispatcher::merges_through_prs "ssh://git@github.com/org/repo.git"
    dispatcher::merges_through_prs ""
    ! dispatcher::merges_through_prs "ssh://rail-host/~/pipeline"
    ! dispatcher::merges_through_prs "/srv/git/pipeline.git"
}

@test "merges_through_prs: an alias ssh connects to github.com by, and a host that cannot be told, count; a folder and another host do not" {
    stub_ssh
    unset GIT_SSH_COMMAND GIT_SSH
    local url
    # a host whose name begins with github may be a GitHub Enterprise one, which has pull requests
    for url in git@work:org/repo.git ssh://git@over443:443/org/repo.git git@broken:org/repo.git \
        git@github.example.com:org/repo.git https://code.github.example.com/org/repo.git; do
        dispatcher::merges_through_prs "${url}" || { echo "not held: ${url}"; return 1; }
    done
    for url in rail-host:pipeline.git git@gitlab.com:github-tools/x.git /srv/github/pipeline.git \
        file:///srv/github/pipeline.git; do
        ! dispatcher::merges_through_prs "${url}" || { echo "held: ${url}"; return 1; }
    done
}

@test "merges_through_prs: an alias counts where git fails to say whether an ssh command is set" {
    stub_ssh
    unset GIT_SSH_COMMAND GIT_SSH
    printf '[broken\n' > "${BATS_TEST_TMPDIR}/broken.gitconfig"
    ! dispatcher::merges_through_prs "rail-host:pipeline.git"
    export GIT_CONFIG_GLOBAL="${BATS_TEST_TMPDIR}/broken.gitconfig"
    dispatcher::merges_through_prs "rail-host:pipeline.git"
}

@test "protected_branch: main and develop are protected, feature is not" {
    dispatcher::protected_branch "refs/heads/main"
    dispatcher::protected_branch "refs/heads/develop"
    ! dispatcher::protected_branch "refs/heads/feature/x"
    ! dispatcher::protected_branch "refs/tags/v1.0.0"
}

@test "allowed_emails: contains the GitHub squash-merge committer" {
    dispatcher::allowed_emails | grep -Fxq "noreply@github.com"
}

@test "locate_scanner: finds each scanner in the folder of its role" {
    mk_repo synforger
    [ "$(dispatcher::locate_scanner anon-scan.sh)" = "${GUARD_ROOT}/scanners/words/anon-scan.sh" ]
    [ "$(dispatcher::locate_scanner dest-known.py)" = "${GUARD_ROOT}/scanners/destinations/dest-known.py" ]
    [ "$(dispatcher::locate_scanner corpus-scan.py)" = "${GUARD_ROOT}/scanners/corpus/corpus-scan.py" ]
    [ -z "$(dispatcher::locate_scanner log-lines.sh)" ]
}

@test "locate_scanner: a copy the repo carries does not replace the bundled scanner" {
    mk_repo synforger
    mkdir -p .tooling/local-ci
    echo '#!/bin/bash' > .tooling/local-ci/anon-scan.sh
    echo '#!/bin/bash' > .tooling/local-ci/anon-audit-deep.sh
    [ "$(dispatcher::locate_scanner anon-scan.sh)" = "${GUARD_ROOT}/scanners/words/anon-scan.sh" ]
    [ "$(dispatcher::locate_scanner anon-audit-deep.sh)" = "${GUARD_ROOT}/scanners/words/anon-audit-deep.sh" ]
}

@test "guard_root: resolves through a symlinked hooks dir" {
    fake="${BATS_TEST_TMPDIR}/fake-git-hooks"
    mkdir -p "${fake}"
    ln -s "${GUARD_ROOT}/git-hooks/_internal" "${fake}/_internal"
    result="$(bash -c ". '${fake}/_internal/dispatcher-common.sh'; dispatcher::guard_root")"
    [ "${result}" = "${GUARD_ROOT}" ]
}

@test "default_branch: falls back to an existing origin branch when origin/HEAD is stale" {
    mk_repo synforger
    git branch -q main 2>/dev/null || true
    git update-ref refs/remotes/origin/main HEAD
    git symbolic-ref refs/remotes/origin/HEAD refs/remotes/origin/gone-branch
    [ "$(dispatcher::default_branch)" = "main" ]
}

@test "detect_repo_kind: guard.scope=enforced wins over URL classification" {
    mk_repo other
    git config guard.scope enforced
    [ "$(dispatcher::detect_repo_kind)" = "enforced" ]
}

@test "detect_repo_kind: unrelated guard.scope value falls through" {
    mk_repo other
    git config guard.scope observer
    [ "$(dispatcher::detect_repo_kind)" = "other" ]
}

@test "detect_repo_kind: guard.scope=exempt overrides no-remote fail-safe" {
    mk_repo no-remote
    git config guard.scope exempt
    [ "$(dispatcher::detect_repo_kind)" = "exempt" ]
}

@test "detect_repo_kind: guard.scope=exempt overrides synforger URL" {
    mk_repo synforger
    git config guard.scope exempt
    [ "$(dispatcher::detect_repo_kind)" = "exempt" ]
}

@test "detect_repo_kind: guard.exemptPrefix opts a repo out by working-tree path" {
    # Resolve the tmpdir to its physical path — on macOS /tmp is a symlink
    # to /private/tmp and git rev-parse --show-toplevel emits the resolved
    # form, so the exemptPrefix must match that form.
    local root="$(cd "${BATS_TEST_TMPDIR}" && pwd -P)"
    local sandbox="${root}/private-state"
    mkdir -p "${sandbox}"
    git init -q "${sandbox}/inner"
    cd "${sandbox}/inner"
    git remote add origin "https://github.com/someone-else/x.git"
    git config --local guard.exemptPrefix "${sandbox}"
    [ "$(dispatcher::detect_repo_kind)" = "exempt" ]
}

@test "detect_repo_kind: guard.exemptPrefix does not match a sibling path" {
    local root="$(cd "${BATS_TEST_TMPDIR}" && pwd -P)"
    mk_repo other
    # Point the prefix at a directory the repo does NOT sit under.
    git config --local guard.exemptPrefix "${root}/somewhere-else"
    [ "$(dispatcher::detect_repo_kind)" = "other" ]
}

@test "detect_repo_kind: guard.exemptPrefix expands a leading tilde" {
    export HOME="$(cd "${BATS_TEST_TMPDIR}" && pwd -P)"
    local sandbox="${HOME}/private-state"
    mkdir -p "${sandbox}"
    git init -q "${sandbox}/inner"
    cd "${sandbox}/inner"
    git remote add origin "https://github.com/someone-else/x.git"
    git config --local guard.exemptPrefix "~/private-state"
    [ "$(dispatcher::detect_repo_kind)" = "exempt" ]
}

@test "allowed_emails: guard.allowedEmails overrides the built-in list" {
    mk_repo no-remote
    git config guard.allowedEmails "a@users.noreply.github.com, noreply@github.com"
    run dispatcher::allowed_emails
    [ "${lines[0]}" = "a@users.noreply.github.com" ]
    [ "${lines[1]}" = "noreply@github.com" ]
    [ "${#lines[@]}" -eq 2 ]
}

@test "allowed_emails: built-in list without the override" {
    mk_repo no-remote
    run dispatcher::allowed_emails
    [ "${lines[0]}" = "synforge.dev@gmail.com" ]
    [ "${#lines[@]}" -eq 3 ]
}

# GitHub bot accounts reach the history through a merged dependabot PR. They are
# exempt in the pre-push range check by shape, and must NOT leak into the
# operator identity list that pre-commit uses.

@test "history_identity_exempt_re: matches a dependabot address" {
    run bash -c ". '${GUARD_ROOT}/git-hooks/_internal/dispatcher-common.sh'; \
        printf '%s\n' '49699333+dependabot[bot]@users.noreply.github.com' \
        | grep -Eq \"\$(dispatcher::history_identity_exempt_re)\""
    [ "${status}" -eq 0 ]
}

@test "history_identity_exempt_re: matches other GitHub bots, not just dependabot" {
    for addr in '41898282+github-actions[bot]@users.noreply.github.com' \
                '29139614+renovate[bot]@users.noreply.github.com'; do
        run bash -c ". '${GUARD_ROOT}/git-hooks/_internal/dispatcher-common.sh'; \
            printf '%s\n' '${addr}' | grep -Eq \"\$(dispatcher::history_identity_exempt_re)\""
        [ "${status}" -eq 0 ]
    done
}

@test "history_identity_exempt_re: does not match a human noreply address" {
    for addr in 'someone@users.noreply.github.com' \
                '12345+someone@users.noreply.github.com' \
                'dependabot[bot]@example.com' \
                'evil+dependabot[bot]@users.noreply.github.com.attacker.test'; do
        run bash -c ". '${GUARD_ROOT}/git-hooks/_internal/dispatcher-common.sh'; \
            printf '%s\n' '${addr}' | grep -Eq \"\$(dispatcher::history_identity_exempt_re)\""
        [ "${status}" -ne 0 ]
    done
}

@test "allowed_emails: the bot exemption stays out of the operator identity list" {
    mk_repo no-remote
    run dispatcher::allowed_emails
    [ "${#lines[@]}" -eq 3 ]
    printf '%s\n' "${lines[@]}" | grep -Fqv 'bot' || true
    ! printf '%s\n' "${lines[@]}" | grep -Fq '[bot]'
}

@test "detect_repo_kind: of a setting written twice the last one stands, one written with no value too" {
    mk_repo synforger
    git config --add guard.scope exempt
    git config --add guard.scope enforced
    [ "$(dispatcher::detect_repo_kind)" = "enforced" ]
    printf '[guard]\n\tscope\n' >> .git/config
    [ "$(dispatcher::detect_repo_kind)" = "synforger" ]
}

@test "detect_repo_kind: a variable of the caller does not stand for the top of the work tree" {
    mk_repo synforger
    mkdir -p "${BATS_TEST_TMPDIR}/platform/agents/one/notes"
    export AGENT_PLATFORM_ROOT="${BATS_TEST_TMPDIR}/platform"
    export dispatcher_top="${BATS_TEST_TMPDIR}/platform/agents/one/notes"
    [ "$(bash -c ". '${GUARD_ROOT}/git-hooks/_internal/dispatcher-common.sh'; dispatcher::detect_repo_kind")" = "synforger" ]
}

@test "is_synforger_url: an address of the org is told by the shell alone, which starts no grep and no python" {
    mkdir -p "${BATS_TEST_TMPDIR}/none"
    local program
    for program in grep python3; do
        printf '#!/bin/sh\necho %s >> "%s"\nexit 2\n' "${program}" "${BATS_TEST_TMPDIR}/started" \
            > "${BATS_TEST_TMPDIR}/none/${program}"
        chmod +x "${BATS_TEST_TMPDIR}/none/${program}"
    done
    local PATH="${BATS_TEST_TMPDIR}/none:${PATH}"
    hash -r
    dispatcher::is_synforger_url "git@github-synforger:Synforger/x.git"
    dispatcher::is_synforger_url "https://GitHub.com/SYNFORGER/x.git"
    ! dispatcher::is_synforger_url "git@github.com:someone/x.git" || return 1
    [ ! -e "${BATS_TEST_TMPDIR}/started" ] || { cat "${BATS_TEST_TMPDIR}/started"; return 1; }
}

@test "is_synforger_url: an address with a byte that is no UTF-8 is still the org's, and case counts again after" {
    export LC_ALL=en_US.UTF-8
    dispatcher::is_synforger_url $'git@github-\xff:Synforger/x.git'
    dispatcher::is_synforger_url $'git@github.com:Synforger/\xff.git'
    ! shopt -q nocasematch || return 1
    [ "${LC_ALL}" = "en_US.UTF-8" ]
}

@test "is_synforger_url: the bash macOS ships judges the same addresses the same way" {
    [ -x /bin/bash ] || skip "no /bin/bash"
    run /bin/bash -c 'set -eu
        . "$1"
        dispatcher::is_synforger_url git@github-synforger:Synforger/x.git && echo org
        dispatcher::is_synforger_url git@github.com:someone/x.git || echo other
        shopt -q nocasematch || echo restored' _ "${GUARD_ROOT}/git-hooks/_internal/dispatcher-common.sh"
    [ "$status" -eq 0 ]
    [ "$output" = $'org\nother\nrestored' ]
}
