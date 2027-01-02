#!/usr/bin/env bats
# git-hooks/_internal/commit_checks.py, with agent-hooks/claude-code/looked_files.py — what a check found nothing in
# is read once: a later commit of the same content takes the result, and anything that could change it reads again.
#
# The guard runs from a copy laid out as an installed one (`<root>/tools/<name>`, the only layout whose git hooks
# take kept results), in which the word matcher and gitleaks each say in a log that they ran.

load ../_internal/helpers
load ../_internal/secret-keys

setup() {
    setup_words
    mk_key
    ROOT="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/platform"
    GUARD="${ROOT}/tools/guard"
    mkdir -p "${GUARD}" "${ROOT}/config/guard" "${BATS_TEST_TMPDIR}/bin"
    cp -R "${GUARD_ROOT}/_common" "${GUARD_ROOT}/agent-hooks" "${GUARD_ROOT}/git-hooks" "${GUARD_ROOT}/scanners" \
        "${GUARD}/"
    export AGENT_PLATFORM_ROOT="${ROOT}"
    unset AREA_GUARD_STATE
    KEPT="${ROOT}/state/guard/marks/looked"
    export SCAN_LOG="${BATS_TEST_TMPDIR}/scans"
    python3 - "${GUARD}/scanners/words/_internal/scan_files.pl" <<'PY'
import sys

said = open(sys.argv[1]).read()
ran = 'if ($ENV{SCAN_LOG}) { my $log; open($log, ">>", "$ENV{SCAN_LOG}.names") and print $log "ran\\n"; }\n'
assert "use warnings;\n" in said
open(sys.argv[1], "w").write(said.replace("use warnings;\n", "use warnings;\n" + ran))
PY
    printf '#!/bin/sh\necho ran >> "%s.secret"\nexec "%s" "$@"\n' "${SCAN_LOG}" "$(command -v gitleaks)" \
        > "${BATS_TEST_TMPDIR}/bin/gitleaks"
    chmod +x "${BATS_TEST_TMPDIR}/bin/gitleaks"
    export PATH="${BATS_TEST_TMPDIR}/bin:${PATH}"
    mk_repo synforger
}

# commit_check — the pre-commit of the installed copy.
commit_check() { run bash "${GUARD}/git-hooks/pre-commit"; }
# runs <secret|names> — how many times that check read something.
runs() { if [ -f "${SCAN_LOG}.$1" ]; then grep -c '' "${SCAN_LOG}.$1"; else echo 0; fi; }
# read_times <secret> <names> — the two checks read that many times.
read_times() {
    [ "$(runs secret)" -eq "$1" ] && [ "$(runs names)" -eq "$2" ] && return 0
    echo "secret ran $(runs secret), names ran $(runs names)"
    return 1
}
stage() { printf '%s\n' "$2" > "$1" && git add -- "$1"; }
passes() { commit_check; [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }; }
stops() { commit_check; [ "${status}" -eq 1 ] || { echo "status=${status} ${output}"; return 1; }; }
kept_entries() { find "${KEPT}" -type f ! -name swept; }
# age — every kept result was written 90000 s ago.
age() {
    python3 - $(kept_entries) <<'PY'
import json
import sys

for path in sys.argv[1:]:
    with open(path) as opened:
        records = [json.loads(line) for line in opened.read().split("\n") if line]
    with open(path, "w") as opened:
        opened.write("".join(json.dumps([key, when - 90000, lines]) + "\n" for key, when, lines in records))
PY
}
# forge <folder> <path> — a result saying the word check found nothing in the staged content of <path>, written
# into <folder> under the very key the check asks for.
forge() {
    python3 - "${GUARD}" "$1" "$2" "$(git rev-parse ":$2")" <<'PY'
import sys
from pathlib import Path

guard, folder, name, blob = sys.argv[1:]
sys.path[:0] = [f"{guard}/agent-hooks/claude-code", f"{guard}/_common"]
import looked_files

looked = looked_files.LookedFiles.of_words(__import__("os").environ["ANON_WORDS_FILE"], Path.cwd(), Path(folder))
looked.keep({looked.key(Path(name).name, blob): None})
PY
}

@test "commit-checks: the same staged content is read once, by the key scan and by the word scan" {
    stage a.txt "nothing here"
    passes
    read_times 1 1
    passes
    read_times 1 1
}

@test "commit-checks: one letter changed is read again" {
    stage a.txt "nothing here"
    passes
    stage a.txt "nothing hera"
    passes
    read_times 2 2
}

