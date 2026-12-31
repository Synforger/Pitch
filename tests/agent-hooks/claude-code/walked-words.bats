#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard.py and programs/grep.toml — which folders a call reads: a name grep holds against
# the files it meets is no folder it walks, and what `env -C` runs stands in that folder alone.
#
# A home folder holds the company boundary (`org`, with the clients `acme` and `bolt` in it) and `work`, which holds
# none. `s.py` walks the folder it runs in.

load ../../_internal/helpers
load _internal/verdicts
load _internal/hand-after

setup() {
    hand_setup
    WORK="${H}/work"
    NOTES="${ACME}/received/notes.md"
    mkdir -p "${WORK}/sub"
    printf 'import os\nfor r, d, f in os.walk("."):\n    pass\n' > "${WORK}/s.py"
    printf 'plain\n' > "${WORK}/plain.md"
    AT=0
}

# reads <cwd> <command> — whether the call marks its session with the client `acme`, in a session of its own
reads() {
    AT=$((AT + 1))
    local event
    event="$(jq -n --arg x "$2" --arg c "$1" --arg s "w${AT}" \
        '{session_id: $s, tool_name: "Bash", tool_input: {command: $x}, cwd: $c, hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
    grep -q acme "${AREA_GUARD_STATE}/w${AT}.json" 2> /dev/null
}

# writes <cwd> <command> — the verdict on the call, from a session that read inside no area
writes() {
    local event
    event="$(jq -n --arg x "$2" --arg c "$1" \
        '{session_id: "clean", tool_name: "Bash", tool_input: {command: $x}, cwd: $c, hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
}

# none <cwd> <commands…> / all <cwd> <commands…> — each marks nothing / each marks the client
none() { local c; for c in "${@:2}"; do ! reads "$1" "${c}" || { echo "marked: ${c}"; return 1; }; done; }
all() { local c; for c in "${@:2}"; do reads "$1" "${c}" || { echo "not marked: ${c} :: ${output}"; return 1; }; done; }

@test "walked words: a name grep holds against the files it meets is no folder it walks" {
    none "${H}" "grep -rn word --exclude-dir org ${PUBLIC}" \
        "grep -rn word --exclude org ${PUBLIC}" \
        "grep -rn word --include org ${PUBLIC}" \
        "egrep -r --exclude-dir org word ${PUBLIC}" \
        "fgrep -r --include '*.md' --exclude-dir org word ${PUBLIC}" \
        "grep -rn word --exclude-dir=org ${PUBLIC}"
    all "${H}" "grep -rn word org" "grep -rn word --exclude-dir sub org" "grep -rn --exclude-dir sub word ${H}"
}

@test "walked words: what env runs in a folder stands in that folder alone" {
    none "${H}" "env -C ${WORK} python3 ${WORK}/s.py" \
        "env -C ${WORK} python3 s.py" \
        "env --chdir=${WORK} python3 s.py" \
        "env -u UNUSED -C ${WORK} python3 s.py" \
        "timeout 5 env -C ${WORK} python3 s.py" \
        "env -C ${WORK} A=1 python3 s.py" \
        "A=1 nice -n 5 env -C ${WORK} python3 s.py" "printf 's.py' | xargs -n 1 env -C ${WORK} python3"
    # a relative name is the one in that folder, not the one in the folder the line stands in
    none "${H}" "env -C ${WORK} cat org/clients/acme/received/notes.md"
    all "${WORK}" "env -C ${H} python3 ${WORK}/s.py" "env --chdir=${H} python3 ${WORK}/s.py" \
        "env -C ${ACME}/received cat notes.md" "env -C ${ACME} cat received/notes.md"
}

# Narrowed only where `env` stands in front of the program with one folder: anything else keeps the folder of the line.
@test "walked words: a word that is not env's one folder leaves the folder of the line standing" {
    # from the home folder, so that only the relative name, read where the line stands, can mark the client
    local file="org/clients/acme/received/notes.md"
    all "${H}" "grep env -C 3 ${file}" \
        "env -C ${WORK} -C . cat ${file}" \
        "env -C \"\$(cat where)\" cat ${file}" \
        "cat ${file} && env -C ${WORK} true" \
        "echo env -C ${WORK} && cat ${file}"
}

# What stands before `env` runs where the line stands, and may be handed a file there.
@test "walked words: a file a program before env is handed is the one where the line stands" {
    local file="org/clients/acme/received/notes.md"
    all "${H}" "xargs -a ${file} env -C ${WORK} cat" \
        "xargs --arg-file=${file} env -C ${WORK} cat" \
        "xargs -a${file} env -C ${WORK} cat" \
        "timeout 5 xargs -n 1 -a ${file} env -C ${WORK} cat"
}

# The shell opens a redirect where the line stands, whatever folder `env` then runs the program in.
@test "walked words: what env runs elsewhere writes there, and a redirect of the line stays where the line stands" {
    local command
    for command in "env -C ${WORK} echo x > areas.txt" "env -C ${WORK} echo x >> areas.txt" \
                   "env -C ${WORK} cat plain.md > areas.txt"; do
        writes "${GUARD_CONFIG_DIR}" "${command}"
        denied "settings" || { echo "not refused: ${command} :: ${output}"; return 1; }
    done
    for command in "env -C ${GUARD_CONFIG_DIR} rm areas.txt" "env -C ${GUARD_CONFIG_DIR} cp ${WORK}/plain.md areas.txt" \
                   "env --chdir=${GUARD_CONFIG_DIR} tee areas.txt"; do
        writes "${WORK}" "${command}"
        denied "settings" || { echo "not refused: ${command} :: ${output}"; return 1; }
    done
    writes "${GUARD_CONFIG_DIR}" "env -C ${WORK} rm areas.txt"
    [ -z "${output}" ] || { echo "${output}"; return 1; }
}

# `$PWD` and its like are filled before `env` moves: they name the folder the line stands in.
@test "walked words: a line that spells the folder it stands in keeps that folder beside env's" {
    local command env="env -C ${WORK}"
    for command in "${env} rm \$PWD/areas.txt" "${env} rm \"\$PWD/areas.txt\"" "${env} rm \"\$(pwd)/areas.txt\"" \
                   "${env} sh -c 'rm \"\$1/areas.txt\"' _ \"\$PWD\"" "D=\$PWD; ${env} rm \$D/areas.txt" \
                   "${env} cp ${WORK}/plain.md \$PWD/" "${env} rm ~+/areas.txt" \
                   "${env} bash -c 'cd - ; rm areas.txt'" "${env} bash -c 'cd \$OLDPWD; rm areas.txt'"; do
        writes "${GUARD_CONFIG_DIR}" "${command}"
        denied "settings" || { echo "not refused: ${command} :: ${output}"; return 1; }
    done
}
