#!/usr/bin/env bats
# agent-hooks/claude-code/code_writes/table_calls.py (read through area-guard.py) — a call of Python the
# program table says only reads names no file the code writes; one that opens to write, opens an archive
# into a folder or saves a file back under its name still does.
#
# A throwaway HOME holds a company folder with a client inside it and two public repositories. The
# session has read the client's folder, so it may write neither repository; it works in one of them.

load ../../_internal/helpers
load _internal/verdicts

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"

setup() {
    setup_words
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    CASE="${H}/org/clients/acme"
    TOOL="${H}/repos/tool"
    OTHER="${H}/repos/other"
    mkdir -p "${CASE}" "${TOOL}" "${OTHER}" "${GUARD_CONFIG_DIR}"
    export HOME="${H}"
    export AREA_GUARD_STATE="${H}/state"
    export AGENT_PLATFORM_ROOT="${H}/platform"
    export GUARD_CORPUS_MAX_AGE=0
    unset CLAUDE_CONFIG_DIR TMUX TMUX_PANE
    printf '%s\n' 'company ~/org' 'client  ~/org/clients/acme' > "${GUARD_CONFIG_DIR}/areas.txt"
    printf '%s\n' '* outside' > "${GUARD_CONFIG_DIR}/destinations.txt"
    seed_visibility me/public-tool public
    local repo file
    for repo in "${TOOL}" "${OTHER}"; do
        git init -q "${repo}"
        git -C "${repo}" remote add origin git@github.com:me/public-tool.git
    done
    for file in zip tar wav csv xlsx pdf docx pptx json npy png h5; do printf 'x\n' > "${TOOL}/here.${file}"; done
    printf 'memo\n' > "${CASE}/memo.md"
    call Read file_path "${CASE}/memo.md" "${H}"
    passed
}

call() {
    local event
    event="$(jq -n --arg t "$1" --arg k "$2" --arg v "$3" --arg d "$4" \
        '{session_id: "s1", tool_name: $t, tool_input: {($k): $v}, cwd: $d, hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
}

passed() { [ "${status}" -eq 0 ] && [ -z "${output}" ]; }

# each_code <passed|denied> <code>... — each is Python handed to the interpreter in the repository.
each_code() {
    local verdict="$1" code wrong=0
    shift
    for code in "$@"; do
        call Bash command "$(printf "cd %s && python3 -I - <<'E'\n%s\nE" "${TOOL}" "${code}")" "${TOOL}"
        "${verdict}" || { echo "not ${verdict}: ${code}"; wrong=1; }
    done
    [ "${wrong}" -eq 0 ]
}

@test "python named reads: an archive opened to be listed and a table read by a library are no write" {
    each_code passed \
        $'import zipfile\nzipfile.ZipFile("here.zip").namelist()' \
        $'import pandas as pd\npd.read_csv("here.csv")' \
        $'import pandas\npandas.read_excel("here.xlsx")' \
        $'import pandas as pd\npd.read_xml("here.xml")' \
        $'import tarfile\ntarfile.open("here.tar").getnames()' \
        $'import tarfile\ntarfile.open("here.tar", "r:xz")' \
        $'import wave\nwave.open("here.wav")' \
        $'import zipfile as z\nz.ZipFile("here.zip")' \
        $'from zipfile import ZipFile\nZipFile("here.zip", "r")' \
        $'import openpyxl\nopenpyxl.load_workbook("here.xlsx")'
}

@test "python named reads: a document, a sound, an array and a picture read by a library are no write" {
    each_code passed \
        $'import pypdf\npypdf.PdfReader("here.pdf")' \
        $'import docx\ndocx.Document("here.docx")' \
        $'from pptx import Presentation\nPresentation("here.pptx")' \
        $'import numpy\nnumpy.load("here.npy")' \
        $'import numpy as np\nnp.load("here.npy")' \
        $'import soundfile\nsoundfile.read("here.wav")\nsoundfile.info("here.wav")' \
        $'import soundfile as sf\nsf.read("here.wav")\nsf.info("here.wav")' \
        $'from PIL import Image\nImage.open("here.png")' \
        $'import PIL.Image\nPIL.Image.open("here.png")'
}

