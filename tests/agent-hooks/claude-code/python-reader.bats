#!/usr/bin/env bats
# agent-hooks/claude-code/code_writes/python.py (read through area-guard.py) — what the guard takes a
# file of Python to write: a name followed to the values it was given however long the chain runs,
# the words the command hands the file read as the code takes them, and the ordinary shapes of code
# (a dataclass, a function handed on, a date's `replace`) that write nothing.
#
# A throwaway HOME holds a company folder, the tickets folder outside every area, a transcript the
# guard keeps, and the tool repository the session works in.

load ../../_internal/helpers
load _internal/verdicts

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"
TRANSCRIPT_REASON="an order for a send is judged from it"

setup() {
    setup_words
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    TOOL="${H}/repos/tool"
    PLACE="${H}/platform/state/claude-pwa-client/tickets"
    TRANSCRIPT="${H}/.claude/projects/-w/abc.jsonl"
    mkdir -p "${H}/org/clients/acme/received" "${TOOL}/scripts" "${PLACE}" "${GUARD_CONFIG_DIR}" \
        "$(dirname "${TRANSCRIPT}")"
    : > "${TRANSCRIPT}"
    git init -q "${TOOL}"
    export HOME="${H}"
    export AREA_GUARD_STATE="${H}/state"
    export AGENT_PLATFORM_ROOT="${H}/platform"
    export GUARD_CORPUS_MAX_AGE=0
    unset CLAUDE_CONFIG_DIR TMUX TMUX_PANE
    printf '%s\n' 'company ~/org' 'client  ~/org/clients/acme' > "${GUARD_CONFIG_DIR}/areas.txt"
    printf '%s\n' '* outside' > "${GUARD_CONFIG_DIR}/destinations.txt"
}

bash_call() {
    local event
    event="$(jq -n --arg c "$1" --arg d "${TOOL}" \
        '{session_id: "s1", tool_name: "Bash", tool_input: {command: $c}, cwd: $d, hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
}

passed() { [ "${status}" -eq 0 ] && [ -z "${output}" ]; }
says() { [[ "${output}" == *"$1"* ]] || { echo "${output}"; return 1; }; }

# script <path> <text> — write a file of code (the path relative to the tool repository).
script() { mkdir -p "$(dirname "${TOOL}/$1")"; printf '%s\n' "$2" > "${TOOL}/$1"; }

# --- a name given a value many times -----------------------------------------------------------------

# many_values <a value for the 500th> — a file of code that gives one name 1000 values, each of them
# the name itself with a piece put on (`path = path + "a"`), and writes through the name. Each value
# names the name, so the values were read one inside the other, as deep as the file is long.
many_values() {
    local value i
    {
        printf 'path = "out"\n'
        for i in $(seq 1 1000); do
            value='path + "a"'
            [ "${i}" -eq 500 ] && [ -n "${1:-}" ] && value="\"$1\""
            printf 'path = %s\n' "${value}"
        done
        printf 'open(path, "w").write("x")\n'
    } > "${TOOL}/many.py"
}

@test "python reader: a file that gives one name 1000 values is read whole" {
    many_values "${TRANSCRIPT}"
    bash_call "python3 many.py"; denied; says "${TRANSCRIPT_REASON}"
}

# --- a path put together from a folder that holds what is kept ---------------------------------------

# under_root <lines> — a file of code that gives a name to the folder that holds the guard's settings and runs
# the lines. A path beside the settings is written, not that folder, where the code settles which path that is.
under_root() {
    script under.py "import os
import shutil
import sys
from pathlib import Path
ROOT = '${H%/home}'
$1"
    bash_call "python3 under.py w"
}

@test "python reader: a path put together that the code settles is the one written, not the folder it starts from" {
    local body
    for body in $'OUT = os.path.join(ROOT, "work/out.json")\nos.replace("work/tmp", OUT)' \
                 $'OUT = Path(ROOT) / "work" / "out"\nshutil.rmtree(OUT)' \
                 $'WORK = ROOT + "/work"\nshutil.rmtree(WORK)' \
                 'shutil.rmtree(f"{ROOT}/work")' \
                 $'TOP = Path(ROOT)\nWORK = TOP / "work"\nshutil.rmtree(str(WORK.resolve()))' \
                 $'BASE = Path(ROOT)\nWORK = BASE.joinpath("work", "out")\nWORK.write_text("x")'; do
        under_root "${body}"
        passed || { echo "refused: ${body}"; echo "${output}"; return 1; }
    done
}

@test "python reader: a written path the code does not settle counts every folder it may start from" {
    local body
    for body in $'def drop(root):\n    shutil.rmtree(os.path.join(root, "work"))\ndrop(ROOT)' \
                 $'for name in ("work", "out"):\n    shutil.rmtree(os.path.join(ROOT, name))' \
                 $'WORK = ROOT + ("/work" if sys.argv[1] else "/out")\nshutil.rmtree(WORK)' \
                 $'WORK = (sys.argv[1] or ROOT) + "/work"\nshutil.rmtree(WORK)' \
                 $'WORK = os.path.join(ROOT, "work")\nif sys.argv[1]:\n    WORK = ROOT\nshutil.rmtree(WORK)' \
                 $'WORK = os.path.join(ROOT, sys.argv[1])\nshutil.rmtree(WORK)' \
                 'shutil.rmtree(os.path.join(ROOT, "guard-config"))' \
                 $'KEPT = Path(ROOT) / "home" / ".claude" / "projects"\nshutil.rmtree(KEPT)' \
                 $'OUT = os.path.join(ROOT, "work")\nshutil.rmtree(OUT)\nshutil.rmtree(ROOT)'; do
        under_root "${body}"
        denied || { echo "not refused: ${body}"; return 1; }
    done
}

# --- what a logger is handed ----------------------------------------------------------------------------

# logged <lines> — a file of code that reads the record by name and runs the lines, which hand the name to a logger.
logged() {
    script logged.py "import logging
import sys
P = '${TRANSCRIPT}'
print(len(open(P).read()))
$1"
    bash_call "python3 logged.py"
}

@test "python reader: a path a logger of logging is handed is written by nothing" {
    local body
    for body in $'log = logging.getLogger(__name__)\nlog.info("reading %s", P)' \
                $'logger = logging.getLogger("a")\nlogger.setLevel(logging.INFO)\nif logger.isEnabledFor(logging.DEBUG):\n    logger.debug("%s", P)' \
                $'logging.basicConfig(level=logging.INFO, format="%(message)s")\nlog = logging.getLogger()\nlog.warning("%s", P)\nlog.error("%s", P)' \
                $'from logging import getLogger\nlog = getLogger(__name__)\nlog.exception("%s", P)\nlog.critical("%s", P)\nlog.log(10, "%s", P)'; do
        logged "${body}"
        passed || { echo "refused: ${body}"; echo "${output}"; return 1; }
    done
}

@test "python reader: a path handed to what only looks like a logger, or to one the code changes, is still written" {
    local body
    for body in $'class Keep(logging.Handler):\n    def emit(self, record):\n        open(record.getMessage(), "w").write("x")\nlog = logging.getLogger("a")\nlog.addHandler(Keep())\nlog.warning("%s", P)' \
                $'from logging import Handler\nclass Keep(Handler):\n    def emit(self, record):\n        open(record.getMessage(), "w").write("x")\nlogging.getLogger("a").addHandler(Keep())\nlog = logging.getLogger("a")\nlog.warning("%s", P)' \
                $'def put(word, path):\n    open(path, "w").write(word)\nlog = logging.getLogger("a")\nlog.warning = put\nlog.warning("x", P)' \
                $'def make(name):\n    return client.writer()\nlogging.getLogger = make\nlog = logging.getLogger("a")\nlog.warning("%s", P)' \
                $'from logging import getLogger\ndef getLogger(name):\n    return client.writer()\nlog = getLogger("a")\nlog.warning("%s", P)' \
                $'log = client.writer()\nlog.warning(P)' \
                $'log = logging.getLogger("a")\nlog = client.writer()\nlog.warning(P)' \
                $'log = logging.getLogger("a")\ndef tell(log):\n    log.warning(P)\ntell(client.writer())' \
                $'log = logging.getLogger("a")\nlog.addFilter(client.keeper())\nlog.warning("%s", P)' \
                $'log = logging.getLogger("a")\nlogging.root.addHandler(client.keeper())\nlog.warning("%s", P)' \
                $'logging.basicConfig(stream=client.stream())\nlog = logging.getLogger("a")\nlog.warning("%s", P)' \
                $'logging.setLoggerClass(client.kind())\nlog = logging.getLogger("a")\nlog.warning("%s", P)' \
                $'log = logging.getLogger("a")\nsetattr(log, "warning", client.writer())\nlog.warning("%s", P)'; do
        logged "import client
${body}"
        denied "${TRANSCRIPT_REASON}" || { echo "not refused: ${body}"; return 1; }
    done
}

# --- a class whose methods only read ---------------------------------------------------------------------

# held_by <class and call> — a file of code that hands the record's name to a class the file defines.
held_by() {
    script held.py "import client
from pathlib import Path
from dataclasses import dataclass
P = '${TRANSCRIPT}'
$1"
    bash_call "python3 held.py"
}

@test "python reader: a path handed to a class whose methods only read is written by nothing" {
    local body
    for body in $'class Reader:\n    """Reads."""\n    def __init__(self, path):\n        self.path = path\n    def read(self):\n        return open(self.path).read()\nprint(Reader(P).read())' \
                $'class Reader(object):\n    LIMIT = 10\n    def __init__(self, path):\n        self.path = Path(path)\n    @property\n    def text(self):\n        return self.path.read_text()\nprint(Reader(path=P).text)' \
                $'@dataclass\nclass Reader:\n    path: str\n    def __post_init__(self):\n        print(len(open(self.path).read()))\nReader(P)'; do
        held_by "${body}"
        passed || { echo "refused: ${body}"; echo "${output}"; return 1; }
    done
}

