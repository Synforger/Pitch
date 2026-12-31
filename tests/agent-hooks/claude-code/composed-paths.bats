#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard.py with code_git.py — a path Python composes from what its code holds (`..`
# between parts, an f-string, `__file__`) is the path it stands for: a call that reads it marks the session.
#
# A session that read inside the client `acme` or nothing yet runs from `out`, outside every boundary; `bolt` is
# another client's.

load ../../_internal/helpers
load _internal/verdicts
load _internal/hand-after

setup() {
    hand_setup
    mkdir -p "${PUBLIC}/lib" "${OUT}/a"
    NOTES="org/clients/acme/received/notes.md"
    AT=0
}

# marked <command> — the areas a session of its own holds after the call from `out`, joined by commas
marked() {
    AT=$((AT + 1))
    local event
    event="$(jq -n --arg x "$1" --arg c "${OUT}" --arg s "r${AT}" \
        '{session_id: $s, tool_name: "Bash", tool_input: {command: $x}, cwd: $c, hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
    jq -r '.areas // [] | join(",")' "${AREA_GUARD_STATE}/r${AT}.json" 2> /dev/null || true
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

@test "composed paths: a read of a path the code composes marks the session, as the written path does" {
    local py="python3 -c" head="from pathlib import Path; "
    up join "print(open(os.path.join(os.path.dirname(__file__), '..', '..', '..', 'org', 'clients', 'acme', 'received', 'notes.md')).read())"
    up parents "print((Path(__file__).resolve().parents[3] / '${NOTES}').read_text())"
    local command got
    for command in \
        "${py} \"${head}print((Path('a') / '..' / '..' / '${NOTES}').read_text())\"" \
        "${py} \"${head}print((Path('a') / '..' / '..' / '${NOTES}').open().read())\"" \
        "${py} \"d = 'acme'; print(open(f'../org/clients/{d}/received/notes.md').read())\"" \
        "${py} \"n = '../org/clients/{}/received/notes.md'; print(open(n.format('acme'), 'rb').read())\"" \
        "${py} \"${head}print(Path('..').joinpath('org', 'clients', 'acme', 'received', 'notes.md').read_bytes())\"" \
        "${py} \"import os; p = os.path.join('..', 'org', 'clients', 'acme', 'received', 'notes.md')
with open(p, 'r+') as f: print(f.read())\"" \
        "${py} \"${head}
def read(n): return (Path('..') / 'org' / 'clients' / n / 'received' / 'notes.md').read_text()
print(read('acme'))\"" \
        "${py} \"import shutil; shutil.copy('/'.join(['..', 'org', 'clients', 'acme', 'received', 'notes.md']), 'c')\"" \
        "python3 ${PUBLIC}/lib/join.py" \
        "python3 ${PUBLIC}/lib/parents.py" \
        $'cat > r.py <<\'PY\'\nd = "acme"\nprint(open(f"../org/clients/{d}/received/notes.md").read())\nPY\npython3 r.py'; do
        got="$(marked "${command}")"
        [[ ",${got}," == *,acme,* ]] || { echo "not marked (${got}): ${command}"; return 1; }
    done
}

@test "composed paths: a path only written, only asked about or told by the run alone marks nothing" {
    local py="python3 -c" head="from pathlib import Path; " made="(Path('a') / '..' / '..' / '${NOTES}')"
    up asks "print((Path(__file__).resolve().parents[3] / '${NOTES}').exists())"
    local command got
    for command in \
        "${py} \"${head}${made}.write_text('x')\"" \
        "${py} \"${head}${made}.open('w')\"" \
        "${py} \"d = 'acme'; open(f'../org/clients/{d}/received/notes.md', 'w')\"" \
        "${py} \"${head}print(${made}.exists(), ${made}.is_file())\"" \
        "${py} \"import sys; d = sys.argv[1]; open(f'../org/clients/{d}/received/notes.md').read()\" acme2" \
        "${py} \"${head}${made}.open('a').write('x')\"" \
        "${py} \"${head}print((Path('a') / '..' / 'b.md').read_text())\"" \
        "python3 ${PUBLIC}/lib/asks.py"; do
        got="$(marked "${command}")"
        [[ ",${got}," != *,acme,* ]] || { echo "marked: ${command}"; return 1; }
    done
}
