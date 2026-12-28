#!/usr/bin/env bats
# agent-hooks/claude-code/no_put.py (through area-guard.py) — no session writes, makes or copies anything
# into a folder no-put.txt lists; what is there is read and taken out as before.
#
# A throwaway HOME holds a made-up inbox folder, a folder beside it whose name starts the same way, and
# a folder of the session's own work.

load ../../_internal/helpers

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"

setup() {
    setup_words
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    D="${H}/inbox"
    W="${H}/work"
    mkdir -p "${D}/sub" "${H}/inbox2" "${W}" "${GUARD_CONFIG_DIR}"
    export HOME="${H}"
    export AREA_GUARD_STATE="${H}/state"
    printf 'a\n' > "${D}/a.txt"
    printf 'a\n' > "${D}/a.pptx"
    printf 'a\n' > "${D}/a.xlsx"
    printf 'b\n' > "${W}/b.txt"
    printf 'cp "$1" "$2"\n' > "${W}/cp.sh"
    printf 'mv "$1" "$2"\n' > "${W}/mv.sh"
    printf 'rm "$1"\n' > "${W}/rm.sh"
    printf 'mkdir "$1"\n' > "${W}/folder.sh"
    printf 'import shutil, sys\nshutil.move(sys.argv[1], sys.argv[2])\n' > "${W}/mv.py"
    printf 'cat "$1"\n' > "${W}/show.sh"
    printf 'import shutil, sys\nshutil.copy(sys.argv[1], sys.argv[2])\n' > "${W}/cp.py"
    printf 'import sys\nprint(open(sys.argv[1]).read())\n' > "${W}/show.py"
    printf 'echo x > "%s/out.txt"\n' "${D}" > "${W}/put.sh"
}

listed() { printf '# what people put there themselves\n~/inbox    # the inbox\n' > "${GUARD_CONFIG_DIR}/no-put.txt"; }

call() {
    local event
    event="$(jq -n --arg t "$1" --argjson i "$2" --arg c "${CWD:-${W}}" \
        '{session_id: "s1", tool_name: $t, tool_input: $i, cwd: $c, hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
}
bash_call() { call Bash "$(jq -n --arg c "$1" '{command: $c}')"; }
# file_call <tool> <key> <path>
file_call() {
    call "$1" "$(jq -n --arg k "$2" --arg f "$3" '{($k): $f, content: "x", old_string: "a", new_string: "b"}')"
}

passed() { [ "${status}" -eq 0 ] && [ -z "${output}" ]; }
refused() { [ "${status}" -eq 0 ] && [[ "${output}" == *'"permissionDecision": "deny"'* && "${output}" == *"no session puts anything into"* ]]; }

# both_ways <command>... — each passes on a machine with no table and is refused once the folder is listed.
both_ways() {
    local command
    rm -f "${GUARD_CONFIG_DIR}/no-put.txt"
    for command in "$@"; do
        bash_call "${command}"
        passed || { echo "refused with no table: ${command}"; echo "${output}"; return 1; }
    done
    listed
    for command in "$@"; do
        bash_call "${command}"
        refused || { echo "not refused: ${command}"; echo "${output}"; return 1; }
    done
}

all_pass() {
    local command
    listed
    for command in "$@"; do
        bash_call "${command}"
        passed || { echo "refused: ${command}"; echo "${output}"; return 1; }
    done
}

@test "no-put: the file tools write nothing into a listed folder, and the refusal names the folder and the table" {
    local tool key
    for tool in Write Edit MultiEdit NotebookEdit; do
        key=file_path
        [ "${tool}" != NotebookEdit ] || key=notebook_path
        rm -f "${GUARD_CONFIG_DIR}/no-put.txt"
        file_call "${tool}" "${key}" "${D}/a.txt"
        passed || { echo "${tool} with no table: ${output}"; return 1; }
        listed
        file_call "${tool}" "${key}" "${D}/a.txt"
        refused || { echo "${tool}: ${output}"; return 1; }
    done
    [[ "${output}" == *"into ${D}: it is listed in ${GUARD_CONFIG_DIR}/no-put.txt"* ]]
    [[ "${output}" == *"folder of your own work"* ]]
    file_call Write file_path "${D}/sub/deeper/new.txt"; refused
    file_call Write file_path "${W}/new.txt"; passed
}

