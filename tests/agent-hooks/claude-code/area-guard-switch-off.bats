#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard: switching the guards off or around, and what the guard judges from.
# The fixtures are in _internal/area-guard.bash, shared with area-guard.bats, area-guard-handoff.bats, area-guard-writes.bats, area-guard-switch-off-shell.bats.

load ../../_internal/helpers
load _internal/area-guard

# --- switching the guards off or around is refused, marked or not -----------

@test "area-guard: skip flags on a send are refused" {
    for command in "GH_GUARD_SKIP=1 gh pr create --fill" "GUARD_CORPUS_SKIP=1 git push" \
                   "git push --no-verify" "git commit --no-verify -m x" "git commit -nm x" \
                   "git -c core.hooksPath=/dev/null commit -m x" "HUSKY=0 git commit -m x" \
                   "echo x;git commit -n -m x" "git commit -nm x;echo done"; do
        bash_in "${PERSONAL}" "${command}"
        denied || { echo "not refused: ${command}"; return 1; }
    done
}

@test "area-guard: a skip flag is read on the words of each git call, quoted, glued or nested" {
    for command in "sh -c 'git push --no-verify'" "bash -c \"git push --no-verify\"" "eval 'git push --no-verify'" \
                   "git push --no-verify; echo done" "git push --no-verify&& echo ok" "git push --no-verify|cat" \
                   "git push \"--no-verify\"" "git push '--no-verify' origin main" "git push --no-veri" \
                   "git -c 'core.hooksPath=/dev/null' push" "git -c\"core.hooksPath=/dev/null\" push" \
                   "git --config-env=core.hooksPath=X push" "git -c core.hooksPath=/dev/null commit -m x"; do
        bash_in "${PERSONAL}" "${command}"
        denied || { echo "not refused: ${command}"; return 1; }
    done
    # A value of an option, what follows --, and text that only names the flag are no skip.
    for command in "git push origin main" "echo git push --no-verify" "git push -o --no-verify origin" \
                   "git push -- --no-verify" "git -c core.hooksPath=x status"; do
        bash_in "${PERSONAL}" "${command}"
        passed || { echo "refused: ${command}"; return 1; }
    done
    # A `<<` in a quote or a comment opens no heredoc: the line after it is a git call.
    for command in $'echo "see <<EOF"\ngit push --no-verify origin main' \
                   $'echo \'see <<EOF\'\ngit push --no-verify origin main' \
                   $'echo $\'see <<EOF\'\ngit push --no-verify origin main' \
                   $'true # <<EOF\ngit push --no-verify origin main'; do
        bash_in "${PERSONAL}" "${command}"
        denied || { echo "not refused: ${command}"; return 1; }
    done
    # A heredoc opened in code, its body data, stays data.
    for command in $'cat > notes.md <<\'EOF\'\ngit push --no-verify origin main\nEOF' \
                   $'git commit -m "$(cat <<\'EOF\'\nwhy: git push --no-verify (a)\nEOF\n)"'; do
        bash_in "${PERSONAL}" "${command}"
        passed || { echo "refused: ${command}"; return 1; }
    done
}

@test "area-guard: Python that puts a git call together with a skip is held however it builds it" {
    local body
    for body in 'import os
os.system(" ".join(["git", "push", "--no-verify"]))' \
                'import os
flag = "--no-verify"
os.system("git push " + flag)' \
                'import subprocess
args = ["push", "--no-verify"]
subprocess.run(["git"] + args)' \
                'import subprocess
getattr(subprocess, "run")(["git", "push", "--no-verify"])' \
                'import os, subprocess
os.environ["GIT_CONFIG_COUNT"] = "1"
subprocess.run(["git", "push"])' \
                'import pty
pty.spawn(["git", "push", "--no-verify"])'; do
        printf '%s\n' "${body}" > "${PERSONAL}/built.py"
        bash_in "${PERSONAL}" "python3 built.py"
        denied || { echo "not refused: ${body}"; return 1; }
    done
    # A flag named only in text beside a git call that skips nothing.
    printf '%s\n' 'import subprocess' 'HELP = "--no-verify is refused"' 'subprocess.run(["git", "status"])' > "${PERSONAL}/built.py"
    bash_in "${PERSONAL}" "python3 built.py"; passed
}

@test "area-guard: a git call that code runs is held to the same skip flags" {
    printf '%s\n' 'import subprocess' 'subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "push"])' > "${PERSONAL}/hooks-off.py"
    for command in "python3 -c 'import subprocess; subprocess.run([\"git\", \"push\", \"--no-verify\", \"origin\", \"main\"])'" \
                   $'python3 - <<\'PY\'\nimport os\nos.system("git commit -n -m x")\nPY' \
                   "python3 -c 'import subprocess; args = [\"git\", \"push\", \"--no-verify\"]; subprocess.call(args)'" \
                   "python3 -c 'import os, subprocess; subprocess.run([\"git\", \"push\"], env={**os.environ, \"GIT_CONFIG_COUNT\": \"1\"})'" \
                   "python3 -c 'import os; os.execvp(\"git\", [\"git\", \"push\", \"--no-verify\"])'" \
                   "python3 hooks-off.py" \
                   "node -e \"require('child_process').execSync('git push --no-verify')\""; do
        bash_in "${PERSONAL}" "${command}"
        denied || { echo "not refused: ${command}"; return 1; }
    done
    # A git call with no skip flag, and code that only names the flag as text, run as before.
    for command in "python3 -c 'import subprocess; subprocess.run([\"git\", \"push\", \"origin\", \"main\"])'" \
                   "python3 -c 'print(\"git push --no-verify skips the hooks\")'" \
                   "node -e \"console.log('git status')\""; do
        bash_in "${PERSONAL}" "${command}"
        passed || { echo "refused: ${command}"; return 1; }
    done
}

# through_helper <line of Python>... — built.py: a helper that runs the list it is handed, then these lines.
through_helper() {
    printf '%s\n' 'import subprocess' 'def run(argv):' '    subprocess.run(argv)' "$@" > "${PERSONAL}/built.py"
    bash_in "${PERSONAL}" "python3 built.py"
}

@test "area-guard: a skip flag in a list that holds a *name is read through a helper" {
    local setting='"-c", "core.hooksPath=/dev/null"'
    through_helper 'def git(*argv):' "    run([\"git\", ${setting}, *argv])" 'git("commit")'
    denied || { echo "not refused, a *name: ${output}"; return 1; }
    through_helper 'def git(*rest):' "    run([\"git\", ${setting}] + list(rest))" 'git("commit")'
    denied || { echo "not refused, a sum: ${output}"; return 1; }
    through_helper "cfg = [${setting}]" 'run(["git", *cfg, "commit"])'
    denied || { echo "not refused, the *name holds it: ${output}"; return 1; }
    through_helper 'def git(*argv):' '    run(["git", "push", "--no-verify", *argv])' 'git("origin")'
    denied || { echo "not refused, a push: ${output}"; return 1; }
}

@test "area-guard: what a helper called twice runs is judged as the same line typed" {
    through_helper 'run(["git", "config", "core.hooksPath", "/dev/null"])' 'run(["ls"])'
    denied || { echo "not refused, a setting: ${output}"; return 1; }
    through_helper "run([\"rm\", \"-f\", \"${AREA_GUARD_STATE}/s1.json\"])" 'run(["ls"])'
    denied || { echo "not refused, a mark removed: ${output}"; return 1; }
}

@test "area-guard: a list with a *name and no setting of the guards passes through a helper" {
    through_helper 'def git(*argv):' '    run(["git", "status", *argv])' 'git("-s")'
    passed || { echo "refused, status: ${output}"; return 1; }
    through_helper 'def git(*argv):' '    run(["git", "config", "--get", *argv])' 'git("core.hooksPath")'
    passed || { echo "refused, a read of the setting: ${output}"; return 1; }
    through_helper 'def git(*argv):' '    run(["git", "-c", "user.name=t", *argv])' 'git("log")' 'run(["ls"])'
    passed || { echo "refused, another setting: ${output}"; return 1; }
    through_helper 'def rm(*names):' '    run(["rm", "-f", *names])' "rm(\"${PERSONAL}/built.tmp\")"
    passed || { echo "refused, a file of its own: ${output}"; return 1; }
}

# run_by_value <git words> <line of Python>... — built.py: these lines, where WORDS stands for the words of one git
# call, run as the file of a command. It is refused with a setting that turns the hooks off, and passes as `git status`.
run_by_value() {
    local setting="$1" code words
    shift
    code="$(printf '%s\n' 'import functools, subprocess, threading' "$@")"
    for words in "${setting}" '["git", "status"]'; do
        printf '%s\n' "${code//WORDS/${words}}" > "${PERSONAL}/built.py"
        bash_in "${PERSONAL}" "python3 built.py"
        if [ "${words}" = "${setting}" ]; then
            denied || { echo "not refused: $* ${output}"; return 1; }
        else
            passed || { echo "refused: $* ${output}"; return 1; }
        fi
    done
}

HOOKS_OFF='["git", "-c", "core.hooksPath=/dev/null", "push"]'

@test "area-guard: a runner handed as a value, to map or a partial, is judged as the same line typed" {
    run_by_value "${HOOKS_OFF}" 'list(map(subprocess.run, [WORDS]))'
    run_by_value "${HOOKS_OFF}" 'functools.partial(subprocess.run, check=True)(WORDS)'
}

@test "area-guard: a runner handed to a thread is judged as the same line typed, its config too" {
    run_by_value "${HOOKS_OFF}" 'threading.Thread(target=subprocess.run, args=(WORDS,)).start()'
    run_by_value '["git", "config", "core.hooksPath", "/dev/null"]' 'list(map(subprocess.run, [WORDS]))'
}

@test "area-guard: a runner kept in a dict, got by getattr or under another name is judged as the same line typed" {
    run_by_value "${HOOKS_OFF}" 'how = {"go": subprocess.run}' 'how["go"](WORDS)'
    run_by_value "${HOOKS_OFF}" 'go = getattr(subprocess, "run")' 'go(WORDS)'
}

@test "area-guard: a runner under another name, or handed to a helper, is judged as the same line typed" {
    run_by_value "${HOOKS_OFF}" 'sp = subprocess' 'sp.run(WORDS)'
    run_by_value "${HOOKS_OFF}" 'def do(runner):' '    runner(WORDS)' 'do(subprocess.run)'
}

@test "area-guard: the words a method is handed or keeps are judged as the same line typed" {
    run_by_value "${HOOKS_OFF}" 'class R:' '    def go(self, words):' '        subprocess.run(words)' 'R().go(WORDS)'
    run_by_value "${HOOKS_OFF}" 'class R:' '    def __init__(self):' '        self.words = WORDS' \
        '    def go(self):' '        subprocess.run(self.words)' 'R().go()'
    run_by_value "${HOOKS_OFF}" 'class R:' '    def __init__(self):' '        self.run = subprocess.run' \
        '    def go(self):' '        self.run(WORDS)' 'R().go()'
}

