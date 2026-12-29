#!/usr/bin/env bats
# agent-hooks/claude-code/handed.py + outgoing.py + scanners/destinations/send-scan.py — a file the
# agent leaves for the operator to hand to people (a `file:` line of destinations.txt) takes the
# destination's word list: a file tool's write before it is made, any other call's file after it.
#
# A throwaway HOME holds a company folder with a client inside it, each with one made-up document,
# and `out/`, the folder the operator hands files on from.

load ../../_internal/helpers
load _internal/verdicts

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"
AFTER="${GUARD_ROOT}/agent-hooks/claude-code/handed.py"
CLIENT_TEXT="the calibration table reads seventeen at dawn"

setup() {
    setup_words
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    mkdir -p "${H}/org/clients/acme/received" "${H}/out" "${H}/repos/tool" "${GUARD_CONFIG_DIR}"
    printf '%s\n' "${CLIENT_TEXT}" > "${H}/org/clients/acme/received/notes.md"
    export HOME="${H}"
    export AREA_GUARD_STATE="${H}/state"
    export GUARD_CORPUS_MAX_AGE=0
    printf 'company ~/org\nclient  ~/org/clients/acme\n' > "${GUARD_CONFIG_DIR}/areas.txt"
    # the operator's list flags a real name and a handle; the company's list only the handle
    export ANON_TRUTH_PATH="${H}/.config/anon-words/master.txt"
    mkdir -p "${H}/.config/anon-words"
    printf '%s\n' "${SENTINEL}" "Taro Example" > "${ANON_WORDS_FILE}"
    cp "${ANON_WORDS_FILE}" "${ANON_TRUTH_PATH}"
    printf '%s\n' "${SENTINEL}" > "${H}/.config/anon-words/company.txt"
    printf '%s\n' 'file:~/out/* company' '* outside' > "${GUARD_CONFIG_DIR}/destinations.txt"
}

# call <tool> <input json> — run the entry guard on one tool call.
call() {
    local event
    event="$(jq -n --arg t "$1" --argjson i "$2" --arg c "${H}/repos/tool" \
        '{session_id: "s1", tool_name: $t, tool_input: $i, cwd: $c, hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
}
write() { call Write "$(jq -n --arg f "$1" --arg c "$2" '{file_path: $f, content: $c}')"; }
# after [duration ms] [session] — run the after-call check on a Bash call that took that long.
after() {
    local event
    event="$(jq -n --argjson d "${1:-1000}" --arg s "${2:-s1}" \
        '{session_id: $s, tool_name: "Bash", tool_input: {command: "make"}, tool_response: {},
          tool_use_id: "toolu_1", cwd: "/", hook_event_name: "PostToolUse", duration_ms: $d}')"
    run python3 "${AFTER}" <<< "${event}"
}

passed() { [ "${status}" -eq 0 ] && [ -z "${output}" ]; }
reported() { [ "${status}" -eq 0 ] && [[ "${output}" == *'"decision": "block"'* ]]; }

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
    call mcp__acme__drive_upload_file "$(jq -n --arg t "${CLIENT_TEXT}" '{text: $t}')"
    denied
    [[ "${output}" == *"private area"* ]]
    write "${H}/out/c.md" "${CLIENT_TEXT}"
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
ACME_TEXT="the calibration table reads seventeen at dawn"
BETA_TEXT="the loading bay opens once the second bell has rung"
HOUSE_TEXT="every deck of the house closes on this same printed sentence"
recipients() {
    mkdir -p "${H}/org/clients/beta/received" "${H}/org/common" "${GUARD_CONFIG_DIR}/patterns" \
        "${H}/org/clients/acme/handout" "${H}/org/clients/beta/handout" "${H}/org/handout"
    printf '%s\n' "${BETA_TEXT}" > "${H}/org/clients/beta/received/notes.md"
    printf '%s\n' "${HOUSE_TEXT}" > "${H}/org/common/closing.md"
    printf 'company ~/org\nacme    ~/org/clients/acme\nbeta    ~/org/clients/beta\n' > "${GUARD_CONFIG_DIR}/areas.txt"
    printf '%s\n' 'AC-[0-9]{4}' > "${GUARD_CONFIG_DIR}/patterns/acme.txt"
    destinations 'file:~/org/*handout/* @here copies'
}
destinations() { printf '%s\n' "$@" '* outside' > "${GUARD_CONFIG_DIR}/destinations.txt"; }
bash_call() { call Bash "$(jq -n --arg c "$1" '{command: $c}')"; }
# deck <path> <text> — a presentation that holds <text> in a property no page shows.
deck() {
    mk_office_part "$1" docProps/app.xml \
        "<Properties><TitlesOfParts><vt:lpstr>$2</vt:lpstr></TitlesOfParts></Properties>"
}
# unnamed — the refusal or report says nothing of what was found: not the text, not the other area.
unnamed() { [[ "${output}" != *"calibration"* && "${output}" != *"AC-1234"* && "${output}" != *"acme"* ]]; }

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
    denied "cannot be scanned (not a text file)"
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

@test "handed copies: a line without copies compares no documents, and still takes no shape of another boundary" {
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
    reported
    [[ "${output}" == *"handout/a.md"* && "${output}" != *"disk.dmg"* ]]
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
