#!/usr/bin/env bats
# agent-hooks/claude-code/looked_files.py (with hand_after.py, which asks it) — what the key scan and the word scan
# found in a file is kept once for every session, and taken only while the file, the scanner and what the scanner
# reads are all as they were.
#
# The guard runs from a copy in which each scan says in a log which files it was run on: the key scan is a stand-in
# that finds a made-up key, the word scan is the guard's own with one line added.

load ../../_internal/helpers
load _internal/verdicts
load _internal/hand-after

setup() {
    hand_setup
    export SCAN_LOG="${BATS_TEST_TMPDIR}/scans"
    TREE="${BATS_TEST_TMPDIR}/guard"
    mkdir -p "${TREE}" "${H}/work"
    cp -R "${GUARD_ROOT}/agent-hooks" "${GUARD_ROOT}/git-hooks" "${GUARD_ROOT}/_common" "${GUARD_ROOT}/scanners" "${TREE}/"
    cat > "${TREE}/scanners/secrets/secret-scan.py" <<'PY'
import os
import sys

log = os.environ["SCAN_LOG"]
files, report = [word for word in sys.argv[1:] if word != "--binaries-as-runs"], None
if files[:1] == ["--report-fd"]:
    report, files = int(files[1]), files[2:]
with open(log + ".secret", "a") as ran:
    ran.write(" ".join(os.path.basename(name) for name in files) + "\n")
if os.path.exists(log + ".broken"):
    sys.exit(2)
hits, answers = [], []
for number, name in enumerate(files):
    with open(name, errors="replace") as opened:
        at = [line_at for line_at, line in enumerate(opened.read().split("\n"), 1) if "FAKE" + "KEY" in line]
    hits += [f"{name}:{line_at}: api key" for line_at in at]
    answers.append(f"{number} {'h' if at else '-'} {','.join(map(str, at)) or '-'}\n")
    if os.path.exists(log + ".rewrite"):     # a command still writing the file while it is read
        with open(name, "a") as opened:
            opened.write("FAKE" + "KEY\n")
if hits:
    print("\n".join(hits))
if report is not None:
    os.write(report, "".join([*answers, "end\n"]).encode())
sys.exit(1 if hits else 0)
PY
    python3 - "${TREE}/scanners/words/anon-scan.sh" <<'PY'
import sys

path = sys.argv[1]
said = open(path).read()
ran = '(for name in ${files[@]+"${files[@]}"}; do printf "%q " "${name##*/}"; done; echo) >> "${SCAN_LOG}.names"\n'
ahead = "# Run with no file as well"
assert said.count(ahead) == 1
open(path, "w").write(said.replace(ahead, ran + ahead))
PY
    AFTER="${TREE}/agent-hooks/claude-code/handed.py"
    LOOKED="${AREA_GUARD_STATE}/looked"
    W="${H}/work"
    TABLE="${H}/.config/anon-words/company.txt"
}

