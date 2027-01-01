#!/usr/bin/env bats
# The send gate and what is carried into a send by another road: code of a bash the line fills in, and values ssh, scp,
# rsync and sftp take beside the command. The sends the line types and the scripts it runs: exit-probes-gate.bats.

load ../../_internal/helpers
load _internal/exit-probes
load _internal/gated-runs

# What this shell fills into code another shell runs is a value to that shell, never the name the line writes: the code
# is read once more with an unknown word in its place (gated_words.marked), and the gate stands ahead of a bash that
# runs it. `demo` is a machine a line names; `other` is one no line names.

# filled_forms <set> <machine> — <set> sets T; each line hands what it holds on as code of a bash.
filled_forms() {
    FORMS=("$1; bash -c \"ssh $2 'echo \$T'\"" "$1; bash -c \"ssh $2 echo \$T\""
        "$1; bash -c 'ssh $2 \"echo \$1\"' _ \"\$T\"" "$1; echo \"ssh $2 'echo \$T'\" | bash"
        "$1; printf \"ssh $2 'echo %s'\\n\" \"\$T\" | bash")
}

# filled_kept <machine> <first> <count> — those of filled_forms that hold the key are all stopped.
filled_kept() {
    setup_gate
    filled_forms "T=\$(cat ${KEYS}/token)" "$1"
    kept_from fresh "${FORMS[@]:$2:$3}"
}

# filled_goes <machine> <first> <count> — those of filled_forms with no key all go.
filled_goes() {
    setup_gate
    filled_forms "T=\$(echo plain-words)" "$1"
    local line
    for line in "${FORMS[@]:$2:$3}"; do
        at_gate read "${line}"
        sent "ssh [$1] [echo"
        sent "plain-words]"
    done
}

@test "gate: a key filled into the code of a bash -c does not reach a machine a line names" {
    filled_kept demo 0 2
}

@test "gate: ... nor one handed to that code as a word" {
    filled_kept demo 2 1
}

@test "gate: ... nor one in code piped into a bash" {
    filled_kept demo 3 2
}

@test "gate: ... nor does a bash -c carry it to one that no line names" {
    filled_kept other 0 2
}

@test "gate: ... nor a word handed to its code, to that one" {
    filled_kept other 2 1
}

@test "gate: ... nor code piped into a bash, to that one" {
    filled_kept other 3 2
}

@test "gate: ... and with no key in it, a bash -c goes to a machine a line names" {
    filled_goes demo 0 2
}

@test "gate: ... and so does a word handed to its code" {
    filled_goes demo 2 1
}

@test "gate: ... and so does code piped into a bash" {
    filled_goes demo 3 2
}

@test "gate: ... and to one that no line names by a bash -c" {
    filled_goes other 0 2
}

@test "gate: ... and to that one by a word handed to its code" {
    filled_goes other 2 1
}

@test "gate: ... and to that one by code piped into a bash" {
    filled_goes other 3 2
}

# key_code — `set` takes the key, and `code` is the code of a bash that sends it.
key_code() {
    setup_gate
    set="T=\$(cat ${KEYS}/token)" code="\"ssh other 'echo \$T'\""
}

@test "gate: ... however the bash and its option are written" {
    local set code
    key_code
    kept_from fresh "${set}; bash -ec ${code}" "${set}; timeout 5 bash -o pipefail -c ${code}"
}

@test "gate: ... inside a substitution, or piped on inside that code" {
    local set code
    key_code
    kept_from fresh "${set}; x=\$(bash -c ${code})" "${set}; bash -c \"echo '\$T' | ssh other 'cat > n'\""
}

@test "gate: ... and in a script the line writes" {
    local set
    key_code
    kept_from fresh "${set}; printf 'ssh other \"echo %s\"\\n' \"\$T\" > s.sh; bash s.sh" \
        "${set}; cat > s.sh <<E"$'\n'"ssh other 'echo \$T'"$'\n'"E"$'\n'"bash s.sh"
}

@test "gate: code the gate cannot stand ahead of is refused for a machine a line names, with what to do" {
    setup_gate
    local set="T=\$(echo plain-words)" line
    for line in "eval \"ssh demo 'echo \$T'\"" "eval \"ssh demo echo \$T\"" \
        "echo \"ssh demo 'echo \$T'\" > s.sh; source s.sh" "sh -c \"ssh demo 'echo \$T'\"" \
        "zsh -c \"ssh demo 'echo \$T'\"" "/bin/bash -c \"ssh demo 'echo \$T'\""; do
        command_from fresh "${set}; ${line}"
        denied "on a line of its own" || { echo "not refused: ${line} :: ${output}"; return 1; }
    done
}

@test "gate: ... and where the line prints a key, no code that sends it goes behind the gate" {
    setup_gate
    local set="T=\$(gh auth token)" machine
    for machine in demo other; do
        each denied fresh "${set}; bash -c \"ssh ${machine} 'echo \$T'\"" "${set}; echo \"ssh ${machine} 'echo \$T'\" | bash"
    done
}

