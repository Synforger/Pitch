#!/usr/bin/env bats
# Behavioural tests for same_files.py, run through pre-push: a pushed file the private side holds
# byte for byte, an image as much as a text, stops a push to a public repository.
#
# Every test builds its own area under $BATS_TEST_TMPDIR, so no operator document is ever read.

load ../../_internal/helpers

SENTENCE="the sleeve seam drifts four millimetres per wash cycle"
ZERO="0000000000000000000000000000000000000000"

setup() {
    setup_words
    CLIENT="${BATS_TEST_TMPDIR}/work/clients/acme"
    ASSETS="${CLIENT}/repos/assets"
    mkdir -p "${CLIENT}/received" "${GUARD_CONFIG_DIR}"
    printf 'client %s\n' "${CLIENT}" > "${GUARD_CONFIG_DIR}/areas.txt"
    export AREA_GUARD_STATE="${BATS_TEST_TMPDIR}/state/marks"
    RECORDS="${BATS_TEST_TMPDIR}/state/trials/same-files.jsonl"
    trials_say 'same-files stop'
    printf '# notes\n%s of the sample\n' "${SENTENCE}" > "${CLIENT}/received/notes.md"
    mk_png "${BATS_TEST_TMPDIR}/logo.png" 1
    private_repo
    hold "${BATS_TEST_TMPDIR}/logo.png" logo.png
    seed_visibility synforger/fixture-repo public
    mk_repo synforger
    git update-ref refs/remotes/origin/develop HEAD
}

# trials_say <line>... — the machine's setting of the checks on trial.
trials_say() {
    printf '%s\n' "$@" > "${GUARD_CONFIG_DIR}/trials.txt"
}

# mk_png <path> <shade> — a small one-colour PNG; another shade, other bytes.
mk_png() {
    python3 - "$1" "$2" <<'PY'
import struct, sys, zlib
def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
rows = b"".join(b"\0" + bytes([int(sys.argv[2])]) * 24 for _ in range(8))
open(sys.argv[1], "wb").write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0))
                              + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
PY
}

# private_repo — a repository of the client's, which hold() commits into.
private_repo() {
    git init -q "${ASSETS}"
    git -C "${ASSETS}" config user.email "${ALLOWED_EMAIL}"
    git -C "${ASSETS}" config user.name "Fixture"
    git -C "${ASSETS}" config commit.gpgsign false
}

# hold <file> <path in the private repository>
hold() {
    mkdir -p "$(dirname "${ASSETS}/$2")"
    cp "$1" "${ASSETS}/$2"
    (cd "${ASSETS}" && git add -f "$2" && commit_bypassing_hooks "add $2")
}

# send <file> <path> — the sending repository commits a copy of the file.
send() {
    mkdir -p "$(dirname "$2")"
    cp "$1" "$2"
    git add -f "$2"
    commit_bypassing_hooks "add a file"
}

# push [url] — pre-push over everything the current branch adds to the remote.
push() {
    run_pre_push_to "${1:-${SYNFORGER_URL}}" \
        "refs/heads/feature $(git rev-parse HEAD) refs/heads/feature ${ZERO}"
}

# refused <path> — the push was stopped for that file, and nothing says where the private side holds it.
refused() {
    [ "$status" -eq 1 ]
    [[ "$output" == *"same_files: a file on the private side has the same content as:"*"    $1"* ]]
    [[ "$output" != *"${CLIENT}"* ]]
}

passes() {
    [ "$status" -eq 0 ]
}

@test "same files: a logo a private repository holds stops the push to a public one" {
    send "${BATS_TEST_TMPDIR}/logo.png" site/logo.png
    push
    refused site/logo.png
}

@test "same files: the same image under another name stops the push" {
    send "${BATS_TEST_TMPDIR}/logo.png" decoration.dat
    push
    refused decoration.dat
}

@test "same files: an image a commit adds and a later one takes out stops the push" {
    send "${BATS_TEST_TMPDIR}/logo.png" draft.png
    git rm -q draft.png
    commit_bypassing_hooks "take it out"
    push
    refused draft.png
}

@test "same files: a push of two refs at once is stopped too" {
    send "${BATS_TEST_TMPDIR}/logo.png" logo.png
    head="$(git rev-parse HEAD)"
    run_pre_push_to "${SYNFORGER_URL}" "refs/heads/feature ${head} refs/heads/feature ${ZERO}" \
        "refs/heads/other ${head} refs/heads/other ${ZERO}"
    refused logo.png
}

