#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard.py + script_roots.py — a path under a folder that a `$(…)` gives a variable (a new
# temporary folder, or one taken from the script's own place) is judged under that folder, not under the folder the
# command stands in; what only looks like such a folder, or may not be moved into, is judged as before.
#
# The fixtures of hand-after.bats (`tell`): a session that has read inside the client `bolt`, and a command that stands
# in a folder of the client `acme`, which it has not read. The scripts lie in a folder in no area.

load ../../_internal/helpers
load _internal/verdicts
load _internal/hand-after

#: The root of a script two folders down from its own.
ROOT='D="$(cd "$(dirname "$0")/.." && pwd)"'

setup() {
    hand_setup
    printf 'the second client keeps its own notes\n' > "${BOLT}/n.md"
    read_in "${BOLT}/n.md"
    mkdir -p "${ACME}/sub/.tooling/lib" "${OUT}/tool/dist"
    printf 'keep\n' > "${ACME}/sub/.tooling/lib/w.py"
    : > "${OUT}/w.py"
    DIST="${OUT}/tool/dist"
}

# script <name> <line>...: a script of ${DIST}
script() { local name="$1"; shift; printf '%s\n' "$@" > "${DIST}/${name}"; }

judged() {
    run hook_entry "${HOOK}" <<< "$(jq -n --arg x "$1" --arg c "${2:-${ACME}/sub}" \
        '{session_id: "s1", tool_name: "Bash", tool_input: {command: $x}, cwd: $c, hook_event_name: "PreToolUse"}')"
}

refused() {
    local line
    for line in "$@"; do
        judged "${line}"
        denied "area-guard" && ! denied "the guard broke" || { echo "not refused: ${line} :: ${output}"; return 1; }
    done
}

passed() {
    local line
    for line in "$@"; do
        judged "${line}"
        [ "${status}" -eq 0 ] && ! denied || { echo "refused: ${line} :: ${output}"; return 1; }
    done
}

@test "a path under a folder taken from the script's place is judged there" {
    script two.sh 'SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"' \
        'AGENT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"' 'for p in one.txt two/; do' \
        '    dst="$AGENT_DIR/${p%/}"' '    cp "$SCRIPT_DIR/two.sh" "$dst"' 'done'
    script one.sh 'AGENT_DIR="$(cd "$(dirname "$0")/../.." && pwd)"' 'for p in one.txt two/; do' \
        '    dst="$AGENT_DIR/${p%/}"' '    cp "$0" "$dst"' '    rm -rf "$dst"' 'done'
    script bare.sh 'D=$(cd $(dirname $0) && pwd)' 'cp "$0" "$D/${1%/}"'
    passed "bash ${DIST}/two.sh" "bash ${DIST}/one.sh" "${DIST}/one.sh" "bash ${DIST}/bare.sh" \
        "source ${DIST}/two.sh"
}

@test "a path under a new temporary folder is judged there" {
    script m.sh 'set -e' 'TMP="$(mktemp -d)"' 'REPO="$TMP/repo"' 'mkdir -p "$REPO/.tooling/lib"' 'cd "${REPO}"' \
        "cp ${OUT}/w.py .tooling/lib/"
    passed "REPO=\"\$(mktemp -d)/repo\"; mkdir -p \"\$REPO/.tooling/lib\"; cd \"\${REPO}\"; cp ${OUT}/w.py .tooling/lib/" \
        "REPO=\"\$(mktemp -d)\"; cd \"\${REPO}\"; cp ${OUT}/w.py .tooling/lib/" \
        "T=\"\$(mktemp -d -t x.XXXXXX)\"; cp ${OUT}/w.py \"\$T/x\"" \
        "bash ${DIST}/m.sh"
}

# agent_script: a script of an agent's folder, inside an area around every other, as the one the platform lies in:
# what was read inside a client may be written there
agent_script() {
    OWN="${H}/platform/agents/one"
    mkdir -p "${OWN}/.tooling"
    printf '%s\n' 'D="$(cd "$(dirname "$0")/.." && pwd)"' 'for p in a b; do' '    dst="$D/${p%/}"' \
        '    cp "$0" "$dst"' 'done' > "${OWN}/.tooling/s.sh"
    printf 'home ~\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
}

