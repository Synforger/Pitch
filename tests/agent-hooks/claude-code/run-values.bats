#!/usr/bin/env bats
# agent-hooks/claude-code/calls/run_values.py — how much of a code that hands its runners round is read: the time it
# takes, and what is still read of a code that makes more runs than are put together. What one run is judged as is
# tested in area-guard-switch-off.bats.

load ../../_internal/helpers
load _internal/area-guard

# read_by <file of Python> — runs the file with the folders of the hook's modules on its path.
read_by() {
    run env PYTHONPATH="${GUARD_ROOT}/agent-hooks/claude-code:${GUARD_ROOT}/_common" python3 -B "$1"
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
}

@test "run values: a name handed round twice as many functions takes about twice as long to read" {
    cat > "${BATS_TEST_TMPDIR}/grown.py" <<'PY'
import time

import code_git


def seconds(count):
    took = []
    for turn in range(3):
        code = f"import subprocess  # {turn}\n" + "".join(
            f"def f{n}(word):\n    return f{(n + 1) % count}(word)\n" for n in range(count)) \
            + "def go(word):\n    subprocess.run(word)\nlist(map(go, [['git', 'push']]))\n"
        began = time.process_time()
        runs = code_git.python_runs(code, None)
        took.append(time.process_time() - began)
        assert "git push" in [run.line for run in runs], runs
    return min(took)


once, twice = seconds(200), seconds(400)
print(once, twice)
assert twice < 3 * once
PY
    read_by "${BATS_TEST_TMPDIR}/grown.py"
}

@test "run values: a command behind more runs than are put together is judged as the same line typed" {
    local setting
    for setting in '"core.hooksPath", "/dev/null"' '"user.name", "t"'; do
        {
            echo 'import subprocess'
            for n in {1..2100}; do echo "list(map(subprocess.run, [['echo', 'n${n}']]))"; done
            echo "list(map(subprocess.run, [['git', 'config', ${setting}]]))"
        } > "${PERSONAL}/built.py"
        bash_in "${PERSONAL}" "python3 built.py"
        case "${setting}" in
            *hooksPath*) denied || { echo "not refused: ${output}"; return 1; } ;;
            *) passed || { echo "refused: ${output}"; return 1; } ;;
        esac
    done
}

# behind_many <runners beside os.system> <call of the code that hands WORD to each `go`> — built.py: 2100 harmless runs,
# each runner handed a harmless word, and then the call, refused with a setting that turns the hooks off.
behind_many() {
    local word n
    for word in 'git config core.hooksPath /dev/null' 'git status'; do
        {
            echo 'import os, subprocess'
            for n in {1..2100}; do echo "list(map(subprocess.run, [['echo', 'n${n}']]))"; done
            echo 'how = ['
            for ((n = 0; n < $1; n++)); do echo "    lambda w: subprocess.run(['tool${n}', w]),"; done
            echo '    os.system]'
            echo 'for go in how:'
            echo "    ${2//WORD/\"x\"}"
            echo "    ${2//WORD/\"${word}\"}"
        } > "${PERSONAL}/built.py"
        bash_in "${PERSONAL}" "python3 built.py"
        case "${word}" in
            *hooksPath*) denied || { echo "not refused, $1 runners, $2: ${output}"; return 1; } ;;
            *) passed || { echo "refused, $1 runners, $2: ${output}"; return 1; } ;;
        esac
    done
}

@test "run values: the one word a call hands on is read with every runner, those read before too" {
    behind_many 5 'apply(go, WORD)'
}

@test "run values: ... and so it is with more runners than a call of few pairs has" {
    behind_many 40 'apply(go, WORD)'
}

@test "run values: the one word of a list a call hands on is read with every runner" {
    behind_many 40 'list(map(go, [WORD]))'
}

@test "run values: each word a call hands many runners is read, behind a call that hands as many" {
    cat > "${BATS_TEST_TMPDIR}/each.py" <<'PY'
import code_git

COUNT = 60
code = "import subprocess\nhow = [" + ", ".join(f"lambda w: subprocess.run(['tool{n}', *w])" for n in range(COUNT)) + "]\n"
for name in ("first", "last"):
    code += f"{name} = [" + ", ".join(f"['{name}{n}']" for n in range(COUNT)) + "]\n"
    code += f"for go in how:\n    list(map(go, {name}))\n"
lines = [run.line.split() for run in code_git.python_runs(code, None)]
words = {line[1] for line in lines if len(line) > 1}
for name in ("first", "last"):
    assert {f"{name}{n}" for n in range(COUNT)} <= words, words
PY
    read_by "${BATS_TEST_TMPDIR}/each.py"
}

