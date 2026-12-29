#!/usr/bin/env bats
# area-guard.py, hand_after.py and left_outside.py together, where `hand-writes.txt` says `tell`: a write the guard
# lets run before the call is told after it, and what was left outside is kept from the other sessions.

load ../../_internal/helpers
load _internal/verdicts
load _internal/hand-after

setup() { hand_setup; }

# before <session> <tool> <tool_input json> [call id] — the entry guard on one call.
before() {
    local event
    event="$(jq -n --arg s "$1" --arg t "$2" --argjson i "$3" --arg c "${OUT}" --arg id "${4:-toolu_9}" \
        '{session_id: $s, tool_name: $t, tool_input: $i, cwd: $c, tool_use_id: $id, hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
}
shell() { before "$1" Bash "$(jq -n --arg c "$2" '{command: $c}')" "${3:-toolu_9}"; }
read_file() { before "$1" Read "$(jq -n --arg f "$2" '{file_path: $f}')"; }

@test "hand writes watched: a write that runs is told by its place, and the file is kept from other sessions until its tab removes it" {
    local file="${PUBLIC}/a.md" command
    read_in "${ACME}/received/notes.md"
    command="printf '%s' '${PARAPHRASE}' > ${file}"
    began
    shell s1 "${command}" toolu_1; passed
    printf '%s' "${PARAPHRASE}" > "${file}"
    after toolu_1 Bash "${OUT}" "${command}"
    reported
    told_of "${file}" place
    listed "${file}"
    read_file s2 "${file}"; denied "put there by a tab that read another boundary"
    read_file s1 "${file}"; passed
    shell s1 "rm ${file}"; passed
    rm "${file}"
    unlisted "${file}"
}

@test "hand writes watched: with stop the same write is refused before the call, and nothing is listed" {
    printf 'stop\n' > "${GUARD_CONFIG_DIR}/hand-writes.txt"
    read_in "${ACME}/received/notes.md"
    shell s1 "printf '%s' '${PARAPHRASE}' > ${PUBLIC}/a.md" toolu_1; denied
    unlisted "${PUBLIC}/a.md"
}

# goes <folder> <command> — the whole of one call under `tell`: the guard lets it run, it runs, and the look after it.
goes() {
    local event
    began
    event="$(jq -n --arg c "$1" --arg x "$2" \
        '{session_id: "s1", tool_name: "Bash", tool_input: {command: $x}, cwd: $c, tool_use_id: "toolu_1", hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
    passed || { echo "stopped before the call: $2: ${output}"; return 1; }
    (cd "$1" && bash -c "$2") || return 1
    after toolu_1 Bash "$1" "$2"
}

# The reading of a command cannot tell every place it writes. Under `tell` such a place stops nothing before the call,
# and the look after it reads what the command's folder holds as it is.
@test "hand writes watched: a copy of a whole tree to \".\" by code is told after it" {
    mkdir -p "${PUBLIC}/lib"
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/lib/a.md"
    read_in "${ACME}/received/notes.md"
    goes "${PUBLIC}" "python3 -c 'import shutil; shutil.copytree(\"lib\", \".\", dirs_exist_ok=True)'"
    reported
    told_of "${PUBLIC}/a.md" place
}

@test "hand writes watched: a local name that shadows an outer one writes where the look after it finds it" {
    mkdir -p "${BOLT}/sub"
    git init -q "${BOLT}"
    read_in "${ACME}/received/notes.md"
    goes "${BOLT}" "D=\"${OUT}\"; f() { local D=\"sub\"; echo '${PARAPHRASE}' > \"\$D/x\"; }; f"
    reported
    told_of "${BOLT}/sub/x" place
}

@test "hand writes watched: a destination a script builds from a variable stops nothing" {
    mkdir -p "${ORG}/team/tpl"
    printf 't\n' > "${ORG}/team/tpl/a"
    printf '%s\n' 'AGENT_DIR=$(cd "$1" && pwd)' 'for p in tpl/a; do' '  dst="$AGENT_DIR/${p%/}"' \
        '  mkdir -p "$(dirname "$dst")"' '  cp "$p" "$dst"' 'done' > "${OUT}/sync.sh"
    read_in "${ACME}/received/notes.md"
    goes "${ORG}/team" "bash ${OUT}/sync.sh ${OUT}"
    passed
    [ -e "${OUT}/tpl/a" ]
}

@test "hand writes watched: a word of the list written by a loop, or named by \$_, is told after the call" {
    git init -q "${ORG}/team"
    goes "${ORG}/team" "for i in 1 2; do echo 'signed ${SENTINEL}' >> a\$i.txt; done"
    reported
    told_of "${ORG}/team/a1.txt" names
    goes "${ORG}/team" "mkdir -p ${SENTINEL}; echo \"\$_\" > b.txt"
    reported
    told_of "${ORG}/team/b.txt" names
}

# Nothing reads the name of a file after the call: the push is where it is held.
@test "hand writes watched: a word of the list as a file name is stopped at the push" {
    mk_repo other
    local base
    base="$(git rev-parse HEAD)"
    echo ok > "${SENTINEL}.txt"
    git add "${SENTINEL}.txt"
    commit_bypassing_hooks "add"
    run_pre_push "refs/heads/topic $(git rev-parse HEAD) refs/heads/topic ${base}"
    [ "${status}" -ne 0 ] && [[ "${output}" == *"leak"* ]] || { echo "${output}"; return 1; }
}

@test "hand writes watched: a script rewriting another area's file is told after it when the line names the file" {
    printf 'x\n' > "${BOLT}/t.md"
    printf 'import sys\nfor p in sys.argv[1:]:\n    open(p, "a").write("%s\\n")\n' "${CLIENT_TEXT}" > "${OUT}/fix.py"
    read_in "${ACME}/received/notes.md"
    goes "${OUT}" "python3 fix.py ${BOLT}/t.md"
    reported
    told_of "${BOLT}/t.md" copies
}

@test "hand writes watched: a script that binds an address it is handed stops nothing" {
    printf '%s\n' 'import socket, sys' 's = socket.socket()' 's.bind(("127.0.0.1", int(sys.argv[1])))' \
        > "${PUBLIC}/serve.py"
    read_in "${ACME}/received/notes.md"
    goes "${PUBLIC}" "python3 serve.py 0"
    passed
}

@test "hand writes watched: files a split command line places are told after the call" {
    mkdir -p "${PUBLIC}/build/pkg"
    printf '%s\n' "${CLIENT_TEXT}" > "${PUBLIC}/build/pkg/notes.md"
    git -C "${PUBLIC}" add -A
    git -C "${PUBLIC}" -c user.name=t -c user.email=t@example.invalid -c core.hooksPath=/dev/null commit -qm seed
    read_in "${ACME}/received/notes.md"
    goes "${PUBLIC}" "python3 -c 'import subprocess; subprocess.run(\"cp -R build/. placed\".split())'"
    reported
    told_of "${PUBLIC}/placed/pkg/notes.md" place
}
