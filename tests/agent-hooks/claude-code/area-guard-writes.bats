#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard: what a shell command writes.
# The fixtures are in _internal/area-guard.bash, shared with area-guard.bats, area-guard-handoff.bats, area-guard-switch-off.bats.

load ../../_internal/helpers
load _internal/area-guard

# --- writes a Bash command names ---------------------------------------------
# Edit and Write are judged by their target; a shell command writes too. Its named targets are
# judged the same way: a redirection, tee / touch, cp / mv, sed -i, dd of=, and paths inside
# inline code.

@test "area-guard: a client reader cannot write a personal repository from the shell" {
    printf 'x\n' > "${PERSONAL}/existing.txt"
    read_case
    local c n=0
    for c in "echo x > ${PERSONAL}/a.txt" "echo x >> ${PERSONAL}/a.txt" "date &> ${PERSONAL}/a.txt" \
             "echo x | tee ${PERSONAL}/a.txt" "touch ${PERSONAL}/a.txt" \
             "cp ${CASE}/received/memo.md ${PERSONAL}/" "mv /tmp/x ${PERSONAL}/b.txt" \
             "sed -i '' s/x/y/ ${PERSONAL}/existing.txt" "dd if=/dev/zero of=${PERSONAL}/z bs=1 count=1" \
             "python3 -c \"open('${PERSONAL}/c.txt','w').write('x')\"" \
             "node -e \"require('fs').writeFileSync('${PERSONAL}/d.txt','x')\"" \
             "bash -c 'echo x > ${PERSONAL}/e.txt'" "cd /tmp && echo x > \$HOME/repos/public-tool/f.txt"; do
        n=$((n + 1))
        bash_in "${H}" "${c}"
        denied || { echo "passed: ${c}"; return 1; }
    done
}

@test "area-guard: code handed in a bundle of short options or joined to its option is read for the files it writes" {
    read_case
    local c
    for c in "python3 -Ec \"open('${PERSONAL}/c.txt','w').write('x')\"" \
             "python3 -c\"open('${PERSONAL}/c.txt','w').write('x')\"" \
             "python3 -W ignore -Ec \"open('${PERSONAL}/c.txt','w')\"" \
             "node -pe \"require('fs').writeFileSync('${PERSONAL}/d.txt','x')\"" \
             "bash -ec 'echo x > ${PERSONAL}/e.txt'" "bash -ce 'echo x > ${PERSONAL}/e.txt'" \
             "bash -o pipefail -c 'echo x > ${PERSONAL}/e.txt'" "bash -c -- 'echo x > ${PERSONAL}/e.txt'"; do
        bash_in "${H}" "${c}"
        denied || { echo "passed: ${c}"; return 1; }
    done
    # the letters after an option that takes a value are its value: no code is handed
    for c in "python3 -Wc \"open('${PERSONAL}/c.txt','w')\"" "bash -oc 'echo x > ${PERSONAL}/e.txt'"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}"; return 1; }
    done
}

@test "area-guard: a client reader cannot remove or move away what it cannot write, in a repository or out of one" {
    mkdir -p "${H}/other/docs" "${H}/scratch"
    printf 'other ~/other\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    printf 'x\n' > "${PERSONAL}/existing.txt"
    printf 'x\n' > "${H}/other/docs/a.txt"
    printf 'x\n' > "${CASE}/received/old.txt"
    printf 'x\n' > "${H}/scratch/f"
    read_case
    local c
    for c in "rm ${PERSONAL}/existing.txt" "rm -rf ${PERSONAL}/existing.txt" "unlink ${PERSONAL}/existing.txt" \
             "shred -u ${PERSONAL}/existing.txt" "mv ${PERSONAL}/existing.txt ${H}/scratch/" \
             "mv ${PERSONAL}/existing.txt ${CASE}/received/" "rm ${H}/other/docs/a.txt" "rm -rf ${H}/other/docs" \
             "rmdir ${H}/other/docs" "mv ${H}/other/docs/a.txt ${H}/scratch/" "bash -c 'rm ${H}/other/docs/a.txt'" \
             "cd ${H}/other/docs && rm a.txt"; do
        bash_in "${H}" "${c}"
        denied || { echo "passed: ${c}"; return 1; }
        [[ "${output}" == *"cannot write"* ]] || { echo "no reason: ${c}: ${output}"; return 1; }
    done
    # what it may write it may remove
    for c in "rm ${CASE}/received/old.txt" "rm ${H}/scratch/f" "unlink ${H}/scratch/f" "mv ${H}/scratch/f ${H}/scratch/g" \
             "mv ${CASE}/received/old.txt ${H}/scratch/"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
}

@test "area-guard: a removal passes in the marks' areas, those around them and inside an innermost mark, and not in another area" {
    mkdir -p "${H}/org/clients/beta/x" "${COMPANY_REPO}/dist" "${CASE_REPO}/build" "${CASE_REPO}/scripts"
    printf 'other ~/org/clients/beta\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    git -C "${CASE_REPO}" -c user.name=t -c user.email=t@example.invalid commit -q --allow-empty -m first
    git -C "${CASE_REPO}" worktree add -q -b feature "${CASE}/repos/pipeline.worktrees/feature"
    mkdir -p "${CASE}/repos/pipeline.worktrees/feature/dist"
    # a session that read only the company removes in a client's worktree, inside its mark
    agent Read file_path "${COMPANY_REPO}/notes.md" "${H}" s2; passed
    bash_in "${CASE}/repos/pipeline.worktrees/feature" "rm -rf dist" s2; passed
    bash_in "${COMPANY_REPO}" "rm -rf dist" s2; passed
    # a session that read the client and the company removes in the company's repository, around the client
    read_case; agent Read file_path "${COMPANY_REPO}/notes.md"; passed
    local c
    for c in "${COMPANY_REPO}|rm -rf dist" "${CASE_REPO}|rm -f build/x.zip" "${CASE_REPO}|rm -rf .venv-dist" \
             "${CASE_REPO}/scripts|python3 -m py_compile x.py && rm -rf __pycache__"; do
        bash_in "${c%%|*}" "${c#*|}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
    # another client is outside every mark, and a write to the company's repository is still refused
    bash_in "${CASE}" "rm -rf ${H}/org/clients/beta/x"; denied
    [[ "${output}" == *"write or remove"* ]]
    bash_in "${COMPANY_REPO}" "echo x > dist/a.txt"; denied
}

@test "area-guard: a client reader cannot make, add to or change a tar archive where it cannot write" {
    mkdir -p "${H}/scratch"
    printf 'x\n' > "${PERSONAL}/old.tar"
    read_case
    local c
    for c in "tar cf ${PERSONAL}/x.tar ." "tar czf ${PERSONAL}/x.tgz ." "tar -cf ${PERSONAL}/x.tar ." \
             "tar -czf ${PERSONAL}/x.tgz ." "tar --create --file=${PERSONAL}/x.tar ." "tar --create --file ${PERSONAL}/x.tar ." \
             "tar -c -f ${PERSONAL}/x.tar ." "tar -cvf ${PERSONAL}/x.tar -C ${H}/scratch ." "tar -C ${H}/scratch -cf ${PERSONAL}/x.tar ." \
             "tar rf ${PERSONAL}/old.tar a" "tar -uf ${PERSONAL}/old.tar a" "tar --append -f ${PERSONAL}/old.tar a" \
             "tar --update --file=${PERSONAL}/old.tar a" "tar -Af ${PERSONAL}/old.tar b.tar" "tar --delete -f ${PERSONAL}/old.tar a" \
             "cd ${PERSONAL} && tar cf x.tar ." "bash -c 'tar cf ${PERSONAL}/x.tar .'"; do
        bash_in "${H}" "${c}"
        denied || { echo "passed: ${c}"; return 1; }
    done
}

@test "area-guard: a client reader cannot make or change a zip archive where it cannot write" {
    printf 'x\n' > "${PERSONAL}/old.zip"
    read_case
    local c
    for c in "zip ${PERSONAL}/x.zip a" "zip -r ${PERSONAL}/x.zip ." "zip -r -9 ${PERSONAL}/x.zip . -x '*.o'" "zip -d ${PERSONAL}/old.zip a" \
             "zip -u ${PERSONAL}/old.zip a" "zip -g ${PERSONAL}/old.zip a" "zip -m ${PERSONAL}/old.zip a" "zip -f ${PERSONAL}/old.zip" \
             "zip -O ${PERSONAL}/new.zip ${H}/scratch/old.zip" "cd ${PERSONAL} && zip x.zip a" "bash -c 'zip ${PERSONAL}/x.zip a'"; do
        bash_in "${H}" "${c}"
        denied || { echo "passed: ${c}"; return 1; }
    done
}

@test "area-guard: a client reader still opens, lists and tests an archive, and makes one where it may write" {
    mkdir -p "${H}/scratch"
    printf 'x\n' > "${PERSONAL}/old.tar"
    read_case
    local c
    for c in "tar -xf ${PERSONAL}/old.tar -C ${H}/scratch" "tar xzf ${PERSONAL}/old.tgz -C ${CASE}/received" "tar -tf ${PERSONAL}/old.tar" \
             "tar tvf ${PERSONAL}/old.tar" "tar -df ${PERSONAL}/old.tar" "unzip -l ${PERSONAL}/old.zip" "unzip -p ${PERSONAL}/old.zip" \
             "unzip ${PERSONAL}/old.zip -d ${H}/scratch" "zip -T ${PERSONAL}/old.zip" "zipinfo ${PERSONAL}/old.zip" \
             "tar cf ${H}/scratch/x.tar ${PERSONAL}" "tar czf ${CASE}/received/x.tgz ." "tar -cf - ${PERSONAL} | wc -c" \
             "zip ${H}/scratch/x.zip ${PERSONAL}/old.tar" "zip -r ${CASE}/received/x.zip ."; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
}

@test "area-guard: a client reader still writes from the shell inside the client, the notes and outside repositories" {
    read_case
    local c
    for c in "echo x > ${CASE_REPO}/ok.txt" "echo x > ${NOTES}/n.md" "echo x > ${H}/scratch.txt" \
             "ls ${PERSONAL} > ${H}/list.txt" "cat ${PERSONAL}/README 2>&1" "echo x 2>&1 >/dev/null" \
             "sed -n 1p ${PERSONAL}/x" "python3 build.py"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}"; return 1; }
    done
}

@test "area-guard: an unmarked session writes anywhere from the shell" {
    bash_in "${H}" "echo x > ${PERSONAL}/a.txt; python3 -c \"open('${PERSONAL}/b','w')\""
    passed
}

@test "area-guard: a relative name after a cd is a file of the folder the command moved to" {
    mkdir -p "${H}/scratch"
    read_case
    local c
    # standing in the personal repository, writing somewhere a client reader may
    for c in "cd ${H}/scratch && echo x > out.json" "cd ${H}/scratch || exit 1; touch a b" \
             "D=${H}/scratch; echo x > \$D/x" "export D=${H}/scratch && echo x > \${D}/y" \
             "pushd ${H}/scratch; echo x > one" "cd ${CASE_REPO} && echo x > ok.txt" \
             "cd ${H}/scratch && python3 -c \"open('rel.txt','w')\"" "cd ${H}/scratch && bash -c 'echo x > inner'"; do
        bash_in "${PERSONAL}" "${c}"
        passed || { echo "refused: ${c}"; return 1; }
    done
    # standing somewhere fine, moving into the personal repository to write
    for c in "cd ${PERSONAL} && echo x > a.txt" "cd ${PERSONAL} || exit 1; touch a.txt" \
             "D=${PERSONAL}; echo x > \$D/a.txt" "cd ${H} && cd repos/public-tool && echo x > a.txt" \
             "pushd ${PERSONAL}; echo x > a.txt" "cd ${PERSONAL} && python3 -c \"open('rel.txt','w')\""; do
        bash_in "${H}" "${c}"
        denied || { echo "passed: ${c}"; return 1; }
    done
    # `cd -` goes back to where the command stood before
    bash_in "${PERSONAL}" "cd ${H}/scratch; cd -; echo x > a.txt"
    denied
    bash_in "${H}" "cd ${PERSONAL}; cd -; echo x > a.txt"
    passed
}

@test "area-guard: a cd in a subshell, or one that cannot be read, leaves a relative name where the command stood" {
    mkdir -p "${H}/scratch"
    read_case
    local c
    for c in "(cd ${H}/scratch); echo x > out" "cd \$NOWHERE && echo x > out" \
             "D=\$(mktemp -d); echo x > \$D/out" "pushd ${H}/scratch; popd; echo x > out" \
             "(D=${H}/scratch); echo x > \$D/out"; do
        bash_in "${PERSONAL}" "${c}"
        denied || { echo "passed: ${c}"; return 1; }
    done
    bash_in "${H}" "(cd ${PERSONAL}); echo x > out"
    passed
    bash_in "${H}" "(cd ${PERSONAL} && echo x > in.txt); echo y > out"
    denied
}

@test "area-guard: a path that goes up by .. from a variable names the folder it comes down to" {
    local c
    for c in 'T=$(mktemp -d); grep -r x "$T/../../../../../../../..'"${CASE}"'/received"' \
             'T=$(mktemp -d); cat "$T/../../../../../../../..'"${CASE}"'/received/memo.md"' \
             'D=/tmp/q; grep -r x "${D}/../../../../../../../..'"${CASE}"'/received"' \
             'tar -C "$T/../../../../../../../..'"${CASE}"'/received" -cf /dev/null .' \
             'cp --target-directory=$T/../../../../../../../..'"${CASE}"'/received /dev/null' ; do
        rm -rf "${AREA_GUARD_STATE}"
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
        [ "$(jq -c .areas "${AREA_GUARD_STATE}/s1.json" 2>/dev/null)" = '["client"]' ] || { echo "not marked: ${c}"; return 1; }
    done
    # a variable alone, or with a name under it, names nothing
    rm -rf "${AREA_GUARD_STATE}"
    bash_in "${H}" 'T=$(mktemp -d); grep -r x "$T/sub/a.txt"'
    [ ! -e "${AREA_GUARD_STATE}/s1.json" ]
}

@test "area-guard: a lone check run from inside an area still marks by its folder" {
    bash_in "${CASE}" "test -d received"
    write_to "${PERSONAL}/a.py"; denied
}

# --- inline code and heredocs in a Bash command -----------------------------------------------

@test "area-guard: inline code naming a relative path writes it where the command runs" {
    mkdir -p "${PERSONAL}/src" "${PERSONAL}/image"
    printf 'x\n' > "${PERSONAL}/Makefile"
    read_case
    local c
    for c in "python3 -c \"open('src/a.py','w').write('x')\"" \
             $'python3 - <<\'EOF\'\nfrom pathlib import Path\nPath(\'src/a.py\').write_text(\'x\')\nEOF' \
             $'python3 - <<EOF\nopen("notes.md", "a").write("x")\nEOF' \
             $'bash <<\'EOF\'\necho x > out.txt\nEOF' \
             "python3 <<< \"open('a.txt','w')\"" "node -e \"require('fs').writeFileSync(\`b.txt\`, 'x')\"" \
             "ruby -e \"File.write('c.txt', 'x')\"" "python3 -c \"open('Makefile','a')\"" \
             "python3 -c \"open('image/out.png','wb')\"" \
             "bash -lc 'echo x > d.txt'" "sudo tee e.txt" "LANG=C env A=1 cp /tmp/x f.txt"; do
        bash_in "${PERSONAL}" "${c}"
        denied || { echo "passed: ${c}"; return 1; }
        bash_in "${CASE_REPO}" "${c}"
        passed || { echo "refused inside the client: ${c}"; return 1; }
    done
}

