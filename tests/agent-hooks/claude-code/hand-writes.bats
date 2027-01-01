#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard.py + hand_writes.py — hand-writes.txt: `stop` (or no file) refuses every write
# a marked session may not make before the call; `tell` refuses only what cannot be taken back, and hands every
# other write to the check after the call.
#
# A throwaway HOME holds a company with two clients (`a` and `b`), a common folder, a repository in no area that
# publishes outside, and a folder in no area. The check after the call (hand_after) and the record of files left
# where they do not belong (left_outside) are stood in for: what the guard hands the first is written to
# ${EXPECTS}, and the second answers from ${LEFT}.

load ../../_internal/helpers
load _internal/verdicts

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"

setup() {
    setup_words
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    A="${H}/org/clients/a"
    B="${H}/org/clients/b"
    COMMON="${H}/org/common"
    REPO="${H}/repos/tool"
    SCRATCH="${H}/scratch"
    mkdir -p "${A}/plain" "${B}/plain" "${COMMON}" "${REPO}" "${SCRATCH}" "${GUARD_CONFIG_DIR}"
    printf 'the harbour crane waits for the green signal before noon\n' > "${A}/memo.md"
    printf 'the loading bay opens once the second bell has rung\n' > "${B}/memo.md"
    printf 'old\n' > "${A}/plain/old.txt"
    printf 'old\n' > "${REPO}/old.txt"
    printf 'plain\n' > "${SCRATCH}/plain.txt"

    export HOME="${H}"
    export AREA_GUARD_STATE="${H}/state"
    export GUARD_CORPUS_MAX_AGE=0
    export ANON_TRUTH_PATH="${H}/.config/anon-words/master.txt"
    mkdir -p "${H}/.config/anon-words"
    cp "${ANON_WORDS_FILE}" "${ANON_TRUTH_PATH}"
    unset GIT_CONFIG_GLOBAL GUARD_WORK_FOLDER PWA_SID TEAM
    printf 'company ~/org\na ~/org/clients/a\nb ~/org/clients/b\n' > "${GUARD_CONFIG_DIR}/areas.txt"
    printf '* outside\n' > "${GUARD_CONFIG_DIR}/destinations.txt"
    # The machine's git hooks: a commit is judged by where it goes only where the global hooksPath holds one.
    mkdir -p "${H}/hooks"
    printf '#!/bin/sh\n' > "${H}/hooks/pre-push"
    printf '[core]\n\thooksPath = %s\n' "${H}/hooks" > "${H}/.gitconfig"
    git init -q "${REPO}"
    git -C "${REPO}" remote add origin git@github.com:me/public-tool.git
    seed_visibility me/public-tool public
    stand_ins
}

stand_ins() {
    export EXPECTS="${BATS_TEST_TMPDIR}/expects.jsonl" LEFT="${BATS_TEST_TMPDIR}/left.json"
    printf '{}' > "${LEFT}"
    mkdir -p "${BATS_TEST_TMPDIR}/stand-ins"
    cat > "${BATS_TEST_TMPDIR}/stand-ins/sitecustomize.py" <<'PYTHON'
import json
import os
import sys
import types


def expect(session, tool_use_id, places, marks, *, cwd=None, command=None, before=(), outside=None):
    record = {"session": session, "call": tool_use_id, "marks": sorted(marks), "cwd": cwd, "command": command,
              "before": sorted(before),
              "places": [[None if path is None else str(path), deep] for path, deep in places]}
    with open(os.environ["EXPECTS"], "a") as out:
        out.write(json.dumps(record) + "\n")


def entry(path):
    with open(os.environ["LEFT"]) as kept:
        return json.load(kept).get(str(path))


def own(path, session):
    found = entry(path)
    return found is not None and found["session"] == session


def remedy(found):
    return "remove it"


for name, members in (("hand_after", {"expect": expect}),
                      ("left_outside", {"empty": lambda: False, "entry": entry, "own": own,
                                        "remedy": remedy})):
    module = types.ModuleType(name)
    module.__dict__.update(members)
    sys.modules[name] = module
PYTHON
    export PYTHONPATH="${BATS_TEST_TMPDIR}/stand-ins"
}

