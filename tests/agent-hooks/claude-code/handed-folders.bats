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

@test "handed folders: what a look finds while a call is checked stays on the list, with the time to tell it from" {
    look
    mkdir -p "${BETA}/deep/handout" "${BETA}/one/handout"
    printf '%s\n' "${ACME_TEXT}" > "${BETA}/deep/handout/b.md"
    sleep 2
    # the call names a folder the list does not hold, so it writes the list; a look ends between its read and its write
    keep_start s1
    meanwhile handed handed_folders._named \
        "python3 '${GUARD_ROOT}/agent-hooks/claude-code/handed_folders.py'" "$(ran s1 1000 "ls ${BETA}/one/handout")"
    passed
    GUARD_CALL_SLACK_S=0 after 10
    reported
    [[ "${output}" == *"deep/handout/b.md"* ]]
    after
    passed
}

@test "handed folders: a folder a call names while a look runs stays on the list, and one that is gone does not" {
    local at="${H}/org"
    mkdir -p "${at}/before/handout"
    look
    rm -rf "${at}/before"
    ran s1 1000 "ls ${at}/late/handout" > "${BATS_TEST_TMPDIR}/late.json"
    ran s2 1000 "ls ${at}/brief/handout" > "${BATS_TEST_TMPDIR}/brief.json"
    keep_start s1
    keep_start s2
    # made after the look listed the top of the tree, so the look does not come to them
    meanwhile handed_folders os.scandir "
        mkdir -p '${at}/late/handout' '${at}/brief/handout'
        python3 '${AFTER}' < '${BATS_TEST_TMPDIR}/late.json'
        python3 '${AFTER}' < '${BATS_TEST_TMPDIR}/brief.json'
        rm -rf '${at}/brief'" ""
    passed
    [ "$(jq -r --arg at "${at}/" '.folders | keys[] | ltrimstr($at)' "${LIST}")" = \
        $'clients/acme/handout\nclients/beta/handout\nhandout\nlate/handout' ]
}

@test "handed folders: a folder a call names before the first look is done is walked after a call that does not name it" {
    # a look is marked as running, so none finishes
    mkdir -p "${AREA_GUARD_STATE}/handed" "${BETA}/new/handout"
    touch "${AREA_GUARD_STATE}/handed/folders.running"
    printf '%s\n' "${ACME_TEXT}" > "${BETA}/handout/old.md"
    after_command "ls new/handout"
    passed
    printf '%s\n' "${ACME_TEXT}" > "${BETA}/new/handout/a.md"
    after
    reported
    [[ "${output}" == *"new/handout/a.md"* ]]
    # no look has finished, so a call starts one; it keeps the folder, and tells nothing of what was there before it
    sleep 2
    rm "${AREA_GUARD_STATE}/handed/folders.running"
    after
    local n
    for n in $(seq 1 50); do [ "$(jq '.began > 0' "${LIST}")" = true ] && break; sleep 0.1; done
    [ "$(jq '.folders | length' "${LIST}")" -eq 4 ]
    GUARD_CALL_SLACK_S=0 after 10
    passed
}

