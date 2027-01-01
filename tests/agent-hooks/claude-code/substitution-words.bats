#!/usr/bin/env bats
# agent-hooks/claude-code/substitution_words.py — a command line with an unquoted `$( … )`, a backtick or a
# process substitution among its words is judged with those words kept in their command. shlex splits a
# word at the `(`, so what stood after the `)` was read as a command of its own and the checks did not see
# the call it belonged to. The fixtures are _internal/area-guard.bash.

load ../../_internal/helpers
load _internal/area-guard

# held <command> — refused when run from the public repository; unheld <command> — passes there.
held() { bash_in "${PERSONAL}" "$1" "${2:-s1}"; denied || { echo "passed: $1"; return 1; }; }
unheld() { bash_in "${PERSONAL}" "$1" "${2:-s1}"; passed || { echo "refused: $1: ${output}"; return 1; }; }

@test "substitution: a switch of the hooks is seen past an assignment whose substitution is glued to more" {
    local call
    for call in 'git push --no-verify' 'git commit -n -m x' 'git -c core.hooksPath=/dev/null commit -m x'; do
        held "X=\$(pwd)/x ${call}"
        held "X=\`echo a b\`/x ${call}"
        held "env X=\$(pwd)/x ${call}"
    done
    held 'X=$((1 + 1))x git push --no-verify'
    held 'X=${Y:-$(pwd)} git push --no-verify'
}

@test "substitution: a command keeps the words that follow a substitution among them" {
    local call
    for call in 'git -C $(pwd) push --no-verify' 'git -C `pwd` commit -n -m x' 'git -c user.name=$(whoami) commit -n -m x' \
        'git commit -F <(printf x) --no-verify' 'bash -c "git -C $(pwd) push --no-verify"' \
        "rm -f \$(echo) ${GUARD_CONFIG_DIR}/areas.txt" 'security delete-generic-password -a $(whoami) -s x'; do
        held "${call}"
    done
}

@test "substitution: a send from a session that read inside an area is seen past a substitution" {
    record_of s2 client
    local call
    for call in 'X=$(pwd)/x git push origin main' 'git -C $(pwd) push origin main' 'git -C $(pwd) commit -m x' \
        "cp -f \$(echo) ${CASE}/received/memo.md ${PERSONAL}/memo.md"; do
        held "${call}" s2
    done
}

@test "substitution: what a substitution stands in front of is still read as it was" {
    held 'env $(cat .env) git push --no-verify'
    held 'timeout $(cat limit) git push --no-verify'
    held 'echo $(git push --no-verify) done'
    held 'X=$(git commit -n -m x)/y ls'
}

@test "substitution: a command that switches nothing off passes with a substitution among its words" {
    local call
    for call in 'X=$(pwd)/x ls' 'echo $(date) done' 'git log --since=$(date +%F) -1' 'ls $(pwd)/x | head -1' \
        'diff <(git log -1) <(git log -2)' 'V=$(git rev-parse HEAD) && echo "${V}"' \
        'git -C $(pwd) status --short' 'echo "it'\''s $(date)" $(date) x'; do
        unheld "${call}"
    done
}

# The copy runs after the line as written, with the values it gave: the folder `mktemp` made is still the new one.
@test "substitution: a commit in a folder mktemp makes passes with a substitution among other words" {
    local made='T="$(mktemp -d)"; R="${T}/r"; git init -q "${R}"; git -C "${R}" commit -q --allow-empty -m a'
    unheld "${made}; echo \$(date) done"
    unheld "echo \$(date) done; ${made}"
    unheld 'T=$(mktemp -d); git init -q "${T}"; ls $(pwd) x; git -C "${T}" commit -q --allow-empty -m a'
    held 'T="$(mktemp -d)"; T="$(cat list)"; echo $(date) x; git -C "${T}" commit -m a'
    held 'git -C "$(cat list)" commit -m a; echo $(date) x'
}

