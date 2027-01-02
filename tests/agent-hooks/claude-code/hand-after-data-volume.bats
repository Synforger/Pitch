#!/usr/bin/env bats
# bats file_tags=hook
# The walks of the check after a call, through macOS's data volume: a folder that stands at the root too is walked once,
# and what is found in it is spelled from the root, as every folder it is compared with is.

load ../../_internal/helpers

# walk_volume — run the Python on stdin where `walked(folder)` gives the files a walk of the look comes to, below a
# made-up data volume `volume` that stands for /System/Volumes/Data. The folder `box` stands at its own path and on the
# volume, as a firmlink makes a folder do; no link can stand for one, so `samefile` answers for it. `linked` is on the
# volume and at the root by a link, as `/home` is: a walk does not follow the link.
walk_volume() {
    local top
    top="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/top"
    mkdir -p "${top}/box/sub" "${top}/volume${top}/box/sub" "${top}/volume${top}/only" "${top}/home"
    mkdir -p "${top}/volume${top}/linked"
    touch "${top}/box/sub/both.txt" "${top}/volume${top}/box/sub/both.txt" "${top}/volume${top}/only/alone.txt" \
        "${top}/volume${top}/linked/behind.txt"
    ln -sfn "${top}/volume${top}/linked" "${top}/linked"
    {
        cat <<'PY'
import math
import os
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import hand_after
import path_forms

top = sys.argv[2]
volume, box = f"{top}/volume", f"{top}/box"
path_forms.DATA_VOLUME = volume
os.path.samefile = lambda there, at_root: there == volume + at_root \
    and (at_root + "/").startswith((box + "/", f"{top}/linked/"))


def walked(folder, **given):
    found = hand_after._files_below(Path(folder), deep=True, deadline=math.inf, **given)
    return sorted(str(path).replace(top, "T") for path, _ in found)


PY
        cat
    } > "${BATS_TEST_TMPDIR}/walk.py"
    HOME="${top}/home" AREA_GUARD_STATE="${top}/home/state" \
        python3 "${BATS_TEST_TMPDIR}/walk.py" "${GUARD_ROOT}/agent-hooks/claude-code" "${top}"
}

@test "hand-after: a walk through the data volume comes to each file once, spelled from the root" {
    run walk_volume <<'PY'
rooted = ["T/box/sub/both.txt", "T/linked/behind.txt", "T/volumeT/only/alone.txt"]
# from above both spellings: the folder is walked by its root spelling alone, what only the volume holds as before
assert walked(top) == rooted, walked(top)
# from the volume, which does not hold the root spelling: the same files are still walked, spelled from the root
assert walked(volume) == rooted, walked(volume)
# what an earlier walk left under the volume's spelling is gone on with under the root's
left = walked(top, resumed=[[volume + box, None], [box, None]])
assert left == ["T/box/sub/both.txt"], left
# and what a cut walk leaves is spelled so too
try:
    list(hand_after._files_below(Path(volume + top), deep=True, deadline=-math.inf))
except hand_after._CutOff as cut:
    files, folders = cut.left()
    kept = [path for path, _ in [*files, *folders]]
    assert box in kept and volume + box not in kept, kept
else:
    raise AssertionError("the walk was not cut off")
PY
    [ "${status}" -eq 0 ] || { echo "${output}"; false; }
}
