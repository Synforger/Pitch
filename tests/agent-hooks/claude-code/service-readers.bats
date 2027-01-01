#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard.py + service_reads/readers.py — a reading call to a service that
# an area's readers.txt hands to groups of sessions is refused before it runs from a work folder in
# none of them. It marks no session, and what reads.txt keeps closed stays closed.
#
# A throwaway HOME holds a company with a client inside it and three folders of the company: one of
# the gatherer group, one of the research group, one in no group. Each test plays one tab by its work
# folder.

load ../../_internal/helpers
load _internal/verdicts

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"
SCAN="${GUARD_ROOT}/scanners/corpus/corpus-scan.py"
SLACK="mcp__claude_ai_Slack__slack_read_channel"
SLACK_SEARCH="mcp__claude_ai_Slack__slack_search_public"
DRIVE_READ="mcp__claude_ai_Google_Drive__read_file_content"
ASSIGNED="C0ASSIGNED"
SECOND="C0SECOND"
UNASSIGNED="C0NOBODYS"
MINUTES="1AaMinutesAAAAAAAAAAAAAAAAAAAAAAAAA"

setup() {
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    G="${H}/org/hub"
    R="${H}/org/research"
    X="${H}/org/other"
    CLIENT="${H}/org/clients/acme"
    mkdir -p "${G}" "${R}" "${X}" "${CLIENT}" "${H}/org/common" "${H}/agent"
    export HOME="${H}"
    setup_words
    export GUARD_CONFIG_DIR="${H}/.config/guard"
    export GUARD_CORPUS_CACHE="${H}/.cache/guard-corpus"
    export AREA_GUARD_STATE="${H}/state"
    unset GIT_CONFIG_GLOBAL GUARD_WORK_FOLDER
    mkdir -p "${GUARD_CONFIG_DIR}/areas/company"
    printf 'company ~/org\nclient ~/org/clients/acme\n' > "${GUARD_CONFIG_DIR}/areas.txt"
    READERS="${GUARD_CONFIG_DIR}/areas/company/readers.txt"
    READS="${GUARD_CONFIG_DIR}/areas/company/reads.txt"
}

# handed — the company hands its services to its groups.
handed() {
    cat > "${READERS}" <<LINES
# who reads what of the company's services
group  gatherer   ~/org/hub
group  research   ~/org/research  ~/org/lab
mcp__*Slack*__*              gatherer                                    # the rest: every channel no line names
mcp__*Slack*__slack_read_*   research,gatherer  channel_id=${ASSIGNED}   # a channel handed to a group
mcp__*Slack*__slack_read_*   research,gatherer  channel_id=${SECOND}
LINES
}

# as <work folder> — play the tab that works there.
as() { export GUARD_WORK_FOLDER="$1"; }
# call <tool> <input json> [session] — run the hook on one tool call.
call() {
    local event
    event="$(jq -n --arg t "$1" --argjson i "$2" --arg c "${H}" --arg s "${3:-s1}" \
        '{session_id: $s, tool_name: $t, tool_input: $i, cwd: $c, hook_event_name: "PreToolUse"}')"
    run python3 "${HOOK}" <<< "${event}"
}
channel() { call "${SLACK}" "{\"channel_id\": \"$1\"}" "${2:-s1}"; }
passed() { [ "${status}" -eq 0 ] && [ -z "${output}" ]; }
refused() { denied "is not handed to a group of this session's folder"; }
state() { cat "${AREA_GUARD_STATE}/${1:-s1}.json" 2>/dev/null || true; }
settings() { run python3 "${SCAN}" --settings; }

@test "service readers: a channel handed to two groups is read by both, and refused to the rest before it runs" {
    handed
    as "${R}"
    channel "${ASSIGNED}"
    passed
    as "${G}"
    channel "${ASSIGNED}" s2
    passed
    mkdir -p "${R}/deeper"
    as "${R}/deeper"
    channel "${ASSIGNED}" s3
    passed
    as "${X}"
    channel "${ASSIGNED}" s4
    refused
    [[ "${output}" == *"Groups that may read it: research, gatherer."* ]]
    [[ "${output}" != *"${ASSIGNED}"* && "${output}" != *"company"* ]]
    [ -z "$(state s4)" ]
}

