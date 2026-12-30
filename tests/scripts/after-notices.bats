#!/usr/bin/env bats
# scripts/after-notices.sh: the file writes of conversation records made again in a disposable copy of the machine,
# each between the version's hook before a call and its hook after it, and counted without a path or a word.
#
# Most tests judge with a throwaway repository holding stand-in hooks. The last ones judge with the hooks of this
# repository: its own area-guard.py, and its own handed.py behind a stand-in that lets every write through.

bats_require_minimum_version 1.5.0
load ../_internal/helpers

setup() {
    T="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)"
    H="${T}/home"; R="${T}/records"; G="${T}/guard"
    mkdir -p "${H}/work" "${H}/.config/guard" "${H}/state" "${R}" "${T}/tmp"
    export HOME="${H}" AREA_GUARD_STATE="${H}/state" TMPDIR="${T}/tmp"
    export GUARD_CONFIG_DIR="${H}/.config/guard" GUARD_CORPUS_CACHE="${H}/cache"
    unset CLAUDE_CONFIG_DIR ANON_TRUTH_PATH ANON_WORDS_FILE XDG_CONFIG_HOME
    AFTER_NOTICES="${GUARD_ROOT}/scripts/after-notices.sh"
}

# stand_in — a version "v" whose hook before refuses REFUSEME, and whose hook after reads the written file: NOTIFYME
# gets a word-list notice, KEYME a secret one, BROKEN ends the hook badly, and a file in a repository whose remote
# is named "elsewhere" a place notice. It tells nothing of a file it is given outside its own HOME.
stand_in() {
    git init -q "${G}"
    mkdir -p "${G}/agent-hooks/claude-code"
    cat > "${G}/agent-hooks/claude-code/area-guard.py" <<'PY'
import json, sys
event = json.load(sys.stdin)
if "REFUSEME" in json.dumps(event["tool_input"]):
    print(json.dumps({"hookSpecificOutput": {"permissionDecision": "deny", "permissionDecisionReason": "no"}}))
PY
    cat > "${G}/agent-hooks/claude-code/handed.py" <<'PY'
import json, os, shlex, subprocess, sys
from pathlib import Path
event = json.load(sys.stdin)
given = event["tool_input"]
command = given.get("command")
path = Path(shlex.split(command.split("\n")[0])[2] if command else given.get("file_path") or given["notebook_path"])
if Path(os.environ["HOME"]) not in path.parents:
    sys.exit(0)
text, said = path.read_text(), []
if "BROKEN" in text:
    sys.exit(1)
if "NOTIFYME" in text:
    said.append(f"{path}: 1 place holds a word of company.txt")
if "KEYME" in text:
    said.append(f"{path}:1: [secret]")
remote = subprocess.run(["git", "-C", str(path.parent), "remote"], capture_output=True, text=True).stdout
if "elsewhere" in remote:
    said.append(f"{path}: [place]")
if said:
    print(json.dumps({"decision": "block", "reason": "\n".join(said)}))
PY
    commit_version
}

# commit_version — commit what the throwaway repository holds as the version "v".
commit_version() {
    git -C "${G}" add -A
    git -C "${G}" -c core.hooksPath=/dev/null -c user.email=fixture@example.com -c user.name=Fixture commit -q -m v
    git -C "${G}" tag v
}

# stamp <days ago>
stamp() { python3 -c 'import datetime, sys; print((datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=float(sys.argv[1]))).strftime("%Y-%m-%dT%H:%M:%SZ"))' "$1"; }

# use <id> <days ago> <tool> <input json> — one record line: a call made in ${H}/work.
use() {
    jq -nc --arg id "$1" --arg at "$(stamp "$2")" --arg tool "$3" --argjson input "$4" --arg cwd "${H}/work" \
        '{timestamp: $at, cwd: $cwd, message: {content: [{type: "tool_use", id: $id, name: $tool, input: $input}]}}'
}

# result <id> <is_error true|false> [toolUseResult json] [text] — the line a record keeps of how a call ended.
result() {
    jq -nc --arg id "$1" --argjson failed "$2" --argjson kept "${3:-null}" --arg text "${4:-}" \
        '{message: {content: [{type: "tool_result", tool_use_id: $id, is_error: $failed, content: $text}]}, toolUseResult: $kept}'
}

bash_use() { use "$1" "$2" Bash "$(jq -nc --arg c "$3" '{command: $c}')"; }

