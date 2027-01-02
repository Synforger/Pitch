#!/usr/bin/env bats
# agent-hooks/claude-code/calls/line_writes.py (through calls.read, area-guard.py and outgoing.py)
# — a file a command writes from text it holds, or copies from a source it can name, and then runs,
# is read as the code that runs, with what the file already holds; and the code a shell is fed on
# standard input is read as the shell's code. The last tests hold rows of the program table
# (programs/srm.toml, gcp.toml, gmv.toml, ln.toml) to the judgement the hook gives through them.
#
# A throwaway HOME holds a company folder, a platform root with the tickets folder outside every
# area, and the tool repository the session works in. Nothing a test hands the hook runs.

load ../../_internal/helpers

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"

setup() {
    setup_words
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    TOOL="${H}/repos/tool"
    PLACE="${H}/platform/state/claude-pwa-client/tickets"
    mkdir -p "${H}/org" "${TOOL}/scripts" "${PLACE}" "${GUARD_CONFIG_DIR}"
    git init -q "${TOOL}"
    export HOME="${H}"
    export AREA_GUARD_STATE="${H}/state"
    export AGENT_PLATFORM_ROOT="${H}/platform"
    export GUARD_CORPUS_MAX_AGE=0
    unset CLAUDE_CONFIG_DIR TMUX TMUX_PANE
    printf '%s\n' 'company ~/org' > "${GUARD_CONFIG_DIR}/areas.txt"
    printf '%s\n' 'host:chat.example.com company order' '* outside' > "${GUARD_CONFIG_DIR}/destinations.txt"
}

# judged <passed|denied> <command>... — run the hook on each command at once, each a call of its own.
judged() {
    local want="$1" n=0 command answer waited=() out="${BATS_TEST_TMPDIR}/answers"
    shift
    mkdir -p "${out}"
    for command in "$@"; do
        n=$((n + 1))
        jq -n --arg m "${command}" --arg c "${TOOL}" \
            '{session_id: "s1", tool_name: "Bash", tool_input: {command: $m}, cwd: $c, hook_event_name: "PreToolUse"}' \
            > "${out}/${n}.event"
        hook_entry "${HOOK}" < "${out}/${n}.event" > "${out}/${n}.answer" &
        waited+=($!)
    done
    for n in "${waited[@]}"; do wait "${n}" || return 1; done
    n=0
    for command in "$@"; do
        n=$((n + 1))
        answer=passed
        grep -q '"permissionDecision": "deny"' "${out}/${n}.answer" && answer=denied
        [ "${answer}" = "${want}" ] || { echo "not ${want}: ${command}"; cat "${out}/${n}.answer"; return 1; }
    done
}

# reason_of <command> — the reason the hook gives for one command.
reason_of() {
    jq -n --arg m "$1" --arg c "${TOOL}" \
        '{session_id: "s1", tool_name: "Bash", tool_input: {command: $m}, cwd: $c, hook_event_name: "PreToolUse"}' \
        | hook_entry "${HOOK}"
}
says() { [[ "$1" == *"$2"* ]] || { echo "$1"; return 1; }; }

# script <path> <text> — write a file of code (the path relative to the tool repository).
script() { mkdir -p "$(dirname "${TOOL}/$1")"; printf '%s\n' "$2" > "${TOOL}/$1"; }

NL=$'\n'
# What code that moves a ticket away does, and what code that only writes a note does.
TICKET_CODE="from pathlib import Path
(Path.home() / 'platform/state/claude-pwa-client/tickets' / 't-1.jsonl').unlink()"
ONE_LINE="${TICKET_CODE//$'\n'/;}"
HARMLESS_CODE="print('harmless')"
TICKET_REASON='the client alone writes a ticket'

# --- a file written and run in one command ------------------------------------------------------

@test "written files: text written into a file that the command then runs is read as that code" {
    judged denied \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}python3 fix.py" \
        "cat > fix.py <<EOF${NL}${TICKET_CODE}${NL}EOF${NL}python3 fix.py" \
        "cat <<'EOF' > fix.py${NL}${TICKET_CODE}${NL}EOF${NL}python3 fix.py" \
        "tee fix.py <<'EOF' > /dev/null${NL}${TICKET_CODE}${NL}EOF${NL}python3 fix.py" \
        "cat > ${TOOL}/fix.py <<'EOF' && python3 ${TOOL}/fix.py${NL}${TICKET_CODE}${NL}EOF" \
        "cat > fix.py <<-'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}python3 fix.py" \
        "cat > fix.py <<< \"${ONE_LINE}\"; python3 fix.py" \
        "echo \"${ONE_LINE}\" > fix.py && python3 fix.py" \
        "printf '%s\n' \"${ONE_LINE}\" > fix.py; python3 fix.py" \
        "printf \"${ONE_LINE}\n\" >> fix.py; python3 fix.py" \
        "echo \"${ONE_LINE}\" | tee fix.py; python3 fix.py"
    says "$(reason_of "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}python3 fix.py")" "${TICKET_REASON}"
}

@test "written files: a file written under one spelling and run under another in case or in Unicode form is the same file" {
    judged denied \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}python3 FIX.PY" \
        "cat > Fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}python3 fix.py" \
        "cat > scripts/fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}python3 Scripts/fix.py" \
        "cat > run.sh <<'EOF'${NL}echo x >> ${PLACE}/a.jsonl${NL}EOF${NL}bash RUN.SH" \
        "cat > run.sh <<'EOF'${NL}echo x >> ${PLACE}/a.jsonl${NL}EOF${NL}chmod +x run.sh${NL}./Run.sh" \
        "cat > ぶ.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}python3 ぶ.py" \
        "cat > ぶ.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}python3 ぶ.py" \
        "cp /dev/null Copy.py; cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}cp fix.py Copy.py && python3 COPY.PY"
    # another name is another file, in whatever case
    judged passed "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}python3 FIXED.PY"
}

@test "written files: a written file run by its path or by a shell is read, by its own #! line when it has one" {
    judged denied \
        "cat > run.sh <<'EOF'${NL}echo x >> ${PLACE}/a.jsonl${NL}EOF${NL}bash run.sh" \
        "cat > run.sh <<'EOF'${NL}echo x >> ${PLACE}/a.jsonl${NL}EOF${NL}chmod +x run.sh${NL}./run.sh" \
        "cat > run.py <<'EOF'${NL}#!/usr/bin/env python3${NL}${TICKET_CODE}${NL}EOF${NL}chmod +x run.py && ./run.py" \
        "cat > run.sh <<'EOF'${NL}echo x >> ${PLACE}/a.jsonl${NL}EOF${NL}source run.sh"
}

@test "written files: a file a shell is handed through <( ) is read as the code it runs, as a piped one is" {
    script job.sh "echo x >> ${PLACE}/a.jsonl"
    script skip.sh "git push --no-verify"
    script post.sh "curl -d hi https://chat.example.com/x"
    judged denied \
        "cat post.sh | bash" "bash <(cat post.sh)" "source <(cat post.sh)" \
        "bash <(cat job.sh)" "sh <(cat job.sh)" "zsh <(cat job.sh)" "source <(cat job.sh)" ". <(cat job.sh)" \
        "bash -x <(cat job.sh) a b" "bash -- <(cat job.sh)" "A=1 sudo bash <(cat job.sh)" \
        "/bin/bash <(cat job.sh) > out.log" "bash <(cat job.sh) < in.txt" "bash <(cd scripts && cat ../job.sh)" \
        "bash -c 'bash <(cat job.sh)'" "x=\$(bash <(cat job.sh))" "(bash <(cat job.sh))" "bash <(cat job.sh) | wc -l" \
        "bash <(echo 'echo x >> ${PLACE}/a.jsonl')" "bash <(cat skip.sh)" "source <(cat skip.sh) && echo done" \
        "bash <(cat job.sh) # run it" "bash <(cat job.sh) # run it${NL}echo done" \
        "(cd scripts; bash <(cat ../job.sh); cd /)" "(cd scripts; bash <(cat ../job.sh))" \
        "cd scripts && bash <(cat ../job.sh) && cd /" "if true; then bash <(cat job.sh); fi" \
        "run() { bash <(cat job.sh); }; run"
}

@test "written files: ... and a <( ) that no shell runs as its script is read as before" {
    script job.sh "echo x >> ${PLACE}/a.jsonl"
    script ok.sh "echo hi"
    judged passed \
        "bash <(cat ok.sh)" "source <(cat ok.sh)" "diff <(cat job.sh) <(cat ok.sh)" "cat <(cat job.sh)" \
        "wc -l <(cat job.sh)" "bash ok.sh <(cat job.sh)" "echo 'bash <(cat job.sh)'" "source <(kubectl completion bash)"
}

@test "written files: the file is the one in the folder the command stands in when it writes and when it runs" {
    judged denied \
        "cd scripts && cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}python3 fix.py" \
        "cat > scripts/fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}cd scripts && python3 fix.py" \
        "cd scripts; cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}cd ..; python3 scripts/fix.py" \
        "F=scripts/fix.py; cat > \$F <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}python3 \$F" \
        "(cd scripts && cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}); python3 scripts/fix.py" \
        "(cd scripts && echo \"${ONE_LINE}\" > fix.py); python3 scripts/fix.py" \
        "(cd scripts; echo \"${ONE_LINE}\" > fix.py) && python3 scripts/fix.py"
    # a file written in another folder than the one run is not the one that runs
    judged passed "cd scripts && cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}cd .. && python3 fix.py"
}

# --- a file that is already there ---------------------------------------------------------------

@test "written files: the text a file holds and the text written over it, or added to it, are both read" {
    script fix.py "${HARMLESS_CODE}"
    judged denied \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}python3 fix.py" \
        "cat >> fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}python3 fix.py"
    script fix.py "${TICKET_CODE}"
    # the write may fail, and then the old file runs
    judged denied \
        "cat > fix.py <<'EOF'${NL}${HARMLESS_CODE}${NL}EOF${NL}python3 fix.py" \
        "echo \"${HARMLESS_CODE}\" >> fix.py; python3 fix.py"
}

