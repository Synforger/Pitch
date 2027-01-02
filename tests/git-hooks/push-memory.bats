#!/usr/bin/env bats
# pre-push answers the same push with what its checks said when they passed it, and looks again
# whenever anything they go by is not the same (git-hooks/_internal/push_memory.py).

load ../_internal/helpers

# A test here copies the guard and pushes through it up to five times, over the 17 s an ordinary test has.
BATS_TEST_TIMEOUT=120

# The guard keeps an answer only where it is installed under a platform root, so each test runs a copy
# of it laid out that way.
setup() {
    setup_words
    # the answer is kept before the push ends, so that the next push of a test finds it
    export GUARD_PUSH_KEEP_NOW=1
    ROOT="${BATS_TEST_TMPDIR}/root"
    mkdir -p "${ROOT}/config/guard"
    install_guard "${ROOT}/tools/guard"
    mk_repo synforger
    git switch -q -c feature/x
    BASE="$(git rev-parse HEAD)"
    echo "a line of clean content" > ok.txt
    git add ok.txt
    commit_bypassing_hooks "docs: a note"
    git update-ref refs/remotes/origin/feature/x "${BASE}"
    LINE="refs/heads/feature/x $(git rev-parse HEAD) refs/heads/feature/x ${BASE}"
}

install_guard() {
    mkdir -p "$1"
    cp -R "${GUARD_ROOT}/git-hooks" "${GUARD_ROOT}/scanners" "${GUARD_ROOT}/_common" "${GUARD_ROOT}/agent-hooks" "$1/"
    GUARD="$1"
}

push() {
    run bash -c "printf '%s\n' \"\$1\" | bash '${GUARD}/git-hooks/pre-push' origin '${SYNFORGER_URL}'" _ "${LINE}"
}

checked() { [[ "${output}" != *"they were not run again"* ]]; }
answered() { [[ "${output}" == *"they were not run again"* ]]; }

# remembered — a push passes, and the same push once more is answered without the checks.
remembered() {
    push
    [ "$status" -eq 0 ]
    checked
    push
    [ "$status" -eq 0 ]
    answered
}

looks_again() {
    push
    [ "$status" -eq 0 ]
    checked
}

@test "push memory: the same push is answered with what the checks said, without running them" {
    push
    [ "$status" -eq 0 ]
    first="${output}"
    [[ "${first}" == *"anon-audit-deep --range"* ]]
    push
    [ "$status" -eq 0 ]
    answered
    [[ "${output}" == "${first}"* ]]
}

# The looks after a call read what a call wrote for keys: a kept answer must not look like one.
@test "push memory: what is kept holds nothing the key scan takes for a key" {
    remembered
    run python3 "${GUARD}/scanners/secrets/secret-scan.py" "${ROOT}/state/guard/marks/pushes/"*.json
    [ "$status" -eq 0 ]
}

# An answer is written only by the program that ran the checks: calling it runs them.
@test "push memory: calling the memory on a push the checks refuse keeps no answer" {
    echo "contains ${SENTINEL} here" > leak.txt
    git add leak.txt
    commit_bypassing_hooks "docs: a leak"
    LINE="refs/heads/feature/x $(git rev-parse HEAD) refs/heads/feature/x ${BASE}"
    run bash -c "printf '%s\n' \"\$1\" | python3 '${GUARD}/git-hooks/_internal/push_memory.py' origin '${SYNFORGER_URL}' 3>&2" _ "${LINE}"
    [[ "${output}" == *refused* ]]
    push
    [ "$status" -ne 0 ]
}

@test "push memory: a guard that lies under no platform root keeps no answer" {
    install_guard "${BATS_TEST_TMPDIR}/elsewhere/guard"
    push
    push
    [ "$status" -eq 0 ]
    checked
}

