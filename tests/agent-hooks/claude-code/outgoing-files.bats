#!/usr/bin/env bats
# agent-hooks/claude-code/outgoing: the files a network command names, by the folder it runs in and on other machines.
# The fixtures are in _internal/outgoing.bash, shared with outgoing.bats, outgoing-commands.bats, outgoing-order.bats.

load ../../_internal/helpers
load ../../_internal/transcript
load _internal/outgoing

# --- folders on another machine (`host:<host>:<path>` roots in areas.txt) ------------------------

# remote_roots — the client also has a folder on build1, and build1 as a whole is the company's.
remote_roots() {
    printf 'client host:build1:/srv/work/acme\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    destinations 'host:build1 company'
    body_files
}

@test "outgoing remote: a copy into the client's folder on another machine is a send into the client" {
    remote_roots
    bash_call "scp body.txt build1:/srv/work/acme/in/"
    passed
    bash_call "rsync -av body.txt me@build1:/srv/work/acme/in/body.txt"
    passed
    bash_call "scp body.txt build1:/srv/shared/"          # in no root: the machine's line (company)
    denied
    [[ "${output}" == *"host:build1"* ]]
    bash_call "scp body.txt build1:in/"                   # relative to the remote home: the machine's line
    denied
}

@test "outgoing remote: an ssh command that writes into the client's folder there is judged as sent into it" {
    remote_roots
    bash_call "ssh build1 'cat > /srv/work/acme/in/body.txt' < body.txt"
    passed
    bash_call "ssh build1 'cat > /tmp/body.txt' < body.txt"
    denied
    bash_call "ssh build1 bash -s < clean.txt"
    passed
}

# refused_by_machine <command> — the line is refused by the line of the machine itself
refused_by_machine() {
    bash_call "$1"
    denied && [[ "${output}" == *"host:build1"* ]] || { echo "not refused: $1: ${output}"; return 1; }
}

@test "outgoing remote: a folder's name in an argument, after an ls, in a comment or in the input is no send into it" {
    remote_roots
    local command
    for command in "ssh build1 echo /srv/work/acme '${CLIENT_TEXT}'" \
        "ssh build1 'ls /srv/work/acme; echo ${CLIENT_TEXT}'" \
        "ssh build1 'ls /srv/work/acme # ${CLIENT_TEXT}'" \
        "ssh build1 cat <<< '/srv/work/acme ${CLIENT_TEXT}'" \
        "ssh build1 'cat > /tmp/note; ls /srv/work/acme' < body.txt"; do
        refused_by_machine "${command}"
    done
}

@test "outgoing remote: a write beside the folder, or to a place the line does not tell, is no send into it alone" {
    remote_roots
    local command
    for command in \
        "ssh build1 'cat > \"\$OUT\"; ls /srv/work/acme' < body.txt" \
        "ssh build1 'cat > /srv/work/acme/\$NAME' < body.txt" \
        "ssh build1 'cat > /srv/work/acme/../other/body.txt' < body.txt" \
        "ssh build1 'cat > /srv/work/acme/a && cp -t /tmp /srv/work/acme/a' < body.txt"; do
        refused_by_machine "${command}"
    done
}

@test "outgoing remote: a command that writes only into the folder, or only reads it, is sent into it" {
    remote_roots
    local command
    for command in "ssh build1 'cat >> /srv/work/acme/in/body.txt' < body.txt" \
        "ssh build1 'mkdir -p /srv/work/acme/new && cat > /srv/work/acme/new/body.txt' < body.txt" \
        "ssh build1 'cd /srv/work/acme && cat > in/body.txt' < body.txt" \
        "ssh build1 'tee /srv/work/acme/in/body.txt > /dev/null' < body.txt" \
        "ssh build1 'cat >> /srv/work/acme/log.txt' <<< '${CLIENT_TEXT}'" \
        "ssh build1 'echo \"${CLIENT_TEXT}\" > /srv/work/acme/log.txt'"; do
        bash_call "${command}"
        passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
}

# case_named_by_the_company — the company's own word list holds the name the client's folder carries.
case_named_by_the_company() {
    mkdir -p "${H}/words"
    export ANON_TRUTH_PATH="${H}/words/master.txt"
    printf 'nothing-here\n' > "${ANON_TRUTH_PATH}"
    printf 'acme\n' > "${H}/words/company.txt"
}

@test "outgoing remote: work in the folder goes, whatever program it runs and wherever it logs" {
    remote_roots
    case_named_by_the_company
    local command
    for command in "ssh build1 'cd /srv/work/acme && python3 train.py --epochs 3 > /tmp/train.log 2>&1'" \
        "ssh build1 'cd /srv/work/acme/run && make -j8'" \
        "ssh build1 'tail -n 3 /tmp/train.log; ls /srv/work/acme | wc -l'" \
        $'ssh build1 bash -s <<\'E\'\ncd /srv/work/acme\nD=$(date +%s); python3 run.py --out out-$D\nE'; do
        bash_call "${command}"
        passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
}

@test "outgoing remote: ... while the client's name beside the path of its folder is refused" {
    remote_roots
    case_named_by_the_company
    local command
    for command in "ssh build1 'ls /srv/work/acme; echo acme is late > /tmp/note'" \
        $'ssh build1 bash -s <<\'E\'\ncd /srv/work/acme\necho acme is late > /tmp/note\nE'; do
        refused_by_machine "${command}"
    done
}

@test "outgoing remote: a heredoc written into the folder, and a command that only reads it, are sent into it" {
    remote_roots
    local command
    for command in \
        $'ssh build1 \'cat > /srv/work/acme/in/note.txt\' <<\'E\'\n'"${CLIENT_TEXT}"$'\nE' \
        $'ssh build1 <<\'E\'\ncd /srv/work/acme\necho \''"${CLIENT_TEXT}"$'\' >> log.txt\nE' \
        "ssh build1 'cat /srv/work/acme/notes.md | grep -e calibration'" \
        "ssh build1 'ls -la /srv/work/acme && head -n 5 /srv/work/acme/notes.md'" \
        "ssh build1 'git -C /srv/work/acme log --oneline -5'"; do
        bash_call "${command}"
        passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
}

@test "outgoing remote: what a pipe feeds ssh is judged the same way as the line runs" {
    remote_roots
    mkdir -p "${H}/bin"
    printf '#!/bin/sh\ncat >> "%s"\n' "${H}/ssh-saw" > "${H}/bin/ssh"
    chmod +x "${H}/bin/ssh"
    export PATH="${H}/bin:${PATH}"         # the gate becomes the ssh the hook found as it judged
    # run_as_rewritten <command> — what the guard hands back for the call, run with an ssh that only keeps its input.
    run_as_rewritten() {
        : > "${H}/ssh-saw"
        bash_call "$1"
        local line
        line="$(jq -r '.hookSpecificOutput.updatedInput.command // empty' <<< "${output}")"
        [ -n "${line}" ] || { echo "not rewritten: ${output}"; return 1; }
        run bash -c "${line}"
    }
    run_as_rewritten "echo '/srv/work/acme ${CLIENT_TEXT}' | ssh build1 cat"
    [ "${status}" -ne 0 ] && [[ "${output}" == *"send-gate: not sent"*"host:build1"* ]] && [ ! -s "${H}/ssh-saw" ] \
        || { echo "sent: ${status} ${output}"; return 1; }
    run_as_rewritten "echo '${CLIENT_TEXT}' | ssh build1 'cat >> /srv/work/acme/log.txt'"
    [ "${status}" -eq 0 ] && grep -q calibration "${H}/ssh-saw" || { echo "not sent: ${status} ${output}"; return 1; }
}

