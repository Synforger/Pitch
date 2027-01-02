#!/usr/bin/env bats
# agent-hooks/claude-code/hand_after.py (with handed.py, which runs it) — where `hand-writes.txt` says `tell`, what a
# call left on this machine is held after the call to its place, the names, the copies and the key values.

load ../../_internal/helpers
load _internal/verdicts
load _internal/hand-after
load ../../_internal/secret-keys
load ../../_internal/zips

setup() { hand_setup; }

@test "hand-after: with no hand-writes.txt, or with stop, nothing more is looked at than before" {
    read_in "${ACME}/received/notes.md"
    rm "${GUARD_CONFIG_DIR}/hand-writes.txt"
    began
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/a.md"
    after toolu_1 Bash "${PUBLIC}"
    passed
    printf 'stop\n' > "${GUARD_CONFIG_DIR}/hand-writes.txt"
    began
    printf '%s again\n' "${PARAPHRASE}" > "${PUBLIC}/a.md"
    after toolu_2 Bash "${PUBLIC}"
    passed
    unlisted "${PUBLIC}/a.md"
}

@test "hand-after: place: a paraphrase left in a public repository is told and listed, though it holds no word" {
    read_in "${ACME}/received/notes.md"
    began
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/a.md"
    expects toolu_1 "[[\"${PUBLIC}/a.md\", false]]" "acme company"
    after
    reported
    told_of "${PUBLIC}/a.md" place
    listed "${PUBLIC}/a.md"
    [[ "${output}" != *"${PARAPHRASE}"* ]]
    # the file stays where it is
    grep -q "${PARAPHRASE}" "${PUBLIC}/a.md"
}

@test "hand-after: place: another client's folder, a boundary with no word list, is another boundary" {
    read_in "${ACME}/received/notes.md"
    began
    printf '%s\n' "${PARAPHRASE}" > "${BOLT}/a.md"
    expects toolu_1 "[[\"${BOLT}/a.md\", false]]" "acme company"
    after
    reported
    told_of "${BOLT}/a.md" place
    listed "${BOLT}/a.md"
}

@test "hand-after: names: a word of the list of the area that holds the file is told with its line" {
    began
    printf 'settings\nsigned %s\n' "${SENTINEL}" > "${ORG}/team/a.txt"
    expects toolu_1 "[[\"${ORG}/team/a.txt\", false]]" "company"
    after
    reported
    told_of "${ORG}/team/a.txt" names:2
    # neither the word, nor the name of the list
    [[ "${output}" != *"${SENTINEL}"* ]]
    [[ "${output}" != *"company.txt"* ]]
    # its own boundary is no wrong place
    unlisted "${ORG}/team/a.txt"
}

# worktree <path> — a real worktree at <path>, of a repository that stands in a folder named by the word.
worktree() {
    local main="${H}/${SENTINEL}/main"
    if [ ! -d "${main}" ]; then
        git init -q "${main}"
        git -C "${main}" -c user.name=t -c user.email=t@example.invalid commit -q --allow-empty -m base
    fi
    git -C "${main}" worktree add -q --detach "$1"
    grep -q "^gitdir: .*${SENTINEL}" "$1/.git"
}

# relative_paths <worktree> — both files of the pair rewritten with paths from where each stands, as git writes them
# with `worktree.useRelativePaths`.
relative_paths() {
    local record
    record="$(sed 's/^gitdir: //' "$1/.git")"
    printf 'gitdir: %s\n' "$(python3 -c 'import os, sys; print(os.path.relpath(*sys.argv[1:]))' "${record}" "$1")" > "$1/.git"
    python3 -c 'import os, sys; print(os.path.relpath(*sys.argv[1:]))' "$1/.git" "${record}" > "${record}/gitdir"
}

@test "hand-after: names: the one-line .git file of a worktree is not held to the word list, its paths absolute or relative" {
    began
    worktree "${ORG}/team/wt"
    worktree "${ORG}/team/near"
    relative_paths "${ORG}/team/near"
    git -C "${ORG}/team/near" status --porcelain
    expects toolu_1 "[[\"${ORG}/team/wt\", true], [\"${ORG}/team/near\", true]]" "company"
    after
    passed
}

@test "hand-after: names: a .git file that git's record does not name back is held to the word list" {
    local team="${ORG}/team"
    mkdir -p "${team}/hand" "${team}/copy" "${team}/sub" "${H}/${SENTINEL}/module"
    began
    worktree "${team}/wt"
    printf 'gitdir: /x/%s\n' "${SENTINEL}" > "${team}/hand/.git"
    cp "${team}/wt/.git" "${team}/copy/.git"
    printf 'gitdir: %s\n' "${H}/${SENTINEL}/module" > "${team}/sub/.git"
    expects toolu_1 "[[\"${team}/hand\", true], [\"${team}/copy\", true], [\"${team}/sub\", true], [\"${team}/wt\", true]]" "company"
    after
    reported
    told_of "${team}/hand/.git" names:1
    told_of "${team}/copy/.git" names:1
    told_of "${team}/sub/.git" names:1
    [[ "${output}" != *"${team}/wt/.git"* ]]
}

@test "hand-after: names: a worktree's .git with more in it, a link to it and a file of another name are held to the list" {
    local team="${ORG}/team"
    mkdir -p "${team}/link"
    began
    worktree "${team}/more"
    worktree "${team}/wt"
    printf 'signed %s\n' "${SENTINEL}" >> "${team}/more/.git"
    ln -s "${team}/wt/.git" "${team}/link/.git"
    cp "${team}/wt/.git" "${team}/wt/pointer.git"
    expects toolu_1 "[[\"${team}/more\", true], [\"${team}/link\", true], [\"${team}/wt\", true]]" "company"
    after
    reported
    told_of "${team}/more/.git" names
    told_of "${team}/link/.git" names:1
    told_of "${team}/wt/pointer.git" names:1
    [[ "${output}" != *"${team}/wt/.git ("* ]]
}

@test "hand-after: names: a file that cannot be read is told, not passed as clean" {
    began
    printf 'x\n' > "${ORG}/team/a.txt"
    chmod 000 "${ORG}/team/a.txt"
    expects toolu_1 "[[\"${ORG}/team/a.txt\", false]]" "company"
    after
    chmod 644 "${ORG}/team/a.txt"
    reported
    told_of "${ORG}/team/a.txt" names
    [[ "${output}" == *"not known to be clean"* ]]
}

@test "hand-after: copies: text of another area's document is told with its line, without the text" {
    read_in "${ACME}/received/notes.md"
    began
    printf 'heading\n%s\n' "${CLIENT_TEXT}" > "${BOLT}/a.md"
    expects toolu_1 "[[\"${BOLT}/a.md\", false]]" "acme company"
    after
    reported
    told_of "${BOLT}/a.md" place copies:2
    [[ "${output}" != *"seventeen"* ]]
}

# intake_box — the company keeps an intake box, and the client a page it made itself.
intake_box() {
    BOX="${ORG}/intake"
    PAGE="the harbour crane waits for the green signal before noon"
    mkdir -p "${BOX}" "${ACME}/made"
    printf '%s\n' "${PAGE}" > "${ACME}/made/page.md"
    printf '%s\n' 'file:~/org/intake/* @here copies' '* outside' > "${GUARD_CONFIG_DIR}/destinations.txt"
    printf '%s\n' 'company ~/org/intake' '_not-own received/*' > "${GUARD_CONFIG_DIR}/intake.txt"
}

@test "hand-after: copies: a file put into an intake box is not compared with itself where it already lies" {
    intake_box
    read_in "${ACME}/received/notes.md"
    began
    cp "${ACME}/made/page.md" "${BOX}/page.md"
    expects toolu_1 "[[\"${BOX}/page.md\", false]]" "acme company"
    after
    passed
}

@test "hand-after: copies: in an intake box, another document's text and one nobody made is told, and beside it a copy is" {
    intake_box
    read_in "${ACME}/received/notes.md"
    began
    printf '%s\n%s\n' "${PAGE}" "${CLIENT_TEXT}" > "${BOX}/mixed.md"
    cp "${ACME}/received/notes.md" "${BOX}/got.md"
    cp "${ACME}/made/page.md" "${BOX}/page.md"
    cp "${ACME}/made/page.md" "${ORG}/team/page.md"
    expects toolu_1 "[[\"${BOX}\", true], [\"${ORG}/team/page.md\", false]]" "acme company"
    after
    reported
    told_of "${BOX}/mixed.md" copies
    told_of "${BOX}/got.md" copies:1
    told_of "${ORG}/team/page.md" copies:1
    [[ "$(jq -r .reason <<< "${output}")" != *"] ${BOX}/page.md"* ]]
}

# link_in_box — a link in the box to a copy, in no area, of another page of the client.
link_in_box() {
    printf 'the ferry leaves the pier when the lamp turns amber\n' > "${ACME}/made/ferry.md"
    cp "${ACME}/made/ferry.md" "${OUT}/ferry.md"
    ln -s "${OUT}/ferry.md" "${BOX}/z.md"
}

@test "hand-after: copies: a link in an intake box to a copy that lies in no area is told" {
    intake_box
    read_in "${ACME}/received/notes.md"
    began
    link_in_box
    expects toolu_1 "[[\"${BOX}\", true]]" "acme company"
    after
    reported
    told_of "${BOX}/z.md" copies:1
}

@test "hand-after: copies: ... also where a file that is let into the box lies beside it" {
    intake_box
    read_in "${ACME}/received/notes.md"
    began
    cp "${ACME}/made/page.md" "${BOX}/a.md"
    link_in_box
    expects toolu_1 "[[\"${BOX}\", true]]" "acme company"
    after
    reported
    told_of "${BOX}/z.md" copies:1
    [[ "$(jq -r .reason <<< "${output}")" != *"] ${BOX}/a.md"* ]]
}

# key_scan_stand_in — the check after a call runs from a copy of the guard whose key scan finds a made-up key.
key_scan_stand_in() {
    mkdir -p "${BATS_TEST_TMPDIR}/guard"
    cp -R "${GUARD_ROOT}/agent-hooks" "${GUARD_ROOT}/git-hooks" "${GUARD_ROOT}/_common" "${GUARD_ROOT}/scanners" \
        "${BATS_TEST_TMPDIR}/guard/"
    mkdir -p "${BATS_TEST_TMPDIR}/guard/scanners/secrets"
    # a stand-in for the key scan: its contract is `<file>:<line>: <kind>`, exit 1 on a hit, and for `--report-fd`
    # `<number of the file> h|- <lines>|-` a line, then `end`
    cat > "${BATS_TEST_TMPDIR}/guard/scanners/secrets/secret-scan.py" <<'PY'
import os
import sys

files, report = [word for word in sys.argv[1:] if word != "--binaries-as-runs"], None
if files[:1] == ["--report-fd"]:
    report, files = int(files[1]), files[2:]
at = [[number for number, line in enumerate(open(name, errors="replace"), 1) if "FAKE" + "KEY" in line]
      for name in files]
print("\n".join(f"{name}:{number}: api key" for name, numbers in zip(files, at) for number in numbers))
if report is not None:
    answers = [f"{n} {'h' if numbers else '-'} {','.join(map(str, numbers)) or '-'}\n" for n, numbers in enumerate(at)]
    os.write(report, "".join([*answers, "end\n"]).encode())
sys.exit(1 if any(at) else 0)
PY
    AFTER="${BATS_TEST_TMPDIR}/guard/agent-hooks/claude-code/handed.py"
}