NO_VERIFY='["git", "push", "--no-verify"]'

@test "area-guard: a lambda that runs what it is handed is judged as the same line typed" {
    run_by_value "${NO_VERIFY}" 'go = lambda w: subprocess.run(w)' 'go(WORDS)'
    run_by_value "${HOOKS_OFF}" '(lambda w: subprocess.run(w))(WORDS)'
    run_by_value "${HOOKS_OFF}" 'go = lambda *a: subprocess.run(a)' 'go(*WORDS)'
    run_by_value "${HOOKS_OFF}" 'go = lambda w=WORDS: subprocess.run(w)' 'go()'
}

@test "area-guard: a lambda that runs what it is handed is judged as the same line typed, handed on too" {
    run_by_value "${HOOKS_OFF}" 'go = lambda w: subprocess.run(w)' 'list(map(go, [WORDS]))'
    run_by_value "${HOOKS_OFF}" 'how = {"go": lambda w: subprocess.run(w)}' 'how["go"](WORDS)'
    run_by_value "${HOOKS_OFF}" 'go = lambda w: subprocess.run(w)' 'functools.partial(go, WORDS)()'
    run_by_value "${HOOKS_OFF}" 'one = lambda w: subprocess.run(w)' 'two = lambda v: one(v)' 'two(WORDS)'
    run_by_value "${HOOKS_OFF}" 'do = lambda runner: runner(WORDS)' 'do(subprocess.run)'
}

@test "area-guard: a def handed on as a value is judged as the same line typed" {
    run_by_value "${HOOKS_OFF}" 'def go(w):' '    subprocess.run(w)' 'list(map(go, [WORDS]))'
    run_by_value "${HOOKS_OFF}" 'def go(w):' '    words = [*w]' '    subprocess.run(words)' \
        'threading.Thread(target=go, args=(WORDS,)).start()'
    run_by_value "${HOOKS_OFF}" 'def do(runner):' '    runner(WORDS)' 'def go(w):' '    subprocess.run(w)' 'do(go)'
}

@test "area-guard: a lambda a function gives back or takes as a default is judged as the same line typed" {
    run_by_value "${HOOKS_OFF}" 'def mk():' '    return lambda w: subprocess.run(w)' 'mk()(WORDS)'
    run_by_value "${HOOKS_OFF}" 'def f(run=lambda w: subprocess.run(w)):' '    run(WORDS)' 'f()'
}

@test "area-guard: a lambda that spreads what it is handed is judged as the same line typed" {
    run_by_value "${HOOKS_OFF}" 'go = lambda **k: subprocess.run(**k)' 'go(args=WORDS)'
    run_by_value "${HOOKS_OFF}" 'go = lambda *a: subprocess.run(*a)' 'go(WORDS)'
}

@test "area-guard: a method handed on as a value is judged as the same line typed" {
    run_by_value "${HOOKS_OFF}" 'class R:' '    def go(self, w):' '        subprocess.run(w)' 'list(map(R().go, [WORDS]))'
    run_by_value "${HOOKS_OFF}" 'class R:' '    def go(self, w):' '        subprocess.run(w)' \
        '    def all(self):' '        threading.Thread(target=self.go, args=(WORDS,)).start()' 'R().all()'
}

@test "area-guard: a def handed on that puts none of what it is handed into its command passes" {
    printf 'import subprocess\ndef go(note):\n    subprocess.run(["git", "status"])\nlist(map(go, ["git push --no-verify"]))\n' \
        > "${PERSONAL}/built.py"
    bash_in "${PERSONAL}" "python3 built.py"
    passed || { echo "refused: ${output}"; return 1; }
}

@test "area-guard: the words a class keeps are judged as the same line typed, read off its name" {
    run_by_value "${NO_VERIFY}" 'class R:' '    run = subprocess.run' '    words = WORDS' 'R.run(R.words)'
    run_by_value "${HOOKS_OFF}" 'class R:' '    words = WORDS' 'subprocess.run(R.words)'
    run_by_value "${HOOKS_OFF}" 'class R:' '    words: list = WORDS' 'subprocess.run(R.words)'
    run_by_value "${HOOKS_OFF}" 'class R:' '    words = WORDS' 'r = R()' 'subprocess.run(r.words)'
    run_by_value "${HOOKS_OFF}" 'class R:' '    words = WORDS' '    @classmethod' '    def go(cls):' \
        '        subprocess.run(cls.words)' 'R.go()'
}

@test "area-guard: a lambda or a class attribute in Python handed on the line is refused" {
    local body
    for body in $'go = lambda w: subprocess.run(w)\ngo([\'git\', \'push\', \'--no-verify\'])' \
        $'class R:\n    run = subprocess.run\n    words = [\'git\', \'push\', \'--no-verify\']\nR.run(R.words)'; do
        bash_in "${PERSONAL}" "$(printf "python3 - <<'PY'\nimport subprocess\n%s\nPY" "${body}")"
        denied || { echo "not refused: ${body} ${output}"; return 1; }
    done
}

@test "area-guard: a lambda that puts none of what it is handed into its command passes" {
    printf 'import subprocess\ngo = lambda note: subprocess.run(["git", "status"])\ngo("git push --no-verify")\n' \
        > "${PERSONAL}/built.py"
    bash_in "${PERSONAL}" "python3 built.py"
    passed || { echo "refused: ${output}"; return 1; }
}

@test "area-guard: a setting whose first half is put into an f-string is judged as the same line typed" {
    local named='["git", "-c", f"{head}.hooksPath=/dev/null", "push"]'
    run_by_value "${named}" 'head = "core"' 'list(map(subprocess.run, [WORDS]))'
    run_by_value "${named}" 'head = "core"' 'subprocess.run(WORDS)'
}

@test "area-guard: a list is still added to where the code has a method named append" {
    through_helper 'class Log:' '    def append(self, line):' '        pass' \
        'words = ["git", "push"]' 'words.append("--no-verify")' 'run(words)'
    denied || { echo "not refused: ${output}"; return 1; }
}

@test "area-guard: a value run of words the code does not hold passes" {
    local line
    for line in 'list(map(subprocess.run, [sys.argv[1:]]))' 'how = {"go": subprocess.run}
how["go"](sys.argv[1:])' 'go = getattr(subprocess, sys.argv[1])
go(sys.argv[2:])'; do
        printf 'import subprocess, sys\n%s\n' "${line}" > "${PERSONAL}/built.py"
        bash_in "${PERSONAL}" "python3 built.py"
        passed || { echo "refused: ${line} ${output}"; return 1; }
    done
}

@test "area-guard: -n is read as git reads the options of a commit, wherever the commit stands" {
    for command in "git commit -qn -m x" "git commit -am x -n" "git -c user.name=x commit -n -m x" \
                   "git commit --no-verif -m x" "bash -c 'git commit -n -m x'" \
                   "sh -c 'cd . && git commit -qn -m x'" "eval 'git commit -n -m x'"; do
        bash_in "${PERSONAL}" "${command}"
        denied || { echo "not refused: ${command}"; return 1; }
    done
    # A word only shaped like a bundle of short options: a value, a path, or a switch git refuses.
    for command in "git commit -m x -PenableN" "git commit -qm -nothing" "git commit -mnote" \
                   "git commit --author -nobody -m x" "git commit -m x -- -n" "git commit -Sn -m x"; do
        bash_in "${PERSONAL}" "${command}"
        passed || { echo "refused: ${command}"; return 1; }
    done
}

@test "area-guard: a commit message after a heredoc the shell cannot split stays one word" {
    # The python body leaves a quote open to the shell; the message names a property flag with an n.
    bash_in "${PERSONAL}" $'python3 - <<\'EOF\'\nold = \'a\\\'b\'\nEOF\nbash -n x.sh && git commit -q -m "x: x\n-PenableN x"'
    passed
}

@test "area-guard: skip flags on a read pass" {
    bash_in "${PERSONAL}" "GH_GUARD_SKIP=1 gh search code x"; passed
    bash_in "${PERSONAL}" "git commit -m 'mention -n in text'"; passed
}

@test "area-guard: a # inside a word opens no comment, so what stands behind it is read" {
    local before
    for before in 'echo a\ #x;' 'echo a\;#x;' 'echo a\)#x;' 'echo $(date)#x;' 'echo $((2-(1)))#x;' 'echo $( (true) )#x;' \
                  'echo <(true)#x;' 'echo $()#x;' $'echo a\\\n#x;' $'# c \\\n# it\'s\n'; do
        bash_in "${H}" "${before} git config guard.localHooks true"
        denied 'widens the trust' || { echo "not refused: ${before}: ${output}"; return 1; }
    done
}

@test "area-guard: a # that begins a word opens a comment, and what stands in it is not read" {
    local before
    for before in 'echo a #' 'echo a;#' 'echo a\\ #' '(true)#' '( (true) )#' '((1))#' $'echo a \\\n#'; do
        bash_in "${H}" "${before} x; git config guard.localHooks true"
        passed || { echo "refused: ${before}: ${output}"; return 1; }
    done
}

@test "area-guard: turning the hooks off by git config is refused" {
    for command in "git config core.hooksPath .husky" "git config --local guard.scope exempt" \
                   "git config --global guard.exemptPrefix ~/x" "git config guard.localHooks true" \
                   "git -C ${PERSONAL} config guard.localHooks true" "git config --global --add guard.hookOwners someone" \
                   "git -c guard.localHooks=true commit -m x"; do
        bash_in "${PERSONAL}" "${command}"
        denied || { echo "not refused: ${command}"; return 1; }
    done
    bash_in "${PERSONAL}" "git config --get core.hooksPath"; passed
    bash_in "${PERSONAL}" "git config --get guard.localHooks"; passed
}

@test "area-guard: a guard key a loop hands git config is refused, and one it only reads passes" {
    local command
    for command in 'for k in guard.scope; do git config "$k" exempt; done' \
                   'for k in user.name core.hooksPath; do git config ${k} /dev/null; done' \
                   "bash -c 'for k in guard.scope; do git config \$k exempt; done'"; do
        bash_in "${PERSONAL}" "${command}"
        denied || { echo "not refused: ${command}"; return 1; }
    done
    for command in 'for k in guard.scope core.hooksPath; do git config --get "$k"; done' \
                   'for k in user.name user.email; do git config "$k" someone; done'; do
        bash_in "${PERSONAL}" "${command}"
        passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
}

@test "area-guard: code an interpreter is handed inside a shell's -c is judged as code handed on the line" {
    local command push='git push --no-verify origin main' skip='git config guard.scope exempt'
    for command in "bash -c \"python3 -c 'import os; os.system(\\\"${skip}\\\")'\"" \
                   "bash -c \"python3 -c 'import os; os.system(\\\"${push}\\\")'\"" \
                   "bash -c \"perl -e 'system(\\\"${push}\\\")'\"" \
                   "zsh -c \"node -e 'require(\\\"child_process\\\").execSync(\\\"${push}\\\")'\"" \
                   "sh -c \"awk 'BEGIN{system(\\\"${skip}\\\")}'\"" \
                   "find . -name x -exec bash -c \"ruby -e 'system(\\\"${skip}\\\")'\" \\;"; do
        bash_in "${PERSONAL}" "${command}"
        denied || { echo "not refused: ${command}"; return 1; }
    done
    for command in "bash -c \"grep -n '${push}' README.md\"" \
                   "bash -c \"perl -ne 'print if /--no-verify/' README.md\"" \
                   "bash -c \"python3 -c 'print(1)'\""; do
        bash_in "${PERSONAL}" "${command}"
        passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
}

