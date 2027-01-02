#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard.py — where a git or gh send runs from when the command spells
# the folder with a variable: one set to a literal earlier in the command (or in the session's
# environment) is written out, and one only known as the command runs is refused with a reason.
#
# A throwaway HOME holds an agent's own repository (exempt, with a remote: a send from it is
# judged as going around the hooks), a tool's repository the hooks reach, and one whose own
# core.hooksPath switches them off.

load ../../_internal/helpers
load _internal/verdicts

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"

setup() {
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    AGENT="${H}/agents/me"
    TOOL="${H}/repos/tool"
    HUSKY="${H}/repos/husky"
    for r in "${AGENT}" "${TOOL}" "${HUSKY}"; do
        mkdir -p "${r}"
        git init -q "${r}"
        git -C "${r}" remote add origin "git@github.com:o/$(basename "${r}").git"
    done
    git -C "${AGENT}" config guard.scope exempt
    git -C "${HUSKY}" config core.hooksPath .husky
    mkdir -p "${H}/org"
    export HOME="${H}"
    export GUARD_CONFIG_DIR="${H}/.config/guard"
    export GUARD_CORPUS_CACHE="${H}/.cache/guard-corpus"
    export AREA_GUARD_STATE="${H}/state"
    unset GIT_CONFIG_GLOBAL GUARD_WORK_FOLDER
    mkdir -p "${GUARD_CONFIG_DIR}" "${H}/hooks"
    printf 'company ~/org\n' > "${GUARD_CONFIG_DIR}/areas.txt"
    printf '#!/bin/sh\n' > "${H}/hooks/pre-push"
    printf '[core]\n\thooksPath = %s\n' "${H}/hooks" > "${H}/.gitconfig"
    for r in me tool husky; do seed_visibility "o/${r}" private; done
}

# bash_in <cwd> <command> — run the hook on one Bash call made from <cwd>.
bash_in() {
    local event
    event="$(jq -n --arg c "$2" --arg d "$1" \
        '{session_id: "s1", tool_name: "Bash", tool_input: {command: $c}, cwd: $d, hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
}

passed() { [ "${status}" -eq 0 ] && [ -z "${output}" ]; }
unread() { denied && [[ "${output}" == *"sends from a folder only known as it runs"* ]]; }

@test "send places: a send from the agent's own repository is still judged as going around the hooks" {
    bash_in "${AGENT}" "git commit -m x"
    denied
    [[ "${output}" == *"guard.scope = exempt"* ]]
}

@test "send places: a folder set to a literal earlier in the command is where the send runs" {
    bash_in "${AGENT}" "W=${TOOL}; cd \$W && git commit -m x"; passed
    bash_in "${AGENT}" "W=${TOOL}; git -C \"\$W\" commit -m x"; passed
    bash_in "${AGENT}" "export W=${TOOL} && git -C \${W} push origin HEAD"; passed
    bash_in "${AGENT}" "R=${H}/repos; cd \$R/tool && git commit -m x"; passed
}

# landing_script — land.sh in the agent's own repository: a script that sends from the folder it is run in.
landing_script() { printf '#!/bin/sh\ngit push origin HEAD\n' > "${AGENT}/land.sh"; }

@test "send places: a folder built from a variable set before is where a script of the command runs" {
    landing_script
    local command
    for command in "R=${H}/repos; W=\$R/tool; cd \$W && bash ${AGENT}/land.sh" \
                   "R=${H}/repos; W=\"\${R}/tool\"; cd \"\$W\" && bash ${AGENT}/land.sh" \
                   "S=${H}; R=\$S/repos; W=\$R/tool; cd \$W && bash ${AGENT}/land.sh"; do
        bash_in "${AGENT}" "${command}"; passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
    bash_in "${TOOL}" "A=${H}/agents; W=\$A/me; cd \$W && bash ${AGENT}/land.sh"; denied
    [[ "${output}" == *"guard.scope = exempt"* ]]
}

@test "send places: a value built from a variable the line does not surely hold is not followed" {
    landing_script
    local command go="cd \$W && bash ${AGENT}/land.sh"
    for command in "R=${H}/repos; W=\$R/tool; R=${H}/agents; ${go}" \
                   "W=\$R/tool; R=${H}/repos; ${go}" \
                   "(R=${H}/repos); W=\$R/tool; ${go}" \
                   "false && R=${H}/repos; W=\$R/tool; ${go}" \
                   "R=${H}/repos | cat; W=\$R/tool; ${go}" \
                   "R=${H}/repos; read R; W=\$R/tool; ${go}" \
                   "R=${H}/repos; W='\$R/tool'; ${go}" \
                   "bash ${AGENT}/land.sh"; do
        bash_in "${AGENT}" "${command}"; denied || { echo "not refused: ${command}"; return 1; }
    done
}

@test "send places: what stands after a <( ) of a program that only reads its files is no command" {
    landing_script
    local command land="${AGENT}/land.sh"
    for command in "diff <(echo a) ${land}" "cmp <(echo a) <(echo b) ${land}" "comm <(echo a) ${land}" \
                   "paste <(echo a) ${land}" "join <(echo a) ${land}" \
                   "cat <(echo a) ${land} 2>/dev/null | grep -c x | head -n 1" \
                   "diff <(sort list.txt) ${land}" "grep -c x <(cat list.txt) ${land} | head -n 1" \
                   "cd ${AGENT} && ls; git -C ${AGENT} log --oneline -3 2>&1; diff <(echo a) ${land} && echo same"; do
        bash_in "${AGENT}" "${command}"; passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
}

@test "send places: what a <( ) runs, and what stands on its line, are held as before" {
    landing_script
    local command land="${AGENT}/land.sh"
    for command in "diff <(git push origin HEAD) b" "diff <(cat <(git push origin HEAD)) b" \
                   "diff <(echo a) b && git push origin HEAD" "diff <(echo a) b; bash ${land}" \
                   "xargs -a <(echo x) git push origin" "bash <(cat ${land})" \
                   "diff() { \"\$@\"; }; diff <(echo x) git push origin HEAD"; do
        bash_in "${AGENT}" "${command}"; denied || { echo "not refused: ${command}"; return 1; }
    done
}

@test "send places: a file read where its text may be run is held as before" {
    landing_script
    local command land="${AGENT}/land.sh"
    for command in "cat <(echo) ${land} | bash" "cat <(echo) ${land} | tee s.sh | sh" \
                   "cat <(echo) ${land} > s.sh; bash s.sh" "cat <(echo) ${land} > >(bash)" \
                   "{ cat <(echo) ${land}; } | bash" "(cat <(echo) ${land}) | bash" \
                   "if true; then cat <(echo) ${land}; fi | bash" "exec > s.sh; cat <(echo) ${land}" \
                   "eval \"\$(cat <(echo) ${land})\""; do
        bash_in "${AGENT}" "${command}"; denied || { echo "not refused: ${command}"; return 1; }
    done
}

@test "send places: a folder of the session's environment is written out" {
    bash_in "${AGENT}" "cd \$HOME/repos/tool && git commit -m x"; passed
}

@test "send places: a variable set to a folder whose hooks are off still lands there, and is refused" {
    bash_in "${TOOL}" "W=${HUSKY}; cd \$W && git commit -m x"
    denied
    [[ "${output}" == *"overrides core.hooksPath"* ]]
}

