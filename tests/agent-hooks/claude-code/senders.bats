#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard.py + service_reads/senders.py — what an area's senders.txt hands to
# groups of sessions (a send by a tool, a commit or a push, a write into a folder, an upload by rclone)
# is refused from a work folder in none of them, and nothing no line names changes.
#
# A throwaway HOME holds a company with a folder of each of two groups and one of neither. Each test
# plays one tab by its work folder.

load ../../_internal/helpers
load _internal/verdicts

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"
SCAN="${GUARD_ROOT}/scanners/corpus/corpus-scan.py"
DRAFT="mcp__claude_ai_Slack__slack_send_message_draft"
READ="mcp__claude_ai_Slack__slack_read_channel"

setup() {
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    G="${H}/org/hub"
    R="${H}/org/research"
    X="${H}/org/other"
    MINUTES="${H}/org/shared/minutes"
    mkdir -p "${G}" "${R}" "${X}" "${MINUTES}" "${H}/org/shared/drafts" "${H}/agent"
    export HOME="${H}"
    setup_words
    export GUARD_CONFIG_DIR="${H}/.config/guard"
    export GUARD_CORPUS_CACHE="${H}/.cache/guard-corpus"
    export AREA_GUARD_STATE="${H}/state"
    unset GIT_CONFIG_GLOBAL GUARD_WORK_FOLDER
    mkdir -p "${GUARD_CONFIG_DIR}/areas/company"
    printf 'company ~/org\n' > "${GUARD_CONFIG_DIR}/areas.txt"
    SENDERS="${GUARD_CONFIG_DIR}/areas/company/senders.txt"
    # A commit or a push passes the entry guard only where the git hooks reach.
    mkdir -p "${H}/hooks"
    : > "${H}/hooks/pre-push"
    printf '[core]\n\thooksPath = %s\n' "${H}/hooks" > "${H}/.gitconfig"
}