mode() { printf '%s\n' "$1" > "${GUARD_CONFIG_DIR}/hand-writes.txt"; }

# call <session> <tool> <tool_input json> — run the hook on one tool call from the folder in no area.
call() {
    local event
    event="$(jq -n --arg s "$1" --arg t "$2" --argjson i "$3" --arg c "${SCRATCH}" \
        '{session_id: $s, tool_name: $t, tool_input: $i, cwd: $c, tool_use_id: "toolu_1", hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
}
write() { call "$1" Write "$(jq -n --arg f "$2" --arg c "${3:-x}" '{file_path: $f, content: $c}')"; }
edit() { call "$1" Edit "$(jq -n --arg f "$2" '{file_path: $f, old_string: "old", new_string: "new"}')"; }
shell() { call "$1" Bash "$(jq -n --arg c "$2" '{command: $c}')"; }
read_file() { call "$1" Read "$(jq -n --arg f "$2" '{file_path: $f}')"; }
passed() { [ "${status}" -eq 0 ] && [ -z "${output}" ]; }
# reads <session> <file>... — each read passes and marks the session with the area the file is in.
reads() {
    local session="$1" file
    shift
    for file in "$@"; do
        read_file "${session}" "${file}"
        passed || return 1
    done
}

# each <verdict> <session> <command>... — every command gets the verdict.
each() {
    local verdict="$1" session="$2" command wrong=()
    shift 2
    for command in "$@"; do
        shell "${session}" "${command}"
        "${verdict}" || wrong+=("${command} -> ${output}")
    done
    [ "${#wrong[@]}" -eq 0 ] || { printf 'not %s: %s\n' "${verdict}" "${wrong[@]}"; return 1; }
}

# handed <jq filter> — some record handed to the check after the call matches.
handed() { jq -es "any(.[]; $1)" "${EXPECTS}" > /dev/null; }

# --- the setting --------------------------------------------------------------------------------

# refused_as_ever — the session that read client a is refused what it was refused before there was a setting, and
# nothing is handed to the check after the call (no stand-in is there to take it).
refused_as_ever() {
    unset PYTHONPATH
    reads s1 "${A}/memo.md"
    each denied s1 "echo x > ${REPO}/new.txt" "cp ${SCRATCH}/plain.txt ${B}/plain/new.txt" \
        "python3 -c \"open('${REPO}/new.txt','w').write('x')\"" "rm ${B}/memo.md"
    write s1 "${REPO}/new.txt"; denied "cannot write ${REPO}/new.txt"
    [ ! -e "${EXPECTS}" ]
}

@test "hand writes: with no setting, a marked session is refused as ever and nothing is handed on" {
    refused_as_ever
}

@test "hand writes: ... and with a setting that says stop" {
    mode stop
    refused_as_ever
}

@test "hand writes: a setting that says neither is read as stop, and a refusal says so" {
    reads s1 "${A}/memo.md"
    mode "tel"
    write s1 "${REPO}/new.txt"
    denied "does not hold one line that is"
    printf 'tell\nstop\n' > "${GUARD_CONFIG_DIR}/hand-writes.txt"
    write s1 "${REPO}/new.txt"
    denied "so hand writes are judged as"
}

@test "hand writes: the setting is a guard setting, which a session does not write" {
    reads s1 "${A}/memo.md"
    mode stop
    write s1 "${GUARD_CONFIG_DIR}/hand-writes.txt" tell
    denied "the guard's settings"
    each denied s2 "echo tell > ${GUARD_CONFIG_DIR}/hand-writes.txt"
}

# --- tell: what runs ----------------------------------------------------------------------------

