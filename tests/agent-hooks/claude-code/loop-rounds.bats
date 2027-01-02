#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard.py + opened_loops.py — what one round of a loop leaves behind (the folder the
# shell stands in, what a name holds) is there for the next, and a function runs where it is called: a write the
# second round makes of a kept place is refused, and a loop that reaches none passes as before.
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

@test "loop rounds: a write is judged from the folder an earlier round moved to" {
    refused "for i in 1 2; do cp /tmp/x areas.txt; cd ${C}; done" \
        "for i in 1 2; do echo x > areas.txt; cd ${C}; done" \
        "for ((i=0; i<2; i++)); do cp /tmp/x areas.txt; cd ${C}; done" \
        "n=0; while [ \$n -lt 2 ]; do cp /tmp/x areas.txt; cd ${C}; n=\$((n+1)); done" \
        "until false; do cp /tmp/x areas.txt; cd ${C}; done" \
        "for i in 1 2; do cp /tmp/x areas.txt; pushd ${C} >/dev/null; done" \
        "bash -c 'for i in 1 2; do cp /tmp/x areas.txt; cd ${C}; done'"
}

@test "loop rounds: a write is judged with what an earlier round put in a name" {
    refused "d=.; for i in 1 2; do cp /tmp/x \$d/areas.txt; d=${C}; done" \
        "d=.; for i in 1 2; do cp /tmp/x \"\$d/areas.txt\"; d=\"${C}\"; done" \
        "d=; for i in 1 2; do cp /tmp/x \"\${d}areas.txt\"; d=${C}/; done" \
        "d=.; n=y; for i in 1 2; do cp /tmp/x \$d/\$n; d=${C}; n=areas.txt; done" \
        "a=(.); for i in 1 2; do cp /tmp/x \${a[0]}/areas.txt; a=(${C}); done" \
        "d=.; while true; do cp /tmp/x \$d/areas.txt; export d=${C}; done"
}

@test "loop rounds: a function's body is judged where it is called" {
    refused "f() { cp /tmp/x areas.txt; cd ${C}; }; f; f" \
        "function f { cp /tmp/x areas.txt; cd ${C}; }; f; f" \
        "f() { :; }; for i in 1 2; do f; f() { cp /tmp/x areas.txt; }; cd ${C}; done" \
        "g() { cp /tmp/x \$d/areas.txt; }; d=.; for i in 1 2; do g; d=${C}; done" \
        "g() { cp /tmp/x \$d/areas.txt; }; d=.; g; d=${C}; g"
}

@test "loop rounds: a loop that reaches no kept place goes as before" {
    goes "for f in a b; do cd \$f && make; cd ..; done" \
        "while read f; do cp \"\$f\" out/; done < list" \
        "i=0; while [ \$i -lt 3 ]; do i=\$((i+1)); echo \$i > n.txt; done" \
        "for d in */; do (cd \$d && git status --short > ../status.txt); done" \
        "for f in *.log; do n=\${f%.log}; mv \"\$f\" \"\$n.old\"; done" \
        "for i in 1 2 3; do echo \"== \$i\"; python3 -c 'print(1)' > out.\$i; done" \
        "for d in a b; do pushd \$d >/dev/null; ls > list.txt; popd >/dev/null; done" \
        "until [ -f done.flag ]; do sleep 5; done; echo ok > result" \
        "for f in \$(ls); do d=\$(dirname \$f); mkdir -p out/\$d; cp \$f out/\$d/; done" \
        "total=0; for f in *.txt; do n=\$(wc -l < \$f); total=\$((total+n)); done; echo \$total > total" \
        "for i in 1 2; do for j in a b; do cd \$j; echo \$i >> seen; cd ..; done; done" \
        "say() { echo \"\$@\" >> log; }; for f in a b; do say \$f; done" \
        "while IFS= read -r line; do set -- \$line; echo \"\$1\" >> names; done < list"
}