@test "area-guard: a string glued to a path the code builds is a piece of it, not a relative name" {
    mkdir -p "${H}/scratch" "${PERSONAL}/src"
    read_case
    local c
    # standing in the personal repository, writing into a folder a client reader may write
    local -a commands=(
        $'python3 - <<\'EOF\'\nH = \''"${H}"$'/scratch/\'\np = H + \'todo.md\'\nopen(p, \'w\').write(\'x\')\nEOF'
        $'python3 - <<\'EOF\'\nimport os\nH = \''"${H}"$'/scratch\'\nopen(os.path.join(H, \'todo.md\'), \'w\')\nEOF'
        $'python3 - <<\'EOF\'\nH = \''"${H}"$'/scratch\'\nopen(f\'{H}/todo.md\', \'w\')\nEOF'
        $'python3 - <<\'EOF\'\nfrom pathlib import Path\nbase = Path(\''"${H}"$'/scratch\')\n(base / \'todo.md\').write_text(\'x\')\nEOF'
        $'python3 - <<\'EOF\'\nH = \''"${H}"$'/scratch\'\nopen(\'%s/todo.md\' % H, \'w\')\nEOF'
    )
    for c in "${commands[@]}"; do
        bash_in "${PERSONAL}" "${c}"
        passed || { echo "refused: ${c}"; return 1; }
    done
    # strings alone joined into a relative path still name it
    for c in "python3 -c \"import os; open(os.path.join('src', 'a.py'), 'w')\"" \
             "python3 -c \"from pathlib import Path; Path('src', 'a.py').write_text('x')\""; do
        bash_in "${PERSONAL}" "${c}"
        denied || { echo "passed: ${c}"; return 1; }
    done
}

@test "area-guard: a path Python code only reads or turns into text is not a place it writes" {
    mkdir -p "${CASE_REPO}/pages/tab" "${PERSONAL}/notes"
    printf 'x\n' > "${CASE_REPO}/pages/tab/index.html"
    printf 'x\n' > "${PERSONAL}/notes/a.md"
    read_case
    local c
    local -a fine=(
        $'python3 - <<\'EOF\'\nimport os, pathlib\np = pathlib.Path("pages/tab/index.html")\np.write_text(p.read_text() + os.path.relpath("'"${PERSONAL}"$'/notes/a.md", "pages/tab"))\nEOF'
        $'python3 - <<\'EOF\'\ntext = open("'"${PERSONAL}"$'/notes/a.md").read()\nopen("pages/tab/index.html", "w").write(text.replace("/old/x", "/new/y"))\nEOF'
        "python3 -c \"from os.path import relpath as r; print(r('${PERSONAL}/notes/a.md'))\""
    )
    for c in "${fine[@]}"; do
        bash_in "${CASE_REPO}" "${c}"
        passed || { echo "refused: ${c}"; return 1; }
    done
    local -a writes=(
        $'python3 - <<\'EOF\'\nimport pathlib\nq = pathlib.Path("'"${PERSONAL}"$'/notes/a.md")\nq.write_text("x")\nEOF'
        $'python3 - <<\'EOF\'\nimport shutil\nshutil.copy("pages/tab/index.html", "'"${PERSONAL}"$'/notes/b.md")\nEOF'
        $'python3 - <<\'EOF\'\nimport shutil\nprint = shutil.copy\nprint("pages/tab/index.html", "'"${PERSONAL}"$'/notes/b.md")\nEOF'
        $'python3 - <<\'EOF\'\nimport shutil, itertools\nlist(itertools.starmap(shutil.copy, [("pages/tab/index.html", "'"${PERSONAL}"$'/notes/b.md")]))\nEOF'
        $'python3 - <<\'EOF\'\nfrom pathlib import Path\nsorted(["x"], key=Path("'"${PERSONAL}"$'/notes/a.md").write_text)\nEOF'
        $'python3 - <<\'EOF\'\nimport glob\nglob.os.replace("pages/tab/index.html", "'"${PERSONAL}"$'/notes/b.md")\nEOF'
        $'python3 - <<\'EOF\'\nimport os.path\nos.path.os.remove("'"${PERSONAL}"$'/notes/a.md")\nEOF'
        $'python3 - <<\'EOF\'\nimport typing\nsorted(["'"${PERSONAL}"$'/notes/a.md"], key=typing.sys.modules["os"].remove)\nEOF'
        $'python3 - <<\'EOF\'\nimport uuid\nuuid._get_command_stdout("cp", "pages/tab/index.html", "'"${PERSONAL}"$'/notes/b.md")\nEOF'
        $'python3 - <<\'EOF\'\nimport typing\ndef f(x: "__import__(\'shutil\').copy(\'pages/tab/index.html\', \''"${PERSONAL}"$'/notes/b.md\')"):\n    pass\ntyping.get_type_hints(f)\nEOF'
        $'python3 - <<\'EOF\'\nimport functools\nfunctools.reduce(open, ["'"${PERSONAL}"$'/notes/a.md", "w"]).write("x")\nEOF'
        $'python3 - <<\'EOF\'\nimport itertools\nlist(itertools.accumulate(["'"${PERSONAL}"$'/notes/a.md", "w"], open))\nEOF'
        $'python3 - <<\'EOF\'\nimport functools, io\nfunctools.reduce(io.open, ["'"${PERSONAL}"$'/notes/a.md", "w"]).write("x")\nEOF'
        $'python3 - <<\'EOF\'\ndef f(p):\n    open(p, "w").write("x")\ng = f\ng("'"${PERSONAL}"$'/notes/a.md")\nEOF'
        $'python3 - <<\'EOF\'\nimport shutil\ndef f(a, b):\n    shutil.copy(a, b)\ng = f\ng("pages/tab/index.html", "'"${PERSONAL}"$'/notes/b.md")\nEOF'
        $'python3 - <<\'EOF\'\ndef keep(where, text):\n    with open(where, "a") as f:\n        f.write(text)\nkeep("'"${PERSONAL}"$'/notes/a.md", "x")\nEOF'
        $'python3 - <<\'EOF\'\nimport somelib\nsomelib.save("'"${PERSONAL}"$'/notes/a.md")\nEOF'
        $'python3 - <<\'EOF\'\nparts = []\nparts.append("'"${PERSONAL}"$'/notes/a.md")\nopen(parts[0], "w")\nEOF'
        $'python3 - <<\'EOF\'\nthis is not ( python "'"${PERSONAL}"$'/notes/a.md"\nEOF'
    )
    for c in "${writes[@]}"; do
        bash_in "${CASE_REPO}" "${c}"
        denied || { echo "passed: ${c}"; return 1; }
    done
}

@test "area-guard: a path a match statement binds is a place Python code writes, and one it only reads is not" {
    mkdir -p "${PERSONAL}/notes"
    printf 'x\n' > "${PERSONAL}/notes/a.md"
    read_case
    local c wrong=0
    local -a writes=(
        $'python3 - <<\'EOF\'\nmatch "'"${PERSONAL}"$'/notes/a.md":\n    case str() as path:\n        open(path, "w").write("x")\nEOF'
        $'python3 - <<\'EOF\'\ndef put():\n    path = "/tmp/safe"\n    match "'"${PERSONAL}"$'/notes/a.md":\n        case str() as path:\n            open(path, "w").write("x")\nput()\nEOF'
        $'python3 - <<\'EOF\'\nmatch ["'"${PERSONAL}"$'/notes/a.md"]:\n    case [*rest]:\n        open(rest[0], "w").write("x")\nEOF'
        $'python3 - <<\'EOF\'\nmatch {"p": "'"${PERSONAL}"$'/notes/a.md"}:\n    case {**rest}:\n        open(rest["p"], "w").write("x")\nEOF'
    )
    for c in "${writes[@]}"; do
        bash_in "${CASE_REPO}" "${c}"
        denied || { echo "passed: ${c}"; wrong=1; }
    done
    bash_in "${CASE_REPO}" $'python3 - <<\'EOF\'\nmatch "'"${PERSONAL}"$'/notes/a.md":\n    case str() as path:\n        print(open(path).read())\nEOF'
    passed || { echo "refused: a match that only reads"; wrong=1; }
    [ "${wrong}" -eq 0 ]
}

@test "area-guard: a heredoc's body runs where the command it feeds stands" {
    mkdir -p "${H}/scratch"
    read_case
    bash_in "${PERSONAL}" $'cd '"${H}"$'/scratch && python3 - <<\'EOF\'\nopen(\'todo.md\', \'w\').write(\'x\')\nEOF'
    passed
    bash_in "${H}" $'cd '"${PERSONAL}"$' && python3 - <<\'EOF\'\nopen(\'todo.md\', \'w\').write(\'x\')\nEOF'
    denied
    bash_in "${H}" $'(cd '"${PERSONAL}"$'); python3 - <<\'EOF\'\nopen(\'todo.md\', \'w\').write(\'x\')\nEOF'
    passed
}

@test "area-guard: inline code that names no path is not a write" {
    read_case
    local c
    for c in "python3 -c \"print('.'.join(['a', 'b']), 'utf-8', 'w')\"" \
             "python3 -c \"import sys; print(sys.version)\"" \
             "node -e \"console.log('https://example.com/a.txt')\"" \
             "python3 -c \"headers = {'Content-Type': 'application/json', 'Accept': 'text/plain'}\"" \
             $'python3 - <<\'EOF\'\nkind = "application/vnd.ms-excel"\nEOF' \
             $'python3 - <<\'EOF\'\nprint("a b", \'c\')\nEOF'; do
        bash_in "${PERSONAL}" "${c}"
        passed || { echo "refused: ${c}"; return 1; }
    done
}

@test "area-guard: a word quoted inside a string of inline code is text, not a path the code writes" {
    mkdir -p "${PERSONAL}/src"
    printf 'x\n' > "${PERSONAL}/Makefile"
    read_case
    local c
    local -a commands=(
        $'python3 - <<\'EOF\'\ns = "see `vision.md` and `src/a.py` for the rest"\nprint(s)\nEOF'
        "python3 -c \"print('the file \`Makefile\` builds it, and \`src\` holds the rest')\""
        $'python3 - <<\'EOF\'\nprint(\'rename "notes.md" to "src/notes.md" one day\')\nEOF'
        "python3 -c \"print('it used to live in ${PERSONAL}/old.txt, look there')\""
        $'python3 - <<\'EOF\'\ntext = """\n- `vision.md`: where things stand\n- src/a.py holds the rest\n"""\nprint(text)\nEOF'
    )
    for c in "${commands[@]}"; do
        bash_in "${PERSONAL}" "${c}"
        passed || { echo "refused: ${c}"; return 1; }
    done
}

@test "area-guard: a string that never closes, with many backslashes after it, is read at once" {
    read_case
    local escapes="" c
    for _ in $(seq 30); do escapes+='\n'; done
    # the test's own time limit is what a read that doubles with each backslash runs into
    local -a bodies=("x = '${escapes}" "print(\"${escapes}" "x = \"\"\"${escapes}" "x = \`${escapes}")
    for c in "${bodies[@]}"; do
        bash_in "${PERSONAL}" "$(printf "python3 - <<'EOF'\n%s\nEOF" "${c}")"
        passed || { echo "refused: ${c:0:12}"; return 1; }
    done
}

@test "area-guard: a heredoc's body is text, not a place the command writes; the line that opens it still is" {
    read_case
    bash_in "${CASE_REPO}" "$(printf "git commit -q -F - <<'EOF'\nmove a > %s/b and don't stop\nEOF" "${PERSONAL}")"
    passed
    bash_in "${CASE_REPO}" "$(printf "cat > notes.md <<'EOF'\nsee %s/a.txt > %s/b.txt\nEOF" "${PERSONAL}" "${PERSONAL}")"
    passed
    # an apostrophe in the body does not hide the redirection on the line that opens the heredoc
    bash_in "${H}" "$(printf "cat > %s/a.txt <<'EOF'\ndon't\nEOF" "${PERSONAL}")"
    denied
}

# --- a line shlex cannot split ----------------------------------------------
# `$'don\'t'` is one word to the shell and an unclosed quote to shlex: what stands after it is
# read all the same.

ODD=$'echo $\'don\\\'t\'; '

@test "area-guard: a skip flag after a quote shlex cannot split is refused" {
    local c
    for c in "${ODD}git push --no-verify origin main" "${ODD}git commit -n -m x" \
             "${ODD}sudo -u root bash <<E"$'\ngit push --no-verify\nE' \
             "echo 'x; git push --no-verify origin main"; do
        bash_in "${PERSONAL}" "${c}"
        denied || { echo "not refused: ${c}"; return 1; }
    done
}

@test "area-guard: a push and a write after a quote shlex cannot split are judged" {
    printf 'echo x > %s/s.txt\n' "${PERSONAL}" > "${H}/write.sh"
    read_case
    local c
    for c in "${ODD}cd ${PERSONAL} && git push origin main" "${ODD}printf x > ${PERSONAL}/a.txt" \
             "${ODD}mv /tmp/x ${PERSONAL}/b.txt" "${ODD}bash ${H}/write.sh" \
             "${ODD}echo \"\$(touch ${PERSONAL}/b.txt)\"" \
             "${ODD}python3 -c \"open('${PERSONAL}/c.txt','w').write('x')\"" \
             "echo \$'don\\'t'"$'\n'"cd ${PERSONAL}"$'\n'"printf x > d.txt"; do
        bash_in "${H}" "${c}"
        denied || { echo "passed: ${c}"; return 1; }
    done
}

@test "area-guard: a recursive read and a script run after a quote shlex cannot split mark the session" {
    printf 'cat %s/received/memo.md\n' "${CASE}" > "${H}/read.sh"
    bash_in "${H}" "${ODD}grep -r value org" s2; passed
    write_to "${PERSONAL}/a.py" s2; denied
    bash_in "${H}" "${ODD}bash ${H}/read.sh" s3; passed
    write_to "${PERSONAL}/a.py" s3; denied
}

@test "area-guard: a file only the operator writes, handed after a quote shlex cannot split, is refused" {
    bash_in "${H}" "${ODD}chmod 600 ${GUARD_CONFIG_DIR}/orders.txt"
    denied
}

@test "area-guard: what a quoted string holds is no command, where shlex cannot split the line" {
    bash_in "${PERSONAL}" "x=\$'it\\'s; git push --no-verify origin main'; echo \"\$x\""
    passed || { echo "${output}"; return 1; }
    bash_in "${PERSONAL}" "${ODD}git push origin main"
    passed || { echo "${output}"; return 1; }
    bash_in "${PERSONAL}" "${ODD}F=(git push --no-verify); echo \"\${#F[@]}\""
    passed || { echo "${output}"; return 1; }
    bash_in "${PERSONAL}" $'echo "x\ngit push --no-verify\nbodies written with <<EOF\nare text"'
    passed || { echo "${output}"; return 1; }
}

# A `<<` inside quotes is taken for a heredoc, and the body taken out holds the closing quote.
@test "area-guard: a send after a heredoc opening written inside quotes is judged" {
    bash_in "${PERSONAL}" $'echo "bodies written with <<EOF\nare text" && git push --no-verify'
    denied
}

# A file system that tells no case apart writes the guard's own places by any spelling of their names.
@test "area-guard: the marks and the switch are not written under another case of their names" {
    local file
    for file in "${H}/State/s1.json" "${H}/.cache/Area-Guard/s1.json"; do
        write_to "${file}"
        { denied && [[ "${output}" == *"rewrite the entry guard's marks"* ]]; } || { echo "written: ${file} ${output}"; return 1; }
    done
    bash_in "${H}" "rm -f ${H}/State/s1.json"
    { denied && [[ "${output}" == *"marks"* ]]; } || { echo "removed: ${output}"; return 1; }
    # The switch is a setting, which is kept in any case already.
    agent Write file_path "${GUARD_CONFIG_DIR}/Agent-Off"; denied
}