@test "service readers: a channel no line names, a direct message and a search naming none are the rest line's" {
    handed
    as "${R}"
    channel "${UNASSIGNED}"
    refused
    [[ "${output}" == *"Groups that may read it: gatherer."* ]]
    channel D0DIRECT
    refused
    call "${SLACK_SEARCH}" '{"keywords": ["plan"]}'
    refused
    as "${G}"
    channel "${UNASSIGNED}" s2
    passed
    channel D0DIRECT s2
    passed
    call "${SLACK_SEARCH}" '{"keywords": ["plan"]}' s2
    passed
}

@test "service readers: a call with two values passes only where both are handed to the folder's group" {
    handed
    as "${R}"
    call "${SLACK}" "{\"channel_id\": [\"${ASSIGNED}\", \"${SECOND}\"]}"
    passed
    call "${SLACK}" "{\"channel_id\": [\"${ASSIGNED}\", \"${UNASSIGNED}\"]}"
    refused
    [[ "${output}" == *"Groups that may read it: gatherer."* ]]
    as "${G}"
    call "${SLACK}" "{\"channel_id\": [\"${ASSIGNED}\", \"${UNASSIGNED}\"]}" s2
    passed
}

@test "service readers: a read it lets through marks nothing, and the company is committed and written as before" {
    git init -q "${H}/org/common"
    handed
    as "${R}"
    call Bash "{\"command\": \"git -C ${H}/org/common commit -m notes\"}"
    passed
    call Write "{\"file_path\": \"${H}/org/common/notes.md\", \"content\": \"notes\"}"
    passed
    local before
    before="$(state)"
    channel "${ASSIGNED}"
    passed
    [ "$(state)" = "${before}" ]
    call Bash "{\"command\": \"git -C ${H}/org/common commit -m notes\"}"
    passed
    call Write "{\"file_path\": \"${H}/org/common/notes.md\", \"content\": \"notes\"}"
    passed
}

@test "service readers: a read it lets through is judged by reads.txt as before, with the same marks" {
    printf 'mcp__*Slack*__*  company\n' > "${READS}"
    as "${R}"
    channel "${ASSIGNED}"
    passed
    handed
    channel "${ASSIGNED}" s2
    passed
    [ "$(state s2 | jq -S 'del(.session)')" = "$(state s1 | jq -S 'del(.session)')" ]
    [ "$(state s2 | jq -c '.areas')" = '["company"]' ]
    [ "$(state s2 | jq -c '.narrowed // []')" = '[]' ]
}

@test "service readers: a channel reads.txt places in the client stays refused to a group member outside it" {
    printf 'mcp__*Slack*__*  company\nmcp__*Slack*__*  client  channel_id=%s\n' "${ASSIGNED}" > "${READS}"
    handed
    as "${R}"
    channel "${ASSIGNED}"
    denied "this call reads inside client"
    [ -z "$(state)" ]
}

@test "service readers: a search it refuses is not narrowed, and one it lets through is narrowed as before" {
    cat > "${READS}" <<'LINES'
mcp__*Slack*__*                     company
mcp__*Slack*__slack_read_*          client   channel_id=C0CLIENT
mcp__*Slack*__slack_search_public*  client
mcp__*Slack*__slack_search_public*  exclude  filters=-in:<#{channel_id}>
LINES
    handed
    as "${R}"
    call "${SLACK_SEARCH}" '{"keywords": ["plan"]}'
    refused
    [[ "${output}" != *"updatedInput"* ]]
    [ -z "$(state)" ]
    as "${G}"
    call "${SLACK_SEARCH}" '{"keywords": ["plan"]}' s2
    [[ "${output}" == *"updatedInput"* && "${output}" == *"-in:<#C0CLIENT>"* ]]
}

@test "service readers: an rclone line by path and a host line for a curl that only fetches hold too" {
    handed
    printf 'rclone:fakedrive  gatherer\nrclone:fakedrive  research,gatherer  path=fakedrive:lab/*\nhost:api.example-service.com  gatherer\n' \
        >> "${READERS}"
    as "${R}"
    call Bash '{"command": "rclone cat fakedrive:lab/notes.txt"}'
    passed
    call Bash '{"command": "rclone cat fakedrive:board/notes.txt"}'
    refused
    call Bash '{"command": "curl -s https://api.example-service.com/v1/items"}'
    refused
    as "${G}"
    call Bash '{"command": "rclone cat fakedrive:board/notes.txt"}' s2
    passed
    call Bash '{"command": "curl -s https://api.example-service.com/v1/items"}' s2
    passed
}