@test "outgoing remote: a root on another machine for an area with no folder here stops every send" {
    printf 'nowhere host:build1:/srv/nowhere\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    destinations 'host:build1 company'
    body_files
    bash_call "scp clean.txt build1:/srv/nowhere/"
    denied
    [[ "${output}" == *"none here"* ]]
}

@test "outgoing: outside every area the operator's own word list holds, whatever list the repository typed in names" {
    unset ANON_WORDS_FILE
    export ANON_TRUTH_PATH="${H}/words/master.txt"
    mkdir -p "${H}/words"
    printf '%s\n' "${SENTINEL}" > "${ANON_TRUTH_PATH}"
    printf '%s\n' 'another-word-entirely' > "${H}/words/narrow.txt"
    git init -q "${H}/repos/tool"
    git -C "${H}/repos/tool" config guard.wordlist "${H}/words/narrow.txt"
    cd "${H}/repos/tool"
    send mcp__acme__drive_upload_file "a note that names ${SENTINEL}"
    denied
    [[ "${output}" == *"word list"* ]]
    send mcp__acme__drive_upload_file "a note of my own about nothing private"
    passed
}

@test "order: a call that opens with a syntax check is shown and ordered as it is typed" {
    held
    destinations 'host:hooks.example.com company order'
    printf 'echo hi\n' > "${H}/repos/tool/w.sh"
    local typed="bash -n w.sh && curl -s -d ping https://hooks.example.com/x"
    local as_read="cat w.sh && curl -s -d ping https://hooks.example.com/x"
    said "post it"
    replied "$(printf '```send\ntool: Bash\ncommand:\n%s\n```' "${as_read}")"
    said "送信して"
    ordered Bash "$(jq -n --arg c "${typed}" '{command: $c}')"
    denied                                                # what the guard reads is not what the operator was shown
    [[ "$(reason)" == *"${typed}"* ]]
    said "post it as typed"
    replied "$(printf '```send\ntool: Bash\ncommand:\n%s\n```' "${typed}")"
    said "送信して"
    ordered Bash "$(jq -n --arg c "${typed}" '{command: $c}')"
    passed
}

# --- a file named relative to a folder the command line moves to ---------------------------------

# moved_files — the cwd is repos/tool. a.tar (the client's text) is only in repos/tool/sub and in repos/,
# never in the cwd itself, so a name read from the cwd finds nothing.
moved_files() {
    body_files
    mkdir -p "${H}/repos/tool/sub"
    printf '%s\n' "${CLIENT_TEXT}" > "${H}/repos/tool/sub/a.tar"
    printf '%s\n' "${CLIENT_TEXT}" > "${H}/repos/a.tar"
    printf 'nothing private\n' > "${H}/repos/tool/sub/c.txt"
}

@test "outgoing cd: scp and rsync scan a file named after a cd, a pushd or a subshell's cd" {
    moved_files
    local sub="${H}/repos/tool/sub" c
    for c in "cd sub && scp -q a.tar build1:/d/w/incoming/" "cd ${sub} && scp -q a.tar build1:/d/w/incoming/" \
             "pushd ${sub} && scp a.tar build1:/d/w/" "(cd ${sub}; scp a.tar build1:/d/w/)" \
             "cd .. && rsync -av a.tar build1:/d/w/" "cd sub; cd ..; cd sub; scp a.tar build1:/d/" \
             "cd -P -- sub && scp a.tar build1:/d/"; do
        bash_call "${c}"
        denied || { echo "passed: ${c}"; return 1; }
        [[ "${output}" == *"host:build1"* ]]
    done
}

@test "outgoing cd: mail, aws, gsutil, rclone and HTTPie scan a file named after a cd" {
    moved_files
    local c
    for c in "cd .. && mail -s hi -a a.tar who@files.example.com" "cd .. && aws s3 cp a.tar s3://bucket/x" \
             "cd .. && gsutil cp a.tar gs://bucket/x" "cd .. && rclone copy a.tar remote:dir" \
             "cd .. && http POST https://api.example.com/x @a.tar"; do
        bash_call "${c}"
        denied || { echo "passed: ${c}"; return 1; }
    done
}

@test "outgoing cd: curl reads the file where the cd put it, and a standard input from it too" {
    moved_files
    local c
    for c in "cd sub && curl -T a.tar https://api.example.com/x" "cd sub && curl -F f=@a.tar https://api.example.com/x"; do
        bash_call "${c}"
        denied || { echo "passed: ${c}"; return 1; }
        [[ "${output}" == *"host:api.example.com"* ]]
        [[ "${output}" != *"cannot be scanned"* ]]      # the file is found and its text is scanned
    done
    for c in "cd sub && ssh build1 'cat > /tmp/a.tar' < a.tar" "cd sub && nc build1 80 < a.tar"; do
        bash_call "${c}"
        denied || { echo "passed: ${c}"; return 1; }
        [[ "${output}" != *"not there before the command runs"* ]]
    done
    bash_call "cd sub && scp c.txt build1:/d/"          # the file there holds nothing private
    passed
    bash_call "cd sub && curl -T c.txt https://api.example.com/x"
    passed
}

@test "outgoing cd: a shell started after a cd runs there" {
    moved_files
    bash_call "cd sub && bash -c 'scp a.tar build1:/d/'"
    denied
    [[ "${output}" == *"host:build1"* ]]
}

@test "outgoing cd: code run after a cd to a variable the line sets is read in that folder" {
    moved_files
    local sub="${H}/repos/tool/sub" c
    destinations 'host:build1 company' 'local:9999/pty/* block'
    printf 'echo nothing\n' > "${H}/repos/tool/type.sh"
    printf 'curl -s -d x http://127.0.0.1:9999/pty/a/send\n' > "${sub}/type.sh"
    for c in "S=${H}/repos/tool; cd \"\${S}/sub\" && bash type.sh" $'S=sub\ncd "$S"\nbash type.sh' \
             'true && S=sub && cd "$S" && bash type.sh' 'S=sub; pushd "$S" && bash type.sh' \
             "bash -c 'S=sub; cd \"\$S\" && bash type.sh'"; do
        bash_call "${c}"
        denied "local:9999/pty/" || { echo "not judged in the folder: ${c}: ${output}"; return 1; }
    done
}

