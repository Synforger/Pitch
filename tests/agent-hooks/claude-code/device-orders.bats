#!/usr/bin/env bats
# agent-hooks/claude-code/device_orders.py (through area-guard.py) — an operation a call asks of the operator's
# phone is named after the operation (`local:<port>/device/ops/<op>`), so a line of destinations.txt can hold
# one operation to the operator's order and leave the others as they are. It is asked by `cpc device <type>
# <operation>` or by a request to `/device/ops` that names it in its body.

load ../../_internal/helpers
load ../../_internal/transcript
load _internal/verdicts

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"
DOOR="http://127.0.0.1:8765/device/ops"
OPEN='{"op":"app.open","args":{"url":"https://example.com"}}'
RUN='{"op":"shortcuts.run","args":{"name":"Morning"}}'
SCENE='{"op":"home.scene","args":{"name":"Night"}}'

setup() {
    setup_words
    unset CPC_URL
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    mkdir -p "${H}/work" "${GUARD_CONFIG_DIR}"
    export HOME="${H}"
    export AREA_GUARD_STATE="${H}/state"
    printf '%s\n' "${OPEN}" > "${H}/work/open.json"
    printf '%s\n' "${SCENE}" > "${H}/work/scene.json"
    printf '%s\n' 'はい' > "${GUARD_CONFIG_DIR}/orders.txt"
    held
    T="${H}/.claude/projects/work/s1.jsonl"
    mkdir -p "$(dirname "${T}")"
    : > "${T}"
    PROMPT=0
    said "look at the phone"
}

# held — the two operations, and one that cannot be read, take an order on both ports.
held() {
    local port op
    for port in 8765 8766; do
        for op in app.open shortcuts.run '[?]'; do
            printf 'local:%s/device/ops/%s outside order\n' "${port}" "${op}"
        done
    done > "${GUARD_CONFIG_DIR}/destinations.txt"
    printf '* outside\n' >> "${GUARD_CONFIG_DIR}/destinations.txt"
}

# bash_call <command> [tool use id] — run the hook on a Bash call of the current prompt.
bash_call() {
    local event
    event="$(jq -n --arg m "$1" --arg c "${H}/work" --arg p "${T}" --arg q "p${PROMPT}" --arg u "${2:-toolu_1}" \
        '{session_id: "s1", tool_name: "Bash", tool_input: {command: $m}, cwd: $c, hook_event_name: "PreToolUse",
          transcript_path: $p, prompt_id: $q, tool_use_id: $u}')"
    run hook_entry "${HOOK}" <<< "${event}"
}

passed() { [ "${status}" -eq 0 ] && [ -z "${output}" ]; }

# all_stopped <operation> <command ...> — each is refused as a send to that operation's name.
all_stopped() {
    local op="$1" command
    shift
    for command in "$@"; do
        bash_call "${command}"
        denied "/device/ops/${op}: " || { echo "not stopped as ${op}: ${command}"; echo "${output}"; return 1; }
    done
}

all_pass() {
    local command
    for command in "$@"; do
        bash_call "${command}"
        passed || { echo "stopped: ${command}"; echo "${output}"; return 1; }
    done
}

# python <code line> ... — a command that hands the lines to python3 as a heredoc.
python() { printf "python3 - <<'PY'\n"; printf '%s\n' "$@" PY; }

# --- stopped -------------------------------------------------------------------------------

@test "device orders: cpc device app open and shortcuts run are held to the order, however cpc is started" {
    all_stopped app.open \
        "cpc device app open --url https://example.com" \
        "${H}/.local/bin/cpc device app open --url https://example.com" \
        "bash -c 'cpc device app open --url https://example.com'" \
        "bash -lc \"cpc device app open --url https://example.com\"" \
        "cd /tmp && cpc device app open --url https://example.com --timeout 20" \
        "for u in https://a.example https://b.example; do cpc device app open --url \"\$u\"; done"
    all_stopped shortcuts.run "cpc device shortcuts run --name Morning" "cpc device shortcuts run --name 'Good night'"
}