@test "hand writes: tell lets a marked session write a repository in no area, and still stops the commit there" {
    mode tell
    reads s1 "${A}/memo.md"
    write s1 "${REPO}/new.txt"; passed
    edit s1 "${REPO}/old.txt"; passed
    each passed s1 "echo x > ${REPO}/new.txt" "cp ${SCRATCH}/plain.txt ${REPO}/copy.txt" "echo x | tee ${REPO}/tee.txt"
    handed ".call == \"toolu_1\" and .marks == [\"a\"] and .places == [[\"${REPO}/new.txt\", false]]"
    handed ".places == [[\"${REPO}/copy.txt\", true]]"
    shell s1 "cd ${REPO} && git commit -m x"
    denied "cannot send to"
}

@test "hand writes: tell does not stop a place read out of code, a script or a variable, and hands it on" {
    mode tell
    printf "open('%s/script.txt','w').write('x')\n" "${B}" > "${SCRATCH}/gen.py"
    printf 'echo x > %s/shell.txt\n' "${B}" > "${SCRATCH}/write.sh"
    local session
    for session in s1 s2 s3 s4; do reads "${session}" "${A}/memo.md"; done
    each passed s1 "python3 -c \"open('${B}/code.txt','w').write('x')\""
    each passed s2 "python3 gen.py"
    each passed s3 "bash write.sh"
    each passed s4 'D=$(cat dest.txt); echo x > "$D/out.txt"'
    handed ".session == \"s1\" and (.places | any(.[0] == \"${B}/code.txt\"))"
    handed ".session == \"s2\" and (.places | any(.[0] == \"${B}/script.txt\"))"
    handed '.session == "s4" and (.places | any(. == [null, true])) and (.places | all(.[0] == null))'
}

@test "hand writes: tell hands on the writes of a session with no marks, and every command, places or none" {
    mode tell
    write s1 "${B}/plain/new.txt"; passed
    handed ".session == \"s1\" and .marks == [] and .places == [[\"${B}/plain/new.txt\", false]]"
    shell s2 "true"; passed
    handed '.session == "s2" and .places == []'
}

@test "hand writes: tell hands on the folder a call stands in and its command, which say what stands there before it" {
    mode tell
    shell s1 "cd ${REPO} && make"; passed
    jq -es --arg c "${SCRATCH}" --arg x "cd ${REPO} && make" 'last | .cwd == $c and .command == $x' "${EXPECTS}"
}

@test "hand writes: tell hands on the areas read before a call beside those the call reads itself" {
    mode tell
    # each call writes beside what it reads: a call that only reads hands nothing to the check after it
    shell s1 "cat ${A}/memo.md; touch ${SCRATCH}/seen"; passed
    handed '.session == "s1" and .marks == ["a"] and .before == []'
    shell s1 "touch ${SCRATCH}/seen"; passed
    handed '.session == "s1" and .marks == ["a"] and .before == ["a"]'
}

@test "hand writes: tell leaves the words of an area to where they leave" {
    printf 'QZWORD\n' > "${H}/.config/anon-words/a.txt"
    reads s1 "${A}/memo.md"
    write s1 "${A}/plain/new.txt" "QZWORD"; denied "must not meet"
    mode tell
    write s1 "${A}/plain/new.txt" "QZWORD"; passed
    shell s1 "echo QZWORD > ${A}/plain/new.txt"; passed
}

# --- tell: what is still stopped ----------------------------------------------------------------

@test "hand writes: tell stops a write the call names into a boundary the session does not read" {
    mode tell
    reads s1 "${A}/memo.md"
    write s1 "${B}/plain/new.txt"; denied "a boundary this session has not read"
    edit s1 "${B}/memo.md"; denied
    each denied s1 ": > ${B}/memo.md" "cp ${SCRATCH}/plain.txt ${B}/memo.md" "bash -c 'echo x > ${B}/new.txt'" \
        "D=${B}; echo x > \$D/new.txt" "mv ${SCRATCH}/plain.txt ${B}/plain/"
    each denied s1 "$(printf 'bash <<EOF\necho x > %s/new.txt\nEOF' "${B}")"
    [ ! -s "${EXPECTS}" ]
}

