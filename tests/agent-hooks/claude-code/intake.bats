#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard.py + handed.py + scanners — an intake box (intake.txt): a session that
# read an area inside a boundary writes the boundary's common folders only through the box, and what goes
# into the box is compared with the private documents of the other areas and of its own, but not with
# itself where it already lies.
#
# A throwaway HOME holds a company with two clients (`a` and `b`) and a boundary of its own for notes that
# gather the company (`desk`), a plain common folder, and the box `~/org/intake`. No folder has a `.git`.

load ../../_internal/helpers
load _internal/verdicts
load _internal/call-start

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"
AFTER="${GUARD_ROOT}/agent-hooks/claude-code/handed.py"
A_TEXT="the calibration table reads seventeen at dawn"
A_PAGE="the harbour crane waits for the green signal before noon"
B_TEXT="the loading bay opens once the second bell has rung"

setup() {
    setup_words
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    A="${H}/org/clients/a"
    B="${H}/org/clients/b"
    COMMON="${H}/org/common"
    BOX="${H}/org/intake"
    mkdir -p "${A}/made" "${A}/received" "${B}/received" "${COMMON}" "${BOX}" "${H}/org/desk" \
        "${H}/org/handout" "${H}/scratch" "${GUARD_CONFIG_DIR}/patterns"
    printf '%s\n' "${A_TEXT}" > "${A}/received/notes.md"
    printf '%s\n' "${A_PAGE}" > "${A}/made/page.md"
    printf '%s\n' "${B_TEXT}" > "${B}/received/notes.md"
    printf 'company text\n' > "${COMMON}/memo.md"
    printf 'old\n' > "${COMMON}/existing.txt"
    printf 'old\n' > "${H}/scratch/plain.txt"

    export HOME="${H}"
    export AREA_GUARD_STATE="${H}/state"
    export GUARD_CORPUS_MAX_AGE=0
    export ANON_TRUTH_PATH="${H}/.config/anon-words/master.txt"
    mkdir -p "${H}/.config/anon-words"
    cp "${ANON_WORDS_FILE}" "${ANON_TRUTH_PATH}"
    unset GIT_CONFIG_GLOBAL GUARD_WORK_FOLDER PWA_SID
    printf 'company ~/org\na ~/org/clients/a\nb ~/org/clients/b\ndesk ~/org/desk\n' > "${GUARD_CONFIG_DIR}/areas.txt"
    printf '%s\n' 'AC-[0-9]{4}' > "${GUARD_CONFIG_DIR}/patterns/a.txt"
    destinations 'file:~/org/intake/* @here copies' 'file:~/org/handout/* @here copies'
    boxes 'company ~/org/intake'
}

destinations() { printf '%s\n' "$@" '* outside' > "${GUARD_CONFIG_DIR}/destinations.txt"; }
boxes() { printf '%s\n' '# the boxes' "$@" > "${GUARD_CONFIG_DIR}/intake.txt"; }

# call <session> <tool> <tool_input json> — run the hook on one tool call from CWD, or else from a folder
# in no area (a call from a client's folder marks its session with that client).
call() {
    local event
    event="$(jq -n --arg s "$1" --arg t "$2" --argjson i "$3" --arg c "${CWD:-${H}/scratch}" \
        '{session_id: $s, tool_name: $t, tool_input: $i, cwd: $c, hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
}
write() { call "$1" Write "$(jq -n --arg f "$2" --arg c "${3:-x}" '{file_path: $f, content: $c}')"; }
edit() { call "$1" Edit "$(jq -n --arg f "$2" --arg o "$3" --arg n "$4" '{file_path: $f, old_string: $o, new_string: $n}')"; }
shell() { call "$1" Bash "$(jq -n --arg c "$2" '{command: $c}')"; }
passed() { [ "${status}" -eq 0 ] && [ -z "${output}" ]; }

# reads <session> <file>... — the session reads each file, which marks it with the area the file is in.
reads() {
    local session="$1" file
    shift
    for file in "$@"; do
        call "${session}" Read "$(jq -n --arg f "${file}" '{file_path: $f}')"
        passed || return 1
    done
}

# after <session> — the after-call check on a Bash call.
after() {
    local event
    event="$(jq -n --arg s "$1" '{session_id: $s, tool_name: "Bash", tool_input: {command: "make"}, tool_response: {},
        tool_use_id: "toolu_1", cwd: "/", hook_event_name: "PostToolUse", duration_ms: 1000}')"
    keep_start "$1"
    run python3 "${AFTER}" <<< "${event}"
}
reported() { [ "${status}" -eq 0 ] && [[ "${output}" == *'"decision": "block"'* ]]; }