@test "commit-checks: only the file not read before is read" {
    stage a.txt "nothing here"
    passes
    stage b.txt "signed ${SENTINEL}"
    stops
    [[ "${output}" == *"/b.txt:1:"* ]] && [[ "${output}" != *"/a.txt:"* ]]
}

@test "commit-checks: a word found is found again, never taken as kept" {
    stage a.txt "signed ${SENTINEL}"
    stops
    stops
    [ "$(runs names)" -eq 2 ] || { echo "names ran $(runs names)"; return 1; }
}

@test "commit-checks: a key found is found again, never taken as kept" {
    stage a.txt "token = \"${FAKE_KEY}\""
    stops
    stops
    [ "$(runs secret)" -eq 2 ]
}

@test "commit-checks: a line added to the word list is held to content read before it" {
    stage a.txt "the plan of zebrafish"
    passes
    printf 'zebrafish\n' >> "${ANON_WORDS_FILE}"
    stops
}

@test "commit-checks: another word list is held to content read before it" {
    stage a.txt "the plan of zebrafish"
    passes
    printf 'zebrafish\n' > "${BATS_TEST_TMPDIR}/strict.txt"
    ANON_WORDS_FILE="${BATS_TEST_TMPDIR}/strict.txt" stops
}

@test "commit-checks: after the guard's scanners changed, the content is read again" {
    stage a.txt "nothing here"
    passes
    printf '# one more form\n' >> "${GUARD}/scanners/words/_internal/scan_files.pl"
    printf '# one more rule\n' >> "${GUARD}/scanners/secrets/_internal/gitleaks.toml"
    passes
    read_times 2 2
}

@test "commit-checks: another gitleaks is not answered for by what the first one found" {
    stage a.txt "token = \"${FAKE_KEY}\""
    printf '#!/bin/sh\ncat > /dev/null\necho "[]"\n' > "${BATS_TEST_TMPDIR}/bin/blind"
    mkdir "${BATS_TEST_TMPDIR}/blind" && mv "${BATS_TEST_TMPDIR}/bin/blind" "${BATS_TEST_TMPDIR}/blind/gitleaks"
    chmod +x "${BATS_TEST_TMPDIR}/blind/gitleaks"
    PATH="${BATS_TEST_TMPDIR}/blind:${PATH}" commit_check
    [ "${status}" -eq 0 ]
    stops
}

@test "commit-checks: a kept result that is broken, or of another key, is read again" {
    stage a.txt "nothing here"
    passes
    local entry
    for entry in $(kept_entries); do printf '["' > "${entry}"; done
    passes
    read_times 2 2
    for entry in $(kept_entries); do printf '["another", %s, null]\n' "$(date +%s)" > "${entry}"; done
    passes
    read_times 3 3
}

@test "commit-checks: a kept word result that names a line is not taken as clean" {
    stage a.txt "nothing here"
    passes
    local entry
    for entry in $(kept_entries); do sed -i.bak 's/null]$/[1]]/' "${entry}" && rm "${entry}.bak"; done
    passes
    [ "$(runs names)" -eq 2 ]
}

@test "commit-checks: a kept result older than a day is read again" {
    stage a.txt "nothing here"
    passes
    age
    passes
    read_times 2 2
}

@test "commit-checks: where nothing can be kept, every commit reads" {
    mkdir -p "${KEPT%/*}" && : > "${KEPT}"
    stage a.txt "nothing here"
    passes
    passes
    read_times 2 2
}

@test "commit-checks: a variable ahead of the command does not move where a commit takes results from" {
    stage a.txt "signed ${SENTINEL}"
    forge "${BATS_TEST_TMPDIR}/elsewhere/looked" a.txt
    AREA_GUARD_STATE="${BATS_TEST_TMPDIR}/elsewhere" stops
    # the entry is well formed: in the guard's own folder it is taken
    forge "${KEPT}" a.txt
    passes
}

@test "commit-checks: a guard that is not installed under a platform root keeps nothing" {
    stage a.txt "nothing here"
    mv "${ROOT}/config" "${BATS_TEST_TMPDIR}/config-gone"
    passes
    passes
    read_times 2 2
}

@test "commit-checks: content kept as clean under a name the scan leaves out is read under another name" {
    stage a.lock "signed ${SENTINEL}"
    passes
    git mv -f a.lock a.txt
    stops
}

