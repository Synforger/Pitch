#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard.py — a session that read inside one area is held to that area and
# the areas around it when it writes a folder that no git repository holds, and one that read two areas
# side by side writes into neither.
#
# A throwaway HOME holds a company with two clients (`a` and `b`), the operator's notes (_exempt) and
# a folder in no area. None of the folders written here has a `.git`. A session marks itself by reading
# a file of client b; each form of a write is judged in a session of its own for each place, so a form
# that is let through (a call naming a folder of another area marks the session) never leaves a mark
# behind for the next form.

load ../../_internal/helpers
load _internal/verdicts

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"

setup() {
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    CLIENT_A="${H}/org/clients/a"
    CLIENT_B="${H}/org/clients/b"
    OUTSIDE="${H}/scratch"
    NOTES="${H}/notes"
    mkdir -p "${CLIENT_A}/plain" "${CLIENT_B}/plain" "${H}/org/received" "${OUTSIDE}" "${NOTES}/plain"
    printf 'b text\n' > "${CLIENT_B}/memo.md"
    printf 'company text\n' > "${H}/org/received/memo.md"
    for dir in "${CLIENT_A}/plain" "${CLIENT_B}/plain" "${H}/org/received" "${OUTSIDE}" "${NOTES}/plain"; do
        printf 'old\n' > "${dir}/existing.txt"
    done

    export HOME="${H}"
    export GUARD_CONFIG_DIR="${H}/.config/guard"
    export AREA_GUARD_STATE="${H}/state"
    unset GIT_CONFIG_GLOBAL GUARD_WORK_FOLDER PWA_SID
    mkdir -p "${GUARD_CONFIG_DIR}"
    cat > "${GUARD_CONFIG_DIR}/areas.txt" <<'AREAS'
company ~/org
a       ~/org/clients/a
b       ~/org/clients/b
_exempt ~/notes
AREAS
}

# call <session> <tool> <tool_input json> — run the hook on one tool call from the home folder.
call() {
    local event
    event="$(jq -n --arg s "$1" --arg t "$2" --argjson i "$3" --arg c "${H}" \
        '{session_id: $s, tool_name: $t, tool_input: $i, cwd: $c, hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
}

# mark <session> <file> — the session reads a file, which marks it with the area the file is in.
mark() {
    call "$1" Read "$(jq -n --arg f "$2" '{file_path: $f}')"
    [ "${status}" -eq 0 ] && [ -z "${output}" ]
}

passed() { [ "${status}" -eq 0 ] && [ -z "${output}" ]; }

# The forms of a write into a folder, one per way the guard reads a write.
FORMS=(cp redirect tee sed python Edit Write)

form_call() {
    local session="$1" form="$2" dir="$3" shell
    case "${form}" in
        cp)       shell="cp ${OUTSIDE}/existing.txt ${dir}/new.md" ;;
        redirect) shell="echo x > ${dir}/new.txt" ;;
        tee)      shell="echo x | tee ${dir}/new.txt" ;;
        sed)      shell="sed -i s/old/new/ ${dir}/existing.txt" ;;
        python)   shell="python3 -c \"open('${dir}/new.txt','w').write('x')\"" ;;
        Edit)     call "${session}" Edit "$(jq -n --arg f "${dir}/existing.txt" '{file_path: $f, old_string: "old", new_string: "new"}')"
                  return ;;
        Write)    call "${session}" Write "$(jq -n --arg f "${dir}/new.txt" '{file_path: $f, content: "x"}')"
                  return ;;
    esac
    call "${session}" Bash "$(jq -n --arg c "${shell}" '{command: $c}')"
}

# every_form <verdict> <read files or -> <dir> — every form, each in a session that read the files (`:`
# between two) or none.
every_form() {
    local verdict="$1" read_files="$2" dir="$3" form session read_file files wrong=()
    IFS=: read -ra files <<< "${read_files}"
    for form in "${FORMS[@]}"; do
        session="${form}-${verdict}-${dir//\//_}-${read_files//\//_}"
        session="s$(printf '%s' "${session}" | cksum | tr -d ' ')"
        for read_file in "${files[@]}"; do
            [ "${read_file}" = - ] || mark "${session}" "${read_file}"
        done
        form_call "${session}" "${form}" "${dir}"
        "${verdict}" || wrong+=("${form}")
    done
    [ "${#wrong[@]}" -eq 0 ] || { echo "not ${verdict} into ${dir#"${H}"/}: ${wrong[*]}"; return 1; }
}