# settle — a file is not kept while its stamps may still be those of a later write.
settle() { sleep 0.2; }
# look <secret|names> <file>... — one session's look: what _Judge says of the files, a line a finding
# (`<name> <kind> <its lines>`), then what could not be checked. WORDS_IN=<folder>: the scan picks its list there.
look() {
    python3 - "${TREE}/agent-hooks/claude-code" "${TABLE}" "${WORDS_IN:-}" "$@" <<'PY'
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import hand_after

# WRITES_LOG: how often the look wrote where the results are kept (a write, a file opened to be written through,
# a rename, a removal)
if log := os.environ.get("WRITES_LOG"):
    place, held, counted = os.environ["AREA_GUARD_STATE"] + "/looked", set(), []
    real_open, real_write = os.open, os.write

    def opened(path, *args, **kwargs):
        fd = real_open(path, *args, **kwargs)
        held.discard(fd)
        if str(path).startswith(place):
            held.add(fd)
        return fd

    def written(fd, data):
        if fd in held:
            counted.append("write")
        return real_write(fd, data)

    def audit(event, args):
        if event in ("os.rename", "os.remove") or event == "open" and args[1] and set(args[1]) & set("wax+"):
            if str(args[0]).startswith(place):
                counted.append(event)

    os.open, os.write = opened, written
    sys.addaudithook(audit)


class Judge:
    unchecked, unread, inside, unfinished, holders = {}, set(), set(), set(), {}

    def _shared(self):     # one look of its own: no other sheet's answers
        return None


table, folder, check, files = sys.argv[2], sys.argv[3], sys.argv[4], [Path(name) for name in sys.argv[5:]]
found, judge, deadline = {}, Judge(), time.monotonic() + 30
if check == "secret":
    hand_after._Judge._secrets(judge, files, found, deadline)
else:
    group = (None, Path(folder)) if folder else (table, None)
    hand_after._Judge._names(judge, {group: files}, found, deadline)
for path in sorted(found):
    for kind, lines in found[path].items():
        print(path.name.encode("unicode_escape").decode(), kind, ",".join(map(str, sorted(set(lines)))))
for what in sorted(judge.unchecked):
    print("unchecked:", what)
if log:
    with open(log, "w") as out:
        out.write(f"{len(counted)}\n")
PY
}
# runs <secret|names> — how many times that scan ran.
runs() { if [ -f "${SCAN_LOG}.$1" ]; then grep -c '' "${SCAN_LOG}.$1"; else echo 0; fi; }
# said <check> <file> <expected output> — a look says just that.
said() {
    run look "$1" "$2"
    [ "${status}" -eq 0 ] && [ "${output}" = "$3" ] && return 0
    echo "status=${status} output=${output}"
    return 1
}
# same_times <model> <file> — the file is given the modification time of the model.
same_times() {
    python3 -c 'import os, sys; held = os.stat(sys.argv[1]); os.utime(sys.argv[2], ns=(held.st_atime_ns, held.st_mtime_ns))' "$1" "$2"
}
# store — the files the results are kept in; records — their lines, each [key, when written, lines].
store() { find "${LOOKED}" -type f -name '*.jsonl'; }
records() { find "${LOOKED}" -type f -name '*.jsonl' -exec cat {} + | grep -v '^$'; }
# entries — how many results are kept.
entries() { records | jq -r '.[0]' | sort -u | grep -c ''; }
# age <store>... — every result in them was written 90000 s ago, and so was the file.
age() {
    python3 - "$@" <<'PY'
import json
import os
import sys
import time

for path in sys.argv[1:]:
    with open(path) as opened:
        records = [json.loads(line) for line in opened.read().split("\n") if line]
    with open(path, "w") as opened:
        opened.write("".join(json.dumps([key, when - 90000, lines]) + "\n" for key, when, lines in records))
    os.utime(path, (time.time() - 90000,) * 2)
PY
}
# past <file> — the time of the file is 90000 s ago.
past() { python3 -c 'import os, sys, time; os.utime(sys.argv[1], (time.time() - 90000,) * 2)' "$1"; }

@test "looked-files: a second session is told of a key from the first one's scan, which runs once" {
    # each call holds what was written here, however late a loaded machine starts the hook after it
    export EXTRA_MS=30000
    began
    printf 'one\nkey=%s\n' "FAKE""KEY-1" > "${PUBLIC}/a.txt"
    settle
    after toolu_1 Bash "${PUBLIC}"
    reported
    told_of "${PUBLIC}/a.txt" secret:2
    SESSION=s2 after toolu_2 Bash "${PUBLIC}"
    reported
    told_of "${PUBLIC}/a.txt" secret:2
    [ "$(runs secret)" -eq 1 ] || { cat "${SCAN_LOG}.secret"; return 1; }
    # the line numbers are kept, never the value, in a file of its owner alone
    ! grep -r "KEY-1" "${LOOKED}"
    [ "$(find "${LOOKED}" -type f ! -perm 600 | wc -l | tr -d ' ')" -eq 0 ]
}

@test "looked-files: a second session is told of a word from the first one's scan, without the word kept" {
    printf 'settings\nsigned %s\n' "${SENTINEL}" > "${W}/a.txt"
    printf 'nothing here\n' > "${W}/b.txt"
    settle
    run look names "${W}/a.txt" "${W}/b.txt"
    [ "${output}" = "a.txt names 2" ] || { echo "${output}"; return 1; }
    run look names "${W}/a.txt" "${W}/b.txt"
    [ "${output}" = "a.txt names 2" ] || { echo "${output}"; return 1; }
    [ "$(runs names)" -eq 1 ]
    ! grep -r -e "${SENTINEL}" -e signed -e a.txt "${LOOKED}"
}