@test "same files: a PDF outside any repository stops the push" {
    mk_pdf "${CLIENT}/received/report.pdf" "${SENTENCE}" flate
    send "${CLIENT}/received/report.pdf" paper.pdf
    push
    refused paper.pdf
}

@test "same files: a PDF a private repository does not track stops the push" {
    mk_pdf "${ASSETS}/untracked.pdf" "${SENTENCE}" flate
    send "${ASSETS}/untracked.pdf" paper.pdf
    push
    refused paper.pdf
}

@test "same files: a file git-lfs keeps out of the objects stops the push" {
    mk_png "${BATS_TEST_TMPDIR}/large.png" 6
    printf 'version https://git-lfs.github.com/spec/v1\n' > "${BATS_TEST_TMPDIR}/pointer"
    hold "${BATS_TEST_TMPDIR}/pointer" large.png
    cp "${BATS_TEST_TMPDIR}/large.png" "${ASSETS}/large.png"
    mkdir "${ASSETS}/.git/lfs"
    send "${BATS_TEST_TMPDIR}/large.png" large.png
    push
    refused large.png
}

@test "same files: a text file outside any repository stops the push" {
    printf 'a,b\n1,2\n' > "${CLIENT}/received/table.csv"
    send "${CLIENT}/received/table.csv" numbers.csv
    push
    refused numbers.csv
}

@test "same files: a document the scan cannot read stops the push too" {
    printf '%%PDF-1.4\nnot really a document\n' > "${CLIENT}/received/locked.pdf"
    send "${CLIENT}/received/locked.pdf" paper.pdf
    push
    refused paper.pdf
}

@test "same files: a copy in a vendored folder of a private repository is not the private side" {
    mk_png "${BATS_TEST_TMPDIR}/library.png" 5
    hold "${BATS_TEST_TMPDIR}/library.png" third_party/kit/library.png
    send "${BATS_TEST_TMPDIR}/library.png" library.png
    push
    passes
}

@test "same files: an image one byte apart, and an empty file, pass" {
    cp "${BATS_TEST_TMPDIR}/logo.png" near.png
    printf 'x' >> near.png
    : > "${BATS_TEST_TMPDIR}/empty"
    hold "${BATS_TEST_TMPDIR}/empty" empty
    send "${BATS_TEST_TMPDIR}/empty" nothing
    git add near.png
    commit_bypassing_hooks "add a near copy"
    push
    passes
}

@test "same files: a file a public repository of background.txt has on its remote passes, one only committed there does not" {
    kit="${BATS_TEST_TMPDIR}/public/kit"
    git init -q --bare "${BATS_TEST_TMPDIR}/remote.git"
    git clone -q "${BATS_TEST_TMPDIR}/remote.git" "${kit}" 2>/dev/null
    mk_png "${BATS_TEST_TMPDIR}/unpushed.png" 2
    hold "${BATS_TEST_TMPDIR}/unpushed.png" unpushed.png
    (cd "${kit}" && git config user.email "${ALLOWED_EMAIL}" && git config user.name "Fixture" \
        && git config commit.gpgsign false && cp "${BATS_TEST_TMPDIR}/logo.png" . && git add . \
        && commit_bypassing_hooks "add the logo" && git -c core.hooksPath=/dev/null push -q origin HEAD \
        && git remote set-head origin -a >/dev/null && cp "${BATS_TEST_TMPDIR}/unpushed.png" . && git add . \
        && commit_bypassing_hooks "add another")
    printf 'published %s\n' "${BATS_TEST_TMPDIR}/public" > "${GUARD_CONFIG_DIR}/background.txt"
    send "${BATS_TEST_TMPDIR}/logo.png" logo.png
    push
    passes
    send "${BATS_TEST_TMPDIR}/unpushed.png" unpushed.png
    push
    refused unpushed.png
    [[ "$output" != *"    logo.png"* ]]
}

@test "same files: a private repository of the area takes its own files, one outside the area does not" {
    send "${BATS_TEST_TMPDIR}/logo.png" logo.png
    seed_visibility synforger/fixture-repo private
    push
    refused logo.png
    printf 'repo:synforger/fixture-repo client\n' > "${GUARD_CONFIG_DIR}/destinations.txt"
    push
    passes
}

