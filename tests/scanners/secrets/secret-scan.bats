#!/usr/bin/env bats
# scanners/secrets/secret-scan.py — keys in files and standard input, what secret-allow.txt lets
# through, and that nothing the scanned folder holds turns a rule off.

load ../../_internal/helpers
load ../../_internal/secret-keys

SCAN="${GUARD_ROOT}/scanners/secrets/secret-scan.py"

setup() {
    setup_words
    mk_key
    mkdir -p "${GUARD_CONFIG_DIR}" "${BATS_TEST_TMPDIR}/work"
    cd "${BATS_TEST_TMPDIR}/work" || return 1
    printf 'first line\ntoken = "%s"\n' "${FAKE_KEY}" > keys.txt
}

allow() { printf '%s\n' "$@" > "${GUARD_CONFIG_DIR}/secret-allow.txt"; }

@test "secret-scan: a key is told by name, line and kind, never by its value" {
    run python3 "${SCAN}" --name shown.txt keys.txt
    [ "$status" -eq 1 ]
    [[ "${output}" == shown.txt:2:\ * ]]
    [[ "${output}" != *"${FAKE_KEY:4}"* ]]
    run python3 "${SCAN}" <<< "${FAKE_KEY}"
    [ "$status" -eq 1 ]
    [[ "${output}" == stdin:1:\ * ]]
}

@test "secret-scan: each of several files is told under its own name and line" {
    printf 'nothing\n' > clean.txt
    printf '\n\n\n%s\n' "${FAKE_KEY}" > third.txt
    run python3 "${SCAN}" clean.txt keys.txt third.txt
    [ "$status" -eq 1 ]
    [ "${#lines[@]}" -eq 2 ]
    [[ "${lines[0]}" == keys.txt:2:\ * ]]
    [[ "${lines[1]}" == third.txt:4:\ * ]]
}

@test "secret-scan: hashes, a UUID and a picture in base64 pass" {
    python3 - > long.txt <<'PY'
import base64, hashlib, random, uuid
made = random.Random(7)
print(hashlib.sha256(b"a").hexdigest())
print("commit " + hashlib.sha1(b"b").hexdigest())
print(uuid.UUID(int=made.getrandbits(128)))
print("data:image/png;base64," + base64.b64encode(bytes(made.getrandbits(8) for _ in range(3000))).decode())
print('"integrity": "sha512-' + base64.b64encode(hashlib.sha512(b"c").digest()).decode() + '"')
PY
    run python3 "${SCAN}" long.txt
    [ "$status" -eq 0 ]
    [ -z "${output}" ]
}

@test "secret-scan: a config, an ignore file, a comment and the environment of the folder turn nothing off" {
    printf '[extend]\nuseDefault = true\n[allowlist]\nregexes = [".*"]\npaths = [".*"]\n' > .gitleaks.toml
    printf 'token = "%s" # gitleaks:allow\n' "${FAKE_KEY}" > keys.txt
    printf 'keys.txt:github-pat:1\n:github-pat:1\n' > .gitleaksignore
    GITLEAKS_CONFIG="${PWD}/.gitleaks.toml" run python3 "${SCAN}" keys.txt
    [ "$status" -eq 1 ]
}

@test "secret-scan: input whose first bytes are an archive's is read all the same" {
    printf 'PK\003\004\n%s\n' "${FAKE_KEY}" > looks.zip
    run python3 "${SCAN}" looks.zip
    [ "$status" -eq 1 ]
}

@test "secret-scan: with no gitleaks nothing is passed: exit 2 and how to install it" {
    PATH="$(without_gitleaks)" run python3 "${SCAN}" keys.txt
    [ "$status" -eq 2 ]
    [[ "${output}" == *"brew install gitleaks"* ]]
}

@test "secret-allow: a print passes that line alone, a file pattern passes the file" {
    run python3 "${SCAN}" --fingerprints keys.txt
    print="${output##*\[}"
    allow "${print%\]} # the fake key of a test"
    run python3 "${SCAN}" keys.txt
    [ "$status" -eq 0 ]
    printf 'other = "%s"\n' "${FAKE_KEY}" > other.txt
    run python3 "${SCAN}" other.txt
    [ "$status" -eq 1 ]
    allow '*/work/other.* # a fixture'
    run python3 "${SCAN}" other.txt
    [ "$status" -eq 0 ]
    run python3 "${SCAN}" keys.txt
    [ "$status" -eq 1 ]
}

@test "secret-allow: a line without a reason lets nothing through and is said" {
    allow '*/keys.txt' '*/keys.txt #   '
    run python3 "${SCAN}" keys.txt
    [ "$status" -eq 1 ]
    [[ "${output}" == *"secret-allow.txt:1:"* ]]
    [[ "${output}" == *"secret-allow.txt:2:"* ]]
}
