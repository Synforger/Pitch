#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard (archive_use and the program table): where a program that opens an archive,
# copies a tree or writes beside the file it is handed puts what it writes. The fixtures are in
# _internal/area-guard.bash, shared with area-guard.bats and its sibling files.

load ../../_internal/helpers
load _internal/area-guard

# judged <denied|passed> <command>... -- each command, typed where the session may write, in a session of its
# own that has read there.
judged() {
    local want="$1" command at=0 wrong=0
    shift
    read_case s0
    for command in "$@"; do
        at=$((at + 1))
        cp "${AREA_GUARD_STATE}/s0.json" "${AREA_GUARD_STATE}/s${at}.json"
        bash_in "${CASE}" "${command}" "s${at}"
        "${want}" || { echo "not ${want}: ${command}: ${output}"; wrong=1; }
    done
    [ "${wrong}" -eq 0 ]
}

@test "unpack places: cpio writes where it copies or opens to, and the archive it makes" {
    local other="${PERSONAL}"
    judged denied "echo f.txt | cpio -pdmu ${other}" "cpio -p -dm ${other} < list" "cpio -iu -D ${other} < t.cpio" \
        "cpio --extract --directory=${other} < t.cpio" "cd ${other} && cpio -iu < ${CASE}/t.cpio" \
        "env -C ${other} cpio -i < ${CASE}/t.cpio" "cpio -o -O ${other}/t.cpio < list" \
        "cpio -o -F ${other}/t.cpio < list" "cpio --create --file=${other}/t.cpio < list" \
        "cpio --pass-through ${other} < list"
}

@test "unpack places: pax writes where it copies to, and opens where it stands" {
    local other="${PERSONAL}"
    judged denied "pax -rw f.txt ${other}" "pax -r -w f.txt ${other}" "pax -pe -rw s ${other}" \
        "cd ${other} && pax -r -f ${CASE}/t.pax" "env -C ${other} pax -r -f ${CASE}/t.pax" \
        "cd ${other} && pax -r < ${CASE}/t.pax"
}

@test "unpack places: cpio and pax into the session's own folders, to a list or to a new temporary folder pass" {
    local other="${PERSONAL}"
    judged passed "echo f.txt | cpio -pdmu d" "cpio -iu -D d < t.cpio" "cpio -o < list > t.cpio" "cpio -o -O t.cpio < list" \
        "cpio -it < ${other}/t.cpio" "cd ${other} && cpio -it < ${CASE}/t.cpio" \
        "d=\$(mktemp -d); cpio -iu -D \"\$d\" < t.cpio" "pax -rw f.txt d" "pax -w -f t.pax s" "pax -f ${other}/t.pax" \
        "cd ${other} && pax -f ${CASE}/t.pax" "cd ${other} && pax < ${CASE}/t.pax" "pax -r -f ${other}/t.pax"
}

@test "unpack places: 7z, unrar and unar write the folder they are told, and the archive 7z makes" {
    local other="${PERSONAL}"
    judged denied "7z x t.7z -o${other}" "7za e -o${other} t.7z" "7zz x t.7z -o${other}" "cd ${other} && 7z x ${CASE}/t.7z" \
        "7z a ${other}/t.7z s" "unrar x t.rar ${other}/" "unrar e -op${other} t.rar" "cd ${other} && unrar x ${CASE}/t.rar" \
        "unar -o ${other} t.rar" "unar -output-directory ${other} t.rar" "cd ${other} && unar ${CASE}/t.rar"
}

@test "unpack places: jar, xar, aa and ar write the folder they open into and the archive they make" {
    local other="${PERSONAL}"
    judged denied "cd ${other} && jar -xf ${CASE}/t.jar" "cd ${other} && jar xf ${CASE}/t.jar" "jar -xf t.jar -C ${other}" \
        "jar --extract --file t.jar --dir ${other}" "jar -cf ${other}/t.jar s" "xar -x -C ${other} -f t.xar" \
        "cd ${other} && xar -xf ${CASE}/t.xar" "xar -cf ${other}/t.xar s" "aa extract -d ${other} -i t.aar" \
        "aa archive -d s -o ${other}/t.aar" "cd ${other} && ar -x ${CASE}/t.a" "ar rcs ${other}/t.a f.o"
}