@test "marked writes: a session that read client b cannot write a folder of client a that no repository holds" {
    every_form denied "${CLIENT_B}/memo.md" "${CLIENT_A}/plain"
}

@test "marked writes: ... but writes a folder of client b, the company around it not counting against it" {
    every_form passed "${CLIENT_B}/memo.md" "${CLIENT_B}/plain"
}

@test "marked writes: ... and a folder of the company around it that no client holds" {
    every_form passed "${CLIENT_B}/memo.md" "${H}/org/received"
}

@test "marked writes: ... and a folder in no area" {
    every_form passed "${CLIENT_B}/memo.md" "${OUTSIDE}"
}

@test "marked writes: ... and the exempt notes" {
    every_form passed "${CLIENT_B}/memo.md" "${NOTES}/plain"
}

@test "marked writes: a session that read only the company writes no client's folder, the client being inside it, not around it" {
    every_form denied "${H}/org/received/memo.md" "${CLIENT_A}/plain"
    every_form denied "${H}/org/received/memo.md" "${CLIENT_B}/plain"
}

@test "marked writes: a session that read nothing in an area writes client a's folder" {
    every_form passed - "${CLIENT_A}/plain"
}

# --- two areas side by side, and an area that holds only a folder made for one of them ------------

# two_clients — `h` is a boundary inside the company with a folder of client a's in it (`h/to-a`), and
# BOTH and ALL name the files a session reads to be held to a and b, and to the company too. Its tests
# take two shell forms and one file tool: a session here reads up to three files before each form, the
# line under test is the one every form reaches, and a test has 17 seconds.
two_clients() {
    FORMS=(cp redirect Write)
    HOLDING="${H}/org/h"
    mkdir -p "${HOLDING}/own" "${HOLDING}/to-a" "${CLIENT_A}/handout" "${HOLDING}/handout"
    printf 'old\n' | tee "${HOLDING}/own/existing.txt" "${HOLDING}/to-a/existing.txt" \
        "${CLIENT_A}/handout/existing.txt" "${HOLDING}/handout/existing.txt" > /dev/null
    printf 'a text\n' > "${CLIENT_A}/memo.md"
    printf 'h ~/org/h\na ~/org/h/to-a\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    BOTH="${CLIENT_A}/memo.md:${CLIENT_B}/memo.md"
    ALL="${H}/org/received/memo.md:${BOTH}"
}

@test "marked writes: a session that read clients a and b writes into neither" {
    two_clients
    every_form denied "${BOTH}" "${CLIENT_A}/plain"
    every_form denied "${BOTH}" "${CLIENT_B}/plain"
}

@test "marked writes: ... nor into either once it has read the company too" {
    two_clients
    every_form denied "${ALL}" "${CLIENT_A}/plain"
    every_form denied "${ALL}" "${CLIENT_B}/plain"
}

@test "marked writes: ... nor into the area holding a folder of a's, that folder included" {
    two_clients
    every_form denied "${BOTH}" "${HOLDING}/to-a"
    every_form denied "${BOTH}" "${HOLDING}/own"
}

@test "marked writes: ... but writes the company's folder and a folder in no area" {
    two_clients
    every_form passed "${BOTH}" "${H}/org/received"
    every_form passed "${BOTH}" "${OUTSIDE}"
}

@test "marked writes: ... and the company's folder and the exempt notes once it has read the company too" {
    two_clients
    every_form passed "${ALL}" "${H}/org/received"
    every_form passed "${ALL}" "${NOTES}/plain"
}

@test "marked writes: its refusal says which declarations keep a folder writable, and one for another area's does not" {
    two_clients
    mark both "${CLIENT_A}/memo.md"; mark both "${CLIENT_B}/memo.md"
    form_call both Write "${CLIENT_A}/plain"
    denied "this session has read inside a, b"
    [[ "${output}" == *'stays writable where a `_carries` line of the area holding it names b'* ]]
    mark one "${CLIENT_B}/memo.md"
    form_call one Write "${CLIENT_A}/plain"
    denied "this session has read inside b"
    [[ "${output}" != *"_carries"* ]]
}

@test "marked writes: a session that read client a alone writes a's folders and the company's as before" {
    two_clients
    every_form passed "${CLIENT_A}/memo.md" "${CLIENT_A}/plain"
    every_form passed "${CLIENT_A}/memo.md" "${H}/org/received"
}

@test "marked writes: ... and not client b's, as before" {
    two_clients
    every_form denied "${CLIENT_A}/memo.md" "${CLIENT_B}/plain"
}