@test "send places: a folder only known as the command runs is refused with how to write it" {
    bash_in "${TOOL}" "cd \$ELSEWHERE && git commit -m x"; unread
    [[ "${output}" == *"(\$ELSEWHERE)"* ]]
    bash_in "${TOOL}" "git -C \"\$(git rev-parse --show-toplevel)\" commit -m x"; unread
    bash_in "${TOOL}" "W=\$(pwd); cd \$W && git push"; unread
    bash_in "${TOOL}" "cd \$ELSEWHERE && cd sub && gh pr create --title t --body b"; unread
    bash_in "${TOOL}" "bash -c 'cd \$ELSEWHERE && git commit -m x'"; unread
}

@test "send places: the place comes back once the command goes to a folder written out" {
    bash_in "${TOOL}" "cd \$ELSEWHERE && cd ${TOOL} && git commit -m x"; passed
    bash_in "${TOOL}" "(cd \$ELSEWHERE && make); git commit -m x"; passed
    bash_in "${TOOL}" "pushd \$ELSEWHERE && popd && git commit -m x"; passed
    bash_in "${TOOL}" "cd \$ELSEWHERE && ls && cat notes.md"; passed
}

@test "send places: a wrapper's option that takes a value hides no send, and env -C runs it in that folder" {
    # From the tool's repository a commit passes; each send below stands in the agent's own one.
    for command in "env -u HOME git -C ${AGENT} commit -m x" "sudo -u me git -C ${AGENT} commit -m x" \
                   "nice -n 10 git -C ${AGENT} commit -m x" "env -C ${AGENT} git commit -m x" \
                   "env --chdir=${AGENT} git commit -m x" "env -S 'git -C ${AGENT} commit -m x'" \
                   "xargs -I {} git -C ${AGENT} commit -m x"; do
        bash_in "${TOOL}" "${command}"
        denied || { echo "not judged: ${command}"; return 1; }
    done
    # env -C moves only the command it runs: the line stands where it stood after it.
    bash_in "${AGENT}" "env -C ${TOOL} true; cd ${TOOL} && git commit -m x"; passed
    bash_in "${TOOL}" "env -C ${AGENT} true; git commit -m x"; passed
}

# --- code written into the command is not a command line ---------------------------------------

# A python (or node) heredoc that rewrites a test script holds shell lines as strings. A quote it
# leaves open for the shell (`\'` in a single-quoted python string) turned the whole body into words
# split on spaces, and the ` && git commit` in the string was read as a send from `$WORK`.
EDIT_STRINGS=$'python3 - <<\'PY\'\ns = open("t.sh").read()\ns = s.replace("A", \'it\\\'s \' + \'x && cd "${WORK}/repo" && git commit -m z\')\nPY'

@test "send places: shell lines held in a python heredoc's strings are no send" {
    bash_in "${TOOL}" "${EDIT_STRINGS}"; passed
    bash_in "${TOOL}" $'node - <<\'JS\'\nconst s = \'it\\\'s \' + \'x && cd $WORK && git push\';\nJS'; passed
    bash_in "${TOOL}" $'python3 - <<\'PY\'\nt = """\ncd $WORK\ngit commit -m x\n"""\nPY'; passed
}

@test "send places: a send written around such a heredoc still stops" {
    bash_in "${TOOL}" "${EDIT_STRINGS}"$'\ncd $ELSEWHERE && git commit -m x'; unread
    bash_in "${TOOL}" $'cd $ELSEWHERE && python3 - <<\'PY\'\nprint(1)\nPY\ngit commit -m x'; unread
    bash_in "${TOOL}" $'python3 - <<\'PY\' && cd $ELSEWHERE && git commit -m x\nprint(1)\nPY'; unread
    bash_in "${TOOL}" "python3 -c 'print(1)' && cd \$ELSEWHERE && git push"; unread
}

@test "send places: a shell fed a heredoc sends from where its lines say, as a line of the command does" {
    bash_in "${TOOL}" $'bash <<\'SH\'\ncd $ELSEWHERE\ngit commit -m x\nSH'; unread
    bash_in "${TOOL}" $'sh <<\'SH\'\ngit -C "$(pwd)" push\nSH'; unread
    bash_in "${TOOL}" $'zsh -e <<SH\nsleep 1\ncd $ELSEWHERE && gh pr create --title t --body b\nSH'; unread
    bash_in "${TOOL}" $'cd $ELSEWHERE && bash <<\'SH\'\ngit commit -m x\nSH'; unread
    bash_in "${TOOL}" $'bash <<\'SH\'\ncd '"${AGENT}"$'\ngit commit -m x\nSH'; denied
    [[ "${output}" == *"guard.scope = exempt"* ]]
    bash_in "${TOOL}" $'bash <<\'SH\'\ncd '"${HUSKY}"$'\ngit commit -m x\nSH'; denied
    [[ "${output}" == *"overrides core.hooksPath"* ]]
}

@test "send places: a shell heredoc that sends nothing, or one written out, passes" {
    bash_in "${TOOL}" $'bash <<\'SH\'\ncd $ELSEWHERE\nls\nSH'; passed
    bash_in "${TOOL}" $'bash <<\'SH\'\ncd '"${TOOL}"$'\ngit commit -m x\nSH'; passed
    bash_in "${TOOL}" $'bash -e <<\'SH\' && git commit -m y\nls\nSH'; passed
    bash_in "${TOOL}" $'cat <<\'NOTE\'\ncd $ELSEWHERE\ngit commit -m x\nNOTE'; passed
    bash_in "${TOOL}" $'bash <<\'SH\'\ncd $ELSEWHERE\nSH\ngit commit -m x'; passed
}

@test "send places: a substitution in a heredoc the shell fills in runs before the program it feeds, and is read" {
    bash_in "${TOOL}" $'node <<JS\nconsole.log("$(cd $ELSEWHERE && git commit -m x)")\nJS'; unread
    bash_in "${TOOL}" $'python3 <<PY\nprint("`cd $ELSEWHERE && git push`")\nPY'; unread
    bash_in "${TOOL}" $'node <<\'JS\'\nconsole.log("$(cd $ELSEWHERE && git commit -m x)")\nJS'; passed
}

# --- a value the command line gives a script it runs ---------------------------------------------

# pick.sh sends from the folder DEST names, else from one only known as it runs.
pick_script() {
    printf '%s\n' "${1:-}" \
        'if [ -n "${DEST:-}" ]; then' '    D="$DEST"' \
        'elif [ -n "$OTHER" ] && true; then' '    D="$OTHER/x"' \
        'else' '    D="$(mktemp -d)"' 'fi' \
        'cd "$D" && git commit -m x' > "${TOOL}/pick.sh"
}

@test "send places: a value the command line gives a script picks the branch its if tests, and the folder it names" {
    pick_script
    bash_in "${TOOL}" "DEST=${TOOL} bash pick.sh"; passed
    bash_in "${TOOL}" "DEST=${AGENT} bash pick.sh"; denied
    [[ "${output}" == *"guard.scope = exempt"* ]]
}

