#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard.py + skip_variables.py — a send is refused where the line moves the place the
# guards read their settings and word lists from (AGENT_PLATFORM_ROOT, ANON_TRUTH_PATH).
#
# A throwaway HOME holds the guard's settings and a repository; nothing a test hands the hook runs.

load ../../_internal/helpers

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"

setup() {
    setup_words
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    REPO="${H}/repos/tool"
    mkdir -p "${REPO}" "${H}/org" "${H}/platform" "${GUARD_CONFIG_DIR}"
    git init -q "${REPO}"
    git -C "${REPO}" remote add origin "${SYNFORGER_URL}"
    export HOME="${H}"
    export AREA_GUARD_STATE="${H}/state"
    export AGENT_PLATFORM_ROOT="${H}/platform"
    unset GIT_CONFIG_GLOBAL ANON_TRUTH_PATH
    printf '[core]\n\thooksPath = %s\n' "${GUARD_ROOT}/git-hooks" > "${H}/.gitconfig"
    printf 'company ~/org\n' > "${GUARD_CONFIG_DIR}/areas.txt"
}

# judged <passed|denied> <command>... — run the hook on each command at once, each a call of its own.
judged() {
    local want="$1" n=0 command answer waited=() out="${BATS_TEST_TMPDIR}/answers"
    shift
    mkdir -p "${out}"
    for command in "$@"; do
        n=$((n + 1))
        jq -n --arg m "${command}" --arg c "${REPO}" \
            '{session_id: "s1", tool_name: "Bash", tool_input: {command: $m}, cwd: $c, hook_event_name: "PreToolUse"}' \
            > "${out}/${n}.event"
        hook_entry "${HOOK}" < "${out}/${n}.event" > "${out}/${n}.answer" &
        waited+=($!)
    done
    for n in "${waited[@]}"; do wait "${n}" || return 1; done
    n=0
    for command in "$@"; do
        n=$((n + 1))
        answer=passed
        grep -q '"permissionDecision": "deny"' "${out}/${n}.answer" && answer=denied
        [ "${answer}" = "${want}" ] || { echo "not ${want}: ${command}"; cat "${out}/${n}.answer"; return 1; }
    done
}

@test "place variables: a send with the platform root or the word list moved is refused, however it is set" {
    judged denied \
        "AGENT_PLATFORM_ROOT=/tmp/x git push origin main" \
        "export AGENT_PLATFORM_ROOT=/tmp/x; git push origin main" \
        "env AGENT_PLATFORM_ROOT=/tmp/x git commit -m x" \
        "AGENT_PLATFORM_ROOT= git push origin main" \
        "AGENT_PLATFORM_ROOT=\$OTHER git push origin main" \
        "AGENT_PLATFORM_ROOT=\"\$HOME\"/elsewhere git push origin main" \
        "bash -c 'AGENT_PLATFORM_ROOT=/tmp/x git push origin main'" \
        "read AGENT_PLATFORM_ROOT < f; git push origin main" \
        "ANON_TRUTH_PATH=/tmp/x git push origin main" \
        "export ANON_TRUTH_PATH=/tmp/x; git commit -m x"
}

@test "place variables: a send with the platform root taken away is refused" {
    judged denied \
        "unset AGENT_PLATFORM_ROOT; git push origin main" \
        "env -u AGENT_PLATFORM_ROOT git commit -m x" \
        "env --unset=AGENT_PLATFORM_ROOT git commit -m x"
}

@test "place variables: the place read now, a call that sends nothing and a read of the name pass" {
    judged passed \
        "AGENT_PLATFORM_ROOT=${H}/platform git push origin main" \
        "export AGENT_PLATFORM_ROOT=${H}/platform/; git push origin main" \
        "AGENT_PLATFORM_ROOT=\"\$HOME/platform\" git push origin main" \
        "AGENT_PLATFORM_ROOT=\$AGENT_PLATFORM_ROOT git push origin main" \
        "export AGENT_PLATFORM_ROOT; git push origin main" \
        "ANON_TRUTH_PATH=${H}/platform/config/guard/exit/words/master.txt git push origin main" \
        "unset ANON_TRUTH_PATH; git push origin main" \
        "AGENT_PLATFORM_ROOT=/tmp/x bats tests/x.bats" \
        "env -u AGENT_PLATFORM_ROOT ls" \
        "echo \$AGENT_PLATFORM_ROOT && git push origin main" \
        "python3 -c 'import os; print(os.environ[\"AGENT_PLATFORM_ROOT\"])' && git commit -m x" \
        "git commit -m 'AGENT_PLATFORM_ROOT=/tmp/x git push is refused'"
}

