# shellcheck shell=bash
# The home the tests of files handed to people work in (handed.bats, handed-packed.bats,
# tests/scripts/hand-over.bats): a company folder with clients inside it, each with one made-up
# document, and the folders files are handed on from.

# shellcheck source=verdicts.bash
source "${GUARD_ROOT}/tests/agent-hooks/claude-code/_internal/verdicts.bash"
# shellcheck source=call-start.bash
source "${GUARD_ROOT}/tests/agent-hooks/claude-code/_internal/call-start.bash"

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"
AFTER="${GUARD_ROOT}/agent-hooks/claude-code/handed.py"
ACME_TEXT="the calibration table reads seventeen at dawn"
BETA_TEXT="the loading bay opens once the second bell has rung"
HOUSE_TEXT="every deck of the house closes on this same printed sentence"

# handed_home — a home with the company, its client `acme`, `out/` for the company and the word lists.
handed_home() {
    setup_words
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    mkdir -p "${H}/org/clients/acme/received" "${H}/out" "${H}/repos/tool" "${GUARD_CONFIG_DIR}"
    printf '%s\n' "${ACME_TEXT}" > "${H}/org/clients/acme/received/notes.md"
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

# recipients — after handed_home: the clients `acme` and `beta`, a document of each and one of the
# company, an identifier shape of acme's, and one line for the `handout/` folder of every area.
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

# call <tool> <input json> — run the entry guard on one tool call.
call() {
    local event
    event="$(jq -n --arg t "$1" --argjson i "$2" --arg c "${H}/repos/tool" \
        '{session_id: "s1", tool_name: $t, tool_input: $i, cwd: $c, hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
}
write() { call Write "$(jq -n --arg f "$1" --arg c "$2" '{file_path: $f, content: $c}')"; }
bash_call() { call Bash "$(jq -n --arg c "$1" '{command: $c}')"; }
# after [duration ms] [session] — run the after-call check on a Bash call that took that long.
after() {
    local event
    event="$(jq -n --argjson d "${1:-1000}" --arg s "${2:-s1}" \
        '{session_id: $s, tool_name: "Bash", tool_input: {command: "make"}, tool_response: {},
          tool_use_id: "toolu_1", cwd: "/", hook_event_name: "PostToolUse", duration_ms: $d}')"
    keep_start "${2:-s1}"
    run python3 "${AFTER}" <<< "${event}"
}

# ran <session> <duration ms> <command> — the event of a Bash call that has run.
ran() {
    jq -n --arg s "$1" --argjson d "$2" --arg c "$3" \
        '{session_id: $s, tool_name: "Bash", tool_input: {command: $c}, tool_response: {},
          tool_use_id: "toolu_1", cwd: "/", hook_event_name: "PostToolUse", duration_ms: $d}'
}
# meanwhile <module> <function> <command> <event> — run the after-call check (`handed`) or the look (`handed_folders`)
# with <command> run once, when it first comes back from <function>.
meanwhile() {
    run python3 "${GUARD_ROOT}/tests/agent-hooks/claude-code/_internal/meanwhile.py" \
        "${GUARD_ROOT}/agent-hooks/claude-code" "$1" "$2" "$3" <<< "$4"
}

passed() { [ "${status}" -eq 0 ] && [ -z "${output}" ]; }
reported() { [ "${status}" -eq 0 ] && [[ "${output}" == *'"decision": "block"'* ]]; }

# deck <path> <text> — a presentation that holds <text> in a property no page shows.
deck() {
    mk_office_part "$1" docProps/app.xml \
        "<Properties><TitlesOfParts><vt:lpstr>$2</vt:lpstr></TitlesOfParts></Properties>"
}
# unnamed — the refusal or report says nothing of what was found: not the text, not the other area.
unnamed() { [[ "${output}" != *"calibration"* && "${output}" != *"AC-1234"* && "${output}" != *"acme"* ]]; }

# program <path> <string> — a file that opens as a program does, holding <string>.
program() {
    mkdir -p "$(dirname "$1")"
    printf '\317\372\355\376\0\0\0\0%s\0\1\2' "$2" > "$1"
}