@test "same files: an ignored folder, a license text and a sentence allow.txt names pass" {
    mk_png "${BATS_TEST_TMPDIR}/corpus.png" 3
    hold "${BATS_TEST_TMPDIR}/corpus.png" outside-data/sample.png
    printf '%s\n' "${ASSETS}/outside-data" > "${GUARD_CONFIG_DIR}/ignore.txt"
    printf 'Permission is granted.\n' > "${BATS_TEST_TMPDIR}/LICENSE"
    hold "${BATS_TEST_TMPDIR}/LICENSE" LICENSE
    printf '%s\n' "${SENTENCE}" > "${CLIENT}/received/line.txt"
    printf '%s\n' "${SENTENCE}" > "${GUARD_CONFIG_DIR}/allow.txt"
    send "${BATS_TEST_TMPDIR}/corpus.png" sample.png
    send "${BATS_TEST_TMPDIR}/LICENSE" LICENSE
    send "${CLIENT}/received/line.txt" line.txt
    push
    passes
}

@test "same files: a copy in an _exempt folder inside the area is not the private side" {
    send "${BATS_TEST_TMPDIR}/logo.png" logo.png
    push
    refused logo.png
    printf '_exempt %s\n' "${ASSETS}" >> "${GUARD_CONFIG_DIR}/areas.txt"
    push
    passes
}

@test "same files: a work tree of the sending repository put inside the area does not make its own files private" {
    git worktree add -q "${CLIENT}/repos/borrowed" -b borrowed 2>/dev/null
    mk_png "${BATS_TEST_TMPDIR}/fresh.png" 4
    send "${BATS_TEST_TMPDIR}/fresh.png" fresh.png
    push
    passes
}

@test "same files: a private repository git cannot read refuses the push, naming nothing of it" {
    send "${BATS_TEST_TMPDIR}/logo.png" logo.png
    rm "${ASSETS}/.git/HEAD"
    push
    [ "$status" -eq 1 ]
    [[ "$output" == *"same_files: could not compare (CalledProcessError"* ]]
    [[ "$output" != *"${CLIENT}"* ]]
}

@test "same files: the private repositories are asked side by side" {
    local second="${CLIENT}/repos/second"
    git init -q "${second}"
    # a git that answers a question about a repository's objects only once another such question is open
    mkdir -p "${BATS_TEST_TMPDIR}/meet" "${BATS_TEST_TMPDIR}/bin"
    printf '%s\n' '#!/bin/sh' 'case "$*" in *--git-dir=*--batch-check*)' \
        "    : > \"${BATS_TEST_TMPDIR}/meet/\$\$\"" '    n=0' \
        "    while [ \"\$(ls \"${BATS_TEST_TMPDIR}/meet\" | wc -l)\" -lt 2 ]; do" \
        '        n=$((n + 1)); [ "$n" -lt 40 ] || exit 9; sleep 0.1' '    done ;;' 'esac' \
        "exec \"$(command -v git)\" \"\$@\"" > "${BATS_TEST_TMPDIR}/bin/git"
    chmod +x "${BATS_TEST_TMPDIR}/bin/git"
    send "${BATS_TEST_TMPDIR}/logo.png" site/logo.png
    PATH="${BATS_TEST_TMPDIR}/bin:${PATH}" push
    refused site/logo.png
}

# --- on trial: trials.txt says whether this machine stops or only records ------

ONLY_RECORDS="same_files: this machine only records this check (trials.txt): the push goes on"

# recorded <jq filter> — one line of record, and the filter holds of it.
recorded() {
    [ "$(grep -c . "${RECORDS}")" -eq 1 ]
    jq -e "$1" "${RECORDS}" > /dev/null
}

# nothing_of_the_private_side — neither the screen nor the record names the area, its repository or a path of it.
nothing_of_the_private_side() {
    local word
    for word in "${CLIENT}" work/clients acme assets received; do
        [[ "$output" != *"${word}"* ]]
        [ "$(grep -cF -- "${word}" "${RECORDS}")" -eq 0 ]
    done
}

