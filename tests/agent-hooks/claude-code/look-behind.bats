#!/usr/bin/env bats
# agent-hooks/claude-code/{handed,after_queue,after_worker,after_found,after_settle}.py — the looks after a call are
# made by a worker apart from the tab: the call returns without them, and what they find is told after a later call,
# as the conversation stops, before a call that takes something out, or to the tab's next conversation.

load ../../_internal/helpers
load ../../_internal/secret-keys
load _internal/verdicts
load _internal/hand-after
load _internal/look-behind

setup() {
    hand_setup
    unset GUARD_LOOK_IN_FRONT
    export GUARD_LOOK_IDLE_S=1 GUARD_LOOK_WAIT_S=12
    # a look a call makes itself has the time a loaded machine takes; the tests of that bound set it
    export GUARD_LOOK_BEFORE_S=60
    # the call waits for what runs in front of it, however loaded the machine; the tests of that bound set it
    export GUARD_FRONT_LIMIT_S=12
    HOLDERS=()
}

teardown() {
    [ "${#HOLDERS[@]}" -eq 0 ] || kill "${HOLDERS[@]}" 2> /dev/null || true
    record_test_duration
}

@test "look-behind: the call returns without its look, and the next call is told what it found, once" {
    hold s1
    worded toolu_1
    passed
    # the sheet is its owner's alone, and holds neither what the call printed nor its command
    sheet="$(sheets)"
    [ "$(python3 -c 'import os, sys; print(oct(os.stat(sys.argv[1]).st_mode & 0o777))' "${sheet}")" = 0o600 ]
    head -1 "${sheet}" | jq -e '(.event | has("tool_input") or has("tool_response")) | not'
    ! grep -q '"make"' "${sheet}"
    release
    looked
    next_call toolu_2
    reported
    told_of "${ORG}/team/a.txt" names:1
    looked
    next_call toolu_3
    passed
}

# kept_for_look — what the entry guard kept of the call about to run for the look after it. When the call started is
# kept for the settings watch too, which has its look after a command that only reads as well.
kept_for_look() {
    find "${AREA_GUARD_STATE}" -name '*toolu_about*' -not -path '*/settings-started/*'
}

@test "look-behind: a command that only reads is given no look, and the next that may write is told what was left meanwhile" {
    local command
    began
    expects toolu_1 "[[\"${ORG}/team\", true]]" "company"
    BACKGROUND=1 after toolu_1 Bash "${OUT}" "sh later.sh"
    looked
    printf 'signed %s\n' "${SENTINEL}" > "${ORG}/team/a.txt"
    for command in 'ls -la' 'cat a.txt | head -3; git status 2>/dev/null'; do
        about_to "${command}"
        passed
        [ -z "$(kept_for_look)" ] || { kept_for_look; false; }
        after toolu_2 Bash "${OUT}" "${command}"
        passed
        [ -z "$(sheets)" ] || { echo "a sheet for: ${command}"; false; }
    done
    # a word it does not know, a write and a run are looked at as before
    for command in 'ls > b.txt' 'cat a.txt | tee b.txt' 'python3 x.py'; do
        about_to "${command}"
        passed
        [ -n "$(kept_for_look)" ] || { echo "no record for: ${command}"; false; }
        find "${AREA_GUARD_STATE}" -name '*toolu_about*' -delete
    done
    after toolu_3
    looked
    next_call toolu_4
    reported
    told_of "${ORG}/team/a.txt" names:1
}

@test "look-behind: the sheet names the folders the command names, and nothing else of the command" {
    hold s1
    began
    printf 'signed %s\n' "${SENTINEL}" > "${ORG}/team/a.txt"
    expects toolu_1 "[[\"${ORG}\", true]]" "company"
    after toolu_1 Bash "${OUT}" "WORD=unspoken python3 x.py --out=${ORG}/team/a.txt ${ORG}/not-there/b.txt"
    passed
    sheet="$(sheets)"
    head -1 "${sheet}" | jq -e --arg f "${ORG}/team" '.hand.named == [$f]' || { cat "${sheet}"; false; }
    ! grep -q 'unspoken' "${sheet}"
    release
    looked
    next_call toolu_2
    reported
    told_of "${ORG}/team/a.txt" names:1
}

@test "look-behind: a conversation that ends with no other call is told as it stops, once, and not while it goes on" {
    worded toolu_1
    passed
    ACTIVE=true stops
    passed
    stops
    [ "${status}" -eq 0 ]
    jq -e '.decision == "block"' <<< "${output}"
    told_of "${ORG}/team/a.txt" names
    stops
    passed
}

@test "look-behind: after the conversation was replaced, the next one of the tab is told, and no other tab" {
    export PWA_SID=ses_aaaaaaaaaaaa
    worded toolu_1
    looked
    SESSION=s9 PWA_SID=ses_bbbbbbbbbbbb next_call toolu_2
    passed
    SESSION=s2 next_call toolu_3
    reported
    [[ "${output}" == *"an earlier conversation of this tab"* ]]
    told_of "${ORG}/team/a.txt" names
}

@test "look-behind: what nobody was told in time goes to a conversation of the same work folder, with the tab named" {
    export PWA_SID=ses_aaaaaaaaaaaa GUARD_WORK_FOLDER="${ORG}/team"
    worded toolu_1
    looked
    export PWA_SID=ses_bbbbbbbbbbbb
    SESSION=s2 next_call toolu_2
    passed
    GUARD_WORK_FOLDER="${OUT}" GUARD_LOOK_HANDOVER_S=0 SESSION=s3 next_call toolu_3
    [[ "${output}" != *"a.txt"* ]]
    GUARD_LOOK_HANDOVER_S=0 SESSION=s4 next_call toolu_4
    reported
    [[ "${output}" == *"tab ses_aaaaaaaaaaaa, which was not told"* ]]
}

@test "look-behind: a file another tab wrote after a call ended is told to its writer alone, once" {
    printf '%s\n' 'file:~/out/* company' >> "${GUARD_CONFIG_DIR}/destinations.txt"
    hold s1
    hold s2
    # s2's call ends, and its look waits
    began
    SESSION=s2 after toolu_b
    sleep 0.3
    began
    printf 'built by %s\n' "${SENTINEL}" > "${OUT}/report.md"
    after toolu_a
    release
    looked
    SESSION=s2 next_call toolu_b2
    passed
    looked
    next_call toolu_a2
    reported
    [[ "${output}" == *"file:~/out/report.md"* ]]
}

@test "look-behind: a send waits for the look, makes it where no worker does, and is stopped once to be told" {
    hold s1
    worded toolu_1
    GUARD_LOOK_WAIT_S=0.3 about_to "tabs send AP 'hello'"
    denied "looked at before this call takes anything out"
    [[ "${output}" == *"a.txt"* ]]
    about_to "tabs send AP 'hello'"
    [[ "${output}" != *"looked at before this call"* ]]
}

@test "look-behind: a commit does not run before what an earlier call left outside is listed" {
    read_in "${ACME}/received/notes.md"
    hold s1
    began
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/a.md"
    expects toolu_1 "[[\"${PUBLIC}/a.md\", false]]" "acme company"
    after toolu_1
    unlisted "${PUBLIC}/a.md"
    GUARD_LOOK_WAIT_S=0.3 about_to "git add a.md && git commit -m a" "${PUBLIC}"
    denied "looked at before this call takes anything out"
    listed "${PUBLIC}/a.md"
}

# hooked — git runs the guard's hooks, as on a machine it is installed on.
hooked() {
    git config --global core.hooksPath "${GUARD_ROOT}/git-hooks"
    git config --global user.name fixture
    git config --global user.email fixture@example.invalid
}
# committed <file> — whether a commit of the public repository holds the file.
committed() { git -C "${PUBLIC}" log --oneline -- "$1" 2> /dev/null | grep -q .; }
# left_text <file> — a call of a session that read a boundary leaves a text in the public repository.
left_text() {
    began
    mkdir -p "$(dirname "${PUBLIC}/$1")"
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/$1"
    expects toolu_1 "[[\"${PUBLIC}/$1\", false]]" "acme company"
    after toolu_1
}

@test "look-behind: a commit the entry guard does not see, made by a program, waits for the look in its hook" {
    hooked
    read_in "${ACME}/received/notes.md"
    hold s1
    left_text a.md
    printf 'all:\n\tgit add a.md\n\tgit commit -qm x\npart:\n\tgit commit -qm x a.md\n' > "${PUBLIC}/Makefile"
    GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 run make -C "${PUBLIC}"
    [ "${status}" -ne 0 ]
    [[ "${output}" == *"still being looked at"* ]]
    ! committed a.md
    # a commit of a path by its name goes through an index of its own
    GUARD_LOOK_WAIT_S=0.3 run make -C "${PUBLIC}" part
    [ "${status}" -ne 0 ]
    [[ "${output}" == *"was left outside the folder it belongs to"* ]]
    ! committed a.md
}

