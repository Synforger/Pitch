#!/usr/bin/env bats
# gh-shim/gh-guard.sh and gh-shim/_internal/release_assets.py — the files `gh release create|upload` sends.

load ../_internal/helpers
load ../_internal/secret-keys

setup() {
    setup_words
    mk_key
    SHIM="${BATS_TEST_TMPDIR}/shim"
    REAL="${BATS_TEST_TMPDIR}/real"
    REACHED="${BATS_TEST_TMPDIR}/real-gh-ran"
    mkdir -p "${SHIM}" "${REAL}"
    ln -sf "${GUARD_ROOT}/gh-shim/gh-guard.sh" "${SHIM}/gh"
    printf '#!/usr/bin/env bash\n: > "%s"\n' "${REACHED}" > "${REAL}/gh"
    chmod +x "${REAL}/gh"
    export PATH="${SHIM}:${REAL}:${PATH}"
    export HOME="${BATS_TEST_TMPDIR}/home"
    mkdir -p "${HOME}"
    mk_repo synforger
    printf 'note %s\n' "${SENTINEL}" > worded.txt
    printf 'k = "%s"\n' "${FAKE_KEY}" > keyed.txt
    printf 'plain\n' > plain.txt
}

sends() {
    rm -f "${REACHED}"
    run gh "$@"
    [ "${status}" -eq 0 ] && [ -f "${REACHED}" ]
}

holds() {
    rm -f "${REACHED}"
    run gh "$@"
    [ "${status}" -ne 0 ] && [ ! -f "${REACHED}" ]
}

@test "release assets: a listed word in an attached file stops create and upload" {
    holds release create v1 worded.txt
    holds release upload v1 worded.txt
    holds release new v1 plain.txt worded.txt
    holds release -R synforger/tool create v1 worded.txt
    holds -R synforger/tool release upload v1 worded.txt
    holds release create -dt title v1 worded.txt
    holds release upload v1 --clobber -- worded.txt
}

@test "release assets: a key in an attached file stops the call" {
    holds release create v1 keyed.txt
    stopped_for_key
    holds release upload v1 keyed.txt
    stopped_for_key
}

@test "release assets: the file before the label, a pattern gh expands itself and a file named with a mark" {
    holds release upload v1 "worded.txt#Release notes"
    holds release upload v1 "plain.txt#${SENTINEL}"
    cp worded.txt "with#mark.txt"
    holds release upload v1 "with#mark.txt"
    mkdir dist
    cp keyed.txt dist/.hidden.log
    holds release upload v1 'dist/*.log'
    holds release upload v1 'dist/.hidde?.log'
    holds release upload v1 'dist/[^x]hidden.log'
    holds release upload v1 'keyed\.txt'
}

@test "release assets: the name of a file a pattern finds is looked at" {
    mkdir dist
    printf 'plain\n' > "dist/${SENTINEL}.txt"
    holds release upload v1 'dist/*.txt'
}

@test "release assets: a large text file is read to its end" {
    { head -c 9000000 /dev/zero | tr '\0' 'a'; printf '\n%s\n' "${SENTINEL}"; } > big.log
    holds release upload v1 big.log
}

@test "release assets: a zip and an Office document are opened" {
    python3 -c 'import sys, zipfile; zipfile.ZipFile("inside.zip", "w").writestr("a.txt", sys.argv[1])' "${SENTINEL}"
    holds release upload v1 inside.zip
    python3 -c 'import sys, zipfile
with zipfile.ZipFile("doc.docx", "w") as z:
    z.writestr("word/document.xml", "<w:document xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\"><w:body><w:p><w:r><w:t>" + sys.argv[1] + "</w:t></w:r></w:p></w:body></w:document>")' "${SENTINEL}"
    holds release upload v1 doc.docx
}

@test "release assets: a file with no text is not held back, and is said to be unread" {
    printf 'MZ\0\0\1\2' > app.exe
    sends release create v1 app.exe
    [[ "${output}" == *"not read: app.exe"* ]]
    cp app.exe "${SENTINEL}.exe"
    holds release upload v1 "${SENTINEL}.exe"
}

@test "release assets: a pipe is not an asset that can be looked at" {
    mkfifo pipe.bin
    holds release upload v1 pipe.bin
    [[ "${output}" == *"not a regular file"* ]]
}

@test "release assets: what sends no file is as it was" {
    mkdir dist
    cp plain.txt dist/a.zip
    sends release create v1 --generate-notes
    sends release create v1 --title worded.txt
    sends release create v1 --target main --notes "see plain.txt"
    sends release create v1 -n plain
    sends release upload v1 dist/*.zip
    sends release upload v1 'dist/*.zip'
    sends release create v1 plain.txt "plain.txt#Plain"
    sends release upload v1 missing.txt
    sends release download v1
    sends release view v1
}

@test "release assets: UTF-16 text that says so at its head is read, and bytes that only start like it are not" {
    iconv -f UTF-8 -t UTF-16 worded.txt > marked.txt
    holds release upload v1 marked.txt
    { head -c 9000000 /dev/zero | tr '\0' 'a'; printf '\n%s\n' "${SENTINEL}"; } | iconv -f UTF-8 -t UTF-16 > big.txt
    holds release upload v1 big.txt
    printf '\377\376\0\0\1\2\3' > looks.bin
    sends release upload v1 looks.bin
    [[ "${output}" == *"not read: looks.bin"* ]]
}

@test "release assets: large UTF-16 text that does not read as text to its end is said to be unread" {
    # just past the 8 MB a document is read whole to: beyond it the head alone tells text from the rest
    { yes "$(printf 'a%.0s' {1..79})" | head -n 54000; printf '%s\n' "${SENTINEL}"; } | iconv -f UTF-8 -t UTF-16 > half.txt
    printf 'x' >> half.txt
    sends release upload v1 half.txt
    [[ "${output}" == *"not read: half.txt (not a text file); only its name was looked at"* ]]
}