@test "hand-after: secret: a key value is told with its line, and not where keys are kept by rule" {
    key_scan_stand_in
    local value
    value="FAKE""KEY-$(date +%s)"
    printf 'ignored.txt\n' > "${PUBLIC}/.gitignore"
    mkdir -p "${PUBLIC}/secrets"
    began
    printf 'one\nkey=%s\n' "${value}" > "${PUBLIC}/config.txt"
    printf 'key=%s\n' "${value}" > "${PUBLIC}/secrets/held.txt"
    printf 'key=%s\n' "${value}" > "${PUBLIC}/.env"
    printf 'key=%s\n' "${value}" > "${PUBLIC}/ignored.txt"
    after toolu_1 Bash "${PUBLIC}"
    reported
    told_of "${PUBLIC}/config.txt" secret:2
    [[ "${output}" != *"${value}"* ]]
    [[ "${output}" != *"held.txt"* && "${output}" != *".env"* && "${output}" != *"ignored.txt"* ]]
}

@test "hand-after: secret: a key that python writes in a folder handed to it by a variable is told" {
    key_scan_stand_in
    local value command event one="${OUT}/one" two="${OUT}/two"
    value="FAKE""KEY-$(date +%s)"
    printf 'key=%s\n' "${value}" > "${OUT}/seed"
    mkdir -p "${one}" "${two}"
    command="d=${one}; e=${two}
python3 -c 'import sys; open(sys.argv[1] + \"/a.txt\", \"w\").write(open(sys.argv[2]).read())' \"\$d\" ${OUT}/seed
python3 -I - \"\$e\" <<'EOF'
import sys
from pathlib import Path
(Path(sys.argv[1]) / 'b.txt').write_text(Path('${OUT}/seed').read_text())
EOF"
    began
    event="$(jq -n --arg x "${command}" --arg c "${PUBLIC}" \
        '{session_id: "s1", tool_name: "Bash", tool_input: {command: $x}, cwd: $c, tool_use_id: "toolu_1",
          hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
    passed
    (cd "${PUBLIC}" && bash -c "${command}")
    after toolu_1 Bash "${PUBLIC}" "${command}"
    reported
    told_of "${one}/a.txt" secret:1
    told_of "${two}/b.txt" secret:1
}

@test "hand-after: secret: the .git file of a worktree is still looked through for keys" {
    key_scan_stand_in
    mkdir -p "${ORG}/team/wt"
    began
    printf 'gitdir: /x/%s\n' "FAKE""KEY-1" > "${ORG}/team/wt/.git"
    expects toolu_1 "[[\"${ORG}/team/wt\", true]]" "company"
    after
    reported
    told_of "${ORG}/team/wt/.git" secret:1
}

@test "hand-after: secret: what a browser writes in a profile of its own is not told, and what lies beside it is" {
    key_scan_stand_in
    local key="FAKE""KEY-1" browser="${PUBLIC}/shots/browser" half="${PUBLIC}/shots/half"
    began
    mkdir -p "${browser}/Default/shared_proto_db" "${half}/Default"
    touch "${browser}/Local State" "${browser}/Last Version" "${half}/Local State"
    printf 'key=%s\n' "${key}" | tee "${browser}/Default/Preferences" "${browser}/Default/shared_proto_db/000003.log" \
        "${browser}/top.txt" "${half}/Default/Preferences" "${PUBLIC}/shots/beside.txt" > /dev/null
    after toolu_1 Bash "${PUBLIC}"
    reported
    told_of "${browser}/top.txt" secret:1
    told_of "${half}/Default/Preferences" secret:1
    told_of "${PUBLIC}/shots/beside.txt" secret:1
    [[ "${output}" != *"browser/Default"* ]]
}

@test "hand-after: secret: a browser given a folder work is kept in leaves the work there told" {
    key_scan_stand_in
    local key="FAKE""KEY-1" work="${PUBLIC}/work"
    began
    mkdir -p "${work}/Profile 1" "${work}/other/deep" "${work}/Default Settings"
    touch "${work}/Local State" "${work}/Last Version"
    printf 'key=%s\n' "${key}" | tee "${work}/Profile 1/Preferences" "${work}/other/deep/open.txt" \
        "${work}/Default Settings/a.txt" > /dev/null
    after toolu_1 Bash "${PUBLIC}"
    reported
    told_of "${work}/other/deep/open.txt" secret:1
    told_of "${work}/Default Settings/a.txt" secret:1
    [[ "${output}" != *"Profile 1"* ]]
}

@test "hand-after: secret: a repository is no browser's profile, whatever files stand at its top or above it" {
    key_scan_stand_in
    local key="FAKE""KEY-1"
    began
    mkdir -p "${PUBLIC}/src"
    touch "${PUBLIC}/Local State" "${PUBLIC}/Last Version" "${H}/repos/Local State" "${H}/repos/Last Version"
    printf 'key=%s\n' "${key}" | tee "${PUBLIC}/src/config.txt" "${PUBLIC}/top.txt" > /dev/null
    after toolu_1 Bash "${PUBLIC}"
    reported
    told_of "${PUBLIC}/src/config.txt" secret:1
    told_of "${PUBLIC}/top.txt" secret:1
}

@test "hand-after: a file tool's write is found in the repository the call stands in, with no place handed over" {
    began
    printf 'signed %s\n' "${SENTINEL}" > "${PUBLIC}/a.md"
    after toolu_1 Write "${PUBLIC}"
    reported
    told_of "${PUBLIC}/a.md" names
}

@test "hand-after: a command's writes are found in the work folder and in the repository it cds to" {
    export GUARD_WORK_FOLDER="${ORG}/team"
    began
    printf 'signed %s\n' "${SENTINEL}" > "${ORG}/team/a.txt"
    printf 'signed %s\n' "${SENTINEL}" > "${PUBLIC}/b.txt"
    after toolu_1 Bash "${OUT}" "cd ${PUBLIC} && python3 gen.py"
    reported
    told_of "${ORG}/team/a.txt" names
    told_of "${PUBLIC}/b.txt" names
}

@test "hand-after: with the places empty, the work folder and the call's repository are still read" {
    export GUARD_WORK_FOLDER="${ORG}/team"
    began
    printf 'signed %s\n' "${SENTINEL}" > "${ORG}/team/a.txt"
    printf 'signed %s\n' "${SENTINEL}" > "${PUBLIC}/b.txt"
    expects toolu_1 "[]" ""
    after toolu_1 Bash "${PUBLIC}"
    reported
    told_of "${ORG}/team/a.txt" names
    told_of "${PUBLIC}/b.txt" names
}

@test "hand-after: a call at the root of the platform or right below it is not held to what lies deeper, but where it was let write" {
    key_scan_stand_in
    local root="${H}/platform" folder
    export AGENT_PLATFORM_ROOT="${root}"
    mkdir -p "${root}/state/tool/logs" "${root}/tools/one"
    for folder in "${root}" "${root}/state"; do
        SESSION="s-${folder##*/}"
        began
        printf 'key=%s\n' "FAKE""KEY-1" > "${root}/state/tool/logs/service.log"
        printf 'key=%s\n' "FAKE""KEY-2" > "${folder}/here.txt"
        printf 'key=%s\n' "FAKE""KEY-3" > "${root}/tools/one/named.txt"
        expects "toolu_${folder##*/}" "[[\"${root}/tools/one/named.txt\", false]]" "" "${folder}"
        after "toolu_${folder##*/}" Bash "${folder}"
        reported
        told_of "${folder}/here.txt" secret:1
        told_of "${root}/tools/one/named.txt" secret:1
        [[ "${output}" != *"service.log"* ]] || { echo "${folder}: ${output}"; false; }
    done
    # a folder further down is read with all below it
    began
    printf 'key=%s\n' "FAKE""KEY-4" > "${root}/state/tool/logs/service.log"
    SESSION=s-deep
    after toolu_deep Bash "${root}/state/tool"
    reported
    told_of "${root}/state/tool/logs/service.log" secret:1
}

@test "hand-after: a write where it belongs says nothing and lists nothing" {
    export GUARD_WORK_FOLDER="${ACME}"
    read_in "${ACME}/received/notes.md"
    began
    printf 'heading\n%s\n' "${CLIENT_TEXT}" > "${ACME}/a.md"
    printf '%s\n' "${PARAPHRASE}" > "${OUT}/scratch.md"
    expects toolu_1 "[[\"${ACME}/a.md\", false], [\"${OUT}/scratch.md\", false]]" "acme company"
    after toolu_1 Bash "${OUT}"
    passed
    unlisted "${ACME}/a.md"
    unlisted "${OUT}/scratch.md"
}

@test "hand-after: the session's own work folder is not listed, a repository apart inside it is" {
    read_in "${ACME}/received/notes.md"
    export GUARD_WORK_FOLDER="${H}/repos"
    began
    printf '%s\n' "${PARAPHRASE}" > "${H}/repos/own.md"
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/a.md"
    expects toolu_1 "[[\"${H}/repos/own.md\", false], [\"${PUBLIC}/a.md\", false]]" "acme company"
    after
    reported
    listed "${PUBLIC}/a.md"
    unlisted "${H}/repos/own.md"
}

@test "hand-after: where git cannot list what stands before a call, no file there counts as the call's to remove" {
    read_in "${ACME}/received/notes.md"
    began
    python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "${PUBLIC}" <<'PY'
import sys

sys.path.insert(0, sys.argv[1])
import hand_after

hand_after._status = lambda top, within: None
hand_after.expect("s1", "toolu_1", [], ["acme", "company"], cwd=sys.argv[2])
PY
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/a.md"
    after toolu_1 Bash "${PUBLIC}"
    reported
    told_of "${PUBLIC}/a.md" place
    [[ "${output}" == *"Do not remove"* && "${output}" != *"Remove each"* ]] || { echo "${output}"; false; }
}

@test "hand-after: of a folder cut off before a call no name is kept, and only a file named there that was not is the call's" {
    local named="${BOLT}/named.md" other="${BOLT}/other.md" record
    printf 'held before\n' > "${BOLT}/keep.md"
    read_in "${ACME}/received/notes.md"
    # the walks before a call have a limit of their own, apart from the look's
    GUARD_HAND_LIST_LIMIT_S=0 expects toolu_1 "[]" "acme company" "${BOLT}"
    record="$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import hand_after
print(hand_after._expected_file("s1", "toolu_1"))' "${GUARD_ROOT}/agent-hooks/claude-code")"
    jq -e --arg f "${BOLT}" '.unlisted | index($f) != null' "${record}"
    began
    # a walk cut off after it met a file
    python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "${BOLT}" "${named}" <<'PY'
import sys

sys.path.insert(0, sys.argv[1])
import hand_after


def cut(folder, **_):
    yield folder / "keep.md", None
    raise hand_after._CutOff


hand_after._files_below = cut
hand_after.expect("s1", "toolu_1", [(sys.argv[3], False)], ["acme", "company"], cwd=sys.argv[2])
PY
    jq -e --arg f "${BOLT}/keep.md" '.there | index($f) == null' "${record}"
    printf '%s\n' "${PARAPHRASE}" > "${named}"
    printf '%s again\n' "${PARAPHRASE}" > "${other}"
    after toolu_1 Bash "${BOLT}"
    reported
    # the named one is known to be new; of the other nothing is known
    [[ "$(jq -r .reason <<< "${output}")" == *"Remove each"*"${named}"*"Do not remove"*"${other}"* ]] \
        || { echo "${output}"; false; }
}

@test "hand-after: one content of a file is told once, and listed again after it was removed and rewritten" {
    read_in "${ACME}/received/notes.md"
    began
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/a.md"
    after toolu_1 Bash "${PUBLIC}"
    reported
    began
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/a.md"
    after toolu_2 Bash "${PUBLIC}"
    passed
    rm "${PUBLIC}/a.md"
    unlisted "${PUBLIC}/a.md"
    began
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/a.md"
    after toolu_3 Bash "${PUBLIC}"
    passed
    listed "${PUBLIC}/a.md"
}