# writes_common <session> <expected: passed or denied> — each form of a write into the common folder.
writes_common() {
    local session="$1" verdict="$2" wrong=() command
    for command in "cp ${H}/scratch/plain.txt ${COMMON}/new.md" "echo x > ${COMMON}/new.txt" \
        "echo x | tee ${COMMON}/new.txt" "sed -i s/old/new/ ${COMMON}/existing.txt" \
        "python3 -c \"open('${COMMON}/new.txt','w').write('x')\""; do
        shell "${session}" "${command}"
        "${verdict}" || wrong+=("${command}")
    done
    write "${session}" "${COMMON}/new.txt"
    "${verdict}" || wrong+=(Write)
    edit "${session}" "${COMMON}/existing.txt" old new
    "${verdict}" || wrong+=(Edit)
    [ "${#wrong[@]}" -eq 0 ] || { echo "not ${verdict}: ${wrong[*]}"; return 1; }
}

# --- the line of writes -----------------------------------------------------------------------------

@test "intake: with no table, or no line for the boundary, a session that read a client writes the common folder" {
    rm -f "${GUARD_CONFIG_DIR}/intake.txt"
    reads s1 "${A}/received/notes.md"
    writes_common s1 passed
    mkdir -p "${H}/org/desk/box"
    destinations 'file:~/org/desk/box/* @here copies'
    boxes 'desk ~/org/desk/box'
    writes_common s1 passed
}

@test "intake: with a box, a session that read a client writes the common folder only through the box" {
    reads s1 "${A}/received/notes.md"
    writes_common s1 denied
    write s1 "${COMMON}/new.txt"
    denied "Or put it into ${BOX}: what goes in there is compared with the private documents"
    write s1 "${BOX}/new.txt" "a line of my own"
    passed
    shell s1 "cp ${H}/scratch/plain.txt ${BOX}/"
    passed
    shell s1 "echo fine > ${BOX}/note.txt"
    passed
}

@test "intake: a session that read the company alone, or nothing, writes the box and the common folder" {
    writes_common s0 passed
    reads s1 "${COMMON}/memo.md"
    writes_common s1 passed
    write s1 "${BOX}/new.txt" "a line of my own"
    passed
}

@test "intake: a session that read two clients writes the box, not the common folder" {
    reads s1 "${A}/received/notes.md" "${B}/received/notes.md"
    writes_common s1 denied
    write s1 "${BOX}/new.txt" "a line of my own"
    passed
}

@test "intake: a boundary inside the company, and a file a copies line holds, are judged as before" {
    reads s1 "${H}/org/desk" "${A}/received/notes.md"
    write s1 "${H}/org/desk/new.txt"
    denied "Do it in another session"
    [[ "${output}" != *"Or put it into"* ]]
    reads s2 "${A}/received/notes.md"
    write s2 "${H}/org/handout/new.txt" "a line of my own"
    passed
}

@test "intake: a session of a boundary inside the company writes its own folder as before" {
    printf 'desk\n' > "${H}/org/desk/memo.md"
    reads s1 "${H}/org/desk/memo.md"
    write s1 "${H}/org/desk/new.txt"
    passed
}

@test "intake: each box of a boundary takes files, and may-write answers as a write would" {
    mkdir -p "${H}/org/second"
    destinations 'file:~/org/intake/* @here copies' 'file:~/org/second/* company copies'
    boxes 'company ~/org/intake' "company ${H}/org/second"
    reads s1 "${A}/received/notes.md"
    write s1 "${H}/org/second/new.txt" "a line of my own"
    passed
    write s1 "${COMMON}/new.txt"
    denied "${BOX} or ${H}/org/second"
    run python3 "${HOOK}" may-write s1 "${COMMON}/new.txt"
    [ "${status}" -eq 1 ]
    run python3 "${HOOK}" may-write s1 "${BOX}/new.txt"
    [ "${status}" -eq 0 ]
}

# --- what goes into the box -------------------------------------------------------------------------

@test "intake: a file made in a client's folder is put into the box by a copy, a move or a write" {
    reads s1 "${A}/received/notes.md"
    local command CWD="${A}"
    for command in "cp made/page.md ${BOX}/" "mv made/page.md ${BOX}/" "ditto made/page.md ${BOX}/page.md" \
        "install -m 644 made/page.md ${BOX}/n.md" "cp -R made ${BOX}/" "rsync made/page.md ${BOX}/"; do
        shell s1 "${command}"
        passed || { echo "${command}: ${output}"; return 1; }
    done
    write s1 "${BOX}/page.md" "${A_PAGE}"
    passed
    # a second copy of the file in the client's folder is that file too
    cp "${A}/made/page.md" "${A}/made/page-old.md"
    shell s1 "cp made/page.md ${BOX}/"
    passed
}