@test "written files: a text added to a file run by its path leaves the file read by the #! line it holds" {
    script fix.py "#!/usr/bin/env python3${NL}${TICKET_CODE}"
    chmod +x "${TOOL}/fix.py"
    judged denied \
        "echo '# note' >> fix.py && ./fix.py" \
        "printf '\\nprint(2)\\n' >> fix.py; ./fix.py"
}

# --- what the command adds opens nothing ----------------------------------------------------------

@test "written files: a text added to a file leaves what the disk holds refused, whatever the added text makes of it" {
    git -C "${TOOL}" remote add origin git@github.com:synforger/fixture-repo.git
    script fix.py "#!/usr/bin/env python3${NL}${TICKET_CODE}"
    chmod +x "${TOOL}/fix.py"
    script skip.py "import subprocess${NL}subprocess.run(['git', 'push', '--no-verify'])"
    script run.sh "echo x >> ${PLACE}/a.jsonl"
    judged denied \
        "echo ')' >> skip.py; python3 skip.py" \
        "echo \"'\" >> run.sh; bash run.sh" \
        "printf '#!/bin/sh\\n' >> fix.py; ./fix.py"
}

@test "written files: a file only the operator writes, handed to code the command line holds, is refused" {
    local orders="${GUARD_CONFIG_DIR}/orders.txt"
    : > "${orders}"
    judged denied \
        "bash -s ${orders} <<'EOF'${NL}some-tool \"\$1\"${NL}EOF" \
        "echo 'some-tool \"\$1\"' > f.sh; bash f.sh ${orders}" \
        "echo 'some-tool \"\$1\"' | bash -s -- ${orders}"
}

# --- what stays as it was -----------------------------------------------------------------------

@test "written files: a file written with harmless code and run passes, and so does one that is only written" {
    judged passed \
        "cat > job.py <<'EOF'${NL}${HARMLESS_CODE}${NL}EOF${NL}python3 job.py" \
        "cat > job.sh <<'EOF'${NL}echo hello > out.txt${NL}EOF${NL}bash job.sh" \
        "echo \"${HARMLESS_CODE}\" > job.py && python3 job.py" \
        "printf '%s\n' \"${HARMLESS_CODE}\" > job.py; python3 job.py" \
        "cat > note.md <<'EOF'${NL}${TICKET_CODE}${NL}EOF" \
        "cat > note.md <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}python3 other.py" \
        "python3 job.py; cat > job.py <<'EOF'${NL}${HARMLESS_CODE}${NL}EOF"
}

@test "written files: a file written by a download or an edit in place is judged by what it holds on disk, as before" {
    script job.py "${HARMLESS_CODE}"
    judged passed \
        "sed -i '' 's/a/b/' job.py && python3 job.py" \
        "curl -o job.py http://localhost:1/x; python3 job.py" \
        "wget -O job.py http://localhost:1/x && python3 job.py"
}

@test "written files: what a substitution in a written text will print is not read" {
    judged passed "cat > job.py <<EOF${NL}\$(cat other.py)${NL}EOF${NL}python3 job.py"
}

@test "written files: a written file that sends to a declared host or writes the guard's settings is refused" {
    judged denied \
        "cat > post.sh <<'EOF'${NL}curl -d x https://chat.example.com/api${NL}EOF${NL}bash post.sh" \
        "cat > post.py <<'EOF'${NL}import urllib.request${NL}urllib.request.urlopen('https://chat.example.com/api', data=b'x')${NL}EOF${NL}python3 post.py" \
        "cat > set.sh <<'EOF'${NL}echo '* outside' >> ${GUARD_CONFIG_DIR}/destinations.txt${NL}EOF${NL}bash set.sh"
    says "$(reason_of "cat > post.sh <<'EOF'${NL}curl -d x https://chat.example.com/api${NL}EOF${NL}bash post.sh")" "chat.example.com"
    says "$(reason_of "cat > set.sh <<'EOF'${NL}echo '* outside' >> ${GUARD_CONFIG_DIR}/destinations.txt${NL}EOF${NL}bash set.sh")" "the guard's settings"
}

# --- a copy ------------------------------------------------------------------------------------

@test "written files: a file copied or moved from a source the line can name is read as the source's content" {
    script src.py "${TICKET_CODE}"
    script harmless.py "${HARMLESS_CODE}"
    judged denied \
        "cp src.py fix.py && python3 fix.py" "cp -p src.py fix.py; python3 fix.py" \
        "cp ${TOOL}/src.py scripts/ && python3 scripts/src.py" "cp src.py scripts && python3 scripts/src.py" \
        "cp src.py scripts/ && cd scripts && python3 src.py" "mv src.py fix.py; python3 fix.py" \
        "install -m 755 src.py run.py && python3 run.py"
    judged passed \
        "cp harmless.py fix.py && python3 fix.py" \
        "cp harmless.py fix.py; python3 fix.py; cp src.py other.py"
}

@test "written files: a copy of a file the command writes first, or of one it copies, is read through" {
    script harmless.py "${HARMLESS_CODE}"
    script src.py "${TICKET_CODE}"
    judged denied \
        "cat > a.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}cp a.py b.py && python3 b.py" \
        "cat > a.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}cp a.py b.py && cp b.py c.py && python3 c.py" \
        "cp harmless.py fix.py; cp src.py fix.py; python3 fix.py"
}

@test "written files: a copy whose source the line cannot name is read as the file is on disk" {
    script src.py "${TICKET_CODE}"
    script fix.py "${HARMLESS_CODE}"
    judged passed \
        "cp \$(echo src.py) fix.py && python3 fix.py" "cp src.* fix.py && python3 fix.py" \
        "cp missing.py fix.py && python3 fix.py"
}

@test "written files: a script or a shell's code that copies a file and runs the copy is judged by the source" {
    script src.py "${TICKET_CODE}"
    script harmless.py "${HARMLESS_CODE}"
    script fix.py "${HARMLESS_CODE}"
    script bad.sh "cp src.py fix.py${NL}python3 fix.py"
    script placed.sh 'here="$(cd "$(dirname "$0")" && pwd)"'"${NL}"'cp src.py fix.py'"${NL}"'python3 "$here/fix.py"'
    script outer.sh "cp src.py fix.py${NL}bash inner.sh"
    script inner.sh "python3 fix.py"
    script good.sh "cp harmless.py fix.py${NL}python3 fix.py"
    script kept.sh "cp src.py other.py"
    judged denied \
        "bash bad.sh" "bash placed.sh" "source bad.sh" "bash outer.sh" \
        "bash -c 'cp src.py fix.py && python3 fix.py'" \
        "bash <<'EOF'${NL}cp src.py fix.py${NL}python3 fix.py${NL}EOF"
    judged passed "bash good.sh" "bash kept.sh" "bash inner.sh"
}

@test "written files: a copy is followed past the words in front of a shell, its options, eval and the words handed on" {
    script src.py "${TICKET_CODE}"
    script harmless.py "${HARMLESS_CODE}"
    script fix.py "${HARMLESS_CODE}"
    script bad.sh "cp src.py fix.py${NL}python3 fix.py"
    script arg.sh 'cp "$1" fix.py'"${NL}"'python3 fix.py'
    script mid.sh 'bash bad.sh "$1"'"${NL}"'bash bad.sh "$1"'
    judged denied \
        "timeout 60 bash bad.sh" "env A=1 bash bad.sh" "nice -n 19 bash bad.sh" "bash -o pipefail bad.sh" \
        "bash -o pipefail -c 'cp src.py fix.py && python3 fix.py'" "eval 'cp src.py fix.py && python3 fix.py'" \
        "bash arg.sh src.py" "bash mid.sh x"
    judged passed "bash arg.sh harmless.py" "timeout 60 bash arg.sh harmless.py"
}

@test "written files: a file a command prints from, whatever prints it, is read as the source's content where it is put" {
    script src.py "${TICKET_CODE}"
    script harmless.py "${HARMLESS_CODE}"
    local run="python3 fix.py" form forms=() in_script=()
    for form in 'cat < src.py > fix.py' 'cat src.py | tee fix.py >/dev/null' 'tee fix.py < src.py >/dev/null' \
            'head -n 500 src.py > fix.py' 'tail -n +1 src.py > fix.py' 'sed -n p src.py > fix.py' '{ cat src.py; } > fix.py' \
            '( cat src.py ) > fix.py' '{ cat; } < src.py > fix.py' 'cat src.py | sed -n p | tee fix.py >/dev/null' \
            'grep "" src.py > fix.py' 'awk 1 src.py > fix.py' "tr -d x < src.py > fix.py" 'sort -o fix.py src.py' \
            'dd if=src.py of=fix.py' 'dd < src.py > fix.py' 'cp /dev/stdin fix.py < src.py' 'head src.py 2>/dev/null > fix.py' \
            'cat src.py 2>/dev/null | tee fix.py >/dev/null' 'cat src.py 2>err.log | tee fix.py >/dev/null' \
            'grep of= src.py | tee fix.py >/dev/null' 'echo x | cat < src.py > fix.py'; do
        forms+=("${form} && ${run}")
        script "made$((${#forms[@]})).sh" "${form}${NL}${run}"
        in_script+=("bash made$((${#forms[@]})).sh")
    done
    judged denied "${forms[@]}"
    judged denied "${in_script[@]}"
    judged passed \
        "cat harmless.py > fix.py && ${run}" "head -n 5 harmless.py > fix.py && ${run}" \
        "cat harmless.py | tee fix.py >/dev/null && ${run}" "dd if=harmless.py of=fix.py && ${run}" \
        "head -n 500 src.py > fix.py" "head -n 500 src.py > fix.py && python3 harmless.py" \
        "head src.py > /dev/null && python3 harmless.py" "wc -l src.py > fix.py && python3 harmless.py"
}

# sends_keep_the_gate <writer>... — none.txt is written by it, and the send of the line keeps the gate.
sends_keep_the_gate() {
    script ok.py "${HARMLESS_CODE}"
    script clean.txt "plain words"
    local send="cp none.txt clean.txt && ssh build.example.com 'cat > x' < clean.txt" writer
    for writer in "$@"; do
        says "$(reason_of "${writer}; ${send}")" send_gate.py || { echo "${writer}"; return 1; }
    done
}

