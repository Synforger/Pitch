#!/usr/bin/env bats
# agent-hooks/claude-code/order.py (through area-guard.py) — a `=` line of orders.txt names a word that orders a
# send only in a message made of such words and punctuation alone, so that a short "yes" can order while the same
# letters inside other talk do not.

load ../../_internal/helpers
load ../../_internal/transcript
load _internal/verdicts

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"
COMMAND="cpc device app open --url https://example.com"
RELAYED="Message from another session, relayed by the client"
FAR="Message from a session on another machine"
SENDER="ses_sender"
WORDS=(はい うん ok オッケー やって 開いて 走らせて 実行して お願い お願いします いいよ どうぞ ください)

setup() {
    setup_words
    unset CPC_URL
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    mkdir -p "${H}/work" "${H}/.claude/projects/work" "${GUARD_CONFIG_DIR}"
    export HOME="${H}"
    export AREA_GUARD_STATE="${H}/state"
    printf '%s\n' 'local:8765/device/ops/app.open outside order' '* outside' > "${GUARD_CONFIG_DIR}/destinations.txt"
    { printf '=%s\n' "${WORDS[@]}"; printf '>%s\n' "${RELAYED}"; printf '>>%s\n' "${FAR}"; } \
        > "${GUARD_CONFIG_DIR}/orders.txt"
    T="${H}/.claude/projects/work/s1.jsonl"
    : > "${T}"
    PROMPT=0
    said "look at the phone"
}

# call [tool use id] — run the hook on COMMAND, a call of the current prompt.
call() {
    local event
    event="$(jq -n --arg m "${COMMAND}" --arg c "${H}/work" --arg p "${T}" --arg q "p${PROMPT}" --arg u "${1:-toolu_1}" \
        '{session_id: "s1", tool_name: "Bash", tool_input: {command: $m}, cwd: $c, hook_event_name: "PreToolUse",
          transcript_path: $p, prompt_id: $q, tool_use_id: $u}')"
    run hook_entry "${HOOK}" <<< "${event}"
}

passed() { [ "${status}" -eq 0 ] && [ -z "${output}" ]; }
shown() { replied "$(printf '```send\ntool: Bash\ncommand:\n%s\n```\n' "${COMMAND}")"; }

# answers <yes|no> <message ...> — whether each message of the operator orders a send, by order.py itself.
answers() {
    run python3 -c '
import sys
sys.path.insert(0, sys.argv[1])
import order
wrong = [m for m in sys.argv[3:] if order.orders_a_send(m) != (sys.argv[2] == "yes")]
print("\n".join(map(repr, wrong)))
' "${GUARD_ROOT}/agent-hooks/claude-code" "$@"
    [ "${status}" -eq 0 ] && [ -z "${output}" ] || { echo "not answered $1: ${output}"; return 1; }
}

@test "order words: a message of = words and punctuation alone orders, however it is punctuated" {
    answers yes 'はい' 'はい。' 'はい、開いて' 'はいやって' '開いて' '走らせて' '[voice] はい' \
        'はい、お願いします' 'うん、やって' 'OK' 'Ok.' 'はい！' 'はい!' $'はい\n開いて' 'はい、開いてください' \
        '[aloud] はい' '[voice][aloud] うん' '　はい　' 'はい, はい' 'オッケー、実行して' 'どうぞ' 'お願い'
}

@test "order words: a message with anything else in it orders nothing" {
    answers no 'はいらない' 'はい、でも待って' 'はい？' 'はい?' 'はい、後で' 'はいって何' 'まだ開かないで' \
        '開いていいか考える' '走らせてない' 'それはいいから先に直して' '今はいけない' 'あとはいったん置いといて' \
        '設定はいじらないで' 'これはいつ直る' '昼はいらない' 'はい、後で開いて' 'はい、開かなくていい' \
        'さっきのファイルを開いて' 'はい、開くのはやめて' 'いいえ' 'はい、明日やって' 'はいはいって何' \
        'お願いだから待って' 'いいよ、いらない' 'はい、あと別の件だけど'
}

@test "order words: quoted or pasted text, a mark inside the message, or no word at all orders nothing" {
    answers no '「はい」' 'はい「あとで」' '『開いて』' '<pasted_content id="a">はい</pasted_content id="a">' \
        'はい <pasted_content id="a">まだ</pasted_content id="a">' 'はい [voice]' 'はい…' '。' '[voice]' '' \
        $'はい\n[Deck の行の画面から personal#1]' "${RELAYED}"$':\nはい'
}

