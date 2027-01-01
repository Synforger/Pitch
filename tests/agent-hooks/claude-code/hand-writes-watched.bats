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

# seed <folder> <name> — a file that was there well before the call, and a session that read acme and nothing else.
seed() {
    printf 'held before\n' > "$1/$2"
    sleep 1.5
    read_in "${ACME}/received/notes.md"
}
# kept_from_removal <file> — the session is not let remove the file, and was told not to.
kept_from_removal() {
    reported
    told_of "$1" place
    [[ "${output}" == *"Do not remove"* ]] || { echo "output=${output}"; return 1; }
    [[ "${output}" != *"Remove each"* ]] || { echo "output=${output}"; return 1; }
    listed "$1"
    shell s1 "rm $1"; denied
}

@test "hand writes watched: a file of another boundary that was there before the call is not the toucher's to remove" {
    local file="${BOLT}/keep.md"
    seed "${BOLT}" keep.md
    shell s1 "rm ${file}"; denied
    began
    touch "${file}"
    after toolu_1 Bash "${BOLT}"
    kept_from_removal "${file}"
}

@test "hand writes watched: nor one a call replaced by renaming a file over a path the guard named" {
    local file="${BOLT}/keep.md"
    seed "${BOLT}" keep.md
    began
    SESSION=s1 expects toolu_1 "[[\"${file}\", false]]" "acme company"
    printf '%s\n' "${PARAPHRASE}" > "${OUT}/next"
    mv "${OUT}/next" "${file}"
    after toolu_1 Bash "${BOLT}"
    kept_from_removal "${file}"
}

# rewritten <file> <command> [call id] — a call whose command does not name <file> puts a new file there by renaming
# another over it, as a program does that saves by replacing.
rewritten() {
    began
    shell s1 "$2" "${3:-toolu_1}"; passed
    printf '%s %s\n' "${PARAPHRASE}" "${3:-toolu_1}" > "${OUT}/next"
    mv "${OUT}/next" "$1"
    after "${3:-toolu_1}" Bash "${OUT}" "$2"
}

@test "hand writes watched: nor an untracked file replaced where a command that does not name it cds to" {
    local file="${PUBLIC}/draft.md"
    seed "${PUBLIC}" draft.md
    rewritten "${file}" "cd ${PUBLIC} && python3 rewrite.py"
    kept_from_removal "${file}"
}

@test "hand writes watched: nor a file added and never committed, replaced where the command stands" {
    local file="${PUBLIC}/added.md"
    printf 'held before\n' > "${file}"
    git -C "${PUBLIC}" add added.md
    read_in "${ACME}/received/notes.md"
    began
    OUT="${PUBLIC}" shell s1 "python3 rewrite.py" toolu_1; passed
    printf '%s\n' "${PARAPHRASE}" > "${OUT}/next"
    mv "${OUT}/next" "${file}"
    after toolu_1 Bash "${PUBLIC}" "python3 rewrite.py"
    kept_from_removal "${file}"
}

@test "hand writes watched: nor one replaced in a folder that is no repository, or in a repository nested in one" {
    local file="${BOLT}/keep.md" nested="${PUBLIC}/inner/draft.md"
    seed "${BOLT}" keep.md
    began
    # what the guard hands over for a call standing there, without the session reading inside that boundary
    SESSION=s1 expects toolu_1 "[]" "acme company" "${BOLT}"
    printf '%s\n' "${PARAPHRASE}" > "${OUT}/next"
    mv "${OUT}/next" "${file}"
    after toolu_1 Bash "${BOLT}"
    kept_from_removal "${file}"
    git init -q "${PUBLIC}/inner"
    git -C "${PUBLIC}/inner" remote add origin "${OTHER_URL}"
    printf 'held before\n' > "${nested}"
    rewritten "${nested}" "cd ${PUBLIC} && python3 rewrite.py" toolu_2
    kept_from_removal "${nested}"
}