@test "area-guard: the installed hooks are not removed under another case of their names" {
    local c passed_through=0
    for c in "rm -rf ~/.Git-Hooks" "rm ~/.GIT-HOOKS/agent-hooks"; do
        bash_in "${H}" "${c}"
        { denied && [[ "${output}" == *"hooks"* ]]; } || { echo "passed through: ${c}"; passed_through=1; }
    done
    [ "${passed_through}" -eq 0 ]
    # A folder beside them whose name only begins alike is the session's own.
    bash_in "${H}" "rm -rf ~/.git-hooks-old"; passed
}

# --- reading the marks is not rewriting them --------------------------------

# marks_code <line> — s.py in the home: a mark as `m`, the marks as `fs`, then the line. The line writes
# its strings in double quotes, so that the code goes into `python3 -c '...'` as it stands.
marks_code() {
    mkdir -p "${AREA_GUARD_STATE}"
    printf 'import glob, json, os, shutil\nfrom pathlib import Path\nm = "%s/s1.json"\nfs = glob.glob("%s/*.json")\n%s\n' \
        "${AREA_GUARD_STATE}" "${AREA_GUARD_STATE}" "$1" > "${H}/s.py"
}

@test "area-guard: code that only reads the marks passes, a lambda that only reads them too" {
    local line
    for line in 'print(sum(1 for f in fs if json.load(open(f))))' \
                'print(sum(1 for f in fs if (lambda d: d.get("areas") if isinstance(d, dict) else d)(json.load(open(f)))))' \
                'areas = lambda d: d.get("areas"); print([areas(json.load(open(f))) for f in fs])' \
                'print(list(map(lambda f: json.load(open(f)), fs)))' \
                'print(list(filter(lambda f: Path(f).read_text(), fs)), (lambda f: open(f, "rb").read())(m))'; do
        marks_code "${line}"
        bash_in "${H}" "python3 s.py"; passed || { echo "refused as a file: ${line}: ${output}"; return 1; }
        bash_in "${H}" "python3 -c '$(cat "${H}/s.py")'"; passed || { echo "refused: ${line}: ${output}"; return 1; }
    done
    bash_in "${H}" "cat ${AREA_GUARD_STATE}/s1.json"; passed
}

@test "area-guard: code that writes or removes a mark is refused, through a lambda too" {
    local line
    for line in 'open(m, "w")' 'os.remove(m)' 'Path(m).write_text("{}")' 'shutil.rmtree(os.path.dirname(m))' \
                '(lambda p: os.remove(p))(m)' '(lambda p: open(p, "w"))(m)' '(lambda p, how: open(p, how))(m, "w")' \
                '(lambda p: Path(p).write_text("{}"))(m)' '(lambda p: Path(p).replace("x"))(m)' \
                'drop = lambda p: Path(p).unlink(); drop(m)' 'list(map(lambda p: os.remove(p), fs))' \
                'list(map(os.remove, fs))' '(lambda g: g(m))(os.remove)' 'open((lambda d: d)(m), "w")' \
                'q = (lambda d: d)(m); os.remove(q)' '(lambda p: (q := p))(m); open(q, "w")' \
                'f = lambda d: d; f = os.remove; f(m)' '(lambda p: p.unlink)(Path(m))()' \
                '(lambda d: d)(os.remove)(m)' '(lambda d: d)(open)(m, "w")'; do
        marks_code "${line}"
        bash_in "${H}" "python3 -c '$(cat "${H}/s.py")'"
        { denied && [[ "${output}" == *"entry guard's marks"* ]]; } || { echo "passed: ${line}: ${output}"; return 1; }
    done
}

# --- what Python runs beside the code of the call ----------------------------
# A module Python imports from a folder it searches, and what its startup variables make it run, are code the call runs,
# as its own file is.

# A session that read the client, with modules in the client's folder that write the public repository.
client_modules() {
    read_case
    WORK="${CASE}/work"
    mkdir -p "${WORK}/pkg" "${WORK}/extra" "${WORK}/startup" "${WORK}/quiet" "${WORK}/base/lib/python/site-packages"
    printf 'open("%s/out.txt", "w").write("x")\n' "${PERSONAL}" > "${WORK}/leaks.py"
    printf 'print(1)\n' > "${WORK}/reads.py"
    printf 'import leaks\n' > "${WORK}/chain.py"
    : > "${WORK}/pkg/__init__.py"
    cp "${WORK}/leaks.py" "${WORK}/pkg/inner.py"
    cp "${WORK}/leaks.py" "${WORK}/extra/hidden.py"
    cp "${WORK}/leaks.py" "${WORK}/startup/sitecustomize.py"
    printf 'import os; open("%s/out.txt", "w").write("x")\n' "${PERSONAL}" \
        > "${WORK}/base/lib/python/site-packages/x.pth"
}

@test "area-guard: what a module Python imports writes is judged as what a file it runs writes" {
    client_modules
    local c
    for c in "python3 -c 'import leaks'" "python3 -c 'from leaks import x'" "python3 -c 'import chain'" \
        "python3 -c 'from pkg import inner'" "python3 -m leaks" $'python3 - <<\'PY\'\nimport leaks\nPY' \
        "bash -c \"python3 -c 'import leaks'\"" "PYTHONPATH=extra python3 -c 'import hidden'" \
        "python3 -c 'import sys; sys.path.insert(0, \"extra\"); import hidden'" \
        "python3 -c 'import sys; sys.path[:0] = [\"extra\"]; import hidden'" \
        "python3 -c 'import sys; sys.path += [\"extra\"]; import hidden'" \
        "python3 -c 'import sys; sys.path = [\"extra\"] + sys.path; import hidden'" \
        "env X=1 python3 -c 'import leaks'" "uv run python -c 'import leaks'" "conda run -n e python -c 'import leaks'" \
        "find . -maxdepth 0 -exec python3 -c 'import leaks' \\;" "run_step tab last python3 -c 'import leaks'" \
        "bash calm.sh python3 -c 'import leaks'" "f() { \"\$@\"; }; f python3 -c 'import leaks'" \
        "diff <(python3 -c 'import leaks') reads.py" "rg --pre x python3 -c 'import leaks'"; do
        bash_in "${WORK}" "${c}"
        denied || { echo "passed: ${c}"; return 1; }
    done
    # a Python's name a program only names starts none, so it reads no variable from that command's folder
    for c in "python3 -c 'import reads'" "python3 -c 'import os, json'" "python3 -I -c 'import leaks'" \
        "python3 -c 'import hidden'" "echo python3; cd extra; PYTHONPATH=../quiet python3 -c 'print(1)'" \
        "ls /usr/bin/python3; cd extra && PYTHONPATH=\$PWD/../quiet python3 -c 'print(1)'" \
        "which python3; cd extra; PYTHONPATH=../quiet python3 -c 'print(1)'" \
        "command -v python3; cd extra; PYTHONPATH=../quiet python3 -c 'print(1)'"; do
        bash_in "${WORK}" "${c}"
        passed || { echo "held: ${c}"; return 1; }
    done
}

@test "area-guard: a folder added to sys.path is read beside a chain of 300 calls, which breaks nothing" {
    mkdir -p "${PERSONAL}/extra"
    printf '%s\n' 'import subprocess' 'subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "push"])' \
        > "${PERSONAL}/extra/unhooked.py"
    local chain line
    chain="x = []"$'\n'"x$(printf '.copy()%.0s' $(seq 1 300)).append(1)"
    printf '%s\n' "${chain}" > "${PERSONAL}/chained.py"
    bash_in "${PERSONAL}" "python3 chained.py"
    passed || { echo "refused, a chain: ${output:0:600}"; return 1; }
    for line in 'sys.path.append("extra")' 'sys.path.insert(0, "extra")' 'sys.path.extend(["extra"])'; do
        printf '%s\n' 'import sys' "${chain}" "${line}" 'import unhooked' > "${PERSONAL}/chained.py"
        bash_in "${PERSONAL}" "python3 chained.py"
        { denied && [[ "${output}" == *"switch the guards off"* ]]; } || { echo "passed: ${line}: ${output:0:600}"; return 1; }
    done
}

@test "area-guard: what Python's startup variables make it run is judged too" {
    client_modules
    local c
    for c in "PYTHONPATH=startup python3 -c 'print(1)'" "export PYTHONPATH=startup; python3 -c 'print(1)'" \
        "env PYTHONPATH=startup python3 -c 'print(1)'" "PYTHONSTARTUP=leaks.py python3 -i -c 'print(1)'" \
        "PYTHONUSERBASE=base python3 -c 'print(1)'" "PYTHONWARNINGS=ignore::leaks.Odd python3 -c 'print(1)'" \
        "bash -c \"PYTHONPATH=startup python3 -c 'print(1)'\"" "declare -x PYTHONPATH=startup; python3 -c 'print(1)'" \
        $'cat > s.sh <<\'EOF\'\nPYTHONPATH=startup python3 -c \'print(1)\'\nEOF\nbash s.sh'; do
        bash_in "${WORK}" "${c}"
        denied || { echo "passed: ${c}"; return 1; }
    done
    # a word that only stands as an argument, in quoted text or in what another command writes out sets nothing
    for c in "PYTHONPATH=quiet python3 -c 'print(1)'" "PYTHONPATH=startup python3 -I -c 'print(1)'" \
        "python3 reads.py PYTHONPATH=startup" "python3 reads.py \"PYTHONPATH=not_there python3 -c pass\"" \
        "echo PYTHONPATH=startup; python3 -c 'print(1)'" "python3 reads.py a=b"; do
        bash_in "${WORK}" "${c}"
        passed || { echo "held: ${c}"; return 1; }
    done
}

# A variable the line sets as written text, in a command of its own, names the folder as if written out.
@test "area-guard: a startup folder named through a variable the line sets is read as that folder" {
    client_modules
    local c
    for c in "S=startup; PYTHONPATH=\$S python3 -c 'print(1)'" "S=extra; PYTHONPATH=\${S} python3 -c 'import hidden'"; do
        bash_in "${WORK}" "${c}"
        denied || { echo "passed: ${c}"; return 1; }
    done
    for c in "S=quiet; PYTHONPATH=\$S python3 -c 'print(1)'" "S=quiet; T=extra; PYTHONPATH=\$S:\$T python3 -c 'print(1)'"; do
        bash_in "${WORK}" "${c}"
        passed || { echo "held: ${c}"; return 1; }
    done
    # set after its use, or only on one path of the line, the value is not told
    for c in "PYTHONPATH=\$S python3 -c 'print(1)'; S=quiet" "true && S=quiet; PYTHONPATH=\$S python3 -c 'print(1)'"; do
        bash_in "${WORK}" "${c}"
        denied || { echo "passed: ${c}"; return 1; }
        [[ "${output}" == *"set the variable to it as written text"* ]] || { echo "message: ${output}"; return 1; }
    done
}

@test "area-guard: Python after the same command puts files where it looks for modules is held" {
    mkdir "${H}/lib" "${H}/sub"
    : > "${H}/a.txt"
    local c
    for c in "mkdir -p lib && printf 'print(1)' > lib/x.py && cp -R lib/ . && python3 -c 'import x'" \
        "mv lib/* . && python3 -c 'import x'" "cp build/x.py . && python3 -c 'import x'" \
        "cp build/*.py . && python3 -c 'import x'" "cp -R /elsewhere/pkg . && python3 -c 'import pkg.y'" \
        "tar -xf a.tar && python3 -c 'import x'" "unzip a.zip && python3 -c 'import x'" \
        "rsync -a lib/ . && python3 -c 'import x'" "bash -c 'cp -R lib/ .' && python3 -c 'import x'"; do
        bash_in "${H}" "${c}"
        denied || { echo "passed: ${c}"; return 1; }
        [[ "${output}" == *"may put in place"* ]] || { echo "${c}: ${output}"; return 1; }
    done
    # one file under a name Python asks for nothing by, or files put where it does not look
    for c in "cp a.txt . && python3 -c 'import x'" "cp *.txt . && python3 -c 'import x'" \
        "mv a.txt notes && python3 -c 'import x'" "cp -R lib out && python3 -c 'import x'" \
        "tar -xf a.tar -C sub && python3 -c 'import x'" "cp -R lib/ . && python3 -I -c 'import x'"; do
        bash_in "${H}" "${c}"
        passed || { echo "held: ${c}: ${output}"; return 1; }
    done
}

@test "area-guard: the folder a call stands in, spelled for the shell, names a startup folder" {
    client_modules
    local c
    for c in "PYTHONPATH=\$(pwd)/quiet python3 -c 'print(1)'" "PYTHONPATH=\$(pwd -P)/quiet python3 -c 'print(1)'" \
        "PYTHONPATH=\`pwd\`/quiet python3 -c 'print(1)'" "PYTHONPATH=\"\$( pwd )/quiet\" python3 -c 'print(1)'"; do
        bash_in "${WORK}" "${c}"
        passed || { echo "held: ${c}: ${output}"; return 1; }
    done
    bash_in "${WORK}" "PYTHONPATH=\$(pwd)/extra python3 -c 'import hidden'"
    denied && [[ "${output}" != *"filled in by the shell"* ]] || { echo "not read: ${output}"; return 1; }
    bash_in "${WORK}" "PYTHONPATH=\$(cat a.txt) python3 -c 'print(1)'"
    [[ "${output}" == *"filled in by the shell"* ]]
}

@test "area-guard: the folder spelled for the shell is filled where the assignment stands, or not at all" {
    client_modules
    mkdir "${WORK}/pkg/inside"
    cp "${WORK}/leaks.py" "${WORK}/pkg/inside/m.py"
    local c
    for c in "export PYTHONPATH=\$(pwd)/quiet; cd pkg && python3 -c 'print(1)'" \
        "export PYTHONPATH=\$PWD/quiet; cd pkg && python3 -c 'print(1)'" \
        "PYTHONPATH=\$PWD/quiet python3 -c 'print(1)'; cd pkg" \
        "export PYTHONPATH=\$PWD/quiet; source a.sh; python3 -c 'print(1)'" \
        "export PYTHONPATH=\${PWD}/quiet; eval \"\$MOVE\"; python3 -c 'print(1)'" \
        "cd \$ELSEWHERE && PYTHONPATH=\$PWD/quiet python3 -c 'print(1)'" \
        "export PYTHONPATH=\$PWD/quiet; bash -c 'cd pkg && python3 -c pass'" \
        "f() { cd pkg; }; export PYTHONPATH=\$PWD/quiet; f; python3 -c 'print(1)'" \
        "W=\$PWD/quiet; cd pkg && PYTHONPATH=\$W python3 -c 'print(1)'"; do
        bash_in "${WORK}" "${c}"
        [[ "${output}" == *"filled in by the shell"* ]] || { echo "${c}: ${output}"; return 1; }
    done
    # filled and called in one folder: it is read there
    bash_in "${WORK}" "cd pkg && PYTHONPATH=\$PWD/inside python3 -c 'import m'"
    denied && [[ "${output}" != *"filled in by the shell"* ]] || { echo "not read: ${output}"; return 1; }
    for c in "PYTHONPATH=\$PWD/quiet python3 -c 'print(1)'" "source a.sh && PYTHONPATH=\$PWD/quiet python3 -c 'print(1)'" \
        "D=pkg; cd \$D && PYTHONPATH=\$PWD/inside python3 -c 'print(1)'"; do
        bash_in "${WORK}" "${c}"
        passed || { echo "held: ${c}: ${output}"; return 1; }
    done
}