# A `"` inside the substitution of a quoted string opens a string of its own; it does not close the one around it.
@test "substitution: a command keeps the words that follow a quoted substitution with quotes inside" {
    held 'git commit -m "$(echo "a; b")" --no-verify'
    held 'git commit -m "$(echo "a | b")" -n'
    held 'git -C "$(printf "%s" "a&b")" push --no-verify'
    held 'X="$(echo "a; b")" git push --no-verify'
}

@test "substitution: a | of a quoted expression inside a quoted substitution is no pipe, a pipe there is one" {
    record_of s2 client
    local call
    for call in 'F="$(grep -lE "a|unzip b" x)"; python3 r.py' 'F="$(grep -E "a|tee y" x)"; echo done' \
        'F="$(grep -E "a|rm -f y" x)"'; do
        unheld "${call}" s2
    done
    for call in 'F="$(cat x | tee y)"' 'F="$(grep -E "a|b" x | tee y)"' 'F="$(echo "$(cat x | tee y)")"'; do
        held "${call}" s2
    done
}

@test "substitution: what runs inside a quoted substitution is still seen past quotes inside it" {
    held 'echo "$(echo "a; b"; git push --no-verify)"'
    held 'echo "$(echo "$(echo "a|b"; git commit -n -m x)")"'
    held 'echo "a $(echo "b") c"; git push --no-verify'
    held 'echo "`echo "a; b"; git push --no-verify`"'
    held 'echo "$(bash -c "git push --no-verify")"'
}

@test "substitution: code a program is handed in double quotes inside a quoted substitution is read as before" {
    local form n=0
    for form in "python3 -c \"print(open('FILE').read())\"" "node -e \"console.log(require('fs').readFileSync('FILE','utf8'))\""; do
        n=$((n + 1))
        unheld "X=\"\$(${form/FILE/${CASE}/received/memo.md})\"; ls" "c$n"
        [ "$(jq -c .areas "${AREA_GUARD_STATE}/c$n.json")" = '["client"]' ] || { echo "no mark: ${form}"; return 1; }
    done
    for form in "bash -c" "eval" "env A=1 sh -c"; do
        held "X=\"\$(${form} \"true; git config --global core.hooksPath /dev/null\")\""
    done
}

@test "substitution: the ) that ends a pattern of case closes no substitution" {
    local form wrong=()
    for form in 'echo "$(case a in a) : ;; esac; SEND)"' 'X="$(case "$1" in x) y;; *) :;; esac; SEND)"' \
        'X="$(case a in a) case b in b) :;; esac;; esac; SEND)"' 'echo "$(case a in (a) :;; esac; SEND)"' \
        'echo "$(case a in a) : ;& b) : ;;& (c|d) :;; esac; SEND)"' 'echo "$(case a in a) SEND;; esac)"' \
        'echo "`case a in a) : ;; esac; SEND`"' 'echo $(case a in a) : ;; esac; SEND)' \
        $'echo "$(\ncase "$x" in\n  a*) : ;;\n  *) echo ")" ;;\nesac\nSEND\n)"' \
        'echo "$(if true; then case a in a) :;; esac; fi; SEND)"' 'echo "$(case a in @(a|b)) :;; esac; SEND)"' \
        'echo "$(echo case in; SEND)"' 'echo "$(grep -c case x; SEND)"'; do
        bash_in "${PERSONAL}" "${form//SEND/git push --no-verify}"
        denied || wrong+=("${form}")
    done
    [ "${#wrong[@]}" -eq 0 ] || { printf 'passed: %s\n' "${wrong[@]}"; return 1; }
    for form in 'echo "$(case a in a) : ;; esac; git status)"' 'X="$(case "$1" in x) y;; *) :;; esac; git status)"' \
        'echo "$(case a in (a) git status;; esac)"' 'echo "$(case a in a) :;; esac)" done' \
        'X="$(grep -c case x)"; git status'; do
        unheld "${form}"
    done
}

@test "substitution: a switch of the hooks that python runs inside a quoted substitution is seen" {
    held "X=\"\$(python3 -c \"import os; os.system('git push --no-verify')\")\""
}

