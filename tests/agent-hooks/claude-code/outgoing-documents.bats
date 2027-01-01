#!/usr/bin/env bats
# What is read out of a file that is not plain text before it goes: Office documents, PDFs and zips.

load ../../_internal/helpers
load ../../_internal/transcript
load _internal/outgoing

# --- files whose text is not plain -----------------------------------------------------

# mk_binary <path> — a file that is not text (a NUL in its first bytes, as an image has).
mk_binary() { printf '\x89PNG\r\n\x1a\n\0\0\0\rIHDR' > "$1"; }

@test "outgoing: the text inside an uploaded Office document is scanned" {
    mk_office "${H}/repos/tool/deck.pptx" "${CLIENT_TEXT}"
    upload "${H}/repos/tool/deck.pptx"
    denied
    mk_office "${H}/repos/tool/plain.pptx" "a heading of my own"
    upload "${H}/repos/tool/plain.pptx"
    passed
}

# office_parts_judged — each `part|xml` of standard input is refused with a client's text for TEXT, and passes with other words.
office_parts_judged() {
    local deck="${H}/repos/tool/deck.pptx" part xml
    while IFS='|' read -r part xml; do
        mk_office_part "${deck}" "${part}" "${xml//TEXT/${CLIENT_TEXT}}"
        upload "${deck}"
        denied || { echo "passed: ${part} ${xml}"; return 1; }
        mk_office_part "${deck}" "${part}" "${xml//TEXT/words of my own}"
        upload "${deck}"
        passed || { echo "refused with plain words: ${part} ${xml}"; return 1; }
    done
}

@test "outgoing: what an uploaded Office document says in its properties where no page shows it is scanned" {
    office_parts_judged <<'PARTS'
docProps/app.xml|<Properties><TitlesOfParts><vt:vector><vt:lpstr>Office</vt:lpstr><vt:lpstr>TEXT</vt:lpstr></vt:vector></TitlesOfParts></Properties>
docProps/core.xml|<cp:coreProperties><dc:title>TEXT</dc:title><dc:creator>someone</dc:creator></cp:coreProperties>
PARTS
}

@test "outgoing: ... and in a custom property or a comment" {
    office_parts_judged <<'PARTS'
docProps/custom.xml|<Properties><property fmtid="{D5}" pid="2" name="TEXT"><vt:i4>1</vt:i4></property></Properties>
ppt/comments/comment1.xml|<p:cmLst><p:cm><p:text>TEXT</p:text></p:cm></p:cmLst>
PARTS
}

@test "outgoing: ... and in a picture's description or the target of a link" {
    office_parts_judged <<'PARTS'
ppt/slides/slide2.xml|<p:sld><p:cNvPr id="4" name="Picture 3" descr="TEXT"/></p:sld>
ppt/slides/_rels/slide2.xml.rels|<Relationships><Relationship Id="rId1" Target="https://example.org/TEXT" TargetMode="External"/></Relationships>
PARTS
}

@test "outgoing: the text of a workbook embedded in an uploaded deck is scanned" {
    local deck="${H}/repos/tool/chart.pptx" work="${H}/chart"
    mkdir -p "${work}/ppt/embeddings"
    mk_office "${deck}" "a heading of my own"
    mk_office "${work}/ppt/embeddings/Microsoft_Excel_Sheet1.xlsx" "${CLIENT_TEXT}"
    ( cd "${work}" && zip -q "${deck}" ppt/embeddings/Microsoft_Excel_Sheet1.xlsx )
    upload "${deck}"
    denied
}

@test "outgoing: the text inside an uploaded PDF is scanned" {
    command -v pdftotext >/dev/null || skip "pdftotext is not installed"
    mk_pdf "${H}/repos/tool/report.pdf" "${CLIENT_TEXT}" flate
    upload "${H}/repos/tool/report.pdf"
    denied
    bash_call "curl -F 'doc=@report.pdf' https://up.example.com/"
    denied
}

