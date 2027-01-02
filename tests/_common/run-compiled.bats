#!/usr/bin/env bats
# _common/run_compiled.py runs a script of the guard as `python3 <script>` would, compiling it once, and runs
# nothing from outside the guard.

load ../_internal/helpers

# A copy of the guard's Python with one script to run, and a working folder that holds a json.py of its own.
setup() {
    setup_words
    COPY="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/guard"
    mkdir -p "${COPY}/scanners/probe" "${BATS_TEST_TMPDIR}/sent"
    cp -R "${GUARD_ROOT}/_common" "${COPY}/"
    find "${COPY}" -name __pycache__ -prune -exec rm -rf {} +
    PROBE="${COPY}/scanners/probe/probe-one.py"
    cat > "${PROBE}" <<'PY'
import json
import sys

print(sys.path[:], __file__, sys.argv, __name__, hasattr(json, "dumps"))
sys.exit(int(sys.argv[1]) if len(sys.argv) > 1 else 0)
PY
    echo 'raise SystemExit("a json.py of the repository was imported")' > "${BATS_TEST_TMPDIR}/sent/json.py"
    cd "${BATS_TEST_TMPDIR}/sent"
    KEPT="${COPY}/scanners/probe/__pycache__"
}

compiled() { python3 "${COPY}/_common/run_compiled.py" "$@"; }

@test "run compiled: imports are looked for where python3 <script> looks, and the script sees the same of itself" {
    direct="$(python3 "${PROBE}" 0 "a b")"
    through="$(compiled "${PROBE}" 0 "a b")"
    [ "${through}" = "${direct}" ]
    again="$(compiled "${PROBE}" 0 "a b")"
    [ "${again}" = "${direct}" ]
}

@test "run compiled: the script's exit is the run's" {
    run compiled "${PROBE}" 7
    [ "$status" -eq 7 ]
}

@test "run compiled: the compiled form is kept beside the source, not where a variable names" {
    PYTHONPYCACHEPREFIX="${BATS_TEST_TMPDIR}/elsewhere" run compiled "${PROBE}"
    [ "$status" -eq 0 ]
    compgen -G "${KEPT}/probe-one.*.pyc" >/dev/null
    [ -z "$(find "${BATS_TEST_TMPDIR}/elsewhere" -name 'probe-one*' 2>/dev/null)" ]
}

@test "run compiled: a changed source is compiled anew" {
    compiled "${PROBE}" >/dev/null
    sleep 1
    echo 'print("the new source")' > "${PROBE}"
    run compiled "${PROBE}"
    [ "${output}" = "the new source" ]
}

@test "run compiled: a kept form that cannot be read, or is another Python's, is compiled from the source" {
    compiled "${PROBE}" >/dev/null
    local kept_form
    kept_form="$(compgen -G "${KEPT}/probe-one.*.pyc")"
    # another Python's first bytes, then a cut body under this one's
    printf 'not a compiled form' > "${kept_form}"
    run compiled "${PROBE}"
    [ "$status" -eq 0 ]
    [[ "${output}" == *"__main__ True"* ]]
    head -c 20 "${kept_form}" > "${kept_form}.cut" && mv "${kept_form}.cut" "${kept_form}"
    run compiled "${PROBE}"
    [ "$status" -eq 0 ]
    [[ "${output}" == *"__main__ True"* ]]
}

@test "run compiled: where the compiled form cannot be written the script runs" {
    mkdir -p "${KEPT}"
    chmod 555 "${KEPT}"
    run compiled "${PROBE}"
    chmod 755 "${KEPT}"
    [ "$status" -eq 0 ]
    [[ "${output}" == *"__main__ True"* ]]
}

# The entry guard does not read the guard's own programs, so this one must run nothing else.
@test "run compiled: a script from outside the guard is not run, by its own path or through a link" {
    echo 'print("ran")' > "${BATS_TEST_TMPDIR}/outside.py"
    ln -s "${BATS_TEST_TMPDIR}/outside.py" "${COPY}/scanners/probe/linked.py"
    for script in "${BATS_TEST_TMPDIR}/outside.py" "${COPY}/scanners/probe/linked.py" "${COPY}/../outside.py"; do
        run compiled "${script}"
        [ "$status" -ne 0 ] || { echo "ran: ${script}"; return 1; }
        [[ "${output}" != "ran" ]]
        [[ "${output}" == *"is not a script of the guard"* ]]
    done
}

@test "run compiled: the entry guard lets an agent's command run the pre-push hook" {
    export HOME="${BATS_TEST_TMPDIR}/home"
    mkdir -p "${HOME}"
    command="printf 'x\n' | bash ${GUARD_ROOT}/git-hooks/pre-push origin ${BATS_TEST_TMPDIR}/far.git"
    event="$(jq -n --arg value "${command}" --arg cwd "${PWD}" \
        '{session_id: "s1", tool_name: "Bash", tool_input: {command: $value}, cwd: $cwd, hook_event_name: "PreToolUse"}')"
    run hook_entry "${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py" <<< "${event}"
    printf '%s\n' "${output}"
    [ "$status" -eq 0 ]
    [ -z "${output}" ]
}

@test "run compiled: a script run in the caller's interpreter hands back its exit and leaves the interpreter as it was" {
    run python3 - "${COPY}/_common" "${PROBE}" <<'PY'
import sys

sys.path[0] = sys.argv[1]      # as for a script of that folder: the working folder is not searched
import run_compiled

probe = sys.argv[2]
before = sys.argv[:], sys.path[:], sys.modules["__main__"], sys.pycache_prefix
print("ended", run_compiled.ran_here(probe, ["7"]))
print("ended", run_compiled.ran_here(probe, []))
print("kept", before == (sys.argv, sys.path, sys.modules["__main__"], sys.pycache_prefix))
PY
    [ "$status" -eq 0 ] || { echo "${output}"; return 1; }
    [[ "${output}" == *"ended 7"*"ended 0"*"kept True"* ]] || { echo "${output}"; return 1; }
    [[ "${output}" == *"${PROBE}', '7'] __main__"* ]]
    # the script searches its own folder first, and the caller's folders are all still there
    [[ "${output}" == *"['${PROBE%/*}', '${COPY}/_common', "* ]] || { echo "${output}"; return 1; }
}