@test "substitution: a read inside a quoted substitution marks the session, and a send after one is seen, past quotes inside it" {
    local form n=0
    for form in 'X="$(echo "a|b"; cat FILE)"; ls' 'X="$(cat FILE "q;r")"; ls' 'Y=$(echo "$(echo "a;b"; cat FILE)"); ls'; do
        n=$((n + 1))
        unheld "${form/FILE/${CASE}/received/memo.md}" "r$n"
        [ "$(jq -c .areas "${AREA_GUARD_STATE}/r$n.json")" = '["client"]' ] || { echo "no mark: ${form}"; return 1; }
    done
    record_of s2 client
    held 'X="$(echo "a;b")" git push origin main' s2
}

@test "substitution: the line as written stands at the head of what is read, so no reading of it is lost" {
    run python3 - "${GUARD_ROOT}" <<'PY'
import sys
sys.path[:0] = [sys.argv[1] + "/agent-hooks/claude-code", sys.argv[1] + "/_common"]
from substitution_words import with_substitutions_held as held

for line in ("git -C $(pwd) push", "diff <(sed -n 1p a) b && echo x", "case $(uname) in Darwin) X=$(a)/b ls;; esac"):
    assert held(line).startswith(line + " ; ( "), (line, held(line))
for line in ("ls", "echo \"$(date) x\"", "V=$(date)", "V=$(date) && ls", "echo '$(date) x'", "echo ${HOME}/x y",
             "echo \\$(date) x", "echo $(unclosed x"):
    assert held(line) == line, (line, held(line))
# quotes inside a quoted substitution: the readings of before, and the one with those quotes escaped after them
nested = 'git -C $(pwd) commit -m "$(echo "a;b")" -n'
quoted = "git -C '$(pwd)' commit -m "
assert held(nested) == nested + " ; ( " + quoted + '"$(echo "a;b")" -n ) ; ( ' + quoted + '"$(echo \\"a;b\\")" -n )', held(nested)
assert held('X="$(echo "a;b")"') == 'X="$(echo "a;b")" ; ( X="$(echo \\"a;b\\")" )', held('X="$(echo "a;b")"')
assert held('X="$(echo "it\'s")" ls') == 'X="$(echo "it\'s")" ls'      # shlex finds no end: nothing can follow it
PY
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
}

@test "substitution: what follows a process substitution is a word of its command, not a file it runs" {
    printf 'git config core.hooksPath /dev/null\n' > "${PERSONAL}/skill.md"
    unheld 'diff <(cd . && cat a.md) ./skill.md'
    unheld 'cat <(echo hi) ./skill.md'
    unheld 'diff <(true; cat a.md) <(cat a.md) ./skill.md'
    held './skill.md'
    held 'bash ./skill.md'
    held 'diff <(true; bash ./skill.md) a.md'
    held 'diff <(cd . && cat a.md) b.md; bash ./skill.md'
    held 'xargs -a <(cd . && ls) bash ./skill.md'
}

@test "substitution: a start read in the words after an unquoted substitution says to wrap it, as a send read there does" {
    local call hint='wrap the substitution'
    printf 'claude -p hi\n' > "${PERSONAL}/notes.md"
    held 'git log -1; sort -k $(grep -c x ./notes.md) ./notes.md | awk 1'
    [[ "${output}" == *"${hint}"* ]]
    unheld 'git log -1; sort -k "$(grep -c x ./notes.md)" ./notes.md | awk 1'
    # The words read as a command may also be a send, which is refused before a start is looked for.
    printf 'cd "$(cat where)" && git push origin main\n' > "${PERSONAL}/sends.md"
    held 'git log -1; sort -k $(grep -c x ./sends.md) ./sends.md | awk 1'
    [[ "${output}" == *"only known as it runs"*"${hint}"* ]]
    unheld 'git log -1; sort -k "$(grep -c x ./sends.md)" ./sends.md | awk 1'
    held 'cd "$(cat where)" && git push origin $(git branch --show-current) main'
    [[ "${output}" != *"${hint}"* ]]
    # A start that wrapping does not end, and a line with a word that may run what is read, get no such line.
    for call in 'claude -p hi; sort -k $(echo 1) ./notes.md' 'sort -k $(echo 1) ./notes.md; $(claude -p hi) x' \
        'sort -k $(echo 9) ./notes.md | bash'; do
        held "${call}"
        [[ "${output}" != *"${hint}"* ]] || { echo "hinted: ${call}"; return 1; }
    done
}

