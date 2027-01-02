#!/usr/bin/env bats
# agent-hooks/claude-code/{after_worker,hand_after,after_settle}.py — a look that runs out of its time goes on with
# what it put off, behind the sheets that wait, until all of it is looked at; meanwhile no other look takes those
# files, and a commit waits for it only where it carries one of them.

load ../../_internal/helpers
load ../../_internal/secret-keys
load _internal/verdicts
load _internal/hand-after
load _internal/look-behind

setup() {
    hand_setup
    unset GUARD_LOOK_IN_FRONT
    export GUARD_LOOK_IDLE_S=1 GUARD_LOOK_WAIT_S=0.3
    export GUARD_LOOK_BEFORE_S=60
    export GUARD_FRONT_LIMIT_S=12
    HOLDERS=()
}

teardown() {
    [ "${#HOLDERS[@]}" -eq 0 ] || kill "${HOLDERS[@]}" 2> /dev/null || true
    record_test_duration
}

# three_groups — a call that leaves three files, too large for two of them to share a group of checks (which the
# variable makes small); the word of the list is in the one written first, which is checked last.
three_groups() {
    export GUARD_HAND_GROUP_BYTES=4096
    began
    python3 - "${ORG}/team" "${SENTINEL}" <<'PY'
import sys
from pathlib import Path

folder, word = Path(sys.argv[1]), sys.argv[2]
for number in range(3):
    text = "a plain line of a long file\n" * 100
    (folder / f"long-{number}.txt").write_text(text + (f"signed {word}\n" if number == 0 else ""))
PY
    expects toolu_three "[[\"${ORG}/team\", true]]" "company"
    after toolu_three
}

@test "cut-looks: a look cut with some finished goes on until all is looked at, and is not told as given up" {
    export GUARD_TEST_LOOK_GROUPS=1
    three_groups
    passed
    looked
    next_call toolu_next
    reported
    told_of "${ORG}/team/long-0.txt" names
    [[ "${output}" != *"were not all looked at"* ]]
}

@test "cut-looks: it ends while one of its files is written over and over" {
    export GUARD_TEST_LOOK_GROUPS=1
    three_groups
    ( while :; do echo "another line" >> "${ORG}/team/long-2.txt"; sleep 0.05; done ) > /dev/null 2>&1 3>&- &
    HOLDERS+=($!)
    looked
}

# carried <file>... — these are what a cut look of the session left, and a sheet of it waits to go on with them. The
# sheet stands in the folder STANDS names, or nowhere.
carried() {
    python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "$@" <<'PY'
import os
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import after_queue
import area_marks
import hand_after

files = [Path(name).resolve() for name in sys.argv[2:]]
area_marks.keep_unlooked("s1", hand_after.CARRIED, [(path, path.stat().st_ctime_ns) for path in files])
variables = after_queue.environment()
after_queue.put({"session": "s1", "event": {"tool_use_id": "toolu_left"}, "env": variables,
                 "key": after_queue.key(variables), "marks": [], "handed": None,
                 "hand": {**{name: [] for name in ("places", "there", "unlisted", "absent", "running_on")}, "goes_on": True,
                          "marks": [], "since": (since := os.stat(files[0]).st_ctime), "until": since, "began": since,
                          "broad": [[os.environ["STANDS"], True]] if "STANDS" in os.environ else []}})
PY
}

@test "cut-looks: while a sheet waits to go on, the look of a later call takes none of its files" {
    printf 'signed %s\n' "${SENTINEL}" > "${ORG}/team/left.txt"
    hold s1
    carried "${ORG}/team/left.txt"
    began
    printf 'plain\n' > "${OUT}/made.txt"
    GUARD_LOOK_IN_FRONT=1 after toolu_later
    [[ "${output}" != *"left.txt"* ]] || { echo "${output}"; false; }
    # with that sheet gone, the next call's look takes the file
    find "${AREA_GUARD_STATE}/behind/jobs" -type f -delete
    began
    GUARD_LOOK_IN_FRONT=1 after toolu_last
    [[ "${output}" == *"left.txt"* ]] || { echo "${output}"; false; }
}