@test "no-put: a redirection, a copy, a move, a link or a sync into a listed folder is refused" {
    both_ways "echo x > ${D}/f" "echo x >> ~/inbox/f" "echo x | tee \$HOME/inbox/f" "cp b.txt ${D}/f" \
        "cp b.txt ${D}" "mv b.txt ${D}/f" "ditto b.txt ${D}/f" "rsync b.txt ${D}/" "install -m 644 b.txt ${D}/f" \
        "ln -s ${W}/b.txt ${D}/l" "D=${D}; echo x > \$D/f" "touch ${D}/f" "cp ${D}/a.txt ${D}/copy.txt" \
        "mv ${D}/a.txt ${D}/moved.txt"
}

@test "no-put: a download, an unpacking or an edit in place in a listed folder is refused" {
    both_ways "curl -o ${D}/f https://example.com/x" "cd ${D} && curl -O https://example.com/x" \
        "wget -P ${D} https://example.com/x" "unzip a.zip -d ${D}" "tar -xf a.tar -C ${D}" \
        "tar -czf ${D}/x.tgz b.txt" "zip -r ${D}/x.zip b.txt" "sed -i '' s/a/b/ ${D}/a.txt" \
        "dd if=b.txt of=${D}/f" "find ${W} -name b.txt -exec cp {} ${D}/ \\;" "ls ${W} | xargs -I@ cp @ ${D}/"
}

@test "no-put: code that writes into a listed folder is refused" {
    both_ways "python3 -c \"open('${D}/f','w').write('x')\"" \
        "python3 -c \"import shutil; shutil.copy('b.txt', '${D}/f')\"" \
        "python3 -c \"from pathlib import Path; Path('${D}/f').write_text('x')\"" \
        "python3 -c \"import os; os.makedirs('${D}/n')\"" \
        "node -e \"require('fs').writeFileSync('${D}/f','x')\"" \
        "$(printf 'python3 - <<EOF\nopen("%s/f", "w").write("x")\nEOF' "${D}")" \
        "bash put.sh"
}

@test "no-put: a script that writes where its argument says is refused for a listed folder" {
    both_ways "bash cp.sh b.txt ${D}/c" "python3 cp.py b.txt ${D}/c" "bash mv.sh b.txt ${D}/c" \
        "python3 mv.py b.txt ${D}/c" "bash folder.sh ${D}/n"
}

@test "no-put: a folder or a repository made in a listed folder is refused" {
    both_ways "mkdir ${D}/n" "mkdir -p ${D}/n/deeper" "cd ${D} && mkdir -m 700 n" "bash -c 'mkdir ${D}/n'" \
        "git clone https://example.com/r.git ${D}/r" "git clone --depth 1 https://example.com/r.git ${D}" \
        "cd ${D} && git clone git@example.com:o/r.git" "git init ${D}/r" "git -C ${D} init" \
        "git worktree add -b topic ${D}/wt" "python3 -c \"import subprocess; subprocess.run(['mkdir', '${D}/n'])\""
    all_pass "mkdir ${W}/n" "git clone https://example.com/r.git ${W}/r" "git -C ${D} status" \
        "git -C ${D} log --oneline"
}

@test "no-put: a Monitor command is judged as the command it runs" {
    listed
    call Monitor "$(jq -n --arg c "echo x > ${D}/f" '{command: $c, description: "d"}')"
    refused
}

@test "no-put: what is in a listed folder is read, listed and opened" {
    all_pass "cat ${D}/a.txt" "ls ${D}" "cd ${D} && ls" "open ${D}/a.txt" "grep -r x ${D} > out.txt" \
        "cat ${D}/a.txt > copy.txt" "unzip -l ${D}/a.zip" "tar -tf ${D}/a.tar" \
        "python3 -c \"print(open('${D}/a.txt').read())\"" "bash show.sh ${D}/a.txt" "python3 show.py ${D}/a.txt"
    file_call Read file_path "${D}/a.txt"; passed
    call Grep "$(jq -n --arg p "${D}" '{pattern: "a", path: $p}')"; passed
    call Glob "$(jq -n --arg p "${D}" '{pattern: "*", path: $p}')"; passed
}