write_use() { use "$1" "$2" Write "$(jq -nc --arg f "$3" --arg c "$4" '{file_path: $f, content: $c}')"; }
edit_use() { use "$1" "$2" Edit "$(jq -nc --arg f "$3" --arg o "$4" --arg n "$5" '{file_path: $f, old_string: $o, new_string: $n}')"; }

count() { run --separate-stderr bash "${AFTER_NOTICES}" "$@"; }
line() { printf '%s\n' "${output}" | grep "^$1"; }

# snapshot — every file of the fake machine with its sum, but for the folder the test's own temporaries go to.
snapshot() { find "${H}" -type f -print0 | sort -z | xargs -0 shasum; }

@test "after-notices: writes are made again in order and counted by what the watch told, with no path or word" {
    stand_in
    {
        write_use w1 1 "${H}/work/a.md" "plain"
        write_use w2 1 "${H}/work/b.md" "NOTIFYME and KEYME"
        write_use w3 2 "${H}/work/c.md" "REFUSEME NOTIFYME"
        write_use w4 2 "${H}/work/d.md" "NOTIFYME"; result w4 true
        write_use w5 2 "${H}/work/e.md" "BROKEN"
        bash_use b1 1 "echo NOTIFYME > f.md"
        write_use old 20 "${H}/work/g.md" "NOTIFYME"
    } > "${R}/s.jsonl"
    before="$(snapshot)"
    count v --repo "${G}" --records "${R}"
    [ "${status}" -eq 0 ]
    [ "$(line records)" = "records 1 / calls 6 / writes 5" ]
    [ "$(line replayed)" = "replayed=2 stopped=1 failed=1 errors=1" ]
    [ "$(line 'not replayed')" = "not replayed=1 edit=0 bash=1" ]
    [ "$(line notices)" = "notices=1 notes=0" ]
    [ "$(line kind)" = $'kind\tnames=1 copies=0 place=0 secret=1 other=0' ]
    [ "$(printf '%s\n' "${output}" | grep -c '^day')" -eq 2 ]
    [[ "$(line 'seconds before')" == "seconds before"$'\t'"median="*" p95="* ]]
    [[ "$(line 'seconds after')" == "seconds after"$'\t'"median="*" p95="* ]]
    [[ "$(line 'seconds both')" == "seconds both"$'\t'"median="*" p95="* ]]
    [[ "${output}" != *NOTIFYME* && "${output}" != *KEYME* && "${output}" != *"${H}"* && "${output}" != *.md* ]]
    # nothing of the machine was written: no file, no setting, no mark
    [ "$(snapshot)" = "${before}" ]
    [ -z "$(ls "${T}/tmp")" ]
}

@test "after-notices: an edit is made on what the record kept, else on what an earlier write left, else not at all" {
    stand_in
    {
        write_use w1 1 "${H}/work/a.md" "one two"
        edit_use e1 1 "${H}/work/a.md" "two" "NOTIFYME"
        edit_use e2 1 "${H}/work/kept.md" "old" "KEYME"; result e2 false '{"originalFile": "an old line"}'
        edit_use e3 1 "${H}/work/unknown.md" "old" "NOTIFYME"
        use n1 1 NotebookEdit "$(jq -nc --arg f "${H}/work/n.ipynb" '{notebook_path: $f, cell_id: "a", new_source: "NOTIFYME"}')"
        result n1 false '{"original_file": "{\"cells\": [{\"id\": \"a\", \"source\": \"x\"}]}"}'
        use n2 1 NotebookEdit "$(jq -nc --arg f "${H}/work/m.ipynb" '{notebook_path: $f, cell_id: "a", new_source: "NOTIFYME"}')"
    } > "${R}/s.jsonl"
    count v --repo "${G}" --records "${R}"
    [ "${status}" -eq 0 ]
    [ "$(line replayed)" = "replayed=5 stopped=0 failed=0 errors=0" ]
    [ "$(line 'not replayed')" = "not replayed=1 edit=1 bash=0" ]
    [ "$(line partial)" = "partial=1 notices=1" ]
    [ "$(line notices)" = "notices=4 notes=0" ]
    [ "$(line kind)" = $'kind\tnames=3 copies=0 place=0 secret=1 other=0' ]
}

