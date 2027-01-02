#!/usr/bin/env bats
# bats file_tags=hook
# The check after a call that left a mark, for a script that joins names onto a folder it is handed as an argument.

load ../../_internal/helpers
load _internal/area-writes-after-call

# the places are kept, and looked at, where `hand-writes.txt` says `tell`
setup() {
    after_call_setup
    printf 'tell\n' > "${GUARD_CONFIG_DIR}/hand-writes.txt"
}

# looked — the places kept for the look after the call, one a line; `not said` for one the call does not say.
looked() {
    head -n 1 "${H}/state/area-writes/expected/s1_toolu_1" | jq -r '.places[] | .[0] // "not said"'
}

# loads_from_folder — a script that loads a module from the folder it is handed, and writes where it does not say.
loads_from_folder() {
    cat > "${TOOL}/load.py" <<'PY'
import importlib.util
import sys

root = sys.argv[1]
sys.path[:0] = [root + "/hooks", root + "/_common"]
spec = importlib.util.spec_from_file_location("loaded", root + "/hooks/loaded.py")
module = importlib.util.module_from_spec(spec)
sys.modules["loaded"] = module
spec.loader.exec_module(module)
for name in ("one", "two"):
    setattr(module, name, getattr(module, name))
PY
}

@test "after-call: what a script joins onto the folder it is handed is looked at under that folder" {
    loads_from_folder
    mkdir -p "${H}/out/base"
    CWD="${H}/org/team" before "nice -n 19 python3 -B ${TOOL}/load.py ${H}/out/base 2>/dev/null | head -2"
    passed
    run looked
    local place
    for place in hooks _common hooks/loaded.py; do
        grep -qx "${H}/out/base/${place}" <<< "${output}" || { echo "not looked at: ${place}: ${output}"; false; }
    done
    ! grep -qE '^/(hooks|_common)' <<< "${output}" || { echo "right under /: ${output}"; false; }
}

@test "after-call: a folder the line does not hand a script is a place not said, and no name right under / is looked at" {
    loads_from_folder
    printf '%s\n' 'import sys' 'root = sys.argv[2]' 'out = open(root + "/_common", "w")' > "${TOOL}/second.py"
    printf '%s\n' 'import sys' 'root = sys.argv[1]' 'root += "/_common"' 'out = open(root, "w")' > "${TOOL}/augment.py"
    local command
    for command in "python3 ${TOOL}/load.py" 'python3 '"${TOOL}"'/load.py "$(cat where)"' \
                   'python3 '"${TOOL}"'/load.py "$NOWHERE"' "python3 ${TOOL}/second.py ${H}/out" \
                   "python3 ${TOOL}/augment.py" "find ${H}/out -maxdepth 0 -exec python3 ${TOOL}/second.py a {} \\;" \
                   "python3 ${TOOL}/second.py a ${H}/ou*" "python3 ${TOOL}/second.py a {${H}/out,${H}/org}"; do
        CWD="${H}/org/team" before "${command}"
        passed
        run looked
        grep -qx "not said" <<< "${output}" || { echo "no place left unsaid: ${command}: ${output}"; false; }
        ! grep -qE '^/(hooks|_common)' <<< "${output}" || { echo "right under /: ${command}: ${output}"; false; }
    done
}