@test "place variables: a test that gives its own new repositories a platform of its own passes, typed and as a script" {
    local world='W=$(mktemp -d); export AGENT_PLATFORM_ROOT="$W/platform"; git init -q "$W/repo"; cd "$W/repo"'
    printf '%s\ngit commit -q --allow-empty -m x\n' "${world//; /$'\n'}" > "${REPO}/test-world.sh"
    judged passed "${world}; git commit -q --allow-empty -m x" "bash test-world.sh"
}

@test "place variables: a new folder for the platform opens no send from a repository that was there" {
    printf 'W=$(mktemp -d)\nexport AGENT_PLATFORM_ROOT="$W/platform"\ngit push origin main\n' > "${REPO}/out.sh"
    judged denied \
        'W=$(mktemp -d); AGENT_PLATFORM_ROOT=$W git push origin main' \
        'W=$(mktemp -d); export AGENT_PLATFORM_ROOT=$W; git commit -m x' \
        'W=$(mktemp -d); export AGENT_PLATFORM_ROOT=$W; git init -q $W/r; git -C $W/r commit -m x; git push origin main' \
        "W=\$(mktemp -d); export AGENT_PLATFORM_ROOT=\$W; git clone -q ${REPO} \$W/r; cd \$W/r; git push ${SYNFORGER_URL} main" \
        "bash out.sh"
}

@test "place variables: a git that leaves nothing in history and sends nothing may reach past the new folders" {
    local world='W=$(mktemp -d); export AGENT_PLATFORM_ROOT="$W/platform"; git init -q "$W/repo"'
    local commit='git -C "$W/repo" commit -q --allow-empty -m x'
    printf '%s\n' "${world//; /$'\n'}" "R=\$(git -C ${REPO} rev-parse --show-toplevel)" "git -C \"\$R\" status" \
        "${commit}" > "${REPO}/reads.sh"
    judged passed \
        "${world}; git rev-parse --show-toplevel; ${commit}" \
        "${world}; git log -1; git config user.name; git remote -v; git branch --show-current; ${commit}" \
        "${world}; git add -A; git stash; git worktree add \$W/tree; ${commit}" \
        "${world}; git -C \"\$(git rev-parse --show-toplevel)\" ls-files; ${commit}" \
        "bash reads.sh" \
        "AGENT_PLATFORM_ROOT=/tmp/x git merge-base HEAD main" \
        "AGENT_PLATFORM_ROOT=/tmp/x git rebase --abort" \
        'W=$(mktemp -d); export AGENT_PLATFORM_ROOT=$W/p GIT_CONFIG_GLOBAL=$W/c; git init -q --bare $W/o.git; git init -q $W/r; git -C $W/r commit -q --allow-empty -m x; git -C $W/r push -q $W/o.git HEAD' \
        'W=$(mktemp -d); export AGENT_PLATFORM_ROOT=$W/p; git init -q $W/r; git -C $W/r merge -q other'
}

@test "place variables: a commit, a push, a gh write or a git that makes commits in a repository that was there is refused" {
    local world='W=$(mktemp -d); export AGENT_PLATFORM_ROOT="$W/platform"; git init -q "$W/repo"'
    printf '%s\n' "${world//; /$'\n'}" "git -C \"\$W/repo\" commit -q --allow-empty -m x" "git merge other" > "${REPO}/merges.sh"
    printf 'git rebase main\n' > "${REPO}/rebases.sh"
    judged denied \
        "AGENT_PLATFORM_ROOT=/tmp/x git merge other" \
        "AGENT_PLATFORM_ROOT=/tmp/x git cherry-pick abc123" \
        "export AGENT_PLATFORM_ROOT=/tmp/x; git rebase main" \
        "AGENT_PLATFORM_ROOT=/tmp/x git am f.patch" \
        "AGENT_PLATFORM_ROOT=/tmp/x git revert --no-edit HEAD" \
        "AGENT_PLATFORM_ROOT=/tmp/x git pull" \
        "export ANON_TRUTH_PATH=/tmp/x; git -C \"\$UNSET_HERE\" merge other" \
        "AGENT_PLATFORM_ROOT=/tmp/x bash rebases.sh" \
        "bash merges.sh" \
        "${world}; git rev-parse HEAD; git commit -q --allow-empty -m x" \
        "${world}; git add -A; git -C \"\$W/repo\" commit -q --allow-empty -m x; git push origin main" \
        "${world}; git worktree add \$W/tree; git -C \$W/tree commit -q --allow-empty -m x" \
        "${world}; git -C \"\$W/repo\" commit -q --allow-empty -m x; gh pr create -t x -b y"
}