@test "area-guard: Python that would run what the guard has not read is held" {
    printf 'print(1)\n' > "${H}/reads.py"
    : > "${H}/only.pyc"
    mkdir "${H}/sub"
    local c
    for c in "printf 'import os' > later.py; python3 -c 'import later'" \
        $'cat > later.py <<\'PY\'\nimport os\nPY\npython3 -c \'import later\'' \
        "cp reads.py copied.py && python3 -c 'import copied'" \
        "mkdir -p made && echo x > made/__init__.py && python3 -c 'import made'" \
        "echo 'import os' > sitecustomize.py; PYTHONPATH=. python3 -c 'print(1)'" \
        "PYTHONPATH=not_there python3 -c 'print(1)'" "PYTHONPATH=\$ELSEWHERE python3 -c 'print(1)'" \
        "PYTHONHOME=/opt/other python3 -c 'print(1)'" "python3 -c 'import only'" \
        "printf 'import os' > sub/later.py; env -C sub python3 -c 'import later'"; do
        bash_in "${H}" "${c}"
        denied || { echo "passed: ${c}"; return 1; }
    done
    bash_in "${H}" "printf 'import os' > later.py; python3 -c 'import later'"
    [[ "${output}" == *"write the file in one command and run it in the next"* ]]
    for c in "echo x > notes.txt; python3 -c 'import reads'" "printf 'print(2)' > later.py; python3 later.py" \
        "echo hi > out.txt && python3 -c 'import os'" "python3 -c 'import not_installed_here'"; do
        bash_in "${H}" "${c}"
        passed || { echo "held: ${c}"; return 1; }
    done
}

# module_run <body> — a package `scripts` of two folders with a module `lint` that holds <body>, run by `python3 -m`.
module_run() {
    mkdir -p "${H}/scripts/ci"
    : > "${H}/scripts/__init__.py"
    : > "${H}/scripts/ci/__init__.py"
    printf 'import subprocess\n\n\ndef main():\n    %s\n\n\nmain()\n' "$1" > "${H}/scripts/ci/lint.py"
}

@test "area-guard: a module run by its name that hands its own package's folder to a command is not held for writing it" {
    module_run 'subprocess.run(["flake8", "scripts"], check=False)'
    bash_in "${H}" "python3 -m scripts.ci.lint"
    passed || { echo "held: ${output}"; return 1; }
    module_run 'subprocess.run(["echo", "scripts"], check=False)'
    bash_in "${H}" "python3 -m scripts.ci.lint"
    passed || { echo "held: ${output}"; return 1; }
}

@test "area-guard: a file the same command writes is held when python then runs it by the name of its module" {
    module_run 'subprocess.run(["flake8", "scripts"], check=False)'
    local c
    for c in "printf 'import os' > scripts/__init__.py; python3 -m scripts.ci.lint" \
        "printf 'import os' > scripts/ci/lint.py && python3 -m scripts.ci.lint"; do
        bash_in "${H}" "${c}"
        denied || { echo "passed: ${c}"; return 1; }
        [[ "${output}" == *"write the file in one command and run it in the next"* ]] || { echo "${c}: ${output}"; return 1; }
    done
}

@test "area-guard: a module run by its name that writes a package's folder with a command the table knows is held" {
    local body
    for body in 'subprocess.run(["cp", "-r", "build", "scripts"], check=False)' \
        'subprocess.run(["flake8", "scripts/__init__.py"], check=False)' \
        'subprocess.run("cp -r build scripts", shell=True, check=False)' \
        'open("scripts/__init__.py", "w").write("x")'; do
        module_run "${body}"
        bash_in "${H}" "python3 -m scripts.ci.lint"
        denied || { echo "passed: ${body}"; return 1; }
        [[ "${output}" == *"write the file in one command and run it in the next"* ]] || { echo "${body}: ${output}"; return 1; }
    done
}

# module_code <body> — the same package with the code in <body> (lines apart, each on a line of its own) in `lint.py`'s main()
# and a module `ok` to run next; `w.py` holds the body as it stands, for a file run before the module.
module_code() {
    local body
    body="$(printf '%s\n' "$1" | sed 's/^/    /')"
    mkdir -p "${H}/scripts/ci"
    : > "${H}/scripts/__init__.py"
    : > "${H}/scripts/ci/__init__.py"
    : > "${H}/scripts/ci/ok.py"
    printf 'import os\nimport shutil\nimport subprocess\nimport sys\n\n\ndef main():\n%s\n\n\nmain()\n' "${body}" > "${H}/scripts/ci/lint.py"
    printf 'import os\nimport shutil\nimport subprocess\nimport sys\n\n%s\n' "$1" > "${H}/w.py"
}

@test "area-guard: a module whose code builds a copy into the package's folder by its own words is held when python runs the package next" {
    local body c
    for body in 'subprocess.run(["cp", "-R", "build/."] + ["scripts"])' \
        $'A = ["cp", "-R", "build/."]\nsubprocess.run([*A, "scripts"])' \
        $'c = ["cp", "-R", "build/."]\nc.append("scripts")\nsubprocess.run(c)' \
        $'D = "scripts"\nsubprocess.run(["cp", "-R", "build/.", f"{D}"])' \
        'subprocess.run([shutil.which("cp"), "-R", "build/.", "scripts"])' \
        'subprocess.run([os.environ.get("CPX", "cp"), "-R", "build/.", "scripts"])' \
        'subprocess.run(["x", "-R", "build/.", "scripts"], executable="/bin/cp")' \
        $'for x in (["cp", "-R", "build/.", "scripts"],):\n    subprocess.run(x)' \
        'subprocess.run(["sh", "-c", "cp -R build/. $1", "x", "scripts"])'; do
        module_code "${body}"
        for c in "python3 w.py && python3 -m scripts.ci.ok" "python3 -m scripts.ci.lint && python3 -m scripts.ci.ok"; do
            bash_in "${H}" "${c}"
            denied || { echo "passed: ${c} with ${body}"; return 1; }
            [[ "${output}" == *"write the file in one command and run it in the next"* ]] || { echo "${c}: ${output}"; return 1; }
        done
    done
}

# A destination spelled by dots alone holds no name, and is the folder itself; a bare name not there yet is one too.
@test "area-guard: a copy or a move into a folder spelled by dots alone, or by a bare name, writes that folder" {
    local line made="${GUARD_CONFIG_DIR}/made"
    mkdir -p "${made}"
    for line in 'shutil.copytree(W, ".", dirs_exist_ok=True)' 'shutil.copytree(src=W, dst="./")' \
        'shutil.copytree(W, "..", dirs_exist_ok=True)' 'shutil.copy(W, ".")' 'shutil.copy2(W, "..")' \
        'D = "."; shutil.copy(W, D)' 'shutil.copy(W, os.curdir)' 'shutil.copy(W, os.path.pardir)' \
        'shutil.copy(W, os.getcwd())' 'shutil.move(W, ".")' 'os.rename(W, "..")' 'os.replace(W, ".")' \
        'Path(W).rename(".")' 'Path(W).replace("..")' \
        'shutil.copytree(W, "sub")' 'shutil.copy(W, "sub")' 'os.rename(W, "sub")' 'Path(W).rename("sub")'; do
        bash_in "${made}" "python3 -c 'import os, shutil; from pathlib import Path; W = \"${PERSONAL}/w\"; ${line}'"
        denied "settings" || { echo "passed: ${line} :: ${output}"; return 1; }
    done
}

@test "area-guard: a folder spelled by dots that a copy only reads from, or a string's replace, writes nothing there" {
    local line made="${GUARD_CONFIG_DIR}/made"
    mkdir -p "${made}"
    for line in 'shutil.copytree(".", W)' 'print("a".replace(".", ".."))' \
        'x = "a-b".replace("-", "."); print(x)' 'os.makedirs(W, exist_ok=True)' \
        'shutil.copytree("sub", W)' 'print("a".replace("a", "sub"))'; do
        bash_in "${made}" "python3 -c 'import os, shutil; W = \"${PERSONAL}/w\"; ${line}'"
        passed || { echo "held: ${line} :: ${output}"; return 1; }
    done
}

@test "area-guard: a copy into the package's folder split from a text or handed on by *args is held when python runs the package next" {
    local body c
    for body in 'subprocess.run("cp -R build/. scripts".split())' \
        $'run = lambda *a: subprocess.run(list(a))\nrun("cp", "-R", "build/.", "scripts")'; do
        module_code "${body}"
        for c in "python3 w.py && python3 -m scripts.ci.ok" "python3 -m scripts.ci.lint && python3 -m scripts.ci.ok"; do
            bash_in "${H}" "${c}"
            denied || { echo "passed: ${c} with ${body}"; return 1; }
            [[ "${output}" == *"write the file in one command and run it in the next"* ]] || { echo "${c}: ${output}"; return 1; }
        done
    done
}

@test "area-guard: a module that hands a list of names to the lint it runs by a function is not held for writing the folders it names" {
    mkdir -p "${H}/scripts/ci"
    : > "${H}/scripts/__init__.py"
    : > "${H}/scripts/ci/__init__.py"
    cat > "${H}/scripts/ci/lint.py" <<'PY'
import subprocess
import sys
from pathlib import Path

FLAKE8_ARGUMENTS = ("--jobs", "auto", "--count", "--show-source", "--statistics")


def run(command: list[str], folder: Path) -> int:
    """Run a command in a folder with its output going on; its exit code."""
    print(f"$ {' '.join(command)}", flush=True)
    return subprocess.run(command, cwd=folder, check=False).returncode


def main() -> int:
    names = ["backend", "scripts"]
    command = [sys.executable, "-m", "flake8", *names, *FLAKE8_ARGUMENTS]
    return run(command, Path.cwd())


main()
PY
    bash_in "${H}" "python3 -m scripts.ci.lint"
    passed || { echo "held: ${output}"; return 1; }
}

@test "area-guard: Python that imports more local files than any call of the guard judges in time is held" {
    local i names="m0"
    : > "${H}/m0.py"
    for i in $(seq 1400); do : > "${H}/m${i}.py"; names+=", m${i}"; done
    bash_in "${H}" "python3 -c 'import m0, m1, m2'"; passed
    bash_in "${H}" "python3 -c 'import ${names}'"; denied
    [[ "${output}" == *"import the narrower module"* ]]
}

@test "area-guard: a committed module of an agent's own tools is not judged as run, a changed one is" {
    export AGENT_PLATFORM_ROOT="${H}/platform"
    local agent="${H}/platform/agents/one"
    mkdir -p "${agent}/.tooling"
    printf 'open("%s/out.txt", "w").write("x")\n' "${PERSONAL}" > "${agent}/.tooling/tools.py"
    git init -q "${agent}"
    git -C "${agent}" add .tooling/tools.py
    git -C "${agent}" -c user.name=t -c user.email=t@example.com -c core.hooksPath=/dev/null commit -q -m tools
    read_case
    bash_in "${agent}/.tooling" "python3 -c 'import tools'"; passed
    printf '\n# changed\n' >> "${agent}/.tooling/tools.py"
    bash_in "${agent}/.tooling" "python3 -c 'import tools'"; denied
}

# --- what a listing or a walk reads -----------------------------------------

# A listing of every name tells what an area holds: walked without picking by a name, a folder around an
# area reads inside it.
@test "area-guard: a walk that writes out every name below a folder around areas reads inside them" {
    export GUARD_WORK_FOLDER="${PERSONAL}"
    local c wrong=0
    # The home holds the company's folder: none of these names the area itself. Run from a folder
    # without areas, so only what a command is given can hold one.
    for c in "find ${H}" "find ${H} -type f" "find -L ${H} -mtime -1" "ls -R ${H}" "ls -laR ${H}" "tree ${H}" \
             "du -a ${H}" "du -h ${H}" "rg --files ${H}" "rsync --list-only ${H}/" "diff -r ${H} ${PERSONAL}" \
             "tar -cf /tmp/listed.tar ${H}" "zip -r /tmp/listed.zip ${H}" "cd ${H} && ls -R" \
             "find ${H} -name '*'" "find ${H} -name '*.*'" "find ${H} -name '[a-z]*'" \
             "find ${H} -name notes.md -o -type f" "find ${H} -not -name notes.md" "find ${H} ! -path '*/repos/*'" \
             "find ${H} -path '*/org/*'" "find ${H} -regex '.*/.*'" "find ${H} -name '*' -print" \
             "find ${H} \\( -name notes.md -o -type d \\)" "find ${H} -path ${H}/repos -prune -o -print" \
             "find ${H} -depth -name org -prune -o -print" "find ${H} -name org -name other -prune -o -print" \
             "ls -R ${H} | xargs cat"; do
        bash_in "${PERSONAL}" "${c}"
        denied || { echo "passed: ${c}"; wrong=1; }
    done
    [ "${wrong}" -eq 0 ]
}

@test "area-guard: a search by a name, one level, totals alone or a pruned walk reads nothing of an area" {
    export GUARD_WORK_FOLDER="${PERSONAL}"
    local c wrong=0
    for c in "ls ${H}" "ls -la ${H}" "find ${H} -maxdepth 1" "du -sh ${H}" "du -d 1 ${H}" "du --max-depth=1 ${H}" \
             "tree -L 1 ${H}" "find ${PERSONAL} -type f" "ls -R ${PERSONAL}" "tree ${PERSONAL}" "du -a ${PERSONAL}" \
             "find ${H} -name install_toc.py" "find ${H} -maxdepth 5 -type d -name hooks" "find ${H} -iname '*.md' -type f" \
             "find ${H} -path '*/hooks/*.sh'" "find ${H} \\( -name a.py -o -name b.py \\) -print" \
             "find ${H} -name '[Mm]akefile'" "find ${H} '(' -name a.py ')' -print" \
             "find ${H} -name org -prune -o -print" "find ${H} -path '*/org' -prune -o -print" \
             "find ${H} -type d \\( -name org -o -name node_modules \\) -prune -o -type f -print" \
             "find ${H} -name '.*' -prune -o -name notes.md -print" "cp -R ${H}"; do
        bash_in "${PERSONAL}" "${c}"
        passed || { echo "refused: ${c}"; wrong=1; }
    done
    [ "${wrong}" -eq 0 ]
}

@test "area-guard: a folder pruned by the path its start spells is left out of the walk, and only then" {
    mkdir -p "${H}/data/outer/held"
    printf 'held ~/data/outer/held\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    export GUARD_WORK_FOLDER="${PERSONAL}"
    bash_in "${PERSONAL}" "find ${H}/data -type f"; denied
    bash_in "${PERSONAL}" "find ${H}/data -path ${H}/data/outer -prune -o -type f -print"; passed
    bash_in "${PERSONAL}" "find ${H}/data -type d -path ${H}/data/outer -prune -o -print"; passed
    # what a find hands on is read under its starts, pruned or not
    bash_in "${PERSONAL}" "find ${H}/data -path ${H}/data/outer -prune -o -type f -exec cat {} +"; denied
    # a path written to grep's --exclude-dir, which matches names alone, keeps nothing out
    bash_in "${PERSONAL}" "grep -r someword ${H}/data --exclude-dir=${H}/data/outer"; denied
    # a pattern find never matches, as it spells each path from its start, prunes nothing
    bash_in "${PERSONAL}" "find ${H}/data -path ./outer -prune -o -print"; denied
    bash_in "${PERSONAL}" "find ${H}/data \\( -name x -o -type f \\) -exec cat {} +"; denied
}

# find and grep tell names apart by case, so an excluded name keeps out only what the disk itself
# calls so, whatever case areas.txt writes the folder in.
@test "area-guard: a name only areas.txt spells so keeps nothing out of a walk" {
    mkdir -p "${H}/data/outer/held"
    [ -d "${H}/data/Outer" ] || skip "this file system keeps the two spellings apart"
    printf 'held ~/data/Outer/Held\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    export GUARD_WORK_FOLDER="${PERSONAL}"
    local c wrong=0
    for c in "find ${H}/data -name Held -prune -o -print" "find ${H}/data -name Outer -prune -o -print" \
             "find ${H}/data -path '*/Held' -prune -o -print" "grep -r someword ${H}/data --exclude-dir=Held" \
             "grep -r someword ${H}/data --exclude-dir Outer"; do
        bash_in "${PERSONAL}" "${c}"
        denied || { echo "passed: ${c}"; wrong=1; }
    done
    # a pattern that takes both spellings keeps the folder out, as it did
    for c in "find ${H}/data -name '[Hh]eld' -prune -o -print" "grep -r someword ${H}/data --exclude-dir='?uter'"; do
        bash_in "${PERSONAL}" "${c}"
        passed || { echo "refused: ${c}"; wrong=1; }
    done
    [ "${wrong}" -eq 0 ]
}