@test "intake: a line another document of the client holds, or one of the other client, stops the file" {
    reads s1 "${A}/received/notes.md"
    local text CWD="${A}"
    for text in "${A_TEXT}" "${B_TEXT}"; do
        printf 'a cover line\n%s\n' "${text}" > "${A}/made/mixed.md"
        shell s1 "cp made/mixed.md ${BOX}/"
        denied "other than the one it is handed to, on line 2"
        write s1 "${BOX}/mixed.md" "a cover line
${text}"
        denied "on line 2"
    done
    # a file named in the same command does not excuse what the other one holds of it
    printf '%s\n%s\n' "a cover line" "${A_PAGE}" > "${A}/made/mixed.md"
    shell s1 "cp made/page.md made/mixed.md ${BOX}/"
    denied "mixed.md"
}

@test "intake: a part number and a word of the list stop a file, though it is the client's own" {
    reads s1 "${A}/received/notes.md"
    local CWD="${A}"
    printf 'order\nAC-1234\n' > "${A}/made/parts.txt"
    shell s1 "cp made/parts.txt ${BOX}/"
    denied "on line 2"
    cp "${ANON_WORDS_FILE}" "${H}/.config/anon-words/company.txt"
    printf 'signed %s\n' "${SENTINEL}" > "${A}/made/signed.txt"
    shell s1 "cp made/signed.txt ${BOX}/"
    denied "word list"
}

@test "intake: a line no page of the file shows is compared with the file's own documents too" {
    reads s1 "${A}/received/notes.md"
    local CWD="${A}"
    mk_office "${A}/made/deck.pptx" "${A_PAGE}"
    shell s1 "cp made/deck.pptx ${BOX}/"
    passed
    mk_office_part "${A}/made/titled.pptx" docProps/app.xml \
        "<Properties><TitlesOfParts><vt:lpstr>${A_TEXT}</vt:lpstr></TitlesOfParts></Properties>"
    shell s1 "cp made/titled.pptx ${BOX}/"
    denied "other than the one it is handed to"
    # a title that is part of a line the page shows, but is no line of it, is compared as well
    mk_office_part "${A}/made/cut.pptx" docProps/core.xml "<p><dc:title>${A_PAGE% before noon}</dc:title></p>"
    mk_office "${A}/made/cut-source.pptx" "${A_PAGE}"   # another of the client's documents shows the whole line
    shell s1 "cp made/cut.pptx ${BOX}/"
    denied "other than the one it is handed to"
}

@test "intake: another copies folder compares a file with its own source as before" {
    reads s1 "${A}/received/notes.md"
    local CWD="${A}"
    shell s1 "cp made/page.md ${H}/org/handout/"
    denied "other than the one it is handed to"
}

# --- after the call ---------------------------------------------------------------------------------

@test "intake: after the call a copied or moved file is silent, and one edited in the box is told" {
    reads s1 "${A}/received/notes.md"
    cp "${A}/made/page.md" "${BOX}/copied.md"
    after s1
    passed
    edit s1 "${BOX}/copied.md" "${A_PAGE}" "${A_PAGE} ${A_TEXT}"
    denied "other than the one it is handed to"
    printf '%s\n%s\n' "${A_PAGE}" "${A_TEXT}" > "${BOX}/copied.md"
    after s1
    reported
    [[ "${output}" == *"file:~/org/intake/copied.md"* && "${output}" != *"calibration"* ]]
}

@test "intake: a moved file is silent even while its old prints stand in the area's table" {
    export GUARD_CORPUS_SMALL_AREA=0
    reads s1 "${A}/received/notes.md"
    local CWD="${A}"
    shell s1 "cp made/page.md ${BOX}/first.md"
    passed
    mv "${A}/made/page.md" "${BOX}/moved.md"
    GUARD_CORPUS_MAX_AGE=21600 after s1
    passed
}

# --- what is nobody's own, and a file that lies in two areas ----------------------------------------

@test "intake: a document a _not-own line covers is compared with, however it is put into the box" {
    boxes 'company ~/org/intake' '_not-own */received/*'
    reads s1 "${A}/received/notes.md"
    local command CWD="${A}"
    for command in "cp received/notes.md ${BOX}/" "mv received/notes.md ${BOX}/got.md" \
        "rsync received/notes.md ${BOX}/"; do
        shell s1 "${command}"
        denied "other than the one it is handed to" || { echo "${command}: ${output}"; return 1; }
    done
    write s1 "${BOX}/got.md" "${A_TEXT}"
    denied "other than the one it is handed to"
    # a file of the same area in a folder no line covers is its own
    shell s1 "cp made/page.md ${BOX}/"
    passed
    cp "${A}/received/notes.md" "${BOX}/got.md"
    after s1
    reported
    [[ "${output}" == *"file:~/org/intake/got.md"* ]]
}