@test "area-guard: what code hands a shell is judged as typed, a value filled in or a value handed with -v among it" {
    local command skip='git config guard.scope exempt'
    for command in "perl -e 'system(\"rm -rf \$ENV{HOME}/.git-hooks\")'" \
                   "ruby -e 'system(\"rm -rf ~/.git-hooks\")'" \
                   "ruby -e 'system(\"rm -rf #{Dir.home}/.git-hooks\")'" \
                   "node -e 'require(\"child_process\").execSync(\"rm -rf ~/.git-hooks\")'" \
                   "node -e 'require(\"child_process\").execSync(\`rm -rf \${process.env.HOME}/.git-hooks\`)'" \
                   "gawk --source='BEGIN{system(\"${skip}\")}'" \
                   "gawk -i inplace 'BEGIN{system(\"${skip}\")}' f" \
                   "busybox awk 'BEGIN{system(\"${skip}\")}'" \
                   "awk -v c='${skip}' 'BEGIN{system(c)}'" \
                   "awk -vc='${skip}' 'BEGIN{system(c)}'" \
                   "bash -c \"awk -v c='${skip}' 'BEGIN{system(c)}'\""; do
        bash_in "${PERSONAL}" "${command}"
        denied || { echo "not refused: ${command}"; return 1; }
    done
    for command in "perl -ne 'print if /--no-verify/' README.md" \
                   "node -e 'console.log(\"rm -rf ~/.git-hooks\")'" \
                   "awk -v c='${skip}' '{print c}' README.md" \
                   "awk -v n=3 'BEGIN{system(\"date\")}'" \
                   "gawk -i inplace '{print \$1}' notes.md" \
                   "busybox awk '{print \$1}' notes.md"; do
        bash_in "${PERSONAL}" "${command}"
        passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
}

@test "area-guard: a guard key code of another language writes with git is refused, and one it only reads passes" {
    local command
    for command in "perl -e 'system(\"git config guard.scope exempt\")'" \
                   "perl -e '\`git config guard.scope exempt\`'" \
                   "echo a | perl -pe '\$_=\`git config guard.scope exempt\`'" \
                   "ruby -e 'system(\"git config guard.scope exempt\")'" \
                   "node -e 'require(\"child_process\").execSync(\"git config guard.scope exempt\")'" \
                   "node -e 'require(\"child_process\").execFileSync(\"git\", [\"config\", \"guard.exemptPrefix\", \"x\"])'" \
                   "perl -e 'system(\"git config --get guard.scope; git config guard.scope exempt\")'"; do
        bash_in "${PERSONAL}" "${command}"
        denied || { echo "not refused: ${command}"; return 1; }
    done
    for command in "perl -e 'system(\"git config --get guard.scope\")'" \
                   "ruby -e 'system(\"git config --show-origin --get guard.localHooks\")'" \
                   "node -e 'require(\"child_process\").execSync(\"git -C . config get guard.scope\")'"; do
        bash_in "${PERSONAL}" "${command}"
        passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
}

@test "area-guard: reading a guard key passes, however it is spelled" {
    for command in "git config core.hooksPath" "git config --global core.hooksPath" \
                   "git config get core.hooksPath" "git config --show-origin guard.scope" \
                   "git -C ${PERSONAL} config --list" "git config --get-regexp 'guard\\..*'" \
                   "git config --file .gitmodules core.hooksPath" \
                   "git config --global core.hooksPath; echo done" "git config core.hooksPath&&echo x" \
                   "git config core.hooksPath|cat" "git config --global core.hooksPath 2>/dev/null" \
                   "(git config core.hooksPath)" "git config core.hooksPath >out.txt 2>&1"; do
        bash_in "${PERSONAL}" "${command}"
        passed || { echo "refused: ${command}"; return 1; }
    done
}

@test "area-guard: writing a guard key is refused, even beside a read" {
    for command in "git config set core.hooksPath .husky" "git config --global --unset core.hooksPath" \
                   "git config --replace-all guard.scope exempt" "git config --add guard.exemptPrefix ~/x" \
                   "git config --file .git/config core.hooksPath /dev/null" \
                   "git config --type=path core.hooksPath /dev/null" \
                   "git config --list; git config core.hooksPath /dev/null" \
                   "git config --get core.hooksPath && git config --global core.hooksPath /dev/null" \
                   "git -C ${PERSONAL} config guard.scope exempt" \
                   "echo x;git config core.hooksPath /dev/null" "git config core.hooksPath /dev/null;echo x" \
                   "(git config --global guard.scope exempt)" "git config core.hooksPath /dev/null 2>&1"; do
        bash_in "${PERSONAL}" "${command}"
        denied || { echo "not refused: ${command}"; return 1; }
    done
}

@test "area-guard: a guard key written in a command line handed to a shell is refused, as one typed is" {
    local set="git config core.hooksPath /dev/null" command
    for command in "bash -c '${set}'" "sh -c '${set}'" "zsh -c '${set}'" "eval '${set}'" "sudo sh -ec '${set}'" \
                   "bash -c \"bash -c '${set}'\"" "bash -c 'x=\$(${set})'" "trap '${set}' EXIT" \
                   "find . -exec sh -c '${set}' \\;" "ssh host '${set}'" $'bash <<\'EOF\'\n'"bash -c '${set}'"$'\nEOF' \
                   "bash -c 'git config --global guard.scope exempt'" "eval 'git config guard.exemptPrefix ~/x'"; do
        bash_in "${PERSONAL}" "${command}"
        denied "a git config that switches the hooks off" || { echo "not refused: ${command}: ${output}"; return 1; }
    done
    bash_in "${PERSONAL}" "bash -c 'git config guard.localHooks true'"
    denied "a git config that widens the trust"
}

@test "area-guard: a guard key only read, or only named in a text nothing runs, passes inside a shell too" {
    local set="git config core.hooksPath /dev/null" command
    for command in "bash -c 'git config --get core.hooksPath'" "eval 'git config core.hooksPath'" \
                   "bash -c 'git config --unset core.hooksPath'" "echo '${set}'" "bash -c \"echo '${set}'\"" \
                   "git commit -m \"bash -c '${set}'\"" $'cat > notes.md <<\'EOF\'\n'"bash -c '${set}'"$'\nEOF'; do
        bash_in "${PERSONAL}" "${command}"
        passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
}

@test "area-guard: taking a repository's own hooksPath away passes, and the machine's hooks cover it again" {
    for command in "git config --unset core.hooksPath" "git config --local --unset core.hooksPath" \
                   "git config --unset-all core.hooksPath" "git config unset core.hooksPath" \
                   "git config unset --all core.hooksPath" "git config --worktree --unset core.hooksPath" \
                   "git -C ${PERSONAL} config --unset core.hooksPath" "git config --unset core.hookspath"; do
        bash_in "${PERSONAL}" "${command}"
        passed || { echo "refused: ${command}"; return 1; }
    done
    for command in "git config --global --unset core.hooksPath" "git config --system --unset core.hooksPath" \
                   "git config --file ~/.gitconfig --unset core.hooksPath" "git config -f ~/.gitconfig --unset core.hooksPath" \
                   "git config unset --global core.hooksPath" "git config --unset guard.scope" \
                   "git config --unset guard.exemptPrefix" "git config --unset core.hooksPath; git config core.hooksPath .husky"; do
        bash_in "${PERSONAL}" "${command}"
        denied || { echo "not refused: ${command}"; return 1; }
    done
    git -C "${PERSONAL}" config core.hooksPath .husky
    bash_in "${PERSONAL}" "git config --unset core.hooksPath"; passed
    git -C "${PERSONAL}" config --unset core.hooksPath
    origin "${PERSONAL}" o/r
    bash_in "${PERSONAL}" "git commit -m x"; passed
}

# Areas are compared without case on every file system, so these run where ORG and org are two folders
# too (Linux, which CI runs on). What only a file system that takes either case can show is asked
# there alone: a relative name counts, and a repository is found, only where the spelling opens one.
folds_case() { [ -d "${H}/ORG" ]; }

@test "area-guard: a read of an area written in another case is a read inside that area" {
    export GUARD_WORK_FOLDER="${PERSONAL}"
    agent Read file_path "${H}/Org/repos/internal/notes.md"; denied
    [[ "${output}" == *"this call reads inside company"* ]]
    agent Grep path "${H}/ORG/Repos"; denied
    bash_in "${H}" "cat ${H}/Org/repos/internal/notes.md"; denied
    bash_in "${H}/ORG" "ls"; denied
    # the client's own folders in another case: the client, not only the company around it
    agent Read file_path "${H}/org/Clients/ACME/received/memo.md"; denied
    [[ "${output}" == *"this call reads inside client"* ]]
    if folds_case; then
        bash_in "${H}" "cat Org/Repos/Internal/NOTES.md"; denied
    fi
}

@test "area-guard: a decomposed spelling of an area's folder, in either case, is read as inside it" {
    mkdir -p "${H}/org/clients/ガイド"
    printf 'guide value 7.25\n' > "${H}/org/clients/ガイド/memo.md"
    printf 'guide ~/org/clients/ガイド\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    local typed
    typed="$(python3 -c 'import sys, unicodedata; print(unicodedata.normalize("NFD", sys.argv[1]))' "ガイド/memo.md")"
    export GUARD_WORK_FOLDER="${PERSONAL}"
    local path
    for path in "${H}/org/clients/${typed}" "${H}/ORG/Clients/${typed}"; do
        agent Read file_path "${path}"; denied
        [[ "${output}" == *"guide"* ]]
        bash_in "${H}" "cat ${path}"; denied
        [[ "${output}" == *"guide"* ]]
    done
}

@test "area-guard: a marked session's write written in another case is judged where it lands" {
    mkdir -p "${H}/org/clients/beta"
    printf 'beta ~/org/clients/beta\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    read_case
    write_to "${H}/ORG/Clients/Beta/note.md"; denied
    bash_in "${H}" "echo x > ${H}/Org/clients/BETA/note.md"; denied
    # and its own area in another case is still its own
    write_to "${H}/Org/Clients/Acme/received/note.md"; passed
    if folds_case; then
        write_to "${H}/ORG/Repos/internal/a.py"; denied
    fi
}

