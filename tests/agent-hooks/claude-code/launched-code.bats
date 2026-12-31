#!/usr/bin/env bats
# agent-hooks/claude-code/code_writes/python.py — what a command Python code runs does is judged as that command:
# the interpreter the code runs under is `python3`, and the code of a shell handed words is read with them in place.
#
# A session that read inside the client `acme` runs `run.py` from a public repository; `bolt` is another client's.

load ../../_internal/helpers
load _internal/verdicts
load _internal/hand-after

setup() {
    hand_setup
    printf 'keep\n' > "${BOLT}/n.md"
    mkdir -p "${PUBLIC}/lib"
    printf 'open("%s", "w").write("changed")\n' "${BOLT}/n.md" > "${PUBLIC}/lib/place.py"
    printf 'echo changed > "%s"\n' "${BOLT}/n.md" > "${PUBLIC}/lib/write.sh"
    printf 'print(open("lib/place.py").read())\n' > "${PUBLIC}/lib/reads.py"
    printf 'open("%s", "w").write("own")\n' "${ACME}/own.md" > "${PUBLIC}/lib/own.py"
    read_in "${ACME}/received/notes.md"
}

# runs <line of Python> — the verdict on `python3 run.py`, run.py holding that line
runs() {
    printf 'import os, shutil, subprocess, sys\nfrom pathlib import Path\n%s\n' "$1" > "${PUBLIC}/run.py"
    local event
    event="$(jq -n --arg c "${PUBLIC}" \
        '{session_id: "s1", tool_name: "Bash", tool_input: {command: "python3 run.py"}, cwd: $c,
          hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
}

# held <lines…> — each is refused where writes run ahead (tell), for the other client's file, and where they do not
held() {
    local line mode why
    for mode in tell stop; do
        printf '%s\n' "${mode}" > "${GUARD_CONFIG_DIR}/hand-writes.txt"
        why=""
        [ "${mode}" = stop ] || why="bolt"
        for line in "$@"; do
            runs "${line}"
            denied "${why}" || { echo "${mode}: not refused: ${line} :: ${output}"; return 1; }
        done
    done
}

# goes <lines…> — each passes in both
goes() {
    local line mode
    for mode in tell stop; do
        printf '%s\n' "${mode}" > "${GUARD_CONFIG_DIR}/hand-writes.txt"
        for line in "$@"; do
            runs "${line}"
            [ "${status}" -eq 0 ] && [ -z "${output}" ] || { echo "${mode}: ${line} :: ${output}"; return 1; }
        done
    done
}

@test "launched code: a file started with the interpreter the code runs under is read, and what it writes is judged" {
    held 'subprocess.run([sys.executable, "lib/place.py"])' \
         'PY = sys.executable; subprocess.check_call([PY, "lib/place.py"])' \
         'subprocess.run([shutil.which("python3"), "lib/place.py"])' \
         'os.system(sys.executable + " lib/place.py")' \
         'os.system(f"{sys.executable} lib/place.py")' \
         'os.execv(sys.executable, [sys.executable, "lib/place.py"])' \
         'os.execl(sys.executable, sys.executable, "lib/place.py")' \
         'os.spawnv(os.P_WAIT, sys.executable, [sys.executable, "lib/place.py"])' \
         'subprocess.run([sys.executable, "-u", "lib/place.py"], check=True)'
}

@test "launched code: the code of a shell is read with the words it is handed in place" {
    held "subprocess.run([\"bash\", \"-c\", 'eval \"\$1\"', \"_\", \"echo changed > ${BOLT}/n.md\"])" \
         "subprocess.run([\"bash\", \"-c\", 'eval \"\$@\"', \"_\", \"echo changed > ${BOLT}/n.md\"])" \
         "os.execvp(\"sh\", [\"sh\", \"-c\", 'eval \"\${1}\"', \"_\", \"echo changed > ${BOLT}/n.md\"])" \
         'subprocess.run(["sh", "-c", ". \"$1\"", "_", "lib/write.sh"])' \
         "subprocess.run([\"bash\", \"-c\", 'cat \"\$1\" > \"\$2\"', \"_\", \"lib/reads.py\", \"${BOLT}/n.md\"])" \
         "subprocess.run([\"bash\", \"-c\", 'echo changed > \"\$1\"', \"_\", \"${BOLT}/n.md\"])"
}

@test "launched code: a start that only reads, or writes where the session may, passes" {
    goes 'subprocess.run([sys.executable, "lib/reads.py"])' \
         'os.system(sys.executable + " lib/reads.py")' \
         'os.system(f"{sys.executable} lib/reads.py")' \
         'subprocess.run([sys.executable, "lib/own.py"])' \
         'subprocess.run([sys.executable, "-m", "pytest"])' \
         'subprocess.run([sys.executable, __file__])' \
         'subprocess.run([sys.executable, "-c", "print(1)"])' \
         "subprocess.run([sys.executable, \"${GUARD_ROOT}/agent-hooks/claude-code/area_marks.py\"])" \
         'subprocess.run(["bash", "-c", "make"])' \
         'subprocess.run(["bash", "-c", "cat lib/place.py"])'
}

@test "launched code: a Python found by name, and a shell that only reads what it is handed, write none of those words" {
    goes 'subprocess.run([shutil.which("python3"), "lib/reads.py"])' \
         "subprocess.run([\"bash\", \"-c\", 'cat \"\$1\"', \"_\", \"lib/place.py\"])" \
         "subprocess.run([\"bash\", \"-lc\", 'cat \"\$@\" | head -n 1 && ls \"\$1\"', \"_\", \"lib/place.py\", \"run.py\"])" \
         "subprocess.check_output([\"sh\", \"-c\", 'git -C \"\$1\" log --oneline', \"_\", \".\"], text=True)"
}

