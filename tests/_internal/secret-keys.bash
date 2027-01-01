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

# mk_dependency_shapes — what published packages hold that reads as a key: a pin of a public key in a comment, in
# PIN_LINE; an assignment between two names for the keys of a syntax tree, in NAMES_LINE; a signed token an example
# is made of, in TOKEN_LINE; and a random value asked of an address as `key`, in QUERY_LINE. Put together as the
# test runs: written out, they are read as keys.
mk_dependency_shapes() {
    local digest random made
    made="$(python3 -c 'import base64, json, random, string
made = random.Random(7)
part = lambda value: base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")
letters = string.ascii_letters + string.digits
print(base64.b64encode(made.randbytes(32)).decode(), "".join(made.sample(letters, 40)),
      ".".join([part({"alg": "HS256", "typ": "JWT"}), part({"sub": "1234567890", "name": "x"}),
                "".join(made.sample(letters, 43))]))')"
    read -r digest random made <<< "${made}"
    PIN_LINE=" *   Public key ping-sha256: ${digest}"
    NAMES_LINE="$(printf 'exports.get%s = eslint_visitor_%s_1.get%s;' Keys keys Keys)"
    TOKEN_LINE="const token = \"${made}\";"
    QUERY_LINE="const input = \"https://example.com?key""=${random}\";"
}