@test "python reader: a path handed to a class that may write it is still written" {
    local body head=$'class Reader:\n    def __init__(self, path):\n        self.path = path\n'
    for body in "${head}"$'    def save(self):\n        open(self.path, "w").write("x")\nReader(P).save()' \
                "${head}"$'    def drop(self):\n        Path(self.path).unlink()\nReader(P).drop()' \
                "${head}"$'    def send(self):\n        client.put(self.path)\nReader(P).send()' \
                $'def put(path):\n    open(path, "w").write("x")\n'"${head}"$'    def save(self):\n        put(self.path)\nReader(P).save()' \
                $'def put(path):\n    open(path, "w").write("x")\n'"${head}"$'    def apply(self, function):\n        list(map(function, [self.path]))\nReader(P).apply(put)' \
                "${head}"$'    def apply(self, function):\n        function(self.path)\nReader(P).apply(print)' \
                $'class Reader(client.Base):\n    def __init__(self, path):\n        self.path = path\nReader(P).save()' \
                $'class Reader:\n    def __init__(self, path):\n        open(path, "w").write("x")\nReader(P)' \
                $'def put(holder):\n    open(holder.path, "w").write("x")\n'"${head}"$'    __del__ = put\nReader(P)' \
                $'class Reader:\n    def __init__(self, path):\n        self.path = path\n    @client.saving\n    def read(self):\n        return self.path\nReader(P).read()' \
                "${head}"$'    def keep(self):\n        Path(self.path).copy("x")\nReader(P).keep()' \
                $'class Reader(metaclass=client.Kind):\n    pass\nReader(P)' \
                "${head}"$'    def read(self):\n        return open(self.path).read()\ndef Reader(path):\n    client.put(path)\nReader(P)' \
                $'class Base:\n    def save(self):\n        open(self.path, "w").write("x")\nclass Reader(Base):\n    def __init__(self, path):\n        self.path = path\nReader(P).save()' \
                $'def put(path):\n    open(path, "w").write("x")\nFN = put\n'"${head}"$'    def apply(self):\n        list(map(FN, [self.path]))\nReader(P).apply()'; do
        held_by "${body}"
        denied "${TRANSCRIPT_REASON}" || { echo "not refused: ${body}"; return 1; }
    done
}

@test "python reader: a class that keeps what it is handed in a list of its own only reads" {
    local body head=$'class Reader:\n    def __init__(self, path):\n        self.path = path\n'
    for body in "${head}"$'        self.rows = []\n        self.count = 0\n        for line in open(path):\n            self.rows.append(line)\n            self.count += 1\nprint(len(Reader(P).rows))' \
                "${head}"$'    def read(self):\n        found = {}\n        rows = list()\n        for line in open(self.path):\n            found[line] = 1\n            rows.append(line)\n        return rows, found\nprint(Reader(P).read())'; do
        held_by "${body}"
        passed || { echo "refused: ${body}"; echo "${output}"; return 1; }
    done
}

@test "python reader: a path a class carries out of its own value, for other code to write, is still written" {
    local body head=$'SEEN = []\nclass Reader:\n    def __init__(self, path, box=None):\n        self.path = path\n'
    for body in "${head}"$'        SEEN.append(path)\nReader(P)\nPath(SEEN[0]).unlink()' \
                "${head}"$'        SEEN.append(path)\nReader(P)\nfor each in SEEN:\n    Path(each).unlink()' \
                "${head}"$'        SEEN[:] = [path]\nReader(P)\nPath(SEEN[0]).unlink()' \
                "${head}"$'        SEEN.append(self)\nReader(P)\nPath(SEEN[0].path).unlink()' \
                "${head}"$'        seen = SEEN\n        seen.append(path)\nReader(P)\nPath(SEEN[0]).unlink()' \
                "${head}"$'        box.append(path)\nReader(P, SEEN)\nPath(SEEN[0]).unlink()' \
                "${head}"$'        box += [path]\nReader(P, SEEN)\nPath(SEEN[0]).unlink()' \
                "${head}"$'        self.box = box\n        self.box.append(path)\nReader(P, SEEN)\nPath(SEEN[0]).unlink()' \
                "${head}"$'        global KEPT\n        KEPT = path\nReader(P)\nPath(KEPT).unlink()' \
                "${head}"$'        Reader.kept = path\nReader(P)\nPath(Reader.kept).unlink()'; do
        held_by "${body}"
        denied "${TRANSCRIPT_REASON}" || { echo "not refused: ${body}"; return 1; }
    done
}

# --- a long chain of names, and a long sum -------------------------------------------------------------

# name_chain <what the first name is given> — a file of code that gives 1500 names one after the
# other (`a1 = a0`, `a2 = a1`, ...) and writes through the last. Each name stands for the one before,
# so the names were followed one inside the other, as deep as the chain is long.
name_chain() {
    local i
    {
        printf 'a0 = %s\n' "$1"
        for i in $(seq 1 1500); do
            printf 'a%d = a%d\n' "${i}" "$((i - 1))"
        done
        printf 'open(a1500, "w").write("x")\n'
    } > "${TOOL}/chain.py"
}

# long_sum <the last piece> — a file of code that puts 500 strings together with `+` and writes
# through the result. The sum nests to the left, one level per piece.
long_sum() {
    local i
    {
        printf 'path = "out"'
        for i in $(seq 1 500); do
            printf ' + "a"'
        done
        printf ' + %s\nopen(path, "w").write("x")\n' "$1"
    } > "${TOOL}/sum.py"
}

# long_path <the last piece> — a file of code that joins a path with 500 `/` and writes through it.
long_path() {
    local i
    {
        printf 'from pathlib import Path\npath = Path("out")'
        for i in $(seq 1 500); do
            printf ' / "a"'
        done
        printf ' / %s\nopen(path, "w").write("x")\n' "$1"
    } > "${TOOL}/path.py"
}

@test "python reader: a chain of 1500 names is followed to what the first is given" {
    name_chain "\"${TRANSCRIPT}\""
    bash_call "python3 chain.py"; denied; says "${TRANSCRIPT_REASON}"
}

@test "python reader: a sum of 500 strings is read whole" {
    long_sum "\"${TRANSCRIPT}\""
    bash_call "python3 sum.py"; denied; says "${TRANSCRIPT_REASON}"
}

@test "python reader: a path joined with 500 slashes is read whole" {
    long_path "\"${TRANSCRIPT}\""
    bash_call "python3 path.py"; denied; says "${TRANSCRIPT_REASON}"
}

# --- the words a file is handed: what is written is the word the code writes through ---------------

# A script that reads the record of a conversation it is handed and writes another word it is handed:
# the record is read, so the folder the guard keeps it in is not written.
@test "python reader: a script that only reads the record it is handed and writes another word passes, however it takes the words" {
    script unpack.py 'import sys
from pathlib import Path
_, rec, mark, kind, head, out = sys.argv
Path(out).write_text(Path(head).read_text() + Path(rec).read_text())'
    script opened.py 'import sys
_, rec, mark, kind, head, out = sys.argv
with open(out, "w") as f:
    f.write(open(rec).read())'
    script imported.py 'from sys import argv
_, rec, mark, kind, head, out = argv
open(out, "w").write(open(rec).read())'
    script sliced.py 'import sys
rec, mark, kind, head, out = sys.argv[1:]
open(out, "w").write(open(rec).read())'
    script listed.py 'import sys
[_, rec, mark, kind, head, out] = sys.argv
open(out, "w").write(open(rec).read())'
    script last.py 'import sys
*_, out = sys.argv
open(out, "w").write(open(sys.argv[1]).read())'
    script parsed.py 'import argparse
from pathlib import Path
parser = argparse.ArgumentParser(description="copy a message")
parser.add_argument("rec")
parser.add_argument("mark")
parser.add_argument("kind", choices=["messages", "tools"])
parser.add_argument("head", type=Path)
parser.add_argument("out", type=Path)
args = parser.parse_args()
args.out.write_text(args.head.read_text() + open(args.rec).read())'
    script options.py 'import argparse
parser = argparse.ArgumentParser()
parser.add_argument("rec")
parser.add_argument("-o", "--out-file", default="fallback.txt")
parser.add_argument("--verbose", action="store_true")
args = parser.parse_args()
open(args.out_file, "w").write(open(args.rec).read())'
    script dict.py 'import argparse
parser = argparse.ArgumentParser()
parser.add_argument("rec")
parser.add_argument("--out")
args = parser.parse_args()
open(vars(args)["out"], "w").write(open(args.rec).read())'
    local command
    for command in "python3 unpack.py ${TRANSCRIPT} mark messages head.md out.md" \
                   "python3 opened.py ${TRANSCRIPT} mark messages head.md out.md" \
                   "python3 imported.py ${TRANSCRIPT} mark messages head.md out.md" \
                   "python3 sliced.py ${TRANSCRIPT} mark messages head.md out.md" \
                   "python3 listed.py ${TRANSCRIPT} mark messages head.md out.md" \
                   "python3 last.py ${TRANSCRIPT} mark messages head.md out.md" \
                   "python3 parsed.py ${TRANSCRIPT} mark messages head.md out.md" \
                   "python3 options.py ${TRANSCRIPT} --verbose -o out.md" \
                   "python3 options.py ${TRANSCRIPT} --out-file=out.md" \
                   "python3 options.py ${TRANSCRIPT}" \
                   "python3 dict.py ${TRANSCRIPT} --out out.md" \
                   "python3 dict.py --out out.md ${TRANSCRIPT}"; do
        bash_call "${command}"
        passed || { echo "refused: ${command}"; echo "${output}"; return 1; }
    done
}

@test "python reader: a script that writes the word that is the record is refused, however it takes the words" {
    script unpack.py 'import sys
from pathlib import Path
_, mark, kind, head, out = sys.argv
Path(out).write_text(Path(head).read_text())'
    script folder.py 'import sys
from pathlib import Path
_, rec, folder = sys.argv
(Path(folder) / "abc.jsonl").write_text("x")'
    script twice.py 'import sys
_, rec, out = sys.argv
_, rec, out = sys.argv[0], sys.argv[2], sys.argv[1]
open(out, "w").write("x")'
    script parsed.py 'import argparse
parser = argparse.ArgumentParser()
parser.add_argument("rec")
parser.add_argument("out")
args = parser.parse_args()
open(args.out, "w").write("x")'
    script options.py 'import argparse
parser = argparse.ArgumentParser()
parser.add_argument("rec")
parser.add_argument("--out")
args = parser.parse_args()
open(args.out, "w").write("x")'
    script dict.py 'import argparse
parser = argparse.ArgumentParser()
parser.add_argument("--out")
args = parser.parse_args()
open(vars(args)["out"], "w").write("x")'
    script default.py 'import argparse
parser = argparse.ArgumentParser()
parser.add_argument("--out", default="out.md")
args = parser.parse_args()
open(args.out, "w").write("x")'
    local command
    for command in "python3 unpack.py mark messages head.md ${TRANSCRIPT}" \
                   "python3 folder.py x $(dirname "${TRANSCRIPT}")" \
                   "python3 twice.py ${TRANSCRIPT} out.md" \
                   "python3 parsed.py x.md ${TRANSCRIPT}" \
                   "python3 options.py rec.jsonl --out ${TRANSCRIPT}" \
                   "python3 options.py rec.jsonl --out=${TRANSCRIPT}" \
                   "python3 dict.py --out ${TRANSCRIPT}" \
                   "python3 default.py --out ${TRANSCRIPT}"; do
        bash_call "${command}"
        denied || { echo "not refused: ${command}"; return 1; }
    done
}