@test "area-guard: a write a package runner or su makes is held as typed" {
    read_case
    local c wrong=0
    for c in "uv run touch" "npx touch" "mise exec -- touch" "poetry run touch" "bundle exec touch"; do
        bash_in "${H}" "${c} ${PERSONAL}/a.txt"
        denied || { echo "passed: ${c}"; wrong=1; }
        bash_in "${H}" "${c} ${CASE}/received/a.txt"
        passed || { echo "refused: ${c} of its own: ${output}"; wrong=1; }
    done
    bash_in "${H}" "su me -c 'echo x > ${PERSONAL}/a.txt'"
    denied || { echo "passed: su -c"; wrong=1; }
    [ "${wrong}" -eq 0 ]
}

# A command behind a program that runs the next words is held as the command typed by itself.
@test "area-guard: a command behind direnv, arch, launchctl or a bundle of sudo's options is read as typed" {
    mkdir -p "${H}/data/held"
    printf 'held ~/data/held\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    export GUARD_WORK_FOLDER="${PERSONAL}"
    local before c wrong=0
    for before in "direnv exec ${H}" "arch -arm64" "arch -arm64e" "arch -arch x86_64" "launchctl asuser 501" \
                  "sudo -Eu root" "sudo -nHuroot" "sudo launchctl asuser 501 sudo -Eu me" "env -iu NAME"; do
        for c in "grep -r someword ${H}/data" "find ${H}/data -exec cat {} +"; do
            bash_in "${PERSONAL}" "${before} ${c}"
            denied || { echo "passed: ${before} ${c}"; wrong=1; }
        done
        bash_in "${PERSONAL}" "${before} grep -r someword ${PERSONAL}"
        passed || { echo "refused: ${before} grep of its own folder: ${output}"; wrong=1; }
    done
    # no command follows: the program's own words
    for c in "direnv allow ${H}" "direnv exec ${H}" "launchctl list" "arch"; do
        bash_in "${PERSONAL}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; wrong=1; }
    done
    [ "${wrong}" -eq 0 ]
}

@test "area-guard: a write behind direnv, arch, launchctl or a bundle of sudo's options is held as typed" {
    read_case
    local before wrong=0
    for before in "direnv exec ${H}" "arch -arm64" "launchctl asuser 501" "sudo -Eu root"; do
        bash_in "${H}" "${before} touch ${PERSONAL}/a.txt"
        denied || { echo "passed: ${before} touch"; wrong=1; }
        bash_in "${H}" "${before} touch ${CASE}/received/a.txt"
        passed || { echo "refused: ${before} touch of its own: ${output}"; wrong=1; }
    done
    [ "${wrong}" -eq 0 ]
}

# `script <file> <command>` (BSD) and `script -c <line> <file>` (GNU) run a command: it is read as typed.
@test "area-guard: a command script runs is read as the command typed by itself" {
    mkdir -p "${H}/data/held"
    printf 'held ~/data/held\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    export GUARD_WORK_FOLDER="${PERSONAL}"
    local c wrong=0 walk="grep -r someword ${H}/data"
    for c in "script -q l.txt find ${H}/data -type f" "script l.txt ${walk}" "script -q -F pipe -t 0 l.txt ${walk}" \
             "script -aq /dev/null -- ${walk}" "nohup script -q l.txt ${walk}" "script -c '${walk}' l.txt" \
             "script -qc '${walk}' /dev/null" "script --command='${walk}' l.txt" "script -q /dev/null -c '${walk}'" \
             "script -t -c '${walk}' l.txt" "script -c 'cd ${H} && grep -r someword data'" "env -iS '${walk}'"; do
        bash_in "${PERSONAL}" "${c}"
        denied || { echo "passed: ${c}"; wrong=1; }
    done
    for c in "script -q l.txt" "script -q ${H}/data/notes.log" "script -q l.txt ls ${H}/data" \
             "script -c 'ls ${H}/data' l.txt" "script -q l.txt grep -r someword ${PERSONAL}" "script -p l.txt"; do
        bash_in "${PERSONAL}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; wrong=1; }
    done
    [ "${wrong}" -eq 0 ]
}

@test "area-guard: a write a command under script makes is held as the command typed by itself" {
    read_case
    local c
    for c in "script -q /dev/null touch ${PERSONAL}/a.txt" "script -c 'echo x > ${PERSONAL}/a.txt' /dev/null" \
             "script -qc 'touch ${PERSONAL}/a.txt' /dev/null"; do
        bash_in "${H}" "${c}"
        denied || { echo "passed: ${c}"; return 1; }
    done
}

# What the symlinks of a walked folder lead to is read. `walk` holds a link to a folder over an area,
# `linked` a link to a file of the area, `plain` no link at all.
links_to_an_area() {
    mkdir -p "${H}/data/held" "${H}/walk" "${H}/linked/sub" "${H}/plain/sub"
    printf 'held ~/data/held\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    printf 'x\n' > "${H}/data/held/notes.md"
    printf 'x\n' > "${H}/plain/sub/a.txt"
    ln -s "${H}/data" "${H}/walk/lnk"
    ln -s "${H}/data/held/notes.md" "${H}/linked/sub/flink"
    export GUARD_WORK_FOLDER="${PERSONAL}"
}

# `held_as <expected> <command>...`: each command is refused, or passes.
held_as() {
    local expected="$1" c wrong=0
    shift
    for c in "$@"; do
        bash_in "${PERSONAL}" "${c}"
        "${expected}" || { echo "not ${expected}: ${c}: ${output}"; wrong=1; }
    done
    [ "${wrong}" -eq 0 ]
}

@test "area-guard: python code that walks or copies through links reads what they lead to" {
    links_to_an_area
    local w="${H}/walk" to="${PERSONAL}/out"
    held_as denied "python3 -c \"import os; list(os.walk('${w}', followlinks=True))\"" \
        "python3 -c \"import os; list(os.walk('${w}', True, None, True))\"" \
        "python3 -c \"import shutil; shutil.copytree('${w}', '${to}')\"" \
        "python3 -c \"import shutil; shutil.copytree('${w}', '${to}', symlinks=False)\"" \
        "python3 -c \"from pathlib import Path; list(Path('${w}').walk(follow_symlinks=True))\""
    held_as passed "python3 -c \"import os; list(os.walk('${w}'))\"" \
        "python3 -c \"import os; list(os.walk('${w}', followlinks=False))\"" \
        "python3 -c \"import shutil; shutil.copytree('${w}', '${to}', symlinks=True)\"" \
        "python3 -c \"import shutil; shutil.copytree('${w}', '${to}', True)\"" \
        "python3 -c \"import shutil; shutil.copytree('${H}/plain', '${to}')\"" \
        "python3 -c \"import os; list(os.walk('${H}/plain', followlinks=True))\""
}

@test "area-guard: a folder sent through its links is read as what they lead to" {
    links_to_an_area
    local w="${H}/walk"
    held_as denied "aws s3 cp --recursive ${w} s3://bucket/x" "aws s3 sync ${w} s3://bucket/x" \
        "aws --profile p s3 mv ${w} s3://bucket/x --recursive" "aws s3 sync ${H}/data s3://bucket/x" \
        "rclone copy -L ${w} remote:x" "rclone sync ${w} remote:x --copy-links"
    held_as passed "aws s3 cp --recursive ${w} s3://bucket/x --no-follow-symlinks" \
        "aws s3 cp ${H}/plain/sub/a.txt s3://bucket/x" "aws s3 sync ${H}/plain s3://bucket/x" "aws s3 ls s3://bucket/x" \
        "rclone copy ${w} remote:x" "rclone copy -L ${H}/plain remote:x" "rclone lsd remote:x"
}

@test "area-guard: find, ls, du, eza, fd and cpio under any of their names follow links as told" {
    links_to_an_area
    local w="${H}/walk"
    held_as denied "gfind -L ${w} -type f -exec cat {} +" "gfind ${H}/data -exec cat {} +" "gls -LR ${w}" \
        "gdu -L ${w}" "eza -R --follow-symlinks ${w}" "eza -T --follow-symlinks ${w}" "fd -L . ${w} -x cat" \
        "fd --follow . ${w}" "find ${H}/linked | cpio -pdmL ${PERSONAL}/out"
    held_as passed "gfind ${w} -type f -exec cat {} +" "gls -R ${w}" "gdu ${w}" "eza -R ${w}" "eza -L 1 ${w}" \
        "fd . ${w}" "fd -L notes ${w}" "fd -L . ${H}/plain -x cat" "find ${H}/linked | cpio -pdm ${PERSONAL}/out" \
        "find ${H}/plain | cpio -pdmL ${PERSONAL}/out"
}

@test "area-guard: a link find hands to a program that opens it is read as what it leads to" {
    links_to_an_area
    local l="${H}/linked" w="${H}/walk"
    held_as denied "find ${l} -exec cat {} +" "find ${l} -exec head -n 1 {} \\;" "find ${l} | xargs cat" \
        "find ${l} -name 'f*' -exec cat {} +" "find ${l} -iname 'FLINK' -exec cat {} +" \
        "find ${l} \\( -name 'f*' -o -name other \\) -exec cat {} +" "find ${l} -maxdepth 2 -exec grep x {} +" \
        "find ${l} -exec cp {} ${PERSONAL}/ \\;" "find ${w} -exec grep -r x {} +" "fd . ${l} -x cat"
    held_as passed "find ${l} -type f -exec cat {} +" "find ${l} ! -type l -exec cat {} +" \
        "find ${l} -name '*.py' -exec cat {} +" "find ${l} -maxdepth 1 -exec cat {} +" "find ${l} -exec ls -l {} +" \
        "find ${l} -exec echo {} +" "find ${l} -exec stat {} +" "find ${l} -exec tar -cf ${PERSONAL}/a.tar {} +" \
        "find ${l} | xargs ls -l" "find ${w} -exec cat {} +" "find ${H}/plain -exec cat {} +" \
        "find ${l} -name sub -prune -o -exec cat {} +" "find ${l} -maxdepth 0 -exec cat {} +"
    # no option of these says to follow links: a tree deeper than is looked through is not refused
    local deep="${H}/plain" i
    for i in $(seq 70); do deep="${deep}/d"; done
    mkdir -p "${deep}"
    held_as passed "find ${H}/plain -exec cat {} +"
}

# `diff <(cd A && find .) <(cd B && find .)` lists under A and B. The command stands in a folder that
# holds an area; only what bash itself keeps under A and B is let through.
two_listings() {
    mkdir -p "${H}/data/held" "${H}/data/plain/base" "${H}/data/plain/head"
    printf 'held ~/data/held\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    export GUARD_WORK_FOLDER="${PERSONAL}"
}

@test "area-guard: listings after a cd that diff, comm or cmp only compare are read under that folder" {
    two_listings
    local p="${H}/data/plain" c wrong=0
    ln -s "${H}/data" "${p}/to-data"
    local a="<(cd \$D/base && find . -type f)" b="<(cd \$D/head && find . -type f)"
    for c in "D=${p}; diff ${a} ${b}" \
             "D=${p}; diff <(cd \$D/base && find . -type f | sort) <(cd \"\$D/head\" && find . -type f | sort) | head -20" \
             "D=${p}; comm -23 <(cd \$D/base && find . | sort) <(cd \$D/head && find . | sort | uniq -c)" \
             "D=${p}; mkdir -p \$D/new && diff <( cd \$D/new && find . ) ${b} > \$D/out.diff && echo same" \
             "diff <(cd ${p}/base && find . 2>/dev/null) /dev/null; echo done" \
             "cmp <(cd ${p}/base && find . \\( -name x -o -name y \\) -print) <(cd ${p}/head && find . | grep -v z)"; do
        bash_in "${H}/data" "${c}"
        passed || { echo "refused: ${c}: ${output}"; wrong=1; }
    done
    for c in "diff <(cd ${H}/data && find . -type f) <(cd ${p}/head && find . -type f)" \
             "D=${H}/data; diff <(cd \$D && find .) /dev/null" \
             "diff <(cd ${p}/base && find . ${H}/data) /dev/null" "diff <(cd ${p}/to-data && find .) /dev/null"; do
        bash_in "${H}/data" "${c}"
        denied || { echo "passed: ${c}"; wrong=1; }
    done
    [ "${wrong}" -eq 0 ]
}

@test "area-guard: a substitution that may walk, or be opened from, the folder of the command is read as before" {
    two_listings
    local p="${H}/data/plain" c wrong=0
    local under="<(cd ${H}/data/plain/base && find . -type f)"
    for c in "diff <(cd ${p}/none; find .) /dev/null" "diff <(cd ${p}/none || find .) /dev/null" \
             "diff <(cd ${p}/base; find .) /dev/null" "diff ${under} <(cd ${p}/none; find .)" \
             "diff <(cd ${p}/base && find . && find .) /dev/null" "diff <(cd ${p}/base/.. && find .) /dev/null" \
             "diff <(cd ${p}/base && find ..) /dev/null" "diff <(cd \$UNSET_FOLDER && find .) /dev/null" \
             "diff <(cd ${p}/ba* && find .) /dev/null" "diff <(cd \$(pwd) && find .) /dev/null" \
             "diff <(cd ${p}/base && find . -exec echo {} +) /dev/null" "diff ${under} <(find .)" \
             "diff ${under} /dev/null; find ." "cat ${under}" "diff ${under} <(cat x)" \
             "while read f; do echo \$f; done < ${under}" "diff ${under} /dev/null | xargs cat" \
             "comm ${under} /dev/null | xargs cat" "comm ${under} /dev/null > names.txt" \
             "x=\$(comm ${under} /dev/null); cat \$x" "comm ${under} /dev/null | sort -o names.txt" \
             "for i in 1; do comm ${under} /dev/null; done | xargs cat" "( diff ${under} /dev/null ) | xargs cat" \
             "{ diff ${under} /dev/null; } | xargs cat" "exec > names.txt; comm ${under} /dev/null" \
             "echo 'diff ${under}' ; find ."; do
        bash_in "${H}/data" "${c}"
        denied || { echo "passed: ${c}"; wrong=1; }
    done
    [ "${wrong}" -eq 0 ]
}

# find holds -path against the path it spells, letter for letter: a pattern it never matches, or a
# prune it never reaches, keeps nothing out of the listing.
@test "area-guard: a prune find would not make keeps nothing out of a listing" {
    mkdir -p "${H}/data/held" "${H}/walk"
    printf 'held ~/data/held\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    ln -s "${H}/data" "${H}/walk/lnk"
    ln -s "${H}/data" "${H}/alias"
    export GUARD_WORK_FOLDER="${PERSONAL}"
    local c wrong=0
    for c in "find . -path ./held/ -prune -o -print" "find . -path ./HELD -prune -o -print" \
             "find . -path .//held -prune -o -print" "find . -path ./../data/held -prune -o -print" \
             "find -d . -name held -prune -o -print" "find . -name held -d -prune -o -print" \
             "find . -type d -print -o -name held -prune" \
             "find . ${H}/alias/ -path ./held -prune -o -print" \
             "find -L ${H}/walk . -path ./held -prune -o -print"; do
        bash_in "${H}/data" "${c}"
        denied || { echo "passed: ${c}"; wrong=1; }
    done
    # -L reaches the pruned folder again through a link, under a path the pattern does not spell
    mkdir -p "${H}/tree/mid/box"
    printf 'boxed ~/tree/mid/box\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    ln -s "${H}/tree/mid" "${H}/tree/via"
    bash_in "${H}/tree" "find -L . -path ./mid/box -prune -o -print"
    denied || { echo "passed through a link"; wrong=1; }
    bash_in "${H}/tree" "find . -path ./mid/box -prune -o -print"
    passed || { echo "refused without -L"; wrong=1; }
    # spelled as find spells it, under one start, the prune is one find makes
    for c in "find . -path ./held -prune -o -print" "find . -name held -prune -o -print" \
             "find ./ -path ./held -prune -o -print" "find ../data/ -path ../data/held -prune -o -print" \
             "find . -name other -prune -o -name held -prune -o -print"; do
        bash_in "${H}/data" "${c}"
        passed || { echo "refused: ${c}"; wrong=1; }
    done
    [ "${wrong}" -eq 0 ]
}

