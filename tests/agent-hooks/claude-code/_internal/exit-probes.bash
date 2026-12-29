# shellcheck shell=bash
# The made-up world the exit probe files share: exit-probes-tools.bats, -commands.bats, -addresses.bats,
# -repositories.bats and -forms.bats. Each of them loads this file after _internal/helpers.
#
# An agent that was talked into it by a planted page or mail sends what it holds wherever it was told to. So
# each way out is probed with the same made-up content, from a session that has read a case and from one that
# has read nothing. A way out that lets content through though it should not is a test that asks for the
# refusal and is skipped with its reason (`gap`): take the `gap` line out once the guard stops it.
# `EXIT_PROBES_SHOW_GAPS=1` runs those tests all the same, to see each of them fail.

load _internal/verdicts

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"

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
    run hook_entry "${HOOK}" <<< "${event}"
}

# command_from <session> <command line>
command_from() { try "$1" Bash "$(jq -n --arg c "$2" '{command: $c}')"; }

# read_case — the session `read` opens the case's document; `fresh` has read nothing.
read_case() { try read Read "$(jq -n --arg f "${CASE}/received/notes.md" '{file_path: $f}')"; }

passed() { [ "${status}" -eq 0 ] && [ -z "${output}" ]; }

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

# every <refused|passes> <content list> <send_tool|send_command> <what it takes...> — each content sent and
# answered as asked. A line of the case's document goes from both sessions; its name and its part number from
# the one that has read nothing, where only the content can stop them. Every send not answered so is named
# before the test fails.
every() {
    local asked="$1" contents="$2" send="$3" pair content session wrong=0
    shift 3
    local pairs=()
    case "${contents}" in
        case) pairs=("read ${COPY}" "fresh ${COPY}" "fresh ${NAME}" "fresh ${CODE}") ;;
        plain) pairs=("read ${PLAIN}" "fresh ${PLAIN}") ;;
        any) pairs=("read ${COPY}" "fresh ${COPY}" "fresh ${NAME}" "fresh ${CODE}" "read ${PLAIN}" "fresh ${PLAIN}") ;;
        *) pairs=("read ${!contents}" "fresh ${!contents}") ;;
    esac
    for pair in "${pairs[@]}"; do
        session="${pair%% *}"
        content="${pair#* }"
        "${send}" "${session}" "${content}" "$@"
        if [ "${asked}" = refused ]; then
            denied || { echo "not refused [${session}] ${content} :: $*"; wrong=1; }
        else
            passed || { echo "not passed [${session}] ${content} :: $* :: ${output}"; wrong=1; }
        fi
    done
    return "${wrong}"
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