# reads_all — a boundary of its own for a tier that gathers the company: a session working there may read both
# clients.
reads_all() {
    DESK="${H}/org/desk"
    mkdir -p "${DESK}"
    printf 'desk ~/org/desk\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    printf 'a b\n' > "${DESK}/guard-reads.txt"
    export GUARD_WORK_FOLDER="${DESK}"
}

@test "hand writes: tell stops a session that may read every area, once it read client a, at client b's folder" {
    reads_all
    mode tell
    reads s1 "${A}/memo.md"
    write s1 "${B}/plain/new.txt"; denied "has not read and does not work in"
    edit s1 "${B}/memo.md"; denied
    each denied s1 "echo x > ${B}/plain/new.txt" "cp ${SCRATCH}/plain.txt ${B}/memo.md"
}

@test "hand writes: ... and lets it write the boundary its work folder lies in" {
    reads_all
    mode tell
    reads s1 "${A}/memo.md"
    write s1 "${DESK}/new.txt"; passed
    each passed s1 "echo x > ${A}/plain/new.txt" "echo x > ${COMMON}/new.txt" "echo x > ${DESK}/note.txt"
}

@test "hand writes: tell lets a session of a client that read the company alone write the client's folder" {
    printf 'company text\n' > "${COMMON}/memo.md"
    export GUARD_WORK_FOLDER="${A}"
    reads s1 "${COMMON}/memo.md"
    write s1 "${A}/plain/new.txt"; denied
    mode tell
    write s1 "${A}/plain/new.txt"; passed
    each passed s1 "echo x > ${A}/plain/note.txt"
    write s1 "${B}/plain/new.txt"; denied
}

@test "hand writes: tell lets through what a _carries line opens, as stop does" {
    local held="${B}/held"
    git init -q "${held}"
    printf '_carries b a\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    reads s1 "${A}/memo.md"
    write s1 "${held}/new.txt"; passed
    mode tell
    write s1 "${held}/new.txt"; passed
}

@test "hand writes: tell stops a session that read two clients at either client's folder, and nowhere else" {
    mode tell
    reads s1 "${A}/memo.md" "${B}/memo.md"
    write s1 "${A}/plain/new.txt"; denied "while it read two"
    each denied s1 "echo x > ${B}/plain/new.txt"
    each passed s1 "echo x > ${COMMON}/new.txt" "echo x > ${SCRATCH}/new.txt" "echo x > ${REPO}/new.txt"
}

@test "hand writes: tell stops a common folder outside the intake boxes, and lets the box take the file" {
    mkdir -p "${H}/org/intake"
    printf '%s\n' "file:~/org/intake/* @here copies" '* outside' > "${GUARD_CONFIG_DIR}/destinations.txt"
    printf 'company ~/org/intake\n' > "${GUARD_CONFIG_DIR}/intake.txt"
    mode tell
    reads s1 "${A}/memo.md"
    write s1 "${COMMON}/new.txt"; denied "Or put it into ${H}/org/intake"
    each denied s1 "cp ${SCRATCH}/plain.txt ${COMMON}/new.txt"
    write s1 "${H}/org/intake/new.txt" "a line of my own"; passed
}

@test "hand writes: tell stops a marked session at a folder that leaves the machine as it is written" {
    local cloud="${H}/Library/Mobile Documents/notes" drive="${H}/Library/CloudStorage/drive" box="${H}/Dropbox"
    mkdir -p "${cloud}" "${drive}" "${box}"
    mode tell
    reads s1 "${A}/memo.md"
    local folder
    for folder in "${cloud}" "${drive}" "${box}"; do
        write s1 "${folder}/new.txt"; denied "leaves this machine"
        each denied s1 "cp ${SCRATCH}/plain.txt \"${folder}/new.txt\""
        write s2 "${folder}/new.txt"; passed
    done
}