@test "commit-checks: a replaced object is not answered for by the kept result of what it replaces" {
    stage a.txt "nothing here"
    passes
    local clean dirty
    clean="$(git rev-parse :a.txt)"
    dirty="$(printf 'signed %s\n' "${SENTINEL}" | git hash-object -w --stdin)"
    git replace "${clean}" "${dirty}"
    stops
    git replace -d "${clean}"
    passes
}

@test "commit-checks: nothing is kept of content that is not what git's object id names" {
    printf 'signed %s\n' "${SENTINEL}" > a.txt && git add a.txt
    local dirty clean
    dirty="$(git rev-parse :a.txt)"
    clean="$(printf 'nothing here\n' | git hash-object -w --stdin)"
    git replace "${dirty}" "${clean}"
    passes
    git replace -d "${dirty}"
    stops
}

@test "commit-checks: a private key split between two files is looked for however often one of them was read" {
    local begin="-----BEGIN RSA PRIVATE ""KEY-----" end="-----END RSA PRIVATE ""KEY-----" body
    body="$(printf 'MIIEowIBAAKCAQEA%.0s' 1 2 3 4 5 6)"
    stage b.txt "$(printf '%s\n%s' "${body}" "${end}")"
    passes
    stage a.txt "$(printf '%s\n%s' "${begin}" "${body}")"
    stops
}

@test "commit-checks: a private key split between two files, its head in base64, stops every commit of it" {
    local begin="-----BEGIN RSA PRIVATE ""KEY-----" end="-----END RSA PRIVATE ""KEY-----" body
    body="$(python3 -c 'import random, string
made = random.Random(7)
print("\n".join("".join(made.choices(string.ascii_letters + string.digits, k=64)) for _ in range(12)))')"
    stage a.txt "a: $(printf '%s\n%s\n' "${begin}" "${body}" | base64 | tr -d '\n')"
    stage b.txt "$(printf '%s\n%s' "${body}" "${end}")"
    stops
    stops
    stops
}

@test "commit-checks: a key secret-allow.txt let through stops the commit once the line is gone" {
    stage a.txt "token = \"${FAKE_KEY}\""
    mkdir -p "${GUARD_CONFIG_DIR:?}"
    printf '*a.txt # a fixture\n' > "${GUARD_CONFIG_DIR}/secret-allow.txt"
    passes
    rm "${GUARD_CONFIG_DIR}/secret-allow.txt"
    stops
}

@test "commit-checks: what was read of a file after a call is not read again by its commit" {
    printf 'nothing here\nand nothing there\n' > a.txt
    sleep 0.2
    python3 - "${GUARD}" "${PWD}/a.txt" <<'PY'
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, f"{sys.argv[1]}/agent-hooks/claude-code")
import hand_after


class Judge:
    unchecked, unread, inside, unfinished, holders = {}, set(), set(), set(), {}

    def _shared(self):     # one look of its own: no other sheet's answers
        return None


path, found, deadline = Path(sys.argv[2]), {}, time.monotonic() + 30
hand_after._Judge._names(Judge(), {(os.environ["ANON_WORDS_FILE"], None): [path]}, found, deadline)
hand_after._Judge._secrets(Judge(), [path], found, deadline)
assert not found, found
PY
    read_times 1 1
    git add a.txt
    passes
    read_times 1 1
}

@test "commit-checks: the push of a commit does not show gitleaks its lines again" {
    stage a.txt "nothing here"
    passes
    read_times 1 1
    # the message is read as the commit is made, and not again by the push either
    printf 'add\n' > "${BATS_TEST_TMPDIR}/message"
    run bash "${GUARD}/git-hooks/commit-msg" "${BATS_TEST_TMPDIR}/message"
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
    [ "$(runs secret)" -eq 2 ] || { echo "secret ran $(runs secret)"; return 1; }
    commit_bypassing_hooks "add"
    run bash -c "printf 'refs/heads/topic %s refs/heads/topic %s\n' \"$(git rev-parse HEAD)\" \"$(git rev-parse HEAD~1)\" \
        | bash '${GUARD}/git-hooks/pre-push' origin '${SYNFORGER_URL}'"
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
    [ "$(runs secret)" -eq 2 ] || { echo "secret ran $(runs secret)"; return 1; }
}

