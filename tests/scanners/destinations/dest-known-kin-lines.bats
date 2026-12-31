#!/usr/bin/env bats
# scanners/destinations/dest-known.py (`kin`) through corpus-scan.py --range and anon-audit-deep.sh --range: of a commit
# a remote of the destination's boundary holds under another hash (a history cut out of it) a line it adds that the
# original adds too is not compared with the areas' documents, nor word-scanned; its text and its author and committer
# are not word-scanned either. A line the cut made new, and a commit no declared remote holds, still are.
# The remote is a bare repository of the test folder that an `ssh` first in PATH serves; the areas are the fixtures
# shared with the corpus-scan test files. What pre-push does is `kin` once and GUARD_DEST_KIN handed to the checks.

load ../../_internal/helpers
load ../corpus/_internal/corpus-scan

SCAN="${GUARD_ROOT}/scanners/corpus/corpus-scan.py"
NEW_COMPANY_TEXT="the cutting rig is serviced before the weekly planning round"

# cut_commit <tree> <parent> — the commit a colleague's history cut out of `lib` carries: who, when and what are
# fixed, so the same arguments with another tree are the same commit under a new hash.
# CUT_NAME names the author and committer, CUT_MESSAGE the text.
cut_commit() {
    GIT_AUTHOR_NAME="${CUT_NAME:-Colleague}" GIT_AUTHOR_EMAIL=colleague@example.com GIT_AUTHOR_DATE="1700000000 +0900" \
        GIT_COMMITTER_NAME="${CUT_NAME:-Colleague}" GIT_COMMITTER_EMAIL=colleague@example.com GIT_COMMITTER_DATE="1700000100 +0900" \
        git commit-tree "$1" -p "$2" -m "${CUT_MESSAGE:-feat: shared notes}"
}

# tree_of <path> <text>... — the tree of the seed plus a file <path> of the given lines.
tree_of() {
    local path="$1"
    shift
    mkdir -p "$(dirname "${path}")"
    printf '%s\n' "$@" > "${path}"
    git add "${path}"
    git write-tree
    git rm -q --cached "${path}"
    rm -f "${path}"
}

# kin_remote <slug> <destinations> — the destination is acme/app, cloned nowhere; a remote `lib` of <slug> holds
# the colleague's commit `${held}` (it adds the company's sentence, or ${HELD_TEXT}) in a bare repository an `ssh` serves. Sets seed
# and held, at HELD_PATH (shared.txt). <destinations> is the content of destinations.txt.
kin_remote() {
    printf '%s\n' "$2" > "${GUARD_CONFIG_DIR}/destinations.txt"
    seed_visibility acme/app private
    seed_visibility "$1" private
    mk_clone_at "${BATS_TEST_TMPDIR}/outside/app" acme/app
    seed="$(git rev-parse HEAD)"
    bare="${BATS_TEST_TMPDIR}/lib.git"
    git init -q --bare "${bare}"
    mkdir -p "${BATS_TEST_TMPDIR}/bin"
    printf '#!/bin/sh\ncase "$*" in *%s*) exec "%s/git-upload-pack" "%s" ;; *) exit 1 ;; esac\n' \
        "$1" "$(git --exec-path)" "${bare}" > "${BATS_TEST_TMPDIR}/bin/ssh"
    chmod +x "${BATS_TEST_TMPDIR}/bin/ssh"
    export PATH="${BATS_TEST_TMPDIR}/bin:${PATH}"
    held="$(cut_commit "$(tree_of "${HELD_PATH:-shared.txt}" "${HELD_TEXT:-${COMPANY_TEXT}}")" "${seed}")"
    git -c core.hooksPath=/dev/null push -q "${bare}" "${held}:refs/heads/develop"
    git remote add lib "git@github.com:$1.git"
}

# ask_kin <rev> — what pre-push does for a rewrite: `kin` once over what <rev> sends, and the file's path
# handed to the checks as GUARD_DEST_KIN.
ask_kin() {
    GUARD_DEST_KIN="$(python3 "${GUARD_ROOT}/scanners/destinations/dest-known.py" kin git@github.com:acme/app.git "${seed}..$1")"
    export GUARD_DEST_KIN
}

# scan_sent <rev> — the scan of what a push of <rev> to the destination sends.
scan_sent() {
    ask_kin "$1"
    run python3 "${SCAN}" --range "${seed}..$1" --dest git@github.com:acme/app.git
}