@test "handed folders: a folder a call names goes beside the list a first look wrote while the call was checked" {
    mkdir -p "${AREA_GUARD_STATE}/handed" "${BETA}/.kept/handout"      # no look walks into a hidden folder
    touch "${AREA_GUARD_STATE}/handed/folders.running"
    keep_start s1
    # marked as running again after it, so that the call starts no second look, which would drop the hidden folder
    meanwhile handed handed_folders._named \
        "python3 '${GUARD_ROOT}/agent-hooks/claude-code/handed_folders.py'
         touch '${AREA_GUARD_STATE}/handed/folders.running'" "$(ran s1 1000 "ls ${BETA}/.kept/handout")"
    passed
    [ "$(jq '.began > 0' "${LIST}")" = true ]
    [ "$(jq '.folders | length' "${LIST}")" -eq 4 ]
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
    # as a loaded machine leaves it: a look of a second is rested from for 20, so the rest is set to none here
    jq '.took = 1' "${LIST}" > "${LIST}.new" && mv "${LIST}.new" "${LIST}"
    local before
    before="$(jq .began "${LIST}")"
    # shellcheck disable=SC2016  # the command's own variable
    GUARD_FOLDERS_RESTS=0 after_command 'cp a.md "$D/handout/"'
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

@test "handed folders: a line whose folder name ends in a wildcard has a folder a call names listed at once" {
    destinations 'file:~/org/*handout*/* @here copies' 'file:~/org/*渡す物*/* @here copies'
    look
    local name
    for name in handout-0112 渡す物_案; do
        mkdir -p "${BETA}/${name}"
        printf '%s\n' "${ACME_TEXT}" > "${BETA}/${name}/a.md"
        after_command "./build --out ${BETA}/${name}/a.md"
        reported
        [[ "${output}" == *"${name}/a.md"* ]]
    done
    [ "$(jq '.folders | length' "${LIST}")" -ge 5 ]
}

@test "handed folders: words that only look like such a folder start one look in a while, and none is forgotten" {
    look
    # the last look took 10 s, and began 60 s ago: the next one a call's words ask for is 200 s after it began
    aged() { jq --arg ago "$1" '.took = 10 | .began = (now - ($ago | tonumber))' "${LIST}" > "${LIST}.new" && mv "${LIST}.new" "${LIST}"; }
    aged 60
    local before
    before="$(jq .began "${LIST}")"
    after_command "grep -rn handout notes.md"
    after_command "echo handout"
    sleep 1
    [ "$(jq .began "${LIST}")" = "${before}" ]
    # what was asked for then is made once the rest is over, though this call names no such folder
    aged 201
    before="$(jq .began "${LIST}")"
    touch "${AREA_GUARD_STATE}/handed/folders.asked"
    after_command "true"
    local n
    for n in $(seq 1 50); do [ "$(jq .began "${LIST}")" != "${before}" ] && break; sleep 0.1; done
    [ "$(jq .began "${LIST}")" != "${before}" ]
}

@test "handed folders: what a walk cut off left is told after the next call, whichever folder it lies in" {
    destinations 'file:~/one/* company copies' 'file:~/two/* company copies'
    mkdir -p "${H}/one" "${H}/two"
    printf 'built by %s\n' "${SENTINEL}" > "${H}/one/a.md"
    printf 'built by %s\n' "${SENTINEL}" > "${H}/two/b.md"
    GUARD_HANDED_WALK_S=0 after
    [[ "${output}" == *"was cut off"* && "${output}" != *'"decision"'* ]]
    # a call that began after the files were written still has them told
    sleep 2
    GUARD_CALL_SLACK_S=0 after 10
    reported
    [[ "${output}" == *"one/a.md"* && "${output}" == *"two/b.md"* ]]
    after
    passed
}

@test "handed folders: a folder too large to be walked in time goes last the next time" {
    run python3 - "${GUARD_ROOT}/agent-hooks/claude-code" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from unwalked_folders import Left, in_order
folders = [Path(name) for name in ("/a", "/b", "/c", "/d")]
print(*in_order(folders, {Path("/a"): Left(1.0, True), Path("/c"): Left(1.0, False), Path("/d"): Left(1.0, False)}))
PY
    [ "${output}" = "/c /d /b /a" ]
}

@test "handed folders: many changed files in many listed folders are looked at in time" {
    # As a chmod of a tree leaves them: changed in the call, their content old. Each file is held to the folders it is
    # in, not to every folder listed (200 of them took 10 s).
    destinations 'file:~/org/*handout/* company'
    python3 - "${H}/org" <<'PY'
import os, sys
from pathlib import Path
for i in range(200):
    folder = Path(sys.argv[1], f"many{i}", "handout")
    folder.mkdir(parents=True)
    for j in range(12):
        (folder / f"{j}.md").touch()
        os.utime(folder / f"{j}.md", (1e9, 1e9))
PY
    look
    SECONDS=0
    after
    passed
    [ "${SECONDS}" -lt 5 ]
}

@test "handed folders: a folder left out before the first look was done is told after a call that does not name it" {
    # a look is marked as running, so none finishes: nothing but the call that names the folder knows of it
    mkdir -p "${AREA_GUARD_STATE}/handed" "${BETA}/new/handout"
    touch "${AREA_GUARD_STATE}/handed/folders.running"
    printf '%s\n' "${ACME_TEXT}" > "${BETA}/new/handout/a.md"
    GUARD_HANDED_WALK_S=0 after_command "./build --out new/handout/a.md"
    [[ "${output}" == *"was cut off"* && "${output}" != *'"decision"'* ]]
    sleep 2
    GUARD_CALL_SLACK_S=0 after 10
    reported
    [[ "${output}" == *"new/handout/a.md"* ]]
    after
    passed
    [ "$(cat "${AREA_GUARD_STATE}/handed/unwalked.json")" = "{}" ]
}

@test "handed folders: a folder left out that no line names any more is not looked at again" {
    mkdir -p "${AREA_GUARD_STATE}/handed" "${BETA}/new/handout"
    touch "${AREA_GUARD_STATE}/handed/folders.running"
    GUARD_HANDED_WALK_S=0 after_command "./build --out new/handout/a.md"
    destinations 'file:~/org/*elsewhere/* @here copies'
    GUARD_HANDED_WALK_S=0 after
    passed
    [ "$(cat "${AREA_GUARD_STATE}/handed/unwalked.json")" = "{}" ]
}

@test "handed folders: two checks that write what they left out at the same time both have it kept" {
    cat > "${BATS_TEST_TMPDIR}/writer.py" <<'PY'
import fcntl, os, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import kept_lists, unwalked_folders
role, meet = sys.argv[2], Path(sys.argv[3])

def wait_for(*names):
    until = time.monotonic() + 20
    while not any((meet / name).exists() for name in names):
        if time.monotonic() > until:
            sys.exit(f"{role}: none of {names} came")
        time.sleep(0.01)

if role == "a":
    replace = os.replace
    def held(*paths):       # a has made what it will write: b comes now, and finishes or is made to wait
        (meet / "a.inside").touch()
        wait_for("b.waits", "b.done")
        replace(*paths)
    os.replace = held
else:
    wait_for("a.inside")
    kept_lists.LOCK_WAIT_S = 30
    flock = fcntl.flock
    def seen(*args):
        try:
            flock(*args)
        except BlockingIOError:
            (meet / "b.waits").touch()
            raise
    fcntl.flock = seen
unwalked_folders.keep({}, {Path(f"/{role}"): unwalked_folders.Left(1.0, False)})
(meet / f"{role}.done").touch()
PY
    local code="${GUARD_ROOT}/agent-hooks/claude-code"
    python3 "${BATS_TEST_TMPDIR}/writer.py" "${code}" a "${BATS_TEST_TMPDIR}" 3>&- &
    local first=$!
    python3 "${BATS_TEST_TMPDIR}/writer.py" "${code}" b "${BATS_TEST_TMPDIR}"
    wait "${first}"
    [ "$(jq -c 'keys' "${AREA_GUARD_STATE}/handed/unwalked.json")" = '["/a","/b"]' ]
}

@test "handed folders: what another check wrote since the walk began is kept beside what this one left out" {
    run python3 - "${GUARD_ROOT}/agent-hooks/claude-code" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from unwalked_folders import Left, keep, load
read = {Path(name): Left(5.0, False) for name in ("/walked", "/redone", "/both")}
keep({}, read)
# another check, meanwhile: cut off in one of them, and leaves one more out
keep(read, {**read, Path("/redone"): Left(5.0, True), Path("/both"): Left(4.0, True), Path("/new"): Left(7.0, False)})
# this one walked two of them in full and was cut off before the third
keep(read, {Path("/both"): Left(5.0, False)})
for folder, left in sorted(load().items()):
    print(folder, left.since, left.begun)
PY
    [ "${output}" = $'/both 4.0 True\n/new 7.0 False\n/redone 5.0 True' ]
}

@test "handed folders: a lock another holds is waited for no longer than its bound" {
    run python3 - "${GUARD_ROOT}/agent-hooks/claude-code" <<'PY'
import fcntl, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import unwalked_folders
unwalked_folders.KEPT.parent.mkdir(parents=True)
with unwalked_folders.KEPT.with_name("unwalked.lock").open("a") as other:
    fcntl.flock(other, fcntl.LOCK_EX)
    started = time.monotonic()
    unwalked_folders.keep({}, {Path("/a"): unwalked_folders.Left(1.0, False)})
    print(time.monotonic() - started < 5, *unwalked_folders.load())
PY
    [ "${output}" = "True /a" ]
}

@test "handed folders: many folders a look found late do not slow the files changed elsewhere" {
    # Each changed file is asked whether it lies in such a folder by the folders it is in, not by each of them in turn.
    destinations 'file:~/org/*handout/* company'
    python3 - "${H}/org" <<'PY'
import os, sys
from pathlib import Path
for i in range(300):
    Path(sys.argv[1], f"late{i}", "handout").mkdir(parents=True)
full = Path(sys.argv[1], "full", "handout")
full.mkdir(parents=True)
for j in range(1500):
    (full / f"{j}.md").touch()
    os.utime(full / f"{j}.md", (1e9, 1e9))
PY
    look
    jq '.folders |= with_entries(if .key | contains("/late") then .value = now else . end)' "${LIST}" > "${LIST}.new"
    mv "${LIST}.new" "${LIST}"
    chmod 600 "${H}"/org/full/handout/*.md     # changed in the call, their content old
    SECONDS=0
    after
    passed
    [ "${SECONDS}" -lt 6 ]
}