@test "push memory: a push the checks refused is refused again" {
    echo "contains ${SENTINEL} here" > leak.txt
    git add leak.txt
    commit_bypassing_hooks "docs: a leak"
    LINE="refs/heads/feature/x $(git rev-parse HEAD) refs/heads/feature/x ${BASE}"
    push
    [ "$status" -ne 0 ]
    push
    [ "$status" -ne 0 ]
    checked
}

@test "push memory: a word added to the word list refuses the remembered push" {
    remembered
    printf '%s\n' "clean content" >> "${ANON_WORDS_FILE}"
    push
    [ "$status" -ne 0 ]
}

@test "push memory: a setting written into the guard's settings sends the push to the checks" {
    remembered
    mkdir -p "${GUARD_CONFIG_DIR}"
    printf '%s\n' "a phrase that is fine to send" > "${GUARD_CONFIG_DIR}/allow.txt"
    looks_again
}

@test "push memory: a change of the guard's code sends the push to the checks" {
    remembered
    printf '# changed\n' >> "${GUARD}/scanners/words/anon-pattern.sh"
    looks_again
}

@test "push memory: a variable of the environment sends the push to the checks" {
    remembered
    export GUARD_CORPUS_RUN=15
    looks_again
}

@test "push memory: a setting of git sends the push to the checks" {
    remembered
    git config core.abbrev 12
    looks_again
}

@test "push memory: another push URL of the remote sends the push to the checks" {
    remembered
    git config remote.origin.pushurl "${SYNFORGER_URL}.mirror"
    looks_again
}

@test "push memory: a new ref of the repository sends the push to the checks" {
    remembered
    git update-ref refs/remotes/origin/other "${BASE}"
    looks_again
}

# What a remote holds bounds what a new branch sends: with the ref gone, commits no check has seen go out.
@test "push memory: a remote's ref that is gone widens the push, and it is refused for what that adds" {
    echo "contains ${SENTINEL} here" > old.txt
    git add old.txt
    commit_bypassing_hooks "docs: held by the remote"
    git update-ref refs/remotes/origin/old HEAD
    echo "more clean content" > more.txt
    git add more.txt
    commit_bypassing_hooks "docs: more"
    LINE="refs/heads/feature/y $(git rev-parse HEAD) refs/heads/feature/y 0000000000000000000000000000000000000000"
    remembered
    git update-ref -d refs/remotes/origin/old
    push
    [ "$status" -ne 0 ]
}

@test "push memory: a replace ref sends the push to the checks" {
    remembered
    git replace "${BASE}" "$(git commit-tree -m "docs: another root" "${BASE}^{tree}")"
    looks_again
}

@test "push memory: a graft sends the push to the checks" {
    remembered
    printf '%s\n' "$(git rev-parse HEAD) ${BASE}" > .git/info/grafts
    looks_again
}

@test "push memory: the mark of a shallow clone sends the push to the checks" {
    remembered
    printf '%s\n' "${BASE}" > .git/shallow
    looks_again
}

@test "push memory: an attribute of the repository sends the push to the checks" {
    remembered
    mkdir -p .git/info
    printf '*.txt -diff\n' > .git/info/attributes
    looks_again
}

@test "push memory: a file noted as left outside its folder sends the push to the checks" {
    remembered
    mkdir -p "${AREA_GUARD_STATE}/left-outside"
    printf '{}' > "${AREA_GUARD_STATE}/left-outside/0000"
    looks_again
}

@test "push memory: a repository that became public on GitHub sends the push to the checks" {
    remembered
    seed_visibility synforger/fixture-repo public
    looks_again
}

@test "push memory: an answer past its time, cut short or unreadable is not taken" {
    remembered
    entry="$(ls "${ROOT}/state/guard/marks/pushes/"*.json)"
    jq -c '.until = 0' "${entry}" > "${entry}.new" && mv "${entry}.new" "${entry}"
    looks_again
    entry="$(ls "${ROOT}/state/guard/marks/pushes/"*.json)"
    printf '{"written": ' > "${entry}"
    looks_again
    entry="$(ls "${ROOT}/state/guard/marks/pushes/"*.json)"
    chmod 000 "${entry}"
    looks_again
}

