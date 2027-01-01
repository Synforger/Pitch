#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard.py with code_writes/python.py and path_values.py — code that removes
# below a folder it holds (`for old in (root / "state" / "x").glob(...)`) is judged there, not at `root`, which its
# names only go through. The platform's folder holds the guard's settings and marks here, as on a machine.
# A removal under a folder that holds a place the guard keeps is read as written.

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

# kept — the platform with every place the guard keeps in it: the guard's clone its hooks link to, the table of the
# tabs' conversations, the corpus tables, the audit logs, the word tables and a tier's boundary
kept() {
    mkdir -p "${ROOT}/tools/guard-dispatcher/scripts" "${ROOT}/state/claude-pwa-client/data" "${ROOT}/cache/guard/corpus" \
        "${ROOT}/state/guard/audit" "${ROOT}/state/guard/word-tables" "${ROOT}/agents/a/tiers/co" "${H}/.git-hooks" \
        "${H}/field/co"
    printf 'x\n' > "${ROOT}/tools/guard-dispatcher/scripts/guard-update.sh"
    ln -s "${ROOT}/tools/guard-dispatcher/scripts" "${H}/.git-hooks/scripts"
    printf 'co ~/field/co\n' > "${ROOT}/agents/a/tiers/co/boundary.txt"
    export AGENT_PLATFORM_ROOT="${ROOT}"
}

# filed <refused|passed> <python>... — each written to a file the session then starts, all judged at once
filed() {
    local want="$1" code answer n=0 waited=()
    shift
    for code in "$@"; do
        n=$((n + 1))
        printf '%s\n' "${HEAD}${code}" > "${OUT}/f${n}.py"
        jq -n --arg x "python3 f${n}.py" --arg c "${OUT}" --arg s "f${n}" \
            '{session_id: $s, tool_name: "Bash", tool_input: {command: $x}, cwd: $c, hook_event_name: "PreToolUse"}' \
            > "${OUT}/f${n}.event"
        hook_entry "${HOOK}" < "${OUT}/f${n}.event" > "${OUT}/f${n}.answer" &
        waited+=($!)
    done
    for n in "${waited[@]}"; do wait "${n}" || return 1; done
    n=0
    for code in "$@"; do
        n=$((n + 1))
        answer=passed
        grep -q '"permissionDecision": "deny"' "${OUT}/f${n}.answer" && answer=refused
        [ "${answer}" = "${want}" ] || { echo "not ${want}: ${code}"; cat "${OUT}/f${n}.answer"; return 1; }
    done
}

# ways <place> — code that removes what the folder at the place holds: by its listing, by `*`, the old ones of it
ways() {
    local at="(Path(root) / \"$1\")"
    printf 'for p in %s.iterdir():\n    shutil.rmtree(p)\0' "${at}"
    printf 'for p in %s.glob("*"):\n    shutil.rmtree(p)\0' "${at}"
    printf 'for p in sorted(%s.glob("*"))[3:]:\n    shutil.rmtree(p)\0' "${at}"
}

PLACES='tools state/claude-pwa-client cache cache/guard state state/guard agents config'

@test "removed below: a file that removes under a folder holding a place the guard keeps is refused, the root from the environment" {
    kept
    local place code forms=()
    for place in ${PLACES}; do
        forms+=("shutil.rmtree(Path(root) / \"${place}\")")
        while IFS= read -r -d '' code; do forms+=("${code}"); done < <(ways "${place}")
    done
    filed refused "${forms[@]}"
    filed passed "$(ways state/runs/logs | tr '\0' '\n')"
}

@test "removed below: ... and with the root spelled from the home folder, which one path settles" {
    kept
    local place code forms=() home='root = str(Path.home() / "agent-platform")'$'\n'
    for place in ${PLACES}; do
        while IFS= read -r -d '' code; do forms+=("${home}${code}"); done < <(ways "${place}")
    done
    filed refused "${forms[@]}"
    filed passed "${home}$(ways state/runs/logs | tr '\0' '\n')"
}

@test "removed below: a listing that may give the folder itself is read as written where what holds it is removed" {
    kept
    local at='(Path(root) / "config" / "x")' pattern forms=()
    for pattern in 'glob("**")' 'glob("**/")' 'glob(pattern="**")' 'rglob("")' 'rglob("**")' 'glob("a/**")'; do
        forms+=("for f in ${at}.${pattern}:"$'\n''    shutil.rmtree(f.parent)')
    done
    filed refused "${forms[@]}"
    filed passed "for f in (Path(root) / \"state\" / \"x\" / \"y\").glob(\"*\"):"$'\n''    shutil.rmtree(f.parent)'
}