# audit_sent <rev> — the deep audit of what a push of <rev> to the destination sends.
audit_sent() {
    ask_kin "$1"
    run bash "${GUARD_ROOT}/scanners/words/anon-audit-deep.sh" --range "${seed}..$1" --dest git@github.com:acme/app.git
}

# word_cut <tree-lines...> — the cut of the held commit that carries the word in its line, its text and its author
# (set before kin_remote through HELD_TEXT, CUT_NAME and CUT_MESSAGE), with <tree-lines> as the file's lines.
word_cut() {
    cut_commit "$(tree_of notes/shared.txt "$@")" "${seed}"
}

# word_original — what a remote of the boundary holds that the deep audit would count three times (a line, a text,
# an author), as the word of the list.
word_original() {
    HELD_TEXT="shared ${SENTINEL} notes"
    CUT_NAME="Colleague ${SENTINEL}"
    CUT_MESSAGE="feat: ${SENTINEL} notes"
    export CUT_NAME CUT_MESSAGE
}

@test "dest-known: a commit cut out of one a remote of the boundary holds adds no line the boundary's own document holds" {
    kin_remote acme/lib $'repo:acme/* client'
    cut="$(cut_commit "$(tree_of notes/shared.txt "${COMPANY_TEXT}")" "${seed}")"
    [ "${cut}" != "${held}" ]
    scan_sent "${cut}"
    [ "$status" -eq 0 ]
    [[ "$output" == *"1 lines a remote of the destination's boundary already holds"* ]]
}

@test "dest-known: a line the cut made new is compared, though the commit holds the others" {
    kin_remote acme/lib $'repo:acme/* client'
    printf '%s\n' "${NEW_COMPANY_TEXT}" >> "${WORK}/meetings/plan.md"
    cut="$(cut_commit "$(tree_of notes/shared.txt "${COMPANY_TEXT}" "${NEW_COMPANY_TEXT}")" "${seed}")"
    scan_sent "${cut}"
    [ "$status" -eq 1 ]
    [[ "$output" == *"company text"* ]]
    [[ "$output" == *"${NEW_COMPANY_TEXT:0:30}"* ]]
    [[ "$output" != *"${COMPANY_TEXT:0:30}"* ]]
}

# A folder name of the word list that the original commit touches too: the boundary holds the path already.
# patch_paths <rev> — the paths the patch of a push of <rev> lists.
patch_paths() {
    ask_kin "$1"
    run python3 "${GUARD_ROOT}/scanners/destinations/dest-known.py" patch "" "${seed}..$1"
}

@test "dest-known: a path the original commit touches too is not listed nor word-scanned, and a path the cut made is" {
    kin_remote acme/lib $'repo:acme/* client'
    printf '%s\n' "${SENTINEL}" >> "${ANON_WORDS_FILE}"
    renamed="$(cut_commit "$(tree_of "${SENTINEL}/shared.txt" "${COMPANY_TEXT}")" "${seed}")"
    patch_paths "${renamed}"
    [[ "$output" == *"+++ b/${SENTINEL}/shared.txt"* ]]        # the original has no such path
    audit_sent "${renamed}"
    [ "$status" -eq 1 ]
}

@test "dest-known: a path both the cut and the original touch is neither listed nor word-scanned" {
    HELD_PATH="${SENTINEL}/shared.txt"
    kin_remote acme/lib $'repo:acme/* client'
    cut="$(cut_commit "$(tree_of "${SENTINEL}/shared.txt" "${COMPANY_TEXT}")" "${seed}")"
    [ "${cut}" = "${held}" ] && cut="$(cut_commit "$(tree_of "${SENTINEL}/shared.txt" "${COMPANY_TEXT}" "more")" "${seed}")"
    patch_paths "${cut}"
    [ "$status" -eq 0 ]
    [[ "$output" != *"+++ b/"* ]]
    audit_sent "${cut}"
    [ "$status" -eq 0 ]
}

@test "dest-known: a public destination lists and word-scans a path the original touches" {
    HELD_PATH="${SENTINEL}/shared.txt"
    kin_remote acme/lib $'repo:acme/* client'
    seed_visibility acme/app public
    cut="$(cut_commit "$(tree_of "${SENTINEL}/shared.txt" "${COMPANY_TEXT}")" "${seed}")"
    patch_paths "${cut}"
    [[ "$output" == *"+++ b/${SENTINEL}/shared.txt"* ]]
    audit_sent "${cut}"
    [ "$status" -eq 1 ]
}

