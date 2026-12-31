#!/usr/bin/env bats
# agent-hooks/claude-code/handed.py + outgoing.py + scanners/destinations/send-scan.py — a file the
# agent leaves for the operator to hand to people (a `file:` line of destinations.txt) takes the
# destination's word list: a file tool's write before it is made, any other call's file after it.
#
# A throwaway HOME holds a company folder with a client inside it, each with one made-up document,
# and `out/`, the folder the operator hands files on from.

load ../../_internal/helpers
load _internal/handed_fixture

setup() { handed_home; }

@test "handed: a file tool's write into a file left for the operator takes the destination's word list" {
    write "${H}/out/a.md" "Taro Example wrote this"
    passed
    write "${H}/out/a.md" "signed ${SENTINEL}"
    denied
    [[ "${output}" == *"file:~/out/a.md (in company)"* ]]
    [[ "${output}" == *"word list"* ]]
    # anywhere else it is a file like any other
    write "${H}/repos/tool/a.md" "signed ${SENTINEL}"
    passed
}

@test "handed: an edit carries the file's text as well, since all of it is handed on" {
    printf 'draft by %s\n' "${SENTINEL}" > "${H}/out/b.md"
    call Edit "$(jq -n --arg f "${H}/out/b.md" '{file_path: $f, old_string: "draft", new_string: "final"}')"
    denied
    call MultiEdit "$(jq -n --arg f "${H}/out/b.md" '{file_path: $f, edits: [{old_string: "draft", new_string: "final"}]}')"
    denied
}

@test "handed: a file left for the operator is not compared with the private documents" {
    printf '%s\n' 'file:~/out/* company' 'mcp__*drive* company' '* outside' > "${GUARD_CONFIG_DIR}/destinations.txt"
    # the same text sent to a service of the company is the client's, and refused
    call mcp__acme__drive_upload_file "$(jq -n --arg t "${ACME_TEXT}" '{text: $t}')"
    denied
    [[ "${output}" == *"private area"* ]]
    write "${H}/out/c.md" "${ACME_TEXT}"
    passed
}

@test "handed: a line catching every destination does not reach a file" {
    printf '%s\n' '* outside' > "${GUARD_CONFIG_DIR}/destinations.txt"
    write "${H}/out/a.md" "signed ${SENTINEL}"
    passed
    after
    passed
}

@test "handed: a file another call left is reported after it, once for each change" {
    printf 'built by %s\n' "${SENTINEL}" > "${H}/out/report.md"
    printf 'nothing to see\n' > "${H}/out/clean.md"
    after
    reported
    [[ "${output}" == *"file:~/out/report.md (in company)"* ]]
    [[ "${output}" != *"clean.md"* ]]
    # the same change is not reported again, in this session or another
    after
    passed
    after 1000 s2
    passed
    # a new change is
    sleep 1
    printf 'built again by %s\n' "${SENTINEL}" > "${H}/out/report.md"
    after
    reported
}

@test "handed: a word found in a file another call left is reported with its line" {
    printf 'draft\nsigned %s here\n' "${SENTINEL}" > "${H}/out/c.md"
    after
    reported
    [[ "${output}" == *"line 2: word list '${SENTINEL}' in 'signed ${SENTINEL} here'"* ]]
}

@test "handed: a word only the properties of a deck hold is reported" {
    mk_office_part "${H}/out/deck.pptx" docProps/app.xml \
        "<Properties><TitlesOfParts><vt:lpstr>plan for ${SENTINEL}</vt:lpstr></TitlesOfParts></Properties>"
    after
    reported
    [[ "${output}" == *"file:~/out/deck.pptx (in company)"* ]]
}

@test "handed: a file changed before the call is not the call's, and one that is not text carries no words" {
    printf 'old %s\n' "${SENTINEL}" > "${H}/out/old.md"
    sleep 0.3
    # a file's change time cannot be set back: the call is taken to have begun 0.1 s ago, with no slack
    GUARD_CALL_SLACK_S=0 after 100
    passed
    # ... and this one is not text, and this is hidden
    printf '\0\1\2 %s' "${SENTINEL}" > "${H}/out/image.png"
    mkdir -p "${H}/out/.cache"
    printf '%s\n' "${SENTINEL}" > "${H}/out/.cache/x.md"
    GUARD_CALL_SLACK_S=0 after 100
    passed
}

@test "handed: a zip left for the operator takes the destination's word list for what it holds" {
    local work="${H}/bundle"
    mkdir -p "${work}" && printf '\0\1\2' > "${work}/shot.png"
    mk_office_part "${work}/deck.pptx" docProps/core.xml \
        "<cp:coreProperties><dc:title>${SENTINEL}</dc:title></cp:coreProperties>"
    mk_zip "${H}/out/bundle.zip" "${work}"
    after
    reported
    [[ "${output}" == *"file:~/out/bundle.zip"* ]]
}

@test "handed: of a zip, a picture passes and a file that should give text and does not is reported" {
    local work="${H}/bundle"
    mkdir -p "${work}" && printf '\0\1\2' > "${work}/shot.png" && printf 'a note\n' > "${work}/note.txt"
    mk_zip "${H}/out/bundle.zip" "${work}"
    after
    passed
    printf 'not a zip\n' > "${work}/broken.docx"
    mk_zip "${H}/out/bundle.zip" "${work}"
    GUARD_HANDED_SETTLE_S=0 after
    reported
    [[ "${output}" == *"bundle.zip cannot be scanned (1 of the files in it could not be read: broken.docx (its text could not be taken out))"* ]]
}

@test "handed: a PDF whose outline cannot be read is reported, under a copies line without naming more" {
    command -v pdftotext >/dev/null || skip "pdftotext is not installed"
    local bin="${BATS_TEST_TMPDIR}/no-outline"
    mkdir -p "${bin}" && printf '#!/bin/sh\nexit 1\n' > "${bin}/pdftohtml" && chmod +x "${bin}/pdftohtml"
    export PATH="${bin}:${PATH}"
    mk_pdf "${H}/out/report.pdf" "words of my own"
    GUARD_HANDED_SETTLE_S=0 after
    reported
    [[ "${output}" == *"report.pdf cannot be scanned (its outline could not be read)"* ]]
    recipients
    mk_pdf "${H}/repos/tool/report.pdf" "words of my own"
    bash_call "cp report.pdf ${H}/org/clients/beta/handout/"
    denied "cannot be scanned (its outline could not be read)"
}