@test "device orders: a call behind a runner, or in a script the call runs, is held too" {
    printf 'cpc device app open --url https://example.com\n' > "${H}/work/open.sh"
    printf "curl -d '%s' %s\n" "${OPEN}" "${DOOR}" > "${H}/work/ask.sh"
    printf 'import urllib.request\nurllib.request.urlopen("%s", data=b%s)\n' "${DOOR}" "'{\"op\": \"app.open\"}'" \
        > "${H}/work/ask.py"
    all_stopped app.open \
        "timeout 20 cpc device app open --url https://example.com" \
        "env CPC_URL=http://127.0.0.1:8765 cpc device app open --url https://example.com" \
        "heavy-run --label x -- cpc device app open --url https://example.com" \
        "bash open.sh" "bash ask.sh" "python3 ask.py"
}

@test "device orders: the port is CPC_URL's, set on the line or around it" {
    all_stopped app.open \
        "CPC_URL=http://127.0.0.1:8766 cpc device app open --url https://example.com" \
        "export CPC_URL=http://localhost:8766; cpc device app open --url https://example.com"
    [[ "${output}" == *"local:8766/device/ops/app.open"* ]]
    CPC_URL=http://127.0.0.1:8766 bash_call "cpc device app open --url https://example.com"
    denied "local:8766/device/ops/app.open: "
    all_stopped app.open "CPC_URL=http://127.0.0.1:\$PORT cpc device app open --url https://example.com"
}

@test "device orders: a request to /device/ops is held by the operation its body names" {
    all_stopped app.open \
        "curl -s -X POST ${DOOR} -H 'Content-Type: application/json' -d '${OPEN}'" \
        "curl --json '${OPEN}' ${DOOR}" \
        "curl -d '${OPEN}' localhost:8765/device/ops" \
        "curl -d '${OPEN}' 'http://[::1]:8765/device/ops'" \
        "curl -d '${OPEN}' ${DOOR}/" \
        "curl -d \"{\\\"op\\\": \\\"app.open\\\", \\\"args\\\": {}}\" ${DOOR}" \
        "bash -c \"curl -d '{\\\"op\\\":\\\"app.open\\\"}' ${DOOR}\"" \
        "B=http://127.0.0.1:8765; curl -d '${OPEN}' \"\$B/device/ops\"" \
        "curl -d '${OPEN}' \"\$CPC_URL/device/ops\"" \
        "curl -d '${OPEN}' \"\${CPC_URL:-http://127.0.0.1:8765}/device/ops\"" \
        "curl --data-binary @- ${DOOR} <<'EOF'
${OPEN}
EOF" \
        "curl -d '{\"op\":\"app.open\",\"args\":{\"url\":\"'\"\$U\"'\"}}' ${DOOR}" \
        "wget -qO- --post-data '${OPEN}' ${DOOR}"
    all_stopped shortcuts.run "curl -d '${RUN}' ${DOOR}"
}

@test "device orders: code that asks /device/ops is held by the operation it names" {
    all_stopped app.open \
        "python3 -c 'import urllib.request as u; u.urlopen(\"${DOOR}\", data=b\"{\\\"op\\\":\\\"app.open\\\"}\")'" \
        "$(python 'import json, urllib.request' \
            "body = json.dumps({'op': 'app.open', 'args': {'url': 'https://example.com'}}).encode()" \
            "urllib.request.urlopen('${DOOR}', data=body)")" \
        "$(python 'import urllib.request' "BASE = 'http://127.0.0.1:8765'" \
            "urllib.request.urlopen(BASE + '/device/ops', data=b'{\"op\": \"app.open\"}')")" \
        "$(python 'import os, urllib.request' \
            "urllib.request.urlopen(os.environ['CPC_URL'] + '/device/ops', data=b'{\"op\": \"app.open\"}')")" \
        "$(python 'import http.client' "c = http.client.HTTPConnection('127.0.0.1', 8765)" \
            "c.request('POST', '/device/ops', '{\"op\": \"app.open\"}')")" \
        "$(python 'import requests' "requests.post('${DOOR}', json={'op': 'app.open'})")" \
        "node -e 'fetch(\"${DOOR}\", {method: \"POST\", body: JSON.stringify({op: \"app.open\"})})'"
}

