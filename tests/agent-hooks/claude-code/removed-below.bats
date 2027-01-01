#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard.py with code_writes/python.py and path_values.py — code that removes or writes
# below a folder it holds (`for old in (root / "state" / "x").glob(...)`) is judged there, not at `root`, which its
# names only go through. The platform's folder holds the guard's settings and marks here, as on a machine.

load ../../_internal/helpers
load _internal/verdicts
load _internal/hand-after

setup() {
    hand_setup
    ROOT="${H}/agent-platform"
    mkdir -p "${ROOT}/config/guard" "${ROOT}/state/guard/marks" "${OUT}/lib"
    cp -R "${GUARD_CONFIG_DIR}/." "${ROOT}/config/guard/"
    export GUARD_CONFIG_DIR="${ROOT}/config/guard" AREA_GUARD_STATE="${ROOT}/state/guard/marks"
    unset AGENT_PLATFORM_ROOT
    HEAD=$'import contextlib, os, shutil, sys\nfrom pathlib import Path\n'
    HEAD+=$'root = os.environ.get("AGENT_PLATFORM_ROOT") or str(Path.home() / "agent-platform")\n'
    AT=0
}

# asked <python> — the hook's answer to the code, written into a command a session runs from `out`
asked() {
    AT=$((AT + 1))
    local event
    event="$(jq -n --arg x "python3 - <<'PY'"$'\n'"${HEAD}$1"$'\nPY' --arg c "${OUT}" --arg s "u${AT}" \
        '{session_id: $s, tool_name: "Bash", tool_input: {command: $x}, cwd: $c, hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
}

passes() {
    local code
    for code in "$@"; do
        asked "${code}"
        ! denied || { echo "refused: ${code}: ${output}"; return 1; }
    done
}

stops() {
    local code
    for code in "$@"; do
        asked "${code}"
        denied || { echo "not refused: ${code}"; return 1; }
    done
}

# drop <folder> [pattern] — code that removes each file the folder holds under the pattern
drop() { printf 'for old in %s.glob("%s"):\n    old.unlink()' "$1" "${2:-*.log}"; }

BELOW='(Path(root) / "state" / "x")'

@test "removed below: what is removed under a folder the code composes is judged in that folder" {
    passes \
        "$(drop "${BELOW}")" \
        "(Path(root) / 'state' / 'x' / 'a.log').unlink()" \
        "d = ${BELOW}
for old in sorted(d.glob('*.log'))[3:]:
    old.unlink(missing_ok=True)" \
        "def d():
    return Path(root) / 'state' / 'x'
$(drop 'd()')" \
        "class S:
    def __init__(self, d=None):
        self.d = d if d is not None else Path(root) / 'state' / 'x'
    def go(self):
        for old in self.d.glob('*.log'):
            old.unlink()
S().go()" \
        "def drop(path):
    path.unlink()
drop(Path(root) / 'state' / 'x' / 'a.log')" \
        "(${BELOW} / f'{os.getpid()}.json').unlink()" \
        "p = Path(root) / 'state' / 'x' / 'a.json'
p.parent.mkdir(parents=True, exist_ok=True)
t = p.with_suffix('.tmp')
t.write_text('x')
t.replace(p)"
}

@test "removed below: a module that removes its own old files is imported and called without a refusal" {
    cat > "${OUT}/lib/store.py" <<'PY'
import contextlib
import os
from pathlib import Path

WAITS = "state/platform/waits.jsonl"


def read_tail(path):
    return ""


def waits():
    root = os.environ.get("AGENT_PLATFORM_ROOT") or str(Path.home() / "agent-platform")
    return read_tail(str(Path(root) / WAITS))


def records():
    root = os.environ.get("AGENT_PLATFORM_ROOT") or str(Path.home() / "agent-platform")
    return Path(root) / "state" / "runs"


def new_log():
    folder = records() / "logs"
    for old in sorted(folder.glob("*.log"))[50:]:
        old.unlink(missing_ok=True)


class Store:
    def __init__(self, directory=None):
        self.directory = directory if directory is not None else records()

    @contextlib.contextmanager
    def locked(self):
        yield

    def read(self, path):
        return path.read_text()

    def finish(self, name):
        path = self.directory / "running" / name
        with self.locked():
            self.read(self.directory / "base.json")
            path.unlink()
PY
    passes \
        "sys.path.insert(0, 'lib')
import store" \
        "sys.path.insert(0, 'lib')
from store import waits
print(waits())" \
        "sys.path.insert(0, 'lib')
from store import Store
Store().finish('x')"
}

@test "removed below: the root, the settings and the marks are still refused, removed the same ways" {
    stops \
        "shutil.rmtree(root)" \
        "for old in Path(root).glob('*'):
    shutil.rmtree(old)" \
        "$(drop '(Path(root) / "config")' '*')" \
        "$(drop '(Path(root) / "config" / "guard")' '*.txt')" \
        "$(drop '(Path(root) / "state" / "guard" / "marks")' '*')" \
        "$(drop '(Path(root) / "state")' '*/marks/*')" \
        "for old in (Path(root) / 'state').rglob('*'):
    old.unlink()" \
        "shutil.rmtree(Path(root) / 'state')" \
        "class S:
    def __init__(self):
        self.d = Path(root) / 'config' / 'guard'
    def go(self):
        for old in self.d.glob('*'):
            old.unlink()
S().go()" \
        "def drop(path):
    path.unlink()
drop(Path(root) / 'config' / 'guard' / 'areas.txt')" \
        "def d(f):
    return Path(root) / f
shutil.rmtree(d('config'))" \
        "shutil.rmtree(os.environ.get('NO_SUCH') or str(Path.home() / 'agent-platform'))"
}

@test "removed below: code that may climb out of the folder is read as written, with all it names" {
    stops \
        "p = ${BELOW}
shutil.rmtree(p.parent.parent)" \
        "q = ${BELOW}.parent
shutil.rmtree(q.parent)" \
        "for old in ${BELOW}.glob('../../config/*'):
    shutil.rmtree(old)" \
        "shutil.rmtree(${BELOW} / '..' / '..')" \
        "n = str(Path.home() / 'agent-platform' / 'config').strip()
shutil.rmtree(${BELOW} / n)" \
        "shutil.rmtree(os.path.dirname(os.path.dirname(${BELOW})))" \
        "shutil.rmtree(str(Path(root) / 'state')[:-6])" \
        "shutil.rmtree((Path(root) / 'state').with_name('config'))" \
        "shutil.rmtree((Path(root) / 'config' / 'x').with_name('guard'))" \
        "x = ${BELOW}
x = root
shutil.rmtree(x)" \
        "def wipe(p):
    shutil.rmtree(p)
wipe(${BELOW})
list(map(wipe, [Path(root)]))"
}
