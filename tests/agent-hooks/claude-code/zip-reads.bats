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

@test "zip reads: a part of the entries, and a flag of one that only decides what is printed, write nothing" {
    each_code passed \
        $'import zipfile\nz = zipfile.ZipFile("here.zip")\nfor i in z.infolist()[:6]:\n    print("a" if i.flag_bits else "b")' \
        $'import zipfile\nz = zipfile.ZipFile("here.zip")\nfor i in z.infolist()[:6]:\n    print(i.filename if not i.flag_bits else i.filename)' \
        $'import zipfile\nz = zipfile.ZipFile("here.zip")\nfor i in z.infolist()[:6]:\n    print(i.filename or i.flag_bits)' \
        $'import zipfile\nz = zipfile.ZipFile("here.zip")\nfor i in z.infolist()[:6]:\n    print(i.filename if not i.flag_bits & 0x800 else i.filename)' \
        $'import zipfile\nz = zipfile.ZipFile("here.zip")\nfor i in z.infolist()[:6]:\n    print(i.filename, i.flag_bits)'
    each_code denied \
        $'import zipfile\nz = zipfile.ZipFile("here.zip")\nfor i in z.infolist()[:6]:\n    open(i.filename if i.flag_bits else "b", "w")' \
        $'import zipfile\nz = zipfile.ZipFile("here.zip")\nfor i in z.infolist()[:6]:\n    open(i.filename or "b", "w")' \
        $'import zipfile\nz = zipfile.ZipFile("here.zip")\nfor i in z.infolist()[:6]:\n    z.extract(i if i.flag_bits else i.filename)'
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

@test "zip reads: an option that writes beside zip's test makes the call a write of what it names" {
    each_command passed 'zip -T -q -v here.zip' 'zip -rT here.zip' 'zip -r -T here.zip' 'zip -T -b /tmp here.zip' \
        'zip -sfT here.zip' 'zip -T -P word here.zip'
    each_command denied \
        'zip -fT here.zip' 'zip -uT here.zip' 'zip -T --freshen here.zip' 'zip -AT here.zip' 'zip -JT here.zip' \
        'zip -zT here.zip' 'zip -cT here.zip' 'zip -oT here.zip' 'echo a | zip -T here.zip -@' \
        'echo a | zip -r -T here.zip -@' "cd ${CASE} && zip -T in.zip --out ${TOOL}/new.zip" \
        "cd ${CASE} && zip -T in.zip --out=${TOOL}/new.zip" "cd ${CASE} && zip -fT ${TOOL}/here.zip"
}

@test "zip reads: a value taken by one of zip's options run together is not read as the archive" {
    each_command denied \
        "cd ${CASE} && zip -rP word ${TOOL}/new.zip ." "cd ${CASE} && zip -rTP word ${TOOL}/new.zip ." \
        "cd ${CASE} && zip -qb /tmp ${TOOL}/new.zip ." "cd ${CASE} && zip -qtt 010199 ${TOOL}/new.zip ." \
        "cd ${CASE} && zip -r -s 1m ${TOOL}/new.zip ." "cd ${CASE} && zip -r -ds 1m ${TOOL}/new.zip ." \
        "cd ${CASE} && zip -db ${TOOL}/new.zip memo.md" "cd ${CASE} && zip -fz ${TOOL}/new.zip memo.md" \
        "cd ${CASE} && zip in.zip --out ${TOOL}/new.zip" "cd ${CASE} && zip in.zip --out=${TOOL}/new.zip" \
        "cd ${CASE} && zip -qO ${TOOL}/new.zip in.zip" "cd ${CASE} && zip -9qO ${TOOL}/new.zip in.zip" \
        "cd ${CASE} && zip -qO${TOOL}/new.zip in.zip" "cd ${CASE} && zip -qO=${TOOL}/new.zip in.zip" \
        "cd ${CASE} && zip -O=${TOOL}/new.zip in.zip" "cd ${CASE} && zip -lf=${TOOL}/log.txt x.zip memo.md"
    each_command passed "cd ${CASE} && zip -rP word new.zip ." "cd ${CASE} && zip -qb /tmp new.zip ." \
        "cd ${CASE} && zip -r -s 1m new.zip ." "cd ${CASE} && zip ${TOOL}/here.zip --out new.zip" \
        "cd ${CASE} && zip -qO new.zip ${TOOL}/here.zip" "cd ${CASE} && zip ${TOOL}/here.zip -Onew.zip"
}

@test "zip reads: the archive zip writes is found past a shortened option, a list closed with @ and a value spelled as an option" {
    each_command denied \
        "cd ${CASE} && zip in.zip --outp ${TOOL}/new.zip" "cd ${CASE} && zip in.zip --ou=${TOOL}/new.zip" \
        "cd ${CASE} && zip -r -x a b @ ${TOOL}/new.zip ." "cd ${CASE} && zip -P -sf ${TOOL}/new.zip memo.md"
    each_command passed "cd ${CASE} && zip -r -x a b @ new.zip ." "cd ${CASE} && zip -P -sf new.zip memo.md" \
        "cd ${CASE} && zip ${TOOL}/here.zip --outp new.zip" "zip -sf here.zip" "cd ${CASE} && zip -r new.zip . -x a b"
}

# zip's manual on -sf: it shows the files and exits, and "if the option is negated, -sf-, output only to an open log
# file". The log is judged by the option that names it.
@test "zip reads: showing the files with the screen turned off writes no archive either, only the log it names" {
    each_command passed "cd ${CASE} && zip -sf- ${TOOL}/here.zip memo.md" "cd ${CASE} && zip -rsf- ${TOOL}/here.zip ." \
        "cd ${CASE} && zip ${TOOL}/here.zip memo.md -sf-" "cd ${CASE} && zip -rsf ${TOOL}/here.zip ."
    each_command denied "cd ${CASE} && zip -sf- -lf ${TOOL}/log.txt x.zip memo.md"
}

@test "zip reads: the value of a shortened option is not read as the archive, whatever it is spelled as" {
    each_command denied "cd ${CASE} && zip --pass word ${TOOL}/new.zip memo.md" \
        "cd ${CASE} && zip --pass -rsf ${TOOL}/new.zip memo.md" "cd ${CASE} && zip --suff .gz ${TOOL}/new.zip memo.md"
    each_command passed "cd ${CASE} && zip --pass word new.zip memo.md" "cd ${CASE} && zip -r new.zip . --excl a"
}

@test "zip reads: the log zip writes, the folder it builds in and the command it tests with are judged too" {
    each_command denied \
        "cd ${CASE} && zip -lf ${TOOL}/log.txt x.zip memo.md" "cd ${CASE} && zip -qlf ${TOOL}/log.txt x.zip memo.md" \
        "cd ${CASE} && zip --logfile-path ${TOOL}/log.txt x.zip memo.md" "cd ${CASE} && zip -b ${TOOL} x.zip memo.md" \
        "cd ${CASE} && zip -qb ${TOOL} x.zip memo.md" "cd ${CASE} && zip -T -TT 'touch ${TOOL}/new.txt' x.zip"
    each_command passed "cd ${CASE} && zip -lf log.txt x.zip memo.md" "cd ${CASE} && zip -qb /tmp x.zip memo.md" \
        "cd ${CASE} && zip -T -TT 'unzip -tqq' x.zip"
}

@test "zip reads: XML read out of what a zip holds is no write, and a path taken from it still is one" {
    each_code passed \
        $'import zipfile\nimport xml.etree.ElementTree as ET\nz = zipfile.ZipFile("here.zip")\nfor n in z.namelist():\n    ET.fromstring(z.read(n))' \
        $'import zipfile\nfrom xml.etree.ElementTree import XML, fromstringlist\nwith zipfile.ZipFile("here.zip") as z:\n    XML(z.read("a.xml"))\n    fromstringlist([z.read("b.xml")])' \
        $'import zipfile\nfrom xml.dom.minidom import parseString\nwith zipfile.ZipFile("here.zip") as z:\n    print(parseString(z.read("a.xml")).toprettyxml())'
    each_code denied \
        $'import zipfile\nimport xml.etree.ElementTree as ET\nz = zipfile.ZipFile("here.zip")\nopen(ET.fromstring(z.read("a.xml")).get("to"), "w")' \
        $'import zipfile, shutil\nimport xml.etree.ElementTree as ET\nz = zipfile.ZipFile("here.zip")\nshutil.rmtree(ET.fromstring(z.read("a.xml")).text)' \
        $'import xml.etree.ElementTree as ET\nET.ElementTree(ET.fromstring("<a/>")).write("out.xml")' \
        $'import xml.etree.ElementTree as ET\nET.parse("in.xml").write("out.xml")' \
        $'import xml.etree.ElementTree as ET\nclass P:\n    def feed(self, d):\n        open(d, "w")\n    def close(self):\n        return 1\nET.fromstring("out.txt", parser=P())' \
        $'import xml.etree.ElementTree as ET\nclass P:\n    def feed(self, d):\n        open(d, "w")\n    def close(self):\n        return 1\nET.XML("out.txt", P())' \
        $'import xml.etree.ElementTree as ET\nclass P:\n    def feed(self, d):\n        open(d, "w")\n    def close(self):\n        return 1\nET.fromstringlist(["out.txt"], P())' \
        $'import xml.etree.ElementTree as ET\nclass P:\n    def feed(self, d):\n        open(d, "w")\n    def close(self):\n        return 1\nf = ET.fromstring\nf("out.txt", parser=P())' \
        $'import xml.etree.ElementTree as ET\nclass P:\n    def feed(self, d):\n        open(d, "w")\n    def close(self):\n        return 1\nET.fromstring(*["out.txt", P()])' \
        $'import xml.etree.ElementTree as ET\nclass T:\n    def start(self, tag, a):\n        open(tag, "w")\n    def close(self):\n        return 1\nET.fromstring("<o/>", parser=ET.XMLParser(target=T()))'
}

@test "zip reads: an XML tree writes the file its write is handed" {
    local tree='import xml.etree.ElementTree as ET'
    each_code denied \
        "${tree}"$'\nET.ElementTree(ET.Element("a")).write("out.xml")' \
        "${tree}"$'\nt = ET.parse("here.zip")\nt.write("out.xml")' \
        $'from xml.etree import ElementTree\nElementTree.parse("a").write(file_or_filename="out.xml")'
    each_code passed \
        "${tree}"$'\nprint(ET.fromstring("<a/>").tag)' \
        "${tree}"$'\nET.ElementTree(ET.Element("a")).write("'"${CASE}"$'/out.xml")'
}

@test "zip reads: a function of the code that only reads, mapped over values shown to be data, is no write" {
    each_code passed \
        $'def size(p):\n    return len(open(p).read())\nprint(list(map(size, ["here.zip"])))' \
        $'def wanted(p):\n    return p.endswith(".zip")\nnames = ["here.zip", "a.txt"]\nprint(list(filter(wanted, names)))' \
        $'import glob\ndef size(p):\n    return len(open(p).read())\nprint(list(map(size, sorted(glob.glob("*.txt")))))' \
        $'def size(p):\n    return len(open(p).read())\nprint(list(map(size, open("list.txt").read().splitlines())))'
    each_code denied \
        $'def put(p):\n    open(p, "w")\ndef run(k):\n    return sorted(["out.txt"], key=k)\nfs = [put]\nlist(map(run, fs))' \
        $'def put(p):\n    open(p, "w")\ndef run(k):\n    return sorted(["out.txt"], key=k)\nfs = []\nfs.append(put)\nlist(map(run, fs))' \
        $'def run(k):\n    return sorted(["out.txt"], key=k)\nfs = [lambda p: open(p, "w")]\nlist(map(run, fs))' \
        $'class C:\n    def __call__(self, p):\n        open(p, "w")\ndef run(k):\n    return sorted(["out.txt"], key=k)\nlist(map(run, [C()]))' \
        $'import operator, pathlib\ndef run(k):\n    return sorted([pathlib.Path("out.txt")], key=k)\nlist(map(run, [operator.methodcaller("touch")]))' \
        $'import operator, pathlib\ndef run(k):\n    return sorted([pathlib.Path("out.txt")], key=k)\nks = [operator.methodcaller("unlink")]\nlist(map(run, ks))' \
        $'def put(p):\n    open(p, "w")\ndef run(k):\n    return sorted(["out.txt"], key=k)\ndef go(fs=[put]):\n    list(map(run, fs))\ngo()\ngo(["a"])' \
        $'def put(p):\n    open(p, "w")\ndef run(k):\n    return sorted(["out.txt"], key=k)\ndef range(x):\n    return [put]\nlist(map(run, range(1)))' \
        $'import operator, pathlib\nk = operator.methodcaller("touch")\ndef run(p):\n    return sorted([pathlib.Path(p)], key=k)\nlist(map(run, ["out.txt"]))' \
        $'import functools, operator, pathlib\nk = operator.methodcaller("unlink")\ndef run(p):\n    return functools.reduce(k, [pathlib.Path(p), 0])\nlist(map(run, ["out.txt"]))' \
        $'def put(p):\n    return len(open(p, "w").read())\nprint(list(map(put, ["out.txt"])))' \
        $'def same(p):\n    return p\nfor p in map(same, ["out.txt"]):\n    open(p, "w")' \
        $'def where(p):\n    return "out.txt"\nopen(list(map(where, [1]))[0], "w")' \
        $'def run(k):\n    return sorted(["out.txt"], key=k)\nlist(map(run, [open]))' \
        $'def f(a):\n    return open(*a)\nlist(map(f, [("out.txt", "w")]))' \
        $'def f(a):\n    return open(**a)\nlist(map(f, [dict(file="out.txt", mode="w")]))' \
        $'import operator, pathlib\ndef f(p, k=operator.methodcaller("touch")):\n    return sorted([pathlib.Path(p)], key=k)\nlist(map(f, ["out.txt"]))' \
        $'def put(q):\n    open(q, "w")\ndef f(p, *, k=put):\n    return sorted([p], key=k)\nlist(map(f, ["out.txt"]))' \
        $'import operator, pathlib\nks = {"a": operator.methodcaller("touch")}\ndef f(p):\n    return sorted([pathlib.Path(p)], key=ks.get("a"))\nlist(map(f, ["out.txt"]))' \
        $'def put(p):\n    open(p, "w")\ndef run(k):\n    return sorted(["out.txt"], key=k)\nlist(map(run, [put]))' \
        $'import pathlib\ndef run(f):\n    return f()\nlist(map(run, [pathlib.Path("out.txt").unlink]))' \
        $'out = []\ndef keep(p):\n    return out.append(p)\nlist(map(keep, ["out.txt"]))\nopen(out[0], "w")'
}

# Under `tell` a write read out of code runs and is looked at afterwards, so a read the guard took for a write stops
# nothing there.
@test "zip reads: under tell, what a zip holds handed to a call the guard does not know is stopped nowhere" {
    printf 'tell\n' > "${GUARD_CONFIG_DIR}/hand-writes.txt"
    each_code passed \
        $'import zipfile\nimport xml.etree.ElementTree as ET\nz = zipfile.ZipFile("here.zip")\nfor n in z.namelist():\n    ET.parse(z.open(n))' \
        $'import zipfile\ndef size(p):\n    with open(p) as h:\n        return len(h.read())\nprint(list(map(size, ["here.zip"])))'
}