@test "hand-after: a folder of older files moved in is found" {
    read_in "${ACME}/received/notes.md"
    mkdir -p "${OUT}/prepared/deep"
    printf '%s\n' "${PARAPHRASE}" > "${OUT}/prepared/deep/old.md"
    began
    mv "${OUT}/prepared" "${PUBLIC}/moved"
    after toolu_1 Bash "${PUBLIC}"
    reported
    listed "${PUBLIC}/moved/deep/old.md"
}

@test "hand-after: what git already holds at a remote is not the session's writing" {
    read_in "${ACME}/received/notes.md"
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/a.md"
    git -C "${PUBLIC}" add a.md
    git -C "${PUBLIC}" -c user.email="${ALLOWED_EMAIL}" -c user.name=t commit -qm one
    git -C "${PUBLIC}" update-ref refs/remotes/origin/main HEAD
    began
    touch "${PUBLIC}/a.md"
    expects toolu_1 "[[\"${PUBLIC}\", true]]" "acme company"
    after toolu_1 Bash "${PUBLIC}"
    passed
    unlisted "${PUBLIC}/a.md"
}

@test "hand-after: a file committed in the call and at no remote is found" {
    read_in "${ACME}/received/notes.md"
    began
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/a.md"
    git -C "${PUBLIC}" add a.md
    git -C "${PUBLIC}" -c user.email="${ALLOWED_EMAIL}" -c user.name=t commit -qm one
    after toolu_1 Bash "${PUBLIC}"
    reported
    listed "${PUBLIC}/a.md"
}

@test "hand-after: a file another session's call wrote in its work folder is not told and not listed" {
    read_in "${ACME}/received/notes.md"
    began
    after toolu_1 Bash "${PUBLIC}"
    passed
    began
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/theirs.md"
    GUARD_WORK_FOLDER="${PUBLIC}" SESSION=s2 EXTRA_MS=5000 after toolu_2 Bash "${PUBLIC}"
    sleep 0.5
    began
    after toolu_3 Bash "${PUBLIC}"
    passed
    unlisted "${PUBLIC}/theirs.md"
}

# another <call id> <folder> — a call of the session s2, standing in the folder, that holds what was written since
# the last `began`; its own work folder is apart from all of this, as a child tab's is.
another() {
    mkdir -p "${H}/elsewhere"
    GUARD_WORK_FOLDER="${H}/elsewhere" SESSION=s2 EXTRA_MS=5000 after "$1" Bash "$2"
}

@test "hand-after: a file another session wrote where its call stood is not the reader's, though the reader comes later" {
    read_in "${ACME}/received/notes.md"
    began
    after toolu_1 Bash "${ORG}"
    began
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/child.md"
    another toolu_2 "${PUBLIC}"
    sleep 1
    began
    after toolu_3 Bash "${PUBLIC}"
    passed
    unlisted "${PUBLIC}/child.md"
}

@test "hand-after: a file written while both sessions ran a call there is told with a word and not listed" {
    read_in "${ACME}/received/notes.md"
    began
    after toolu_1 Bash "${ORG}"
    began
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/child.md"
    another toolu_2 "${PUBLIC}"
    after toolu_3 Bash "${PUBLIC}"
    reported
    told_of "${PUBLIC}/child.md" place
    [[ "${output}" == *"another session was working here too"* ]]
    [[ "${output}" != *"listed as left outside"* ]]
    unlisted "${PUBLIC}/child.md"
}

@test "hand-after: the output of another conversation's background command is not told; other files there still are" {
    key_scan_stand_in
    export TMPDIR="${H}/tmp"
    local made="${H}/tmp/claude-$(id -u)/project" name value
    value="FAKE""KEY-$(date +%s)"
    mkdir -p "${made}/s1/tasks" "${made}/s2/tasks" "${made}/s3/tasks"
    local theirs="${made}/s2/tasks/theirs.output" named="${made}/s2/tasks/named.output" \
        own="${made}/s1/tasks/own.output" unknown="${made}/s3/tasks/unknown.output" \
        here="${made}/s2/tasks/here.output"
    read_in "${ACME}/received/notes.md"
    began
    after toolu_1 Bash "${ORG}"
    # made while a call of s2 ran and none of this session: s3 has no record of a call
    began
    for name in "${theirs}" "${named}" "${own}" "${unknown}"; do printf 'started\n' > "${name}"; done
    another toolu_2 "${ORG}"
    sleep 1
    began
    for name in "${theirs}" "${named}" "${own}" "${unknown}" "${here}"; do
        printf 'key=%s\n' "${value}" >> "${name}"
    done
    expects toolu_3 "[[\"${H}/tmp\", true], [\"${named}\", false]]"
    after toolu_3 Bash "${OUT}"
    reported
    [[ "${output}" != *"${theirs}"* ]] || { echo "told: ${output}"; return 1; }
    for name in "${named}" "${own}" "${unknown}" "${here}"; do
        [[ "${output}" == *"${name}"* ]] || { echo "not told: ${name}: ${output}"; return 1; }
    done
}

# of_run <conversation> <run folder> — a process of that conversation that is part of that bats run, as long as the
# test needs it (python: macOS shows no environment of the programs of the system); its pid is added to `running`.
of_run() {
    env -u PWA_SID CLAUDE_CODE_SESSION_ID="$1" BATS_RUN_TMPDIR="$2" \
        python3 -c 'import time; time.sleep(60)' > /dev/null 2>&1 3>&- &
    running+=("$!")
}

@test "hand-after: a key in the run folder of another conversation's bats is not told; one in any other still is" {
    key_scan_stand_in
    export TMPDIR="${H}/tmp"
    local value name running=()
    value="FAKE""KEY-$(date +%s)"
    local theirs="${H}/tmp/bats-run-theirs/test/1/body.txt" own="${H}/tmp/bats-run-own/test/1/body.txt" \
        both="${H}/tmp/bats-run-both/test/1/body.txt" nobodys="${H}/tmp/bats-run-nobody/test/1/body.txt" \
        named="${H}/tmp/bats-run-theirs/test/1/named.txt" plain="${H}/tmp/plain/test/1/body.txt" \
        led="${H}/tmp/bats-run-theirs/test/2/body.txt" inner="${H}/tmp/bats-run-theirs/bats-run-inner/body.txt" \
        swapped="${H}/tmp/bats-run-swapped/body.txt"
    for name in "${theirs}" "${own}" "${both}" "${nobodys}" "${plain}" "${led}" "${inner}" "${swapped}"; do
        mkdir -p "$(dirname "${name}")"
    done
    of_run s2 "${H}/tmp/bats-run-theirs"
    of_run s1 "${H}/tmp/bats-run-own"
    of_run s1 "${H}/tmp/bats-run-both"
    of_run s2 "${H}/tmp/bats-run-both"
    of_run s2 "${H}/tmp/plain"      # a folder bats did not name
    of_run s1 "${H}/tmp/bats-run-theirs/bats-run-inner"
    # a run of this conversation whose test names another one: this one is named by what started it, and the shell of
    # macOS between shows nothing
    env -u PWA_SID -u BATS_RUN_TMPDIR CLAUDE_CODE_SESSION_ID=s1 python3 - "${H}/tmp/bats-run-swapped" > /dev/null 2>&1 3>&- <<'PY' &
import os
import subprocess
import sys

named = {**os.environ, "CLAUDE_CODE_SESSION_ID": "s9", "BATS_RUN_TMPDIR": sys.argv[1]}
subprocess.run(["/bin/bash", "-c", 'python3 -c "import time; time.sleep(60)"; :'], env=named)
PY
    running+=("$!")
    read_in "${ACME}/received/notes.md"
    began
    for name in "${theirs}" "${own}" "${both}" "${nobodys}" "${named}" "${plain}" "${led}" "${inner}" "${swapped}"; do
        printf 'key=%s\n' "${value}" > "${name}"
    done
    # handed over: a file, and the folder of another
    expects toolu_1 "[[\"${H}/tmp\", true], [\"${named}\", false], [\"$(dirname "${led}")\", true]]"
    after toolu_1 Bash "${OUT}"
    kill "${running[@]}"
    reported
    [[ "${output}" != *"${theirs}"* ]] || { echo "told: ${output}"; return 1; }
    for name in "${own}" "${both}" "${nobodys}" "${named}" "${plain}" "${led}" "${inner}" "${swapped}"; do
        [[ "${output}" == *"${name}"* ]] || { echo "not told: ${name}: ${output}"; return 1; }
    done
}

@test "hand-after: a bats run is another conversation's only where no process of this one or its tab names it" {
    run python3 - "${BATS_TEST_DIRNAME}/../../../agent-hooks/claude-code" <<'PY'
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import bats_runs


def of(folder, conversation=None, tab=None):
    given = {"BATS_RUN_TMPDIR": folder, "CLAUDE_CODE_SESSION_ID": conversation, "PWA_SID": tab}
    return {name: value for name, value in given.items() if value}


r = "/r/bats-run-"
alone = [of(f"{r}theirs", "s2", "t2"), of(f"{r}theirs"), of(f"{r}tab", "s2", "t1"), of(f"{r}unknown"),
         of(f"{r}asking", "s2"), of(f"{r}own", "s1"), of(f"{r}asking/bats-run-in", "s2"), of("/r/plain", "s2"),
         of("/r", "s2")]
# (id, parent, values): 31 is started by 30, which shows nothing, by 20, a claude of the tab t1; 40 and 41 start each
# other
processes = [(100 + at, 1, named) for at, named in enumerate(alone)] + [
    (20, 1, {"PWA_SID": "t1"}), (30, 20, {}), (31, 30, of(f"{r}swapped", "s9")),
    (40, 41, of(f"{r}round", "s2")), (41, 40, {})]
others, own = bats_runs.sorted_out(processes, "s1", "t1", f"{r}asking")
wanted = {Path(f"{r}{name}").resolve() for name in ("theirs", "asking/bats-run-in", "round")}
assert others == wanted, others
assert own == {Path(f"{r}{name}").resolve() for name in ("tab", "own", "swapped")}, own
line = "bats BATS_RUN_TMPDIR=/r/word -- BATS_RUN_TMPDIR=/r/held CLAUDE_CODE_SESSION_ID=s2"
assert dict(bats_runs.IN_A_LINE.findall(line)) == {"BATS_RUN_TMPDIR": "/r/held", "CLAUDE_CODE_SESSION_ID": "s2"}
PY
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
}

@test "hand-after: the same while the other session's call has not ended, known by where its last call stood" {
    read_in "${ACME}/received/notes.md"
    began
    another toolu_0 "${PUBLIC}"
    # that call is long over, before anything this session's look reaches back to
    sleep 1.5
    began
    after toolu_1 Bash "${ORG}"
    began
    SESSION=s2 expects toolu_2 "[]" ""
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/child.md"
    after toolu_3 Bash "${PUBLIC}"
    reported
    [[ "${output}" == *"another session was working here too"* ]]
    unlisted "${PUBLIC}/child.md"
}

@test "hand-after: and known by the place the running call was let write" {
    read_in "${ACME}/received/notes.md"
    began
    after toolu_1 Bash "${ORG}"
    began
    SESSION=s2 expects toolu_2 "[[\"${PUBLIC}/child.md\", false]]" ""
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/child.md"
    after toolu_3 Bash "${PUBLIC}"
    reported
    [[ "${output}" == *"another session was working here too"* ]]
    unlisted "${PUBLIC}/child.md"
}