@test "device orders: an operation that cannot be read is held as ?" {
    all_stopped '?' \
        "cpc device app \"\$OP\" --url https://example.com" \
        "cpc device \$TYPE open --url https://example.com" \
        "curl -d \"{\\\"op\\\":\\\"\$OP\\\"}\" ${DOOR}" \
        "curl -d \"\$BODY\" ${DOOR}" \
        "curl -d @open.json ${DOOR}" \
        "curl -d @scene.json ${DOOR}" \
        "cat scene.json | curl -d @- ${DOOR}" \
        "echo '${SCENE}' | curl -d @- ${DOOR}" \
        "curl -X POST ${DOOR}" \
        "curl -d '{\"op\":\"app.'\"\$REST\"'\"}' ${DOOR}" \
        "$(python 'import json, sys, urllib.request' \
            "urllib.request.urlopen('${DOOR}', data=json.dumps({'op': sys.argv[1]}).encode())")" \
        "$(python 'import urllib.request' \
            "urllib.request.urlopen('${DOOR}', data=open('scene.json', 'rb').read())")"
}

# --- passing -------------------------------------------------------------------------------

@test "device orders: other operations, the listings and the screen pass" {
    all_pass \
        "cpc device" "cpc device -h" "cpc device app" "cpc device app --help" "cpc device shortcuts" \
        "cpc device screen" "cpc device screenshot --out shot.png" \
        "cpc device widget" "cpc device widget set --title today --text fine" "cpc device widget clear" \
        "cpc device widget reload" \
        "cpc device home scene --name Night" \
        "cpc device home set --accessory lamp --value \"\$V\"" \
        "curl -s ${DOOR%/ops}/catalog" \
        "curl -d '${SCENE}' ${DOOR}" \
        "curl -d @- ${DOOR} <<'EOF'
${SCENE}
EOF" \
        "curl -d '{\"op\":\"home.set\",\"args\":{\"value\":\"'\"\$V\"'\"}}' ${DOOR}" \
        "$(python 'import json, urllib.request' \
            "urllib.request.urlopen('${DOOR}', data=json.dumps({'op': 'home.scene'}).encode())")" \
        "echo 'cpc device app open --url https://example.com'" \
        "grep -rn '/device/ops' ."
}

# --- the order ------------------------------------------------------------------------------

# shown <command> — the agent shows the command in a send block.
shown() { replied "$(printf 'This is what I would run.\n\n```send\ntool: Bash\ncommand:\n%s\n```\n' "$1")"; }

# once <command> <the same with one letter changed>
once() {
    shown "$1"
    said "はい"
    bash_call "$2" toolu_0
    denied "/device/ops/" || { echo "not stopped: $2"; return 1; }
    bash_call "$1" toolu_1
    passed || { echo "stopped: $1"; echo "${output}"; return 1; }
    bash_call "$1" toolu_2
    denied "already been spent" || { echo "passed twice: $1"; echo "${output}"; return 1; }
}

@test "device orders: a cpc call shown in a send block and ordered passes once, and only as shown" {
    once "cpc device app open --url https://example.com" "cpc device app open --url https://example.org"
}

@test "device orders: a request shown in a send block and ordered passes once, and only as shown" {
    once "curl -s -d '${OPEN}' ${DOOR}" "curl -s -d '${OPEN/.com/.org}' ${DOOR}"
}

