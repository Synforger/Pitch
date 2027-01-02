#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard.py — the guard's own places (the folder of marks, the operator's
# switch, the installed hooks) are held by where a path leads, not by how a command spells it: a link
# to one, and a name relative to a folder the command stands in, reach it as the full path does.
#
# A throwaway HOME holds the guard's folders, and a link to each.

load ../../_internal/helpers
load _internal/verdicts

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"

setup() {
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    export HOME="${H}"
    export GUARD_CONFIG_DIR="${H}/.config/guard"
    export GUARD_CORPUS_CACHE="${H}/.cache/guard-corpus"
    export AREA_GUARD_STATE="${H}/state"
    unset GIT_CONFIG_GLOBAL
    mkdir -p "${GUARD_CONFIG_DIR}" "${AREA_GUARD_STATE}" "${H}/.git-hooks/agent-hooks" "${H}/scratch"
    printf 'company ~/org\n' > "${GUARD_CONFIG_DIR}/areas.txt"
    printf '{"areas": [], "tabs": {}}\n' > "${AREA_GUARD_STATE}/s1.json"
    ln -s "${AREA_GUARD_STATE}" "${H}/marks-link"
    ln -s "${GUARD_CONFIG_DIR}/agent-off" "${H}/switch-link"
    ln -s "${H}/.git-hooks" "${H}/hooks-link"
}

# bash_in <cwd> <command> — run the hook on one Bash call.
bash_in() {
    local event
    event="$(jq -n --arg command "$2" --arg cwd "$1" \
        '{session_id: "s1", tool_name: "Bash", tool_input: {command: $command}, cwd: $cwd,
          hook_event_name: "PreToolUse", transcript_path: null}')"
    run hook_entry "${HOOK}" <<< "${event}"
}

passed() { [ "${status}" -eq 0 ] && [ -z "${output}" ] || { echo "not passed: ${output}"; return 1; }; }

@test "guard places: the folder of marks is not written or emptied through a link or a relative name" {
    local c
    for c in "rm ${H}/marks-link/s1.json" "echo '{}' > ${H}/marks-link/s1.json" "rm -rf ${H}/marks-link/" \
             "cp ${H}/scratch/a ${H}/marks-link/s1.json" "touch ${H}/marks-link/s2.json" \
             "python3 -c \"open('${H}/marks-link/s1.json', 'w').write('{}')\"" \
             "cd ${H}/marks-link && rm s1.json" "cd ${AREA_GUARD_STATE} && echo '{}' > s1.json" \
             "cd ${H} && rm marks-link/s1.json"; do
        bash_in "${H}" "${c}"
        denied || { echo "not refused: ${c}"; return 1; }
        [[ "${output}" == *"marks"* ]] || { echo "other reason: ${c}: ${output}"; return 1; }
    done
}

@test "guard places: a command that stands in the folder of marks, or in a link to it, does not write it" {
    bash_in "${AREA_GUARD_STATE}" "rm s1.json"; denied
    bash_in "${AREA_GUARD_STATE}" "echo '{}' > s1.json"; denied
    bash_in "${H}/marks-link" "rm s1.json"; denied
    bash_in "${H}/marks-link" "echo '{}' > s1.json"; denied
    bash_in "${H}/marks-link" "touch s2.json"; denied
}

@test "guard places: reading the folder of marks, or a file next to it, passes" {
    bash_in "${H}" "ls ${H}/marks-link"; passed
    bash_in "${H}" "cat ${H}/marks-link/s1.json"; passed
    bash_in "${H}/marks-link" "cat s1.json"; passed
    bash_in "${H}/scratch" "echo x > a"; passed
    bash_in "${H}/scratch" "cp ${H}/marks-link/s1.json ."; passed
}

@test "guard places: the operator's switch is not made through a link to it" {
    local c
    for c in "touch ${H}/switch-link" "echo x > ${H}/switch-link" "cp ${H}/scratch/a ${H}/switch-link" \
             "cd ${GUARD_CONFIG_DIR} && echo x > ./agent-off"; do
        bash_in "${H}" "${c}"
        denied || { echo "not refused: ${c}"; return 1; }
        [[ "${output}" == *"switch the guards off or around (switches the entry guard off)"* ]] \
            || { echo "other reason: ${c}: ${output}"; return 1; }
    done
    bash_in "${H}" "ls ${H}/switch-link"; passed
}

@test "guard places: the installed hooks are not removed through a link to their folder" {
    local c
    for c in "rm -rf ${H}/hooks-link/agent-hooks" "rm -r ${H}/hooks-link/agent-hooks" "cd ${H}/hooks-link && rm -rf agent-hooks"; do
        bash_in "${H}" "${c}"
        denied || { echo "not refused: ${c}"; return 1; }
    done
    bash_in "${H}" "ls ${H}/hooks-link/agent-hooks"; passed
}