@test "dest-known: a commit only a remote declared outside holds is compared" {
    kin_remote acme/lib $'repo:acme/app client\nrepo:acme/lib outside'
    cut="$(cut_commit "$(tree_of notes/shared.txt "${COMPANY_TEXT}")" "${seed}")"
    scan_sent "${cut}"
    [ "$status" -eq 1 ]
    [[ "$output" == *"company text"* ]]
}

@test "dest-known: a commit only a remote declared nowhere holds is compared" {
    kin_remote other/lib $'repo:acme/* client'
    cut="$(cut_commit "$(tree_of notes/shared.txt "${COMPANY_TEXT}")" "${seed}")"
    scan_sent "${cut}"
    [ "$status" -eq 1 ]
    [[ "$output" == *"company text"* ]]
}

@test "dest-known: a remote of the boundary that does not answer leaves every line compared" {
    kin_remote acme/lib $'repo:acme/* client'
    printf '#!/bin/sh\nexit 1\n' > "${BATS_TEST_TMPDIR}/bin/ssh"
    cut="$(cut_commit "$(tree_of notes/shared.txt "${COMPANY_TEXT}")" "${seed}")"
    scan_sent "${cut}"
    [ "$status" -eq 1 ]
    [[ "$output" == *"company text"* ]]
}

@test "dest-known: a remote of the boundary that does not answer is named, and one that answers is not" {
    kin_remote acme/lib $'repo:acme/* client'
    cut="$(cut_commit "$(tree_of notes/shared.txt "${COMPANY_TEXT}")" "${seed}")"
    run python3 "${GUARD_ROOT}/scanners/destinations/dest-known.py" kin git@github.com:acme/app.git "${seed}..${cut}"
    [ "$status" -eq 0 ]
    [[ "$output" != *"acme/lib.git, a remote of the destination's boundary, did not answer"* ]]
    printf '#!/bin/sh\necho "ERROR: Repository not found." >&2\necho "and the rest of the message" >&2\nexit 1\n' \
        > "${BATS_TEST_TMPDIR}/bin/ssh"
    run python3 "${GUARD_ROOT}/scanners/destinations/dest-known.py" kin git@github.com:acme/app.git "${seed}..${cut}"
    [ "$status" -eq 0 ]
    [[ "$output" == *"git@github.com:acme/lib.git, a remote of the destination's boundary, did not answer git ls-remote"* ]]
    [[ "$output" == *"ERROR: Repository not found."* ]]
    [[ "$output" == *"every line, text and author is judged"* ]]
}

@test "dest-known: the deep audit counts no word of a commit a remote of the boundary holds, in its lines, text or author" {
    word_original
    kin_remote acme/lib $'repo:acme/* client'
    cut="$(word_cut "${HELD_TEXT}")"
    audit_sent "${cut}"
    [ "$status" -eq 0 ]
    [[ "$output" != *"hit(s)"* ]]
}

@test "dest-known: the deep audit counts a word the cut added, though the commit's text and author are the original's" {
    word_original
    kin_remote acme/lib $'repo:acme/* client'
    cut="$(word_cut "${HELD_TEXT}" "new ${SENTINEL} line")"
    audit_sent "${cut}"
    [ "$status" -eq 1 ]
    [[ "$output" == *"git history blob: 1 hit(s)"* ]]
    [[ "$output" != *"commit messages: 1 hit(s)"* ]]
    [[ "$output" != *"author/committer: 1 hit(s)"* ]]
}

@test "dest-known: the deep audit counts every word of a commit only a remote declared outside or nowhere holds" {
    word_original
    for declared in $'repo:acme/app client\nrepo:acme/lib outside' $'repo:acme/app client'; do
        # each pass builds the destination's clone and the remote anew
        cd "${BATS_TEST_TMPDIR}" && rm -rf "${BATS_TEST_TMPDIR}/outside" "${BATS_TEST_TMPDIR}/lib.git"
        kin_remote acme/lib "${declared}"
        cut="$(word_cut "${HELD_TEXT}")"
        audit_sent "${cut}"
        [ "$status" -eq 1 ]
        [[ "$output" == *"git history blob: 1 hit(s)"* ]]
        [[ "$output" == *"commit messages: 1 hit(s)"* ]]
        [[ "$output" == *"author/committer: 1 hit(s)"* ]]
    done
}

