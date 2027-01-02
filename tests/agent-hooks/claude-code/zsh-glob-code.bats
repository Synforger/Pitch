#!/usr/bin/env bats
# _common/glob_qualifiers.py + _common/shell_commands.py — the code zsh runs out of a glob's qualifiers is read as a
# command line of the call.
#
# A throwaway HOME holds the guard's settings and a repository; nothing a test hands the hook runs.

load ../../_internal/helpers

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"

setup() {
    setup_words
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    REPO="${H}/repos/tool"
    mkdir -p "${REPO}" "${H}/org" "${GUARD_CONFIG_DIR}"
    git init -q "${REPO}"
    git -C "${REPO}" remote add origin "${SYNFORGER_URL}"
    export HOME="${H}"
    export AREA_GUARD_STATE="${H}/state"
    unset GIT_CONFIG_GLOBAL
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

SEND='git push --no-verify origin main'

@test "glob qualifiers: the code of e is read, typed and handed to zsh" {
    judged denied \
        "ls *(e:'${SEND}':)" \
        "zsh -c \"ls *(e:'${SEND}':)\"" \
        "cd ${REPO} && ls **/*(.e:'${SEND}':)" \
        "zsh -c 'ls *(^e:\"${SEND}\":)'" \
        "zsh -c 'ls *(N,u:me:e:\"${SEND}\":)'" \
        "zsh -c 'ls *(f:u+r:e:\"${SEND}\":)'" \
        "zsh -c 'ls *(.om[1]e:\"${SEND}\":)'" \
        "zsh -c 'ls (a|b)(e:\"${SEND}\":)'" \
        "zsh -c 'ls f<1-9>(e:\"${SEND}\":)'" \
        "ls *(.) *(e:'${SEND}':)"
}

@test "glob qualifiers: every way zsh reads the delimiters of e" {
    judged denied \
        "zsh -c 'print -l *(e{${SEND}})'" \
        "zsh -c 'print -l *(e[${SEND}])'" \
        "zsh -c 'print -l *(e[\"${SEND}\"])'" \
        "zsh -c 'print -l *(e\\<\"${SEND}\"\\>)'" \
        "zsh -c 'print -l *(e.${SEND}.)'" \
        "zsh -c 'print -l *(e\":${SEND}:\")'" \
        "ls *(e:git\\ push\\ --no-verify\\ origin\\ main:)"
}

@test "glob qualifiers: the #q form and the codes that sort" {
    judged denied \
        "zsh -c 'setopt extendedglob; echo *(#qe:\"${SEND}\":)'" \
        "zsh -c 'setopt extendedglob; echo *(#q.)(#qe:\"${SEND}\":)'" \
        "zsh -c 'ls *(oe:\"${SEND}\":)'" \
        "zsh -c 'ls *(Oe:\"${SEND}\":)'" \
        "zsh -c 'f(){ ${SEND} }; ls *(+f)'"
}

@test "glob qualifiers: the flags behind (# open no comment, and what follows them is read" {
    judged denied \
        "ls *(#q.); ${SEND}" \
        "zsh -c 'ls *(#q.) && ${SEND}'"
}

@test "glob qualifiers: a list that runs nothing forbidden passes, and so does a text that only spells one" {
    judged passed \
        "ls *(.)" \
        "ls *(om[1])" \
        "zsh -c 'ls *(.Lm+1N)'" \
        "zsh -c 'ls *(e:\"[[ -s \$REPLY ]]\":)'" \
        "zsh -c 'ls *.txt(:e)'" \
        "echo '*(e:${SEND}:)'" \
        "git commit -m \"a glob such as *(e:${SEND}:) is read\""
}
