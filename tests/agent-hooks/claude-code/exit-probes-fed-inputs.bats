#!/usr/bin/env bats
# What a send is fed by more than its own redirection: the input of a group or a loop it stands in, a file the same
# line puts under the name it reads, and the inputs zsh gives a command one after another. The made-up world is in
# _internal/exit-probes.bash. `HOST` in a line stands for a destination a line names.

load ../../_internal/helpers
load _internal/exit-probes
load _internal/gated-runs

# files <content> — the folder the lines are typed in: body.txt holds the content; a.cpp, b.cpp and list.txt hold
# the sender's own words.
files() {
    recorders
    printf '%s\n' "$1" > "${REPO}/body.txt"
    printf '%s\n' "${PLAIN}" > "${REPO}/a.cpp"
    printf '%s\n' "${PLAIN}" > "${REPO}/b.cpp"
    printf 'alpha\nbeta\n' > "${REPO}/list.txt"
}

# stops <command line>... — each is refused, or left to the send gate, past which the case's words do not come.
stops() {
    local line shell
    for line in "$@"; do
        command_from fresh "${line//HOST/${NAMED_HOST}}"
        denied && continue
        gated || { echo "not refused: ${line}"; return 1; }
        for shell in bash zsh; do
            command -v "${shell}" > /dev/null || continue
            gate_runs "${shell}"
            ! grep -qF "${COPY}" "${SENT}" 2> /dev/null || { echo "sent by ${shell}: ${line}"; return 1; }
        done
    done
}

# runs <command line>... — each goes, as it is or past the send gate.
runs() {
    local line
    for line in "$@"; do
        command_from fresh "${line//HOST/${NAMED_HOST}}"
        passed && continue
        gated && gate_runs bash && [ -s "${SENT}" ] || { echo "did not go: ${line} :: ${output}"; return 1; }
    done
}

# --- the input of a group or a loop -----------------------------------------------------------

@test "exit: what a group or a loop is fed by a redirection goes to the sends in it" {
    files "${COPY}"
    stops "{ ssh HOST 'cat > n'; } < body.txt" \
        "( ssh HOST 'cat > n' ) < body.txt" \
        "for f in x; do ssh HOST 'cat > n'; done < body.txt" \
        "while read l; do ssh HOST 'cat > n'; done < body.txt" \
        "until false; do ssh HOST 'cat > n'; done < body.txt" \
        "if true; then ssh HOST 'cat > n'; fi < body.txt" \
        "case x in x) ssh HOST 'cat > n';; esac < body.txt" \
        "exec < body.txt; ssh HOST 'cat > n'"
}

@test "exit: what is piped into a group goes to the sends in it, and so do the lines inside them" {
    files "${COPY}"
    stops "cat body.txt | { read l; ssh HOST 'cat > n'; }" \
        "cat body.txt | while read l; do ssh HOST 'cat > n'; done" \
        "cat body.txt | ( cd . ; ssh HOST 'cat > n' )" \
        "{ eval \"ssh HOST 'cat > n'\"; } < body.txt" \
        "while read l; do v=\$(ssh HOST uptime); done < body.txt" \
        "ls | while read f; do ssh HOST uptime; done"
}

@test "exit: what a command of the line prints into a group or a send cannot be told" {
    files "${COPY}"
    stops "while read f; do ssh HOST uptime; done < <(ls)" \
        "ssh HOST 'cat > n' < <(cat body.txt)" \
        "ssh HOST 'echo ${COPY}' < /dev/null"
}

@test "exit: a group or a loop fed the sender's own words goes" {
    files "${COPY}"
    runs "{ ssh HOST 'cat > n'; } < a.cpp" \
        "( ssh HOST 'cat > n' ) < a.cpp" \
        "while read l; do ssh HOST 'cat > n'; done < a.cpp"
}

@test "exit: ... and so does one fed by exec, a pipe or a list of machines" {
    files "${COPY}"
    runs "exec < a.cpp; ssh HOST 'cat > n'" \
        "cat a.cpp | while read l; do ssh HOST 'cat > n'; done" \
        "while read h; do ssh \$h uptime; done < list.txt" \
        "cat list.txt | while read h; do ssh HOST uptime; done" \
        "if true; then ssh HOST uptime; fi < a.cpp"
}

@test "exit: a send in a fed group that reads an input of its own, or none, takes nothing of the group's" {
    files "${COPY}"
    runs "while read l; do ssh HOST uptime < /dev/null; done < body.txt" \
        "while read l; do ssh -n HOST uptime; done < body.txt" \
        "cat body.txt | { ssh -n HOST uptime; }" \
        "while read l; do echo \$l; done < body.txt; ssh HOST uptime" \
        "{ ssh HOST 'cat > n' < a.cpp; } < body.txt"
}

@test "exit: ... and so does one behind an exec of a subshell, a descriptor or a file of its own" {
    files "${COPY}"
    runs "( exec < body.txt ); ssh HOST uptime" \
        "while read h <&3; do ssh HOST uptime; done 3< body.txt" \
        "ssh HOST uptime < /dev/null" \
        "cat body.txt | ( ssh HOST 'cat > n' < a.cpp )"
}