@test "hand writes: tell stops taking away another area's file, however the place was read" {
    printf 'import os\nimport sys\nos.remove(sys.argv[1])\n' > "${SCRATCH}/drop.py"
    printf 'rm "$1"\n' > "${SCRATCH}/drop.sh"
    mode tell
    reads s1 "${A}/memo.md"
    each denied s1 "rm ${B}/memo.md" "trash ${B}/memo.md" "mv ${B}/memo.md ${A}/plain/" \
        "python3 -c \"import os; os.remove('${B}/memo.md')\"" "python3 drop.py ${B}/memo.md" "bash drop.sh ${B}/memo.md"
    each passed s1 "rm ${A}/plain/old.txt" "bash drop.sh ${A}/plain/old.txt"
}

# shared_name <last lines> — a program with two functions that name a parameter `words`: `run` hands a file of the
# repository to another program, and `main` takes away what its own `words` lead to. The last lines call `main`.
shared_name() {
    printf '%s\n' 'from __future__ import annotations' 'import os, subprocess, sys, tempfile' 'from pathlib import Path' \
        "SAMPLE = '${REPO}/old.txt'" 'def run(*words):' \
        '    return subprocess.run(["deck", *words])' 'def main(words):' '    folder = Path(words[0]).resolve()' \
        '    run("init", "--sample", SAMPLE)' '    for copy in folder.glob("n-*.txt"):' '        copy.unlink()' \
        "$1" > "${SCRATCH}/check.py"
}

@test "hand writes: a file one function is handed is not taken away by another whose parameter has the same name" {
    shared_name 'main(sys.argv[1:])'
    mode tell
    reads s1 "${A}/memo.md"
    each passed s1 "python3 check.py ${A}/plain"
    shared_name $'class Kept:\n    def text(self, words):\n        return open(words).read()\nmain(sys.argv[1:])'
    each passed s1 "python3 check.py ${A}/plain"
}

@test "hand writes: ... and is where that function is handed it, or may be by a call that is not followed" {
    local end wrong=()
    mode tell
    reads s1 "${A}/memo.md"
    for end in 'main([SAMPLE])' 'main(words=[SAMPLE])' 'main(*[[SAMPLE]])' 'main(**{"words": [SAMPLE]})' \
        'list(map(main, [[SAMPLE]]))' 'again = main; again([SAMPLE])' 'sys.modules["__main__"].main([SAMPLE])' \
        'getattr(sys.modules["__main__"], "main")([SAMPLE])' 'globals()["main"]([SAMPLE])' \
        $'def grow(words):\n    words.append(SAMPLE)\nkept = []\ngrow(kept)\nmain(kept)' \
        $'def last(words=(SAMPLE,)):\n    os.unlink(words[0])\nlast()' \
        $'def last(words):\n    (lambda words: os.unlink(words))(SAMPLE)\nlast("x")'; do
        shared_name "${end}"
        shell s1 "python3 check.py ${A}/plain"
        denied || wrong+=("${end}")
    done
    # each of these after a call in sight, so that only the way it reaches `main` can hold it
    for end in $'from __main__ import main as again\nagain([SAMPLE])' \
        'getattr(sys.modules[__name__], sys.argv[1])([SAMPLE])' 'getattr(sys.modules[__name__], "ma" + "in")([SAMPLE])' \
        'sys.modules[__name__].__dict__["ma" + "in"]([SAMPLE])' $'import builtins\nbuiltins.eval("main([SAMPLE])")' \
        $'import timeit\ntimeit.timeit("main([SAMPLE])", "from __main__ import main, SAMPLE", number=1)' \
        $'import cProfile\ncProfile.run("main([SAMPLE])")' \
        $'import pkgutil\npkgutil.resolve_name("__main__:main")([SAMPLE])' 'sys._getframe().f_globals["ma" + "in"]([SAMPLE])' \
        $'import inspect\ndict(inspect.getmembers(inspect.getmodule(run)))["ma" + "in"]([SAMPLE])'; do
        shared_name $'main(sys.argv[1:])\n'"${end}"
        shell s1 "python3 check.py ${A}/plain"
        denied || wrong+=("${end}")
    done
    [ "${#wrong[@]}" -eq 0 ] || { printf 'passed: %s\n' "${wrong[@]}"; return 1; }
}