@test "a script of an agent's own folder, inside an area, is judged there" {
    agent_script
    export AGENT_PLATFORM_ROOT="${H}/platform"
    passed "bash ${OWN}/.tooling/s.sh"
}

@test "a script of a folder inside an area that is no agent's is read as before" {
    agent_script
    refused "bash ${OWN}/.tooling/s.sh"
}

@test "a name set some other way too is read as before" {
    refused "T=\"\$(mktemp -d)\"; T=\$X; cp ${OUT}/w.py \"\$T/f\"" \
        "T=\"\$(mktemp -d)\"; read T; cp ${OUT}/w.py \"\$T/f\"" \
        "T=\"\$(mktemp -d)\"; [ -n \"\$Y\" ] && T=\$X; cp ${OUT}/w.py \"\$T/f\"" \
        "T=\"\$(mktemp -d)\"; T=\$X true; cp ${OUT}/w.py \"\$T/f\"" \
        "[ -n \"\$Y\" ] && T=\"\$(mktemp -d)\"; cp ${OUT}/w.py \"\$T/f\"" \
        "true || T=\"\$(mktemp -d)\"; cp ${OUT}/w.py \"\$T/f\"" \
        "if [ -n \"\$Y\" ]; then T=\"\$(mktemp -d)\"; fi; cp ${OUT}/w.py \"\$T/f\"" \
        "eval \"\$Z\"; T=\"\$(mktemp -d)\"; cp ${OUT}/w.py \"\$T/f\""
}

@test "what only looks like mktemp is read as before" {
    refused "mktemp() { echo .; }; T=\"\$(mktemp -d)\"; cp ${OUT}/w.py \"\$T/f\"" \
        "PATH=.:\$PATH; T=\"\$(mktemp -d)\"; cp ${OUT}/w.py \"\$T/f\"" \
        "T=\"\$(./mktemp -d)\"; cp ${OUT}/w.py \"\$T/f\"" \
        "T='\$(mktemp -d)'; cp ${OUT}/w.py \"\$T/f\""
}

@test "a cd into a root that may fail leaves the shell where it was" {
    script none.sh "${ROOT}" 'cd "$D/none"' 'rm -rf *'
    script on.sh 'set -e' 'T="$(mktemp -d)"' 'cd "$T/none" || true' 'rm -rf *'
    refused 'cd "$X"; rm -rf *' \
        'T="$(mktemp -d)/repo"; cd "$T"; rm -rf *' \
        'T="$(mktemp -d /nonexistent/XXXXXX)"; cd "$T"; rm -rf *' \
        'T="$(mktemp -u -d)"; cd "$T"; rm -rf *' \
        "bash ${DIST}/none.sh" \
        "bash ${DIST}/on.sh"
}

@test "a path that goes back up from a root is read as before" {
    script for.sh "${ROOT}" 'for p in ../../x y; do cp "$0" "$D/${p%/}"; done'
    script name.sh "${ROOT}" 'for p in ../../x y; do dst="$D/${p%/}"; cp "$0" "$dst"; done'
    refused "bash ${DIST}/for.sh" "bash ${DIST}/name.sh"
}

@test "a script in another area, or one whose own path is not its file, is read as before" {
    mkdir -p "${ACME}/dist"
    printf '%s\n' "${ROOT}" 'for p in f.txt; do cp "$0" "$D/${p%/}"; done' > "${ACME}/dist/a.sh"
    script zero.sh "${ROOT}" 'cp w "$D/${p%/}"'
    script source.sh 'D="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"' 'cp w "$D/${p%/}"'
    refused "bash ${ACME}/dist/a.sh" \
        "bash < ${DIST}/zero.sh" \
        "source ${DIST}/zero.sh" \
        "zsh ${DIST}/source.sh"
}

@test "a root with another area below it or linked in it is read as before" {
    mkdir -p "${H}/dist"
    printf '%s\n' "${ROOT}" 'cp "$0" "$D/${p%/}"' > "${H}/dist/a.sh"
    script a.sh "${ROOT}" 'cp "$0" "$D/${p%/}"'
    ln -s "${ACME}" "${OUT}/tool/into"
    printf 'T=%s\n' "${ACME}" > "${OUT}/y.sh"
    refused "bash ${H}/dist/a.sh" \
        "bash ${DIST}/a.sh" \
        "T=\"\$(mktemp -d)\"; ln -s ${ACME} \"\$T/z\"; cp ${OUT}/w.py \"\$T/z/f.txt\"" \
        "T=\"\$(mktemp -d)\"; . ${OUT}/y.sh; cp ${OUT}/w.py \"\$T/f.txt\""
}