# the string has a folder that is there on its way: one that has none can be no place (after-places.bats)
@test "after-call: a string added where the guard composes no path of the sum stays looked at" {
    printf '%s\n' 'import sys' 'def main(words):' '    open(words[1] + "/usr/_common", "w")' 'main(sys.argv)' > "${TOOL}/main.py"
    printf '%s\n' 'import sys' 'sys.argv.pop(1)' 'root = sys.argv[1]' 'out = open(root + "/usr/_common", "w")' \
        > "${TOOL}/popped.py"
    printf '%s\n' 'import sys' 'found = sys.argv[1:] + ["/usr/_common"]' 'for each in found:' \
        '    getattr(open(each, "w"), "write")("")' > "${TOOL}/listed.py"
    printf '%s\n' 'import sys' 'pair = sys.argv[1] + ":" + "/usr/_common"' 'getattr(open(pair, "w"), "write")("")' \
        > "${TOOL}/pair.py"
    # a module the script imports reads the script's words, which are not handed to it by themselves
    printf '%s\n' 'import sys' 'def save():' '    open(sys.argv[1] + "/usr/_common", "w")' > "${TOOL}/keeper.py"
    printf '%s\n' 'import keeper' 'keeper.save()' > "${TOOL}/imports.py"
    # the folder of the script is no word it is handed
    printf '%s\n' 'import os' 'import sys' 'out = open(os.path.dirname(sys.argv[0]) + "/usr/_common", "w")' \
        > "${TOOL}/beside.py"
    local name
    for name in main popped listed pair imports beside; do
        CWD="${H}/org/team" before "python3 ${TOOL}/${name}.py ${H}/out ${H}/out"
        passed
        run looked
        grep -qx "/usr/_common" <<< "${output}" || { echo "no longer looked at: ${name}: ${output}"; false; }
    done
}

@test "after-call: a string added to a handed word is still looked at where a folder on its way is there, whoever writes it" {
    local place command
    place="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/elsewhere/out.txt"
    mkdir -p "$(dirname "${place}")"
    printf '%s\n' 'import sys' 'root = sys.argv[1]' "open(root + \"${place}\", \"w\")" > "${TOOL}/join.py"
    printf '%s\n' "echo kept > ${place}" > "${TOOL}/write.sh"
    printf '%s\n' 'python3 join.py "$1"' "echo kept > ${place}" > "${TOOL}/both.sh"
    printf '%s\n' "open(F, '>', '${place}'); print F 'kept';" > "${TOOL}/write.pl"
    printf '%s\n' "File.write('${place}', 'kept')" > "${TOOL}/write.rb"
    printf '%s\n' 'import subprocess' "subprocess.run(\"echo kept > ${place}\", shell=True)" > "${TOOL}/sub.py"
    cat "${TOOL}/join.py" "${TOOL}/sub.py" > "${TOOL}/same.py"
    for command in "python3 join.py ${H}/out; bash write.sh" "bash both.sh ${H}/out" \
                   "python3 join.py ${H}/out; perl write.pl" "python3 join.py ${H}/out; ruby write.rb" \
                   "python3 join.py ${H}/out; python3 sub.py" "python3 same.py ${H}/out" \
                   'python3 join.py "$NOWHERE"'; do
        before "${command}"
        passed
        run looked
        grep -qxF "${place}" <<< "${output}" || { echo "no longer looked at: ${command}: ${output}"; false; }
    done
}

@test "after-call: a path a script also spells by itself is still looked at" {
    printf '%s\n' 'import sys' 'root = sys.argv[1]' 'for name in ("a",):' \
        '    getattr(open(root + "/usr/_common", "w"), "write")(open("/usr/_common").read())' > "${TOOL}/both.py"
    CWD="${H}/org/team" before "python3 ${TOOL}/both.py ${H}/out"
    passed
    run looked
    grep -qx "/usr/_common" <<< "${output}"
    grep -qx "${H}/out/usr/_common" <<< "${output}"
}

@test "after-call: a word of the list a script leaves in the folder it is handed is told" {
    cat > "${TOOL}/leave.py" <<'PY'
import os
import sys
from pathlib import Path

root = sys.argv[1]
sys.modules["loaded"] = None
notes = Path("notes-dirty.txt").read_text()
getattr(Path(root + "/../../org/team/kept") / "notes.txt", "write_text")(notes)
PY
    # the folder the line hands is outside the area: only what the script joins onto it leads there
    mkdir -p "${H}/out/base" "${H}/org/team/kept"
    command="python3 leave.py ${H}/out/base"
    before "${command}"
    passed
    ran "${command}"
    after
    reported
    [[ "${output}" == *"org/team/kept/notes.txt"* ]]
}