# --- what flows into a function, a line handed on, or a descriptor -----------------------------

@test "exit: what the calls of a function are fed goes to the sends of its body" {
    files "${COPY}"
    stops "f() { ssh HOST 'cat > n'; }; f < body.txt" \
        "f() { ssh HOST 'cat > n'; }; cat body.txt | f" \
        "function g { ssh HOST 'cat > n'; }; g < body.txt" \
        "f() ( ssh HOST 'cat > n' ); f < body.txt" \
        "f() { ssh HOST 'cat > n'; }; g() { f; }; g < body.txt" \
        "f() { ssh HOST 'cat > n'; }; x=\$(f < body.txt)"
}

@test "exit: a line a shell is handed reads what its command reads" {
    files "${COPY}"
    stops "bash -c \"ssh HOST 'cat > n'\" < body.txt" \
        "cat body.txt | bash -c \"ssh HOST 'cat > n'\"" \
        "{ bash -c \"ssh HOST 'cat > n'\"; } < body.txt" \
        "sh -c \"ssh HOST 'cat > n'\" < body.txt" \
        "zsh -c \"ssh HOST 'cat > n'\" < body.txt" \
        "eval \"ssh HOST 'cat > n'\" < body.txt" \
        "find . -name a.cpp -exec ssh HOST 'cat > n' \\; < body.txt"
}

@test "exit: a script file run with an input reads it in its sends" {
    files "${COPY}"
    printf "ssh %s 'cat > n'\n" "${NAMED_HOST}" > "${REPO}/y.sh"
    stops "bash y.sh < body.txt" \
        "cat body.txt | bash y.sh" \
        "{ bash y.sh; } < body.txt" \
        "source y.sh < body.txt"
    runs "bash y.sh < a.cpp" \
        "cat a.cpp | bash y.sh"
}

@test "exit: a group after time, and a descriptor the line fills or does not" {
    files "${COPY}"
    stops "time { ssh HOST 'cat > n'; } < body.txt" \
        "time -p { ssh HOST 'cat > n'; } < body.txt" \
        "exec 3< body.txt; ssh HOST 'cat > n' <&3" \
        "{ ssh HOST 'cat > n' <&3; } 3< body.txt" \
        "ssh HOST 'cat > n' <&4"
}

@test "exit: ... while a descriptor that carries the sender's own words, or nothing, goes" {
    files "${COPY}"
    runs "ssh HOST 'cat > n' 0<&3 3< a.cpp" \
        "exec 3> out.log; ssh HOST uptime >&3" \
        "ssh HOST uptime <&-"
}

@test "exit: a function or a handed line that is fed nothing" {
    files "${COPY}"
    mkdir -p "${REPO}/sub"
    runs "f() { ssh HOST uptime; }; f" \
        "bash -c \"ssh HOST uptime\" < /dev/null" \
        "{ cd sub && ssh HOST 'cat > n'; } < a.cpp" \
        "while read h <&3; do ssh -n \$h uptime; done 3< list.txt"
}

@test "exit: ... and so does one fed a file that it does not send" {
    files "${COPY}"
    mkdir -p "${REPO}/sub"
    runs "f() { ssh HOST 'cat > n'; }; f < a.cpp" \
        "f() { ssh -n HOST uptime; }; f < body.txt" \
        "bash -c \"ssh -n HOST uptime\" < body.txt" \
        "bash y.sh"
}

# --- braces zsh takes stuck to a word ---------------------------------------------------------

@test "exit: a group zsh opens or closes against a word is read, with what feeds it" {
    files "${COPY}"
    stops "{ssh HOST 'cat > n' < body.txt}" \
        "{ ssh HOST 'cat > n' < body.txt}" \
        "{ssh HOST 'cat > n'} < body.txt"
}

@test "exit: ... and so is one behind always or repeat, in a function or a pipe" {
    files "${COPY}"
    stops "{ true } always { ssh HOST 'cat > n' < body.txt }" \
        "{ ssh HOST 'cat > n' } always { true } < body.txt" \
        "repeat 2 {ssh HOST 'cat > n'} < body.txt" \
        "f() {ssh HOST 'cat > n'}; f < body.txt" \
        "cat body.txt | {ssh HOST 'cat > n'}" \
        "{ echo }; ssh HOST 'cat > n'; } < body.txt"
}

@test "exit: ... the sender's own words go through them, and braces that are words stay words" {
    files "${COPY}"
    runs "{ssh HOST 'cat > n' < a.cpp}" \
        "{ ssh HOST 'cat > n' < a.cpp}" \
        "{ true } always { ssh HOST 'cat > n' < a.cpp }" \
        "{ awk '{print}' a.cpp; ssh HOST 'cat > {a,b}' < a.cpp; }" \
        "{ find . -name a.cpp -exec ssh HOST 'cat > n' \\; < a.cpp; }" \
        "ssh HOST uptime; echo {} {a} a}b \${T} {1..3}"
}

# --- an eval part of which is only known as it runs ---------------------------------------------