@test "look-behind: ... for a folder moved in whole too, and not for a file that was there before the call" {
    hooked
    read_in "${ACME}/received/notes.md"
    mkdir "${OUT}/moved"
    printf '%s\n' "${PARAPHRASE}" > "${OUT}/moved/b.md"
    printf 'old\n' > "${PUBLIC}/old.md"
    sleep 1.2
    hold s1
    began
    mv "${OUT}/moved" "${PUBLIC}/moved"
    after toolu_1 Bash "${PUBLIC}"
    git -C "${PUBLIC}" add moved/b.md
    GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 run git -C "${PUBLIC}" commit -qm moved
    [ "${status}" -ne 0 ]
    [[ "${output}" == *"still being looked at"* ]]
    git -C "${PUBLIC}" reset -q
    git -C "${PUBLIC}" add old.md
    GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 run git -C "${PUBLIC}" commit -qm old
    echo "${output}"
    [ "${status}" -eq 0 ]
    committed old.md
}

@test "look-behind: a commit is held by git's hook alone, and only for the files it holds" {
    hooked
    read_in "${ACME}/received/notes.md"
    printf 'note\n' > "${PUBLIC}/other.md"
    sleep 1.1    # changed before the call whose look waits, so no look of it can list it
    hold s1
    left_text a.md
    # a tab that read no boundary: the entry guard refuses such a commit to the one that did
    SESSION=s2 GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 about_to "git commit -qm a" "${PUBLIC}"
    passed
    git -C "${PUBLIC}" add other.md
    GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 run git -C "${PUBLIC}" commit -qm other
    [ "${status}" -eq 0 ]
    # the command the entry guard let by: git's hook holds what it would commit
    git -C "${PUBLIC}" add a.md
    GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 run git -C "${PUBLIC}" commit -qm a
    [ "${status}" -ne 0 ]
    [[ "${output}" == *"still being looked at"* ]]
    ! committed a.md
    # once looked at it is listed and no commit takes it, so nothing is there for a push to send
    GUARD_LOOK_WAIT_S=0.3 run git -C "${PUBLIC}" commit -qm a
    [ "${status}" -ne 0 ]
    [[ "${output}" == *"was left outside the folder it belongs to"* ]]
    listed "${PUBLIC}/a.md"
    ! committed a.md
}

@test "look-behind: a command that commits and pushes waits as a send does" {
    read_in "${ACME}/received/notes.md"
    hold s1
    left_text a.md
    GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 about_to "git add a.md && git commit -m a && git push" "${PUBLIC}"
    denied "still being looked at"
}

# refusal_kept <jq condition> — the one line kept of the refusal holds.
refusal_kept() {
    local lines
    lines="$(cat "${AREA_GUARD_STATE}"/behind/refused/*.log)" || return 1
    [ "$(wc -l <<< "${lines}")" -eq 1 ] && jq -e --arg public "${PUBLIC}" "$1" <<< "${lines}" > /dev/null && return 0
    echo "kept: ${lines}"
    return 1
}
# held_back <command> — the command is refused for a look still to be made, and its refusal names no file.
held_back() {
    GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 about_to "$1" "${PUBLIC}"
    denied "still being looked at" && [[ "${output}" != *a.md* ]]
}

@test "look-behind: a refusal for a look still to be made keeps whose sheet it waited for" {
    read_in "${ACME}/received/notes.md"
    hold s1
    left_text a.md
    held_back "git push"
    refusal_kept '.session == "s1" and (.at | test("^20[0-9-]+T")) and (.sheets | length) == 1 and
        (.sheets[0] | .call == "toolu_1" and .by == "s1" and .own and .files == 0 and .folder == $public
                      and .age_s >= 0)'
}

@test "look-behind: ... of another session too, with what its earlier looks left" {
    read_in "${ACME}/received/notes.md" s2
    hold s2
    SESSION=s2 left_text a.md
    python3 -c 'import sys
sys.path.insert(0, sys.argv[1])
import pathlib
import area_marks
area_marks.keep_unlooked("s2", "*hand", [(pathlib.Path(sys.argv[2], name), 1) for name in ("one.txt", "two.txt")])' \
        "${AFTER%/*}" "${OUT}"
    held_back "git push"
    refusal_kept '.session == "s1" and (.sheets[0] | .by == "s2" and (.own | not) and .files == 2
                                                   and (.folder | endswith("/out")))'
}

# checked_in_front — the check in front of an earlier call of the session goes on until `release`.
checked_in_front() {
    python3 -c 'import sys, time
sys.path.insert(0, sys.argv[1])
import after_queue
after_queue.front_mark("s1", {"tool_use_id": "toolu_front", "cwd": sys.argv[2]}, after_queue.environment())
open(sys.argv[3], "w").close()
time.sleep(60)' "${AFTER%/*}" "${PUBLIC}" "${BATS_TEST_TMPDIR}/held.front" > /dev/null 2>&1 3>&- &
    HOLDERS+=($!)
    until [ -e "${BATS_TEST_TMPDIR}/held.front" ]; do sleep 0.05; done
}

@test "look-behind: ... and the check in front of an earlier call that is still under way" {
    checked_in_front
    held_back "git status && touch x"
    refusal_kept '.sheets[0] | .call == "toolu_front" and .own and .folder == $public'
}

@test "look-behind: ... and what was kept of refusals long ago goes" {
    mkdir -p "${AREA_GUARD_STATE}/behind/refused"
    printf '{}\n' > "${AREA_GUARD_STATE}/behind/refused/2000-01-01.log"
    touch -t 200001010000 "${AREA_GUARD_STATE}/behind/refused/2000-01-01.log"
    read_in "${ACME}/received/notes.md"
    hold s1
    left_text a.md
    held_back "git push"
    [ ! -e "${AREA_GUARD_STATE}/behind/refused/2000-01-01.log" ]
}

@test "look-behind: what a commit was not stopped for is told after it" {
    read_in "${ACME}/received/notes.md"
    hold s1
    worded toolu_1
    GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 about_to "git commit -qm x" "${OUT}"
    passed
    release
    looked
    next_call toolu_2
    reported
    [[ "${output}" == *"a.txt"* ]]
}

@test "look-behind: a commit waits before the call for no look that cannot list what it names" {
    read_in "${ACME}/received/notes.md"
    printf 'note\n' > "${PUBLIC}/other.md"
    sleep 1.1    # changed before the call whose look waits, so no look of it can list it
    hold s1
    left_text a.md
    local command
    for command in "git commit -qm x" "git add other.md && git commit -qm x"; do
        GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 about_to "${command}" "${PUBLIC}"
        [[ "${output}" != *"still being looked at"* ]] || { echo "held: ${command}"; return 1; }
    done
    for command in "git add a.md && git commit -qm x" "git commit -qm x && git push" \
        "git commit -qm x; tabs send AP a.md"; do
        GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 about_to "${command}" "${PUBLIC}"
        denied "still being looked at" || { echo "went: ${command} -> ${output}"; return 1; }
    done
}

@test "look-behind: a commit or a send that carries no file of twenty waiting looks waits for none of them" {
    printf 'a note\n' > "${PUBLIC}/clean.md"
    sleep 1.1
    hold s1
    local number command written first
    began
    printf 'text\n' > "${OUT}/u.md"
    expects toolu_1 "[[\"${OUT}/u.md\", false]]" ""
    after toolu_1
    first="$(sheets)"
    # nineteen more of the same sheet: making each by its own call takes longer than a test is given
    for number in $(seq 19); do cp -p "${first}" "${first}-${number}"; done
    written="$(printf "cat > r.md <<'END'\nall done for \$HOME\nEND\ntabs report done r.md")"
    local waiting
    waiting="$(sheets | wc -l)"
    [ "${waiting}" -ge 19 ]
    for command in "git commit -qm x" "tabs deck log 5 --what 'all done'" "tabs deck done 5" \
        "tabs deck set 5 --conclusion @clean.md" "tabs send AP clean.md" "tabs new child clean.md" \
        "cd ${PUBLIC} && tabs report done clean.md 2>&1 | tail -1" "${written}"; do
        GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 about_to "${command}" "${PUBLIC}"
        [[ "${output}" != *"still being looked at"* ]] || { echo "held: ${command}"; return 1; }
    done
    # none of them was made here: what the calls passed by still waits
    [ "$(sheets | wc -l)" -ge "${waiting}" ]
}