@test "commit-checks: two commits of one content at once both pass and leave whole entries" {
    stage a.txt "nothing here"
    bash "${GUARD}/git-hooks/pre-commit" > "${BATS_TEST_TMPDIR}/first" 2>&1 &
    passes
    wait $!
    local entry
    for entry in $(kept_entries); do
        jq -es 'length > 0 and all(.[]; length == 3 and (.[0] | length) == 64 and .[2] == null)' "${entry}" > /dev/null
    done
    passes
}

@test "commit-checks: a git too slow to name the repository's list does not let another list's result answer" {
    mv "${ANON_WORDS_FILE}" "${BATS_TEST_TMPDIR}/master.txt"
    unset ANON_WORDS_FILE
    export ANON_TRUTH_PATH="${BATS_TEST_TMPDIR}/master.txt"
    stage a.txt "the plan of zebrafish"
    passes
    printf 'zebrafish\n' > "${BATS_TEST_TMPDIR}/strict.txt"
    git config guard.wordlist "${BATS_TEST_TMPDIR}/strict.txt"
    printf '#!/bin/sh\ncase "$*" in *guard*wordlist*) sleep 2.5 ;; esac\nexec "%s" "$@"\n' "$(command -v git)" \
        > "${BATS_TEST_TMPDIR}/bin/git"
    chmod +x "${BATS_TEST_TMPDIR}/bin/git"
    stops
}

# --- the commit's message (git-hooks/_internal/message_checks.py) -------------------------------

# message_check <text> — the commit-msg of the installed copy over that message.
message_check() {
    printf '%s\n' "$1" > "${BATS_TEST_TMPDIR}/COMMIT_EDITMSG"
    run bash "${GUARD}/git-hooks/commit-msg" "${BATS_TEST_TMPDIR}/COMMIT_EDITMSG"
}
message_passes() { message_check "$1"; [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }; }
message_stops() { message_check "$1"; [ "${status}" -eq 1 ] || { echo "status=${status} ${output}"; return 1; }; }
# words_read <times> — the word scan ran that many times.
words_read() { [ "$(runs names)" -eq "$1" ] || { echo "names ran $(runs names)"; return 1; }; }

@test "commit-checks: a message found clean is not read for words again" {
    message_passes "docs: nothing here"
    message_passes "docs: nothing here"
    [[ "${output}" == *"anon-scan: clean"* ]]
    words_read 1
    message_passes "docs: nothing hera"
    words_read 2
}

@test "commit-checks: a word in a message is found again, never taken as kept" {
    message_stops "docs: signed ${SENTINEL}"
    message_stops "docs: signed ${SENTINEL}"
    words_read 2
}

@test "commit-checks: a line added to the word list is held to a message read before it" {
    message_passes "docs: the plan of zebrafish"
    printf 'zebrafish\n' >> "${ANON_WORDS_FILE}"
    message_stops "docs: the plan of zebrafish"
}

@test "commit-checks: after the word scan or the message checks changed, a message is read again" {
    message_passes "docs: nothing here"
    printf '# one more form\n' >> "${GUARD}/scanners/words/_internal/scan_files.pl"
    message_passes "docs: nothing here"
    words_read 2
    printf '# one more rule\n' >> "${GUARD}/git-hooks/_internal/message_checks.py"
    message_passes "docs: nothing here"
    words_read 3
}

@test "commit-checks: a message whose kept result is broken, cannot be read or cannot be kept is read" {
    message_passes "docs: nothing here"
    local entry
    for entry in $(kept_entries); do printf '["' > "${entry}"; done
    message_passes "docs: nothing here"
    words_read 2
    chmod 000 $(kept_entries)
    message_passes "docs: nothing here"
    words_read 3
    rm -rf "${KEPT}" && : > "${KEPT}"
    message_passes "docs: nothing here"
    message_passes "docs: nothing here"
    words_read 5
}

@test "commit-checks: a key in a message is looked for at every commit, whatever is kept of its words" {
    local message="docs: key = \"${FAKE_KEY}\""
    message_stops "${message}"
    message_stops "${message}"
    mkdir -p "${GUARD_CONFIG_DIR:?}"
    printf '%s # a fixture\n' "$(grep -o 'fp:[0-9a-f]*' <<< "${output}" | head -1)" \
        > "${GUARD_CONFIG_DIR}/secret-allow.txt"
    message_passes "${message}"
    words_read 1
    rm "${GUARD_CONFIG_DIR}/secret-allow.txt"
    message_stops "${message}"
}