@test "run values: what a name holds reaches a runner by every way the code hands it on" {
    cat > "${BATS_TEST_TMPDIR}/ways.py" <<'PY'
import code_git

LINE = '["git", "push", "--no-verify"]'
RUN_ALL = "    list(map(subprocess.run, cmds))\n"
WORK = f"cmds = [{LINE}]\ndef work(cmds):\n{RUN_ALL}"
WAYS = {
    "put in by a helper under its own name": f"def put(out):\n    out.append({LINE})\ndef fill(made):\n    put(made)\n"
                                             f"cmds = []\nfill(cmds)\nlist(map(subprocess.run, cmds))\n",
    "given back": f"def build():\n    made = [{LINE}]\n    return made\nlist(map(subprocess.run, build()))\n",
    "given back beside another": f"def build():\n    made = [{LINE}]\n    return made, 0\ncmds, count = build()\n"
                                 "list(map(subprocess.run, cmds))\n",
    "given one by one": f"def build():\n    for cmd in [{LINE}]:\n        yield cmd\nlist(map(subprocess.run, build()))\n",
    "the values of a dict": f"for cmds in {{'a': [{LINE}]}}.values():\n    list(map(subprocess.run, cmds))\n",
    "the rest of a call": f"def go(*cmds):\n{RUN_ALL}go({LINE})\n",
    "a word by keyword alone": f"def go(*, cmds):\n{RUN_ALL}go(cmds=[{LINE}])\n",
    "a call spread over its places": f"def go(run, cmds):\n    list(map(run, cmds))\ngo(*(subprocess.run, [{LINE}]))\n",
    "a thread": f"import threading\n{WORK}threading.Thread(target=work, args=(cmds,)).start()\n",
    "a pool": f"{WORK}pool.submit(work, cmds)\n",
    "a def of the code that calls it": f"{WORK}def spawn(run, *words):\n    run(*words)\nspawn(work, cmds)\n",
    "a lambda handed to a def": f"def spawn(go, words):\n    go(words)\n"
                                f"spawn(lambda cmds: list(map(subprocess.run, cmds)), [{LINE}])\n",
    "a table of defs": f"{WORK}how = {{'a': work}}\nhow['a'](cmds)\n",
    "a def that wraps it": f"{WORK}def wrap(run):\n    def inner(cmds):\n        return run(cmds)\n    return inner\n"
                           "wrap(work)(cmds)\n",
    "a partial called later": f"import functools\n{WORK}go = functools.partial(work)\ngo(cmds)\n",
    "an object that keeps it": f"{WORK}class Keeps:\n    def __init__(self, run):\n        self.run = run\n"
                               "    def go(self, cmds):\n        self.run(cmds)\nKeeps(work).go(cmds)\n",
    "a def got by its name": f"{WORK}globals()['work'](cmds)\n",
    "a method got by its name": f"class Runs:\n    def work(self, cmds):\n    {RUN_ALL}cmds = [{LINE}]\n"
                                "getattr(Runs(), 'work')(cmds)\n",
    "twelve defs in a row": f"{WORK}" + "".join(f"def go{n}(cmds):\n    {f'go{n - 1}' if n else 'work'}(cmds)\n"
                                               for n in range(12)) + f"go11([{LINE}])\n",
    "global": f"def choose():\n    global run\n    run = subprocess.run\ndef go():\n    list(map(run, [{LINE}]))\n",
    "nonlocal": "def outer():\n    run = None\n    def choose():\n        nonlocal run\n        run = subprocess.run\n"
                f"    choose()\n    list(map(run, [{LINE}]))\n",
    "the body of a class": f"run = subprocess.run\nclass Runs:\n    run = run\n    out = list(map(run, [{LINE}]))\n",
}
missed = [way for way, code in WAYS.items()
          if "git push --no-verify" not in [run.line for run in code_git.python_runs(f"import subprocess\n{code}", None)]]
assert not missed, missed
PY
    read_by "${BATS_TEST_TMPDIR}/ways.py"
}

@test "run values: what another function gives a name so spelled is not read for a runner's word" {
    cat > "${BATS_TEST_TMPDIR}/apart.py" <<'PY'
import code_git
from code_writes import python

CODE = """import subprocess
REFUSED = ["git push --no-verify"]
def told():
    words = REFUSED
    for word in words:
        print(word)
def each(words, run):
    return [run(word) for word in words]
def go(words):
    return each(words, lambda word: subprocess.run(["python3", "tool.py", word]))
go(["a", "b"])
"""
assert "python3 tool.py a" in [run.line for run in code_git.python_runs(CODE, None)]
assert python.git_skip(CODE) is None, python.git_skip(CODE)
together = CODE.replace('go(["a", "b"])', 'go(REFUSED)')
assert python.git_skip(together)
PY
    read_by "${BATS_TEST_TMPDIR}/apart.py"
}
