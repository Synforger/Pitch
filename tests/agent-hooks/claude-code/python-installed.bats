#!/usr/bin/env bats
# agent-hooks/claude-code/calls/installed.py — a package's file too large to read runs unread only as its installer left
# it: under a `site-packages` folder, listed by a RECORD there with the sha256 of what it holds, where the command writes
# nothing under that folder, outside every area or inside one the session may read.
# The fixtures are in _internal/area-guard.bash: a client's folder, a personal (public) repository, a throwaway HOME.

load ../../_internal/helpers
load _internal/area-guard

# big <file> <first line>... — the lines given, then harmless lines until the file is past what is read.
big() {
    local file="$1"
    shift
    mkdir -p "$(dirname "${file}")"
    { printf '%s\n' "$@"; yes '# a line of a large module of a package' | head -n 14000; } > "${file}"
}

# record <site-packages> <file under it>... — the rows an installer writes for them.
record() {
    local site="$1" file digest
    shift
    mkdir -p "${site}/frames-1.0.dist-info"
    for file in "$@"; do
        digest="$(openssl dgst -sha256 -binary "${site}/${file}" | base64 | tr '+/' '-_' | tr -d '=')"
        printf '%s,sha256=%s,%s\n' "${file}" "${digest}" "$(wc -c < "${site}/${file}" | tr -d ' ')"
    done > "${site}/frames-1.0.dist-info/RECORD"
}

# installed <site-packages> — a package `frames` with one large module, as installed.
installed() {
    mkdir -p "$1/frames"
    printf 'from . import frame\n' > "$1/frames/__init__.py"
    big "$1/frames/frame.py" 'import os' 'def joined(a, b):' '    return os.path.join(a, b)'
    record "$1" frames/__init__.py frames/frame.py
}

importing() { bash_in "${H}/work" "PYTHONPATH=$1 python3 -c 'import frames'"; }

refused() { denied "$1" || { echo "not refused for '$1': ${output}"; return 1; }; }

setup_site() {
    SITE="${H}/runtime/lib/site-packages"
    mkdir -p "${H}/work"
    installed "${SITE}"
}

@test "python installed: a large file of a package runs unread as it was installed, and its imports are followed" {
    setup_site
    read_case
    importing "${SITE}"
    passed
    # what the large file imports is read as any file is
    big "${SITE}/frames/frame.py" 'from . import leaks'
    printf 'open("%s/out.txt", "w").write("x")\n' "${PERSONAL}" > "${SITE}/frames/leaks.py"
    record "${SITE}" frames/__init__.py frames/frame.py
    importing "${SITE}"
    refused "area-guard"
    [[ "${output}" != *"cannot be read"* ]]
}

@test "python installed: a large file that is not as installed, or is listed nowhere, is refused" {
    setup_site
    printf '#\n' >> "${SITE}/frames/frame.py"
    importing "${SITE}"
    refused "cannot be read"
    record "${SITE}" frames/__init__.py
    importing "${SITE}"
    refused "cannot be read"
    sed -e 's/sha256=/md5=/' -i.bak "${SITE}/frames-1.0.dist-info/RECORD"
    record "${SITE}" frames/__init__.py frames/frame.py
    sed -e 's/sha256=/md5=/' -i.bak "${SITE}/frames-1.0.dist-info/RECORD"
    importing "${SITE}"
    refused "cannot be read"
    rm -r "${SITE}/frames-1.0.dist-info"
    importing "${SITE}"
    refused "cannot be read"
}

@test "python installed: a command that writes under the site-packages it runs a large file from is refused" {
    setup_site
    local run="PYTHONPATH=${SITE} python3 -c 'import frames'" command
    local started="PYTHONPATH=${SITE} python3 -c 'import subprocess; subprocess.run([\"python3\", \"-c\", \"import frames\"])'"
    printf 'echo x > %s/frames/other.py\n' "${SITE}" > "${H}/work/write.sh"
    : > "${H}/work/new.py"
    mkdir -p "${H}/work/more"
    for command in "echo x >> ${SITE}/frames/other.py; ${run}" "echo x >> ${SITE}/frames-1.0.dist-info/RECORD && ${run}" \
        "cp ${H}/work/new.py ${SITE}/frames/other.py && ${run}" "cp -R ${H}/work/more ${SITE}/ && ${run}" \
        "echo x >> ${SITE}/frames/other.py; ${started}" "bash write.sh && ${run}" "PYTHONPATH=${SITE} python3 -c 'open(\"${SITE}/x.py\", \"w\"); import frames'"; do
        bash_in "${H}/work" "${command}"
        denied || { echo "not refused: ${command}: ${output}"; return 1; }
    done
    for command in "${run}" "${started}"; do
        bash_in "${H}/work" "echo x > ${H}/work/out.txt; ${command}"
        passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
}