@test "no-put: a file is copied or moved out of a listed folder, and rm is as it was" {
    all_pass "cp ${D}/a.txt ${W}/c" "mv ${D}/a.txt ${W}/c" "cd ${D} && cp a.txt ${W}/c" "cp -R ${D}/sub ${W}/" \
        "find ${D} -name a.txt -exec cp {} ${W}/ \\;" "unzip ${D}/a.zip -d ${W}/x" "tar -xf ${D}/a.tar -C ${W}" \
        "bash cp.sh ${D}/a.txt ${W}/c" "rm ${D}/a.txt" "rm -r ${D}/sub"
}

@test "no-put: Python code copies and moves a file out, and writing over it is refused" {
    all_pass "python3 -c \"import shutil; shutil.copy('${D}/a.txt', '${W}/c')\"" \
        "python3 -c \"import shutil; shutil.move('${D}/a.txt', '${W}/c')\"" \
        "python3 -c \"import os; os.rename('${D}/a.txt', '${W}/c')\"" \
        "python3 mv.py ${D}/a.txt ${W}/c" "bash mv.sh ${D}/a.txt ${W}/c" "bash rm.sh ${D}/a.txt" \
        "python3 -c \"import os; os.remove('${D}/a.txt')\"" \
        "python3 -c \"from shutil import copy, copy2 as two; copy('${D}/a.txt', '${W}/c')\"" \
        "python3 -c \"import subprocess; subprocess.run(['cp', '${D}/a.txt', '${W}/c'])\"" \
        "python3 -c \"import os; os.system('mv ${D}/a.txt ${W}/c')\""
    both_ways "python3 -c \"import shutil; shutil.copy('b.txt', '${D}/c')\"" \
        "python3 -c \"open('${D}/a.txt', 'w').write('x')\"" \
        "python3 -c \"import shutil; shutil.copy('b.txt', '${D}/a.txt')\"" \
        "python3 -c \"from shutil import copy; copy('b.txt', '${D}/a.txt')\"" \
        "python3 -c \"import subprocess; subprocess.run(['cp', 'b.txt', '${D}/a.txt'])\"" \
        "python3 -c \"import os; os.system('cp b.txt ${D}/a.txt')\""
}

@test "no-put: a call the guard does not know reads what is there and puts nothing new" {
    all_pass "python3 -c \"import pandas; pandas.read_excel('${D}/a.xlsx')\"" \
        "python3 -c \"from pptx import Presentation; Presentation('${D}/a.pptx')\"" \
        "node -e \"require('fs').readFileSync('${D}/a.txt')\""
    both_ways "python3 -c \"from pptx import Presentation; p = Presentation(); p.save('${D}/new.pptx')\"" \
        "node -e \"require('fs').writeFileSync('${D}/new.txt', 'x')\""
}

@test "no-put: a place known only as the command runs is not held for that alone" {
    CWD="${D}" all_pass 'echo x > "$out"' 'cp '"${W}"'/b.txt "$DEST"'
    all_pass 'cp b.txt "$DEST/f"' "python3 -c \"import os; open(os.environ['DEST'], 'w')\"" \
        "cd ${D} && cp a.txt \"\$DEST\"" "cd ${D} && bash ${W}/cp.sh a.txt ${W}/c" \
        "cd ${D} && mkdir \"\$DEST\"" "git -C \"\$REPO\" init"
    bash_call "cp b.txt ${D}/\$name"
    refused
}