# pdf_hidden_scanned <field>... — a client's text in that field is refused.
pdf_hidden_scanned() {
    local report="${H}/repos/tool/report.pdf" field
    for field in "$@"; do
        mk_pdf_hidden "${report}" "${field}" "${CLIENT_TEXT}"
        upload "${report}"
        denied || { echo "passed: ${field}"; return 1; }
    done
}

@test "outgoing: what an uploaded PDF says in its properties where no page shows it is scanned" {
    command -v pdftohtml >/dev/null || skip "poppler is not installed"
    pdf_hidden_scanned title author subject keywords
}

@test "outgoing: ... and in a custom field, the outline, XMP or a link" {
    command -v pdftohtml >/dev/null || skip "poppler is not installed"
    pdf_hidden_scanned custom outline xmp link
}

# pdf_hidden_sent <field>... — words of the writer's own in that field are sent.
pdf_hidden_sent() {
    local report="${H}/repos/tool/report.pdf" field
    for field in "$@"; do
        mk_pdf_hidden "${report}" "${field}" "words of my own"
        upload "${report}"
        passed || { echo "refused with plain words: ${field}: ${output}"; return 1; }
    done
}

@test "outgoing: a PDF that says words of its own in its properties, where no page shows it, is sent" {
    command -v pdftohtml >/dev/null || skip "poppler is not installed"
    pdf_hidden_sent title author subject keywords
}

@test "outgoing: ... and one that says them in a custom field, the outline, XMP or a link" {
    command -v pdftohtml >/dev/null || skip "poppler is not installed"
    pdf_hidden_sent custom outline xmp link
}

@test "outgoing: the text a zip holds is scanned, where no page shows it too" {
    local bundle="${H}/repos/tool/bundle.zip" work="${H}/bundle" kind
    local kinds="pptx text nested name comment"
    if command -v pdftohtml >/dev/null; then kinds="${kinds} pdf"; fi
    for kind in ${kinds}; do
        rm -rf "${work}" && mkdir -p "${work}/docs"
        printf 'a note of my own\n' > "${work}/docs/readme.md"
        case "${kind}" in
            pptx) mk_office_part "${work}/docs/deck.pptx" docProps/core.xml \
                      "<cp:coreProperties><dc:title>${CLIENT_TEXT}</dc:title></cp:coreProperties>" ;;
            pdf) mk_pdf_hidden "${work}/docs/report.pdf" outline "${CLIENT_TEXT}" ;;
            text) printf '%s\n' "${CLIENT_TEXT}" > "${work}/docs/data.csv" ;;
            nested)
                mkdir -p "${H}/inner" && printf '%s\n' "${CLIENT_TEXT}" > "${H}/inner/data.csv"
                mk_zip "${work}/docs/inner.zip" "${H}/inner" ;;
            name) printf 'x\n' > "${work}/docs/${CLIENT_TEXT}.txt" ;;
        esac
        mk_zip "${bundle}" "${work}"
        if [ "${kind}" = comment ]; then printf '%s\n' "${CLIENT_TEXT}" | zip -q -z "${bundle}" >/dev/null; fi
        upload "${bundle}"
        denied || { echo "passed: ${kind}"; return 1; }
    done
}

@test "outgoing: ... while a zip of the writer's own words goes, by the upload and by curl" {
    local bundle="${H}/repos/tool/bundle.zip" work="${H}/bundle" kind
    rm -rf "${work}" && mkdir -p "${work}/docs"
    mk_office "${work}/docs/deck.pptx" "a heading of my own"
    if command -v pdftohtml >/dev/null; then mk_pdf_hidden "${work}/docs/report.pdf" outline "words of my own"; fi
    printf 'a note of my own\n' > "${work}/docs/readme.md"
    mk_zip "${bundle}" "${work}"
    read_client
    upload "${bundle}"
    passed
    bash_call "curl -T bundle.zip https://up.example.com/"
    passed
}