@test "after-notices: an edit of a file not known is made with its own text, told apart, and is no base for later ones" {
    stand_in
    git init -q "${H}/work/repo"
    git -C "${H}/work/repo" remote add elsewhere git@example.com:a/b.git
    {
        edit_use e1 1 "${H}/work/repo/a.md" "old" "plain"
        write_use w1 1 "${H}/work/c.md" "NOTIFYME"
        edit_use e2 1 "${H}/work/d.md" "q" "plain"
        edit_use e3 1 "${H}/work/d.md" "plain" "r"
        use m1 1 MultiEdit "$(jq -nc --arg f "${H}/work/m.md" '{file_path: $f, edits: [{old_string: "a", new_string: "NOTIFYME"}, {old_string: "b", new_string: "KEYME"}]}')"
        edit_use x1 1 "${H}/work/x.md" "a" "NOTIFYME"; result x1 true null "area-guard: no"
    } > "${R}/s.jsonl"
    count v --repo "${G}" --records "${R}"
    [ "${status}" -eq 0 ]
    [ "$(line records)" = "records 1 / calls 6 / writes 6" ]
    [ "$(line replayed)" = "replayed=6 stopped=0 failed=0 errors=0" ]
    [ "$(line 'not replayed')" = "not replayed=0 edit=0 bash=0" ]
    [ "$(line partial)" = "partial=5 notices=3" ]
    [ "$(line refused)" = "refused=1 notices=1" ]
    [ "$(line notices)" = "notices=4 notes=0" ]
    [ "$(line kind)" = $'kind\tnames=3 copies=0 place=1 secret=1 other=0' ]
}

@test "after-notices: a command's heredoc into one file is written as the line holds it, and the command is not run" {
    stand_in
    {
        bash_use h1 1 "mkdir -p sub && cat > sub/a.md <<'EOF'"$'\n'"NOTIFYME"$'\n'"EOF"$'\n'"touch ${H}/ran"
        edit_use e1 1 "${H}/work/sub/a.md" "NOTIFYME" "KEYME"
        bash_use h2 1 "tee ${H}/work/b.md >/dev/null <<\"END\""$'\n'"plain"$'\n'"END"
        bash_use u1 1 "cat > c.md <<EOF"$'\n'"NOTIFYME"$'\n'"EOF"
        bash_use u2 1 "cat >> c.md <<'EOF'"$'\n'"NOTIFYME"$'\n'"EOF"
        bash_use u3 1 "cat > \"\$OUT\" <<'EOF'"$'\n'"NOTIFYME"$'\n'"EOF"
    } > "${R}/s.jsonl"
    before="$(snapshot)"
    count v --repo "${G}" --records "${R}"
    [ "${status}" -eq 0 ]
    [ "$(line replayed)" = "replayed=3 stopped=0 failed=0 errors=0" ]
    [ "$(line 'not replayed')" = "not replayed=3 edit=0 bash=3" ]
    [ "$(line heredoc)" = "heredoc=2 notices=1" ]
    [ "$(line kind)" = $'kind\tnames=1 copies=0 place=0 secret=1 other=0' ]
    [ "$(snapshot)" = "${before}" ]
    [ ! -e "${H}/ran" ]
}

@test "after-notices: a write the guard refused then is made again and told apart, another failure is left out" {
    stand_in
    {
        write_use r1 1 "${H}/work/a.md" "NOTIFYME"; result r1 true '"Error"' "PreToolUse:Write hook error: area-guard: not this one"
        write_use r2 1 "${H}/work/b.md" "plain"; result r2 true null "outgoing: not sent"
        write_use f1 1 "${H}/work/c.md" "NOTIFYME"; result f1 true null "File has not been read yet"
        edit_use e1 1 "${H}/work/a.md" "NOTIFYME" "x"
    } > "${R}/s.jsonl"
    count v --repo "${G}" --records "${R}"
    [ "${status}" -eq 0 ]
    [ "$(line replayed)" = "replayed=3 stopped=0 failed=1 errors=0" ]
    [ "$(line refused)" = "refused=2 notices=1" ]
    # the refused write left no file for the later edit, which is made with its own text
    [ "$(line partial)" = "partial=1 notices=0" ]
}

@test "after-notices: a written file sits in a repository that pushes where the machine's does" {
    stand_in
    git init -q "${H}/work/repo"
    git -C "${H}/work/repo" remote add elsewhere git@example.com:a/b.git
    write_use w1 1 "${H}/work/repo/sub/a.md" "plain" > "${R}/s.jsonl"
    before="$(snapshot)"
    count v --repo "${G}" --records "${R}"
    [ "${status}" -eq 0 ]
    [ "$(line kind)" = $'kind\tnames=0 copies=0 place=1 secret=0 other=0' ]
    [ "$(snapshot)" = "${before}" ]
}

