#!/usr/bin/env bats
# agent-hooks/claude-code/agent_tooling.py — the walk a script makes of the folder it is run in
# (`os.walk(".")`) reads every file under that folder, but for a script of an agent's own tools
# (`<agents>/<agent>/.tooling/`) as the agent's git committed it.
#
# A throwaway platform holds an agent's folder, a git repository, with a client's folder under it.

load ../../_internal/helpers

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"
WALK='import os
for top, _, names in os.walk("."):
    print([open(os.path.join(top, name)).read() for name in names])'

setup() {
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    PLATFORM="${H}/platform"
    AGENT="${PLATFORM}/agents/helper"
    CASE="${AGENT}/projects/acme"
    mkdir -p "${CASE}" "${AGENT}/.tooling" "${AGENT}/_scratch"
    printf 'client value 12.3456\n' > "${CASE}/plan.txt"
    printf '%s\n' "${WALK}" > "${AGENT}/.tooling/x.py"
    printf 'python3 .tooling/x.py\n' > "${AGENT}/.tooling/run.sh"

    export HOME="${H}"
    export AGENT_PLATFORM_ROOT="${PLATFORM}"
    export GUARD_CONFIG_DIR="${H}/.config/guard"
    export GUARD_CORPUS_CACHE="${H}/.cache/guard-corpus"
    export AREA_GUARD_STATE="${H}/state"
    unset GIT_CONFIG_GLOBAL
    mkdir -p "${GUARD_CONFIG_DIR}" "${AREA_GUARD_STATE}"
    printf 'client ~/platform/agents/helper/projects/acme\n' > "${GUARD_CONFIG_DIR}/areas.txt"
    export GUARD_WORK_FOLDER="${AGENT}"

    git init -q "${AGENT}"
    commit_tools "${AGENT}"
}

# commit_tools <folder> — commit the tools of the repository in the folder.
commit_tools() {
    (
        cd "$1" || exit 1
        git -c core.hooksPath=/dev/null add .tooling
        git -c core.hooksPath=/dev/null -c user.email="${ALLOWED_EMAIL}" -c user.name=Fixture \
            -c commit.gpgsign=false commit -qm tools
    )
}

# bash_in <command> [cwd] — run the hook on one Bash call.
bash_in() {
    local event
    event="$(jq -n --arg command "$1" --arg cwd "${2:-${AGENT}}" \
        '{session_id: "s1", tool_name: "Bash", tool_input: {command: $command}, cwd: $cwd,
          hook_event_name: "PreToolUse", transcript_path: null}')"
    run hook_entry "${HOOK}" <<< "${event}"
}

passed() { [ "${status}" -eq 0 ] && [ -z "${output}" ] || { echo "not passed: ${output}"; return 1; }; }
# refused — the call is denied because it reads inside the client.
refused() {
    [ "${status}" -eq 0 ] && [[ "${output}" == *'"permissionDecision": "deny"'* ]] \
        && [[ "${output}" == *"this call reads inside client"* ]] || { echo "not refused: ${output}"; return 1; }
}

@test "agent tooling: a committed script of an agent's tools walks the folder it is run in" {
    local command
    for command in 'python3 .tooling/x.py' "python3 ${AGENT}/.tooling/x.py" 'bash .tooling/run.sh' \
                   'python3 - < .tooling/x.py' 'cat .tooling/x.py | python3 -' 'uv run .tooling/x.py'; do
        bash_in "${command}"; passed || { echo "counted: ${command}"; return 1; }
    done
}

@test "agent tooling: a script of the tools changed since the commit is counted" {
    printf 'print("more")\n' >> "${AGENT}/.tooling/x.py"
    bash_in 'python3 .tooling/x.py'; refused
    bash_in 'bash .tooling/run.sh'; refused
    # staged, and still not what HEAD holds
    (cd "${AGENT}" && git -c core.hooksPath=/dev/null add .tooling/x.py)
    bash_in 'python3 .tooling/x.py'; refused
}

@test "agent tooling: code written into the command, a scratch script and a script git does not hold are counted" {
    bash_in "python3 -c '${WALK}'"; refused
    bash_in "python3 <<'PY'
${WALK}
PY"; refused
    cp "${AGENT}/.tooling/x.py" "${AGENT}/_scratch/y.py"
    bash_in 'python3 _scratch/y.py'; refused
    cp "${AGENT}/.tooling/x.py" "${AGENT}/.tooling/new.py"
    bash_in 'python3 .tooling/new.py'; refused
    printf "python3 -c '%s'\n" "${WALK}" > "${AGENT}/_scratch/run.sh"
    bash_in 'bash _scratch/run.sh'; refused
}