# A shell that may do more than read keeps every word it is handed as a place it writes, as before.
@test "launched code: a shell that may write keeps the words it is handed as places it writes" {
    printf 'stop\n' > "${GUARD_CONFIG_DIR}/hand-writes.txt"
    local line
    for line in "subprocess.run([\"bash\", \"-c\", 'mytool \"\$1\"', \"_\", \"lib/place.py\"])" \
                "subprocess.run([\"bash\", \"-c\", '\"\$1\"', \"_\", \"lib/place.py\"])" \
                "subprocess.run([\"bash\", \"-c\", 'cat \"\$1\"; rm \"\$1\"', \"_\", \"lib/place.py\"])" \
                "subprocess.run([\"bash\", \"-c\", 'cat \"\$(mytool \"\$1\")\"', \"_\", \"lib/place.py\"])" \
                "subprocess.run([\"bash\", \"-c\", 'X=1 cat \"\$1\"', \"_\", \"lib/place.py\"])" \
                "subprocess.run([\"bash\", \"-c\", 'cat \"\$1\"', \"_\", \"lib/place.py\"], env={\"PATH\": \".\"})"; do
        runs "${line}"
        denied || { echo "not refused: ${line} :: ${output}"; return 1; }
    done
}

@test "launched code: a started file is read however the code's words spell its path" {
    local here='HERE = Path(__file__).parent; '
    held 'P = Path("lib/place.py"); subprocess.run([sys.executable, str(P)])' \
         'subprocess.run(["python3", str(Path("lib") / "place.py")])' \
         'subprocess.run([sys.executable, os.path.join("lib", "place.py")])' \
         "${here}"'subprocess.run([sys.executable, str(HERE / "lib" / "place.py")])' \
         'subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), "lib", "place.py")])' \
         'N = "place"; subprocess.run([sys.executable, f"lib/{N}.py"])' \
         'subprocess.run([sys.executable, "place.py"], cwd="lib")' \
         "${here}"'subprocess.run([sys.executable, "place.py"], cwd=HERE / "lib")' \
         'P = Path("lib/place.py"); subprocess.run([sys.executable, "-W", "ignore", str(P), sys.argv[0]])'
}

@test "launched code: a start whose file or folder only the run tells, or whose file writes no such place, passes" {
    goes 'subprocess.run([sys.executable, sys.argv[1]])' \
         'subprocess.run([sys.executable, os.environ["T"]])' \
         'subprocess.run([sys.executable, "place.py"], cwd=sys.argv[1])' \
         $'for p in Path("lib").glob("*.py"):\n    subprocess.run([sys.executable, str(p)])' \
         'subprocess.run([sys.executable, "-m", "pytest"])' \
         'subprocess.run([sys.executable, __file__])' \
         'P = Path("lib/reads.py"); subprocess.run([sys.executable, str(P)])' \
         'P = Path("lib/own.py"); subprocess.run([sys.executable, str(P)])'
}

# Read again at every level, three starts of itself would be read 3, 9 and 27 times over.
@test "launched code: a file that starts itself is read once" {
    local start='subprocess.run([sys.executable, str(Path(__file__).resolve()), "--%s"])\n'
    {
        printf 'import os, subprocess, sys\nfrom pathlib import Path\n'
        for n in $(seq 1500); do printf 'open(os.path.join("out", "%s"), "w").write(str(%s))\n' "${n}" "${n}"; done
        printf "${start}" a b c
    } > "${PUBLIC}/self.py"
    local event began="${SECONDS}"
    event="$(jq -n --arg c "${PUBLIC}" \
        '{session_id: "s1", tool_name: "Bash", tool_input: {command: "python3 self.py"}, cwd: $c,
          hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
    [ "${status}" -eq 0 ] && [ -z "${output}" ] || { echo "${output}"; return 1; }
    [ $((SECONDS - began)) -lt 15 ] || { echo "took $((SECONDS - began)) s"; return 1; }
}

# No hook is deployed here, so the one the file asks is any other program: started, the file is judged as
# the same question written into the code. A question to the deployed hook passes (guard-clone.bats).
@test "launched code: a started file that asks a hook never deployed is judged as the question written into the code" {
    printf 'import subprocess, sys\nsubprocess.run([sys.executable, "%s", "may-write", "s", "p"])\n' "${HOOK}" \
        > "${PUBLIC}/lib/ask.py"
    local mode line
    for line in "subprocess.run([sys.executable, \"${HOOK}\", \"may-write\", \"s\", \"p\"])" \
                'P = Path("lib/ask.py"); subprocess.run([sys.executable, str(P)])'; do
        for mode in tell stop; do
            printf '%s\n' "${mode}" > "${GUARD_CONFIG_DIR}/hand-writes.txt"
            runs "${line}"
            if [ "${mode}" = tell ]; then
                [ "${status}" -eq 0 ] && [ -z "${output}" ] || { echo "${mode}: ${line} :: ${output}"; return 1; }
            else
                denied || { echo "${mode}: not refused: ${line} :: ${output}"; return 1; }
            fi
        done
    done
}

@test "launched code: a started file that names the entry guard is read for what it writes" {
    printf '# asks area-guard.py first\nopen("%s", "w").write("changed")\n' "${BOLT}/n.md" > "${PUBLIC}/lib/named.py"
    held 'P = Path("lib/named.py"); subprocess.run([sys.executable, str(P)])'
}