@test "dest-known: the deep audit of a public destination counts the line, text and author a remote of the boundary holds" {
    word_original
    kin_remote acme/lib $'repo:acme/* client'
    seed_visibility acme/app public
    cut="$(word_cut "${HELD_TEXT}")"
    audit_sent "${cut}"
    [ "$status" -eq 1 ]
    [[ "$output" == *"git history blob: 1 hit(s)"* ]]
    [[ "$output" == *"commit messages: 1 hit(s)"* ]]
    [[ "$output" == *"author/committer: 1 hit(s)"* ]]
}

@test "dest-known: a file GUARD_DEST_KIN names that cannot be read leaves out nothing, and says so" {
    word_original
    kin_remote acme/lib $'repo:acme/* client'
    cut="$(word_cut "${HELD_TEXT}")"
    ask_kin "${cut}"
    printf 'not json' > "${GUARD_DEST_KIN}"
    run bash "${GUARD_ROOT}/scanners/words/anon-audit-deep.sh" --range "${seed}..${cut}" --dest git@github.com:acme/app.git
    [ "$status" -eq 1 ]
    [[ "$output" == *"cannot be read: nothing is left out"* ]]
    [[ "$output" == *"git history blob: 1 hit(s)"* ]]
}

@test "dest-known: a rewrite asks the remotes once for every check, and the identity check asks for itself only without the file" {
    kin_remote acme/lib $'repo:acme/* client'
    log="${BATS_TEST_TMPDIR}/asked"
    # only the question to acme/lib is answered and counted: the destination itself is asked too, and has nothing
    printf '#!/bin/sh\ncase "$*" in *acme/lib*) echo asked >> "%s"; exec "%s/git-upload-pack" "%s" ;; *) exit 1 ;; esac\n' \
        "${log}" "$(git --exec-path)" "${bare}" > "${BATS_TEST_TMPDIR}/bin/ssh"
    cut="$(cut_commit "$(tree_of notes/shared.txt "${COMPANY_TEXT}")" "${seed}")"
    # a rewrite: one question, and the identity check reads the answer's file and asks no more
    ask_kin "${cut}"
    [ "$(wc -l < "${log}")" -eq 1 ]
    run python3 "${GUARD_ROOT}/scanners/destinations/dest-known.py" addresses "" git@github.com:acme/app.git "${seed}..${cut}"
    [ "$status" -eq 0 ]
    [ "$(wc -l < "${log}")" -eq 1 ]
    # without the file the identity check asks for itself, as it did before
    unset GUARD_DEST_KIN
    run python3 "${GUARD_ROOT}/scanners/destinations/dest-known.py" addresses "" git@github.com:acme/app.git "${seed}..${cut}"
    [ "$(wc -l < "${log}")" -eq 2 ]
}

# push_cut <cut> <remote sha> — pre-push of <cut> as the destination's ref, from where the remote says it stands.
push_cut() {
    run bash -c "printf 'refs/heads/x %s refs/heads/x %s\n' '$1' '$2' | bash '${GUARD_ROOT}/git-hooks/pre-push' origin git@github.com:acme/app.git"
}

# noted_ssh <slug> — an ssh that notes the address of every question in ${ASKED} and answers those for <slug> with
# the bare repository.
noted_ssh() {
    ASKED="${BATS_TEST_TMPDIR}/asked"
    : > "${ASKED}"
    printf '#!/bin/sh\necho "$*" >> "%s"\ncase "$*" in *%s*) exec "%s/git-upload-pack" "%s" ;; *) exit 1 ;; esac\n' \
        "${ASKED}" "$1" "$(git --exec-path)" "${bare}" > "${BATS_TEST_TMPDIR}/bin/ssh"
}

# plain_commit — a commit of this machine's own on the seed that adds a line no document holds; prints it.
plain_commit() {
    git config user.email "${ALLOWED_EMAIL}"
    printf 'nothing shared\n' > plain.txt
    git add plain.txt
    commit_bypassing_hooks "add a plain line"
    git rev-parse HEAD
}