@test "hand writes watched: nor one replaced below a folder the guard handed over" {
    local file="${BOLT}/sub/keep.md"
    mkdir -p "${BOLT}/sub"
    seed "${BOLT}/sub" keep.md
    began
    SESSION=s1 expects toolu_1 "[[\"${BOLT}\", true]]" "acme company"
    printf '%s\n' "${PARAPHRASE}" > "${OUT}/next"
    mv "${OUT}/next" "${file}"
    after toolu_1
    kept_from_removal "${file}"
}

# ignoring — a boundary's folder that is a repository ignoring `.env`: an ignored file is told by its place there only.
ignoring() {
    git init -q "${BOLT}"
    printf '.env\n' > "${BOLT}/.gitignore"
}

@test "hand writes watched: nor a file git ignores, replaced below a folder the guard handed over" {
    local file="${BOLT}/.env"
    ignoring
    seed "${BOLT}" .env
    began
    SESSION=s1 expects toolu_1 "[[\"${BOLT}\", true]]" "acme company"
    printf '%s\n' "${PARAPHRASE}" > "${OUT}/next"
    mv "${OUT}/next" "${file}"
    after toolu_1
    kept_from_removal "${file}"
}

@test "hand writes watched: a new file git ignores stays its maker's where the call named it" {
    local file="${BOLT}/.env"
    ignoring
    read_in "${ACME}/received/notes.md"
    began
    SESSION=s1 expects toolu_1 "[[\"${file}\", false]]" "acme company"
    printf '%s\n' "${PARAPHRASE}" > "${file}"
    after toolu_1
    reported
    [[ "${output}" == *"Remove each"* && "${output}" != *"Do not remove"* ]] || { echo "${output}"; false; }
    shell s1 "rm ${file}"; passed
}

@test "hand writes watched: nor one replaced in the repository a command left running stood in" {
    local file="${PUBLIC}/draft.md"
    seed "${PUBLIC}" draft.md
    began
    after toolu_1 Bash "${PUBLIC}" "sleep 9 &"
    rewritten "${file}" "python3 rewrite.py" toolu_2
    kept_from_removal "${file}"
}

@test "hand writes watched: a file made by a command that does not name it stays its maker's, also once replaced" {
    local file="${PUBLIC}/new.md" command="cd ${PUBLIC} && python3 make.py"
    printf 'held before\n' > "${PUBLIC}/draft.md"
    read_in "${ACME}/received/notes.md"
    began
    shell s1 "${command}" toolu_1; passed
    printf '%s\n' "${PARAPHRASE}" > "${file}"
    after toolu_1 Bash "${OUT}" "${command}"
    reported
    [[ "${output}" == *"Remove each"* && "${output}" != *"Do not remove"* ]] || { echo "${output}"; false; }
    shell s1 "rm ${file}"; passed
    rewritten "${file}" "${command}" toolu_2
    reported
    [[ "${output}" == *"Remove each"* && "${output}" != *"Do not remove"* ]] || { echo "${output}"; false; }
    shell s1 "rm ${file}"; passed
}

@test "hand writes watched: nor a tracked file git itself wrote anew" {
    local file="${PUBLIC}/held.md" commit=(git -C "${PUBLIC}" -c user.email="${ALLOWED_EMAIL}" -c user.name=t commit)
    printf 'held before\n' > "${file}"
    git -C "${PUBLIC}" add held.md
    "${commit[@]}" -qm one
    git -C "${PUBLIC}" checkout -qb other
    printf 'held on the other branch\n' > "${file}"
    "${commit[@]}" -qam two
    git -C "${PUBLIC}" checkout -q -
    sleep 2.1
    read_in "${ACME}/received/notes.md"
    began
    git -C "${PUBLIC}" checkout -q other -- held.md
    after toolu_1 Bash "${PUBLIC}"
    kept_from_removal "${file}"
}