# while_the_checks_run <command> — have one of the checks run the command, which stands for something written
# after the push was looked up and before its pass could be kept.
while_the_checks_run() {
    printf '%s\n' "$1" > "${BATS_TEST_TMPDIR}/meanwhile"
    sed -i.bak "2i\\
bash '${BATS_TEST_TMPDIR}/meanwhile'
" "${GUARD}/scanners/words/anon-audit-deep.sh"
}

# not_kept — a push passes, and the same push once more is looked at again.
not_kept() {
    push
    [ "$status" -eq 0 ]
    push
    checked
}

@test "push memory: nothing is kept where a setting of git changed while the checks ran" {
    while_the_checks_run 'git config fixture.touched "${RANDOM}${RANDOM}"'
    not_kept
}

@test "push memory: nothing is kept where a setting of the guard changed while the checks ran" {
    mkdir -p "${GUARD_CONFIG_DIR}"
    while_the_checks_run "printf 'a phrase %s\\n' \"\${RANDOM}\${RANDOM}\" >> '${GUARD_CONFIG_DIR}/allow.txt'"
    not_kept
}

@test "push memory: nothing is kept where the word list changed while the checks ran" {
    while_the_checks_run "printf 'word%s\\n' \"\${RANDOM}\${RANDOM}\" >> '${ANON_WORDS_FILE}'"
    not_kept
}

@test "push memory: nothing is kept where a private document changed while the checks ran" {
    area_with_repository
    while_the_checks_run "sleep 1; printf 'a later note %s\\n' \"\${RANDOM}\${RANDOM}\" > '${AREA}/later.md'"
    not_kept
}

@test "push memory: nothing is kept where a ref was made while the checks ran" {
    while_the_checks_run "git update-ref refs/remotes/origin/new '${BASE}'"
    not_kept
}

@test "push memory: nothing is kept where a ref was taken away while the checks ran" {
    git update-ref refs/remotes/origin/old "${BASE}"
    while_the_checks_run 'git update-ref -d refs/remotes/origin/old'
    not_kept
}

@test "push memory: nothing is kept where a setting of the guard was taken away while the checks ran" {
    mkdir -p "${GUARD_CONFIG_DIR}"
    echo "a phrase that is fine to send" > "${GUARD_CONFIG_DIR}/allow.txt"
    while_the_checks_run "rm -f '${GUARD_CONFIG_DIR}/allow.txt'"
    not_kept
}

# The mark is the only caller that asks git where each setting came from.
@test "push memory: nothing is kept where the mark cannot be made" {
    mkdir -p "${BATS_TEST_TMPDIR}/bin"
    printf '#!/bin/sh\ncase "$*" in *--show-origin*) exit 1 ;; esac\nexec %s "$@"\n' "$(command -v git)" \
        > "${BATS_TEST_TMPDIR}/bin/git"
    chmod +x "${BATS_TEST_TMPDIR}/bin/git"
    export PATH="${BATS_TEST_TMPDIR}/bin:${PATH}"
    not_kept
    [ -z "$(ls "${ROOT}/state/guard/marks/pushes/")" ]
}

# rewritten_while_kept <before|after> — have a setting of the guard written anew while the answer is being kept,
# just before or just after the content of its files is read for the mark.
rewritten_while_kept() {
    mkdir -p "${GUARD_CONFIG_DIR}"
    echo "the setting the checks ran with" > "${GUARD_CONFIG_DIR}/allow.txt"
    python3 - "${GUARD}/git-hooks/_internal/push_memory.py" "${GUARD_CONFIG_DIR}/allow.txt" "$1" <<'PY'
import re
import sys
from pathlib import Path

program, setting, when = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
text = program.read_text()
reading = re.search(r"^    mark, files = mark_of\(.*\n", text, re.MULTILINE)
written = f"    Path({setting!r}).write_text('written while the answer was kept')\n"
at = reading.start() if when == "before" else reading.end()
program.write_text(text[:at] + written + text[at:])
PY
}