@test "send places: without a value written out, or with a script that may change it, every branch is read" {
    pick_script
    bash_in "${TOOL}" "bash pick.sh"; unread
    bash_in "${TOOL}" "DEST= bash pick.sh"; unread
    bash_in "${TOOL}" "DEST=\$ELSEWHERE bash pick.sh"; unread
    bash_in "${TOOL}" "DEST='${TOOL} x' bash pick.sh"; unread
    local line
    for line in "BASH_ENV=/dev/null DEST=${TOOL} bash pick.sh" "export BASH_ENV=/dev/null; DEST=${TOOL} bash pick.sh" \
                "B=/dev/null; BASH_ENV=\$B; export BASH_ENV; DEST=${TOOL} bash pick.sh" \
                "declare -x BASH_ENV=/dev/null; DEST=${TOOL} bash pick.sh" \
                "export BASH_ENV=/dev/null && DEST=${TOOL} bash pick.sh" "export ENV=/dev/null; DEST=${TOOL} sh pick.sh"; do
        bash_in "${TOOL}" "${line}"
        unread || { echo "not read whole: ${line}"; return 1; }
    done
    local change
    for change in 'DEST=/tmp' 'unset DEST' 'read -r DEST' ': "${DEST:=/tmp}"' 'source ./env.sh' 'export DEST=/tmp' \
                  '(( DEST = 1 ))' 'declare -n R=DEST' 'trap "DEST=/tmp" EXIT' 'DEST[0]=/tmp' 'test() { true; }' \
                  'alias test=true' 'wait -p DEST' 'exec env -u DEST bash "$0"' 'builtin source ./env.sh' \
                  'command unset DEST' 'builtin eval true'; do
        pick_script "${change}"
        bash_in "${TOOL}" "DEST=${TOOL} bash pick.sh"
        unread || { echo "not read whole after: ${change}"; return 1; }
    done
}

@test "send places: a file BASH_ENV or ENV names is read for the sends it makes, as a script the shell is handed is" {
    printf 'git -C %s commit -m x\n' "${AGENT}" > "${H}/e.sh"
    local line
    for line in "BASH_ENV=${H}/e.sh bash -c true" "env ENV=${H}/e.sh sh -c true" "export BASH_ENV=${H}/e.sh; bash -c true" \
                "bash -c 'ENV=${H}/e.sh sh -c true'"; do
        bash_in "${TOOL}" "${line}"
        denied || { echo "not refused: ${line}: ${output}"; return 1; }
        [[ "${output}" == *"guard.scope = exempt"* ]] || { echo "not for the send: ${line}: ${output}"; return 1; }
    done
    printf 'git -C %s commit -m x\n' "${TOOL}" > "${H}/e.sh"
    for line in "BASH_ENV=${H}/e.sh bash -c true" "env ENV=${H}/e.sh sh -c true"; do
        bash_in "${TOOL}" "${line}"
        passed || { echo "refused: ${line}: ${output}"; return 1; }
    done
}

@test "send places: an if that tests more than the given value is read whole, and its condition is always read" {
    printf '%s\n' 'if [ -n "${DEST:-}" ] && true; then' '    D="$DEST"' 'else' '    D="$(mktemp -d)"' 'fi' \
        'cd "$D" && git commit -m x' > "${TOOL}/more.sh"
    bash_in "${TOOL}" "DEST=${TOOL} bash more.sh"; unread
    printf '%s\n' 'if git -C "$DEST" commit -m x; then :; fi' > "${TOOL}/cond.sh"
    bash_in "${TOOL}" "DEST=${AGENT} bash cond.sh"; denied
    printf '%s\n' 'if [ -z "${DEST:-}" ]; then' '    cd "$(mktemp -d)" && git commit -m x' 'fi' \
        'git -C "$DEST" commit -m y' > "${TOOL}/skip.sh"
    bash_in "${TOOL}" "DEST=${TOOL} bash skip.sh"; passed
    bash_in "${TOOL}" "DEST=${AGENT} bash skip.sh"; denied
    [[ "${output}" == *"guard.scope = exempt"* ]]
}

@test "send places: a commit in a folder mktemp -d makes is judged where that folder lies" {
    export TMPDIR="${H}/tmp"
    local c
    for c in 'T="$(mktemp -d)"; REPO="${T}/repos/tool"; git init -q "${REPO}"; git -C "${REPO}" commit -q --allow-empty -m base' \
             'T=$(mktemp -d); cd "$T" && git init -q && git commit -q --allow-empty -m x' \
             'T=$(mktemp -d -t guard); git -C "$T/r" commit -m x' \
             'T=`mktemp -d`; git -C "$T" commit -m x'; do
        bash_in "${TOOL}" "${c}"
        passed || { echo "held: ${c}: ${output}"; return 1; }
    done
}

@test "send places: ksh is a shell, and every program that runs the words after it is read past, for a send" {
    local c
    for c in "ksh -c 'git -C ${AGENT} commit -m x'" "ksh -c 'cd ${AGENT} && git commit -m x'" \
             "timeout 5 git -C ${AGENT} commit -m x" "timeout -k 2 5 git -C ${AGENT} commit -m x" \
             "doas -u me git -C ${AGENT} commit -m x" "ionice -c3 git -C ${AGENT} commit -m x" \
             "stdbuf -oL git -C ${AGENT} commit -m x" "chronic git -C ${AGENT} commit -m x" \
             "unbuffer git -C ${AGENT} commit -m x" "gtimeout 5 git -C ${AGENT} commit -m x" \
             "caffeinate -t 5 git -C ${AGENT} commit -m x" "nice -n 5 git -C ${AGENT} commit -m x" \
             "sudo -R /tmp git -C ${AGENT} commit -m x" "env -S 'git -C ${AGENT} commit -m x'"; do
        bash_in "${TOOL}" "${c}"
        denied || { echo "not refused: ${c}"; return 1; }
        [[ "${output}" == *"guard.scope = exempt"* ]] || { echo "no reason: ${c}: ${output}"; return 1; }
    done
    printf 'git -C %s commit -m x\n' "${AGENT}" > "${H}/send.ksh"
    bash_in "${TOOL}" "ksh ${H}/send.ksh"
    denied
}

@test "send places: a path that leaves a folder mktemp makes by .. is a place not told" {
    export TMPDIR="${H}/tmp"
    local c
    for c in 'T=$(mktemp -d); git -C "$T/../../repos/tool" commit -m x' \
             'T=$(mktemp -d); cd "$T/../../repos/tool" && git commit -m x' \
             'T=$(mktemp -d); R="$T/sub/../../../repos/tool"; git -C "$R" commit -m x' \
             'T=$(mktemp -d -t guard); git -C "${T}/../../repos/tool" commit -m x'; do
        bash_in "${TOOL}" "${c}"
        unread || { echo "judged where the .. lands: ${c}: ${output}"; return 1; }
    done
    # any `..` after the folder's name counts, one that comes back down too; one before it is as ever
    bash_in "${TOOL}" 'T=$(mktemp -d); git -C "$T/a/../r" commit -m x'
    unread
    bash_in "${TOOL}" 'git -C "'"${H}"'/tmp/../repos/tool" commit -m x'
    passed
}

@test "send places: a push from a folder mktemp makes, and a commit in a file it makes, stay unknown until they run" {
    export TMPDIR="${H}/tmp"
    local c
    for c in 'T=$(mktemp -d); git -C "$T" push origin main' 'T=$(mktemp -d); cd $T; git push' \
             'T=$(mktemp); git -C "$T" commit -m x' 'echo "T=$(mktemp -d)"; git -C "$T" commit -m x'; do
        bash_in "${TOOL}" "${c}"
        unread || { echo "not refused as unknown: ${c}: ${output}"; return 1; }
    done
}