@test "cut-looks: a commit waits for a sheet that goes on only where it holds one of its files" {
    printf 'note\n' > "${OUT}/left.txt"
    printf 'note\n' > "${OUT}/other.txt"
    carried "${OUT}/left.txt"
    run python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "${OUT}" <<'PY'
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import after_queue
import after_settle

out = Path(sys.argv[2]).resolve()
sheets = after_queue.waiting_sheets()
for name, listed in (("left.txt", True), ("other.txt", False)):
    found = after_settle._may_list(sheets, [out / name], session="s1")
    assert bool(found) is listed, (name, found)
print("held")
PY
    [ "${status}" -eq 0 ] && [ "${output}" = held ] || { echo "${output}"; false; }
}

@test "cut-looks: while a walk is left, a commit waits for a sheet that goes on for a file where it stands too" {
    printf 'note\n' > "${OUT}/left.txt"
    mkdir -p "${H}/walked"
    STANDS="${H}/walked" carried "${OUT}/left.txt"
    printf 'note\n' > "${H}/walked/not-reached.txt"
    run python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "${OUT}/left.txt" "${H}/walked" <<'PY'
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import after_queue
import after_settle
import walk_rests

left, walked = Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve()
file = walked / "not-reached.txt"


def held(path: Path) -> bool:
    return bool(after_settle._may_list(after_queue.waiting_sheets(), [path], session="s1"))


assert held(left) and not held(file), "with no walk left, only a file put off is waited for"
walk_rests.save("s1", [walk_rests.Rest(str(walked), True, False, [(0.0, 1.0)], [(str(file), None)], [])])
assert held(left) and held(file), "a walk is left"
print("held")
PY
    [ "${status}" -eq 0 ] && [ "${output}" = held ] || { echo "${output}"; false; }
}

# later_cut — a sheet of the session, made before it had read anything, waits to go on; the session has read the
# company since, and a later call, cut and put away for that sheet, left <file>, put off, in a public repository and
# a walk below ${H}/walked.
later_cut() {
    printf 'note\n' > "${OUT}/first.txt"
    hold s1
    carried "${OUT}/first.txt"
    read_in "${ORG}/team/x.txt" || true
    mkdir -p "${H}/walked"
    printf 'signed %s\n' "${SENTINEL}" > "${PUBLIC}/later.txt"
    printf 'note\n' > "${H}/walked/not-reached.txt"
    python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "${OUT}/first.txt" "${PUBLIC}/later.txt" "${H}/walked" <<'PY'
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import area_marks
import hand_after
import walk_rests

first, later, walked = (Path(name).resolve() for name in sys.argv[2:])
area_marks.keep_unlooked("s1", hand_after.CARRIED, [(path, path.stat().st_ctime_ns) for path in (first, later)])
walk_rests.save("s1", [walk_rests.Rest(str(walked), True, False, [(0.0, 1.0)],
                                       [(str(walked / "not-reached.txt"), None)], [])])
PY
}

@test "cut-looks: a sheet that goes on judges what a later call left with the areas the session has read by now" {
    printf 'plain\n' > "${ORG}/team/x.txt"
    later_cut
    run python3 - "${GUARD_ROOT}/agent-hooks/claude-code" <<'PY'
import os
import sys

sys.path.insert(0, sys.argv[1])
import after_queue
import handed

(_, sheet), = after_queue.waiting_sheets()
assert sheet["marks"] == [] and sheet["hand"]["marks"] == []
refused, _, _ = handed.look(sheet)
print("\n".join(refused))
PY
    [ "${status}" -eq 0 ] || { echo "${output}"; false; }
    line="$(grep -F "${PUBLIC}/later.txt" <<< "${output}")" || { echo "${output}"; false; }
    [[ "${line}" == *"[place]"* && "${line}" == *"[names]"* ]] || { echo "${output}"; false; }
}

# commit_waits <file> — whether a commit of the file, which has no session of its own, waits for a sheet that waits.
commit_waits() {
    python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "$1" <<'PY'
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import after_queue
import after_settle

raise SystemExit(0 if after_settle._may_list(after_queue.waiting_sheets(), [Path(sys.argv[2]).resolve()]) else 1)
PY
}

