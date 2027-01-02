#!/usr/bin/env bats
# _common/judging_git.py — the git the guard runs while it judges a call runs none of the programs the asked
# repository's own settings name.
#
# Each program only touches a file in ${MARKS}; a file there is a program that ran. The fake HOME holds no global
# hooks, so the fixtures commit as they stand.

load ../../_internal/helpers

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"

setup() {
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    AGENT="${H}/work/repo"
    MARKS="${H}/marks"
    export HOME="${H}"
    export GUARD_CONFIG_DIR="${H}/.config/guard"
    export GUARD_CORPUS_CACHE="${H}/.cache/guard-corpus"
    export AREA_GUARD_STATE="${H}/state"
    export GIT_CONFIG_NOSYSTEM=1
    unset GIT_CONFIG_GLOBAL
    mkdir -p "${GUARD_CONFIG_DIR}" "${AREA_GUARD_STATE}" "${MARKS}" "${H}/client" "${AGENT}"
    printf 'client %s/client\n' "${H}" > "${GUARD_CONFIG_DIR}/areas.txt"
    export GUARD_WORK_FOLDER="${AGENT}"
    made_repository "${AGENT}"
}

# git_as <folder> <words...> — git in a fixture repository, with an author the fixtures commit under.
git_as() {
    local folder="$1"
    shift
    git -C "${folder}" -c user.email="${ALLOWED_EMAIL}" -c user.name=Fixture -c commit.gpgsign=false "$@"
}

# made_repository <folder> — a repository whose .txt files go through the filter and the diff driver `probe`.
made_repository() {
    git init -q "$1"
    printf '*.txt filter=probe diff=probe\n' > "$1/.gitattributes"
    printf 'a\n' > "$1/a.txt"
    git_as "$1" add .
    git_as "$1" commit -qm start
}

# plant <repository> [file] — name a program under each key, in the repository's settings or in a file of them.
plant() {
    local repository="$1" file=()
    [ -z "${2:-}" ] || file=(-f "$2")
    git -C "${repository}" config "${file[@]}" core.fsmonitor "touch ${MARKS}/fsmonitor; false"
    git -C "${repository}" config "${file[@]}" filter.probe.clean "touch ${MARKS}/clean; cat"
    git -C "${repository}" config "${file[@]}" diff.probe.textconv "touch ${MARKS}/textconv; cat"
    git -C "${repository}" config "${file[@]}" diff.external "touch ${MARKS}/external"
}

# stale <file> — its time no longer says it is unchanged, so git reads its contents again.
stale() { touch -t 200001010000 "$1"; }

# asked <folder> <words...> — one git of the guard about the folder.
asked() {
    run python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import judging_git
done = judging_git.run(sys.argv[3:], folder=sys.argv[2], capture_output=True, text=True)
sys.stdout.write(done.stdout)
sys.exit(done.returncode)' "${GUARD_ROOT}/_common" "$@"
}

nothing_ran() {
    [ -z "$(ls "${MARKS}")" ] || { echo "ran: $(ls "${MARKS}")"; return 1; }
}

@test "a call judged in a repository runs none of the programs its settings name" {
    # the setting under which the guard asks git what stood there before a write
    printf 'tell\n' > "${GUARD_CONFIG_DIR}/hand-writes.txt"
    plant "${AGENT}"
    stale "${AGENT}/a.txt"
    local event
    event="$(jq -n --arg cwd "${AGENT}" '{session_id: "s1", tool_name: "Bash", cwd: $cwd,
        tool_input: {command: "echo b > b.txt"}, hook_event_name: "PreToolUse", transcript_path: null}')"
    run hook_entry "${HOOK}" <<< "${event}"
    [ "${status}" -eq 0 ] && [ -z "${output}" ] || { echo "not passed: ${output}"; false; }
    nothing_ran
}

@test "status and diff of the guard run no program the settings or a file they include name" {
    plant "${AGENT}" "${AGENT}/.git/extra"
    git -C "${AGENT}" config include.path extra
    stale "${AGENT}/a.txt"
    asked "${AGENT}" status --porcelain
    [ "${status}" -eq 0 ]
    printf 'b\n' >> "${AGENT}/a.txt"
    asked "${AGENT}" diff HEAD
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"+b"* ]]
    nothing_ran
}

@test "a filter named with a '=' is set aside too" {
    printf '*.txt filter=a=b\n' > "${AGENT}/.gitattributes"
    printf '[filter "a=b"]\n\tclean = touch %s/clean; cat\n' "${MARKS}" >> "${AGENT}/.git/config"
    stale "${AGENT}/a.txt"
    asked "${AGENT}" status --porcelain
    [ "${status}" -eq 0 ]
    nothing_ran
}

@test "a submodule is not entered, so its own settings run nothing" {
    local inner="${H}/inner"
    made_repository "${inner}"
    git_as "${AGENT}" -c protocol.file.allow=always submodule add -q "${inner}" sub
    git_as "${AGENT}" commit -qm sub
    plant "${AGENT}/sub"
    stale "${AGENT}/sub/a.txt"
    asked "${AGENT}" status --porcelain
    [ "${status}" -eq 0 ]
    asked "${AGENT}" diff HEAD
    [ "${status}" -eq 0 ]
    nothing_ran
}

@test "a linked work tree reads the filters of the repository it shares" {
    local other="${H}/work/other"
    git_as "${AGENT}" worktree add -q "${other}" -b other
    git -C "${AGENT}" config filter.probe.clean "touch ${MARKS}/clean; cat"
    stale "${other}/a.txt"
    asked "${other}" status --porcelain
    [ "${status}" -eq 0 ]
    nothing_ran
}

@test "a filter of the operator's settings stays, under the same name in the repository too" {
    git config --global filter.probe.clean "touch ${MARKS}/operators; cat"
    git -C "${AGENT}" config filter.probe.clean "touch ${MARKS}/clean; cat"
    git -C "${AGENT}" config filter.probe.required true
    stale "${AGENT}/a.txt"
    asked "${AGENT}" status --porcelain
    [ "${status}" -eq 0 ] && [ -z "${output}" ] || { echo "status says: ${output}"; false; }
    [ "$(ls "${MARKS}")" = operators ] || { echo "ran: $(ls "${MARKS}")"; false; }
}