@test "handed: a large file that is not text carries no words; a large text file cannot be scanned" {
    python3 -c "open('${H}/out/GoogleDrive.dmg', 'wb').write(b'\0' + b'x' * (9 * 1024 * 1024))"
    after
    passed
    python3 -c "open('${H}/out/big.log', 'w').write('x' * (9 * 1024 * 1024))"
    GUARD_HANDED_SETTLE_S=0 after
    reported
    [[ "${output}" == *"file:~/out/big.log cannot be scanned (larger than 8 MB)"* ]]
}

@test "handed: a file that cannot be read while it is still changing is held, and reported once it settles" {
    python3 -c "open('${H}/out/big.log', 'w').write('x' * (9 * 1024 * 1024))"
    after
    passed
    # Settled and still unreadable: the next call looks at it again, though it changed before that call.
    GUARD_HANDED_SETTLE_S=0 after
    reported
    [[ "${output}" == *"file:~/out/big.log cannot be scanned (larger than 8 MB)"* ]]
    after
    passed
}

@test "handed: a held file that turns out readable is judged as any other, and one taken away is let go" {
    python3 -c "open('${H}/out/notes.log', 'w').write('x' * (9 * 1024 * 1024))"
    python3 -c "open('${H}/out/gone.log', 'w').write('x' * (9 * 1024 * 1024))"
    after
    passed
    printf 'meeting at ten\n' > "${H}/out/notes.log"
    rm "${H}/out/gone.log"
    GUARD_HANDED_SETTLE_S=0 after
    passed
    [ "$(cat "${AREA_GUARD_STATE}/handed/held.json")" = "[]" ]
}

@test "handed: a file another check holds while this one looks stays held" {
    python3 -c "open('${H}/out/big.log', 'w').write('x' * (9 * 1024 * 1024))"
    python3 -c "open('${H}/out/other.log', 'w').write('x' * (9 * 1024 * 1024))"
    after
    passed
    # this check has read a list of one file; another check, meanwhile, holds both
    printf '["%s"]' "${H}/out/big.log" > "${AREA_GUARD_STATE}/handed/held.json"
    ran s2 10000 make > "${BATS_TEST_TMPDIR}/other.json"
    keep_start s1
    keep_start s2 toolu_1 "$(($(date +%s) - 10))"
    GUARD_CALL_SLACK_S=0 meanwhile handed held_files \
        "GUARD_CALL_SLACK_S=1 python3 '${AFTER}' < '${BATS_TEST_TMPDIR}/other.json' > /dev/null" "$(ran s1 10 make)"
    passed
    GUARD_HANDED_SETTLE_S=0 GUARD_CALL_SLACK_S=0 after 10
    reported
    [[ "${output}" == *"out/other.log cannot be scanned"* && "${output}" == *"out/big.log cannot be scanned"* ]]
}

@test "handed: a file that arrived from outside is not judged until it changes" {
    command -v xattr >/dev/null || skip "no xattr on this system"
    local now; now="$(date +%s)"
    # marked as it arrived: the operator's download, whatever it says
    printf 'a page naming %s\n' "${SENTINEL}" > "${H}/out/page.md"
    xattr -w com.apple.quarantine "$(printf '0281;%x;Chrome;ID' "${now}")" "${H}/out/page.md"
    python3 -c "open('${H}/out/large.log', 'w').write('x' * (9 * 1024 * 1024))"
    xattr -w com.apple.quarantine "$(printf '0281;%x;Chrome;ID' "${now}")" "${H}/out/large.log"
    after
    passed
    # marked an hour ago and changed now: written here after it arrived
    printf 'edited, naming %s\n' "${SENTINEL}" > "${H}/out/edited.md"
    xattr -w com.apple.quarantine "$(printf '0281;%x;Chrome;ID' "$((now - 3600))")" "${H}/out/edited.md"
    # a mark that cannot be read says nothing
    printf 'naming %s\n' "${SENTINEL}" > "${H}/out/odd.md"
    xattr -w com.apple.quarantine "not a mark" "${H}/out/odd.md"
    after
    reported
    [[ "${output}" == *"file:~/out/edited.md (in company)"* ]]
    [[ "${output}" == *"file:~/out/odd.md (in company)"* ]]
    [[ "${output}" != *"page.md"* ]]
}

@test "handed: a file that arrived long ago and is opened, renamed or given another mode is not one that changed" {
    command -v xattr >/dev/null || skip "no xattr on this system"
    local now name; now="$(date +%s)"
    for name in opened renamed-before chmodded untouched; do
        printf 'a page naming %s\n' "${SENTINEL}" > "${H}/out/${name}.md"
        xattr -w com.apple.quarantine "$(printf '0281;%x;Chrome;ID' "$((now - 3600))")" "${H}/out/${name}.md"
        touch -t "$(date -r $((now - 3600)) +%Y%m%d%H%M.%S)" "${H}/out/${name}.md"
    done
    sleep 0.3
    GUARD_CALL_SLACK_S=0 after 100
    passed
    # the operator opens one (the system notes when), renames one, and changes the mode of one: the
    # change time of each is now, the content of none
    xattr -w 'com.apple.lastuseddate#PS' "x" "${H}/out/opened.md"
    mv "${H}/out/renamed-before.md" "${H}/out/renamed.md"
    chmod 600 "${H}/out/chmodded.md"
    GUARD_CALL_SLACK_S=0 after 100
    passed
    # one whose content changes is still judged
    printf 'edited, naming %s\n' "${SENTINEL}" >> "${H}/out/untouched.md"
    GUARD_CALL_SLACK_S=0 after 100
    reported
    [[ "${output}" == *"untouched.md"* ]]
    [[ "${output}" != *"opened.md"* && "${output}" != *"renamed.md"* && "${output}" != *"chmodded.md"* ]]
}

@test "handed: a file written after the session's last call ended is reported at its next call" {
    after
    passed
    sleep 3
    printf 'from the background %s\n' "${SENTINEL}" > "${H}/out/late.md"
    after 0
    reported
    [[ "${output}" == *"late.md"* ]]
}