@test "cut-looks: a commit waits for a file a later call put off, by the areas the session has read by now" {
    printf 'plain\n' > "${ORG}/team/x.txt"
    later_cut
    commit_waits "${PUBLIC}/later.txt"
    # where what the session has read cannot be read, it counts as having read
    printf '{' > "$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import after_queue, guard_places, session_state
print(session_state._file(guard_places.marks_folder(), "s1"))' "${GUARD_ROOT}/agent-hooks/claude-code")"
    commit_waits "${PUBLIC}/later.txt"
}

@test "cut-looks: a commit waits for a file below a folder the walk of a later call left" {
    printf 'plain\n' > "${ORG}/team/x.txt"
    later_cut
    commit_waits "${H}/walked/not-reached.txt"
}

@test "cut-looks: a sheet put back to go on stands behind those that waited, and begins no other check for them" {
    run python3 - "${GUARD_ROOT}/agent-hooks/claude-code" <<'PY'
import sys
import time

sys.path.insert(0, sys.argv[1])
import after_queue
import after_worker
import hand_after


def sheet(session: str) -> dict:
    variables = after_queue.environment()
    return {"session": session, "event": {}, "env": variables, "key": after_queue.key(variables), "marks": [],
            "hand": None, "handed": None}


first = after_queue.put(sheet("s1"))
time.sleep(0.01)
after_queue.put(sheet("s2"))
assert [one["session"] for _, one in after_worker._in_line()] == ["s1", "s2"]
held = after_queue.claim(first)
after_queue.put_again(first, {**sheet("s1"), "again": time.time_ns()})
assert [one["session"] for _, one in after_worker._in_line()] == ["s2", "s1"]

hand_after.YIELD_S = 0.0
look = hand_after._Look({}, "s1")
assert look._enough(True)(1) and look.yielded          # s2 waits
assert not hand_after._Look({}, "s1")._enough(False)(1)  # a first look keeps its whole time
print("held")
PY
    [ "${status}" -eq 0 ] && [ "${output}" = held ] || { echo "${output}"; false; }
}

