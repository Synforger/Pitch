#!/usr/bin/env bats
# scanners/destinations/name_scan.py — the strings of a program, and the names and identifiers in them.

load ../../_internal/helpers

# kinds <python expression of the bytes> — what a scan for the names `acme` and a Japanese one, and the
# shape AC-nnnn, finds in them.
kinds() {
    python3 - "${GUARD_ROOT}/scanners/destinations" "$1" <<'PY'
import re, sys
sys.path.insert(0, sys.argv[1])
from name_scan import NameScan
names = [(word, re.compile(rf"(?<![A-Za-z0-9]){word}(?![A-Za-z0-9])" if word.isascii() else word, re.I))
         for word in ("acme", "見本商事")]
scan = NameScan(names, [re.compile(r"AC-[0-9]{4}", re.I)], ["acme anvil"])
data = eval(sys.argv[2])
print(",".join(sorted(scan.kinds(data))))
PY
}

@test "name scan: a name and an identifier are found in the strings of bytes, however a program writes them" {
    [ "$(kinds 'b"\x00\x01made for Acme\x00"')" = "a name" ]
    [ "$(kinds 'b"\x00part ac-1234\x00"')" = "an identifier" ]
    [ "$(kinds '"made for acme".encode("utf-16-le")')" = "a name" ]
    [ "$(kinds 'b"\x00" + "見本商事".encode("utf-8") + b"\x00"')" = "a name" ]
    [ "$(kinds 'b"\x07\x00" + "見本商事".encode("utf-16-le")')" = "a name" ]
    [ "$(kinds 'b"\x07\x00" + "見本商事".encode("cp932")')" = "a name" ]
}

@test "name scan: a name inside another word, a phrase that is fine and bytes that say nothing are not found" {
    [ -z "$(kinds 'b"\x00acmeology\x00"')" ]
    [ -z "$(kinds 'b"\x00an acme anvil\x00"')" ]
    [ -z "$(kinds 'bytes(range(256)) * 4')" ]
}