# never_came_back <call id> — a call of this session the guard let through that no look after it is made for.
never_came_back() {
    began
    expects "$1" "[]" ""
}

@test "hand-after: a call that came back as an error without running leaves another session's file its own" {
    read_in "${ACME}/received/notes.md"
    began
    after toolu_1 Bash "${ORG}"
    never_came_back toolu_2
    errored toolu_2
    began
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/child.md"
    another toolu_3 "${PUBLIC}"
    sleep 1
    began
    after toolu_4 Bash "${PUBLIC}"
    passed
    unlisted "${PUBLIC}/child.md"
}

@test "hand-after: ... while a call with no result yet still counts as running" {
    read_in "${ACME}/received/notes.md"
    began
    after toolu_1 Bash "${ORG}"
    never_came_back toolu_2
    errored toolu_0
    began
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/child.md"
    another toolu_3 "${PUBLIC}"
    sleep 1
    began
    after toolu_4 Bash "${PUBLIC}"
    reported
    [[ "${output}" == *"another session was working here too"* ]]
}

@test "hand-after: what a command left running wrote is told and listed, with another session at work elsewhere" {
    read_in "${ACME}/received/notes.md"
    mkdir -p "${H}/apart"
    began
    after toolu_1 Bash "${PUBLIC}"
    sleep 1.5
    began
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/later.md"
    another toolu_2 "${H}/apart"
    sleep 1.5
    began
    after toolu_3 Bash "${PUBLIC}"
    reported
    [[ "${output}" != *"was working here too"* ]]
    listed "${PUBLIC}/later.md"
}

@test "hand-after: a destination the guard handed over is listed, though another session works in the repository" {
    read_in "${ACME}/received/notes.md"
    began
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/a.md"
    another toolu_2 "${PUBLIC}"
    expects toolu_3 "[[\"${PUBLIC}/a.md\", false]]" "acme company"
    after toolu_3 Bash "${PUBLIC}"
    reported
    [[ "${output}" != *"was working here too"* ]]
    listed "${PUBLIC}/a.md"
}

@test "hand-after: ... but not what another session wrote below a folder the guard handed over" {
    read_in "${ACME}/received/notes.md"
    began
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/theirs.md"
    another toolu_2 "${PUBLIC}"
    sleep 1.5
    began
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/own.md"
    expects toolu_3 "[[\"${PUBLIC}\", true]]" "acme company"
    after toolu_3 Bash "${PUBLIC}"
    reported
    [[ "${output}" != *"theirs.md"* ]]
    unlisted "${PUBLIC}/theirs.md"
    listed "${PUBLIC}/own.md"
}