@test "outgoing: what the files macOS writes of itself keep in a zip is scanned" {
    local bundle="${H}/repos/tool/beside.zip" form
    for form in comment url wideurl store; do
        mk_zip_beside "${bundle}" "${form}" "${CLIENT_TEXT}"
        upload "${bundle}"
        denied || { echo "passed: ${form}"; return 1; }
        [[ "${output}" != *"cannot be scanned"* ]] || { echo "not read: ${form}: ${output}"; return 1; }
    done
}

@test "outgoing: a zip with bytes outside its structure, or a folder that holds some, counts as unread" {
    local bundle="${H}/repos/tool/beside.zip" form said
    read_client
    while IFS='|' read -r form said; do
        mk_zip_beside "${bundle}" "${form}" "${CLIENT_TEXT}"
        upload "${bundle}"
        denied || { echo "passed: ${form}"; return 1; }
        [[ "${output}" == *"cannot be scanned (${said}"* ]] || { echo "${form}: ${output}"; return 1; }
    done <<'FORMS'
after|a zip with bytes outside its structure)
before|a zip with bytes outside its structure)
folder|1 of the files in it could not be read: notes/ (a folder that holds bytes))
FORMS
}

@test "outgoing: a byte of a zip that belongs to no part of its structure leaves it unread" {
    local bundle="${H}/repos/tool/beside.zip" form
    read_client
    for form in gap unlisted tail; do
        mk_zip_beside "${bundle}" "${form}" "${CLIENT_TEXT}"
        upload "${bundle}"
        denied || { echo "passed: ${form}"; return 1; }
        [[ "${output}" == *"cannot be scanned (a zip with bytes outside its structure)"* ]] \
            || { echo "${form}: ${output}"; return 1; }
    done
    mk_zip_beside "${bundle}" extra "${CLIENT_TEXT}"
    upload "${bundle}"
    denied
    [[ "${output}" != *"cannot be scanned"* ]] || { echo "extra not read: ${output}"; return 1; }
}

