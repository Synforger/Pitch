#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard.py — which places the look after a call is given for what the call imports: of a
# module of the guard's own (its deployed clone, or a worktree git lists of it) only what can reach a call that writes,
# of any other module every path it hands to a call the guard does not know.

bats_require_minimum_version 1.5.0

load ../../_internal/helpers
load _internal/verdicts
load _internal/hand-after

setup() {
    hand_setup
    # the guard a machine runs from is where `~/.git-hooks/scripts` leads
    CLONE="${H}/tools/guard"
    git init -q "${CLONE}"
    mkdir -p "${CLONE}/scripts" "${H}/.git-hooks"
    ln -s "${CLONE}/scripts" "${H}/.git-hooks/scripts"
    git -C "${CLONE}" -c user.email="${ALLOWED_EMAIL}" -c user.name=t commit -qm one --allow-empty
    git -C "${CLONE}" worktree add -q "${H}/tools/guard-work" -b work
    WRITTEN="${H}/written"
}

# module <folder> — writes into the folder a module that holds text shaped as paths and writes in the ways a module
# does, and the module it hands some of that text to. The text stands below `/usr`, which is there: a path with no
# folder on its way but `/` is no place at all (after-places.bats).
module() {
    mkdir -p "$1"
    printf 'def keep(found, text):\n    found.append(text)\n' > "$1/holder.py"
    cat > "$1/noisy.py" <<EOF
import shutil
import sqlite3
import zipfile

import holder

FOUND = []
TABLE = ("/usr/table/of/programs", "/usr/after/the/host")
for each in TABLE:
    FOUND.append(each)
    holder.keep(FOUND, each)


def save(path):
    open(path, "w").write("x")


def go(source):
    open("${WRITTEN}/opened", "w").write("x")
    shutil.copy(source, "${WRITTEN}/copied")
    save("${WRITTEN}/handed")
    sqlite3.connect("${WRITTEN}/library")
    zipfile.ZipFile(source).extractall("${WRITTEN}/unpacked")
EOF
}

# places <folder> <code> — the places the look is given for a Python that stands in the folder and runs the code.
places() {
    looked "cd $1 && python3 -c '$2'"
}

# looked <command> — the places the look is given for the command.
looked() {
    local event command
    command="$1"
    rm -rf "${AREA_GUARD_STATE}/area-writes/expected"
    event="$(jq -n --arg x "${command}" --arg c "${OUT}" \
        '{session_id: "s1", tool_name: "Bash", tool_input: {command: $x}, cwd: $c, tool_use_id: "toolu_1",
          hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
    passed || return 1
    output="$(jq -r 'select(.places) | .places[][0] // empty' "${AREA_GUARD_STATE}"/area-writes/expected/*)"
}

# has <path> / has_not <path> — whether the places of the last `places` hold it.
has() { grep -qxF "$1" <<< "${output}" || { echo "not a place: $1 in: ${output}"; return 1; }; }
has_not() { ! grep -qxF "$1" <<< "${output}" || { echo "a place: $1 in: ${output}"; return 1; }; }

@test "imported places: of a module of the guard's clone or worktree, only what can reach a call that writes" {
    local tree name
    for tree in "${CLONE}" "${H}/tools/guard-work"; do
        module "${tree}/mods"
        places "${tree}/mods" 'import noisy' || return 1
        has_not /usr/table/of/programs || return 1
        has_not /usr/after/the/host || return 1
        for name in opened copied handed library unpacked; do
            has "${WRITTEN}/${name}" || return 1
        done
    done
}

@test "imported places: a script the command runs is given of the guard's modules what a Python call is" {
    module "${CLONE}/mods"
    # as the doctor does: the links to the script are followed in a loop, and its Python file is named under the folder
    # the loop ends in, which no reading of imports ahead of the places tells
    cat > "${CLONE}/mods/run.sh" <<'SH'
src="${BASH_SOURCE[0]}"
while [ -L "${src}" ]; do
    src="$(readlink "${src}")"
done
HERE="$(cd -P "$(dirname "${src}")" && pwd)"
python3 "${HERE}/use.py"
SH
    printf 'import noisy\n' > "${CLONE}/mods/use.py"
    looked "cd ${CLONE}/mods && bash run.sh" || return 1
    has_not /usr/table/of/programs || return 1
    has_not /usr/after/the/host || return 1
    has "${WRITTEN}/opened"
}

@test "imported places: a module of any other folder is read as before, one shaped as a worktree among them" {
    module "${H}/repos/other/mods"
    places "${H}/repos/other/mods" 'import noisy' || return 1
    has /usr/table/of/programs || return 1
    # a `.git` file that leads into the clone, of a folder git does not list as its worktree
    module "${H}/repos/shaped/mods"
    printf 'gitdir: %s\n' "${CLONE}/.git/worktrees/guard-work" > "${H}/repos/shaped/.git"
    places "${H}/repos/shaped/mods" 'import noisy' || return 1
    has /usr/table/of/programs || return 1
    has "${WRITTEN}/opened"
}

@test "imported places: a module that hands on a call that writes is read whole" {
    mkdir -p "${CLONE}/mods"
    printf 'import shutil\nBY_NAME = {"c": shutil.copy}\nFOUND = []\nFOUND.append("/usr/table/of/programs")\n' \
        > "${CLONE}/mods/handing.py"
    places "${CLONE}/mods" 'import handing' || return 1
    has /usr/table/of/programs
}

@test "imported places: the code of the call itself in the guard's clone is read as before" {
    module "${CLONE}/mods"
    places "${CLONE}/mods" 'import holder, noisy; holder.keep([], "/usr/said/by/the/call")' || return 1
    has /usr/said/by/the/call || return 1
    has_not /usr/after/the/host
}

@test "imported places: what the call writes by its own code, on the line or from a file of the guard, is a place" {
    local writes tree name
    tree="${H}/tools/guard-work"
    mkdir -p "${tree}/mods"
    writes="import shutil
open(\"${WRITTEN}/opened\", \"w\").write(\"x\")
shutil.copy(\"in\", \"${WRITTEN}/copied\")
def save(path):
    open(path, \"w\").write(\"x\")
save(\"${WRITTEN}/handed\")"
    places "${tree}/mods" "${writes}" || return 1
    for name in opened copied handed; do
        has "${WRITTEN}/${name}" || return 1
    done
    printf '%s\n' "${writes}" > "${tree}/mods/run.py"
    rm -rf "${AREA_GUARD_STATE}/area-writes/expected"
    run hook_entry "${HOOK}" <<< "$(jq -n --arg x "cd ${tree}/mods && python3 run.py" --arg c "${OUT}" \
        '{session_id: "s1", tool_name: "Bash", tool_input: {command: $x}, cwd: $c, tool_use_id: "toolu_1",
          hook_event_name: "PreToolUse"}')"
    passed || return 1
    output="$(jq -r 'select(.places) | .places[][0] // empty' "${AREA_GUARD_STATE}"/area-writes/expected/*)"
    for name in opened copied handed; do
        has "${WRITTEN}/${name}" || return 1
    done
}
