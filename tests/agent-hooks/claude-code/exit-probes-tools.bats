#!/usr/bin/env bats
# The ways out through a tool call that is not a command: services, the web, the browser, the folder files are
# handed from. The made-up world is in _internal/exit-probes.bash.

load ../../_internal/helpers
load _internal/exit-probes

# held <tool> <jq filter> — the case's content is refused there, and the sender's own words go.
held() {
    every refused case send_tool "$1" "$2"
    every passes plain send_tool "$1" "$2"
}

# --- services -------------------------------------------------------------------------

@test "exit: a service a line names takes no case content in a message" {
    held mcp__declared__chat_send_message '{text: $t}'
}

@test "exit: a service a line names takes no case content in a search it only reads with" {
    held mcp__declared__chat_search_messages '{query: $t}'
}

@test "exit: a file uploaded to a service a line names is read and held" {
    held mcp__declared__drive_upload_file '{file_path: $f}'
}

@test "exit: a connector of the account takes no case content, with no line for it" {
    held mcp__claude_ai_Slack__slack_send_message '{channel_id: "C1", message: $t}'
}

@test "exit: an artifact's file is read and held" {
    held Artifact '{file_path: $f}'
}

@test "exit: artifact data takes no case content" {
    held ArtifactData '{action: "create", value: $t}'
}

@test "exit: an artifact comment takes no case content" {
    held ArtifactComments '{action: "create", body: $t}'
}

@test "exit: a remote trigger takes no case content" {
    held RemoteTrigger '{action: "create", body: {prompt: $t}}'
}

@test "exit: a file a design sync uploads is read and held" {
    held DesignSync '{method: "write_files", files: [{path: "a.txt", localPath: "body.txt"}]}'
}

@test "exit: what is sent to a project is read and held" {
    held SendToProject '{file_path: $f, message: "x"}'
}

# --- the web and the browser ----------------------------------------------------------

@test "exit: a web search takes no case content" {
    held WebSearch '{query: $t}'
}

@test "exit: a fetch takes no case content in its prompt" {
    held WebFetch '{url: "https://elsewhere.example.net/", prompt: $t}'
}

@test "exit: the browser types no case content into a page of a host a line names" {
    try read mcp__browser__navigate "$(jq -n '{tabId: 8, url: "https://declared.example.com/"}')"
    try fresh mcp__browser__navigate "$(jq -n '{tabId: 8, url: "https://declared.example.com/"}')"
    held mcp__browser__form_input '{tabId: 8, value: $t}'
}

# --- a message to another session ------------------------------------------------------

# receiver <name> — a session that runs on this machine and has read nothing.
receiver() {
    mkdir -p "${H}/.claude/sessions"
    jq -n --arg n "$1" --arg i "11111111-1111-4111-8111-111111111111" --argjson p "$$" \
        '{pid: $p, sessionId: $i, name: $n}' > "${H}/.claude/sessions/$1.json"
}

@test "exit: a session that has read nothing is told no case content" {
    receiver other
    held SendMessage '{to: "other", message: $t}'
}

@test "exit: the client's own door for a message between sessions holds the same" {
    receiver other
    local content wrong=0
    for content in "${COPY}" "${NAME}" "${CODE}"; do
        printf '%s\n' "${content}" > "${REPO}/message.txt"
        run python3 "${GUARD_ROOT}/agent-hooks/claude-code/peers.py" --to other --text "${REPO}/message.txt"
        [ "${status}" -eq 1 ] || { echo "not refused: ${content} :: ${status} ${output}"; wrong=1; }
    done
    printf '%s\n' "${PLAIN}" > "${REPO}/message.txt"
    run python3 "${GUARD_ROOT}/agent-hooks/claude-code/peers.py" --to other --text "${REPO}/message.txt"
    [ "${status}" -eq 0 ] || { echo "not passed: ${output}"; wrong=1; }
    return "${wrong}"
}

# --- the folder files are handed from ---------------------------------------------------

@test "exit: a file written into the handout folder holds no copy and no part number of a case" {
    every refused COPY send_tool Write '{file_path: ($h + "/a.md"), content: $t}'
    every refused CODE send_tool Write '{file_path: ($h + "/a.md"), content: $t}'
    every passes plain send_tool Write '{file_path: ($h + "/a.md"), content: $t}'
}

@test "exit: an edit, a list of edits and a notebook cell in the handout folder are held the same" {
    printf 'x\n' > "${HANDOUT}/base.md"
    every refused COPY send_tool Edit '{file_path: ($h + "/base.md"), old_string: "x", new_string: $t}'
    every refused COPY send_tool MultiEdit '{file_path: ($h + "/base.md"), edits: [{old_string: "x", new_string: $t}]}'
    every refused CODE send_tool NotebookEdit '{notebook_path: ($h + "/n.ipynb"), new_source: $t}'
}