@test "looked-files: a hit with no line to name, as in a binary file, stays a hit when it is taken" {
    printf 'a\0\0 the build left the name %s in it here \0' "${SENTINEL}" > "${W}/a.bin"
    settle
    said names "${W}/a.bin" "a.bin names "
    said names "${W}/a.bin" "a.bin names "
    [ "$(runs names)" -eq 1 ]
}

@test "looked-files: a zip a word is in is not kept as clean beside a file that is told" {
    printf 'signed %s\n' "${SENTINEL}" > "${W}/inside.txt"
    printf 'signed %s\n' "${SENTINEL}" > "${W}/b.txt"
    (cd "${W}" && zip -q a.zip inside.txt)
    settle
    look names "${W}/a.zip" "${W}/b.txt"
    look names "${W}/a.zip" "${W}/b.txt"
    [ "$(cat "${SCAN_LOG}.names")" = "$(printf 'a.zip b.txt \na.zip ')" ] || { cat "${SCAN_LOG}.names"; return 1; }
}

@test "looked-files: a file whose name begins with another's is told its own hit, kept as its own" {
    local odd
    odd="$(printf 'no\342\200\250te.txt')"
    printf 'the plan of %s\n' "${SENTINEL}" | tee "${W}/notes" "${W}/notes:2" "${W}/a.txt" > "${W}/${odd}"
    settle
    look names "${W}/notes" "${W}/notes:2"
    look names "${W}/a.txt" "${W}/${odd}"
    [ "$(runs names)" -eq 2 ]
    said names "${W}/notes:2" "notes:2 names 1"
    said names "${W}/${odd}" 'no\u2028te.txt names 1'
    [ "$(runs names)" -eq 2 ] || { cat "${SCAN_LOG}.names"; return 1; }
}

@test "looked-files: a file that could not be read, under a name that breaks a line, is not kept as clean" {
    local odd
    odd="$(printf 'no\342\200\250te.zip')"
    printf 'the plan of %s\n' "${SENTINEL}" > "${W}/a.txt"
    printf 'PK\003\004broken' > "${W}/${odd}"
    settle
    look names "${W}/a.txt" "${W}/${odd}"
    look names "${W}/${odd}"
    [ "$(runs names)" -eq 2 ] || { cat "${SCAN_LOG}.names"; return 1; }
}

@test "looked-files: content changed with the size and the modification time kept is scanned again" {
    printf 'nothing\n' > "${W}/a.txt"
    cp -p "${W}/a.txt" "${W}/times"
    settle
    said secret "${W}/a.txt" ""
    printf 'FAKE%s\n' "KEY" > "${W}/a.txt"
    same_times "${W}/times" "${W}/a.txt"
    settle
    said secret "${W}/a.txt" "a.txt secret 1"
    [ "$(runs secret)" -eq 2 ]
}

@test "looked-files: a file made again under the same name is scanned again" {
    printf 'nothing\n' > "${W}/a.txt"
    settle
    said secret "${W}/a.txt" ""
    printf 'FAKE%s\n' "KEY" > "${W}/new"
    same_times "${W}/a.txt" "${W}/new"
    mv "${W}/new" "${W}/a.txt"
    settle
    said secret "${W}/a.txt" "a.txt secret 1"
}

@test "looked-files: a link led to another file is scanned again" {
    printf 'nothing\n' > "${W}/clean"
    printf 'FAKE%s\n' "KEY" > "${W}/held"
    same_times "${W}/clean" "${W}/held"
    ln -s "${W}/clean" "${W}/a"
    settle
    said secret "${W}/a" ""
    ln -sfn "${W}/held" "${W}/a"
    said secret "${W}/a" "a secret 1"
}

@test "looked-files: after a line of the word list changed, the file is scanned again" {
    printf 'the plan of zebrafish\n' > "${W}/a.txt"
    settle
    said names "${W}/a.txt" ""
    printf 'zebrafish\n' >> "${TABLE}"
    said names "${W}/a.txt" "a.txt names 1"
    [ "$(runs names)" -eq 2 ]
}