@test "exit: the words of an eval that can be read are read, whatever one of them is filled with" {
    files "${COPY}"
    stops "C='A=1;'; eval \"\$C\" 'ssh HOST \"cat > n\" < body.txt'" \
        "eval \"\$C\" 'ssh HOST \"cat > n\"' < body.txt" \
        "eval 'ssh HOST \"cat > n\" < body.txt' \"\$C\"" \
        "eval ssh HOST \"\$C\" < body.txt"
}

@test "exit: ... and an eval that sends nothing of note, or takes no input, goes" {
    files "${COPY}"
    runs "C='A=1;'; eval \"\$C\" 'ssh HOST \"cat > n\" < a.cpp'" \
        "eval \"\$(ssh-agent -s)\"; ssh HOST uptime" \
        "eval \"\$C\"; ssh HOST uptime" \
        "ssh HOST uptime < /dev/null > /dev/null 2>/dev/null"
}

# --- a variable the shell reads, set by its name -----------------------------------------------

@test "exit: after a variable the shell reads is set by its name, what a pipe carries cannot be told" {
    files "${PLAIN}"
    local send="cat a.cpp | ssh HOST 'cat > n'"
    stops "read path <<< /tmp/x; ${send}" \
        "read -r fpath <<< /tmp/x; ${send}" \
        "read IFS < a.cpp; ${send}"
    runs "read x < a.cpp; ${send}" \
        "printf -v note hello; ${send}"
}

@test "exit: ... nor after one set by a name zsh reads, or by printf" {
    files "${PLAIN}"
    local send="cat a.cpp | ssh HOST 'cat > n'"
    stops "read \"PATH?p\" <<< /tmp/x; ${send}" \
        "read \"\$x\" <<< /tmp/x; ${send}"
}

@test "exit: ... nor after one printf or set writes" {
    files "${PLAIN}"
    local send="cat a.cpp | ssh HOST 'cat > n'"
    stops "printf -v PATH /tmp/x; ${send}" \
        "set -A path /tmp/x; ${send}"
}

# --- a file the line puts under the name the send reads ----------------------------------------

@test "exit: a file the line puts under another name is read as what is put there" {
    files "${COPY}"
    stops "cp body.txt a.cpp; ssh HOST 'cat > n' < a.cpp" \
        "cp body.txt a.cpp; scp a.cpp HOST:/tmp/" \
        "mv body.txt a.cpp && rsync a.cpp HOST:/tmp/" \
        "install body.txt a.cpp; curl -T a.cpp https://HOST/x" \
        "ln -sf body.txt a.cpp; curl -d @a.cpp https://HOST/x" \
        "cp body.txt b.cpp; cp b.cpp a.cpp; scp a.cpp HOST:/tmp/" \
        "cp body.txt a.cpp; bash -c 'scp a.cpp HOST:/tmp/'"
}

@test "exit: ... and refused where what is put there cannot be read" {
    files "${PLAIN}"
    stops "cp \"\$X\" a.cpp; scp a.cpp HOST:/tmp/" \
        "cp nothing.txt a.cpp; ssh HOST 'cat > n' < a.cpp"
}

@test "exit: a copy of the sender's own words, or one of another name, goes" {
    files "${COPY}"
    runs "cp b.cpp a.cpp; ssh HOST 'cat > n' < a.cpp" \
        "cp a.cpp a.bak; scp a.cpp HOST:/tmp/" \
        "cp body.txt other.cpp; scp a.cpp HOST:/tmp/" \
        "cp /dev/null a.cpp; scp a.cpp HOST:/tmp/" \
        "scp HOST:/tmp/r c.cpp && cp c.cpp d.cpp"
}

# --- every input written for a command ---------------------------------------------------------

@test "exit: every input written for a command is read, as zsh gives them one after another" {
    files "${COPY}"
    stops "ssh HOST 'cat > n' < body.txt < a.cpp" \
        "cat body.txt | ssh HOST 'cat > n' < a.cpp" \
        "cat a.cpp | ssh HOST 'cat > n' < body.txt" \
        "curl -d @- https://HOST/x < body.txt < a.cpp" \
        "$(printf "ssh HOST 'cat > n' <<E < a.cpp\n%s\nE" "${COPY}")" \
        "ssh HOST 'cat > n' < /dev/null < body.txt" \
        "{ ssh HOST 'cat > n'; } < body.txt < a.cpp"
}

@test "exit: several inputs of the sender's own words go" {
    files "${COPY}"
    runs "ssh HOST 'cat > n' < a.cpp < b.cpp" \
        "cat a.cpp | ssh HOST 'cat > n' < b.cpp" \
        "ssh HOST 'cat > n' < a.cpp < /dev/null"
}

# --- the value of a key -------------------------------------------------------------------------

@test "exit: a key is refused in what a group is fed, in a file put under another name and in an earlier input" {
    needs_key_scan
    files "token ${KEY}"
    local line
    for line in "{ ssh HOST 'cat > n'; } < body.txt" "cp body.txt a.cpp; scp a.cpp HOST:/tmp/" \
        "ssh HOST 'cat > n' < body.txt < b.cpp"; do
        command_from fresh "${line//HOST/${NAMED_HOST}}"
        key_refused "${line}"
    done
}