# A history cut out of another, sent in pieces: after the first, a push only goes further.
@test "dest-known: with another remote in the boundary, a push that only goes further asks ahead of the checks" {
    kin_remote acme/lib $'repo:acme/* client'
    noted_ssh acme/lib
    cut="$(cut_commit "$(tree_of notes/shared.txt "${COMPANY_TEXT}")" "${seed}")"
    push_cut "${cut}" "${seed}"
    [ "$status" -eq 0 ] || { echo "${output}"; return 1; }
    [[ "$output" == *"1 lines a remote of the destination's boundary already holds"* ]]
    [[ "$output" != *"judging it again"* ]]
    [ "$(grep -c acme/lib "${ASKED}")" -eq 1 ]
}

@test "dest-known: a line the cut made new still refuses a push that only goes further" {
    kin_remote acme/lib $'repo:acme/* client'
    printf '%s\n' "${NEW_COMPANY_TEXT}" >> "${WORK}/meetings/plan.md"
    cut="$(cut_commit "$(tree_of notes/shared.txt "${COMPANY_TEXT}" "${NEW_COMPANY_TEXT}")" "${seed}")"
    push_cut "${cut}" "${seed}"
    [ "$status" -eq 1 ]
}

@test "dest-known: a whole file the cut made new refuses the push, at a path the original has too" {
    kin_remote acme/lib $'repo:acme/* client'
    printf 'same-files stop\n' > "${GUARD_CONFIG_DIR}/trials.txt"
    # too short to be compared as text: only the comparison of whole files tells it
    printf 'a,b\n1,2\n' > "${WORK}/meetings/table.csv"
    cut="$(cut_commit "$(tree_of shared.txt 'a,b' '1,2')" "${seed}")"
    push_cut "${cut}" "${seed}"
    [ "$status" -eq 1 ]
    [[ "$output" == *"same_files: a file on the private side has the same content as:"*"    shared.txt"* ]]
}

@test "dest-known: with no other remote in the boundary, a push that only goes further puts no question" {
    kin_remote acme/lib $'repo:acme/far outside\nrepo:acme/* client'
    noted_ssh acme/lib
    head="$(plain_commit)"
    git remote remove lib
    push_cut "${head}" "${seed}"
    [ "$status" -eq 0 ] || { echo "${output}"; return 1; }
    [ ! -s "${ASKED}" ] || { cat "${ASKED}"; return 1; }
    # nor for a remote the settings put outside every boundary
    git remote add far git@github.com:acme/far.git
    push_cut "${head}" "${seed}"
    [ "$status" -eq 0 ] || { echo "${output}"; return 1; }
    [ ! -s "${ASKED}" ] || { cat "${ASKED}"; return 1; }
}

@test "dest-known: a push refused with no other remote to ask ahead is judged again without what the destination holds" {
    kin_remote acme/lib $'repo:acme/* client'
    noted_ssh acme/app
    git remote remove lib
    cut="$(cut_commit "$(tree_of notes/shared.txt "${COMPANY_TEXT}")" "${seed}")"
    push_cut "${cut}" "${seed}"
    [ "$status" -eq 0 ] || { echo "${output}"; return 1; }
    [[ "$output" == *"holds 1 commits of refs/heads/x under another hash: judging it again without their 1 lines and 0 paths"* ]]
}

@test "dest-known: a question ahead that gets no answer leaves every line judged, and refuses nothing by itself" {
    kin_remote acme/lib $'repo:acme/* client'
    noted_ssh nobody/at-all
    head="$(plain_commit)"
    push_cut "${head}" "${seed}"
    [ "$status" -eq 0 ] || { echo "${output}"; return 1; }
    cut="$(cut_commit "$(tree_of notes/shared.txt "${COMPANY_TEXT}")" "${seed}")"
    push_cut "${cut}" "${seed}"
    [ "$status" -eq 1 ]
}

@test "dest-known: a public destination compares every line, whatever repo: line puts it in the boundary" {
    kin_remote acme/lib $'repo:acme/* client'
    seed_visibility acme/app public
    cut="$(cut_commit "$(tree_of notes/shared.txt "${COMPANY_TEXT}")" "${seed}")"
    scan_sent "${cut}"
    [ "$status" -eq 1 ]
    [[ "$output" == *"company text"* ]]
}