@test "commit-checks: a message changed under the word scan is not kept as clean" {
    python3 - "${GUARD}/scanners/words/anon-scan.sh" <<'PY'
import sys

said = open(sys.argv[1]).read()
under = '[ -z "${CHANGED_UNDER:-}" ] || echo "docs: nothing here" > "${CHANGED_UNDER}"\n'
assert "set -uo pipefail\n" in said
open(sys.argv[1], "w").write(said.replace("set -uo pipefail\n", "set -uo pipefail\n" + under))
PY
    CHANGED_UNDER="${BATS_TEST_TMPDIR}/COMMIT_EDITMSG" message_passes "docs: signed ${SENTINEL}"
    message_stops "docs: signed ${SENTINEL}"
}

# failing_settings — git ends with 128 where it is asked for the settings a commit's checks go by, and the
# repository holds its commits to a list of its own, which no commit has read yet.
failing_settings() {
    git remote set-url origin "${OTHER_URL}"
    mv "${ANON_WORDS_FILE}" "${BATS_TEST_TMPDIR}/master.txt"
    unset ANON_WORDS_FILE
    export ANON_TRUTH_PATH="${BATS_TEST_TMPDIR}/master.txt"
    printf 'zebrafish\n' > "${BATS_TEST_TMPDIR}/strict.txt"
    git config guard.wordlist "${BATS_TEST_TMPDIR}/strict.txt"
    printf '#!/bin/sh\ncase "$*" in *config*guard*wordlist*) exit 128 ;; esac\nexec "%s" "$@"\n' "$(command -v git)" \
        > "${BATS_TEST_TMPDIR}/bin/git"
    chmod +x "${BATS_TEST_TMPDIR}/bin/git"
}

@test "commit-checks: a commit is refused where git cannot say its settings, not read with another list" {
    stage a.txt "the plan of zebrafish"
    failing_settings
    stops
    [[ "${output}" == *"git config ended with 128"* ]]
}

@test "commit-checks: a message is refused where git cannot say the settings, not read with another list" {
    failing_settings
    message_stops "docs: the plan of zebrafish"
    [[ "${output}" == *"git config ended with 128"* ]]
}

# stub_corpus — the installed copy's private-document scan is one that says which process it ran in, and ends as
# STUB_ENDS tells it; the repository is one whose commits only that scan reads.
stub_corpus() {
    git config guard.scope corpus
    cat > "${GUARD}/scanners/corpus/corpus-scan.py" <<'PY'
import os
import sys

with open(os.environ["SCAN_LOG"] + ".corpus", "w") as ran:
    ran.write(str(os.getpid()))
ends = os.environ.get("STUB_ENDS", "")
if ends == "raise":
    raise RuntimeError("the scan broke")
if ends == "words":
    sys.exit("the scan said why")
if ends:
    sys.exit(int(ends))
PY
}

@test "commit-checks: the private-document scan runs in the commit's own process, not in a python of its own" {
    stub_corpus
    stage a.txt "a plain line"
    bash -c 'echo $$ > "$1.hook" && exec bash "$2"' _ "${SCAN_LOG}" "${GUARD}/git-hooks/pre-commit"
    [ "$(cat "${SCAN_LOG}.corpus")" = "$(cat "${SCAN_LOG}.hook")" ]
}

@test "commit-checks: every way the private-document scan can end refuses the commit but a clean one" {
    stub_corpus
    stage a.txt "a plain line"
    local ends
    for ends in 1 2 raise words; do
        STUB_ENDS="${ends}" stops || return 1
    done
    [[ "${output}" == *"the scan said why"* ]]
    STUB_ENDS=0 passes
    passes
}

@test "commit-checks: the python of a commit and of its message loads nothing of the machine's site" {
    mkdir -p "${BATS_TEST_TMPDIR}/site"
    cat > "${BATS_TEST_TMPDIR}/site/sitecustomize.py" <<'PY'
import os
import sys

program = os.path.basename(next((word for word in sys.orig_argv[1:] if word.endswith(".py")), ""))
if program in ("commit_checks.py", "message_checks.py"):
    with open(os.environ["SCAN_LOG"] + ".site", "a") as ran:
        ran.write(program + "\n")
PY
    stage a.txt "a plain line"
    PYTHONPATH="${BATS_TEST_TMPDIR}/site" passes
    PYTHONPATH="${BATS_TEST_TMPDIR}/site" message_passes "docs: a plain line"
    [ ! -e "${SCAN_LOG}.site" ] || { cat "${SCAN_LOG}.site"; return 1; }
}