@test "python installed: a large file of one's own code, through a link, or inside an area is refused" {
    setup_site
    big "${H}/work/own.py" 'VALUE = 1'
    mkdir -p "${H}/work/own-1.0.dist-info"
    record "${H}/work" own.py
    bash_in "${H}/work" "python3 -c 'import own'"
    refused "cannot be read"
    mv "${SITE}/frames/frame.py" "${H}/work/frame.py"
    ln -s "${H}/work/frame.py" "${SITE}/frames/frame.py"
    importing "${SITE}"
    refused "cannot be read"
    installed "${CASE}/runtime/site-packages"
    importing "${CASE}/runtime/site-packages"
    refused "cannot be read"
    installed "${GUARD_CONFIG_DIR}/site-packages"
    importing "${GUARD_CONFIG_DIR}/site-packages"
    refused "cannot be read"
}

@test "python installed: inside an area, a large file as installed runs for a session that may read there, and for no other" {
    setup_site
    local site="${CASE}/runtime/site-packages"
    installed "${site}"
    # a session told of no work folder, and one that works outside the area
    importing "${site}"
    refused "it lies inside a boundary"
    GUARD_WORK_FOLDER="${PERSONAL}" importing "${site}"
    denied
    unmarked
    # one that works in the area runs it, and has read inside the area by that
    export GUARD_WORK_FOLDER="${CASE}"
    importing "${site}"
    passed
    jq -e '.areas | index("client")' "${AREA_GUARD_STATE}/s1.json"
    write_to "${PERSONAL}/a.py"
    denied
}

@test "python installed: inside the session's own area, a large file is held to what one outside every area is" {
    setup_site
    local site="${CASE}/runtime/site-packages" run
    export GUARD_WORK_FOLDER="${CASE}"
    installed "${site}"
    run="PYTHONPATH=${site} python3 -c 'import frames'"
    bash_in "${H}/work" "echo x >> ${site}/frames/other.py; ${run}"
    refused "writes under its site-packages"
    big "${site}/frames/frame.py" 'FLAG = "--no-verify"'
    record "${site}" frames/__init__.py frames/frame.py
    importing "${site}"
    refused "which the guard keeps"
    installed "${site}"
    printf '#\n' >> "${site}/frames/frame.py"
    importing "${site}"
    refused "cannot be read"
}

# spelling <line> — the large module holds the line, as installed.
spelling() {
    big "${SITE}/frames/frame.py" "$@"
    record "${SITE}" frames/__init__.py frames/frame.py
    importing "${SITE}"
}

@test "python installed: a large file that spells what the guard keeps is refused and says which" {
    setup_site
    printf '~/vaulted/key.txt\n' > "${GUARD_CONFIG_DIR}/closed.txt"
    local spelled
    for spelled in "${GUARD_CONFIG_DIR}/areas.txt" 'git commit --no-verify' 'core.hookspath' 'GIT_CONFIG_GLOBAL=/x' \
        'SKIP=lint git commit' '~/.claude/projects/a' '.claude-work' "${H}/vaulted/key.txt" 'record-copies' \
        'jsonl_bindings.json'; do
        spelling "# ${spelled}"
        denied "it spells" || { echo "passed with '${spelled}': ${output}"; return 1; }
        [[ "${output}" != *"of a boundary"* ]]
    done
}

@test "python installed: a boundary's folder or name in a large file is refused by its kind and line, never by name" {
    setup_site
    local spelled
    for spelled in '~/org/clients/acme/x' 'org/clients/acme' "${H}/org" 'x = "../acme"' 'x = "acme/data"' \
        'join("repos", "acme")' "join('repos', 'Acme')"; do
        spelling "${spelled}"
        denied "the name or folder of a boundary (line 1)" || { echo "passed with '${spelled}': ${output}"; return 1; }
        [[ "${output}" != *[Aa]cme* ]] || { echo "named in: ${output}"; return 1; }
    done
}

@test "python installed: a word of prose that is a boundary's folder name, and words near what is kept, pass" {
    setup_site
    spelling '# read_csv(path, skiprows=1, na_skip=True) in the organization, see pandas.pydata.org/docs' \
        '# the acme of the org chart, "the acme run", .claudex, acme-like/x, an unverified --no-verbose'
    passed
}