@test "python named reads: a name inside an archive is no file of the folder" {
    each_code passed \
        $'import zipfile\nz = zipfile.ZipFile("here.zip")\nz.getinfo("t.txt")' \
        $'import io, zipfile\nz = zipfile.ZipFile("here.zip")\nzipfile.ZipFile(io.BytesIO(z.read("in/deck.pptx"))).namelist()' \
        $'import csv, io, zipfile\nz = zipfile.ZipFile("here.zip")\ncsv.DictReader(io.TextIOWrapper(z.open("t.txt"), "utf-8"))' \
        $'import zipfile\nzipfile.ZipFile("here.zip").open("word/document.xml").read()' \
        $'import zipfile\nwith zipfile.ZipFile("here.zip") as z:\n    z.open("word/document.xml").read()' \
        $'import zipfile\nwith zipfile.ZipFile("here.zip") as z:\n    z.open("word/a.xml").read()\nwith zipfile.ZipFile("here.zip") as z:\n    z.open("word/b.xml").read()' \
        $'import tarfile\nt = tarfile.open("here.tar")\nt.getmember("a/x.txt")\nt.extractfile("a/x.txt").read()' \
        $'import pandas as pd\npd.Series(["a1"]).str.extract(r"(\\d+)")\npd.Series(["a1"]).str.extractall(r"(\\d+)")'
}

@test "python named reads: what writes into an archive, and a wrapper around a file opened to write, is a write" {
    each_code denied \
        $'import zipfile\nz = zipfile.ZipFile("here.zip", "a")\nz.write("t.txt")' \
        $'import zipfile\nzipfile.ZipFile("here.zip", "a").writestr("t.txt", "x")' \
        $'import tarfile\ntarfile.open("here.tar", "a").add("t.txt")' \
        $'import zipfile\nzipfile.ZipFile("here.zip").open("t.txt", "w")' \
        $'import zipfile\nz = zipfile.ZipFile("here.zip")\nz.open("t.txt", mode="w")' \
        $'import pathlib\npathlib.Path("here.zip").open("w")' \
        $'import pathlib, zipfile\nz = zipfile.ZipFile("here.zip")\nz = pathlib.Path("here.zip")\nz.open("w")' \
        $'import pathlib, zipfile\nz = zipfile.ZipFile("here.zip")\ndef put(z):\n    z.open("w")\nlist(map(put, [pathlib.Path("here.zip")]))' \
        $'import io\nio.TextIOWrapper(open("here.csv", "wb"))' \
        $'import io, pathlib\nio.TextIOWrapper(pathlib.Path("here.csv").open("wb"))'
}

@test "python named reads: an archive or a sound opened to write is a write" {
    each_code denied \
        $'import zipfile\nzipfile.ZipFile("here.zip", "w")' \
        $'import zipfile\nzipfile.ZipFile("here.zip", "a")' \
        $'import zipfile\nzipfile.ZipFile("here.zip", mode="x")' \
        $'import zipfile\nzipfile.ZipFile(file="here.zip", mode="w")' \
        $'import tarfile\ntarfile.open("here.tar", mode="w:gz")' \
        $'import tarfile\ntarfile.open(name="here.tar", mode="w")' \
        $'import tarfile\ntarfile.open("here.tar", "w|")' \
        $'import tarfile\ntarfile.open("here.tar", "x:xz")' \
        $'import wave\nwave.open("here.wav", "wb")' \
        $'import wave\nwave.open(f="here.wav", mode="w")'
}

@test "python named reads: a mode the code does not spell is taken to write" {
    each_code denied \
        $'import zipfile\nm = "w"\nzipfile.ZipFile("here.zip", m)' \
        $'import zipfile, sys\nzipfile.ZipFile("here.zip", sys.argv[1])' \
        $'import zipfile\na = ("here.zip", "w")\nzipfile.ZipFile(*a)' \
        $'import zipfile\nk = {"mode": "w"}\nzipfile.ZipFile("here.zip", **k)'
}

@test "python named reads: an archive opened into no folder writes the folder the code runs in" {
    each_code denied \
        $'import zipfile\nzipfile.ZipFile("here.zip").extractall()' \
        $'import zipfile\nz = zipfile.ZipFile("here.zip")\nz.extractall()' \
        $'import zipfile\nwith zipfile.ZipFile("here.zip") as z:\n    z.extractall()' \
        $'import zipfile\nzipfile.ZipFile("here.zip").extract("t.txt")' \
        $'import zipfile\nzipfile.ZipFile("here.zip").extractall(None)' \
        $'import tarfile\ntarfile.open("here.tar").extractall()' \
        $'import tarfile\nt = tarfile.open("here.tar")\nt.extract("a.txt")' \
        $'import shutil\nshutil.unpack_archive("here.zip")' \
        $'from shutil import unpack_archive\nunpack_archive("here.zip", format="zip")' \
        $'import zipfile\nz = zipfile.ZipFile("here.zip")\nzipfile.ZipFile.extractall(z)' \
        $'import zipfile\nz = zipfile.ZipFile("here.zip")\nf = z.extractall\nf()' \
        $'import zipfile\ndef un(z, dest=None):\n    z.extractall(dest)\nun(zipfile.ZipFile("here.zip"))'
}