@test "service readers: an @<list> condition is met by the files of the list beside the readers.txt" {
    mkdir -p "${GUARD_CONFIG_DIR}/areas/company/lists" "${H}/bin"
    printf "remote fakedrive\nquery name contains 'Minutes'\n" > "${GUARD_CONFIG_DIR}/areas/company/lists/minutes.drive"
    printf '#!/bin/bash\necho %s\n' \
        "'[{\"id\": \"${MINUTES}\", \"name\": \"Minutes\", \"mimeType\": \"text/plain\"}]'" > "${H}/bin/rclone"
    chmod +x "${H}/bin/rclone"
    export PATH="${H}/bin:${PATH}"
    handed
    printf 'mcp__*Google_Drive__*  gatherer  fileId=@minutes\n' >> "${READERS}"
    as "${X}"
    call "${DRIVE_READ}" "{\"fileId\": \"${MINUTES}\"}"
    refused
    [[ "${output}" != *"cannot be checked"* ]]
    call "${DRIVE_READ}" '{"fileId": "1BbSomethingElseBBBBBBBBBBBBBBBBBBBB"}'
    passed
    printf 'mcp__*Google_Drive__*  gatherer  fileId=@nosuch\n' >> "${READERS}"
    call "${DRIVE_READ}" '{"fileId": "1BbSomethingElseBBBBBBBBBBBBBBBBBBBB"}'
    refused
    [[ "${output}" == *"the list nosuch could not be checked"* ]]
}

@test "service readers: a misspelt group lets nobody in by its line, and --settings names it" {
    handed
    cat >> "${READERS}" <<'LINES'
mcp__*Slack*__slack_read_*  reserch,gatherer   channel_id=C0TYPO
mcp__*Slack*__slack_read_*  research, gatherer  channel_id=C0SPACED
mcp__*Slack*__slack_read_*  channel_id=C0NOGROUP
LINES
    local each folder
    for folder in "${R}" "${G}" "${X}"; do
        as "${folder}"
        for each in C0TYPO C0SPACED C0NOGROUP; do
            channel "${each}"
            refused
            [[ "${output}" == *"No group may read it"* ]]
        done
    done
    settings
    [[ "${output}" == *"'reserch' is no group of this file; the line lets nobody in"* ]]
    [[ "${output}" == *"has a space in its list of groups; the line lets nobody in"* ]]
    [[ "${output}" == *"names no group; the line lets nobody in"* ]]
}

@test "service readers: a group folder outside the area, a catch-all and a line that does not read are not read" {
    handed
    cat >> "${READERS}" <<'LINES'
group  outsiders  ~/agent
group  sloppy     hub
group  lonely
*            outsiders
mcp__*       outsiders
host:*       outsiders
mcp__*Gmail*__*  gatherer  to
mcp__*Calendar*__*  outsiders
LINES
    settings
    [[ "${output}" == *"~/agent is not inside company"* ]]
    [[ "${output}" == *"'group  sloppy     hub' -- is not \`group <name> <folder>... [!<folder>...]\`"* ]]
    [[ "${output}" == *"'group  lonely' -- is not \`group <name> <folder>... [!<folder>...]\`"* ]]
    [[ "${output}" == *"'*            outsiders' -- catches every destination"* ]]
    [[ "${output}" == *"'mcp__*       outsiders' -- catches every destination"* ]]
    [[ "${output}" == *"'host:*       outsiders' -- catches every destination"* ]]
    [[ "${output}" == *"is not \`<destination> <group>[,<group>...] [<argument>=<shape>]...\`"* ]]
    [[ "${output}" == *"'outsiders' is no group of this file"* ]]
    as "${H}/agent"
    call mcp__claude_ai_Gmail__search_threads '{"query": "invoice"}'
    passed
    call mcp__claude_ai_Google_Calendar__list_events '{}'
    refused
}

@test "service readers: a group is of its own file, so another area's file adds no folder to it" {
    handed
    mkdir -p "${GUARD_CONFIG_DIR}/areas/client"
    printf 'group  research  ~/org/clients/acme\n' > "${GUARD_CONFIG_DIR}/areas/client/readers.txt"
    as "${CLIENT}"
    channel "${ASSIGNED}"
    refused
}

@test "service readers: a refusal names whom to ask when a role is kept for a group's folder" {
    handed
    printf 'research-desk  ~/org/research\nbystander  ~/org/other\n' > "${GUARD_CONFIG_DIR}/areas/company/roles.txt"
    as "${X}"
    channel "${ASSIGNED}"
    refused
    [[ "${output}" == *'Ask the tab of research-desk (`tabs send research-desk '* ]]
    [[ "${output}" != *"bystander"* ]]
    channel "${UNASSIGNED}"
    refused
    [[ "${output}" != *"Ask "* ]]
}