@test "hand writes watched: a file the call made in another boundary stays its maker's to remove, through later edits" {
    local file="${BOLT}/new.md"
    read_in "${ACME}/received/notes.md"
    began
    printf '%s\n' "${PARAPHRASE}" > "${file}"
    after toolu_1 Bash "${BOLT}"
    reported
    [[ "${output}" == *"Remove each"* && "${output}" != *"Do not remove"* ]]
    shell s1 "rm ${file}"; passed
    # a later call edits it, in place and then by a rename over it
    began
    SESSION=s1 expects toolu_2 "[[\"${file}\", false]]" "acme company"
    printf 'more\n' >> "${file}"
    after toolu_2 Bash "${BOLT}"
    reported
    began
    SESSION=s1 expects toolu_3 "[[\"${file}\", false]]" "acme company"
    printf '%s again\n' "${PARAPHRASE}" > "${OUT}/next"
    mv "${OUT}/next" "${file}"
    after toolu_3 Bash "${BOLT}"
    reported
    shell s1 "rm ${file}"; passed
    read_file s1 "${file}"; passed
}

@test "hand writes watched: what was changed outside the session's calls is not its own, and it is said so" {
    local draft="${PUBLIC}/draft.md" edited="${PUBLIC}/seed.md"
    printf 'seed\n' > "${edited}"
    sleep 1.5
    read_in "${ACME}/received/notes.md"
    began
    after toolu_1 Bash "${PUBLIC}"
    sleep 1.5
    # another hand, while the session runs no call
    printf '%s\n' "${PARAPHRASE}" > "${draft}"
    printf 'an edit\n' >> "${edited}"
    sleep 1.5
    began
    after toolu_2 Bash "${PUBLIC}"
    reported
    [[ "${output}" == *"who changed it cannot be told"* ]] || { echo "${output}"; false; }
    [[ "${output}" != *"Remove each"* ]] || { echo "${output}"; false; }
    shell s1 "rm ${draft}"; denied
    shell s1 "rm ${edited}"; denied
}