@test "after-notices: --count-only says how much there is to replay and judges nothing" {
    { use b1 1 Bash '{"command": "ls"}'; write_use w1 1 "${H}/work/a.md" x; use b2 1 Bash '{"command": "ls"}'; } > "${R}/s.jsonl"
    count no-such-version --records "${R}" --count-only
    [ "${status}" -eq 0 ]
    [ -z "${output}" ]
    [[ "${stderr}" == "1 writing calls of 3 calls in 1 records; 1 other calls are replayed for what they mark; takes about "* ]]
}

@test "after-notices: a version that is no commit is refused" {
    stand_in
    write_use w1 1 "${H}/work/a.md" x > "${R}/s.jsonl"
    count no-such-version --repo "${G}" --records "${R}"
    [ "${status}" -eq 2 ]
    [[ "${stderr}" == *"no-such-version is no commit"* ]]
}

@test "after-notices: a line's heredocs are read only where the path and the content stand in the line" {
    run python3 - "${GUARD_ROOT}/scripts/_internal" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
from after_notices_heredocs import heredoc_writes
def found(line):
    return [(each.path, each.content) for each in heredoc_writes(line, "/w", "/h")]
assert found("cat <<'E' > ~/a\none\nE\n") == [("/h/a", "one\n")]
assert found("cd /x && cat > f <<-'E'\n\tone\n\tE\n") == [("/x/f", "one\n")]
assert found("echo \"cat > f <<'E'\"") == []
assert found("python3 - <<'P'\ncat > f <<'E'\nx\nE\nP\n") == []
assert found("cd \"$D\" && cat > f <<'E'\nx\nE\n") == []
assert found("cd \"$D\" && cat > /f <<'E'\nx\nE\n") == [("/f", "x\n")]
assert found("ssh m 'cat > f' <<'E'\nx\nE\n") == []
assert found("cat > a <<'E' | wc\nx\nE\ntee a b <<'E'\nx\nE\n") == [("/w/a", "x\n")]
PY
    [ "${status}" -eq 0 ]
}

@test "after-notices: settings and paths of texts are moved into the copy, and the lists of folders name both" {
    run python3 - "${GUARD_ROOT}/scripts/_internal" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
from after_notices_relocation import relocated, with_both
assert relocated("a /h/u/x /h/u2 ~/y file:/tmp/z/*", ["/h/u"], "/c") == "a /c/h/u/x /h/u2 ~/y file:/c/tmp/z/*"
assert relocated("file:/h/u/out/*", ["/h/u"], "/c") == "file:/c/h/u/out/*"
assert with_both("# ~/n\nco ~/org /srv/*\n_carries a b", "/h/u", "/c") == \
    "# ~/n\nco /h/u/org /srv/*\nco /c/h/u/org /c/srv/*\n_carries a b"
PY
    [ "${status}" -eq 0 ]
}

@test "after-notices: a notice's kind is told by its words, never by the names of its folders" {
    run python3 - "${GUARD_ROOT}/scripts/_internal" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
from after_notices_report import kinds_of
assert kinds_of("/a/secret/b: 2 places hold a word of x.txt") == {"names"}
assert kinds_of("not sent: it carries text from a private area") == {"copies"}
assert kinds_of("/a/[place]/b cannot be scanned") == {"other"}
PY
    [ "${status}" -eq 0 ]
}

# real_machine — a fake machine with a company folder, a client inside it and a folder files are handed from, judged
# by the settings as this repository reads them.
real_machine() {
    setup_words
    export GUARD_CONFIG_DIR="${H}/.config/guard" GUARD_CORPUS_CACHE="${H}/cache" ANON_TRUTH_PATH="${H}/.config/anon-words/master.txt"
    mkdir -p "${H}/org/clients/acme" "${H}/org/clients/globex" "${H}/out" "${H}/.config/anon-words"
    printf 'the calibration table reads seventeen at dawn\n' > "${H}/org/clients/acme/notes.md"
    printf 'company ~/org\nclient  ~/org/clients/acme\nother   ~/org/clients/globex\n' > "${GUARD_CONFIG_DIR}/areas.txt"
    printf '%s\n' "${SENTINEL}" > "${H}/.config/anon-words/master.txt"
    printf '%s\n' "${SENTINEL}" > "${H}/.config/anon-words/company.txt"
    printf '* outside\n' > "${GUARD_CONFIG_DIR}/destinations.txt"
    unset ANON_WORDS_FILE
}

