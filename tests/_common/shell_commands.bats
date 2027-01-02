#!/usr/bin/env bats
# _common/shell_commands.py — the simple commands of a Bash command line, read as the shell runs them.
#
# Each test hands the reader one command line and reads back one JSON line per simple command:
# its words, whether the shell fills each in as it runs, and its standard input.

load ../_internal/helpers

READER="${GUARD_ROOT}/_common/shell_commands.py"

# read_line <command> — the reader's lines for one command line.
read_line() {
    run python3 "${READER}" "$1"
    [ "${status}" -eq 0 ]
}
# words_of <n> — the words of the n-th simple command (from 1), joined by `|`.
words_of() { sed -n "$1p" <<< "${output}" | jq -r '.words | join("|")'; }
expands_of() { sed -n "$1p" <<< "${output}" | jq -c '.expands'; }
globs_of() { sed -n "$1p" <<< "${output}" | jq -c '.globs'; }
stdin_of() { sed -n "$1p" <<< "${output}" | jq -c '.stdin'; }
inside_of() { sed -n "$1p" <<< "${output}" | jq -c '.in_substitution'; }
count() { grep -c . <<< "${output}"; }

@test "shell_commands: a substitution is a command line of its own, and the operators glued to it break" {
    read_line "for i in \$(seq 1 20); do out=\$(ssh -o ConnectTimeout=20 host1 'bash /srv/x.sh' 2>&1); [ \"\$(echo \"\$out\" | grep -c done)\" = 2 ] && break; sleep 120; done"
    [ "$(words_of 1)" = "seq|1|20" ]
    [ "$(words_of 2)" = "ssh|-o|ConnectTimeout=20|host1|bash /srv/x.sh" ]
    [ "$(expands_of 2)" = "[false,false,false,false,false]" ]
    [ "$(words_of 3)" = "echo|\$out" ]
    [ "$(words_of 4)" = "grep|-c|done" ]
    [ "$(stdin_of 4)" = '["unknown","a pipe"]' ]
    [ "$(words_of 5)" = "[|\$(echo \"\$out\" | grep -c done)|=|2|]" ]
    [ "$(words_of 6)" = "break" ]
    [ "$(words_of 7)" = "sleep|120" ]
    [ "$(count)" -eq 7 ]
}

@test "shell_commands: a substitution inside double quotes and backticks is read too" {
    read_line "x=\"\$(curl -d body https://a.example/)\"; y=\`ssh h cat f\`; diff <(ssh h a) >(ssh h b)"
    [ "$(words_of 1)" = "curl|-d|body|https://a.example/" ]
    [ "$(words_of 2)" = "ssh|h|cat|f" ]
    [ "$(words_of 3)" = "ssh|h|a" ]
    [ "$(words_of 4)" = "ssh|h|b" ]
    [ "$(words_of 5)" = "diff|<(ssh h a)|>(ssh h b)" ]
    [ "$(expands_of 5)" = "[false,true,true]" ]
}

@test "shell_commands: an empty quoted word stays a word, inside a group too" {
    read_line "read -d '' PATH; { printf '%s' \"\" x; }"
    [ "$(words_of 1)" = "read|-d||PATH" ]
    [ "$(words_of 2)" = "printf|%s||x" ]
}

@test "shell_commands: a dollar inside single quotes is a character; outside, or in double quotes, the shell fills it in" {
    read_line "ssh h 'f=x/\$r.log; grep done \$f' \"\$HOME\" \"\\\$lit\" \$'a\\tb' a\$((1+2))"
    [ "$(words_of 1)" = "ssh|h|f=x/\$r.log; grep done \$f|\$HOME|\$lit|a"$'\t'"b|a\$((1+2))" ]
    [ "$(expands_of 1)" = "[false,false,false,true,false,false,true]" ]
}

@test "shell_commands: what \$'...' makes is read as the shells make it, and is not known where they differ" {
    read_line "ssh h \$'\\x53\\123\\u0041' \$'\\xe6\\xa0\\xa1\\u6b63' \$'it\\'s'"
    [ "$(words_of 1)" = "ssh|h|SSA|校正|it's" ]
    [ "$(expands_of 1)" = "[false,false,false,false,false]" ]
    read_line "ssh h \$'\\cA' \$'a\\qb' \$'a\\0b' \$'\\xe6' \$'\\ud800'"
    [ "$(expands_of 1)" = "[false,false,true,true,true,true,true]" ]
}