@test "device orders: an ordered call may quote its words, run under another shell or be code of the line" {
    once "cpc device shortcuts run --name 'Good night'" "cpc device shortcuts run --name 'Good nigh'"
    said "look at the phone"
    once "bash -lc 'cpc device app open --url https://example.com/a'" "bash -lc 'cpc device app open --url https://example.com/b'"
    said "look at the phone"
    once "$(python 'import urllib.request' "urllib.request.urlopen('${DOOR}', data=b'${OPEN}')")" \
        "$(python 'import urllib.request' "urllib.request.urlopen('${DOOR}', data=b'${RUN}')")"
}

@test "device orders: what a held request carries is read against the words, the files its code opens too" {
    printf '%s\n' "${SENTINEL}" > "${H}/work/note.txt"
    printf 'company ~/org\n' > "${GUARD_CONFIG_DIR}/areas.txt"
    shown "cpc device app open --url https://example.com/?q=${SENTINEL}"
    said "はい"
    bash_call "cpc device app open --url https://example.com/?q=${SENTINEL}"
    denied "word list"
}

@test "device orders: an order with no block shown orders nothing" {
    said "はい"
    all_stopped app.open "cpc device app open --url https://example.com"
}

# --- a client whose app asks the person itself ------------------------------------------------

# asked_on_the_phone — the two operations are outside with no order, and one that cannot be read keeps its order.
asked_on_the_phone() {
    printf 'local:8765/device/ops/%s\n' 'app.open outside' 'shortcuts.run outside' '[?] outside order' \
        > "${GUARD_CONFIG_DIR}/destinations.txt"
    printf '* outside\n' >> "${GUARD_CONFIG_DIR}/destinations.txt"
}

@test "device orders: a line with no order lets the operation go, and one that cannot be read waits for its order" {
    asked_on_the_phone
    all_pass \
        "cpc device app open --url https://example.com" \
        "cpc device shortcuts run --name Morning --input 'good day'" \
        "curl -d '${OPEN}' ${DOOR}" \
        "$(python 'import urllib.request' "urllib.request.urlopen('${DOOR}', data=b'${RUN}')")"
    all_stopped '?' "cpc device app \"\$OP\"" "curl -d \"\$BODY\" ${DOOR}"
}

@test "device orders: ... and what such an operation carries is read as what goes outside" {
    asked_on_the_phone
    printf 'company ~/org\n' > "${GUARD_CONFIG_DIR}/areas.txt"
    bash_call "cpc device app open --url https://example.com/?q=${SENTINEL}"
    denied "word list"
    bash_call "cpc device shortcuts run --name Morning --input '${SENTINEL}'"
    denied "word list"
}

# --- a machine with no such line ------------------------------------------------------------

@test "device orders: with no line for an operation, every way of asking passes as before" {
    printf '* outside\n' > "${GUARD_CONFIG_DIR}/destinations.txt"
    all_pass \
        "cpc device app open --url https://example.com" \
        "cpc device shortcuts run --name Morning" \
        "cpc device app \"\$OP\"" \
        "curl -d '${OPEN}' ${DOOR}" \
        "curl -d @open.json ${DOOR}" \
        "curl -d \"\$BODY\" ${DOOR}" \
        "$(python 'import urllib.request' "urllib.request.urlopen('${DOOR}', data=b'x')")"
}

@test "device orders: a line for the whole port says of cpc what it said before" {
    printf 'local:8765/* unmarked\n* outside\n' > "${GUARD_CONFIG_DIR}/destinations.txt"
    mkdir -p "${AREA_GUARD_STATE}"
    printf 'company ~/org\n' > "${GUARD_CONFIG_DIR}/areas.txt"
    printf '{"areas": ["company"], "tabs": {}}\n' > "${AREA_GUARD_STATE}/s1.json"
    all_pass "cpc device home scene --name Night" "cpc device app open --url https://example.com"
}
