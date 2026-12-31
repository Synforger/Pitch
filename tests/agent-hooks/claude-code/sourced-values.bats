#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard.py + calls/shell_assignments.py — what a file read with `.` or `source` may set is
# judged beside what each name held before the line sourced it.
#
# The fixtures of hand-after.bats (`tell`): a session that has read inside the client `bolt`, the client `acme` it has
# not read, and a folder in no area. `x.sh` there names a file and a folder of `acme` in P and D.

load ../../_internal/helpers
load _internal/verdicts
load _internal/hand-after

setup() {
    hand_setup
    printf 'the second client keeps its own notes\n' > "${BOLT}/n.md"
    read_in "${BOLT}/n.md"
    printf 'keep\n' > "${ACME}/f.txt"
    printf 'P=%s\nD=%s\n' "${ACME}/f.txt" "${ACME}" > "${OUT}/x.sh"
    printf 'import sys\nfor path in sys.argv[1:]:\n    open(path, "w").write("changed\\n")\n' > "${OUT}/w.py"
}

# judged <line>: the hook's answer before the line runs from the folder in no area
judged() {
    run hook_entry "${HOOK}" <<< "$(jq -n --arg x "$1" --arg c "${OUT}" \
        '{session_id: "s1", tool_name: "Bash", tool_input: {command: $x}, cwd: $c, hook_event_name: "PreToolUse"}')"
}

refused() {
    local line
    for line in "$@"; do
        judged "${line}"
        denied "acme" || { echo "not refused: ${line} :: ${output}"; return 1; }
    done
}

passed() {
    local line
    for line in "$@"; do
        judged "${line}"
        [ "${status}" -eq 0 ] && ! denied || { echo "refused: ${line} :: ${output}"; return 1; }
    done
}

@test "a value a sourced file sets is judged where a write names it" {
    printf '. ./x.sh\n' > "${OUT}/y.sh"
    printf 'if true; then\n  Q=%s\nfi\n' "${ACME}/f.txt" > "${OUT}/z.sh"
    refused 'P=mine; . ./x.sh; python3 w.py "$P"' \
        'P=mine; source ./x.sh; echo y > "$P"' \
        '. ./x.sh; echo y > "$P"' \
        '. ./x.sh; cp w.py "${P}"' \
        "printf 'R=%s\\n' ${ACME}/f.txt > v.sh; . ./v.sh; echo y > \"\$R\"" \
        'P=mine; . ./y.sh; echo y > "$P"' \
        'Q=mine; . ./z.sh; echo y > "$Q"' \
        'X=./x.sh; . "$X"; echo y > "$P"' \
        'f() { . ./x.sh; }; f; echo y > "$P"' \
        "bash -c '. ./x.sh; echo y > \"\$P\"'"
}

@test "a folder a sourced file names is judged where a cd or a removal goes to it" {
    printf '. ./x.sh\necho y > "$P"\n' > "${OUT}/s.sh"
    refused 'D=mine; . ./x.sh; cd "$D"; echo y > f.txt' \
        '. ./x.sh; cd "$D" && echo y > f.txt' \
        'D=mine; . ./x.sh; cd "$D"; rm f.txt' \
        '. ./x.sh; rm -rf "$D"/f.txt' \
        'bash s.sh'
}

@test "a line that sources a file and writes elsewhere passes" {
    mkdir -p "${OUT}/.venv/bin" "${OUT}/mine"
    printf 'VIRTUAL_ENV=%s/.venv\nPATH="$VIRTUAL_ENV/bin:$PATH"\nexport PATH\n' "${OUT}" > "${OUT}/.venv/bin/activate"
    printf 'X=hello\nexport X\n' > "${OUT}/env.sh"
    printf 'export EDITOR=vim\n' > "${H}/.zshrc"
    passed '. .venv/bin/activate && python3 w.py' \
        'source ~/.zshrc; ls' \
        '. ./env.sh; echo "$X" > out.txt' \
        '. ./env.sh && cp w.py "mine/$X.py"' \
        '. ./x.sh; ls' \
        '. ./x.sh; P=mine/o; echo y > "$P"' \
        '. ./none.sh; echo "$P" > out.txt'
}

@test "what a command reads through a sourced value marks the session" {
    printf 'B=%s\nC=acme\n' "${H}/org/clients" > "${OUT}/parts.sh"
    judged '. ./parts.sh; cat "$B/$C/f.txt"'
    [ "${status}" -eq 0 ]
    grep -rq '"acme"' "${AREA_GUARD_STATE}"
}