# asks_about <tool> <input as JSON> — the entry guard is asked about a call of another tool than Bash.
asks_about() {
    run hook_entry "${HOOK}" <<< "$(jq -n --arg t "$1" --argjson i "$2" --arg c "${PUBLIC}" \
        '{session_id: "s1", tool_name: $t, tool_input: $i, cwd: $c, hook_event_name: "PreToolUse",
          tool_use_id: "toolu_about"}')"
}

@test "look-behind: a search or a fetch on the web waits for no look, of its session or of another" {
    local lookup lookups=('WebSearch {"query": "a desk clock"}'
        'WebFetch {"url": "https://example.com/clock", "prompt": "the size"}')
    read_in "${ACME}/received/notes.md" s2
    hold s1
    hold s2
    left_text a.md
    SESSION=s2 left_text b.md
    for lookup in "${lookups[@]}"; do
        GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 asks_about "${lookup%% *}" "${lookup#* }"
        [[ "${output}" != *"still being looked at"* ]] || { echo "held: ${lookup}"; return 1; }
    done
    # a send of another tool to people still waits, as its words may be what a look is about to tell of
    GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 asks_about Artifact '{"file_path": "a.md"}'
    denied "still being looked at"
}

@test "look-behind: ... and is held by the check in front of an earlier call, and stopped once for what a look found" {
    hold s1
    worded toolu_1
    passed
    release
    looked
    asks_about WebSearch '{"query": "a desk clock"}'
    denied "there is something to act on"
    asks_about WebSearch '{"query": "a desk clock"}'
    [[ "${output}" != *"something to act on"* ]]
    checked_in_front
    GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 asks_about WebSearch '{"query": "a desk clock"}'
    denied "still being looked at"
}

@test "look-behind: ... and a send waits where it carries a file a look may list, or its words may not tell which" {
    read_in "${ACME}/received/notes.md"
    printf 'note\n' > "${PUBLIC}/other.md"
    printf 'note\n' > "${PUBLIC}/r.md"
    mkdir "${PUBLIC}/sub"
    sleep 1.1
    hold s1
    left_text a.md
    left_text "my notes.md"
    local command
    for command in "tabs send AP a.md" "tabs report done a.md" "tabs new child a.md" \
        "tabs deck set 5 --conclusion @a.md" "tabs deck log 5 --what '@my notes.md'" \
        'tabs deck log 5 --what "$(cat a.md)"'; do
        GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 about_to "${command}" "${PUBLIC}"
        denied "still being looked at" || { echo "went: ${command} -> ${output}"; return 1; }
    done
}

@test "look-behind: ... and where the shell fills a name in, or what is named is not the file sent" {
    read_in "${ACME}/received/notes.md"
    printf 'note\n' > "${PUBLIC}/other.md"
    mkdir "${PUBLIC}/sub"
    sleep 1.1
    hold s1
    left_text a.md
    local command
    for command in 'tabs send AP "$F"' 'D=.; tabs send AP $D/a.md' \
        "tabs send AP *.md" "tabs send AP {a,other}.md" "tabs send AP ~+/a.md" "tabs send AP 'hello'" \
        "tabs report done absent.md" "tabs send AP sub" "grep -r note . | tabs deck log 5 --what -" \
        "tabs ask AP other.md" "tabs deck done 5 && git push"; do
        GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 about_to "${command}" "${PUBLIC}"
        denied "still being looked at" || { echo "went: ${command} -> ${output}"; return 1; }
    done
}

@test "look-behind: ... and where a command of the line may write what no word names, or a file has another spelling" {
    read_in "${ACME}/received/notes.md"
    printf 'note\n' > "${PUBLIC}/r.md"
    sleep 1.1
    hold s1
    left_text a.md
    local command
    for command in "python3 make.py; tabs send AP r.md" "make r.md && tabs report done r.md" \
        "bash -c 'tabs send AP \$F'" "git diff > r.md && tabs send AP r.md" \
        "git diff | tabs deck log 5 --what @/dev/stdin" "tabs --agent-dir . send AP a.md" "tabs send AP A.md"; do
        GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 about_to "${command}" "${PUBLIC}"
        denied "still being looked at" || { echo "went: ${command} -> ${output}"; return 1; }
    done
}

@test "look-behind: ... and where a command that reads by its name is told to write or to run something" {
    read_in "${ACME}/received/notes.md"
    printf 'note\n' > "${PUBLIC}/r.md"
    printf 'note\n' > "${PUBLIC}/other.md"
    printf '#!/bin/sh\ncp a.md r.md\n' > "${PUBLIC}/make.sh"
    sleep 1.1
    hold s1
    left_text a.md
    local command
    for command in "git diff --output=r.md; tabs send AP r.md" "git diff --output r.md && tabs report done r.md" \
        "git log -p --output=r.md; tabs send AP r.md" "git show --output=r.md; tabs send AP r.md" \
        "git diff --ext-diff; tabs send AP r.md" "rg --pre ./make.sh x other.md; tabs send AP r.md" \
        "rg --pre=./make.sh x other.md && tabs deck done 5 --evidence @r.md"; do
        GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 about_to "${command}" "${PUBLIC}"
        denied "still being looked at" || { echo "went: ${command} -> ${output}"; return 1; }
    done
}

@test "look-behind: a command that hands a file to another tab or to a task waits for the look, one that lists tasks does not" {
    read_in "${ACME}/received/notes.md"
    hold s1
    left_text a.md
    local command
    for command in "tabs deck log 12 --what @a.md" "tabs deck add task t --description @a.md" "tabs new child a.md"; do
        GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 about_to "${command}" "${PUBLIC}"
        denied "still being looked at" || { echo "went: ${command}"; return 1; }
    done
    GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 about_to "tabs deck mine" "${PUBLIC}"
    passed
}

@test "look-behind: a read of a file another tab's look may list waits for that look" {
    read_in "${ACME}/received/notes.md"
    hold s1
    began
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/a.md"
    expects toolu_1 "[[\"${PUBLIC}/a.md\", false]]" "acme company"
    after toolu_1
    SESSION=s2 GUARD_LOOK_WAIT_S=0.3 about_to "cat ${PUBLIC}/a.md" "${OUT}"
    denied "put there by a tab that read another boundary"
}

@test "look-behind: a file taken away before the look is neither told nor listed" {
    read_in "${ACME}/received/notes.md"
    hold s1
    began
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/a.md"
    after toolu_1 Bash "${PUBLIC}"
    rm "${PUBLIC}/a.md"
    release
    looked
    next_call toolu_2
    passed
}

# The look is held until the other removals are done, one of them in the folder of the call's own: what the call
# took away is what was gone as it returned, a plain file and a clean file of a repository alike.
@test "look-behind: a file the call removed is told by a later look, one removed after the call is not" {
    export GUARD_HAND_NAMED_LIMIT_S=10
    printf 'b\n' > "${BOLT}/n.md"
    printf 'keep\n' > "${ACME}/g.txt"
    printf 'keep\n' > "${ACME}/h.txt"
    git init -q "${ACME}/repo"
    mkdir -p "${ACME}/repo/one"
    printf 'keep\n' > "${ACME}/repo/one/kept.txt"
    printf 'keep\n' > "${ACME}/repo/one/later.txt"
    git -C "${ACME}/repo" add .
    git -C "${ACME}/repo" -c user.name=t -c user.email=t@example.invalid -c core.hooksPath=/dev/null commit -qm one
    read_in "${BOLT}/n.md"
    # no folder above the repository is spelled for a walk: the clean file is in no list made before the call
    # what `command` runs is not read before the call; a plain `echo` is, and the removal is refused there
    command="G=\$(command echo ${ACME}/g.txt); P=\$(command echo ${ACME}/repo/one/kept.txt); rm \"\$G\" \"\$P\""
    hold s1
    began
    about_to "${command}"
    passed
    (cd "${OUT}" && bash -c "${command}" < /dev/null)
    after toolu_about Bash "${OUT}" "${command}"
    passed
    sleep 0.5
    rm "${ACME}/h.txt" "${ACME}/repo/one/later.txt"
    release
    looked
    next_call toolu_2
    reported
    [[ "${output}" == *"[removed] ${ACME}/g.txt"* ]]
    [[ "${output}" == *"[removed] ${ACME}/repo/one/kept.txt"* ]]
    [[ "${output}" != *"${ACME}/h.txt"* ]]
    [[ "${output}" != *"later.txt"* ]]
}

