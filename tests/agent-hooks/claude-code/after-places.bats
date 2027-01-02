#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard.py — the places the look after a call is handed (written_places): a string misread
# as a path under `/` that is not there gives none, and so the look does not walk `/`.
#
# Nothing here is run: the guard is asked for the places of a command line.

load ../../_internal/helpers

# reading the doctor and the scripts it runs takes seconds of its own
BATS_TEST_TIMEOUT=60

setup() {
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    export HOME="${H}"
    export GUARD_CONFIG_DIR="${H}/.config/guard"
    export AREA_GUARD_STATE="${H}/state"
    mkdir -p "${GUARD_CONFIG_DIR}" "${AREA_GUARD_STATE}" "${H}/work/src"
    printf 'tar -C / -xf a.tar\n' > "${H}/work/root.sh"
    printf 'bash root.sh\n' > "${H}/work/nest.sh"
    [ ! -w / ] || skip "this user writes /, where every place is kept"
}

# places <cwd> <command> [as-root] — a line for each place: `ROOT`, `MISSING <path>` for one nothing on the way to
# which is there but `/`, else `place <path>`; `unsaid` for a place the command does not say. With `as-root`, asked
# as a user who writes `/`.
places() {
    run python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "$@" <<'PY'
import importlib.util
import os
import sys
from pathlib import Path

hooks = Path(sys.argv[1])
sys.path.insert(0, str(hooks))
spec = importlib.util.spec_from_file_location("area_guard", hooks / "area-guard.py")
guard = importlib.util.module_from_spec(spec)
sys.modules["area_guard"] = guard
spec.loader.exec_module(guard)
if sys.argv[4:] == ["as-root"]:
    guard.os.access = lambda path, mode: True
for place, _ in guard.written_places("Bash", {"command": sys.argv[3]}, sys.argv[2], []):
    if place is None:
        print("unsaid")
    elif str(place) == "/":
        print("ROOT")
    elif guard.only_below_root(place) and not os.path.lexists(place):
        print(f"MISSING {place}")
    else:
        print(f"place {place}")
PY
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
}

# says <command> <line> — the places of the command, run in the work folder, hold a line that matches.
says() {
    places "${H}/work" "$1"
    grep -qx -- "$2" <<< "${output}" || { echo "no '$2' for: $1: ${output}"; return 1; }
}

@test "after places: the doctor's call gives no place under a top name that is not there, nor / itself" {
    places "${GUARD_ROOT}" 'bash scripts/doctor.sh 2>&1 | tail -14'
    [[ "${output}" == *"place /"* ]]
    ! grep -E '^(ROOT|MISSING)' <<< "${output}"
}

@test "after places: a path under a top name that is not there is not looked at" {
    places "${H}/work" 'echo a > /guard-no-such-name/x'
    [[ "${output}" != *"guard-no-such-name"* ]] || { echo "${output}"; false; }
}

@test "after places: a path with a folder on the way to it is looked at as before" {
    local name
    for name in /tmp/guard-no-such/x /opt/guard-no-such /usr/guard-no-such/x; do
        places "${H}/work" "echo a > ${name}"
        [[ "${output}" == *"${name##*/}"* ]] || { echo "not looked at: ${name}: ${output}"; false; }
    done
}

@test "after places: / stays where a word of the command or of its scripts names it" {
    local command
    for command in 'tar -C / -xf a.tar' 'tar -C/ -xf a.tar' 'tar --directory=/ -xf a.tar' 'cp -R src/. /' \
        'D=/; tar -C "$D" -xf a.tar' 'cd / && tar -xf a.tar' 'bash root.sh' 'bash nest.sh'; do
        says "${command}" ROOT
    done
}

@test "after places: / stays where a command line code runs names it" {
    says "python3 -c 'import subprocess; subprocess.run([\"tar\", \"-C\", \"/\", \"-xf\", \"a.tar\"])'" ROOT
    says "python3 -c 'import os; os.system(\"cd / && tar -xf a.tar\")'" ROOT
}

@test "after places: / stays where a variable takes it as its default" {
    says 'tar -C "${D:-/}" -xf a.tar' ROOT
    says 'tar -C "${D-/}" -xf a.tar' ROOT
    # `:=` assigns: the word that holds it is a place no one says, and a later word reads the value.
    says ': "${D:=/}"; tar -C "$D" -xf a.tar' ROOT
}

@test "after places: / stays where a command line another language's code runs hands it to a program" {
    says "node -e 'require(\"child_process\").execSync(\"tar -C / -xf a.tar\")'" ROOT
    says "ruby -e 'system(\"tar -C / -xf a.tar\")'" ROOT
    says "node -e 'require(\"child_process\").execSync(\"cp -R src/. /\")'" ROOT
    says "node -e 'require(\"child_process\").execSync(\"cd / && tar -xf a.tar\")'" ROOT
    says "ruby -e '\`tar --directory=/ -xf a.tar\`'" ROOT
    places "${H}/work" "node -e 'console.log(\"x\".replace(/ \\/ /g, \"-\"), \"0 documents / \")'"
    [[ "${output}" != *ROOT* ]] || { echo "a pattern and a label kept /: ${output}"; false; }
}

@test "after places: a command that runs something as another user keeps the places" {
    local command
    for command in 'sudo mkdir /guard-no-such-name && echo a > /guard-no-such-name/x' \
        'echo a | sudo tee /guard-no-such-name/x' \
        "python3 -c 'import subprocess; subprocess.run([\"sudo\", \"tee\", \"/guard-no-such-name/x\"])'" \
        "node -e 'require(\"child_process\").execSync(\"echo a | sudo tee /guard-no-such-name/x\")'" \
        "osascript -e 'do shell script \"echo a > /guard-no-such-name/x\" with administrator privileges'"; do
        places "${H}/work" "${command}"
        [[ "${output}" == *"guard-no-such-name"* ]] || { echo "not looked at: ${command}: ${output}"; false; }
    done
}

@test "after places: code a shell script hands on keeps / and the places as code on the line does" {
    printf 'python3 - <<EOF\nimport subprocess\nsubprocess.run(["tar", "-C", "/", "-xf", "a.tar"])\nEOF\n' \
        > "${H}/work/pyroot.sh"
    printf 'bash pyroot.sh\n' > "${H}/work/nest-py.sh"
    printf 'python3 - <<EOF\nimport subprocess\nsubprocess.run(["sudo", "tee", "/guard-no-such-name/x"])\nEOF\n' \
        > "${H}/work/pysudo.sh"
    printf 'node -e "require(\\"child_process\\").execSync(\\"echo a | sudo tee /guard-no-such-name/x\\")"\n' \
        > "${H}/work/nodesudo.sh"
    says 'bash pyroot.sh' ROOT
    says 'bash nest-py.sh' ROOT
    local script
    for script in pysudo.sh nodesudo.sh; do
        places "${H}/work" "bash ${script}"
        [[ "${output}" == *"guard-no-such-name"* ]] || { echo "not looked at: ${script}: ${output}"; false; }
    done
}

@test "after places: where this user writes /, every place is kept" {
    places "${H}/work" 'echo a > /guard-no-such-name/x' as-root
    [[ "${output}" == *"MISSING /guard-no-such-name/x"* ]] || { echo "${output}"; false; }
}
