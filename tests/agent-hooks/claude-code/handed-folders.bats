#!/usr/bin/env bats
# agent-hooks/claude-code/handed_folders.py + handed.py — a `file:` line that names a folder of one name wherever
# it stands does not have the whole tree walked after each call: the folders it names are kept in a list, and what
# a call or a look adds to the list is told.
#
# The home of handed.bats, with every look taken to be a long one, so that none is made within a call.

load ../../_internal/helpers
load _internal/handed_fixture

setup() {
    handed_home
    recipients
    export GUARD_FOLDERS_CHEAP_S=0
    LIST="${AREA_GUARD_STATE}/handed/folders.json"
    BETA="${H}/org/clients/beta"
}

# look — the look that runs on its own, waited for.
look() { rm -f "${AREA_GUARD_STATE}/handed/folders.running"; python3 "${GUARD_ROOT}/agent-hooks/claude-code/handed_folders.py"; }
# until_listed — wait for the look a call started.
until_listed() { local n; for n in $(seq 1 50); do [ -f "${LIST}" ] && return 0; sleep 0.1; done; return 1; }
# after_command <command> — run the after-call check on a Bash call of this command.
after_command() {
    local event
    event="$(jq -n --arg c "$1" --arg d "${BETA}" '{session_id: "s1", tool_name: "Bash", tool_input: {command: $c},
        tool_response: {}, tool_use_id: "toolu_1", cwd: $d, hook_event_name: "PostToolUse", duration_ms: 1000}')"
    keep_start s1
    run python3 "${AFTER}" <<< "${event}"
}

@test "handed folders: the first call starts a look on its own, and what the listed folders take is told" {
    after
    passed
    until_listed
    [ "$(jq '.folders | length' "${LIST}")" -eq 3 ]
    printf '%s\n' "${ACME_TEXT}" > "${BETA}/handout/a.md"
    after
    reported
    [[ "${output}" == *"handout/a.md"* ]]
}

@test "handed folders: only the listed folders are walked, however large the tree around them is" {
    look
    # a folder of the name that stands beside the list is not seen: nothing but the list was walked
    mkdir -p "${BETA}/deep/handout"
    printf '%s\n' "${ACME_TEXT}" > "${BETA}/deep/handout/b.md"
    after
    passed
}

@test "handed folders: a folder a later look finds has the files told that were put there since the look before" {
    look
    mkdir -p "${BETA}/deep/handout"
    printf '%s\n' "${ACME_TEXT}" > "${BETA}/deep/handout/b.md"
    after
    passed
    sleep 4
    look
    GUARD_CALL_SLACK_S=0 after 10
    reported
    [[ "${output}" == *"deep/handout/b.md"* ]]
    after
    passed
}

@test "handed folders: a new folder a call names is told at once, and stays on the list" {
    look
    local name
    for name in one two; do
        mkdir -p "${BETA}/${name}/handout"
        printf '%s\n' "${ACME_TEXT}" > "${BETA}/${name}/handout/c.md"
    done
    after_command "./build --out one/handout/c.md"
    reported
    [[ "${output}" == *"one/handout/c.md"* && "${output}" != *"two/handout"* ]]
    after_command "python3 -c \"open('${BETA}/two/handout/c.md', 'w')\""
    reported
    [[ "${output}" == *"two/handout/c.md"* ]]
    [ "$(jq '.folders | length' "${LIST}")" -eq 5 ]
}

@test "handed folders: a folder named by a value the call does not show has a look started" {
    look
    local before
    before="$(jq .began "${LIST}")"
    # shellcheck disable=SC2016  # the command's own variable
    after_command 'cp a.md "$D/handout/"'
    local n
    for n in $(seq 1 50); do [ "$(jq .began "${LIST}")" != "${before}" ] && break; sleep 0.1; done
    [ "$(jq .began "${LIST}")" != "${before}" ]
}

@test "handed folders: one look runs at a time, and a list made for other lines is not used" {
    mkdir -p "${AREA_GUARD_STATE}/handed"
    : > "${AREA_GUARD_STATE}/handed/folders.running"
    after
    sleep 1
    [ ! -f "${LIST}" ]
    look
    destinations 'file:~/org/*outbox/* @here copies'
    mkdir -p "${BETA}/outbox"
    look
    [ "$(jq -r '.folders | keys[]' "${LIST}")" = "${BETA}/outbox" ]
}

@test "handed folders: a walk that takes too long is cut off, and says so beside the result" {
    destinations 'file:~/out/* company'
    printf 'built by %s\n' "${SENTINEL}" > "${H}/out/report.md"
    GUARD_HANDED_WALK_S=0 after
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"was cut off"* && "${output}" == *"/out may not"* && "${output}" != *'"decision"'* ]]
}

@test "handed folders: a tree of folders with no file in it is cut off in time as well, and says so" {
    destinations 'file:~/out/* company copies'
    python3 -c 'import os, sys
for a in range(60):
    for b in range(50): os.makedirs(f"{sys.argv[1]}/d{a}/e{b}")' "${H}/out"
    GUARD_HANDED_WALK_S=0.01 after
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"was cut off"* && "${output}" == *"/out may not"* ]]
    # each of the two walks asks the time by itself
    run python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "${H}/out" <<'PY'
import sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import call_changes, handed
out, past = Path(sys.argv[2]), time.monotonic() - 1
print(call_changes.changed_files_within([(out, True)], 0.0, deadline=past)[1])
try:
    list(handed.moved_folder_files([out], time.time() + 60, past))
except TimeoutError:
    print("cut")
PY
    [ "${output}" = $'False\ncut' ]
}