#: A new temporary folder, as a line and a script write it.
MADE='T="$(mktemp -d)"'

# program <name> <line>...: a script of ${DIST}, and the line that runs it as a program
program() { local name="$1"; shift; script "${name}" "$@"; printf 'bash %s' "${DIST}/${name}"; }

@test "set -e typed on a line, or not in effect where the cd stands, moves into no root" {
    refused "set -e; set +e; ${MADE}; cd \"\$T/none\"; rm -rf *" \
        "${MADE}; cd \"\$T/none\"; rm -rf *; set -e" \
        "set -e; ${MADE}; cd \"\$T/none\"; rm -rf *" \
        "$(program off.sh 'set -e' 'set +e' "${MADE}" 'cd "$T/none"' 'rm -rf *')" \
        "$(program later.sh "${MADE}" 'cd "$T/none"' 'rm -rf *' 'set -e')" \
        "$(program never.sh 'f() { set -e; }' "${MADE}" 'cd "$T/none"' 'rm -rf *')" \
        "$(program apart.sh '(set -e)' "${MADE}" 'cd "$T/none"' 'rm -rf *')" \
        "$(program args.sh 'set -- -e' "${MADE}" 'cd "$T/none"' 'rm -rf *')" \
        "$(program waits.sh '[ -n "$Z" ] && set -e' "${MADE}" 'cd "$T/none"' 'rm -rf *')" \
        "$(program read.sh 'set -e' '. ./lib.sh' "${MADE}" 'cd "$T/none"' 'rm -rf *')"
}

@test "set -e does not end the shell for a cd in a condition, a list or a group" {
    refused "$(program if.sh 'set -e' "${MADE}" 'if cd "$T/none"; then ls; fi' 'rm -rf *')" \
        "$(program while.sh 'set -e' "${MADE}" 'while cd "$T/none"; do break; done' 'rm -rf *')" \
        "$(program not.sh 'set -e' "${MADE}" '! cd "$T/none"' 'rm -rf *')" \
        "$(program group.sh 'set -e' "${MADE}" '{ cd "$T/none"; ls; } || true' 'rm -rf *')" \
        "$(program called.sh 'set -e' "${MADE}" 'f() { cd "$T/none"; rm -rf *; }' 'f || true')" \
        "$(program and.sh 'set -e' "${MADE}" 'cd "$T/none" && ls' 'rm -rf *')"
    script sourced.sh 'set -e' "${MADE}" 'cd "$T/none"' 'rm -rf *'
    refused "source ${DIST}/sourced.sh"
}

@test "a folder that may be gone, or may never have been made, is not moved into" {
    refused "${MADE}; mkdir \"\$T/a\"; rm -rf \"\$T/a\"; cd \"\$T/a\"; rm -rf *" \
        "${MADE}; mkdir \"\$T/a\"; mv \"\$T/a\" \"\$T/b\"; cd \"\$T/a\"; rm -rf *" \
        "${MADE}; rm -rf \"\$T\"; cd \"\$T\"; rm -rf *" \
        "${MADE}; x=\$(rm -rf \"\$T\"); cd \"\$T\"; rm -rf *" \
        "${MADE}; bash clean.sh; cd \"\$T\"; rm -rf *" \
        "${MADE}; false && mkdir \"\$T/a\"; cd \"\$T/a\"; rm -rf *" \
        "${MADE}; if false; then mkdir \"\$T/a\"; fi; cd \"\$T/a\"; rm -rf *" \
        "${MADE}; mkdir \"\$T/a/b\"; cd \"\$T/a/b\"; rm -rf *" \
        "${MADE}; echo x > \"\$T/a\"; mkdir -p \"\$T/a\"; cd \"\$T/a\"; rm -rf *" \
        "${MADE}; mkdir -m 000 \"\$T/a\"; cd \"\$T/a\"; rm -rf *" \
        "${MADE}; U=\"\$(mktemp -d)\"; mkdir \"\$T/a\"; cd \"\$U/a\"; rm -rf *" \
        "T=\"\$(mktemp -d ${OUT}/fixed)\"; cd \"\$T\"; rm -rf *"
    mkdir -p "${DIST}/sub"
    script gone.sh 'D="$(cd "$(dirname "$0")" && pwd)"' 'cd "$D/sub"' 'rm -rf *'
    printf 'rm -rf %s\n' "${DIST}/sub" > "${OUT}/clean.sh"
    refused "rm -rf ${DIST}/sub; bash ${DIST}/gone.sh" \
        "bash ${OUT}/clean.sh; bash ${DIST}/gone.sh" \
        "python3 -c 'import shutil; shutil.rmtree(\"${DIST}/sub\")'; bash ${DIST}/gone.sh"
}