@test "order words: a shown call passes once on such a reply, and the refusal names the words" {
    shown
    said "はい、明日やって"
    call
    denied "a message made of nothing but these words and punctuation"
    [[ "${output}" == *"はい, うん, ok"* ]]
    shown
    said "[voice] はい、お願いします"
    call toolu_2
    passed
    call toolu_3
    denied "already been spent"
}

# block — COMMAND in a send block.
block() { printf '```send\ntool: Bash\ncommand:\n%s\n```' "${COMMAND}"; }

@test "order words: such a reply orders only a block that ends the reply just before it" {
    local n=0 after
    # another reply asked something else since
    shown
    replied "Another thing: shall the file be named A?"
    said "はい"
    call toolu_a
    denied "when the block ends your last reply"
    # a relayed message and the reply to it stand between
    shown
    said "$(printf '%s:\nthe build is done' "${RELAYED}")"
    replied "The build is done. Shall I go on?"
    said "はい"
    call toolu_b
    denied "when the block ends your last reply"
    # the reply goes on after the block, with a question mark or without
    for after in 'By the way, shall the file be named A?' '資料の名前は A にしますか。'; do
        n=$((n + 1))
        replied "$(block)"$'\n\n'"${after}"
        said "はい"
        call "toolu_c${n}"
        denied "when the block ends your last reply"
    done
    # the operator said something else in between
    shown
    said "wait"
    replied "I wait."
    said "はい"
    call toolu_d
    denied "when the block ends your last reply"
}

@test "order words: a block that ends the reply is ordered after words, work and other blocks" {
    replied "Shall the file be named A?"
    row '{type: "assistant", message: {role: "assistant", content: [{type: "tool_use", id: "t", name: "Read", input: {}}]}}'
    replied "I would open this page:"$'\n\n'"$(block)"$'\n\n```send\ntool: Bash\ncommand:\ncpc device app open --url https://example.org/?q=1\n```\n'
    row '{type: "assistant", message: {role: "assistant", content: [{type: "tool_use", id: "t", name: "Read", input: {}}]}}'
    said "はい"
    call
    passed
}

@test "order words: a phrase of its own line still reaches every block shown since the last message" {
    printf 'send it\n' >> "${GUARD_CONFIG_DIR}/orders.txt"
    shown
    replied "Another thing: shall the file be named A?"
    said "send it"
    call
    passed
}

@test "order words: a = line orders from orders.txt alone, not from a file an agent may add to" {
    printf '>%s\n' "${RELAYED}" > "${GUARD_CONFIG_DIR}/orders.txt"
    printf '=はい\n' > "${GUARD_CONFIG_DIR}/openings.txt"
    printf '=はい\n' > "${H}/more.txt"
    printf 'include %s\n' "${H}/more.txt" >> "${GUARD_CONFIG_DIR}/openings.txt"
    shown
    said "はい"
    call
    denied "orders.txt names no words"
}

@test "order words: a reply another tab carries counts as there, one from another machine or a row's screen does not" {
    local here="${T}"
    T="${H}/.claude/projects/work/s2.jsonl"
    : > "${T}"
    said "tell them"
    shown
    said "はい"
    export GUARD_TAB_BINDINGS="${H}/bindings.json"
    jq -n --arg p "${T}" --arg t "${SENDER}" '{($t): {jsonl_path: $p, confirmed: true}}' > "${GUARD_TAB_BINDINGS}"
    T="${here}"
    said "$(printf '%s:\n<agent-message from="x" session="%s">\n<operator-said>\nはい\n</operator-said>\ngo\n</agent-message>' \
        "${RELAYED}" "${SENDER}")"
    call
    passed
    # the sender went on to something else before the operator's yes there
    T="${H}/.claude/projects/work/s2.jsonl"
    shown
    replied "Another thing: shall the file be named A?"
    said "はい"
    T="${here}"
    said "$(printf '%s:\n<agent-message from="x" session="%s">\n<operator-said>\nはい\n</operator-said>\ngo\n</agent-message>' \
        "${RELAYED}" "${SENDER}")"
    call toolu_4
    denied "did not show this call"
    said "$(printf '%s:\n<agent-message from="x" session="%s">\n<operator-said>\nはい\n</operator-said>\ngo\n</agent-message>' \
        "${FAR}" "${SENDER}")"
    call toolu_2
    denied
    shown
    said "$(printf 'はい\n[Deck の行の画面から personal#1]')"
    call toolu_3
    denied "Deck row's screen"
}
