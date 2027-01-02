#!/usr/bin/env bats
# scanners/destinations/dest-known.py (`patch`) — what the checks of a push are handed of a commit: the name of
# every file it leaves changed and every line it adds, whatever bytes the name or the line holds.

load ../../_internal/helpers

DEST_KNOWN="${GUARD_ROOT}/scanners/destinations/dest-known.py"

setup() {
    setup_words
    mk_repo other
    BASE="$(git rev-parse HEAD)"
}

# commit_all <message> — commit everything in the work tree past the hooks.
commit_all() {
    git add -A
    commit_bypassing_hooks "$1"
}

# sent — the patch of what the commits after the seed send, in ${output}.
sent() {
    run python3 "${DEST_KNOWN}" patch "" "${BASE}..HEAD"
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
}

# listed <line> — the patch holds exactly this line.
listed() {
    grep -qxF -- "$1" <<< "${output}" || { echo "not listed: $1"; echo "${output}" | cat -v; return 1; }
}

# not_listed <text> — no line of the patch holds this text.
not_listed() {
    ! grep -qF -- "$1" <<< "${output}" || { echo "listed: $1"; echo "${output}" | cat -v; return 1; }
}

@test "patch: a binary file, an empty file and a renamed file are listed by name" {
    echo "moved as it is" > before.txt && commit_all "add a file"
    BASE="$(git rev-parse HEAD)"
    printf '\0\1\2' > picture.png
    : > empty.docx
    git mv before.txt after.txt
    commit_all "a picture, an empty file, a rename"
    sent
    listed "+++ b/picture.png"
    listed "+++ b/empty.docx"
    listed "+++ b/after.txt"
}

@test "patch: a name git writes in quotes is listed as it is" {
    echo "x" > 'a "quoted" name.txt'
    commit_all "a quoted name"
    sent
    listed '+++ b/a "quoted" name.txt'
}

@test "patch: the name of a deleted file is not listed, so the commit that removes it can be sent" {
    echo "x" > "${SENTINEL}.png" && commit_all "add"
    BASE="$(git rev-parse HEAD)"
    git rm -q "${SENTINEL}.png" && commit_bypassing_hooks "remove"
    sent
    not_listed "${SENTINEL}"
}

@test "patch: what follows a carriage return or a line separator in an added line is listed" {
    printf 'first\rafter-return\nsecond\xe2\x80\xa8after-separator\n' > notes.txt
    commit_all "breaks inside lines"
    sent
    listed "+first"
    listed "+after-return"
    listed "+second"
    listed "+after-separator"
}

@test "patch: a file with CRLF line ends gives each line once, without the return" {
    printf 'alpha\r\nbeta\r\n' > crlf.txt
    commit_all "crlf"
    sent
    listed "+alpha"
    listed "+beta"
    [ "$(grep -c '^+[^+]' <<< "${output}")" -eq 2 ] || { echo "${output}" | cat -v; return 1; }
}

# text_with_nul <file> <line> — a file git reads as text (it looks for a NUL in the first 8000 bytes alone) that
# holds a NUL after them, and <line> after the NUL.
text_with_nul() {
    { for _ in $(seq 400); do echo "plain text to fill the first bytes"; done; printf 'a\0b\n%s\n' "$2"; } > "$1"
}

@test "patch: a NUL in a file's text drops no line after it and no commit" {
    echo "line of the older commit" > older.txt && commit_all "older"
    text_with_nul newer.txt "line after the nul"
    commit_all "newer, with a NUL"
    sent
    listed "+line after the nul"
    listed "+line of the older commit"
    listed "+++ b/older.txt"
}

@test "patch: a binary file adds no line" {
    printf '\0unread bytes\n' > blob.bin
    commit_all "binary"
    sent
    not_listed "unread bytes"
}

@test "patch: an added line opening with ++ is a line, and the lines after it keep their file" {
    printf '++ looks like a header\nnext\n' > notes.txt
    commit_all "a line opening with ++"
    sent
    listed "+++ looks like a header"
    listed "+next"
    not_listed "+++ b/looks like a header"
}

@test "patch: the lines a merge adds on its own are listed" {
    git checkout -q -b side && echo "from side" > side.txt && commit_all "side"
    git checkout -q - && echo "from main" > main.txt && commit_all "main"
    git -c core.hooksPath=/dev/null merge -q --no-ff --no-commit side
    echo "added by the merge" > resolved.txt
    commit_all "merge"
    sent
    listed "+added by the merge"
    listed "+++ b/resolved.txt"
    listed "+from side"
}

@test "deep-audit: a word in the name of a binary file a push adds is counted" {
    printf '\0\1' > "${SENTINEL}.png"
    commit_all "a picture"
    run bash "${GUARD_ROOT}/scanners/words/anon-audit-deep.sh" --range "${BASE}..HEAD"
    [ "${status}" -eq 1 ] || { echo "${output}"; return 1; }
    [[ "${output}" == *"git history blob: 1 hit(s)"* ]]
}

@test "history: an added line carries the name of its file as it is, whatever letters the name holds" {
    mkdir -p 記録 && echo "a line" > 記録/メモ.txt
    commit_all "a name outside ASCII"
    run python3 -c '
import importlib.util, sys
spec = importlib.util.spec_from_file_location("dest_known", sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
print(module.history(None, [sys.argv[2]])[0][0][2][0][0])
' "${DEST_KNOWN}" "${BASE}..HEAD"
    [ "${status}" -eq 0 ] && [ "${output}" = "記録/メモ.txt" ] || { echo "${output}"; return 1; }
}