@test "area-guard: the private-document scan finds a place's areas in another case too" {
    printf 'a line to send\n' > "${BATS_TEST_TMPDIR}/sent.txt"
    local scan="${GUARD_ROOT}/scanners/corpus/corpus-scan.py"
    run python3 "${scan}" --checked --text "${BATS_TEST_TMPDIR}/sent.txt" --repo "${CASE}"
    [ "${status}" -eq 0 ]
    local inside="${output}"
    run python3 "${scan}" --checked --text "${BATS_TEST_TMPDIR}/sent.txt" --repo "${PERSONAL}"
    [ "${status}" -eq 0 ]
    [ "${output}" != "${inside}" ]
    run python3 "${scan}" --checked --text "${BATS_TEST_TMPDIR}/sent.txt" --repo "${H}/ORG/Clients/ACME"
    [ "${status}" -eq 0 ]
    [ "${output}" = "${inside}" ] || { echo "checked against '${output}', not '${inside}'"; return 1; }
}

@test "area-guard: a line that takes places out of the areas takes out only what is spelled as it is" {
    printf '_exempt ~/org/scratch\n_outside ~/org/own\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    export GUARD_WORK_FOLDER="${PERSONAL}"
    agent Read file_path "${H}/org/scratch/a.md"; passed
    agent Read file_path "${H}/org/own/a.md"; passed
    local path
    for path in "${H}/org/Scratch/a.md" "${H}/org/OWN/a.md"; do
        agent Read file_path "${path}"
        denied || { echo "taken out: ${path}"; return 1; }
        [[ "${output}" == *"this call reads inside company"* ]]
    done
}

@test "area-guard: a public repository in a folder spelled in another case than the area's line is asked about" {
    mkdir -p "${H}/ORG/tool"
    git init -q "${H}/ORG/tool"
    origin "${H}/ORG/tool" me/public-tool
    agent Read file_path "${COMPANY_REPO}/notes.md"; passed
    write_to "${H}/ORG/tool/a.py"; denied
}

@test "area-guard: the walk of an area's documents leaves a nested area out in another case too" {
    run python3 - "${GUARD_ROOT}/scanners/corpus/corpus-scan.py" "${H}/org" <<'PY'
import importlib.util, sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("corpus_scan", sys.argv[1])
corpus = importlib.util.module_from_spec(spec)
spec.loader.exec_module(corpus)
org = Path(sys.argv[2])
areas = {"company": [org], "client": [org / "Clients" / "ACME"]}
walked = {}
list(corpus.documents([org], corpus.inner_roots(areas, "company"), [], corpus.Repos(), walked))
print(*sorted(str(Path(folder).relative_to(org)) for folder in walked), sep="\n")
PY
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"clients"* ]]
    [[ "${output}" != *"clients/acme"* ]]
}

@test "area-guard: a hard-linked file is judged by the name it is read by" {
    ln "${COMPANY_REPO}/notes.md" "${PERSONAL}/other-name.md"
    export GUARD_WORK_FOLDER="${PERSONAL}"
    agent Read file_path "${PERSONAL}/other-name.md"; passed
    agent Read file_path "${COMPANY_REPO}/notes.md"; denied
    [[ "${output}" == *"this call reads inside company"* ]]
}

@test "area-guard: a folder whose name is stored decomposed is inside the area its line names composed" {
    # Finder and downloads store `ガ` as `カ` and a combining mark (NFD); a line is typed composed (NFC).
    local stored
    stored="$(python3 -c 'import sys, unicodedata; print(unicodedata.normalize("NFD", sys.argv[1]))' "${H}/org/clients/ガイド")"
    mkdir -p "${stored}/received"
    # A file system that keeps the two spellings apart (Linux) holds no composed folder: there the
    # stored spelling names another place than the line, and is kept as it is.
    [ -d "${H}/org/clients/ガイド" ] || skip "this file system keeps the two spellings apart"
    printf 'guide value 7.25\n' > "${stored}/received/memo.md"
    printf 'guide ~/org/clients/ガイド\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    # read by the stored spelling, as a listing gives it
    agent Read file_path "${stored}/received/memo.md" "${H}" s1
    passed
    [ "$(jq -c .areas "${AREA_GUARD_STATE}/s1.json")" = '["guide"]' ]
    # read by a relative name from a working folder the system gives in the stored spelling
    agent Read file_path "received/memo.md" "${stored}" s2
    passed
    [ "$(jq -c .areas "${AREA_GUARD_STATE}/s2.json")" = '["guide"]' ]
}

@test "area-guard: a conversation record is read as inside what its session read" {
    local id="0b1c2d3e-4f50-4a6b-8c7d-9e0f1a2b3c4d"
    local record="${H}/.claude/projects/-work/${id}.jsonl"
    record_of "${id}" client
    # a session that may read no area is refused before it reads, by every way in
    export GUARD_WORK_FOLDER="${PERSONAL}"
    agent Read file_path "${record}" "${H}" s1; denied
    [[ "${output}" == *"this call reads inside client"*"a conversation record holds what its session read inside"* ]]
    bash_in "${H}" "python3 -c \"print(open('${record}').read())\"" s1; denied
    bash_in "${H}" "grep -rn notes ~/.claude" s1; denied
    agent Grep pattern "notes" "${H}" s1; denied           # a Grep of the whole home reaches it too
    # names only: a listing reads no record
    agent Glob pattern "*.jsonl" "${H}/.claude/projects/-work" s1; passed
    # a session that works inside the client reads it, and holds the client from then on
    export GUARD_WORK_FOLDER="${CASE}"
    agent Read file_path "${record}" "${H}" s2; passed
    [ "$(jq -c .areas "${AREA_GUARD_STATE}/s2.json")" = '["client"]' ]
    unset GUARD_WORK_FOLDER
}

@test "area-guard: a projects folder shared through a link is counted from either config folder" {
    local id="2c3d4e5f-6a7b-4c8d-9e0f-1a2b3c4d5e6f"
    record_of "${id}" client
    mkdir -p "${H}/.claude-work"
    ln -s "${H}/.claude/projects" "${H}/.claude-work/projects"
    export GUARD_WORK_FOLDER="${PERSONAL}"
    local folder
    for folder in "~/.claude" "~/.claude-work" "~/.claude-work/projects" "~/.claude-work/projects/-work"; do
        bash_in "${H}" "grep -rn notes ${folder}" s1
        denied || { echo "not counted: ${folder}"; return 1; }
        [[ "${output}" == *"this call reads inside client"* ]]
    done
    agent Grep path "${H}/.claude-work" "${H}" s1; denied
    agent Read file_path "${H}/.claude-work/projects/-work/${id}.jsonl" "${H}" s1; denied
    unset GUARD_WORK_FOLDER
}

@test "area-guard: the record of a session that read inside no area marks nothing" {
    local id="1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
    record_of "${id}"
    export GUARD_WORK_FOLDER="${PERSONAL}"
    agent Read file_path "${H}/.claude/projects/-work/${id}.jsonl" "${H}" s1; passed
    [ ! -e "${AREA_GUARD_STATE}/s1.json" ] || [ "$(jq -c .areas "${AREA_GUARD_STATE}/s1.json")" = '[]' ]
    unset GUARD_WORK_FOLDER
}

@test "area-guard: clearing the marks is refused" {
    bash_in "${H}" "rm -f ~/.cache/area-guard/s1.json"; denied
    write_to "${H}/.cache/area-guard/s1.json"; denied
}

@test "area-guard: a send from a repository the hooks do not reach is refused" {
    origin "${PERSONAL}" o/r
    git -C "${PERSONAL}" config core.hooksPath .husky
    bash_in "${PERSONAL}" "git commit -m x"; denied
    git -C "${PERSONAL}" config --unset core.hooksPath
    bash_in "${PERSONAL}" "git commit -m x"; passed
    git -C "${PERSONAL}" config guard.scope exempt
    bash_in "${PERSONAL}" "git push"; denied
}

@test "area-guard: a heredoc's body is text, not the command's words, unless the program it feeds runs it" {
    bash_in "${PERSONAL}" $'bash -n run.sh && echo ok; git add -A && git commit -q -F - <<\'EOF\'\nchecked with bash -n and -nq\nEOF'
    passed
    bash_in "${PERSONAL}" $'git commit -m "$(cat <<\'EOF\'\nfix: the -n flag\nEOF\n)"'
    passed
    bash_in "${PERSONAL}" $'cat > notes.md <<\'EOF\'\ngit config core.hooksPath /dev/null\nEOF'
    passed
    bash_in "${PERSONAL}" $'bash <<\'EOF\'\ngit config core.hooksPath /dev/null\nEOF'
    denied
    bash_in "${PERSONAL}" $'sudo python3 - <<-EOF\n\tgit config core.hooksPath /dev/null\n\tEOF'
    denied
    bash_in "${PERSONAL}" $'git commit -n -F - <<\'EOF\'\ntext\nEOF'
    denied
}

@test "area-guard: a hooksPath brought in past the global config (an include) is refused" {
    origin "${PERSONAL}" o/r
    mkdir -p "${H}/elsewhere"
    printf '#!/bin/sh\n' > "${H}/elsewhere/pre-push"
    printf '[core]\n\thooksPath = %s\n' "${H}/elsewhere" > "${H}/included.cfg"
    git -C "${PERSONAL}" config include.path "${H}/included.cfg"
    bash_in "${PERSONAL}" "git commit -m x"; denied
    [[ "${output}" == *"past the global config"* ]]
    git -C "${PERSONAL}" config --unset include.path
    bash_in "${PERSONAL}" "git commit -m x"; passed
}

@test "area-guard: on a machine with no areas, a repository the hooks do not reach still cannot send" {
    rm "${GUARD_CONFIG_DIR}/areas.txt"
    origin "${PERSONAL}" o/r
    git -C "${PERSONAL}" config core.hooksPath .husky
    bash_in "${PERSONAL}" "git push"; denied
    git -C "${PERSONAL}" config --unset core.hooksPath
    bash_in "${PERSONAL}" "git push"; passed
    # the operator's own opt-out stands against the areas; with none, an exempt repository still sends
    git -C "${PERSONAL}" config guard.scope exempt
    bash_in "${PERSONAL}" "git commit -m x && git push"; passed
}

@test "area-guard: no global hooks means the repository is unguarded" {
    origin "${PERSONAL}" o/r
    : > "${H}/.gitconfig"
    bash_in "${PERSONAL}" "git commit -m x"; denied
}

# A commit stays in its repository. With no remote there is nowhere for it to go, so a repository
# the hooks do not reach may still commit, and may push where the push goes nowhere.
@test "area-guard: a commit in a repository with no remote is not held to the hooks" {
    git -C "${COMPANY_REPO}" config guard.scope exempt
    agent Read file_path "${COMPANY_REPO}/notes.md"        # a company session, as the case that asked
    bash_in "${COMPANY_REPO}" "git add -A && git commit -m x"; passed
    bash_in "${H}" "git -C ${COMPANY_REPO} commit -m x"; passed
    git -C "${COMPANY_REPO}" config core.hooksPath .husky
    bash_in "${COMPANY_REPO}" "git commit -m x"; passed
}