@test "hand writes: tell stops another language's code that names another boundary, which may take it away" {
    printf "require('fs').unlinkSync('%s/memo.md')\n" "${B}" > "${SCRATCH}/drop.js"
    printf "require('fs').unlinkSync(process.argv[2])\n" > "${SCRATCH}/told.js"
    printf 'node drop.js\n' > "${SCRATCH}/wrap.sh"
    mode tell
    reads s1 "${A}/memo.md"
    each denied s1 "node -e \"require('fs').unlinkSync('${B}/memo.md')\"" \
        "node -e \"require('fs').rmSync('${B}',{recursive:true})\"" "perl -e \"unlink '${B}/memo.md'\"" \
        "ruby -e \"File.delete('${B}/memo.md')\"" "node drop.js" "bash wrap.sh" "node told.js ${B}/memo.md" \
        "python3 -c \"import subprocess; subprocess.run(['node','drop.js'])\""
    each passed s1 "node -e \"require('fs').unlinkSync('${A}/plain/old.txt')\"" \
        "node -e \"require('fs').writeFileSync('${REPO}/new.txt','x')\"" \
        "ruby -e \"File.write('${SCRATCH}/new.txt','x')\"" "node told.js ${A}/plain/old.txt"
}

@test "hand writes: tell stops Python that does not parse here and names another boundary" {
    mode tell
    reads s1 "${A}/memo.md"
    each denied s1 "python3 -c \"print 'x'; open('${B}/new.txt')\""
    each passed s1 "python3 -c \"print 'x'; open('${A}/plain/old.txt')\""
}

@test "hand writes: tell stops a guessed write inside another boundary's .git" {
    git init -q "${A}/repo"
    git init -q "${B}/repo"
    git init -q --bare "${B}/bare.git"
    printf 'printf x > %s/repo/.git/config\n' "${B}" > "${SCRATCH}/config.sh"
    mode tell
    reads s1 "${A}/memo.md"
    each denied s1 "python3 -c \"open('${B}/repo/.git/config','a').write('x')\"" \
        "python3 -c \"open('${B}/repo/.git/hooks/pre-commit','w').write('x')\"" "bash config.sh" \
        "python3 -c \"open('${B}/bare.git/hooks/post-receive','w').write('x')\""
    each passed s1 "python3 -c \"open('${A}/repo/.git/hooks/pre-commit','w').write('x')\"" \
        "python3 -c \"open('${B}/repo/new.txt','w').write('x')\""
}

@test "hand writes: tell stops code that overwrites a file already in another boundary" {
    printf "open('%s/memo.md','w').write('')\n" "${B}" > "${SCRATCH}/empty.py"
    mode tell
    reads s1 "${A}/memo.md"
    each denied s1 "python3 -c \"open('${B}/memo.md','w').close()\"" \
        "python3 -c \"import pathlib; pathlib.Path('${B}/memo.md').write_text('')\"" \
        "python3 -c \"import os; os.replace('new', '${B}/memo.md')\"" \
        "python3 -c \"import shutil; shutil.copy('plain.txt', '${B}/memo.md')\"" \
        "python3 -c \"import os; os.truncate('${B}/memo.md', 0)\"" \
        "$(printf "python3 - <<'EOF'\nopen('%s/memo.md','w')\nEOF" "${B}")" "python3 empty.py" \
        "python3 -c \"import shutil; shutil.copy('memo.md', '${B}')\"" "for f in memo.md; do echo x > ${B}/\$f; done"
    each passed s1 "python3 -c \"open('${A}/plain/old.txt','w').close()\"" \
        "python3 -c \"open('${REPO}/old.txt','w').write('x')\"" \
        "python3 -c \"open('${SCRATCH}/plain.txt','w').write('x')\"" "for f in plain.txt; do echo x > ${A}/plain/\$f; done" \
        "python3 -c \"open('${B}/new.txt','w').write('x')\"" \
        "python3 -c \"import shutil; shutil.copy('plain.txt', '${A}/plain')\""
    # having written into b, the session may not write into a: through a loop as with the path typed
    each denied s1 "echo x > ${A}/plain/plain.txt" "for f in plain.txt; do echo x > ${A}/plain/\$f; done"
}