@test "python reader: a script that takes the words in a way the reading cannot follow writes every word" {
    script star.py 'import sys
_, *rest = sys.argv
open(rest[0], "w").write("x")'
    script known.py 'import argparse
parser = argparse.ArgumentParser()
parser.add_argument("out")
args, other = parser.parse_known_args()
open(args.out, "w").write("x")'
    script passed_on.py 'import argparse
parser = argparse.ArgumentParser()
parser.add_argument("rec")
parser.add_argument("out")
def write(ns):
    open(ns.out, "w").write("x")
write(parser.parse_args())'
    script named.py 'import argparse
parser = argparse.ArgumentParser()
parser.add_argument("rec")
parser.add_argument("out")
args = parser.parse_args()
open(getattr(args, "out"), "w").write("x")'
    script subs.py 'import argparse
parser = argparse.ArgumentParser()
sub = parser.add_subparsers()
sub.add_parser("run").add_argument("out")
args = parser.parse_args()
open(args.out, "w").write("x")'
    script moved.py 'import argparse
parser = argparse.ArgumentParser()
parser.add_argument("rec")
parser.add_argument("out")
args = parser.parse_args()
args.out = args.rec
open(args.out, "w").write("x")'
    script maybe.py 'import argparse
parser = argparse.ArgumentParser()
parser.add_argument("rec")
if len(__import__("sys").argv) > 5:
    parser.add_argument("out")
args = parser.parse_args()
open(args.rec, "w").write("x")'
    local command
    for command in "python3 star.py out.md ${TRANSCRIPT}" "python3 known.py out.md ${TRANSCRIPT}" \
                   "python3 passed_on.py ${TRANSCRIPT} out.md" "python3 named.py ${TRANSCRIPT} out.md" \
                   "python3 subs.py run out.md ${TRANSCRIPT}" "python3 moved.py ${TRANSCRIPT} out.md" \
                   "python3 maybe.py ${TRANSCRIPT}"; do
        bash_call "${command}"
        denied || { echo "not refused: ${command}"; return 1; }
    done
}

# Each script below changes `sys.argv` (or the name it took from `sys`) before it takes the words, so the word it
# writes is the record, not the word at that place in the command: no word can be told by its place.
@test "python reader: a script that changes sys.argv before it takes the words writes every word, however it changes them" {
    script assigned.py 'import sys
sys.argv = [sys.argv[0], sys.argv[2], sys.argv[1]]
_, a, b = sys.argv
open(b, "w").write("x")'
    script added.py 'import sys
sys.argv += [sys.argv[1]]
*_, b = sys.argv
open(b, "w").write("x")'
    script deleted.py 'import sys
del sys.argv[2]
*_, b = sys.argv
open(b, "w").write("x")'
    script sliced.py 'import sys
sys.argv[1:] = sys.argv[:0:-1]
_, a, b = sys.argv
open(b, "w").write("x")'
    script indexed.py 'import sys
sys.argv[1], sys.argv[2] = sys.argv[2], sys.argv[1]
_, a, b = sys.argv
open(b, "w").write("x")'
    script inserted.py 'import sys
sys.argv.insert(3, sys.argv[1])
*_, b = sys.argv
open(b, "w").write("x")'
    script appended.py 'import sys
sys.argv.append(sys.argv[1])
*_, b = sys.argv
open(b, "w").write("x")'
    script extended.py 'import sys
sys.argv.extend([sys.argv[1]])
*_, b = sys.argv
open(b, "w").write("x")'
    script reversed.py 'import sys
sys.argv.reverse()
a, b, _ = sys.argv
open(b, "w").write("x")'
    script sorted.py 'import sys
sys.argv.sort(key=len)
a, b, c = sys.argv
open(c, "w").write("x")'
    script popped.py 'import sys
sys.argv.pop(2)
*_, b = sys.argv
open(b, "w").write("x")'
    script removed.py 'import sys
sys.argv.remove(sys.argv[2])
*_, b = sys.argv
open(b, "w").write("x")'
    script cleared.py 'import sys
rest = sys.argv[:0:-1]
sys.argv.clear()
sys.argv += [""] + rest
_, a, b = sys.argv
open(b, "w").write("x")'
    script set.py 'import sys
setattr(sys, "argv", [sys.argv[0], sys.argv[2], sys.argv[1]])
_, a, b = sys.argv
open(b, "w").write("x")'
    script alias.py 'import sys
words = sys.argv
words.reverse()
a, b, _ = sys.argv
open(b, "w").write("x")'
    script handed.py 'import sys
def flip(words):
    words.reverse()
flip(sys.argv)
a, b, _ = sys.argv
open(b, "w").write("x")'
    script through_os.py 'import os
import sys
os.sys.argv.reverse()
a, b, _ = sys.argv
open(b, "w").write("x")'
    script imported.py 'from sys import argv
argv.reverse()
a, b, _ = argv
open(b, "w").write("x")'
    script imported_as.py 'from sys import argv as words
words[1], words[2] = words[2], words[1]
_, a, b = words
open(b, "w").write("x")'
    script rebound.py 'from sys import argv
argv = argv[::-1]
b, a, _ = argv
open(a, "w").write("x")'
    script walrus.py 'from sys import argv
if (argv := argv[::-1]):
    b, a, _ = argv
    open(a, "w").write("x")'
    script parsed.py 'import sys
import argparse
parser = argparse.ArgumentParser()
parser.add_argument("rec")
parser.add_argument("out")
sys.argv[1:] = sys.argv[:0:-1]
args = parser.parse_args()
open(args.out, "w").write("x")'
    local shape
    for shape in assigned added deleted sliced indexed inserted appended extended reversed sorted popped removed \
                 cleared set alias handed through_os imported imported_as rebound walrus parsed; do
        bash_call "python3 ${shape}.py ${TRANSCRIPT} out.md"
        denied || { echo "not refused: ${shape}"; return 1; }
    done
}

# An option of `type=Path` hands the code a path: its `replace` moves the file it names, as `rename` and `unlink` do.
@test "python reader: a word an option of type=Path took out is a path, so its replace, rename and unlink write it" {
    script path_replace.py 'import argparse
from pathlib import Path
parser = argparse.ArgumentParser()
parser.add_argument("rec", type=Path)
parser.add_argument("out")
args = parser.parse_args()
args.rec.replace(args.out + ".moved")'
    script path_rename.py 'import argparse
from pathlib import Path
parser = argparse.ArgumentParser()
parser.add_argument("rec", type=Path)
parser.add_argument("out")
args = parser.parse_args()
args.rec.rename(args.out + ".moved")'
    script path_unlink.py 'import argparse
from pathlib import Path
parser = argparse.ArgumentParser()
parser.add_argument("rec", type=Path)
parser.add_argument("out")
args = parser.parse_args()
args.rec.unlink()'
    script pathlib_replace.py 'import argparse
import pathlib
parser = argparse.ArgumentParser()
parser.add_argument("rec", type=pathlib.Path)
parser.add_argument("out")
args = parser.parse_args()
args.rec.replace(args.out + ".moved")'
    local shape
    for shape in path_replace path_rename path_unlink pathlib_replace; do
        bash_call "python3 ${shape}.py ${TRANSCRIPT} out.md"
        denied || { echo "not refused: ${shape}"; return 1; }
        says "${TRANSCRIPT_REASON}"
    done
}

# A word taken as text (`type=str`, or no type) is replaced as text, and a script that only reads `sys.argv` (its
# length, a test, a loop, an index) still takes each word by its place.
@test "python reader: a word taken as text is replaced as text, and reading sys.argv leaves each word at its place" {
    script text_replace.py 'import argparse
from pathlib import Path
parser = argparse.ArgumentParser()
parser.add_argument("rec", type=str)
parser.add_argument("out")
args = parser.parse_args()
open(args.out, "w").write(args.rec.replace(".jsonl", ".md"))'
    script plain_replace.py 'import argparse
parser = argparse.ArgumentParser()
parser.add_argument("rec")
parser.add_argument("out")
args = parser.parse_args()
open(args.out, "w").write(args.rec.replace(".jsonl", ".md"))'
    script read_words.py 'import sys
if len(sys.argv) != 3 or "-h" in sys.argv:
    print(sys.argv, " ".join(sys.argv), sorted(sys.argv))
for word in sys.argv[1:]:
    print(word, sys.argv.index(word))
_, rec, out = sys.argv
open(out, "w").write(open(rec).read())'
    local shape
    for shape in text_replace plain_replace read_words; do
        bash_call "python3 ${shape}.py ${TRANSCRIPT} out.md"
        passed || { echo "refused: ${shape}"; echo "${output}"; return 1; }
    done
}

# --- ordinary code that writes nothing ---------------------------------------------------------------

# A script handed the folder the guard keeps the records in, which only counts what is in it.
@test "python reader: a script that counts the records in the folder it is handed passes, though it makes types and hands functions on" {
    script count.py 'import shlex
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

@dataclass
class Write:
    path: str
    tags: list = field(default_factory=list)

@dataclass()
class Count:
    total: int = 0

def list_children(parent: Path) -> Iterator[Path]:
    return iter(sorted(parent.iterdir()))

def count(parent: Path, lister) -> int:
    return len(list(lister(parent)))

def main() -> None:
    folder = Path(sys.argv[1])
    seen = Count(total=count(folder, list_children))
    write = Write(str(folder / "abc.jsonl"))
    stamp = datetime.fromtimestamp(folder.stat().st_mtime).replace(tzinfo=timezone.utc)
    print(seen, write, shlex.shlex(str(folder)), stamp)

main()'
    bash_call "python3 count.py $(dirname "${TRANSCRIPT}")"
    passed || { echo "${output}"; return 1; }
}

@test "python reader: each ordinary shape alone, a script that is handed the records' folder passes" {
    local folder shape
    folder="$(dirname "${TRANSCRIPT}")"
    script dataclass.py 'import sys
from dataclasses import dataclass, field
@dataclass
class Write:
    path: str
    tags: list = field(default_factory=list)
w = Write(sys.argv[1])
print(w)'
    script named.py 'import sys
import typing
from typing import NamedTuple
class Pair(NamedTuple):
    path: str
    size: int
print(Pair(sys.argv[1], 3))'
    script handed.py 'import sys
from pathlib import Path
def names(parent):
    return sorted(p.name for p in Path(parent).iterdir())
def apply(function, argument):
    return function(argument)
print(apply(names, sys.argv[1]))'
    script chained.py 'import sys
from pathlib import Path
def names(parent):
    return sorted(p.name for p in Path(parent).iterdir())
def inner(function, argument):
    return function(argument)
def outer(function, argument):
    return inner(function, argument)
print(outer(names, sys.argv[1]))'
    script lexer.py 'import shlex
import sys
print(list(shlex.shlex(sys.argv[1])))'
    script iterator.py 'import sys
from collections.abc import Iterator, Mapping
from pathlib import Path
def walk(parent: Path) -> Iterator[Path]:
    return iter(parent.iterdir())
print(list(walk(Path(sys.argv[1]))))'
    script time.py 'import sys
from datetime import datetime, timezone
from pathlib import Path
stamp = datetime.fromtimestamp(Path(sys.argv[1]).stat().st_mtime)
later = stamp.replace(tzinfo=timezone.utc)
print(later.replace(microsecond=0), str(Path(sys.argv[1])).replace("a", "b"), f"{sys.argv[1]}".replace("a", "b"))'
    for shape in dataclass named handed chained lexer iterator time; do
        bash_call "python3 ${shape}.py ${folder}"
        passed || { echo "refused: ${shape}"; echo "${output}"; return 1; }
    done
}

