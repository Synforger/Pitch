# Shared fixtures for the guard-dispatcher test suite.
#
# Every test gets a throwaway git repo under $BATS_TEST_TMPDIR and a
# sentinel-only word list, so no real operator data is ever touched and
# the suite runs identically on any machine.

GUARD_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

# What the session running the tests was handed (the folder its launcher works in, the
# destination a push of it fetched, the platform root it runs under, the tab it is, whether that
# is a child, and the functions of the send gate a line that started the tests may have put in
# every bash) is not the fixtures': a test sets them itself.
unset GUARD_WORK_FOLDER GUARD_DEST_KNOWN AGENT_PLATFORM_ROOT PWA_SID AGENT_CHILD BASH_ENV
unset -f ssh scp rsync sftp 2> /dev/null || true

# The fixture remotes are GitHub addresses no test can reach. A push that rewrites history, or
# carries an author unknown here, fetches its destination; over ssh that waits on GitHub and can
# hang the suite. git reaches local paths only, so such a fetch fails at once, as an unreachable
# destination does, and a test that wants a destination gives a local one.
export GIT_ALLOW_PROTOCOL=file

# Every push through pre-push leaves a line in the record of each check on trial (_common/trials.py), in
# the guard's state folder, which is the machine's own unless a test names another. The git hooks' and
# the scanners' tests run such pushes with the real HOME, so theirs is named here; an agent hook's test
# that pushes makes a HOME and a state of its own, and some read the marks where HOME puts them.
case "${BATS_TEST_FILENAME:-}" in
    */tests/git-hooks/* | */tests/scanners/*) export AREA_GUARD_STATE="${BATS_TEST_TMPDIR}/guard-state/marks" ;;
esac

# The looks after a call are made apart from the call, by a worker (after_worker.py). The tests read what a call's
# looks found from the call itself, so they have each made in front of it, the stricter way; the tests of the
# looks made apart (look-behind.bats) take this away.
export GUARD_LOOK_IN_FRONT=1

# A test that sets GUARD_CORPUS_MAX_AGE=0 means "every scan walks, and judges by the walk": it waits for the
# walk a due scan starts, which a scan does not do by default. A test of the default unsets this.
export GUARD_CORPUS_DUE_WALK_WAIT=60

# A test that hangs fails on its own instead of holding the whole suite: bats stops any test that
# runs longer than this. The value is three times the slowest test of an ordinary run (5.4 s,
# rounded up); a run may set its own in the environment.
BATS_TEST_TIMEOUT="${BATS_TEST_TIMEOUT:-17}"

# bats stops the countdown of that limit as a test ends, by a pid it keeps in a variable of the function that runs the
# test. Bash 5.3 has dropped that variable when a failed test gets there, so the countdown stays, holds the output open,
# and a run with one red test returns only after the whole limit. The countdown is the first job of the test's shell.
bats_abort_timeout_countdown() {
    kill "${BATS_killer_pid:-%1}" > /dev/null 2>&1 || true
}

# Write how long the test that just ran took, for tests/setup_suite.bash to name the slowest ones
# after the last test. A test file that defines its own teardown calls this from it.
record_test_duration() {
    [ -n "${BATS_TEST_START_TIME:-}" ] || return 0   # a bats that does not keep the start time
    local now_ms
    get_mills_since_epoch now_ms
    local elapsed_ms=$((now_ms - BATS_TEST_START_TIME))
    mkdir -p "${BATS_RUN_TMPDIR}/durations"
    printf '%d.%03d %s::%s\n' $((elapsed_ms / 1000)) $((elapsed_ms % 1000)) \
        "${BATS_TEST_FILENAME#"${GUARD_ROOT}/"}" "${BATS_TEST_DESCRIPTION}" \
        > "${BATS_RUN_TMPDIR}/durations/${BATS_SUITE_TEST_NUMBER}"
}

teardown() { record_test_duration; }

# The sentinel the fixture word list flags. Deliberately gibberish so it
# can never collide with legitimate repo content.
SENTINEL="XLEAKX7q3z"

ALLOWED_EMAIL="synforger@users.noreply.github.com"
SYNFORGER_URL="git@github.com:Synforger/fixture-repo.git"
OTHER_URL="git@github.com:someone-else/fixture-repo.git"

setup_words() {
    export ANON_WORDS_FILE="${BATS_TEST_TMPDIR}/words.txt"
    printf '%s\n' "${SENTINEL}" > "${ANON_WORDS_FILE}"
    # The corpus scan reads the machine's private areas by default; a test must
    # never depend on (or build fingerprints of) the operator's real documents.
    export GUARD_CONFIG_DIR="${BATS_TEST_TMPDIR}/guard-config"
    export GUARD_CORPUS_CACHE="${BATS_TEST_TMPDIR}/guard-cache"
    # The corpus scan asks GitHub whether a destination is public. The fixture
    # remotes are answered from the cache so no test depends on the network.
    seed_visibility synforger/fixture-repo private
    seed_visibility someone-else/fixture-repo private
}

# stub_ssh — an ssh that answers `-G -- [<user>@]<host>` from the list here, so that no setting of this machine is
# read. `byuser` and `github.byuser` are GitHub for the user git alone. What it is asked is a line of ${SSH_ASKED}.
stub_ssh() {
    mkdir -p "${BATS_TEST_TMPDIR}/stub-ssh"
    export SSH_ASKED="${BATS_TEST_TMPDIR}/ssh-asked"
    : > "${SSH_ASKED}"
    cat > "${BATS_TEST_TMPDIR}/stub-ssh/ssh" <<'STUB'
#!/bin/sh
[ "$1" = "-G" ] && [ "$2" = "--" ] || exit 2
echo "$3" >> "${SSH_ASKED}"
host="${3##*@}"
case "$3" in git@byuser|git@github.byuser) host=work ;; esac
case "${host}" in
    work) echo "hostname github.com" ;;
    over443) echo "hostname ssh.github.com" ;;
    work.) echo "hostname github.com." ;;
    broken) exit 255 ;;
    *) echo "hostname ${host}" ;;
esac
STUB
    chmod +x "${BATS_TEST_TMPDIR}/stub-ssh/ssh"
    export PATH="${BATS_TEST_TMPDIR}/stub-ssh:${PATH}"
}

# seed_visibility <owner/repo> <public|private> — answer the corpus scan's
# visibility question for one repo without asking GitHub.
seed_visibility() {
    local known="${GUARD_CORPUS_CACHE}/visibility.json"
    mkdir -p "${GUARD_CORPUS_CACHE}"
    [ -s "${known}" ] || printf '{}' > "${known}"
    jq -c --arg slug "$1" --arg seen "$2" '.[$slug] = [$seen, now]' "${known}" > "${known}.new" && mv "${known}.new" "${known}"
}

# mk_repo <kind> — create a fixture repo and cd into it.
#   kind: synforger | other | no-remote
mk_repo() {
    local kind="$1"
    local dir="${BATS_TEST_TMPDIR}/repo-${kind}-${RANDOM}"
    git init -q "${dir}"
    cd "${dir}" || return 1
    git config user.email "${ALLOWED_EMAIL}"
    git config user.name "Fixture"
    git config commit.gpgsign false
    case "${kind}" in
        synforger) git remote add origin "${SYNFORGER_URL}" ;;
        other)     git remote add origin "${OTHER_URL}" ;;
        no-remote) : ;;
    esac
    echo "seed" > seed.txt
    git add seed.txt
    git -c core.hooksPath=/dev/null commit -q -m "seed"
}

# commit_bypassing_hooks <msg> — commit whatever is staged without any hooks
# (fixtures need to create "bad" history that the hooks would block).
commit_bypassing_hooks() {
    git -c core.hooksPath=/dev/null commit -q -m "$1"
}

# publish_hooks [branch] — commit the repository's .githooks and let a branch of origin carry them,
# as a fetch of a pushed branch would (the dispatcher runs a trusted owner's hook only then).
publish_hooks() {
    git add .githooks
    commit_bypassing_hooks "hooks"
    git update-ref "refs/remotes/origin/${1:-develop}" HEAD
}

run_pre_commit() { run bash "${GUARD_ROOT}/git-hooks/pre-commit"; }
run_commit_msg() { run bash "${GUARD_ROOT}/git-hooks/commit-msg" "$@"; }

# run_pre_push <stdin-line...> — feed ref lines to the pre-push dispatcher.
run_pre_push() {
    local input=""
    local line
    for line in "$@"; do
        input="${input}${line}
"
    done
    run bash -c "printf '%s' \"\$1\" | bash '${GUARD_ROOT}/git-hooks/pre-push' origin '${SYNFORGER_URL}'" _ "${input}"
}

# run_pre_push_to <url> <stdin-line...> — the same, pushing to a given remote URL.
run_pre_push_to() {
    local url="$1" input="" line
    shift
    for line in "$@"; do
        input="${input}${line}
"
    done
    run bash -c "printf '%s' \"\$1\" | bash '${GUARD_ROOT}/git-hooks/pre-push' origin \"\$2\"" _ "${input}" "${url}"
}

ZERO_SHA="0000000000000000000000000000000000000000"

# mk_office <path> <text> — a minimal Office document: a zip whose only XML part
# carries <text>. Real .pptx/.docx files are zips, so a scanner that reads the
# raw bytes sees compressed data and never the words.
mk_office() {
    local path="$1" text="$2" work
    work="$(mktemp -d "${BATS_TEST_TMPDIR}/office.XXXXXX")" || return 1
    mkdir -p "${work}/ppt/slides"
    printf '<?xml version="1.0"?><p:sld><a:t>%s</a:t></p:sld>\n' "${text}" \
        > "${work}/ppt/slides/slide1.xml"
    ( cd "${work}" && zip -q -r "${path}" . )
    rm -rf "${work}"
}

# mk_office_part <path> <part> <xml> — an Office document with one slide of plain words, and <xml> as its
# part <part> (`docProps/app.xml`).
mk_office_part() {
    local path="$1" part="$2" xml="$3" work
    mk_office "${path}" "a heading of my own" || return 1
    work="$(mktemp -d "${BATS_TEST_TMPDIR}/part.XXXXXX")" || return 1
    mkdir -p "$(dirname "${work}/${part}")"
    printf '%s\n' "${xml}" > "${work}/${part}"
    ( cd "${work}" && zip -q "${path}" "${part}" )
    rm -rf "${work}"
}

# mk_pdf <path> <text> [flate] — a one-page PDF whose text layer holds <text> (ASCII). With
# flate the page stream is compressed, as in a real PDF, so its bytes do not show the text.
mk_pdf() {
    python3 - "$1" "$2" "${3:-}" <<'PY'
import sys, zlib
path, text, flate = sys.argv[1], sys.argv[2], sys.argv[3] == "flate"
stream = f"BT /F1 10 Tf 20 700 Td ({text}) Tj ET".encode()
filt = b""
if flate:
    stream, filt = zlib.compress(stream), b" /Filter /FlateDecode"
objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length %d%s >>\nstream\n" % (len(stream), filt) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
out, offsets = b"%PDF-1.4\n", []
for i, body in enumerate(objs, 1):
    offsets.append(len(out))
    out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
xref = len(out)
out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
open(path, "wb").write(out)
PY
}

# mk_pdf_hidden <path> <field> <text> — a one-page PDF whose page says nothing of note and whose <field>
# holds <text> (any script): `title`, `author`, `subject`, `keywords`, `custom` (a field of an application's
# own), `outline` (a bookmark under another one), `xmp` (the metadata stream) or `link` (where a link on the
# page leads; <text> in ASCII).
mk_pdf_hidden() {
    python3 - "$1" "$2" "$3" <<'PY'
import sys
from xml.sax.saxutils import escape
path, field, text = sys.argv[1:]
def pdf_string(value):
    return b"<" + (b"\xfe\xff" + value.encode("utf-16-be")).hex().encode() + b">"
def stream(head, body):
    return b"<< %s/Length %d >>\nstream\n" % (head, len(body)) + body + b"\nendstream"
keys = {"title": b"Title", "author": b"Author", "subject": b"Subject", "keywords": b"Keywords", "custom": b"Project"}
info = b"<< " + (b"/%s %s " % (keys[field], pdf_string(text)) if field in keys else b"") + b">>"
bookmark = text if field == "outline" else "a part of its own"
xml = ('<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
       '<rdf:Description xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:description>'
       + escape(text if field == "xmp" else "a note of its own")
       + '</dc:description></rdf:Description></rdf:RDF></x:xmpmeta>').encode()
objs = [b"<< /Type /Catalog /Pages 2 0 R /Outlines 6 0 R /Metadata 9 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R"
        + (b" /Annots [11 0 R]" if field == "link" else b"") + b" >>",
        stream(b"", b"BT /F1 10 Tf 20 700 Td (a page of its own) Tj ET"),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Type /Outlines /First 7 0 R /Last 7 0 R /Count 2 >>",
        b"<< /Title (first) /Parent 6 0 R /First 8 0 R /Last 8 0 R /Count 1 /Dest [3 0 R /Fit] >>",
        b"<< /Title " + pdf_string(bookmark) + b" /Parent 7 0 R /Dest [3 0 R /Fit] >>",
        stream(b"/Type /Metadata /Subtype /XML ", xml),
        info,
        b"<< /Type /Annot /Subtype /Link /Rect [0 0 50 50] /A << /S /URI /URI (https://example.org/"
        + (text.encode("ascii") if field == "link" else b"") + b") >> >>"]
out, offsets = b"%PDF-1.4\n", []
for i, body in enumerate(objs, 1):
    offsets.append(len(out))
    out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
xref = len(out)
out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
out += b"trailer\n<< /Size %d /Root 1 0 R /Info 10 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
open(path, "wb").write(out)
PY
}

# mk_zip <path> <folder> — a new zip of everything in <folder>.
mk_zip() {
    rm -f "$1"
    ( cd "$2" && zip -q -r "$1" . )
}

# mk_zip_beside <zip> <form> <text> — a zip of a note that also keeps <text> where no member's text
# holds it, or holds it in another encoding. The forms built of the files macOS writes of itself
# (`._`, `.DS_Store`) are laid out byte by byte, so that they are made on any machine.
#   comment  a Finder comment in a `._` file         url / wideurl  where a download came from, in the
#   store    the name of a file in a `.DS_Store`                    binary list's ASCII or UTF-16BE
#   after / before  bytes after or before the zip    folder         a `notes/` entry that holds bytes
#   cp932    a csv written as cp932
#   gap      bytes between the last entry and the central directory
#   unlisted an entry the central directory does not name
#   extra    an extra field of an entry, of an id that means nothing
#   tail     bytes after the deflate stream, inside the size of its entry
mk_zip_beside() {
    python3 - "$@" <<'PY'
import plistlib, struct, sys, zipfile, zlib

path, form, text = sys.argv[1:]
packer = zlib.compressobj(wbits=-15)
packed = packer.compress(b"inner words\n") + packer.flush()


def apple_double(attributes):
    names = [name.encode() + b"\0" for name, _ in attributes]
    start = 120 + sum((11 + len(name) + 3) & ~3 for name in names)
    entries, values = b"", b""
    for name, (_, value) in zip(names, attributes):
        entry = struct.pack(">IIHB", start + len(values), len(value), 0, len(name)) + name
        entries += entry + bytes(-len(entry) % 4)
        values += value
    total = start + len(values)
    head = struct.pack(">II16sHIIIIII", 0x00051607, 0x00020000, b"Mac OS X        ", 2, 9, 50, total - 50, 2, total, 0)
    head += bytes(34) + b"ATTR" + struct.pack(">IIII12xHH", 0, total, start, len(values), 0, len(attributes))
    return head + entries + values


def came_from(url):
    return apple_double([("com.apple.metadata:kMDItemWhereFroms",
                          plistlib.dumps([url, ""], fmt=plistlib.FMT_BINARY))])


members = {
    "comment": ("__MACOSX/._note.txt", lambda: apple_double([
        ("com.apple.metadata:kMDItemFinderComment", text.encode()), ("com.apple.quarantine", b"0083;0;Browser;")])),
    "url": ("__MACOSX/._note.txt", lambda: came_from(f"https://files.example.org/?q={text}")),
    "wideurl": ("__MACOSX/._note.txt", lambda: came_from(f"https://files.example.org/é?q={text}")),
    "store": (".DS_Store", lambda: b"\0\0\0\1Bud1" + bytes(24) + struct.pack(">I", len(text))
              + text.encode("utf-16-be") + b"Ilocblob" + struct.pack(">I", 16) + bytes(16)),
    "folder": ("notes/", lambda: text.encode()),
    "cp932": ("data.csv", lambda: text.encode("cp932")),
}
with zipfile.ZipFile(path, "w") as archive:
    archive.writestr("note.txt", "a note of my own\n")
    if form in members:
        name, data = members[form]
        archive.writestr(zipfile.ZipInfo(name), data())
    elif form == "extra":
        info = zipfile.ZipInfo("data.txt")
        info.extra = struct.pack("<HH", 0x1234, len(text.encode())) + text.encode()
        archive.writestr(info, "inner words\n")
    elif form == "tail":
        archive.writestr(zipfile.ZipInfo("data.txt"), packed + text.encode())
if form in ("gap", "unlisted"):
    added = text.encode()
    if form == "unlisted":
        added = struct.pack("<4s5H3I2H", b"PK\x03\x04", 20, 0, 0, 0, 0x21, zlib.crc32(added), len(added),
                            len(added), 8, 0) + b"gone.txt" + added
    zipped = bytearray(open(path, "rb").read())
    end = zipped.rfind(b"PK\x05\x06")
    directory = struct.unpack_from("<I", zipped, end + 16)[0]
    struct.pack_into("<I", zipped, end + 16, directory + len(added))
    zipped[directory:directory] = added
    open(path, "wb").write(zipped)
if form == "tail":
    # the stored entry becomes a deflated one: its method, checksum and size, in both of its headers
    zipped = bytearray(open(path, "rb").read())
    with zipfile.ZipFile(path) as archive:
        local = archive.getinfo("data.txt").header_offset
    central = zipped.rfind(b"data.txt") - 46
    for at, method in ((local, 8), (central, 10)):
        struct.pack_into("<H", zipped, at + method, 8)
        struct.pack_into("<I", zipped, at + method + 6, zlib.crc32(b"inner words\n"))
        struct.pack_into("<I", zipped, at + method + 14, len(b"inner words\n"))
    open(path, "wb").write(zipped)
if form in ("after", "before"):
    zipped = open(path, "rb").read()
    open(path, "wb").write(zipped + text.encode() if form == "after" else text.encode() + b"\n" + zipped)
PY
}

# Install a fake `gh` on PATH. Every GitHub call is clean except the
# issue-comments endpoint, which echoes $STUB_SENTINEL — this proves the
# audit actually queries and scans repos/<r>/issues/comments.
setup_gh_stub() {
    local bindir="${BATS_TEST_TMPDIR}/stub-bin"
    mkdir -p "${bindir}"
    cat > "${bindir}/gh" <<'STUB'
#!/usr/bin/env bash
if [ "$1" = "auth" ] && [ "$2" = "status" ]; then exit 0; fi
if [ "$1" = "repo" ] && [ "$2" = "view" ]; then echo '{}'; exit 0; fi
if [ "$1" = "api" ]; then
    for arg in "$@"; do
        case "$arg" in
            */issues/comments*) printf '%s\n' "${STUB_SENTINEL}"; exit 0 ;;
            */pulls/comments*)  exit 0 ;;
            */issues*)          exit 0 ;;
            */releases*)        exit 0 ;;
            */actions/runs*)    exit 0 ;;
        esac
    done
    exit 0