@test "look-behind: twenty calls in a row are all looked at, by two workers at most, and no sheet stays" {
    hold s1
    worded toolu_1
    # the other nineteen calls, each the same short event
    for n in $(seq 2 20); do
        # without its start kept, a call is taken back far enough to hold the settings the setup just wrote
        keep_start s1 "toolu_${n}"
        run python3 "${AFTER}" <<< "{\"session_id\": \"s1\", \"tool_name\": \"Bash\", \"tool_input\": {\"command\": \"true\"}, \"tool_use_id\": \"toolu_${n}\", \"cwd\": \"${OUT}\", \"hook_event_name\": \"PostToolUse\", \"duration_ms\": 1}"
        passed
    done
    [ "$(sheets | wc -l)" -eq 20 ]
    python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import after_queue
assert len(after_queue.kinds_running()) <= after_queue.WORKERS == 2
held = [after_queue.slot(1) for _ in range(3)]
assert held[2] is None' "${GUARD_ROOT}/agent-hooks/claude-code"
    release
    looked
    next_call toolu_next
    reported
    told_of "${ORG}/team/a.txt" names
}

# die_looking — a process takes the oldest waiting sheet and is killed while it holds it.
die_looking() {
    python3 -c 'import os, signal, sys; sys.path.insert(0, sys.argv[1]); import after_queue
assert after_queue.claim(after_queue.names(after_queue.JOBS)[0]) is not None
os.kill(os.getpid(), signal.SIGKILL)' "${GUARD_ROOT}/agent-hooks/claude-code" || true
}

@test "look-behind: a sheet whose looker was killed is looked at again after the next call" {
    no_worker
    worded toolu_1
    die_looking
    [ -n "$(find "${AREA_GUARD_STATE}/behind/taken" -type f)" ]
    release
    next_call toolu_2
    # a quick worker may have looked at it again before that call answered
    local told="${output}"
    looked
    next_call toolu_3
    [[ "${told}${output}" == *"[names] ${ORG}/team/a.txt"* ]] || { echo "${told} ${output}"; return 1; }
}

@test "look-behind: a call reads of a sheet all but the files that were there, and no sheet written again loses them" {
    printf 'old\n' > "${ORG}/team/old.txt"
    hold s1
    began
    printf 'signed %s\n' "${SENTINEL}" > "${ORG}/team/a.txt"
    expects toolu_1 "[[\"${ORG}/team\", true]]" "company"
    after toolu_1
    passed
    run python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import after_queue as q
[(name, head)] = q.waiting_sheets()
assert "there" not in head["hand"] and head["hand"]["places"], head
kept = q.read(q.JOBS / name)
assert any(path.endswith("/team/old.txt") for path in kept["hand"]["there"]), kept
assert {**kept["hand"], "there": None} == {**head["hand"], "there": None}
assert q.claim(name) is not None
q.put_again(name, kept)
assert q.read(q.JOBS / name) == kept' "${GUARD_ROOT}/agent-hooks/claude-code"
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
    die_looking
    run python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import after_queue as q
assert q.abandoned() == []
[name] = q.names(q.JOBS)
assert q.read(q.JOBS / name)["hand"]["there"]' "${GUARD_ROOT}/agent-hooks/claude-code"
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
    # the look a send makes itself has them too
    GUARD_LOOK_WAIT_S=0.3 about_to "tabs send AP 'hello'"
    denied "looked at before this call takes anything out"
    [[ "${output}" == *"a.txt"* ]]
}

@test "look-behind: a sheet put back while the folders of the sheets are read is still seen to wait" {
    hold s1
    worded toolu_1
    run python3 -c 'import pathlib, sys; sys.path.insert(0, sys.argv[1]); import after_queue as q
[name] = q.names(q.JOBS)
sheet = q.read(q.JOBS / name)
assert q.claim(name) is not None
listed = q.names
def put_back_after_the_first_listing(folder):
    found = listed(folder)
    if folder == q.JOBS and (q.TAKEN / name).exists():
        q.put_again(name, sheet)
    return found
q.names = put_back_after_the_first_listing
assert name in [each for each, _ in q.waiting_sheets()], "waiting_sheets lost it"
q.names = listed
assert q.claim(name) is not None
asked = pathlib.Path.exists
def put_back_after_the_first_question(path):
    found = asked(path)
    if path == q.JOBS / name and not found:
        pathlib.Path.exists = asked
        q.put_again(name, sheet)
    return found
pathlib.Path.exists = put_back_after_the_first_question
assert q.is_waiting(name), "is_waiting lost it"' "${GUARD_ROOT}/agent-hooks/claude-code"
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
}

@test "look-behind: a sheet two lookers died with is told to its session as not looked at" {
    hold s1
    worded toolu_1
    die_looking
    next_call toolu_2
    die_looking
    next_call toolu_3
    reported
    [[ "${output}" == *"toolu_1"*"could not be looked at"* ]]
}

@test "look-behind: where no sheet can be kept, the call makes its look itself" {
    mkdir -p "${AREA_GUARD_STATE}/behind/jobs"
    chmod 500 "${AREA_GUARD_STATE}/behind/jobs"
    worded toolu_1
    chmod 700 "${AREA_GUARD_STATE}/behind/jobs"
    # on a loaded machine the look may outlast the call's bound, and is then told after the next call
    [ -n "${output}" ] || { sleep 3; next_call toolu_2; }
    reported
    told_of "${ORG}/team/a.txt" names
}

@test "look-behind: a worker that cannot fork makes the look itself" {
    run python3 -c 'import os, sys; sys.path.insert(0, sys.argv[1]); import after_worker
def refuse(): raise OSError("no more processes")
os.fork = refuse
import handed
handed.look = lambda sheet, **how: (["found"], [], 0)
assert after_worker.look_apart({"session": "s1", "env": {}}, wide=False) == after_worker.DONE
import after_found
with after_found.telling("s1") as (refused, notes):
    print(refused)' "${GUARD_ROOT}/agent-hooks/claude-code"
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
    [ "${output}" = "['found']" ]
}

@test "look-behind: what a command left running wrote later is told, and after a failed call too" {
    began
    BACKGROUND=1 after toolu_1 Bash "${ORG}/team" "make &"
    looked
    began
    printf 'signed %s\n' "${SENTINEL}" > "${ORG}/team/late.txt"
    sleep 0.3
    EXTRA_MS=2000 after toolu_2
    looked
    run python3 "${AFTER}" <<< "$(jq -n --arg c "${OUT}" '{session_id: "s1", tool_name: "Bash",
        tool_input: {command: "false"}, tool_use_id: "toolu_3", cwd: $c, hook_event_name: "PostToolUseFailure",
        duration_ms: 1}')"
    reported
    told_of "${ORG}/team/late.txt" names
}

# blocked <path> — a pipe nobody writes to stands where a stage of the check in front of a call reads, so that the
# stage does not come back.
blocked() {
    mkdir -p "$(dirname "$1")"
    mkfifo "$1"
}
# within <seconds> <command...> — the command, and whether it was back in that long.
within() {
    local limit="$1" began
    shift
    began="$(python3 -c 'import time; print(time.time())')"
    "$@"
    python3 -c 'import sys, time; sys.exit(time.time() - float(sys.argv[1]) > float(sys.argv[2]))' "${began}" "${limit}" \
        || { echo "took longer than ${limit} s: ${output}"; return 1; }
}

@test "look-behind: a stage of the check in front of a call that never comes back does not hold the call" {
    export GUARD_FRONT_LIMIT_S=1 GUARD_FRONT_HARD_S=3
    local told=""
    for stage in gated/s1_toolu_1 area-writes/expected/s1_toolu_2; do
        blocked "${AREA_GUARD_STATE}/${stage}"
        began
        within 6 after "${stage##*s1_}"
        [ "${status}" -eq 0 ]
        # on a loaded machine the call may carry what the stage before it was told of meanwhile
        told+="${output}"
    done
    sleep 4
    rm -f "${AREA_GUARD_STATE}/gated/s1_toolu_1" "${AREA_GUARD_STATE}/area-writes/expected/s1_toolu_2"
    next_call toolu_3
    told+="${output}"
    [[ "${told}" == *"ran past 3 s"* ]] || { echo "${told}"; return 1; }
}

@test "look-behind: handing over what was found does not hold the call either" {
    export GUARD_FRONT_LIMIT_S=1
    blocked "${AREA_GUARD_STATE}/behind/found/00000000000000000000-1"
    began
    within 6 after toolu_1
    passed
}

@test "look-behind: where no sheet can be kept and the check does not come back, the call is told so in time" {
    export GUARD_FRONT_LIMIT_S=1
    mkdir -p "${AREA_GUARD_STATE}/behind/taken"
    chmod 500 "${AREA_GUARD_STATE}/behind/taken"
    blocked "${AREA_GUARD_STATE}/gated/s1_toolu_1"
    began
    within 6 after toolu_1
    chmod 700 "${AREA_GUARD_STATE}/behind/taken"
    reported
    [[ "${output}" == *"ran past 1 s and no sheet could be kept"* ]]
}