@test "hand writes watched: nor what another hand changed in a file the session had made" {
    local file="${PUBLIC}/a.md"
    read_in "${ACME}/received/notes.md"
    began
    printf '%s\n' "${PARAPHRASE}" > "${file}"
    after toolu_1 Bash "${PUBLIC}"
    reported
    shell s1 "rm ${file}"; passed
    sleep 1.5
    printf 'an edit of another hand\n' >> "${file}"
    sleep 1.5
    began
    after toolu_2 Bash "${PUBLIC}"
    reported
    shell s1 "rm ${file}"; denied
    # nor after the session writes it again
    began
    printf 'more\n' >> "${file}"
    after toolu_3 Bash "${PUBLIC}"
    shell s1 "rm ${file}"; denied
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

@test "hand writes watched: a local name that shadows an outer one is stopped as the same place typed" {
    mkdir -p "${BOLT}/sub"
    git init -q "${BOLT}"
    read_in "${ACME}/received/notes.md"
    local command
    # typed, by a value the line spells, and by one only the run tells, which counts as below the folder stood in
    for command in "echo '${PARAPHRASE}' > sub/x" \
                   "D=\"${OUT}\"; f() { local D=\"sub\"; echo '${PARAPHRASE}' > \"\$D/x\"; }; f" \
                   "f() { local D=\"\$(echo sub)\"; echo '${PARAPHRASE}' > \"\$D/x\"; }; f" \
                   "D=\"${OUT}\"; f() { local D=\"\$(echo sub)\"; echo '${PARAPHRASE}' > \"\$D/x\"; }; f"; do
        run goes "${BOLT}" "${command}"
        [[ "${output}" == *"stopped before the call"* ]] || { echo "not stopped: ${command}: ${output}"; return 1; }
        [ ! -e "${BOLT}/sub/x" ]
    done
    # the same function where the session may write runs
    goes "${OUT}" "mkdir -p sub; D=\"${BOLT}\"; f() { local D=\"sub\"; echo x > \"\$D/x\"; }; f"
    [ -e "${OUT}/sub/x" ]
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

@test "hand writes watched: a script rewriting a file of another area that the line names is stopped before the call" {
    printf 'x\n' > "${BOLT}/t.md"
    printf 'import sys\nfor p in sys.argv[1:]:\n    open(p, "a").write("y")\n' > "${OUT}/fix.py"
    read_in "${ACME}/received/notes.md"
    shell s1 "python3 fix.py ${BOLT}/t.md"
    denied "does not work in"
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

@test "hand writes watched: a listed file stays unread by another session when the setting goes back to stop" {
    local file="${PUBLIC}/a.md" command
    read_in "${ACME}/received/notes.md"
    command="printf '%s' '${PARAPHRASE}' > ${file}"
    began
    shell s1 "${command}" toolu_1; passed
    printf '%s' "${PARAPHRASE}" > "${file}"
    after toolu_1 Bash "${OUT}" "${command}"
    listed "${file}"
    # a command is held to the paths it names inside a boundary, so the one read that way is left in one
    local other="${BOLT}/a.md"
    began
    expects toolu_2 "[[\"${other}\", false]]" acme    # a write the guard did not see into another boundary
    printf '%s' "${PARAPHRASE}" > "${other}"
    after toolu_2
    listed "${other}"
    printf 'stop\n' > "${GUARD_CONFIG_DIR}/hand-writes.txt"
    read_file s2 "${file}"; denied "put there by a tab that read another boundary"
    shell s2 "cat ${other}"; denied "put there by a tab that read another boundary"
    read_file s1 "${file}"; passed
    shell s1 "cat ${other}"; passed
    rm "${GUARD_CONFIG_DIR}/hand-writes.txt"
    read_file s2 "${file}"; denied "put there by a tab that read another boundary"
    read_file s1 "${file}"; passed
}

@test "hand writes watched: with stop and nothing listed, reads are judged as before" {
    printf 'stop\n' > "${GUARD_CONFIG_DIR}/hand-writes.txt"
    printf 'a\n' > "${PUBLIC}/a.md"
    read_file s2 "${PUBLIC}/a.md"; passed
    shell s2 "cat ${PUBLIC}/a.md"; passed
    read_file s2 "${ACME}/received/notes.md"; passed
    [ ! -e "${AREA_GUARD_STATE}/left-outside" ]
}

# left_in <file> — put the file on the list as session s1's, which had read inside acme.
left_in() {
    printf '%s\n' "${PARAPHRASE}" > "$1"
    python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "$1" <<'PY'
import sys

sys.path.insert(0, sys.argv[1])
import left_outside

left_outside.note(sys.argv[2], "s1", ["acme"], born_here=True, was_there=False, untold=False)
PY
}

@test "hand writes watched: a command that names a listed file outside every boundary to read it is refused to another session" {
    local file="${PUBLIC}/a.md" command
    left_in "${file}"
    printf 'stop\n' > "${GUARD_CONFIG_DIR}/hand-writes.txt"
    for command in "cat ${file}" "head -1 ${file}" "grep meet ${file}" "cp ${file} ${OUT}/b.md" \
        "cd ${PUBLIC} && cat a.md" "python3 -c 'print(open(\"${file}\").read())'" "rm ${OUT}/none && cat ${file}"; do
        shell s2 "${command}"
        denied "put there by a tab that read another boundary" || { echo "passed: ${command}"; return 1; }
    done
    printf 'tell\n' > "${GUARD_CONFIG_DIR}/hand-writes.txt"
    shell s2 "cat ${file}"; denied "put there by a tab that read another boundary"
}

# listed_file — a file s1 left outside, on the list of a guard that stops.
listed_file() {
    left_in "${file}"
    printf 'a\n' > "${PUBLIC}/other.md"
    printf 'stop\n' > "${GUARD_CONFIG_DIR}/hand-writes.txt"
}

# others_pass <command>... — another session runs each.
others_pass() {
    local command
    for command in "$@"; do
        shell s2 "${command}"
        passed || { echo "refused: ${command}"; return 1; }
    done
}

@test "hand writes watched: what reads nothing of a listed file passes, as does its own session" {
    local file="${PUBLIC}/a.md"
    listed_file
    shell s1 "cat ${file}"; passed
    others_pass "cat ${PUBLIC}/other.md" \
        "test -f ${file}" \
        "ls -l ${file}"
}

@test "hand writes watched: ... as do its removal and the two askings, and its tab removes it once changed" {
    local file="${PUBLIC}/a.md"
    listed_file
    others_pass "rm ${file}" \
        "python3 ${LEFT} --clear ${file}" \
        "python3 ${LEFT} --check ${file}"
    printf 'more\n' >> "${file}"    # changed since it was listed: its tab still removes it
    shell s1 "rm ${file}"; passed
}