@test "shell_commands: a variable with a flag of zsh ahead of its name is one the shell fills in" {
    read_line "ssh h \$=T \$~T \"x\$^T\" \$+T \$==T '\$=T' 'a\$' \"\$=\" x\$^"
    [ "$(words_of 1)" = "ssh|h|\$=T|\$~T|x\$^T|\$+T|\$==T|\$=T|a\$|\$=|x\$^" ]
    [ "$(expands_of 1)" = "[false,false,true,true,true,true,true,false,false,false,false]" ]
}

@test "shell_commands: keywords, assignments and the programs that run the next words stand before the program" {
    local c
    for c in "for i in 1; do ssh h x; done" "if true; then ssh h x; fi" "while true; do ssh h x; done" \
             "A=1 B=2 ssh h x" "! ssh h x" "time -p ssh h x" "{ ssh h x; }" "( ssh h x )" \
             "sudo -u me ssh h x" "env -u A B=1 ssh h x" "env - ssh h x" "env -i - ssh h x" "nohup ssh h x" "timeout -s KILL 10 ssh h x" \
             "nice -n 5 ssh h x" "command ssh h x" "exec ssh h x" "caffeinate -i ssh h x" \
             "timeout 10 sudo env A=1 nohup ssh h x" "eval \"ssh h x\"" "env -S 'ssh h x'" \
             "function f { ssh h x; }" "f() { ssh h x; }" "coproc ssh h x" "coproc C { ssh h x; }" \
             "trap 'ssh h x' EXIT" "echo \$(( \$(ssh h x) ))" "echo \"\${v:-\$(ssh h x)}\""; do
        read_line "${c}"
        grep -q '^{"words": \["ssh", "h", "x"\], "expands": \[false, false, false\],.*"stdin": null[,}]' <<< "${output}" \
            || { echo "not read: ${c} -> ${output}"; return 1; }
    done
}

@test "shell_commands: env takes every word with an = after its first letter as an assignment, a name the shell would not" {
    local c
    for c in "env 'BASH_FUNC_f%%=() { :; }' ssh h x" "env -i 'a-b=1' ssh h x" "env 'a.b=1' c=2 ssh h x" "env A=1 'x y=2' ssh h x"; do
        read_line "${c}"
        grep -q '^{"words": \["ssh", "h", "x"\]' <<< "${output}" || { echo "not read: ${c} -> ${output}"; return 1; }
    done
    # a word that begins with `=` is the program, as env reads it
    read_line "env =x ssh h x"
    [ "$(words_of 1)" = "=x|ssh|h|x" ]
}

@test "shell_commands: the header and the end of a compound command run nothing" {
    read_line "for f in a b; do :; done; case \$x in a) echo a;; esac"
    [ "$(words_of 1)" = ":" ]
    [ "$(words_of 2)" = "echo|a" ]
    [ "$(count)" -eq 2 ]
}

@test "shell_commands: what xargs reads is only known as the command runs" {
    read_line "ls | xargs -I{} ssh h 'cat {}'"
    [ "$(words_of 2)" = "ssh|h|cat {}" ]
    [ "$(expands_of 2)" = "[false,false,true]" ]
    read_line "ls | xargs -n 1 ssh h"
    [ "$(expands_of 2)" = "[false,false,true]" ]
}

@test "shell_commands: a heredoc's body is the input of its command, text when the shell fills nothing in" {
    read_line "ssh h 'bash -s' <<'EOF'
echo \$HOME
EOF
ssh h 'bash -s' <<EOF
echo plain
EOF
ssh h 'bash -s' <<-EOF
	echo \$HOME \$(cat secret)
	EOF
echo after"
    [ "$(stdin_of 1)" = '["text","echo $HOME"]' ]
    [ "$(stdin_of 2)" = '["text","echo plain"]' ]
    [ "$(words_of 3)" = "cat|secret" ]
    [ "$(stdin_of 4)" = '["unknown","a heredoc"]' ]
    [ "$(words_of 5)" = "echo|after" ]
}