@test "cut-looks: a commit and a send wait while a record of what a sheet goes on with does not read, and one written over is put in place whole" {
    printf 'note\n' > "${OUT}/left.txt"
    printf 'note\n' > "${OUT}/other.txt"
    read_in "${ACME}/received/notes.md"
    hold s1
    carried "${OUT}/left.txt"
    run python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "${OUT}" <<'PY'
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import after_queue
import after_settle
import area_marks
import hand_after
import walk_rests

left, other = (Path(sys.argv[2]).resolve() / name for name in ("left.txt", "other.txt"))


def waits() -> tuple[bool, bool]:
    sheets = after_queue.waiting_sheets()
    return (bool(after_settle._may_list(sheets, [other], session="s1")),
            # the send of another conversation: one of the sheet's own waits for all its sheets
            bool(after_settle._matter(sheets, "s2", lambda: [other], sends=True, marks=set())[0]))


assert waits() == (False, False), ("whole", waits())
record = area_marks._unlooked_file("s1", hand_after.CARRIED)
whole = record.read_text()
for name, text in (("half written", whole[:len(whole) // 2]), ("emptied", "")):
    record.write_text(text)
    assert waits() == (True, True), (name, waits())
record.write_text(whole)
walks = walk_rests._record("s1")
walks.parent.mkdir(parents=True, exist_ok=True)
walks.write_text("[")
assert waits() == (True, True), ("walks cut short", waits())
walks.unlink()

# what was opened before a record is written over still reads whole: the new one is put in its place
with record.open() as before:
    area_marks.keep_unlooked("s1", hand_after.CARRIED, [(other, 1)])
    assert before.read() == whole
rest = walk_rests.Rest("/one", True, False, [(0.0, 1.0)], [], [])
walk_rests.save("s1", [rest])
with walks.open() as before:
    first = before.read()
    before.seek(0)
    walk_rests.save("s1", [rest._replace(folder="/another")])
    assert before.read() == first
print("held")
PY
    [ "${status}" -eq 0 ] && [ "${output}" = held ] || { echo "${output}"; false; }
}

@test "cut-looks: what another sheet puts off while the one that goes on is looked at is still looked at" {
    printf 'note\n' > "${OUT}/first.txt"
    printf 'note\n' > "${OUT}/late.txt"
    hold s1
    carried "${OUT}/first.txt"
    run python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "${OUT}/late.txt" <<'PY'
import os
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import after_queue
import after_settle
import after_worker
import area_marks
import hand_after

late = Path(sys.argv[2]).resolve()
(name, _), = after_queue.waiting_sheets()
held = after_queue.claim(name)
sheet = after_queue.read(after_queue.TAKEN / name)
plain = hand_after._Judge.findings


def findings(judge, files, *rest, **more):   # a second sheet of the session is cut as this one is looked at
    hand_after._Judge.findings = plain
    kept = area_marks.unlooked("s1", hand_after.CARRIED)
    area_marks.keep_unlooked("s1", hand_after.CARRIED,
                             [*((path, ns or 0) for path, ns in kept.items()), (late, late.stat().st_ctime_ns)])
    other = dict(sheet, hand=dict(sheet["hand"], goes_on=False))
    second = after_queue.put(other)
    taken = after_queue.claim(second)
    after_worker.put_back(second, other, after_worker.CUT)
    os.close(taken)
    assert not after_queue.is_waiting(second)   # it left what it put off to the one that goes on
    return plain(judge, files, *rest, **more)


def no_child():
    raise OSError("the look is made here, where findings is the one above")


hand_after._Judge.findings, os.fork = findings, no_child
assert after_worker.finish(name, sheet, wide=False) == after_worker.DONE
os.close(held)
assert late in area_marks.unlooked("s1", hand_after.CARRIED)
sheets = after_queue.waiting_sheets()
assert [one for one, _ in sheets] == [name], sheets
assert after_settle._may_list(sheets, [late], session="s1")

# looked at once more, it has all there was and is removed
held = after_queue.claim(name)
assert after_worker.finish(name, after_queue.read(after_queue.TAKEN / name), wide=False) == after_worker.DONE
assert late not in area_marks.unlooked("s1", hand_after.CARRIED)
assert not after_queue.waiting_sheets()
print("held")
PY
    [ "${status}" -eq 0 ] && [ "${output}" = held ] || { echo "${output}"; false; }
}

# A look made in front of a call has a few seconds, not the time of a worker's: on a busy machine it may finish no file.
@test "cut-looks: a look cut in front of a call does not count toward giving a sheet up, and a worker's does" {
    printf 'note\n' > "${OUT}/first.txt"
    hold s1
    carried "${OUT}/first.txt"
    run python3 - "${GUARD_ROOT}/agent-hooks/claude-code" <<'PY'
import os
import sys
import time

sys.path.insert(0, sys.argv[1])
import after_queue
import after_settle
import after_worker

after_queue.ensure_worker = lambda variables: None      # no worker takes the sheet meanwhile
told = []
after_worker.tell = lambda sheet, what: told.append(what)
(name, _), = after_queue.waiting_sheets()
for ended in (after_worker.STALLED, after_worker.CUT):
    after_worker.look_apart = lambda sheet, ended=ended, **limits: ended
    for _ in range(after_queue.TRIES + 1):
        now = time.monotonic()
        assert not after_settle._finish(dict(after_queue.waiting_sheets()), now, now + 5)
        assert after_queue.is_waiting(name) and not told, (ended, told)

after_worker.look_apart = lambda sheet, **limits: after_worker.STALLED
for left in range(after_queue.TRIES, 0, -1):
    assert after_queue.is_waiting(name) and not told, (left, told)
    held = after_queue.claim(name)
    after_worker.finish(name, after_queue.read(after_queue.TAKEN / name), wide=True)
    os.close(held)
assert not after_queue.is_waiting(name) and len(told) == 1, told
print("held")
PY
    [ "${status}" -eq 0 ] && [ "${output}" = held ] || { echo "${output}"; false; }
}

@test "cut-looks: files put off past what is kept are told as not all looked at, once" {
    export GUARD_UNLOOKED_KEPT=1 GUARD_TEST_LOOK_GROUPS=1
    three_groups
    passed
    looked
    next_call toolu_next
    reported
    [[ "${output}" == *"were not all looked at"*"more files were put off than the 1 kept"* ]] \
        || { echo "${output}"; false; }
    next_call toolu_last
    [[ "${output}" != *"more files were put off"* ]] || { echo "${output}"; false; }
}

# A commit or a send makes the looks it waits for without the lock of their session, so two looks of one session may
# run at once.
@test "cut-looks: two looks of a session at once: neither writes over what the other put off or left of a walk" {
    printf 'note\n' > "${OUT}/first.txt"
    printf 'note\n' > "${OUT}/late.txt"
    mkdir -p "${H}/walked"
    hold s1
    carried "${OUT}/first.txt"
    # the other look, as a process of its own: it says it is there, keeps a walk it left in the folder named (if
    # any), and puts off the files, as written since this one took them
    cat > "${BATS_TEST_TMPDIR}/other.py" <<'PY'
import sys
from pathlib import Path
from types import SimpleNamespace

hooks, marker, folder, *names = sys.argv[1:]
sys.path.insert(0, hooks)
import after_found
import hand_after
import walk_rests

look = hand_after._Look({}, "s1")
files = [Path(name).resolve() for name in names]
look.found = {path: SimpleNamespace(changed_ns=path.stat().st_ctime_ns + 1) for path in files}
Path(marker).touch()
if folder != "-":
    look.rests = [walk_rests.Rest(folder, True, False, [(0.0, 1.0)], [(folder + "/not-reached", None)], [])]
    look._keep_rests()
look._keep_later(set(files))
after_found.commit()
PY
    run python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "${BATS_TEST_TMPDIR}" "${OUT}/first.txt" "${OUT}/late.txt" \
        "${H}/walked" <<'PY'
import contextlib
import os
import subprocess
import sys
import time
from pathlib import Path

hooks, tmp = sys.argv[1], Path(sys.argv[2])
sys.path.insert(0, hooks)
import after_queue
import after_worker
import area_marks
import hand_after
import walk_rests

first, late = (Path(name).resolve() for name in sys.argv[3:5])
walked, left_since = sys.argv[5], sys.argv[5] + "-since"
# a walk an earlier look left, which this one takes and finishes
walk_rests.save("s1", [walk_rests.Rest(walked, True, False, [(0.0, 1.0)], [(str(first), None)], [])])
(name, _), = after_queue.waiting_sheets()
held = after_queue.claim(name)
sheet = after_queue.read(after_queue.TAKEN / name)
plain_findings, plain_keep = hand_after._Judge.findings, area_marks.keep_unlooked
others = []


def other(marker: str, folder: str, file: Path) -> subprocess.Popen:
    run = subprocess.Popen([sys.executable, str(tmp / "other.py"), hooks, str(tmp / marker), folder, str(file)])
    while not (tmp / marker).exists():
        assert run.poll() is None, "the other look ended before it began"
        time.sleep(0.02)
    return run


def findings(judge, files, *rest, **more):     # while this look is under way
    hand_after._Judge.findings = plain_findings
    assert other("under-way", left_since, first).wait() == 0
    return plain_findings(judge, files, *rest, **more)


def keep_unlooked(*words):     # between the read of the list this look writes and the write
    area_marks.keep_unlooked = plain_keep
    others.append(other("writing", "-", late))
    with contextlib.suppress(subprocess.TimeoutExpired):
        others[0].wait(2)
    plain_keep(*words)


def no_child():
    raise OSError("the look is made here, where the two above are")


hand_after._Judge.findings, area_marks.keep_unlooked, os.fork = findings, keep_unlooked, no_child
assert after_worker.finish(name, sheet, wide=False) == after_worker.DONE
assert others[0].wait() == 0
walks = [rest.folder for rest in walk_rests.load("s1")]
kept = area_marks.unlooked("s1", hand_after.CARRIED)
lost = [what for what, there in (("the walk the other left", walks == [left_since]),
                                ("the file put off as this one wrote", late in kept),
                                ("the file put off again as this one looked", first in kept)) if not there]
assert not lost, (lost, walks, sorted(map(str, kept)))
print("held")
PY
    [ "${status}" -eq 0 ] && [ "${output}" = held ] || { echo "${output}"; false; }
}

# last_carried <whole|half> — a real call leaves three files, its looks are cut until the one with the word is the
# last carried, and that last look is made here, with the list whole or cut in half. It prints whether a send of the
# file waits as the finding is being kept.
last_carried() {
    export GUARD_TEST_LOOK_GROUPS=1
    hold s1
    three_groups
    run python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "${ORG}/team/long-0.txt" "$1" <<'PY'
import os
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import after_found
import after_queue
import after_settle
import after_worker
import area_marks
import hand_after

path, how = Path(sys.argv[2]).resolve(), sys.argv[3]


def one() -> str:
    (name, _), = after_queue.waiting_sheets()
    held = after_queue.claim(name)
    ended = after_worker.finish(name, after_queue.read(after_queue.TAKEN / name), wide=False)
    os.close(held)
    return ended


def carried() -> list[str]:
    return [each.name for each in area_marks.unlooked("s1", hand_after.CARRIED)]


for _ in range(9):
    one()
    if carried() == [path.name]:
        break
assert carried() == [path.name], carried()
if how == "half":
    record = area_marks._unlooked_file("s1", hand_after.CARRIED)
    record.write_text(record.read_text()[:20])
kept = after_found.keep


def keep(session, refused, notes, variables):
    waits = bool(after_settle._may_list(after_queue.waiting_sheets(), [path], session="s1"))
    print("waits" if waits else "does not wait")
    kept(session, refused, notes, variables)


def no_child():
    raise OSError("the look is made here, where keep is the one above")


after_found.keep, os.fork = keep, no_child
assert one() == after_worker.DONE
assert not after_queue.waiting_sheets()
assert area_marks.unlooked_known("s1", hand_after.CARRIED) == {}
PY
    release
}

@test "cut-looks: a send of the last carried file waits until what was found in it is kept, and it is told once" {
    last_carried whole
    [ "${status}" -eq 0 ] && [ "${output}" = waits ] || { echo "${output}"; false; }
    next_call toolu_next
    reported
    [ "$(grep -o "long-0.txt" <<< "${output}" | wc -l | tr -d ' ')" -eq 1 ] || { echo "${output}"; false; }
    next_call toolu_last
    [[ "${output}" != *"long-0.txt"* ]] || { echo "${output}"; false; }
}

@test "cut-looks: a list of put-off files that does not read is told as not all looked at before it goes, once" {
    last_carried half
    [ "${status}" -eq 0 ] && [ "${output}" = waits ] || { echo "${output}"; false; }
    next_call toolu_next
    reported
    [[ "${output}" == *"were not all looked at"*"the list of the files they put off does not read"* ]] \
        || { echo "${output}"; false; }
    next_call toolu_last
    [[ "${output}" != *"does not read"* ]] || { echo "${output}"; false; }
}

@test "cut-looks: a record of what walks left that does not read is told as not all looked at before it goes, once" {
    python3 - "${GUARD_ROOT}/agent-hooks/claude-code" <<'PY'
import sys

sys.path.insert(0, sys.argv[1])
import walk_rests

record = walk_rests._record("s1")
record.parent.mkdir(parents=True, exist_ok=True)
record.write_text('["s1", [')
PY
    began
    after toolu_one
    passed
    looked
    next_call toolu_two
    reported
    [[ "${output}" == *"were not all looked at"*"what their walks had not reached does not read"* ]] \
        || { echo "${output}"; false; }
    looked
    next_call toolu_three
    [[ "${output}" != *"does not read"* ]] || { echo "${output}"; false; }
}
