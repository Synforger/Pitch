# shellcheck shell=bash
# The made-up keys of the secret-key tests, shared with every test file that needs one. A key is put
# together as the test runs, so no file of the repository holds anything shaped like one.

# mk_key — a made-up GitHub token of random characters, in FAKE_KEY.
mk_key() {
    FAKE_KEY="gh""p_$(python3 -c 'import random, string; print("".join(random.sample(string.ascii_letters + string.digits, 36)))')"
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