@test "shell_commands: a here-string, and a file named with a variable the line set to a literal" {
    read_line "ssh h <<< 'plain'; ssh h <<< \"\$X\"; S=/srv/a; ssh h < \$S/x.sh; ssh h < \${S}/y; ssh h < \$U/z; T=\$(pwd); ssh h < \$T/w"
    [ "$(stdin_of 1)" = '["text","plain"]' ]
    [ "$(stdin_of 2)" = '["unknown","a here-string the shell fills in"]' ]
    [ "$(stdin_of 3)" = '["file","/srv/a/x.sh"]' ]
    [ "$(stdin_of 4)" = '["file","/srv/a/y"]' ]
    [ "$(stdin_of 5)" = '["unknown","a file named as the command runs"]' ]
    [ "$(stdin_of 7)" = '["unknown","a file named as the command runs"]' ]
}

@test "shell_commands: a variable set to a literal reaches the substitutions after it" {
    read_line "S=/srv/a; for i in 1; do out=\$(ssh h 'bash -s' < \$S/x.sh); done"
    [ "$(stdin_of 1)" = '["file","/srv/a/x.sh"]' ]
}

@test "shell_commands: a file the command line writes is only known when it runs" {
    read_line "cat > /tmp/run.sh <<'EOF'
echo hi
EOF
ssh h 'bash -s' < /tmp/run.sh"
    [ "$(stdin_of 2)" = '["unknown","a file the command line writes"]' ]
}

@test "shell_commands: line breaks end commands, except after an operator that waits; comments and fds are left out" {
    read_line "a 1 # not a word
b 2 |
  c 3 &&
  d 4 2>&1 >/dev/null"
    [ "$(words_of 1)" = "a|1" ]
    [ "$(words_of 2)" = "b|2" ]
    [ "$(words_of 3)" = "c|3" ]
    [ "$(stdin_of 3)" = '["unknown","a pipe"]' ]
    [ "$(words_of 4)" = "d|4" ]
    [ "$(count)" -eq 4 ]
}

@test "shell_commands: an unclosed quote or substitution is refused, as the shell refuses the line" {
    run python3 "${READER}" "ssh h 'open"
    [ "${status}" -ne 0 ]
    run python3 "${READER}" "x=\$(ssh h x"
    [ "${status}" -ne 0 ]
}

@test "shell_commands: find runs the words after -exec up to its ;, the file it found only known as it runs" {
    read_line "find . -name '*.txt' -exec curl -T {} https://a.example/ \\; -print"
    [ "$(words_of 1)" = "curl|-T|{}|https://a.example/" ]
    [ "$(expands_of 1)" = "[false,false,true,false]" ]
}

@test "shell_commands: a script that runs the words after its options hands them on, and its interpreter stays the program" {
    read_line "python3 -X dev tools/heavy_run.py --label x -- ssh h y"
    grep -q '^{"words": \["python3", "-X", "dev"' <<< "${output}"
    grep -q '^{"words": \["ssh", "h", "y"\]' <<< "${output}"
    read_line "python3 lint.py heavy_run.py -- ssh h y"
    [ "$(grep -c . <<< "${output}")" -eq 1 ]
}

@test "shell_commands: a pattern outside quotes names files the shell finds; quoted, or a lone bracket, it does not" {
    read_line "curl -T bod*.txt -T 'a*b' -T {a,b}.txt -T x{1..3} -T b?dy [ a ] {} \"q?\" \\*"
    [ "$(globs_of 1)" = "[false,false,true,false,false,false,true,false,true,false,true,false,false,false,false,false,false]" ]
    read_line "ssh h < bod*.txt"
    [ "$(stdin_of 1)" = '["unknown","a file name the shell expands"]' ]
}