# A program that runs nothing it is handed takes the words after the substitution as its own, as it does without one.
@test "substitution: the words after a substitution of a program that runs nothing are no command" {
    printf 'claude -p hi\n' > "${PERSONAL}/notes.md"
    printf 'cd "$(cat where)" && git push origin main\n' > "${PERSONAL}/sends.md"
    unheld 'git log -1; tail -n +$(grep -c x ./notes.md) ./notes.md | awk 1'
    unheld 'git log -1; tail -n +$(grep -c x ./sends.md) ./sends.md | awk 1'
    held 'tail -n $(echo 9) ./notes.md | bash'
    held 'tail -n $(echo 9) a.md; ./notes.md'
    held 'sudo $(echo -n) ./notes.md'
}

# A word the shell fills with nothing leaves the word after it as the command, as `$(true)` does.
@test "substitution: a git behind a word that may be filled with nothing is read as the git call" {
    local call
    for call in '`true` git commit --no-verify -m x' '`: a b` git commit -n -m x' '$EMPTY git commit --no-verify -m x' \
        '${EMPTY} git push --no-verify' 'EMPTY=; $EMPTY git commit --no-verify -m x' \
        'A= B=; $A $B git push --no-verify' 'true && $EMPTY git -c core.hooksPath=/dev/null commit -m x'; do
        held "${call}"
    done
    record_of s2 client
    held '`true` git push origin main' s2
    held '$EMPTY git push origin main' s2
}

# Only a git is read past such a word: a `cd` behind one is no move of the line, and a word the line sets is its program.
@test "substitution: a word the line sets, or one in front of another command, is read as before" {
    local call
    for call in 'E=echo; $E git commit --no-verify' '`true` ls' '$EMPTY git status' 'echo `true` git commit --no-verify' \
        '$EMPTY cd /nowhere; git status' '`true` git commit -m x'; do
        unheld "${call}"
    done
}

@test "substitution: a second copy of a line is made only where its quoted substitutions are cut apart without it" {
    run python3 - "${GUARD_ROOT}" <<'PY'
import sys

sys.path[:0] = [sys.argv[1] + "/agent-hooks/claude-code", sys.argv[1] + "/_common"]
from substitution_words import with_substitutions_held as held

# the quotes inside hold nothing that ends a word: the line as written already gives the string as one word
for line in ('X="$(dirname "$0")"', 'X="$(cat "$0"; ls)"', 'echo "$(basename "$f")" -n', 'git -m "$(cat "a.txt")" --no-verify', 'X="$(cat "$A" "$B".c)"x'):
    assert held(line) == line, (line, held(line))
# they hold what ends one, or what stands among them cannot be told: the copy stays
for line in ('X="$(echo "a b")"', 'X="$(echo "a|b")"', 'X="$(echo "a;b")"', 'X="$(cat "f" "q&r")"', 'X="$(cat "(x)")"',
             'X="$(echo "a<b")"', 'X="$(echo "a>b")"', "X=\"$(echo \"'a'\")\"", 'X="$(echo "a\\ b")"',
             'X="$(cd "$(dirname "$0")" && pwd)"', 'X="$(echo "a\tb")"', 'X="$(echo "#x y")"',
             'X="$(cat "\\$f")"', 'X="$(cat \\$f "a")"'):
    assert held(line) != line, line
# one quoted substitution of the line that needs it is enough, and the copy escapes them all as before
both = 'A="$(cat "a")" B="$(echo "c;d")"'
assert held(both) == both + ' ; ( A="$(cat \\"a\\")" B="$(echo \\"c;d\\")" )', held(both)
PY
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
}
