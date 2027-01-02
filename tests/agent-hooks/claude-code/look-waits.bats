#!/usr/bin/env bats
# agent-hooks/claude-code/after_settle.py — what the sheets of the looks still to be made ask of a call before it runs,
# and what is read of the call for that: where the sheets alone show that it waits for none and no finding is left,
# neither what it takes out nor where it stands is read. The sheets are written by hand and no worker takes them, so a
# call that waits for one is refused as its bound, which is none here, is reached.

load ../../_internal/helpers

# What each case runs on: `sheet` puts a sheet, and `call` asks before() about a call of s1, which has read the
# company's area: (why it is not to run, what was read of it).
IFS= read -r -d '' SHEETS <<'PY' || true
import shutil
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import after_found
import after_queue
import after_settle

at = Path(sys.argv[2]).resolve()
after_queue.ensure_worker = lambda *_: True


def sheet(session, marks, *, goes_on=False):
    after_queue.put({"session": session, "marks": [], "env": {}, "hand": {
        "marks": marks, "places": [[str(at), True, False]], "running_on": [], "broad": [], "since": 0.0,
        "goes_on": goes_on}})


def call(*, sends, carried=None):
    asked = []

    def told(name, answer):
        return lambda: asked.append(name) or answer

    why, _ = after_settle.before("s1", reading=False, takes_out=told("takes_out", sends),
                                 places=told("places", [at]), carried=told("carried", carried), marks={"company"},
                                 clear=lambda *_: False)
    return why, asked


def anew():
    shutil.rmtree(after_queue.FOLDER, ignore_errors=True)
PY

setup() {
    export HOME="${BATS_TEST_TMPDIR}"
    export AREA_GUARD_STATE="${BATS_TEST_TMPDIR}/state"
    export GUARD_LOOK_WAIT_S=0 GUARD_LOOK_BEFORE_S=0
    unset PWA_SID GUARD_WORK_FOLDER
    mkdir -p "${AREA_GUARD_STATE}" "${BATS_TEST_TMPDIR}/at"
}

with_sheets() {
    run python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "${BATS_TEST_TMPDIR}/at" <<< "${SHEETS}
$1
print('held')"
    [ "${status}" -eq 0 ] && [ "${output}" = held ] || { echo "${output}"; return 1; }
}

@test "look-waits: a call is read for no look that holds nothing for it, and where it stands only for another's look" {
    with_sheets '
sheet("s2", ["company"]); sheet("s3", []); sheet("s4", ["company"], goes_on=True)
for sends in (True, False):
    found = call(sends=sends)
    assert found == (None, ["carried"]), found
anew(); sheet("s1", [])
found = call(sends=False)
assert found == (None, ["takes_out"]), found
'
}

@test "look-waits: a call waits for a look of its own, of an area it has not read, or of a file it carries" {
    printf '{"areas": ["other"]}' > "${AREA_GUARD_STATE}/s5.json"
    printf 'note\n' > "${BATS_TEST_TMPDIR}/at/left.txt"
    with_sheets '
def held(why, asked):
    assert why == after_settle.UNFINISHED, (why, asked)

sheet("s1", []); held(*call(sends=True))
anew(); sheet("s2", ["other"]); held(*call(sends=True))
# a look that goes on is made with what its session has read by now
anew(); sheet("s5", ["company"], goes_on=True); held(*call(sends=True))
anew(); sheet("s2", ["company"]); held(*call(sends=True, carried=[at / "left.txt"]))
# a look put while the call waits for its own
anew(); sheet("s1", [])
finish = after_settle._finish


def then_another(*_):
    after_settle._finish = finish
    anew(); sheet("s2", ["other"])
    return True


after_settle._finish = then_another
held(*call(sends=True))
# a finding left is told, though no look is waited for
anew(); sheet("s2", ["company"]); after_found.keep("s1", ["a word was left"], [], {})
why, asked = call(sends=True)
assert why.startswith(after_settle.STOPPED) and "a word was left" in why, (why, asked)
'
}