@test "after-notices: with this repository's guard, what a record read marks its session in the copy" {
    real_machine
    {
        use r1 1 Read "$(jq -nc --arg f "${H}/org/clients/acme/notes.md" '{file_path: $f}')"
        write_use w1 1 "${H}/org/clients/globex/summary.md" "seventeen"
        write_use w2 1 "${H}/org/clients/acme/summary.md" "seventeen"
    } > "${R}/s.jsonl"
    before="$(snapshot)"
    count HEAD --records "${R}"
    [ "${status}" -eq 0 ]
    [ "$(line replayed)" = "replayed=1 stopped=1 failed=0 errors=0" ]
    [ "$(snapshot)" = "${before}" ]
}

@test "after-notices: the version's scan judges with the tables as they are, walking and rebuilding nothing" {
    # the tables are copied as clones, which only macOS makes
    python3 -c 'import ctypes, sys; sys.exit(not hasattr(ctypes.CDLL(None), "clonefile"))' || skip "no clonefile(2) here"
    real_machine
    python3 "${GUARD_ROOT}/scanners/corpus/corpus-scan.py" --walk
    mkdir -p "${T}/tree"
    git -C "${GUARD_ROOT}" archive HEAD | tar -x -C "${T}/tree"
    python3 - "${GUARD_ROOT}/scripts/_internal" "${T}/tree" "${T}/copy" <<'PY'
import sys, pathlib
sys.path.insert(0, sys.argv[1])
import frozen_tables
frozen_tables.freeze(pathlib.Path(sys.argv[2]))
frozen_tables.copy_tables(pathlib.Path(sys.argv[3]))
PY
    # the prints kept per document are read where they are, not copied
    [ -z "$(find "${T}/copy" -path '*/docs/*.bin')" ]
    # other folders than the tables were made for, in settings newer than they are
    mkdir -p "${H}/org/clients/later"
    printf 'company ~/org\nclient  ~/org/clients/acme\nlater   ~/org/clients/later\n' > "${GUARD_CONFIG_DIR}/areas.txt"
    tables() { find "${H}/cache" -type f \( -name '*.bin' -o -name summary.json \) -print0 | sort -z | xargs -0 shasum; }
    before="$(tables)"
    printf 'the calibration table reads seventeen at dawn\n' > "${T}/payload"
    GUARD_CORPUS_CACHE="${T}/copy" run python3 "${T}/tree/scanners/corpus/corpus-scan.py" --text "${T}/payload" --dest-area OUTSIDE
    [ "${status}" -eq 1 ]
    [[ "${output}" != *"walking the private documents"* ]]
    [ "$(tables)" = "${before}" ]
}

@test "after-notices: this repository's watch after a call runs in the copy, for the files handed on and an area's folders" {
    real_machine
    git init -q "${G}"
    git -C "${GUARD_ROOT}" archive HEAD | tar -x -C "${G}"
    # Let every write through, and leave the mark that has the area's folders looked at after it.
    cat > "${G}/agent-hooks/claude-code/area-guard.py" <<'PY'
import json, sys
from pathlib import Path
sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[2] / "_common")]
import area_marks, guard_places, settings_watch
event = json.load(sys.stdin)
settings_watch.started(event)
path = event["tool_input"]["file_path"]
if "/org/" in path:
    folder = path[:path.index("/org/") + 4]
    words = str(guard_places.words_folder() / "company.txt")
    area_marks.leave(event["session_id"], event["tool_use_id"],
                     [area_marks.AreaMark("company", folder, words, [(Path(folder), True)], ())])
PY
    commit_version
    mkdir -p "${T}/staged"
    printf '%s\n' "file:~/out/* company" '* outside' > "${T}/staged/destinations.txt"
    {
        write_use w1 1 "${H}/out/a.md" "signed ${SENTINEL}"
        write_use w2 1 "${H}/org/a.md" "signed ${SENTINEL}"
        write_use w3 1 "${H}/out/b.md" "plain"
    } > "${R}/s.jsonl"
    before="$(snapshot)"
    count v --repo "${G}" --records "${R}"
    [ "${status}" -eq 0 ]
    [ "$(line notices)" = "notices=1 notes=0" ]
    count v --repo "${G}" --records "${R}" --after-settings "${T}/staged"
    [ "${status}" -eq 0 ]
    [ "$(line notices)" = "notices=2 notes=0" ]
    [ "$(line kind)" = $'kind\tnames=2 copies=0 place=0 secret=0 other=0' ]
    [ "$(snapshot)" = "${before}" ]
}