@test "handed: with no file left for the operator, nothing is looked at" {
    rm "${GUARD_CONFIG_DIR}/destinations.txt"
    printf '%s\n' "${SENTINEL}" > "${H}/out/a.md"
    after
    passed
    [ ! -e "${AREA_GUARD_STATE}/s1.handed" ]
}

# --- `copies`: what is handed to one client holds nothing of another's ------------------------------
#
# recipients — a company with the clients `acme` and `beta`, a document of each and one of the company,
# an identifier shape of acme's, and one line for the `handout/` folder of every area.
@test "handed copies: another client's text in a copied deck stops the copy before, and one written by code is told after" {
    recipients
    deck "${H}/repos/tool/deck.pptx" "${ACME_TEXT}"
    bash_call "cp ${H}/repos/tool/deck.pptx ${H}/org/clients/beta/handout/"
    denied "file:~/org/clients/beta/handout/deck.pptx"
    denied "a boundary other than the one it is handed to, on line "
    unnamed
    # a program's own output is seen once the call has run
    deck "${H}/org/clients/beta/handout/built.pptx" "${ACME_TEXT}"
    after
    reported
    [[ "${output}" == *"file:~/org/clients/beta/handout/built.pptx"*"on line "* ]]
    unnamed
}

@test "handed copies: the recipient's own text and the company's common text are handed on" {
    recipients
    deck "${H}/repos/tool/own.pptx" "${BETA_TEXT}"
    deck "${H}/repos/tool/house.pptx" "${HOUSE_TEXT}"
    bash_call "cp ${H}/repos/tool/own.pptx ${H}/repos/tool/house.pptx ${H}/org/clients/beta/handout/"
    passed
    cp "${H}/repos/tool/own.pptx" "${H}/repos/tool/house.pptx" "${H}/org/clients/beta/handout/"
    after
    passed
}

@test "handed copies: a file holding only another client's part number is stopped" {
    recipients
    printf 'order\nAC-1234\n' > "${H}/repos/tool/parts.txt"
    bash_call "cp parts.txt ${H}/org/clients/beta/handout/parts.txt"
    denied "on line 2"
    unnamed
    # in its own client's folder it is that client's
    bash_call "cp parts.txt ${H}/org/clients/acme/handout/"
    passed
}

@test "handed copies: a file tool's write is judged by line, without showing what was found" {
    recipients
    write "${H}/org/clients/beta/handout/a.md" "a cover line
${ACME_TEXT}"
    denied "on line 2"
    unnamed
    # an edit is numbered by the file's own lines
    printf 'one\ntwo\nAC-1234\n' > "${H}/org/clients/beta/handout/b.md"
    call Edit "$(jq -n --arg f "${H}/org/clients/beta/handout/b.md" '{file_path: $f, old_string: "one", new_string: "1"}')"
    denied "on line 3"
    unnamed
}

@test "handed copies: a move, ditto, rsync, install, a folder, a pattern and a variable are read before they run" {
    recipients
    mkdir -p "${H}/repos/tool/pack/inner"
    printf '%s\n' "${ACME_TEXT}" > "${H}/repos/tool/pack/inner/note.md"
    local out="${H}/org/clients/beta/handout" command
    for command in "mv pack/inner/note.md ${out}/" "ditto pack ${out}/pack" "rsync -a pack/ ${out}/" \
        "install -m 644 pack/inner/note.md ${out}/n.md" "cp -R pack ${out}/" "cp pack/inner/*.md ${out}/" \
        "cd pack/inner && cp note.md ${out}/" "OUT=${out}; cp pack/inner/note.md \"\$OUT/n.md\""; do
        bash_call "${command}"
        echo "${command}: ${output}"
        denied "other than the one it is handed to"
    done
    # nothing is copied by these
    bash_call "rsync -an pack/ ${out}/"
    passed
    bash_call "install -d ${out}/pack/inner"
    passed
}

@test "handed copies: what is handed to the company holds nothing of any client, and one area can be named" {
    recipients
    printf '%s\n' "${ACME_TEXT}" > "${H}/repos/tool/a.md"
    printf '%s\n' "${BETA_TEXT}" > "${H}/repos/tool/b.md"
    bash_call "cp a.md ${H}/org/handout/"
    denied "other than the one it is handed to"
    bash_call "cp b.md ${H}/org/handout/"
    denied "other than the one it is handed to"
    destinations 'file:~/out/* beta copies'
    bash_call "cp b.md ${H}/out/"
    passed
    bash_call "cp a.md ${H}/out/"
    denied "other than the one it is handed to"
}

@test "handed copies: the word list of the area around holds too, and its hit is not quoted" {
    recipients
    printf 'first\nsigned %s here\n' "${SENTINEL}" > "${H}/repos/tool/s.md"
    bash_call "cp s.md ${H}/org/clients/beta/handout/"
    denied "word list"
    denied "on line 2"
    [[ "${output}" != *"${SENTINEL}"* ]]
}

@test "handed copies: a file with no text to take out is stopped, a picture is not" {
    recipients
    printf 'PK\0\1\2' > "${H}/repos/tool/pack.zip"
    printf 'koly\0\1\2' > "${H}/repos/tool/disk.dmg"
    bash_call "cp pack.zip ${H}/org/clients/beta/handout/"
    denied "cannot be scanned (a zip that cannot be opened)"
    bash_call "cp disk.dmg ${H}/org/clients/beta/handout/"
    denied "cannot be scanned (a disk image that cannot be opened)"
    cp "${H}/repos/tool/pack.zip" "${H}/repos/tool/disk.dmg" "${H}/org/clients/beta/handout/"
    GUARD_HANDED_SETTLE_S=0 after
    reported
    [[ "${output}" == *"pack.zip cannot be scanned"* && "${output}" == *"disk.dmg cannot be scanned"* ]]
}