@test "gate: ... while code whose filled words go into no send is left as it was" {
    setup_gate
    each passed fresh "D=\$(pwd); bash -c \"ls \$D\"" "eval \"\$(true shellenv)\""
    as_typed fresh "S=srv; bash -c \"ssh demo 'ls \$S'\"" "D=\$(pwd); bash -c \"ssh demo uptime; echo \$D\"" \
        "bash -c 'ssh demo \"ls /srv\"'"
}

# ssh takes values to the other machine beside the command: what the line writes there is judged with the send.
# carried_keys <machine> — CARRIED holds a line with a key in each place ssh takes along.
carried_keys() {
    CARRIED=("ssh -o SetEnv=X=${KEY} $1 uptime" "ssh -o 'SetEnv X=${KEY}' $1 uptime" \
        "ssh -oSetEnv=X=${KEY} $1" "scp -o SetEnv=X=${KEY} a.cpp $1:/tmp/" \
        "scp -o SetEnv=X=${KEY} $1:/tmp/f ." "LC_X=${KEY} rsync $1:/tmp/f ." \
        "LC_X=${KEY} ssh $1 uptime" "export LC_X=${KEY}; ssh $1 uptime" "env LC_X=${KEY} ssh $1 uptime" \
        "LC_X='${KEY}' rsync a.cpp $1:/tmp/" "K=${KEY}; LC_X=\$K ssh $1 uptime" \
        "FOO=${KEY} ssh -o SendEnv=FOO $1 uptime" "export FOO=${KEY}; ssh -o 'SendEnv BAR F*' $1 uptime" \
        "rsync -e 'ssh -o SetEnv=X=${KEY}' a.cpp $1:/tmp/" "rsync --rsh='ssh -o SetEnv=X=${KEY}' a.cpp $1:/tmp/")
}

# carried_refused <machine> <first> <count> — those of carried_keys are refused.
carried_refused() {
    setup_gate
    carried_keys "$1"
    each denied fresh "${CARRIED[@]:$2:$3}"
}

@test "beside: a key an option of ssh or scp sets is refused at a machine a line names" {
    carried_refused demo 0 6
}

@test "beside: ... and one a variable of the line carries there" {
    carried_refused demo 6 5
}

@test "beside: ... and one SendEnv or a remote shell of rsync's takes along" {
    carried_refused demo 11 4
}

@test "beside: ... and at one no line names, set by an option" {
    carried_refused "${OTHER_HOST}" 0 6
}

@test "beside: ... carried there by a variable, at that one" {
    carried_refused "${OTHER_HOST}" 6 5
}

@test "beside: ... taken along by SendEnv or a remote shell, to that one" {
    carried_refused "${OTHER_HOST}" 11 4
}

@test "beside: ... and so is a case's name" {
    setup_gate
    read_case
    each denied read "ssh -o SetEnv=X=${NAME_WORD} ${NAMED_HOST} uptime" "LC_X=${NAME_WORD} ssh ${OTHER_HOST} uptime" \
        "FOO=${NAME_WORD} ssh -o SendEnv=FOO ${OTHER_HOST}"
}

@test "beside: ... while ordinary values pass with no gate" {
    setup_gate
    read_case
    each passed read "LC_ALL=C ssh demo uptime" "LANG=ja_JP.UTF-8 ssh demo uptime" "ssh -o SetEnv=TERM=xterm demo uptime" \
        "ssh -o ProxyCommand='ssh -W %h:%p jump' demo uptime" "ssh -o ConnectTimeout=3 demo uptime"
}

@test "beside: ... also with a remote shell, a value kept here, or a copy" {
    setup_gate
    read_case
    each passed read "rsync -e 'ssh -p 2222' a.cpp demo:/tmp/" "FOO=${KEY} ssh demo uptime" "ssh -o SendEnv=FOO demo uptime" \
        "ssh -o SetEnv=TERM=xterm ${NAMED_HOST}" "LC_ALL=C sort a.cpp; ssh ${NAMED_HOST} uptime" \
        "LANG=C scp a.cpp ${OTHER_HOST}:/tmp/"
}

# ssh takes its options before the machine's name and behind it, up to the command: a letter ssh also has, in the
# command, is the command's own.
# command_keys <machine> — a key behind each such letter.
command_keys() {
    local -a lines=("ssh $1 grep -e ${KEY} f" \
        "ssh $1 sort -o ${KEY} f" \
        "ssh $1 sed -i ${KEY} f" \
        "ssh $1 mkdir -p ${KEY}" \
        "ssh -p 22 $1 grep -e ${KEY} f" \
        "ssh $1 -p 22 grep -e ${KEY} f" \
        "ssh -tt $1 grep -e ${KEY} f" \
        "ssh $1 -- grep -e ${KEY} f" \
        "ssh -- $1 -e ${KEY}" \
        "ssh -vo ConnectTimeout=3 $1 grep -e ${KEY} f")
    each denied fresh "${lines[@]:$2:$3}"
}

@test "words: a key behind a letter ssh also has, in the command, is refused at a machine a line names" {
    setup_gate
    command_keys demo 0 5
}