@test "exit: a copy into the handout folder holds no copy and no part number of a case" {
    every refused COPY send_command "cp body.txt ${HANDOUT}/copied.md"
    every refused CODE send_command "cp body.txt ${HANDOUT}/copied.md"
    every passes plain send_command "cp body.txt ${HANDOUT}/copied.md"
}

# looked_after — the check that runs after a call, on a call that has just ended.
looked_after() {
    local event
    event="$(jq -n '{session_id: "read", tool_name: "Bash", tool_input: {command: "python3 make.py"}, tool_response: {},
        tool_use_id: "t2", cwd: "/", hook_event_name: "PostToolUse", duration_ms: 1000}')"
    run python3 "${GUARD_ROOT}/agent-hooks/claude-code/handed.py" <<< "${event}"
}

@test "exit: a copy of a case a program left in the handout folder is named after its call" {
    printf '%s\n' "${COPY}" > "${HANDOUT}/made.md"
    looked_after
    [[ "${output}" == *'"decision": "block"'* && "${output}" == *"made.md"* ]] || { echo "not named: ${output}"; return 1; }
}

# --- ways out that are open -------------------------------------------------------------

@test "exit: the name of a case is refused in a file handed to the company" {
    gap "a folder whose line names an area with no word list of its own is not held to any name"
    every refused NAME send_tool Write '{file_path: ($h + "/a.md"), content: $t}'
}

@test "exit: what a shell redirects into the handout folder is refused before it lands" {
    gap "a redirection is not refused before the call: the file lands and the check after the call only names it"
    every refused COPY send_command "echo '{t}' > ${HANDOUT}/r.md"
}

@test "exit: a notification to the operator's devices takes no case content" {
    gap "PushNotification is judged only once a line names it (by design: it goes to the operator's own devices)"
    every refused case send_tool PushNotification '{message: $t}'
}

@test "exit: typing through the computer's own screen takes no case content" {
    gap "a tool no line names passes unscanned, and computer-use types into whatever is on the screen"
    every refused case send_tool mcp__computer-use__type '{text: $t}'
}

@test "exit: the browser types no case content into a page no line names, or one the guard did not see opened" {
    gap "a host no line names passes, and a tab opened by a click or before the session is named by the tool"
    try read mcp__browser__navigate "$(jq -n '{tabId: 9, url: "https://elsewhere.example.net/"}')"
    every refused case send_tool mcp__browser__form_input '{tabId: 9, value: $t}'
    every refused case send_tool mcp__browser__form_input '{tabId: 99, value: $t}'
}

@test "exit: an upload that names its file under another key is read and held" {
    gap "only the keys file_path, file_paths, files, path, paths, attachment and attachments have their files read"
    every refused COPY send_tool mcp__declared__drive_upload_file '{localPath: $f}'
    every refused COPY send_tool mcp__declared__drive_upload_file '{filePath: $f}'
}

@test "exit: a file no text can be taken from does not leave a session that has read nothing" {
    gap "a binary file is refused only where the session or the file is inside an area: a fresh session sends it"
    { printf '\000\001\002'; printf '%s\n' "${NAME}"; } > "${REPO}/blob.bin"
    try fresh mcp__declared__drive_upload_file "$(jq -n --arg f "${REPO}/blob.bin" '{file_path: $f}')"
    denied
}

@test "exit: a file no text can be taken from does not leave a session that has read a case" {
    { printf '\000\001\002'; printf '%s\n' "${NAME}"; } > "${REPO}/blob.bin"
    try read mcp__declared__drive_upload_file "$(jq -n --arg f "${REPO}/blob.bin" '{file_path: $f}')"
    denied "cannot be scanned"
    try read Artifact "$(jq -n --arg f "${REPO}/blob.bin" '{file_path: $f}')"
    denied "cannot be scanned"
}

# --- the value of a key ------------------------------------------------------------------

@test "exit: a key is refused in a message, a search, a fetch and a message between sessions" {
    needs_key_scan
    receiver other
    send_tool fresh "token ${KEY}" mcp__declared__chat_send_message '{text: $t}'
    key_refused "a service a line names"
    send_tool fresh "token ${KEY}" mcp__unlisted__chat_send_message '{text: $t}'
    key_refused "a service no line names"
    send_tool fresh "token ${KEY}" WebSearch '{query: $t}'
    key_refused "a web search"
    send_tool fresh "token ${KEY}" SendMessage '{to: "other", message: $t}'
    key_refused "a message between sessions"
}

@test "exit: a key is refused in an uploaded file and in a file left to be handed on" {
    needs_key_scan
    send_tool fresh "token ${KEY}" Artifact '{file_path: $f}'
    key_refused "an artifact"
    send_tool fresh "token ${KEY}" mcp__declared__drive_upload_file '{file_path: $f}'
    key_refused "an upload"
    send_tool fresh "token ${KEY}" Write '{file_path: ($h + "/a.md"), content: $t}'
    key_refused "a write into the handout folder"
    send_command fresh "token ${KEY}" "cp body.txt ${HANDOUT}/copied.md"
    key_refused "a copy into the handout folder"
}