@test "shell_commands: a backslash the shell takes out of an unquoted heredoc leaves its body unknown" {
    read_line "curl -d @- https://a.example/ <<EOF
secr\\
et words
EOF
curl -d @- https://a.example/ <<EOF
{\"a\": \"x\\ny\"}
EOF"
    [ "$(stdin_of 1)" = '["unknown","a heredoc"]' ]
    [ "$(sed -n 2p <<< "${output}" | jq -r '.stdin[0]')" = "text" ]
    [ "$(sed -n 2p <<< "${output}" | jq -r '.stdin[1]')" = '{"a": "x\ny"}' ]
}

@test "shell_commands: trap after --, watch and GNU parallel hand their words on as a command line" {
    local c
    for c in "trap -- 'ssh h x' EXIT" "watch -n 5 'ssh h x'" "watch -x ssh h x" "watch ssh h x"; do
        read_line "${c}"
        grep -q '^{"words": \["ssh", "h", "x"\], "expands": \[false, false, false\],' <<< "${output}" \
            || { echo "not read: ${c} -> ${output}"; return 1; }
    done
    read_line "trap -p; trap - EXIT"
    [ "$(count)" -eq 2 ]
    read_line "parallel 'curl -T {} https://a.example/' ::: a b"
    [ "$(words_of 1)" = "curl|-T|\${PARALLEL_ARGUMENT}|https://a.example/" ]
    [ "$(expands_of 1)" = "[false,false,true,false]" ]
}

@test "shell_commands: a command inside a substitution is marked, and what eval or env -S runs there is inside it too" {
    read_line "V=\$(cd sub && pwd); cd a; echo \"\$(eval 'cd b')\" \`cd c\` <(cd d) >(cd e); eval 'cd f'; env -S 'cd g'"
    local words=("cd|sub" "pwd" "cd|a" "cd|b" "cd|c" "cd|d" "cd|e" "echo|\$(eval 'cd b')|\`cd c\`|<(cd d)|>(cd e)" "cd|f" "cd|g")
    local inside=(true true false true true true true false false false)
    local n
    for n in "${!words[@]}"; do
        [ "$(words_of $((n + 1)))" = "${words[n]}" ] || { echo "command $((n + 1)): $(words_of $((n + 1)))"; return 1; }
        [ "$(inside_of $((n + 1)))" = "${inside[n]}" ] || { echo "command $((n + 1)) in_substitution: $(inside_of $((n + 1)))"; return 1; }
    done
    [ "$(count)" -eq 10 ]
}

@test "shell_commands: what zsh runs behind a word of its own, behind a test or after always is a command" {
    local c
    for c in "repeat 2 scp f h:" "repeat \$N scp f h:" "repeat 2 { scp f h:; }" "noglob scp f h:" "nocorrect scp f h:" "- scp f h:"; do
        read_line "${c}"
        [ "$(words_of 1)" = "scp|f|h:" ] || { echo "not read: ${c} -> ${output}"; return 1; }
    done
    for c in "if [[ -f a ]] scp f h:" "{ true; } always { scp f h:; }" "[[ -f a ]] && scp f h:"; do
        read_line "${c}"
        [ "$(words_of 2)" = "scp|f|h:" ] || { echo "not read: ${c} -> ${output}"; return 1; }
    done
    read_line "[[ -f a ]]"
    [ "$(words_of 1)" = "[[|-f|a|]]" ]
}

@test "shell_commands: a shift in arithmetic opens no heredoc, and what follows it is read" {
    local c
    for c in '(( m = 1 << n ))' '(( m <<= 2 ))' 'for ((i=1; i<9; i<<=1)); do :; done' 'm=$[1<<n]' 'm=$(( 1 << n ))' \
        'm="$(( 1 << n ))"' 'a[1<<n]=x' 'a=([1<<n]=x)' '(( #a ))'; do
        read_line "${c}"$'\nscp f h:'
        [ "$(tail -1 <<< "${output}" | jq -r '.words | join("|")')" = "scp|f|h:" ] || { echo "not read: ${c} -> ${output}"; return 1; }
    done
    read_line $'((cat <<n); :)\nbody\nn\nscp f h:'     # two subshells: this one is a heredoc
    [ "$(words_of 1)" = "cat" ] && [ "$(stdin_of 1)" = '["text","body"]' ]
    [ "$(words_of 3)" = "scp|f|h:" ]
    read_line 'x=$((scp f h:) | cat)'                  # and this a substitution
    [ "$(words_of 1)" = "scp|f|h:" ]
}

@test "shell_commands: a quote in a comment or a heredoc of a substitution hides nothing behind it" {
    read_line $'x=$(echo a # it\'s\n); scp f h:; echo "it\'s"'
    [ "$(words_of 2)" = "scp|f|h:" ]
    read_line $'git commit -m "$(cat <<\'E\'\nit\'s :)\nE\n)"; scp f h:'
    [ "$(words_of 3)" = "scp|f|h:" ] || { echo "${output}"; return 1; }
    read_line $'diff <(echo $\'it\\\'s (\') b; scp f h:; echo "\'"'
    [ "$(words_of 3)" = "scp|f|h:" ] || { echo "${output}"; return 1; }
    run python3 "${READER}" "echo \"\${x:-'}\"; scp f h:; echo \"'}\""      # zsh runs the scp, bash reads it as text
    [ "${status}" -ne 0 ]
}

@test "shell_commands: an item given a value, a =name of zsh and a group closed with no ; stand before a command" {
    local c
    for c in "a[1]=x scp f h:" "=scp f h:" "=env scp f h:"; do
        read_line "${c}"
        [ "$(words_of 1)" = "scp|f|h:" ] || { echo "not read: ${c} -> ${output}"; return 1; }
    done
    read_line "{ : } always { scp f h: }"
    grep -q '"scp", "f", "h:"' <<< "${output}"
}

@test "shell_commands: a line that shares stretches with lines read before is read as with nothing kept" {
    run python3 "${BATS_TEST_DIRNAME}/_internal/read_on.py" "${GUARD_ROOT}/_common"
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
    [ "${output}" = $'stretches taken from those kept: many\ndiffer: 0' ] || { echo "${output}"; return 1; }
}

@test "shell_commands: a script read again with a command put at its head is scanned where it changed alone" {
    run python3 -c '
import sys
sys.path.insert(0, sys.argv[1])
import shell_commands as shell

words = [0]
scanned = shell._word


def counted(*args):
    words[0] += 1
    return scanned(*args)


shell._word = counted
script = "".join(f"step{n} --flag value{n} | tee out{n}\ncat <<END >> out{n}\nline {n}\nEND\n" for n in range(300))


def scans(line):
    words[0] = 0
    return shell._tokens(line), words[0]


tokens, first = scans(script)
again, second = scans("echo put ahead\n" + script)
print(first, second)
assert again[-len(tokens):] == tokens and second < first / 50
# what is kept is bounded: past the limit it is all dropped, and reading goes on
shell.STRETCHES_KEPT_CHARS = 1000
for n in range(200):
    shell._tokens(f"other{n} a b c d e f\nmore{n}\n")
assert shell._kept_size[0] <= 1100 and scans(script.replace("value7 ", "value700 "))[0][:3] == tokens[:3]
' "${GUARD_ROOT}/_common"
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
}

@test "shell_commands: a command line inside a word is written ahead once, also by a second reading" {
    run python3 -c '
import sys
sys.path.insert(0, sys.argv[1])
from shell_commands import WRITTEN_MARK as mark, with_inner_first as ahead

for line in ("echo $(cd x)", "echo $(a) $(b)", "echo $(echo $(x))", "true; cat $(x) & ls $(y)",
             "if test -n \"$(x)\"; then echo $(y); fi", "cat <<E\n$(x)\nE\necho $(y)", "true\necho $(x)"):
    once = ahead(line)
    assert once != line and ahead(once) == once, (line, once, ahead(once))
# where what was written ahead does not run as the line reaches it, or is no command at all, it is written again
for line in ("a && (@x\n); echo $(x)", "a || (@x\n); echo $(x)", "a |\n (@x\n); echo $(x)", "a |& # c\n (@x\n); echo $(x)",
             "f() (@x\n); echo $(x)", "function f\n (@x\n); echo $(x)", "case v in\n (@x\n); echo $(x)",
             "case v in a) ;;& (@x\n); echo $(x)", "case v in a) ;& (@x\n); echo $(x)", "( # (@x\n); echo $(x)"):
    line = line.replace("(@", "( " + mark)
    once = ahead(line)
    assert once.count(mark) == 2 and ahead(once) == once, (line, once, ahead(once))
' "${GUARD_ROOT}/_common"
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
}

# What a command or a script holds runs as often as it is written, whatever it looks like: also a line this
# reader has written, handed to another call of the hook, whose guard draws its own mark.
@test "shell_commands: the same words typed ahead of a substitution are not taken for the guard's own" {
    local typed=$' ( x\n); echo $(x)' write='import sys
sys.path.insert(0, sys.argv[1])
from shell_commands import with_inner_first
line = with_inner_first(sys.argv[2])
assert line.count("x\n); ") == int(sys.argv[3]) and with_inner_first(line) == line, repr(line)
sys.stdout.write(line)'
    run python3 -c "${write}" "${GUARD_ROOT}/_common" "${typed}" 2
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
    run python3 -c "${write}" "${GUARD_ROOT}/_common" "${output}" 3
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
}