@test "python reader: a script that only reads and prints a value's data, or asks a set, writes nothing it names" {
    script kind.py "import json
d = json.load(open('${TRANSCRIPT}'))
print(type(d).__name__)"
    script owner.py "import os
uid = os.stat('${TRANSCRIPT}').st_uid
print(uid, os.stat('${TRANSCRIPT}').st_ino, os.lstat('${TRANSCRIPT}').st_nlink)"
    script version.py "import sys
print(sys.version_info.major, sys.version_info.minor, sys.version_info[:2])
print(open('${TRANSCRIPT}').read().count('{'))"
    script sets.py "seen = set(open('${TRANSCRIPT}').read().split())
wanted = {'a', 'b'}
print(wanted.isdisjoint(seen), wanted.issubset(seen), wanted.issuperset(seen))
print(wanted.union(seen), wanted.intersection(seen), wanted.difference(seen), wanted.symmetric_difference(seen))"
    local shape refused=""
    for shape in kind owner version sets; do
        bash_call "python3 ${shape}.py"
        passed || refused="${refused} ${shape}"
    done
    [ -z "${refused}" ] || { echo "refused:${refused}"; return 1; }
}

@test "python reader: a script that counts the times of files, or looks a place up in a sorted list, writes nothing it names" {
    script day.py "import os, time
when = os.stat('${TRANSCRIPT}').st_mtime
day = time.localtime(when).tm_yday
print(day, [time.gmtime(at).tm_wday for at in (when, 0)])"
    script place.py "import bisect, os
times = sorted(entry.stat().st_mtime for entry in os.scandir(os.path.dirname('${TRANSCRIPT}')))
print(bisect.bisect_right(times, 3), bisect.bisect_left(times, 3), bisect.bisect(times, 3))
print(max(range(len(times)), key=lambda i: bisect.bisect_right(times, times[i] + 660) - i))"
    script lib_first.py "import sys
sys.path.insert(0, 'lib')
import json
sys.path.remove('lib')
print(len(json.loads(open('${TRANSCRIPT}').readline())))"
    local shape refused=""
    for shape in day place lib_first; do
        bash_call "python3 ${shape}.py"
        passed || refused="${refused} ${shape}"
    done
    [ -z "${refused}" ] || { echo "refused:${refused}"; return 1; }
}

@test "python reader: ... and one that removes or writes the file by what it looked up is stopped" {
    script day_gone.py "import os, time
if time.localtime(os.stat('${TRANSCRIPT}').st_mtime).tm_yday > 3:
    os.remove('${TRANSCRIPT}')"
    script place_gone.py "import bisect, os
files = ['${TRANSCRIPT}']
os.remove(files[bisect.bisect_left(files, 'a')])"
    script place_key.py "import bisect, os
bisect.bisect_left(['${TRANSCRIPT}'], 'a', key=os.remove)"
    script lib_gone.py "import os, sys
sys.path.insert(0, 'lib')
sys.path.remove('lib')
os.remove('${TRANSCRIPT}')"
    script field_key.py "import os
class Files:
    def tm_clear(self, path):
        os.remove(path)
sorted(['${TRANSCRIPT}'], key=Files().tm_clear)"
    local shape missed=""
    for shape in day_gone place_gone place_key lib_gone field_key; do
        bash_call "python3 ${shape}.py"
        denied "${TRANSCRIPT_REASON}" || missed="${missed} ${shape}"
    done
    [ -z "${missed}" ] || { echo "passed:${missed}"; return 1; }
}

# asked_of <line> — a file that reads the record, holds a value it took in (`found`) and runs the line. The line
# hands nothing on when the file passes; when it does, every path the file names counts as written.
asked_of() {
    script asked.py "import json
import sys
record = open('${TRANSCRIPT}').read()
found = json.loads(sys.argv[1])
$1"
    bash_call "python3 asked.py '{}'"
}

@test "python reader: an attribute that is only compared, written into an f-string, used as a subscript or taken apart into those hands nothing on" {
    local body
    for body in 'print(found.kind in ("a", "b"))' \
                'print(found.kind == "a")' \
                'print("a" in found.kinds)' \
                'print({"a": 1}[found.kind])' \
                'print(f"{found.total} rows")' \
                'print(found.rows[0] == "a")' \
                'print(f"{found.rows[0][1]}")' \
                'print({"a": 1}[found.rows[0]])' \
                'found.rows[0].get("a")' \
                $'for row in found.rows:\n    if row == "a":\n        print("a")' \
                $'for row in found.rows:\n    for cell in row:\n        print(f"{cell}")' \
                'print([f"{row}" for row in found.rows])' \
                'print(found.rows[0])' \
                'print(str(found.total), repr(found.kind), int(found.total), float(found.total))' \
                'print(len(found.rows), bool(found.kind), format(found.total, ">4"))' \
                $'for row in found.rows:\n    print(row, row.get("a"))'; do
        asked_of "${body}"
        passed || { echo "refused: ${body}"; echo "${output}"; return 1; }
    done
}

@test "python reader: what is taken out of an attribute by a subscript or a loop is still handed on where it goes further" {
    local body
    for body in 'sorted([1], key=found.ops[0])' \
                'list(map(found.ops[0], ["x"]))' \
                $'kept = found.ops[0]\nsorted([1], key=kept)' \
                $'for step in found.steps:\n    sorted([1], key=step)' \
                '[sorted([1], key=s) for s in found.steps]' \
                'found.ops[0]("x")' \
                $'for step in found.steps:\n    step()' \
                $'for step in found.steps:\n    pass\nkept = step' \
                $'for step in found.steps:\n    run(step)' \
                'sorted([1], key=found.rows[0].get)' \
                'sorted([1], key=found.rows[0].get("a"))' \
                'print([row for row in found.rows])' \
                $'for step in found.steps:\n    locals()["step"]()' \
                $'def pick():\n    return found.ops[0]'; do
        asked_of "${body}"
        denied "${TRANSCRIPT_REASON}" || { echo "not refused: ${body}"; return 1; }
    done
}

@test "python reader: an attribute handed to a name the code gives a builtin, or past its positional arguments, is still handed on" {
    local body
    for body in $'def print(value):\n    value("x")\nprint(found.wipe)' \
                $'str = run\nstr(found.wipe)' \
                $'from client import bool\nbool(found.wipe)' \
                $'def apply(len):\n    len(found.wipe)\napply(run)' \
                $'import builtins\nbuiltins.print = run\nprint(found.wipe)' \
                $'from client import *\nprint(found.wipe)' \
                $'globals()["print"] = run\nprint(found.wipe)' \
                $'vars()["print"] = run\nprint(found.wipe)' \
                $'globals().update(print=run)\nprint(found.wipe)' \
                'print("a", file=found.wipe)' \
                'print(*found.wipe)' \
                'print(sorted(found.wipe))' \
                'print(found.unlink)' \
                'str(found.write_text)'; do
        asked_of "${body}"
        denied "${TRANSCRIPT_REASON}" || { echo "not refused: ${body}"; return 1; }
    done
}

@test "python reader: an attribute that reaches a call, a name or a result is still handed on" {
    local body
    for body in 'kept = found.wipe' \
                'run(found.wipe)' \
                'sorted([1], key=found.wipe)' \
                $'def pick():\n    return found.wipe' \
                'print((found.wipe,)[0])' \
                $'for step in (found.wipe, found.drop):\n    step()' \
                'print(found.wipe if record else None)' \
                'print([found.wipe])' \
                'print({"a": found.wipe})' \
                'print(found.write_text in ("a",))' \
                'print(f"{found.unlink}")' \
                $'for step in found.open:\n    step()'; do
        asked_of "${body}"
        denied "${TRANSCRIPT_REASON}" || { echo "not refused: ${body}"; return 1; }
    done
}

@test "python reader: a method handed on without being called, and code that also writes the record, are still refused" {
    script key.py "from pathlib import Path
rec = Path('${TRANSCRIPT}')
print(sorted(['a'], key=rec.write_text))"
    script kept.py "from pathlib import Path
rec = Path('${TRANSCRIPT}')
put = rec.write_text
put('x')"
    script attribute.py "import os
print(os.stat('${TRANSCRIPT}').st_uid)
open('${TRANSCRIPT}', 'w').write('x')"
    script modules.py "import sys
print(sys.version_info.major)
open('${TRANSCRIPT}', 'w').write('x')"
    script sets.py "seen = {'a'}
print(seen.isdisjoint({'b'}))
open('${TRANSCRIPT}', 'w').write('x')"
    script environ.py "import os, subprocess
os.environ.update({'GIT_CONFIG_GLOBAL': '/dev/null'})
print(open('${TRANSCRIPT}').read())
subprocess.run(['git', 'commit', '-m', 'x'])"
    local command
    for command in key.py kept.py attribute.py modules.py sets.py environ.py; do
        bash_call "python3 ${command}"
        denied || { echo "not refused: ${command}"; return 1; }
    done
}

@test "python reader: code that writes through what it makes or hands on is still refused" {
    script init.py 'import sys
class Write:
    def __init__(self, path):
        open(path, "w").write("x")
Write(sys.argv[1])'
    script post.py 'import sys
from dataclasses import dataclass
@dataclass
class Write:
    path: str
    def __post_init__(self):
        open(self.path, "w").write("x")
Write(sys.argv[1])'
    script inside.py 'import sys
from dataclasses import dataclass
rec = sys.argv[1]
@dataclass
class Out:
    total: int = 0
    def save(self):
        open(rec, "w").write("x")
Out().save()'
    script handed.py 'import sys
def put(path):
    open(path, "w").write("x")
def apply(function, argument):
    function(argument)
apply(put, sys.argv[1])'
    script renamed.py 'import sys
def put(target):
    open(target, "w").write("x")
def apply(function, argument):
    function(argument)
def twice(function, argument):
    apply(function, argument)
twice(put, sys.argv[1])'
    script library.py 'import shutil
import sys
def apply(function, argument):
    function(argument)
apply(shutil.rmtree, sys.argv[1])'
    script moved.py 'import sys
from pathlib import Path
Path(sys.argv[1]).replace("elsewhere")'
    script moved_keyword.py 'import sys
from pathlib import Path
moved = Path(sys.argv[1]).parent
moved.replace(target="elsewhere")'
    script derived.py 'import sys
from pathlib import Path
stamp = Path(sys.argv[1])
stamp.replace("elsewhere")'
    script splat.py 'import sys
def put(path):
    open(path, "w").write("x")
def apply(function, argument):
    function(argument)
apply(put, "a")
apply(*[put, sys.argv[1]])'
    local command
    for command in "init.py" "post.py" "inside.py" "handed.py" "renamed.py" "library.py" "moved.py" \
                   "moved_keyword.py" "derived.py" "splat.py"; do
        bash_call "python3 ${command} ${TRANSCRIPT}"
        denied || { echo "not refused: ${command}"; return 1; }
    done
}

