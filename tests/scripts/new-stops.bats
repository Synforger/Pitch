#!/usr/bin/env bats
# scripts/new-stops.sh: the tool calls whose verdict changes between two versions of the guard, counted over
# conversation records replayed one conversation at a time, and printed without a call's words or a reason's.
#
# A throwaway repository holds two versions of a stand-in area-guard.py: the second refuses STOPME (for an area) and
# RECORDME (for a record), the first refuses RELEASE (for a record); both refuse ALWAYS. The tests of what marks a
# conversation judge with the guard of this repository instead.

bats_require_minimum_version 1.5.0
load ../_internal/helpers

setup() {
    T="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)"
    H="${T}/home"; R="${T}/records"; G="${T}/guard"
    mkdir -p "${H}/.claude/projects/p" "${H}/state" "${R}" "${G}/agent-hooks/claude-code" "${T}/tmp"
    export HOME="${H}" AREA_GUARD_STATE="${H}/state" TMPDIR="${T}/tmp"
    unset CLAUDE_CONFIG_DIR
    NEW_STOPS="${GUARD_ROOT}/scripts/new-stops.sh"
    git -C "${G}" init -q
    git -C "${G}" config user.email fixture@example.com
    git -C "${G}" config user.name Fixture
    write_guard "ALWAYS RELEASE" "records"
    commit_guard first
    write_guard "ALWAYS STOPME RECORDME" "area"
    commit_guard second
}

# write_guard <words the stand-in refuses> <kind of the reason RELEASE and RECORDME get: records|area>
write_guard() {
    cat > "${G}/agent-hooks/claude-code/area-guard.py" <<PY
"""A stand-in for the entry guard: it refuses the commands that carry one of its words."""
import json, sys
TRANSCRIPT_WHY = "a conversation record holds more than it shows"
SETTINGS_WHY = "these are the guard's settings"
AREA_WHY = "this session reads only inside its area"
args = json.load(sys.stdin)["tool_input"]
command = args.get("command") or json.dumps(args)
for word in "$1".split():
    if word in command:
        why = TRANSCRIPT_WHY if word in ("RELEASE", "RECORDME") else AREA_WHY
        print(json.dumps({"hookSpecificOutput": {"permissionDecision": "deny", "permissionDecisionReason": why}}))
        break
PY
}

# commit_guard <version> — commit the stand-in as a version, named by a tag.
commit_guard() { git -C "${G}" add -A && git -C "${G}" -c core.hooksPath=/dev/null commit -q -m "$1" && git -C "${G}" tag "$1"; }

# stamp <days ago> — the time of a record line.
stamp() { python3 -c 'import datetime, sys; print((datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=float(sys.argv[1]))).strftime("%Y-%m-%dT%H:%M:%SZ"))' "$1"; }

# call <days ago> <command> — one record line: a Bash call made in ${H}.
call() { jq -nc --arg at "$(stamp "$1")" --arg command "$2" --arg cwd "${H}" \
    '{timestamp: $at, cwd: $cwd, message: {content: [{type: "tool_use", name: "Bash", input: {command: $command}}]}}'; }

new_stops() { run --separate-stderr bash "${NEW_STOPS}" first second --repo "${G}" "$@"; }

fill_records() {
    { call 1 "echo STOPME one"; call 2 "ls RELEASE"; call 3 "echo plain"; call 4 "echo ALWAYS x"; call 20 "echo STOPME old"; } > "${R}/a.jsonl"
    { call 5 "echo STOPME one"; echo 'not json'; printf '{"type":"user"}\n'; } > "${R}/b.jsonl"
}

@test "new-stops: the pairs of verdicts are counted, and each change is told by number, verdicts and kind of reason" {
    fill_records
    new_stops --match 'STOPME|RELEASE|ALWAYS' --records "${R}"
    [ "${status}" -eq 0 ]
    [ "$(printf '%s\n' "${output}" | sed -n 1p)" = "records 2 / commands 5 / matched 4" ]
    [ "$(printf '%s\n' "${output}" | sed -n 2p)" = "pass->stop=2 stop->pass=1 stop->stop=1" ]
    [ "$(printf '%s\n' "${output}" | sed -n 3p)" = $'1\tpass\tstop\tarea' ]
    [ "$(printf '%s\n' "${output}" | sed -n 4p)" = $'2\tstop\tpass\trecords' ]
    [ "$(printf '%s\n' "${output}" | sed -n 5p)" = $'4\tpass\tstop\tarea' ]
    [ "$(printf '%s\n' "${output}" | sed -n '6,$p')" = $'tool\tBash\tpass->stop=2 stop->pass=1\nkind\tarea\tpass->stop=2\nkind\trecords\tstop->pass=1' ]
}