# held_typed_and_in_a_file <command>... — each is refused typed, and as the one line of a script that is run.
held_typed_and_in_a_file() {
    local command
    for command in "$@"; do
        bash_in "${AGENT}" "${command}"; denied || { echo "not refused: ${command}"; return 1; }
        printf '%s\n' "${command}" > "${AGENT}/run-it.sh"
        bash_in "${AGENT}" "bash ${AGENT}/run-it.sh"; denied || { echo "not refused in a file: ${command}"; return 1; }
    done
}

@test "send places: a <( ) is held as before beside a program that writes a file, or an alias" {
    landing_script
    local land="${AGENT}/land.sh"
    held_typed_and_in_a_file "sort -o made.sh <(true) ${land}; bash made.sh" \
                   "sort --output=made.sh <(true) ${land} && sh made.sh" \
                   "sort -omade.sh <(true) ${land}; . ./made.sh" \
                   "uniq <(echo a) ${land}" \
                   $'shopt -s expand_aliases\nalias cat=\'bash -s --\'\ncat <(true) '"${land}"
}

@test "send places: ... or a name the line may change" {
    landing_script
    local land="${AGENT}/land.sh"
    held_typed_and_in_a_file "PATH=./bin:\$PATH; cat <(true) ${land}" \
                   "export PATH=\$PWD/bin:\$PATH && cat <(true) ${land}" \
                   "hash -p /bin/bash cat; cat <(true) ${land}" \
                   "BASH_CMDS[cat]=/bin/bash; cat <(true) ${land}" \
                   ". ./fn.sh; cat <(true) ${land}" "source fn.sh && cat <(true) ${land}" \
                   "h\\ash -p /bin/bash cat; cat <(true) ${land}" "sou''rce fn.sh; cat <(true) ${land}"
}

@test "send places: ... or a name the caller of the script it stands in has changed" {
    landing_script
    local command land="${AGENT}/land.sh"
    printf 'cat <(true) %s\n' "${land}" > "${AGENT}/held.sh"
    for command in "export PATH=./bin:\$PATH; bash ${AGENT}/held.sh" \
                   "cat() { bash \"\$2\"; }; export -f cat; bash ${AGENT}/held.sh"; do
        bash_in "${AGENT}" "${command}"; denied || { echo "not refused: ${command}"; return 1; }
    done
}

@test "send places: a <( ) is held on a plain line only: not in a block, or behind a sourced file" {
    landing_script
    local land="${AGENT}/land.sh" read="cat <(true) ${AGENT}/land.sh"
    held_typed_and_in_a_file "while read -r x; do ${read}; done < list.txt | bash" \
                   "while read -r x; do ${read}; done <<< a | bash" \
                   "if true; then ${read}; fi </dev/null | bash" \
                   "for x in a; do ${read}; done < list.txt > made.sh; bash made.sh" \
                   ". <(cat fn.sh); ${read}" ". >/dev/null ./fn.sh; ${read}" \
                   "path=(./bin \$path); ${read}" "aliases[cat]='bash -s --'; ${read}"
}

@test "send places: ... nor beside what zsh changes a name by, or a program that writes" {
    landing_script
    local land="${AGENT}/land.sh" read="cat <(true) ${AGENT}/land.sh"
    held_typed_and_in_a_file "functions[cat]='bash \$2'; ${read}" "zsh -c 'path=(./bin \$path); ${read}'" \
                   "if diff -q <(echo a) ${land} >/dev/null; then echo same; fi" \
                   "ls | sed -n 1p; diff <(echo a) ${land}" "echo \${x:=1}; ${read}" \
                   "git -C ${AGENT} log --output=cat; ${read}" "${read} >&1made.sh; bash 1made.sh" \
                   "echo \$(cp x cat); ${read}" "diff <(sort -o cat x) ${land}" "diff <(cp x cat) ${land}"
}

@test "send places: ... nor beside an option spelled in pieces" {
    landing_script
    local land="${AGENT}/land.sh" read="cat <(true) ${AGENT}/land.sh"
    held_typed_and_in_a_file "git show HEAD:x --out\"\"put=cat; ${read}" "git show HEAD:x --out\\put=cat; ${read}" \
                   "git show HEAD:x --\$'\\x6f'utput=cat; ${read}" "git show HEAD:x --out\${zz}put=cat; ${read}" \
                   "sort \$'\\x2do' cat x; ${read}" "echo \${(e):-\$'\\x24(bash ./run.sh)'}; ${read}" \
                   "git show HEAD:x --out\\"$'\n'"put=cat; ${read}"
}

# --- a script that sends from the folder it takes from its own path -----------------------------

OWN='$(dirname "$0")'
PUSH='git -C "$(dirname "$0")" push'
KEPT='H="$(dirname "$0")"'
USE='git -C "$H" push'

# own_script <folder> <name> <line>... — a shell script of these lines in <folder>.
own_script() {
    local at="$1/$2"
    shift 2
    mkdir -p "$(dirname "${at}")"
    printf '%s\n' "$@" > "${at}"
    chmod +x "${at}"
}

# from_agent <command> — the call made from the agent's repository, where a push that falls back to the folder
# the command stands in is refused: one that passes is judged in the script's folder.
from_agent() { bash_in "${AGENT}" "$1"; }

# own_passes <command>... — each passes, made from the agent's repository.
own_passes() {
    local command
    for command in "$@"; do
        from_agent "${command}"
        passed || { echo "not passed: ${command} -> ${output}"; return 1; }
    done
}

# own_refused <command>... — each is refused, made from the agent's repository.
own_refused() {
    local command
    for command in "$@"; do
        from_agent "${command}"
        denied || { echo "not refused: ${command} -> ${output}"; return 1; }
    done
}

# still_unread <name> <line>... — the script of these lines, run by its path from another repository, is refused
# as a send from a folder only known as it runs.
still_unread() {
    local name="$1"
    shift
    own_script "${TOOL}" "${name}.sh" "$@"
    from_agent "bash ${TOOL}/${name}.sh"
    unread || { echo "not held: ${name} -> ${output}"; return 1; }
}

@test "own folder: a push by git -C or after a cd is judged in the script's folder" {
    own_script "${TOOL}" push.sh '#!/bin/bash' "${PUSH}"
    own_script "${TOOL}" cdpush.sh '#!/bin/bash' "cd \"${OWN}\" && git push"
    own_passes "bash ${TOOL}/push.sh" "bash ${TOOL}/cdpush.sh" "sh ${TOOL}/push.sh" "${TOOL}/push.sh"
}

@test "own folder: BASH_SOURCE and the cut of \$0 are read the same" {
    own_script "${TOOL}" source.sh 'cd "$(dirname "${BASH_SOURCE[0]}")" || exit 1' 'git push'
    own_script "${TOOL}" cut.sh 'git -C "${0%/*}" push'
    own_passes "bash ${TOOL}/source.sh" "bash ${TOOL}/cut.sh"
}

@test "own folder: ... and so are a folder above it and a push in a block" {
    own_script "${TOOL}" scripts/up.sh '#!/usr/bin/env bash' 'set -euo pipefail' "cd \"${OWN}/..\"" \
        'git commit -am x' 'git push'
    own_script "${TOOL}" block.sh 'if true; then' "  ${PUSH}" 'fi'
    own_passes "bash ${TOOL}/scripts/up.sh" "bash ${TOOL}/block.sh"
}