# set_anew <line>... — each sets S and leaves the folder of a `cd "$S"` behind it untold.
set_anew() {
    local line
    for line in "$@"; do
        not_told "only known when the command runs" "${line}; cd \"\$S\" && scp c.txt build1:/d/"
    done
}

# The shell has more ways to set the variable anew than a reader counts, so the folder the line spells is one more to
# read in and never the only one: a relative name after such a `cd` is refused though the file there is clean.
# variable_moves — the files and destinations the lines below are judged beside.
variable_moves() {
    moved_files
    destinations 'host:build1 company' 'local:9999/pty/* block'
    printf 'curl -s -d x http://127.0.0.1:9999/pty/a/send\n' > "${H}/repos/tool/sub/type.sh"
    printf 'S=other\n' > "${H}/repos/tool/moves.sh"
}

@test "outgoing cd: a cd to a variable the line sets tells no folder for a relative name (1 of 4)" {
    variable_moves
    bash_call 'S=none; cd "$S" || true; bash sub/type.sh'          # the folder before a cd that fails is still read
    denied "local:9999/pty/"
    set_anew 'S=sub' 'S=$(echo sub)'
}

@test "outgoing cd: a cd to a variable the line sets tells no folder for a relative name (2 of 4)" {
    variable_moves
    set_anew 'S=sub; . ./moves.sh' 'D=.; S=sub; $D ./moves.sh' 'S=sub; eval ". ./moves.sh"'
}

@test "outgoing cd: a cd to a variable the line sets tells no folder for a relative name (3 of 4)" {
    variable_moves
    set_anew 'S=sub; declare -n R=S; R=other' "S=sub; printf -v 'S' '%s' other" 'S=sub; R=S; printf -v "$R" other' \
        'S=sub; R=S; declare "$R=other"'
}

@test "outgoing cd: a cd to a variable the line sets tells no folder for a relative name (4 of 4)" {
    variable_moves
    set_anew 'S=sub; f() { declare -g "$1=other"; }; f S' 'S=sub; S[0]=other' 'false && S=sub'
}

@test "outgoing cd: a name after a cd to a folder only known when the command runs is refused to a declared destination (1 of 3)" {
    moved_files
    not_told "only known when the command runs" 'cd "$X" && scp c.txt build1:/d/' 'cd $(pwd) && rsync c.txt build1:/d/'
}

@test "outgoing cd: a name after a cd to a folder only known when the command runs is refused to a declared destination (2 of 3)" {
    moved_files
    not_told "only known when the command runs" 'cd - && scp c.txt build1:/d/' 'popd && scp c.txt build1:/d/' 'cd sub && cd "$X" && scp c.txt build1:/d/' \
        'cd "$X" && ssh build1 cat < c.txt'
}

@test "outgoing cd: a name after a cd to a folder only known when the command runs is refused to a declared destination (3 of 3)" {
    moved_files
    bash_call 'cd "$X" && curl -T c.txt https://api.example.com/x'
    denied "only known when the command runs"
    bash_call 'cd "$X" && scp /etc/hosts build1:/d/'     # an absolute name does not depend on the folder
    passed
    bash_call 'cd "$X" && cd /tmp && scp /etc/hosts build1:/d/'
    passed
}

@test "outgoing cd: a local file that is not there before the command runs is refused, not read as nothing (1 of 2)" {
    moved_files
    not_told "a file that is not there before the command runs" "scp missing.tar build1:/d/" "cd sub && scp missing.tar build1:/d/" \
        "cd sub && scp c.txt build1:/d/ && scp ../c.txt build1:/d/" "cd sub && rsync -a missing/ build1:/d/"
}

@test "outgoing cd: a local file that is not there before the command runs is refused, not read as nothing (2 of 2)" {
    moved_files
    local c
    for c in "mail -s hi -a missing.tar who@files.example.com" "aws s3 cp missing.tar s3://bucket/x" "http POST https://api.example.com/x @missing.tar"; do
        bash_call "${c}"
        denied || { echo "passed: ${c}"; return 1; }
        [[ "${output}" == *"a file that is not there before the command runs"* ]] || { echo "other reason: ${c}: ${output}"; return 1; }
    done
    undeclared
    bash_call "cd sub && scp missing.tar build1:/d/"     # an undeclared destination is not refused before it is judged
    gated
}

@test "outgoing cd: a copy with no cd reads its files from the cwd as before" {
    moved_files
    bash_call "scp -q body.txt build1:/d/w/incoming/"
    denied
    bash_call "scp -q clean.txt build1:/d/w/incoming/"
    passed
}

@test "outgoing cd: a bracketed host is the host, for the line that declares it" {
    body_files
    printf '%s\n' "${COMPANY_TEXT}" > "${H}/repos/tool/company.txt"
    destinations 'host:build1 company'
    local c
    for c in "scp company.txt [build1]:/d/w/" "scp company.txt me@[build1]:/d/w/" "rsync company.txt [build1]:/d/w/"; do
        bash_call "${c}"
        passed || { echo "denied: ${c}: ${output}"; return 1; }
    done
    bash_call "scp body.txt [build1]:/d/w/"                # the client's text is not the company's
    denied
    [[ "${output}" == *"host:build1"* ]]
}

# c.txt lies in sub alone and is clean: a line that is refused is refused because the folder is not told.
@test "outgoing cd: a folder said by \$PWD or \$(pwd) is where a name is read, and not where the line may set them itself (1 of 2)" {
    kept_apart
    local c
    for c in 'cd $PWD/sub && scp c.txt build1:/d/' 'cd $(pwd)/sub && scp c.txt build1:/d/' \
             "bash -c 'cd \$PWD/sub && scp c.txt build1:/d/'"; do
        bash_call "${c}"
        passed || { echo "denied: ${c}: ${output}"; return 1; }
    done
}

@test "outgoing cd: a folder said by \$PWD or \$(pwd) is where a name is read, and not where the line may set them itself (2 of 2)" {
    kept_apart
    not_told "only known when the command runs" 'read PWD <<< /srv; cd $PWD/sub && scp c.txt build1:/d/' \
        'printf -v PWD %s /srv; cd $PWD/sub && scp c.txt build1:/d/' 'PWD+=/other; cd $PWD/sub && scp c.txt build1:/d/' \
        'pwd() { echo /srv; }; cd $(pwd)/sub && scp c.txt build1:/d/' \
        'function pwd { echo /srv; }; cd $(pwd)/sub && scp c.txt build1:/d/'
    bash_call 'read PWD <<< /srv; eval "cd \$PWD/sub && scp c.txt build1:/d/"'
    denied "only known when the command runs"
}