@test "no-put: a way in through a link, a .. or a cd is refused" {
    ln -s "${D}" "${W}/in"
    both_ways "echo x > ${W}/in/f" "cp b.txt in/" "cd in && echo x > f" "echo x > ${W}/../inbox/f" \
        "echo x > ${W}/in/../inbox/f" "cd ${D} && echo x > f" \
        "cd ${D} && python3 -c \"open('out.txt','w').write('x')\""
    file_call Write file_path "${W}/in/f"; refused
    [[ "${output}" == *"into ${D}: "* ]]
}

@test "no-put: a folder whose name only starts the same way is not held" {
    all_pass "echo x > ${H}/inbox2/f" "cp b.txt ${H}/inbox2/" "echo x > ${W}/inbox"
    file_call Write file_path "${H}/inbox2/f"; passed
}

@test "no-put: a session that has read inside an area is refused the same way" {
    mkdir -p "${H}/org"
    printf 'memo\n' > "${H}/org/memo.md"
    printf 'company ~/org\n' > "${GUARD_CONFIG_DIR}/areas.txt"
    listed
    file_call Read file_path "${H}/org/memo.md"; passed
    file_call Write file_path "${D}/f"; refused
    bash_call "cp ${H}/org/memo.md ${D}/"; refused
}

@test "no-put: may-write answers no for a place in a listed folder" {
    listed
    run python3 "${HOOK}" may-write s1 "${D}/f"
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"no session puts anything into ${D}"* ]]
    run python3 "${HOOK}" may-write s1 "${W}/a.md"
    [ "${status}" -eq 0 ]
}

@test "no-put: a table that cannot be read refuses every call but a Read or an Edit of it" {
    printf 'inbox\n' > "${GUARD_CONFIG_DIR}/no-put.txt"
    bash_call "ls"
    [[ "${output}" == *"no-put.txt:1 is not a path"* && "${output}" == *"every call is refused"* ]]
    file_call Read file_path "${GUARD_CONFIG_DIR}/no-put.txt"; passed
    file_call Edit file_path "${GUARD_CONFIG_DIR}/no-put.txt"
    [[ "${output}" != *"every call is refused"* ]]
}

@test "no-put: the table is the guard's setting, so an agent does not write it" {
    listed
    file_call Write file_path "${GUARD_CONFIG_DIR}/no-put.txt"
    [[ "${output}" == *"does not write or remove"* ]]
    bash_call "rm ${GUARD_CONFIG_DIR}/no-put.txt"
    [[ "${output}" == *"does not write or remove"* ]]
}

# in_folder <code> — Python handed to the interpreter from inside the listed folder.
in_folder() { CWD="${D}" bash_call "$(printf "python3 -I - <<'E'\n%s\nE" "$1")"; }

@test "no-put: a call that only reads is no file put there, also where what it names is not there" {
    listed
    printf 'x\n' > "${D}/here.zip"
    local code
    for code in $'import zipfile\nzipfile.ZipFile("gone.zip")' \
        $'import wave\nwave.open("gone.wav")' \
        $'import zipfile\nz = zipfile.ZipFile("here.zip")\nz.getinfo("t.txt")' \
        $'import io, zipfile\nz = zipfile.ZipFile("here.zip")\nzipfile.ZipFile(io.BytesIO(z.read("in/deck.pptx"))).namelist()' \
        $'import csv, io, zipfile\nz = zipfile.ZipFile("here.zip")\ncsv.DictReader(io.TextIOWrapper(z.open("t.txt"), "utf-8"))'; do
        in_folder "${code}"
        passed || { echo "refused: ${code}"; return 1; }
    done
}

@test "no-put: an archive or a sound opened to write in a listed folder is refused, there or not" {
    listed
    printf 'x\n' > "${D}/here.zip"
    local code
    for code in $'import zipfile\nzipfile.ZipFile("here.zip", "w")' \
        $'import zipfile\nzipfile.ZipFile("new.zip", "w")' \
        $'import tarfile\ntarfile.open("new.tar", "w:gz")' \
        $'import wave\nwave.open("new.wav", "wb")' \
        $'import zipfile\nzipfile.ZipFile("here.zip").extractall("newdir")'; do
        in_folder "${code}"
        refused || { echo "not refused: ${code}"; return 1; }
    done
}