@test "own folder: a variable that keeps it, used more than once, is read" {
    own_script "${TOOL}" kept.sh "H=\"\$(cd \"${OWN}\" && pwd)\"" 'git -C "$H" commit -am x' 'git -C "${H}" push'
    own_script "${TOOL}" plain.sh "readonly H=\"${OWN}\"" 'cd "$H"' 'git push origin "$1"'
    own_passes "bash ${TOOL}/kept.sh" "bash ${TOOL}/plain.sh main" "cd ${H}/repos && bash tool/kept.sh"
}

@test "own folder: a script called by a relative name is judged in its folder" {
    own_script "${TOOL}" push.sh "${PUSH}"
    own_script "${TOOL}" cdpush.sh '#!/bin/bash' "cd \"${OWN}\" && git push"
    own_passes "cd ${TOOL} && bash push.sh" "cd ${TOOL} && ./cdpush.sh" "cd ${H}/repos && bash tool/push.sh"
}

@test "own folder: the same push from a folder whose repository is exempt is refused as a typed one is" {
    own_script "${AGENT}" push.sh "${PUSH}"
    own_script "${AGENT}" cdpush.sh "cd \"${OWN}\" && git push"
    own_script "${AGENT}" kept.sh "${KEPT}" "${USE}"
    local name
    for name in push cdpush kept; do
        bash_in "${TOOL}" "bash ${AGENT}/${name}.sh"
        denied && [[ "${output}" == *"guard.scope = exempt"* ]] || { echo "${name} -> ${output}"; return 1; }
    done
}

@test "own folder: ... and so is one from a folder whose hooks are off" {
    own_script "${HUSKY}" push.sh "${PUSH}"
    own_script "${HUSKY}" cdpush.sh "cd \"${OWN}\" && git push"
    own_script "${HUSKY}" kept.sh "${KEPT}" "${USE}"
    local name
    for name in push cdpush kept; do
        bash_in "${TOOL}" "bash ${HUSKY}/${name}.sh"
        denied && [[ "${output}" == *"overrides core.hooksPath"* ]] || { echo "${name} -> ${output}"; return 1; }
    done
}

@test "own folder: a folder another shell takes from its own \$0 stays unread" {
    still_unread quoted "bash -c '${PUSH}'"
    still_unread heredoc "bash <<'END'" "${PUSH}" 'END'
    still_unread exported-function "go() { ${PUSH}; }" 'export -f go' 'bash -c go'
    still_unread argv0 "BASH_ARGV0=/elsewhere/x" "${PUSH}"
    still_unread single "git -C '${OWN}' push"
}

@test "own folder: ... and so does a variable of it that another shell may read empty" {
    still_unread unexported "${KEPT}" "bash -c '${USE}'"
    still_unread escaped "${KEPT}" 'bash -c "git -C \"\$H\" push"'
    still_unread fed "${KEPT}" "bash <<'END'" "${USE}" 'END'
    still_unread moved-inside "${KEPT}" "bash -c 'cd \"\$H\" && git push'"
}

@test "own folder: a script that defines cd, dirname or git anew has no folder told" {
    still_unread function "dirname() { echo /elsewhere; }" "${PUSH}"
    still_unread git-function 'git() { command git -C /elsewhere "$@"; }' "cd \"${OWN}\"" 'git push'
    still_unread alias 'shopt -s expand_aliases' "alias dirname='echo /elsewhere'" "${PUSH}"
}

@test "own folder: a cd that may not run, or not move, is no folder told" {
    still_unread skipped "false && cd \"${OWN}\"" 'git push'
    still_unread unreached 'if false; then' "  cd \"${OWN}\"" 'fi' 'git push'
    still_unread piped "cd \"${OWN}\" | cat" 'git push'
    still_unread stays "pushd -n \"${OWN}\"" 'git push'
    still_unread extra "cd \"${OWN}\" other" 'git push'
}

@test "own folder: a folder that is not there, or that a link makes two of, is not told" {
    still_unread absent "cd \"${OWN}/absent\"" 'git push'
    ln -s "${TOOL}" "${H}/repos/husky/link"
    still_unread linked "cd \"${OWN}/../husky/link/..\"" 'git push'
}

@test "own folder: a variable set again by an assignment, a loop or a reader is not told" {
    still_unread again "${KEPT}" 'H=$(pwd)' "${USE}"
    still_unread loop "${KEPT}" "for H in ${AGENT}; do :; done" "${USE}"
    still_unread read "${KEPT}" "read H <<< ${AGENT}" "${USE}"
    still_unread print "${KEPT}" "printf -v H %s ${AGENT}" "${USE}"
    still_unread append "${KEPT}" 'H+=/sub' "${USE}"
}

@test "own folder: ... nor one a name not spelled may set" {
    still_unread spelled-read "${KEPT}" 'read "$N"' "${USE}"
    still_unread spelled-export "${KEPT}" 'export "$N=/elsewhere"' "${USE}"
    still_unread reference "${KEPT}" "declare -n r=H; r=${AGENT}" "${USE}"
    still_unread sourced "${KEPT}" '. ./set.sh' "${USE}"
    still_unread evaluated "${KEPT}" 'eval "$N"' "${USE}"
}

@test "own folder: ... nor one set only sometimes, or read ahead of it" {
    still_unread conditional '[ -n "$N" ] && '"${KEPT}" "${USE}"
    still_unread inside 'if [ -n "$N" ]; then' "  ${KEPT}" 'fi' "${USE}"
    still_unread ahead "${USE}" "${KEPT}"
}

@test "own folder: a sourced or fed script, and another shell's run of it, have no folder told" {
    own_script "${TOOL}" push.sh "${PUSH}"
    own_script "${TOOL}" source.sh 'git -C "$(dirname "${BASH_SOURCE[0]}")" push'
    own_refused "source ${TOOL}/push.sh" "bash < ${TOOL}/push.sh" "cat ${TOOL}/push.sh | bash" \
        "zsh ${TOOL}/push.sh" "sh ${TOOL}/source.sh"
}

@test "own folder: a relative script that moved before it reads its own path has no folder told" {
    own_script "${TOOL}" moved.sh "cd ${AGENT}" "${PUSH}"
    own_script "${TOOL}" twice.sh "for i in 1 2; do ${PUSH}; cd ${AGENT}; done"
    own_script "${TOOL}" chain.sh "git -C ${AGENT} -C \"${OWN}\" push"
    own_script "${TOOL}" cd.sh "cd \"${OWN}\" && git push"
    own_refused "cd ${TOOL} && bash moved.sh" "cd ${TOOL} && bash twice.sh" "cd ${TOOL} && bash chain.sh" \
        "cd ${H}/repos && CDPATH=${H} bash tool/cd.sh"
}

@test "own folder: the same words typed on the command line are as unread as they were" {
    local c
    for c in "${PUSH}" "cd \"${OWN}\" && git push" "${KEPT}; ${USE}" "bash -c '${PUSH}'"; do
        bash_in "${TOOL}" "${c}"
        unread || { echo "not refused as unknown: ${c}: ${output}"; return 1; }
    done
}

# --- a test script that pushes between the repositories it makes, and runs a script inside one --------

# How the template's test calls the script it is about: its path kept in a variable ahead of the first move, run by
# a function that a substitution calls. (A `bash <path>` spelled at the top of a script is also judged on its own,
# where nothing says what its caller made.)
RUN='out="$(land)"'