@test "push memory: nothing is kept where a setting is written before the files are read for the mark" {
    rewritten_while_kept before
    not_kept
}

@test "push memory: nothing is kept where a setting is written after the files are read for the mark" {
    rewritten_while_kept after
    not_kept
}

@test "push memory: a setting git is given by its environment sends the push to the checks" {
    remembered
    export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.abbrev GIT_CONFIG_VALUE_0=12
    looks_again
}

@test "push memory: the same push from a repository GIT_DIR names is not answered with another's pass" {
    remembered
    git clone -q --bare . "${BATS_TEST_TMPDIR}/other.git"
    export GIT_DIR="${BATS_TEST_TMPDIR}/other.git" GIT_WORK_TREE="${PWD}"
    looks_again
}

@test "push memory: two of the same push at once both pass, and the next is answered" {
    line="printf '%s\n' \"\$1\" | bash '${GUARD}/git-hooks/pre-push' origin '${SYNFORGER_URL}'"
    bash -c "${line}" _ "${LINE}" > "${BATS_TEST_TMPDIR}/first" 2>&1 &
    first=$!
    bash -c "${line}" _ "${LINE}" > "${BATS_TEST_TMPDIR}/second" 2>&1
    wait "${first}"
    push
    [ "$status" -eq 0 ]
    answered
}

# Without GUARD_PUSH_KEEP_NOW the push does not wait for its answer to be kept.
@test "push memory: the answer is kept by a process the push does not wait for" {
    unset GUARD_PUSH_KEEP_NOW
    push
    [ "$status" -eq 0 ]
    for _ in $(seq 300); do
        compgen -G "${ROOT}/state/guard/marks/pushes/*.json" >/dev/null && break
        sleep 0.1
    done
    push
    [ "$status" -eq 0 ]
    answered
}

# A tab runs the hook by hand to look at it. The entry guard reads the programs the hook runs: the memory names
# files that are the operator's to write (ssh's settings among them) and must read as only reading them.
@test "push memory: the entry guard lets an agent's command run the hook" {
    export HOME="${BATS_TEST_TMPDIR}/home"
    mkdir -p "${HOME}"
    command="printf 'x\n' | bash ${GUARD}/git-hooks/pre-push origin ${BATS_TEST_TMPDIR}/far.git"
    event="$(jq -n --arg value "${command}" --arg cwd "${PWD}" \
        '{session_id: "s1", tool_name: "Bash", tool_input: {command: $value}, cwd: $cwd, hook_event_name: "PreToolUse"}')"
    run hook_entry "${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py" <<< "${event}"
    printf '%s\n' "${output}"
    [ "$status" -eq 0 ]
    [ -z "${output}" ]
}

@test "push memory: a push that rewrites history is looked at every time" {
    git switch -q --orphan feature/z
    echo "rewritten clean content" > z.txt
    git add z.txt
    commit_bypassing_hooks "docs: rewritten"
    LINE="refs/heads/feature/z $(git rev-parse HEAD) refs/heads/feature/x ${BASE}"
    push
    push
    [ "$status" -eq 0 ]
    checked
}

# area_with_repository — a private area holding one document and one git repository, and its tables built.
area_with_repository() {
    AREA="${BATS_TEST_TMPDIR}/area"
    mkdir -p "${AREA}" "${GUARD_CONFIG_DIR}"
    printf 'the first draft of a private plan, which no push of this test carries at all\n' > "${AREA}/plan.md"
    git init -q "${AREA}/repo"
    printf 'sample %s\n' "${AREA}" > "${GUARD_CONFIG_DIR}/areas.txt"
    python3 "${GUARD}/scanners/corpus/corpus-scan.py" --refresh >/dev/null 2>&1
}

