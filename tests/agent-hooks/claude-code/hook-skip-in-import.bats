#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard: where the code that skips git's hooks is only in a file the call imports, the
# refusal names that file and line and another way to do the work. The answer itself is the same either way. The
# fixtures are in _internal/area-guard.bash, shared with area-guard.bats.

load ../../_internal/helpers
load _internal/area-guard

ELSEWHERE="read a copy of its data directly"
# `helper.py` runs the skip in a function nothing calls; `loose.py` hands git a flag no command line can be told of.
HELPER=$'import subprocess\n\ndef unused():\n    subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "commit"])\n'
LOOSE=$'import subprocess\n\ndef unused(build):\n    subprocess.run(build("git", "--no-verify"))\n'

modules() {
    printf '%s' "${HELPER}" > "${PERSONAL}/helper.py"
    printf '%s' "${LOOSE}" > "${PERSONAL}/loose.py"
}

@test "skip in an import: a command line an imported file runs is refused with the file, the line and another way" {
    modules
    bash_in "${PERSONAL}" "python3 -c 'import helper'"
    denied "in a command the Python code runs"
    denied "${PERSONAL}/helper.py line 4"
    denied "${ELSEWHERE}"
    # what to do instead is the agent's own to do: it is not sent to the operator
    [[ "${output}" != *"Tell the operator"* ]]
}

@test "skip in an import: a skip flag an imported file hands git is refused with the file, the line and another way" {
    modules
    bash_in "${PERSONAL}" "python3 -c 'import loose'"
    denied "Python code that runs git with"
    denied "${PERSONAL}/loose.py line 4"
    denied "${ELSEWHERE}"
}

@test "skip in an import: an import of a script the call runs is named too" {
    modules
    printf 'import helper\n' > "${PERSONAL}/main.py"
    bash_in "${PERSONAL}" "python3 main.py"
    denied "${PERSONAL}/helper.py line 4"
}

@test "skip in an import: where the code the call runs itself skips the hooks, the refusal is as it was" {
    modules
    local command
    for command in "python3 -c 'import subprocess; subprocess.run([\"git\", \"push\", \"--no-verify\"])'" \
                   "python3 -c 'import helper, subprocess; subprocess.run([\"git\", \"push\", \"--no-verify\"])'" \
                   "python3 helper.py" \
                   "python3 -m helper" \
                   "printf 'import helper\n' > main.py && python3 helper.py && python3 main.py" \
                   "python3 -c 'import loose; import subprocess; subprocess.run([\"git\", \"commit\", \"-n\"])'"; do
        bash_in "${PERSONAL}" "${command}"
        denied || { echo "not refused: ${command}"; return 1; }
        [[ "${output}" != *"${ELSEWHERE}"* ]] || { echo "told of an import: ${command}"; return 1; }
        denied "Tell the operator"
    done
}