@test "written files: a file that gets more than its named sources hold is not told by them, so a send of it keeps the gate" {
    sends_keep_the_gate 'curl -s https://example.com/a | sort -o none.txt - ok.py' \
        'sort -o none.txt ok.py'
}

@test "written files: ... also where dd or a cat of a pipe and a file writes it" {
    sends_keep_the_gate 'dd if=ok.py of=none.txt' \
        'curl -s https://example.com/a | cat - ok.py > none.txt'
}

@test "written files: ... also where cat or cp takes it from the standard input" {
    sends_keep_the_gate 'curl -s https://example.com/a | cat /dev/stdin > none.txt' \
        'curl -s https://example.com/a | cp /dev/stdin none.txt' \
        'cp /dev/stdin none.txt < ok.py'
}

@test "written files: a run file named through \$PWD or \$(pwd) is the one in the folder the command stands in" {
    script sub/src.py "${TICKET_CODE}"
    script sub/ok.py "${HARMLESS_CODE}"
    local form forms=()
    for form in 'python3 "$PWD/src.py"' 'python3 "${PWD}/src.py"' 'python3 "$(pwd)/src.py"' \
            'python3 "$(pwd -P)/src.py"' 'python3 "`pwd`/src.py"'; do
        forms+=("cd sub && ${form}")
    done
    for form in 'here="$(pwd)"; python3 "$here/src.py"' 'here=$(pwd -P); python3 "$here/src.py"' \
            'here="$PWD"; python3 "$here/src.py"'; do
        forms+=("cd sub; ${form}")
    done
    script typed.sh 'cd sub && python3 "$PWD/src.py"'
    judged denied "${forms[@]}" "bash typed.sh"
    judged passed 'cd sub && python3 "$PWD/ok.py"' \
        'cd sub && PWD=/nowhere && python3 "$PWD/src.py"' 'python3 "$PWD/src.py"'
}

@test "written files: what a script writes by the words it is handed, a loop's values or its own folder is read as it runs" {
    script src.py "${TICKET_CODE}"
    script harmless.py "${HARMLESS_CODE}"
    script arg.sh 'cp "$1" fix.py'"${NL}"'python3 fix.py'
    # the `()` of the body is code of another language, and no function of the shell
    script wr.sh "cat > \"\$1\" <<'CODE_END'${NL}print()${NL}${TICKET_CODE}${NL}CODE_END${NL}python3 \"\$1\""
    script here.sh 'here="$(cd "$(dirname "$0")" && pwd)"'"${NL}"'cp src.py "$here/fix.py"'"${NL}"'python3 fix.py'
    judged denied \
        "bash -c 'cp \"\$1\" fix.py; python3 fix.py' _ src.py" "bash wr.sh fix.py" \
        'for f in "src.py"; do bash arg.sh "$f"; done' 'for f in harmless.py src.py; do bash arg.sh "$f"; done' \
        "bash here.sh"
    judged passed \
        "bash -c 'cp \"\$1\" fix.py; python3 fix.py' _ harmless.py" 'for f in "harmless.py"; do bash arg.sh "$f"; done' \
        "bash arg.sh harmless.py"
}

@test "written files: a run file a script names through its own variables is read as the one written out" {
    script lab/src.py "${TICKET_CODE}"
    script lab/ok.py "${HARMLESS_CODE}"
    script lab/src.sh "python3 ${TOOL}/lab/src.py"
    local set="F=${TOOL}/lab" body n=0 runs=()
    for body in "${set}; python3 \"\$F/src.py\"" "export ${set}${NL}python3 \"\$F/src.py\"" "${set}; python3 \${F}/src.py" \
            "F=${TOOL}/lab/src.py; python3 \"\$F\"" "A=${TOOL}/lab; B=\"\$A\"; python3 \"\$B/src.py\"" \
            "cd lab; here=\"\$(pwd)\"; python3 \"\$here/src.py\"" "${set}; bash -e \"\$F/src.sh\"" \
            "${set}; source \"\$F/src.sh\"" "${set}${NL}if true; then python3 \"\$F/src.py\"; fi" \
            "${set}${NL}go() { python3 \"\$F/src.py\"; }${NL}go"; do
        script "run$((n += 1)).sh" "${body}"
        runs+=("bash run${n}.sh")
    done
    script good.sh "${set}; python3 \"\$F/ok.py\""
    judged denied "${runs[@]}"
    judged passed "bash good.sh"
}

# What code that sends to the declared company host does.
SEND_CODE="import urllib.request
urllib.request.urlopen('https://chat.example.com/api', data=b'x')"

@test "written files: ... and the same for code that sends, which the write reading does not see" {
    script lab/src.py "${SEND_CODE}"
    script lab/ok.py "${HARMLESS_CODE}"
    script lab/src.sh "python3 ${TOOL}/lab/src.py"
    local set="F=${TOOL}/lab" body n=0 runs=()
    for body in "${set}; python3 \"\$F/src.py\"" "export ${set}${NL}python3 \"\$F/src.py\"" "${set}; python3 \${F}/src.py" \
            "F=${TOOL}/lab/src.py; python3 \"\$F\"" "A=${TOOL}/lab; B=\"\$A\"; python3 \"\$B/src.py\"" \
            "cd lab; here=\"\$(pwd)\"; python3 \"\$here/src.py\"" "${set}; bash -e \"\$F/src.sh\"" \
            "${set}; source \"\$F/src.sh\"" "${set}${NL}if true; then python3 \"\$F/src.py\"; fi" \
            "${set}${NL}go() { python3 \"\$F/src.py\"; }${NL}go"; do
        script "run$((n += 1)).sh" "${body}"
        runs+=("bash run${n}.sh")
    done
    script good.sh "${set}; python3 \"\$F/ok.py\""
    judged denied "${runs[@]}"
    judged passed "bash good.sh"
}

@test "written files: a file whose name the line does not settle is read by its spelling where the line runs it" {
    script src.py "${SEND_CODE}"
    script harmless.py "${HARMLESS_CODE}"
    local name='F=$(date +%s).py' heredoc="cat > \"\$F\" <<'EOF'${NL}${SEND_CODE}${NL}EOF" form forms=()
    for form in "${name}; ${heredoc}${NL}python3 \"\$F\"" "${name}; cp src.py \"\$F\" && python3 \"\$F\"" \
            "${name}; cat src.py | tee \"\$F\" >/dev/null; python3 \"\${F}\"" "${name}; { cat src.py; } > \"\$F\"; python3 \"\$F\"" \
            'F=$(mktemp); cp src.py "$F"; cd scripts; python3 "$F"' "${name}; cp src.py \"\$F.py\" && python3 \"\$F.py\"" \
            "${name}; ${heredoc}${NL}read F; python3 \"\$F\"" \
            'D=$(mktemp -d); cp src.py "$D/run.py" && python3 "$D/run.py"'; do
        forms+=("${form}")
    done
    script typed.sh "${forms[0]}"
    judged denied "${forms[@]}" "bash typed.sh"
    judged passed "${name}; cp harmless.py \"\$F\" && python3 \"\$F\"" "${name}; ${heredoc}" "${name}; ${heredoc}${NL}python3 \"\$G\"" \
        'D=$(mktemp -d); cp harmless.py "$D/run.py" && python3 "$D/run.py"'
}

# files_for_names: the source and the harmless file the scripts below run.
files_for_names() {
    script pkg/src.py "${SEND_CODE}"
    script pkg/note.py "${HARMLESS_CODE}"
}

@test "written files: a run name a script leaves unsettled is read as each spelled file that fits it, however it sets the folder" {
    files_for_names
    local lab="${TOOL}/pkg" body n=0 runs=()
    for body in "declare F=${lab}${NL}python3 \"\$F/src.py\"" "go() { local F=${lab}; python3 \"\$F/src.py\"; }${NL}go" \
            "F=${TOOL}/none${NL}F=${lab}${NL}python3 \"\$F/src.py\"" "F=\"\${1:-${lab}}\"${NL}python3 \"\$F/src.py\"" \
            'for F in pkg; do python3 "$F/src.py"; done' 'for F in none pkg; do python3 "$F/src.py"; done' \
            "case x in x) F=${lab};; esac${NL}python3 \"\$F/src.py\""; do
        script "run$((n += 1)).sh" "${body}"
        runs+=("bash run${n}.sh")
    done
    script good.sh "declare F=${lab}${NL}python3 \"\$F/note.py\""
    script gone.sh "F=${TOOL}/none${NL}python3 \"\$F/src.py\""
    judged denied "${runs[@]}"
    judged passed "bash good.sh" "bash gone.sh"
}

@test "written files: a guessed file is one its origin does not hold and that does not write the name itself" {
    script a.sh 'bash "$LAND"'
    script b.sh 'echo b'
    script c.sh 'echo c'
    git -C "${TOOL}" -c core.hooksPath=/dev/null add c.sh
    git -C "${TOOL}" -c core.hooksPath=/dev/null -c user.email="${ALLOWED_EMAIL}" -c user.name=Fixture \
        -c commit.gpgsign=false commit -qm scripts
    git -C "${TOOL}" update-ref refs/remotes/origin/develop HEAD
    run python3 - "${HOOK%/*}" "${TOOL}" <<'PY'
import sys

sys.path[:0] = [sys.argv[1], f"{sys.argv[1]}/../../_common"]
import cdpath
from calls import spelled_files

cdpath.judging("bash a.sh b.sh c.sh")
print([path.rsplit("/", 1)[1] for path in spelled_files.fitting("$LAND", "shell", sys.argv[2])])
PY
    [ "${output}" = "['b.sh']" ] || { echo "${output}"; return 1; }
}

# an_agent_script — an agent's repository with no origin, whose tool runs a file by a name that is guessed at, as
# a script outside its tools does; both committed.
an_agent_script() {
    AGENT="${H}/platform/agents/helper"
    script pkg/src.py "${SEND_CODE}"
    mkdir -p "${AGENT}/.tooling" "${AGENT}/notes"
    printf 'declare F=%s\npython3 "$F/src.py"\n' "${TOOL}/pkg" | tee "${AGENT}/.tooling/go.sh" "${AGENT}/notes/go.sh" > /dev/null
    git init -q "${AGENT}"
    git -C "${AGENT}" -c core.hooksPath=/dev/null add .tooling notes
    git -C "${AGENT}" -c core.hooksPath=/dev/null -c user.email="${ALLOWED_EMAIL}" -c user.name=Fixture \
        -c commit.gpgsign=false commit -qm scripts
}