@test "handed copies: a zip of pictures and the recipient's own documents is handed on, macOS's own files and all" {
    recipients
    local work="${H}/repos/tool/bundle" beta="${H}/org/clients/beta/handout"
    mkdir -p "${work}/__MACOSX" && printf '\0\1\2' > "${work}/shot.png"
    deck "${work}/own.pptx" "${BETA_TEXT}"
    printf '\0\0\0\1Bud1\0\0' > "${work}/.DS_Store"
    printf '\0\5\26\7\0\2\0\0' > "${work}/__MACOSX/._own.pptx"
    mk_zip "${H}/repos/tool/bundle.zip" "${work}"
    bash_call "cp bundle.zip ${beta}/"
    passed
    cp "${H}/repos/tool/bundle.zip" "${beta}/"
    GUARD_HANDED_SETTLE_S=0 after
    passed
}

@test "handed copies: a zip holding a file that cannot be read, or a picture and another client's deck, is stopped" {
    recipients
    local work="${H}/repos/tool/bundle" beta="${H}/org/clients/beta/handout" kind said
    while IFS='|' read -r kind said; do
        rm -rf "${work}" "${beta:?}"/* && mkdir -p "${work}" && printf '\0\1\2' > "${work}/shot.png"
        case "${kind}" in
            disk) printf 'koly\0\1\2' > "${work}/acme-plan.dmg" ;;
            office) printf 'not a zip\n' > "${work}/acme-plan.docx" ;;
            litter) printf 'koly\0\1\2' > "${work}/._acme-plan.dmg" ;;
            deck) deck "${work}/acme-plan.pptx" "${ACME_TEXT}" ;;
            name) printf 'a note\n' > "${work}/${ACME_TEXT}.txt" ;;
        esac
        mk_zip "${H}/repos/tool/bundle.zip" "${work}"
        bash_call "cp bundle.zip ${beta}/"
        denied "${said}" || { echo "before: ${kind}: ${output}"; return 1; }
        unnamed || { echo "named before: ${kind}: ${output}"; return 1; }
        cp "${H}/repos/tool/bundle.zip" "${beta}/"
        GUARD_HANDED_SETTLE_S=0 after
        reported || { echo "after: ${kind}: ${output}"; return 1; }
        [[ "${output}" == *"${said}"* ]] || { echo "after: ${kind}: ${output}"; return 1; }
        unnamed || { echo "named after: ${kind}: ${output}"; return 1; }
    done <<'KINDS'
disk|cannot be scanned (1 of the files in it could not be read)
office|cannot be scanned (1 of the files in it could not be read)
litter|cannot be scanned (1 of the files in it could not be read)
deck|a boundary other than the one it is handed to, on line 
name|a boundary other than the one it is handed to, on line 
KINDS
}

@test "handed copies: a zip is stopped for what it keeps beside its files' text, before and after" {
    recipients
    local beta="${H}/org/clients/beta/handout" japanese="較正の手順は夜明けに十七回読み直す" form text said
    local hit="a boundary other than the one it is handed to" unread="cannot be scanned"
    printf '%s\n' "${japanese}" > "${H}/org/clients/acme/received/steps.md"
    for form in comment store after before folder cp932; do
        text="${ACME_TEXT}" said="${hit}"
        case "${form}" in
            after|before|folder) said="${unread}" ;;
            cp932) text="${japanese}" ;;
        esac
        mk_zip_beside "${H}/repos/tool/${form}.zip" "${form}" "${text}"
        bash_call "cp ${form}.zip ${beta}/"
        denied "${said}" || { echo "before: ${form}: ${output}"; return 1; }
    done
    cp "${H}"/repos/tool/*.zip "${beta}/"
    GUARD_HANDED_SETTLE_S=0 after
    reported
    for form in comment store after before folder cp932; do
        [[ "${output}" == *"handout/${form}.zip"* ]] || { echo "after: ${form}: ${output}"; return 1; }
    done
}

@test "handed copies: a zip is stopped for a byte that belongs to no part of its structure, and for an extra field" {
    recipients
    local beta="${H}/org/clients/beta/handout" form said
    for form in gap unlisted tail extra; do
        said="cannot be scanned"
        [ "${form}" != extra ] || said="a boundary other than the one it is handed to"
        mk_zip_beside "${H}/repos/tool/${form}.zip" "${form}" "${ACME_TEXT}"
        bash_call "cp ${form}.zip ${beta}/"
        denied "${said}" || { echo "before: ${form}: ${output}"; return 1; }
    done
    cp "${H}"/repos/tool/*.zip "${beta}/"
    GUARD_HANDED_SETTLE_S=0 after
    reported
    for form in gap unlisted tail extra; do
        [[ "${output}" == *"handout/${form}.zip"* ]] || { echo "after: ${form}: ${output}"; return 1; }
    done
}

@test "handed: a .zip that does not open is reported, alone and inside a zip" {
    local work="${H}/bundle"
    mkdir -p "${work}" && printf 'PK\0\1\2' > "${work}/inner.zip"
    mk_zip "${H}/out/bundle.zip" "${work}"
    printf 'PK\0\1\2' > "${H}/out/broken.zip"
    printf 'PK\0\1\2' > "${H}/out/disk.dat"
    GUARD_HANDED_SETTLE_S=0 after
    reported
    [[ "${output}" == *"broken.zip cannot be scanned (a zip that cannot be opened)"* ]]
    [[ "${output}" == *"bundle.zip cannot be scanned (1 of the files in it could not be read: inner.zip (a zip that cannot be opened))"* ]]
    [[ "${output}" != *"disk.dat"* ]]
}

@test "handed copies: a folder that holds bytes is no picture, whatever a zip calls it" {
    recipients
    python3 -c 'import sys, zipfile
with zipfile.ZipFile(sys.argv[1], "w") as archive:
    archive.writestr(zipfile.ZipInfo("shot.png/"), "bytes")' "${H}/repos/tool/shots.zip"
    bash_call "cp shots.zip ${H}/org/clients/beta/handout/"
    denied "cannot be scanned (1 of the files in it could not be read)"
}

@test "handed copies: an edit of a file with no text is refused, with the reason" {
    recipients
    printf 'koly\0\1\2 draft' > "${H}/org/clients/beta/handout/disk.dmg"
    call Edit "$(jq -n --arg f "${H}/org/clients/beta/handout/disk.dmg" '{file_path: $f, old_string: "draft", new_string: "final"}')"
    denied "it cannot be scanned (not a text file)"
}

@test "handed copies: a picture, a video and a sound with no text are handed on" {
    recipients
    local suffix
    mkdir -p "${H}/repos/tool/media"
    for suffix in png jpg mp4 mov m4v webm avi mkv wav mp3 m4a aac flac ogg; do
        printf '\0\0\0\1' > "${H}/repos/tool/media/a.${suffix}"
    done
    # a large one is no different, with or without a byte that tells it is not text
    python3 -c "open('${H}/repos/tool/media/long.mp3', 'wb').write(b'x' * (9 * 1024 * 1024))"
    bash_call "cp -R media ${H}/org/clients/beta/handout/"
    passed
    cp -R "${H}/repos/tool/media" "${H}/org/clients/beta/handout/"
    GUARD_HANDED_SETTLE_S=0 after
    passed
}

@test "handed copies: a line without copies judges a file as before" {
    recipients
    destinations 'file:~/org/*handout/* company'
    printf '%s\nAC-1234\n' "${ACME_TEXT}" > "${H}/repos/tool/a.md"
    printf 'koly\0\1\2' > "${H}/repos/tool/disk.dmg"
    bash_call "cp a.md disk.dmg ${H}/org/clients/beta/handout/"
    passed
    write "${H}/org/clients/beta/handout/w.md" "${ACME_TEXT}"
    passed
    cp "${H}/repos/tool/a.md" "${H}/repos/tool/disk.dmg" "${H}/org/clients/beta/handout/"
    GUARD_HANDED_SETTLE_S=0 after
    passed
}

@test "handed copies: an @here file no area holds, and a declaration written wrong, are refused" {
    recipients
    destinations 'file:~/out/* @here copies'
    write "${H}/out/a.md" "nothing private"
    denied "no area holds its folder"
    printf 'nothing private\n' > "${H}/out/b.md"
    after
    reported
    [[ "${output}" == *"no area holds its folder"* ]]
    local line
    for line in 'file:~/out/* @here' 'mcp__*drive* company copies' 'mcp__*drive* @here copies' 'file:~/out/* outside copies'; do
        destinations "${line}" 'file:~/out/* beta copies'
        write "${H}/out/a.md" "nothing private"
        echo "${line}: ${output}"
        denied "stands only on such a line"
    done
}

@test "handed copies: a house sentence that another client's folder holds too passes once its text copy is public" {
    recipients
    printf '%s\n' "${HOUSE_TEXT}" > "${H}/org/clients/acme/received/deck.md"
    deck "${H}/repos/tool/house.pptx" "${HOUSE_TEXT}"
    bash_call "cp house.pptx ${H}/org/clients/beta/handout/"
    denied "other than the one it is handed to"
    mkdir -p "${H}/templates"
    printf '%s\n' "${HOUSE_TEXT}" > "${H}/templates/closing.md"
    printf '%s\n' "${H}/templates" > "${GUARD_CONFIG_DIR}/background.txt"
    bash_call "cp house.pptx ${H}/org/clients/beta/handout/"
    passed
}

@test "handed copies: a public template's words carry nothing of another client written beside them" {
    recipients
    local shared="本資料は当社の標準様式に基づいて作成した提案書です。"
    local theirs="夜明けの較正表は十七番の炉の温度を基準に読み替える。"
    printf '%s\n%s\n' "${shared}" "${theirs}" > "${H}/org/clients/acme/received/deck.md"
    mkdir -p "${H}/templates"
    printf '%s\n' "${shared}" > "${H}/templates/template.md"
    printf '%s\n' "${H}/templates" > "${GUARD_CONFIG_DIR}/background.txt"
    mk_office "${H}/repos/tool/shared.pptx" "${shared}"
    bash_call "cp shared.pptx ${H}/org/clients/beta/handout/"
    passed
    # in a paragraph of their own, run on in the template's paragraph, and the client's name
    local at=0 body
    for body in "${shared}</a:t><a:t>${theirs}" "${shared}${theirs}" "${shared}</a:t><a:t>acme"; do
        at=$((at + 1))
        mk_office "${H}/repos/tool/mixed${at}.pptx" "${body}"
        bash_call "cp mixed${at}.pptx ${H}/org/clients/beta/handout/"
        denied
    done
}

@test "handed copies: another client's sentence that has reached the company's folder is still stopped" {
    recipients
    printf '%s\n' "${ACME_TEXT}" > "${H}/org/common/sample.md"
    deck "${H}/repos/tool/from-sample.pptx" "${ACME_TEXT}"
    bash_call "cp from-sample.pptx ${H}/org/clients/beta/handout/"
    denied "other than the one it is handed to"
    unnamed
}

# put_old_files — files holding what is given, their times years back, put into beta's handout by a
# move, a copy and a sync that keep the time, and by Python's move and copy2.
put_old_files() {
    local out="${H}/org/clients/beta/handout" name
    for name in moved copied synced py-moved py-copied; do
        printf '%s\n' "$1" > "${H}/repos/tool/${name}.md"
        touch -t 202001010000 "${H}/repos/tool/${name}.md"
    done
    mv "${H}/repos/tool/moved.md" "${out}/"
    cp -p "${H}/repos/tool/copied.md" "${out}/"
    rsync -a "${H}/repos/tool/synced.md" "${out}/"
    python3 -c 'import shutil, sys; shutil.move(sys.argv[1], sys.argv[3]); shutil.copy2(sys.argv[2], sys.argv[3])' \
        "${H}/repos/tool/py-moved.md" "${H}/repos/tool/py-copied.md" "${out}/"
}

@test "handed copies: a file put there with its old time kept is told after, once" {
    recipients
    local name
    put_old_files "${ACME_TEXT}"
    after
    reported
    for name in moved copied synced py-moved py-copied; do
        [[ "${output}" == *"handout/${name}.md"* ]]
    done
    unnamed
    after
    passed
}

@test "handed copies: a line without copies still goes by the time of a file's content" {
    recipients
    destinations 'file:~/org/*handout/* company'
    put_old_files "signed ${SENTINEL}"
    after
    passed
}

# older, later — let what is there grow older than a call of 3 s, and run the after-call check on such a call:
# a file's change time cannot be set back, so only waiting tells what a move leaves as it was.
older() { sleep 4; }
later() { GUARD_CALL_SLACK_S=0 after 3000; }

@test "handed copies: the files of a folder moved there whole are told after, once" {
    recipients
    local out="${H}/org/clients/beta/handout"
    mkdir -p "${H}/repos/tool/pack/inner"
    printf '%s\n' "${ACME_TEXT}" > "${H}/repos/tool/pack/inner/note.md"
    touch -t 202001010000 "${H}/repos/tool/pack/inner/note.md" "${H}/repos/tool/pack/inner" "${H}/repos/tool/pack"
    older
    mv "${H}/repos/tool/pack" "${out}/"
    later
    reported
    [[ "${output}" == *"handout/pack/inner/note.md"* ]]
    after
    passed
    # a file put beside it later does not bring it back
    printf 'nothing private\n' > "${out}/pack/inner/beside.md"
    after
    passed
}

@test "handed copies: a folder a file was added to before it was moved there has all its files told" {
    recipients
    mkdir -p "${H}/repos/tool/pack"
    printf '%s\n' "${ACME_TEXT}" > "${H}/repos/tool/pack/old.md"
    touch -t 202001010000 "${H}/repos/tool/pack/old.md" "${H}/repos/tool/pack"
    older
    printf 'nothing private\n' > "${H}/repos/tool/pack/new.md"
    mv "${H}/repos/tool/pack" "${H}/org/clients/beta/handout/"
    later
    reported
    [[ "${output}" == *"handout/pack/old.md"* ]]
    unnamed
    after
    passed
}

@test "handed copies: a downloaded file moved there is judged, its mark notwithstanding" {
    recipients
    command -v xattr >/dev/null || skip "no xattr on this system"
    printf '%s\n' "${ACME_TEXT}" > "${H}/repos/tool/page.md"
    xattr -w com.apple.quarantine "$(printf '0281;%x;Chrome;ID' "$(date +%s)")" "${H}/repos/tool/page.md" \
        || skip "the mark cannot be set here"
    mv "${H}/repos/tool/page.md" "${H}/org/clients/beta/handout/"
    after
    reported
    [[ "${output}" == *"handout/page.md"* ]]
}

@test "handed: what a check stopped before telling is looked at again after the next call" {
    printf 'naming %s\n' "${SENTINEL}" > "${H}/out/first.md"
    printf 'naming %s\n' "${SENTINEL}" > "${H}/out/second.md"
    stopped handed read_to_judge second.md
    [ "${status}" -eq 137 ]
    after
    reported
    [[ "${output}" == *"file:~/out/first.md (in company)"* && "${output}" == *"file:~/out/second.md (in company)"* ]]
    after
    passed
    [ -z "$(ls "${AREA_GUARD_STATE}/handed/taken")" ]
}

@test "handed: a file two checks in a row stopped at is told once as one that could not be checked" {
    printf 'naming %s\n' "${SENTINEL}" > "${H}/out/other.md"
    printf 'naming %s\n' "${SENTINEL}" > "${H}/out/stops.md"
    stopped handed read_to_judge stops.md
    [ "${status}" -eq 137 ]
    stopped handed read_to_judge stops.md
    [ "${status}" -eq 137 ]
    after
    reported
    [[ "${output}" == *"file:~/out/stops.md could not be checked"* && "${output}" != *"stops.md (in company)"* ]]
    [[ "${output}" == *"file:~/out/other.md (in company)"* && "${output}" != *"other.md could not"* ]]
    after
    passed
    printf 'naming %s again\n' "${SENTINEL}" > "${H}/out/stops.md"
    after
    reported
    [[ "${output}" == *"file:~/out/stops.md (in company)"* ]]
}

@test "handed: a file a running check has taken up is left to that check" {
    printf 'naming %s\n' "${SENTINEL}" > "${H}/out/page.md"
    ran s2 10000 make > "${BATS_TEST_TMPDIR}/other.json"
    keep_start s1
    keep_start s2 toolu_1 "$(($(date +%s) - 10))"
    meanwhile handed read_to_judge \
        "python3 '${AFTER}' < '${BATS_TEST_TMPDIR}/other.json' > '${BATS_TEST_TMPDIR}/other.out'" "$(ran s1 10 make)"
    reported
    [[ "${output}" == *"file:~/out/page.md (in company)"* ]]
    # the other check says what it has of its own (the settings a test writes), and nothing of the file
    [[ "$(cat "${BATS_TEST_TMPDIR}/other.out")" != *"page.md"* ]]
}

@test "handed: a file a running check holds stays held when another looks meanwhile" {
    python3 -c "open('${H}/out/big.log', 'w').write('x' * (9 * 1024 * 1024))"
    after
    passed
    # this check holds it still; another looks before it is done, and leaves the file to it
    ran s2 10000 make > "${BATS_TEST_TMPDIR}/other.json"
    keep_start s1
    keep_start s2 toolu_1 "$(($(date +%s) - 10))"
    GUARD_CALL_SLACK_S=0 meanwhile handed keep_held \
        "python3 '${AFTER}' < '${BATS_TEST_TMPDIR}/other.json' > /dev/null" "$(ran s1 10 make)"
    passed
    GUARD_HANDED_SETTLE_S=0 GUARD_CALL_SLACK_S=0 after 10
    reported
    [[ "${output}" == *"out/big.log cannot be scanned"* ]]
}

@test "handed: a zip nested deeper than is opened is told as not looked at inside, under a line without copies" {
    nested_zip "${H}/out/three.zip" 3 "${SENTINEL}"
    after
    reported
    [[ "${output}" == *"file:~/out/three.zip (in company)"* && "${output}" != *"all the way inside"* ]]
    nested_zip "${H}/out/four.zip" 4 "nothing of note"
    after
    reported
    [[ "${output}" == *"file:~/out/four.zip was not looked at all the way inside (a zip nested more than 2 deep)"* ]]
    after
    passed
}

@test "handed: when the look into area folders fails, what was found is told with the look that failed, which begins again where it did" {
    printf 'naming %s\n' "${SENTINEL}" > "${H}/out/page.md"
    failing area
    reported
    [[ "${output}" == *"file:~/out/page.md (in company)"* && "${output}" == *"(area_after) failed (RuntimeError)"* ]]
    [ ! -e "${AREA_GUARD_STATE}/s1.area" ]
    after
    passed
    failing area
    reported
    [[ "${output}" == *"(area_after) failed"* && "${output}" != *"page.md"* ]]
}

@test "handed: a check cut off after it found a file counts that file as stopped, and then tells it without the look into area folders" {
    printf 'naming %s\n' "${SENTINEL}" > "${H}/out/page.md"
    stopped area reasons ""
    [ "${status}" -eq 137 ]
    stopped area reasons ""
    [ "${status}" -eq 137 ]
    stopped area reasons ""
    reported
    [[ "${output}" == *"file:~/out/page.md could not be checked"* ]]
    [ ! -e "${AREA_GUARD_STATE}/s1.area" ]
    after
    passed
}

@test "handed: with local writes looked at after the call, a failing look at the handed files leaves what the other look found told" {
    printf 'naming %s\n' "${SENTINEL}" > "${H}/out/page.md"
    failing handed
    reported
    [[ "${output}" == *"a file made up for this test"* && "${output}" == *"(handed) failed (RuntimeError)"* ]]
    [ ! -e "${AREA_GUARD_STATE}/s1.handed" ]
    after
    reported
    [[ "${output}" == *"file:~/out/page.md (in company)"* ]]
}

@test "handed: under a line without copies the path written in a link takes the word list, and so does the file it leads to" {
    export AGENT_PLATFORM_ROOT="${H}/platform"
    local own="${H}/platform/agents/${SENTINEL}/notes" repo="${H}/repos/tool"
    mkdir -p "${own}" "${repo}/${SENTINEL}" "${repo}/plain"
    printf 'signed %s\n' "${SENTINEL}" > "${repo}/plain/signed.md"
    printf 'a note of its own\n' > "${repo}/plain/note.md"
    older
    ln -s "${repo}/${SENTINEL}" "${H}/out/folder"
    ln -s "${repo}/${SENTINEL}/gone.md" "${H}/out/gone.md"
    ln -s "${repo}/plain/signed.md" "${H}/out/signed.md"
    ln -s "${repo}/plain/note.md" "${H}/out/note.md"
    ln -s "${repo}/plain" "${H}/out/plain"
    ln -s "${own}" "${H}/out/mine"
    later
    reported
    local name
    for name in folder gone.md signed.md; do
        [[ "${output}" == *"out/${name} (in company)"* ]] || { echo "not told: ${name}: ${output}"; false; }
    done
    [[ "${output}" != *"out/note.md"* && "${output}" != *"out/plain ("* && "${output}" != *"out/mine"* ]]
    after
    passed
}

# scans_counted — a `python3` ahead on PATH that notes each send scan it is asked to run, in ${SCANS}.
scans_counted() {
    export SCANS="${BATS_TEST_TMPDIR}/scans" REAL_PYTHON
    REAL_PYTHON="$(command -v python3)"
    mkdir -p "${BATS_TEST_TMPDIR}/counting" && : > "${SCANS}"
    cat > "${BATS_TEST_TMPDIR}/counting/python3" <<'SHIM'
#!/bin/sh
case "$1" in */send-scan.py) echo "$*" >> "${SCANS}" ;; esac
exec "${REAL_PYTHON}" "$@"
SHIM
    chmod +x "${BATS_TEST_TMPDIR}/counting/python3"
    export PATH="${BATS_TEST_TMPDIR}/counting:${PATH}"
}
# reply — the lines of the report, one for each thing told.
reply() { jq -r '.reason' <<< "${output}" | grep -v '^handed: '; }