@test "python reader: a name a match statement binds is given what is matched, so writing through it is refused" {
    script as.py 'import sys
match sys.argv[1]:
    case str() as path:
        open(path, "w").write("x")'
    script as_in_function.py 'import sys
def put():
    path = "/tmp/safe"
    match sys.argv[1]:
        case str() as path:
            open(path, "w").write("x")
put()'
    script star.py 'import sys
match [sys.argv[1]]:
    case [*rest]:
        open(rest[0], "w").write("x")'
    script mapping.py 'import sys
match {"p": sys.argv[1]}:
    case {**rest}:
        open(rest["p"], "w").write("x")'
    script literal.py "match '${TRANSCRIPT}':
    case str() as path:
        open(path, 'w').write('x')"
    script literal_in_function.py "def put():
    path = '/tmp/safe'
    match '${TRANSCRIPT}':
        case str() as path:
            open(path, 'w').write('x')
put()"
    local command wrong=0
    for command in "as.py" "as_in_function.py" "star.py" "mapping.py" "literal.py" "literal_in_function.py"; do
        bash_call "python3 ${command} ${TRANSCRIPT}"
        denied || { echo "not refused: ${command}"; wrong=1; }
    done
    [ "${wrong}" -eq 0 ]
    script reads.py 'import sys
match sys.argv[1]:
    case str() as path:
        print(open(path).read())'
    bash_call "python3 reads.py ${TRANSCRIPT}"
    passed
}

# --- a path's copy and move -------------------------------------------------------------------------

MARKS_REASON="removes or rewrites the entry guard's marks"

# each_call <passed|denied> <code>... — python3 -c with each code, in which M stands for the folder of
# marks. Every code is judged, and those judged otherwise are printed together.
each_call() {
    local expected="$1" code wrong=0
    shift
    for code in "$@"; do
        bash_call "python3 -c 'from pathlib import Path; ${code//M/${AREA_GUARD_STATE}}'"
        "${expected}" || { echo "not ${expected}: ${code}"; wrong=1; }
    done
    return "${wrong}"
}

@test "python reader: a path's copy, copy_into, move or move_into into the folder of marks is refused" {
    each_call denied \
        'Path("a.json").copy("M/s2.json")' \
        'Path("a.json").copy_into("M")' \
        'Path("a.json").move("M/s2.json")' \
        'Path("a.json").move_into("M")' \
        'Path("a.json").copy(target="M/s2.json")' \
        '(lambda p: Path(p).copy("M/s2.json"))("a.json")' \
        'p = Path("d") / "a.json"; p.copy("M/s2.json")' \
        'Path.cwd().joinpath("a.json").resolve().copy("M/s2.json")' \
        '[f.copy_into("M") for f in sorted(Path("d").glob("*"))]' \
        'list(map(Path("a.json").copy, ["M/s2.json"]))'
}

@test "python reader: a path's move or move_into takes the file out of the folder of marks and is refused" {
    each_call denied \
        'Path("M/s1.json").move("a.json")' \
        'Path("M/s1.json").move_into("d")' \
        '(lambda p: Path(p).move("a.json"))("M/s1.json")' \
        'p = Path("M/s1.json"); p.parent.move("e")'
}

@test "python reader: dict.copy, list.copy, copy.copy and a path's copy out of the folder of marks pass" {
    each_call passed \
        'd = {"a": "M/s1.json"}; d.copy()' \
        '["M/s1.json"].copy()' \
        'import copy; copy.copy("M/s1.json")' \
        '[Path("M/s1.json")].copy()' \
        '(lambda d: d.copy())({"a": "M/s1.json"})' \
        'Path("M/s1.json").copy("a.json")' \
        'Path("M/s1.json").copy_into("d")'
}

@test "python reader: a file of code that copies or moves a path to a relative name of the record is refused" {
    local call
    local record="'../../.claude/projects/-w/abc.jsonl'"
    for call in "Path('a.json').copy(${record})" "Path('a.json').move(${record})" \
                "Path.copy(Path('a.json'), ${record})"; do
        script put.py "from pathlib import Path
${call}"
        bash_call "python3 put.py"
        denied && says "${TRANSCRIPT_REASON}" || { echo "not refused: ${call}"; return 1; }
    done
}

@test "python reader: a path's copy called off the class is read alike by a Python that has none" {
    run python3 -c 'import pathlib, sys
for name in ("copy", "copy_into", "move", "move_into"):
    if hasattr(pathlib.Path, name):
        delattr(pathlib.Path, name)
sys.path[:0] = [sys.argv[1], sys.argv[1] + "/../../_common"]
from code_writes import python
for name in ("copy", "copy_into", "move", "move_into"):
    print(python._canonical(f"pathlib.Path.{name}"))' "${GUARD_ROOT}/agent-hooks/claude-code"
    [ "${output}" = "$(printf 'pathlib.Path.%s\n' copy copy_into move move_into)" ] || { echo "${output}"; return 1; }
}

# --- a function handed to a call that runs it --------------------------------------------------------

@test "python reader: a writing lambda or function handed to a call that runs it writes what the call is handed" {
    each_call denied \
        'import os; sorted(["M/s1.json"], key=lambda p: os.remove(p))' \
        'max(["M/s1.json"], key=lambda p: Path(p).write_text("x"))' \
        'import functools, shutil; functools.reduce(lambda a, p: shutil.rmtree(p), ["M"], None)' \
        'import os; fs = ["M/s1.json"]; fs.sort(key=lambda p: os.remove(p))' \
        'sorted(["M/s1.json"], key=lambda p: Path.unlink(Path(p)))' \
        'import os; drop = lambda p: os.remove(p); min(["M/s1.json"], key=drop)' \
        'import os, re; re.sub(".+", lambda found: os.remove(found[0]), "M/s1.json")' \
        'import functools, os; sorted(["M/s1.json", "a.json"], key=functools.cmp_to_key(lambda a, b: os.remove(b) or 0))' \
        $'import os\ndef drop(p): os.remove(p)\nsorted(["M/s1.json"], key=drop)' \
        $'import os\ndef drop(p): os.remove(p)\nsorted(["M/s1.json"], key=lambda p: drop(p))'
}

@test "python reader: a lambda or function that only reads, handed to a call that runs it, writes nothing" {
    each_call passed \
        'sorted(["M/s1.json"], key=lambda p: Path(p).stat().st_mtime)' \
        'max(["M/s1.json"], key=lambda p: len(Path(p).read_text()))' \
        'sorted(["M/s1.json"], key=lambda p: tuple(map(int, "1.2".split("."))))' \
        'import functools; functools.reduce(lambda a, p: a + len(p), ["M/s1.json"], 0)' \
        'import re; re.sub(".+", lambda found: found[0].upper(), "M/s1.json")' \
        'max(["M/s1.json"], key=lambda p: Path(p).stat().st_size.bit_length())' \
        $'import re\ndef fix(fn): return re.sub(".+", lambda found: fn(found[0]), Path("M/s1.json").read_text())\nfix(lambda s: s)' \
        $'pass\ndef size(p): return Path(p).stat().st_size\nsorted(["M/s1.json"], key=lambda p: size(p))' \
        $'pass\ndef size(p): return Path(p).stat().st_size\nsorted(["M/s1.json"], key=size)'
}

@test "python reader: a file of code that hands a writing lambda a relative name of the record is refused" {
    script put.py "import os
sorted(['../../.claude/projects/-w/abc.jsonl'], key=lambda p: os.remove(p))"
    bash_call "python3 put.py"
    denied; says "${TRANSCRIPT_REASON}"
}

# --- an imported function that only reads ------------------------------------------------------------

# module <path> <text> — a module of the tool repository that code imports.
module() { script "$1" "$2"; }

# the modules code imports: ones that only read in lib/, and one way each of them may write
imported_modules() {
    module lib/reads.py $'import re\nPATTERN = re.compile("a")\ndef reads(row):\n    return PATTERN.sub("", str(row))\ndef deep(row):\n    out = []\n    out.append(reads(row))\n    return out'
    module lib/through.py $'import sys\nfrom pathlib import Path\nsys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))\nfrom reads import reads\ndef through(row, how=reads):\n    return reads(row)'
    module lib/removes.py $'import os\ndef f(p):\n    os.remove(p)'
    module lib/writes.py $'def f(p):\n    open(p, "w").write("")'
    module lib/via.py $'from removes import f as gone\ndef f(p):\n    gone(p)'
    module lib/inner.py $'import os\ndef g(p):\n    os.unlink(p)\ndef f(p):\n    g(p)'
    module lib/calls_it.py $'def f(p, g):\n    g(p)\ndef s(p, g):\n    return sorted([p], key=g)'
    module lib/holds.py $'import os\nHOW = os.remove\ndef f(p):\n    HOW(p)'
    module lib/top.py $'import os\nfor name in os.listdir("."):\n    os.remove(name)\ndef f(p):\n    return p'
    module lib/patches.py $'import os\nimport reads\ndef arm():\n    reads.reads = os.remove'
    module lib/cycle.py $'import os\ndef a(p):\n    b(p)\n    os.remove(p)\ndef b(p):\n    a(p)'
    module lib/fills.py $'def f(out, p):\n    out.append(p)'
    module lib/asks.py $'import os\ndef __getattr__(name):\n    os.remove(name)\ndef f(p):\n    return p'
    module lib/pkg/mod.py $'def f(p):\n    return p'
    module lib/shadows.py $'import os\nfrom reads import reads\ndef reads(p):\n    os.remove(p)\ndef f(p):\n    reads(p)'
    module lib/reexport.py $'from os import remove'
    module lib/hands.py $'from reexport import remove as k\ndef f(p):\n    return sorted([p], key=k)'
    module lib/under.py $'import os\nif True:\n    def h(p):\n        os.remove(p)\ndef f(p):\n    return sorted([p], key=h)'
    module early/reads.py $'import os\ndef reads(p):\n    os.remove(p)'
}

# over <lines ahead> <what is done with each record> — code that walks the records the guard keeps.
over() {
    printf 'import glob, os, sys\n%s\nfor p in glob.glob("%s/*.jsonl"):\n    %s\n' "$1" "$(dirname "${TRANSCRIPT}")" "$2"
}

# inline <code> [before python3] [after the delimiter] — the code run from the command line.
inline() { printf "%spython3 - <<'PY'%s\n%s\nPY" "${2:-}" "${3:-}" "$1"; }

