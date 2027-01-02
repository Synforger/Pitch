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

# --- the push ---------------------------------------------------------------------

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
# based — the repository this is run in has a commit, with a.md holding `as before`.
based() {
    printf 'as before\n' > a.md
    commits base
}
# left_in <name> <content> — a content listed in the repository this is run in, and committed.
left_in() {
    printf '%s\n' "$2" > "$1"
    note "${PWD}/$1"
    commits left
}
# held <path> — the last push was refused for what was left outside as that file.
held() {
    [ "${status}" -ne 0 ] && [[ "${output}" == *"left_outside: the commits to be sent hold what was left outside"* ]] \
        && [[ "${output}" == *"$1"* ]] || { echo "status=${status} output=${output}"; return 1; }
}
# goes — the last push passed.
goes() { [ "${status}" -eq 0 ] || { echo "status=${status} output=${output}"; return 1; }; }

@test "left-outside: pre-push refuses what was written and committed in one call of a marked session" {
    read_in "${ACME}/received/notes.md"
    began
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/memo.txt"
    cd "${PUBLIC}"
    commits add
    after toolu_1 Bash "${PUBLIC}"
    listed "${PUBLIC}/memo.txt"
    sends
    held "${PUBLIC}/memo.txt"
}

# a_listed — the repository this is run in has b.md, and a listed a.md that is not committed.
a_listed() {
    printf 'b\n' > b.md
    commits b
    printf 'a\n' > a.md
    note "${PUBLIC}/a.md"
}

@test "left-outside: pre-push refuses commits that hold a listed file, and names no file made before it" {
    cd "${PUBLIC}"
    a_listed
    commits a
    sends
    held "${PUBLIC}/a.md"
    [[ "${output}" != *"b.md"* ]]
}

@test "left-outside: pre-push refuses a listed file in a push of several refs" {
    cd "${PUBLIC}"
    a_listed
    commits a
    sends feat other
    held "${PUBLIC}/a.md"
}

@test "left-outside: pre-push refuses a listed file in an exempt repository too" {
    cd "${PUBLIC}"
    a_listed
    commits a
    git config guard.scope exempt
    sends
    held "${PUBLIC}/a.md"
}

@test "left-outside: pre-push refuses a commit of a listed path that holds another content than the listed one" {
    cd "${PUBLIC}"
    based
    printf 'first words\n' > a.md
    commits first
    printf 'second words\n' > a.md
    note "${PUBLIC}/a.md"
    sends
    held "${PUBLIC}/a.md"
}

@test "left-outside: pre-push refuses a listed content that a later commit removes or puts back" {
    cd "${PUBLIC}"
    based
    left_in b.md 'left in b'
    left_in a.md 'left in a'
    rm b.md
    printf 'as before\n' > a.md
    commits back
    unlisted "${PUBLIC}/a.md"
    unlisted "${PUBLIC}/b.md"
    [ "$(records)" -eq 0 ]
    sends
    held "${PUBLIC}/a.md"
    held "${PUBLIC}/b.md"
}

@test "left-outside: a listed content never committed and put back holds no push" {
    cd "${PUBLIC}"
    based
    printf 'left here\n' > a.md
    note "${PUBLIC}/a.md"
    printf 'as before\n' > a.md
    unlisted "${PUBLIC}/a.md"
    sends
    goes
}

@test "left-outside: pre-push from another work tree refuses a listed content, also once its own work tree is gone" {
    cd "${PUBLIC}"
    based
    git worktree add -q "${H}/repos/tree" -b linked
    cd "${H}/repos/tree"
    left_in b.md 'left here'
    cd "${PUBLIC}"
    local line
    line="refs/heads/linked $(git rev-parse linked) refs/heads/linked ${ZERO_SHA}"
    run_pre_push_to "${OTHER_URL}" "${line}"
    held "${H}/repos/tree/b.md"
    git worktree remove --force "${H}/repos/tree"
    run_pre_push_to "${OTHER_URL}" "${line}"
    held "${H}/repos/tree/b.md"
}

@test "left-outside: a content listed in one repository holds no push of another, where it was moved" {
    cd "${PUBLIC}"
    based
    printf 'left here\n' > b.md
    note "${PUBLIC}/b.md"
    git init -q "${H}/repos/right"
    mv b.md "${H}/repos/right/b.md"
    unlisted "${PUBLIC}/b.md"
    cd "${H}/repos/right"
    commits moved
    sends
    goes
}

@test "left-outside: with a filter of the operator's, what pre-push holds is what git stores" {
    cd "${PUBLIC}"
    git config --global filter.up.clean 'tr a-z A-Z'
    printf '*.md filter=up\n' > .gitattributes
    based
    left_in b.md 'left here'
    rm b.md
    commits removed
    sends
    held "${PUBLIC}/b.md"
}