# asked_of <rev> — `kin` over what <rev> sends; sets left (how many commits it matched) and said (its stderr).
asked_of() {
    local answer
    answer="$(python3 "${GUARD_ROOT}/scanners/destinations/dest-known.py" kin git@github.com:acme/app.git "${seed}..$1" \
        2> "${BATS_TEST_TMPDIR}/said")"
    left="$(python3 -c 'import json, sys; print(len(json.load(open(sys.argv[1]))))' "${answer}")"
    said="$(cat "${BATS_TEST_TMPDIR}/said")"
    rm -f "${answer}"
}

@test "dest-known: a destination GitHub does not say is private leaves nothing out and says so, a public one is silent" {
    kin_remote acme/lib $'repo:acme/* client'
    cut="$(cut_commit "$(tree_of notes/shared.txt "${COMPANY_TEXT}")" "${seed}")"
    seed_visibility acme/app unknown
    asked_of "${cut}"
    [ "${left}" -eq 0 ]
    [[ "${said}" == *"could not tell whether git@github.com:acme/app.git is private"* ]] || { echo "${said}"; return 1; }
    seed_visibility acme/app public
    asked_of "${cut}"
    [ "${left}" -eq 0 ]
    [[ "${said}" != *"could not tell"* ]]
    seed_visibility acme/app private
    asked_of "${cut}"
    [ "${left}" -eq 1 ]
    [[ "${said}" != *"could not tell"* ]]
}

@test "dest-known: the identity check takes no author of a remote of the boundary for a public destination" {
    kin_remote acme/lib $'repo:acme/* client'
    cut="$(cut_commit "$(tree_of notes/shared.txt "${COMPANY_TEXT}")" "${seed}")"
    run python3 "${GUARD_ROOT}/scanners/destinations/dest-known.py" addresses "" git@github.com:acme/app.git "${seed}..${cut}"
    [ "$status" -eq 0 ]
    [[ "$output" != *"colleague@example.com"* ]]
    seed_visibility acme/app public
    run python3 "${GUARD_ROOT}/scanners/destinations/dest-known.py" addresses "" git@github.com:acme/app.git "${seed}..${cut}"
    [ "$status" -eq 0 ]
    [[ "$output" == *"colleague@example.com"* ]]
}

# capped_git <bytes> — a `git` first in PATH that refuses an argument list longer than <bytes>, the way the system
# refuses one longer than ARG_MAX.
capped_git() {
    local real
    real="$(command -v git)"
    printf '#!/bin/sh\n[ "$(printf "%%s " "$@" | wc -c)" -le %s ] || { echo "Argument list too long" >&2; exit 126; }\nexec "%s" "$@"\n' \
        "$1" "${real}" > "${BATS_TEST_TMPDIR}/bin/git"
    chmod +x "${BATS_TEST_TMPDIR}/bin/git"
}

@test "dest-known: the commits of a long history go to git on its input, not in its argument list" {
    kin_remote acme/lib $'repo:acme/* client'
    held_tree="$(git rev-parse "${held}^{tree}")"
    tree="$(tree_of notes/shared.txt "${COMPANY_TEXT}")"
    original="${held}" cut="$(cut_commit "${tree}" "${seed}")"
    for i in $(seq 1 60); do
        original="$(CUT_MESSAGE="part ${i}" cut_commit "${held_tree}" "${original}")"
        cut="$(CUT_MESSAGE="part ${i}" cut_commit "${tree}" "${cut}")"
        printf 'create refs/tags/t%s %s\n' "${i}" "${original}" >> "${BATS_TEST_TMPDIR}/tags"
    done
    git -c core.hooksPath=/dev/null push -q "${bare}" "${original}:refs/heads/develop"
    git -C "${bare}" update-ref --stdin < "${BATS_TEST_TMPDIR}/tags"
    # 61 numbers of 40 digits each: the tips the remote reports, and the originals of what is sent
    capped_git 2000
    ask_kin "${cut}"
    [ "$(python3 -c 'import json, sys; print(len(json.load(open(sys.argv[1]))))' "${GUARD_DEST_KIN}")" -eq 61 ]
    unset GUARD_DEST_KIN
    run python3 "${GUARD_ROOT}/scanners/destinations/dest-known.py" addresses "" git@github.com:acme/app.git "${seed}..${cut}"
    [ "$status" -eq 0 ] || { echo "${output}"; return 1; }
    [[ "$output" != *"colleague@example.com"* ]]
}