@test "push memory: a private document that now holds a pushed line refuses the remembered push" {
    echo "the quarterly figures of the sample project are four hundred and twelve units" > figures.md
    git add figures.md
    commit_bypassing_hooks "docs: figures"
    LINE="refs/heads/feature/x $(git rev-parse HEAD) refs/heads/feature/x ${BASE}"
    area_with_repository
    remembered
    sleep 1
    cp figures.md "${AREA}/figures.md"
    push
    [ "$status" -ne 0 ]
}

# Asking what changed must leave it for the scan to find: the memory reads what the scans keep, and writes none of it.
@test "push memory: an answered push writes nothing the checks keep" {
    area_with_repository
    remembered
    sleep 1
    touch "${BATS_TEST_TMPDIR}/since"
    sleep 1
    mkdir "${AREA}/new-folder"
    printf 'a later note\n' > "${AREA}/new-folder/note.md"
    # the first push after the change has no key before its checks read the new document; the next one keeps
    push
    [ "$status" -eq 0 ]
    checked
    push
    [ "$status" -eq 0 ]
    checked
    touch "${BATS_TEST_TMPDIR}/since"
    push
    [ "$status" -eq 0 ]
    answered
    [ -z "$(find "${GUARD_CORPUS_CACHE}" -type f -newer "${BATS_TEST_TMPDIR}/since")" ]
}

@test "push memory: a private repository that took an object sends the push to the checks" {
    area_with_repository
    remembered
    sleep 1
    echo "anything" | git -C "${AREA}/repo" hash-object -w --stdin >/dev/null
    looks_again
}

# A repository of some hundred commits has every folder an object can go to: no folder is made for a new one.
@test "push memory: an object put in a folder that was there, or in a repository borrowed from, sends the push to the checks" {
    area_with_repository
    git init -q "${BATS_TEST_TMPDIR}/lender"
    mkdir -p "${AREA}/repo/.git/objects/"{0,1,2,3,4,5,6,7,8,9,a,b,c,d,e,f}{0,1,2,3,4,5,6,7,8,9,a,b,c,d,e,f} \
        "${BATS_TEST_TMPDIR}/lender/.git/objects/"{0,1,2,3,4,5,6,7,8,9,a,b,c,d,e,f}{0,1,2,3,4,5,6,7,8,9,a,b,c,d,e,f}
    printf '%s\n' "${BATS_TEST_TMPDIR}/lender/.git/objects" > "${AREA}/repo/.git/objects/info/alternates"
    remembered
    sleep 1
    echo "anything" | git -C "${AREA}/repo" hash-object -w --stdin >/dev/null
    looks_again
    push
    answered
    sleep 1
    echo "anything else" | git -C "${BATS_TEST_TMPDIR}/lender" hash-object -w --stdin >/dev/null
    looks_again
}

@test "push memory: nothing is answered where a private repository took an object while the checks ran" {
    area_with_repository
    while_the_checks_run "sleep 1; printf 'made meanwhile %s' \"\${RANDOM}\" | git -C '${AREA}/repo' hash-object -w --stdin >/dev/null"
    not_kept
}

# The mark reads the list a setting names from git's listing of the settings: the last value, through an include.
@test "push memory: a change of the word list a setting names sends the push to the checks" {
    printf '%s\n' "${SENTINEL}" > "${BATS_TEST_TMPDIR}/named.txt"
    printf '[guard]\n\twordlist = %s\n' "${BATS_TEST_TMPDIR}/named.txt" > "${BATS_TEST_TMPDIR}/included"
    git config guard.wordlist "${BATS_TEST_TMPDIR}/another.txt"
    git config include.path "${BATS_TEST_TMPDIR}/included"
    unset ANON_WORDS_FILE
    remembered
    printf '%s\n' "clean content" >> "${BATS_TEST_TMPDIR}/named.txt"
    push
    [ "$status" -ne 0 ]
}