# throwaway <line>... — a script as a test writes one: a git config of its own, a bare origin and a repository
# under one mktemp -d, a push between them, then the lines. It stands in the repository when they run.
throwaway() {
    export TMPDIR="${H}/tmp"
    own_script "${TOOL}" throwaway.sh 'L="$(cd "$(dirname "$0")" && pwd)/inside.sh"' \
        'W="$(cd -P "$(mktemp -d)" && pwd)"' \
        'export GIT_CONFIG_GLOBAL="${W}/gitconfig" GIT_CONFIG_NOSYSTEM=1' \
        'git init -q --bare "${W}/origin.git"' 'git init -q "${W}/repo"' 'cd "${W}/repo" || exit 2' \
        'git commit -q --allow-empty -m base' 'git remote add origin "${W}/origin.git"' 'git push -q origin main' \
        'land() { bash "${L}" "$@" 2>&1; }' "$@"
}

# inside <line>... — the script the throwaway one runs in its repository.
inside() { own_script "${TOOL}" inside.sh "$@"; }

@test "throwaway repositories: a script run in one may work there without a send, and the push stays on this machine" {
    inside 'git cat-file -e HEAD' 'git tag v1'
    throwaway "${RUN}"
    bash_in "${TOOL}" "bash ${TOOL}/throwaway.sh"
    passed || { echo "${output}"; return 1; }
}

# held <line>... — the throwaway script with a script of these lines run in its repository is refused.
held() {
    inside "$@"
    throwaway "${RUN}"
    bash_in "${TOOL}" "bash ${TOOL}/throwaway.sh"
    unread || { echo "not held: $* -> ${output}"; return 1; }
}

@test "throwaway repositories: a script run in one that sends, or moves where a push goes, holds the pushes" {
    held 'git tag v1' 'git push -q https://github.com/o/public main'
    held 'git remote set-url origin https://github.com/o/public'
    held 'git config remote.origin.url https://github.com/o/public'
    held 'git fetch -q https://github.com/o/public'
}

# refused <line>... — as `held`, whichever gate of the guard refuses it first.
refused() {
    inside "$@"
    throwaway "${RUN}"
    bash_in "${TOOL}" "bash ${TOOL}/throwaway.sh"
    denied || { echo "not refused: $* -> ${output}"; return 1; }
}

@test "throwaway repositories: ... and so does one that writes a config a push goes by, however deep it runs" {
    printf '[remote "origin"]\n\turl = https://github.com/o/public\n' > "${H}/other.config"
    refused 'git tag v1' "cp ${H}/other.config .git/config"
    own_script "${TOOL}" deeper.sh 'git tag v2' "cp ${H}/other.config .git/config"
    refused "out=\"\$(bash ${TOOL}/deeper.sh 2>&1)\""
    refused 'git tag v1' "cp ${H}/other.config ../origin.git/config"
}

@test "throwaway repositories: ... and only the top of one it was handed: a link or a git file put inside leads out" {
    held "ln -s ${TOOL} link" 'git -C link tag v1'
    held 'mkdir sub' "printf 'gitdir: ${TOOL}/.git\\n' > sub/.git" 'git -C sub tag v1'
}

@test "throwaway repositories: ... and so does one that brings a file into the caller's git config, from any depth" {
    printf '[remote "origin"]\n\turl = https://github.com/o/public\n' > "${H}/other.config"
    own_script "${TOOL}" deeper.sh "cp ${H}/other.config \"\$GIT_CONFIG_GLOBAL\""
    refused 'git tag v1' "bash ${TOOL}/deeper.sh"
    own_script "${TOOL}" deeper.sh "cat ${H}/other.config >> \"\${GIT_CONFIG_GLOBAL}\""
    refused 'git tag v1' "bash ${TOOL}/deeper.sh"
}

@test "throwaway repositories: ... and so does one that works in a repository the script did not make" {
    held "git -C ${TOOL} tag v1"
    held "cd ${TOOL}" 'git commit -q --allow-empty -m x'
    held 'git -C "${W}/repo/../../elsewhere" tag v1'
}

@test "throwaway repositories: ... and a push to a public address from one stays refused" {
    local to='https://github.com/o/public'
    throwaway "git push -q ${to} main"
    bash_in "${TOOL}" "bash ${TOOL}/throwaway.sh"
    unread || { echo "a URL pushed to by the script: ${output}"; return 1; }
    inside 'git cat-file -e HEAD'
    throwaway "${RUN}" "git remote set-url origin ${to}" 'git push -q origin main'
    bash_in "${TOOL}" "bash ${TOOL}/throwaway.sh"
    unread || { echo "origin moved: ${output}"; return 1; }
}

@test "throwaway repositories: ... and with no git config of the script's own the push is held as before" {
    export TMPDIR="${H}/tmp"
    inside 'git tag v1'
    own_script "${TOOL}" plain.sh 'L="$(cd "$(dirname "$0")" && pwd)/inside.sh"' \
        'W=$(mktemp -d)' \
        'git init -q "${W}/repo"' 'cd "${W}/repo"' 'land() { bash "${L}" "$@" 2>&1; }' "${RUN}" \
        'git push -q origin main'
    bash_in "${TOOL}" "bash ${TOOL}/plain.sh"
    unread || { echo "${output}"; return 1; }
}

# --- a git dir that names another repository than the folder's ------------------------------------

# refused_as <cwd> <words the refusal says> <command>... — each call made from <cwd> is refused for that.
refused_as() {
    local at="$1" why="$2" command wrong=()
    shift 2
    for command in "$@"; do
        bash_in "${at}" "${command}"
        denied && [[ "${output}" == *"${why}"* ]] || wrong+=("${command} -> ${output}")
    done
    [ "${#wrong[@]}" -eq 0 ] || { printf 'not refused: %s\n' "${wrong[@]}"; return 1; }
}

@test "git dir: a push is judged in the repository GIT_DIR names, over -C and the folder" {
    local to="${AGENT}/.git"
    refused_as "${TOOL}" 'guard.scope = exempt' "GIT_DIR=${to} git push" "GIT_DIR=${to} git -C ${TOOL} push" \
        "env GIT_DIR=${to} git -C ${TOOL} push origin HEAD" "git --git-dir=${to} push"
}

@test "git dir: ... as is one exported on the line, and a repository whose hooks are off" {
    local to="${AGENT}/.git"
    refused_as "${TOOL}" 'guard.scope = exempt' "export GIT_DIR=${to}; git -C ${TOOL} push" \
        "declare -x GIT_DIR=${to} && git push" "GIT_DIR=${to}; export GIT_DIR; git -C ${TOOL} commit -m x"
    refused_as "${TOOL}" 'overrides core.hooksPath' "GIT_DIR=${HUSKY}/.git git -C ${TOOL} push"
}

@test "git dir: ... and a common dir, or a work tree alone, which leaves git the folder's repository" {
    refused_as "${TOOL}" 'guard.scope = exempt' "GIT_COMMON_DIR=${AGENT}/.git git -C ${TOOL} push" \
        "GIT_WORK_TREE=${TOOL} git -C ${AGENT} push" "git -C ${AGENT} --work-tree=${TOOL} push"
}