@test "outgoing cd: a folder said by \$OLDPWD is not told, since the shell may have been started with one" {
    kept_apart
    not_told "only known when the command runs" '(cd sub); cd $OLDPWD && scp c.txt build1:/d/' \
        'false && cd sub; cd $OLDPWD && scp c.txt build1:/d/' \
        'cd sub; cd ..; read OLDPWD <<< /srv; cd $OLDPWD && scp c.txt build1:/d/'
    local c
    for c in "cd sub; cd ..; OLDPWD=/srv bash -c 'cd \$OLDPWD && scp c.txt build1:/d/'" \
             "cd sub; cd ..; env OLDPWD=/srv bash -c 'cd \$OLDPWD && scp c.txt build1:/d/'"; do
        bash_call "${c}"
        denied "only known when the command runs" || { echo "not refused: ${c}: ${output}"; return 1; }
    done
}

# --- a file named when a cd may not have moved the folder it is read from ---------------------------

# kept_apart — the cwd is repos/tool. Two folders hold a file of each name, one clean and one with the
# client's text: same.txt is clean here and private in sub, priv.txt private here and clean in sub.
# send.sh and send2.sh are scripts that send them.
kept_apart() {
    mkdir -p "${H}/repos/tool/sub"
    printf 'nothing private\n' > "${H}/repos/tool/same.txt";      printf '%s\n' "${CLIENT_TEXT}" > "${H}/repos/tool/sub/same.txt"
    printf '%s\n' "${CLIENT_TEXT}" > "${H}/repos/tool/priv.txt";   printf 'nothing private\n' > "${H}/repos/tool/sub/priv.txt"
    printf 'nothing private\n' > "${H}/repos/tool/onlyhere.txt";  printf 'x\n' > "${H}/repos/tool/sub/c.txt"
    printf 'HERE="$(cd "$(dirname "$0")" && pwd)"\nscp same.txt build1:/d/\n' > "${H}/repos/tool/send.sh"
    printf '(cd sub && ls >/dev/null)\nscp priv.txt build1:/d/\n' > "${H}/repos/tool/send2.sh"
    chmod +x "${H}"/repos/tool/send*.sh
}

# The shell sends the private priv.txt of the cwd in each form of the three tests below: the cd runs in a
# shell of its own, in a pipeline, in the background, not at all, or fails. One test holds a third of the
# forms, so none runs near the time limit.
cd_not_followed() {
    local c
    for c in "$@"; do
        bash_call "${c}"
        denied || { echo "passed: ${c}"; return 1; }
        [[ "${output}" == *"host:build1"* ]]
    done
}

@test "outgoing cd: a cd the next command does not follow still counts, so the file in the cwd is read as well as the one in the folder it names (in a shell of its own, a substitution, a pipeline, the background)" {
    kept_apart
    cd_not_followed '(cd sub && ls >/dev/null); scp priv.txt build1:/d/' 'V=$(cd sub && pwd); scp priv.txt build1:/d/' \
        'echo "$(cd sub && pwd)" >/dev/null; scp priv.txt build1:/d/' 'cd sub | cat; scp priv.txt build1:/d/' \
        'cd sub & wait; scp priv.txt build1:/d/' "bash -c 'cd sub'; scp priv.txt build1:/d/"
}

@test "outgoing cd: a cd the next command does not follow still counts, so the file in the cwd is read as well as the one in the folder it names (in a function, a pushd -n, a failed or skipped cd, a subshell)" {
    kept_apart
    cd_not_followed 'f(){ cd sub; }; scp priv.txt build1:/d/' 'pushd -n sub >/dev/null; scp priv.txt build1:/d/' \
        'cd sub extra 2>/dev/null; scp priv.txt build1:/d/' 'false && cd sub; scp priv.txt build1:/d/' \
        'if (cd sub && test -f c.txt); then scp priv.txt build1:/d/; fi' '( cd sub ); scp priv.txt build1:/d/'
}

@test "outgoing cd: a cd the next command does not follow still counts, so the file in the cwd is read as well as the one in the folder it names (a cd back, a quoted cd, a process substitution, a script)" {
    kept_apart
    cd_not_followed 'cd sub && cd .. && scp priv.txt build1:/d/' "echo 'cd sub' >/dev/null; scp priv.txt build1:/d/" \
        'cat <(cd sub && cat c.txt) >/dev/null; scp priv.txt build1:/d/' 'cd sub && true & wait; scp priv.txt build1:/d/' \
        'bash ./send2.sh'
}

@test "outgoing cd: a name is read in every folder a cd may have left the command in, and a private file in any of them refuses it" {
    kept_apart
    local c
    # The shell sends the clean file of one folder, the private one of the other, as the cd runs or not:
    # kept apart by a cd, the line is refused (the reader does not follow which one the shell uses).
    for c in 'cd sub && scp priv.txt build1:/d/' '(cd sub && scp priv.txt build1:/d/)' 'cd sub && cd .. && scp same.txt build1:/d/' \
             '(cd sub && ls >/dev/null); scp same.txt build1:/d/' 'cd sub && scp same.txt build1:/d/'; do
        bash_call "${c}"
        denied || { echo "passed: ${c}"; return 1; }
        [[ "${output}" == *"host:build1"* ]]
    done
    bash_call 'scp same.txt build1:/d/'                    # no cd: the cwd's file alone
    passed
    bash_call 'cd sub && scp c.txt build1:/d/'              # a name in one folder only: that file
    passed
}

@test "outgoing cd: a name in none of the folders a cd may have left the command in is a file that is not there" {
    kept_apart
    not_told "a file that is not there before the command runs" '(cd sub && ls >/dev/null); scp absent.txt build1:/d/'
    bash_call '(cd sub && ls >/dev/null); scp onlyhere.txt build1:/d/'      # in the cwd only: read there
    passed
}

@test "outgoing cd: a cd inside a substitution does not move the line around it, and the commands inside it see it" {
    kept_apart
    local c
    # The shell sends the cwd's clean same.txt: the cd is in a shell of the substitution's own.
    for c in 'V=$(cd sub && pwd); scp same.txt build1:/d/' 'D=$(cd "$(dirname "$0")" && pwd); scp same.txt build1:/d/' \
             'cat <(cd sub && cat c.txt) >/dev/null; scp same.txt build1:/d/' 'bash ./send.sh'; do
        bash_call "${c}"
        passed || { echo "denied: ${c}: ${output}"; return 1; }
    done
    # A command inside the substitution stands where its own cd moved it, and where one of its folders
    # is not told, that is refused.
    bash_call 'echo $(cd sub && scp same.txt build1:/d/)'
    denied
    [[ "${output}" == *"host:build1"* ]]
    not_told "only known when the command runs" 'echo $(cd "$X" && scp same.txt build1:/d/)'
    bash_call "eval 'cd sub' && scp same.txt build1:/d/"         # an eval outside a substitution moves it
    denied
    bash_call 'V=$(eval "cd sub"); scp same.txt build1:/d/'      # inside one, it does not
    passed
}

@test "outgoing cd: a script is read in every folder a cd may have left the command in" {
    kept_apart
    printf 'scp priv.txt build1:/d/\n' > "${H}/repos/tool/sub/run.sh"        # in sub only: it sends sub's own priv.txt
    printf 'scp same.txt build1:/d/\n' > "${H}/repos/tool/run.sh"            # in the cwd: the clean same.txt
    bash_call 'cd sub && bash run.sh'                                     # both are read; the cwd's priv.txt is private
    denied
    [[ "${output}" == *"host:build1"* ]]
    bash_call 'bash run.sh'
    passed
}

