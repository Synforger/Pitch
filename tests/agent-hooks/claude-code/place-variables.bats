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