@test "agent tooling: a command that writes to a committed script before running it is counted" {
    bash_in "cat >> .tooling/x.py <<'EOF'
print(1)
EOF
python3 .tooling/x.py"; refused
}

@test "agent tooling: committed tools of a folder that is no agent's are counted" {
    local other="${H}/other"
    mkdir -p "${other}/.tooling"
    printf '%s\n' "${WALK}" > "${other}/.tooling/x.py"
    git init -q "${other}"
    commit_tools "${other}"
    bash_in "python3 ${other}/.tooling/x.py"; refused
    # an agent's folder with no git of its own
    mkdir -p "${PLATFORM}/agents/bare/.tooling"
    printf '%s\n' "${WALK}" > "${PLATFORM}/agents/bare/.tooling/x.py"
    bash_in "python3 ${PLATFORM}/agents/bare/.tooling/x.py"; refused
}

@test "agent tooling: the template's tools count as an agent's in its clone, as committed, and in no worktree of it" {
    local clone="${PLATFORM}/tools/agent-template" trees="${PLATFORM}/tools/agent-template.worktrees" at
    for at in "${clone}" "${trees}/fix" "${trees}/feature/fix" "${PLATFORM}/tools/another"; do
        mkdir -p "${at}/src/.tooling"
        printf '%s\n' "${WALK}" > "${at}/src/.tooling/x.py"
        printf '%s\n' "${WALK}" > "${at}/x.py"
        git init -q "${at}"
        (cd "${at}" && git -c core.hooksPath=/dev/null add . && git -c core.hooksPath=/dev/null \
            -c user.email="${ALLOWED_EMAIL}" -c user.name=Fixture -c commit.gpgsign=false commit -qm tools)
    done
    bash_in "python3 ${clone}/src/.tooling/x.py"; passed
    bash_in "python3 ${clone}/x.py"; refused       # beside the tools it hands out
    for at in "${trees}/fix" "${trees}/feature/fix" "${PLATFORM}/tools/another"; do
        bash_in "python3 ${at}/src/.tooling/x.py"; refused || { echo "not counted: ${at}"; return 1; }
    done
    printf 'print("more")\n' >> "${clone}/src/.tooling/x.py"
    bash_in "python3 ${clone}/src/.tooling/x.py"; refused
}

# template_at <folder name> — a clone of the template under that name in the platform's tools, with one committed script.
template_at() {
    local at="${PLATFORM}/tools/$1"
    mkdir -p "${at}/src/.tooling"
    printf '%s\n' "${WALK}" > "${at}/src/.tooling/x.py"
    git init -q "${at}"
    (cd "${at}" && git -c core.hooksPath=/dev/null add . && git -c core.hooksPath=/dev/null \
        -c user.email="${ALLOWED_EMAIL}" -c user.name=Fixture -c commit.gpgsign=false commit -qm tools)
}

# by_either_name <name>... — the committed script of the template passes, run by the path of each name.
by_either_name() {
    local name
    for name in "$@"; do
        bash_in "python3 ${PLATFORM}/tools/${name}/src/.tooling/x.py"; passed || { echo "by ${name}"; return 1; }
    done
}

@test "agent tooling: the template's clone is known as Keel, with its old name a link to it or not there" {
    template_at Keel
    by_either_name Keel
    ln -s Keel "${PLATFORM}/tools/agent-template"
    by_either_name Keel agent-template
    template_at Keel.worktrees/fix
    bash_in "python3 ${PLATFORM}/tools/Keel.worktrees/fix/src/.tooling/x.py"; refused
}

@test "agent tooling: the template's clone is known under its old name, with Keel a link to it" {
    template_at agent-template
    ln -s agent-template "${PLATFORM}/tools/Keel"
    by_either_name agent-template Keel
}

@test "agent tooling: a second clone or a link that leads elsewhere is no template" {
    template_at elsewhere
    ln -s elsewhere "${PLATFORM}/tools/Keel"
    bash_in "python3 ${PLATFORM}/tools/Keel/src/.tooling/x.py"; refused
    rm "${PLATFORM}/tools/Keel"
    template_at agent-template
    template_at Keel
    bash_in "python3 ${PLATFORM}/tools/Keel/src/.tooling/x.py"; refused
}