@test "service readers: a group named after an area is not named to a session it refuses" {
    printf 'group  acme  ~/org/clients/acme\nmcp__*Slack*__*  acme\n' > "${READERS}"
    as "${X}"
    channel "${ASSIGNED}"
    refused
    [[ "${output}" != *"acme"* ]]
}

@test "service readers: with no readers.txt, and with no work folder, a read goes as before" {
    printf 'mcp__*Slack*__*  company\n' > "${READS}"
    as "${X}"
    channel "${UNASSIGNED}"
    passed
    [ "$(state | jq -c '.areas')" = '["company"]' ]
    handed
    unset GUARD_WORK_FOLDER
    channel "${UNASSIGNED}" s2
    passed
    [ "$(state s2 | jq -c '.areas')" = '["company"]' ]
}

@test "service readers: a readers.txt that is there and cannot be read refuses the calls that read a service" {
    mkdir "${READERS}"
    as "${G}"
    channel "${ASSIGNED}"
    denied "the guard broke on this call"
    call Bash '{"command": "ls"}'
    passed
    as "${H}/agent"
    unset GUARD_WORK_FOLDER
    channel "${ASSIGNED}"
    passed
}

@test "service readers: readers.txt is a setting of the guard, which a session does not write" {
    handed
    as "${R}"
    call Write "{\"file_path\": \"${READERS}\", \"content\": \"group gatherer ~/org\"}"
    denied "an agent does not write or remove"
    call Bash "{\"command\": \"echo 'group gatherer ~/org' >> ${READERS}\"}"
    denied "an agent does not write or remove"
}

# one_root_granted — the gatherer reads the whole remote, the research tier one Drive folder of it.
one_root_granted() {
    printf '%s\n' \
        'group  gatherer   ~/org/hub' \
        'group  research   ~/org/research' \
        'rclone:fakedrive  gatherer' \
        'rclone:fakedrive  research  root=1AaLabFolder path=fakedrive:*' > "${READERS}"
}

@test "service readers: a root= condition is met only by the call that gives that Drive root folder" {
    one_root_granted
    as "${R}"
    call Bash '{"command": "rclone cat --drive-root-folder-id 1AaLabFolder fakedrive:notes.txt"}'
    passed
    call Bash '{"command": "rclone cat fakedrive:deep/notes.txt --drive-root-folder-id=1AaLabFolder"}'
    passed
    call Bash '{"command": "rclone cat fakedrive:notes.txt"}'
    refused
    call Bash '{"command": "rclone cat --drive-root-folder-id 1BbOtherFolder fakedrive:notes.txt"}'
    refused
    call Bash '{"command": "rclone cat fakedrive,root_folder_id=1AaLabFolder:notes.txt"}'
    passed
    call Bash '{"command": "RCLONE_DRIVE_ROOT_FOLDER_ID=1AaLabFolder rclone cat fakedrive:notes.txt"}'
    passed
}

@test "service readers: ... and a call under another grant is refused where it, or may be, that folder" {
    one_root_granted
    as "${G}"
    call Bash '{"command": "rclone cat fakedrive:notes.txt"}' s2
    passed
    call Bash '{"command": "rclone cat --drive-root-folder-id 1AaLabFolder fakedrive:notes.txt"}' s2
    refused
    # the root said another way, and one that cannot be told, which may be that folder
    local command
    for command in "rclone cat fakedrive,root_folder_id=1AaLabFolder:notes.txt" \
        "RCLONE_DRIVE_ROOT_FOLDER_ID=1AaLabFolder rclone cat fakedrive:notes.txt" \
        "export RCLONE_CONFIG_FAKEDRIVE_ROOT_FOLDER_ID=1AaLabFolder; rclone cat fakedrive:notes.txt" \
        "rclone cat --drive-root-folder-id \"\$ROOT\" fakedrive:notes.txt" \
        "RCLONE_DRIVE_ROOT_FOLDER_ID=\$(cat id) rclone cat fakedrive:notes.txt"; do
        call Bash "$(jq -n --arg c "${command}" '{command: $c}')" s2
        refused || { echo "let through: ${command}"; return 1; }
    done
}

@test "service readers: a ! folder of a group line is read by its sessions no more" {
    printf '%s\n' 'group  direct  ~/org  !~/org/research' 'mcp__*Slack*__*  direct' > "${READERS}"
    as "${G}"
    channel "${ASSIGNED}"
    passed
    as "${R}"
    channel "${ASSIGNED}" s2
    refused
}