@test "look-behind: a look that runs out of its time puts its files off, twice is told, and a later call looks" {
    GUARD_LOOK_LIMIT_S=0 worded toolu_1
    passed
    looked
    next_call toolu_2
    reported
    [[ "${output}" == *"were not all looked at"* ]]
    looked
    next_call toolu_3
    reported
    told_of "${ORG}/team/a.txt" names
}

# called <session> <kind> — a call of the session with a variable of the guard's own, so of a kind of worker of its own.
called() {
    GUARD_KIND="$2" python3 "${AFTER}" > /dev/null <<< "{\"session_id\": \"$1\", \"tool_name\": \"Bash\", \"tool_input\": {\"command\": \"true\"}, \"tool_use_id\": \"toolu_$1\", \"cwd\": \"${OUT}\", \"hook_event_name\": \"PostToolUse\", \"duration_ms\": 1}"
}

@test "look-behind: sheets of three kinds, more added all the while, are each looked at, by two workers" {
    # the sheet of the third kind is put first; the other two kinds then keep both workers fed
    hold c1
    called c1 c
    called a1 a
    called b1 b
    release
    for n in 2 3 4; do
        called "a${n}" a
        called "b${n}" b
    done
    [ -z "$(grep -l '"session": "c1"' $(sheets) /dev/null 2> /dev/null)" ] || looked
    looked
}

# searched <call id> — a search narrowed to leave a channel of the client out whose result cannot be checked, so the
# check in front of the call marks the session; the note it reads arrives only after a while.
searched() {
    local note="${AREA_GUARD_STATE}/narrowed/s1_$1"
    mkdir -p "$(dirname "${note}")"
    mkfifo "${note}"
    (sleep 3 && printf '{"C0123456789": ["acme"]}' > "${note}") > /dev/null 2>&1 3>&- &
    HOLDERS+=($!)
    began
    GUARD_FRONT_LIMIT_S=0.5 run python3 "${AFTER}" <<< "$(jq -n --arg id "$1" --arg c "${OUT}" \
        '{session_id: "s1", tool_name: "mcp__chat__search", tool_input: {query: "x"}, tool_use_id: $id, cwd: $c,
          hook_event_name: "PostToolUseFailure", duration_ms: 1}')"
    [ "${status}" -eq 0 ]
}

@test "look-behind: a write right after a search whose check has not ended is judged with the mark it leaves" {
    searched toolu_1
    run hook_entry "${HOOK}" <<< "$(jq -n --arg f "${BOLT}/a.md" --arg c "${OUT}" \
        '{session_id: "s1", tool_name: "Write", tool_input: {file_path: $f, content: "x"}, cwd: $c,
          hook_event_name: "PreToolUse", tool_use_id: "toolu_2"}')"
    denied
    [[ "${output}" != *"still being looked at"* ]]
}

@test "look-behind: a push right after such a search is judged with the mark it leaves" {
    # a push is judged at all only where the machine's git runs the guard's hooks
    git config --global core.hooksPath "${GUARD_ROOT}/git-hooks"
    searched toolu_1
    # stopped once to be told what the search left, then judged with the mark as any push
    about_to "git push origin main" "${PUBLIC}"
    denied "now marked with acme"
    about_to "git push origin main" "${PUBLIC}"
    denied "read inside" || { echo "second: ${output}"; return 1; }
}

@test "look-behind: another tab's look holds a read of a file changed since its call, not of an older one or a folder" {
    printf 'old\n' > "${PUBLIC}/old.md"
    sleep 1
    read_in "${ACME}/received/notes.md"
    hold s1
    began
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/a.md"
    after toolu_1 Bash "${PUBLIC}"
    SESSION=s2 GUARD_LOOK_WAIT_S=10 GUARD_LOOK_BEFORE_S=0.5 about_to "cat ${PUBLIC}/old.md" "${OUT}"
    passed
    SESSION=s2 about_to "grep -r meet ${PUBLIC}" "${OUT}"
    passed
    SESSION=s2 GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0.01 about_to "cat ${PUBLIC}/a.md" "${OUT}"
    denied "still being looked at"
}

# waits <session> <folder> <count> [first] — <count> calls of the session standing in <folder>, each leaving a file of its
# own with a key, or only the first WRITES of them, kept as sheets that wait.
waits() {
    python3 -c 'import os, sys, time
sys.path.insert(0, sys.argv[1])
import after_queue, handed
session, folder, key = sys.argv[2], sys.argv[3], sys.argv[6]
os.makedirs(folder, exist_ok=True)
os.chdir(folder)
for number in range(int(sys.argv[5]), int(sys.argv[5]) + int(sys.argv[4])):
    began = time.time()
    writes = number - int(sys.argv[5]) < int(os.environ.get("WRITES", sys.argv[4]))
    # the start of a call is counted back from when its sheet is made, so what it writes is written well after it
    time.sleep(1 if writes else 0)
    if os.environ.get("ALSO_WRITE"):
        with open(os.environ["ALSO_WRITE"], "a") as more:
            more.write("written over\n")
    if writes:
        with open(f"{session}-{number:02d}.md", "w") as made:
            made.write(f"token = \"{key}\"\n")
    handed.ENDED = time.time()
    event = {"session_id": session, "tool_use_id": f"toolu_{session}_{number}", "tool_name": "Bash", "cwd": folder,
             "tool_input": {"command": "make"}, "tool_response": {}, "hook_event_name": "PostToolUse",
             "duration_ms": int((handed.ENDED - began) * 1000) + 1}
    sheet, failed = handed.noted_sheet(event, session)
    assert sheet and sheet["hand"], failed
    after_queue.put(sheet)' "${GUARD_ROOT}/agent-hooks/claude-code" "$1" "$2" "$3" "${4:-0}" "${FAKE_KEY}"
}
# worker <log> <run|both> [<command>] — the waiting sheets are looked at by a worker's own loop. The log gets the
# session of each sheet as it is looked at, each folder listed and each folder git is asked the status of; the command
# runs after the first sheet. With `both`, each look gathers its files twice at once, with what is kept from the sheets
# before and without, and the log gets what it found, and what the two differ in that the look would not leave out.
worker() {
    python3 -c 'import os, subprocess, sys
sys.path.insert(0, sys.argv[1])
log, how, between = sys.argv[2], sys.argv[3], sys.argv[4]
def note(line):
    with open(log, "a") as out:
        out.write(line + "\n")
plain_scandir = os.scandir
def scandir(path="."):
    note(f"listed {path}")
    return plain_scandir(path)
os.scandir = scandir
import after_queue, after_worker
after_worker._preload()
import hand_after
plain_git, plain_finish, done = hand_after._git, after_worker.finish, []
def git(folder, *words, **more):
    if words[0] == "status":
        note(f"status {folder}")
    return plain_git(folder, *words, **more)
def finish(name, sheet, *, wide):
    note("sheet " + sheet["session"])
    ended = plain_finish(name, sheet, wide=wide)
    done.append(name)
    if len(done) == 1 and between:
        subprocess.run(["bash", "-c", between], check=True)
    return ended
hand_after._git, after_worker.finish = git, finish
plain_gather = hand_after._Look._gather
def gather(look, places):
    plain_gather(look, places)
    first, held = dict(look.found), getattr(hand_after, "reused", None)
    hand_after.reused, look.found, look.cut_folders = None, {}, []
    plain_gather(look, places)
    for one in sorted(look.found.keys() ^ first.keys()):
        if one.stat().st_ctime <= look.until or look._made_then(one):
            note(f"differs {one}")
    for one in first:
        note(f"found {one}")
    hand_after.reused, look.found = held, first
if how == "both":
    hand_after._Look._gather = gather
after_worker._serve(after_queue.key(after_queue.environment()), after_worker._code_stamp())' \
        "${GUARD_ROOT}/agent-hooks/claude-code" "$1" "$2" "${3:-}"
}
# heard <session> <folder> — the files below <folder> the session is told of, named from it.
heard() {
    SESSION="$1" next_call "toolu_heard_$1"
    jq -r '.reason' <<< "${output}" | grep -o "$2/[^ ]*md" | sed "s|$2/||" | sort -u
}

@test "look-behind: fifty sheets of one session that stand in one folder list it once, and what was written is told" {
    mk_key
    WRITES=1 waits s1 "${OUT}/walked" 50
    worker "${BATS_TEST_TMPDIR}/log" run
    [ "$(grep -cx "listed ${OUT}/walked" "${BATS_TEST_TMPDIR}/log")" -eq 1 ] \
        || { echo "listed $(grep -cx "listed ${OUT}/walked" "${BATS_TEST_TMPDIR}/log") times"; return 1; }
    [ "$(heard s1 "${OUT}/walked")" = s1-00.md ]
}

