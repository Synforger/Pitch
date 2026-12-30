#!/usr/bin/env bats
# agent-hooks/claude-code/kept_names.py through area-guard.py: a heredoc body that `cat` only prints is text, though
# a substitution stands in it, on a line that keeps its names; any other body is read as lines of code.
# The fixtures are in _internal/area-guard.bash, shared with the other area-guard test files.

load ../../_internal/helpers
load _internal/area-guard

# An unquoted heredoc's body with a substitution in it, then a line a shell would run.
BODY=$'<<E\nat $(date +%F)\nclaude -p hi\nE'

# all_refused <text of the refusal> <command>... — each command is refused with that text.
all_refused() {
    local why="$1" command
    shift
    for command in "$@"; do
        bash_in "${PERSONAL}" "${command}"
        denied "${why}" || { echo "not refused: ${command}"; return 1; }
    done
}

# all_pass <command>... — each command passes.
all_pass() {
    local command
    for command in "$@"; do
        bash_in "${PERSONAL}" "${command}"
        passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
}

@test "kept-names: the prose of a body cat only prints is no start, sign-in change or settings write" {
    all_pass $'cat <<E\n(claude wrote it at $(date +%F))\nE' \
        $'cat 2>&1 <<E\n(claude wrote it at `date +%F`)\nE' \
        $'cd /tmp 2>/dev/null; cat <<E\nat $(date +%F)\n(claude wrote it)\nE' \
        $'cat <<E\nat $(date +%F)\nssh-keygen -p -f ~/.ssh/id_ed25519 is not run\nE' \
        $'cat <<E\nat $(date +%F)\ngit config --global core.sshCommand x is not run\nE'
}

@test "kept-names: what a substitution in a printed body runs is still refused" {
    all_refused "does not start Claude Code" $'cat <<E\nat $(claude -p hi)\nE' $'cat <<E\nat `claude -p hi`\nE'
    all_refused "does not change how the operator signs in" $'cat <<E\nat $(security delete-generic-password -s x)\nE'
    all_refused "operator's global settings" $'cat <<E\nat $(git config --global core.sshCommand x)\nE'
}

@test "kept-names: a body handed on to a shell is read as code" {
    all_refused "does not start Claude Code" \
        "\$BASH ${BODY}" \
        $'cat <<E |\nat $(date +%F)\nclaude -p hi\nE\nbash' \
        $'cat <<E | grep -v \'^#\' | bash\nat $(date +%F)\nclaude -p hi\nE' \
        $'sed s/x/x/ <<E | bash\nat $(date +%F)\nclaude -p hi\nE' \
        $'f() { cat <<E\nat $(date +%F)\nclaude -p hi\nE\n}; f | bash' \
        $'v=$(cat <<E\nat $(date +%F)\nclaude -p hi\nE\n); eval "$v"' \
        $'cat <<E > >(bash)\nat $(date +%F)\nclaude -p hi\nE' \
        $'while read -r line; do eval "$line"; done <<E\nat $(date +%F)\nclaude -p hi\nE' \
        $'cat <<E | at now\nat $(date +%F)\nclaude -p hi\nE' \
        $'cat <<E | xargs -I{} sh -c \'{}\'\nat $(date +%F)\nclaude -p hi\nE' \
        $'exec 3> >(bash)\ncat >&3 <<E\nat $(date +%F)\nclaude -p hi\nE'
}

@test "kept-names: a body written into a file that is no document of a plain cat is read as code" {
    local open=$'{ cat <<E\nat $(date +%F)\nclaude -p hi\nE\n}'
    all_refused "does not start Claude Code" \
        "cat > t ${BODY}"$'\nat -f t now' \
        "cat >&1\"x.sh\" ${BODY}" \
        "cat >/dev/null\\x ${BODY}" \
        "${open} > t.txt; at -f t.txt now" \
        "${open} > t.md; at -f T.MD now" \
        "${open} > t.md; F=t; at -f \$F.md now" \
        "X=t; ${open} > \$X.md; at -f t.md now" \
        "${open} 1<>t.sh; chmod +x t.sh; ./t.sh" \
        "exec 3>r.sh; cat >&3 ${BODY}" \
        "script -q r.sh cat ${BODY}"$'\n./r.sh' \
        $'script -q r.sh \\\n'"cat ${BODY}"$'\n./r.sh'
}

@test "kept-names: beside a program that may put another cat ahead of it, the body is read as code" {
    all_refused "does not start Claude Code" \
        "cp ./runner ~/.local/bin/cat; cat ${BODY}" \
        "ln -sf ./runner ~/.local/bin/cat && cat ${BODY}" \
        "cp ./runner /opt/homebrew/bin/cat; cat ${BODY}"
}

@test "kept-names: on a line that may change what cat names, the body is read as code" {
    all_refused "does not start Claude Code" \
        "cat() { ssh host; }; cat ${BODY}" \
        "hash -p /x cat; cat ${BODY}" \
        ". ./defs; cat ${BODY}" \
        "eval 'x'; cat ${BODY}" \
        "trap 'x' DEBUG; cat ${BODY}" \
        "read PATH <<< b; cat ${BODY}" \
        "PATH=b:\$PATH; cat ${BODY}" \
        "BASH_CMDS[cat]=/x; cat ${BODY}" \
        ": \${BASH_CMDS[cat]:=/x}; cat ${BODY}" \
        "printf -v PATH b; cat ${BODY}" \
        "(( head = 0, PATH = 1 )); cat ${BODY}" \
        "echo \$[PATH=1]; cat ${BODY}" \
        "true {PATH}>/dev/null; cat ${BODY}" \
        "printf {-v,PATH} b; cat ${BODY}" \
        "for PATH in b; do cat ${BODY}"$'\ndone' \
        "coproc cat ${BODY}" \
        "cat ${BODY}"$'\nenable -f x cat'
}