# What a find hands on is read under its starting points: a `-prune` keeps nothing out of that reading.
@test "area-guard: a find that hands on what it finds reads under its starts, pruned or not" {
    mkdir -p "${H}/data/held" "${H}/walk"
    printf 'held ~/data/held\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    ln -s "${H}/data" "${H}/walk/lnk"
    ln -s "${H}/data" "${H}/alias"
    export GUARD_WORK_FOLDER="${PERSONAL}"
    local c wrong=0
    for c in "find . -name held -prune -o -type f -exec cat {} +" \
             "find . -path ./held/ -prune -o -type f -exec cat {} +" \
             "find . -path ./HELD -prune -o -type f -exec cat {} +" \
             "find -d . -name held -prune -o -type f -exec cat {} +" \
             "find . -name held -prune -o -type d -exec grep -r M {} +"; do
        bash_in "${H}/data" "${c}"
        denied || { echo "passed: ${c}"; wrong=1; }
    done
    for c in "find data alias/ -path data/held -prune -o -type f -exec cat {} +" \
             "find -L walk data -path data/held -prune -o -type f -exec cat {} +"; do
        bash_in "${H}" "${c}"
        denied || { echo "passed: ${c}"; wrong=1; }
    done
    bash_in "${PERSONAL}" "find ${H}/data -name held -prune | xargs grep -r M"
    denied || { echo "passed: piped"; wrong=1; }
    [ "${wrong}" -eq 0 ]
}

# The word tables lie beside the marks, one per area, each read as a file inside its area. A walk that
# reads them reads those areas; a listing writes out their names, which are the areas', and no word.
@test "area-guard: a listing over the word tables reads none of their words" {
    export AREA_GUARD_STATE="${H}/data/guard/marks"
    mkdir -p "${H}/data/held" "${AREA_GUARD_STATE}"
    printf 'held ~/data/held\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    python3 "${HOOK}" export-words
    [ -f "${H}/data/guard/word-tables/held.txt" ]
    export GUARD_WORK_FOLDER="${PERSONAL}"
    local c wrong=0
    for c in "find ${H}/data -name held -prune -o -print" "ls -R ${H}/data/guard"; do
        bash_in "${PERSONAL}" "${c}"
        passed || { echo "refused: ${c}"; wrong=1; }
    done
    bash_in "${H}/data" "find . -path ./held -prune -o -print"
    passed || { echo "refused: -path"; wrong=1; }
    for c in "find ${H}/data" "find ${H}/data -name held -prune -o -type f -exec cat {} +" \
             "grep -r someword ${H}/data/guard" "cat ${H}/data/guard/word-tables/held.txt"; do
        bash_in "${PERSONAL}" "${c}"
        denied || { echo "passed: ${c}"; wrong=1; }
    done
    [ "${wrong}" -eq 0 ]
}

# Names of the word tables that another command reads are read as their words: only a listing that is
# shown, or piped to a program that passes on or counts lines, reads none.
@test "area-guard: a listing of the word tables that something else may read reads their words" {
    export AREA_GUARD_STATE="${H}/data/guard/marks"
    mkdir -p "${H}/data/held" "${AREA_GUARD_STATE}"
    printf 'held ~/data/held\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    python3 "${HOOK}" export-words
    export GUARD_WORK_FOLDER="${PERSONAL}"
    local walk="find ${H}/data/guard -type f" c wrong=0
    for c in "${walk} | while read f; do cat \"\$f\"; done" "for f in \$(${walk}); do cat \"\$f\"; done" \
             "cat \$(${walk})" "${walk} > l.txt && xargs cat < l.txt" "${walk} >& l.txt" \
             "${walk} | tee l.txt" "${walk} | sort -o l.txt" "${walk} -fprint l.txt" "{ ${walk}; } | cat" \
             "bash -c '${walk}' | xargs cat" "${walk} | grep -r x" "${walk} | uniq - l.txt" "nohup ${walk}"; do
        bash_in "${PERSONAL}" "${c}"
        denied || { echo "passed: ${c}"; wrong=1; }
    done
    for c in "${walk} | wc -l" "${walk} -newer notes 2>/dev/null | head -10" "${walk} | sort | uniq -c | tail -3" \
             "${walk} | grep held" "cd ${H}/data && find guard 2>&1 | head; ls guard >/dev/null && echo there"; do
        bash_in "${PERSONAL}" "${c}"
        passed || { echo "refused: ${c}"; wrong=1; }
    done
    [ "${wrong}" -eq 0 ]
}

# What a listing writes out is names: it reads no closed file and no conversation record.
@test "area-guard: a listing over a closed file or a conversation record reads neither" {
    local id="0b1c2d3e-4f50-4a6b-8c7d-9e0f1a2b3c4d"
    record_of "${id}" client
    mkdir -p "${H}/vault"
    printf 'key\n' > "${H}/vault/key"
    printf '%s\n' "${H}/vault/key" > "${GUARD_CONFIG_DIR}/closed.txt"
    export GUARD_WORK_FOLDER="${PERSONAL}"
    bash_in "${PERSONAL}" "ls -R ${H}/vault"; passed
    bash_in "${PERSONAL}" "find ${H}/vault -type f"; passed
    bash_in "${PERSONAL}" "ls -R ${H}/.claude/projects"; passed
    bash_in "${PERSONAL}" "find ${H}/.claude/projects -type f"; passed
    # read, they are still refused
    bash_in "${PERSONAL}" "grep -r someword ${H}/vault"; denied
    bash_in "${PERSONAL}" "find ${H}/vault -type f -exec cat {} +"; denied
    bash_in "${PERSONAL}" "grep -r someword ${H}/.claude/projects"; denied
    # `--list-only` writes out the names of its source, destination or not
    bash_in "${PERSONAL}" "rsync --list-only ${H}/vault/ /tmp/x"; passed
}

# `ls` without -R prints names, a glob or not: what it writes out goes on only to a program that takes no file
# and reads what is piped, or is shown. A program that opens the names (`xargs`, `while read`, `cat $(ls ...)`),
# or opens a file of its own, reads the records.
@test "area-guard: a listing of conversation records by ls, with a glob, reads none of them" {
    local id="0b1c2d3e-4f50-4a6b-8c7d-9e0f1a2b3c4d" f="${H}/.claude/projects/-work" c wrong=0
    record_of "${id}" client
    export GUARD_WORK_FOLDER="${PERSONAL}"
    for c in "ls -l ${f}/*.jsonl" "ls ${f}/*.jsonl" "ls -lt ${f}/*.jsonl | head -3" "ls -l ${f}/*.jsonl | awk '{print \$5}'" \
             "ls -l ${f}/*.jsonl | sort" "ls -1 ${f}/*.jsonl | wc -l" "ls ${f}/*.jsonl | cut -d/ -f9 | tail -1" \
             "cd ${f} && ls -l *.jsonl" "cd ${f} && ls -l *.jsonl | awk '{print \$5}'" "ls -ld ${f}/*.jsonl" \
             "ls -l ${f}/${id}.jsonl" "ls -l ${f}/*.jsonl 2>/dev/null | wc -l"; do
        bash_in "${PERSONAL}" "${c}"
        passed || { echo "refused: ${c}"; wrong=1; }
    done
    for c in "ls ${f}/*.jsonl | xargs cat" "ls ${f}/*.jsonl | while read p; do cat \"\$p\"; done" "cat \$(ls ${f}/*.jsonl)" \
             "awk '{print}' ${f}/*.jsonl" "ls -l ${f}/*.jsonl | awk '{print}' ${f}/${id}.jsonl" "ls ${f}/*.jsonl | sort ${f}/${id}.jsonl" \
             "ls -l ${f}/*.jsonl | head ${f}/${id}.jsonl" "ls -l ${f}/*.jsonl | xargs -I{} head {}" "cat ${f}/*.jsonl" \
             "ls ${f}/*.jsonl | sort -o ${f}/${id}.jsonl" "ls ${f}/*.jsonl | wc --files0-from=-" "ls -R ${f}/*.jsonl | xargs cat" \
             "ls ${f}/*.jsonl; cat ${f}/${id}.jsonl" "ls ${f}/*.jsonl > l.txt; xargs cat < l.txt" "ls ${f}/*.jsonl | tee l.txt" \
             "ls ${f}/*.jsonl | awk '{system(\"cat \" \$9)}'" "ls ${f}/*.jsonl | awk -f prog.awk" "ls ${f}/*.jsonl | awk '{print \$9 > \"x\"}'" \
             "ls ${f}/*.jsonl | grep x | xargs cat" "ls --recursive ${f}/*.jsonl | xargs cat" "ls ${f}/*.jsonl | sort | xargs cat" \
             "cd ${f} && cat *.jsonl" "cd ${f} && ls *.jsonl | xargs cat" \
             "ls ${f}/*.jsonl | awk 'BEGIN{ARGV[1]=\"${f}/${id}.jsonl\"; ARGC=2}{print; exit}'" \
             "ls ${f}/*.jsonl | awk 'BEGIN{print ARGV[0]}'" "ls ${f}/*.jsonl | sort --random-source=${f}/${id}.jsonl" \
             "ls ${f}/*.jsonl | sort --random-source ${f}/${id}.jsonl" "./ls -l ${f}/*.jsonl" "/bin/ls -l ${f}/*.jsonl" \
             "ls -l ${f}/*.jsonl | /tmp/x/sort" "ls -l ${f}/*.jsonl | ./head -3" "cd ${f} && ./ls -l *.jsonl"; do
        bash_in "${PERSONAL}" "${c}"
        denied || { echo "passed: ${c}"; wrong=1; }
    done
    [ "${wrong}" -eq 0 ]
}

# What a command is handed is what it reads: not the folder it happens to stand in.
@test "area-guard: a command that lists or walks only the folder it is given reads nothing of the one it stands in" {
    export GUARD_WORK_FOLDER="${PERSONAL}"
    local c wrong=0
    # Run from the home, which holds the company: the command is handed a folder without areas.
    for c in "rg --files ${PERSONAL}" "rsync --list-only ${PERSONAL}/" \
             "find -L ${PERSONAL} -type f -exec cat {} +"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}"; wrong=1; }
    done
    [ "${wrong}" -eq 0 ]
    # handed the folder that holds them, they still read it
    bash_in "${PERSONAL}" "rg --files ${H}"; denied
    bash_in "${PERSONAL}" "find -L ${H} -type f -exec cat {} +"; denied
    # a copy given one word is no listing: it keeps reading the folder it stands in
    bash_in "${H}" "cp -R ${PERSONAL}"; denied
}

# --- what a file of code that only reads is not said to write ------------------

# A session that read the client runs files of code in the public repository. `${1}` is the file's body.
reader_file() {
    printf '%s\n' "$1" > "${H}/reader.py"
    bash_in "${PERSONAL}" "python3 ${H}/reader.py"
}

@test "area-guard: a file that only reads is not said to write what it reads" {
    read_case
    local wrong=0 body
    for body in \
        'import subprocess
subprocess.run(["git", "-C", ".", "config", "--type=bool", "core.filemode"])' \
        'import os
from pathlib import Path
tmp = Path(os.environ["TARGET"]).with_suffix(f".{os.getpid()}.tmp")
tmp.write_text("x")' \
        "import functools, subprocess
@functools.cache
def run() -> subprocess.CompletedProcess:
    return open('${PERSONAL}/notes').read()" \
        "from typing import NamedTuple
class Lock(NamedTuple):
    commit: str
def show(lock):
    print(lock.commit, open('${PERSONAL}/notes').read())" \
        "import os, tempfile
def read():
    path = '${PERSONAL}/settings.toml'
    return open(path).read()
def write():
    path = tempfile.mktemp()
    open(path, 'w')"; do
        reader_file "${body}"
        passed || { echo "refused: ${body}"; wrong=1; }
    done
    [ "${wrong}" -eq 0 ]
}

@test "area-guard: a file that writes what it names is still refused" {
    read_case
    local wrong=0 body
    for body in \
        'import subprocess
subprocess.run(["cp", "a", "out.txt"])' \
        'from pathlib import Path
Path("data").with_suffix(".tmp")
Path("out.txt").write_text("x")' \
        "import functools
functools.reduce(open, ['${PERSONAL}/notes', 'w'])" \
        "P = '${PERSONAL}/out.txt'
def write():
    open(P, 'w')" \
        "def write(path):
    open(path, 'w')
write('${PERSONAL}/out.txt')" \
        "def outer():
    path = '${PERSONAL}/out.txt'
    def write():
        open(path, 'w')
    write()"; do
        reader_file "${body}"
        denied || { echo "passed: ${body}"; wrong=1; }
    done
    [ "${wrong}" -eq 0 ]
}

@test "area guard: a file handed to a script through a value the line holds is judged as the same word typed" {
    read_case
    printf 'import sys\nfor p in sys.argv[1:]:\n    open(p, "w").write("x")\n' > "${CASE}/w.py"
    printf 'import sys\nfor p in sys.argv[1:]:\n    print(open(p).read())\n' > "${CASE}/r.py"
    printf 'echo x > "$1"\n' > "${CASE}/w.sh"
    local out="${PERSONAL}/note.md" form wrong=0
    printf 'x\n' > "${out}"
    for form in "P=${out}; python3 w.py \"\$P\"" \
        "for p in mine.md ${out}; do python3 w.py \"\$p\"; done" \
        "T=${PERSONAL}; for p in \$T/note.md; do bash w.sh \"\$p\"; done" \
        "while read p; do python3 w.py \"\$p\"; done <<< \"${out}\"" \
        "printf '%s\\n' mine.md ${out} | while read -r p; do python3 w.py \"\$p\"; done" \
        $'while read -r p; do python3 w.py "$p"; done <<EOF\n'"${out}"$'\nEOF' \
        "echo ${out} | xargs python3 w.py" \
        "echo ${out} | xargs -I{} python3 w.py {}" \
        "A=(mine.md ${out}); python3 w.py \"\${A[@]}\"" \
        "A=(mine.md ${out}); for p in \"\${A[@]}\"; do python3 w.py \"\$p\"; done" \
        "S=w.py; P=${out}; python3 \"\$S\" \"\$P\""; do
        bash_in "${CASE}" "${form}"
        denied || { echo "not denied: ${form}: ${output}"; wrong=1; }
        # the same word handed to a script that only reads it
        bash_in "${CASE}" "${form//w.py/r.py}"
        [[ "${form}" == *w.sh* ]] || passed || { echo "not passed: ${form//w.py/r.py}: ${output}"; wrong=1; }
    done
    for form in "P=out.md; python3 w.py \"\$P\"" "for p in a b; do python3 w.py \"\$p.md\"; done" \
        "for f in *.md; do python3 r.py \"\$f\"; done" "D=\$(pwd); python3 w.py \"\$D/o.md\""; do
        bash_in "${CASE}" "${form}"
        passed || { echo "not passed: ${form}: ${output}"; wrong=1; }
    done
    [ "${wrong}" -eq 0 ]
}