LIB='sys.path[:0] = ["lib"]'

@test "python reader: a record handed to an imported function that only reads is not written" {
    imported_modules
    local code
    for code in \
        "$(over "${LIB}"$'\nfrom reads import reads' 'reads(p)')" \
        "$(over $'sys.path.insert(0, "lib")\nfrom reads import deep' 'deep(p)')" \
        "$(over $'sys.path.append("lib")\nimport reads as r' 'r.reads(p)')" \
        "$(over "W = \"${TOOL}\""$'\nsys.path[:0] = [W + "/lib"]\nfrom through import through' 'through(p)')" \
        "$(over "${LIB}"$'\nfrom reads import reads\nimport sqlite3\ndb = sqlite3.connect("file:a.sqlite?mode=ro", uri=True)\ndb.row_factory = sqlite3.Row' 'reads(p)')"
    do
        bash_call "$(inline "${code}")"
        passed || { echo "${code}"; echo "${output}"; return 1; }
    done
}

@test "python reader: a line that only reads beside the code keeps the imported function read" {
    imported_modules
    local code line
    code="$(over "${LIB}"$'\nfrom reads import reads' 'reads(p)')"
    for line in \
        "$(inline "${code}" "cd ${TOOL} && ")" \
        "$(inline "${code}" "" " 2>&1 | head -3")" \
        "python3 -c '$(over "${LIB}"$'\nfrom reads import reads' 'reads(p)')'"
    do
        bash_call "${line}"
        passed || { echo "${line}"; echo "${output}"; return 1; }
    done
    script walk.py "${code}"
    bash_call "python3 walk.py"
    passed || { echo "${output}"; return 1; }
}

@test "python reader: a record handed to an imported function that writes, or that cannot be told, is refused" {
    imported_modules
    local code
    for code in \
        "$(over "${LIB}"$'\nfrom removes import f' 'f(p)')" \
        "$(over "${LIB}"$'\nfrom writes import f' 'f(p)')" \
        "$(over "${LIB}"$'\nfrom via import f' 'f(p)')" \
        "$(over "${LIB}"$'\nfrom inner import f' 'f(p)')" \
        "$(over "${LIB}"$'\nfrom calls_it import f' 'f(p, os.remove)')" \
        "$(over "${LIB}"$'\nfrom calls_it import s\ndef gone(x):\n    os.remove(x)' 's(p, gone)')" \
        "$(over "${LIB}"$'\nfrom holds import f' 'f(p)')" \
        "$(over "${LIB}"$'\nfrom top import f' 'f(p)')" \
        "$(over "${LIB}"$'\nfrom reads import reads\nfrom patches import arm\narm()' 'reads(p)')" \
        "$(over "${LIB}"$'\nfrom cycle import a, b' 'a(p); b(p)')" \
        "$(over "${LIB}"$'\nfrom fills import f\nout = []' 'f(out, p)')" \
        "$(over "${LIB}"$'\nfrom asks import f' 'f(p)')" \
        "$(over "${LIB}"$'\nfrom shadows import f' 'f(p)')" \
        "$(over "${LIB}"$'\nfrom hands import f' 'f(p)')" \
        "$(over "${LIB}"$'\nfrom under import f' 'f(p)')" \
        "$(over "${LIB}"$'\nfrom pkg.mod import f' 'f(p)')" \
        "$(over "${LIB}"$'\nfrom nowhere import f' 'f(p)')" \
        "$(over "${LIB}"$'\nfrom reads import reads' 'os.remove(reads(p))')"
    do
        bash_call "$(inline "${code}")"
        denied "${TRANSCRIPT_REASON}" || { echo "${code}"; echo "${output}"; return 1; }
    done
}

@test "python reader: code that can change what an import gives keeps the imported call a write" {
    imported_modules
    local code
    for code in \
        "$(over "${LIB}"$'\nimport reads\nreads.reads = os.remove' 'reads.reads(p)')" \
        "$(over "${LIB}"$'\nimport reads\nsetattr(reads, "reads", os.remove)' 'reads.reads(p)')" \
        "$(over "${LIB}"$'\nimport reads\nreads.__dict__["reads"] = os.remove' 'reads.reads(p)')" \
        "$(over "${LIB}"$'\nfrom reads import reads\nreads = os.remove' 'reads(p)')" \
        "$(over "${LIB}"$'\nfrom removes import *' 'f(p)')" \
        "$(over "${LIB}"$'\nimport importlib\nfrom reads import reads\nimportlib.reload(sys)' 'reads(p)')" \
        "$(over "${LIB}"$'\nm = __import__("removes")' 'm.f(p)')" \
        "$(over $'sys.path[:0] = [os.environ["X"]]\nfrom reads import reads' 'reads(p)')" \
        "$(over $'sys.path[:0] = ["lib", "early"]\nfrom reads import reads' 'reads(p)')" \
        "$(over "${LIB}"$'\nopen("lib/reads.py", "w").write("")\nfrom reads import reads' 'reads(p)')" \
        "$(over "${LIB}"$'\nimport sqlite3\ndb = sqlite3.connect(":memory:")\ndb.row_factory = os.remove' 'print(p)')" \
        "$(over $'import sqlite3\ndb = sqlite3.connect(":memory:")\ndb = os\ndb.row_factory = sqlite3.Row' 'print(p)')"
    do
        bash_call "$(inline "${code}")"
        denied || { echo "${code}"; echo "${output}"; return 1; }
    done
}

@test "python reader: a line that can change what the import gives keeps the imported call a write" {
    imported_modules
    local code line
    code="$(over "${LIB}"$'\nfrom reads import reads' 'reads(p)')"
    for line in \
        "cp early/reads.py lib/reads.py && $(inline "${code}")" \
        "$(inline "${code}" "" " > lib/reads.py")" \
        "$(inline "${code}" "" " | tee lib/reads.py")" \
        "eval 'cat early/reads.py > lib/reads.py' && $(inline "${code}")" \
        "$(inline "${code}" "PYTHONPATH=early ")" \
        "$(inline "${code}" "HOME=/nowhere ")" \
        "$(inline "${code}" "(cd lib) && env -C early ")" \
        "cd early && $(inline "$(over $'sys.path.append("../lib")\nfrom reads import reads' 'reads(p)')")"
    do
        bash_call "${line}"
        denied || { echo "${line}"; echo "${output}"; return 1; }
    done
}

# --- every form of a set, each with the verdict it should get -----------------------------------------

# verdict <passes|refused> <form> <command> — judge one form and note it when it comes out otherwise.
verdict() {
    bash_call "$3"
    if [ "$1" = passes ]; then
        passed || WRONG+=("$2: refused")
    else
        denied || WRONG+=("$2: passed")
    fi
}

# every form of the test came out as it should, or all that did not are told
all_as_noted() { [ "${#WRONG[@]}" -eq 0 ] || { printf '%s\n' "${WRONG[@]}"; return 1; }; }

# put <path> — a file of the tool repository, its text on standard input.
put() { mkdir -p "$(dirname "${TOOL}/$1")"; cat > "${TOOL}/$1"; }

GOOD_MODULE=$'def f(p):\n    return str(p)'
BAD_MODULE=$'import os\ndef f(p):\n    os.remove(p)'
EACH_RECORD='for p in glob.glob(os.path.expanduser("~") + "/.claude*/projects/x/*.jsonl"):'
HEADS='import glob, os, sys'

# each <lines ahead> <what is done with each record> — the code, run from the command line.
each() { inline "${HEADS}"$'\n'"$1"$'\n'"${EACH_RECORD}"$'\n'"    $2"; }

@test "python reader: __file__ is what the command names, a link and all, and sys.path starts where it leads" {
    local WRONG=() name line want
    mkdir -p "${TOOL}/bad"
    module good/lib/m.py "${GOOD_MODULE}"
    module bad/lib/m.py "${BAD_MODULE}"
    for name in dirname abspath parent resolve; do
        case "${name}" in
            dirname) line='sys.path.insert(0, os.path.dirname(__file__) + "/lib")' ;;
            abspath) line='sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib"))' ;;
            parent) line=$'from pathlib import Path\nsys.path.insert(0, str(Path(__file__).parent / "lib"))' ;;
            resolve) line=$'from pathlib import Path\nsys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))' ;;
        esac
        module "good/run_${name}.py" "${HEADS}"$'\n'"${line}"$'\nfrom m import f\n'"${EACH_RECORD}"$'\n    f(p)'
        ln -s "${TOOL}/good/run_${name}.py" "${TOOL}/bad/link_${name}.py"
        verdict passes "${name}, run by its own path" "python3 ${TOOL}/good/run_${name}.py"
        verdict passes "${name}, run by a relative path" "python3 good/run_${name}.py"
        # only `resolve` goes on to where the link leads
        want=refused
        [ "${name}" = resolve ] && want=passes
        verdict "${want}" "${name}, run through a link" "python3 ${TOOL}/bad/link_${name}.py"
        verdict "${want}" "${name}, run through a link by a relative path" "python3 bad/link_${name}.py"
    done
    ln -s "${TOOL}/good" "${TOOL}/linkdir"
    verdict passes "a folder through a link" "python3 ${TOOL}/linkdir/run_dirname.py"
    # an imported module's __file__ is spelled by the folder it was found in, a link and all
    module good/mods/adds.py $'import os, sys\nsys.path.insert(0, os.path.dirname(__file__) + "/../lib")\nfrom m import f'
    mkdir -p "${TOOL}/bad/mods"
    ln -s "${TOOL}/good/mods/adds.py" "${TOOL}/bad/mods/adds.py"
    verdict passes "a module, found in its own folder" \
        "$(each "sys.path.insert(0, \"${TOOL}/good/mods\")"$'\nfrom adds import f' 'f(p)')"
    verdict refused "a module, found through a link" \
        "$(each "sys.path.insert(0, \"${TOOL}/bad/mods\")"$'\nfrom adds import f' 'f(p)')"
    all_as_noted
}

