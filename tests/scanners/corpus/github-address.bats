#!/usr/bin/env bats
# Which addresses corpus-scan.py takes for a GitHub repository, in each of its four uses: the remotes of a
# folder, the order a forced push waits for, the repository a `gh` call names and where `--dest` lives.

load ../../_internal/helpers

setup() {
    setup_words
    stub_ssh
    unset GIT_SSH_COMMAND GIT_SSH GH_REPO
    export GIT_CONFIG_NOSYSTEM=1
    WORK="${BATS_TEST_TMPDIR}/work"
    mkdir -p "${WORK}" "${BATS_TEST_TMPDIR}/client" "${GUARD_CONFIG_DIR}"
    CLIENT="$(cd -P "${BATS_TEST_TMPDIR}/client" && pwd)"
    WORK="$(cd -P "${WORK}" && pwd)"
    printf 'company %s\nclient  %s\n' "${WORK}" "${CLIENT}" > "${GUARD_CONFIG_DIR}/areas.txt"
    git init -q "${CLIENT}/repo"
    CORPUS="${GUARD_ROOT}/scanners/corpus/corpus-scan.py"
}

corpus() { run python3 "${CORPUS}" "$@"; }

# scan_call <python expression over `scan`, the loaded corpus-scan.py>
scan_call() {
    run python3 -c '
import importlib.util, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("corpus_scan", sys.argv[1])
scan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scan)
print(eval(sys.argv[2]))' "${CORPUS}" "$1"
}

@test "github address: the remotes of a folder, in every form that names a repository and no other host's" {
    local n=0 url
    for url in ssh://git@github.com:22/acme/port.git ssh://git@ssh.github.com:443/acme/over443.git \
        git@work:acme/alias.git git@work:acme/alias-again.git https://www.github.com/acme/www \
        git@github.com:acme/plain.git git@github-work:acme/named.git \
        git@github.example.com:acme/elsewhere.git git@gitlab.com:acme/gitlab.git /srv/git/acme/local.git; do
        n=$((n + 1))
        git -C "${CLIENT}/repo" remote add "r${n}" "${url}"
    done
    scan_call "' '.join(sorted(scan.remote_repos(Path('${CLIENT}/repo'))))"
    [ "$output" = "acme/alias acme/alias-again acme/named acme/over443 acme/plain acme/port acme/www" ] \
        || { echo "$output"; return 1; }
    # an alias is asked about once however many remotes use it; github.com and github-<alias> are not asked about
    [ "$(grep -cx git@work "${SSH_ASKED}")" -eq 1 ]
    ! grep -q -e '@github.com$' -e '@github-work$' "${SSH_ASKED}"
}

# ordered <url> <order|""> — what --force-order prints for a push to url.
ordered() {
    corpus --force-order --dest "$1"
    [ "$status" -eq 0 ] && [ "$output" = "$2" ] || { echo "$1: ${status} '${output}', wanted '$2'"; return 1; }
}

@test "github address: a forced push waits for the order in every form of the address, and when it cannot be told" {
    printf 'repo:acme/tool company order\nrepo:acme/* company\n' > "${GUARD_CONFIG_DIR}/destinations.txt"
    local url
    for url in ssh://git@github.com:22/acme/tool.git ssh://git@ssh.github.com:443/acme/tool.git \
        git@work:acme/tool.git https://www.github.com/acme/tool git@github.com:acme/tool.GIT \
        git+ssh://git@github.com/acme/tool.git git@github.byuser:acme/tool.git ssh://git@byuser/acme/tool.git \
        git@github.com.:acme/tool.git https://github.com./acme/tool git@work.:acme/tool.git; do
        ordered "${url}" order || return 1
    done
    # an entry of ssh for the user git is no entry for another one
    ordered other@github.byuser:acme/tool.git "" || return 1
    # the repository cannot be told: ssh does not answer, the path is not one repository, there is no address
    # a user ssh is not asked with, since its settings may hand the name to a shell (`Match exec "... %r"`)
    for url in git@broken:acme/tool.git git@github.com:team/acme/tool.git "" "ext::ssh git@github.com acme/tool" \
        '$(touch${IFS}x)@gitlab.com:acme/tool.git'; do
        ordered "${url}" order || return 1
    done
    # told, and not ordered: this machine's forms, a folder of this machine, another host
    for url in git@github.com:acme/other.git git@github-synforger:acme/other.git /srv/git/acme/tool.git \
        ../acme/tool.git file:///srv/git/acme/tool.git git@gitlab.com:acme/tool.git \
        git@github.example.com:acme/tool.git https://gitlab.com/acme/tool.git; do
        ordered "${url}" "" || return 1
    done
}