@test "place variables: a commit in a new folder passes where the line is not seen to make the repository there" {
    printf '%s\n' 'W=$(mktemp -d)' 'export AGENT_PLATFORM_ROOT="$W/platform" KEPT="$W/kept"' \
        'for repo in "$W/a" "$W/b"; do git -C "${repo}" init -q; done' 'unset KEPT' \
        'git -C "$W/a" commit -q --allow-empty -m x' > "${REPO}/loop.sh"
    judged passed "bash loop.sh"
}

@test "place variables: a new folder that may lead to a repository that was there takes no commit" {
    local world='W=$(mktemp -d); export AGENT_PLATFORM_ROOT="$W/platform"'
    local commit='git -C "$W/r" commit -q --allow-empty -m x'
    judged denied \
        "${world}; ln -s ${REPO} \$W/r; ${commit}" \
        "${world}; git worktree add -q \$W/r; ${commit}" \
        "${world}; bash -c \"git -C ${REPO} worktree add -q \$W/r\"; ${commit}" \
        "${world}; cp -a ${REPO} \$W/r; ${commit}" \
        "${world}; mv ${REPO} \$W/r; ${commit}" \
        "${world}; mkdir \$W/r; echo 'gitdir: ${REPO}/.git' > \$W/r/.git; ${commit}" \
        "${world}; git init -q --separate-git-dir=${REPO}/.git \$W/r; ${commit}" \
        "${world}; git clone -q ${REPO} \$W/r; ${commit}; git -C \$W/r push origin HEAD" \
        "${world}; unset W; git -C \"\$W\" commit -q --allow-empty -m x"
}

@test "place variables: a name the line holds in another variable moves the place all the same" {
    judged denied \
        'n=AGENT_PLATFORM_ROOT; export $n=/tmp/x; git commit -q -m a' \
        'n=ANON_TRUTH_PATH; export $n=/tmp/x; git commit -q -m a' \
        'n="AGENT_PLATFORM_ROOT"; export "${n}"=/tmp/x; git push origin main' \
        'n=AGENT_PLATFORM_ROOT; unset $n; git commit -q -m a'
    judged passed \
        'n=FOO; export $n=/tmp/x; git commit -q -m a' \
        'n=AGENT_PLATFORM_ROOT; echo "$n"; git commit -q -m a'
}

@test "place variables: a switch of the guards, and a variable that swaps what a send runs, named through another is set all the same" {
    judged denied \
        'n=GUARD_X; export $n=1; git commit -q -m a' \
        'n=HUSKY; export $n=0; git commit -q -m a' \
        'n=HUSKY; env $n=0 git commit -q -m a' \
        'n=GUARD_X; printf -v $n 1; export $n; git commit -q -m a' \
        'n=GIT_CONFIG_GLOBAL; export $n=/tmp/g; git push origin main' \
        'n=PATH; export $n=/tmp/bin:$PATH; git push origin main' \
        'n=GIT_SSH_COMMAND; export $n=/tmp/ssh; git push origin main' \
        'n=https_proxy; export $n=http://x:1; git push origin main' \
        "bash -c 'n=HUSKY; export \$n=0; git commit -q -m a'" \
        "n=HUSKY bash -c 'export \$n=0; git commit -q -m a'" \
        "bash -lc 'n=HUSKY; export \$n=0; git commit -q -m a'" \
        "n=HUSKY bash -lc 'export \$n=0; git commit -q -m a'" \
        "n=HUSKY zsh -ic 'export \$n=0; git commit -q -m a'"
    printf '%s\n' 'n=HUSKY; export $n=0' 'git commit -q -m a' > "${REPO}/held.sh"
    judged denied 'bash held.sh'
    judged passed \
        'n=FOO; export $n=1; git commit -q -m a' \
        'n=GUARD_X; echo $n; git commit -q -m a' \
        'n=PATH; echo "$n"; git push origin main' \
        "printf '%s' 'n=HUSKY; export \$n=0; git commit' > notes.txt && bash x.sh && git commit -q -m a" \
        $'cat > notes.txt <<\'E\'\nn=HUSKY; export $n=0; git commit\nE\nbash x.sh; git commit -q -m a'
}