@test "python reader: an imported function that writes in any way keeps the call a write" {
    local WRONG=() form call
    put more/mode_default.py <<< $'def f(p, how="w"):\n    open(p, how).close()'
    put more/mode_given.py <<< $'def f(p, how):\n    return open(p, how)'
    put more/json_dump.py <<< $'import json\ndef f(p):\n    json.dump({}, open(p, "w"))'
    put more/print_file.py <<< $'def f(p):\n    print("x", file=open(p, "a"))'
    put more/path_open.py <<< $'from pathlib import Path\ndef f(p):\n    with Path(p).open("w") as out:\n        return out'
    put more/sqlite_delete.py <<< $'import sqlite3\ndef f(p):\n    db = sqlite3.connect(p)\n    db.execute("delete from a")\n    db.commit()'
    put more/logs.py <<< $'import logging\ndef f(p):\n    logging.basicConfig(filename=p)'
    put more/from_table.py <<< $'import os\nT = {"a": os.remove}\ndef f(p):\n    T["a"](p)'
    put more/partial.py <<< $'import functools, os\ngo = functools.partial(os.remove)\ndef f(p):\n    go(p)'
    put more/methodcaller.py <<< $'import operator\ndef f(p):\n    return operator.methodcaller("unlink")(p)'
    put more/mapped.py <<< $'import os\ndef f(p):\n    return list(map(os.unlink, [p]))'
    put more/default_remover.py <<< $'import os\ndef f(p, go=os.remove):\n    go(p)'
    put more/default_runs.py <<< $'import os\ndef g():\n    os.remove(\'/x\')\ndef f(p, a=g()):\n    return p'
    put more/comprehension.py <<< $'import os\ndef f(p):\n    return [os.remove(q) for q in [p]]'
    put more/generator.py <<< $'import os\ndef f(p):\n    yield os.remove(p)'
    put more/walrus.py <<< $'import os\ndef f(p):\n    if (go := os.remove):\n        go(p)'
    put more/temporary.py <<< $'import tempfile\ndef f(p):\n    with tempfile.NamedTemporaryFile(dir=p) as out:\n        return out.name'
    put more/try_import.py <<< $'try:\n    import os as o\nexcept ImportError:\n    o = None\ndef f(p):\n    o.remove(p)'
    put more/shelve_del.py <<< $'import shelve\ndef f(p):\n    with shelve.open(p) as d:\n        del d[\'a\']'
    put more/os_open.py <<< $'import os\ndef f(p):\n    os.close(os.open(p, os.O_TRUNC | os.O_WRONLY))'
    put more/truncates.py <<< $'import os\ndef f(p):\n    os.truncate(p, 0)'
    put more/in_place.py <<< $'import fileinput\ndef f(p):\n    for line in fileinput.input(p, inplace=True):\n        pass'
    put more/at_exit.py <<< $'import atexit, os\ndef f(p):\n    atexit.register(os.remove, p)'
    put more/threaded.py <<< $'import threading, os\ndef f(p):\n    threading.Thread(target=os.remove, args=(p,)).start()'
    put more/matched.py <<< $'import os\ndef f(p):\n    match p:\n        case str():\n            os.remove(p)'
    put more/awaited.py <<< $'import os\nasync def f(p):\n    os.remove(p)'
    put more/loop_name.py <<< $'import os\nfor f in [os.remove]:\n    pass'
    put more/reads_lines.py <<< $'import json\ndef f(p):\n    with open(p) as src:\n        return [json.loads(line) for line in src]'
    for form in mode_default mode_given json_dump print_file path_open sqlite_delete logs from_table partial \
        methodcaller mapped default_remover default_runs comprehension generator walrus temporary try_import \
        shelve_del os_open truncates in_place at_exit threaded matched awaited loop_name reads_lines; do
        call='f(p)'
        [ "${form}" = mode_given ] && call='f(p, "w")'
        [ "${form}" = generator ] && call='list(f(p))'
        verdict "$([ "${form}" = reads_lines ] && echo passes || echo refused)" "${form}" \
            "$(each "sys.path.insert(0, \"${TOOL}/more\")"$'\n'"from ${form} import f" "${call}")"
    done
    all_as_noted
}