@test "github address: an alias only git's own ssh command knows cannot be told, and no order line asks nothing" {
    printf 'repo:acme/tool company order\n' > "${GUARD_CONFIG_DIR}/destinations.txt"
    ordered git@hidden:acme/tool.git "" || return 1
    GIT_SSH_COMMAND="ssh -F /some/config" ordered git@hidden:acme/tool.git order || return 1
    printf 'repo:acme/* company\n' > "${GUARD_CONFIG_DIR}/destinations.txt"
    ordered git@broken:acme/tool.git "" || return 1
    ordered "" "" || return 1
}

@test "github address: GitHub's alias for one more key, a name with a dot, cannot be told under an ssh command of git's own" {
    printf 'repo:acme/tool company order\n' > "${GUARD_CONFIG_DIR}/destinations.txt"
    local reader="${GUARD_ROOT}/scanners/words/_internal/audit_repository.py" url=git@github.com-repo-0:acme/tool.git
    ordered "${url}" "" || return 1
    [ -z "$(printf '%s' "${url}" | python3 "${reader}")" ]
    export GIT_SSH_COMMAND="ssh -F /some/config"
    ordered "${url}" order || return 1
    [ "$(printf '%s' "${url}" | python3 "${reader}")" = "acme/tool" ]
    # a host that only begins as GitHub's does is still another host
    for url in git@github.com.example.org:acme/tool.git git@github.common.example:acme/tool.git \
        git@github.com-x.example.org:acme/tool.git; do
        ordered "${url}" "" || return 1
        [ -z "$(printf '%s' "${url}" | python3 "${reader}")" ] || { echo "read as GitHub: ${url}"; return 1; }
    done
}

# gh_sends <what -R names> — the repositories a `gh` call naming it sends to.
gh_sends() { scan_call "' '.join(sorted(scan.gh_destinations(['pr', 'create', '-R', '$1'], Path('${CLIENT}/repo'))))"; }

@test "github address: what gh -R names, in every form, and not another host's repository" {
    local url
    for url in acme/tool github.com/acme/tool https://github.com/acme/tool ssh://git@github.com:22/acme/tool.git \
        ssh://git@ssh.github.com:443/acme/tool.git git@work:acme/tool.git https://www.github.com/acme/tool; do
        gh_sends "${url}"
        [ "$output" = "acme/tool" ] || { echo "${url}: '${output}'"; return 1; }
    done
    for url in git@github.example.com:acme/tool.git github.example.com/acme/tool git@gitlab.com:acme/tool.git; do
        gh_sends "${url}"
        [ "$output" = "" ] || { echo "${url}: '${output}'"; return 1; }
    done
}

# lives <url> <folder|OUTSIDE> — where --where puts a push from the client's repository to url.
lives() {
    corpus --where --dest "$1" --repo "${CLIENT}/repo"
    [ "$status" -eq 0 ] && [ "${lines[${#lines[@]}-1]}" = "$2" ] || { echo "$1: ${output}; wanted $2"; return 1; }
}

@test "github address: where --dest lives, in every form, for another host, and when it cannot be told" {
    seed_visibility acme/tool private
    printf 'repo:acme/* company\n' > "${GUARD_CONFIG_DIR}/destinations.txt"
    local url
    for url in git@github.com:acme/tool.git ssh://git@github.com:22/acme/tool.git \
        ssh://git@ssh.github.com:443/acme/tool.git git@work:acme/tool.git https://www.github.com/acme/tool \
        git@github.byuser:acme/tool.git git@github.com.:acme/tool.git; do
        lives "${url}" "${WORK}" || return 1
    done
    # not on GitHub, a folder of this machine: where the sending repository lives
    for url in /srv/git/acme/tool.git ../tool.git file:///srv/git/acme/tool.git; do
        lives "${url}" "${CLIENT}/repo" || return 1
    done
    # not on GitHub, a machine areas.txt names no folder of: outside every area
    for url in git@github.example.com:acme/tool.git git@gitlab.com:acme/tool.git https://gitlab.com/acme/tool.git; do
        lives "${url}" OUTSIDE || return 1
    done
    # cannot be told: outside every area, so it is checked against every one
    for url in git@broken:acme/tool.git git@github.com:team/acme/tool.git; do
        lives "${url}" OUTSIDE || return 1
    done
    # a root declared on another machine is still that area, whatever ssh says of the machine's name
    printf 'company host:broken:/srv/company\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    lives git@broken:/srv/company/tool.git "${WORK}" || return 1
}