@test "looked-files: with no table, the list the repository is committed with is what the result goes by" {
    printf 'the plan of zebrafish\n' > "${PUBLIC}/a.txt"
    printf 'otter\n' > "${W}/list"
    git -C "${PUBLIC}" config guard.wordlist "${W}/list"
    settle
    WORDS_IN="${PUBLIC}" said names "${PUBLIC}/a.txt" ""
    WORDS_IN="${PUBLIC}" said names "${PUBLIC}/a.txt" ""
    [ "$(runs names)" -eq 1 ]
    printf 'zebrafish\n' >> "${W}/list"
    WORDS_IN="${PUBLIC}" said names "${PUBLIC}/a.txt" "a.txt names 1"
    # another list for the repository, too
    printf 'otter\n' > "${W}/other"
    git -C "${PUBLIC}" config guard.wordlist "${W}/other"
    WORDS_IN="${PUBLIC}" said names "${PUBLIC}/a.txt" ""
}

@test "looked-files: after a scanner or secret-allow.txt changed, the file is scanned again" {
    printf 'nothing\n' > "${W}/a.txt"
    settle
    said secret "${W}/a.txt" ""
    said names "${W}/a.txt" ""
    printf '# one more rule\n' >> "${TREE}/scanners/secrets/secret-scan.py"
    printf '# one more form\n' >> "${TREE}/scanners/words/_internal/scan_files.pl"
    said secret "${W}/a.txt" ""
    said names "${W}/a.txt" ""
    [ "$(runs secret)" -eq 2 ] && [ "$(runs names)" -eq 2 ]
    printf '*/a.txt # a fixture\n' > "${GUARD_CONFIG_DIR}/secret-allow.txt"
    said secret "${W}/a.txt" ""
    [ "$(runs secret)" -eq 3 ]
}

@test "looked-files: where git does not name the repository's list in time, nothing kept is taken" {
    printf 'the plan of zebrafish\n' > "${PUBLIC}/a.txt"
    settle
    mkdir -p "${BATS_TEST_TMPDIR}/slow"
    printf '#!/bin/sh\ncase "$*" in *guard.wordlist*) sleep 2.5 ;; esac\nexec "%s" "$@"\n' "$(command -v git)" \
        > "${BATS_TEST_TMPDIR}/slow/git"
    chmod +x "${BATS_TEST_TMPDIR}/slow/git"
    PATH="${BATS_TEST_TMPDIR}/slow:${PATH}" WORDS_IN="${PUBLIC}" said names "${PUBLIC}/a.txt" ""
    PATH="${BATS_TEST_TMPDIR}/slow:${PATH}" WORDS_IN="${PUBLIC}" said names "${PUBLIC}/a.txt" ""
    [ "$(runs names)" -eq 2 ]
    # and nothing is written that no later look could take
    [ -z "$(store)" ]
}

@test "looked-files: what was found in a file rewritten while it was scanned is not kept" {
    printf 'nothing\n' > "${W}/a.txt"
    settle
    : > "${SCAN_LOG}.rewrite"
    said secret "${W}/a.txt" ""
    [ ! -e "${LOOKED}" ] || [ "$(entries)" -eq 0 ]
    rm "${SCAN_LOG}.rewrite"
    said secret "${W}/a.txt" "a.txt secret 2"
}

@test "looked-files: a scan that could not be made is not kept" {
    printf 'FAKE%s\n' "KEY" > "${W}/a.txt"
    settle
    : > "${SCAN_LOG}.broken"
    said secret "${W}/a.txt" "unchecked: key values in files changed here"
    rm "${SCAN_LOG}.broken"
    said secret "${W}/a.txt" "a.txt secret 1"
    [ "$(runs secret)" -eq 2 ]
}

@test "looked-files: a file that opens a private key goes last in the run and is scanned every time" {
    printf -- '-----BEGIN %s KEY-----\n' "RSA PRIVATE" > "${W}/a.pem"
    printf 'nothing\n' > "${W}/b.txt"
    settle
    look secret "${W}/a.pem" "${W}/b.txt"
    look secret "${W}/a.pem" "${W}/b.txt"
    [ "$(cat "${SCAN_LOG}.secret")" = "$(printf 'b.txt a.pem\na.pem')" ] || { cat "${SCAN_LOG}.secret"; return 1; }
}