@test "intake: a file that says the same as a _not-own document is compared with every document" {
    boxes 'company ~/org/intake' '_not-own received/*'     # spelled from the folder of the area
    reads s1 "${A}/received/notes.md"
    local CWD="${A}"
    cp "${A}/made/page.md" "${A}/received/page.md"
    shell s1 "cp made/page.md ${BOX}/"
    denied "other than the one it is handed to"
    write s1 "${BOX}/page.md" "${A_PAGE}"
    denied "other than the one it is handed to"
}

@test "intake: a document two areas hold is compared with, and so is one the source's area does not hold" {
    reads s1 "${A}/received/notes.md"
    local CWD="${A}"
    mkdir -p "${B}/made"
    cp "${A}/made/page.md" "${B}/made/page.md"
    shell s1 "cp made/page.md ${BOX}/"
    denied "other than the one it is handed to"
    write s1 "${BOX}/page.md" "${A_PAGE}"
    denied "other than the one it is handed to"
    cp "${A}/made/page.md" "${BOX}/page.md"
    after s1
    reported
    rm "${B}/made/page.md" "${BOX}/page.md"
    shell s1 "cp made/page.md ${BOX}/"
    passed
}

@test "intake: a source that lies in no client's folder is no source: one client's file passes, no other does" {
    boxes 'company ~/org/intake' '_not-own */received/*'
    reads s1 "${A}/received/notes.md"
    local CWD="${A}" folder
    mkdir -p "${B}/made"
    for folder in "${COMMON}" "${H}/scratch" "${BOX}"; do
        cp "${A}/made/page.md" "${folder}/page.md"
        cp "${A}/received/notes.md" "${folder}/got.md"
        shell s1 "mv ${folder}/page.md ${BOX}/renamed.md"
        passed || { echo "own, from ${folder}: ${output}"; return 1; }
        shell s1 "mv ${folder}/got.md ${BOX}/renamed.md"
        denied "other than the one it is handed to" || { echo "received, from ${folder}: ${output}"; return 1; }
        cp "${A}/made/page.md" "${B}/made/page.md"
        shell s1 "mv ${folder}/page.md ${BOX}/renamed.md"
        denied "other than the one it is handed to" || { echo "of two, from ${folder}: ${output}"; return 1; }
        rm "${B}/made/page.md"
    done
}

# --- the table ---------------------------------------------------------------------------------------

# broken <why> — every call is refused and says why, a Read or an Edit of the table passes.
broken() {
    shell s0 "ls"
    denied "$1" || { echo "${output}"; return 1; }
    denied "every call is refused"
    call s0 Read "$(jq -n --arg f "${GUARD_CONFIG_DIR}/intake.txt" '{file_path: $f}')"
    passed
}

@test "intake: a line of neither form refuses every call" {
    boxes 'company org/intake'
    broken "intake.txt:2 is not"
    boxes 'company'
    broken "intake.txt:2 is not"
    boxes '_not-own'
    broken "intake.txt:2 is not"
    boxes '_not-own file:~/org/*'
    broken "intake.txt:2 is not"
    boxes '_notown ~/org/intake'
    broken "intake.txt:2 is not"
}

# shut <why> — the box of line 2 takes nothing: a session that read a client writes neither the common folder
# nor the box and is told the line and why; a call that writes neither, and one of a session that read the
# company alone, pass.
shut() {
    shell s1 "ls"
    passed || { echo "ls: ${output}"; return 1; }
    write s0 "${COMMON}/new.txt"
    passed || { echo "company: ${output}"; return 1; }
    write s0 "${BOX}/new.txt"
    passed
    write s1 "${COMMON}/new.txt"
    denied "A box is shut: ${GUARD_CONFIG_DIR}/intake.txt:2 takes nothing: $1" || { echo "${output}"; return 1; }
    [[ "${output}" != *"Or put it into"* ]]
    write s1 "${A}/made/new.txt"
    passed
}

@test "intake: a box no copies line would compare is shut, and only it" {
    reads s1 "${A}/received/notes.md"
    local lines
    for lines in 'file:~/org/handout/* @here copies' 'file:~/org/intake/* company' 'file:~/org/intake/* a copies'; do
        destinations "${lines}"
        shut "no \`file:" || return 1
        write s1 "${BOX}/new.txt"
        denied "A box is shut" || { echo "${lines}: ${output}"; return 1; }
    done
    # a line that stands before the copies line and takes the box's files
    destinations 'file:~/org/* company' 'file:~/org/intake/* @here copies'
    shut "no \`file:"
}