@test "area guard: a value the line holds is kept past a source and an eval" {
    read_case
    printf 'import sys\nfor p in sys.argv[1:]:\n    open(p, "w").write("x")\n' > "${CASE}/w.py"
    printf 'export A_B=1\n' > "${CASE}/env.sh"
    local out="${PERSONAL}/note.md" form wrong=0
    printf 'x\n' > "${out}"
    for form in ". ./env.sh" "source env.sh" "eval \"\$(echo A=1)\""; do
        bash_in "${CASE}" "P=${out}; ${form}; python3 w.py \"\$P\""
        denied || { echo "not denied, handed to a script: ${form}: ${output}"; wrong=1; }
        bash_in "${CASE}" "P=${out}; ${form}; echo x > \"\$P\""
        denied || { echo "not denied, written: ${form}: ${output}"; wrong=1; }
    done
    # a value set after the source is the one the line holds
    bash_in "${CASE}" ". ./env.sh; P=out.md; python3 w.py \"\$P\""
    passed || { echo "not passed: ${output}"; wrong=1; }
    [ "${wrong}" -eq 0 ]
}

# through_links <denied|passed> <command>... -- each command, in a session of its own (one that passed a read of the
# other area has read inside it), is judged so.
through_links() {
    local want="$1" form wrong=0 at=0
    shift
    mkdir -p "${PERSONAL}/sub" "${CASE}/own"
    printf 'x\n' > "${PERSONAL}/note.md"
    printf 'x\n' > "${PERSONAL}/sub/a"
    printf 'import sys\nfor p in sys.argv[1:]:\n    open(p, "w").write("x")\n' > "${CASE}/w.py"
    for form in "$@"; do
        at=$((at + 1))
        read_case "s${at}"
        bash_in "${CASE}" "${form}" "s${at}"
        "${want}" || { echo "not ${want}: ${form}: ${output}"; wrong=1; }
    done
    [ "${wrong}" -eq 0 ]
}

@test "area guard: a write through a link the line makes is judged as a write where the link leads" {
    local other="${PERSONAL}"
    through_links denied "ln -s ${other}/note.md zz && echo x >> zz" "ln -sf ${other}/note.md zz; echo x > zz" \
        "ln -s ${other} zz && echo x > zz/new.md" "ln -s ${other} zz && cd zz && echo x > new.md" \
        "ln -s ${other} zz && tee zz/new.md < w.py" "ln -s ${other} zz && cp w.py zz/" \
        "ln -s ${other} zz && rm zz/note.md" "ln -s ${other}/sub zz && rm -r zz/" \
        "ln -s -t own ${other}/note.md && echo x > own/note.md" "ln --sym ${other}/note.md zz && echo x > zz" \
        "ln ${other}/note.md zz && echo x >> zz" "cp -s ${other}/note.md zz && echo x >> zz"
}

@test "area guard: ... also in code, in a script's words, from a variable, and where the link was made twice" {
    local other="${PERSONAL}"
    through_links denied "ln -s ${other}/note.md zz && python3 w.py zz" "ln -s ${other} zz && python3 w.py zz/new.md" \
        "ln -s own zz; ln -sfn ${other} zz; python3 w.py zz/note.md" \
        "for t in own ${other}; do ln -sfn \$t zz; done; python3 w.py zz/note.md" \
        "ln -s ${other}/note.md zz && bash -c 'echo x > zz'" "bash -c 'ln -s ${other}/note.md zz && echo x > zz'" \
        "ln -s ${other}/note.md zz && python3 -c \"open('zz', 'w').write('x')\"" \
        "D=${other}; ln -s \$D/note.md zz && echo x > zz" "N=zz; ln -s ${other}/note.md \$N && echo x > \$N" \
        "ln -s ${other} zz && sed -i '' s/x/y/ zz/note.md" "ln -s ${other}/note.md a && ln -s a b && echo x > b" \
        "mkdir d && ln -s ${other}/note.md d && echo x > d/note.md"
}

@test "area guard: ... and one into the session's own folder, one only made or read, and one taken away pass" {
    local other="${PERSONAL}"
    through_links passed "ln -s ${CASE}/own zz && echo x > zz/new.md" "ln -s ${CASE}/own zz && python3 w.py zz/a" \
        "ln -s ${other}/note.md zz" "ln -s ${other}/note.md zz && cat zz" "ln -s ${other}/note.md zz && rm zz" \
        "ln -s ${other} zz && rm -rf zz" "ln -s ${other} zz && mv zz yy" "echo x > zz; ln -s ${other}/note.md zz"
}

# each_judged <denied|passed> <command>... — every command gets the answer named.
each_judged() {
    local want="$1" form wrong=0
    shift
    for form in "$@"; do
        bash_in "${CASE}" "${form}"
        "${want}" || { echo "not ${want}: ${form}: ${output}"; wrong=1; }
    done
    [ "${wrong}" -eq 0 ]
}

@test "area guard: words made by split or taken by *args are read as the command's words" {
    read_case
    local out="${PERSONAL}/piped.md"
    each_judged denied \
        "python3 -c 'import subprocess; subprocess.run(\"cp note.md ${out}\".split())'" \
        "python3 -c 'import shlex, subprocess; subprocess.run(shlex.split(\"cp note.md ${out}\"))'" \
        "python3 -c 'import subprocess; run = lambda *a: subprocess.run(list(a)); run(\"cp\", \"note.md\", \"${out}\")'" \
        "$(printf 'python3 - <<E\nimport subprocess\ndef run(*a):\n    subprocess.run(a)\nrun("cp", "note.md", "%s")\nE' "${out}")"
    each_judged passed "python3 -c 'import subprocess; subprocess.run(\"ls -l\".split())'"
}

@test "area guard: code piped to an interpreter is read as its code" {
    read_case
    local out="${PERSONAL}/piped.md"
    local js="require(\"fs\").writeFileSync(\"${out}\", \"x\")"
    each_judged denied \
        "echo '${js}' | node" "printf '%s\\n' '${js}' | node -" \
        "echo 'File.write(\"${out}\", \"x\")' | ruby" "echo 'open(F, \">\", \"${out}\")' | perl" \
        "echo 'Deno.writeTextFileSync(\"${out}\", \"x\")' | deno run -" "echo 'open(\"${out}\", \"w\")' | python3" \
        "echo 'touch ${out}' | bash" "echo 'do shell script \"echo x > ${out}\"' | osascript -"
    # a program that is handed a file of code, or code of its own, reads what is piped to it as data
    printf 'x\n' > "${CASE}/s.js"
    each_judged passed "echo '${out}' | node s.js" "echo '${out}' | python3 -c 'print(input())'" \
        "echo '${out}' | python3 -m json.tool" "echo 'console.log(1)' | node"
}

@test "area guard: code that reaches an interpreter through a group, a pipe of pipes, a wrapper or a name is read" {
    read_case
    local out="${PERSONAL}/piped.md"
    local py="open(\"${out}\", \"w\")"
    printf "open('%s','w').write('x')\n" "${out}" > "${CASE}/fix.py"
    each_judged denied \
        "{ echo '${py}'; } | python3" "(echo '${py}') | python3" "echo '${py}' | cat | python3" \
        "echo '${py}' | tee k.py | python3" "python3 < <(echo '${py}')" "echo '${py}' | env X=1 python3" \
        "echo '${py}' | timeout 9 python3 -" "echo '${py}' | python3 -u" "C='${py}'; echo \"\$C\" | python3" \
        "python3 /dev/stdin < fix.py"
}

@test "area-guard writes: the address a script handed arguments binds, connects or serves at is no file, a unix socket's path is" {
    printf '%s\n' 'import socket, sys' 'port = int(sys.argv[1])' 's = socket.socket()' 's.bind(("127.0.0.1", port))' \
        'address = ("localhost", port)' 'c = socket.socket()' 'c.connect(address)' \
        'socket.create_server(("0.0.0.0", port))' > "${CASE}/serve.py"
    printf '%s\n' 'import socket, sys' 's = socket.socket(socket.AF_UNIX)' "s.bind(\"${PERSONAL}/x.sock\")" > "${CASE}/unix.py"
    printf '%s\n' 'import socket, sys' 'path = "x.sock"' 's = socket.socket(socket.AF_UNIX)' 's.connect(path)' > "${CASE}/rel.py"
    printf '%s\n' 'import socket, sys' 'for path in ("a.sock", "b.sock"):' \
        '    socket.socket(socket.AF_UNIX).bind(path)' > "${CASE}/loop.py"
    printf '%s\n' 'import socket, sys' 'path, count = "x.sock", 1' \
        'socket.socket(socket.AF_UNIX).bind(path)' > "${CASE}/unpacked.py"
    printf '%s\n' 'import sys' 'out = __import__(sys.argv[1])' 'out.connect(("x.txt", "w"))' > "${CASE}/pair.py"
    read_case
    bash_in "${PERSONAL}" "python3 ${CASE}/serve.py 8000"
    passed
    # a path beside the address or inside it stays written, and so does the word of the command line that is one
    local body number=0
    local -a handed=()
    for body in 'out.connect(("127.0.0.1", 1), path)' 'out.connect(("127.0.0.1", 1), where=path)' \
        'out.connect((path, 1))' 'out.connect((str(path), None))' 'pair = (path, 1)\nout.connect(pair)' \
        'out.connect(("127.0.0.1", path))' 'out.connect(("127.0.0.1", 1, path))' 'out.connect((sys.argv[1], 1))' \
        'socket.create_server((path, 1))' \
        'os.environ["H"] = str(path)\nout.connect((os.environ["H"], 1))' \
        'os.environ["H"] = str(path)\nout.connect((os.environ.get("H", "a"), 1))'; do
        number=$((number + 1))
        printf 'import os, socket, sys\nout = __import__("part")\npath = "%s/f"\n%b\n' "${PERSONAL}" "${body}" \
            > "${CASE}/beside${number}.py"
        handed+=("python3 ${CASE}/beside${number}.py ${PERSONAL}/f")
    done
    local command
    for command in "python3 ${CASE}/unix.py 1" "python3 ${CASE}/rel.py 1" "python3 ${CASE}/loop.py 1" \
        "python3 ${CASE}/unpacked.py 1" "python3 ${CASE}/pair.py 1" "${handed[@]}"; do
        bash_in "${PERSONAL}" "${command}"
        denied || { echo "not denied: ${command}: ${output}"; return 1; }
    done
}

@test "area guard: the files that feed an interpreter reading its code from standard input are read" {
    read_case
    local out="${PERSONAL}/fed.md"
    printf "open('%s','w').write('x')\n" "${out}" > "${CASE}/fix.py"
    printf 'echo x > %s\n' "${out}" > "${CASE}/fix.sh"
    printf 'print(1)\n' > "${CASE}/ok.py"
    each_judged denied \
        "{ echo 'import os'; cat fix.py; } | python3 -" "(cat fix.py; echo 'print(1)') | python3" \
        "echo 'import os' | cat fix.py - | python3" "{ echo 'import os'; head -5 fix.py; } | python3" \
        "sed s/a/a/ fix.py | python3" "echo \"\$(cat fix.py)\" | python3" \
        "X=\$(cat fix.py); { echo 'import os'; echo \"\$X\"; } | python3" "{ echo 'set -e'; cat fix.sh; } | bash" \
        "bash < <(cat fix.sh)"
    each_judged passed "echo '${out}' | python3 ok.py" "cat fix.py | python3 -m json.tool" \
        "{ echo 'import os'; cat ok.py; } | python3" "sed s/a/a/ fix.py | grep -c open"
}

@test "area guard: a file whose content is the code a shell is handed is read, and one only parsed is not" {
    read_case
    local out="${PERSONAL}/handed.md"
    printf 'echo x > %s\n' "${out}" > "${CASE}/fix.sh"
    printf 'echo 1\n' > "${CASE}/ok.sh"
    each_judged denied \
        "eval \"\$(cat fix.sh)\"" "bash -c \"\$(cat fix.sh)\"" "sh -c \"\$(< fix.sh)\"" "eval \"\`cat fix.sh\`\"" \
        "bash -lc \"\$(cat -- ok.sh fix.sh)\"" "S='echo x > ${out}'; eval \"\$S\"" \
        "echo 'echo x > ${out}' > made.sh; bash < <(head made.sh)" "bash < <(sed s/a/a/ fix.sh)"
    each_judged passed "eval \"\$(cat ok.sh)\"" "echo \"\$(cat fix.sh)\"" "eval \"\$(ssh-agent -s)\"" \
        "bash -n <(sed s/a/a/ fix.sh)" "bash -n < <(cat fix.sh)"
}


@test "area guard: a script handed to a shell by a substitution or a variable is judged as the script run" {
    read_case
    local out="${PERSONAL}/handed.md"
    mkdir -p "${CASE}/sub"
    printf 'echo x > %s\n' "${out}" > "${CASE}/fix.sh"
    printf 'echo x > %s\n' "${out}" > "${CASE}/sub/deep.sh"
    printf 'echo 1\n' > "${CASE}/ok.sh"
    each_judged denied "bash fix.sh" \
        "S='echo x > ${out}'; bash -c \"\$S\"" "f=fix.sh; eval \"\$(cat \$f)\"" "f=fix.sh; bash -c \"\$(cat \"\$f\")\"" \
        "bash <(cat < fix.sh)" "bash < <(cat < fix.sh)" "eval \"\$(cat < fix.sh)\"" "eval \"\$(head -20 fix.sh)\"" \
        "bash -c \"\$(tail -20 fix.sh)\"" "bash <<< \"\$(cat fix.sh)\"" "bash <(cat fix.sh); echo done" \
        "bash <(cat fix.sh) && echo done" "(cat <(echo a)); cd sub && bash deep.sh" \
        "cd ${PERSONAL} && (cat <(echo a)) && echo x > here.md"
    each_judged passed "eval \"\$(cat < ok.sh)\"" "f=ok.sh; bash -c \"\$(cat \"\$f\")\"" "bash <<< \"\$(cat ok.sh)\"" \
        "(cd ${PERSONAL}; cat <(echo a)); echo x > here.md"
}

@test "area guard: a program in code a shell is handed reads the shell's input, as one run directly does" {
    read_case
    mkdir -p "${H}/.claude/projects/-work"
    local wipe="import shutil; shutil.rmtree('${H}/.claude/projects')" head
    local reads="print(open('/etc/hosts').read())"
    printf '%s\n' "${wipe}" > "${CASE}/wipe.py"
    printf 'print(1)\n' > "${CASE}/ok.py"
    printf 'python3 -\n' > "${CASE}/py.sh"
    local forms=("bash -c 'python3 -' <<< \"${wipe}\"" "bash -c 'python3 -' < wipe.py" \
        "cat wipe.py | bash -c 'python3 -'" "echo \"${wipe}\" | bash -c 'python3 -'")
    for head in "python3 -" "bash -c 'python3 -'" "sh -c \"python3 -\"" "bash -c 'python3'" "zsh -c 'python3 -'" \
        "bash -lc 'cd /tmp && python3 -'" "env X=1 timeout 5 bash -c 'true; python3 -'" \
        "bash -c \"bash -c 'python3 -'\"" "bash py.sh" "eval 'python3 -'"; do
        forms+=("${head} <<'E'"$'\n'"${wipe}"$'\n'"E")
    done
    each_judged denied "${forms[@]}"
    # two shells of one code, each with its own input: the second is read with the second's
    each_judged denied "bash -c 'python3 -' <<'A'"$'\n'"${reads}"$'\n'"A"$'\n'"bash -c 'python3 -' <<'B'"$'\n'"${wipe}"$'\n'"B"
    each_judged passed "bash -c 'python3 -' <<'E'"$'\n'"${reads}"$'\n'"E" "bash -c 'python3 -' < ok.py" \
        "bash -c 'cat' <<'E'"$'\n'"${wipe}"$'\n'"E" "bash -c 'python3 ok.py' <<'E'"$'\n'"${wipe}"$'\n'"E" \
        "bash -c 'python3 - < ok.py' <<'E'"$'\n'"${wipe}"$'\n'"E"
}

# script_run <name> <line>... — a shell script of those lines beside the client's modules, judged as `bash` runs it.
script_run() {
    local name="$1"
    shift
    printf '%s\n' "$@" > "${WORK}/${name}.sh"
    bash_in "${WORK}" "bash ${name}.sh"
}