@test "looked-files: two sessions that write the same results at once leave whole entries" {
    local n files=()
    for n in 1 2 3 4 5 6 7 8; do
        printf 'FAKE%s\n' "KEY" > "${W}/${n}.txt"
        files+=("${W}/${n}.txt")
    done
    settle
    look secret "${files[@]}" > "${W}/first" &
    look secret "${files[@]}" > "${W}/second"
    wait $!
    cmp "${W}/first" "${W}/second"
    [ "$(entries)" -eq 8 ]
    records | jq -es 'all(.[]; length == 3 and (.[0] | length) == 64 and (.[1] | type) == "number" and .[2] == [1])' \
        > /dev/null
    [ "$(find "${LOOKED}" -type f ! -perm 600 | wc -l | tr -d ' ')" -eq 0 ]
}

@test "looked-files: an entry that is broken, or of another key, is not taken" {
    printf 'FAKE%s\n' "KEY" > "${W}/a.txt"
    settle
    said secret "${W}/a.txt" "a.txt secret 1"
    local entry
    entry="$(store)"
    printf '["' > "${entry}"
    said secret "${W}/a.txt" "a.txt secret 1"
    printf '["another", %s, null]\n' "$(date +%s)" > "${entry}"
    said secret "${W}/a.txt" "a.txt secret 1"
    [ "$(runs secret)" -eq 3 ]
}

@test "looked-files: where the folder cannot be written, the look says what it found all the same" {
    mkdir -p "${AREA_GUARD_STATE}"
    : > "${LOOKED}"
    printf 'FAKE%s\n' "KEY" > "${W}/a.txt"
    settle
    said secret "${W}/a.txt" "a.txt secret 1"
    said secret "${W}/a.txt" "a.txt secret 1"
    [ "$(runs secret)" -eq 2 ]
}

@test "looked-files: an entry older than a day is not taken, and is removed by the next sweep" {
    printf 'nothing\n' > "${W}/a.txt"
    printf 'nothing else\n' > "${W}/b.txt"
    settle
    said secret "${W}/a.txt" ""
    local old
    old="$(records | jq -r '.[0]')"
    age "$(store)"
    past "${LOOKED}/swept"
    said secret "${W}/b.txt" ""
    ! records | grep -q "${old}" || { records; return 1; }
    [ "$(entries)" -eq 1 ]
    said secret "${W}/a.txt" ""
    [ "$(runs secret)" -eq 3 ]
}

@test "looked-files: what one run finds in 200 files is kept in five writes at the most" {
    local n files=()
    for n in $(seq 1 200); do
        printf 'nothing %s\n' "${n}" > "${W}/${n}.txt"
        files+=("${W}/${n}.txt")
    done
    settle
    WRITES_LOG="${BATS_TEST_TMPDIR}/writes" look secret "${files[@]}"
    [ "$(entries)" -eq 200 ]
    [ "$(cat "${BATS_TEST_TMPDIR}/writes")" -le 5 ] || { cat "${BATS_TEST_TMPDIR}/writes"; return 1; }
    look secret "${files[@]}"
    [ "$(runs secret)" -eq 2 ] || { echo "secret ran $(runs secret)"; return 1; }
}

@test "looked-files: two sessions that keep different results at once lose none of them" {
    cat > "${BATS_TEST_TMPDIR}/keeper.py" <<'PY'
import sys

sys.path[:0] = [sys.argv[1] + "/agent-hooks/claude-code", sys.argv[1] + "/_common"]
import looked_files

looked = looked_files.LookedFiles.of_key_values()
if sys.argv[2] == "keep":
    for n in range(200):
        looked.keep({looked.key(f"{sys.argv[3]}-{n}-{m}", "content"): [m + 1, n + 10] for m in range(5)})
else:
    print(sum(looked.kept(looked.key(f"{who}-{n}-{m}", "content")) != ([m + 1, n + 10],)
              for who in ("one", "two") for n in range(200) for m in range(5)))
PY
    python3 "${BATS_TEST_TMPDIR}/keeper.py" "${TREE}" keep one &
    python3 "${BATS_TEST_TMPDIR}/keeper.py" "${TREE}" keep two
    wait $!
    run python3 "${BATS_TEST_TMPDIR}/keeper.py" "${TREE}" count
    [ "${output}" = 0 ] || { echo "lost: ${output}"; return 1; }
}