@test "hand-after: a listed file another session's call changes is no longer the writer's own" {
    read_in "${ACME}/received/notes.md"
    began
    printf '%s\n' "${PARAPHRASE}" > "${PUBLIC}/a.md"
    after toolu_1 Bash "${PUBLIC}"
    reported
    began
    printf 'a line of another\n' >> "${PUBLIC}/a.md"
    SESSION=s2 after toolu_2 Bash "${PUBLIC}"
    run jq -r '.mixed' "${AREA_GUARD_STATE}"/left-outside/*.json
    [ "${output}" = true ]
}

@test "hand-after: what a look cut off left is looked at after the next call, and nothing is said of it till then" {
    began
    printf 'signed %s\n' "${SENTINEL}" > "${ORG}/team/a.txt"
    expects toolu_1 "[[\"${ORG}/team/a.txt\", false]]" "company"
    GUARD_AREA_CHECK_LIMIT_S=0 after
    passed
    began
    after toolu_2
    reported
    told_of "${ORG}/team/a.txt" names
}

# Looks of 4 s over files the checks read at 1 MiB in half a second, by a clock that only they move. Prints for each look the
# files left for the next and those told as too large: `looks <count> <MiB of each file>...`
looks() {
    python3 - "${BATS_TEST_DIRNAME}/../../../agent-hooks/claude-code" "${BATS_TEST_TMPDIR}" "$@" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import hand_after
clock = [0.0]
hand_after.time = type("Clock", (), {"monotonic": staticmethod(lambda: clock[0])})
def checks(self, files, deadline):
    needed = sum(path.stat().st_size for path in files) / (1 << 20) / 2
    done = clock[0] + needed <= deadline
    clock[0] = clock[0] + needed if done else deadline
    return {}, set() if done else set(files)
hand_after._Judge._group_findings = checks
files = []
for at, size in enumerate(sys.argv[4:]):
    files.append(Path(sys.argv[2]) / f"f{at}")
    with files[-1].open("wb") as made:
        made.truncate(int(size) << 20)
for _ in range(int(sys.argv[3])):
    judge = object.__new__(hand_after._Judge)
    judge.too_large = set()
    _, left = judge.findings(files, clock[0] + 4)
    print("left", *sorted(path.name for path in left), "large", *sorted(path.name for path in judge.too_large))
    files = [path for path in files if path in left]
PY
}

@test "hand-after: a pile larger than one look is worked off, for what a look finished does not come back" {
    run looks 2 1 1 1 1 1 1 1 1 1 1
    [ "${status}" -eq 0 ]
    [ "${lines[0]}" = "left f8 f9 large" ]
    [ "${lines[1]}" = "left large" ]
}

@test "hand-after: a file too large for a whole look is told and not kept, once a look has had the time for it" {
    run looks 2 2 2 20 1
    [ "${status}" -eq 0 ]
    [ "${lines[0]}" = "left f2 large" ]
    [ "${lines[1]}" = "left large f2" ]
}

@test "hand-after: a folder the session may not read is not looked into, unless the call was let write there" {
    export GUARD_WORK_FOLDER="${ORG}/team"
    mkdir -p "${ORG}/team/inner"
    printf 'inner ~/org/team/inner\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    printf '%s\n' "${SENTINEL}" > "${H}/.config/anon-words/inner.txt"
    began
    printf 'signed %s\n' "${SENTINEL}" > "${ORG}/team/inner/theirs.txt"
    after toolu_1 Bash "${OUT}"
    passed
    began
    printf 'signed %s\n' "${SENTINEL}" > "${ORG}/team/inner/named.txt"
    expects toolu_2 "[[\"${ORG}/team/inner/named.txt\", false]]" "company"
    after toolu_2 Bash "${OUT}"
    reported
    told_of "${ORG}/team/inner/named.txt" names
    [[ "${output}" != *"theirs.txt"* ]]
}

@test "hand-after: a file a check could not look through is named, and looked at once more after the next call" {
    mk_key
    bare="$(without_gitleaks)"
    began
    printf 'k = "%s"\n' "${FAKE_KEY}" > "${OUT}/a.txt"
    PATH="${bare}" after toolu_1
    [[ "${output}" == *"key values in files changed here could not be checked"*"${OUT}/a.txt"* ]] \
        || { echo "${output}"; return 1; }
    began
    after toolu_2
    reported
    told_of "${OUT}/a.txt" secret:1
    began
    after toolu_3
    passed
}

@test "hand-after: a file no check could look through twice is told again by name, then no more, and what was found once is not told again" {
    bare="$(without_gitleaks)"
    began
    printf '%s\n' "${SENTINEL}" > "${PUBLIC}/b.txt"
    PATH="${bare}" after toolu_1 Bash "${PUBLIC}"
    [[ "${output}" == *"[names] ${PUBLIC}/b.txt"*"could not be checked"*"${PUBLIC}/b.txt"* ]] \
        || { echo "${output}"; return 1; }
    began
    PATH="${bare}" after toolu_2
    [[ "${output}" == *"could not be checked again"*"${PUBLIC}/b.txt"* && "${output}" != *"[names]"* ]] \
        || { echo "${output}"; return 1; }
    began
    PATH="${bare}" after toolu_3
    passed
    began
    after toolu_4
    passed
    # another file is told of as the first was: a check that failed before silences nothing
    began
    printf 'y\n' > "${OUT}/c.txt"
    PATH="${bare}" after toolu_5
    [[ "${output}" == *"could not be checked"*"${OUT}/c.txt"* && "${output}" != *"b.txt"* ]] \
        || { echo "${output}"; return 1; }
}

@test "hand-after: of many files a check could not look through, every one is named" {
    bare="$(without_gitleaks)"
    began
    for number in 0 1 2 3 4 5 6 7 8 9; do printf 'x\n' > "${OUT}/f${number}.txt"; done
    PATH="${bare}" after toolu_1
    [ "$(grep -o "${OUT}/f[0-9].txt" <<< "${output}" | wc -l | tr -d ' ')" -eq 10 ] || { echo "${output}"; return 1; }
}

@test "hand-after: a listed file is not handed on, whatever it holds" {
    mkdir -p "${H}/handout"
    printf '%s\n' 'file:~/handout/* company' '* outside' > "${GUARD_CONFIG_DIR}/destinations.txt"
    git init -q "${H}/handout"
    git -C "${H}/handout" remote add origin "${OTHER_URL}"
    printf 'an older list\n' > "${H}/handout/old.md"
    git -C "${H}/handout" add old.md
    # committed well before the call: a commit of the second the file was made in counts as the call's own
    GIT_COMMITTER_DATE="2020-01-01T00:00:00Z" git -C "${H}/handout" commit -q -m "a list"
    sleep 1.5    # past what a look takes for the call's own time
    read_in "${ACME}/received/notes.md"
    began
    printf '%s\n' "${PARAPHRASE}" > "${H}/handout/a.md"
    printf '%s\n' "${PARAPHRASE}" >> "${H}/handout/old.md"
    after toolu_1 Bash "${H}/handout"
    reported
    [[ "${output}" == *"not sent to file:~/handout/a.md: it was left outside the folder it belongs to; remove it"* ]] || { echo "${output}"; false; }
    [[ "${output}" == *"not sent to file:~/handout/old.md: it was left outside the folder it belongs to; put back"* ]] || { echo "${output}"; false; }
}

# written_later <file> — what a command left running writes, once its own call is over, and then a call elsewhere.
written_later() {
    sleep 1.5
    printf '%s\n' "${PARAPHRASE}" > "$1"
    sleep 1.5
    began
    after toolu_later Bash "${OUT}" true
}
# held <file> — told and listed by its place
held() {
    reported
    told_of "$1" place
    listed "$1"
}

@test "hand-after: left running: the place a command ending in & was let write is read by the later looks" {
    read_in "${ACME}/received/notes.md"
    began
    expects toolu_1 "[[\"${PUBLIC}/bg.txt\", false]]" "acme company"
    after toolu_1 Bash "${OUT}" "(sleep 3; echo x > ${PUBLIC}/bg.txt) >/dev/null 2>&1 &"
    passed
    written_later "${PUBLIC}/bg.txt"
    held "${PUBLIC}/bg.txt"
    # and by the looks after that one
    written_later "${PUBLIC}/bg.txt.2"
    passed
    began
    expects toolu_2 "[]" "acme company"
    after toolu_2 Bash "${OUT}" true
    passed
}

@test "hand-after: left running: so is the folder a background command stood in, and a watch's" {
    local background tool folder form
    read_in "${ACME}/received/notes.md"
    for form in "1 Bash ${PUBLIC}" "0 Monitor ${BOLT}"; do
        read -r background tool folder <<< "${form}"
        began
        BACKGROUND="${background}" after "toolu_${tool}" "${tool}" "${folder}" "python3 gen.py"
        passed
        written_later "${folder}/${tool}.md"
        held "${folder}/${tool}.md"
    done
}

@test "hand-after: left running: a command that ends with its call leaves no place behind" {
    read_in "${ACME}/received/notes.md"
    began
    after toolu_1 Bash "${PUBLIC}" "make && echo 'R&D' 2>&1 &>/dev/null |& curl 'http://localhost/?a=1&b=2'"
    passed
    written_later "${PUBLIC}/theirs.md"
    passed
    unlisted "${PUBLIC}/theirs.md"
}

# top_places — the top folders of the machine as the guard names them for a text `/*`: [[path, true], ...].
top_places() {
    python3 -c 'import json; from pathlib import Path
print(json.dumps([[str(p.resolve()), True] for p in sorted(Path("/").iterdir()) if p.is_dir() and p.name[0] != "."]))'
}

@test "hand-after: left running: the top folders a /* came to are not kept, and the next look reads none of them" {
    local kept
    read_in "${ACME}/received/notes.md"
    began
    expects toolu_1 "$(top_places | jq -c --arg p "${PUBLIC}" '. + [[$p, true]]')" "acme company"
    GUARD_HAND_BROAD_LIMIT_S=0.01 BACKGROUND=1 after toolu_1 Bash "${OUT}"
    kept="$(jq -r '.[][0]' "${AREA_GUARD_STATE}/area-writes/running-on/s1")"
    grep -qx "${PUBLIC}" <<< "${kept}"
    [[ $'\n'"${kept}"$'\n' != *$'\n/usr\n'* ]] || { echo "kept: ${kept}"; return 1; }
    GUARD_HAND_BROAD_LIMIT_S=0.01 written_later "${PUBLIC}/bg.md"
    held "${PUBLIC}/bg.md"
    [[ "${output}" != *"was cut off"* ]]
}

@test "hand-after: left running: top folders a session already keeps are not read again, and one named alone stays" {
    local kept
    read_in "${ACME}/received/notes.md"
    began
    after toolu_1 Bash "${OUT}" true    # where the session's looks start from
    passed
    mkdir -p "${AREA_GUARD_STATE}/area-writes/running-on"
    top_places | jq -c --arg p "${PUBLIC}" '. + [[$p, false]]' > "${AREA_GUARD_STATE}/area-writes/running-on/s1"
    GUARD_HAND_BROAD_LIMIT_S=0.01 written_later "${PUBLIC}/bg.md"
    held "${PUBLIC}/bg.md"
    [[ "${output}" != *"was cut off"* ]]
    kept="$(jq -r '.[][0]' "${AREA_GUARD_STATE}/area-writes/running-on/s1")"
    grep -qx "${PUBLIC}" <<< "${kept}"
    [[ $'\n'"${kept}"$'\n' != *$'\n/usr\n'* ]] || { echo "still kept: ${kept}"; return 1; }
    python3 - "${GUARD_ROOT}/agent-hooks/claude-code" <<'PY'
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import hand_after

tmp = str(Path("/tmp").resolve())
kept = hand_after._running_on("s2", [(tmp, True)])
assert [str(place) for place, _ in kept] == [tmp], kept
PY
}

@test "hand-after: another user's file is left out only where this user may write neither it nor its folder" {
    [ "$(id -u)" -ne 0 ] || skip "root may write every file"
    key_scan_stand_in
    local value="FAKE""KEY-1" shut="${PUBLIC}/shut"
    # the looking user is made another than the files' own; what it may write is still asked of the system
    mkdir -p "${BATS_TEST_TMPDIR}/another-user" "${shut}"
    printf 'import os\nowner = os.getuid()\nos.geteuid = lambda: owner + 1\n' \
        > "${BATS_TEST_TMPDIR}/another-user/sitecustomize.py"
    began
    printf 'key=%s\n' "${value}" > "${PUBLIC}/closed.txt"
    printf 'key=%s\n' "${value}" > "${shut}/open.txt"
    printf 'key=%s\n' "${value}" > "${shut}/closed.txt"
    printf 'key=%s\n' "${value}" > "${shut}/named.txt"
    chmod 444 "${PUBLIC}/closed.txt" "${shut}/closed.txt" "${shut}/named.txt"
    chmod 555 "${shut}"
    expects toolu_1 "[[\"${shut}/named.txt\", false]]"
    PYTHONPATH="${BATS_TEST_TMPDIR}/another-user" after toolu_1 Bash "${PUBLIC}"
    chmod 755 "${shut}"
    reported
    told_of "${PUBLIC}/closed.txt" secret:1     # closed, in a folder of this user
    told_of "${shut}/open.txt" secret:1         # in a closed folder, and may be written
    [[ "${output}" != *shut/closed.txt* && "${output}" != *shut/named.txt* ]] || { echo "${output}"; return 1; }
    # a file the system keeps, as it is on macOS and on Linux
    python3 - "${GUARD_ROOT}/agent-hooks/claude-code" <<'PY'
import os
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import hand_after

assert hand_after._no_call_wrote(Path("/etc/hosts"), os.stat("/etc/hosts"))
PY
}

@test "hand-after: the record a session keeps of itself is not looked at, and what lies beside it or is only named so is" {
    key_scan_stand_in
    local value="FAKE""KEY-3" id="0f0e0d0c-1111-4222-8333-444455556666" kept="${H}/.claude-work/projects/-home-x"
    mkdir -p "${kept}/${id}/subagents" "${kept}/${id}/tool-results" "${kept}/memory"
    began
    printf 'key=%s\n' "${value}" | tee "${kept}/${id}.jsonl" "${kept}/${id}/subagents/agent-1.jsonl" \
        "${kept}/${id}/tool-results/a.txt" "${kept}/memory/notes.md" "${kept}/notes.jsonl" \
        "${PUBLIC}/${id}.jsonl" > /dev/null
    expects toolu_1 "[[\"${H}/.claude-work/projects\", true]]"
    after toolu_1 Bash "${PUBLIC}"
    reported
    [[ "${output}" != *"-home-x/${id}.jsonl"* && "${output}" != *agent-1.jsonl* ]] || { echo "${output}"; return 1; }
    told_of "${kept}/${id}/tool-results/a.txt" secret:1
    told_of "${kept}/memory/notes.md" secret:1
    told_of "${kept}/notes.jsonl" secret:1
    told_of "${PUBLIC}/${id}.jsonl" secret:1
}

@test "hand-after: the history Claude Code keeps of what was typed is not looked at, and what lies beside it or is only named so is" {
    key_scan_stand_in
    local value="FAKE""KEY-4" config="${H}/.claude-work"
    mkdir -p "${config}/skills"
    began
    printf 'key=%s\n' "${value}" | tee "${config}/history.jsonl" "${config}/notes.jsonl" "${config}/skills/history.jsonl" \
        "${PUBLIC}/history.jsonl" > /dev/null
    expects toolu_1 "[[\"${config}\", true]]"
    after toolu_1 Bash "${PUBLIC}"
    reported
    [[ "${output}" != *".claude-work/history.jsonl"* ]] || { echo "${output}"; return 1; }
    told_of "${config}/notes.jsonl" secret:1
    told_of "${config}/skills/history.jsonl" secret:1
    told_of "${PUBLIC}/history.jsonl" secret:1
}

@test "hand-after: the key Claude Code keeps for a running session is not looked at, and what lies beside it or is only named so is" {
    key_scan_stand_in
    local value="FAKE""KEY-5" config="${H}/.claude-work" name
    name="4242.$(printf 'ab%.0s' {1..32}).key"
    mkdir -p "${config}/sessions/below"
    began
    printf 'key=%s\n' "${value}" | tee "${config}/sessions/${name}" "${config}/sessions/4242.key" "${config}/sessions/x${name}" \
        "${config}/sessions/below/${name}" "${config}/${name}" "${PUBLIC}/${name}" > /dev/null
    expects toolu_1 "[[\"${config}\", true]]"
    after toolu_1 Bash "${PUBLIC}"
    reported
    [[ "${output}" != *".claude-work/sessions/${name}"* ]] || { echo "${output}"; return 1; }
    told_of "${config}/sessions/4242.key" secret:1
    told_of "${config}/sessions/x${name}" secret:1
    told_of "${config}/sessions/below/${name}" secret:1
    told_of "${config}/${name}" secret:1
    told_of "${PUBLIC}/${name}" secret:1
}

@test "hand-after: the signature Claude Code keeps of its limits is not looked at, and a file of its name that says more is" {
    signature_looked_at policy-limits.json.signature.json
}

@test "hand-after: ... and so is the one it keeps of the settings it was handed" {
    signature_looked_at remote-settings.json.signature.json
}

# signature_looked_at <name> — of the files of that name, the signature alone in a config folder is not told.
signature_looked_at() {
    key_scan_stand_in
    local value="FAKE""KEY-6" work="${H}/.claude-work" other="${H}/.claude-other" name="$1"
    local twice="${H}/.claude-twice" long="${H}/.claude-long"
    mkdir -p "${work}" "${other}" "${twice}" "${long}"
    began
    printf '{"jws":"eyJhbGciOiJFUzI1NiJ9.%s.c2ln","receivedAt":1}\n' "${value}" | tee "${work}/${name}" "${work}/x${name}" \
        "${PUBLIC}/${name}" > /dev/null
    printf '{"jws":"eyJhbGciOiJFUzI1NiJ9.e30.c2ln","receivedAt":1,"note":"%s"}\n' "${value}" > "${other}/${name}"
    # a field written twice, of which a reader of JSON keeps the last; and a text behind as much as is read of a file
    printf '{"jws":"%s","jws":"eyJhbGciOiJFUzI1NiJ9.e30.c2ln","receivedAt":1}\n' "${value}" > "${twice}/${name}"
    printf '{"jws":"eyJhbGciOiJFUzI1NiJ9.e30.c2ln","receivedAt":1}%65536s%s\n' "" "${value}" > "${long}/${name}"
    expects toolu_1 "[[\"${work}\", true], [\"${other}\", true], [\"${twice}\", true], [\"${long}\", true]]"
    after toolu_1 Bash "${PUBLIC}"
    reported
    [[ "${output}" != *".claude-work/${name}"* ]] || { echo "${output}"; return 1; }
    told_of "${work}/x${name}" secret:1
    told_of "${PUBLIC}/${name}" secret:1
    told_of "${other}/${name}" secret:1
    told_of "${twice}/${name}" secret:1
    told_of "${long}/${name}" secret:1
}

# in_temporary <seconds before and after the write> <file> — a key put into <file> of the temporary folder a call left
# running was let write whole, with that long between the write and the calls around it; then the look of the later call
# (the command it runs: LATER).
in_temporary() {
    key_scan_stand_in
    export TMPDIR="${H}/tmp"
    mkdir -p "$(dirname "$2")"
    began
    expects toolu_1 "[[\"${TMPDIR}\", true]${NARROW:+, [\"${NARROW}\", true]}]"
    BACKGROUND=1 after toolu_1 Bash "${OUT}" "python3 gen.py"
    passed
    sleep "$1"
    [ "$1" != 0 ] || { began; expects toolu_2 "[]"; }
    printf 'key=%s\n' "FAKE""KEY-6" > "$2"
    sleep "$1"
    [ "$1" = 0 ] || { began; expects toolu_2 "[]"; }
    after toolu_2 Bash "${OUT}" "${LATER:-true}"
}

@test "hand-after: a temporary folder let write whole says nothing of a file changed there in no call of the session" {
    in_temporary 1.5 "${H}/tmp/theirs/kept.json"
    passed
}

@test "hand-after: ... but of one changed there in a call of the session" {
    in_temporary 0 "${H}/tmp/mine/kept.json"
    reported
    told_of "${H}/tmp/mine/kept.json" secret:1
}

@test "hand-after: ... and of one below a narrower place the call left running was let write" {
    NARROW="${H}/tmp/job" in_temporary 1.5 "${H}/tmp/job/kept.json"
    reported
    told_of "${H}/tmp/job/kept.json" secret:1
}

@test "hand-after: ... and of one in a folder the command of the later call names" {
    LATER="make -C ${H}/tmp/job" in_temporary 1.5 "${H}/tmp/job/kept.json"
    reported
    told_of "${H}/tmp/job/kept.json" secret:1
}

@test "hand-after: a key file this session made and closed to writing is told, in a closed folder too" {
    key_scan_stand_in
    local shut="${PUBLIC}/shut"
    mkdir -p "${shut}"
    began
    printf 'key=%s\n' "FAKE""KEY-2" > "${shut}/own.txt"
    chmod 444 "${shut}/own.txt"
    chmod 555 "${shut}"
    after toolu_1 Bash "${PUBLIC}"
    chmod 755 "${shut}"
    reported
    told_of "${shut}/own.txt" secret:1
}

@test "hand-after: the repository of many files of one folder is asked of git once, not once a file" {
    read_in "${ACME}/received/notes.md"
    mkdir -p "${H}/shim"
    printf '#!/bin/sh\ncase "$*" in *--show-toplevel*) echo asked >> "%s" ;; esac\nexec "%s" "$@"\n' \
        "${H}/asked" "$(command -v git)" > "${H}/shim/git"
    chmod +x "${H}/shim/git"
    began
    for number in $(seq 1 30); do printf '%s %s\n' "${PARAPHRASE}" "${number}" > "${PUBLIC}/${number}.md"; done
    PATH="${H}/shim:${PATH}" after toolu_1 Bash "${PUBLIC}"
    reported
    [ "$(wc -l < "${H}/asked")" -lt 10 ] || { echo "asked $(wc -l < "${H}/asked") times"; false; }
}

@test "hand-after: the home folder's links are followed once for all the files a walk meets, not once a file" {
    mkdir -p "${OUT}/many"
    (cd "${OUT}/many" && touch {1..200})
    run python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "${OUT}/many" <<'PY'
import sys
import time
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import hand_after

followed, resolved = [], hand_after.resolved
hand_after.resolved = lambda path: (followed.append(path), resolved(path))[1]
look = hand_after._Look({}, "s1")
look.since = 0.0
look._walk(Path(sys.argv[2]), deep=True, deadline=time.monotonic() + 15, after=None)
print(len(look.found), len(followed) <= 1)
PY
    [ "${output}" = "200 True" ] || { echo "${output}"; return 1; }
}

@test "hand-after: the top folders of the machine, named all at once, take no time from a place of the call and are told as one" {
    local tops
    tops="$(top_places)"
    began
    printf 'signed %s\n' "${SENTINEL}" > "${ORG}/team/a.txt"
    expects toolu_1 "$(jq -c --arg p "${ORG}/team" '. + [[$p, true]]' <<< "${tops}")" "company"
    GUARD_AREA_WALK_LIMIT_S=1.5 GUARD_HAND_BROAD_LIMIT_S=0.01 after
    reported
    told_of "${ORG}/team/a.txt" names:1
    [ "$(grep -o 'was cut off' <<< "${output}" | wc -l)" -eq 1 ]
    [[ "${output}" == *"changed under / was cut off"* ]]
}

@test "hand-after: the root itself, named as one place, is looked at briefly and not gone on with" {
    began
    printf 'signed %s\n' "${SENTINEL}" > "${ORG}/team/a.txt"
    printf 'signed %s\n' "${SENTINEL}" > "${ORG}/team/b.txt"
    # as the guard hands over a `/` it read in the code a call runs, beside a place that is no top folder
    expects toolu_1 "[[\"/\", true], [\"${ORG}/team/a.txt\", false]]" "company"
    GUARD_AREA_WALK_LIMIT_S=0.3 GUARD_HAND_BROAD_LIMIT_S=0.3 BACKGROUND=1 after toolu_1 Bash "${ORG}/team"
    reported
    told_of "${ORG}/team/a.txt" names:1
    told_of "${ORG}/team/b.txt" names:1
    run jq -r '.[][0]' "${AREA_GUARD_STATE}/area-writes/running-on/s1"
    ! grep -qx / <<< "${output}" || { echo "kept running: ${output}"; return 1; }
    run python3 -c 'import sys
sys.path.insert(0, sys.argv[1])
import walk_rests
print("\n".join(rest.folder for rest in walk_rests.load("s1")))' "${GUARD_ROOT}/agent-hooks/claude-code"
    ! grep -qx / <<< "${output}" || { echo "to be gone on with: ${output}"; return 1; }
}

# marks_apart — the guard keeps its marks in a folder with a folder beside it (in the company's
# folder, whose word list holds what is written there), and holds files of its own there.
marks_apart() {
    export AREA_GUARD_STATE="${ORG}/keep/guard/marks"
    mkdir -p "${AREA_GUARD_STATE}/filler" "${ORG}/keep/guard/beside"
    local i
    for i in $(seq 1 30); do : > "${AREA_GUARD_STATE}/filler/${i}"; done
}
# none_left_of_marks — nothing under the marks folder is kept for a later look of the session.
none_left_of_marks() {
    python3 -c 'import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import area_marks, walk_rests
marks = Path(sys.argv[2]).resolve()
left = [str(path) for path in area_marks.unlooked("s1", "*hand")]
for rest in walk_rests.load("s1"):
    left += [rest.folder, *(path for path, _ in rest.files), *(path for path, _ in rest.folders)]
kept = [path for path in left if Path(path).is_relative_to(marks)]
sys.exit(f"{len(kept)} left under the marks folder, such as {kept[:3]}" if kept else 0)' \
        "${GUARD_ROOT}/agent-hooks/claude-code" "${AREA_GUARD_STATE}"
}
# out_of_time <command...> — the look has no time for its walks, so what it would walk is kept for a later one.
out_of_time() { GUARD_AREA_WALK_LIMIT_S=0 GUARD_HAND_BROAD_LIMIT_S=0 "$@"; }

@test "hand-after: a cd into the guard's marks folder leaves none of it to be looked at" {
    marks_apart
    began
    out_of_time after toolu_1 Bash "${AREA_GUARD_STATE}"
    none_left_of_marks
}

@test "hand-after: ... nor does naming it, or a file of it, as a place" {
    marks_apart
    began
    expects toolu_1 "[[\"${AREA_GUARD_STATE}\", true], [\"${AREA_GUARD_STATE}/filler/1\", false]]" ""
    : > "${AREA_GUARD_STATE}/filler/1"
    out_of_time after toolu_1
    none_left_of_marks
}

@test "hand-after: ... nor naming a folder above it, while what is written beside it is still told" {
    marks_apart
    began
    printf 'signed %s\n' "${SENTINEL}" > "${ORG}/keep/guard/beside/a.txt"
    expects toolu_1 "[[\"${ORG}/keep/guard\", true]]" "company"
    after toolu_1
    reported
    told_of "${ORG}/keep/guard/beside/a.txt" names:1
    began
    expects toolu_2 "[[\"${ORG}/keep/guard\", true]]" "company"
    out_of_time after toolu_2
    none_left_of_marks
}

@test "hand-after: names: every file told is named, however many" {
    began
    local i
    for i in 1 2 3 4 5 6 7 8 9 10 11; do printf 'signed %s\n' "${SENTINEL}" > "${ORG}/team/f${i}.md"; done
    expects toolu_1 "[[\"${ORG}/team\", true]]" "company"
    after
    reported
    for i in 1 2 3 4 5 6 7 8 9 10 11; do told_of "${ORG}/team/f${i}.md" names:1; done
}

@test "hand-after: copies: a file with another client's name hides nothing another file carries from a document" {
    read_in "${ACME}/received/notes.md"
    began
    printf 'order for acme\n' > "${BOLT}/named.md"
    printf 'heading\n%s\n' "${CLIENT_TEXT}" > "${BOLT}/copied.md"
    expects toolu_1 "[[\"${BOLT}\", true]]" "acme company"
    after
    reported
    told_of "${BOLT}/named.md" copies:1
    told_of "${BOLT}/copied.md" copies:2
}

@test "hand-after: copies: a document scan that fails after a name was found keeps the name, and says the rest is unchecked" {
    read_in "${ACME}/received/notes.md"
    began
    printf 'order for acme\n' > "${BOLT}/named.md"
    printf 'words of my own\n' > "${BOLT}/own.md"
    expects toolu_1 "[[\"${BOLT}\", true]]" "acme company"
    unjudging
    after
    reported
    told_of "${BOLT}/named.md" copies:1
    [[ "${output}" == *"copies of documents in files changed here"* ]]
}

# zipped <zip> <name> <text>... — a zip of those files. A text that starts with `zip:` is a zip of one file that holds
# the rest of it; `torn` is what starts as a zip and is none.
zipped() {
    python3 - "$@" <<'PY'
import io
import sys
import zipfile


def data(text):
    if text == "torn":
        return b"PK\x03\x04broken"
    if not text.startswith("zip:"):
        return text.encode()
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as made:
        made.writestr("in.txt", text[4:])
    return inner.getvalue()


with zipfile.ZipFile(sys.argv[1], "w") as made:
    for name, text in zip(sys.argv[2::2], sys.argv[3::2]):
        made.writestr(name, data(text))
PY
}

@test "hand-after: names: a zip with a word in a file of it, or a file that cannot be read, is told by its name" {
    began
    zipped "${PUBLIC}/word.zip" a.txt "signed ${SENTINEL}"
    zipped "${PUBLIC}/shut.zip" in.zip torn
    zipped "${PUBLIC}/nested.zip" in.zip "zip:signed ${SENTINEL}"
    zipped "${PUBLIC}/bare.zip" a.txt "nothing here"
    zipped "${PUBLIC}/o.docx" word/document.xml "<a>${SENTINEL}</a>"
    after toolu_1 Bash "${PUBLIC}"
    reported
    told_of "${PUBLIC}/word.zip" names
    told_of "${PUBLIC}/nested.zip" names
    told_of "${PUBLIC}/shut.zip" names
    [[ "${output}" == *"shut.zip (could not be read"* ]]
    # an Office document is told by its own lines, as before
    told_of "${PUBLIC}/o.docx" names:1
    [[ "${output}" != *"bare.zip"* && "${output}" != *"${SENTINEL}"* ]]
    # an archive is told with no line
    ! jq -r .reason <<< "${output}" | grep -E '\] [^ ]*\.zip .*names line'
}

@test "hand-after: copies: a zip told for a word in it is still compared with other areas' documents" {
    read_in "${ACME}/received/notes.md"
    began
    zipped "${PUBLIC}/both.zip" a.txt "${CLIENT_TEXT}" b.txt "signed ${SENTINEL}"
    # in the company's own folder the copy check holds the text to the company's words too, and numbers its lines
    zipped "${ORG}/team/held.zip" a.txt "${CLIENT_TEXT}" b.txt "signed ${SENTINEL}"
    expects toolu_1 "[[\"${PUBLIC}/both.zip\", false], [\"${ORG}/team/held.zip\", false]]" "acme company"
    after
    reported
    told_of "${PUBLIC}/both.zip" names copies
    told_of "${ORG}/team/held.zip" names
    ! jq -r .reason <<< "${output}" | grep -E '\.zip .*names line'
}

# spelled_call <cwd> <command> — a session ($SESSION) that read in bolt alone makes the call as it goes: the check
# before it lets it run, it runs, the check after it.
spelled_call() {
    read_in "${BOLT}/n.md" "${SESSION}" || return 1
    began
    run hook_entry "${HOOK}" <<< "$(jq -n --arg x "$2" --arg c "$1" --arg s "${SESSION}" '{session_id: $s, tool_name: "Bash",
        tool_use_id: "toolu_1", tool_input: {command: $x}, cwd: $c, hook_event_name: "PreToolUse"}')"
    [ -z "${output}" ] || { echo "refused: ${output}"; return 1; }
    (cd "$1" && bash -c "$2" < /dev/null)
    after toolu_1 Bash "$1" "$2"
}

@test "hand-after: a folder the line spells a path of, in another boundary, is looked at: what is written and removed there" {
    export GUARD_HAND_NAMED_LIMIT_S=10    # as the other limits of the fixtures: a loaded machine cuts nothing off
    printf 'b\n' > "${BOLT}/n.md"
    printf 'import sys\nfor p in sys.argv[1:]:\n    open(p, "w").write("changed\\n")\n' > "${OUT}/w.py"
    printf 'keep\n' > "${ACME}/f.txt"
    SESSION=s1 spelled_call "${OUT}" "P=\$(echo ${ACME}/f.txt); python3 w.py \"\$P\""
    reported
    told_of "${ACME}/f.txt" place
    printf 'keep\n' > "${ACME}/g.txt"
    SESSION=s2 spelled_call "${OUT}" "find ${ACME} -name 'g*' | xargs rm"
    reported
    [[ "${output}" == *"[removed] ${ACME}/g.txt"* ]]
    git init -q "${ACME}/repo"
    printf 'keep\n' > "${ACME}/repo/kept.txt"
    git -C "${ACME}/repo" add kept.txt
    git -C "${ACME}/repo" -c user.name=t -c user.email=t@example.invalid -c core.hooksPath=/dev/null commit -qm one
    # what `command` runs is not read before the call; a plain `echo` is, and the removal is refused there
    SESSION=s3 spelled_call "${OUT}" "P=\$(command echo ${ACME}/repo/kept.txt); rm \"\$P\""
    reported
    [[ "${output}" == *"[removed] ${ACME}/repo/kept.txt"* ]]
}

@test "hand-after: ... also where a short option is glued to its path, and a value that is no folder adds none" {
    export GUARD_HAND_NAMED_LIMIT_S=10
    printf 'b\n' > "${BOLT}/n.md"
    printf 'import sys\nfor p in sys.argv[1:]:\n    open(p[2:], "w").write("changed\\n")\n' > "${OUT}/w.py"
    printf 'keep\n' > "${ACME}/f.txt"
    SESSION=s1 spelled_call "${OUT}" "P=\$(echo -o${ACME}/f.txt); python3 w.py \"\$P\""
    reported
    told_of "${ACME}/f.txt" place
    read_in "${BOLT}/n.md" s2
    began
    run hook_entry "${HOOK}" <<< "$(jq -n --arg x "printf x -o json -ofile.txt -o/dev/null -op/nowhere/at/all > o.txt" --arg c "${OUT}" \
        '{session_id: "s2", tool_name: "Bash", tool_use_id: "toolu_1", tool_input: {command: $x}, cwd: $c,
          hook_event_name: "PreToolUse"}')"
    [ -z "${output}" ] || { echo "refused: ${output}"; false; }
    jq -e -s '.[1].spelled == []' "${AREA_GUARD_STATE}/area-writes/expected/s2_toolu_1"
}

@test "hand-after: ... and a removal where the session may remove, or by one that read nothing, says nothing" {
    printf 'b\n' > "${BOLT}/n.md"
    printf 'keep\n' > "${OUT}/g.txt"
    SESSION=s1 spelled_call "${OUT}" "find ${OUT} -name 'g*' | xargs rm"
    passed
    printf 'keep\n' > "${BOLT}/g.txt"
    SESSION=s2 spelled_call "${OUT}" "find ${BOLT} -name 'g*' | xargs rm"
    passed
    # a session that read nothing is held to no place
    printf 'keep\n' > "${ACME}/g.txt"
    began
    run hook_entry "${HOOK}" <<< "$(jq -n --arg x "find ${ACME} -name 'g*' | xargs rm" --arg c "${OUT}" '{session_id: "s9",
        tool_name: "Bash", tool_use_id: "toolu_1", tool_input: {command: $x}, cwd: $c, hook_event_name: "PreToolUse"}')"
    rm "${ACME}/g.txt"
    SESSION=s9 after toolu_1 Bash "${OUT}"
    passed
}

@test "hand-after: every file too large for a look is named, however many" {
    run python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "${BATS_TEST_TMPDIR}" <<'PY'
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import after_found
import hand_after

judge = type("Judge", (), {})()
judge.too_large, judge.unchecked, judge.numbers = set(), {}, {}
for at in range(11):
    path = Path(sys.argv[2]) / f"large-{at}"
    path.write_text(f"{at}")
    judge.too_large.add(path)
look = object.__new__(hand_after._Look)
look.session, look.cut_folders, look.all_over = "s1", [], set()
print("\n".join(look._notes(judge)))
after_found.commit()
print("again", look._notes(judge))
PY
    [ "${status}" -eq 0 ] || { echo "${output}"; false; }
    local at
    for at in 0 1 2 3 4 5 6 7 8 9 10; do
        grep -qx "  .*/large-${at}" <<< "${output}" || { echo "not named: ${at}: ${output}"; false; }
    done
    [[ "${output}" == *"again []"* ]]
}

