#!/usr/bin/env bats
# _common/on_path.py — which file a program's name runs, held side by side with shutil.which.

load ../_internal/helpers

@test "on path: the file shutil.which gives, for every shape of PATH and of what lies in its folders" {
    python3 - "${GUARD_ROOT}/_common" "${BATS_TEST_TMPDIR}" <<'PY'
import os
import shutil
import sys

sys.path.insert(0, sys.argv[1])
import on_path

root = sys.argv[2]
os.chdir(root)


def put(path, mode=0o755):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w") as made:
        made.write("#!/bin/sh\n")
    os.chmod(path, mode)


put("first/plain", 0o644)       # may not be run
put("second/plain")
os.makedirs("first/folder")     # a folder of the name
put("second/folder")
put("here")
put("rel/bin/near")
put("first/both")
put("second/both")
put("second/linked")
put("second/gone")
os.symlink(f"{root}/second/linked", "first/linked")
os.symlink("/nowhere", "first/gone")
names = ["plain", "folder", "here", "near", "both", "linked", "gone", "none", "", "./here", "first/", "rel/bin/near",
         "rel//bin/near", f"{root}/second/plain", f"{root}/first/plain"]
paths = [f"{root}/first:{root}/second", f":{root}/first", f"{root}/first::{root}/second", "rel/bin", "second:first",
         "", ":", f"{root}/none", None]
different, found = [], 0
for path in paths:
    if path is None:
        os.environ.pop("PATH", None)
    else:
        os.environ["PATH"] = path
    for name in names:
        ours, theirs = on_path.which(name), shutil.which(name)
        found += theirs is not None
        if ours != theirs:
            different.append((path, name, ours, theirs))
assert not different, different
assert found > 40, found
PY
}
