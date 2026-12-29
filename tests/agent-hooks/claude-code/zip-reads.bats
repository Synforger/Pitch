#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard.py (programs/unzip.toml, code_writes/handed_values.py) — listing, testing or
# printing what a zip holds is no write, in the shell or in Python; opening it into a folder or writing what was
# taken out of it to a file still is.
#
# A throwaway HOME holds a company folder with a client inside it and a public repository. The session has read
# the client's folder, so it may not write the repository; it works in it.

load ../../_internal/helpers
load _internal/verdicts

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"

setup() {
    setup_words
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    CASE="${H}/org/clients/acme"
    TOOL="${H}/repos/tool"
    mkdir -p "${CASE}" "${TOOL}" "${GUARD_CONFIG_DIR}"
    export HOME="${H}"
    export AREA_GUARD_STATE="${H}/state"
    export AGENT_PLATFORM_ROOT="${H}/platform"
    export GUARD_CORPUS_MAX_AGE=0
    unset CLAUDE_CONFIG_DIR TMUX TMUX_PANE
    printf '%s\n' 'company ~/org' 'client  ~/org/clients/acme' > "${GUARD_CONFIG_DIR}/areas.txt"
    printf '%s\n' '* outside' > "${GUARD_CONFIG_DIR}/destinations.txt"
    seed_visibility me/public-tool public
    git init -q "${TOOL}"
    git -C "${TOOL}" remote add origin git@github.com:me/public-tool.git
    printf 'x\n' > "${TOOL}/here.zip"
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

# each_command <passed|denied> <command>... — each is a shell command run in the repository.
each_command() {
    local verdict="$1" command wrong=0
    shift
    for command in "$@"; do
        call Bash command "cd ${TOOL} && ${command}" "${TOOL}"
        "${verdict}" || { echo "not ${verdict}: ${command}"; wrong=1; }
    done
    [ "${wrong}" -eq 0 ]
}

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

@test "zip reads: unzip that lists, tests or prints what an archive holds is no write" {
    each_command passed \
        'unzip -Z1 here.zip' 'unzip -Z2 here.zip' 'unzip -Z -1 here.zip' 'unzip -Zl here.zip' \
        'unzip -l here.zip' 'unzip -lq here.zip' 'unzip -v here.zip' 'unzip -t here.zip' 'unzip -p here.zip a.txt' \
        'unzip -c here.zip' 'unzip -qc here.zip a.txt' 'zipinfo -1 here.zip'
}

@test "zip reads: unzip that opens an archive into a folder, or whose listing goes into a file, is a write" {
    each_command denied \
        'unzip here.zip' 'unzip -qq here.zip' 'unzip -o here.zip' 'unzip -d out here.zip' \
        'unzip here.zip -d out' 'unzip -c here.zip > out.txt' 'unzip -p here.zip a.txt > out.txt' \
        'unzip -Z1 here.zip > list.txt' 'unzip -c here.zip | tee out.txt' 'unzip -C here.zip' 'unzip -qn here.zip'
}

@test "zip reads: a letter in the folder or the password joined to its option makes no listing of an extraction" {
    each_command denied \
        'unzip -dcache here.zip' 'unzip -dsrc here.zip' 'unzip -dlib here.zip' 'unzip -dout here.zip' \
        'unzip -qdtmp here.zip' 'unzip -Pctl here.zip' 'unzip -qqPvalue here.zip'
}

@test "zip reads: the names a zip holds, handed to the code's own functions, are no file it writes" {
    each_code passed \
        $'import zipfile\ndef text(z, n):\n    with z.open(n) as h:\n        return h.read()\nz = zipfile.ZipFile("here.zip")\nfor n in z.namelist():\n    text(z, n)' \
        $'import zipfile\ndef text(zf, name):\n    return zf.open(name).read()\nwith zipfile.ZipFile("here.zip") as z:\n    text(z, "word/document.xml")\n    text(z, "word/styles.xml")' \
        $'import io, zipfile\ndef text(z, n):\n    return io.TextIOWrapper(z.open(n), encoding="utf-8").read()\nwith zipfile.ZipFile("here.zip") as z:\n    for n in z.namelist():\n        text(z, n)' \
        $'import zipfile\ndef show(n):\n    print(n)\nwith zipfile.ZipFile("here.zip") as z:\n    for i in z.infolist():\n        show(i.filename)' \
        $'import zipfile\ndef show(name, size):\n    print(name, size)\nwith zipfile.ZipFile("here.zip") as z:\n    for i in z.infolist():\n        show(i.filename, i.file_size)' \
        $'import zipfile\nz = zipfile.ZipFile("here.zip")\nprint({i.filename: i.file_size for i in z.infolist()})' \
        $'import zipfile\nz = zipfile.ZipFile("here.zip")\ndef size(n):\n    return len(z.read(n))\nprint(list(map(size, z.namelist())))' \
        $'import zipfile\nz = zipfile.ZipFile("here.zip")\ndef wanted(n):\n    return n.endswith(".xml")\nfor n in filter(wanted, z.namelist()):\n    print(z.read(n)[:80])'
}

@test "zip reads: what is taken out of a zip and written to a file is a write" {
    each_code denied \
        $'import zipfile\ndef dump(z, n):\n    open(n, "wb").write(z.read(n))\nz = zipfile.ZipFile("here.zip")\nfor n in z.namelist():\n    dump(z, n)' \
        $'import zipfile\ndef dump(z, n):\n    with z.open(n) as s, open("out.bin", "wb") as d:\n        d.write(s.read())\nz = zipfile.ZipFile("here.zip")\nfor n in z.namelist():\n    dump(z, n)' \
        $'import zipfile\ndef dump(z, n):\n    z.extract(n)\nz = zipfile.ZipFile("here.zip")\nfor n in z.namelist():\n    dump(z, n)' \
        $'import zipfile\nwith zipfile.ZipFile("here.zip") as z:\n    z.extractall()'
}

@test "zip reads: a file written under a name a zip holds is a write" {
    each_code denied \
        $'import zipfile\nz = zipfile.ZipFile("here.zip")\nlist(map(z.extract, z.namelist()))' \
        $'import zipfile\ndef put(n):\n    open(n, "w").close()\nz = zipfile.ZipFile("here.zip")\nlist(map(put, z.namelist()))' \
        $'import pathlib, zipfile\ndef put(n):\n    pathlib.Path(n).write_text("x")\nwith zipfile.ZipFile("here.zip") as z:\n    for i in z.infolist():\n        put(i.filename)' \
        $'import zipfile\nwith zipfile.ZipFile("here.zip") as z:\n    for i in z.infolist():\n        open(i.filename, "w")' \
        $'import shutil, zipfile\nwith zipfile.ZipFile("here.zip") as z:\n    for i in z.infolist():\n        shutil.copy("here.zip", i.filename)'
}

@test "zip reads: the same attribute of anything but a zip's entry is read as before" {
    each_code denied \
        $'import argparse\np = argparse.ArgumentParser()\np.add_argument("--filename", default="out.txt")\nargs = p.parse_args()\nopen(args.filename, "w")' \
        $'import argparse\ndef put(n):\n    open(n, "w")\np = argparse.ArgumentParser()\np.add_argument("--filename", default="out.txt")\nargs = p.parse_args()\nput(args.filename)' \
        $'import zipfile\ndef put(n):\n    n()\nz = zipfile.ZipFile("here.zip")\ni = z.getinfo("a")\ni = open("out.txt", "w")\nput(i.filename)'
}

@test "zip reads: a function run on what a zip lists is read through where it may write or keep the names" {
    each_code denied \
        $'import zipfile\nz = zipfile.ZipFile("here.zip")\ndef same(n):\n    return n\nfor n in filter(same, z.namelist()):\n    open(n, "w")' \
        $'import zipfile\nz = zipfile.ZipFile("here.zip")\nout = []\ndef keep(n):\n    return out.append(n)\nlist(map(keep, z.namelist()))\nopen(out[0], "w")' \
        $'import zipfile\nz = zipfile.ZipFile("here.zip")\ndef take(n):\n    return z.extract(n)\nlist(map(take, z.namelist()))' \
        $'import zipfile\nz = zipfile.ZipFile("here.zip")\ndef put(n):\n    open(n, "w")\ndef take(n):\n    return sorted([n], key=put)\nlist(map(take, z.namelist()))' \
        $'import zipfile\nz = zipfile.ZipFile("here.zip")\ndef take(n):\n    open(n, "w")\nclass C:\n    def take(self):\n        return 1\nlist(map(take, z.namelist()))' \
        $'import zipfile\nz = zipfile.ZipFile("here.zip")\ndef take(n):\n    return open(n, "w")\nlist(filter(take, z.namelist()))'
}

@test "zip reads: a name's .open() is a zip's only where every value it may hold is one" {
    each_code denied \
        $'import pathlib\ndef put(p, m):\n    p.open(m)\nput(pathlib.Path("out.txt"), "w")' \
        $'import pathlib, zipfile\ndef put(p, m):\n    p.open(m)\nput(zipfile.ZipFile("here.zip"), "a.txt")\nput(pathlib.Path("out.txt"), "w")' \
        $'import pathlib, zipfile\ndef put(p, m):\n    p.open(m)\nput(zipfile.ZipFile("here.zip"), "a.txt")\nlist(map(put, [pathlib.Path("out.txt")], ["w"]))' \
        $'import pathlib, zipfile\ndef put(m, p=pathlib.Path("out.txt")):\n    p.open(m)\nput("a.txt", zipfile.ZipFile("here.zip"))\nput("w")' \
        $'import pathlib, zipfile\ndef put(p, m):\n    p.open(m)\nput(zipfile.ZipFile("here.zip"), "a.txt")\nother = put\nother(pathlib.Path("out.txt"), "w")' \
        $'import pathlib, zipfile\ndef put(p, m):\n    p = pathlib.Path("out.txt") if m else p\n    p.open(m)\nput(zipfile.ZipFile("here.zip"), "w")' \
        $'import zipfile\ndef put(z, n):\n    z.open(n, "w")\nwith zipfile.ZipFile("here.zip") as z:\n    put(z, "a.txt")'
}

@test "zip reads: zip testing what it just wrote is a write of the archive, testing alone is not" {
    each_command passed 'zip -T here.zip' 'zip -qT here.zip' 'zip -sf here.zip'
    each_command denied 'zip -rT new.zip .' 'zip -T new.zip here.zip' 'zip -qrT new.zip .' 'zip new.zip here.zip -T'
}

# Under `tell` a write read out of code runs and is looked at afterwards, so a read the guard took for a write stops
# nothing there.
@test "zip reads: under tell, what a zip holds handed to a call the guard does not know is stopped nowhere" {
    printf 'tell\n' > "${GUARD_CONFIG_DIR}/hand-writes.txt"
    each_code passed \
        $'import zipfile\nimport xml.etree.ElementTree as ET\nz = zipfile.ZipFile("here.zip")\nfor n in z.namelist():\n    ET.fromstring(z.read(n))' \
        $'import zipfile\ndef size(p):\n    return len(open(p).read())\nprint(list(map(size, ["here.zip"])))'
}
