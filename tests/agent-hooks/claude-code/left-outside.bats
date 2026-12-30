#!/usr/bin/env bats
# agent-hooks/claude-code/left_outside.py — the list of files left outside where they belong: what takes a file off it,
# who may take one off by hand, and that no session writes the list.

load ../../_internal/helpers
load _internal/verdicts
load _internal/hand-after

setup() { hand_setup; }

# note <file> [session] [mark] — put the file on the list, as hand_after.py does.
note() {
    python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "$1" "${2:-s1}" "${3:-acme}" <<'PY'
import sys

sys.path.insert(0, sys.argv[1])
import left_outside

left_outside.note(sys.argv[2], sys.argv[3], [sys.argv[4]], born_here=True, was_there=False, untold=False)
PY
}
# changed_by <file> <session> — a call of the session changed the file, as hand_after.py says it.
changed_by() {
    python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "$1" "$2" <<'PY'
import sys

sys.path.insert(0, sys.argv[1])
import left_outside

left_outside.changed_by(sys.argv[2], sys.argv[3])
PY
}
# owns <file> <session>
owns() {
    python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "$1" "$2" <<'PY'
import sys

sys.path.insert(0, sys.argv[1])
import left_outside

sys.exit(0 if left_outside.own(sys.argv[2], sys.argv[3]) else 1)
PY
}
records() { find "${AREA_GUARD_STATE}/left-outside" -name '*.json' | wc -l | tr -d ' '; }

@test "left-outside: a noted file is found by --check, among others, and belongs to the session that left it" {
    printf 'a\n' > "${PUBLIC}/a.md"
    printf 'b\n' > "${PUBLIC}/b.md"
    note "${PUBLIC}/a.md"
    run python3 "${LEFT}" --check "${PUBLIC}/b.md" "${PUBLIC}/a.md"
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"${PUBLIC}/a.md"* && "${output}" != *"b.md"* ]]
    run python3 "${LEFT}" --check "${PUBLIC}/b.md"
    [ "${status}" -eq 0 ]
    owns "${PUBLIC}/a.md" s1
    ! owns "${PUBLIC}/a.md" s2
}

@test "left-outside: the tab that left it owns it after a rollover, and another tab does not" {
    printf 'a\n' > "${PUBLIC}/a.md"
    PWA_SID=tab1 note "${PUBLIC}/a.md" s1
    PWA_SID=tab1 owns "${PUBLIC}/a.md" s2
    ! PWA_SID=tab2 owns "${PUBLIC}/a.md" s2
    ! owns "${PUBLIC}/a.md" s2
    owns "${PUBLIC}/a.md" s1
}

@test "left-outside: a file changed since it was listed is nobody's own, and stays so where another changed it" {
    printf 'a\n' > "${PUBLIC}/a.md"
    note "${PUBLIC}/a.md" s1
    printf 'and more\n' >> "${PUBLIC}/a.md"
    ! owns "${PUBLIC}/a.md" s1
    listed "${PUBLIC}/a.md"
    changed_by "${PUBLIC}/a.md" s2
    note "${PUBLIC}/a.md" s1
    ! owns "${PUBLIC}/a.md" s1
    ! owns "${PUBLIC}/a.md" s2
}