# handed — the company hands what goes out to its groups.
handed() {
    cat > "${SENDERS}" <<'LINES'
group  gatherer   ~/org/hub
group  builders   ~/org/research
mcp__*Slack*__*                 gatherer
repo:example-owner/*            builders
repo:~/org/notes                gatherer
file:~/org/shared/minutes/*     gatherer
rclone:fakedrive                builders
rclone:fakedrive                gatherer  root=1AaMinutesFolder path=fakedrive:*
LINES
}

# repo <folder> [remote url] — a repository, with a remote when a url is given.
repo() {
    git init -q "$1"
    [ -z "${2:-}" ] || git -C "$1" remote add origin "$2"
}
as() { export GUARD_WORK_FOLDER="$1"; }
# call <tool> <input json> [cwd] — run the hook on one tool call.
call() {
    local event
    event="$(jq -n --arg t "$1" --argjson i "$2" --arg c "${3:-${H}}" \
        '{session_id: "s1", tool_name: $t, tool_input: $i, cwd: $c, hook_event_name: "PreToolUse"}')"
    run python3 "${HOOK}" <<< "${event}"
}
# sh_call <command> [cwd]
sh_call() { call Bash "$(jq -n --arg c "$1" '{command: $c}')" "${2:-${H}}"; }
passed() { [ "${status}" -eq 0 ] && [ -z "${output}" ]; }
refused() { denied "is not handed to a group of this session's folder"; }
not_refused() { [[ "${output}" != *"is not handed to a group"* ]]; }

@test "senders: a draft by a tool is its group's, and reading the service stays as it was" {
    handed
    as "${G}"
    call "${DRAFT}" '{"channel_id": "C0AAA", "message": "a note"}'
    passed
    as "${X}"
    call "${DRAFT}" '{"channel_id": "C0AAA", "message": "a note"}'
    refused
    [[ "${output}" == *"Groups that may make it: gatherer."* ]]
    call "${READ}" '{"channel_id": "C0AAA"}'
    passed
}

@test "senders: a commit and a push to a repo: line are its group's, by git -C and in code too" {
    handed
    repo "${R}/tool" "git@github.com:example-owner/tool.git"
    repo "${R}/free" "git@github.com:someone-else/free.git"
    as "${X}"
    sh_call "git commit -m x" "${R}/tool"
    refused
    sh_call "git -C ${R}/tool commit -m x"
    refused
    sh_call "git push origin main" "${R}/tool"
    refused
    sh_call "bash -c 'cd ${R}/tool && git commit -m x'"
    refused
    sh_call "python3 -c 'import subprocess; subprocess.run([\"git\", \"-C\", \"${R}/tool\", \"commit\", \"-m\", \"x\"])'"
    refused
    sh_call "git status && git log -1 && git diff" "${R}/tool"
    passed
    sh_call "git commit -m x" "${R}/free"
    not_refused
    as "${R}"
    sh_call "git commit -m x" "${R}/tool"
    not_refused
}

@test "senders: a repo: line by folder holds that repository and its worktrees, not one below it" {
    handed
    repo "${H}/org/notes"
    git -C "${H}/org/notes" -c user.name=t -c user.email=t@example.com -c core.hooksPath=/dev/null commit -q --allow-empty -m first
    git -C "${H}/org/notes" worktree add -q "${H}/org/notes-side" -b side
    repo "${H}/org/notes/inner"
    as "${X}"
    sh_call "git commit -m x" "${H}/org/notes"
    refused
    sh_call "git commit -m x" "${H}/org/notes-side"
    refused
    sh_call "git commit -m x" "${H}/org/notes/inner"
    not_refused
    as "${G}"
    sh_call "git commit -m x" "${H}/org/notes-side"
    not_refused
}

@test "senders: writing, copying into and removing what a file: line names is its group's" {
    handed
    printf 'x' > "${MINUTES}/old.md"
    printf 'y' > "${H}/org/shared/drafts/new.md"
    as "${X}"
    call Write "{\"file_path\": \"${MINUTES}/a.md\", \"content\": \"a\"}"
    refused
    sh_call "cp ${H}/org/shared/drafts/new.md ${MINUTES}/"
    refused
    sh_call "echo z > ${MINUTES}/b.md"
    refused
    sh_call "rm ${MINUTES}/old.md"
    refused
    sh_call "rm -rf ${H}/org/shared"
    refused
    sh_call "cat ${MINUTES}/old.md"
    passed
    call Write "{\"file_path\": \"${H}/org/shared/drafts/a.md\", \"content\": \"a\"}"
    passed
    as "${G}"
    call Write "{\"file_path\": \"${MINUTES}/a.md\", \"content\": \"a\"}"
    passed
}

@test "senders: an upload by rclone is its group's, by the Drive root folder too, and downloads stay" {
    handed
    printf 'x' > "${X}/a.txt"
    as "${X}"
    sh_call "rclone copy ${X}/a.txt fakedrive:lab"
    refused
    sh_call "rclone copy ${X}/a.txt fakedrive:lab --transfers 4"
    refused
    sh_call "rclone delete fakedrive:lab/a.txt"
    refused
    sh_call "rclone copy fakedrive:lab/a.txt ${X}/out"
    not_refused
    sh_call "rclone copy ${X}/a.txt otherdrive:lab"
    not_refused
    as "${R}"
    sh_call "rclone copy ${X}/a.txt fakedrive:lab"
    not_refused
    sh_call "rclone copy ${X}/a.txt fakedrive: --drive-root-folder-id 1AaMinutesFolder"
    refused
    as "${G}"
    sh_call "rclone copy ${X}/a.txt fakedrive: --drive-root-folder-id=1AaMinutesFolder"
    not_refused
}

@test "senders: with no senders.txt, and with no work folder, a call goes as before" {
    as "${X}"
    call "${DRAFT}" '{"channel_id": "C0AAA", "message": "a note"}'
    not_refused
    handed
    unset GUARD_WORK_FOLDER
    call "${DRAFT}" '{"channel_id": "C0AAA", "message": "a note"}'
    not_refused
}

@test "senders: --settings names a line that lets nobody in" {
    printf 'group  gatherer   ~/org/hub\nmcp__*Slack*__*  gathrer\n' > "${SENDERS}"
    as "${G}"
    call "${DRAFT}" '{"message": "a note"}'
    refused
    [[ "${output}" == *"No group may make it"* ]]
    run python3 "${SCAN}" --settings
    [[ "${output}" == *"senders.txt"*"'gathrer' is no group of this file"* ]]
}

@test "senders: a senders.txt that cannot be read refuses what sends or writes, and not what only reads" {
    mkdir "${SENDERS}"
    as "${G}"
    call "${DRAFT}" '{"message": "a note"}'
    denied "the guard broke on this call"
    sh_call "ls ${MINUTES}"
    passed
    call "${READ}" '{"channel_id": "C0AAA"}'
    passed
}

@test "senders: it opens nothing destinations.txt blocks, and a copies line lets no outsider write" {
    handed
    printf '%s\n' 'mcp__*Slack*__*  block' "file:~/org/shared/minutes/*  company  copies" \
        > "${GUARD_CONFIG_DIR}/destinations.txt"
    as "${G}"
    call "${DRAFT}" '{"message": "a note"}'
    not_refused
    [[ "${output}" == *'"deny"'* ]]
    as "${X}"
    call Write "{\"file_path\": \"${MINUTES}/a.md\", \"content\": \"a\"}"
    refused
}

@test "senders: a ! folder and what lies below it is no part of the group, and a stray one breaks the line" {
    printf '%s\n' 'group  direct  ~/org  !~/org/research' 'mcp__*Slack*__*  direct' > "${SENDERS}"
    mkdir -p "${R}/deeper"
    as "${G}"
    call "${DRAFT}" '{"message": "a note"}'
    not_refused
    for folder in "${R}" "${R}/deeper"; do
        as "${folder}"
        call "${DRAFT}" '{"message": "a note"}'
        refused
    done
    as "${G}"
    for line in 'group  direct  !~/org/research' 'group  direct  ~/org/hub  !~/org/research' \
            'group  direct  ~/org/hub  !~/org/hub'; do
        printf '%s\n' "${line}" 'mcp__*Slack*__*  direct' > "${SENDERS}"
        call "${DRAFT}" '{"message": "a note"}'
        refused
    done
    run python3 "${SCAN}" --settings
    [[ "${output}" == *"is below none of the folders of the line"* ]]
}

@test "senders: a host: line holds a curl with a body and an scp to a path there" {
    printf '%s\n' 'group  gatherer   ~/org/hub' 'host:files.example-service.com  gatherer' > "${SENDERS}"
    printf 'x' > "${X}/a.txt"
    as "${X}"
    sh_call "curl -s -d note=1 https://files.example-service.com/v1/items"
    refused
    sh_call "scp ${X}/a.txt files.example-service.com:/srv/in/"
    refused
    sh_call "curl -s https://files.example-service.com/v1/items"
    not_refused
    as "${G}"
    sh_call "scp ${X}/a.txt files.example-service.com:/srv/in/"
    not_refused
}

@test "senders: a commit code runs is held in the folder the code runs it in" {
    handed
    repo "${R}/tool" "git@github.com:example-owner/tool.git"
    as "${X}"
    sh_call "python3 -c 'import subprocess; subprocess.run([\"git\", \"commit\", \"-m\", \"x\"], cwd=\"${R}/tool\")'"
    refused
    sh_call "python3 -c 'import os; os.chdir(\"${R}/tool\"); os.system(\"git push origin main\")'"
    refused
    as "${R}"
    sh_call "python3 -c 'import subprocess; subprocess.run([\"git\", \"commit\", \"-m\", \"x\"], cwd=\"${R}/tool\")'"
    not_refused
}