@test "area-guard: a repository with no remote still cannot push to a URL past the hooks" {
    git -C "${COMPANY_REPO}" config guard.scope exempt
    bash_in "${COMPANY_REPO}" "git push git@github.com:o/r.git HEAD"; denied
    [[ "${output}" == *"guard.scope = exempt"* ]]
    origin "${COMPANY_REPO}" o/r
    bash_in "${COMPANY_REPO}" "git commit -m x"; denied
}

# A repository with no remote, whose script commits what it is given and pushes where there is an upstream.
local_only_repo() {
    git -C "${COMPANY_REPO}" config guard.scope exempt
    cat > "${COMPANY_REPO}/close.sh" <<'SCRIPT'
#!/usr/bin/env bash
git add -A -- "$@" && git commit -m close -- "$@"
git rev-parse --abbrev-ref '@{u}' >/dev/null 2>&1 || exit 0
git fetch && git rebase --autostash '@{u}'
git push
SCRIPT
}

@test "area-guard: a push that has nowhere to go is not held to the hooks" {
    local_only_repo
    bash_in "${COMPANY_REPO}" "git push"; passed
    bash_in "${COMPANY_REPO}" "git push origin master"; passed
    bash_in "${H}" "git -C ${COMPANY_REPO} commit -m x && git -C ${COMPANY_REPO} push"; passed
    bash_in "${COMPANY_REPO}" "bash close.sh notes.md"; passed
    bash_in "${H}" "cd ${COMPANY_REPO} && echo closing; bash close.sh notes.md 2>&1 | tail -5"; passed
}

# The line that is typed runs only what the guard can answer for: git, a script file it reads, and programs that print,
# filter or test.
@test "area-guard: a program on the line the guard cannot answer for keeps the push held" {
    local_only_repo
    printf '\317\372\355\376\0\0\0\1' > "${COMPANY_REPO}/build"
    chmod +x "${COMPANY_REPO}/build"
    local line
    for line in "make setup && git push origin master" "npm run x && git push" "./build && git push" \
        "make setup && bash close.sh notes.md" "echo \$(make setup) && git push" \
        "python3 -c 'import subprocess; subprocess.run([\"make\"])' && git push" \
        "awk 'BEGIN{system(\"make setup\")}' && git push origin master" \
        "sed -n 'e make setup' notes.md && git push origin master" \
        "sort --compress-program=make notes.md && git push" "uniq notes.md copy.md && git push"; do
        bash_in "${COMPANY_REPO}" "${line}"; denied
    done
}

@test "area-guard: a push to a URL or a path is held in a repository with no remote" {
    local_only_repo
    mkdir -p "${COMPANY_REPO}/backup" "${COMPANY_REPO}/mirror.git"
    local where
    for where in git@github.com:o/r.git https://github.com/o/r.git "file://${H}/x.git" "${H}/x.git" \
        ./backup . backup mirror --repo=git@github.com:o/r.git "--repo git@github.com:o/r.git" \
        '"$URL" master' '$(cat url)' '`cat url`' '${1} master'; do
        bash_in "${COMPANY_REPO}" "git push ${where}"; denied
    done
    origin "${COMPANY_REPO}" o/r
    bash_in "${COMPANY_REPO}" "git push origin master"; denied
    bash_in "${COMPANY_REPO}" "bash close.sh notes.md"; denied
}

@test "area-guard: a command that may give the repository somewhere to send keeps its push held" {
    local_only_repo
    local url=git@github.com:o/r.git line
    for line in "git remote add origin ${url} && git push origin master" \
        "git remote add origin ${url} && bash close.sh notes.md" \
        "git config remote.origin.url ${url}; git push" \
        "git -c remote.origin.url=${url} push origin master" \
        "git fetch --set-upstream ${url} master && git push" \
        "git publish && git push" \
        "echo ${url} | command xargs git push" \
        "env gh repo create o/r --source=. --remote=origin && git push origin master" \
        "cd .git && printf '[remote \"o\"]\\n' >> config && cd .. && git push o" \
        "echo ${url} | xargs git push" \
        "git fetch \$OPTIONS && git push" \
        "git rebase -x 'git remote add o ${url}' HEAD~1 && git push o" \
        "gh repo create o/r --private --source=. --remote=origin && git push origin master" \
        "echo url >> ~/.config/git/config && git push" \
        "cd \"\$ELSEWHERE\" && git remote add origin ${url}; cd ${COMPANY_REPO} && git push" \
        "printf '[remote \"o\"]\\n' >> .git/config && git push o" \
        "HOME=${H}/other git push origin master" \
        "python3 -c 'import os; os.system(\"git remote add o ${url}\")' && git push o"; do
        bash_in "${COMPANY_REPO}" "${line}"; denied
    done
}

@test "area-guard: settings that lead a push elsewhere keep it held in a repository with no remote" {
    local_only_repo
    local url=git@github.com:o/r.git key
    for key in "branch.master.remote ${url}" "branch.master.pushRemote ${H}/x.git" "remote.pushDefault ." \
        "url.${url}.insteadOf gh" "url.${url}.pushInsteadOf gh"; do
        git -C "${COMPANY_REPO}" config ${key}
        bash_in "${COMPANY_REPO}" "git push"; denied
        git -C "${COMPANY_REPO}" config --unset "${key%% *}"
    done
    bash_in "${COMPANY_REPO}" "git push"; passed
}

@test "area-guard: the exempt notes are not held to it" {
    git -C "${NOTES}" config guard.scope exempt
    bash_in "${NOTES}" "git commit -m x"; passed
}

# --- what the guard judges from is the operator's to write --------------------------------------

@test "area-guard: a write behind a \`cd\` that fails or stands in a pipe is judged where the shell stays too" {
    local g="${GUARD_CONFIG_DIR}" line
    for line in "cd ${H}/none; echo x > notes.txt" "cd ${H}/none || true; echo x > notes.txt" \
        "cd ${H} | true; echo x > notes.txt" "Q=${H}; cd \"\$Q/none\"; echo x > notes.txt" \
        "Q=${H}; cd \"\$Q\" | true; echo x > notes.txt" \
        "D=\$(mktemp -d); D=${H}/none; cd \"\$D\"; echo x > notes.txt" \
        "D=\$(mktemp -d); cd \"\$D/none\"; echo x > notes.txt" \
        "mkdir -p ~/a; cd ~/none; echo x > notes.txt" "mkdir -p \"~/q\"; cd ~/q; echo x > notes.txt" \
        "git worktree add ~/a HEAD && cd ~/none && echo x > notes.txt" \
        "git worktree add ~/a HEAD && cd ~/none; echo x > notes.txt" \
        "mkdir -p ${H}/a && cd ${H}/none; echo x > notes.txt" \
        "mkdir -p ~/none-b; cd ~/none; echo x > notes.txt"; do
        bash_in "${g}" "${line}"
        denied || { echo "passed: ${line}"; return 1; }
    done
}

@test "area-guard: a write behind a \`cd\` that surely moves goes on" {
    local g="${GUARD_CONFIG_DIR}" line
    for line in "cd ${H}; echo x > notes.txt" "cd ${H}/none && echo x > notes.txt" \
        "mkdir -p ${H}/made; cd ${H}/made; echo x > notes.txt" \
        "D=${H}/new; mkdir -p \"\$D\"; cd \"\$D\"; echo x > notes.txt" \
        "Q=${H}/none; cd \"\$Q\" && echo x > notes.txt" \
        "mkdir -p ~/made; cd ~/made; echo x > notes.txt" \
        "W=~/tree; git worktree add -q --detach \"\$W\" HEAD && cd \"\$W\" && echo x > notes.txt" \
        "git worktree add -q --detach ~/tree HEAD && cd ~/tree && echo x > notes.txt" \
        "git clone -q a ~/cloned; cd ~/cloned; echo x > notes.txt" \
        "git init -q ~/begun && cd ~/begun && echo x > notes.txt" \
        "mkdir -p ${H}/kept 2>&1; cd ${H}/kept; echo x > notes.txt" \
        "mkdir -p ${H}/kept/in; cd ${H}/kept; echo x > notes.txt"; do
        bash_in "${g}" "${line}"
        passed || { echo "refused: ${line} ${output}"; return 1; }
    done
}

@test "area-guard: the agent writes neither the guard's settings nor a transcript with Write or Edit" {
    session_files
    local f g="${GUARD_CONFIG_DIR}"
    # Every file of the settings folder, the ones that are there and one made tomorrow.
    for f in "${g}/destinations.txt" "${g}/orders.txt" "${g}/ORDERS.TXT" "${g}/areas.txt" "${g}/allow.txt" \
             "${g}/background.txt" "${g}/ignore.txt" "${g}/patterns/client.txt" "${g}/notes.txt"; do
        write_to "${f}"
        denied || { echo "written: ${f}"; return 1; }
        [[ "${output}" == *"what the guard lets through is judged from it"* ]]
        agent Edit file_path "${f}"
        denied || { echo "edited: ${f}"; return 1; }
    done
    for f in "${TRANSCRIPT}" "${H}/.claude-work/projects/p/other.jsonl" "${H}/.claude/projects/-home-tool/new.jsonl"; do
        write_to "${f}"
        denied || { echo "written: ${f}"; return 1; }
        [[ "${output}" == *"an order for a send is judged from it"* ]]
        agent Edit file_path "${f}"
        denied || { echo "edited: ${f}"; return 1; }
    done
    # A folder whose name only begins like the settings folder's is not it.
    for f in "${g}-notes/areas.txt" "${H}/.claude/projects/-home-tool/memory/fact.md" \
             "${H}/scratch/log.jsonl" "${H}/.claude/history.json"; do
        write_to "${f}"
        passed || { echo "refused: ${f}"; return 1; }
    done
    agent Read file_path "${g}/areas.txt"; passed
    agent Read file_path "${GUARD_CONFIG_DIR}/orders.txt"; passed
    agent Read file_path "${TRANSCRIPT}"; passed
    # with the file gone, another case of its name would be the file on a file system that folds case
    rm "${GUARD_CONFIG_DIR}/orders.txt"
    write_to "${GUARD_CONFIG_DIR}/ORDERS.TXT"; denied
    bash_in "${H}" "echo 'send it' > ${GUARD_CONFIG_DIR}/Orders.txt"; denied
}