# records_only — the push went, said the file and that this machine only records, and left one line.
records_only() {
    passes
    [[ "$output" == *"    site/logo.png"* ]]
    [[ "$output" == *"${ONLY_RECORDS}"* ]]
    recorded '.answer == "stop" and .hits == 1 and .paths == ["site/logo.png"] and .error == null and .seconds >= 0'
    nothing_of_the_private_side
}

@test "same files on trial: set to stop, the push is refused and leaves its line" {
    send "${BATS_TEST_TMPDIR}/logo.png" site/logo.png
    push
    refused site/logo.png
    [[ "$output" != *"${ONLY_RECORDS}"* ]]
    recorded '.answer == "stop" and .hits == 1 and .paths == ["site/logo.png"]'
    nothing_of_the_private_side
}

@test "same files on trial: set to record, the push goes and leaves its line" {
    trials_say '# a machine that has not counted yet' '' 'same-files record'
    send "${BATS_TEST_TMPDIR}/logo.png" site/logo.png
    push
    records_only
}

@test "same files on trial: with no line for the check, and with no file, it records only" {
    trials_say '# nothing set'
    send "${BATS_TEST_TMPDIR}/logo.png" site/logo.png
    push
    records_only
    rm "${GUARD_CONFIG_DIR}/trials.txt" "${RECORDS}"
    push
    records_only
}

@test "same files on trial: a setting that cannot be taken as written stops the push, and says why in one line" {
    trials_say 'same-files record' 'secret-scan record'
    send "${BATS_TEST_TMPDIR}/logo.png" site/logo.png
    push
    refused site/logo.png
    [ "$(grep -c "trials.txt: line 2 names no check on trial, so every check on trial stops" <<< "$output")" -eq 1 ]
    [[ "$output" != *"secret-scan"* ]]
}

@test "same files on trial: a push that cannot be compared is refused when set to stop, and goes when recording" {
    send "${BATS_TEST_TMPDIR}/logo.png" logo.png
    rm "${ASSETS}/.git/HEAD"
    push
    [ "$status" -eq 1 ]
    [[ "$output" == *"same_files: could not compare (CalledProcessError"*"the push is refused"* ]]
    recorded '.answer == "unknown" and .hits == 0 and .error == "CalledProcessError"'
    rm "${RECORDS}"
    trials_say 'same-files record'
    push
    passes
    [[ "$output" == *"same_files: could not compare (CalledProcessError"*"the push goes on"* ]]
    recorded '.answer == "unknown" and .error == "CalledProcessError"'
    nothing_of_the_private_side
}

@test "same files on trial: a push judged over all refs and again ref by ref leaves one line" {
    send "${BATS_TEST_TMPDIR}/logo.png" logo.png
    head="$(git rev-parse HEAD)"
    run_pre_push_to "${SYNFORGER_URL}" "refs/heads/feature ${head} refs/heads/feature ${ZERO}" \
        "refs/heads/other ${head} refs/heads/other ${ZERO}"
    refused logo.png
    recorded '.answer == "stop" and .hits == 1 and .paths == ["logo.png"]'
}

@test "same files on trial: a record that cannot be written stops nothing" {
    trials_say 'same-files record'
    mkdir -p "${BATS_TEST_TMPDIR}/state"
    : > "${BATS_TEST_TMPDIR}/state/trials"
    send "${BATS_TEST_TMPDIR}/logo.png" logo.png
    push
    passes
    [[ "$output" == *"same_files: the trial's record could not be written ("* ]]
    trials_say 'same-files stop'
    push
    refused logo.png
}

@test "same files: the folders that hold a repository are told alike, asked one by one or side by side" {
    run python3 - "${GUARD_ROOT}/scanners/corpus/_internal" "${BATS_TEST_TMPDIR}" <<'PY'
import os
import sys

sys.path.insert(0, sys.argv[1])
import repository_stores

folders = [os.path.join(sys.argv[2], f"f{number}") for number in range(40)]
for number, folder in enumerate(folders):
    os.makedirs(os.path.join(folder, ".git") if number % 7 == 0 else folder)
expected = [folder for number, folder in enumerate(folders) if number % 7 == 0]
for alone in (len(folders), 0):
    repository_stores.FOLDERS_ASKED_ALONE = alone
    assert sorted(repository_stores.holding_git(folders)) == sorted(expected), alone
PY
    printf '%s\n' "${output}"
    [ "$status" -eq 0 ]
}