@test "look-behind: the sheets of one session that stand in one repository ask git its status once" {
    mk_key
    WRITES=1 waits s1 "${PUBLIC}" 8
    worker "${BATS_TEST_TMPDIR}/log" run
    [ "$(grep -cx "status ${PUBLIC}" "${BATS_TEST_TMPDIR}/log")" -eq 1 ] \
        || { echo "asked $(grep -cx "status ${PUBLIC}" "${BATS_TEST_TMPDIR}/log") times"; return 1; }
    [ "$(heard s1 "${PUBLIC}")" = s1-00.md ]
}

# between <folder> — the commands that change what the sheets before them left in <folder>: a file renamed, a folder
# moved, a file removed, one written over by another session's call, and a later call of s1 that writes one more.
between() {
    printf 'cd %q && mv s1-01.md renamed.md && mv inner gone-there && rm -f s1-02.md\n' "$1"
    declare -f waits
    printf 'GUARD_ROOT=%q FAKE_KEY=%q\n' "${GUARD_ROOT}" "${FAKE_KEY}"
    printf 'ALSO_WRITE=s1-00.md waits s2 %q 1\nwaits s1 %q 1 9\n' "$1" "$1"
}

# gathered_alike <folder> — three calls of s1 stand in <folder>, and after the look at the first what they left is
# changed. Every later look gathers, from what is kept, what it gathers when nothing is kept.
gathered_alike() {
    local folder="$1" log="${BATS_TEST_TMPDIR}/log"
    mk_key
    waits s1 "${folder}" 3
    mkdir -p "${folder}/inner"
    printf 'kept\n' > "${folder}/inner/moved.md"
    worker "${log}" both "$(between "${folder}")"
    ! grep '^differs ' "${log}" || return 1
    grep -qx "found ${folder}/renamed.md" "${log}" && grep -qx "found ${folder}/gone-there/moved.md" "${log}" \
        && grep -qx "found ${folder}/s2-00.md" "${log}" && grep -qx "found ${folder}/s1-09.md" "${log}" \
        || { grep '^found ' "${log}"; return 1; }
}

@test "look-behind: what changes between the sheets of a folder is gathered as when nothing is kept from sheet to sheet" {
    gathered_alike "${OUT}/plain"
}

@test "look-behind: what changes between the sheets of a repository is gathered as when nothing is kept either" {
    gathered_alike "${PUBLIC}/within"
}

@test "look-behind: the sheets of one session go ahead of an older sheet of another only for a while" {
    local wait order
    mk_key
    for wait in 0 60; do
        export GUARD_LOOK_RUN_S="${wait}" AREA_GUARD_STATE="${H}/state-${wait}"
        WRITES=0 waits s1 "${OUT}/a-${wait}" 1
        WRITES=0 waits s2 "${OUT}/b-${wait}" 1
        WRITES=0 waits s1 "${OUT}/a-${wait}" 1 1
        worker "${BATS_TEST_TMPDIR}/log-${wait}" run
        order="$(grep '^sheet ' "${BATS_TEST_TMPDIR}/log-${wait}" | cut -d' ' -f2 | tr '\n' ' ')"
        [ "${order}" = "$([ "${wait}" = 0 ] && echo 's1 s2 s1 ' || echo 's1 s1 s2 ')" ] \
            || { echo "wait ${wait}: ${order}"; return 1; }
    done
}

# running <session> <folder> — a call of the session that has not ended: what changes from here on is a change of the
# session's own.
running() {
    python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import hand_after
hand_after.expect(sys.argv[2], "toolu_running", [[sys.argv[3], False]], [], cwd=sys.argv[3])' \
        "${GUARD_ROOT}/agent-hooks/claude-code" "$1" "$2"
}
# scanning_worker <log> [<command>] — the waiting sheets are looked at by a worker's own loop, and the command runs
# before each look. The log gets each run of the key scan and of the word scan, each sheet as it is looked at, the files
# each look judges and each line of what was found for it. With BREAK_AHEAD set, the check of the sheets together
# breaks; with TIMES_OUT_ONCE naming a file that is not there, the first run of the key scan runs out of its time; with
# CHANGED_WHILE_SCANNING naming a file, a line is added to it as a key scan runs; AT_WORD_SCAN and AT_KEY_SCAN name a
# command run as that scan is about to.
scanning_worker() {
    python3 -c 'import os, subprocess, sys
sys.path.insert(0, sys.argv[1])
log, before = sys.argv[2], sys.argv[3]
def note(line):
    with open(log, "a") as out:
        out.write(line + "\n")
plain_run = subprocess.run
def run(args, *rest, **more):
    for word in map(str, args[:2]):
        if word.endswith(("secret-scan.py", "anon-scan.sh")):
            words = list(map(str, args))
            files = words[words.index("--report-fd") + 2:] if "--report-fd" in words else words[4:]
            names = more["input"].split("\0")[:-1] if more.get("input") else files
            note("scan " + os.path.basename(word))
            note("looked " + os.path.basename(word) + " " + " ".join(map(os.path.basename, names)))
            if meanwhile := os.environ.get("AT_KEY_SCAN" if word.endswith(".py") else "AT_WORD_SCAN"):
                subprocess.call(["bash", "-c", meanwhile])
        once = os.environ.get("TIMES_OUT_ONCE")
        if word.endswith("secret-scan.py") and once and not os.path.exists(once):
            open(once, "w").close()
            raise subprocess.TimeoutExpired(args, 0)
        if word.endswith("secret-scan.py") and os.environ.get("CHANGED_WHILE_SCANNING"):
            with open(os.environ["CHANGED_WHILE_SCANNING"], "a") as out:
                out.write("# added while a scan ran\n")
        # stands for a check whose answer goes by a variable of the call: it hits where the variable is set
        if word.endswith("secret-scan.py") and os.environ.get("HITS_WHERE_KNOWN") \
                and os.environ.get("GUARD_DEST_KNOWN"):
            told = args.index("--report-fd") + 1
            os.write(int(args[told]), "".join(f"{n} h 1\n" for n in range(len(args[told + 1:]))).encode() + b"end\n")
            return subprocess.CompletedProcess(args, 1, "", "")
    return plain_run(args, *rest, **more)
subprocess.run = run
import after_queue, after_worker
after_worker._preload()
import after_found, hand_after
plain_keep, plain_finish = after_found.keep, after_worker.finish
plain_findings = hand_after._Judge.findings
def findings(judge, files, *rest):
    note("judged " + " ".join(sorted(path.name for path in files)))
    return plain_findings(judge, files, *rest)
hand_after._Judge.findings = findings
def keep(session, refused, notes, env):
    for line in "\n".join(refused).splitlines():
        if line.strip().startswith("["):
            note("told " + line.strip())
    return plain_keep(session, refused, notes, env)
def finish(name, sheet, *, wide):
    note("sheet " + sheet["event"]["tool_use_id"])
    if before:
        subprocess.call(["bash", "-c", before])
    return plain_finish(name, sheet, wide=wide)
def broken(*words, **more):
    raise RuntimeError("broken for the test")
after_found.keep, after_worker.finish = keep, finish
if os.environ.get("BREAK_AHEAD"):
    hand_after.check_ahead = broken
after_worker._serve(after_queue.key(after_queue.environment()), after_worker._code_stamp())' \
        "${GUARD_ROOT}/agent-hooks/claude-code" "$1" "${2:-}"
}
# told_under <log> — "<call> <file>" for each file found, in the order of the looks.
told_under() { awk '$1 == "sheet" { call = $2 } $1 == "told" { print call, $3 }' "$1"; }
runs_of() { grep -cx "scan $1" "$2" || true; }
# judged_twice <name>... — both looks of each of these `changed_between` runs judged clean.md.
judged_twice() {
    local name
    for name in "$@"; do
        [ "$(judged_of clean.md "${BATS_TEST_TMPDIR}/log.${name}")" -eq 2 ] \
            || { echo "${name}"; cat "${BATS_TEST_TMPDIR}/log.${name}"; return 1; }
    done
}
# judged_of <file name> <log> — how many looks judged the file.
judged_of() { grep -cE "^judged (.* )?$1( |\$)" "$2" || true; }
# changed_between <folder> <command> — two sheets of one session stand in the folder, which holds clean.md, and the
# command runs between their looks. The log is ${BATS_TEST_TMPDIR}/log.<name of the folder>.
changed_between() {
    local name="${1##*/}" first
    first="${BATS_TEST_TMPDIR}/first.${name}"
    mkdir -p "$1"
    printf 'a line about a zebrafish\n' > "$1/clean.md"
    WRITES=0 waits "${name}" "$1" 2
    scanning_worker "${BATS_TEST_TMPDIR}/log.${name}" \
        "if [ -e $(printf %q "${first}") ]; then $2; else touch $(printf %q "${first}"); fi"
}