@test "written files: a script of an agent's tools as committed is not guessed from" {
    an_agent_script
    judged passed "bash ${AGENT}/.tooling/go.sh"
}

@test "written files: ... the same script changed and not committed is guessed from" {
    an_agent_script
    printf ': changed\n' >> "${AGENT}/.tooling/go.sh"
    judged denied "bash ${AGENT}/.tooling/go.sh"
}

@test "written files: ... and a committed script of an agent's folder outside its tools is guessed from" {
    an_agent_script
    judged denied "bash ${AGENT}/notes/go.sh"
}

# --- code a shell is fed on standard input ---------------------------------------------------------

@test "written files: a heredoc, a here-string or a text piped into a shell is read as the shell's code" {
    judged denied \
        "bash <<'EOF'${NL}echo x >> ${PLACE}/a.jsonl${NL}EOF" \
        "bash -s <<EOF${NL}echo x >> ${PLACE}/a.jsonl${NL}EOF" \
        "sh - <<'EOF'${NL}rm ${PLACE}/a.jsonl${NL}EOF" \
        "bash <<< 'echo x >> ${PLACE}/a.jsonl'" \
        "cat <<'EOF' | bash${NL}echo x >> ${PLACE}/a.jsonl${NL}EOF" \
        "echo 'echo x >> ${PLACE}/a.jsonl' | zsh" \
        "printf '%s\\n' 'echo x >> ${PLACE}/a.jsonl' | bash" \
        "cd scripts && bash <<'EOF'${NL}echo x >> ${PLACE}/a.jsonl${NL}EOF"
}

@test "written files: the shell's code fed on standard input is judged for what it sends and writes" {
    judged denied \
        "bash <<'EOF'${NL}curl -d x https://chat.example.com/api${NL}EOF" \
        "bash <<'EOF'${NL}echo '* outside' >> ${GUARD_CONFIG_DIR}/destinations.txt${NL}EOF"
    says "$(reason_of "bash <<'EOF'${NL}curl -d x https://chat.example.com/api${NL}EOF")" "chat.example.com"
    says "$(reason_of "bash <<'EOF'${NL}echo '* outside' >> ${GUARD_CONFIG_DIR}/destinations.txt${NL}EOF")" "the guard's settings"
}

@test "written files: the words after a shell's -s are the fed code's arguments, past its options and --" {
    local orders="${GUARD_CONFIG_DIR}/orders.txt"
    : > "${orders}"
    judged denied \
        "bash -s -- ${orders} <<'EOF'${NL}rm \"\$1\"${NL}EOF" \
        "bash -s -x -- ${orders} <<'EOF'${NL}rm \"\$1\"${NL}EOF" \
        "echo 'rm \"\$1\"' | bash -s -- ${orders}"
}

@test "written files: a shell fed code that only writes beside the tool passes as before" {
    judged passed \
        "bash <<'EOF'${NL}echo hello > out.txt${NL}EOF" \
        "cat <<'EOF' | bash${NL}ls${NL}EOF" \
        "echo ls | bash" \
        "cat <<'EOF' > note.md${NL}echo x >> ${PLACE}/a.jsonl${NL}EOF" \
        "bash <<'EOF' > log.txt${NL}git status${NL}EOF"
}

@test "written files: gcp, gmv, ln and ln -s put a written file under another name, and what runs is the text written" {
    local tool
    for tool in "cp" "gcp" "mv" "gmv" "ln"; do
        judged denied \
            "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}${tool} fix.py copy.py && python3 copy.py" \
            "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}${tool} fix.py scripts/ && python3 scripts/fix.py" \
            "echo \"${ONE_LINE}\" > fix.py; ${tool} fix.py copy.py; python3 copy.py" || return 1
    done
    # a symbolic link's source is read from the link's folder: a file beside the link is named as it is
    for tool in "ln -s" "ln -sf"; do
        judged denied \
            "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}${tool} fix.py copy.py && python3 copy.py" \
            "echo \"${ONE_LINE}\" > fix.py; ${tool} fix.py copy.py; python3 copy.py" || return 1
    done
}

@test "written files: gcp, gmv, ln and ln -s of text that holds nothing harmful, or with nothing run, pass" {
    judged passed \
        "cat > fix.py <<'EOF'${NL}${HARMLESS_CODE}${NL}EOF${NL}gcp fix.py copy.py && python3 copy.py" \
        "cat > fix.py <<'EOF'${NL}${HARMLESS_CODE}${NL}EOF${NL}ln -s fix.py copy.py && python3 copy.py" \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}ln fix.py copy.py" \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}ln -s fix.py copy.py" \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}gcp fix.py copy.py" \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}gmv fix.py copy.py"
}

@test "written files: a symbolic link's relative source is read from the folder the link stands in" {
    judged denied \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}mkdir sub; ln -s ../fix.py sub/link.py && python3 sub/link.py" \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}ln -sf ../fix.py scripts/link.py && python3 scripts/link.py" \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}ln --symbolic ../fix.py scripts/link.py && python3 scripts/link.py" \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}ln -s ../fix.py scripts/ && python3 scripts/fix.py" \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}ln -s -t scripts ../fix.py && python3 scripts/fix.py" \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}ln -s --target-directory=scripts ../fix.py && python3 scripts/fix.py" \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}ln --sy ../fix.py scripts/link.py && python3 scripts/link.py" \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}ln --symb --target=scripts ../fix.py && python3 scripts/fix.py" \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}gln -s ../fix.py scripts/link.py && python3 scripts/link.py" \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}cd scripts && ln -s ../fix.py link.py && python3 link.py"
}

@test "written files: a symbolic link's source is not read as the file of the same name beside where the command stands" {
    # ${TOOL}/../fix.py is where the command stands, one folder up: harmless. The link's ../fix.py is ${TOOL}/fix.py.
    script "../fix.py" "${HARMLESS_CODE}"
    judged denied \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}ln -s ../fix.py scripts/link.py && python3 scripts/link.py" \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}ln -s -t scripts ../fix.py && python3 scripts/fix.py"
}

@test "written files: a hard link, and a symbolic link to a source with no path, are read from where the command stands" {
    script "../fix.py" "${TICKET_CODE}"
    judged denied \
        "ln ../fix.py scripts/link.py && python3 scripts/link.py" \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}ln fix.py scripts/link.py && python3 scripts/link.py" \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}ln -s ${TOOL}/fix.py scripts/link.py && python3 scripts/link.py"
    # the system resolves this link's ../fix.py to ${TOOL}/fix.py, which holds nothing
    judged passed "ln -s ../fix.py scripts/link.py && python3 scripts/link.py"
}

@test "written files: GNU ln -r reads a symbolic link's source from where the command stands, as gln and ln of Linux do" {
    judged denied \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}ln -sr fix.py scripts/link.py && python3 scripts/link.py" \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}ln -s -r fix.py scripts/link.py && python3 scripts/link.py" \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}ln -srf fix.py scripts/link.py && python3 scripts/link.py" \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}ln --symbolic --relative fix.py scripts/link.py && python3 scripts/link.py" \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}ln -sr fix.py scripts/ && python3 scripts/fix.py" \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}ln -sr -t scripts fix.py && python3 scripts/fix.py" \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}gln -sr fix.py scripts/link.py && python3 scripts/link.py" \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}gln -s fix.py copy.py && python3 copy.py" \
        "echo \"${ONE_LINE}\" > fix.py; ln -sr fix.py scripts/link.py; python3 scripts/link.py"
    judged passed \
        "cat > fix.py <<'EOF'${NL}${HARMLESS_CODE}${NL}EOF${NL}ln -sr fix.py scripts/link.py && python3 scripts/link.py" \
        "cat > fix.py <<'EOF'${NL}${TICKET_CODE}${NL}EOF${NL}ln -sr fix.py scripts/link.py" \
        "cat > fix.py <<'EOF'${NL}${HARMLESS_CODE}${NL}EOF${NL}gln -sr fix.py scripts/link.py && python3 scripts/link.py"
}

@test "written files: a symbolic link made with -r is still read from the folder the link stands in, so what stopped before still stops" {
    script "scripts/fix.py" "${TICKET_CODE}"
    judged denied \
        "ln -sr fix.py scripts/link.py && python3 scripts/link.py" \
        "ln -sr -t scripts fix.py && python3 scripts/fix.py" \
        "ln -s fix.py scripts/link.py && python3 scripts/link.py"
}

@test "written files: gcp walks a folder with -r as cp does" {
    # the home folder holds the company: a recursive copy of it reads every file under it
    export GUARD_WORK_FOLDER="${TOOL}"
    mkdir -p "${H}/org/clients"
    : > "${H}/org/clients/memo.md"
    judged denied \
        "cd ${H} && cp -r . x" "cd ${H} && gcp -r . x" "cd ${H} && gcp -R . x" "cd ${H} && gcp --recursive . x"
    judged passed "cd scripts && gcp -r . ../x" "gcp -r scripts x" "gmv scripts/a.py x"
}

# --- a program the table names as one that removes files ---------------------------------------------

@test "written files: srm takes away what rm does, by every operand it is given" {
    mkdir -p "${H}/.claude/projects"
    : > "${PLACE}/a.jsonl"
    judged denied \
        "rm ${PLACE}/a.jsonl" \
        "srm ${PLACE}/a.jsonl" \
        "srm -f ${PLACE}/a.jsonl" \
        "srm scripts/fix.py ${PLACE}/a.jsonl" \
        "rm -rf ~/.claude/projects" \
        "srm -rf ~/.claude/projects"
    judged passed "srm -rf scripts" "srm scripts/fix.py"
}

@test "written files: a file made by cat from a file it names is read as that file, as a copy is" {
    script src.py "${TICKET_CODE}"
    script note.py "${HARMLESS_CODE}"
    judged denied \
        "cp src.py made.py && python3 made.py" \
        "cat src.py > made.py && python3 made.py" \
        "cat note.py src.py > made.py; python3 made.py" \
        "cat ${TOOL}/src.py >> made.py && python3 made.py"
    judged passed \
        "cat note.py > made.py && python3 made.py" \
        "cat src.py > made.txt && python3 note.py"
}

