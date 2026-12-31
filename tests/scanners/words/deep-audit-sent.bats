#!/usr/bin/env bats
# scanners/words/anon-audit-deep.sh, with scanners/destinations/dest-known.py — what a push range sends (lines,
# commit texts, authors) is asked for by one start of the range tool, and each part that cannot be answered counts
# against its own source.

load ../../_internal/helpers

setup() {
    setup_words
    GUARD="${BATS_TEST_TMPDIR}/guard"
    mkdir -p "${GUARD}"
    cp -R "${GUARD_ROOT}/_common" "${GUARD_ROOT}/scanners" "${GUARD}/"
    export ASKS="${BATS_TEST_TMPDIR}/asks"
    python3 - "${GUARD}/scanners/destinations/dest-known.py" <<'PY'
import sys

said = open(sys.argv[1]).read()
mark = "def main(argv: list[str]) -> int:\n"
noted = '    open(os.environ["ASKS"], "a").write(" ".join(argv[:1]) + "\\n")\n'
assert mark in said
open(sys.argv[1], "w").write(said.replace(mark, mark + noted))
PY
    mk_repo other
}

# audit — the deep audit of the commit on top of the seed.
audit() { run bash "${GUARD}/scanners/words/anon-audit-deep.sh" --range "HEAD~1..HEAD"; }
# commit <line of the file> <message>
commit() { printf '%s\n' "$1" > a.txt && git add a.txt && commit_bypassing_hooks "$2"; }

@test "deep-audit: one start of the range tool gives the lines, the commit texts and the authors" {
    commit "nothing here" "add a file"
    audit
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
    [ "$(grep -c . "${ASKS}")" -eq 1 ] || { cat "${ASKS}"; return 1; }
}

@test "deep-audit: a word in an added line, in a commit text and in an author is each told by its source" {
    git config user.name "${SENTINEL} Fixture"
    commit "signed ${SENTINEL}" "add ${SENTINEL}"
    audit
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"git history blob: 1 hit(s)"* ]]
    [[ "${output}" == *"commit messages: 1 hit(s)"* ]]
    [[ "${output}" == *"author/committer: 1 hit(s)"* ]]
}

@test "deep-audit: a part the range tool cannot answer fails its own source, and the others are judged" {
    python3 - "${GUARD}/scanners/destinations/dest-known.py" <<'PY'
import sys

said = open(sys.argv[1]).read()
mark = "def messages(folder: Path | None, revs: list[str]) -> None:\n"
assert mark in said
open(sys.argv[1], "w").write(said.replace(mark, mark + '    raise RuntimeError("no texts")\n'))
PY
    commit "nothing here" "add a file"
    audit
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"dest-known.py messages failed: nothing was judged"* ]]
    [[ "${output}" == *"git history blob: clean"* ]]
    [[ "${output}" == *"author/committer: clean"* ]]
}
