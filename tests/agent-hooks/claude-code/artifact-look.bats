#!/usr/bin/env bats
# agent-hooks/claude-code/{after_worker,hand_after}.py — what is put in a temporary folder at the size of what a screen
# test uploads is looked through to the end by a worker, however many looks that takes, and a key in it is told.

load ../../_internal/helpers
load ../../_internal/secret-keys
load _internal/verdicts
load _internal/hand-after
load _internal/look-behind

# The first test makes 70 MB and waits for real looks of it. Measured with the machine's load at 43 to 86, one run of
# the making and one look took 29 to 68 s; a look that is cut goes on in another, so the limit is some three times the
# slowest.
BATS_TEST_TIMEOUT=240

setup() {
    hand_setup
    export GUARD_LOOK_IDLE_S=1
}

# artifacts_as_uploaded <folder> <key> — what a nightly run of a screen test uploads, made up in the shape of one: 46
# zips of traces, 79 pictures, 42 films, 38 notes and the page that shows them, 209 files of 70 MB in all. <key> stands
# in one of the notes, notes.md.
artifacts_as_uploaded() {
    python3 - "$1" "$2" <<'PY'
import json
import random
import sys
import zipfile
from pathlib import Path

folder, key = Path(sys.argv[1]), sys.argv[2]
made = random.Random(1)
names = ("click", "page", "frame", "locator", "snapshot", "network", "response", "resource", "timeout", "value")
lines = "\n".join(json.dumps({"type": made.choice(names), "id": made.randrange(10 ** 9), "at": made.random(),
                              "name": " ".join(made.choices(names, k=6))}) for _ in range(12_000)).encode()


def words(size: int) -> bytes:
    """Text that packs, as a trace does: a stretch of the lines made once, from a place of its own."""
    at = made.randrange(len(lines) - size)
    return lines[at:at + size]


data = folder / "data"
data.mkdir(parents=True)
for number in range(46):
    with zipfile.ZipFile(data / f"{made.randbytes(20).hex()}.zip", "w", zipfile.ZIP_DEFLATED) as out:
        out.writestr("0-trace.trace", words(60_000))
        out.writestr("0-trace.network", words(45_000))
        for part in range(3):
            out.writestr(f"resources/{part:040x}", made.randbytes(150_000))
        for part in range(10):
            out.writestr(f"resources/page@{part:020d}.jpeg", b"\xff\xd8\xff" + made.randbytes(22_000))
        for part in range(4):
            out.writestr(f"resources/{part:040x}.css", words(70_000))
        for part in range(25):
            out.writestr(f"resources/{part:040x}.json", words(2_500))
for count, ending, head, size in ((79, "png", b"\x89PNG\r\n\x1a\n", 300_000),
                                  (42, "webm", b"\x1a\x45\xdf\xa3", 180_000)):
    for number in range(count):
        (data / f"{made.randbytes(20).hex()}.{ending}").write_bytes(head + made.randbytes(size))
for number in range(37):
    (data / f"{made.randbytes(20).hex()}.md").write_bytes(words(15_000))
(data / "notes.md").write_bytes(words(15_000) + f'\ntoken = "{key}"\n'.encode())
for name, size in (("index.html", 800_000), ("app.js", 700_000), ("style.css", 80_000), ("sw.js", 150_000)):
    (folder / name).write_bytes(words(size))
files = [path for path in folder.rglob("*") if path.is_file()]
held = sum(path.stat().st_size for path in files)
assert len(files) == 209 and held > 68_000_000, (len(files), held)
PY
}

# long_notes <folder> <key> — 12 notes of 1.5 MB, each too large to share a group of checks with another; <key> stands
# in the last.
long_notes() {
    python3 - "$1" "$2" <<'PY'
import sys
from pathlib import Path

folder, key = Path(sys.argv[1]), sys.argv[2]
folder.mkdir(parents=True)
for number in range(12):
    text = f"a plain line of note {number} about a page and its frame\n" * 27_000
    (folder / f"note-{number:02d}.txt").write_text(text + (f'token = "{key}"\n' if number == 11 else ""))
PY
}

# slow_gitleaks <seconds> — from here on a run of the key scan takes that much longer, on any machine.
slow_gitleaks() {
    local real
    real="$(command -v gitleaks)"
    mkdir -p "${BATS_TEST_TMPDIR}/slow"
    printf '#!/bin/sh\nsleep %s\nexec "%s" "$@"\n' "$1" "${real}" > "${BATS_TEST_TMPDIR}/slow/gitleaks"
    chmod +x "${BATS_TEST_TMPDIR}/slow/gitleaks"
    export PATH="${BATS_TEST_TMPDIR}/slow:${PATH}"
}

# downloaded <maker> — a call puts what <maker> makes in a folder of its own, and a worker looks at it.
downloaded() {
    # the limits of the machine, not those the tests widen: with these unset a worker gives its look the ones it has
    unset GUARD_AREA_WALK_LIMIT_S GUARD_AREA_CHECK_LIMIT_S GUARD_HAND_BROAD_LIMIT_S GUARD_HAND_LIST_LIMIT_S
    mk_key
    began
    "$1" "${OUT}/artifacts" "${FAKE_KEY}"
    expects toolu_1 "[[\"${OUT}/artifacts\", true]]"
    GUARD_LOOK_IN_FRONT='' GUARD_FRONT_LIMIT_S=60 after toolu_1 Bash "${OUT}" "gh run download -D artifacts"
    passed
}

# all_looked <seconds> — no sheet of a look is left, into however many the call's look was cut, and nothing is left for
# a later one. `looked` waits 14 s alone.
all_looked() {
    local left until=$((SECONDS + $1))
    while [ -n "$(sheets)" ] && [ "${SECONDS}" -lt "${until}" ]; do sleep 0.5; done
    # a folder of records that was never made is nothing left
    left="$(sheets; find "${AREA_GUARD_STATE}/area-writes/unlooked" "${AREA_GUARD_STATE}/walk-rests" -type f 2> /dev/null \
        || true)"
    [ -z "${left}" ] && return 0
    echo "left: ${left}; log: $(cat "${AREA_GUARD_STATE}/behind/worker.log" 2> /dev/null)"
    # what the session was told says why
    next_call toolu_why
    echo "${output}"
    return 1
}

# told_clean_but <file> — the next call is told of the key in the file, and of nothing that was not looked through.
told_clean_but() {
    next_call toolu_2
    reported
    [[ "${output}" == *"[secret] $1"* && "${output}" != *"could not be checked"* \
        && "${output}" != *"were not all looked at"* ]] || { echo "${output}"; false; }
}

@test "artifact-look: what a screen test uploads, put in a temporary folder, is looked through to the end" {
    downloaded artifacts_as_uploaded
    all_looked 200
    told_clean_but "${OUT}/artifacts/data/notes.md"
}

@test "artifact-look: ... also where that takes more looks than two, each cut by its time" {
    slow_gitleaks 3
    export GUARD_LOOK_LIMIT_S=10
    downloaded long_notes
    all_looked 200
    told_clean_but "${OUT}/artifacts/note-11.txt"
}
