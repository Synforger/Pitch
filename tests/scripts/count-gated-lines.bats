#!/usr/bin/env bats
# scripts/count-gated-lines.sh: the Bash lines of conversation records the send gate's head may be put ahead of, and
# the calls of ssh, scp, sftp and rsync in them, printed as numbers with no machine's name and no command.
#
# A throwaway repository holds the parts of this repository the count imports. Its tag `with` has
# gated_words.catchable (a stand-in while this repository has none), its tag `without` has not.

bats_require_minimum_version 1.5.0
load ../_internal/helpers

setup() {
    T="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)"
    H="${T}/home"; R="${T}/records"; V="${T}/version"
    mkdir -p "${H}/state" "${H}/.config/guard" "${R}" "${V}/agent-hooks" "${V}/scripts" "${T}/tmp"
    export HOME="${H}" AREA_GUARD_STATE="${H}/state" TMPDIR="${T}/tmp"
    export GUARD_CONFIG_DIR="${H}/.config/guard" GUARD_CORPUS_CACHE="${H}/.cache/guard-corpus"
    unset CLAUDE_CONFIG_DIR CLAUDE_CODE_SESSION_ID
    printf 'company ~/org\n' > "${GUARD_CONFIG_DIR}/areas.txt"
    printf 'host:hidden-box outside\nhost:hidden-gate outside order\n' > "${GUARD_CONFIG_DIR}/destinations.txt"
    COUNT="${GUARD_ROOT}/scripts/count-gated-lines.sh"
    cp -R "${GUARD_ROOT}/_common" "${V}/_common"
    cp -R "${GUARD_ROOT}/agent-hooks/claude-code" "${V}/agent-hooks/claude-code"
    cp -R "${GUARD_ROOT}/scanners" "${V}/scanners"
    cp -R "${GUARD_ROOT}/scripts/_internal" "${V}/scripts/_internal"
    find "${V}" -name __pycache__ -type d -prune -exec rm -rf {} +
    git -C "${V}" init -q
    git -C "${V}" config user.email fixture@example.com
    git -C "${V}" config user.name Fixture
    local gate="${V}/agent-hooks/claude-code/gated_words.py"
    cp "${gate}" "${T}/gated_words.py"
    sed 's/^def catchable(/def renamed_away(/' "${T}/gated_words.py" > "${gate}"
    commit_version without
    cp "${T}/gated_words.py" "${gate}"
    grep -q '^def catchable(' "${gate}" || cat >> "${gate}" <<'PY'


def catchable(line):
    return bool(re.search(r"(?<![\w.-])(?:ssh|scp|rsync)(?![\w.-])", line)
                and re.search(r"(?<![\w.-])(?:bash|sh|eval)(?![\w.-])", line))
PY
    commit_version with
}

# commit_version <tag>
commit_version() { git -C "${V}" add -A && git -C "${V}" -c core.hooksPath=/dev/null commit -q -m "$1" && git -C "${V}" tag "$1"; }

# call <days ago> <command> — one record line: a Bash call made in ${H}.
call() {
    local at
    at="$(python3 -c 'import datetime, sys; print((datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=float(sys.argv[1]))).strftime("%Y-%m-%dT%H:%M:%SZ"))' "$1")"
    jq -nc --arg at "${at}" --arg command "$2" --arg cwd "${H}" \
        '{timestamp: $at, cwd: $cwd, message: {content: [{type: "tool_use", name: "Bash", input: {command: $command}}]}}'
}

counted() { run --separate-stderr bash "${COUNT}" with --repo "${V}" "$@"; }

# line_is <whole line of the output>
line_is() { grep -qxF -- "$1" <<< "${output}" || { echo "no line: $1"; echo "${output}"; return 1; }; }

fill_records() {
    {
        call 1 "bash -c 'ssh hidden-box uptime'"
        call 1 "ssh hidden-gate true; bash run.sh"
        call 2 "for h in a b; do ssh \"\$h\" true; done; bash run.sh"
        call 2 "cat notes | ssh hidden-box 'bash -s'"
        call 3 "bash run.sh; ssh other-box uptime"
        call 3 "ssh hidden-box uptime"
        call 4 "echo plain"
        call 20 "bash -c 'ssh hidden-box old'"
    } > "${R}/a.jsonl"
}

@test "count-gated-lines: the lines the head may be put ahead of and their calls, as numbers alone" {
    fill_records
    counted --records "${R}"
    [ "${status}" -eq 0 ] || { echo "${stderr}"; return 1; }
    line_is "conversation records read 1 / host lines of the settings 2"
    line_is "Bash lines 7 / lines the head may be put ahead of 5"
    line_is "   declared in handed code 1"
    line_is "   declared on the line 1"
    line_is "   needs an order on the line 1"
    line_is "   undeclared on the line 1"
    line_is "   variable on the line 1"
    line_is "   lines in a loop 1"
    line_is "   lines no loop 3"
    line_is "   declared in handed code none 1"
    line_is "   declared on the line pipe or unknown 1"
    line_is "   needs an order on the line none 1"
    line_is "   variable on the line none 1"
    line_is "most such calls written on one line: {'no loop': 1, 'in a loop': 1}"
    [[ "${output}" == *"lines a person reads: 3 "* ]]
    [[ "${output}${stderr}" != *hidden-* && "${output}${stderr}" != *other-box* && "${output}${stderr}" != *run.sh* ]]
    [ -z "$(ls "${TMPDIR}")" ]
}