@test "hand writes: tell stops a write through a name that may still hold a folder of another boundary" {
    mode tell
    reads s1 "${A}/memo.md"
    each denied s1 "d=${B}; [ -n \"\$z\" ] && d=${SCRATCH}; echo x > \$d/memo.md" \
        "d=${B}; if false; then d=\$(mktemp -d); fi; rm \$d/memo.md"
    each passed s1 "d=${B}; d=${SCRATCH}; echo x > \$d/memo.md"
}

@test "hand writes: ... and of many values a name may hold, the folder of another boundary is not let go" {
    mode tell
    reads s1 "${A}/memo.md"
    local n many=""
    for n in $(seq 1 20); do many+="[ -n \"\$z\" ] && d=w${n}; "; done
    each passed s1 "d=${SCRATCH}; ${many}[ -n \"\$z\" ] && d=${SCRATCH}/y; echo x > \$d/memo.md"
    each denied s1 "d=${SCRATCH}; ${many}[ -n \"\$z\" ] && d=${B}; [ -n \"\$z\" ] && d=${SCRATCH}/y; echo x > \$d/memo.md"
}

@test "hand writes: tell stops a write through a name printf -v, mapfile, read, += or a name reference gives another boundary" {
    mode tell
    reads s1 "${A}/memo.md"
    printf '%s\n' "${SCRATCH}" > "${SCRATCH}/where"
    each denied s1 "d=${SCRATCH}; printf -v d %s ${B}; echo x > \$d/memo.md" \
        "d=${SCRATCH}; mapfile -t d <<< ${B}; rm \$d/memo.md" \
        "d=${SCRATCH}; readarray -t d <<< ${B}; cp ${SCRATCH}/plain.txt \$d/memo.md" \
        "d=${H}; d+=/org/clients/b; echo x > \$d/memo.md" \
        "d=${SCRATCH}; declare -n r=d; r=${B}; echo x > \$d/memo.md" \
        "d=${SCRATCH}; typeset -n r=d; r=${B}; rm \$r/memo.md" \
        "d=${B}; read -r d < ${SCRATCH}/where; echo x > \$d/memo.md" \
        "d=${B}; printf -v d %s-%s a b; echo x > \$d/memo.md" \
        "d=${B}; mapfile -t -s 1 d < ${SCRATCH}/where; echo x > \$d/memo.md"
    each passed s1 "d=${SCRATCH}; printf -v d %s ${SCRATCH}/n; echo x > \$d/memo.md" \
        "d=${SCRATCH}; mapfile -t d <<< ${SCRATCH}/n; rm \$d/memo.md" \
        "d=${SCRATCH}; d+=/n; echo x > \$d/memo.md" \
        "d=${SCRATCH}; declare -n r=d; r=${SCRATCH}/n; echo x > \$d/memo.md" \
        "d=${SCRATCH}; read -r d < ${SCRATCH}/where; echo x > \$d/memo.md"
}

@test "hand writes: ... and lets code write its work folder, and a file the session itself left" {
    reads_all
    printf 'old\n' > "${DESK}/old.txt"
    mode tell
    reads s1 "${A}/memo.md"
    each passed s1 "python3 -c \"open('${DESK}/old.txt','w').write('x')\"" \
        "node -e \"require('fs').writeFileSync('${DESK}/old.txt','x')\""
    leaves "${B}/plain/left.md" s1 a
    each passed s1 "python3 -c \"open('${B}/plain/left.md','w').write('x')\"" \
        "node -e \"require('fs').unlinkSync('${B}/plain/left.md')\""
}