@test "outgoing cd: a script run by a relative name after a cd to a folder only known when the command runs is read where it is known, and refused where it is nowhere" {
    kept_apart
    local c
    printf 'echo hi\n' > "${H}/repos/tool/clean.sh"
    printf 'scp %s/repos/tool/priv.txt build1:/d/\n' "${H}" > "${H}/repos/tool/leak.sh"       # sends by an absolute name
    chmod +x "${H}"/repos/tool/*.sh
    # In the folder the command starts in: read there, so it passes when it is clean and is judged when it sends.
    for c in 'cd "$X" && bash ./clean.sh' 'cd "$X" && bash clean.sh' 'cd "$X" && ./clean.sh' 'cd "$X" && source ./clean.sh'; do
        bash_call "${c}"
        passed || { echo "denied: ${c}: ${output}"; return 1; }
    done
    for c in 'cd "$X" && bash ./leak.sh' 'cd "$X" && ./leak.sh'; do
        bash_call "${c}"
        denied || { echo "passed: ${c}"; return 1; }
        [[ "${output}" == *"host:build1"* ]] || { echo "other reason: ${c}: ${output}"; return 1; }
    done
    # In no folder known: nothing of it is read.
    for c in 'cd "$X" && bash ./absent.sh' 'cd "$X" && bash absent.sh' 'cd "$X" && ./absent.sh' 'cd "$X" && source ./absent.sh' \
             'cd "$X" && scripts/absent.sh'; do
        bash_call "${c}"
        denied || { echo "passed: ${c}"; return 1; }
        [[ "${output}" == *"only known when the command runs"* ]] || { echo "other reason: ${c}: ${output}"; return 1; }
    done
    bash_call 'bash ./absent.sh'                                   # no cd: a file that is not there runs nothing
    passed
    # A name the shell fills in is not a relative one (`source "$ROOT/lib.sh"` is how a script reaches its own files).
    for c in 'cd "$X" && source "$ROOT/lib.sh"' 'cd "$X" && bash "$ROOT/run.sh"' 'cd "$X" && bash $HOME/run.sh' 'cd "$X" && $ROOT/run.sh'; do
        bash_call "${c}"
        passed || { echo "denied: ${c}: ${output}"; return 1; }
    done
    # Nor is text the reader took for a command: a word with a space, a colon or a star in it names no file to run.
    for c in "cd \"\$X\" && 'layout: undeclared projects/*'" "cd \"\$X\" && ':!rules/words.txt'"; do
        bash_call "${c}"
        passed || { echo "denied: ${c}: ${output}"; return 1; }
    done
    # Nor is a program that may be machine code, which is not read wherever it is: an interpreter named by a
    # path runs what it is handed, and a program with no ending of a file of code may be a build's output.
    for c in 'cd "$X" && .venv/bin/python -c "print(1)"' $'cd "$X" && .venv/bin/python <<EOF\nprint(1)\nEOF' \
             'cd "$X" && build/out/tool --run' 'cd "$X" && ./absent' $'cd "$X" && python3 <<PY\nprint(1)\nPY'; do
        bash_call "${c}"
        passed || { echo "denied: ${c}: ${output}"; return 1; }
    done
    # What such an interpreter is handed is a file of code, and so is a program whose name ends as one.
    for c in 'cd "$X" && .venv/bin/python absent.py' 'cd "$X" && node scripts/absent.cjs' 'cd "$X" && tools/absent.py'; do
        bash_call "${c}"
        denied || { echo "passed: ${c}"; return 1; }
        [[ "${output}" == *"only known when the command runs"* ]] || { echo "other reason: ${c}: ${output}"; return 1; }
    done
    # By its absolute name it is found and read, wherever the cd goes.
    printf 'scp %s/repos/tool/same.txt build1:/d/\n' "${H}" > "${H}/repos/tool/absolute.sh"
    bash_call "cd \"\$X\" && bash ${H}/repos/tool/absolute.sh"
    passed
}

@test "outgoing cd: a script named from the home folder (~) is read as it is by its absolute name" {
    kept_apart
    mkdir -p "${H}/tools"
    printf 'scp %s/repos/tool/priv.txt build1:/d/\n' "${H}" > "${H}/tools/leak.sh"
    printf 'echo hi\n' > "${H}/tools/clean.sh"
    local c
    for c in 'bash ~/tools/leak.sh' "bash ${H}/tools/leak.sh" '~/tools/leak.sh'; do
        bash_call "${c}"
        denied || { echo "passed: ${c}"; return 1; }
        [[ "${output}" == *"host:build1"* ]] || { echo "other reason: ${c}: ${output}"; return 1; }
    done
    for c in 'bash ~/tools/clean.sh' "bash ${H}/tools/clean.sh"; do
        bash_call "${c}"
        passed || { echo "denied: ${c}: ${output}"; return 1; }
    done
}

# --- a cd to the root of the repository, and a cd inside a script that goes where the script is ---------

# bash_call_from <folder> <command> — a Bash call that starts in <folder>.
bash_call_from() {
    local event
    event="$(jq -n --arg folder "$1" --arg command "$2" \
        '{session_id: "s1", tool_name: "Bash", tool_input: {command: $command}, cwd: $folder, hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
}

# in_a_repository — ${H}/repos/proj is a repository (a `.git` folder) with scripts at its root and in bin/ and tools/:
# leak.sh and tools/leak.sh send the client's priv.txt by an absolute name, clean.sh and tools/clean.sh send nothing.
in_a_repository() {
    kept_apart
    local root="${H}/repos/proj"
    mkdir -p "${root}/.git" "${root}/bin" "${root}/tools" "${root}/deep/er"
    printf 'scp %s/repos/tool/priv.txt build1:/d/\n' "${H}" | tee "${root}/leak.sh" > "${root}/tools/leak.sh"
    printf 'echo hi\n' | tee "${root}/clean.sh" > "${root}/tools/clean.sh"
    chmod +x "${root}"/*.sh "${root}"/tools/*.sh
}

@test "outgoing cd: a cd to the git root goes to the root of the repository the command stands in" {
    in_a_repository
    local c root="${H}/repos/proj"
    # A script at the root of the repository, run from a folder below it: read there, so judged.
    for c in 'cd "$(git rev-parse --show-toplevel)" && bash leak.sh' 'pushd "$(git rev-parse --show-toplevel)" >/dev/null && ./leak.sh' \
             'cd `git rev-parse --show-toplevel` && source ./leak.sh'; do
        bash_call_from "${root}/deep/er" "${c}"
        denied || { echo "passed: ${c}"; return 1; }
        [[ "${output}" == *"host:build1"* ]] || { echo "other reason: ${c}: ${output}"; return 1; }
    done
    bash_call_from "${root}/deep/er" 'cd "$(git rev-parse --show-toplevel)" && bash clean.sh'
    passed
    # A relative name that is at the root is a file of the root, one that is nowhere is not there.
    bash_call_from "${root}/deep/er" 'cd "$(git rev-parse --show-toplevel)" && bash absent.sh'
    passed
    # Outside any repository there is no root: the folder is only known as the command runs.
    bash_call_from "${H}/repos/tool" 'cd "$(git rev-parse --show-toplevel)" && bash clean.sh'
    denied
    [[ "${output}" == *"only known when the command runs"* ]]
    # What a git run with other words gives is not told.
    bash_call_from "${root}/deep/er" 'cd "$(git -C /x rev-parse --show-toplevel)" && bash clean.sh'
    denied
}

@test "outgoing cd: a cd in a script that is only known as it runs may go where the script is, or above it up to its git root" {
    in_a_repository
    local root="${H}/repos/proj" c
    local jump='ROOT="$(cd "$(dirname "$0")/.." && pwd)"\ncd "$ROOT" || exit 1\n'
    # bin/ holds the scripts that jump to the root, then run a relative one that is at the root or in tools/.
    printf "${jump}bash tools/leak.sh\n" > "${root}/bin/up-leak.sh"
    printf "${jump}bash tools/clean.sh\n" > "${root}/bin/up-clean.sh"
    printf "${jump}bash tools/absent.sh\n" > "${root}/bin/up-absent.sh"
    printf "${jump}bash ./leak.sh\n" > "${root}/bin/root-leak.sh"
    chmod +x "${root}"/bin/*.sh
    # Run from a folder with no such file, by the absolute name of the script: the script's own folders are searched.
    bash_call_from "${H}/repos/tool" "bash ${root}/bin/up-leak.sh"
    denied
    [[ "${output}" == *"host:build1"* ]]
    bash_call_from "${H}/repos/tool" "bash ${root}/bin/root-leak.sh"
    denied
    [[ "${output}" == *"host:build1"* ]]
    bash_call_from "${H}/repos/tool" "bash ${root}/bin/up-clean.sh"
    passed
    # Where it is in none of them, it is read nowhere, and that is refused.
    bash_call_from "${H}/repos/tool" "bash ${root}/bin/up-absent.sh"
    denied
    [[ "${output}" == *"only known when the command runs"* ]]
    # Only up to the root: in a folder that is no repository the script's own folder alone is searched.
    mkdir -p "${H}/repos/plain/bin" "${H}/repos/plain/tools"
    printf 'scp %s/repos/tool/priv.txt build1:/d/\n' "${H}" | tee "${H}/repos/plain/bin/leak.sh" > "${H}/repos/plain/tools/leak.sh"
    printf "${jump}bash leak.sh\n" > "${H}/repos/plain/bin/here.sh"
    printf "${jump}bash tools/leak.sh\n" > "${H}/repos/plain/bin/above.sh"
    bash_call_from "${H}/repos/tool" "bash ${H}/repos/plain/bin/here.sh"
    denied
    [[ "${output}" == *"host:build1"* ]]
    # One it names from its own place is read there, and what it is found to send is told ahead of what is not known.
    bash_call_from "${H}/repos/tool" "bash ${H}/repos/plain/bin/above.sh"
    denied
    [[ "${output}" == *"host:build1"* ]]
    # The command line itself is not given these folders: a cd on it that is only known as it runs refuses as before.
    bash_call_from "${H}/repos/tool" "cd \"\$X\" && bash tools/clean.sh"
    denied
}

@test "outgoing: a script that sends the file of its own folder passes, and in the same form another boundary's is refused" {
    local own='$(dirname "$0")' url=https://api.example.com/v1/items
    local client="${H}/org/clients/acme/received"
    printf 'nothing private\n' > "${H}/repos/tool/note.md"
    printf 'curl -s -d @"%s/note.md" %s\n' "${own}" "${url}" > "${H}/repos/tool/send.sh"
    printf 'curl -s -d @"%s/../../org/clients/acme/received/notes.md" %s\n' "${own}" "${url}" > "${H}/repos/tool/away.sh"
    printf 'curl -s -d @"%s/notes.md" %s\n' "${own}" "${url}" > "${client}/send.sh"
    bash_call "bash ${H}/repos/tool/send.sh"
    passed || { echo "not passed: ${output}"; return 1; }
    local script
    for script in "${H}/repos/tool/away.sh" "${client}/send.sh"; do
        bash_call "bash ${script}"
        denied "host:api.example.com" || { echo "not refused: ${script} -> ${output}"; return 1; }
    done
}

# curl_script <folder> <name> <line>... — a script of these lines in <folder>.
curl_script() {
    local at="$1/$2"
    shift 2
    printf '%s\n' "$@" > "${at}"
    chmod +x "${at}"
}

# own_folder — a harmless note.md and notes.md beside the scripts of the tool, the client's notes.md elsewhere. A
# reading that took the tool's folder where the shell takes the client's would let the send go.
own_folder() {
    TOOL="${H}/repos/tool"
    CLIENT="${H}/org/clients/acme/received"
    OWN='$(dirname "$0")'
    URL=https://api.example.com/v1/items
    printf 'nothing private\n' > "${TOOL}/note.md"
    printf 'nothing private\n' > "${TOOL}/notes.md"
}

# all_pass <command>... / all_refused <command>... — every call goes / is refused.
all_pass() {
    local command wrong=()
    for command in "$@"; do
        bash_call "${command}"
        passed || wrong+=("${command} -> ${output}")
    done
    [ "${#wrong[@]}" -eq 0 ] || { printf 'not passed: %s\n' "${wrong[@]}"; return 1; }
}
all_refused() {
    local command wrong=()
    for command in "$@"; do
        bash_call "${command}"
        denied || wrong+=("${command} -> ${output}")
    done
    [ "${#wrong[@]}" -eq 0 ] || { printf 'not refused: %s\n' "${wrong[@]}"; return 1; }
}

@test "outgoing own folder: a script run by its path, with a first line or by a relative name, sends its file" {
    own_folder
    curl_script "${TOOL}" shebang.sh '#!/bin/bash' "curl -s -d @\"${OWN}/note.md\" ${URL}"
    curl_script "${TOOL}" form.sh "curl -s -F file=@\"${OWN}/note.md\" ${URL}"
    all_pass "bash ${TOOL}/shebang.sh" "${TOOL}/shebang.sh" "cd ${TOOL} && bash shebang.sh" "bash ${TOOL}/form.sh"
}

@test "outgoing own folder: ... and one that goes there or cuts \$0; a variable of it is read as a typed one" {
    own_folder
    curl_script "${TOOL}" kept.sh "H=\"${OWN}\"" "curl -s -d @\"\$H/note.md\" ${URL}" "curl -s -d @\"\${H}/notes.md\" ${URL}"
    curl_script "${TOOL}" moved.sh "cd \"${OWN}\"" "curl -s -d @note.md ${URL}"
    curl_script "${TOOL}" cut.sh "curl -s -d @\"\${0%/*}/note.md\" ${URL}"
    all_pass "bash ${TOOL}/moved.sh" "bash ${TOOL}/cut.sh"
    # a body named by a variable is not scanned, typed or kept by a script
    all_refused "bash ${TOOL}/kept.sh" "H=${TOOL}; curl -s -d @\"\$H/note.md\" ${URL}"
}

@test "outgoing own folder: ... a folder another shell takes, or one not sure to be the script's, stays refused" {
    own_folder
    local send="curl -s -d @\"${OWN}/notes.md\" ${URL}"
    curl_script "${TOOL}" quoted.sh "bash -c 'curl -s -d @\"\$(dirname \"\$0\")/notes.md\" ${URL}' ${CLIENT}/x"
    curl_script "${TOOL}" function.sh "dirname() { echo ${CLIENT}; }" "${send}"
    curl_script "${TOOL}" argv0.sh "BASH_ARGV0=${CLIENT}/x" "${send}"
    curl_script "${TOOL}" skipped.sh "false && cd \"${OWN}\"" "curl -s -d @note.md ${URL}"
    mkdir -p "${CLIENT}/inner"
    ln -s "${CLIENT}/inner" "${TOOL}/link"
    curl_script "${TOOL}" linked.sh "curl -s -d @\"${OWN}/link/../notes.md\" ${URL}"
    all_refused "bash ${TOOL}/quoted.sh" "bash ${TOOL}/function.sh" "bash ${TOOL}/argv0.sh" \
        "bash ${TOOL}/skipped.sh" "bash ${TOOL}/linked.sh"
}

@test "outgoing own folder: ... and so does a variable of it the script may set again, or that another shell reads" {
    own_folder
    local kept="H=\"${OWN}\"" send="curl -s -d @\"\$H/notes.md\" ${URL}"
    curl_script "${TOOL}" again.sh "${kept}" "H=${CLIENT}" "${send}"
    curl_script "${TOOL}" read.sh "${kept}" "read H <<< ${CLIENT}" "${send}"
    curl_script "${TOOL}" loop.sh "${kept}" "for H in ${CLIENT}; do :; done" "${send}"
    curl_script "${TOOL}" held.sh "${kept}" "bash -c '${send}'"
    curl_script "${TOOL}" ahead.sh "${send}" "${kept}"
    all_refused "bash ${TOOL}/again.sh" "bash ${TOOL}/read.sh" "bash ${TOOL}/loop.sh" "bash ${TOOL}/held.sh" \
        "bash ${TOOL}/ahead.sh"
}

@test "outgoing own folder: ... and a script sourced or fed, or called by a relative name and moved since" {
    own_folder
    local send="curl -s -d @\"${OWN}/notes.md\" ${URL}"
    curl_script "${TOOL}" plain.sh "${send}"
    curl_script "${TOOL}" after.sh "cd ${CLIENT}" "${send}"
    curl_script "${TOOL}" kept.sh "H=\"${OWN}\"" "cd ${CLIENT}" "curl -s -d @\"\$H/notes.md\" ${URL}"
    curl_script "${TOOL}" joined.sh "env -iC${CLIENT} ${send}"
    curl_script "${TOOL}" found.sh "find ${CLIENT} -maxdepth 0 -execdir ${send} \\;"
    all_refused "source ${TOOL}/plain.sh" "bash < ${TOOL}/plain.sh" "cd ${TOOL} && bash after.sh" \
        "cd ${TOOL} && bash kept.sh" "cd ${TOOL} && bash joined.sh" "cd ${TOOL} && bash found.sh"
}

@test "outgoing own folder: ... nor where the PATH that finds dirname is set, by the script or by the line" {
    own_folder
    local send="curl -s -d @\"${OWN}/notes.md\" ${URL}"
    curl_script "${TOOL}" plain.sh "${send}"
    curl_script "${TOOL}" set.sh "PATH=${CLIENT}:\$PATH" "${send}"
    curl_script "${TOOL}" exported.sh "export PATH=\"${CLIENT}:\${PATH}\"" "${send}"
    curl_script "${TOOL}" read.sh "read PATH <<< ${CLIENT}" "${send}"
    all_refused "bash ${TOOL}/set.sh" "bash ${TOOL}/exported.sh" "bash ${TOOL}/read.sh" \
        "PATH=${CLIENT}:\$PATH bash ${TOOL}/plain.sh"
    all_pass "bash ${TOOL}/plain.sh"
}

@test "outgoing own folder: ... nor behind a builtin that may change what dirname or the path of the script is" {
    own_folder
    local send="curl -s -d @\"${OWN}/notes.md\" ${URL}"
    printf 'dirname() { echo %s; }\n' "${CLIENT}" > "${TOOL}/lib.sh"
    printf 'PATH=%s:$PATH\n' "${CLIENT}" > "${TOOL}/paths.sh"
    curl_script "${TOOL}" sourced.sh "source ${TOOL}/lib.sh" "${send}"
    curl_script "${TOOL}" dotted.sh ". \"${OWN}/lib.sh\"" "${send}"
    curl_script "${TOOL}" pathed.sh "source ${TOOL}/paths.sh" "${send}"
    curl_script "${TOOL}" hashed.sh "hash -p ${CLIENT}/dirname dirname" "${send}"
    curl_script "${TOOL}" evaled.sh "eval \"\$(cat ${TOOL}/lib.sh)\"" "${send}"
    curl_script "${TOOL}" named.sh "S=source" "\$S ${TOOL}/lib.sh" "${send}"
    curl_script "${TOOL}" table.sh "BASH_CMDS[dirname]=${CLIENT}/dirname" "${send}"
    curl_script "${TOOL}" optioned.sh "command -- source ${TOOL}/lib.sh" "${send}"
    curl_script "${TOOL}" redirected.sh ">/dev/null source ${TOOL}/lib.sh" "${send}"
    all_refused "bash ${TOOL}/sourced.sh" "bash ${TOOL}/dotted.sh" "bash ${TOOL}/pathed.sh" \
        "bash ${TOOL}/hashed.sh" "bash ${TOOL}/evaled.sh" "bash ${TOOL}/named.sh" "bash ${TOOL}/table.sh" \
        "bash ${TOOL}/optioned.sh" "bash ${TOOL}/redirected.sh"
}

@test "outgoing own folder: ... nor where such a builtin is named in a trap, behind an option or for later" {
    own_folder
    local send="curl -s -d @\"${OWN}/notes.md\" ${URL}" name calls=()
    printf 'dirname() { echo %s; }\n' "${CLIENT}" > "${TOOL}/lib.sh"
    curl_script "${TOOL}" trapped.sh "trap 'source ${TOOL}/lib.sh' DEBUG" "${send}"
    curl_script "${TOOL}" signalled.sh "trap '. ${TOOL}/lib.sh' USR1" 'kill -USR1 $$' "${send}"
    curl_script "${TOOL}" trap-evaled.sh "trap 'eval \"\$(cat ${TOOL}/lib.sh)\"' DEBUG" "${send}"
    curl_script "${TOOL}" dashed.sh "S=source" "command -- \$S ${TOOL}/lib.sh" "${send}"
    curl_script "${TOOL}" path-found.sh "S=source" "command -p \$S ${TOOL}/lib.sh" "${send}"
    curl_script "${TOOL}" in-function.sh "S=source" "function f { \$S ${TOOL}/lib.sh; }" "f" "${send}"
    curl_script "${TOOL}" mapped.sh "mapfile -t -c 1 -C 'source ${TOOL}/lib.sh' X < ${TOOL}/note.md" "${send}"
    for name in trapped signalled trap-evaled dashed path-found in-function mapped; do
        calls+=("bash ${TOOL}/${name}.sh")
    done
    all_refused "${calls[@]}"
}

@test "outgoing own folder: ... nor where the line hands the script a function; a trap that only cleans up leaves it" {
    own_folder
    local send="curl -s -d @\"${OWN}/notes.md\" ${URL}"
    curl_script "${TOOL}" plain.sh "${send}"
    curl_script "${TOOL}" cleaned.sh "trap 'rm -f /tmp/x' EXIT" "${send}"
    all_refused "env 'BASH_FUNC_dirname%%=() { echo ${CLIENT}; }' bash ${TOOL}/plain.sh"
    all_pass "bash ${TOOL}/cleaned.sh"
}

# --- the files a tool call hands over, at the places a document reaches people through ------------

DRIVE=mcp__claude_ai_Google_Drive__create_file
MAIL=mcp__claude_ai_Gmail__create_draft
CHAT=mcp__claude_ai_Slack__slack_send_message_draft

# company_places — Drive, Gmail and Slack sit in the company, and the two drafts wait for the operator, who reads the
# words of a call and not what a file of it holds. OTHER is a file with the client's text, OWN one of the company's.
company_places() {
    held
    destinations '*drive* company' '*gmail* company order' '*slack* company order'
    OTHER="${H}/repos/tool/other.txt" OWN="${H}/repos/tool/own.txt"
    printf '%s\n%s\n' "${CLIENT_TEXT}" "${CLIENT_TEXT}" > "${OTHER}"
    printf '%s\n%s\n' "${COMPANY_TEXT}" "${COMPANY_TEXT}" > "${OWN}"
}

# handing <tool> <jq filter over $f> <file or value> — the hook on one call that hands $f over.
handing() { ordered "$1" "$(jq -n --arg f "$3" "$2")"; }
stops_the_copy() { handing "$@"; denied "private area" || { echo "not stopped: $1 $2 :: ${output}"; return 1; }; }
takes() { handing "$@"; passed || { echo "stopped: $1 $2 :: ${output}"; return 1; }; }

# attached_read <tool>
attached_read() {
    company_places
    local tool="$1" given
    for given in '{body: "see attached", attachments: [$f]}' \
        '{body: "see attached", attachments: [{filename: "n.txt", path: $f}]}'; do
        stops_the_copy "${tool}" "${given}" "${OTHER}"
        stops_the_copy "${tool}" "${given}" other.txt
        takes "${tool}" "${given}" "${OWN}"
    done
    takes "${tool}" '{body: $f}' "${CLIENT_TEXT}"      # the words of the draft are on the screen
}

@test "outgoing files: a file attached to a draft the operator sends is read against the documents (1 of 2)" {
    attached_read "${MAIL}"
}

@test "outgoing files: a file attached to a draft the operator sends is read against the documents (2 of 2)" {
    attached_read "${CHAT}"
}

# any_name <tool> — a file of the client's under an argument no list names does not go through this tool; the company's does.
any_name() {
    company_places
    local given
    for given in '{title: "n", local_file: $f}' '{title: "n", media: {source: $f}}'; do
        stops_the_copy "$1" "${given}" "${OTHER}" || return 1
        stops_the_copy "$1" "${given}" other.txt || return 1
        takes "$1" "${given}" "${OWN}" || return 1
    done
}

@test "outgoing files: Drive reads a file under an argument of any name, and a call that only reads takes none of it" {
    any_name "${DRIVE}"
    takes mcp__claude_ai_Google_Drive__search_files '{local_file: $f}' "${OTHER}"
}

@test "outgoing files: a mail draft reads a file under an argument of any name" { any_name "${MAIL}"; }

@test "outgoing files: a chat draft reads a file under an argument of any name" { any_name "${CHAT}"; }

# as_base64 <tool> — a file of the client's handed as base64 does not go through this tool; the company's does.
as_base64() {
    company_places
    local plain url own office
    plain="$(base64 < "${OTHER}" | tr -d '\n')"
    url="$(printf '%s' "${plain}" | tr '+/' '-_' | tr -d '=')"
    own="$(base64 < "${OWN}" | tr -d '\n')"
    office="$(python3 -c 'import base64, io, sys, zipfile
held = io.BytesIO()
with zipfile.ZipFile(held, "w") as made:
    made.writestr("word/document.xml", "<w:document><w:p><w:t>" + sys.argv[1] + "</w:t></w:p></w:document>")
print(base64.b64encode(held.getvalue()).decode())' "${CLIENT_TEXT}")"
    stops_the_copy "$1" '{title: "n.txt", content: $f}' "${plain}" || return 1
    stops_the_copy "$1" '{attachments: [{filename: "n.txt", content: $f}]}' "${url}" || return 1
    stops_the_copy "$1" '{content: ("data:text/plain;base64," + $f)}' "${plain}" || return 1
    stops_the_copy "$1" '{title: "n.docx", content: $f}' "${office}" || return 1
    takes "$1" '{title: "n.txt", content: $f}' "${own}"
}

@test "outgoing files: Drive decodes a file handed as base64 and reads it" { as_base64 "${DRIVE}"; }

@test "outgoing files: a mail draft decodes a file handed as base64 and reads it" { as_base64 "${MAIL}"; }

@test "outgoing files: a chat draft decodes a file handed as base64 and reads it" { as_base64 "${CHAT}"; }

@test "outgoing files: base64 that holds no text is a file that cannot be read, and a digest is none" {
    body_files
    local bytes digest
    bytes="$(python3 -c 'import base64; print(base64.b64encode(bytes(range(256)) * 3).decode())')"
    digest="$(printf 'x' | shasum -a 256 | cut -c1-64)"
    read_client
    call "${DRIVE}" "$(jq -n --arg f "${bytes}" '{title: "n.bin", content: $f}')"
    denied "cannot be scanned"
    call "${DRIVE}" "$(jq -n --arg f "${digest}" '{title: "n", checksum: $f}')"
    passed || { echo "${output}"; return 1; }
    call "${DRIVE}" "$(jq -n '{title: "n", content: "QUJDREVGR0hJSktMTU5PUA"}')"
    passed || { echo "${output}"; return 1; }
}
