# shellcheck shell=bash
# The made-up zips of the tests of keys in zips. Their files are compressed, so that no key shows in the bytes of
# the zip, and they are made as the test runs.

# mk_zips <key> — in the current folder: held.zip (the key in conf/.env.sample), outer.jar (the key in a zip inside
# it) and clean.docx, clean.xlsx and clean.whl, which hold none.
mk_zips() {
    python3 - "$1" <<'PY'
import io
import random
import sys
import zipfile

secret = f'token = "{sys.argv[1]}"\n'


def make(name, files):
    with zipfile.ZipFile(name, "w", zipfile.ZIP_DEFLATED) as made:
        for member, data in files.items():
            made.writestr(member, data)


make("held.zip", {"readme.txt": "nothing here\n" * 40, "conf/.env.sample": "a line\n" * 40 + secret})
inner = io.BytesIO()
make(inner, {"deep.txt": "a line\n" * 40 + secret})
make("outer.jar", {"lib/inner.zip": inner.getvalue()})
xml = '<?xml version="1.0"?><root>' + "<p>plain words</p>" * 40 + "</root>"
for office, part in (("clean.docx", "word/document.xml"), ("clean.xlsx", "xl/workbook.xml")):
    make(office, {"[Content_Types].xml": xml, part: xml})
make("clean.whl", {"pkg/__init__.py": "VALUE = 1\n" * 40, "pkg/_native.so": random.Random(3).randbytes(4000),
                   "pkg.dist-info/METADATA": "Name: pkg\n" * 40})
PY
}

# mk_unread_zips — in the current folder: locked.zip (its file encrypted), broken.zip (cut off) and many.zip (more
# files than a zip is read for).
mk_unread_zips() {
    python3 <<'PY'
import zipfile

with zipfile.ZipFile("locked.zip", "w", zipfile.ZIP_DEFLATED) as made:
    made.writestr("inside.txt", "plain words\n" * 40)
data = bytearray(open("locked.zip", "rb").read())
open("broken.zip", "wb").write(bytes(data[: len(data) // 2]))
data[6] |= 1                                    # the flag that says encrypted, in the header of the file
data[data.index(b"PK\x01\x02") + 8] |= 1        # and in the central directory
open("locked.zip", "wb").write(bytes(data))
with zipfile.ZipFile("many.zip", "w") as made:
    for number in range(2001):
        made.writestr(f"{number}.txt", "")
PY
}