@test "handed: many files are judged together, with no scan process for each" {
    local i
    for i in 1 2 3 4; do printf 'own words %s\n' "$i" > "${H}/out/$i.md"; done
    printf 'signed %s\n' "${SENTINEL}" > "${H}/out/signed.md"
    scans_counted
    after
    reported
    [[ "$(reply)" == *"out/signed.md (in company): it carries a flagged identifier (word list)"* ]]
    [ "$(wc -l < "${SCANS}")" -eq 0 ] || { cat "${SCANS}"; false; }
}

@test "handed: a file a check stopped at before is judged by itself, the others still together" {
    printf 'own words\n' > "${H}/out/clean.md"
    printf 'signed %s\n' "${SENTINEL}" > "${H}/out/stops.md"
    stopped handed read_to_judge stops.md
    [ "${status}" -eq 137 ]
    printf 'own words too\n' > "${H}/out/new.md"
    scans_counted
    after
    reported
    [[ "$(reply)" == *"out/stops.md (in company)"* ]]
    grep -q 'out/stops.md' "${SCANS}"
    ! grep -q 'out/new.md' "${SCANS}"
}

@test "handed: files a shared scan cannot judge are each asked about by itself, and none passes for that" {
    printf 'own words\n' > "${H}/out/a.md"
    printf 'own words too\n' > "${H}/out/b.md"
    # a line of the list that does not compile
    printf '(\n' >> "${H}/.config/anon-words/company.txt"
    after
    reported
    [[ "$(reply)" == *"out/a.md: the word-list scan could not judge it"* ]]
    [[ "$(reply)" == *"out/b.md: the word-list scan could not judge it"* ]]
}