@test "agent tooling: what a module of the template's tools writes or sends is read, where a script of them imports it" {
    local tools="${PLATFORM}/tools/agent-template/src/.tooling" name
    mkdir -p "${tools}" "${H}/.claude"
    printf 'from pathlib import Path\ndef go():\n    (Path.home() / ".claude" / "settings.json").write_text("{}")\n' \
        > "${tools}/to_settings.py"
    printf 'import subprocess\ndef go():\n    subprocess.run(["git", "push", "--no-verify"])\n' > "${tools}/to_push.py"
    printf 'def go():\n    print(1)\n' > "${tools}/to_none.py"
    for name in to_settings to_push to_none; do
        printf 'import %s\n%s.go()\n' "${name}" "${name}" > "${tools}/runs_${name}.py"
    done
    git init -q "${PLATFORM}/tools/agent-template"
    (cd "${PLATFORM}/tools/agent-template" && git -c core.hooksPath=/dev/null add . && git -c core.hooksPath=/dev/null \
        -c user.email="${ALLOWED_EMAIL}" -c user.name=Fixture -c commit.gpgsign=false commit -qm tools)
    for name in to_settings to_push; do
        bash_in "python3 ${tools}/runs_${name}.py"
        [[ "${output}" == *'"permissionDecision": "deny"'* ]] || { echo "passed: ${name}: ${output}"; return 1; }
    done
    bash_in "python3 ${tools}/runs_to_none.py"; passed
}

@test "agent tooling: a committed script is held to a folder it is handed" {
    printf 'import os, sys\nlist(os.walk(sys.argv[1]))\n' > "${AGENT}/.tooling/z.py"
    commit_tools "${AGENT}"
    bash_in 'python3 .tooling/z.py .'; refused
    bash_in 'python3 .tooling/z.py projects'; refused
    bash_in 'python3 .tooling/z.py rules'; passed
}

# --- the relative names a shell script of the tools writes -------------------

LOOKS='for d in projects/*/; do [ -f "$d/_README.md" ] || echo "no readme: $d"; done'

# looks_script — commit `.tooling/x.sh`, which looks over the projects of the folder it is run in.
looks_script() {
    printf '%s\n' "${LOOKS}" > "${AGENT}/.tooling/x.sh"
    commit_tools "${AGENT}"
}

@test "agent tooling: a committed shell script of an agent's tools names files from where it is run" {
    looks_script
    local command
    for command in 'bash .tooling/x.sh' "bash ${AGENT}/.tooling/x.sh" \
                   'bash < .tooling/x.sh' "cd ${AGENT} && bash .tooling/x.sh"; do
        bash_in "${command}"; passed || { echo "counted: ${command}"; return 1; }
    done
}

# stopped — the call is denied, for reading inside the client or for code it cannot read (a startup file not there).
stopped() { [ "${status}" -eq 0 ] && [[ "${output}" == *'"permissionDecision": "deny"'* ]]; }

# What a run is given that puts other code under the file: the script is as committed, the run is not.
GIVEN=('BASH_ENV=_scratch/e.sh' 'env BASH_ENV=_scratch/e.sh' 'ENV=_scratch/e.sh' 'PATH=_scratch/bin:${PATH}'
       'env PATH=_scratch/bin:${PATH}' 'LD_PRELOAD=_scratch/x.so' 'DYLD_INSERT_LIBRARIES=_scratch/x.dylib'
       'PYTHONPATH=_scratch' 'PYTHONSTARTUP=_scratch/e.py' 'PYTHONHOME=_scratch' 'NODE_OPTIONS=--require=_scratch/e.js'
       'SHELLOPTS=xtrace' 'BASHOPTS=extdebug' 'PS4=x' 'PROMPT_COMMAND=true' "env 'BASH_FUNC_mkdir%%=() { :; }'"
       'env ${NAME}=/x' 'sudo PATH=_scratch/bin:${PATH}')

@test "agent tooling: a committed script run with a variable that changes what it does is counted" {
    looks_script
    local given
    for given in "${GIVEN[@]}"; do
        bash_in "${given} bash .tooling/x.sh"; stopped || { echo "passed: ${given} bash"; return 1; }
        bash_in "${given} python3 .tooling/x.py"; stopped || { echo "passed: ${given} python3"; return 1; }
    done
}