fi
exit 0
STUB
    chmod +x "${bindir}/gh"
    export PATH="${bindir}:${PATH}"
}

# leak_in_history <name> — a commit that adds the sentinel and one that removes it again.
leak_in_history() {
    echo "text ${SENTINEL}" > "$1.txt" && git add "$1.txt" && commit_bypassing_hooks "feat: $1"
    git rm -q "$1.txt" && commit_bypassing_hooks "chore: drop $1"
}

# hook_entry <area-guard.py> [argument...] — the entry guard for a test that feeds it a call on stdin, run as the settings
# entry runs it: through the fail_closed.py beside it, which loads the guard as a module. A script run directly is
# compiled again at every start (the guard's 7,600 lines take about 50 ms); a module is compiled once and kept, so a
# call of the guard takes about 140 ms and not 190 ms. What the guard says and the status it ends with are the same: run
# directly, it too runs its own `main` through fail_closed.run. With an argument after the file (a subcommand: `marks`,
# `may-write`, ...) the guard is run as it is, for its subcommands are not the settings entry's. It is a function of its
# own and not a `python3` that takes the name over: `command -v python3` and a program put in the background
# (`python3 server.py &`, whose `$!` a test kills) would meet the function, not the program.
hook_entry() {
    if [ "$#" -eq 1 ] && [ -f "${1%/*}/fail_closed.py" ]; then
        python3 "${1%/*}/fail_closed.py" "$1"
    else
        python3 "$@"
    fi
}