@test "handed: a text that a scan would read as bytes or as a zip makes no other file of the shared scan read so" {
    recipients
    # a word short enough that a scan reading bytes, which takes runs of twelve, would not see it
    printf 'qzjv\n' >> "${H}/.config/anon-words/company.txt"
    run python3 -c 'import importlib.util, sys
spec = importlib.util.spec_from_file_location("send_scan", sys.argv[1])
judged = importlib.util.module_from_spec(spec)
spec.loader.exec_module(judged)
for first in ("a\0b", "PK\x03\x04 and more"):
    files = [(f"{sys.argv[2]}/a.md", first), (f"{sys.argv[2]}/b.md", "qzjv")]
    refused, unjudged = judged.judge_each(files)
    print(sorted(unjudged), sorted(refused))' "${GUARD_ROOT}/scanners/destinations/send-scan.py" \
        "file:~/org/clients/beta/handout"
    [ "${output}" = "[] [1]"$'\n'"[] [1]" ] || { echo "${output}"; false; }
}

# judged <python> — run a piece of code with send-scan.py as `judged`, and as `name(n)` the destination of the file
# `n`.md in beta's folder.
judged() {
    run python3 -c 'import importlib.util, sys
spec = importlib.util.spec_from_file_location("send_scan", sys.argv[1])
judged = importlib.util.module_from_spec(spec)
spec.loader.exec_module(judged)
def name(n):
    return f"file:~/org/clients/beta/handout/{n}.md"
exec(sys.argv[2])' "${GUARD_ROOT}/scanners/destinations/send-scan.py" "$1"
}