@test "look-behind: the waiting sheets of one session are looked through together, though a log of theirs grows" {
    mk_key
    export GUARD_LOOK_AHEAD_S=60
    local log="${BATS_TEST_TMPDIR}/log"
    running s1 "${PUBLIC}"
    ALSO_WRITE="${PUBLIC}/service.log" waits s1 "${PUBLIC}" 4
    scanning_worker "${log}" "echo one more line >> $(printf %q "${PUBLIC}/service.log")"
    # a run of the key scan with a key in it keeps none of its files as clean (looked-files.bats): the one that is
    # clean is looked through once more, and the sheets after that one run no scan
    [ "$(runs_of secret-scan.py "${log}")" -eq 2 ] && [ "$(runs_of anon-scan.sh "${log}")" -eq 1 ] \
        && [ "$(grep '^looked secret-scan.py' "${log}" | tail -1)" = "looked secret-scan.py service.log" ] \
        || { cat "${log}"; return 1; }
    [ "$(told_under "${log}" | awk '{ print $2 }' | sed "s|${PUBLIC}/||" | sort | tr '\n' ' ')" \
        = "s1-00.md s1-01.md s1-02.md s1-03.md " ] || { cat "${log}"; return 1; }
}

@test "look-behind: two sheets that wrote different keys are each told their own, after one run of the key scan" {
    export GUARD_LOOK_AHEAD_S=60
    local log="${BATS_TEST_TMPDIR}/log"
    mk_key
    waits s1 "${OUT}/a" 1
    mk_key
    waits s1 "${OUT}/b" 1 9
    scanning_worker "${log}"
    [ "$(runs_of secret-scan.py "${log}")" -eq 1 ] || { cat "${log}"; return 1; }
    [ "$(told_under "${log}")" = "$(printf 'toolu_s1_0 %s\ntoolu_s1_9 %s' "${OUT}/a/s1-00.md" "${OUT}/b/s1-09.md")" ] \
        || { cat "${log}"; return 1; }
}

@test "look-behind: where the sheets cannot be checked together, each is checked by itself and told the same" {
    local how log
    mk_key
    for how in out-of-time broken; do
        log="${BATS_TEST_TMPDIR}/log.${how}"
        export GUARD_LOOK_AHEAD_S=60
        [ "${how}" = broken ] || export GUARD_LOOK_AHEAD_S=0
        waits s1 "${OUT}/${how}/a" 1
        waits s1 "${OUT}/${how}/b" 1 9
        BREAK_AHEAD="$([ "${how}" = broken ] && echo 1 || true)" scanning_worker "${log}"
        [ "$(runs_of secret-scan.py "${log}")" -eq 2 ] || { cat "${log}"; return 1; }
        [ "$(told_under "${log}")" = "$(printf 'toolu_s1_0 %s\ntoolu_s1_9 %s' \
            "${OUT}/${how}/a/s1-00.md" "${OUT}/${how}/b/s1-09.md")" ] || { cat "${log}"; return 1; }
    done
}

@test "look-behind: a file written over after an earlier sheet checked it is checked again" {
    mk_key
    local log="${BATS_TEST_TMPDIR}/log" held="${OUT}/over/held.md" first="${BATS_TEST_TMPDIR}/first" write
    mkdir -p "${OUT}/over"
    running s1 "${OUT}/over"
    ALSO_WRITE="${held}" WRITES=0 waits s1 "${OUT}/over" 2
    # before the second look: longer than what stood there, in the same file
    write="echo 'token = \"${FAKE_KEY}\" among more words than stood there' > $(printf %q "${held}")"
    scanning_worker "${log}" "if [ -e $(printf %q "${first}") ]; then ${write}; else touch $(printf %q "${first}"); fi"
    [ "$(told_under "${log}")" = "toolu_s1_1 ${held}" ] || { cat "${log}"; return 1; }
}

@test "look-behind: what a word scan with an unknown list found is not shared with the next sheet" {
    printf 'a line\n' > "${OUT}/held.md"
    run python3 -c 'import sys, time; from pathlib import Path
sys.path.insert(0, sys.argv[1])
import hand_after   # it puts the common parts on the path
import looked_files, shared_checks
looked_files.list_of = lambda *words, **more: None      # git did not name the list in time
path, held, added = Path(sys.argv[2]), {}, {}
answers = []
for _ in range(2):
    looked = looked_files.LookedFiles.of_words(None, path.parent)
    looked.share(shared_checks.SharedChecks(held, added, time.time() - 60))
    answers.append(looked.load(path))
    looked.save({path: None})
assert answers == [None, None] and not held, (answers, held)' "${GUARD_ROOT}/agent-hooks/claude-code" "${OUT}/held.md"
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
}

@test "look-behind: what one call's check found does not serve a call that ran with other variables" {
    export GUARD_LOOK_AHEAD_S=60
    local log="${BATS_TEST_TMPDIR}/log" grows="${OUT}/apart/held.md"
    # one folder: the file the first sheet checks has only grown by the time of the second
    mkdir -p "${OUT}/apart" "${OUT}/one" "${OUT}/two"
    running s1 "${OUT}/apart"
    ALSO_WRITE="${grows}" WRITES=0 waits s1 "${OUT}/apart" 1
    GUARD_DEST_KNOWN="${BATS_TEST_TMPDIR}" ALSO_WRITE="${grows}" WRITES=0 waits s1 "${OUT}/apart" 1 9
    HITS_WHERE_KNOWN=1 scanning_worker "${log}" "echo one more line >> $(printf %q "${grows}")"
    [ "$(told_under "${log}")" = "toolu_s1_9 ${grows}" ] || { cat "${log}"; return 1; }
    # a folder each: their files are not checked together under the variables of the first
    log="${BATS_TEST_TMPDIR}/log.two"
    ALSO_WRITE="${OUT}/one/held.md" WRITES=0 waits s2 "${OUT}/one" 1
    GUARD_DEST_KNOWN="${BATS_TEST_TMPDIR}" ALSO_WRITE="${OUT}/two/held.md" WRITES=0 waits s2 "${OUT}/two" 1 9
    HITS_WHERE_KNOWN=1 scanning_worker "${log}"
    [ "$(told_under "${log}")" = "toolu_s2_9 ${OUT}/two/held.md" ] || { cat "${log}"; return 1; }
}

@test "look-behind: a file an earlier sheet judged and found nothing in is not judged again by the next" {
    # every sheet's window reaches back to the file, as that of the call after one that spread many files does
    export GUARD_CALL_SLACK_S=60
    local log="${BATS_TEST_TMPDIR}/log" folder="${ORG}/team/twice"
    mkdir -p "${folder}"
    printf 'a line about a zebrafish\n' > "${folder}/clean.md"
    WRITES=0 waits s1 "${folder}" 3
    scanning_worker "${log}"
    [ "$(grep -c '^sheet ' "${log}")" -eq 3 ] && [ "$(judged_of clean.md "${log}")" -eq 1 ] \
        || { cat "${log}"; return 1; }
}

@test "look-behind: a file written over is judged again, with the same size and time of writing too" {
    export GUARD_CALL_SLACK_S=60
    mk_key
    local file kept
    # written over with something else
    file="${ORG}/team/over/clean.md"
    changed_between "${file%/*}" "echo 'token = \"${FAKE_KEY}\"' > $(printf %q "${file}")"
    grep -qF "told [secret] ${file}" "${BATS_TEST_TMPDIR}/log.over" || { cat "${BATS_TEST_TMPDIR}/log.over"; return 1; }
    # written over with as many bytes, and its time of writing put back: only the time of its change tells
    file="${ORG}/team/same/clean.md"
    kept="$(printf %q "${BATS_TEST_TMPDIR}/kept-time")"
    changed_between "${file%/*}" "touch -r $(printf %q "${file}") ${kept}; printf 'a line about a zebrafisk\\n' > \
        $(printf %q "${file}"); touch -r ${kept} $(printf %q "${file}")"
    judged_twice over same
}

@test "look-behind: a file is judged again after what the session read, a setting or a word list changed" {
    export GUARD_CALL_SLACK_S=60
    local file
    # the second call had read inside a boundary
    SESSION=marked expects toolu_marked_1 '[]' "company"
    changed_between "${ORG}/team/marked" "true"
    # a setting of the guard
    changed_between "${ORG}/team/set" "echo '# one more line' >> $(printf %q "${GUARD_CONFIG_DIR}/destinations.txt")"
    # a word the file holds is put on the list
    file="${ORG}/team/listed/clean.md"
    changed_between "${file%/*}" "echo zebrafish >> $(printf %q "${H}/.config/anon-words/company.txt")"
    grep -qF "told [names] ${file}" "${BATS_TEST_TMPDIR}/log.listed" || { cat "${BATS_TEST_TMPDIR}/log.listed"; return 1; }
    judged_twice marked set listed
}