@test "python named reads: an archive opened into the current folder by any of its spellings writes it" {
    each_code denied \
        $'import zipfile\nzipfile.ZipFile("here.zip").extractall(".")' \
        $'import zipfile\nzipfile.ZipFile("here.zip").extractall(path="./")' \
        $'import zipfile\nd = "."\nzipfile.ZipFile("here.zip").extractall(d)' \
        $'import pathlib, zipfile\nzipfile.ZipFile("here.zip").extractall(pathlib.Path("."))' \
        $'import pathlib, zipfile\nzipfile.ZipFile("here.zip").extractall(pathlib.Path.cwd())' \
        $'import os, zipfile\nzipfile.ZipFile("here.zip").extractall(os.getcwd())' \
        $'import os, zipfile\nzipfile.ZipFile("here.zip").extractall(os.environ["OUT"])' \
        $'import zipfile\nzipfile.ZipFile("here.zip").extract("t.txt", ".")' \
        $'import shutil\nshutil.unpack_archive("here.zip", ".")' \
        $'import zipfile\nzipfile.ZipFile("here.zip").extractall("newdir")' \
        $'import zipfile\nzipfile.ZipFile("here.zip").extractall("new dir")'
}

@test "python named reads: an archive opened into a folder the code names writes that folder and not the current one" {
    each_code denied \
        "import zipfile"$'\n'"zipfile.ZipFile('/nowhere/in.zip').extractall('${OTHER}')" \
        "import zipfile"$'\n'"d = '${OTHER}'"$'\n'"zipfile.ZipFile('/nowhere/in.zip').extractall(path=d)" \
        "import tarfile"$'\n'"tarfile.open('/nowhere/in.tar').extract('a', '${OTHER}')" \
        "import shutil"$'\n'"shutil.unpack_archive('/nowhere/in.zip', '${OTHER}')" \
        "import shutil"$'\n'"shutil.unpack_archive('/nowhere/in.zip', extract_dir='${OTHER}')"
    each_code passed \
        "import zipfile"$'\n'"zipfile.ZipFile('here.zip').extractall('${H}/scratch')" \
        "import shutil"$'\n'"shutil.unpack_archive('/nowhere/in.zip', '${H}/scratch')"
}

@test "python named reads: a file read and saved back under its name is a write" {
    each_code denied \
        $'import openpyxl\nwb = openpyxl.load_workbook("here.xlsx")\nwb.save("here.xlsx")' \
        $'from PIL import Image\nImage.open("here.png").save("here.png")' \
        $'from PIL import Image\nim = Image.open("here.png")\nim.save(im.filename)' \
        $'import pandas as pd\ndf = pd.read_csv("here.csv")\ndf.to_csv("here.csv")' \
        $'from pptx import Presentation\nPresentation("here.pptx").save("here.pptx")' \
        $'import docx\np = "here.docx"\ndocx.Document(p).save(p)'
}

@test "python named reads: a reading call handed the argument with which it may write is still counted" {
    each_code denied \
        $'import numpy as np\nnp.load("here.npy", mmap_mode="r+")' \
        $'import numpy\nnumpy.load("here.npy", "w+")' \
        $'import pandas as pd\npd.read_hdf("here.h5", mode="a")' \
        $'import pandas\npandas.read_hdf("here.h5", "k", "r+")'
}

@test "python named reads: a reading call that may run what the file holds, or write through a statement, is counted" {
    each_code denied \
        $'import pandas as pd\npd.read_pickle("here.pkl")' \
        $'import pandas\npandas.read_pickle("here.pkl")' \
        $'from pandas import read_pickle\nread_pickle("here.pkl")' \
        $'import pandas as pd\npd.read_hdf("here.h5")' \
        $'import pandas\npandas.read_hdf("here.h5")' \
        $'import pandas as pd\npd.read_sql("select 1", "here.db")' \
        $'import pandas\npandas.read_sql_query("select 1", "here.db")' \
        $'import pandas as pd\npd.read_gbq("DELETE FROM t WHERE true", "here.csv")' \
        $'import pandas\npandas.read_gbq("select 1", "here.csv")' \
        "import pandas as pd"$'\n'"pd.read_sql_table(\"${OTHER}/out.csv\", engine)" \
        $'import pandas as pd\npd.read_xml("here.xml", stylesheet="here.xsl")' \
        $'import numpy as np\nnp.load("here.npy", allow_pickle=True)' \
        $'import numpy\nnumpy.load("here.npy", None, True)'
}

@test "python named reads: another thing put under the name of a reading call is not read as it" {
    each_code denied \
        $'import shutil\nZipFile = shutil.copy\nZipFile("a.txt", "here.txt")' \
        $'import shutil\nfrom zipfile import ZipFile\nZipFile = shutil.copy\nZipFile("a.txt", "here.txt")' \
        $'import shutil\npd = shutil\npd.read_csv("here.csv")' \
        $'def ZipFile(p):\n    open(p, "w")\nZipFile("here.txt")' \
        $'import shutil\ndef load(p):\n    shutil.copy("a.txt", p)\nload("here.txt")'
}
