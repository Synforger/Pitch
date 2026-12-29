#!/usr/bin/env bats
# scripts/hand-over.sh — look through a file or folder to the end and place it in a folder a `copies`
# line holds, or place nothing.

load ../_internal/helpers
load ../agent-hooks/claude-code/_internal/handed_fixture

setup() {
    handed_home
    recipients
    OUT="${H}/org/clients/beta/handout"
    W="${H}/repos/tool"
    HAND_OVER="${GUARD_ROOT}/scripts/hand-over.sh"
    unset CLAUDE_CODE_SESSION_ID   # the session running the tests is not the one the fixtures speak of
}

hand_over() { run bash "${HAND_OVER}" "$1" "${2:-${OUT}}"; }
# nothing — the folder is as empty as it was, and no copy is left beside it
nothing() {
    [ -z "$(ls -A "${OUT}")" ] || { echo "left in the folder: $(ls -A "${OUT}")"; return 1; }
    [ -z "$(find "${H}/org" -name '.hand-over-*')" ] || { echo "a copy is left"; return 1; }
}

# large_zip <zip> [<name> <text>] — a zip of more files than a hook reads, with one more if named.
large_zip() {
    python3 - "$@" <<'PY'
import sys, zipfile
with zipfile.ZipFile(sys.argv[1], "w") as archive:
    for number in range(7100):
        archive.writestr(f"notes/{number}.txt", f"a note of my own, number {number}\n")
    if len(sys.argv) > 2:
        archive.writestr(sys.argv[2], sys.argv[3] + "\n")
PY
}

# copied_guard — the guard's code in a folder of its own, where a stand-in for the key scanner can lie.
copied_guard() {
    local copy="${BATS_TEST_TMPDIR}/guard"
    mkdir -p "${copy}/scanners/secrets"
    cp -R "${GUARD_ROOT}/_common" "${GUARD_ROOT}/agent-hooks" "${GUARD_ROOT}/scripts" "${copy}/"
    cp -R "${GUARD_ROOT}/scanners/destinations" "${GUARD_ROOT}/scanners/corpus" "${GUARD_ROOT}/scanners/words" \
        "${copy}/scanners/"
    cp -R "${GUARD_ROOT}/git-hooks" "${copy}/"
    cat > "${copy}/scanners/secrets/secret-scan.py"
    HAND_OVER="${copy}/scripts/hand-over.sh"
}

@test "hand-over: a zip of more than 7,000 files is placed, and the check after the call leaves it be" {
    large_zip "${W}/big.zip"
    hand_over "${W}/big.zip"
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
    [[ "${output}" == *"placed file:~/org/clients/beta/handout/big.zip"* ]]
    cmp "${W}/big.zip" "${OUT}/big.zip"
    GUARD_HANDED_SETTLE_S=0 after
    passed
    # changed since it was looked through, it is judged like any other
    printf 'more' >> "${OUT}/big.zip"
    GUARD_HANDED_SETTLE_S=0 after
    reported
    [[ "${output}" == *"big.zip cannot be scanned"* ]]
}

@test "hand-over: one document of another client among 7,000 files stops it, named by its file and line" {
    large_zip "${W}/mixed.zip" drafts/plan.md "${ACME_TEXT}"
    hand_over "${W}/mixed.zip"
    [ "${status}" -eq 1 ] || { echo "${output}"; return 1; }
    [[ "${output}" == *"mixed.zip/drafts/plan.md: it carries what belongs to a boundary other than the one it is handed to, on line 1"* ]] \
        || { echo "${output}"; return 1; }
    [[ "${output}" != *"calibration"* && "${output}" != *"acme"* ]]
    nothing
}

@test "hand-over: a folder is placed whole, with the line saying how its programs were looked at" {
    app "${W}/pack/App.app" "a build of its own"
    printf 'read me\n' > "${W}/pack/README.md"
    hand_over "${W}/pack"
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
    [[ "${output}" == *"only names and part numbers were looked for"* ]]
    diff -r "${W}/pack" "${OUT}/pack"
    GUARD_HANDED_SETTLE_S=0 after
    passed
}