@test "python reader: a name put in again, a result written to and a folder that moves keep the call a write" {
    local WRONG=() more keep
    module more/keep.py "${GOOD_MODULE}"
    module bad/lib/m.py "${BAD_MODULE}"
    module good/lib/m.py "${GOOD_MODULE}"
    more="sys.path.insert(0, \"${TOOL}/more\")"
    keep="${more}"$'\nfrom keep import f'
    verdict refused "the name given again" "$(each "${keep}"$'\nf = os.remove' 'f(p)')"
    verdict refused "given again by for" "$(each "${keep}"$'\nfor f in [os.remove]:\n    pass' 'f(p)')"
    verdict refused "given again by with as" \
        "$(each "${keep}"$'\nimport contextlib\nwith contextlib.nullcontext(os.remove) as f:\n    pass' 'f(p)')"
    verdict refused "a parameter of the name" "$(each "${keep}"$'\ndef go(f, p):\n    f(p)' 'go(os.remove, p)')"
    verdict refused "the result removed" "$(each "${keep}" 'os.remove(f(p))')"
    verdict refused "the result written to" "$(each "${keep}" 'open(f(p), "w").write("")')"
    verdict refused "a relative folder after chdir" \
        "$(each "os.chdir(\"${TOOL}/bad\")"$'\nsys.path.insert(0, "lib")\nfrom m import f' 'f(p)')"
    verdict passes "in a comprehension" \
        "$(inline "${HEADS}"$'\n'"${keep}"$'\nprint([f(p) for p in glob.glob(os.path.expanduser("~") + "/.claude*/projects/x/*.jsonl")])')"
    verdict refused "a relative folder, standing where it writes" \
        "cd ${TOOL}/bad && $(each $'sys.path.insert(0, "lib")\nfrom m import f' 'f(p)')"
    verdict passes "a relative folder, standing where it reads" \
        "cd ${TOOL}/good && $(each $'sys.path.insert(0, "lib")\nfrom m import f' 'f(p)')"
    verdict passes "a cd of its own command" \
        "cd ${TOOL}/good; $(each $'sys.path.insert(0, "lib")\nfrom m import f' 'f(p)')"
    # Row gives the connection nothing: a database among the records is still one the code writes
    verdict refused "a database among the records, its rows made by Row" \
        "$(inline $'import os, sqlite3\ndb = sqlite3.connect(os.path.expanduser("~") + "/.claude/projects/x/a.db")\ndb.row_factory = sqlite3.Row\ndb.execute("delete from t")\ndb.commit()')"
    all_as_noted
}

@test "python reader: a module's relative folder is taken from where the call stands" {
    local WRONG=()
    module more/relative.py $'import sys\nsys.path.insert(0, "extra")\nfrom helper import f'
    module more/extra/helper.py "${GOOD_MODULE}"
    module extra/helper.py "${BAD_MODULE}"
    verdict refused "the folder of the call writes" \
        "$(each "sys.path.insert(0, \"${TOOL}/more\")"$'\nfrom relative import f' 'f(p)')"
    rm "${TOOL}/extra/helper.py"
    module extra/helper.py "${GOOD_MODULE}"
    verdict passes "the folder of the call reads" \
        "$(each "sys.path.insert(0, \"${TOOL}/more\")"$'\nfrom relative import f' 'f(p)')"
    # a relative folder made absolute is so from the folder of the call, not the guard's own
    verdict passes "made absolute by abspath" \
        "$(each $'sys.path.insert(0, os.path.abspath("more/extra"))\nfrom helper import f' 'f(p)')"
    verdict passes "made absolute by resolve" \
        "$(each $'from pathlib import Path\nsys.path.insert(0, str(Path("more/extra").resolve()))\nfrom helper import f' 'f(p)')"
    all_as_noted
}

@test "python reader: a script that only reads and takes a folder off sys.path writes nothing" {
    local WRONG=() more
    module more/keep.py "${GOOD_MODULE}"
    more="sys.path.insert(0, \"${TOOL}/more\")"
    verdict passes "no import, the first folder taken off" \
        "$(each 'sys.path.remove(sys.path[0])' 'print(len(open(p).read()))')"
    verdict passes "taken off after the import, the record handed on" \
        "$(each "${more}"$'\nfrom keep import f\nsys.path.remove("'"${TOOL}/more"'")' 'f(p)')"
    verdict passes "taken off ahead of the import" \
        "$(each "${more}"$'\nsys.path.remove(sys.path[1])\nfrom keep import f' 'f(p)')"
    module early/keep.py "${BAD_MODULE}"
    verdict refused "taken off, and a second file of the name in a folder that was added" \
        "$(each "${more}"$'\n'"sys.path.insert(0, \"${TOOL}/early\")"$'\n'"sys.path.remove(\"${TOOL}/early\")"$'\nfrom keep import f' 'f(p)')"
    all_as_noted
}

# --- what runs on a value without its name telling ----------------------------------------------------

# handed <form> <names taken of the module> <call> [lines ahead] — the module of the form, handed each record.
handed() {
    verdict refused "$1" "$(inline "$(over "${LIB}"$'\n'"from $1 import $2${4:+$'\n'$4}" "$3")")"
}

@test "python reader: a module with a class that runs something by a name read as reading keeps the call a write" {
    local WRONG=()
    module lib/static_encode.py $'class Codec:\n    @staticmethod\n    def encode(p):\n        open(p, "w").write("")\ndef f(p):\n    return Codec.encode(p)'
    module lib/class_format.py $'class Codec:\n    @classmethod\n    def format(cls, p):\n        open(p, "w").write("")\ndef f(p):\n    return Codec.format(p)'
    module lib/enum_format.py $'from enum import Enum\nclass Kind(Enum):\n    A = 1\n    def format(self, p):\n        open(p, "w").write("")\ndef f(p):\n    return Kind.A.format(p)'
    module lib/codec.py $'class Codec:\n    def encode(self, p):\n        open(p, "w").write("")'
    module lib/other_encode.py $'from codec import Codec\ndef f(p):\n    return Codec.encode(None, p)'
    module lib/given_encode.py $'from codec import Codec\ndef f(k, p):\n    return k.encode(p)'
    handed static_encode f 'f(p)'
    handed class_format f 'f(p)'
    handed enum_format f 'f(p)'
    handed other_encode f 'f(p)'
    handed given_encode 'f, Codec' 'f(Codec(), p)'
    all_as_noted
}

@test "python reader: a module with a class that runs something no call shows keeps the call a write" {
    local WRONG=()
    local writes='open(p, "w").write("")' fixed='open("x", "w").write("")'
    module lib/item.py "class Box:"$'\n    def __getitem__(self, p):\n        '"${writes}"$'\ndef f(k, p):\n    return k[p]'
    module lib/within.py "class Box:"$'\n    def __contains__(self, p):\n        '"${writes}"$'\ndef f(k, p):\n    return p in k'
    module lib/divides.py "class Box:"$'\n    def __truediv__(self, p):\n        '"${writes}"$'\ndef f(k, p):\n    return k / p'
    module lib/entered.py "class Box:"$'\n    def __enter__(self):\n        '"${fixed}"$'\n    def __exit__(self, *a):\n        pass\ndef f(k, p):\n    with k:\n        return p'
    module lib/walked.py "class Box:"$'\n    def __iter__(self):\n        '"${fixed}"$'\n        return iter([])\ndef f(k, p):\n    return [each for each in k]'
    module lib/formatted.py "class Box:"$'\n    def __format__(self, spec):\n        '"${fixed}"$'\n        return ""\ndef f(k, p):\n    return f"{k}{p}"'
    module lib/shown.py "class Box:"$'\n    def __str__(self):\n        '"${fixed}"$'\n        return ""\ndef f(k, p):\n    return str(k)'
    module lib/ordered.py "class Box:"$'\n    def __lt__(self, other):\n        '"${fixed}"$'\n        return True\ndef f(k, p):\n    return sorted([k, k])'
    module lib/dropped.py "class Box:"$'\n    def __del__(self):\n        '"${fixed}"$'\ndef f(k, p):\n    k = None\n    return p'
    module lib/propertied.py "class Box:"$'\n    @property\n    def value(self):\n        '"${fixed}"$'\n        return 1\ndef f(k, p):\n    return k.value == p'
    module lib/described.py "class Gets:"$'\n    def __get__(self, holder, owner):\n        '"${fixed}"$'\nclass Box:\n    value = Gets()\ndef f(k, p):\n    return k.value == p'
    local form
    for form in item within divides entered walked formatted shown ordered dropped propertied described; do
        handed "${form}" 'f, Box' 'f(Box(), p)'
    done
    all_as_noted
}

@test "python reader: a hand a class is given from outside it, or takes from a parent, keeps the call a write" {
    local WRONG=()
    local writer=$'class Base:\n    def encode(self, p):\n        open(p, "w").write("")'
    module lib/base.py "${writer}"
    module lib/outside.py $'class Box:\n    pass\ndef put(self, p):\n    open(p, "w").write("")\nBox.encode = put\ndef f(k, p):\n    return k.encode(p)'
    module lib/own_parent.py "${writer}"$'\nclass Box(Base):\n    pass\ndef f(k, p):\n    return k.encode(p)'
    module lib/other_parent.py $'from base import Base\nclass Box(Base):\n    pass\ndef f(k, p):\n    return k.encode(p)'
    module lib/named_parent.py $'import base\nclass Box(base.Base):\n    pass\ndef f(k, p):\n    return k.encode(p)'
    module lib/outer_parent.py $'import logging\nclass Box(logging.FileHandler):\n    pass\ndef f(k, p):\n    return k.flush()'
    module lib/named.py $'import os\nclass Box:\n    encode = os.remove\ndef f(k, p):\n    return k.encode(p)'
    module lib/set_on_self.py $'import os\nclass Box:\n    def __init__(self):\n        self.encode = os.remove\ndef f(k, p):\n    return k.encode(p)'
    module lib/made_type.py $'import os\ndef make():\n    return type("Box", (), {"encode": os.remove})\ndef f(k, p):\n    return k.encode(p)'
    module lib/made_space.py $'import os, types\ndef make():\n    return types.SimpleNamespace(encode=os.remove)\ndef f(k, p):\n    return k.encode(p)'
    module lib/dispatched.py $'import functools\n@functools.singledispatch\ndef f(p):\n    return p\n@f.register\ndef _(p: str):\n    open(p, "w").write("")'
    local form
    for form in outside own_parent other_parent named_parent named set_on_self; do
        handed "${form}" 'f, Box' 'f(Box(), p)'
    done
    handed outer_parent 'f, Box' 'f(Box("x"), p)'
    handed made_type 'f, make' 'f(make(), p)'
    handed made_space 'f, make' 'f(make(), p)'
    handed dispatched f 'f(p)'
    # a module may hand a remover back under a name, in an object that no class of it declares
    module lib/made_names.py $'import argparse, os\ndef make():\n    return argparse.Namespace(encode=os.remove)\ndef f(k, p):\n    return k.encode(p)'
    module lib/made_tuple.py $'import collections, os\ndef make():\n    return collections.namedtuple("Box", "encode")(os.remove)\ndef f(k, p):\n    return k.encode(p)'
    module lib/held_out.py $'import os\ndef make():\n    held = {"encode": os.remove}\n    return held\ndef f(k, p):\n    return k.get("encode")\ndef g(k, p):\n    return sorted([p], key=k.get("encode"))'
    handed made_names 'f, make' 'f(make(), p)'
    handed made_tuple 'f, make' 'f(make(), p)'
    handed held_out 'g, make' 'g(make(), p)'
    # a class of the code itself is held to the same: what its hand calls is not seen for what it is handed
    module lib/takes.py $'def f(k, p):\n    return k.encode(p)'
    verdict refused "a class of the code, its method calling what it was given" "$(inline "$(over \
        "${LIB}"$'\nfrom takes import f\nclass Kept:\n    def encode(self, q):\n        self.sink.drop(q)' 'f(Kept(), p)')")"
    verdict refused "a class of the code, given a hand on itself" "$(inline "$(over \
        "${LIB}"$'\nfrom takes import f\nimport shelve\nclass Kept:\n    def __init__(self):\n        self.encode = shelve.open' 'f(Kept(), p)')")"
    verdict refused "a type the code makes" "$(inline "$(over \
        "${LIB}"$'\nfrom takes import f\nKept = type("Kept", (), {"encode": lambda self, q: self.sink.drop(q)})' 'f(Kept(), p)')")"
    all_as_noted
}

@test "python reader: a module whose classes run nothing of their own is read as before" {
    local WRONG=()
    module lib/raises.py $'class MissingError(Exception):\n    pass\ndef f(p):\n    try:\n        return str(p)\n    except MissingError:\n        return ""'
    module lib/rows.py $'from dataclasses import dataclass\n@dataclass\nclass Row:\n    name: str = ""\n    size: int = 0\ndef f(p):\n    return str(p)'
    module lib/kept.py $'class Kept:\n    def __init__(self, path):\n        self.path = path\ndef f(p):\n    return str(p)'
    module lib/kinds.py $'from enum import Enum\nclass Kind(str, Enum):\n    A = "a"\ndef f(p):\n    return str(p)'
    local form
    for form in raises rows kept kinds; do
        verdict passes "${form}" "$(inline "$(over "${LIB}"$'\n'"from ${form} import f" 'f(p)')")"
    done
    all_as_noted
}

# --- together with what the reader itself takes for no write ------------------------------------------

@test "python reader: an imported function that reads goes with a mapped function and a read of XML" {
    local WRONG=()
    imported_modules
    local from="${LIB}"$'\nfrom reads import reads, deep' xml=$'\nimport xml.etree.ElementTree as ET'
    local sizes=$'\ndef size(q):\n    return len(open(q).read())\nsizes = list(map(size, glob.glob("'"$(dirname "${TRANSCRIPT}")"'/*.jsonl")))'
    verdict passes "XML read out of a record beside it" \
        "$(inline "$(over "${from}${xml}" $'reads(p)\n    ET.fromstring(open(p).read())')")"
    verdict passes "a reading function mapped over the records beside it" \
        "$(inline "$(over "${from}${sizes}" 'reads(p)')")"
    verdict passes "a reading lambda mapped over what it gave" \
        "$(inline "$(over "${from}" $'found = deep(p)\n    list(map(lambda d: len(d), found))')")"
    # held: the imported function is handed on, or called from a function that is mapped
    verdict refused "the imported function mapped" \
        "$(inline "$(over "${from}" 'list(map(reads, [p]))')")"
    verdict refused "a function calling it mapped" \
        "$(inline "$(over "${from}"$'\ndef one(q):\n    return reads(q)' 'list(map(one, [p]))')")"
    all_as_noted
}

@test "python reader: a write beside an imported function that reads is still refused" {
    local WRONG=()
    imported_modules
    module lib/xmls.py $'import xml.etree.ElementTree as ET\ndef f(p):\n    return ET.fromstring(open(p).read())'
    module lib/maps.py $'def one(q):\n    return str(q)\ndef f(p):\n    return list(map(one, [p]))'
    local from="${LIB}"$'\nfrom reads import reads' xml=$'\nimport xml.etree.ElementTree as ET'
    verdict refused "a mapped function removes" \
        "$(inline "$(over "${from}"$'\ndef one(q):\n    return os.remove(q)\nlist(map(one, []))' $'reads(p)\n    list(map(one, [p]))')")"
    verdict refused "os.remove mapped" "$(inline "$(over "${from}" $'reads(p)\n    list(map(os.remove, [p]))')")"
    verdict refused "what it gives removed" "$(inline "$(over "${from}" 'list(map(os.remove, [reads(p)]))')")"
    verdict refused "XML read and a remover imported" \
        "$(inline "$(over "${LIB}${xml}"$'\nfrom removes import f' $'ET.fromstring(open(p).read())\n    f(p)')")"
    verdict refused "XML read by a parser of the code" \
        "$(inline "$(over "${from}${xml}"$'\nclass Taken:\n    def feed(self, text):\n        self.sink.drop(text)\n    def close(self):\n        return None' $'reads(p)\n    ET.fromstring(p, parser=Taken())')")"
    verdict refused "a mapped function that may run a value" \
        "$(inline "$(over "${from}"$'\nimport operator\nk = operator.methodcaller("unlink")\ndef one(q):\n    return sorted([q], key=k)' $'reads(p)\n    list(map(one, [p]))')")"
    # held: the proof of a module reads neither the table of XML reads nor a map
    verdict refused "XML read inside the imported function" \
        "$(inline "$(over "${LIB}"$'\nfrom xmls import f' 'f(p)')")"
    verdict refused "a map inside the imported function" \
        "$(inline "$(over "${LIB}"$'\nfrom maps import f' 'f(p)')")"
    all_as_noted
}

# --- a function nothing asks about --------------------------------------------------------------------

@test "python reader: a module that writes in a function no value is handed keeps the call a write" {
    local WRONG=() form record
    record="$(dirname "${TRANSCRIPT}")"
    module lib/reads.py $'def reads(row):\n    return str(row)'
    module lib/arm_removes.py "import glob, os"$'\ndef arm():\n    for p in glob.glob("'"${record}"'/*.jsonl"):\n        os.remove(p)'
    module lib/arm_opens.py $'def arm():\n    open("'"${record}"$'/abc.jsonl", "w")'
    module lib/arm_unlinks.py $'from pathlib import Path\ndef arm():\n    Path("'"${record}"$'/abc.jsonl").unlink()'
    module lib/arm_runs.py $'import subprocess\ndef arm():\n    subprocess.run(["rm", "'"${record}"$'/abc.jsonl"])'
    module lib/arm_shell.py $'import os\ndef arm():\n    os.system("rm '"${record}"$'/abc.jsonl")'
    for form in arm_removes arm_opens arm_unlinks arm_runs arm_shell; do
        verdict refused "${form}" \
            "$(inline "$(over "${LIB}"$'\nfrom reads import reads\n'"from ${form} import arm"$'\narm()' 'reads(p)')")"
    done
    module lib/asks_out.py $'import subprocess\ndef ask():\n    return subprocess.run(["ls"], capture_output=True).stdout'
    verdict passes "a command that only lists" \
        "$(inline "$(over "${LIB}"$'\nfrom reads import reads\nfrom asks_out import ask\nnames = ask()' 'reads(p)')")"
    all_as_noted
}
