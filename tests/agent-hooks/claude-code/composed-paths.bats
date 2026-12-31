#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard.py with code_git.py — a path Python composes from what its code holds (`..`
# between parts, `__file__`) is the path it stands for: a file made there is looked at after the call.
#
# A session that read inside the client `acme` runs from `out`, outside every boundary; `bolt` is
# another client's.

load ../../_internal/helpers
load _internal/verdicts
load _internal/hand-after

setup() {
    hand_setup
    mkdir -p "${PUBLIC}/lib"
    AT=0
}

# made <file the call makes> <command> — a session that read `acme` runs the command from `out`: what is said before
# the call is left in `before`, and after it in `output`
made() {
    AT=$((AT + 1))
    SESSION="w${AT}"
    read_in "${ACME}/received/notes.md" "${SESSION}"
    began
    local event
    event="$(jq -n --arg x "$2" --arg c "${OUT}" --arg s "${SESSION}" \
        '{session_id: $s, tool_name: "Bash", tool_input: {command: $x}, cwd: $c, tool_use_id: ("t_" + $s),
          hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
    before="${output}"
    (cd "${OUT}" && bash -c "$2") > /dev/null 2>&1
    [ -e "$1" ]
    after "t_${SESSION}" Bash "${OUT}" "$2"
}

# told <file> — the check after the call told of the file
told() { reported && grep -qF "$1" <<< "${output}"; }

# up <name> <line> — a script of the public repository holding the line; HERE is its folder
up() {
    printf 'import os, subprocess, sys, tempfile\nfrom pathlib import Path\nHERE = Path(__file__).resolve().parent\n%s\n' \
        "$2" > "${PUBLIC}/lib/$1.py"
}

@test "composed paths: a file Python makes at a path composed from __file__ is told after the call, not before" {
    local make
    up make "(HERE.parents[2] / 'org/clients/bolt/new-1.md').write_text('x')"
    up join "open(os.path.join(os.path.dirname(__file__), '..', '..', '..', 'org', 'clients', 'bolt', 'new-2.md'), 'w').write('x')"
    up inner "(HERE.parents[2] / 'org/clients/bolt/new-3.md').write_text('x')"
    up start "subprocess.run([sys.executable, str(HERE / 'inner.py')])"
    for make in make:new-1 join:new-2 start:new-3; do
        made "${BOLT}/${make#*:}.md" "python3 ${PUBLIC}/lib/${make%:*}.py"
        [ -z "${before}" ] || { echo "before ${make}: ${before}"; return 1; }
        told "${BOLT}/${make#*:}.md"
    done
}

@test "composed paths: a file made where the session may write, or in a temporary folder of its own, says nothing" {
    local own
    up own "(HERE.parents[2] / 'org/clients/acme/new-1.md').write_text('x')"
    up temp "d = Path(tempfile.mkdtemp()); (d / 'new.md').write_text('x'); Path('${OUT}/temp-made').write_text(str(d))"
    for own in "own ${ACME}/new-1.md" "temp ${OUT}/temp-made"; do
        made "${own#* }" "python3 ${PUBLIC}/lib/${own%% *}.py"
        [ -z "${before}${output}" ] || { echo "${own}: ${before}${output}"; return 1; }
    done
}