@test "hand-over: nothing is left when it is interrupted" {
    copied_guard <<'PY'
import pathlib, time
pathlib.Path(__file__).with_name("started").touch()
time.sleep(30)
PY
    printf 'read me\n' > "${W}/a.md"
    bash "${HAND_OVER}" "${W}/a.md" "${OUT}" > "${BATS_TEST_TMPDIR}/said" 2>&1 3>&- &
    local hand_over_pid=$! waited=0
    until [ -e "${BATS_TEST_TMPDIR}/guard/scanners/secrets/started" ]; do
        sleep 0.1
        waited=$((waited + 1))
        [ "${waited}" -lt 100 ]
    done
    [ -n "$(find "${H}/org" -name '.hand-over-*')" ]
    kill -TERM "${hand_over_pid}"
    local ended=0
    wait "${hand_over_pid}" || ended=$?
    [ "${ended}" -eq 130 ] || { echo "ended ${ended}"; cat "${BATS_TEST_TMPDIR}/said"; return 1; }
    nothing
}

@test "hand-over: what changes while it is looked through is not placed" {
    printf 'read me\n' > "${W}/a.md"
    copied_guard <<PY
with open("${W}/a.md", "a") as source:
    source.write("written meanwhile\n")
PY
    hand_over "${W}/a.md"
    [ "${status}" -eq 1 ] || { echo "${output}"; return 1; }
    [[ "${output}" == *"changed while it was looked through"* ]]
    nothing
}

@test "hand-over: a file holding a key is not placed, named by the file and the line's kind" {
    # a stand-in for the key scanner: it finds the word it is told, and says the line and the kind
    copied_guard <<'PY'
import sys
found = [n for n, line in enumerate(open(sys.argv[1], errors="replace"), 1) if "made-up-secret" in line]
for n in found:
    print(f"{sys.argv[1]}:{n}: a made-up kind of key")
sys.exit(1 if found else 0)
PY
    mkdir -p "${W}/pack"
    printf 'read me\n' > "${W}/pack/a.md"
    program "${W}/pack/tool" "made-up-secret"
    hand_over "${W}/pack"
    [ "${status}" -eq 1 ] || { echo "${output}"; return 1; }
    [[ "${output}" == *"pack/tool: it holds the value of a key"*"a made-up kind of key"* ]] || { echo "${output}"; return 1; }
    [[ "${output}" != *"made-up-secret"* ]]
    nothing
}

@test "hand-over: a folder no copies line holds, a name already there and a link out of the folder are refused" {
    printf 'read me\n' > "${W}/a.md"
    hand_over "${W}/a.md" "${W}"
    [ "${status}" -eq 2 ] && [[ "${output}" == *"no folder a \`copies\` line"*"\`handout\` folder of your own"* ]] \
        || { echo "${output}"; return 1; }
    printf 'another\n' > "${OUT}/a.md"
    hand_over "${W}/a.md"
    [ "${status}" -eq 2 ] && [[ "${output}" == *"already there"* ]]
    [ "$(cat "${OUT}/a.md")" = "another" ]
    rm "${OUT}/a.md"
    mkdir -p "${W}/pack" && ln -s "${H}/org/clients/acme/received/notes.md" "${W}/pack/notes.md"
    hand_over "${W}/pack"
    [ "${status}" -eq 1 ] && [[ "${output}" == *"a link that leads out of the folder"* ]] || { echo "${output}"; return 1; }
    nothing
}

@test "hand-over: a session that read another client's folder places nothing in this one's" {
    call Read "$(jq -n --arg f "${H}/org/clients/acme/received/notes.md" '{file_path: $f}')"
    printf 'words of my own\n' > "${W}/a.md"
    CLAUDE_CODE_SESSION_ID=s1 hand_over "${W}/a.md"
    [ "${status}" -eq 1 ] && [[ "${output}" == *"this session has read inside"* ]] || { echo "${output}"; return 1; }
    nothing
    CLAUDE_CODE_SESSION_ID=s1 hand_over "${W}/a.md" "${H}/org/clients/acme/handout"
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
}

@test "hand-over: the entry guard lets the command run" {
    printf 'read me\n' > "${W}/a.md"
    bash_call "bash ${HAND_OVER} a.md ${OUT}"
    passed || { echo "${output}"; return 1; }
}