@test "hand-after: what was found is told though the look at the files left for the operator is killed at every try" {
    printf '%s\n' 'file:~/out/* company' '* outside' > "${GUARD_CONFIG_DIR}/destinations.txt"
    began
    printf 'signed %s\n' "${SENTINEL}" > "${ORG}/team/found.md"
    printf 'own words\n' > "${OUT}/handed.md"
    expects toolu_1 "[[\"${ORG}/team\", true]]" "company"
    local event check
    for check in hand handed; do printf '%s\n' "${CALL_STARTED}" > "${AREA_GUARD_STATE}/s1.${check}"; done
    event="$(jq -n --arg c "${OUT}" '{session_id: "s1", tool_name: "Bash", tool_input: {command: "make"},
        tool_response: {}, tool_use_id: "toolu_1", cwd: $c, hook_event_name: "PostToolUse", duration_ms: 60000}')"
    keep_start s1 toolu_1 "${CALL_STARTED}"
    run python3 -c 'import json, os, signal, sys
sys.path.insert(0, sys.argv[1])
import after_found, after_queue, after_worker, handed
sheet = handed.noted_sheet(json.load(sys.stdin), "s1")[0]
name = after_queue.put(sheet)
def killed(*given):
    os.kill(os.getpid(), signal.SIGKILL)