# app <folder.app> <string> — an app bundle whose program holds <string>.
app() {
    mkdir -p "$1/Contents/Resources"
    printf '<plist/>\n' > "$1/Contents/Info.plist"
    program "$1/Contents/MacOS/app" "$2"
}
# looked <tries ended> <handed|gate> <function> <text> — look at the sheet of a Bash call as a worker does, the first
# <tries ended> tries killed as a time limit kills them, at the first call of <function> (of handed.py, or of its
# gate) with <text> among what it is handed; then say what the session is told. The call is given a minute, so that
# what the test laid down counts as changed during it however slowly the programs here start.
looked() {
    keep_start s1
    run python3 -c 'import json, os, signal, sys
sys.path.insert(0, sys.argv[1])
import after_found, after_queue, after_worker, handed, handed_gate
sheet = handed.noted_sheet(json.load(sys.stdin), "s1")[0]
name = after_queue.put(sheet)
owner = {"handed": handed, "gate": handed_gate.HandedGate}[sys.argv[3]]
real = getattr(owner, sys.argv[4])
def cut(*given):
    if any(sys.argv[5] in str(one) for one in given):
        os.kill(os.getpid(), signal.SIGKILL)
    return real(*given)
ended = int(sys.argv[2])
while (held := after_queue.claim(name)) is not None:
    setattr(owner, sys.argv[4], cut if ended > 0 else real)
    ended -= 1
    after_worker.finish(name, after_queue.read(after_queue.TAKEN / name), wide=False)
    os.close(held)
with after_found.telling("s1") as (refused, notes):
    print("\n".join(refused + notes))' "${GUARD_ROOT}/agent-hooks/claude-code" "$1" "$2" "$3" "$4" <<< "$(ran s1 60000 make)"
}
# broken <kill|raise> <handed|gate|area> <function> <text> — run the after-call check of a Bash call in which the
# first call of <function> (of handed.py, of its gate, or of area_after.py) with <text> among what it is handed ends
# the process, as a time limit does, or raises.
broken() {
    keep_start s1
    run python3 -c 'import os, signal, sys
sys.path.insert(0, sys.argv[1])
import handed, handed_gate
owner = {"handed": handed, "gate": handed_gate.HandedGate, "area": handed.area_after}[sys.argv[3]]
real = getattr(owner, sys.argv[4])
def cut(*given, **named):
    if any(sys.argv[5] in str(one) for one in given):
        if sys.argv[2] == "kill":
            os.kill(os.getpid(), signal.SIGKILL)
        raise RuntimeError("made to fail")
    return real(*given, **named)
setattr(owner, sys.argv[4], cut)
sys.exit(handed.main())' "${GUARD_ROOT}/agent-hooks/claude-code" "$1" "$2" "$3" "$4" <<< "$(ran s1 1000 make)"
}
# failing <area|handed> — run the after-call check of a Bash call in which the look into area folders, or the look at
# the files left for the operator, begins and then fails. With `handed`, local writes are looked at after the call
# (`tell`) and that look, which goes first, has something of its own to say.
failing() {
    keep_start s1
    run python3 -c 'import sys
sys.path.insert(0, sys.argv[1])
import handed
def fails(*given, **named):
    raise RuntimeError("made to fail")
def begins_and_fails(event, session, began):
    began()
    fails()
if sys.argv[2] == "area":
    handed.area_after.reasons = begins_and_fails
else:
    handed.hand_after.active = lambda: True
    handed.hand_after.note = lambda event, session, ended: {}
    handed.hand_after.look = lambda *given, **named: (["hand-after: a file made up for this test"], [], 0)
    handed.handed_reasons = fails
sys.exit(handed.main())' "${GUARD_ROOT}/agent-hooks/claude-code" "$1" <<< "$(ran s1 1000 make)"
}
# nested_zip <path> <depth> <text> — a zip that holds <text> in a file <depth> zips deep.
nested_zip() {
    python3 -c 'import io, sys, zipfile
data, name = sys.argv[3].encode() + b"\n", "note.txt"
for depth in range(int(sys.argv[2])):
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as archive:
        archive.writestr(name, data)
    data, name = packed.getvalue(), f"level{depth}.zip"
open(sys.argv[1], "wb").write(data)' "$1" "$2" "$3"
}
# zipped <zip> <text> — a zip holding one document that says <text>.
zipped() {
    python3 -c 'import sys, zipfile
with zipfile.ZipFile(sys.argv[1], "w") as archive:
    archive.writestr("in.md", sys.argv[2])' "$1" "$2"
}
# unjudging — a `python3` ahead on PATH under which every private-document scan fails.
unjudging() {
    export REAL_PYTHON
    REAL_PYTHON="$(command -v python3)"
    mkdir -p "${BATS_TEST_TMPDIR}/unjudging"
    printf '#!/bin/sh\ncase "$1" in */corpus-scan.py) exit 3 ;; esac\nexec "${REAL_PYTHON}" "$@"\n' \
        > "${BATS_TEST_TMPDIR}/unjudging/python3"
    chmod +x "${BATS_TEST_TMPDIR}/unjudging/python3"
    export PATH="${BATS_TEST_TMPDIR}/unjudging:${PATH}"
}