@test "count-gated-lines: the lines a person reads are written to the file of --lines, and to no file without it" {
    fill_records
    counted --records "${R}"
    [ ! -e "${T}/lines.jsonl" ]
    counted --records "${R}" --lines "${T}/lines.jsonl"
    [ "${status}" -eq 0 ]
    [ "$(wc -l < "${T}/lines.jsonl")" -eq 3 ]
    [ "$(jq -r 'select(.reasons == ["declared, on the line, pipe or unknown"]) | .line' "${T}/lines.jsonl")" \
        = "cat notes | ssh hidden-box 'bash -s'" ]
}

@test "count-gated-lines: unmarked, the default, leaves out a conversation marked with a boundary" {
    mkdir -p "${H}/.claude/projects/p"
    call 1 "bash -c 'ssh hidden-box one'" > "${H}/.claude/projects/p/plain.jsonl"
    call 1 "bash -c 'ssh hidden-box two'" > "${H}/.claude/projects/p/marked.jsonl"
    printf '{"areas": ["company"]}\n' > "${H}/state/marked.json"
    counted
    [ "${status}" -eq 0 ] || { echo "${stderr}"; return 1; }
    line_is "conversation records read 1 / host lines of the settings 2"
    line_is "conversations marked with a boundary (not read with unmarked) 1"
    line_is "Bash lines 1 / lines the head may be put ahead of 1"
}

@test "count-gated-lines: a version with no gated_words.catchable is said so and nothing is counted" {
    fill_records
    run --separate-stderr bash "${COUNT}" without --repo "${V}" --records "${R}"
    [ "${status}" -ne 0 ]
    [ -z "${output}" ]
    [[ "${stderr}" == *"without has no gated_words.catchable"* ]]
    [ -z "$(ls "${TMPDIR}")" ]
}

# hook <session> <tool> <key> <value> — the guard's answer to one tool call made in ${H}/org.
hook() {
    local event
    event="$(jq -nc --arg session "$1" --arg tool "$2" --arg key "$3" --arg value "$4" --arg cwd "${H}/org" \
        '{session_id: $session, tool_name: $tool, tool_input: {($key): $value}, cwd: $cwd, hook_event_name: "PreToolUse"}')"
    run hook_entry "${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py" <<< "${event}"
}

passed() { [ "${status}" -eq 0 ] && [ -z "${output}" ]; }

# The guard judges the call: the folder of records named to the count is one no other program is handed.
@test "count-gated-lines: as the deployment placed it, the guard passes it a folder of records and --lines" {
    local clone="${H}/tools/guard" kept="${H}/.claude/projects/p" line
    mkdir -p "${clone}" "${H}/.git-hooks" "${kept}" "${H}/org"
    cp -R "${V}/_common" "${V}/agent-hooks" "${V}/scanners" "${clone}/"
    cp -R "${GUARD_ROOT}/scripts" "${clone}/scripts"
    find "${clone}" -name __pycache__ -type d -prune -exec rm -rf {} +
    git -C "${clone}" init -q
    git -C "${clone}" add -A
    git -C "${clone}" -c user.name=t -c user.email=t@example.invalid -c core.hooksPath=/dev/null commit -q -m placed
    git -C "${clone}" update-ref refs/remotes/origin/develop HEAD
    ln -s "${clone}/scripts" "${H}/.git-hooks/scripts"
    printf '{}\n' > "${kept}/a.jsonl"
    mkdir -p "${H}/org"
    printf 'x\n' > "${H}/org/m.md"
    for line in "bash ${clone}/scripts/count-gated-lines.sh HEAD --days 10 --records ${kept}" \
                "bash ${clone}/scripts/count-gated-lines.sh HEAD --records ${kept} --lines ${H}/lines.jsonl" \
                "bash ~/.git-hooks/scripts/count-gated-lines.sh HEAD --records unmarked --lines ${H}/lines.jsonl"; do
        hook s1 Bash command "${line}"
        passed || { echo "not passed: ${line}: ${output}"; return 1; }
    done
    # a session that has read inside the area, which is the one that may read its records
    hook s2 Read file_path "${H}/org/m.md"
    hook s2 Bash command "bash ${clone}/scripts/count-gated-lines.sh HEAD --records ${kept} --lines ${H}/org/l.jsonl"
    passed || { echo "not passed after a read inside: ${output}"; return 1; }
    # the control: a file changed by hand is not the guard's own, and the same folder is refused to it
    printf '# changed by hand\n' >> "${clone}/scripts/count-gated-lines.sh"
    printf '# changed by hand\n' >> "${clone}/scripts/_internal/count_gated_lines.py"
    hook s1 Bash command "bash ${clone}/scripts/count-gated-lines.sh HEAD --records ${kept}"
    [[ "${output}" == *'"permissionDecision": "deny"'* ]] || { echo "a changed file is passed: ${output}"; return 1; }
}

@test "count-gated-lines: --lines is written only where the guard lets the agent's session write" {
    fill_records
    git init -q "${H}/repos/out"
    git -C "${H}/repos/out" remote add origin git@github.com:me/out.git
    seed_visibility me/out public
    mkdir -p "${H}/org"
    printf '{"areas": ["company"]}\n' > "${H}/state/inside.json"
    export CLAUDE_CODE_SESSION_ID=inside
    counted --records "${R}" --lines "${H}/repos/out/lines.jsonl"
    [ "${status}" -ne 0 ]
    [ ! -e "${H}/repos/out/lines.jsonl" ]
    [ -z "${output}" ]
    [[ "${stderr}" == *"has read inside company"* ]]
    counted --records "${R}" --lines "${H}/org/lines.jsonl"
    [ "${status}" -eq 0 ] || { echo "${stderr}"; return 1; }
    [ "$(wc -l < "${H}/org/lines.jsonl")" -eq 3 ]
}