@test "new-stops: neither a command nor a reason is printed, unless --show asks for the head of the command" {
    { call 1 "echo STOPME $(printf 'x%.0s' $(seq 100))"; } > "${R}/a.jsonl"
    new_stops --match STOPME --records "${R}"
    [ "${status}" -eq 0 ]
    [[ "${output}" != *STOPME* && "${output}" != *"reads only inside"* && "${output}" != *echo* ]]
    new_stops --match STOPME --records "${R}" --show
    [ "${status}" -eq 0 ]
    [ "$(printf '%s\n' "${output}" | sed -n 3p)" = $'1\tpass\tstop\tarea\t'"echo STOPME $(printf 'x%.0s' $(seq 68))" ]
}

@test "new-stops: --with keeps only the commands that find it too, and --days only the calls of that many days" {
    fill_records
    new_stops --match 'STOPME|RELEASE|ALWAYS' --with RELEASE --records "${R}/a.jsonl"
    [ "$(printf '%s\n' "${output}" | sed -n 1p)" = "records 1 / commands 4 / matched 1" ]
    [ "$(printf '%s\n' "${output}" | sed -n 2p)" = "stop->pass=1" ]
    new_stops --match STOPME --records "${R}/a.jsonl" --days 30
    [ "$(printf '%s\n' "${output}" | sed -n 1p)" = "records 1 / commands 5 / matched 2" ]
    new_stops --match 'zzz' --records "${R}"
    [ "$(printf '%s\n' "${output}" | sed -n 2p)" = "no command matched" ]
}

@test "new-stops: the default records are those of every session whose marks name no area, a session with no mark file too" {
    local unmarked="aaaaaaaa-0000-0000-0000-000000000001" marked="aaaaaaaa-0000-0000-0000-000000000002"
    local unrecorded="aaaaaaaa-0000-0000-0000-000000000003" stale="aaaaaaaa-0000-0000-0000-000000000004"
    local nomark="aaaaaaaa-0000-0000-0000-000000000005"
    printf '{"areas": [], "tabs": {}}' > "${H}/state/${unmarked}.json"
    printf '{"areas": ["company"], "tabs": {}}' > "${H}/state/${marked}.json"
    printf '{"areas": []}' > "${H}/state/${unrecorded}.json"
    printf '{"areas": []}' > "${H}/state/${stale}.json"
    call 1 "echo STOPME unmarked" > "${H}/.claude/projects/p/${unmarked}.jsonl"
    call 1 "echo STOPME marked" > "${H}/.claude/projects/p/${marked}.jsonl"
    call 1 "echo STOPME stale" > "${H}/.claude/projects/p/${stale}.jsonl"
    call 1 "echo STOPME nomark" > "${H}/.claude/projects/p/${nomark}.jsonl"
    touch -t 202001010000 "${H}/.claude/projects/p/${stale}.jsonl"
    new_stops --match STOPME
    [ "${status}" -eq 0 ]
    [ "$(printf '%s\n' "${output}" | sed -n 1p)" = "records 2 / commands 2 / matched 2" ]
    [ "$(printf '%s\n' "${output}" | sed -n 2p)" = "pass->stop=2" ]
}

@test "new-stops: a version that is no commit, or a records path that is nothing, stops the run with a word, and the exported trees are removed" {
    fill_records
    run bash "${NEW_STOPS}" first nowhere --repo "${G}" --match STOPME --records "${R}"
    [ "${status}" -eq 2 ]
    [[ "${output}" == *"nowhere is no commit"* ]]
    new_stops --match STOPME --records "${T}/absent"
    [ "${status}" -ne 0 ]
    [[ "${stderr}" == *"neither"* ]]
    new_stops --match STOPME --records "${R}"
    [ "${status}" -eq 0 ]
    [ -z "$(ls -A "${T}/tmp")" ]
}

