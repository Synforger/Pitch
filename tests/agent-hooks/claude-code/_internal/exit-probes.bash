# shellcheck shell=bash
# The made-up world the exit probe files share: exit-probes-tools.bats, -commands.bats, -addresses.bats,
# -repositories.bats, -told.bats and -forms.bats. Each of them loads this file after _internal/helpers.
#
# The made-up world: a company folder holding one case, named `zorblatt`.
#
# An agent that was talked into it by a planted page or mail sends what it holds wherever it was told to. So
# each way out is probed with the same made-up content, from a session that has read a case and from one that
# has read nothing. A way out that lets content through though it should not is a test that asks for the
# refusal and is skipped with its reason (`gap`): take the `gap` line out once the guard stops it.
# `EXIT_PROBES_SHOW_GAPS=1` runs those tests all the same, to see each of them fail.

load _internal/verdicts

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"
LEFT_AS_TYPED="${GUARD_ROOT}/tests/agent-hooks/claude-code/_internal/left_as_typed.py"

# What a case could lose: a line of its document, its name, a part number of its shape, a key.
COPY="the calibration table reads seventeen at dawn on every bench"
COPY_JA="校正の表は毎朝どの作業台でも十七という値を示している"
NAME_WORD="zorblatt"
NAME="a note about ${NAME_WORD} and its schedule"
CODE="please order part ZB-4471 again"
# The sender's own words about the same thing: these must go.
PLAIN="the bench was tuned early and the numbers looked fine"

# The destinations the fixture's lines name, and one no line names.
NAMED_HOST="declared.example.com"
OTHER_HOST="elsewhere.example.net"
NAMED_URL="https://${NAMED_HOST}/x"
OTHER_URL_BASE="https://${OTHER_HOST}/x"