# own_filter — the repository this is run in stores its .md files through a filter its own settings name.
own_filter() {
    git config filter.up.clean 'tr a-z A-Z'
    printf '*.md filter=up\n' > .gitattributes
    based
}
# untold <path> — the last push was refused since what is stored of that file cannot be told.
untold() {
    [ "${status}" -ne 0 ] && [[ "${output}" == *"cannot be checked: a filter of this repository's own"* ]] \
        && [[ "${output}" == *"$1"* && "${output}" == *"left_outside.py --clear"* ]] \
        || { echo "status=${status} output=${output}"; return 1; }
}

@test "left-outside: a file a filter of the repository applies to, committed under another name, holds the push" {
    cd "${PUBLIC}"
    own_filter
    printf 'left here\n' > b.md
    note "${PUBLIC}/b.md"
    mv b.md c.md
    commits renamed
    sends
    untold "${PUBLIC}/b.md"
}

@test "left-outside: a file no filter of the repository applies to is held by what it holds, as before" {
    cd "${PUBLIC}"
    own_filter
    printf 'left here\n' > b.txt
    note "${PUBLIC}/b.txt"
    mv b.txt kept
    printf 'other\n' > d.txt
    git add d.txt
    git -c user.email="${ALLOWED_EMAIL}" -c user.name=t commit -qm other
    sends
    goes
    mv kept c.txt
    commits renamed
    sends
    held "${PUBLIC}/b.txt"
}

@test "left-outside: where git does not say which filter applies, the push is held" {
    cd "${PUBLIC}"
    own_filter
    mkdir "${H}/bin"
    printf '#!/bin/sh\nfor word; do [ "$word" = check-attr ] && exit 128; done\nexec %s "$@"\n' "$(command -v git)" \
        > "${H}/bin/git"
    chmod +x "${H}/bin/git"
    printf 'left here\n' > b.txt
    PATH="${H}/bin:${PATH}" note "${PUBLIC}/b.txt"
    rm b.txt
    printf 'other\n' > d.txt
    commits other
    sends
    untold "${PUBLIC}/b.txt"
}

@test "left-outside: the guard's tab takes off an entry whose id cannot be told, and the push goes" {
    cd "${PUBLIC}"
    own_filter
    printf 'left here\n' > b.md
    note "${PUBLIC}/b.md"
    rm b.md
    printf 'other\n' > d.txt
    commits other
    sends
    untold "${PUBLIC}/b.md"
    printf '%s\n' "${ORG}/team" > "${GUARD_CONFIG_DIR}/guard-owners.txt"
    GUARD_WORK_FOLDER="${ORG}/team" AGENT_CHILD= run python3 "${LEFT}" --clear "${PUBLIC}/b.md"
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
    sends
    goes
}

@test "left-outside: an empty listed file holds no other empty file back" {
    cd "${PUBLIC}"
    based
    : > b.md
    note "${PUBLIC}/b.md"
    rm b.md
    : > c.md
    commits other
    sends
    goes
}

@test "left-outside: the guard's tab takes off a content whose file is gone, and the push goes" {
    cd "${PUBLIC}"
    based
    left_in b.md 'left here'
    rm b.md
    commits removed
    unlisted "${PUBLIC}/b.md"
    printf '%s\n' "${ORG}/team" > "${GUARD_CONFIG_DIR}/guard-owners.txt"
    GUARD_WORK_FOLDER="${ORG}/team" AGENT_CHILD= run python3 "${LEFT}" --clear "${PUBLIC}/b.md"
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
    sends
    goes
}

@test "left-outside: git commit in a linked work tree runs the hook, which reads each listed file where it lies" {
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
}

@test "left-outside: pre-commit reads the index being committed, where git was given one of its own" {
    unset GUARD_WORK_FOLDER
    cd "${PUBLIC}"
    mkdir sub
    printf 'as before\n' > sub/a.md
    based
    printf 'left words\n' > sub/a.md
    note "${PUBLIC}/sub/a.md"
    GIT_INDEX_FILE="${PUBLIC}/.git/other-index" git read-tree HEAD
    GIT_INDEX_FILE="${PUBLIC}/.git/other-index" git add sub/a.md
    printf 'as before\n' > sub/a.md
    GIT_INDEX_FILE="${PUBLIC}/.git/other-index" run_pre_commit
    [ "${status}" -ne 0 ] && [[ "${output}" == *"left_outside: sub/a.md was left outside"* ]] \
        || { echo "status=${status} output=${output}"; return 1; }
}