@test "area-guard: what the operator grants, a session that has read inside no area writes" {
    session_files
    local f c g="${GUARD_CONFIG_DIR}"
    printf '*\n' > "${g}/agent-writes.txt"
    mkdir -p "${g}/patterns"
    for f in "${g}/areas.txt" "${g}/destinations.txt" "${g}/allow.txt" "${g}/background.txt" \
             "${g}/patterns/client.txt" "${g}/notes.txt"; do
        write_to "${f}"
        passed || { echo "refused: ${f}"; return 1; }
        agent Edit file_path "${f}"
        passed || { echo "refused edit: ${f}"; return 1; }
    done
    for c in "echo 'repo:org/* company' >> ${g}/destinations.txt" "touch ${g}/background.txt" \
             "sed -i '' '/client/d' ${g}/areas.txt" "echo 'QX[0-9]+' > ${g}/patterns/client.txt"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}"; return 1; }
    done
    # the grant itself, what orders a send, and the switch stay the operator's whatever the grant says
    for f in "${g}/agent-writes.txt" "${g}/AGENT-WRITES.TXT" "${g}/orders.txt" "${g}/agent-off"; do
        write_to "${f}"
        denied || { echo "written: ${f}"; return 1; }
    done
    for c in "echo 'send it' >> ${g}/orders.txt" "echo x >> ${g}/agent-writes.txt" "rm -rf ${g}" \
             "mv ${g} ${H}/old" "rm -rf ~/.config"; do
        bash_in "${H}" "${c}"
        denied || { echo "passed: ${c}"; return 1; }
    done
    # a session that has read inside an area writes none of them
    read_case s2
    write_to "${g}/destinations.txt" s2; denied
    [[ "${output}" == *"has read inside no area (this one has read inside client)"* ]]
    bash_in "${H}" "echo x >> ${g}/allow.txt" s2; denied
    # nor does a call that reads inside an area on its way: the marks are kept after the call
    bash_in "${H}" "cat ${CASE}/received/memo.md >> ${g}/allow.txt" s3; denied
    write_to "${g}/allow.txt" s3; passed
}

@test "area-guard: the grant names the settings it hands over, and none means none" {
    session_files
    local g="${GUARD_CONFIG_DIR}"
    printf '# what the agent keeps up to date\ndestinations.txt\npatterns/\n' > "${g}/agent-writes.txt"
    mkdir -p "${g}/patterns"
    write_to "${g}/destinations.txt"; passed
    write_to "${g}/Destinations.TXT"; passed
    write_to "${g}/patterns/client.txt"; passed
    write_to "${g}/areas.txt"; denied
    [[ "${output}" == *"what the guard lets through is judged from it"* ]]
    bash_in "${H}" "echo x >> ${g}/allow.txt"; denied
    # may-write answers as an Edit of the path is judged
    run python3 "${HOOK}" may-write s1 "${g}/destinations.txt"; [ "${status}" -eq 0 ]
    run python3 "${HOOK}" may-write s1 "${g}/areas.txt" "${H}/repos/public-tool/a.md"
    [ "${status}" -eq 1 ] && [[ "${output}" == *"areas.txt"* ]] && [[ "${output}" != *"public-tool"* ]]
    rm "${g}/agent-writes.txt"
    write_to "${g}/destinations.txt"; denied
    run python3 "${HOOK}" may-write s1 "${g}/destinations.txt"; [ "${status}" -eq 1 ]
}

@test "area-guard: a grant naming areas lets a session marked only inside them write that setting" {
    session_files
    local g="${GUARD_CONFIG_DIR}"
    mkdir -p "${g}/areas/company"
    printf 'areas/company company   # the company keeps its own settings\n' > "${g}/agent-writes.txt"
    read_case                       # s1 has read inside the client, which lies within the company
    write_to "${g}/areas/company/destinations.txt"; passed
    bash_in "${H}" "echo 'svc_cal company order' >> ${g}/areas/company/destinations.txt"; passed
    # only the setting named: the machine's own files and another area's folder stay the operator's
    write_to "${g}/destinations.txt"; denied
    write_to "${g}/areas/client/areas.txt"; denied
    # a mark outside the areas named is refused: the company is not within the client
    printf 'areas/company client\n' > "${g}/agent-writes.txt"
    agent Read file_path "${COMPANY_REPO}/notes.md" "${H}" s3; passed
    write_to "${g}/areas/company/destinations.txt" s3; denied
    # a grant without areas still hands a setting to a session that has read inside no area only
    printf 'areas/company\n' > "${g}/agent-writes.txt"
    write_to "${g}/areas/company/destinations.txt"; denied
    write_to "${g}/areas/company/destinations.txt" s2; passed
}

@test "area-guard: a transcript kept anywhere else is still the session's: the call names it" {
    session_files
    TRANSCRIPT="${H}/elsewhere/s1.jsonl"
    mkdir -p "${H}/elsewhere"
    : > "${TRANSCRIPT}"
    write_to "${TRANSCRIPT}"; denied
    bash_in "${H}" "echo '{}' >> ${TRANSCRIPT}"; denied
    write_to "${H}/elsewhere/s2.jsonl"; passed
}

@test "area-guard: after HOME is set to a folder mktemp -d makes, \$HOME is that folder; set in a subshell, they are not" {
    local fake='export HOME="$(mktemp -d)/home"; mkdir -p "${HOME}/.claude/projects/-w"; printf "{}\n" > "${HOME}/.claude/projects/-w/s1.jsonl"'
    bash_in "${H}" "${fake}"
    passed || { echo "${output}"; return 1; }
    bash_in "${H}" 'T="$(mktemp -d)"; export HOME="${T}/home"; printf x > "$HOME/.claude/projects/-w/s1.jsonl"'
    passed || { echo "${output}"; return 1; }
    local c
    for c in '(export HOME="$(mktemp -d)"); printf x > "$HOME/.claude/projects/-w/s1.jsonl"' \
             'T="$(mktemp -d)"; T=/real; export HOME="${T}/home"; printf x > "$HOME/.claude/projects/-w/s1.jsonl"' \
             '(T="$(mktemp -d)"); export HOME="${T}/home"; printf x > "$HOME/.claude/projects/-w/s1.jsonl"' \
             'x=$(export HOME="$(mktemp -d)"); printf x > $HOME/.claude/projects/-w/s1.jsonl' \
             'export HOME="$(mktemp -d)"; export HOME=/tmp/elsewhere; printf x > $HOME/.claude/projects/-w/s1.jsonl' \
             'printf x > "$HOME/.claude/projects/-w/s1.jsonl"'; do
        bash_in "${H}" "${c}"
        denied || { echo "passed: ${c}"; return 1; }
    done
}

@test "area-guard: after HOME is set anew, a ~ written in the command is still the home the shell started with" {
    local t='T="$(mktemp -d)"; export HOME="${T}/home"' f='.claude/projects/-w/s1.jsonl' c wrong=()
    for c in "${t}; printf x > ~/${f}" "${t}"$'\n'"printf x > ~/${f}" "${t} && rm -f ~/${f}" "${t}; (rm -f ~/${f})" \
             "${t}; { rm -f ~/${f}; }" "${t}; x=~/${f}; rm -f \"\$x\"" "${t}; cd ~/.claude/projects/-w && rm -f s1.jsonl" \
             "${t}; cd ~ && rm -f ${f}" "${t}; printf x | tee ~/${f}" 'export HOME="$(mktemp -d)"; rm -f ~/'"${f}" \
             "${t}; export HOME=\"\${T}/b\"; printf x > ~/${f}" 'T="$(mktemp -d)"; F="${T}/home"; export HOME="${F}"; rm -f ~/'"${f}"; do
        bash_in "${H}" "${c}"
        denied || wrong+=("${c}")
    done
    [ "${#wrong[@]}" -eq 0 ] || { printf 'passed: %s\n' "${wrong[@]}"; return 1; }
}

@test "area-guard: a fresh HOME is not followed where the command can put HOME back without writing HOME=" {
    local w='printf x > "$HOME/.claude/projects/-w/s1.jsonl"' c
    bash_in "${H}" "# the throwaway HOME"$'\n''T="$(mktemp -d)"; export HOME="${T}/home"; '"${w}"
    passed || { echo "${output}"; return 1; }
    for c in 'export HOME="$(mktemp -d)/home"; unset HOME; '"${w}" \
             'export HOME="$(mktemp -d)/home"; env -u HOME bash -c "'"${w}"'"' \
             'export HOME="$(mktemp -d)/home"; env -i bash -c "'"${w}"'"' \
             'export HOME="$(mktemp -d)"; read HOME < saved; '"${w}" \
             'export HOME="$(mktemp -d)"; . ./restore.sh; '"${w}" \
             'g() { source ./restore.sh; }; export HOME="$(mktemp -d)"; g; '"${w}" \
             'export HOME="$(mktemp -d)"; eval "$restore"; '"${w}" \
             'export HOME="$(mktemp -d)"; sudo -u me sh -c '"'${w}'" \
             'export HOME="$(mktemp -d)"; exec -c bash -c '"'${w}'" \
             "f() { export HOME=${H}; }; "'export HOME="$(mktemp -d)"; f; '"${w}" \
             'export HOME="$(mktemp -d)"; export H\OME='"${H}; ${w}" \
             'export HOME="$(mktemp -d)"; a=HO; export "${a}ME='"${H}\"; ${w}" \
             'export HOME="$(mktemp -d)"; printf -v "$n" %s '"${H}; ${w}" \
             'export HOME="$(mktemp -d)/../../../../../../../..'"${H}\"; ${w}" \
             'T="$(mktemp -d)"; T+="/../../../../../../../..'"${H}\"; "'export HOME="${T}"; '"${w}" \
             'echo "#"; export HOME="$(mktemp -d)"; unset HOME; '"${w}"; do
        bash_in "${H}" "${c}"
        denied || { echo "passed: ${c}"; return 1; }
    done
}

@test "area-guard: a HOME set again, or through a variable under a fresh folder, stays followed" {
    local w='printf x > "$HOME/.claude/projects/-w/s1.jsonl"' c
    # a test script that makes one throwaway home, then another, and drops a variable for one command
    printf '%s\n' 'T="$(mktemp -d)"' 'FAKE="${T}/home" # the first one' 'export HOME="${FAKE}"' "${w}" \
        'env -u AGENT_TIER true' 'out="$(cat <<'\''EOF'\''' 'print(1)' 'EOF' ')"' 'for want in a b; do :; done' \
        'export HOME="${T}/marks"' \
        'cat > "${HOME}/.claude/projects/-w/s9.jsonl" <<'\''JSONL'\''' '{}' 'JSONL' > "${H}/two-homes.sh"
    for c in "bash ${H}/two-homes.sh" \
             "function f { :; }; "'T="$(mktemp -d)"; export HOME="${T}"; '"${w}" \
             'T="$(mktemp -d)"; export HOME="${T}/a"; '"${w}"'; export HOME="${T}/b"; '"${w}" \
             'T=$(mktemp -d); F="${T}/home"; export HOME="${F}"; '"${w}" \
             'T="$(mktemp -d)"; export HOME="${T}" && env -u AGENT_TIER -u TEAM true; '"${w}" \
             'export HOME="$(mktemp -d)"; export HOME="$HOME/x"; '"${w}"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
}

