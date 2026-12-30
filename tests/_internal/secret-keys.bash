# shellcheck shell=bash
# The made-up keys of the secret-key tests, shared with every test file that needs one. A key is put
# together as the test runs, so no file of the repository holds anything shaped like one.

# mk_key — a made-up GitHub token of random characters, in FAKE_KEY.
mk_key() {
    FAKE_KEY="gh""p_$(python3 -c 'import random, string; print("".join(random.sample(string.ascii_letters + string.digits, 36)))')"
}

# mk_constant — C++ lines that set integer constants to what is named as a key, in CONSTANT_LINES: the published
# FNV-1a 64-bit offset basis with its suffix, a number with none behind a spaced `=`, one between braces, and the
# second of a list. Put together as the test runs: written out, the guard of today reads them as keys.
mk_constant() {
    local name=key digits="cbf2""9ce4""8422""2325"
    mk_hex 16
    CONSTANT_LINES="$(printf '%s\n' \
        "std::uint64_t ${name} = 0x${digits}ULL;" \
        "uint64_t ${name} = 0x${HEX};" \
        "std::uint64_t ${name}{0x${HEX}ULL};" \
        "    mix(${name}, 0x${HEX}ULL" \
        "    );")"
}

# mk_hex <count> — <count> hexadecimal digits, every one of the sixteen among the first sixteen, so that the
# scanner's measure of randomness is met, in HEX.
mk_hex() {
    HEX="$(python3 -c 'import random, sys; made = random.Random(5); print("".join(made.sample("0123456789abcdef" * 5, int(sys.argv[1]))) if int(sys.argv[1]) > 16 else "".join(made.sample("0123456789abcdef", int(sys.argv[1]))))' "$1")"
}

# stopped_for_key — the last `run` was refused for a key, and nothing it printed shows the value.
stopped_for_key() {
    [[ "${output}" == *"secret key"* ]] && [[ "${output}" != *"${FAKE_KEY}"* ]] && [[ "${output}" != *"${FAKE_KEY:4}"* ]]
}

# without_gitleaks — a PATH that holds every program of this one but gitleaks.
without_gitleaks() {
    python3 - "${BATS_TEST_TMPDIR}/no-gitleaks" <<'PY'
import os, sys
farm = sys.argv[1]
os.makedirs(farm, exist_ok=True)
for folder in os.environ["PATH"].split(os.pathsep):
    try:
        names = os.listdir(folder)
    except OSError:
        continue
    for name in names:
        if name != "gitleaks" and not os.path.lexists(os.path.join(farm, name)):
            os.symlink(os.path.join(folder, name), os.path.join(farm, name))
PY
    printf '%s' "${BATS_TEST_TMPDIR}/no-gitleaks"
}