@test "commit-checks: git is asked for replaced objects while the other checks run, ahead of the word scan" {
    stage a.txt "a plain line"
    printf '#!/bin/sh\necho "$*" >> "%s.git"\nexec "%s" "$@"\n' "${SCAN_LOG}" "$(command -v git)" \
        > "${BATS_TEST_TMPDIR}/bin/git"
    chmod +x "${BATS_TEST_TMPDIR}/bin/git"
    passes
    local asked added
    asked="$(grep -n 'refs/replace/' "${SCAN_LOG}.git" | head -1 | cut -d: -f1)"
    added="$(grep -n 'diff --cached --text' "${SCAN_LOG}.git" | head -1 | cut -d: -f1)"
    [ "${asked}" -lt "${added}" ] || { cat "${SCAN_LOG}.git"; return 1; }
}

@test "commit-checks: the repository's kind and the allowed addresses are asked of git at once" {
    mkdir -p "${BATS_TEST_TMPDIR}/slow"
    cat > "${BATS_TEST_TMPDIR}/slow/git" <<STUB
#!/bin/bash
case " \$* " in
    *exemptprefix*) : > "${BATS_TEST_TMPDIR}/slow/kind" ;;
    *" guard.allowedEmails "*) : > "${BATS_TEST_TMPDIR}/slow/allowed" ;;
    *) exec "$(command -v git)" "\$@" ;;
esac
for _ in \$(seq 100); do
    [ -e "${BATS_TEST_TMPDIR}/slow/kind" ] && [ -e "${BATS_TEST_TMPDIR}/slow/allowed" ] &&
        exec "$(command -v git)" "\$@"
    sleep 0.02
done
echo alone >> "${BATS_TEST_TMPDIR}/slow/alone"
exec "$(command -v git)" "\$@"
STUB
    chmod +x "${BATS_TEST_TMPDIR}/slow/git"
    stage a.txt "a plain line"
    PATH="${BATS_TEST_TMPDIR}/slow:${PATH}" passes
    [ -e "${BATS_TEST_TMPDIR}/slow/kind" ]
    [ ! -e "${BATS_TEST_TMPDIR}/slow/alone" ]
}

@test "commit-checks: a commit and a message whose shell told no kind are refused" {
    stage a.txt "a plain line"
    printf 'docs: a plain line\n' > "${BATS_TEST_TMPDIR}/COMMIT_EDITMSG"
    local kind
    for kind in "" "a plain word"; do
        printf '%s' "${kind}" > "${BATS_TEST_TMPDIR}/kind"
        run python3 "${GUARD}/git-hooks/_internal/commit_checks.py" "${BATS_TEST_TMPDIR}/kind" 0 /dev/null "${PWD}"
        [ "${status}" -eq 1 ] || { echo "commit, ${kind}: ${status} ${output}"; return 1; }
        [[ "${output}" == *"kind of this repository could not be told"* ]]
        run python3 "${GUARD}/git-hooks/_internal/message_checks.py" "${BATS_TEST_TMPDIR}/kind" 0 \
            "${BATS_TEST_TMPDIR}/COMMIT_EDITMSG"
        [ "${status}" -eq 1 ] || { echo "message, ${kind}: ${status} ${output}"; return 1; }
        [[ "${output}" == *"kind of this repository could not be told"* ]]
    done
}

# The hooks run under whatever `bash` the caller's PATH finds: a git started outside a shell may find the one macOS
# ships, and the pipes the checks are handed must reach them from it too.
@test "commit-checks: the bash macOS ships hands the checks what they read through pipes" {
    [ -x /bin/bash ] || skip "no /bin/bash"
    stage a.txt "a plain line"
    run /bin/bash "${GUARD}/git-hooks/pre-commit"
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
    printf 'docs: a plain line\n' > "${BATS_TEST_TMPDIR}/COMMIT_EDITMSG"
    run /bin/bash "${GUARD}/git-hooks/commit-msg" "${BATS_TEST_TMPDIR}/COMMIT_EDITMSG"
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
    stage b.txt "contains ${SENTINEL} here"
    run /bin/bash "${GUARD}/git-hooks/pre-commit"
    [ "${status}" -eq 1 ] || { echo "status=${status} ${output}"; return 1; }
    git config user.email stranger@example.com
    run /bin/bash "${GUARD}/git-hooks/pre-commit"
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"identity mismatch"* ]]
}
