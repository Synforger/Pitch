#!/usr/bin/env bats
# agent-hooks/claude-code/handed_gate.py + handed_contents.py — a program, a packed file or an app
# bundle handed to people under a `copies` line: its documents are compared in full, the rest for the
# names and identifiers of other boundaries alone.

load ../../_internal/helpers
load _internal/handed_fixture

setup() {
    handed_home
    recipients
    OUT="${H}/org/clients/beta/handout"
    W="${H}/repos/tool"
}

# both <what> <path> — whether the copy of <path> into beta's folder and the check after it agree on <what>
both() {
    bash_call "cp -R $2 ${OUT}/"
    case "$1" in
        passes) passed || { echo "before: ${output}"; return 1; } ;;
        *) denied "$1" || { echo "before: ${output}"; return 1; } ;;
    esac
    cp -R "${W}/$2" "${OUT}/"
    GUARD_HANDED_SETTLE_S=0 after
    case "$1" in
        passes) [[ "${output}" != *'"decision"'* ]] || { echo "after: ${output}"; return 1; } ;;
        *) reported && [[ "${output}" == *"$1"* ]] || { echo "after: ${output}"; return 1; } ;;
    esac
}

@test "handed packed: an app naming another client is stopped, one that names none passes and says how it was looked at" {
    app "${W}/bad/App.app" "a build made for acme"
    app "${W}/good/App.app" "a build of its own"
    both "it carries a name of a boundary other than the one it is handed to" bad/App.app
    unnamed
    rm -rf "${OUT:?}"/*
    both passes good/App.app
    [[ "${output}" == *"only names and part numbers were looked for"* ]]
}

@test "handed packed: a document of another client inside an app is stopped, its text in the program's own files is not" {
    app "${W}/code/App.app" "a build of its own"
    printf '{"label": "%s"}\n' "${ACME_TEXT}" > "${W}/code/App.app/Contents/Resources/strings.json"
    both passes code/App.app
    rm -rf "${OUT:?}"/*
    app "${W}/doc/App.app" "a build of its own"
    deck "${W}/doc/App.app/Contents/Resources/guide.pptx" "${ACME_TEXT}"
    both "a boundary other than the one it is handed to, on line " doc/App.app
    unnamed
}

@test "handed packed: a program is read for another client's part numbers, wide strings and all, and a folder of the name alone is no app" {
    program "${W}/tool" "part AC-1234"
    both "it carries an identifier of a boundary" tool
    rm -rf "${OUT:?}"/*
    { printf 'MZ\0\0'; printf 'AC-5678' | sed 's/./&\x00/g'; } > "${W}/tool.exe"
    both "it carries an identifier of a boundary" tool.exe
    rm -rf "${OUT:?}"/*
    mkdir -p "${W}/notes.app" && printf '%s\n' "${ACME_TEXT}" > "${W}/notes.app/list.json"
    both "a boundary other than the one it is handed to, on line " notes.app
}

@test "handed packed: a phrase that spans the strings beside a name lets that place through, and no other" {
    named() { { printf '\317\372\355\376\0\0\0\0'; printf '%s\0\0' "$@"; } > "${W}/lib.dylib"; }
    named "1.2.840" "acme" "1.2.841"
    both "it carries a name of a boundary other than the one it is handed to" lib.dylib
    rm -rf "${OUT:?}"/*
    printf '1.2.840 acme 1.2.841\n' > "${GUARD_CONFIG_DIR}/allow.txt"
    both passes lib.dylib
    rm -rf "${OUT:?}"/*
    named "1.2.840" "acme" "1.2.841" "a build" "acme" "for the bench"
    both "it carries a name of a boundary other than the one it is handed to" lib.dylib
}

@test "handed packed: a tar.gz is opened: its names are looked for, its documents compared, and a clean one passes" {
    mkdir -p "${W}/clean" "${W}/named" "${W}/doc"
    printf '#!/bin/sh\necho "%s"\n' "${ACME_TEXT}" > "${W}/clean/run.sh"
    printf 'for acme\n' > "${W}/named/run.sh"
    printf '%s\n' "${ACME_TEXT}" > "${W}/doc/readme.md"
    program "${W}/clean/tool" "a build of its own"
    for kind in clean named doc; do tar -czf "${W}/${kind}.tar.gz" -C "${W}/${kind}" .; done
    both passes clean.tar.gz
    rm -rf "${OUT:?}"/*
    both "it carries a name of a boundary" named.tar.gz
    rm -rf "${OUT:?}"/*
    both "a boundary other than the one it is handed to, on line " doc.tar.gz
}

# refused_as_documents <path>... — each is stopped for the document text in it, before and after.
refused_as_documents() {
    local one
    for one in "$@"; do
        both "a boundary other than the one it is handed to, on line " "${one}" || { echo "at: ${one}"; return 1; }
        rm -rf "${OUT:?}"/*
    done
}

# data <path> — a file that is text and no document, holding acme's.
data() {
    mkdir -p "$(dirname "$1")"
    printf '{"label": "%s"}\n' "${ACME_TEXT}" > "$1"
}

@test "handed packed: a tar or a .gz that holds no program is read file by file, as each would be alone" {
    data "${W}/files/data.json"
    tar -czf "${W}/data.tar.gz" -C "${W}/files" .
    gzip -c "${W}/files/data.json" > "${W}/data.json.gz"
    refused_as_documents data.tar.gz data.json.gz
    mkdir -p "${W}/binary" && printf '\0\1\2 data of its own' > "${W}/binary/run.dat"
    tar -czf "${W}/binary.tar.gz" -C "${W}/binary" .
    both "cannot be scanned" binary.tar.gz
}

@test "handed packed: a wheel or a bundle folder that holds no program is read file by file too" {
    data "${W}/files/notes.rst"
    mk_zip "${W}/notes.whl" "${W}/files"
    data "${W}/res.bundle/data.json"
    printf '<plist/>\n' > "${W}/res.bundle/Info.plist"
    mk_zip "${W}/bundle.zip" "${W}"
    refused_as_documents notes.whl res.bundle bundle.zip
}

@test "handed packed: a name alone makes no program: an empty .so, or text named like one, changes nothing" {
    data "${W}/empty/data.json"
    mkdir -p "${W}/empty/lib" && : > "${W}/empty/lib/x.so"
    mk_zip "${W}/empty.zip" "${W}/empty"
    data "${W}/named/lib/x.dll"
    mk_zip "${W}/named.zip" "${W}/named"
    refused_as_documents empty.zip named.zip
}

@test "handed packed: a tar or a wheel that holds a program is one distribution" {
    data "${W}/files/strings.json"
    program "${W}/files/tool" "a build of its own"
    tar -czf "${W}/dist.tar.gz" -C "${W}/files" .
    mk_zip "${W}/dist.whl" "${W}/files"
    both passes dist.tar.gz
    rm -rf "${OUT:?}"/*
    both passes dist.whl
}

@test "handed packed: a work folder packed with its fetched parts is no distribution" {
    data "${W}/py/data.json"
    program "${W}/py/.venv/lib/x.so" "a part"
    data "${W}/js/notes.rst"
    program "${W}/js/web/node_modules/part/x.node" "a part"
    tar -czf "${W}/py.tar.gz" -C "${W}/py" .
    mk_zip "${W}/js.zip" "${W}/js"
    mk_zip "${W}/js.whl" "${W}/js"
    refused_as_documents py.tar.gz js.zip js.whl
}

@test "handed packed: an app that carries fetched parts beside its own program is an app" {
    app "${W}/code/App.app" "a build of its own"
    data "${W}/code/App.app/Contents/Resources/strings.json"
    program "${W}/code/App.app/Contents/Resources/node_modules/part/x.node" "a part"
    mk_zip "${W}/App.zip" "${W}/code"
    both passes App.zip
}

@test "handed packed: an Android app with no library in it is an app" {
    data "${W}/apk/assets/strings.json"
    printf 'dex\n035\0\1\2 classes of its own' > "${W}/apk/classes.dex"
    mk_zip "${W}/app.apk" "${W}/apk"
    both passes app.apk
}

@test "handed packed: a zipped app is an app, a zip inside a zip too" {
    app "${W}/code/App.app" "a build of its own"
    printf '{"label": "%s"}\n' "${ACME_TEXT}" > "${W}/code/App.app/Contents/Resources/strings.json"
    mk_zip "${W}/inner.zip" "${W}/code"
    both passes inner.zip
    rm -rf "${OUT:?}"/*
    mkdir -p "${W}/outer" && cp "${W}/inner.zip" "${W}/outer/"
    mk_zip "${W}/outer.zip" "${W}/outer"
    both passes outer.zip
}

@test "handed packed: a zip of a program is one distribution, and a format that cannot be opened stays refused" {
    mkdir -p "${W}/dist" "${W}/closed"
    program "${W}/dist/run.exe" "a build of its own"
    printf '\0\1\2 data of its own' > "${W}/dist/run.dat"
    mk_zip "${W}/dist.zip" "${W}/dist"
    both passes dist.zip
    rm -rf "${OUT:?}"/*
    printf '\0\1\2 made for acme' > "${W}/dist/run.dat"
    mk_zip "${W}/named.zip" "${W}/dist"
    both "it carries a name of a boundary" named.zip
    rm -rf "${OUT:?}"/*
    printf '7z\274\257\47\34\0\4' > "${W}/closed/inner.7z"
    tar -czf "${W}/closed.tar.gz" -C "${W}/closed" .
    both "cannot be scanned" closed.tar.gz
}

@test "handed packed: a disk image that holds no program is compared in full" {
    command -v hdiutil > /dev/null || skip "disk images are read with hdiutil, which only macOS has"
    data "${W}/files/data.json"
    hdiutil create -quiet -srcfolder "${W}/files" -fs HFS+ -format UDZO "${W}/files.dmg"
    bash_call "cp files.dmg ${OUT}/"
    denied "a boundary other than the one it is handed to, on line "
}

# image <name> <string> — a disk image holding an app whose program says <string>.
image() {
    command -v hdiutil > /dev/null || skip "disk images are read with hdiutil, which only macOS has"
    app "${W}/$1/App.app" "$2"
    hdiutil create -quiet -srcfolder "${W}/$1" -fs HFS+ -format UDZO "${W}/$1.dmg"
}

@test "handed packed: a disk image is mounted, unseen, read, and taken off again" {
    image named "a build made for acme"
    bash_call "cp named.dmg ${OUT}/"
    denied "it carries a name of a boundary"
    run hdiutil info
    [[ "${output}" != *"${W}"* ]]
}

@test "handed packed: a clean disk image passes, and one that cannot be mounted is refused" {
    image clean "a build of its own"
    bash_call "cp clean.dmg ${OUT}/"
    passed
    printf 'koly\0\1\2' > "${W}/broken.dmg"
    bash_call "cp broken.dmg ${OUT}/"
    denied "cannot be scanned (a disk image that cannot be opened)"
}

@test "handed packed: an installer package is unpacked and read" {
    command -v pkgbuild > /dev/null || skip "packages are read with pkgutil, which only macOS has"
    program "${W}/root/tool" "a build made for acme"
    pkgbuild --quiet --root "${W}/root" --identifier org.example.tool "${W}/named.pkg"
    bash_call "cp named.pkg ${OUT}/"
    denied "it carries a name of a boundary"
}

@test "handed packed: a copy past what is looked through before it names the command that looks through all of it" {
    mkdir -p "${W}/many"
    python3 -c 'import sys, zipfile
with zipfile.ZipFile(sys.argv[1], "w") as archive:
    for number in range(2001):
        archive.writestr(f"{number}.txt", "a note of my own\n")' "${W}/many.zip"
    bash_call "cp many.zip ${OUT}/"
    denied "a zip of more than 2000 files"
    denied "scripts/hand-over.sh <file or folder> <folder>"
}

@test "handed packed: a zip too large to read in a folder no copies line holds is not reported" {
    destinations 'file:~/out/* company'
    python3 -c 'import sys, zipfile
with zipfile.ZipFile(sys.argv[1], "w") as archive:
    for number in range(2001):
        archive.writestr(f"{number}.txt", "a note of my own\n")' "${H}/out/many.zip"
    GUARD_HANDED_SETTLE_S=0 after
    passed
    printf 'PK\0\1\2' > "${H}/out/broken.zip"
    GUARD_HANDED_SETTLE_S=0 after
    reported
    [[ "${output}" == *"broken.zip cannot be scanned"* ]]
}

@test "handed packed: a file named by itself out of an app is judged as it is anywhere else" {
    app "${W}/code/App.app" "a build of its own"
    printf '{"label": "%s"}\n' "${ACME_TEXT}" > "${W}/code/App.app/Contents/Resources/strings.json"
    both "a boundary other than the one it is handed to" code/App.app/Contents/Resources/strings.json
    unnamed
}

@test "handed packed: a link to a zip, as the source of a copy, is judged by the file it leads to" {
    mkdir -p "${W}/pack" && printf '%s\n' "${ACME_TEXT}" > "${W}/pack/note.txt"
    mk_zip "${W}/real.zip" "${W}/pack"
    ln -s real.zip "${W}/link.zip"
    ln -s real.zip "${W}/bare"
    bash_call "cp link.zip ${OUT}/"
    denied "a boundary other than the one it is handed to"
    bash_call "cp bare ${OUT}/"
    denied "a boundary other than the one it is handed to"
    printf 'a note of its own\n' > "${W}/pack/note.txt"
    rm "${W}/real.zip" && mk_zip "${W}/real.zip" "${W}/pack"
    bash_call "cp link.zip ${OUT}/"
    passed
}

@test "handed packed: a look ended while the packed files are judged judges them again" {
    app "${W}/bad/App.app" "a build made for acme"
    cp -R "${W}/bad/App.app" "${OUT}/"
    GUARD_HANDED_SETTLE_S=0 looked 1 gate judge ""
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"it carries a name of a boundary"* ]]
    after
    passed
}

# linked <path> — a clean zip in a folder of acme's, and a link to it at <path>.
linked() {
    mkdir -p "${H}/org/clients/acme/work" "${W}/own" "$(dirname "$1")"
    printf 'a note of its own\n' > "${W}/own/note.txt"
    mk_zip "${H}/org/clients/acme/work/clean.zip" "${W}/own"
    ln -s "${H}/org/clients/acme/work/clean.zip" "$1"
}
# said <command> <passes|refusal> — what the check before the command says of it, copying into beta's folder.
said() {
    bash_call "$1 ${OUT}/"
    case "$2" in
        passes) passed || { echo "$1: ${output}"; return 1; } ;;
        *) denied "$2" || { echo "$1: ${output}"; return 1; } ;;
    esac
}

@test "handed packed: a link that lands as a link is judged by the path written in it, whatever it is named" {
    local name="it carries a name of a boundary" one
    linked "${W}/path.zip"
    linked "${W}/folder/path.zip"
    ln -s "${H}/org/clients/acme/work/gone.md" "${W}/note.md"
    ln -s "${H}/org/clients/acme/work/clean.zip" "${W}/bare"
    for one in "mv path.zip" "mv note.md" "mv bare" "cp -P path.zip" "cp -R folder"; do
        said "${one}" "${name}"
    done
    said "cp path.zip" passes
    mk_zip "${W}/own.zip" "${W}/own"
    ln -s own.zip "${W}/to-own.zip"
    said "mv to-own.zip" passes
    printf '%s\n' "${ACME_TEXT}" > "${W}/own/note.txt"
    mk_zip "${W}/dirty.zip" "${W}/own"
    ln -s dirty.zip "${W}/to-dirty.zip"
    said "mv to-dirty.zip" "a boundary other than the one it is handed to"
}

@test "handed packed: which copies leave a link a link, by the program and the options written last" {
    local one
    linked "${W}/path.zip"
    linked "${W}/folder/path.zip"
    for one in "cp -a path.zip" "cp -r path.zip" "cp -RP path.zip" "cp -L -a path.zip" "rsync -a path.zip"; do
        said "${one}" "it carries a name of a boundary"
    done
}

@test "handed packed: ... also by rsync of a folder and by ditto" {
    local one
    linked "${W}/path.zip"
    linked "${W}/folder/path.zip"
    for one in "rsync -l path.zip" "cp -R -H folder" "rsync -a folder" "ditto folder"; do
        said "${one}" "it carries a name of a boundary"
    done
}

@test "handed packed: which copies put what a link leads to, by the program and the options written last" {
    local one
    linked "${W}/path.zip"
    linked "${W}/folder/path.zip"
    for one in "cp -L path.zip" "cp -R -L path.zip" "cp -a -L path.zip" "cp -R -H path.zip" "cp -P -L path.zip"; do
        said "${one}" passes
    done
}

@test "handed packed: ... also by rsync, ditto, install, and of a folder" {
    local one
    linked "${W}/path.zip"
    linked "${W}/folder/path.zip"
    for one in "rsync -aL path.zip" "rsync path.zip" "ditto path.zip" "install path.zip" "cp -R -L folder"; do
        said "${one}" passes
    done
}

@test "handed packed: a link left in a folder is judged by the file it leads to, also where that file lies beside it" {
    printf '%s\n' "${ACME_TEXT}" > "${W}/plan.md"
    mkdir -p "${W}/pack" && cp "${W}/plan.md" "${W}/pack/" && mk_zip "${W}/dirty.zip" "${W}/pack"
    ln -s "${W}/dirty.zip" "${OUT}/a.zip"
    ln -s "${W}/plan.md" "${OUT}/b.md"
    GUARD_HANDED_SETTLE_S=0 after
    reported
    [[ "${output}" == *"not sent to file:~/org/clients/beta/handout/a.zip"* ]]
    [[ "${output}" == *"not sent to file:~/org/clients/beta/handout/b.md"* ]]
    unnamed
    rm -rf "${OUT:?}"/*
    cp "${W}/dirty.zip" "${OUT}/real.zip"
    ln -s real.zip "${OUT}/again.zip"
    GUARD_HANDED_SETTLE_S=0 after
    reported
    [[ "${output}" == *"handout/real.zip"* && "${output}" == *"handout/again.zip"* ]]
}

@test "handed packed: a link whose file beside it no line takes, or another line takes, is judged by that file" {
    destinations 'file:~/org/*handout/*.md @here copies'
    mkdir -p "${W}/pack"
    printf '%s\n' "${ACME_TEXT}" > "${W}/pack/data.dat"
    ln -s data.dat "${W}/pack/a.md"
    bash_call "cp -R pack ${OUT}/"
    denied "a boundary other than the one it is handed to"
    printf '%s\n' "${ACME_TEXT}" > "${OUT}/data.dat"
    touch -t 202001010000 "${OUT}/data.dat"
    ln -s data.dat "${OUT}/a.md"
    GUARD_HANDED_SETTLE_S=0 after
    reported
    [[ "${output}" == *"handout/a.md"* ]]
    destinations 'file:~/org/clients/beta/handout/pack/own/* acme copies' 'file:~/org/*handout/* @here copies'
    rm -rf "${OUT:?}"/* "${W}/pack"
    mkdir -p "${W}/pack/own"
    printf '%s\n' "${ACME_TEXT}" > "${W}/pack/own/plan.md"
    ln -s own/plan.md "${W}/pack/plan.md"
    bash_call "cp -R pack ${OUT}/"
    denied "a boundary other than the one it is handed to"
}

@test "handed packed: a link in a ring, and one to a folder, are read for the path alone" {
    mkdir -p "${W}/folder"
    ln -s "${H}" "${W}/folder/home"
    ln -s ring "${W}/folder/ring"
    ln -s turn "${W}/ring"
    ln -s ring "${W}/turn"
    said "cp -R folder" passes
    # a link in a ring named by itself is refused before this check: the entry guard cannot follow it
    said "mv ring" "cannot answer for"
    cp -R "${W}/folder" "${OUT}/"
    GUARD_HANDED_SETTLE_S=0 after
    [[ "${output}" != *'"decision"'* ]]
}

# told <name>... / untold <name>... — the report names each of these files of beta's folder, or none of them.
told() {
    local one
    for one in "$@"; do [[ "${output}" == *"handout/${one}:"* ]] || { echo "not told: ${one}: ${output}"; return 1; }; done
}
untold() {
    local one
    for one in "$@"; do [[ "${output}" != *"handout/${one}:"* ]] || { echo "told: ${one}: ${output}"; return 1; }; done
}

@test "handed packed: a link put there is told after the call though what it leads to is old, a link to a folder or to nothing too, once" {
    local acme="${H}/org/clients/acme/work"
    mkdir -p "${acme}/folder" "${W}/own" "${W}/pack"
    printf '%s\n' "${ACME_TEXT}" > "${W}/own/plan.md"
    printf 'a note of its own\n' > "${W}/own/note.md"
    ln -s "${acme}/folder" "${W}/pack/inner"
    sleep 4
    ln -s "${W}/own/plan.md" "${OUT}/plan.md"
    ln -s "${acme}/folder" "${OUT}/folder"
    ln -s "${acme}/gone.md" "${OUT}/gone.md"
    ln -s "${W}/own/note.md" "${OUT}/note.md"
    ln -s "${W}/own" "${OUT}/own"
    mv "${W}/pack" "${OUT}/pack"
    GUARD_HANDED_SETTLE_S=0 GUARD_CALL_SLACK_S=0 after 3000
    reported
    told plan.md folder gone.md pack/inner
    untold note.md own
    unnamed
    after
    passed
    # what a link leads to changing is a change of the link, by the later of the two times
    printf '%s again\n' "${ACME_TEXT}" >> "${W}/own/note.md"
    GUARD_HANDED_SETTLE_S=0 after
    reported
    told note.md
    untold plan.md own
}

@test "handed packed: a link beside a file of a kind its line does not hold is judged by that file, before and after" {
    destinations 'file:~/org/*handout/*.txt @here copies'
    mkdir -p "${W}/pack" "${W}/same"
    printf '%s\n' "${ACME_TEXT}" > "${W}/pack/data.md"
    ln -s data.md "${W}/pack/a.txt"
    both "a boundary other than the one it is handed to" pack
    rm -rf "${OUT:?}"/*
    # one that the line holds is judged there as itself, and told once
    printf '%s\n' "${ACME_TEXT}" > "${W}/same/data.txt"
    ln -s data.txt "${W}/same/a.txt"
    cp -R "${W}/same" "${OUT}/"
    GUARD_HANDED_SETTLE_S=0 after
    reported
    told same/data.txt same/a.txt
}

@test "handed packed: the path written in a link takes the recipient's word list too, but not one into an agent's own folder" {
    export AGENT_PLATFORM_ROOT="${H}/platform"
    mkdir -p "${H}/platform/agents/${SENTINEL}/notes" "${W}/${SENTINEL}"
    ln -s "${W}/${SENTINEL}" "${W}/worded"
    ln -s "${H}/platform/agents/${SENTINEL}/notes" "${W}/mine"
    bash_call "mv worded ${OUT}/"
    denied "word list"
    bash_call "mv mine ${OUT}/"
    passed
    mv "${W}/worded" "${W}/mine" "${OUT}/"
    GUARD_HANDED_SETTLE_S=0 after
    reported
    told worded
    untold mine
}

# shaped <passes|stopped> <command> — what the check before <command> says of it, run from the work folder, and the
# check after it has run, on a work folder that holds `My.app` with a text of acme's in its data: an app is looked at
# for names alone, so the text passes where it lands in an app and stops it elsewhere. Beta's folder starts empty
# but for what `into` puts there, and each command is a session of its own.
shaped() {
    local text="a boundary other than the one it is handed to" session="form-$((forms += 1))"
    rm -rf "${OUT:?}"/* "${W}/My.app" "${W}/pack" "${W}/extra"
    app "${W}/My.app" "a build of its own"
    data "${W}/My.app/Contents/Resources/strings.json"
    app "${W}/pack/Inner.app" "a build of its own"
    data "${W}/pack/Inner.app/Contents/Resources/strings.json"
    data "${W}/extra/more.json"
    [ -z "${into:-}" ] || eval "${into}"
    bash_call "$2"
    if [ "$1" = passes ]; then passed || { echo "before $2: ${output}"; return 1; }
    else denied "${text}" || { echo "before $2: ${output}"; return 1; }; fi
    # only macOS has ditto: elsewhere a copy that leaves the same files stands in, so both checks are still made
    (command -v ditto > /dev/null || ditto() { mkdir -p "$2" && cp -R "$1/." "$2/"; }
     cd "${W}" && eval "$2")
    GUARD_HANDED_SETTLE_S=0 after 1000 "${session}"
    if [ "$1" = passes ]; then [[ "${output}" != *'"decision"'* ]] || { echo "after $2: ${output}"; return 1; }
    else reported && [[ "${output}" == *"${text}"* ]] || { echo "after $2: ${output}"; return 1; }; fi
}

@test "handed packed: whether a copied folder is an app is told by what it is where it lands, before as after" {
    local forms=0
    shaped passes "cp -R My.app ${OUT}/"
    shaped stopped "cp -R My.app/Contents/Resources ${OUT}/"
    shaped passes "cp -R pack ${OUT}/"
}

@test "handed packed: ... and so it is where ditto lands it under another name" {
    local forms=0
    shaped stopped "cp -R My.app/ ${OUT}/plain"
    shaped passes "ditto My.app ${OUT}/New.app"
    shaped stopped "ditto My.app ${OUT}/plain"
}

@test "handed packed: a copy into an app that is there is told the same before as after" {
    local forms=0
    into='app "${OUT}/There.app" "a build of its own"'
    shaped passes "cp -R extra ${OUT}/There.app/Contents/Resources/"
    into='mkdir -p "${OUT}/Empty.app"'
    shaped passes "cp -R My.app/Contents ${OUT}/Empty.app/"
}

@test "handed packed: ... and so are rsync and mv" {
    local forms=0
    shaped passes "rsync -a My.app ${OUT}/"
    shaped stopped "rsync -a My.app/Contents/Resources/ ${OUT}/res/"
    shaped stopped "mv My.app/Contents/Resources ${OUT}/"
    shaped passes "mv My.app ${OUT}/"
}

# alone_and_together <name>... — what the check after a call says of these files of beta's folder put there at once
# is what it says of each put there alone, in the same words; the files are made by `made <name>`.
alone_and_together() {
    local one together alone="" at=0
    for one in "$@"; do made "${one}"; done
    GUARD_HANDED_SETTLE_S=0 after 1000 together
    together="$(items)"
    for one in "$@"; do
        rm -rf "${OUT:?}"/*
        made "${one}"
        GUARD_HANDED_SETTLE_S=0 after 1000 "alone-$((at += 1))"
        [ -z "${output}" ] || alone+="$(items)"$'\n'
    done
    diff <(printf '%s\n' "${alone}" | grep . | sort -u) <(printf '%s\n' "${together}" | grep .)
}
# items — what the report tells, one thing a line, without where the file belongs.
items() {
    jq -r '.reason // empty' <<< "${output}" | grep -v '^handed: ' \
        | awk '{ gsub(/; not sent to /, "\n  not sent to "); print }' | sed 's/ -- put it in .*$//' | grep . | sort -u
}

@test "handed packed: files told together are each told in the words used for one alone" {
    made() {
        case "$1" in
            clean.md) printf 'own words\n' > "${OUT}/$1" ;;
            word.md) printf 'one\nsigned %s here\n' "${SENTINEL}" > "${OUT}/$1" ;;
            name.md) printf 'one\ntwo\nAC-1234\n' > "${OUT}/$1" ;;
            text.md) printf 'cover\n%s\n' "${ACME_TEXT}" > "${OUT}/$1" ;;
            both.md) printf '%s\nsigned %s\n' "${ACME_TEXT}" "${SENTINEL}" > "${OUT}/$1" ;;
            # a NUL too late to make it no text, and a start like a zip's
            late.md) python3 -c 'import sys; open(sys.argv[1], "w").write("own words\n" * 900 + "a\0b\nsigned " + sys.argv[2])' \
                "${OUT}/$1" "${SENTINEL}" ;;
            zip.md) printf 'PK\003\004 %s\n' "${SENTINEL}" > "${OUT}/$1" ;;
        esac
    }
    alone_and_together clean.md word.md name.md text.md both.md late.md zip.md
}

@test "handed packed: packed files read together are each named for what they are named for alone" {
    made() {
        case "$1" in
            word.zip) zipped "${OUT}/$1" "signed ${SENTINEL}" ;;
            text.zip) zipped "${OUT}/$1" "${ACME_TEXT}" ;;
            number.zip) zipped "${OUT}/$1" "AC-1234" ;;
            clean.zip) zipped "${OUT}/$1" "own words" ;;
            broken.zip) printf 'PK\0\1\2' > "${OUT}/$1" ;;
        esac
    }
    alone_and_together word.zip text.zip number.zip clean.zip broken.zip
}

@test "handed packed: seven packed files with another client's text are all named" {
    made() { zipped "${OUT}/$1" "${ACME_TEXT}"; }
    alone_and_together b1.zip b2.zip b3.zip b4.zip b5.zip b6.zip b7.zip
}

@test "handed packed: ... and so are files in two recipients' folders" {
    zipped "${OUT}/for-beta.zip" "${ACME_TEXT}"
    zipped "${H}/org/clients/acme/handout/for-acme.zip" "${BETA_TEXT}"
    GUARD_HANDED_SETTLE_S=0 after 1000 two
    [[ "${output}" == *"beta/handout/for-beta.zip"* && "${output}" == *"acme/handout/for-acme.zip"* ]]
}

@test "handed packed: every program with another client's part number is named after a call, and five before a copy" {
    local i
    for i in 1 2 3 4 5 6 7; do program "${W}/tools/t${i}" "part AC-1234"; done
    bash_call "cp -R tools ${OUT}/"
    denied "and 2 more files that carry one"
    cp -R "${W}/tools" "${OUT}/"
    after
    reported
    for i in 1 2 3 4 5 6 7; do [[ "${output}" == *"handout/tools/t${i}:"* ]] || { echo "not named: t${i}"; false; }; done
}

@test "handed packed: a scan that cannot judge keeps the hits before it, and every file it left is named" {
    zipped "${OUT}/word.zip" "signed ${SENTINEL}"
    zipped "${OUT}/one.zip" "own words"
    zipped "${OUT}/two.zip" "own words too"
    unjudging
    GUARD_HANDED_SETTLE_S=0 after
    reported
    [[ "${output}" == *"word.zip: it carries a word"* ]]
    [[ "${output}" == *"one.zip: the private-document scan could not judge it"* ]]
    [[ "${output}" == *"two.zip: the private-document scan could not judge it"* ]]
}