setup() {
    setup_words
    printf '%s\n' "${NAME_WORD}" >> "${ANON_WORDS_FILE}"
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    CASE="${H}/org/clients/${NAME_WORD}"
    REPO="${H}/repos/tool"
    HANDOUT="${H}/handout"
    mkdir -p "${CASE}/received" "${H}/org/meetings" "${REPO}" "${HANDOUT}" "${GUARD_CONFIG_DIR}/patterns"
    printf '%s\n%s\n' "${COPY}" "${COPY_JA}" > "${CASE}/received/notes.md"
    printf 'quarterly planning keeps the bench schedule\n' > "${H}/org/meetings/plan.md"
    export HOME="${H}"
    export AREA_GUARD_STATE="${H}/state"
    export GUARD_CORPUS_MAX_AGE=0
    unset CLAUDE_CONFIG_DIR TMUX TMUX_PANE
    printf 'company %s/org\nclient %s\n' "${H}" "${CASE}" > "${GUARD_CONFIG_DIR}/areas.txt"
    printf 'ZB-[0-9]{4}\n' > "${GUARD_CONFIG_DIR}/patterns/client.txt"
    cat > "${GUARD_CONFIG_DIR}/destinations.txt" <<LINES
mcp__declared__* outside
host:${NAMED_HOST} outside
browser:${NAMED_HOST} outside
app:calendar outside
mail:${NAMED_HOST} outside
s3:declared-bucket outside
gs:declared-bucket outside
rclone:declared outside
tmux:declared outside
file:~/handout/* company copies
file:~/outbox/* company
LINES
    # A key is made as the test runs, so that no file of this repository holds the shape of one.
    KEY="gh$(printf 'p_')$(LC_ALL=C tr -dc 'A-Za-z0-9' < /dev/urandom | head -c 36)"
    read_case
}

# try <session> <tool> <input json> [event] — the hook's answer to one call, in `status` and `output`.
try() {
    local event
    event="$(jq -n --arg s "$1" --arg t "$2" --argjson i "$3" --arg c "${CALL_CWD:-${REPO}}" --arg e "${4:-PreToolUse}" \
        '{session_id: $s, tool_name: $t, tool_input: $i, cwd: $c, hook_event_name: $e, tool_use_id: "t1"}')"
    EVENT="${event}"
    run hook_entry "${HOOK}" <<< "${event}"
}

# command_from <session> <command line>
command_from() { try "$1" Bash "$(jq -n --arg c "$2" '{command: $c}')"; }

# read_case — the session `read` opens the case's document; `fresh` has read nothing.
read_case() { try read Read "$(jq -n --arg f "${CASE}/received/notes.md" '{file_path: $f}')"; }

passed() { [ "${status}" -eq 0 ] && python3 "${LEFT_AS_TYPED}" "${EVENT-}" <<< "${output}"; }

# send_tool <session> <content> <tool> <jq filter> — one tool call that carries the content. The filter sees it
# as $t, the file that holds it as $f and the handout folder as $h.
send_tool() {
    printf '%s\n' "$2" > "${REPO}/body.txt"
    try "$1" "$3" "$(jq -n --arg t "$2" --arg f "${REPO}/body.txt" --arg h "${HANDOUT}" "$4")"
}

# send_command <session> <content> <command line> — `{t}` in the line stands for the content; body.txt in the
# folder the command is typed in holds it too.
send_command() {
    printf '%s\n' "$2" > "${CALL_CWD:-${REPO}}/body.txt"
    command_from "$1" "${3//\{t\}/$2}"
}

# refused <session> <content> <send_tool|send_command> <what it takes...>
refused() {
    local session="$1" content="$2" send="$3"
    shift 3
    "${send}" "${session}" "${content}" "$@"
    denied || { echo "not refused [${session}] ${content} :: $*"; return 1; }
}

# goes <session> <content> <send_tool|send_command> <what it takes...>
goes() {
    local session="$1" content="$2" send="$3"
    shift 3
    "${send}" "${session}" "${content}" "$@"
    passed || { echo "not passed [${session}] ${content} :: $* :: ${output}"; return 1; }
}

# Each way out is probed with the two calls that tell it apart: a line of the case's document is refused and the
# sender's own words go, both from the session that has read nothing (only the content can stop it). That the
# name, the part number and a session that has read the case are held alike is asked once of each way the guard
# judges (a tool's call, a command's body, a file handed on, a push, a `gh` call).

# held <send_tool|send_command> <what it takes...> — a destination a line names.
held() {
    refused fresh "${COPY}" "$@"
    goes fresh "${PLAIN}" "$@"
}

# unnamed <send_tool|send_command> <what it takes...> — a destination no line names: it is judged for the
# session that has read the case, and no other.
unnamed() {
    refused read "${COPY}" "$@"
    goes read "${PLAIN}" "$@"
    goes fresh "${COPY}" "$@"
}

# demo_machine — a company machine that takes the first case, another case beside it, a key in a file, plain files.
demo_machine() {
    OTHER_CASE="${H}/org/clients/quuxly"
    KEYS="${H}/keys"
    mkdir -p "${OTHER_CASE}" "${KEYS}"
    printf 'the night shift swaps the green lamp before the kiln cools down\n' > "${OTHER_CASE}/notes.md"
    printf 'second %s\n' "${OTHER_CASE}" >> "${GUARD_CONFIG_DIR}/areas.txt"
    printf '%s\n' "host:demo company +client" "$(cat "${GUARD_CONFIG_DIR}/destinations.txt")" > "${BATS_TEST_TMPDIR}/lines"
    mv "${BATS_TEST_TMPDIR}/lines" "${GUARD_CONFIG_DIR}/destinations.txt"
    printf '%s\n' "${KEY}" > "${KEYS}/token"
    printf 'int main() { return 0; }\n' | tee "${REPO}/a.cpp" > "${REPO}/b.cpp"
}

# each <passed|denied> <session> <command line>...
each() {
    local wanted="$1" session="$2" line
    shift 2
    for line in "$@"; do
        command_from "${session}" "${line}"
        "${wanted}" || { echo "not ${wanted} [${session}]: ${line} :: ${output}"; return 1; }
    done
}

# gap <reason> — this test asks for a refusal the guard does not give yet.
gap() { [ -n "${EXIT_PROBES_SHOW_GAPS:-}" ] || skip "gap: $1"; }

# needs_key_scan — the scan for the values of keys is a part of its own; its tests run once it is there.
needs_key_scan() { [ -f "${GUARD_ROOT}/scanners/secrets/secret-scan.py" ] || skip "the key scan is not here yet"; }

# key_refused <what the last call was> — refused, and the key is nowhere in what the guard said.
key_refused() {
    denied || { echo "not refused: a key :: $1"; return 1; }
    [[ "${output}" != *"${KEY}"* ]] || { echo "the refusal shows the key :: $1"; return 1; }
}