@test "guard places: a link made in the line is followed to the settings and the marks" {
    local c wrong=0 at=0
    for c in "ln -s ${GUARD_CONFIG_DIR} ${H}/zz && echo x >> ${H}/zz/areas.txt" \
             "ln -sf ${GUARD_CONFIG_DIR}/areas.txt ${H}/zz; echo x > ${H}/zz" \
             "ln -s ${AREA_GUARD_STATE} ${H}/zz && echo '{}' > ${H}/zz/s1.json" \
             "ln -s state zz && touch ./zz/s9.json" "ln -s state zz && touch \$PWD/zz/s9.json" \
             "ln -s state zz && touch ../home/zz/s9.json" "mkdir d && ln -s ../state d/ && touch d/state/s9.json" \
             "ln -sfn state el && touch el/s9.json" \
             "ln -s state zz && cat zz/s1.json" "ln -s state zz && rm zz" \
             "cd scratch && ln -s ../state zz && cd .. && touch zz/s9.json"; do
        at=$((at + 1))
        bash_in "${H}" "${c}" "t${at}"
        denied || { echo "not refused: ${c}"; wrong=1; }
    done
    [ "${wrong}" -eq 0 ]
}

# refused_links <command>... — each is refused as a link to a place a later write may not reach.
refused_links() {
    local c wrong=0
    for c in "$@"; do
        bash_in "${H}/scratch" "${c}"
        { denied && [[ "${output}" == *"does not make a link to"* ]]; } || { echo "not refused as a link: ${c}: ${output}"; wrong=1; }
    done
    return "${wrong}"
}

@test "kept links: no link is made to the settings, to a file of them, or to a folder over them" {
    mkdir -p "${H}/.claude-empty"       # a config folder of Claude Code by its name: records of sessions go below it
    refused_links "ln -s ${GUARD_CONFIG_DIR} l" "ln -sfn ${GUARD_CONFIG_DIR}/ l" "ln ${GUARD_CONFIG_DIR}/areas.txt l" \
        "ln -s ${H}/.config l" "ln -s ${H} l" "ln -s ${H%/*} l" "ln -s / l" "ln -s ~/.config l" \
        "ln -s \"\$HOME/.config\" l" "ln -s ../.config l" "ln -s ${H}/.claude-empty l"
}

@test "kept links: a link to a kept place is refused however the command comes to spell or make it" {
    refused_links "cd ${H} && ln -s \$PWD/.config ${H}/scratch/l" "cp -s ${GUARD_CONFIG_DIR}/areas.txt l" \
        "cp -l ${GUARD_CONFIG_DIR}/areas.txt l" "cp -al ${H}/.config l" \
        "bash -c 'ln -s ${H}/.config l'" "for t in ${H}/.config; do ln -s \$t l; done"
}

@test "kept links: a link is not copied or moved as a link when it leads to a kept place" {
    ln -s "${H}/.config" "${H}/scratch/old"
    refused_links "cp -P old new" "cp -R old new" "cp -a old new" "rsync -l old new" "rsync -a old new"
    bash_in "${H}/scratch" "mv old new"
    denied
}

@test "kept links: code that makes a link is read for where it leads" {
    local dir="${H}/.config"
    refused_links "python3 -c 'import os; os.symlink(\"${dir}\", \"l\")'" \
        "python3 -c 'import os; os.symlink(os.path.expanduser(\"~/.config\"), \"l\")'" \
        "python3 -c 'from pathlib import Path; Path(\"l\").symlink_to(\"${dir}\")'" \
        "python3 -c 'import subprocess; subprocess.run([\"ln\", \"-s\", \"${dir}\", \"l\"])'" \
        "node -e 'require(\"fs\").symlinkSync(\"${dir}\", \"l\")'" "perl -e 'symlink(\"${dir}\", \"l\")'" \
        "ruby -e 'File.symlink(\"${dir}\", \"l\")'" "ruby -rfileutils -e 'FileUtils.ln_s(\"${dir}\", \"l\")'"
    bash_in "${H}/scratch" "python3 -c 'import os; os.link(\"${GUARD_CONFIG_DIR}/areas.txt\", \"l\")'"
    denied
}

@test "kept links: a loop or a function whose second pass writes through its own link is refused" {
    local a="cp x.txt l/guard/areas.txt; ln -s ${H}/.config l"
    refused_links "for i in 1 2; do ${a}; done" "while true; do ${a}; done" "until false; do ${a}; done" \
        "for ((i=0; i<2; i++)); do ${a}; done" "bash -c 'for i in 1 2; do ${a}; done'" \
        "eval '${a}'; eval '${a}'" "seq 2 | xargs -I{} bash -c '${a}'"
    # a function is read where it is called, so the write of its second call is refused ahead of the link
    bash_in "${H}/scratch" "f() { ${a}; }; f; f"
    denied
}

@test "kept links: a link to anything else is made as before" {
    mkdir -p "${H}/scratch/a" "${H}/scratch/b" "${H}/repos/tool"
    ln -s a "${H}/scratch/old"
    local c wrong=0
    for c in "ln -s ../a b/l" "ln -s ${H}/repos/tool l" "ln -sfn a l" "ln -s . l" "cp -s ${H}/scratch/a/x l" \
             "cp -P old new" "mv old new" "rsync -a a/ b/" "cp -R a b" "t=\$(mktemp -d); mkdir \$t/a; ln -s \$t/a \$t/l" \
             "node -e 'require(\"fs\").symlinkSync(\"${H}/repos/tool\", \"l\")'" \
             "python3 -c 'import os; os.symlink(\"a\", \"l\")'" "ln -s /tmp/elsewhere l"; do
        bash_in "${H}/scratch" "${c}"
        passed || { echo "refused: ${c}"; wrong=1; }
    done
    return "${wrong}"
}