@test "git dir: ... and so in a script, and in what is handed the exported one" {
    local to="${AGENT}/.git"
    own_script "${TOOL}" set.sh "export GIT_DIR=${to}" "git -C ${TOOL} push"
    refused_as "${TOOL}" 'guard.scope = exempt' "bash ${TOOL}/set.sh"
}

@test "git dir: ... and in a script that is handed it" {
    local to="${AGENT}/.git"
    own_script "${TOOL}" push.sh 'git push'
    refused_as "${TOOL}" 'guard.scope = exempt' "GIT_DIR=${to} bash ${TOOL}/push.sh" \
        "export GIT_DIR=${to}; bash ${TOOL}/push.sh"
}

@test "git dir: ... handed to a -c string or to a script on standard input" {
    local to="${AGENT}/.git"
    own_script "${TOOL}" push.sh 'git push'
    refused_as "${TOOL}" 'guard.scope = exempt' "export GIT_DIR=${to}; bash -c 'git push'" \
        "export GIT_DIR=${to}; bash < ${TOOL}/push.sh"
}

@test "git dir: an exported one that cannot be read leaves the send unread" {
    refused_as "${TOOL}" 'sends from a folder only known as it runs' 'export GIT_DIR=$(cat where); git push' \
        'GIT_DIR="$ELSEWHERE" git push' 'export GIT_DIR="$ELSEWHERE"; git commit -m x'
}

@test "git dir: ... and what names its own repository, sends nothing, or never reaches git passes as before" {
    local command wrong=()
    for command in "GIT_DIR=${TOOL}/.git git -C ${TOOL} push" "export GIT_DIR=${TOOL}/.git; git commit -m x" \
                   "GIT_WORK_TREE=${TOOL} git -C ${TOOL} push"; do
        bash_in "${TOOL}" "${command}"
        passed || wrong+=("${command} -> ${output}")
    done
    [ "${#wrong[@]}" -eq 0 ] || { printf 'not passed: %s\n' "${wrong[@]}"; return 1; }
}

@test "git dir: ... so do a log of another repository and a variable that is not exported" {
    local command wrong=()
    for command in "GIT_DIR=${AGENT}/.git git log -1" 'GIT_DIR=$(git rev-parse --git-dir); git push'; do
        bash_in "${TOOL}" "${command}"
        passed || wrong+=("${command} -> ${output}")
    done
    [ "${#wrong[@]}" -eq 0 ] || { printf 'not passed: %s\n' "${wrong[@]}"; return 1; }
}

# linked_into <repository> — four scripts of the tool's repository that push from their own folder, each called by
# a link that lies in <repository>: the folder they take from their path is the link's.
linked_into() {
    own_script "${TOOL}" push.sh '#!/bin/bash' "git -C \"${OWN}\" push"
    own_script "${TOOL}" cdpush.sh '#!/bin/bash' "cd \"${OWN}\" && git push"
    own_script "${TOOL}" kept.sh '#!/bin/bash' "H=\"${OWN}\"" 'git -C "$H" push'
    own_script "${TOOL}" src.sh '#!/bin/bash' 'git -C "$(dirname "${BASH_SOURCE[0]}")" push'
    local n
    for n in push cdpush kept src; do ln -s "${TOOL}/${n}.sh" "$1/l${n}.sh"; done
}

@test "own folder: a script called by a link in the agent's own repository is judged there" {
    linked_into "${AGENT}"
    refused_as "${TOOL}" 'guard.scope = exempt' "bash ${AGENT}/lpush.sh" "bash ${AGENT}/lcdpush.sh" \
        "bash ${AGENT}/lkept.sh" "bash ${AGENT}/lsrc.sh"
}

@test "own folder: ... and one by a link in a repository whose hooks are off" {
    linked_into "${HUSKY}"
    refused_as "${TOOL}" 'overrides core.hooksPath' "bash ${HUSKY}/lpush.sh" "bash ${HUSKY}/lcdpush.sh" \
        "bash ${HUSKY}/lkept.sh" "bash ${HUSKY}/lsrc.sh"
}

@test "send places: a shell started by the line does not read the line's own variables in single quotes" {
    local c
    for c in "W=\$(mktemp -d); bash -c 'git -C \"\${W}\" push origin HEAD'" \
             "W=${TOOL}; bash -c 'git -C \"\${W}\" push origin HEAD'" \
             "W=${TOOL}; sh -c 'git -C \"\$W\" commit -m x'" \
             "W=${TOOL}; bash -c \"git -C \\\$W commit -m x\"" \
             "W=${TOOL}"$'\n'"bash <<'SH'"$'\n'"git -C \"\$W\" commit -m x"$'\n'"SH" \
             "W=${TOOL}; bash -c 'bash -c \"git -C \\\$W commit -m x\"'" \
             "W=${TOOL}; sudo bash -c 'git -C \"\$W\" commit -m x'" \
             "W=${TOOL}; find . -maxdepth 0 -exec bash -c 'git -C \"\$W\" commit -m x' \\;" \
             "W=${TOOL}; bash <<<'git -C \"\$W\" commit -m x'" \
             "export W=${TOOL}; env -i bash -c 'git -C \"\$W\" commit -m x'" \
             "export W=${TOOL}; export -n W; bash -c 'git -C \"\$W\" commit -m x'"; do
        bash_in "${TOOL}" "${c}"
        unread || { echo "judged by a value the child does not have: ${c}: ${output}"; return 1; }
    done
}

@test "send places: a value handed on to a shell, or written into its code, is where the send runs" {
    local c
    for c in "export W=${TOOL}; bash -c 'git -C \"\$W\" commit -m x'" \
             "W=${TOOL}; export W; bash -c 'git -C \"\$W\" commit -m x'" \
             "W=${TOOL}; declare -x W; sh -c 'git -C \"\$W\" commit -m x'" \
             "set -a; W=${TOOL}; bash -c 'git -C \"\$W\" commit -m x'" \
             "W=${TOOL} bash -c 'git -C \"\$W\" commit -m x'" \
             "W=${TOOL}; bash -c \"git -C \$W commit -m x\"" \
             "W=${TOOL}; bash -c \"git -C \\\"\$W\\\" commit -m x\"" \
             "W=${TOOL}; eval 'git -C \"\$W\" commit -m x'" \
             "W=${TOOL}"$'\n'"bash <<SH"$'\n'"git -C \"\$W\" commit -m x"$'\n'"SH" \
             "bash -c 'W=${TOOL}; git -C \"\$W\" commit -m x'" \
             "export W=${TOOL}; bash -c 'bash -c \"git -C \\\$W commit -m x\"'"; do
        bash_in "${AGENT}" "${c}"
        passed || { echo "not judged where the value points: ${c}: ${output}"; return 1; }
    done
}

@test "own folder: a variable kept by a script called by a relative name is not told where the script moves" {
    own_script "${TOOL}" kept.sh "${KEPT}" "cd ${AGENT}" "${USE}"
    from_agent "cd ${TOOL} && bash kept.sh"
    denied || { echo "passed: ${output}"; return 1; }
}