@test "a cd that does not move this shell moves the reading nowhere" {
    refused "${MADE}; cd \"\$T\" & rm -rf *" \
        "${MADE}; cd \"\$T\" | cat; rm -rf *" \
        "${MADE}; f() { cd \"\$T/none\" || return; }; f; rm -rf *" \
        "${MADE}; cd \"\$T/none\" || return; rm -rf *" \
        "${MADE}; cd \"\$T/none\" || { exit 1; }; rm -rf *" \
        "${MADE}; cd \"\$T/none\" || exit 1 | cat; rm -rf *" \
        "${MADE}; (cd \"\$T/none\" || exit 1); rm -rf *" \
        "${MADE}; cd \"\$T\" < /nonexistent; rm -rf *" \
        "${MADE}; command cd \"\$T\"; rm -rf *" \
        "${MADE}; pushd \"\$T\"; popd; rm -rf *" \
        "${MADE}; f() { cd \"\$1\"; }; false && f \"\$T\"; rm -rf *; cd \"\$T\"" \
        "${MADE}; for d in ; do cd \"\$T\"; done; rm -rf *" \
        "${MADE}; cd \"\$T\"; cd -; rm -rf *" \
        "${MADE}; (cd \"\$T\"); rm -rf *"
}

@test "after a root was moved into, what the line does not spell is read where it stood too" {
    printf 'cd -\n' > "${OUT}/back.sh"
    refused "O=\$(pwd); ${MADE}; cd \"\$T\"; cd \"\$O\"; rm -rf *" \
        "${MADE}; cd \"\$T\"; cd \"\$OLDPWD\"; rm -rf *" \
        "${MADE}; cd \"\$T\"; cd ~-; rm -rf *" \
        "${MADE}; cd \"\$T\"; rm -rf \"\$OLDPWD\"/*" \
        "${MADE}; cd \"\$T\"; cp ${OUT}/w.py \"\$DEST/\"" \
        "${MADE}; cd \"\$T\"; echo x > \"\$ORIG/.tooling/lib/w.py\"" \
        "${MADE}; cd \"\$T\"; bash -c 'rm -rf \"\$OLDPWD\"/*'" \
        "${MADE}; cd \"\$T\"; . ${OUT}/back.sh; rm -rf *" \
        "${MADE}; cd \"\$T\"; echo \"\$ORIG/.tooling\" | xargs rm -rf" \
        "${MADE}; cd \"\$T\"; find \"\$ORIG\" -delete" \
        "${MADE}; cd \"\$T\"; cd ${ACME}/sub; rm -rf *"
}

@test "a cd into a root that is sure to move the shell is followed" {
    passed "${MADE}; cd \"\$T\"; rm -rf *" \
        "${MADE}; mkdir -p \"\$T/a/b\"; cd \"\$T/a\"; rm -rf *" \
        "${MADE}; mkdir \"\$T/a\"; cd \"\${T}/a\" && rm -rf *" \
        "${MADE}; trap 'rm -rf \"\$T\"' EXIT; mkdir \"\$T/a\"; cd \"\$T/a\"; cp ${OUT}/w.py f" \
        "${MADE}; cd \"\$T/none\" || exit 1; rm -rf *" \
        "${MADE}; cd \"\$T\" >/dev/null 2>&1; rm -rf *" \
        "$(program strict.sh 'set -euo pipefail' "${MADE}" 'cd "$T/none"' 'rm -rf *')"
    mkdir -p "${DIST}/sub"
    script there.sh 'D="$(cd "$(dirname "$0")" && pwd)"' 'cd "$D/sub"' 'rm -rf *'
    passed "bash ${DIST}/there.sh"
}
