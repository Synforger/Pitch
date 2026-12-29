#!/usr/bin/env bats
# scanners/secrets/program_keys.py — which of the strings of a program the key scanner is shown.

load ../../_internal/helpers

# shown <python expression of the strings> — how many things of them the scanner is shown. In the
# expression `begin` and `end` are a private key's markers, `line` a line of its body; all put together
# as the test runs, so that this file holds nothing shaped like a key.
shown() {
    python3 - "${GUARD_ROOT}/scanners/secrets" "$1" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
import program_keys
begin = b"-----BEGIN " + b"RSA PRIVATE " + b"KEY-----"
end = b"-----END " + b"RSA PRIVATE " + b"KEY-----"
line = b"A1b2C3d4" * 8
print(len(program_keys.found(eval(sys.argv[2]))))
PY
}

@test "program keys: a marker with no body, an ordinary line and a key with no fixed beginning are not shown" {
    [ "$(shown 'begin + b"\n" + end')" = 0 ]
    [ "$(shown 'begin + b"\nsome words that follow it in a library\n"')" = 0 ]
    [ "$(shown 'begin + b"\n" + line + b"\nand no more\n"')" = 0 ]
    [ "$(shown 'b"pass" + b"word = correct-horse-battery-staple\nsk-short\neyJ\nSG.a.b\n"')" = 0 ]
}

@test "program keys: a private key is shown with its body, however it is written" {
    [ "$(shown 'b"\n".join([begin, line, line, end])')" = 1 ]
    [ "$(shown 'b"\n\n".join([begin, line, line, end])')" = 1 ]
    [ "$(shown 'b"\n".join([begin, b"Proc-Type: 4,ENCRYPTED", b"DEK-Info: AES-128-CBC,00", b"", line, line])')" = 1 ]
    [ "$(shown 'b"\\n".join([b"key = " + begin, line, line, end])')" = 1 ]
    [ "$(shown 'b"\n".join([begin, line, end])')" = 1 ]
}

@test "program keys: a line with a key of a fixed beginning is shown" {
    [ "$(shown 'b"token=gh" + b"p_" + b"a1" * 18')" = 1 ]
    [ "$(shown 'b"AK" + b"IA" + b"ABCDEFGH23456723\nxox" + b"b-1234567890-abc\nsk-" + b"ant-" + b"a1" * 12')" = 3 ]
}

@test "program keys: a settings file is told by its name" {
    python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); from program_keys import is_settings
assert all(is_settings(name) for name in (".env", ".env.local", "prod.env", "a.JSON", "app.plist", "k.pem"))
assert not any(is_settings(name) for name in ("app", "main.js", "environment", "a.png"))' "${GUARD_ROOT}/scanners/secrets"
}
