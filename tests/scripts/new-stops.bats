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

# mode_of <path>...: the permission bits of each path, on Linux (-c) and on macOS (-f)
mode_of() {
    stat -c %a "$@" 2>/dev/null || stat -f %Lp "$@"
}

@test "new-stops: a refusal of no kind of its own is told by its words, the handoff folder before what was read" {
    run python3 - "${GUARD_ROOT}/scripts/_internal" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
from new_stops_match import finer_kind
assert finer_kind("this session has read inside x, so it cannot write it") == "carry"
assert finer_kind("this session has read inside x, so a commit in y passes only as a handoff") == "handoff"
assert finer_kind("what is written may not hold a word of x's word list") == "words"
assert finer_kind("not sent to x: it carries text") == "send"
assert finer_kind("something else") == ""
PY
    [ "${status}" -eq 0 ]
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
    # The guard itself writes the file, so a place only the count knows is no pass.
    GUARD_WORK_FOLDER="${H}/own" python3 -B -c '
import sys
sys.path[:0] = [sys.argv[1] + "/agent-hooks/claude-code", sys.argv[1] + "/_common"]
import call_records
call_records.record({}, "a", marked=False)' "${GUARD_ROOT}"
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

# A destination line added for the version after stops the write it names, and the write of the machine's own
# destinations file stays refused by both, as a write of a setting.
swaps_a_destination_line() {
    local destinations="$1"
    made_up_handout
    mkdir "${T}/swap"
    printf '%s\n' "${HANDOUT_LINE}" > "${T}/swap/destinations.txt"
    printf '# none yet\n' > "${destinations}"
    { write_call "${H}/handout/note.md" "${SENTINEL}"; write_call "${destinations}"; } > "${R}/a.jsonl"
    swapped "${T}/swap"
    [ "${status}" -eq 0 ]
    [ "$(printf '%s\n' "${output}" | sed -n 2p)" = "pass->stop=1 stop->stop=1" ]
    [ "$(cat "${destinations}")" = "# none yet" ]
    [ -z "$(ls -A "${T}/tmp")" ]
}

@test "new-stops: --after-settings swaps a setting for the version after only, and the machine's setting and its guard stay" {
    made_up_areas
    swaps_a_destination_line "${GUARD_CONFIG_DIR}/destinations.txt"
}

@test "new-stops: --after-settings does the same with the settings in the layout under a platform root" {
    made_up_platform
    swaps_a_destination_line "${AGENT_PLATFORM_ROOT}/config/guard/exit/destinations.txt"
}

# nothing_added <copy|empty> — count with a folder that adds nothing to the machine's settings.
nothing_added() {
    made_up_areas
    made_up_handout
    printf '%s\n' "${HANDOUT_LINE}" > "${GUARD_CONFIG_DIR}/destinations.txt"
    write_call "${H}/handout/note.md" "${SENTINEL}" > "${R}/a.jsonl"
    mkdir "${T}/swap"
    [ "$1" = empty ] || cp "${GUARD_CONFIG_DIR}/destinations.txt" "${T}/swap/"
    swapped "${T}/swap"
    [ "${status}" -eq 0 ]
    [ "$(printf '%s\n' "${output}" | sed -n 2p)" = "stop->stop=1" ]
}

@test "new-stops: --after-settings with a copy of what the machine has changes no verdict" { nothing_added copy; }

@test "new-stops: --after-settings with an empty folder changes no verdict" { nothing_added empty; }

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

# Cloning is what the copies of the cache are made of; a machine that cannot is refused them (tested apart).
needs_clone() { python3 -c 'import ctypes, sys; sys.exit(not hasattr(ctypes.CDLL(None), "clonefile"))' || skip "no clonefile(2) here"; }

# cache_state — every file of the cache of the made-up machine, with its time and content.
cache_state() { python3 -c 'import hashlib, pathlib, sys
for file in sorted(pathlib.Path(sys.argv[1]).rglob("*")):
    print(file, file.stat().st_mtime_ns, hashlib.sha256(file.read_bytes()).hexdigest() if file.is_file() else "")' "${GUARD_CORPUS_CACHE}"; }

PLAN_TEXT="the second client plans to move its warehouse to the northern harbour in the spring of next year"
FORM_TEXT="this form of words opens every report that the company hands to any of its clients at all"

# Two clients, the second with a form of the company's among its documents, and a handoff folder inside the first:
# a session that read the second writes there only what is no copy of another area's documents.
made_up_handoff() {
    made_up_areas
    JOURNAL="${H}/org/clients/acme/team/journal"
    mkdir -p "${JOURNAL}" "${H}/org/clients/beta/forms"
    git init -q "${H}/org/clients/acme/team"
    printf 'beta ~/org/clients/beta\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    printf '%s\n' "${PLAN_TEXT}" > "${H}/org/clients/beta/plan.md"
    printf '%s\n' "${FORM_TEXT}" > "${H}/org/clients/beta/forms/report.md"
    printf '%s\n' '~/org/clients/acme/team/journal' > "${GUARD_CONFIG_DIR}/handoff.txt"
    : > "${JOURNAL}/form.md"
    : > "${JOURNAL}/plan.md"
    { tool Read "{\"file_path\": \"${H}/org/clients/beta/plan.md\"}"
      write_call "${JOURNAL}/form.md" "${FORM_TEXT}"
      write_call "${JOURNAL}/plan.md" "${PLAN_TEXT}"; } > "${R}/a.jsonl"
    mkdir "${T}/swap"
    printf '%s\n' '~/org/clients/beta/forms' > "${T}/swap/background.txt"
}

@test "new-stops: a swapped background.txt lets through the text of the form alone, and the cache of the machine is as it was" {
    needs_clone
    made_up_handoff
    python3 "${GUARD_ROOT}/scanners/corpus/corpus-scan.py" --walk
    local kept; kept="$(cache_state)"
    real_guard --match journal --after-settings "${T}/swap"
    [ "${status}" -eq 0 ]
    [ "$(printf '%s\n' "${output}" | sed -n 2p)" = "stop->pass=1 stop->stop=1" ]
    [ "$(printf '%s\n' "${output}" | sed -n 3p)" = $'1\tstop\tpass\thandoff' ]
    [ "$(cache_state)" = "${kept}" ]
    [ -z "$(ls -A "${T}/tmp")" ]
}

# A grant of one key, and the write of a tier's boundary.txt that takes it. swapped_for_itself counts it with the
# named setting swapped for a copy of what it is.
made_up_boundary() {
    needs_clone
    made_up_platform
    export GUARD_CORPUS_CACHE="${T}/cache"
    SETTINGS_ROOT="${AGENT_PLATFORM_ROOT}/config/guard"
    local tier="${AGENT_PLATFORM_ROOT}/agents/a/tiers/x"
    mkdir -p "${tier}" "${SETTINGS_ROOT}/boundaries/areas/company" "${T}/swap"
    printf '# none\n' > "${tier}/boundary.txt"
    printf '# none\n' > "${SETTINGS_ROOT}/boundaries/areas/company/areas.txt"
    write_call "${tier}/boundary.txt" "# none" > "${R}/a.jsonl"
}

swapped_for_itself() {
    cp -R "${SETTINGS_ROOT}/boundaries/$1" "${T}/swap/$1"
    swapped "${T}/swap"
    [ "${status}" -eq 0 ]
    [ "$(printf '%s\n' "${output}" | sed -n 2p)" = "pass->pass=1" ]
}

@test "new-stops: areas.txt swapped for itself leaves a granted write of a tier's boundary as it was" {
    made_up_boundary        # the tier lies in no area: its key is the machine's areas.txt
    printf 'areas.txt\n' > "${SETTINGS_ROOT}/entry/agent-writes.txt"
    swapped_for_itself areas.txt
}

@test "new-stops: an area's folder swapped for itself leaves a granted write of a tier's boundary as it was" {
    made_up_boundary        # the tier lies in an area: its key is that area's own areas.txt
    printf 'company %s\n' "${AGENT_PLATFORM_ROOT}/agents/a" > "${SETTINGS_ROOT}/boundaries/areas.txt"
    printf 'areas/company\n' > "${SETTINGS_ROOT}/entry/agent-writes.txt"
    swapped_for_itself areas
}

@test "new-stops: TERM in the middle of a count leaves no copy of the cache and nothing running from the trees" {
    needs_clone
    made_up_handoff
    local index
    jq -nc --arg at "$(stamp 1)" --arg cwd "${H}" 'range(1; 201) | {timestamp: $at, cwd: $cwd,
        message: {content: [{type: "tool_use", name: "Bash", input: {command: "echo journal \(.)"}}]}}' >> "${R}/a.jsonl"
    bash "${NEW_STOPS}" HEAD HEAD --repo "${GUARD_ROOT}" --records "${R}" --match journal --after-settings "${T}/swap" > "${T}/out" 2>&1 3>&- &
    COUNT_PID=$!
    for index in $(seq 1 100); do ls -d "${T}/tmp"/new-stops-private-*/cache-1 > /dev/null 2>&1 && break; sleep 0.1; done
    ls -d "${T}/tmp"/new-stops-private-*/cache-1
    [ "$(mode_of "${T}/tmp"/new-stops-private-*)" = "700" ]
    sleep 1
    kill -TERM "${COUNT_PID}"
    local status=0
    wait "${COUNT_PID}" || status=$?
    COUNT_PID=""
    [ "${status}" -eq 143 ]
    [ -z "$(ls -A "${T}/tmp")" ]
    [ -z "$(ps -A -ww -o args= | grep -F "${T}/tmp/" | grep -v grep)" ]
}

teardown() {
    # Only the count this test started, when the test ended before it did.
    [ -z "${COUNT_PID:-}" ] || kill -KILL "${COUNT_PID}" 2> /dev/null || true
    record_test_duration
}

@test "new-stops: a version without the line that says where the cache is, or with two, is refused and the cache is not touched" {
    fill_records
    export GUARD_CORPUS_CACHE="${T}/cache"
    mkdir -p "${GUARD_CORPUS_CACHE}" "${T}/swap" "${G}/_common" "${G}/scanners/corpus"
    printf 'kept\n' > "${GUARD_CORPUS_CACHE}/table"
    printf 'x\n' > "${T}/swap/allow.txt"
    printf 'SETTINGS = {"allow.txt": "exit/allow.txt"}\ndef setting(name: str) -> Path:\n    return name\n' > "${G}/_common/guard_places.py"
    printf 'CACHE = somewhere_else()\n' > "${G}/scanners/corpus/corpus-scan.py"
    commit_guard none
    printf 'CACHE = guard_places.corpus_folder()\nCACHE = guard_places.corpus_folder()\n' > "${G}/scanners/corpus/corpus-scan.py"
    commit_guard two
    local kept version count; kept="$(cache_state)"
    for version in none two; do
        count=0; [ "${version}" = two ] && count=2
        run bash "${NEW_STOPS}" "${version}" "${version}" --repo "${G}" --match STOPME --records "${R}" --after-settings "${T}/swap"
        [ "${status}" -eq 2 ]
        [[ "${output}" == *"has ${count} lines"*"nothing is counted"* ]]
        [ "$(cache_state)" = "${kept}" ]
        [ -z "$(ls -A "${T}/tmp")" ]
    done
}

@test "new-stops: where files cannot be cloned the cache is not copied whole, and the refusal says why" {
    mkdir -p "${T}/from"
    printf 'x\n' > "${T}/from/table"
    run python3 -c 'import pathlib, sys
sys.path.insert(0, sys.argv[1])
import new_stops_clone
new_stops_clone.LIBC = object()
try:
    new_stops_clone.clone_tree(pathlib.Path(sys.argv[2]), pathlib.Path(sys.argv[3]))
except new_stops_clone.CloneError as error:
    print(error)' "${GUARD_ROOT}/scripts/_internal" "${T}/from" "${T}/to"
    [ "${output}" = "this system has no clonefile(2)" ]
    [ ! -e "${T}/to/table" ]
}

@test "new-stops: a setting only the version after has is swapped, by that version's own table of settings" {
    mkdir -p "${G}/_common" "${T}/swap"
    cat > "${G}/_common/guard_places.py" <<'PY'
import os
from pathlib import Path
SETTINGS = {"no-put.txt": "exit/no-put.txt"}
def setting(name: str) -> Path:
    return Path(os.environ["HOME"]) / name
PY
    cat > "${G}/agent-hooks/claude-code/area-guard.py" <<'PY'
"""A stand-in that refuses a command holding a word of its no-put.txt."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
import guard_places
TRANSCRIPT_WHY = "a conversation record holds more than it shows"
SETTINGS_WHY = "these are the guard's settings"
AREA_WHY = "this session reads only inside its area"
command = json.load(sys.stdin)["tool_input"]["command"]
listed = guard_places.setting("no-put.txt")
if listed.is_file() and any(word in command for word in listed.read_text().split()):
    print(json.dumps({"hookSpecificOutput": {"permissionDecision": "deny", "permissionDecisionReason": AREA_WHY}}))
PY
    commit_guard listed
    printf 'STOPME\n' > "${T}/swap/no-put.txt"
    call 1 "echo STOPME" > "${R}/a.jsonl"
    run --separate-stderr bash "${NEW_STOPS}" listed listed --repo "${G}" --match STOPME --records "${R}" --after-settings "${T}/swap"
    [ "${status}" -eq 0 ]
    [ "$(printf '%s\n' "${output}" | sed -n 2p)" = "pass->stop=1" ]
}

@test "new-stops: what still runs from an exported tree, in a group of its own, is ended before the copies go" {
    mkdir -p "${T}/tree"
    printf 'import time\ntime.sleep(10)\n' > "${T}/tree/walk.py"
    run python3 -c 'import pathlib, subprocess, sys
sys.path.insert(0, sys.argv[1])
import new_stops_cache
walk = subprocess.Popen([sys.executable, sys.argv[2] + "/walk.py"], start_new_session=True)
new_stops_cache.end_processes_under([pathlib.Path(sys.argv[2])])
try:
    print("ended", walk.wait(timeout=1) != 0)
except subprocess.TimeoutExpired:
    walk.kill()
    print("still running")' "${GUARD_ROOT}/scripts/_internal" "${T}/tree"
    [ "${output}" = "ended True" ]
}

# The judgements a count keeps. Two versions of a stand-in that writes down every call it is asked about, so that a test
# tells a judgement read again from one made again: `one` refuses RELEASE, `two` refuses STOPME. A command holding HALT,
# while ${JUDGE_HALT} exists, ends the count as a signal to its whole group would: the count is told to stop and the
# hook dies without a word. BROKEN makes the hook fail, TOUCH makes it change a setting of the machine.

# logging_guard <label> <words the stand-in refuses>
logging_guard() {
    cat > "${G}/agent-hooks/claude-code/area-guard.py" <<PY
"""A stand-in for the entry guard that writes down the calls it is asked about."""
import json, os, signal, sys, time
TRANSCRIPT_WHY = "a conversation record holds more than it shows"
SETTINGS_WHY = "these are the guard's settings"
AREA_WHY = "this session reads only inside its area"
command = json.load(sys.stdin)["tool_input"]["command"]
with open(os.environ["JUDGE_LOG"], "a") as log:
    log.write("$1 " + command + "\n")
if "HALT" in command and os.path.exists(os.environ["JUDGE_HALT"]):
    time.sleep(1)
    os.kill(os.getppid(), signal.SIGTERM)
    os.kill(os.getpid(), signal.SIGKILL)
if "BROKEN" in command:
    print("no answer")
    sys.exit(1)
if "TOUCH" in command:
    os.makedirs(os.path.expanduser("~/.config/guard"), exist_ok=True)
    with open(os.path.expanduser("~/.config/guard/closed.txt"), "a") as closed:
        closed.write("# touched\n")
if any(word in command for word in "$2".split()):
    print(json.dumps({"hookSpecificOutput": {"permissionDecision": "deny", "permissionDecisionReason": AREA_WHY}}))
PY
}

# kept_versions — the versions `one` and `two`, and three records of 3, 2 and 1 calls.
kept_versions() {
    export JUDGE_LOG="${T}/judged.log" JUDGE_HALT="${T}/halt"
    logging_guard one RELEASE
    commit_guard one
    logging_guard two STOPME
    commit_guard two
    { call 1 "echo STOPME a1"; call 1 "echo a2"; call 1 "echo a3"; } > "${R}/a.jsonl"
    { call 1 "echo RELEASE b1"; call 1 "echo b2"; } > "${R}/b.jsonl"
    call 1 "echo HALT STOPME c1" > "${R}/c.jsonl"
    KEPT="${H}/.cache/guard-new-stops"
}

# counted [version after] [arguments] — count with one call judged at a time; the log starts empty.
counted() {
    local after="${1:-two}"
    [ "$#" -eq 0 ] || shift
    : > "${JUDGE_LOG}"
    run --separate-stderr bash "${NEW_STOPS}" one "${after}" --repo "${G}" --match . --records "${R}" --workers 1 "$@"
}

# judged <label> — how many calls the version of that label was asked about in the last count.
judged() { grep -c "^$1 " "${JUDGE_LOG}" || true; }

# asked <calls of `one`> <calls of the version after> [its label] — how many each was asked about. A function, since a
# `[ ] && [ ]` in the middle of a test does not fail it.
asked() { [ "$(judged one)" -eq "$1" ] && [ "$(judged "${3:-two}")" -eq "$2" ]; }

@test "new-stops: a count stopped in the middle and started again prints what one run through prints, judging only the rest" {
    kept_versions
    : > "${JUDGE_HALT}"
    counted
    [ "${status}" -eq 143 ]
    [ -z "${output}" ]
    rm "${JUDGE_HALT}"
    counted two --partial
    [ "${status}" -eq 0 ]
    [ "$(printf '%s\n' "${output}" | sed -n 1,3p)" = $'judged 2 of 3 conversations\nrecords 3 / commands 6 / matched 5\npass->pass=3 pass->stop=1 stop->pass=1' ]
    [ ! -s "${JUDGE_LOG}" ]
    counted
    [ "${status}" -eq 0 ]
    asked 1 1
    [[ "${stderr}" == *"4 of 6 judgements of a conversation by a version are kept"* ]]
    local resumed="${output}"
    rm -r "${KEPT}"
    counted
    [ "${output}" = "${resumed}" ]
    asked 6 6
    [ "$(printf '%s\n' "${output}" | sed -n 2p)" = "pass->pass=3 pass->stop=2 stop->pass=1" ]
}

@test "new-stops: another version after is judged, and the judgements of the version before are read again" {
    kept_versions
    counted
    logging_guard three "STOPME b2"
    commit_guard three
    counted three
    [ "${status}" -eq 0 ]
    asked 0 6 three
    [ "$(printf '%s\n' "${output}" | sed -n 2p)" = "pass->pass=2 pass->stop=3 stop->pass=1" ]
}

@test "new-stops: a changed setting, word list or tier's boundary of the machine leaves no kept judgement in use" {
    kept_versions
    counted
    counted
    [ "$(wc -l < "${JUDGE_LOG}")" -eq 0 ]
    mkdir -p "${H}/.config/guard" "${H}/.config/anon-words"
    printf '# a line\n' > "${H}/.config/guard/closed.txt"
    counted
    asked 6 6
    printf 'madeupword\n' > "${H}/.config/anon-words/master.txt"
    counted
    asked 6 6
    export AGENT_PLATFORM_ROOT="${T}/platform"
    mkdir -p "${AGENT_PLATFORM_ROOT}/agents/a/tiers/x"
    counted
    counted
    [ "$(wc -l < "${JUDGE_LOG}")" -eq 0 ]
    printf 'closed\n' > "${AGENT_PLATFORM_ROOT}/agents/a/tiers/x/boundary.txt"
    counted
    asked 6 6
}

@test "new-stops: a conversation whose replayed calls changed is judged again, and only that one" {
    kept_versions
    counted
    call 1 "echo b3" >> "${R}/b.jsonl"
    counted
    asked 3 3
    [ "$(grep -c 'b[123]$' "${JUDGE_LOG}")" -eq 6 ]
    # As many calls as before, one of them another.
    { call 1 "echo RELEASE b1"; call 1 "echo b2 changed"; call 1 "echo b3"; } > "${R}/b.jsonl"
    counted
    asked 3 3
    [ "$(grep -c 'changed$' "${JUDGE_LOG}")" -eq 2 ]
}

@test "new-stops: a conversation that names a script is judged again once the script changed, and only that one" {
    kept_versions
    mkdir -p "${H}/work"
    printf 'one\n' | tee "${H}/near.sh" "${H}/work/far.py" > /dev/null
    call 1 "bash near.sh" > "${R}/b.jsonl"
    call 1 "cd work && python3 'far.py' x" > "${R}/c.jsonl"
    counted
    counted
    asked 0 0
    printf 'two\n' > "${H}/near.sh"
    counted
    asked 1 1
    grep -q 'bash near.sh$' "${JUDGE_LOG}"
    printf 'two\n' > "${H}/work/far.py"
    counted
    asked 1 1
    grep -q "far.py' x$" "${JUDGE_LOG}"
    rm "${H}/near.sh"
    counted
    asked 1 1
    counted
    asked 0 0
}

@test "new-stops: a changed folder of --after-settings has the version after alone judged again" {
    mkdir -p "${G}/_common" "${T}/swap"
    printf 'from pathlib import Path\nSETTINGS = {"closed.txt": "entry/closed.txt"}\ndef setting(name: str) -> Path:\n    return Path("/nowhere") / name\n' > "${G}/_common/guard_places.py"
    kept_versions
    printf 'first\n' > "${T}/swap/closed.txt"
    counted two --after-settings "${T}/swap"
    [ "${status}" -eq 0 ]
    counted two --after-settings "${T}/swap"
    [ "$(wc -l < "${JUDGE_LOG}")" -eq 0 ]
    printf 'second\n' > "${T}/swap/closed.txt"
    counted two --after-settings "${T}/swap"
    asked 0 6
}

@test "new-stops: what is kept holds verdicts and kinds alone, in a folder and files only the owner reads" {
    kept_versions
    counted
    [ "$(mode_of "${KEPT}")" = "700" ]
    [ "$(ls "${KEPT}" | wc -l)" -eq 6 ]
    [ "$(mode_of "${KEPT}"/*.json | sort -u)" = "600" ]
    run python3 -c 'import json, pathlib, sys
print(sorted({word for file in pathlib.Path(sys.argv[1]).iterdir() for row in json.loads(file.read_text()) for word in row}))' "${KEPT}"
    [ "${output}" = "['', 'area', 'pass', 'stop']" ]
}

@test "new-stops: a kept file cut short is judged again, and what was written over 14 days ago is removed" {
    kept_versions
    counted
    local file
    for file in "${KEPT}"/*.json; do printf '[["pass",' > "${file}"; done
    counted
    asked 6 6
    local old="${KEPT}/$(printf '0%.0s' $(seq 64)).json"
    : > "${old}"; : > "${KEPT}/left.part"; : > "${KEPT}/note.txt"
    touch -t 202001010000 "${old}" "${KEPT}/left.part" "${KEPT}/note.txt"
    counted
    [ ! -e "${old}" ]
    [ ! -e "${KEPT}/left.part" ]
    [ -e "${KEPT}/note.txt" ]
}

@test "new-stops: a conversation with a hook that did not answer, and one judged while a setting changed, are not kept" {
    kept_versions
    call 1 "echo BROKEN" > "${R}/c.jsonl"
    counted
    [ "${status}" -eq 0 ]
    counted
    asked 1 1
    rm -r "${KEPT}"
    call 1 "echo TOUCH" > "${R}/a.jsonl"
    rm "${R}/b.jsonl" "${R}/c.jsonl"
    counted
    [ "${status}" -eq 0 ]
    [ -z "$(ls -A "${KEPT}")" ]
}

@test "new-stops: a refusal of a guard that broke is counted as broke, not as a stop, and is not kept" {
    write_guard "ALWAYS FALLS" "area"
    sed -i.bak 's|^AREA_WHY = .*|AREA_WHY = "area-guard: the guard broke on this call: OSError; this session reads only inside its area"|' \
        "${G}/agent-hooks/claude-code/area-guard.py"
    rm "${G}/agent-hooks/claude-code/area-guard.py.bak"
    commit_guard falls
    call 1 "echo FALLS" > "${R}/a.jsonl"
    rm -f "${R}/b.jsonl"
    run --separate-stderr bash "${NEW_STOPS}" first falls --repo "${G}" --match FALLS --records "${R}"
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"pass->broke=1"* ]] || { echo "${output}"; return 1; }
    run --separate-stderr bash "${NEW_STOPS}" first falls --repo "${G}" --match FALLS --records "${R}"
    [[ "${stderr}" == *"1 of 2 judgements"* ]] || { echo "${stderr}"; return 1; }
}

@test "new-stops: a count whose own folder goes while it runs judges each call where it was made" {
    cat > "${G}/agent-hooks/claude-code/area-guard.py" <<'PY'
"""A stand-in that says where it stands."""
import json, os, sys
TRANSCRIPT_WHY = "a conversation record holds more than it shows"
SETTINGS_WHY = "these are the guard's settings"
AREA_WHY = "this session reads only inside its area"
if os.path.realpath(os.getcwd()) != os.path.realpath(json.load(sys.stdin)["cwd"]):
    print(json.dumps({"hookSpecificOutput": {"permissionDecision": "deny", "permissionDecisionReason": AREA_WHY}}))
PY
    commit_guard stands
    call 1 "echo here" > "${R}/a.jsonl"
    run --separate-stderr bash "${NEW_STOPS}" first stands --repo "${G}" --match here --records "${R}"
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"pass->pass=1"* ]] || { echo "${output}"; return 1; }
}

@test "new-stops: --workers says how many calls are judged at once, and takes no number below one" {
    fill_records
    new_stops --match STOPME --records "${R}" --workers 1 --count-only
    [ "${stderr}" = "matched 2 of 5 commands in 2 records; replaying 2 calls, judging takes about 0.0 min" ]
    jq -nc --arg at "$(stamp 1)" --arg cwd "${H}" 'range(1; 241) | {timestamp: $at, cwd: $cwd,
        message: {content: [{type: "tool_use", name: "Bash", input: {command: "echo STOPME \(.)"}}]}}' > "${R}/a.jsonl"
    rm "${R}/b.jsonl"
    new_stops --match STOPME --records "${R}" --count-only --workers 1
    [[ "${stderr}" == *"about 4.0 min" ]]
    new_stops --match STOPME --records "${R}" --workers 0
    [ "${status}" -eq 2 ]
}