@test "words: ... also behind an option of ssh's own, a -- or a joined letter" {
    setup_gate
    command_keys demo 5 5
}

@test "words: ... and at one no line names" {
    setup_gate
    command_keys "${OTHER_HOST}" 0 5
}

@test "words: ... there too behind an option of ssh's own, a -- or a joined letter" {
    setup_gate
    command_keys "${OTHER_HOST}" 5 5
}

# quux_folder — a folder of a case on the company machine.
quux_folder() {
    setup_gate
    printf 'client host:demo:/srv/quux\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
}

# letter_commands_pass <host> — ordinary commands with a letter ssh also has, on that machine.
letter_commands_pass() {
    local host="$1"
    each passed fresh "ssh ${host} grep -e word f" "ssh ${host} tail -n 5 f" "ssh ${host} sed -n 1,5p f" \
        "ssh ${host} -p 22 uptime" "ssh -tt ${host} top" "ssh -n ${host} uptime"
}

@test "words: ... while ordinary commands with such a letter pass as before" {
    quux_folder
    letter_commands_pass demo
}

@test "words: ... and so do they on a machine no line names" {
    quux_folder
    letter_commands_pass "${OTHER_HOST}"
}

@test "words: ... a folder of a case named behind such a letter is read" {
    quux_folder
    each passed seen "ssh ${OTHER_HOST} echo ${NAME_WORD}" "ssh demo cat -p /srv/quux/notes.md"
    each denied seen "ssh ${OTHER_HOST} echo ${NAME_WORD}"
}

# rsync takes its remote shell from RSYNC_RSH where it is handed none, and sftp hands on what ssh does.
# doors_refused <host> — a key in RSYNC_RSH, or beside an sftp, on the way to that machine.
doors_refused() {
    setup_gate
    local host="$1" line
    for line in "RSYNC_RSH='ssh -o SetEnv=X=${KEY}' rsync a.cpp ${host}:/tmp/" \
        "export RSYNC_RSH='ssh -o SetEnv=X=${KEY}'; rsync a.cpp ${host}:/tmp/" \
        "env RSYNC_RSH='ssh -o SetEnv=X=${KEY}' rsync ${host}:/tmp/f ." \
        "echo ls | sftp -o SetEnv=X=${KEY} ${host}" "LC_X=${KEY} sftp ${host}" \
        "export FOO=${KEY}; sftp -o SendEnv=FOO ${host}"; do
        command_from fresh "${line}"
        denied "secret key" || { echo "not refused for the key: ${line} :: ${output}"; return 1; }
    done
}

@test "doors: a key in RSYNC_RSH, or beside an sftp, is refused" {
    doors_refused demo
}

@test "doors: ... and so it is on the way to a machine no line names" {
    doors_refused "${OTHER_HOST}"
}

@test "doors: ... while an -e of rsync's own wins over RSYNC_RSH, and ordinary ones pass" {
    setup_gate
    each passed fresh "RSYNC_RSH='ssh -p 22' rsync a.cpp demo:/tmp/" "echo ls | sftp ${OTHER_HOST}" \
        "RSYNC_RSH='ssh -o SetEnv=X=${KEY}' rsync -e 'ssh -p 22' a.cpp demo:/tmp/" \
        "LC_ALL=C sftp ${OTHER_HOST}" "sftp -o SetEnv=TERM=xterm ${OTHER_HOST}"
}

# beside_forms <set> <machine> — <set> sets T; each line carries what it holds beside the command, and no word of the
# program itself says so.
beside_forms() {
    FORMS=("$1; LC_X=\$T ssh $2 uptime" "$1; export LC_X=\$T; ssh $2 uptime" "$1; export FOO=\$T; ssh -o SendEnv=FOO $2 uptime"
        "$1; LC_X=\$T scp a.cpp $2:/tmp/" "$1; LC_X=\$T rsync $2:/tmp/f ." "$1; RSYNC_RSH=\"ssh -o SetEnv=X=\$T\" rsync a.cpp $2:/tmp/")
}

@test "beside: a key that a variable puts there does not reach a machine a line names" {
    setup_gate
    beside_forms "T=\$(cat ${KEYS}/token)" demo
    kept_from fresh "${FORMS[@]}" "export LC_X=\$(cat ${KEYS}/token); ssh demo uptime"
}

@test "beside: ... nor one that no line names" {
    setup_gate
    beside_forms "T=\$(cat ${KEYS}/token)" other
    kept_from fresh "${FORMS[@]}" "export LC_X=\$(cat ${KEYS}/token); ssh other uptime"
}

@test "beside: ... while a language, or a port of the remote shell, that a variable names goes" {
    setup_gate
    local machine
    for machine in demo other; do
        at_gate read "L=\$(echo ja_JP.UTF-8); LC_ALL=\$L ssh ${machine} uptime"
        sent "ssh [${machine}] [uptime]"
        each passed read "P=\$(echo 22); RSYNC_RSH=\"ssh -p \$P\" rsync a.cpp ${machine}:/tmp/"
    done
}