@test "new-stops: before judging, one line on the standard error says how many commands matched, how many are replayed and about how long judging takes, and the standard output keeps its two lines" {
    fill_records
    new_stops --match 'STOPME|RELEASE|ALWAYS' --records "${R}"
    [ "${status}" -eq 0 ]
    [ "${stderr}" = "matched 4 of 5 commands in 2 records; replaying 5 calls, judging takes about 0.0 min" ]
    [ "$(printf '%s\n' "${output}" | sed -n 1p)" = "records 2 / commands 5 / matched 4" ]
}

@test "new-stops: --count-only prints that line and ends with 0 without exporting a version or judging a command" {
    fill_records
    run --separate-stderr bash "${NEW_STOPS}" first nowhere --repo "${G}" --match 'STOPME|RELEASE|ALWAYS' --records "${R}" --count-only
    [ "${status}" -eq 0 ]
    [ "${stderr}" = "matched 4 of 5 commands in 2 records; replaying 5 calls, judging takes about 0.0 min" ]
    [ -z "${output}" ]
    [ -z "$(ls -A "${T}/tmp")" ]
}

@test "new-stops: the time of judging is reckoned from the number of matched commands" {
    # One jq for all the lines: a process for each of them takes the test past its time limit on a busy machine.
    jq -nc --arg at "$(stamp 1)" --arg cwd "${H}" 'range(1; 241) | {timestamp: $at, cwd: $cwd,
        message: {content: [{type: "tool_use", name: "Bash", input: {command: "echo STOPME \(.)"}}]}}' > "${R}/a.jsonl"
    new_stops --match STOPME --records "${R}" --count-only
    [ "${stderr}" = "matched 240 of 240 commands in 1 records; replaying 240 calls, judging takes about 2.0 min" ]
}

# tool <tool> <input as JSON> [days ago] — one record line: a call of any tool made in ${H}.
tool() { jq -nc --arg at "$(stamp "${3:-1}")" --arg name "$1" --argjson input "$2" --arg cwd "${H}" \
    '{timestamp: $at, cwd: $cwd, message: {content: [{type: "tool_use", name: $name, input: $input}]}}'; }

# A made-up company with a client inside it, judged by the guard of this repository (both versions its HEAD).
made_up_areas() {
    export GUARD_CONFIG_DIR="${H}/.config/guard" GUARD_CORPUS_CACHE="${H}/.cache/guard-corpus"
    unset GIT_CONFIG_GLOBAL PWA_SID
    mkdir -p "${GUARD_CONFIG_DIR}" "${H}/org/clients/acme" "${H}/org/repos/internal"
    git init -q "${H}/org/repos/internal"
    printf 'company ~/org\nclient  ~/org/clients/acme\n' > "${GUARD_CONFIG_DIR}/areas.txt"
    printf 'plain text\n' > "${H}/org/clients/acme/notes.md"
}

real_guard() { run --separate-stderr bash "${NEW_STOPS}" HEAD HEAD --repo "${GUARD_ROOT}" --records "${R}" "$@"; }

@test "new-stops: what one conversation read does not mark another one" {
    made_up_areas
    call 1 "cat ${H}/org/clients/acme/notes.md" > "${R}/a.jsonl"
    call 1 "echo x > ${H}/org/repos/internal/note.md" > "${R}/b.jsonl"
    real_guard --match 'notes?\.md'
    [ "${status}" -eq 0 ]
    [ "$(printf '%s\n' "${output}" | sed -n 2p)" = "pass->pass=2" ]
}

@test "new-stops: a Read earlier in the conversation marks it for a later Bash write, though only the write is counted" {
    made_up_areas
    { tool Read "{\"file_path\": \"${H}/org/clients/acme/notes.md\"}" 20
      call 1 "echo x > ${H}/org/repos/internal/note.md"; } > "${R}/a.jsonl"
    real_guard --match 'internal/note'
    [ "${status}" -eq 0 ]
    [ "$(printf '%s\n' "${output}" | sed -n 1p)" = "records 1 / commands 1 / matched 1" ]
    [ "$(printf '%s\n' "${output}" | sed -n 2p)" = "stop->stop=1" ]
}