handed.read_to_judge = killed
while (held := after_queue.claim(name)) is not None:
    after_worker.finish(name, after_queue.read(after_queue.TAKEN / name), wide=False)
    os.close(held)
with after_found.telling("s1") as (refused, notes):
    print(json.dumps({"reason": "\n\n".join(refused + notes)}))' "${GUARD_ROOT}/agent-hooks/claude-code" <<< "${event}"
    [ "${status}" -eq 0 ] || { echo "${output}"; false; }
    [[ "${output}" == *"could not be looked at: the look ended half way 2 times"* ]] || { echo "${output}"; false; }
    told_of "${ORG}/team/found.md" names:1
}

# cut_off_then <later command> — a file is written where the walk of the call is cut off before it reaches it, and
# then a call that runs <later command> returns.
cut_off_then() {
    began
    printf 'signed %s\n' "${SENTINEL}" > "${ORG}/team/late.md"
    expects toolu_1 "[[\"${ORG}/team\", true]]" "company"
    GUARD_AREA_WALK_LIMIT_S=0 after
    [[ "${output}" == *"was cut off"* && "${output}" != *"late.md"* ]] || { echo "${output}"; return 1; }
    began
    after toolu_2 Bash "${OUT}" "$1"
}

@test "hand-after: cut off: a file the walk did not reach is told after a later call that writes" {
    cut_off_then make
    reported
    told_of "${ORG}/team/late.md" names:1
}

@test "hand-after: cut off: ... and after one that only reads" {
    cut_off_then true
    reported
    told_of "${ORG}/team/late.md" names:1
}

@test "hand-after: cut off: a walk goes on from where it was cut until every file is told once, however slow each look" {
    local call file told="" names
    mkdir -p "${ORG}/team/a/b" "${H}/staged"
    printf 'signed %s\n' "${SENTINEL}" > "${H}/staged/moved.md"
    began
    names=(f1.md f2.md f3.md f4.md f5.md a/g1.md a/b/h1.md a/b/h2.md came/moved.md)
    for file in "${names[@]:0:8}"; do printf 'signed %s\n' "${SENTINEL}" > "${ORG}/team/${file}"; done
    mv "${H}/staged" "${ORG}/team/came"     # a folder moved in: the times of its files are those of before
    expects toolu_1 "[[\"${ORG}/team\", true]]" "company"
    GUARD_HAND_WALK_STEP=3 GUARD_AREA_WALK_LIMIT_S=0 after
    [[ "${output}" == *"was cut off; the rest of it is looked at after later calls"* ]] || { echo "${output}"; false; }
    for call in 2 3 4 5 6 7 8; do
        began
        GUARD_HAND_WALK_STEP=3 GUARD_AREA_WALK_LIMIT_S=0 after "toolu_${call}" Bash "${OUT}" true
        told+="${output}"
    done
    for file in "${names[@]}"; do
        [ "$(grep -o "/team/${file}" <<< "${told}" | wc -l)" -eq 1 ] || { echo "${file}: ${told}"; false; }
    done
    [ -z "$(find "${AREA_GUARD_STATE}" -path '*walk-rests/*')" ]
}

@test "hand-after: cut off: after many files at once, the word in the last file a walk reaches is told" {
    local call
    mkdir -p "${ORG}/team/gen/z"
    began
    # four walks of a step each; the files of a folder are read before the folders below it, so the one below
    # is reached last
    python3 -c 'import sys; [open(f"{sys.argv[1]}/{at}.txt", "w").write(f"{at}\n") for at in range(911)]' \
        "${ORG}/team/gen"
    printf 'signed %s\n' "${SENTINEL}" > "${ORG}/team/gen/z/last.md"
    expects toolu_1 "[[\"${ORG}/team/gen\", true]]" "company"
    GUARD_HAND_WALK_STEP=250 GUARD_AREA_WALK_LIMIT_S=0 after
    [[ "${output}" != *"last.md"* ]] || { echo "${output}"; false; }
    for call in 2 3 4 5 6 7; do
        began
        GUARD_HAND_WALK_STEP=250 GUARD_AREA_WALK_LIMIT_S=0 after "toolu_${call}" Bash "${OUT}" true
        [[ "${output}" != *"last.md"* ]] || break
    done
    reported
    told_of "${ORG}/team/gen/z/last.md" names:1
}

@test "hand-after: cut off: walks of one folder are kept as one, and what is past the bound is named" {
    run python3 - "${GUARD_ROOT}/agent-hooks/claude-code" <<'PY'
import sys

sys.path.insert(0, sys.argv[1])
import walk_rests

older = walk_rests.Rest("/r", True, False, [(20.0, 21.0)], [("/r/a", None)], [("/r/d", None)])
newer = walk_rests.Rest("/r", True, True, [(10.0, 11.0)], [("/r/a", None), ("/r/b", None)], [])
[one] = walk_rests.merged([older, newer])
print(one.since, one.named, [path for path, _ in one.files], [path for path, _ in one.folders])
print([one.covers(moment) for moment in (10.5, 15.0, 20.5)])
walk_rests.KEPT_ENTRIES = 3
other = walk_rests.Rest("/s", True, False, [(1.0, 2.0)], [("/s/x", None)], [])
keeping, let_go = walk_rests.within_bounds([one, other])
print([rest.folder for rest in keeping], let_go)
PY
    [ "${status}" -eq 0 ] || { echo "${output}"; false; }
    [ "${lines[0]}" = "10.0 True ['/r/a', '/r/b'] ['/r/d']" ]
    [ "${lines[1]}" = "[True, False, True]" ]
    [ "${lines[2]}" = "['/r'] ['/s']" ]
}

