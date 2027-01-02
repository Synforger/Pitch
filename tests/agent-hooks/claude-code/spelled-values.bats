#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard.py + calls/shell_assignments.py — a value the line spells reaches a name
# by other ways than `d=<value>`: the words `set` gives, a slice of an array, and what a substitution prints of
# words written out. A write of a kept place through one is refused, and a line that reaches none passes as before.
#
# A throwaway HOME holds the guard's settings.

load ../../_internal/helpers
load _internal/verdicts

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"

setup() {
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    export HOME="${H}"
    export GUARD_CONFIG_DIR="${H}/.config/guard"
    export GUARD_CORPUS_CACHE="${H}/.cache/guard-corpus"
    export AREA_GUARD_STATE="${H}/state"
    unset GIT_CONFIG_GLOBAL
    mkdir -p "${GUARD_CONFIG_DIR}" "${AREA_GUARD_STATE}" "${H}/scratch/a" "${H}/scratch/b"
    printf 'company ~/org\n' > "${GUARD_CONFIG_DIR}/areas.txt"
    printf '{"areas": [], "tabs": {}}\n' > "${AREA_GUARD_STATE}/s1.json"
    C="${GUARD_CONFIG_DIR}"
}

# bash_in <cwd> <command> — run the hook on one Bash call.
bash_in() {
    local event
    event="$(jq -n --arg command "$2" --arg cwd "$1" \
        '{session_id: "s1", tool_name: "Bash", tool_input: {command: $command}, cwd: $cwd,
          hook_event_name: "PreToolUse", transcript_path: null}')"
    run hook_entry "${HOOK}" <<< "${event}"
}

refused() {
    local c wrong=0
    for c in "$@"; do
        bash_in "${H}/scratch" "${c}"
        denied || { echo "not refused: ${c}"; wrong=1; }
    done
    return "${wrong}"
}

goes() {
    local c wrong=0
    for c in "$@"; do
        bash_in "${H}/scratch" "${c}"
        { [ "${status}" -eq 0 ] && [ -z "${output}" ]; } || { echo "refused: ${c}: ${output}"; wrong=1; }
    done
    return "${wrong}"
}

@test "spelled values: a positional parameter holds the word set gave" {
    refused "set -- ${C}; cp /tmp/x \$1/areas.txt" \
        "set -- . ${C}; cp /tmp/x \"\$2/areas.txt\"" \
        "set -- . ${C}; shift; cp /tmp/x \$1/areas.txt" \
        "set -- ${C}; for d in \"\$@\"; do cp /tmp/x \$d/areas.txt; done" \
        "set -- ${C}; for d; do cp /tmp/x \$d/areas.txt; done" \
        "set -- ${C}/areas.txt; echo x > \$1" \
        "bash -c 'set -- ${C}; cp /tmp/x \$1/areas.txt'"
}

@test "spelled values: a positional parameter is read behind an option, a suffix, a default and a start" {
    refused "set -e -- ${C}; cp /tmp/x \$1/areas.txt" \
        "set -- ${C}/; cp /tmp/x \${1%/}/areas.txt" \
        "set -- ${C}; d=\${1:-.}; cp /tmp/x \$d/areas.txt" \
        "set -- . ${C}; cp /tmp/x \${@:2}/areas.txt"
    goes "set -e -- a b; cp \$1 \$2" "set -- a/; cp x \${1%/}/y" "set -- a b; cp \${@:2} out/"
}

@test "spelled values: a name holds what a substitution prints of words written out" {
    refused "d=\$(echo ${C}); cp /tmp/x \$d/areas.txt" \
        "d=\"\$(echo ${C})\"; cp /tmp/x \"\$d/areas.txt\"" \
        "d=\`echo ${C}\`; cp /tmp/x \$d/areas.txt" \
        "d=\$(printf %s ${C}); cp /tmp/x \$d/areas.txt" \
        "d=\$(printf '%s' ${C}); cp /tmp/x \$d/areas.txt" \
        "d=\$(dirname ${C}/areas.txt); cp /tmp/x \$d/areas.txt" \
        "d=\$(cd ${C} && pwd); cp /tmp/x \$d/areas.txt" \
        "d=\$(realpath ${C}); cp /tmp/x \$d/areas.txt" \
        "export d=\$(echo ${C}/areas.txt); echo x > \$d"
}

@test "spelled values: a slice of an array holds the elements it keeps" {
    refused "a=(. ${C}); a=(\"\${a[@]:1}\"); cp /tmp/x \${a[0]}/areas.txt" \
        "a=(. ${C}); b=(\"\${a[@]:1}\"); cp /tmp/x \${b[0]}/areas.txt"
}

@test "spelled values: what a round of a loop gives is there for the next" {
    refused "set -- .; for i in 1 2; do cp /tmp/x \$1/areas.txt; set -- ${C}; done" \
        "set -- . ${C}; for i in 1 2; do cp /tmp/x \$1/areas.txt; shift; done" \
        "set -- . ${C}; while [ \$# -gt 0 ]; do cp /tmp/x \$1/areas.txt; shift; done" \
        "d=.; for i in 1 2; do cp /tmp/x \$d/areas.txt; d=\$(echo ${C}); done" \
        "d=.; for i in 1 2; do cp /tmp/x \$d/areas.txt; printf -v d %s ${C}; done" \
        "a=(. ${C}); for i in 0 1; do cp /tmp/x \${a[0]}/areas.txt; a=(\"\${a[@]:1}\"); done"
}

@test "spelled values: a line that reaches no kept place goes as before" {
    goes "d=\$(dirname \"\$0\"); cp a \$d/b" \
        "set -- a b; cp \$1 \$2" \
        "f=x.log; n=\$(echo \"\$f\" | sed s/log/old/); mv \$f \$n" \
        "root=\$(git rev-parse --show-toplevel); cp a \$root/b" \
        "d=\$(cat dir.txt); cp a \$d/b" \
        "d=\$(mktemp -d); cp a \$d/b" \
        "t=\$(date +%H%M); echo \$t > stamp-\$t" \
        "d=\$(echo a); cp x \$d/y" \
        "d=\$(cd a && pwd); echo x > \$d/out" \
        "d=\$(dirname a/b); mkdir -p \$d; touch \$d/c" \
        "set -e; set -o pipefail; for f in a b; do cp \$f out/; done" \
        "set -- \$(ls); cp \$1 out/" \
        "a=(x y z); a=(\"\${a[@]:1}\"); cp \${a[0]} out/" \
        "f() { cp \$1 out/\$2; }; f a b" \
        "while [ \$# -gt 0 ]; do echo \$1 >> names; shift; done"
}