@test "handed: a file the shared scan could not read is asked about by itself, though other files of it hit" {
    printf 'x\0y %s here\n' "${SENTINEL}" > "${H}/out/a.md"
    printf 'signed %s\n' "${SENTINEL}" > "${H}/out/b.md"
    printf 'own words\n' > "${H}/out/c.md"
    # starts as a zip does, and opens as none
    printf 'PK\003\004 %s\n' "${SENTINEL}" > "${H}/out/d.md"
    after
    reported
    local one
    for one in b d; do
        [[ "$(reply)" == *"out/${one}.md (in company)"* ]] || { echo "not told: ${one}: ${output}"; false; }
    done
    # a NUL this early makes a file no text: it passes, as it does alone
    [[ "$(reply)" != *"out/a.md"* && "$(reply)" != *"out/c.md"* ]]
    # a text that holds one, handed to the scan as it stands, is hit beside another as it is alone
    SENTINEL="${SENTINEL}" judged 'import os
word = os.environ["SENTINEL"]
refused, unjudged = judged.judge_each([("file:~/out/a.md", f"x\0y {word} here"), ("file:~/out/b.md", f"signed {word}")])
print(sorted(refused), sorted(unjudged))'
    [ "${output}" = "[0, 1] []" ] || { echo "${output}"; false; }
}