@test "looked-files: a result cut short is not taken for one with fewer lines, and the next one is whole" {
    printf 'FAKE%s\nplain\nFAKE%s\n' "KEY" "KEY" > "${W}/a.txt"
    printf 'nothing\n' > "${W}/b.txt"
    settle
    said secret "${W}/a.txt" "a.txt secret 1,3"
    python3 -c 'import sys; p = sys.argv[1]; d = open(p, "rb").read(); open(p, "wb").write(d[:d.rindex(b"[1") + 2])' \
        "$(store)"
    said secret "${W}/b.txt" ""
    said secret "${W}/b.txt" ""
    [ "$(runs secret)" -eq 2 ] || { echo "secret ran $(runs secret)"; return 1; }
    said secret "${W}/a.txt" "a.txt secret 1,3"
    [ "$(runs secret)" -eq 3 ]
}

@test "looked-files: the results kept one a file are removed by the first sweep" {
    mkdir -p "${LOOKED}"
    local old
    old="${LOOKED}/$(printf 'a%.0s' {1..64})"
    printf '["%s", null]' "${old##*/}" > "${old}"
    : > "${old}.1.partial"
    printf 'nothing\n' > "${W}/a.txt"
    settle
    said secret "${W}/a.txt" ""
    [ ! -e "${old}" ] && [ ! -e "${old}.1.partial" ] && [ "$(entries)" -eq 1 ]
}

@test "looked-files: a store past its size is written anew with its newest results" {
    [ "$(grep -c '^BYTES_KEPT = ' "${TREE}/agent-hooks/claude-code/looked_files.py")" -eq 1 ]
    sed -i.bak 's/^BYTES_KEPT = .*/BYTES_KEPT = 300/' "${TREE}/agent-hooks/claude-code/looked_files.py"
    local n
    for n in $(seq 1 10); do
        printf 'nothing %s\n' "${n}" > "${W}/${n}.txt"
    done
    settle
    for n in $(seq 1 10); do
        said secret "${W}/${n}.txt" ""
    done
    [ "$(wc -c < "$(store)")" -le 600 ] || { wc -c "$(store)"; return 1; }
    said secret "${W}/10.txt" ""
    [ "$(runs secret)" -eq 10 ]
    said secret "${W}/1.txt" ""
    [ "$(runs secret)" -eq 11 ]
}

# odd_names — the three characters a scan's lines can be cut at, in a name.
odd_names() { printf '%s\0' ':' "$(printf '\342\200\250')" $'\n'; }
# told <expected lines> — the output of the last look holds just these, in any order.
told() {
    [ "$(printf '%s\n' "${output}" | LC_ALL=C sort)" = "$(printf '%s\n' "$@" | LC_ALL=C sort)" ] && return 0
    printf 'output=%s\n' "${output}"
    return 1
}

@test "looked-files: a name holding a colon, a line separator or a newline gets the word result of its own file" {
    local sep files=()
    printf 'nothing here\n' | tee "${W}/h" "${W}/u" > "${W}/c"
    files=("${W}/h" "${W}/u" "${W}/c")
    while IFS= read -r -d '' sep; do
        printf 'the plan of %s\n' "${SENTINEL}" > "${W}/h${sep}1.txt"
        printf 'PK\003\004broken' > "${W}/u${sep}1.zip"
        printf 'nothing here\n' > "${W}/c${sep}1.txt"
        files+=("${W}/h${sep}1.txt" "${W}/u${sep}1.zip" "${W}/c${sep}1.txt")
    done < <(odd_names)
    settle
    local expected=('h:1.txt names 1' 'h\u20281.txt names 1' 'h\n1.txt names 1'
                    'u:1.zip names ' 'u\u20281.zip names ' 'u\n1.zip names ')
    run look names "${files[@]}"
    told "${expected[@]}"
    # the three that could not be read are the only ones without a kept result
    [ "$(entries)" -eq 9 ] || { records; return 1; }
    run look names "${files[@]}"
    told "${expected[@]}"
    [ "$(runs names)" -eq 2 ]
}