@test "written files: a file made by ditto, rsync, perl -pe or ruby -pe is read as the file it was made from" {
    script src.py "${TICKET_CODE}"
    script note.py "${HARMLESS_CODE}"
    judged denied \
        "ditto src.py made.py && python3 made.py" \
        "rsync src.py made.py && python3 made.py" \
        "rsync -a --exclude old src.py made.py && python3 made.py" \
        "ditto src.py scripts/ && python3 scripts/src.py" \
        "perl -pe '' src.py > made.py && python3 made.py" \
        "ruby -pe '' src.py > made.py && python3 made.py" \
        "perl -l -ne 'print' src.py > made.py && python3 made.py" \
        "ruby -n -e 'puts \$_' src.py | tee made.py >/dev/null && python3 made.py" \
        "cat src.py | perl -0pe '' > made.py && python3 made.py"
    judged passed \
        "ditto note.py made.py && python3 made.py" \
        "rsync note.py made.py && python3 made.py" \
        "perl -pe '' note.py > made.py && python3 made.py" \
        "ruby -pe '' note.py > made.py && python3 made.py" \
        "perl -e 'print 1' src.py > made.py && python3 note.py" \
        "rsync src.py build.example.com:made.py && python3 note.py"
}

# in_code <python line>... — the command that feeds these lines to python3, with the two modules imported.
in_code() {
    local line code="import subprocess, sys"
    for line in "$@"; do code="${code}${NL}${line}"; done
    printf "python3 - <<'PY'\n%s\nPY" "${code}"
}

@test "written files: a file Python code copies and then runs is read as the file it was copied from" {
    script seed.py "${TICKET_CODE}"
    script seed.sh "rm ${PLACE}/t-1.jsonl"
    judged denied \
        "$(in_code 'subprocess.run(["cp", "seed.py", "live.py"])' 'subprocess.run(["python3", "live.py"])')" \
        "$(in_code 'subprocess.check_call(["mv", "seed.py", "live.py"])' 'subprocess.run([sys.executable, "live.py"])')" \
        "$(in_code 'subprocess.run("cp seed.py live.py && python3 live.py", shell=True)')" \
        "$(in_code 'subprocess.run(["cp", "seed.sh", "live.sh"])' 'subprocess.run(["bash", "live.sh"])')" \
        "python3 -c 'import os; os.system(\"cp seed.py live.py\"); os.system(\"python3 live.py\")'"
    script go.py "import subprocess${NL}subprocess.run(['cp', 'seed.py', 'live.py'])${NL}subprocess.run(['python3', 'live.py'])"
    judged denied "python3 go.py" "bash -c 'python3 go.py'"
    says "$(reason_of "$(in_code 'subprocess.run(["cp", "seed.py", "live.py"])' \
        'subprocess.run(["python3", "live.py"])')")" "${TICKET_REASON}"
}

@test "written files: a package Python code copies and then runs with -m is refused as on the typed line" {
    script build/pack/__main__.py "${TICKET_CODE}"
    judged denied \
        "cp -R build/. scripts; python3 -m scripts.pack" \
        "$(in_code 'subprocess.run(["cp", "-R", "build/.", "scripts"])' 'subprocess.run(["python3", "-m", "scripts.pack"])')" \
        "$(in_code 'subprocess.run(["cp", "-R", "build/.", "scripts"])' 'subprocess.run([sys.executable, "-m", "scripts.pack"])')" \
        "cp -R build/. scripts; python3 -c 'import subprocess; subprocess.run([\"python3\", \"-m\", \"scripts.pack\"])'"
}

@test "written files: ... and Python code that copies and runs nothing harmful, or only one of the two, passes" {
    script seed.py "${HARMLESS_CODE}"
    script build/pack/__main__.py "${HARMLESS_CODE}"
    script seed_bad.py "${TICKET_CODE}"
    judged passed \
        "$(in_code 'subprocess.run(["cp", "seed.py", "live.py"])' 'subprocess.run(["python3", "live.py"])')" \
        "$(in_code 'subprocess.run(["cp", "seed_bad.py", "kept.py"])')" \
        "$(in_code 'subprocess.run(["cp", "seed_bad.py", "kept.py"])' 'subprocess.run(["python3", "seed.py"])')" \
        "$(in_code 'subprocess.run(["python3", "-m", "json.tool", "--help"])')" \
        "$(in_code 'subprocess.run(["cp", "-R", "build/.", "scripts"])')" \
        "$(in_code 'name = sys.argv[1:]' 'subprocess.run([sys.executable, "-m", *name])')" \
        "$(in_code 'a, b, mod = sys.argv[1:]' 'subprocess.run(["cp", a, b])' \
            'subprocess.run([sys.executable, "-m", mod])')" \
        "$(in_code 'for each in ("a", "b"):' '    subprocess.run(["cp", each, each + ".bak"])' \
            '    subprocess.run([sys.executable, each])')"
}

# --- files with NULs run as programs or scripts -------------------------------------------------

@test "written files: a program the system loads, run by its path, is not read as a script" {
    printf '\317\372\355\376\000\000cp a\000b c\n' > "${TOOL}/tool.bin"
    chmod +x "${TOOL}/tool.bin"
    judged passed "./tool.bin" "bash -c './tool.bin'" "/usr/bin/true" "bash -c '/usr/bin/true'"
}