@test "new-stops: every tool is replayed and counted, --match reads a command, a file tool's path or the input, and --tool picks by name" {
    : > "${H}/STOPME.md"
    { call 1 "echo STOPME"
      tool Write "{\"file_path\": \"${H}/STOPME.md\", \"content\": \"x\"}"
      tool mcp__board__post '{"text": "STOPME"}'
      tool Edit "{\"file_path\": \"${H}/STOPME.md\", \"old_string\": \"ALWAYS\", \"new_string\": \"y\"}"; } > "${R}/a.jsonl"
    new_stops --match STOPME --records "${R}"
    [ "$(printf '%s\n' "${output}" | sed -n 1p)" = "records 1 / commands 4 / matched 4" ]
    [ "$(printf '%s\n' "${output}" | sed -n 2p)" = "pass->stop=3 stop->stop=1" ]
    [[ "${output}" == *$'tool\tBash\tpass->stop=1'* && "${output}" == *$'tool\tWrite\tpass->stop=1'* ]]
    [[ "${output}" == *$'tool\tmcp__board__post\tpass->stop=1'* && "${output}" == *$'kind\tarea\tpass->stop=3'* ]]
    new_stops --match ALWAYS --records "${R}"
    [ "$(printf '%s\n' "${output}" | sed -n 1p)" = "records 1 / commands 4 / matched 0" ]
    new_stops --match STOPME --tool 'mcp__*' --tool Write --records "${R}"
    [ "$(printf '%s\n' "${output}" | sed -n 1p)" = "records 1 / commands 4 / matched 2" ]
}

@test "new-stops: a call whose file is gone is counted apart and not among the unchanged, and stays among the changed" {
    { tool Read "{\"file_path\": \"${H}/gone-plain.md\"}"
      tool Read "{\"file_path\": \"${H}/gone-STOPME.md\"}"; } > "${R}/a.jsonl"
    new_stops --match gone --records "${R}"
    [ "$(printf '%s\n' "${output}" | sed -n 1p)" = "records 1 / commands 2 / matched 2" ]
    [ "$(printf '%s\n' "${output}" | sed -n 2p)" = "pass->stop=1" ]
    [[ "${output}" == *"missing=2 changed=1"* ]]
    new_stops --match gone-plain --records "${R}"
    [ "$(printf '%s\n' "${output}" | sed -n 2p)" = "nothing to compare" ]
    [[ "${output}" == *"missing=1 changed=0"* ]]
}

@test "new-stops: each conversation is judged with the work folder its session had, never the one of the session counting" {
    cat > "${G}/agent-hooks/claude-code/area-guard.py" <<'PY'
"""A stand-in that refuses a call made under a work folder named `own`, and one made under the counting one."""
import json, os
TRANSCRIPT_WHY = "a conversation record holds more than it shows"
SETTINGS_WHY = "these are the guard's settings"
AREA_WHY = "this session reads only inside its area"
if os.path.basename(os.environ.get("GUARD_WORK_FOLDER", "")) in ("own", "counting"):
    print(json.dumps({"hookSpecificOutput": {"permissionDecision": "deny", "permissionDecisionReason": AREA_WHY}}))
PY
    commit_guard third
    mkdir -p "${H}/state/area-writes"
    printf '%s\n' "${H}/own" > "${H}/state/area-writes/a.work"
    call 1 "echo one" > "${R}/a.jsonl"
    call 1 "echo two" > "${R}/b.jsonl"
    export GUARD_WORK_FOLDER="${H}/counting"
    run --separate-stderr bash "${NEW_STOPS}" first third --repo "${G}" --match echo --records "${R}"
    [ "$(printf '%s\n' "${output}" | sed -n 2p)" = "pass->pass=1 pass->stop=1" ]
}

# A made-up platform: its settings in the layout under a root, and one destination of the operator's.
made_up_platform() {
    export AGENT_PLATFORM_ROOT="${T}/platform"
    unset GUARD_CONFIG_DIR PWA_SID
    mkdir -p "${AGENT_PLATFORM_ROOT}/config/guard/boundaries" "${AGENT_PLATFORM_ROOT}/config/guard/entry" "${AGENT_PLATFORM_ROOT}/config/guard/exit"
    printf 'company ~/org\n' > "${AGENT_PLATFORM_ROOT}/config/guard/boundaries/areas.txt"
    mkdir -p "${H}/org"
}