@test "looked-files: a name holding a colon, a line separator or a newline gets the key result of its own file" {
    local sep files=()
    printf 'nothing here\n' > "${W}/h"
    files=("${W}/h")
    while IFS= read -r -d '' sep; do
        printf 'FAKE%s\n' "KEY" > "${W}/h${sep}1.txt"
        files+=("${W}/h${sep}1.txt")
    done < <(odd_names)
    settle
    local expected=('h:1.txt secret 1' 'h\u20281.txt secret 1' 'h\n1.txt secret 1')
    run look secret "${files[@]}"
    told "${expected[@]}"
    run look secret "${files[@]}"
    told "${expected[@]}"
}

@test "looked-files: a run with a key in it keeps none of its files as clean" {
    printf 'FAKE%s\n' "KEY" > "${W}/a.txt"
    printf 'nothing\n' > "${W}/b.txt"
    settle
    said secret "${W}/a.txt" "a.txt secret 1"
    look secret "${W}/a.txt" "${W}/b.txt"
    rm "${SCAN_LOG}.secret"
    local n
    for n in 1 2 3; do
        printf 'FAKE%s\n' "KEY" > "${W}/k${n}.txt"
        printf 'clean %s\n' "${n}" > "${W}/c${n}.txt"
    done
    settle
    look secret "${W}/k1.txt" "${W}/c1.txt"
    said secret "${W}/c1.txt" ""
    said secret "${W}/c1.txt" ""
    said secret "${W}/k1.txt" "k1.txt secret 1"
    [ "$(cat "${SCAN_LOG}.secret")" = "$(printf 'k1.txt c1.txt\nc1.txt')" ] || { cat "${SCAN_LOG}.secret"; return 1; }
}

@test "looked-files: a word scan that does not finish its report keeps nothing and says it did not look" {
    python3 - "${TREE}/scanners/words/_internal/scan_files.pl" <<'PY'
import sys

said = open(sys.argv[1]).read()
after = "    scan_path($path, $current);\n"
assert said.count(after) == 1
said = said.replace(after, after + "    kill 9, $$ if $ENV{SCAN_DIES} && ++$main::seen == $ENV{SCAN_DIES};\n")
open(sys.argv[1], "w").write(said)
PY
    printf 'nothing\n' > "${W}/a.txt"
    printf 'nothing else\n' > "${W}/b.txt"
    settle
    # dies after the second file: the first was read to its end, and still no result of it is kept
    SCAN_DIES=2 run look names "${W}/a.txt" "${W}/b.txt"
    [ "${output}" = "unchecked: the words of files changed here" ] || { echo "${output}"; return 1; }
    [ -z "$(store)" ]
    run look names "${W}/a.txt" "${W}/b.txt"
    [ -z "${output}" ] || { echo "${output}"; return 1; }
    [ "$(runs names)" -eq 2 ]
}

@test "looked-files: a file left out by its name, or gone, moves no result to another file" {
    printf 'the plan of %s\n' "${SENTINEL}" | tee "${W}/b.lock" "${W}/c.txt" > /dev/null
    printf 'nothing here\n' > "${W}/d.txt"
    settle
    local files=("${W}/a.txt" "${W}/b.lock" "${W}/c.txt" "${W}/d.txt")
    said_of() { run look names "${files[@]}" && [ "${output}" = "c.txt names 1" ] || { echo "${output}"; return 1; }; }
    said_of
    said_of
    [ "$(cat "${SCAN_LOG}.names")" = "c.txt d.txt " ] || { cat "${SCAN_LOG}.names"; return 1; }
}

@test "looked-files: a report without its last line answers for no file" {
    run python3 - "${TREE}" <<'PY'
import sys
from pathlib import Path

sys.path[:0] = [sys.argv[1] + "/agent-hooks/claude-code", sys.argv[1] + "/_common"]
import area_after

files = [Path("a"), Path("b")]
print(area_after.read_report("0 - -\n1 h 3,0\nend\n", files) == {files[0]: ("", []), files[1]: ("h", [3, 0])})
for cut in ("", "0 - -\n", "0 - -\n1 h 3\n", "0 - -\nen", "0 - -\nend"):
    print(area_after.read_report(cut, files))
PY
    [ "${output}" = "$(printf 'True\n{}\n{}\n{}\n{}\n{}')" ] || { echo "${output}"; return 1; }
}