@test "left-outside: listed by a second tab, a file is nobody's own and asks for what both had read" {
    printf 'a\n' > "${PUBLIC}/a.md"
    note "${PUBLIC}/a.md" s1
    note "${PUBLIC}/a.md" s2 bolt
    ! owns "${PUBLIC}/a.md" s1
    ! owns "${PUBLIC}/a.md" s2
    run jq -c '.marks' "${AREA_GUARD_STATE}"/left-outside/*.json
    [ "${output}" = '["acme","bolt"]' ]
}

@test "left-outside: a path relative to the folder it is asked from is the same file" {
    printf 'a\n' > "${PUBLIC}/a.md"
    note "${PUBLIC}/a.md"
    cd "${PUBLIC}"
    run python3 "${LEFT}" --check a.md
    [ "${status}" -eq 1 ]
}

@test "left-outside: removing the file takes its record off" {
    printf 'a\n' > "${PUBLIC}/a.md"
    note "${PUBLIC}/a.md"
    [ "$(records)" -eq 1 ]
    rm "${PUBLIC}/a.md"
    unlisted "${PUBLIC}/a.md"
    [ "$(records)" -eq 0 ]
}

@test "left-outside: a tracked file back to what git holds comes off, one committed as it was listed stays" {
    printf 'as before\n' > "${PUBLIC}/a.md"
    git -C "${PUBLIC}" add a.md
    git -C "${PUBLIC}" -c user.email="${ALLOWED_EMAIL}" -c user.name=t commit -qm one
    printf 'left here\n' > "${PUBLIC}/a.md"
    note "${PUBLIC}/a.md"
    listed "${PUBLIC}/a.md"
    printf 'as before\n' > "${PUBLIC}/a.md"
    unlisted "${PUBLIC}/a.md"
    printf 'left here\n' > "${PUBLIC}/a.md"
    note "${PUBLIC}/a.md"
    git -C "${PUBLIC}" -c user.email="${ALLOWED_EMAIL}" -c user.name=t commit -qam two
    listed "${PUBLIC}/a.md"
}

@test "left-outside: nothing in an agent's folder or in the settings is listed" {
    export AGENT_PLATFORM_ROOT="${H}/platform"
    mkdir -p "${H}/platform/agents/one" "${H}/platform/config/deck"
    printf 'a\n' > "${H}/platform/agents/one/a.md"
    printf 'a\n' > "${H}/platform/config/deck/a.txt"
    printf 'a\n' > "${GUARD_CONFIG_DIR}/mine.txt"
    note "${H}/platform/agents/one/a.md"
    note "${H}/platform/config/deck/a.txt"
    note "${GUARD_CONFIG_DIR}/mine.txt"
    unlisted "${H}/platform/agents/one/a.md"
    unlisted "${H}/platform/config/deck/a.txt"
    unlisted "${GUARD_CONFIG_DIR}/mine.txt"
}

@test "left-outside: only the guard's own tab takes a wrong entry off" {
    printf 'a\n' > "${PUBLIC}/a.md"
    note "${PUBLIC}/a.md"
    printf '%s\n' "${ORG}/team" > "${GUARD_CONFIG_DIR}/guard-owners.txt"
    GUARD_WORK_FOLDER="${PUBLIC}" run python3 "${LEFT}" --clear "${PUBLIC}/a.md"
    [ "${status}" -eq 1 ]
    GUARD_WORK_FOLDER="${ORG}/team" AGENT_CHILD=1 run python3 "${LEFT}" --clear "${PUBLIC}/a.md"
    [ "${status}" -eq 1 ]
    listed "${PUBLIC}/a.md"
    GUARD_WORK_FOLDER="${ORG}/team" AGENT_CHILD= run python3 "${LEFT}" --clear "${PUBLIC}/a.md"
    [ "${status}" -eq 0 ]
    unlisted "${PUBLIC}/a.md"
}

@test "left-outside: no session writes or removes the list" {
    printf 'a\n' > "${PUBLIC}/a.md"
    note "${PUBLIC}/a.md"
    local record
    record="$(find "${AREA_GUARD_STATE}/left-outside" -name '*.json')"
    local event
    event="$(jq -n --arg f "${record}" --arg c "${OUT}" \
        '{session_id: "s2", tool_name: "Write", tool_input: {file_path: $f, content: "{}"}, cwd: $c,
          hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
    denied
    event="$(jq -n --arg x "rm ${record}" --arg c "${OUT}" \
        '{session_id: "s2", tool_name: "Bash", tool_input: {command: $x}, cwd: $c, hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
    denied
}

# commits <message> — commit everything in the repository this is run in.
commits() {
    git add -A
    git -c user.email="${ALLOWED_EMAIL}" -c user.name=t commit -qm "$1"
}
# sends [branch...] — pre-push, for a push of HEAD to each branch (one, `feat`, when none is named) on the public remote.
sends() {
    local head branch lines=()
    head="$(git rev-parse HEAD)"
    for branch in "${@:-feat}"; do
        lines+=("refs/heads/${branch} ${head} refs/heads/${branch} ${ZERO_SHA}")
    done
    run_pre_push_to "${OTHER_URL}" "${lines[@]}"
}
# held_from_push <path> — the last push was refused for that listed file.
held_from_push() {
    [ "${status}" -ne 0 ] \
        && [[ "${output}" == *"left_outside: $1, which the commits to be sent touch, was left outside"* ]] \
        || { echo "status=${status} output=${output}"; return 1; }
}

@test "left-outside: pre-push refuses what was written and committed in one call of a marked session" {
    read_in "${ACME}/received/notes.md"
    began
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/memo.txt"
    cd "${PUBLIC}"
    commits add
    after toolu_1 Bash "${PUBLIC}"
    listed "${PUBLIC}/memo.txt"
    sends
    held_from_push "${PUBLIC}/memo.txt"
}

@test "left-outside: pre-push refuses commits that touch a listed file, of one ref or several, in an exempt repository too" {
    cd "${PUBLIC}"
    printf 'b\n' > b.md
    commits b
    printf 'a\n' > a.md
    note "${PUBLIC}/a.md"
    sends
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
    commits a
    sends
    held_from_push "${PUBLIC}/a.md"
    [[ "${output}" != *"b.md"* ]]
    sends feat other
    held_from_push "${PUBLIC}/a.md"
    git config guard.scope exempt
    sends
    held_from_push "${PUBLIC}/a.md"
}

@test "left-outside: pre-push sees a listed file that only a merge commit brought in" {
    cd "${PUBLIC}"
    printf 'base\n' > base.md
    commits base
    git checkout -q -b side
    printf 'side\n' > side.md
    commits side
    git checkout -q -
    printf 'main\n' > main.md
    commits main
    git update-ref refs/remotes/origin/main HEAD
    git update-ref refs/remotes/origin/side side
    git merge -q --no-commit side
    printf 'a\n' > a.md
    note "${PUBLIC}/a.md"
    commits merge
    sends
    held_from_push "${PUBLIC}/a.md"
}

@test "left-outside: pre-push from a linked worktree, with the GIT_DIR git gives its hook, reads each file where it lies" {
    cd "${PUBLIC}"
    printf 'plain\n' > a.md
    commits base
    git worktree add -q "${H}/repos/tree" -b linked
    cd "${H}/repos/tree"
    mkdir sub
    printf 'left here\n' > sub/a.md
    note "${H}/repos/tree/sub/a.md"
    commits sub
    # the file is changed again and not committed: it is still not what git holds
    printf 'plain\n' > sub/a.md
    GIT_DIR="$(git rev-parse --absolute-git-dir)" sends
    held_from_push "${H}/repos/tree/sub/a.md"
}

# left_in <name> <content> — a content listed in the repository this is run in, and committed.
left_in() {
    printf '%s\n' "$2" > "$1"
    note "${PWD}/$1"
    commits left
}
# based — the repository this is run in has a commit, with a.md holding `as before`.
based() {
    printf 'as before\n' > a.md
    commits base
}
# held_for_content <sent path> <listed path> — the last push was refused for what a sent file carries.
held_for_content() {
    [ "${status}" -ne 0 ] \
        && [[ "${output}" == *"left_outside: $1, which the commits to be sent hold, carries what was left outside the folder it belongs to as $2"* ]] \
        || { echo "status=${status} output=${output}"; return 1; }
}
# goes — the last push passed.
goes() { [ "${status}" -eq 0 ] || { echo "status=${status} output=${output}"; return 1; }; }

@test "left-outside: pre-push refuses a listed content a later commit removes, and no file reads as listed for it" {
    cd "${PUBLIC}"
    printf 'base\n' > base.md
    commits base
    left_in b.md 'left here'
    rm b.md
    commits removed
    unlisted "${PUBLIC}/b.md"
    [ "$(records)" -eq 1 ]
    sends
    held_for_content b.md "${PUBLIC}/b.md"
}

@test "left-outside: pre-push refuses a listed content a later commit puts back, which is listed again with the file" {
    cd "${PUBLIC}"
    based
    left_in a.md 'left here'
    printf 'as before\n' > a.md
    commits back
    sends
    held_for_content a.md "${PUBLIC}/a.md"
    unlisted "${PUBLIC}/a.md"
    printf 'left here\n' > a.md
    listed "${PUBLIC}/a.md"
    printf 'left here\nand more\n' > a.md
    listed "${PUBLIC}/a.md"
}

@test "left-outside: a listed content never committed and put back leaves no record, and the push goes" {
    cd "${PUBLIC}"
    based
    printf 'left here\n' > a.md
    note "${PUBLIC}/a.md"
    printf 'as before\n' > a.md
    unlisted "${PUBLIC}/a.md"
    [ "$(records)" -eq 0 ]
    sends
    goes
}

@test "left-outside: an amended commit sends nothing of what it replaced, and its record goes once git drops the blob" {
    cd "${PUBLIC}"
    based
    left_in a.md 'left here'
    printf 'clean now\n' > a.md
    git add a.md
    git -c user.email="${ALLOWED_EMAIL}" -c user.name=t commit -q --amend -m clean
    sends
    goes
    [ "$(records)" -eq 1 ]
    git reflog expire --expire=now --all
    git gc -q --prune=now
    sends
    goes
    [ "$(records)" -eq 0 ]
}

@test "left-outside: pre-push from another worktree refuses a listed content, also once its own worktree is gone" {
    cd "${PUBLIC}"
    based
    git worktree add -q "${H}/repos/tree" -b linked
    cd "${H}/repos/tree"
    left_in b.md 'left here'
    cd "${PUBLIC}"
    local line
    line="refs/heads/linked $(git rev-parse linked) refs/heads/linked ${ZERO_SHA}"
    run_pre_push_to "${OTHER_URL}" "${line}"
    held_for_content b.md "${H}/repos/tree/b.md"
    git worktree remove --force "${H}/repos/tree"
    run_pre_push_to "${OTHER_URL}" "${line}"
    held_for_content b.md "${H}/repos/tree/b.md"
}

@test "left-outside: a push from a bare repository refuses what was listed in one of its work trees" {
    cd "${PUBLIC}"
    based
    git clone -q --bare "${PUBLIC}" "${H}/repos/bare.git"
    git -C "${H}/repos/bare.git" worktree add -q "${H}/repos/tree" -b linked
    cd "${H}/repos/tree"
    left_in b.md 'left here'
    local line
    line="refs/heads/linked $(git rev-parse HEAD) refs/heads/linked ${ZERO_SHA}"
    cd "${H}/repos/bare.git"
    run_pre_push_to "${OTHER_URL}" "${line}"
    held_for_content b.md "${H}/repos/tree/b.md"
}

@test "left-outside: listed again while git does not answer, the contents kept before stay held" {
    cd "${PUBLIC}"
    based
    left_in b.md 'left here'
    printf 'more\n' >> b.md
    mkdir -p "${H}/broken"
    printf '#!/bin/sh\nexit 128\n' > "${H}/broken/git"
    chmod +x "${H}/broken/git"
    PATH="${H}/broken:${PATH}" note "${PUBLIC}/b.md"
    rm b.md
    commits removed
    sends
    held_for_content b.md "${PUBLIC}/b.md"
}

@test "left-outside: an empty listed file holds no other empty file back" {
    cd "${PUBLIC}"
    based
    : > b.md
    note "${PUBLIC}/b.md"
    : > c.md
    git add c.md
    git -c user.email="${ALLOWED_EMAIL}" -c user.name=t commit -qm other
    sends
    goes
    commits listed
    rm b.md
    commits removed
    sends
    goes
    [ "$(records)" -eq 0 ]
}

@test "left-outside: in a repository with a filter, what pre-push holds is what git stores" {
    cd "${PUBLIC}"
    git config filter.up.clean 'tr a-z A-Z'
    printf '*.md filter=up\n' > .gitattributes
    based
    left_in b.md 'left here'
    rm b.md
    commits removed
    sends
    held_for_content b.md "${PUBLIC}/b.md"
}

@test "left-outside: the guard's tab takes off a record that reads as not listed, and the push goes" {
    cd "${PUBLIC}"
    based
    left_in b.md 'left here'
    rm b.md
    commits removed
    unlisted "${PUBLIC}/b.md"
    printf '%s\n' "${ORG}/team" > "${GUARD_CONFIG_DIR}/guard-owners.txt"
    GUARD_WORK_FOLDER="${ORG}/team" AGENT_CHILD= run python3 "${LEFT}" --clear "${PUBLIC}/b.md"
    [ "${status}" -eq 0 ]
    [ "$(records)" -eq 0 ]
    sends
    goes
}

@test "left-outside: a push drops the records of a repository that is gone" {
    git init -q "${H}/repos/gone"
    cd "${H}/repos/gone"
    left_in b.md 'left here'
    rm b.md
    unlisted "${H}/repos/gone/b.md"
    [ "$(records)" -eq 1 ]
    cd "${PUBLIC}"
    rm -rf "${H}/repos/gone"
    based
    sends
    goes
    [ "$(records)" -eq 0 ]
}

@test "left-outside: git commit in a linked worktree runs the hook, which reads each listed file where it lies" {
    unset GUARD_WORK_FOLDER
    cd "${PUBLIC}"
    printf 'plain\n' > a.md
    commits base
    printf '#!/bin/sh\nexec bash "%s/git-hooks/pre-commit" "$@"\n' "${GUARD_ROOT}" > .git/hooks/pre-commit
    chmod +x .git/hooks/pre-commit
    git worktree add -q "${H}/repos/tree" -b linked
    cd "${H}/repos/tree"
    mkdir sub
    printf 'left here\n' > sub/a.md
    note "${H}/repos/tree/sub/a.md"
    git add sub/a.md
    # what is staged is the listed content; the work tree holds what the root's a.md holds
    printf 'plain\n' > sub/a.md
    run git -c user.email="${ALLOWED_EMAIL}" -c user.name=t commit -qm sub
    [ "${status}" -ne 0 ] && [[ "${output}" == *"left_outside: sub/a.md was left outside"* ]] \
        || { echo "status=${status} output=${output}"; return 1; }
    listed "${H}/repos/tree/sub/a.md"
}

# hooked — `git commit` in PUBLIC and its linked worktrees runs the guard's pre-commit.
hooked() {
    printf '#!/bin/sh\nexec bash "%s/git-hooks/pre-commit" "$@"\n' "${GUARD_ROOT}" > "${PUBLIC}/.git/hooks/pre-commit"
    chmod +x "${PUBLIC}/.git/hooks/pre-commit"
}
# held_from_commit <path as git names it> — pre-commit refused for that listed file.
held_from_commit() {
    [ "${status}" -ne 0 ] && [[ "${output}" == *"left_outside: $1 was left outside"* ]] \
        || { echo "status=${status} output=${output}"; return 1; }
}

@test "left-outside: pre-commit reads the index being committed, where git was given one of its own" {
    unset GUARD_WORK_FOLDER
    cd "${PUBLIC}"
    mkdir sub
    printf 'as before\n' > sub/a.md
    based
    local index
    # named from / and named from the folder the hook runs in
    for index in "${PUBLIC}/.git/other-index" .git/other-index; do
        printf 'left words\n' > sub/a.md
        note "${PUBLIC}/sub/a.md"
        GIT_INDEX_FILE="${index}" git read-tree HEAD
        GIT_INDEX_FILE="${index}" git add sub/a.md
        printf 'as before\n' > sub/a.md
        GIT_INDEX_FILE="${index}" run_pre_commit
        held_from_commit sub/a.md
        rm "${PUBLIC}/.git/other-index"
    done
}

@test "left-outside: git commit of one path passes beside a listed file, through the index git makes for it" {
    unset GUARD_WORK_FOLDER
    cd "${PUBLIC}"
    based
    hooked
    printf 'left words\n' > held.md
    note "${PUBLIC}/held.md"
    printf 'more\n' >> a.md
    run git -c user.email="${ALLOWED_EMAIL}" -c user.name=t commit -qm one a.md
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
}

@test "left-outside: a push refused for a listed path says that putting an uncommitted content back lets it go" {
    cd "${PUBLIC}"
    printf 'one\n' > f.md
    commits base
    git update-ref refs/remotes/origin/main HEAD
    printf 'two\n' > f.md
    commits right
    printf 'left words\n' > f.md
    note "${PUBLIC}/f.md"
    sends
    held_from_push "${PUBLIC}/f.md"
    [[ "${output}" == *"not committed yet, putting the file back as git holds it lets the push go"* ]] \
        || { echo "${output}"; return 1; }
    printf 'two\n' > f.md
    sends
    goes
}

@test "left-outside: a push asks each repository once which blobs it holds, however many records sleep" {
    git init -q "${H}/repos/other"
    local name
    for name in "${H}/repos/other" "${PUBLIC}"; do
        cd "${name}"
        based
        left_in b.md 'left in b'
        left_in c.md 'left in c'
        rm b.md c.md
        commits removed
        unlisted "${name}/b.md"
        unlisted "${name}/c.md"
    done
    mkdir -p "${H}/counting"
    printf '#!/bin/sh\necho "$@" >> "%s"\nexec "%s" "$@"\n' "${H}/asked" "$(command -v git)" > "${H}/counting/git"
    chmod +x "${H}/counting/git"
    PATH="${H}/counting:${PATH}" run python3 "${LEFT}" --check-sent HEAD
    [ "${status}" -eq 1 ]
    [ "$(grep -c 'cat-file' "${H}/asked")" -eq 2 ] || { grep -c 'cat-file' "${H}/asked"; return 1; }
    [ "$(records)" -eq 4 ]
}

@test "left-outside: a push wakes the asleep records whose files hold a listed content again, and no other" {
    cd "${PUBLIC}"
    based
    left_in b.md 'left in b'
    left_in c.md 'left in c'
    rm b.md c.md
    commits removed
    unlisted "${PUBLIC}/b.md"
    unlisted "${PUBLIC}/c.md"
    printf 'left in b\n' > b.md
    printf 'something else\n' > c.md
    sends
    [ "${status}" -ne 0 ]
    printf 'and then changed\n' > b.md
    listed "${PUBLIC}/b.md"
    printf 'left in c\n' > d.md
    unlisted "${PUBLIC}/c.md"
}