@test "hand writes: tell keeps the lines no mark and no owner change" {
    mkdir -p "${H}/noput" "${H}/.claude/projects/p"
    printf '~/noput\n' > "${GUARD_CONFIG_DIR}/no-put.txt"
    mode tell
    reads s1 "${A}/memo.md"
    write s1 "${H}/noput/new.txt"; denied "no session puts anything"
    write s1 "${GUARD_CONFIG_DIR}/areas.txt"; denied "the guard's settings"
    each denied s1 "echo x > ${H}/.claude/projects/p/s.jsonl" "echo x > ${H}/noput/new.txt" \
        "python3 -c \"open('${GUARD_CONFIG_DIR}/areas.txt','w')\""
}

@test "hand writes: tell keeps the scan of a handoff folder, and only a file tool's write is scanned" {
    local journal="${A}/journal"
    mkdir -p "${journal}"
    printf '%s\n' "${journal}" > "${GUARD_CONFIG_DIR}/handoff.txt"
    mode tell
    reads s1 "${A}/memo.md" "${B}/memo.md"
    write s1 "${journal}/s.md" "notes: $(cat "${B}/memo.md")"; denied "handoff folder"
    write s1 "${journal}/s.md" "my own words"; passed
    handed ".places == [[\"${journal}/s.md\", false]]"
    each denied s1 "echo x > ${journal}/n.md" "python3 -c \"open('${journal}/n.md','w').write('x')\""
}

# --- a file left where it does not belong -------------------------------------------------------

# leaves <file> <session> <area> — the record lists the file as left by that session, which had read the area.
leaves() {
    printf 'left\n' > "$1"
    jq -n --arg f "$1" --arg s "$2" --arg m "$3" '{($f): {session: $s, marks: [$m]}}' > "${LEFT}"
}

@test "hand writes: the session that left a file reads it, moves it, trashes it and removes it" {
    mode tell
    export GUARD_WORK_FOLDER="${A}"
    local left="${B}/plain/left.md"
    reads maker "${A}/memo.md"
    leaves "${left}" maker a
    read_file maker "${left}"; passed
    jq -e '.areas == ["a"]' "${AREA_GUARD_STATE}/maker.json" > /dev/null
    each passed maker "rm ${left}" "trash ${left}" "mv ${left} ${H}/.Trash/" "mv ${left} ${A}/plain/" "cat ${left}"
}

@test "hand writes: a session without the maker's marks does not read a file left, and no boundary is named" {
    mode tell
    local left="${B}/plain/left.md"
    leaves "${left}" maker a
    reads owner "${B}/memo.md"
    read_file owner "${left}"; denied "put there by a tab that read another boundary"
    [[ "${output}" != *"read inside"* ]]
    each denied owner "cat ${left}" "head -1 ${left}"
    read_file fresh "${left}"; denied
    reads same "${A}/memo.md"
    read_file same "${left}"; passed
}

# A company's word list may hold a name an agent's folder carries. `stop` reads a command's line for those words
# before a write into the company's folders; `tell` judges words where they leave, so the line is not read.
@test "hand-writes: tell does not hold a write into a company folder to a word the line's paths carry" {
    local agent="${H}/agent/tiers/zzcodename"
    mkdir -p "${agent}"
    printf 'page\n' > "${agent}/page.md"
    printf 'zzcodename\n' > "$(dirname "${ANON_TRUTH_PATH}")/company.txt"
    local commands=(
        "cp ${agent}/page.md ${COMMON}/page.md"
        "cd ${agent} && echo ok > ${COMMON}/note.md"
        "python3 -c 'print(1)' --out ${agent}/r.txt > ${COMMON}/log.txt"
    )
    local command
    mode tell
    for command in "${commands[@]}"; do
        shell s1 "${command}"
        passed || { echo "refused under tell: ${command}: ${output}"; return 1; }
    done
    # the sample does meet the word list: `stop` refuses the one that names the folder as an output
    mode stop
    shell s1 "${commands[2]}"
    [[ "${output}" == *'"deny"'* ]] || { echo "passed under stop: ${output}"; return 1; }
}