@test "looked-files: the key scan writes its report by the number of each file, and none where it could not look" {
    cp "${GUARD_ROOT}/scanners/secrets/secret-scan.py" "${TREE}/scanners/secrets/real-scan.py"
    printf 'nothing\n' > "${W}/a.txt"
    printf -- '-----BEGIN %s KEY-----\n%s\n-----END %s KEY-----\n' "RSA PRIVATE" \
        "$(printf 'MIIEowIBAAKCAQEA%.0s' 1 2 3 4 5 6)" "RSA PRIVATE" > "${W}/b:1.pem"
    run bash -c 'python3 "$1" --report-fd 3 "$2" "$3" 3> "$4" > /dev/null' _ "${TREE}/scanners/secrets/real-scan.py" \
        "${W}/a.txt" "${W}/b:1.pem" "${BATS_TEST_TMPDIR}/report"
    [ "${status}" -eq 1 ]
    [ "$(cat "${BATS_TEST_TMPDIR}/report")" = "$(printf '0 - -\n1 h 1\nend')" ] \
        || { cat "${BATS_TEST_TMPDIR}/report"; return 1; }
    run bash -c 'python3 "$1" --report-fd 3 "$2" "$3" 3> "$4" > /dev/null' _ "${TREE}/scanners/secrets/real-scan.py" \
        "${W}/a.txt" "${W}/gone.txt" "${BATS_TEST_TMPDIR}/report"
    [ "${status}" -eq 2 ]
    [ ! -s "${BATS_TEST_TMPDIR}/report" ]
}

@test "looked-files: the lines of a file read by several processes at once are all named" {
    python3 - "${W}/big.txt" "${SENTINEL}" <<'PY'
import sys

lines = ["nothing to see in this line of the file"] * 30_000
for at in (1, 12_000, 29_999):
    lines[at - 1] = f"the plan of {sys.argv[2]}"
open(sys.argv[1], "w").write("\n".join(lines) + "\n")
PY
    settle
    said names "${W}/big.txt" "big.txt names 1,12000,29999"
    said names "${W}/big.txt" "big.txt names 1,12000,29999"
    [ "$(runs names)" -eq 1 ]
}

@test "looked-files: the check after a call counts the places of each file of an odd name, and names the unread" {
    local sep
    while IFS= read -r -d '' sep; do
        printf 'the plan of %s\nand of %s\n' "${SENTINEL}" "${SENTINEL}" > "${W}/h${sep}1.txt"
        printf 'PK\003\004broken' > "${W}/u${sep}1.zip"
    done < <(odd_names)
    printf 'nothing here\n' > "${W}/h"
    run python3 - "${TREE}" "${TABLE}" "${W}" <<'PY'
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path[:0] = [sys.argv[1] + "/agent-hooks/claude-code", sys.argv[1] + "/_common"]
import area_after

files = sorted(Path(sys.argv[3]).iterdir())
hits, unread = area_after._scan_batch(SimpleNamespace(words=sys.argv[2]), files, 30)
for path, count in hits.items():
    print(path.name.encode("unicode_escape").decode(), count)
for path in unread:
    print(path.name.encode("unicode_escape").decode(), "unread")
PY
    told 'h:1.txt 2' 'h\u20281.txt 2' 'h\n1.txt 2' 'u:1.zip unread' 'u\u20281.zip unread' 'u\n1.zip unread'
}

@test "looked-files: a zip a file of which cannot be read is not kept as clean" {
    python3 -c 'import sys, zipfile
with zipfile.ZipFile(sys.argv[1], "w") as made:
    made.writestr("in.zip", b"PK\x03\x04broken")' "${W}/shut.zip"
    settle
    said names "${W}/shut.zip" "shut.zip names "
    said names "${W}/shut.zip" "shut.zip names "
    [ "$(runs names)" -eq 2 ]
}