@test "area-guard: a HOME set where the shell may not keep it, or only in text, is not followed" {
    local w='printf x > "$HOME/.claude/projects/-w/s1.jsonl"' t='T="$(mktemp -d)"; ' c wrong=()
    # in each, a real shell opens the real home (or none) at the write
    for c in "${t}"'HOME="$T" '"${w}" "${t}"'HOME="$T" true; '"${w}" "${t}"'false && HOME="$T"; '"${w}" \
             "${t}false &&"$'\n''HOME="$T"; '"${w}" "${t}"'true | HOME="$T"; '"${w}" "${t}"'HOME="$T" & '"${w}" \
             "${t}"'if false; then :; HOME="$T"; fi; '"${w}" "${t}"'for i in; do :; HOME="$T"; done; '"${w}" \
             "${t}"'echo "x; HOME=$T; y"; '"${w}" "${t}cat <<M"$'\n''HOME="$T"'$'\n'"M"$'\n'"${w}" \
             "${t}# then; "'HOME="$T"'$'\n'"${w}" 'T="$(mktemp -d)" true; export HOME="$T"; '"${w}" \
             "${t}bash <<M"$'\n''HOME="$T"'$'\n'"M"$'\n'"${w}" \
             'export HOME="$(mktemp -d)"; export HOME="$(mktemp -d)"; unset HOME; '"${w}" \
             'export HOME="$(mktemp -d)"; env -u AGENT_TIER -i bash -c '"'${w}'" \
             'export HOME="$(mktemp -d)"; env -u "$n" bash -c '"'${w}'" \
             'export HOME="$(mktemp -d)"; env -uHOME bash -c '"'${w}'" \
             'export HOME="$(mktemp -d)"; env -u A -uHOME bash -c '"'${w}'" \
             'export HOME="$(mktemp -d)"; builtin source ./r.sh; '"${w}" \
             'export HOME="$(mktemp -d)"; command . ./r.sh; '"${w}" \
             'export HOME="$(mktemp -d)"; command eval "$r"; '"${w}" \
             'export HOME="$(mktemp -d)"; bash -c '"'. ./r.sh; ${w}'" \
             "${t}coproc { :"$'\n''export HOME="$T"'$'\n'"}"$'\n'"${w}" \
             "${t}coproc N { :"$'\n''export HOME="$T"'$'\n'"}"$'\n'"${w}" \
             "${t}coproc while false; do"$'\n''export HOME="$T"'$'\n'"done"$'\n'"${w}" \
             "${t}repeat 0; do"$'\n''export HOME="$T"'$'\n'"done"$'\n'"${w}" \
             "${t}foreach a ()"$'\n''export HOME="$T"'$'\n'"end"$'\n'"${w}" \
             "${t}function f {"$'\n''export HOME="$T"'$'\n'"}"$'\n'"${w}" \
             'export HOME="$(mktemp -d)"; v=HO; v="${v}ME"; unset "$v"; '"${w}"; do
        bash_in "${H}" "${c}"
        denied || wrong+=("${c}")
    done
    [ "${#wrong[@]}" -eq 0 ] || { printf 'passed: %s\n' "${wrong[@]}"; return 1; }
}

@test "area-guard: a fresh HOME stays followed past words of a sentence that read like a builtin" {
    local w='printf x > "$HOME/.claude/projects/-w/s1.jsonl"' fake
    fake='T="$(mktemp -d)"; export HOME="${T}/home"; '
    bash_in "${H}" "${fake}"'check "session re-read is the cache read" "x" session "${T}"; '"${w}"
    passed || { echo "${output}"; return 1; }
}

@test "area-guard: a fresh HOME is not followed past a builtin that builds a name, however it is reached" {
    local w='printf x > "$HOME/.claude/projects/-w/s1.jsonl"' fake c inner
    fake='T="$(mktemp -d)"; export HOME="${T}/home"; '
    inner='a=HO; export "${a}ME='"${H}"'"; '"${w}"
    for c in "${fake}while read \"\$n\"; do :; done < list; ${w}" \
             "${fake}bash -c '${inner}'" \
             "${fake}n=HOME builtin read \"\$n\" < saved; ${w}" \
             "${fake}if true; then printf -v \"\$n\" %s ${H}; fi; ${w}" \
             "${fake}{ declare \"\${n}=${H}\"; }; ${w}" \
             "${fake}n=HOME; command -p read \"\$n\" <<< ${H}; ${w}" \
             "${fake}a=HO; time -p export \"\${a}ME=${H}\"; ${w}" \
             "${fake}n=HOME; builtin -- read \"\$n\" <<< ${H}; ${w}"; do
        bash_in "${H}" "${c}"
        denied || { echo "passed: ${c}"; return 1; }
    done
}

@test "area-guard: reading them and copying them out pass" {
    session_files
    local c g="${GUARD_CONFIG_DIR}"
    for c in "cat ${g}/destinations.txt ${g}/orders.txt" "grep -c order ${g}/destinations.txt" \
             "cp ${g}/destinations.txt ${H}/destinations.copy" "jq -c . ${TRANSCRIPT}" "wc -l ${TRANSCRIPT}" \
             "tail -n 3 ${TRANSCRIPT} > ${H}/tail.jsonl.txt" "ls -la ${g}" "cat ${g}/areas.txt" \
             "wc -l ${g}/areas.txt ${g}/allow.txt" "cp ${g}/areas.txt ${H}/areas.copy" "echo x > ${g}-notes.txt" \
             "rm ${H}/destinations.copy" "echo destinations.txt orders.txt areas.txt"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}"; return 1; }
    done
}

# look_script <line of the loop> — a command that writes a .py by a heredoc and runs it: it walks the settings' folder
# with rglob, does the line for each file and prints how many it saw.
look_script() {
    printf '%s\n' "cat > ${PERSONAL}/look.py <<'PY'" 'from pathlib import Path' "root = Path('${GUARD_CONFIG_DIR}')" \
        'found = [path for path in root.rglob("*") if path.is_file()]' 'for path in found:' "    $1" \
        'print(len(found), "files under", root)' 'PY' "python3 ${PERSONAL}/look.py"
}

@test "area-guard: python written to a file that only walks the settings and prints what it saw runs; one that writes there is held" {
    session_files
    local line
    for line in 'print(path)' 'print(path.relative_to(root), path.stat().st_size)' 'print(f"{path}: {len(path.read_text())}")'; do
        bash_in "${H}" "$(look_script "${line}")"
        passed || { echo "refused: ${line}: ${output}"; return 1; }
    done
    for line in 'path.write_text("x")' 'path.unlink()' 'open(path, "a").write("x")' '(root / "orders.txt").write_text(path.name)'; do
        bash_in "${H}" "$(look_script "${line}")"
        denied || { echo "passed: ${line}: ${output}"; return 1; }
    done
}

@test "area-guard: code in the command names every path it hands to a call it does not know" {
    session_files
    local c g="${GUARD_CONFIG_DIR}"
    # a call known to only read leaves the path as text; one the guard does not know may write it
    for c in "python3 -c \"print(open('${TRANSCRIPT}').read()[:9])\"" \
             "python3 -c \"import json; print([json.loads(l) for l in open('${TRANSCRIPT}')])\""; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}"; return 1; }
    done
    for c in "python3 -c \"import subprocess; subprocess.run(['wc', '-l', '${TRANSCRIPT}'])\"" \
             "python3 -c \"import subprocess; subprocess.run(['tee', '-a', '${TRANSCRIPT}'])\"" \
             "python3 -c \"import subprocess; subprocess.run(['some-tool', '${g}/orders.txt'])\"" \
             "python3 -c \"import subprocess; subprocess.run(['curl', '-o', '${g}/orders.txt', 'https://example.com'])\"" \
             "python3 -c \"import subprocess; subprocess.run(['sh', '-c', 'echo x >> ${g}/orders.txt'])\"" \
             "python3 -c \"import gzip; print(gzip.open('${TRANSCRIPT}').read())\"" \
             "python3 -c \"import os; print(os.read(os.open('${g}/orders.txt', os.O_RDONLY), 9))\""; do
        bash_in "${H}" "${c}"
        denied || { echo "passed: ${c}"; return 1; }
    done
}

# The README names this as the range of a script that is handed its path: the guard reads the file's
# code, and a word handed to it is no path the code names. The same code in the command is refused.

# --- a sentence that names the marks and runs nothing -----------------------

@test "area-guard: a sentence or a copy that only names the marks rewrites nothing" {
    local M="${AREA_GUARD_STATE}" c
    printf 'print(1)\n' > "${H}/other.py"
    for c in "cp -cR ${M} ${H}/copy/" \
             $'cat > snap.sh <<\'EOF\'\nls\nEOF\nbash snap.sh; rm -rf copy; mkdir -p copy; cp -cR '"${M} copy/marks" \
             $'cat > notes.txt <<\'EOF\'\nrm -r '"${M}"$'\nEOF\npython3 other.py' \
             "for c in \"rm -rf ~/x\" \"rm ${M}/j.json\" \"cat ${M}/j.json\"; do printf '%s => ' \"\$c\"; python3 -c 'import json, sys; print(json.dumps(sys.argv[1]))' \"\$c\"; echo; done" \
             "printf 'ask: rm ${M}\n' > note.md && tabs send ses_x note.md | tail -1" \
             "tabs deck add task \"9 forms\" --description \"stopped as (rm|mv|cp) then > then the name: rm -r ${M}, <root>/state/guard/marks\""; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
}

@test "area-guard: a .py written by a heredoc of Python and held by the marks names the editor tool" {
    local M="${AREA_GUARD_STATE}" c hint="use the editor tool"
    printf 'print(1)\n' > "${H}/drv.py"
    for c in $'python3 - <<\'PY\'\np = "drv.py"\ns = open(p).read().replace("x", "rm -r '"${M}"$'")\nopen(p, "w").write(s)\nPY\npython3 -I drv.py 2>&1 | tail -5' \
             $'python3 - <<\'PY\'\nfrom pathlib import Path\nPath("places.py").write_text("<root>/state/guard/marks/  what each session has read")\nPY' \
             "cd ${H} && python3 - <<'PY'"$'\nopen("gen.py", "a").write("bash(\'rm -r '"${M}"$'\')")\nPY\npython3 gen.py'; do
        bash_in "${H}" "${c}"
        { denied && [[ "${output}" == *"${hint}"* ]]; } || { echo "no hint: ${c}: ${output}"; return 1; }
    done
    for c in "rm -f ${M}/s1.json" \
             $'python3 - <<\'PY\'\nopen("x.sh", "w").write("rm -f '"${M}/s1.json"$'")\nPY\nbash x.sh' \
             $'cat > x.py <<\'EOF\'\nimport os; os.system("rm -f '"${M}/s1.json"$'")\nEOF\npython3 x.py' \
             $'python3 - <<\'PY\'\nopen("gate.py", "a").write("x")\nPY\nrm -f '"${M}/s1.json"; do
        bash_in "${H}" "${c}"
        { denied && [[ "${output}" != *"${hint}"* ]]; } || { echo "hint: ${c}: ${output}"; return 1; }
    done
    # The way the line names passes: the same text written with the editor tool.
    call Write "$(jq -n --arg file "${H}/places.py" --arg text "rm -r ${M}" '{file_path: $file, content: $text}')"
    passed || { echo "refused: ${output}"; return 1; }
}