@test "intake: a box outside its boundary alone is shut, without naming the folder" {
    reads s1 "${A}/received/notes.md"
    mkdir -p "${B}/box" "${A}/box"
    boxes "company ${B}/box"
    shut "its folder does not lie in company alone"
    [[ "${output}" != *"clients/b"* ]]
    boxes "company ${A}/box"
    shut "its folder does not lie in company alone"
    write s1 "${A}/box/new.txt"
    denied "A box is shut"
    boxes "company ${H}/scratch"
    shut "its folder does not lie in company alone"
    write s1 "${H}/scratch/new.txt"
    denied "A box is shut"
}

@test "intake: a shut box beside one that takes files leaves that one open" {
    mkdir -p "${H}/org/second"
    boxes "company ${H}/org/second" 'company ~/org/intake'
    reads s1 "${A}/received/notes.md"
    write s1 "${COMMON}/new.txt"
    denied "Or put it into ${BOX}: what goes in there is compared with the private documents. A box is shut:"
    write s1 "${BOX}/new.txt" "a line of my own"
    passed
    write s1 "${H}/org/second/new.txt" "a line of my own"
    denied "A box is shut"
}

@test "intake: the boxes of many folders are told from tables read once, with the answers one ask each would give" {
    boxes '_not-own ~/org/handout/*' 'company ~/org/intake'
    mkdir -p "${BOX}/one" "${BOX}/two" "${COMMON}/one" "${COMMON}/two"
    run python3 - "${GUARD_ROOT}" "${BOX}/new.txt" "${BOX}/one/new.txt" "${BOX}/two/new.txt" \
        "${COMMON}/one/new.txt" "${COMMON}/two/new.txt" <<'PY'
import importlib.util
import sys
from pathlib import Path

root, files = Path(sys.argv[1]), [Path(word) for word in sys.argv[2:]]
sys.path[:0] = [str(root / "agent-hooks/claude-code"), str(root / "_common")]
import hand_after
import intake_boxes

spec = importlib.util.spec_from_file_location("send_scan", root / "scanners/destinations/send-scan.py")
send = importlib.util.module_from_spec(spec)
spec.loader.exec_module(send)
one_by_one = [send.box_globs(send.file_name(path), "company") for path in files]
read = {"intake": 0, "areas": 0, "destinations": 0}


def counted(name, real):
    def call(*words):
        read[name] += 1
        return real(*words)
    return call


intake_boxes.IntakeBoxes.load = counted("intake", intake_boxes.IntakeBoxes.load)
send.area_places = counted("areas", send.area_places)
send.rules = counted("destinations", send.rules)
grouped = hand_after._Judge._by_box(send, {("company", ()): files})
answers = {path: box for _, _, box, held in grouped for path in held}
assert [answers[path] for path in files] == one_by_one, (answers, one_by_one)
assert one_by_one[0] and one_by_one[0] == one_by_one[2] and one_by_one[3] is None, one_by_one
print(read)
PY
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
    [ "${output}" = "{'intake': 1, 'areas': 1, 'destinations': 1}" ] || { echo "${output}"; return 1; }
}

@test "intake: a line for a boundary areas.txt does not have changes nothing, and --settings names unused lines" {
    reads s1 "${A}/received/notes.md"
    boxes 'nosuch ~/org/intake'
    writes_common s1 passed
    run python3 "${GUARD_ROOT}/scanners/corpus/corpus-scan.py" --settings
    [[ "${output}" == *"not read: ${GUARD_CONFIG_DIR}/intake.txt:2 takes nothing: areas.txt has no boundary nosuch"* ]]
    boxes "company ${B}/nothing" 'company ~/org/intake'
    run python3 "${GUARD_ROOT}/scanners/corpus/corpus-scan.py" --settings
    [[ "${output}" == *"intake.txt:2 takes nothing: its folder does not lie in company alone"* ]]
    [[ "${output}" != *"intake.txt:3"* && "${output}" != *"clients/b"* ]]
}

@test "intake: the table is the guard's setting, so an agent that read a client does not write it" {
    reads s1 "${A}/received/notes.md"
    write s1 "${GUARD_CONFIG_DIR}/intake.txt" ""
    denied "guard's settings"
    shell s1 "rm ${GUARD_CONFIG_DIR}/intake.txt"
    denied "guard's settings"
}
