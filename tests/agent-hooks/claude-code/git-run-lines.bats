#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard: a line git hands to a shell by words of the call (`git rebase -x <line>`,
# `git -c core.editor=<line>`) is read as a command line of the call. The fixtures are in _internal/area-guard.bash,
# shared with area-guard.bats.

load ../../_internal/helpers
load _internal/area-guard

# A file that sets a variable of the guards' own, written by the line that then has git read it.
SETS=$'cat > t.sh <<\'EOF\'\nexport GUARD_X=1\nEOF\n'
HARMLESS=$'cat > t.sh <<\'EOF\'\nexport FOO=1\nEOF\n'
SOURCED=". ./t.sh; git push origin main"

@test "git run lines: a variable written to a file stops the send a line handed to git runs" {
    local door
    while IFS= read -r door; do
        bash_in "${PERSONAL}" "${SETS}${door//LINE/${SOURCED}}"
        denied "sends with" || { echo "not refused: ${door}"; return 1; }
    done <<'DOORS'
git rebase -x 'LINE' main
git rebase --exec='LINE' main
git rebase -i -x 'true' -x 'LINE' main
git rebase -ix'LINE' main
git bisect run sh -c 'LINE'
git submodule -q foreach --recursive 'LINE'
git filter-branch --msg-filter='LINE' HEAD
git difftool --extcmd 'LINE' HEAD~1
git -c alias.x='!LINE' x
git -c sequence.editor='LINE' rebase -i main
GIT_SEQUENCE_EDITOR='LINE' git rebase -i main
GIT_EDITOR='LINE' git commit --amend
git -c core.fsmonitor='LINE' status
git -c core.pager='LINE' log
git -c credential.helper='!LINE' fetch
git fetch --upload-pack='LINE' origin
git clone --upload-pack='LINE' o.git new
git clone -u 'LINE' o.git new
git clone -qu'LINE' o.git new
git archive --remote=o.git --exec='LINE' HEAD
git grep -O'LINE' x
git -c remote.origin.receivepack='LINE' push origin main
git -c interactive.diffFilter='LINE' add -p
DOORS
}

@test "git run lines: a send that skips the hooks is refused inside the line git runs" {
    local command
    for command in "git rebase --exec 'git push --no-verify origin main' main" \
                   "git submodule foreach git push --no-verify" \
                   "git bisect run git push --no-verify" \
                   "GIT_EDITOR='git push --no-verify origin main' git rebase -i main" \
                   "git -c alias.x='!git push origin main' x --no-verify" \
                   "git -c alias.p='push --no-verify' p origin main" \
                   "git -c core.hooksPath=/dev/null -c alias.p=push p origin main"; do
        bash_in "${PERSONAL}" "${command}"
        denied || { echo "not refused: ${command}"; return 1; }
    done
}

@test "git run lines: the line runs in the folder git is given" {
    local unhooked="${H}/repos/unhooked"
    git init -q "${unhooked}"
    git -C "${unhooked}" remote add origin git@github.com:o/r.git
    git -C "${unhooked}" config core.hooksPath /dev/null
    bash_in "${PERSONAL}" "git -C ${unhooked} rebase -x 'git push origin main' main"
    denied
    # A plain alias keeps the call's `-C`, which is then read once.
    bash_in "${H}/repos" "git -C unhooked -c alias.p=push p origin main"
    denied
}

@test "git run lines: a line with no variable and no skip passes where it did" {
    local command
    for command in "git rebase -x 'make test' main" \
                   "${HARMLESS}git rebase -x '${SOURCED}' main" \
                   "git rebase -x 'npm test && git commit --amend --no-edit' main" \
                   "git -c credential.helper='!gh auth git-credential' fetch origin" \
                   "git -c credential.helper='!/opt/homebrew/bin/gh auth git-credential' fetch origin" \
                   "git -c credential.helper= -c core.pager=cat log -1" \
                   "GIT_EDITOR=true git rebase --continue" \
                   "GIT_SEQUENCE_EDITOR=: git rebase -i --autosquash main" \
                   "git -c sequence.editor='sed -i -e s/pick/edit/' rebase -i main" \
                   "git grep -O'less' x" "git submodule foreach 'git status'" "git bisect run make test"; do
        bash_in "${PERSONAL}" "${command}"
        passed || { echo "refused: ${command}"; return 1; }
    done
}