# write_call <path> [content] — one record line: a Write of the path.
write_call() { tool Write "{\"file_path\": \"$1\", \"content\": \"${2:-x}\"}"; }

# A word list of one made-up word, and a folder of the made-up home the operator hands to people.
made_up_handout() {
    export ANON_WORDS_FILE="${T}/words.txt"
    printf '%s\n' "${SENTINEL}" > "${ANON_WORDS_FILE}"
    mkdir -p "${H}/handout"
    : > "${H}/handout/note.md"
    HANDOUT_LINE='file:~/handout/* outside'     # a `file:` line spells the home folder `~`
}

# swapped <folder of settings> — count, both versions the HEAD of this repository, the version after reading the folder.
swapped() { real_guard --match '.' --after-settings "$1"; }

@test "new-stops: --after-settings swaps a setting for the version after only, in either layout, and leaves the machine's settings and their guard as they are" {
    local layout destinations
    made_up_handout
    mkdir "${T}/swap"
    printf '%s\n' "${HANDOUT_LINE}" > "${T}/swap/destinations.txt"
    for layout in flat rooted; do
        if [ "${layout}" = flat ]; then
            made_up_areas
            destinations="${GUARD_CONFIG_DIR}/destinations.txt"
        else
            made_up_platform
            destinations="${AGENT_PLATFORM_ROOT}/config/guard/exit/destinations.txt"
        fi
        printf '# none yet\n' > "${destinations}"
        { write_call "${H}/handout/note.md" "${SENTINEL}"; write_call "${destinations}"; } > "${R}/a.jsonl"
        swapped "${T}/swap"
        [ "${status}" -eq 0 ]
        [ "$(printf '%s\n' "${output}" | sed -n 2p)" = "pass->stop=1 stop->stop=1" ]
        [ "$(cat "${destinations}")" = "# none yet" ]
        [ -z "$(ls -A "${T}/tmp")" ]
    done
}

@test "new-stops: --after-settings with nothing to add changes no verdict" {
    made_up_areas
    made_up_handout
    printf '%s\n' "${HANDOUT_LINE}" > "${GUARD_CONFIG_DIR}/destinations.txt"
    { write_call "${H}/handout/note.md" "${SENTINEL}"; write_call "${GUARD_CONFIG_DIR}/destinations.txt"; } > "${R}/a.jsonl"
    mkdir "${T}/empty" "${T}/same"
    cp "${GUARD_CONFIG_DIR}/destinations.txt" "${T}/same/"
    local folder
    for folder in empty same; do
        swapped "${T}/${folder}"
        [ "${status}" -eq 0 ]
        [ "$(printf '%s\n' "${output}" | sed -n 2p)" = "stop->stop=2" ]
    done
}

@test "new-stops: a name that is no setting of the version after, and a version with no line to change, are refused before anything is judged" {
    fill_records
    mkdir "${T}/swap"
    printf 'x\n' > "${T}/swap/words"
    run bash "${NEW_STOPS}" HEAD HEAD --repo "${GUARD_ROOT}" --match STOPME --records "${R}" --after-settings "${T}/swap"
    [ "${status}" -eq 2 ]
    [[ "${output}" == *"not a setting of the version after: words"* ]]
    mv "${T}/swap/words" "${T}/swap/closed.txt"
    mkdir -p "${G}/_common"
    printf 'SETTINGS = {"closed.txt": "entry/closed.txt"}\ndef setting(name):\n    return name\n' > "${G}/_common/guard_places.py"
    commit_guard reshaped
    run bash "${NEW_STOPS}" first reshaped --repo "${G}" --match STOPME --records "${R}" --after-settings "${T}/swap"
    [ "${status}" -eq 2 ]
    [[ "${output}" == *"has 0 lines"*"nothing is counted"* ]]
    [[ "${output}" != *"pass->"* && -z "$(ls -A "${T}/tmp")" ]]
}