@test "unpack places: cabextract, pkgutil, hdiutil and git archive write the place they are told" {
    local other="${PERSONAL}"
    judged denied "cabextract -d ${other} t.cab" "cabextract --directory=${other} t.cab" \
        "cd ${other} && cabextract ${CASE}/t.cab" "pkgutil --expand t.pkg ${other}/d" "pkgutil --expand-full t.pkg ${other}/d" \
        "pkgutil --flatten s ${other}/t.pkg" "hdiutil create -srcfolder s ${other}/t.dmg" \
        "hdiutil convert t.dmg -format UDZO -o ${other}/b" "hdiutil attach t.dmg -mountpoint ${other}" \
        "hdiutil makehybrid -o ${other}/t.iso s" "git archive -o ${other}/a.tar HEAD"
}

@test "unpack places: gzip and its kin write beside each file they are handed" {
    local other="${PERSONAL}"
    judged denied "gunzip ${other}/f.gz" "gzip -d ${other}/f.gz" "gzip mine ${other}/f" "xz -d ${other}/f.xz" \
        "unxz ${other}/f.xz" "zstd -d t.zst -o ${other}/f" "zstd -d ${other}/f.zst" "unzstd ${other}/f.zst" \
        "bunzip2 ${other}/f.bz2" "cd ${other} && gunzip f.gz"
}

@test "unpack places: listing, testing and opening another folder's archive into one's own pass" {
    local other="${PERSONAL}"
    judged passed "7z l ${other}/t.7z" "7z x ${other}/t.7z -oout" "unrar l ${other}/t.rar" "unrar x ${other}/t.rar out/" \
        "cd ${other} && jar -tf ${CASE}/t.jar" "cd ${other} && ar -t ${CASE}/t.a" "aa list -i ${other}/t.aar" \
        "cd ${other} && cabextract -l ${CASE}/t.cab" "cd ${other} && xar -tf ${CASE}/t.xar" "pkgutil --expand ${other}/t.pkg out" \
        "cd ${other} && pkgutil --pkgs" "hdiutil attach ${other}/t.dmg" "hdiutil convert ${other}/t.dmg -format UDZO -o b" \
        "git archive -o a.tar HEAD"
}

@test "unpack places: a file only read by gzip and its kin passes" {
    local other="${PERSONAL}"
    judged passed "gunzip -c ${other}/f.gz > f" "gzip -dc ${other}/f.gz" "gzip -l ${other}/f.gz" "xz -t ${other}/f.xz" \
        "zstd -d ${other}/f.zst -o f" "zstd -dc ${other}/f.zst" "gunzip f.gz" "gzip -S .z f"
}

@test "unpack places: a program only looked up, or asked for its version, writes nothing" {
    local other="${PERSONAL}"
    judged passed "cd ${other} && command -v cpio pax 7z ar jar" "cd ${other} && command -v pax wxyz" \
        "cd ${other} && command -v xar cat" "cd ${other} && unar -v" "cd ${other} && unar -help"
}

@test "unpack places: members opened to the places they name themselves are not held to the folder of the call" {
    judged denied "7z x -spf t.7z" "7zz x -y -spf2 t.7z" "tar -xPf t.tar" "tar -x --absolute-names -f t.tar" \
        "tar xPf t.tar" "cpio -i --insecure < t.cpio" "gcpio -iu < t.cpio" "bash -c '7z x -spf t.7z'"
    judged passed "7z x t.7z" "7z a -spf t.7z s" "tar -xf t.tar" "tar -cPf t.tar s" "tar -tPf t.tar" "cpio -it --insecure < t.cpio"
}

@test "unpack places: a session that read nowhere opens an archive by the names it holds" {
    local command
    for command in "7z x -spf t.7z" "tar -xPf t.tar"; do
        bash_in "${PERSONAL}" "${command}" fresh      # outside every area: the call marks nothing
        passed
    done
}