# cut_in_temporary <place the second call was let write> <file> <between|within> — a key is put into <file> of the
# temporary folder between the two calls, or in the second one; the walk of that call is cut off before it, and a later
# call that only reads goes on with it.
cut_in_temporary() {
    key_scan_stand_in
    export TMPDIR="${H}/tmp"
    mkdir -p "$(dirname "$2")"
    began
    expects toolu_1 "[[\"$1\", true]]"
    after toolu_1 Bash "${OUT}" "python3 gen.py"
    passed
    sleep 1.5
    [ "$3" != between ] || { printf 'key=%s\n' "FAKE""KEY-6" > "$2"; sleep 1.5; }
    began
    expects toolu_2 "[[\"$1\", true]]"
    [ "$3" != within ] || printf 'key=%s\n' "FAKE""KEY-6" > "$2"
    GUARD_AREA_WALK_LIMIT_S=0 GUARD_HAND_BROAD_LIMIT_S=0 after toolu_2 Bash "${OUT}" "python3 gen.py"
    [[ "${output}" != *kept.json* ]] || { echo "told before the walk went on: ${output}"; return 1; }
    began
    after toolu_3 Bash "${OUT}" true
}

@test "hand-after: cut off: a walk of a temporary folder let write whole goes on, and says nothing of what no call wrote" {
    cut_in_temporary "${H}/tmp" "${H}/tmp/theirs/kept.json" between
    passed
}

@test "hand-after: cut off: ... but of what was changed there in a call of the session" {
    cut_in_temporary "${H}/tmp" "${H}/tmp/mine/kept.json" within
    reported
    told_of "${H}/tmp/mine/kept.json" secret:1
}

@test "hand-after: cut off: ... and the walk of a narrower place there tells as before" {
    cut_in_temporary "${H}/tmp/job" "${H}/tmp/job/kept.json" between
    reported
    told_of "${H}/tmp/job/kept.json" secret:1
}

@test "hand-after: cut off: what no call wrote after the walk was cut is not told; what the cut call made still is" {
    mkdir -p "${ORG}/team/below"     # not listed yet where the walk is cut: what is put there later is met later
    began
    printf 'signed %s\n' "${SENTINEL}" > "${ORG}/team/late.md"
    expects toolu_1 "[[\"${ORG}/team\", true]]" "company"
    GUARD_AREA_WALK_LIMIT_S=0 after
    sleep 1.5
    printf 'signed %s\n' "${SENTINEL}" > "${ORG}/team/below/theirs.md"
    printf 'more\n' >> "${ORG}/team/late.md"       # changed again by another: the call made it all the same
    sleep 1.5
    began
    after toolu_2 Bash "${OUT}" true
    reported
    told_of "${ORG}/team/late.md" names:1
    [[ "${output}" != *theirs.md* ]] || { echo "${output}"; false; }
}

@test "hand-after: cut off: a file a walk went on to that a check could not look through is looked at once more" {
    mk_key
    local bare
    bare="$(without_gitleaks)"
    began
    printf 'k = "%s"\n' "${FAKE_KEY}" > "${OUT}/late.txt"
    expects toolu_1 "[[\"${OUT}\", true]]"
    GUARD_AREA_WALK_LIMIT_S=0 GUARD_HAND_BROAD_LIMIT_S=0 after
    [[ "${output}" != *late.txt* ]] || { echo "${output}"; false; }
    began
    PATH="${bare}" after toolu_2 Bash "${OUT}" true
    [[ "${output}" == *"could not be checked"*"${OUT}/late.txt"* ]] || { echo "${output}"; false; }
    began
    after toolu_3 Bash "${OUT}" true
    reported
    told_of "${OUT}/late.txt" secret:1
}

@test "hand-after: secret: a key behind the bytes of a picture is found, though a binary is read by its runs alone" {
    local key="gh""p_R4nd0mQx7Lm2Vb9Tz5Kp8Wd3Hs6Fj1Yc0Ae4"
    began
    python3 -c 'import random, sys
open(sys.argv[1], "wb").write(b"\x89PNG\r\n\x1a\n\0\0" + random.Random(3).randbytes(200_000)
                              + b"\ntoken = \"" + sys.argv[2].encode() + b"\"\n")' "${PUBLIC}/shot.png" "${key}"
    after toolu_1 Bash "${PUBLIC}"
    reported
    told_of "${PUBLIC}/shot.png" secret
    [[ "${output}" != *"${key:4}"* ]]
}

@test "hand-after: secret: a key in a file of a compressed zip is told by the zip and the file, and no unread zip as clean" {
    mk_key
    mkdir -p "${BATS_TEST_TMPDIR}/made"
    (cd "${BATS_TEST_TMPDIR}/made" && mk_zips "${FAKE_KEY}" && mk_unread_zips)
    began
    (cd "${BATS_TEST_TMPDIR}/made" && cp held.zip clean.docx locked.zip "${PUBLIC}/")
    after toolu_1 Bash "${PUBLIC}"
    reported
    told_of "${PUBLIC}/held.zip" secret
    said="$(jq -r '.reason' <<< "${output}")"
    [[ "$(grep -F "${PUBLIC}/held.zip" <<< "${said}")" == *"a key in conf/.env.sample"* ]] || { echo "${said}"; return 1; }
    [[ "$(grep -F "${PUBLIC}/locked.zip" <<< "${said}")" == *"could not be read"* ]] || { echo "${said}"; return 1; }
    [[ "${said}" != *"clean.docx"* ]] && [[ "${said}" != *"${FAKE_KEY:4}"* ]] || { echo "${said}"; return 1; }
}

# shell <line> — the hook's answer before the line runs from the folder in no area.
shell() {
    run hook_entry "${HOOK}" <<< "$(jq -n --arg x "$1" --arg c "${OUT}" \
        '{session_id: "s1", tool_name: "Bash", tool_use_id: "toolu_1", tool_input: {command: $x}, cwd: $c,
          hook_event_name: "PreToolUse"}')"
}

@test "hand-after: a loop or a read over a default is refused, as over the path typed" {
    printf 'keep\n' > "${ACME}/f.txt"
    read_in "${BOLT}/n.md"
    local line
    for line in "for d in \${E:-${ACME}}; do rm -f \"\$d/f.txt\"; done" \
                "read d <<< \"\${E:-${ACME}}\"; rm -f \"\$d/f.txt\""; do
        shell "${line}"
        denied "area-guard" || { echo "not refused: ${line}: ${output}"; return 1; }
    done
}

@test "hand-after: what is taken away through a default is told, as through the path typed" {
    printf 'keep\n' > "${ACME}/f.txt"
    read_in "${BOLT}/n.md"
    local line="perl -e 'unlink shift' \"\${E:-${ACME}/f.txt}\""
    began
    shell "${line}"
    passed
    (cd "${OUT}" && bash -c "${line}")
    after toolu_1 Bash "${OUT}" "${line}"
    [[ "${output}" == *'"block"'* && "${output}" == *"${ACME}/f.txt"* ]]
}

# old_keys <folder> — 2,000 files below the folder, 40 folders of them, each holding what the key scan's stand-in takes
# for a key, as a cache of published packages holds example keys.
old_keys() {
    python3 - "$1" <<'PY'
import os
import sys

for folder in range(40):
    os.makedirs(f"{sys.argv[1]}/p{folder}")
    for number in range(50):
        with open(f"{sys.argv[1]}/p{folder}/f{number}.py", "w") as out:
            out.write("key=" + "FAKE" + "KEY-old\n")
PY
}
# key_in <file> ... — write such a line into each file.
key_in() { local file; for file in "$@"; do printf 'key=%s\n' "FAKE""KEY-new" > "${file}"; done; }

@test "hand-after: a walk of the home folder passes over 2,000 files whose attributes alone moved, and tells the rest" {
    key_scan_stand_in
    local away="${BATS_TEST_TMPDIR}/away" home_time
    old_keys "${H}/cache"
    mkdir -p "${H}/state" "${H}/written" "${H}/moved-file" "${H}/moved-folder" "${H}/rewritten" "${H}/below" \
        "${H}/named" "${H}/handed" "${away}/folder/deep"
    key_in "${away}/in.py" "${away}/folder/deep/old.py" "${away}/source.py" "${H}/below/a.py" "${H}/named/a.py" \
        "${H}/handed/a.py"
    printf 'nothing here\n' > "${H}/rewritten/a.py"
    printf 'nothing here\n' > "${H}/held.py"
    began
    home_time="$(python3 -c 'import os, sys; print(os.stat(sys.argv[1]).st_mtime_ns)' "${H}")"
    # the change time alone moves: of the cache, and of files in places the look is led to more narrowly
    find "${H}/cache" -type f -exec chmod 640 {} +
    chmod 640 "${H}/below/a.py" "${H}/named/a.py" "${H}/handed/a.py"
    key_in "${H}/written/new.py"
    mv "${away}/in.py" "${H}/moved-file/in.py"
    mv "${away}/folder" "${H}/moved-folder/folder"
    # written over with its time of writing put back, in a folder that a name was put into
    touch -r "${H}/rewritten/a.py" "${away}/kept-time"
    key_in "${H}/rewritten/a.py"
    touch -r "${away}/kept-time" "${H}/rewritten/a.py"
    printf 'x\n' > "${H}/rewritten/beside"
    # written over in place right in home, with the older time of the source: no name moves
    cp -p "${away}/source.py" "${H}/held.py"
    [ "${home_time}" = "$(python3 -c 'import os, sys; print(os.stat(sys.argv[1]).st_mtime_ns)' "${H}")" ]
    expects toolu_1 "[[\"${H}\", true], [\"${H}/below\", true], [\"${H}/handed/a.py\", false]]" ""
    after toolu_1 Bash "${OUT}" "python3 x.py ${H}/named/a.py"
    reported
    told_of "${H}/written/new.py" secret:1
    told_of "${H}/moved-file/in.py" secret:1
    told_of "${H}/moved-folder/folder/deep/old.py" secret:1
    told_of "${H}/rewritten/a.py" secret:1
    told_of "${H}/held.py" secret:1
    told_of "${H}/below/a.py" secret:1
    told_of "${H}/named/a.py" secret:1
    told_of "${H}/handed/a.py" secret:1
    [[ "${output}" != *"${H}/cache/"* ]] || { echo "told of the cache: $(grep -o "/cache/" <<< "${output}" | wc -l)"; false; }
}

@test "hand-after: ... and so does the walk of a folder that holds home which a later look goes on with" {
    key_scan_stand_in
    old_keys "${H}/cache"
    mkdir -p "${H}/state" "${H}/written"
    export GUARD_HAND_WALK_STEP=100000
    began
    find "${H}/cache" -type f -exec chmod 640 {} +
    key_in "${H}/written/new.py"
    expects toolu_1 "[[\"${H%/*}\", true]]" ""
    GUARD_AREA_WALK_LIMIT_S=0 after toolu_1
    [[ "${output}" == *"was cut off"* ]] || { echo "output=${output}"; false; }
    began
    after toolu_2
    reported
    told_of "${H}/written/new.py" secret:1
    [[ "${output}" != *"${H}/cache/"* ]] || { echo "told of the cache: $(grep -o "/cache/" <<< "${output}" | wc -l)"; false; }
}