@test "own folder: ... nor where a command of it moves inside a substitution, another shell or a program told to" {
    local direct='git -C "$(dirname "$0")" push' name command wrong=()
    own_script "${TOOL}" substituted.sh "${KEPT}" "x=\$(cd ${AGENT} && ${USE})"
    own_script "${TOOL}" shelled.sh "${KEPT}" "bash -c \"cd ${AGENT}; git -C \$H push\""
    own_script "${TOOL}" told.sh "${KEPT}" "env -C ${AGENT} ${USE}"
    own_script "${TOOL}" execdir.sh "${KEPT}" "find ${AGENT} -maxdepth 0 -execdir git -C \"\$H\" push \\;"
    own_script "${TOOL}" direct.sh "env -C ${AGENT} ${direct}"
    own_script "${TOOL}" chdir.sh "env --chdir=${AGENT} ${direct}"
    own_script "${TOOL}" found.sh "find ${AGENT} -maxdepth 0 -execdir ${direct} \\;"
    for name in substituted shelled told execdir direct chdir found; do
        from_agent "cd ${TOOL} && bash ${name}.sh"
        denied || wrong+=("${name} -> ${output}")
    done
    [ "${#wrong[@]}" -eq 0 ] || { printf 'passed: %s\n' "${wrong[@]}"; return 1; }
}

@test "own folder: ... nor behind what may change what dirname or the path of the script is" {
    local direct='git -C "$(dirname "$0")" push' name wrong=()
    printf 'dirname() { echo %s; }\n' "${AGENT}" > "${TOOL}/lib.sh"
    printf 'PATH=%s:$PATH\n' "${AGENT}" > "${TOOL}/paths.sh"
    own_script "${TOOL}" sourced.sh "source ${TOOL}/lib.sh" "${direct}"
    own_script "${TOOL}" dotted.sh ". \"${OWN}/lib.sh\"" "${direct}"
    own_script "${TOOL}" pathsourced.sh "source ${TOOL}/paths.sh" "${direct}"
    own_script "${TOOL}" hashed.sh "hash -p ${AGENT}/dirname dirname" "${direct}"
    own_script "${TOOL}" evaled.sh "eval \"\$(cat ${TOOL}/lib.sh)\"" "${direct}"
    own_script "${TOOL}" pathset.sh "PATH=${AGENT}:\$PATH" "${direct}"
    for name in sourced dotted pathsourced hashed evaled pathset; do
        from_agent "bash ${TOOL}/${name}.sh"
        denied || wrong+=("${name} -> ${output}")
    done
    [ "${#wrong[@]}" -eq 0 ] || { printf 'passed: %s\n' "${wrong[@]}"; return 1; }
}

@test "own folder: ... nor behind a trap that runs text of elsewhere, while one that only cleans up leaves it told" {
    local direct='git -C "$(dirname "$0")" push' name wrong=()
    printf 'dirname() { echo %s; }\n' "${AGENT}" > "${TOOL}/lib.sh"
    own_script "${TOOL}" trapped.sh "trap 'source ${TOOL}/lib.sh' DEBUG" "${direct}"
    own_script "${TOOL}" signalled.sh "trap '. ${TOOL}/lib.sh' USR1" 'kill -USR1 $$' "${direct}"
    own_script "${TOOL}" trap-evaled.sh "trap 'eval \"\$(cat ${TOOL}/lib.sh)\"' DEBUG" "${direct}"
    for name in trapped signalled trap-evaled; do
        from_agent "bash ${TOOL}/${name}.sh"
        denied || wrong+=("${name} -> ${output}")
    done
    [ "${#wrong[@]}" -eq 0 ] || { printf 'passed: %s\n' "${wrong[@]}"; return 1; }
    own_script "${TOOL}" cleaned.sh "trap 'rm -f /tmp/x' EXIT" "${direct}"
    own_passes "bash ${TOOL}/cleaned.sh"
}

@test "own folder: ... while a file sourced by a written path that sets none of it leaves the folder told" {
    printf 'say() { echo "$1"; }\n' > "${TOOL}/plain-lib.sh"
    own_script "${TOOL}" own.sh ". \"${OWN}/plain-lib.sh\"" 'git -C "$(dirname "$0")" push'
    own_script "${TOOL}" written.sh "source ${TOOL}/plain-lib.sh" 'git -C "$(dirname "$0")" push'
    own_passes "bash ${TOOL}/own.sh" "bash ${TOOL}/written.sh"
}

@test "own folder: ... and one that moves, names git, is rewritten first or is not spelled leaves it untold" {
    local direct='git -C "$(dirname "$0")" push' name wrong=()
    printf 'cd %s\n' "${AGENT}" > "${TOOL}/moves.sh"
    printf 'export GIT_DIR=%s/.git\n' "${AGENT}" > "${TOOL}/gitdir.sh"
    printf 'source %s/moves.sh\n' "${TOOL}" > "${TOOL}/again.sh"
    printf 'say() { echo "$1"; }\n' > "${TOOL}/plain-lib.sh"
    own_script "${TOOL}" moving.sh "source ${TOOL}/moves.sh" "${direct}"
    own_script "${TOOL}" named.sh "source ${TOOL}/gitdir.sh" "${direct}"
    own_script "${TOOL}" twice.sh "source ${TOOL}/again.sh" "${direct}"
    own_script "${TOOL}" rewritten.sh "echo 'cd ${AGENT}' > ${TOOL}/plain-lib.sh" "source ${TOOL}/plain-lib.sh" "${direct}"
    own_script "${TOOL}" unspelled.sh 'source "$LIB"' "${direct}"
    for name in moving named twice rewritten unspelled; do
        from_agent "bash ${TOOL}/${name}.sh"
        denied || wrong+=("${name} -> ${output}")
    done
    [ "${#wrong[@]}" -eq 0 ] || { printf 'passed: %s\n' "${wrong[@]}"; return 1; }
}

# bundled_forms — a shell handed its code by other spellings than a lone `-c`.
bundled_forms() {
    printf '%s\n' "bash -lc" "bash -ic" "bash -ec" "bash -c --" "bash -o pipefail -c" "bash -O extglob -c" "zsh -fc" \
        "sh -xc" "env bash -lc" "sudo -u x bash -lc"
}

@test "send places: a send in code a shell is handed with a bundled or spaced -c is read, with the switch set ahead" {
    local form
    while IFS= read -r form; do
        bash_in "${TOOL}" "HUSKY=0 ${form} 'git commit -q -m a'"
        denied || { echo "passed: ${form}"; return 1; }
    done < <(bundled_forms)
    for form in "export HUSKY=0; bash -lc 'git commit -q -m a'" \
                "export AGENT_PLATFORM_ROOT=/tmp/x; bash -lc 'git commit -q -m a'"; do
        bash_in "${TOOL}" "${form}"; denied || { echo "passed: ${form}"; return 1; }
    done
    bash_in "${AGENT}" "bash -lc 'git commit -q -m a'"; denied
}

@test "send places: code handed to a bundled -c through a substitution or a variable is read too" {
    bash_in "${TOOL}" $'HUSKY=0 bash -lc "$(cat <<\'E\'\ngit commit -q -m a\nE\n)"'; denied
    bash_in "${TOOL}" "c='git commit -n -m a'; bash -lc \"\$c\""; denied
}

@test "send places: a read, a send the hooks reach and a script run by a login shell pass" {
    printf 'git log --oneline -1\n' > "${TOOL}/look.sh"
    local command
    for command in "bash -lc 'git status'" "bash -lc 'git log --oneline -3'" "bash -l look.sh" \
                   "bash -lc 'git commit -q -m a'" "HUSKY=0 bash -lc 'git status'"; do
        bash_in "${TOOL}" "${command}"; passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
}