@test "outgoing: a macOS file in a zip that names more than it holds is cut no further than what it holds" {
    python3 - "${GUARD_ROOT}" "${BATS_TEST_TMPDIR}" <<'PY'
import struct, sys, time, zipfile
from pathlib import Path
root, tmp = Path(sys.argv[1]), Path(sys.argv[2])
sys.path[:0] = [str(root / "agent-hooks/claude-code"), str(root / "_common")]
import outgoing

def attributes(entries, value):
    """A `._` file whose `entries` attributes all name the one value."""
    start = 120 + 16 * entries
    table = (struct.pack(">IIHB", start, len(value), 0, 2) + b"a\0" + bytes(3)) * entries
    head = struct.pack(">II16sH", 0x00051607, 0x00020000, b"Mac OS X        ", 2).ljust(84, b"\0")
    head += b"ATTR" + struct.pack(">IIII12xHH", 0, start + len(value), start, len(value), 0, entries)
    return head + table + value

def listed(places, refs, text):
    """A binary property list: an array that refers `refs` times to one string, and a table of offsets that
    puts `places` objects where that string is."""
    array = b"\xaf\x12" + struct.pack(">I", refs) + struct.pack(">H", 1) * refs
    body = b"bplist00" + array + b"\x5f\x12" + struct.pack(">I", len(text)) + text
    offsets = struct.pack(">I", 8) + struct.pack(">I", 8 + len(array)) * places
    return body + offsets + struct.pack(">6xBBQQQ", 4, 2, places + 1, 0, len(body))

def store(records, length):
    """A `.DS_Store` of comment records, each saying it holds `length(bytes left)`."""
    data = bytearray(b"\0\0\0\1Bud1" + bytes(24) + " zorvex ".encode("utf-16-be"))
    whole = len(data) + records * 24
    for _ in range(records):
        data += struct.pack(">I", 1) + "a".encode("utf-16-be") + b"cmmtustr"
        data += struct.pack(">I", length(max(whole - len(data) - 4, 0))) + bytes(6)
    return bytes(data)

def judged(member, data):
    with zipfile.ZipFile(tmp / "a.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(member, data)
    started = time.monotonic()
    text, unread = outgoing.file_text(tmp / "a.zip", root / "scanners/destinations/send-scan.py")
    assert time.monotonic() - started < 8, (member, time.monotonic() - started)
    cut = sum(len(one) for one in outgoing.written_strings(data))
    assert cut <= 3 * len(data) + 16, (member, cut, len(data))
    return text or "", [one.why for one in unread]

over = ["a zip with a macOS file that names more than it holds"]
for label, member, data, why in (
        ("attributes", "._a", attributes(2000, b"x" * (1 << 20)), over),
        ("offsets", "._a", attributes(1, listed(2000, 1, b"y" * (1 << 19))), over),
        ("comments", ".DS_Store", store(4000, lambda left: left // 2), over),
        # said to be longer than what is left: passed over, and the bytes are read as they lie
        ("too long", ".DS_Store", store(4000, lambda left: 0x7FFFFFFF), []),
        # a list refers to one thing as often as it likes: the thing is cut once
        ("references", "._a", attributes(1, listed(1, 100000, b"zorvex " * 20000)), [])):
    text, unread = judged(member, data)
    assert unread == why, (label, unread)
    assert label not in ("too long", "references") or "zorvex" in text, label

# half a million records with no name before them: the search for one stops with the zip's time
outgoing.ZIP_SECONDS = 1
with zipfile.ZipFile(tmp / "a.zip", "w", zipfile.ZIP_DEFLATED) as archive:
    archive.writestr(".DS_Store", b"\0\0\0\1Bud1" + b"long" * (1 << 19))
started = time.monotonic()
unread = outgoing.file_text(tmp / "a.zip", root / "scanners/destinations/send-scan.py")[1]
assert time.monotonic() - started < 8 and unread, (time.monotonic() - started, unread)
PY
}

@test "outgoing: a zip as its usual writers make it is read whole" {
    local work="${H}/made" made="${BATS_TEST_TMPDIR}/made"
    mkdir -p "${work}/docs" "${made}" && printf 'a note of my own\n' > "${work}/docs/note.txt"
    mk_zip "${made}/zip.zip" "${work}"
    ( cd "${work}" && zip -q -r - . ) | cat > "${made}/streamed.zip"   # a pipe: data descriptors
    ( cd "${work}" && zip -q -fz -r "${made}/zip64.zip" . )
    if command -v ditto >/dev/null; then ditto -c -k --sequesterRsrc "${work}" "${made}/ditto.zip"; fi
    python3 - "${GUARD_ROOT}" "${made}" <<'PY'
import io, sys, zipfile
from pathlib import Path
root, made = Path(sys.argv[1]), Path(sys.argv[2])
sys.path[:0] = [str(root / "agent-hooks/claude-code"), str(root / "_common")]
import outgoing

class Pipe(io.RawIOBase):
    """A stream that cannot seek, which has zipfile write a data descriptor after each entry."""
    def __init__(self):
        self.out = io.BytesIO()
    def writable(self):
        return True
    def write(self, data):
        return self.out.write(data)

for name, stream, zip64 in (("descriptor", Pipe(), False), ("descriptor64", Pipe(), True), ("seek64", io.BytesIO(), True)):
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.comment = b"a comment"
        archive.writestr(zipfile.ZipInfo("docs/"), "")
        with archive.open("docs/note.txt", "w", force_zip64=zip64) as member:
            member.write(b"a note of my own\n")
    (made / f"{name}.zip").write_bytes(getattr(stream, "out", stream).getvalue())
zipfile.ZipFile(made / "empty.zip", "w").close()

for path in sorted(made.glob("*.zip")):
    text, unread = outgoing.file_text(path, root / "scanners/destinations/send-scan.py")
    assert text is not None and not unread, (path.name, [one.why for one in unread])
PY
}

@test "outgoing: the files of a zip with bytes outside it are still judged" {
    local bundle="${H}/repos/tool/beside.zip" work="${H}/inner" form
    mkdir -p "${work}" && printf '%s\n' "${CLIENT_TEXT}" > "${work}/data.csv"
    for form in after nested; do
        mk_zip "${bundle}" "${work}"
        if [ "${form}" = after ]; then
            printf 'tail\n' >> "${bundle}"
        else
            printf 'tail\n' >> "${bundle}" && mkdir -p "${H}/outer" && mv "${bundle}" "${H}/outer/in.zip"
            mk_zip "${bundle}" "${H}/outer"
        fi
        upload "${bundle}"
        denied || { echo "passed: ${form}"; return 1; }
        [[ "${output}" != *"cannot be scanned"* ]] || { echo "not read: ${form}: ${output}"; return 1; }
    done
}

@test "outgoing: a zip's text that is not UTF-8 is read as cp932 too" {
    local bundle="${H}/repos/tool/beside.zip" japanese="較正の手順は夜明けに十七回読み直す"
    printf '%s\n' "${japanese}" > "${H}/org/clients/acme/received/steps.md"
    mk_zip_beside "${bundle}" cp932 "${japanese}"
    upload "${bundle}"
    denied
    mk_zip_beside "${bundle}" cp932 "今日の天気はよく晴れて散歩に向いた一日になりそうです"
    read_client
    upload "${bundle}"
    passed
}

@test "outgoing: a zip ditto makes is read with the attributes it carries" {
    command -v ditto >/dev/null || skip "ditto is not installed"
    local bundle="${H}/repos/tool/ditto.zip" work="${H}/ditto"
    mkdir -p "${work}" && printf 'a note of my own\n' > "${work}/note.txt"
    xattr -w com.apple.metadata:kMDItemFinderComment "words of my own" "${work}/note.txt"
    ditto -c -k --sequesterRsrc "${work}" "${bundle}"
    read_client
    upload "${bundle}"
    passed
    xattr -w com.apple.metadata:kMDItemFinderComment "${CLIENT_TEXT}" "${work}/note.txt"
    ditto -c -k --sequesterRsrc "${work}" "${bundle}"
    upload "${bundle}"
    denied
}

@test "outgoing: the strings of macOS's own files in a zip are read up to where each ends" {
    python3 - "${GUARD_ROOT}" <<'PY'
import re, struct, sys
sys.path[:0] = [sys.argv[1] + "/agent-hooks/claude-code", sys.argv[1] + "/_common"]
import outgoing

def stands(word, data):
    return any(re.search(rf"\b{word}\b", text) for text in outgoing.written_strings(data))

# a name of 65 characters, whose count is the letter A, before a record's code
name = "zorvex " + "x" * 58
store = b"\0\0\0\1Bud1" + bytes(24) + struct.pack(">I", len(name)) + name.encode("utf-16-be") + b"Ilocblob"
assert stands("zorvex", store), "a name in a .DS_Store"
# UTF-16BE where no format says so, from an even and from an odd offset
for pad in (b"", b"\x01"):
    assert stands("zorvex", b"\0\5\26\7" + pad + " zorvex ".encode("utf-16-be")), pad
PY
}

@test "outgoing: a zip read past its time, or past its text with the added readings, keeps what was read" {
    local bin="${BATS_TEST_TMPDIR}/slow"
    mkdir -p "${bin}" && printf '#!/bin/sh\nexec sleep 30\n' > "${bin}/pdftotext" && chmod +x "${bin}/pdftotext"
    PATH="${bin}:${PATH}" python3 - "${GUARD_ROOT}" "${BATS_TEST_TMPDIR}" <<'PY'
import sys, time, zipfile
from pathlib import Path
root, tmp = Path(sys.argv[1]), Path(sys.argv[2])
sys.path[:0] = [str(root / "agent-hooks/claude-code"), str(root / "_common")]
import outgoing
scan = root / "scanners/destinations/send-scan.py"

def judged(members):
    with zipfile.ZipFile(tmp / "a.zip", "w") as archive:
        for name, data in members:
            archive.writestr(name, data)
    text, unread = outgoing.file_text(tmp / "a.zip", scan)
    return text or "", [one.why for one in unread]

# the last file is the slow one: nothing but the check after it can tell
outgoing.ZIP_SECONDS, started = 1, time.monotonic()
text, why = judged([("note.txt", "zorvex"), ("slow.pdf", "%PDF-1.4")])
assert time.monotonic() - started < 10, "the PDF was not cut off"
assert "zorvex" in text and why[0] == "a zip that takes more than 1s to read", (text, why)

# 80 characters as they are; the cp932 reading added to them has no room, and the next file is still read
outgoing.ZIP_SECONDS, outgoing.ZIP_TEXT = 60, 200
text, why = judged([("ja.csv", ("較" * 40).encode("cp932")), ("note.txt", "zorvex")])
assert "zorvex" in text and "較" not in text and why[0].startswith("a zip that says more than"), (text, why)
PY
}

@test "outgoing: a member's name is read as UTF-8 and as cp932 when the zip does not say which" {
    local bundle="${H}/repos/tool/names.zip" japanese="較正の手順は夜明けに十七回読み直す" encoding
    printf '%s\n' "${japanese}" > "${H}/org/clients/acme/received/names.md"
    for encoding in utf-8 cp932; do
        python3 - "${bundle}" "${japanese}" "${encoding}" <<'PY'
import sys, zipfile
path, name, encoding = sys.argv[1:]
raw = name.encode(encoding)
with zipfile.ZipFile(path, "w") as archive:
    archive.writestr("x" * len(raw), "a note\n")     # ASCII, so that no UTF-8 flag is set
data = open(path, "rb").read().replace(b"x" * len(raw), raw)
open(path, "wb").write(data)
PY
        upload "${bundle}"
        denied || { echo "passed: ${encoding}"; return 1; }
    done
}

@test "outgoing: a zip past a limit counts as unscanned" {
    local bundle="${H}/repos/tool/big.zip" kind said
    read_client
    while IFS='|' read -r kind said; do
        python3 - "${bundle}" "${kind}" <<'PY'
import io, sys, zipfile
path, kind = sys.argv[1:]
def zipped(name, data):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(name, data)
    return out.getvalue()
with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
    if kind == "members":
        for i in range(2001):
            archive.writestr(f"{i}.txt", "x")
    elif kind == "bytes":
        for i in range(9):
            archive.writestr(f"{i}.bin", b"\0" * (8 * 1024 * 1024))
    elif kind == "text":
        for i in range(2):
            archive.writestr(f"{i}.csv", "a,b\n" * (1280 * 1024))
    elif kind == "office":
        archive.writestr("deck.pptx", zipped("ppt/media/big.bin", b"\0" * (65 * 1024 * 1024)))
    else:
        data = zipped("a.txt", "x")
        for _ in range(2):
            data = zipped("in.zip", data)
        archive.writestr("in.zip", data)
PY
        upload "${bundle}"
        denied || { echo "passed: ${kind}"; return 1; }
        [[ "${output}" == *"cannot be scanned (a zip ${said}"* ]] || { echo "${kind}: ${output}"; return 1; }
    done <<'LIMITS'
members|of more than 2000 files
bytes|that opens to more than 64 MB
office|that opens to more than 64 MB
depth|nested more than 2 deep
text|that says more than 8 MB of text
LIMITS
}

@test "outgoing: a zip holding a file with no text is refused once the session has read inside an area" {
    local bundle="${H}/repos/tool/shots.zip" work="${H}/shots"
    mkdir -p "${work}" && mk_binary "${work}/shot.png" && printf 'a note\n' > "${work}/note.txt"
    mk_zip "${bundle}" "${work}"
    upload "${bundle}"
    passed
    read_client
    upload "${bundle}"
    denied
    [[ "${output}" == *"cannot be scanned (1 of the files in it could not be read: shot.png (not a text file))"* ]]
}

@test "outgoing: the text of a zip that also holds an image is scanned" {
    local bundle="${H}/repos/tool/mixed.zip" work="${H}/mixed"
    mkdir -p "${work}" && mk_binary "${work}/shot.png"
    mk_office_part "${work}/deck.pptx" docProps/core.xml \
        "<cp:coreProperties><dc:title>${CLIENT_TEXT}</dc:title></cp:coreProperties>"
    mk_zip "${bundle}" "${work}"
    upload "${bundle}"
    denied
    bash_call "curl -T mixed.zip https://up.example.com/"
    denied
    bash_call "curl -F 'doc=@mixed.zip' https://up.example.com/"
    denied
}

@test "outgoing: a PDF whose outline cannot be read is judged by its pages, and says what was not read" {
    command -v pdftotext >/dev/null || skip "pdftotext is not installed"
    local report="${H}/repos/tool/report.pdf" bin="${BATS_TEST_TMPDIR}/no-outline"
    mkdir -p "${bin}" && printf '#!/bin/sh\nexit 1\n' > "${bin}/pdftohtml" && chmod +x "${bin}/pdftohtml"
    export PATH="${bin}:${PATH}"
    mk_pdf "${report}" "${CLIENT_TEXT}"
    upload "${report}"
    denied
    [[ "${output}" == *"(outside every area)"* ]]
    mk_pdf "${report}" "words of my own"
    upload "${report}"
    passed
    read_client
    upload "${report}"
    denied
    [[ "${output}" == *"cannot be scanned (its outline could not be read)"* ]]
}

@test "outgoing: a zip holding a file that cannot be read says how many" {
    local bundle="${H}/repos/tool/locked.zip" work="${H}/locked" name
    mkdir -p "${work}/in" "${H}/deeper" && printf 'a note\n' > "${work}/note.txt"
    for name in a b c; do printf 'not a zip\n' > "${work}/${name}.docx"; done
    printf 'not a zip\n' > "${H}/deeper/d.docx"
    mk_zip "${work}/in/more.zip" "${H}/deeper"
    mk_zip "${bundle}" "${work}"
    read_client
    upload "${bundle}"
    denied
    [[ "${output}" == *"4 of the files in it could not be read: "*"(its text could not be taken out)"*" and 1 more)"* ]]
}

@test "outgoing: a text file named .zip is read as text" {
    printf '%s\n' "${CLIENT_TEXT}" > "${H}/repos/tool/list.zip"
    upload "${H}/repos/tool/list.zip"
    denied
}

@test "outgoing: a file that is not text passes from a session that read nothing private" {
    mk_binary "${H}/repos/tool/shot.png"
    upload "${H}/repos/tool/shot.png"
    passed
    bash_call "curl -T shot.png https://up.example.com/"
    passed
}

@test "outgoing: a file that is not text is refused once the session has read inside an area" {
    mk_binary "${H}/repos/tool/shot.png"
    read_client
    passed
    upload "${H}/repos/tool/shot.png"
    denied
    [[ "${output}" == *"cannot be scanned (not a text file)"* ]]
    [[ "${output}" == *"has read inside client"* ]]
    bash_call "curl -T shot.png https://up.example.com/"
    denied
}

@test "outgoing: a text file too large to scan is refused once the session has read inside an area" {
    python3 -c "open('${H}/repos/tool/big.log', 'w').write('x' * (9 * 1024 * 1024))"
    upload "${H}/repos/tool/big.log"
    passed
    read_client
    upload "${H}/repos/tool/big.log"
    denied
    [[ "${output}" == *"cannot be scanned (larger than 8 MB)"* ]]
}

@test "outgoing: a file that is not text is refused when it sits inside an area" {
    mk_binary "${H}/org/clients/acme/received/scan.png"
    upload "${H}/org/clients/acme/received/scan.png"
    denied
    [[ "${output}" == *"sits inside client"* ]]
}

@test "outgoing: an Office document that cannot be opened counts as unscanned" {
    printf 'not a zip at all\n' > "${H}/repos/tool/broken.docx"
    upload "${H}/repos/tool/broken.docx"
    passed
    read_client
    upload "${H}/repos/tool/broken.docx"
    denied
    [[ "${output}" == *"its text could not be taken out"* ]]
}