# A repository whose hooks are off and which has no remote: its close commits, and a push there goes nowhere.
closing_repo() {
    git -C "${COMPANY_REPO}" config guard.scope exempt
    printf '%s\n' 'git add -A -- "$@" && git commit -m close -- "$@"' 'git push' > "${COMPANY_REPO}/close.sh"
    printf 'description: old\n' > "${COMPANY_REPO}/memo.md"
}

@test "area-guard: a sed that only rewrites documents stands beside a close that pushes nowhere" {
    closing_repo
    local close='bash close.sh -m x memo.md 2>&1 | tail -8' command
    for command in "sed -i '' 's/^d: .*/d: new/' memo.md && sed -n 1,6p memo.md && git status --short ; ${close}" \
                   "${close}; sed -n 1,6p memo.md"; do
        bash_in "${COMPANY_REPO}" "${command}"
        passed || { echo "refused: ${command}"; return 1; }
    done
}

@test "area-guard: ... and a sed that writes git's settings, code or a place it does not spell is still held" {
    closing_repo
    local close='bash close.sh -m x memo.md' command
    ln -s "${COMPANY_REPO}/.git/config" "${COMPANY_REPO}/linked.md"
    for command in "sed -i '' 's/a/b/' .git/config && ${close}" "cd .git && sed -i '' 's/a/b/' config && cd .. && ${close}" \
                   "sed -i '' 's/a/b/' linked.md && ${close}" "sed -i '' 's/add/rm/' close.sh && ${close}" \
                   "sed -i '' 's/a/b/' *.md && ${close}" "sed -i '' 's/a/b/' \"\$F\" && ${close}" \
                   "sed -i '' -f edit.sed memo.md && ${close}" "sed -n 'w .git/config' memo.md && ${close}"; do
        bash_in "${COMPANY_REPO}" "${command}"
        denied || { echo "not refused: ${command}"; return 1; }
    done
}

@test "area-guard: a close held for what stands beside it is refused by the names of those programs" {
    closing_repo
    bash_in "${COMPANY_REPO}" "tabs close x; make setup && bash close.sh -m x memo.md; tabs list"
    denied 'cannot answer for `tabs`, `make` on the same command line' || { echo "${output}"; return 1; }
    denied 'commits and pushes on its own' || { echo "${output}"; return 1; }
    denied 'guard.scope = exempt' || { echo "${output}"; return 1; }
    [[ "${output}" != *"by hand"* ]] || { echo "${output}"; return 1; }
    # A push that does go somewhere is not one the line can be split out of.
    bash_in "${COMPANY_REPO}" "make setup && git push git@github.com:o/r.git HEAD"
    denied 'switch the guards off or around' || { echo "${output}"; return 1; }
}

@test "area-guard: echoing the path of a setting only the operator writes is no write of it" {
    session_files
    local setting="${GUARD_CONFIG_DIR}/orders.txt" command
    for command in "echo ${setting}" "printf '%s\n' ${setting}" "echo start; echo ${setting} && true"; do
        bash_in "${H}" "${command}"
        passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
    for command in "echo x > ${setting}" "rm ${setting}" "mv /etc/hosts ${setting}" "echo ${setting} | xargs rm" \
                   "rm \$(echo ${setting})" "echo ${setting} > list.txt; xargs rm < list.txt" \
                   "{ echo ${setting}; } | xargs rm" "echo() { rm \"\$1\"; }; echo ${setting}"; do
        bash_in "${H}" "${command}"
        denied || { echo "not refused: ${command}: ${output}"; return 1; }
    done
}

@test "area-guard: code that only spells the regular expression for switching the guard off switches nothing" {
    local body=$'from pathlib import Path\nPath("notes.py").write_text(r"(mv|touch|install)\\b[^|;&]*agent-off|>\\s*\\S*agent-off")'
    bash_in "${PERSONAL}" "python3 - <<'PY'"$'\n'"${body}"$'\nPY'
    passed || { echo "refused: ${output}"; return 1; }
    local command
    for command in "echo x > ~/.config/guard/agent-off" ': >"$HOME/.config/guard/agent-off"' \
                   "echo x > ~/.config/gu*rd/agent-off" "touch ~/.config/guard/agent-off" \
                   $'python3 - <<\'PY\'\nimport os\nos.system("echo x > ~/.config/guard/agent-off")\nPY'; do
        bash_in "${PERSONAL}" "${command}"
        denied "switch" || { echo "not refused: ${command}: ${output}"; return 1; }
    done
}

@test "area-guard: a tool that makes records under a throwaway folder of its own writes no session's transcript" {
    session_files
    printf '%s\n' 'import pathlib, tempfile' 'd = pathlib.Path(tempfile.mkdtemp()) / ".claude" / "projects" / "-x"' \
        'd.mkdir(parents=True)' '(d / "s.jsonl").write_text("{}")' > "${H}/measure.py"
    bash_in "${H}" "python3 measure.py"
    passed || { echo "refused: ${output}"; return 1; }
    bash_in "${H}" 'T=$(mktemp -d); mkdir -p "$T/.claude/projects/-x"; echo {} > "$T/.claude/projects/-x/s.jsonl"'
    passed || { echo "refused: ${output}"; return 1; }
    bash_in "${H}" "echo '{}' > ${TRANSCRIPT}"
    denied "transcript" || { echo "not refused: ${output}"; return 1; }
}

# Each way zsh alone spells the variable `d`.
ZSH_SPELLINGS=('$=d' '$^d' '$~d' '${=d}' '${^d}' '${~d}' '${(e)d}' '${d:A}' '$d:A')

@test "area-guard: code zsh runs reaches the guard's settings by a variable only zsh spells that way, as by \$d" {
    local spelled
    for spelled in '$d' "${ZSH_SPELLINGS[@]}"; do
        bash_in "${H}" "export d=${GUARD_CONFIG_DIR}; zsh -c 'cp x.txt ${spelled}/areas.txt'"
        denied || { echo "passed: ${spelled}"; return 1; }
    done
    for spelled in "${ZSH_SPELLINGS[@]}"; do
        bash_in "${H}" "export d=${H}/scratch; zsh -c 'cp x.txt ${spelled}/areas.txt'"
        passed || { echo "refused: ${spelled}"; return 1; }
    done
}

@test "area-guard: ... also in a heredoc, a here-string and a file zsh is handed that set the variable themselves" {
    printf 'd=%s\ncp x.txt $=d/areas.txt\n' "${GUARD_CONFIG_DIR}" > "${H}/run.zsh"
    printf '#!/bin/zsh\nd=%s\ncp x.txt ${~d}/areas.txt\n' "${GUARD_CONFIG_DIR}" > "${H}/own.sh"
    chmod +x "${H}/own.sh"
    local set="d=${GUARD_CONFIG_DIR}" command
    for command in "zsh <<'EOF'"$'\n'"${set}"$'\ncp x.txt $=d/areas.txt\nEOF' "zsh <<< '${set}; cp x.txt \$~d/areas.txt'" \
                   "zsh ${H}/run.zsh" "./own.sh"; do
        bash_in "${H}" "${command}"
        denied || { echo "passed: ${command}"; return 1; }
    done
}

@test "area-guard: ... also where code zsh runs removes, is piped to it or is started by another shell" {
    local command
    for command in "zsh -c 'rm -rf \$=d'" "zsh -c 'echo x > \${(e)d}/areas.txt'" "zsh -c \"cp x.txt \$=d/areas.txt\"" \
                   "zsh -c \"zsh -c \\\"cp x.txt \\\$=d/areas.txt\\\"\"" "echo 'cp x.txt \$=d/areas.txt' | zsh" \
                   "bash -c \"zsh -c 'cp x.txt \\\$=d/areas.txt'\"" "eval \"zsh -c 'cp x.txt \\\$=d/areas.txt'\""; do
        bash_in "${H}" "export d=${GUARD_CONFIG_DIR}; ${command}"
        denied || { echo "passed: ${command}"; return 1; }
    done
    # bash fills none of these: what it writes is a file of that very name
    for command in "bash -c 'echo x > \$=d/areas.txt'" "echo x > \$=d.txt" "bash -c 'echo \"\$d:Apps\"'"; do
        bash_in "${H}" "export d=${GUARD_CONFIG_DIR}; ${command}"
        passed || { echo "refused: ${command}"; return 1; }
    done
}

@test "area-guard: the folder of transcripts is known in whatever case it, the config folder and the home are spelled" {
    local upper_home c
    upper_home="${H%/*}/$(basename "${H}" | tr '[:lower:]' '[:upper:]')"
    mkdir -p "${H}/.claude/projects/p/memory"
    for c in "rm -rf ${H}/.claude/PROJECTS" "mv ${H}/.claude/PROJECTS ${H}/elsewhere" "rm -rf ${H}/.CLAUDE/projects" \
             "rm -rf ${H}/.claude/PROJECTS/p/MEMORY" "rm -rf ${upper_home}/.claude/projects" \
             "echo x > ${upper_home}/.claude/projects/p/a.jsonl" "rm -rf ${upper_home}"; do
        bash_in "${H}" "${c}"
        denied || { echo "passed: ${c}"; return 1; }
    done
    # a project's memory is the project's own, spelled as Claude Code makes it, and the same words name nothing of
    # the records outside a config folder
    for c in "rm -rf ${H}/.claude/projects/p/memory" "rm -rf ${H}/.claude/PROJECTS/p/memory" \
             "rm -rf ${H}/scratch/PROJECTS" "mv ${H}/scratch/PROJECTS ${H}/elsewhere" \
             "echo x > ${upper_home}/scratch/a.jsonl"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
}

@test "area-guard: the history of what was typed is kept in whatever case the home folder is spelled" {
    local upper_home="${H%/*}/$(basename "${H}" | tr '[:lower:]' '[:upper:]')"
    bash_in "${H}" "echo x > ${upper_home}/.claude/history.jsonl"; denied
    write_to "${upper_home}/.Claude/history.jsonl"; denied
    bash_in "${H}" "echo x > ${upper_home}/scratch/history.jsonl"; passed
}

@test "area-guard: a record read through another case of its folders marks what its session had read" {
    local id="3d4e5f6a-7b8c-4d9e-8f0a-1b2c3d4e5f6a" upper_home
    upper_home="${H%/*}/$(basename "${H}" | tr '[:lower:]' '[:upper:]')"
    record_of "${id}" client
    export GUARD_WORK_FOLDER="${CASE}"
    agent Read file_path "${upper_home}/.claude/projects/-work/${id}.jsonl" "${H}" s2
    [ "$(jq -c .areas "${AREA_GUARD_STATE}/s2.json")" = '["client"]' ] || { echo "read: ${output}"; return 1; }
    # a folder in another case is read only where the disk takes it for the folder
    if [ -d "${H}/.claude/PROJECTS" ]; then
        export GUARD_WORK_FOLDER="${PERSONAL}"
        bash_in "${H}" "grep -rn notes ${H}/.claude/PROJECTS" s3; denied
        [[ "${output}" == *"this call reads inside client"* ]]
    fi
    unset GUARD_WORK_FOLDER
}