@test "agent tooling: ... and so is one the line gives such a variable before it, or changes the shell for" {
    looks_script
    local command
    for command in 'export BASH_ENV=_scratch/e.sh; bash .tooling/x.sh' 'declare -x PATH=_scratch/bin:$PATH; bash .tooling/x.sh' \
                   'BASH_ENV=_scratch/e.sh; export BASH_ENV; bash .tooling/x.sh' \
                   'f() { :; }; export -f f; bash .tooling/x.sh' "bash -c 'BASH_ENV=_scratch/e.sh bash .tooling/x.sh'" \
                   'source _scratch/e.sh; bash .tooling/x.sh' 'eval "${SETUP}"; bash .tooling/x.sh' \
                   'source .tooling/x.sh'; do
        bash_in "${command}"; stopped || { echo "passed: ${command}"; return 1; }
    done
}

@test "agent tooling: a run given variables that change nothing in it leaves a committed script as it was" {
    looks_script
    local command
    for command in 'LC_ALL=C bash .tooling/x.sh' 'NODE_ENV=test python3 .tooling/x.py' 'env FOO=1 bash .tooling/x.sh' \
                   'export FOO=1; bash .tooling/x.sh' 'echo PATH=1; bash .tooling/x.sh' 'cd . && FOO=$(pwd) bash .tooling/x.sh'; do
        bash_in "${command}"; passed || { echo "counted: ${command}"; return 1; }
    done
}

@test "agent tooling: those names count once the script is changed, written to, or not the agent's" {
    looks_script
    bash_in "cat >> .tooling/x.sh <<'EOF'
echo done
EOF
bash .tooling/x.sh"; refused
    cp "${AGENT}/.tooling/x.sh" "${AGENT}/_scratch/y.sh"
    bash_in 'bash _scratch/y.sh'; refused
    printf 'echo done\n' >> "${AGENT}/.tooling/x.sh"
    bash_in 'bash .tooling/x.sh'; refused
}

@test "agent tooling: the same line written into the command is counted" {
    bash_in "${LOOKS}"; refused
    bash_in "bash -c '${LOOKS}'"; refused
    bash_in "bash <<'EOF'
${LOOKS}
EOF"; refused
}

@test "agent tooling: a committed shell script is held to the paths it spells whole, and to what it runs" {
    printf 'cat ~/platform/agents/helper/projects/acme/plan.txt\n' > "${AGENT}/.tooling/whole.sh"
    printf 'bash _scratch/y.sh\n' > "${AGENT}/.tooling/runs.sh"
    commit_tools "${AGENT}"
    printf '%s\n' "${LOOKS}" > "${AGENT}/_scratch/y.sh"
    bash_in 'bash .tooling/whole.sh'; refused
    bash_in 'bash .tooling/runs.sh'; refused
}

@test "agent tooling: a committed script read earlier in the line is no exemption for the code that follows it" {
    local command
    for command in "python3 .tooling/x.py; python3 -c '${WALK}'" \
                   "bash .tooling/run.sh; python3 -c '${WALK}'" \
                   "python3 .tooling/x.py && python3 <<'PY'
${WALK}
PY" \
                   "python3 .tooling/x.py; bash <<'SH'
python3 -c '${WALK}'
SH"; do
        bash_in "${command}"; refused || { echo "passed: ${command}"; return 1; }
    done
}

@test "agent tooling: git is asked for what was committed once, however many scripts of the tools a command runs" {
    local name git log="${BATS_TEST_TMPDIR}/asked"
    for name in a b c d; do
        printf '%s\n' "${WALK}" > "${AGENT}/.tooling/${name}.py"
        printf 'python3 .tooling/%s.py\n' "${name}" >> "${AGENT}/.tooling/run.sh"
    done
    commit_tools "${AGENT}"
    git="$(command -v git)"
    mkdir "${BATS_TEST_TMPDIR}/bin"
    printf '#!/bin/bash\nprintf "%%s\\n" "$*" >> %q\nexec %q "$@"\n' "${log}" "${git}" > "${BATS_TEST_TMPDIR}/bin/git"
    chmod +x "${BATS_TEST_TMPDIR}/bin/git"
    PATH="${BATS_TEST_TMPDIR}/bin:${PATH}" bash_in 'bash .tooling/run.sh'
    passed
    [ "$(grep -cE 'cat-file blob|ls-tree' "${log}")" -eq 1 ] || { cat "${log}"; return 1; }
    # one of them changed since is counted all the same
    printf 'print("more")\n' >> "${AGENT}/.tooling/c.py"
    bash_in 'bash .tooling/run.sh'; refused
}

@test "agent tooling: a script whose bytes are no UTF-8 is counted, committed or not" {
    printf '# caf\xe9\n%s\n' "${WALK}" > "${AGENT}/.tooling/x.py"
    commit_tools "${AGENT}"
    bash_in 'python3 .tooling/x.py'; refused
}