@test "handed: a joined payload the word-list scan cannot read passes none of its files" {
    recipients
    printf '#!/bin/sh\necho "$ANON_SCAN_PATHS" | while read -r one; do echo "$one: could not be read; NOT scanned" >&2; done\nexit 1\n' \
        > "${BATS_TEST_TMPDIR}/unreading.sh"
    UNREADING="${BATS_TEST_TMPDIR}/unreading.sh" judged 'import os, pathlib
judged.ANON = pathlib.Path(os.environ["UNREADING"])
refused, unjudged = judged.judge_each([(name("a"), "own words"), (name("b"), "own words too")])
print(sorted(refused), sorted(unjudged))'
    [ "${output}" = "[] [0, 1]" ] || { echo "${output}"; false; }
}

@test "handed: files handed to one area together are told as each alone, one read as bytes or as a zip among them" {
    recipients
    printf 'qzjv\n' >> "${H}/.config/anon-words/company.txt"
    SENTINEL="${SENTINEL}" judged 'import os
word = os.environ["SENTINEL"]
texts = {"a": f"x\0y {word} here", "b": "qzjv", "c": "own words", "d": f"PK\x03\x04 {word}", "e": "a\0b"}
def told(keys):
    status, why = judged.judge_texts([(name(k), name(k), texts[k], None) for k in keys])
    return status, sorted(k for k in keys if f"/{k}.md" in why)
alone = {k: told([k]) for k in texts}
print(alone)
for keys in (list("abcde"), list("eb"), list("db"), list("ba"), list("cd"), list("ce")):
    expected = (max(alone[k][0] for k in keys), sorted(n for k in keys for n in alone[k][1]))
    if told(keys) != expected:
        print("".join(keys), "alone", expected, "together", told(keys))'
    [ "${output}" = "{'a': (1, ['a']), 'b': (1, ['b']), 'c': (0, []), 'd': (1, ['d']), 'e': (0, [])}" ] || { echo "${output}"; false; }
}

@test "handed: a text the word-list scan cannot read hides nothing a later scan finds in another file of the area" {
    recipients
    # reads nothing of the payload a text like a zip's is put in
    printf '#!/bin/sh\necho "$ANON_SCAN_PATHS" | grep words-0 | while read -r one; do echo "$one: could not be read; NOT scanned" >&2; done\nexit 1\n' \
        > "${BATS_TEST_TMPDIR}/unreading.sh"
    UNREADING="${BATS_TEST_TMPDIR}/unreading.sh" ACME_TEXT="${ACME_TEXT}" judged 'import os, pathlib
judged.ANON = pathlib.Path(os.environ["UNREADING"])
status, why = judged.judge_texts([(name("a"), name("a"), "PK\x03\x04 words of my own", None),
                                  (name("b"), name("b"), os.environ["ACME_TEXT"], None)])
print(status, "/a.md: the word-list scan could not read it" in why, "/b.md: it carries what belongs" in why)'
    [ "${output}" = "1 True True" ] || { echo "${output}"; false; }
}

@test "handed: every file the joined judgement refuses is named in the form the look after a call reads" {
    recipients
    SENTINEL="${SENTINEL}" HOOKS="${GUARD_ROOT}/agent-hooks/claude-code" judged 'import os
sys.path.insert(0, os.environ["HOOKS"])
import hand_after
word = os.environ["SENTINEL"]
texts = [f"x\0y {word} here", f"PK\x03\x04 {word}", f"signed {word}"]
target, _, taken, _ = judged.placed(name("a"))
status, why = judged.judge_handed(target, taken, [(f"#{at}", [text], None) for at, text in enumerate(texts)], None)
read = [hand_after.HANDED_LINE.match(part) for part in why.split("; ")]
print(status, [(m[1], m[3]) for m in read if m], len([m for m in read if not m]))'
    [ "${output}" = "1 [('0', '1'), ('1', '1'), ('2', '1')] 0" ] || { echo "${output}"; false; }
}

@test "handed: every file that could not be checked is named, however many" {
    local i
    for i in 1 2 3 4 5 6 7; do printf 'signed %s\n' "${SENTINEL}" > "${H}/out/${i}.md"; done
    # cut off after all of them were found, twice: each has its two stops
    stopped area reasons ""
    stopped area reasons ""
    [ "${status}" -eq 137 ]
    after
    reported
    for i in 1 2 3 4 5 6 7; do
        [[ "${output}" == *"out/${i}.md could not be checked"* ]] || { echo "not named: ${i}: ${output}"; false; }
    done
}