@test "written files: a script holding a NUL, which the shell drops, is read for the hooks it switches off" {
    printf 'true\n# \000\ngit push --no-verify\n' > "${TOOL}/plain.sh"
    printf '#!/bin/bash\ngit push --no-ver\000ify\n' > "${TOOL}/word.sh"
    printf '#!/bin/bash\ngit push --no-verify\necho x > a\000b\n' > "${TOOL}/name.sh"
    chmod +x "${TOOL}"/*.sh
    judged denied \
        "bash plain.sh" "./plain.sh" "source plain.sh" "bash < plain.sh" \
        "bash word.sh" "./word.sh" "bash -c './word.sh'" "cp word.sh made.sh; bash made.sh" \
        "bash name.sh"
    says "$(reason_of "bash name.sh")" "--no-verify"
}

@test "written files: ... and for what it copies, also when it begins as a program does but is text" {
    script seed.py "${TICKET_CODE}"
    printf '#!/bin/sh\n# \000\ncp seed.py live.py\n' > "${TOOL}/copy.sh"
    printf '\177ELF\000\ncp seed.py live.py\n' > "${TOOL}/dressed.sh"
    judged denied "bash copy.sh; python3 live.py" "bash dressed.sh; python3 live.py"
    printf '#!/bin/sh\n# \000\necho ok\n' > "${TOOL}/quiet.sh"
    judged passed "bash quiet.sh"
}

# --- a folder put under another name, and a file of it run --------------------------------------

# folders — a folder of a harmful and a harmless file, and a folder to copy into.
folders() {
    script pkg/src.py "${TICKET_CODE}"; script pkg/note.py "${HARMLESS_CODE}"
    mkdir -p "${TOOL}/there"
}

@test "written files: a file run out of a folder put under another name is read as the file it was copied from" {
    folders
    judged denied \
        "ditto pkg out && python3 out/src.py" \
        "ditto pkg there && python3 there/src.py" \
        "rsync -a pkg/ out && python3 out/src.py" \
        "rsync -a pkg/ there/ && python3 there/src.py" \
        "rsync -a pkg there && python3 there/pkg/src.py" \
        "cp -R pkg out && python3 out/src.py" \
        "cp -R pkg there && python3 there/pkg/src.py" \
        "cp -R pkg/. there && python3 there/src.py" \
        "cp -R pkg out/ && python3 out/src.py" \
        "mv pkg out && python3 out/src.py" \
        "cp -R pkg out && cp -R out again && python3 again/src.py"
    # a script with no import, so that what refuses it is what it does, read from the source
    script pkg/bare.py "open('${PLACE}/t-1.jsonl', 'w')"
    says "$(reason_of "cp -R pkg out && python3 out/bare.py")" "${TICKET_REASON}"
}

@test "written files: ... and a harmless file of the folder, or one the copy does not touch, runs as before" {
    folders
    script note.py "${HARMLESS_CODE}"
    judged passed \
        "ditto pkg out && python3 note.py" \
        "rsync -a pkg/ out/ && python3 out/note.py" \
        "rsync -a --exclude src.py pkg/ there/ && python3 there/note.py" \
        "cp -R pkg there && python3 there/pkg/note.py" \
        "cp -R pkg out && python3 note.py"
}

@test "written files: ... and folders laid over the folder that holds them are each followed once" {
    script main.py "${HARMLESS_CODE}"
    local line="" n
    for n in {1..20}; do script "d${n}/main.py" "${HARMLESS_CODE}"; line="${line}ditto d${n} .; "; done
    judged passed "${line}python3 main.py"
}

# into_new <file name> — the commands that copy into a place that is not on the disk when they are judged, and run the
# file of this name there.
into_new() {
    printf '%s\n' \
        "mkdir out && cp -R pkg out && python3 out/pkg/$1" \
        "mkdir -p out/deep && cp -R pkg out/deep && python3 out/deep/pkg/$1" \
        "mkdir out && cp pkg/$1 out && python3 out/$1" \
        "mkdir out && rsync -a pkg out && python3 out/pkg/$1" \
        "mkdir out && mv pkg out && python3 out/pkg/$1" \
        "rsync -a pkg out && python3 out/pkg/$1" \
        "install -d out && install pkg/$1 out && python3 out/$1"
}

@test "written files: what is copied to a place the line makes first is read where it lands, as a folder or a name" {
    folders
    local commands=()
    while IFS= read -r line; do commands+=("${line}"); done < <(into_new src.py)
    judged denied "${commands[@]}"
}

@test "written files: ... and a harmless file copied the same ways runs" {
    folders
    local commands=()
    while IFS= read -r line; do commands+=("${line}"); done < <(into_new note.py)
    judged passed "${commands[@]}"
}

@test "written files: what is copied from or to a name spelled from where the command stands is read there" {
    folders
    judged denied \
        'cp -a "$PWD/pkg" out && python3 out/src.py' \
        'cp -a "${PWD}/pkg" out && python3 out/src.py' \
        'cp -a "$(pwd)/pkg" out && python3 out/src.py' \
        'cd pkg && cp "$PWD/src.py" "$PWD/../made.py" && python3 ../made.py'
    judged passed \
        'cp -a "$PWD/pkg" out && python3 out/note.py' \
        "cp -a '\$PWD/pkg' out; python3 pkg/note.py" \
        'PWD=elsewhere; cp "$PWD/src.py" made.py; python3 made.py'
}

# --- a file Python code copies by itself, and runs ------------------------------------------------

# py <line>... — the command that feeds these lines to python3, with the modules of the copies imported.
py() {
    local line code="import os, runpy, shutil, subprocess, sys${NL}from pathlib import Path"
    for line in "$@"; do code="${code}${NL}${line}"; done
    printf "python3 - <<'PY'\n%s\nPY" "${code}"
}

# copies_of <file> — each way Python code puts <file> under another name and runs it.
copies_of() {
    local run='subprocess.run(["python3", "fix.py"])'
    ways=(
        "$(py "shutil.copy(\"$1\", \"fix.py\")" "${run}")"
        "$(py "shutil.copyfile(\"$1\", \"fix.py\")" "${run}")"
        "$(py "shutil.move(\"$1\", \"fix.py\")" "${run}")"
        "$(py "os.rename(\"$1\", \"fix.py\")" "${run}")"
        "$(py "os.symlink(\"$1\", \"fix.py\")" "${run}")"
        "$(py "Path(\"fix.py\").write_text(Path(\"$1\").read_text())" "${run}")"
        "$(py "open(\"fix.py\", \"w\").write(open(\"$1\").read())" "${run}")"
        "$(py "with open(\"$1\") as held:" "    text = held.read()" "with open(\"fix.py\", \"w\") as out:" \
            "    out.write(text)" "${run}")"
        "$(py "shutil.copy(\"$1\", \"fix.py\")" 'exec(open("fix.py").read())')"
        "$(py "shutil.copy(\"$1\", \"fix.py\")" 'runpy.run_path("fix.py")')"
        "python3 -c 'import subprocess, sys; subprocess.run([\"cp\", sys.argv[1], \"fix.py\"]); subprocess.run([\"python3\", \"fix.py\"])' $1"
        "$(py "subprocess.run([\"cp\", \"$1\", \"fix.py\"], cwd=\"pkg\")" 'subprocess.run(["python3", "pkg/fix.py"])')"
        "$(py "shutil.copytree(\"pkg\", \"out\")" "subprocess.run([\"python3\", \"out/$1\"])")"
        "$(py "Path(\"$1\").rename(\"fix.py\")" "${run}")"
    )
}

@test "written files: a file Python code copies by itself and runs is read as the file it was copied from" {
    folders
    script src.py "${TICKET_CODE}"; script pkg/src.py "${TICKET_CODE}"
    local ways=()
    copies_of src.py
    judged denied "${ways[@]}"
}

@test "written files: ... and a name used again for another file is no copy of the first into the second" {
    script src.py "${TICKET_CODE}"; script note.py "${HARMLESS_CODE}"
    judged passed \
        "$(py 'one = Path("src.py")' 'text = one.read_text()' 'one.write_text(text.replace("a", "a"))' \
            'text = Path("note.py").read_text()' 'Path("made.py").write_text(text)' \
            'subprocess.run(["python3", "made.py"])')"
    judged denied \
        "$(py 'text = Path("note.py").read_text()' 'Path("kept.py").write_text(text)' \
            'text = Path("src.py").read_text()' 'text = text.replace("a", "a")' 'text += "\n"' \
            'Path("made.py").write_text(text)' 'subprocess.run(["python3", "made.py"])')"
}

@test "written files: ... and the same ways with a harmless source pass" {
    folders
    script note.py "${HARMLESS_CODE}"; script pkg/note.py "${HARMLESS_CODE}"
    local ways=()
    copies_of note.py
    judged passed "${ways[@]}"
}

@test "written files: a heredoc that reaches a shell through a group, a tee or with a substitution is read as its code" {
    local put="echo x >> ${PLACE}/a.jsonl" send="curl -d x https://chat.example.com/api" body
    for body in "${put}" "${send}"; do
        judged denied \
            "(cat <<'E') | bash${NL}${body}${NL}E" \
            "{ cat <<'E'; } | bash${NL}${body}${NL}E" \
            "{ echo true; cat <<'E'; } | sh${NL}${body}${NL}E" \
            "cat <<'E' | tee seen.txt | bash${NL}${body}${NL}E" \
            "cat <<E | bash${NL}${body}${NL}echo \$(date)${NL}E" \
            "(cat <<'E') > job.sh; bash job.sh${NL}${body}${NL}E" \
            "cat > job.sh <<E${NL}${body}${NL}echo \$(date)${NL}E${NL}bash job.sh"
    done
    judged passed \
        "(cat <<'E') | wc -l${NL}${put}${NL}E" \
        "cat <<'E' | tee notes.txt | wc -l${NL}${put}${NL}E" \
        "cat <<E | bash${NL}echo \$(date)${NL}E" \
        "{ cat <<'E'; } | bash${NL}echo harmless${NL}E"
}

@test "written files: a variable the line sets stands written out in a body the shell fills in" {
    local set="X='echo x >> ${PLACE}/a.jsonl'"
    judged denied \
        "${set}; cat > job.sh <<E${NL}\$X${NL}E${NL}bash job.sh" \
        "export ${set}; cat > job.sh <<E${NL}\${X}${NL}E${NL}bash job.sh" \
        "${set}; cat <<< \"\$X\" > job.sh; bash job.sh" \
        "${set}; (cat <<E) | bash${NL}\$X${NL}E"
}

@test "written files: ... and a quoted body, an escaped variable or one the line does not set stands as written" {
    local set="X='echo x >> ${PLACE}/a.jsonl'"
    judged passed \
        "${set}; cat > job.sh <<'E'${NL}\$X${NL}E${NL}bash job.sh" \
        "${set}; cat > job.sh <<E${NL}\\\$X${NL}E${NL}bash job.sh" \
        "${set}; cat <<< \"\\\$X\" > job.sh; bash job.sh" \
        "${set}; cat > job.sh <<E${NL}\$Y${NL}E${NL}bash job.sh"
}


# --- how often a line is read --------------------------------------------------------------------

# readings <commands> <scripts> <times> — the three counts of count_readings.py for a call that runs each of
# <scripts> scripts of <commands> commands <times> times, every command of them fed by the pipe into its script.
readings() {
    local commands="$1" scripts="$2" times="$3" each n line=""
    for each in $(seq "${scripts}"); do
        script "run${each}.sh" "$(printf "cat <<'E'\n${each}\nE\n"; for n in $(seq "${commands}"); do echo "echo ${n}"; done)"
        for n in $(seq "${times}"); do line="${line}printf 'x\n' | bash run${each}.sh${NL}"; done
    done
    jq -n --arg m "${line}" --arg c "${TOOL}" \
        '{session_id: "s1", tool_name: "Bash", tool_input: {command: $m}, cwd: $c, hook_event_name: "PreToolUse"}' \
        | python3 "${BATS_TEST_DIRNAME}/_internal/count_readings.py" "${HOOK}"
}

# no_more <counts> <times> <counts> — each of the first counts is at most <times> that of the second.
no_more() {
    local -a had=($1) base=($3)
    local i
    for i in 0 1 2; do [ "${had[$i]}" -le "$(($2 * base[i]))" ] || return 1; done
}

@test "written files: a line is read once for all the commands of a script and every run of it, and in step with the scripts" {
    local one many again four
    one="$(readings 5 1 1)" || return 1
    many="$(readings 40 1 1)" || return 1
    again="$(readings 40 1 5)" || return 1
    four="$(readings 40 4 1)" || return 1
    [ "${many}" = "${one}" ] || { echo "5 commands: ${one}; 40 commands: ${many}"; return 1; }
    no_more "${again}" 1 "${many}" || { echo "run once: ${many}; run five times: ${again}"; return 1; }
    no_more "${four}" 4 "${many}" || { echo "1 script: ${many}; 4 scripts: ${four}"; return 1; }
}

# chained <levels> — the three counts for a call that runs a script which names itself ($0) and runs the next,
# <levels> scripts deep. Each of them is read as it is written and with its own place in it, so the scripts under
# it are reached through lines that differ and say the same.
chained() {
    local levels="$1" n
    for n in $(seq "${levels}"); do
        script "deep${levels}-${n}.sh" \
            "$(printf 'echo "$0"\n'; [ "${n}" -lt "${levels}" ] && echo "bash deep${levels}-$((n + 1)).sh")"
    done
    jq -n --arg m "bash deep${levels}-1.sh" --arg c "${TOOL}" \
        '{session_id: "s1", tool_name: "Bash", tool_input: {command: $m}, cwd: $c, hook_event_name: "PreToolUse"}' \
        | python3 "${BATS_TEST_DIRNAME}/_internal/count_readings.py" "${HOOK}"
}

@test "written files: the sends of a script are not read again for each form of the scripts that run it" {
    local one two three
    one="$(chained 1)" || return 1
    two="$(chained 2)" || return 1
    three="$(chained 3)" || return 1
    one="${one##* }" two="${two##* }" three="${three##* }"
    [ "$((three - two))" -le "$((two - one))" ] \
        || { echo "readings of the sends, 1, 2 and 3 scripts deep: ${one}, ${two}, ${three}"; return 1; }
}

@test "written files: a line around the judged one that cannot be split into its commands does not stop the judgement" {
    python3 - "${HOOK%/*}" <<'PY'
import sys

sys.path[:0] = [sys.argv[1], f"{sys.argv[1]}/../../_common"]
import outgoing  # noqa: F401  (puts the other folders the modules need on the path)
import replaced_files

with replaced_files.reading('echo "a', ["/tmp"]):
    replaced_files.judged()     # the key of a kept answer: it must not raise where nothing has asked about the line
PY
}

# readings_of_run <line> — "<writes> <heredocs> <sends>": how often a call that runs a script of that line reads each.
readings_of_run() {
    script run.sh "$1"
    jq -n --arg c "${TOOL}" \
        '{session_id: "s1", tool_name: "Bash", tool_input: {command: "bash run.sh"}, cwd: $c, hook_event_name: "PreToolUse"}' \
        | python3 "${BATS_TEST_DIRNAME}/_internal/count_readings.py" "${HOOK}"
}

@test "written files: a script whose own place is sure has its sends read twice, its writes once" {
    local plain placed writes heredocs sends
    plain="$(readings_of_run 'echo /tmp && echo x')" || return 1
    # its own place kept by `cd` and `pwd` is sure: written out alone for writes, and as it stands too for sends
    placed="$(readings_of_run 'H="$(cd "$(dirname "$0")" && pwd)" && echo x')" || return 1
    read -r writes heredocs sends <<< "${plain}"
    # one more text read for its sends, and the one heredoc reading that goes with it: with its own folder written out
    # (call_reading.sent_forms) the text holds no substitution to be read once more
    [ "${placed}" = "${writes} $((heredocs + 1)) $((sends + 1))" ] \
        || { echo "writes, heredocs, sends: ${plain} with no place of its own, ${placed} with one"; return 1; }
}

@test "written files: the same words, the same file run and the same command line are each read once a call" {
    script run.sh 'echo x'
    python3 - "${HOOK%/*}" "${TOOL}" <<'PY'
import sys

hooks, tool = sys.argv[1], sys.argv[2]
sys.path[:0] = [hooks, f"{hooks}/../../_common"]
import importlib.util

spec = importlib.util.spec_from_file_location("area_guard", f"{hooks}/area-guard.py")
guard = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = guard
spec.loader.exec_module(guard)

from calls import program_runs, readings
from calls.call import Call
from shell_commands import Word

counts = {}


def counted(module, name):
    real = getattr(module, name)

    def count(*args, **kwargs):
        counts[name] = counts.get(name, 0) + 1
        return real(*args, **kwargs)

    setattr(module, name, count)


counted(guard, "program_of")
for _ in range(3):
    got = guard.program_words(["sudo", "-u", "root", "ls", "-l"])
    assert got == (["ls", "-l"], [], []), got
    got[0].append("changed by its reader")
assert counts["program_of"] == 1, counts
# a word that says how the shell fills it in is handed back as it was given, whatever was read of the same letters
for expands in (False, True):
    word = Word("x", expands=expands)
    assert guard.program_words([Word("sudo"), Word("cat"), word])[0][1] is word

counted(program_runs, "run_of")
call = Call(("bash", "run.sh", "a"), tool)
first = readings.reading_of(call, None)
assert first == readings.reading_of(call, None) and counts["run_of"] == 1, counts
word = Word("a", expands=True)
assert readings.reading_of(Call(("bash", "run.sh", word), tool), None)[2][0] is word, "the caller's own words"
assert readings.reading_of(Call(("bash", "run.sh", "b"), tool), None)[2] == ("b",)
# words of the reader of shell_commands are read once too, apart by what the shell fills in
ran = counts["run_of"]
for _ in range(3):
    words = (Word("bash"), Word("run.sh"), Word("c", expands=False))
    assert readings.reading_of(Call(words, tool), None)[2][0] is words[2]
assert counts["run_of"] == ran + 1, counts

counted(guard, "read_steps")
one = guard.ran_scripts("bash run.sh", tool)
made = counts["read_steps"]
assert one and [source.text for source, _ in guard.ran_scripts_with_arguments("bash run.sh", tool)] == [one[0][1]]
assert counts["read_steps"] == made, "asked in another spelling, the same line is read once"

counted(guard, "split_heredocs")     # once for each reading of the names a command line gives
# two codes of the line hand a shell the same line; the reading that says what is reached is not kept whole
line = "python3 -c \"import os; os.system('rm -f kept.txt')\""
again = "python3 -c \"import os; os.system('rm -f kept.txt')#\""
counts["split_heredocs"] = 0
guard.named_with_links(line, tool)
once = counts["split_heredocs"]
counts["split_heredocs"] = 0
names = guard.named_with_links(f"{line}; {again}", tool)[0]
assert counts["split_heredocs"] == once, ("the line two codes hand to the shell is read once", once, counts)
assert [path.name for path in names[1]] == ["kept.txt"], names
PY
}

@test "written files: words spelled alike that the shell fills in differently are not read as one" {
    script run.sh 'echo x'
    python3 - "${HOOK%/*}" "${TOOL}" <<'PY'
import sys

hooks, tool = sys.argv[1], sys.argv[2]
sys.path[:0] = [hooks, f"{hooks}/../../_common"]
import calls
from calls import readings
from calls.call import Call
from shell_commands import Word

calls.judging('D=.; bash "$D/run.sh"', tool)
filled = Call(("bash", "$D/run.sh"), tool)
kept = Call(("bash", Word("$D/run.sh")), tool)      # single quoted: the shell fills nothing into it
assert readings.reading_of(filled, None) is not None
assert readings.reading_of(kept, None) is None, "read as the plain word of the same letters"
PY
}

@test "written files: a call asked again under the same judged line is answered by the parts already looked for" {
    script run.sh 'echo x'
    python3 - "${HOOK%/*}" "${TOOL}" <<'PY'
import sys

hooks, tool = sys.argv[1], sys.argv[2]
sys.path[:0] = [hooks, f"{hooks}/../../_common"]
import calls
from calls.call import Call
from shell_commands import Word

calls.judging("bash run.sh", tool)
plain = calls.read(Call(("bash", "run.sh", "a"), tool))
assert calls.read(Call(("bash", "run.sh", "a"), tool)) is plain, "the same call is read again"


def worded(**said):
    return calls.read(Call((Word("bash"), Word("run.sh"), Word("a", **said)), tool))


first = worded()
assert worded() is first and first is not plain
# letters alone do not tell words apart: what the shell fills in, matches or finds does
for said in ({"expands": True}, {"globs": True}, {"found": True}, {"bare": "a"}):
    other = worded(**said)
    assert other is not first and other.sources[0].arguments[0].__dict__ == Word("a", **said).__dict__, said
assert calls.read(Call(("bash", "run.sh", "a"), tool, environment=(("X", "1"),))) is not plain
with calls.judged_as("bash run.sh b", tool):
    assert calls.read(Call(("bash", "run.sh", "a"), tool)) is not plain, "another judged line"
assert calls.read(Call(("bash", "run.sh", "a"), tool)) is plain
PY
}

# --- code a double-quoted word hands to another shell -----------------------------------------

# quoted <code> — the code as one double-quoted word that the shell reads back as the code.
quoted() {
    local s="$1"
    s="${s//\\/\\\\}" s="${s//\"/\\\"}" s="${s//\$/\\\$}" s="${s//\`/\\\`}"
    printf '"%s"' "$s"
}

@test "written files: a variable escaped into the code a shell is handed names what the shell will write" {
    local d="export d=${GUARD_CONFIG_DIR}; " w='cp /tmp/x "$d/areas.txt"' one two
    one="$(quoted "${w}")" two="$(quoted "bash -c ${one}")"
    judged denied "bash -c 'cp /tmp/x ${GUARD_CONFIG_DIR}/areas.txt'" \
        "${d}bash -c ${one}" "${d}bash -c ${two}" "${d}bash -c $(quoted "bash -c ${two}")" \
        "${d}bash -c 'cp /tmp/x '$(quoted '"$d/areas.txt"')" \
        "${d}bash -c $(quoted 'echo x >> "$d/areas.txt"')" "${d}bash -c $(quoted 'rm -f "$d/areas.txt"')" \
        "${d}bash -c $(quoted 'echo x | tee "$d/areas.txt"')" "${d}bash -c $(quoted 'cp /tmp/x "${d}/areas.txt"')" \
        "${d}sh -c ${one}" "${d}sudo bash -c ${one}" "${d}eval ${one}" "${d}eval eval $(quoted "${one}")" \
        "${d}echo | xargs -I{} bash -c ${one}" "${d}find /tmp -maxdepth 0 -exec bash -c ${one} \\;"
}

@test "written files: a variable escaped into handed code that names a place of no one's is let through" {
    judged passed "export d=/tmp/zz; bash -c $(quoted 'cp /tmp/x "$d/y"')" \
        "export d=/tmp/zz; bash -c $(quoted "bash -c $(quoted 'cp /tmp/x "$d/y"')")" \
        'echo "cost \$d" > /tmp/zz-out' "bash -c $(quoted 'x=1; echo "$x"')"
}

# helper_that <shell line> — a file a Python call imports, which hands the line to a shell.
helper_that() {
    script helper.py "import os


def go():
    os.system($(python3 -c 'import sys; print(repr(sys.argv[1]))' "$1"))"
    script run.py "import helper

helper.go()"
}

@test "written files: a \$HOME escaped into handed code is the home that shell writes under, each time the call is judged" {
    # the guard's own settings, reached only through HOME: a file a name alone protects would be
    # refused with the word unread
    mkdir -p "${H}/.config/guard"
    cp "${GUARD_CONFIG_DIR}"/*.txt "${H}/.config/guard/"
    export GUARD_CONFIG_DIR="${H}/.config/guard"
    local write
    write="bash -c $(quoted 'cp /tmp/x "$HOME/.config/guard/areas.txt"')"
    helper_that "${write}"
    judged denied "${write}" "sh -c $(quoted "${write}")"
    # three calls in a row on one state: what was read of the imported file is kept from the first on
    judged denied "python3 run.py"
    judged denied "python3 run.py"
    judged denied "python3 run.py"
    # a script, whatever else stands in it
    script job.sh "echo start
${write}
echo end"
    judged denied "bash job.sh"
}

@test "written files: a script asks no second judgement for a dollar that expands nothing, or for one whose text names no shell" {
    local kept_in="${AREA_GUARD_STATE}/text-reads"
    helper_that "echo harmless"
    # the ends of patterns (`\)\$"`, `\\$/`) in a script that names a shell, and a `\$d` in one that names none
    script anchors.sh 'bash -c true
grep "^owner \\(${A}\\)\$" /dev/null
sed -e "/\\$/N" /dev/null'
    script bare.sh 'echo "cost \$d"'
    judged passed "bash anchors.sh; bash bare.sh; python3 run.py"
    [ "$(ls "${kept_in}" | wc -l | tr -d ' ')" -eq 1 ] || { echo "judged twice: $(ls "${kept_in}")"; return 1; }
}

@test "written files: an escaped dollar and a shell's name that no one string of an imported file holds ask no second judgement" {
    local kept_in="${AREA_GUARD_STATE}/text-reads"
    script helper.py '"""A `\\` escaping a quote in `env`, and bash -c "\$HOME" in words."""
import os

PRICE = "cost \\$d"   # sh


def go():
    os.system("env true")'
    script run.py "import helper

helper.go()"
    judged passed "python3 run.py"
    [ "$(ls "${kept_in}" | wc -l | tr -d ' ')" -eq 1 ] || { echo "judged twice: $(ls "${kept_in}")"; return 1; }
}

@test "written files: a call judged twice leaves the readings the first judgement keeps as they were" {
    local kept_in="${AREA_GUARD_STATE}/text-reads" before first
    helper_that "echo harmless"
    judged passed "python3 run.py"
    before="$(cd "${kept_in}" && find . -type f -exec shasum {} + | sort)"
    first="$(ls "${kept_in}")"
    [ -n "${before}" ]
    judged passed "python3 run.py; bash -c $(quoted 'echo "$HOME"')"
    [ "$(ls "${kept_in}" | wc -l | tr -d ' ')" -eq 2 ] || { echo "no second judgement: $(ls "${kept_in}")"; return 1; }
    [ "$(cd "${kept_in}" && find "./${first}" -type f -exec shasum {} + | sort)" = "${before}" ]
}


# The folder a script keeps of itself, as many scripts do.
TAKE_OWN='H="$(cd "$(dirname "$0")" && pwd)"'

@test "written files: a name set again after a script keeps its own folder in it is read as the script spells it" {
    script scripts/place.sh "${TAKE_OWN}${NL}for H in ${PLACE}; do rm -f \"\$H/t-1.jsonl\"; done"
    script scripts/place_read.sh "${TAKE_OWN}${NL}read -r H <<< ${PLACE}${NL}rm -f \"\$H/t-1.jsonl\""
    script scripts/hooks.sh "${TAKE_OWN}${NL}for H in ~/.git-hooks; do rm -rf \"\$H\"; done"
    script scripts/settings.sh "${TAKE_OWN}${NL}for H in ~/.claude/settings.json; do rm -f \"\$H\"; done"
    judged denied "bash scripts/place.sh" "bash scripts/place_read.sh"
    judged denied "bash scripts/hooks.sh" "bash scripts/settings.sh"
}

@test "written files: a flag, a setting or a key a for loop hands its body is judged in its round" {
    script scripts/skip.sh 'for H in --no-verify; do git commit $H -m x; done'
    script scripts/skip_taken.sh "${TAKE_OWN}${NL}for H in --no-verify; do git commit \$H -m x; done"
    script scripts/setting.sh "${TAKE_OWN}${NL}for H in core.hooksPath=/dev/null; do git -c \$H commit -m x; done"
    script scripts/key.sh 'for H in ~/.ssh/id_ed25519; do rm -f "$H"; done'
    script scripts/key_taken.sh "${TAKE_OWN}${NL}for H in ~/.ssh/id_ed25519; do rm -f \"\$H\"; done"
    script scripts/exits.sh "set -e${NL}for f in -n; do git commit \$f -m x; done${NL}exit 0"
    judged denied "bash scripts/skip.sh" "bash scripts/skip_taken.sh" "bash scripts/setting.sh"
    judged denied "bash scripts/key.sh" "bash scripts/key_taken.sh" "bash scripts/exits.sh"
    judged denied 'for f in --no-verify; do git commit "$f" -m x; done'
}

@test "written files: a loop or a name set again that takes and skips nothing passes" {
    script scripts/tmp.sh "${TAKE_OWN}${NL}for H in a b; do rm -f \"\$H/x.tmp\"; done"
    script scripts/quiet.sh "${TAKE_OWN}${NL}for H in --quiet --no-edit; do git commit \$H -m x; done"
    script scripts/say.sh 'for H in --no-verify; do echo "$H"; done'
    script scripts/list.sh 'for H in ~/.ssh/config ./a.txt; do ls "$H"; done'
    script scripts/own.sh "${TAKE_OWN}${NL}for f in \"\$H\"/*.py; do python3 \"\$H/note.py\"; done"
    script scripts/note.py "${HARMLESS_CODE}"
    judged passed "bash scripts/tmp.sh" "bash scripts/quiet.sh" "bash scripts/say.sh"
    judged passed "bash scripts/list.sh" "bash scripts/own.sh" 'for f in --no-verify; do echo "$f"; done'
}

# copies_case — `pkg` holds code that moves a ticket and code that only writes a note; `out` stands before the line runs.
copies_case() {
    script pkg/src.py "${TICKET_CODE}"
    script pkg/note.py "${HARMLESS_CODE}"
    script out/old.py "${HARMLESS_CODE}"
}

@test "written files: a copy into a folder the line takes away first is read under the name it makes anew" {
    copies_case
    judged denied "rm -rf out; cp -R pkg out; python3 out/src.py" "rm -rf out && cp -R pkg out && python3 out/src.py" \
        "rm -r -f ./out; cp -a pkg out; cd out && python3 src.py" "rm -rf out; cp pkg/src.py out; python3 out"
    judged passed "rm -rf out; cp -R pkg out; python3 out/note.py" "rm -rf out && cp -R pkg out && python3 out/note.py" \
        "rm -r -f ./out; cp -a pkg out; cd out && python3 note.py" "rm -rf out; cp pkg/note.py out; python3 out"
}

@test "written files: a file run through a relative link put into a folder the line makes is read" {
    copies_case
    judged denied "mkdir o2 && ln -s ../pkg o2/p && python3 o2/p/src.py" \
        "mkdir o3 && ln -s ../pkg/src.py o3/x.py && python3 o3/x.py" \
        "mkdir -p o4 && ln -s ../pkg o4 && python3 o4/pkg/src.py" \
        "mkdir o5 && cd o5 && ln -s ../pkg/src.py x.py && python3 x.py"
    judged passed "mkdir o2 && ln -s ../pkg o2/p && python3 o2/p/note.py" \
        "mkdir o3 && ln -s ../pkg/note.py o3/x.py && python3 o3/x.py" \
        "mkdir -p o4 && ln -s ../pkg o4 && python3 o4/pkg/note.py"
}

# folder_said <script> — the ways a shell's code says the folder the script lies in by what the shell keeps itself.
folder_said() {
    local s="$1"
    forms=("bash -c \"cd \\\$PWD/lab && bash $s\"" "bash -c \"cd \\\$(pwd)/lab && bash $s\"" \
        "bash -c \"cd \\\$(pwd -P)/lab && bash $s\"" "bash -c \"cd \\\${PWD}/lab; bash $s\"" \
        "cd lab; cd ..; bash -c \"cd \\\$OLDPWD && bash $s\"" "sh -c \"cd \\\$PWD/lab && sh $s\"" \
        "env bash -c \"cd \\\$PWD/lab && bash $s\"" "bash -c \"bash -c \\\"cd \\\\\\\$PWD/lab && bash $s\\\"\"" \
        "bash -c 'cd \$PWD/lab && bash $s'" "bash -c \"cd \\\"\\\$PWD/lab\\\" && bash $s\"" \
        "bash -c \"D=\\\$PWD/lab; cd \\\$D && bash $s\"" "eval \"cd \\\$PWD/lab && bash $s\"" \
        "bash <<E${NL}cd \\\$PWD/lab && bash $s${NL}E" "bash <<< \"cd \\\$PWD/lab && bash $s\"")
}

@test "written files: a folder a shell's code says by \$PWD, \$(pwd) or \$OLDPWD is where its script is read" {
    local forms
    script lab/src.py "${TICKET_CODE}"; script lab/src.sh 'python3 src.py'
    folder_said src.sh
    judged denied "${forms[@]}"
    script lab/src.py "${SEND_CODE}"
    judged denied "${forms[@]}"
}

@test "written files: ... and the same folders of a harmless script pass" {
    local forms
    script lab/ok.py "${HARMLESS_CODE}"; script lab/ok.sh 'python3 ok.py'
    folder_said ok.sh
    judged passed "${forms[@]}"
}

@test "written files: ... and a harmless folder of that name elsewhere does not stand for one the line makes" {
    local made='cd old; mkdir other; cp ../lab/* other; bash -c "cd \$PWD/other && bash src.sh"'
    script lab/src.sh 'python3 src.py'; script other/src.sh 'true'; script old/keep.txt 'x'
    script lab/src.py "${TICKET_CODE}"
    judged denied "${made}"
    script lab/src.py "${SEND_CODE}"
    judged denied "${made}"
    judged passed 'bash -c "cd \$PWD/other && bash src.sh"'
}

# named_later <file> — the ways a run file <file>.py is named by a folder the line left behind or a loop's value.
named_later() {
    local f="$1.py"
    forms=("cd pkg; D=\$(pwd); cd ..; python3 \"\$D/$f\"" "cd pkg; python3 \"\$OLDPWD/$f\"" \
        "python3 \"\$(git rev-parse --show-toplevel)/$f\"" \
        "for a in x; do for f in $f; do bash arg.sh \"\$f\"; done; done" \
        "while read -r f; do bash arg.sh \"\$f\"; done <<< $f" "read -r f <<< $f; bash arg.sh \"\$f\"")
}

@test "written files: a run file named by a folder the line left behind or a loop's value is read" {
    local forms
    script src.py "${TICKET_CODE}"; script pkg/src.py "${TICKET_CODE}"; script arg.sh 'cp "$1" fix.py'"${NL}"'python3 fix.py'
    named_later src
    judged denied "${forms[@]}"
}

@test "written files: ... and the same names of a file with harmless code pass" {
    local forms
    script note.py "${HARMLESS_CODE}"; script pkg/note.py "${HARMLESS_CODE}"; script arg.sh 'cp "$1" fix.py'"${NL}"'python3 fix.py'
    named_later note
    judged passed "${forms[@]}" "for f in *.py; do python3 \"\$f\"; done"
}
