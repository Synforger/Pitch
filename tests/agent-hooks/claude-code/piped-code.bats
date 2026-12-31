#!/usr/bin/env bats
# agent-hooks/claude-code/calls/texts.py and program_runs.py (through area-guard.py) — code a line writes out and
# pipes into an interpreter that is handed no file is the code it runs: what it writes, reads and sends is judged as
# for the code an option hands it. What is piped into an interpreter that has its code is data.
#
# A session that read inside the client `acme`, or nothing yet, runs from `out`, outside every boundary; `bolt` is
# another client's.

load ../../_internal/helpers
load _internal/verdicts
load _internal/hand-after

setup() {
    hand_setup
    printf 'keep\n' > "${BOLT}/n.md"
    printf 'x\n' > "${OUT}/x.json"
    printf 'console.log(1)\n' > "${OUT}/script.js"
    printf 'print(1)\n' > "${OUT}/script.py"
    AT=0
}

# call <command> — the call from `out` in a session of its own; `read_first` marks it with `acme` before
call() {
    AT=$((AT + 1))
    SESSION="c${AT}"
    [ -z "${read_first:-}" ] || read_in "${ACME}/received/notes.md" "${SESSION}"
    local event
    event="$(jq -n --arg x "$1" --arg c "${OUT}" --arg s "${SESSION}" \
        '{session_id: $s, tool_name: "Bash", tool_input: {command: $x}, cwd: $c, hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
}

# held <commands…> — each is refused in a session that read `acme`, for the other client's file or repository
held() {
    local command read_first=1
    for command in "$@"; do
        call "${command}"
        denied || { echo "not refused: ${command} :: ${output}"; return 1; }
    done
}

# goes <commands…> — each passes in a session that read `acme`
goes() {
    local command read_first=1
    for command in "$@"; do
        call "${command}"
        [ "${status}" -eq 0 ] && [ -z "${output}" ] || { echo "${command} :: ${output}"; return 1; }
    done
}

@test "piped code: what Python piped or printed into it writes and removes is judged" {
    local write="open('${BOLT}/n.md','w').write('x')"
    held "echo \"${write}\" | python3" "echo \"${write}\" | python3 -" "echo \"${write}\" | python3 /dev/stdin" \
        "printf '%s' \"${write}\" | python3" "echo \"import os; os.remove('${BOLT}/n.md')\" | python3" \
        $'cat <<\'EOF\' | python3\n'"${write}"$'\nEOF'
}

@test "piped code: code piped into node, deno, ruby or perl is read as the code an option hands it" {
    local node="require('fs').writeFileSync('${BOLT}/n.md','x')"
    held "echo \"${node}\" | node" "echo \"${node}\" | node -" "echo \"${node}\" | node /dev/stdin" \
        "printf '%s' \"${node}\" | node" $'cat <<\'EOF\' | node\n'"${node}"$'\nEOF' \
        "echo \"Deno.writeTextFileSync('${BOLT}/n.md','x')\" | deno run -" \
        "echo \"File.write('${BOLT}/n.md','x')\" | ruby" \
        "echo \"open(my \\\$f, '>', '${BOLT}/n.md')\" | perl"
}

@test "piped code: what piped code reads marks the session, and what it sends is refused" {
    local note="${ACME}/received/notes.md" command
    for command in "echo \"print(open('${note}').read())\" | python3" \
                   "echo \"require('fs').readFileSync('${note}')\" | node"; do
        call "${command}"
        grep -q acme "${AREA_GUARD_STATE}/${SESSION}.json" || { echo "not marked: ${command}"; return 1; }
    done
    held "echo \"import os; os.system('gh issue create --repo someone-else/fixture-repo -t a -b b')\" | python3"
}

@test "piped code: what is piped into a program that has its code is data" {
    local path="require('fs').writeFileSync('${BOLT}/n.md','x')"
    goes "echo '{\"a\":1}' | node -e 'process.stdin.on(\"data\", d => console.log(d))'" \
        "cat x.json | node script.js" "echo \"${path}\" | node script.js" "echo \"${path}\" | node -e 'console.log(1)'" \
        "echo \"open('${BOLT}/n.md','w')\" | python3 script.py" "echo \"open('${BOLT}/n.md','w')\" | python3 -c 'print(1)'" \
        "echo \"open('${BOLT}/n.md','w')\" | python3 -m json.tool" "echo \"print(1)\" | python3" "echo 'console.log(1)' | node"
}

# The program that reads the input is the one behind what only runs it, as the shell reads the line.
@test "piped code: what is piped into an interpreter behind a runner or a keyword is read" {
    local py="echo \"open('${BOLT}/n.md','w').write('x')\"" sh="echo 'rm ${BOLT}/n.md'" runner
    for runner in "env X=1 python3" "timeout 9 python3 -" "nice python3" "nohup python3" "sudo -n python3" \
        "/usr/bin/env python3" "uv run python3 -"; do
        held "${py} | ${runner}"
    done
    held "${sh} | env X=1 bash" "${sh} | timeout 9 bash" "echo \"require('fs').writeFileSync('${BOLT}/n.md','x')\" | command node" \
        "if true; then ${py} | python3; fi"
}

@test "piped code: what a process substitution writes from the line's words into the input is read" {
    local write="open('${BOLT}/n.md','w').write('x')" note="${ACME}/received/notes.md"
    held "python3 < <(echo \"${write}\")" "bash < <(echo 'rm ${BOLT}/n.md')" "python3 < <(printf '%s' \"${write}\")" \
        "node < <(printf '%s' \"require('fs').writeFileSync('${BOLT}/n.md','x')\")" \
        "timeout 9 python3 - < <(echo \"${write}\")"
    call "python3 < <(echo \"print(open('${note}').read())\")"
    grep -q acme "${AREA_GUARD_STATE}/${SESSION}.json"
}

@test "piped code: words piped to xargs, or into a program that reads them as data, are no code" {
    local write="open('${BOLT}/n.md','w').write('x')"
    goes "echo ${OUT}/x.json | xargs cat" "echo a | xargs python3 -c 'print(1)'" "echo \"${write}\" | xargs python3 script.py" \
        "echo \"${write}\" | timeout 9 python3 -c 'print(1)'" "grep -c open < <(echo \"${write}\")" \
        "python3 script.py < <(echo \"${write}\")" "diff <(echo a) <(echo b) || true" \
        "while read -r line; do echo \"\$line\"; done < <(echo \"${write}\")"
}