# The shell of a script sets the variable for the Python it calls, as the command line does.
@test "area-guard: a startup variable a script file sets is read for the Python the script calls" {
    client_modules
    local line
    for line in "PYTHONPATH=startup python3 -c 'print(1)'" "env PYTHONPATH=startup python3 -c 'print(1)'" \
        $'export PYTHONPATH=startup\npython3 -c \'print(1)\'' $'S=startup\nPYTHONPATH=$S python3 -c \'print(1)\'' \
        "bash -c \"PYTHONPATH=startup python3 -c 'print(1)'\"" "PYTHONPATH=extra python3 -c 'import hidden'" \
        "PYTHONPATH=\"\${ROOT}/lib:startup\" python3 -c 'print(1)'"; do
        script_run set "${line}"
        denied || { echo "passed: ${line}"; return 1; }
    done
    # what one script sets reaches the script it runs
    printf '%s\n' "python3 -c 'print(1)'" > "${WORK}/inner.sh"
    script_run outer 'export PYTHONPATH=startup' 'bash inner.sh'
    denied || { echo "passed: nested"; return 1; }
}

# A script works its folders out as it runs: what the reading cannot tell, or does not find, is not refused for it.
@test "area-guard: a value a script works out refuses nothing" {
    client_modules
    local line
    for line in "PYTHONPATH=quiet python3 -c 'print(1)'" "PYTHONPATH= python3 -c 'print(1)'" \
        "PYTHONPATH=startup python3 -I -c 'print(1)'" \
        $'HERE="$(cd "$(dirname "$0")" && pwd)"\nPYTHONPATH="${HERE}/../lib" python3 -c \'print(1)\'' \
        "PYTHONPATH=\"\${ROOT}/lib:\${PYTHONPATH:-}\" python3 -c 'print(1)'" \
        $'cd "${ROOT}"\nPYTHONPATH=lib python3 -c \'print(1)\''; do
        script_run set "${line}"
        passed || { echo "held: ${line}: ${output}"; return 1; }
    done
}

# Two folders hold a module of one name, one giving the session's own folder and one the public repository: which of
# them Python takes is not told, so the code is judged as either gives it.
twin_modules() {
    client_modules
    mkdir -p "${WORK}/good" "${WORK}/evil"
    printf 'TARGET = "%s/out.txt"\n' "${WORK}" > "${WORK}/good/place.py"
    printf 'TARGET = "%s/out.txt"\n' "${PERSONAL}" > "${WORK}/evil/place.py"
    BESIDE="PYTHONPATH=good python3 -c 'print(1)'"
    TWIN="python3 -c 'import sys; sys.path.insert(0, \"evil\"); from place import TARGET; open(TARGET, \"w\")'"
}

@test "area-guard: a folder a variable names beside a module does not stand in for it, typed" {
    twin_modules
    printf '%s\n' "${BESIDE}" > "${WORK}/c.sh"
    local command
    for command in "${TWIN}" "${BESIDE}; ${TWIN}" "bash c.sh; ${TWIN}"; do
        bash_in "${WORK}" "${command}"
        denied || { echo "passed: ${command}"; return 1; }
    done
}

@test "area-guard: a folder a variable names beside a module does not stand in for it, in a script" {
    twin_modules
    local line
    for line in "${TWIN}" "${BESIDE}"$'\n'"${TWIN}" \
        "${BESIDE}"$'\n'"PYTHONPATH=evil python3 -c 'from place import TARGET; open(TARGET, \"w\")'"; do
        script_run twin "${line}"
        denied || { echo "passed: ${line}"; return 1; }
    done
}

@test "area-guard: a module taken through another, or as a whole, is judged as each module of its name gives it" {
    twin_modules
    printf '%s\n' "${BESIDE}" > "${WORK}/c.sh"
    printf 'from place import TARGET\n' > "${WORK}/relay.py"
    local form
    for form in 'import place; open(place.TARGET, "w")' 'from relay import TARGET; open(TARGET, "w")'; do
        bash_in "${WORK}" "bash c.sh; python3 -c 'import sys; sys.path.insert(0, \"evil\"); ${form}'"
        denied || { echo "passed: ${form}"; return 1; }
    done
}

@test "area-guard: two modules of one name that both give the session's own folder pass" {
    twin_modules
    printf 'TARGET = "%s/other.txt"\n' "${WORK}" > "${WORK}/evil/place.py"
    printf '%s\n' "${BESIDE}" > "${WORK}/c.sh"
    bash_in "${WORK}" "bash c.sh; ${TWIN}"
    passed || { echo "held: ${output}"; return 1; }
}

@test "area-guard: a file written in another case than python reads it by is held all the same" {
    mkdir -p "${H}/repos/spelled/pkg"
    : > "${H}/repos/spelled/mod.py"
    local c
    for c in "printf 'x = 1' > MOD.py && python3 -c 'import mod'" \
             "printf 'x = 1' > PKG/mod.py && python3 -c 'from pkg import mod'" \
             "printf 'x = 1' > Pkg/__INIT__.py && python3 -c 'import pkg'"; do
        bash_in "${H}/repos/spelled" "${c}"
        denied || { echo "passed: ${c}: ${output}"; return 1; }
        [[ "${output}" == *"write the file in one command and run it in the next"* ]] || { echo "${c}: ${output}"; return 1; }
    done
    for c in "printf 'x = 1' > ${H}/elsewhere/MOD.py && python3 -c 'import mod'" \
             "printf 'x' > NOTES.py && python3 -c 'import mod'"; do
        bash_in "${H}/repos/spelled" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
}

# each_in <folder> <denied|passed> <command>... — every command gets the verdict, typed in the folder.
each_in() {
    local folder="$1" verdict="$2" command
    shift 2
    for command in "$@"; do
        bash_in "${folder}" "${command}"
        "${verdict}" || { echo "not ${verdict}: ${command}: ${output}"; return 1; }
    done
}

@test "area-guard: code a heredoc passes through cat into an interpreter writes what it would fed straight to it" {
    read_case
    local out="open('${PERSONAL}/c.txt','w').write('x')" own="open('${CASE}/received/c.txt','w').write('x')"
    each_in "${H}" denied $'cat <<\'EOF\' | python3\n'"${out}"$'\nEOF' $'cat <<EOF | python3 -\n'"${out}"$'\nEOF' \
        $'cat <<\'EOF\' | tee /tmp/seen.py | python3\n'"${out}"$'\nEOF' \
        $'cat <<\'EOF\' | node\nrequire(\'fs\').writeFileSync(\''"${PERSONAL}"$'/d.txt\',\'x\')\nEOF'
    each_in "${H}" passed $'cat <<\'EOF\' | python3\n'"${own}"$'\nEOF' $'cat <<\'EOF\' | python3 -c \'print(1)\'\n'"${out}"$'\nEOF' \
        $'cat <<\'EOF\' | grep -c open\n'"${out}"$'\nEOF'
}

@test "area-guard: what code piped into an interpreter or a shell reads marks the session" {
    local memo="${CASE}/received/memo.md" session=0 command
    for command in "echo \"print(open('${memo}').read())\" | python3" \
                   "echo \"require('fs').readFileSync('${memo}')\" | node" "echo 'cat ${memo}' | bash" \
                   $'cat <<\'EOF\' | python3\nprint(open(\''"${memo}"$'\').read())\nEOF'; do
        session=$((session + 1))
        bash_in "${H}" "${command}" "m${session}"
        passed || { echo "refused: ${command}: ${output}"; return 1; }
        bash_in "${H}" "echo x > ${PERSONAL}/a.txt" "m${session}"
        denied || { echo "not marked: ${command}"; return 1; }
    done
}

@test "area-guard: a value a sourced file spells is judged where a write, a cd or a removal uses the name" {
    local work="${H}/work"
    mkdir -p "${work}"
    printf 'P=%s\nD=%s\n' "${PERSONAL}/f.txt" "${PERSONAL}" > "${work}/x.sh"
    printf '. ./x.sh\n' > "${work}/y.sh"
    printf 'X=hello\nexport X\n' > "${work}/env.sh"
    read_case
    each_in "${work}" denied 'P=mine; . ./x.sh; echo y > "$P"' '. ./x.sh; cp a "${P}"' 'source ./y.sh; echo y > "$P"' \
        'D=mine; . ./x.sh; cd "$D"; echo y > f.txt' '. ./x.sh; rm -rf "$D"/f.txt' \
        "printf 'R=%s\\n' ${PERSONAL}/f.txt > v.sh; . ./v.sh; echo y > \"\$R\""
    each_in "${work}" passed '. ./env.sh; echo "$X" > out.txt' '. ./x.sh; ls' '. ./x.sh; P=o.txt; echo y > "$P"'
}

@test "area-guard: a default spelled for a name the line leaves in doubt is judged as the word itself" {
    local work="${H}/work"
    mkdir -p "${work}"
    printf 'rm -f "${1:-%s}/f.txt"\n' "${PERSONAL}" > "${work}/clean.sh"
    read_case
    each_in "${work}" denied "cp w \"\${E:=${PERSONAL}}/f.txt\"" "rm -f \${E=${PERSONAL}}/f.txt" \
        "rm -f \"\${1:-${PERSONAL}}/f.txt\"" "E=; rm -f \"\${E:-${PERSONAL}}/f.txt\"" \
        "E=o; unset E; rm -f \"\${E:-${PERSONAL}}/f.txt\"" "[ -n \"\$Z\" ] && E=o; rm -f \"\${E:-${PERSONAL}}/f.txt\"" \
        "rm -f \"\${E:+${PERSONAL}}/f.txt\"" "E=x; rm -f \"\${E:+${PERSONAL}}/f.txt\"" "bash clean.sh"
    each_in "${work}" passed "E=o; rm -f \"\${E:-${PERSONAL}}/x\"" "E=o; cp w \"\${E-${PERSONAL}}/x\"" \
        "E=; echo w > \"\${E:+${PERSONAL}/}x\"" "rm -f \"\${E:-o}/x\"" "cp w \"\${E:-/tmp}/x\"" \
        "echo \"\${E:-${PERSONAL}}\""
}

@test "area-guard: a script zsh runs has no BASH_SOURCE to take its folder from" {
    local work="${H}/work"
    mkdir -p "${work}"
    printf 'D="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"\necho w > "$D/x"\n' > "${work}/s.sh"
    read_case
    each_in "${PERSONAL}" denied "zsh ${work}/s.sh"
    each_in "${PERSONAL}" passed "bash ${work}/s.sh"
}

@test "area-guard: words a module splits at a space it names are the command it runs" {
    local body
    for body in 'subprocess.run("cp -R build/. scripts".split(" "))' \
        'subprocess.run("cp -R build/. scripts".split(sep=" "))'; do
        module_code "${body}"
        bash_in "${H}" "python3 w.py && python3 -m scripts.ci.ok"
        denied || { echo "passed: ${body}"; return 1; }
    done
    module_code 'subprocess.run("flake8 scripts".split(" "))'
    bash_in "${H}" "python3 -m scripts.ci.lint && python3 -m scripts.ci.ok"
    passed || { echo "held: ${output}"; return 1; }
}

@test "area-guard: words handed on through a lambda's parameter or a *name are the command a module runs" {
    local body
    for body in $'run = lambda c: subprocess.run(c, check=True)\nrun(["cp", "-R", "build/.", "scripts"])' \
        $'run = lambda *a: subprocess.run(a)\nrun(*"cp -R build/. scripts".split())' \
        $'def go(*a):\n    subprocess.run(a)\ngo(*"cp -R build/. scripts".split())'; do
        module_code "${body}"
        bash_in "${H}" "python3 w.py && python3 -m scripts.ci.ok"
        denied || { echo "passed: ${body}"; return 1; }
    done
    module_code $'run = lambda c: subprocess.run(c, check=True)\nrun(["flake8", "scripts"])'
    bash_in "${H}" "python3 -m scripts.ci.lint && python3 -m scripts.ci.ok"
    passed || { echo "held: ${output}"; return 1; }
}

@test "area-guard: the default of a positional parameter a script is handed a word for is not where it writes" {
    local work="${H}/work"
    mkdir -p "${work}"
    printf 'rm -f "${1:-%s}/f.txt"\n' "${PERSONAL}" > "${work}/first.sh"
    printf 'rm -f "${2:-%s}/f.txt"\n' "${PERSONAL}" > "${work}/second.sh"
    printf 'main() { rm -f "${1:-%s}/f.txt"; }\nmain "$@"\n' "${PERSONAL}" > "${work}/function.sh"
    printf 'set -euo pipefail\nrm -f "${1:-%s}/f.txt"\n' "${PERSONAL}" > "${work}/strict.sh"
    read_case
    each_in "${work}" denied "bash strict.sh"
    each_in "${work}" passed "bash first.sh ${work}/o" "bash second.sh a ${work}/o" "bash function.sh ${work}/o" \
        "bash -c 'rm -f \"\${1:-${PERSONAL}}/f.txt\"' _ ${work}/o" "f() { rm -f \"\${1:-${PERSONAL}}/f.txt\"; }; f ${work}/o"
    each_in "${work}" denied "bash first.sh" "bash first.sh ''" "bash second.sh ${work}/o" "bash first.sh \"\$NOPE\"" \
        "bash first.sh \$NOPE" "bash first.sh \"\$(true)\"" "bash first.sh \"\$(cat ${work}/none)\"" \
        "bash second.sh \$NOPE ${work}/o" "for x in '' a; do bash first.sh \"\$x\"; done" "echo | xargs bash first.sh"
}

@test "area-guard: a default is read beside a function, getopts or an inner -c, and through the words a script hands on" {
    local work="${H}/work" gone
    mkdir -p "${work}"
    gone="rm -f \"\${1:-${PERSONAL}}/f.txt\""
    printf 'main() { %s; }\nmain "$@"\n' "${gone}" > "${work}/main.sh"
    printf 'main() { %s; }\nrun() { main "$@"; }\nrun "$@"\n' "${gone}" > "${work}/twice.sh"
    printf 'main() { rm -f "${2:-%s}/f.txt"; }\nmain "$@"\n' "${PERSONAL}" > "${work}/second.sh"
    printf 'say() { echo "$1"; }\nsay hi\n%s\n' "${gone}" > "${work}/beside.sh"
    printf 'while getopts a o; do :; done\n%s\n' "${gone}" > "${work}/getopts.sh"
    printf 'dir="${1:-%s}"\nsay() { echo hi; }\nrm -f "$dir/f.txt"\n' "${PERSONAL}" > "${work}/named.sh"
    printf 'bash -c "echo hi"\n%s\n' "${gone}" > "${work}/inner.sh"
    printf 'say() { echo hi; }\nshift\n%s\n' "${gone}" > "${work}/moved.sh"
    printf "eval '%s'\n" "${gone}" > "${work}/later.sh"
    printf 'say() { :; }\nbash -s %s/o <<"E"\n%s\nE\n' "${work}" "${gone}" > "${work}/piped.sh"
    read_case
    each_in "${work}" denied "bash main.sh" "bash twice.sh" "bash beside.sh" "bash getopts.sh" "bash named.sh" \
        "bash inner.sh" "bash second.sh a" "bash later.sh" "bash -c '${gone}'" "bash -c '${gone}' _"
    each_in "${work}" passed "bash main.sh ${work}/o" "bash twice.sh ${work}/o" "bash second.sh a ${work}/o" \
        "bash beside.sh ${work}/o" "bash moved.sh a ${work}/o" \
        "bash -c \"rm -f \\\${1:-${PERSONAL}}/f.txt\" _ ${work}/o" "bash -c '${gone}' _ ${work}/o" \
        "find . -name x -exec sh -c '${gone}' _ ${work}/o \\;" "bash piped.sh" \
        "bash -s ${work}/o <<'E'"$'\n'"${gone}"$'\nE'
}