@test "marked writes: ... and one that read only the company writes the company's and no client's, as before" {
    two_clients
    every_form passed "${H}/org/received/memo.md" "${H}/org/received"
    every_form denied "${H}/org/received/memo.md" "${CLIENT_A}/plain"
}

@test "marked writes: ... and one that read nothing writes the holding area and the folder in it, as before" {
    two_clients
    every_form passed - "${HOLDING}/own"
    every_form passed - "${HOLDING}/to-a"
}

@test "marked writes: a session that read client a does not write the area that only holds a folder of a's" {
    two_clients
    every_form denied "${CLIENT_A}/memo.md" "${HOLDING}/own"
    every_form passed "${CLIENT_A}/memo.md" "${HOLDING}/to-a"
}

@test "marked writes: a root of client a's outside every boundary leaves the company's folders writable" {
    two_clients
    mkdir -p "${H}/projects/a-side"
    printf 'old\n' > "${H}/projects/a-side/existing.txt"
    printf 'a ~/projects/a-side\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    every_form passed "${CLIENT_A}/memo.md" "${H}/org/received"
    every_form passed "${BOTH}" "${H}/org/received"
}

@test "marked writes: a _carries line naming both clients lets their session write that area's folder" {
    two_clients
    printf '_carries h a b\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    every_form passed "${BOTH}" "${HOLDING}/own"
    every_form denied "${BOTH}" "${CLIENT_A}/plain"
}

@test "marked writes: ... and one naming only one of the two does not" {
    two_clients
    printf '_carries h a\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    every_form denied "${BOTH}" "${HOLDING}/own"
    every_form passed "${CLIENT_A}/memo.md" "${HOLDING}/own"
}

# copies_lines — a `handout` folder of each client, and one of the holding area, takes copies lines.
copies_lines() {
    printf 'file:~/org/clients/*/handout/* @here copies\nfile:~/org/h/handout/* @here copies\n' \
        > "${GUARD_CONFIG_DIR}/destinations.txt"
}

@test "marked writes: a copies line lets the session of two clients write the folder it names" {
    two_clients
    copies_lines
    every_form passed "${BOTH}" "${CLIENT_A}/handout"
    mark into "${CLIENT_A}/memo.md"; mark into "${CLIENT_B}/memo.md"
    call into Bash "$(jq -n --arg c "cp ${OUTSIDE}/existing.txt ${CLIENT_A}/handout/" '{command: $c}')"
    passed
}

@test "marked writes: ... and not the folder beside it" {
    two_clients
    copies_lines
    every_form denied "${BOTH}" "${CLIENT_A}/plain"
    every_form denied "${BOTH}" "${HOLDING}/own"
}

@test "marked writes: ... and opens no folder that was closed to the session before" {
    two_clients
    copies_lines
    every_form denied "${CLIENT_B}/memo.md" "${CLIENT_A}/handout"
}

# --- areas that hold each other, and an area with a root inside its own ----------------------------

# company_inside_a — a folder of the company's own lies inside client a, so each of the two holds a root
# of the other.
company_inside_a() {
    two_clients
    mkdir -p "${CLIENT_A}/from-tabs"
    printf 'company ~/org/clients/a/from-tabs\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
}

@test "marked writes: a company folder inside client a does not open either client to a session that read both" {
    company_inside_a
    every_form denied "${ALL}" "${CLIENT_A}/plain"
    every_form denied "${ALL}" "${CLIENT_B}/plain"
}

@test "marked writes: ... which still writes the company's folder" {
    company_inside_a
    every_form passed "${ALL}" "${H}/org/received"
}

@test "marked writes: ... and a session that read client a alone writes as before" {
    company_inside_a
    every_form passed "${CLIENT_A}/memo.md" "${CLIENT_A}/plain"
    every_form passed "${CLIENT_A}/memo.md" "${H}/org/received"
    every_form denied "${CLIENT_A}/memo.md" "${CLIENT_B}/plain"
}

@test "marked writes: ... and one that read the company and client a writes as before" {
    company_inside_a
    local read="${H}/org/received/memo.md:${CLIENT_A}/memo.md"
    every_form passed "${read}" "${CLIENT_A}/plain"
    every_form passed "${read}" "${H}/org/received"
    every_form denied "${read}" "${CLIENT_B}/plain"
}

@test "marked writes: a root of client a's inside another of its own does not open client b to a session that read both" {
    two_clients
    printf 'a ~/org/clients/a/plain\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    every_form denied "${BOTH}" "${CLIENT_B}/plain"
    every_form denied "${BOTH}" "${CLIENT_A}/plain"
}