@test "look-behind: a file a look did not get through is judged again by the next" {
    export GUARD_CALL_SLACK_S=60
    local log="${BATS_TEST_TMPDIR}/log" folder="${ORG}/team/cut"
    mkdir -p "${folder}"
    printf 'a line about a zebrafish\n' > "${folder}/clean.md"
    WRITES=0 waits s1 "${folder}" 3
    TIMES_OUT_ONCE="${BATS_TEST_TMPDIR}/timed-out" scanning_worker "${log}"
    [ "$(judged_of clean.md "${log}")" -eq 2 ] || { cat "${log}"; return 1; }
}

@test "look-behind: a file that grew since the answer it was served is not counted as judged" {
    export GUARD_CALL_SLACK_S=60
    local log="${BATS_TEST_TMPDIR}/log" folder="${ORG}/team/served" first second
    first="$(printf %q "${BATS_TEST_TMPDIR}/first")" second="$(printf %q "${BATS_TEST_TMPDIR}/second")"
    mkdir -p "${folder}"
    printf 'a line about a zebrafish\n' > "${folder}/clean.md"
    WRITES=0 waits s1 "${folder}" 3
    # written on once before the second look, as by a command still running: the answers of the first look serve it,
    # and say nothing of the new line, so the third look judges it too
    scanning_worker "${log}" "if [ -e ${first} ]; then [ -e ${second} ] || { touch ${second}; \
        echo 'one more line' >> $(printf %q "${folder}/clean.md"); }; else touch ${first}; fi"
    [ "$(judged_of clean.md "${log}")" -eq 3 ] || { cat "${log}"; return 1; }
}

@test "look-behind: a file judged while a setting changed is judged again by the next" {
    export GUARD_CALL_SLACK_S=60
    local log="${BATS_TEST_TMPDIR}/log" folder="${ORG}/team/meanwhile"
    mkdir -p "${folder}"
    printf 'a line about a zebrafish\n' > "${folder}/clean.md"
    WRITES=0 waits s1 "${folder}" 2
    CHANGED_WHILE_SCANNING="${GUARD_CONFIG_DIR}/secret-allow.txt" scanning_worker "${log}"
    [ "$(judged_of clean.md "${log}")" -eq 2 ] || { cat "${log}"; return 1; }
}

# What one command unpacked and the next removes may go while the look of the first is on it. A file that is gone has
# nothing left to look through, and named to the key scan it fails the run over all that stands beside it.
@test "look-behind: a file removed before the key scan came to it is not told of, and what stands is looked through" {
    mk_key
    export GUARD_CALL_SLACK_S=60
    local log="${BATS_TEST_TMPDIR}/log" folder="${ORG}/team/spread" meanwhile
    mkdir -p "${folder}/tree"
    printf 'a line about a zebrafish\n' > "${folder}/tree/a.md"
    printf 'token = "%s"\n' "${FAKE_KEY}" > "${folder}/stays.md"
    printf 'an older line\n' > "${folder}/again.md"
    printf 'token = "%s"\n' "${FAKE_KEY}" > "${BATS_TEST_TMPDIR}/new.md"
    WRITES=0 waits s1 "${folder}" 1
    # the tree is removed, and a file is removed and made again under its name
    printf -v meanwhile 'rm -rf %q %q && cp %q %q' "${folder}/tree" "${folder}/again.md" \
        "${BATS_TEST_TMPDIR}/new.md" "${folder}/again.md"
    AT_WORD_SCAN="${meanwhile}" scanning_worker "${log}"
    next_call toolu_2
    reported
    [[ "${output}" == *"[secret] ${folder}/stays.md"* && "${output}" == *"[secret] ${folder}/again.md"* \
        && "${output}" != *"tree/a.md"* && "${output}" != *"could not be checked"* ]] \
        || { echo "${output}"; return 1; }
}

@test "look-behind: a file removed as the key scan ran is not named as not checked, one that stands unread is" {
    export GUARD_CALL_SLACK_S=60
    local log="${BATS_TEST_TMPDIR}/log" folder="${ORG}/team/gone" meanwhile
    mkdir -p "${folder}/tree" "${folder}/closed"
    printf 'plain\n' | tee "${folder}/tree/a.md" "${folder}/closed/b.md" "${folder}/locked.md" > /dev/null
    WRITES=0 waits s1 "${folder}" 1
    # one is removed; one may not be read; one is in a folder that may not be opened, so it is not known to be gone
    printf -v meanwhile 'rm -rf %q && chmod 000 %q %q' "${folder}/tree" "${folder}/locked.md" "${folder}/closed"
    AT_KEY_SCAN="${meanwhile}" scanning_worker "${log}"
    chmod 755 "${folder}/closed"
    next_call toolu_2
    noted
    [[ "${output}" == *"could not be checked"*"${folder}/closed/b.md"*"${folder}/locked.md"* \
        && "${output}" != *"tree/a.md"* ]] || { echo "${output}"; return 1; }
}

# tree_scanned <command> — a work tree holds a file with a key, the command runs as the word scan of its look is about
# to start, and then a send is asked about.
tree_scanned() {
    mk_key
    export GUARD_CALL_SLACK_S=60
    git init -q "${H}/repos/wt"
    mkdir -p "${H}/elsewhere"
    waits s1 "${H}/repos/wt" 1
    AT_WORD_SCAN="$1" scanning_worker "${BATS_TEST_TMPDIR}/log"
    grep -q '^scan anon' "${BATS_TEST_TMPDIR}/log"
    about_to "tabs send AP 'hello'"
}

# The word scan of a repository starts in its folder: a work tree gone since its files were listed has nothing left.
@test "look-behind: a work tree removed before its word scan started is not told of, and a send goes" {
    [ -d /.vol ] || skip "a file is asked for by its numbers on macOS alone"
    tree_scanned "rm -rf $(printf %q "${H}/repos/wt")"
    passed
    next_call toolu_2
    passed
}

# moved_tree_told <where> — the work tree is moved there as its word scan is about to start.
moved_tree_told() {
    tree_scanned "mv $(printf '%q %q' "${H}/repos/wt" "${H}/$1")"
    denied "their folder went while this look was made"
    [[ "${output}" == *"${H}/repos/wt/s1-00.md"* ]]
}

@test "look-behind: a work tree renamed before its word scan started is told as not looked at" {
    moved_tree_told repos/wt-renamed
}

@test "look-behind: a work tree moved away before its word scan started is told as not looked at" {
    moved_tree_told elsewhere/wt
}

# Stands for a file system that answers for no number: there a file removed cannot be told from one moved away.
@test "look-behind: where no file is found by its numbers, a work tree removed is told as not looked at" {
    mkdir -p "${BATS_TEST_TMPDIR}/no-numbers"
    printf '%s\n' 'import os' \
        'plain = os.stat' \
        'def stat(path, *rest, **more):' \
        '    if str(path).startswith("/.vol/"):' \
        '        raise FileNotFoundError(path)' \
        '    return plain(path, *rest, **more)' \
        'os.stat = stat' > "${BATS_TEST_TMPDIR}/no-numbers/sitecustomize.py"
    export PYTHONPATH="${BATS_TEST_TMPDIR}/no-numbers"
    tree_scanned "rm -rf $(printf %q "${H}/repos/wt")"
    denied "their folder went while this look was made"
}

@test "look-behind: a work tree removed before its word scan started leaves the other folders looked through" {
    mk_key
    export GUARD_CALL_SLACK_S=60
    local log="${BATS_TEST_TMPDIR}/log" meanwhile
    git init -q "${H}/repos/wt"
    git init -q "${H}/repos/other"
    printf 'token = "%s"\n' "${FAKE_KEY}" > "${H}/repos/wt/a.md"
    printf 'token = "%s"\n' "${FAKE_KEY}" > "${H}/repos/other/b.md"
    WRITES=0 waits s1 "${H}/repos" 1
    printf -v meanwhile 'rm -rf %q' "${H}/repos/wt"
    AT_WORD_SCAN="${meanwhile}" scanning_worker "${log}"
    next_call toolu_2
    reported
    [[ "${output}" == *"[secret] ${H}/repos/other/b.md"* ]] || { echo "${output}"; return 1; }
    # a file is asked for by its numbers on macOS alone: elsewhere the tree is not known to be removed
    if [ -d /.vol ]; then
        [[ "${output}" != *"could not be looked at"* ]] || { echo "${output}"; return 1; }
    else
        [[ "${output}" == *"could not be looked at"*"${H}/repos/wt/a.md"* ]] || { echo "${output}"; return 1; }
    fi
}
