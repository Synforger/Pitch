#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard.py — a write typed on a command line whose folder is not told is
# refused of a session that read an area where it may be a folder the session may not write: what the line sets
# the name at its head from spells one, or nothing sets that name. A value the line settles is judged where it
# lands.
#
# A throwaway HOME holds a client's folder, a folder of another area and a public repository. The session
# `s1` has read the client's folder and stands in it unless a test says otherwise.

load ../../_internal/helpers
load _internal/verdicts

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"

setup() {
    setup_words
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    OWN="${H}/clients/acme"
    OTHER="${H}/other"
    mkdir -p "${OWN}/sub" "${OTHER}" "${H}/pub" "${GUARD_CONFIG_DIR}" "${H}/state"
    printf 'a\n' > "${OWN}/memo.md"
    printf "open(__import__('sys').argv[1], 'w').write('x')\n" > "${OWN}/w.py"
    printf 'P=%s/f\n' "${OTHER}" > "${OWN}/moves.sh"
    printf 'UNRELATED=1\n' > "${OWN}/env.sh"
    printf 'say() { echo "$1"; }\n' > "${OWN}/lib.sh"
    printf 'for p in a b; do dst="$(cd "$(dirname "$0")" && pwd)/sub/$p"; echo x > "$dst"; done\n' > "${OWN}/sync.sh"
    printf 'cd "$(git rev-parse --show-toplevel)" && echo x > out.txt\n' > "${OWN}/inner.sh"
    printf "import sys\nopen('out-%%s' %% sys.argv[1], 'w').write('x')\n" > "${OWN}/part.py"
    export HOME="${H}"
    export TAB_NAME=t1
    export AREA_GUARD_STATE="${H}/state"
    export GUARD_CORPUS_MAX_AGE=0
    unset CLAUDE_CONFIG_DIR TMUX TMUX_PANE
    printf '%s\n' 'client ~/clients/acme' 'other ~/other' > "${GUARD_CONFIG_DIR}/areas.txt"
    printf '%s\n' '* outside' > "${GUARD_CONFIG_DIR}/destinations.txt"
    printf '{"areas": ["client"], "tabs": {}}\n' > "${H}/state/s1.json"
}

# run_line <command> [session] — the hook's answer to the command, run from $CWD, else the client's folder.
run_line() {
    local event
    event="$(jq -n --arg c "$1" --arg d "${CWD:-${OWN}}" --arg s "${2:-s1}" \
        '{session_id: $s, tool_name: "Bash", tool_input: {command: $c}, cwd: $d, hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
}

refused_each() {
    local command
    for command in "$@"; do
        run_line "${command}"
        denied || { echo "not refused: ${command}"; return 1; }
    done
}

pass_each() {
    local command
    for command in "$@"; do
        run_line "${command}"
        passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
}

passed() { [ "${status}" -eq 0 ] && [ -z "${output}" ]; }

@test "unplaced writes: a place no value of the line settles is refused of a session that read an area" {
    refused_each \
        "cp memo.md ${OTHER}/f" \
        'cp memo.md "$X/f"' \
        "cp memo.md \"\$(echo ${OTHER})/f\"" \
        "read -r D <<< ${OTHER}; cp memo.md \"\$D/f\"" \
        "cd \"\$(echo ${OTHER})\" && cp memo.md f" \
        "cp memo.md \"\${E:-${OTHER}/f}\"" \
        'rm -f "$X/f"' \
        'echo x > "$X/f"'
}

# The default of `${E:-…}` is where the write lands when nothing of the line sets E.
@test "unplaced writes: a removal through the default of a name nothing sets is refused where it names another area" {
    printf 'old\n' > "${OTHER}/f"
    refused_each \
        "rm -f \"\${E:-${OTHER}/f}\"" \
        "rm -f \${E:-${OTHER}/f}"
}

@test "unplaced writes: ... and so is a rewrite through it, by sed -i or a redirection" {
    printf 'old\n' > "${OTHER}/f"
    refused_each \
        "sed -i '' s/old/new/ \"\${E:-${OTHER}/f}\"" \
        "echo x > \"\${E:-${OTHER}/f}\""
}

@test "unplaced writes: ... while a name the line settles on its own side is removed and rewritten" {
    printf 'old\n' > "${OTHER}/f"
    pass_each \
        "E=sub/f; rm -f \"\${E:-${OTHER}/f}\"" \
        "E=sub/f; sed -i '' s/old/new/ \"\${E:-${OTHER}/f}\"" \
        "E=sub/f; echo x > \"\${E:-${OTHER}/f}\""
}

@test "unplaced writes: a file rewritten in place under a name nothing sets is refused, as one copied there is" {
    refused_each \
        "sed -i '' s/old/new/ \"\$X/f\"" \
        'perl -i -pe s/old/new/ "$X/f"' \
        'xattr -c "$X/f"'
}

@test "unplaced writes: ... while one whose name the line settles, or spells in its own folder, goes" {
    pass_each \
        "X=sub; sed -i '' s/old/new/ \"\$X/f\"" \
        "sed -i '' s/old/new/ memo.md" \
        "for f in sub/a sub/b; do sed -i '' s/old/new/ \"\$f\"; done"
}

@test "unplaced writes: ... and a script that begins like a variable is no name" {
    pass_each \
        "sed -i '' '\$d' memo.md" \
        'sed -i "\$d" memo.md' \
        "perl -i -pe '\$_ = 1' memo.md"
}

@test "unplaced writes: a new folder made in another area is another area" {
    refused_each \
        "T=\$(mktemp -d -p ${OTHER}); cp memo.md \"\$T/f\"" \
        "TMPDIR=${OTHER}; T=\$(mktemp -d); cp memo.md \"\$T/f\""
}

@test "unplaced writes: a name a function sets for itself is not written out with the outer value" {
    CWD="${OTHER}" refused_each "D=${OWN}; f() { local D=sub; touch \"\$D/x\"; }; f"
}

@test "unplaced writes: a value the line no longer holds is not written out" {
    refused_each \
        "D=${OWN}/sub; read -r D <<< ${OTHER}; cp memo.md \"\$D/f\"" \
        'P=memo2.md; . ./moves.sh; python3 w.py "$P"' \
        "for D in ${OTHER}; do cp memo.md \"\$D/f\"; done"
}

@test "unplaced writes: a word handed to a script is judged as the path it stands for" {
    refused_each \
        "P=${OTHER}/f; python3 w.py \"\$P\"" \
        "python3 w.py \"\$(echo ${OTHER})/f\""
    pass_each \
        'P=sub/f; python3 w.py "$P"' \
        "for n in 1 2; do python3 w.py \"sub/\$n\"; ls ${H}/pub; done" \
        "N=\$(date +%s); python3 part.py \"\$N\"; ls ${H}/pub"
}

# `cd "$X"` with an empty X does not move the shell (bash 5.3 fails it: "cd: null directory"), so the write
# after it stays in the folder of the call and passes.
@test "unplaced writes: a place the line settles is judged where it lands" {
    pass_each \
        'D=sub; cp memo.md "$D/f"' \
        'for D in sub .; do cp memo.md "$D/f"; done' \
        'D=$PWD/sub; cp memo.md "$D/f"' \
        "D=${OWN}/sub/\$\$; cp memo.md \"\$D/f\"" \
        'cp memo.md "sub/$X.txt"' \
        "T=\$(mktemp -d -p ${OWN}); cp memo.md \"\$T/f\"" \
        'T=$(mktemp -d); cp memo.md "$T/f"' \
        'P=sub/f; . ./env.sh; python3 w.py "$P"' \
        'bash sync.sh' \
        'bash inner.sh' \
        "cp memo.md \"sub/\$TAB_NAME\"; D=sub/\$TAB_NAME; cp memo.md \"\$D\"; ls ${H}/pub" \
        "d=\$(mktemp -d) && cd \"\$d\" && echo x > f; ls ${H}/pub" \
        'echo "$X/f"' \
        'cd "$X" && cp memo.md f' \
        'for f in $(ls); do cp memo.md "$f"; done' \
        'for f in *.md; do echo x >> "$f"; done 2>/dev/null' \
        'D=$(git rev-parse --show-toplevel); cp memo.md "$D/f"' \
        'T=$(mktemp); python3 w.py "$T"' \
        "E=sub; cp memo.md \"\${E:-${OTHER}}/f\""
    # a sourced file that sets no variable takes none of the line's values away
    CWD="${OTHER}" pass_each "D=${OWN}/sub; . ${OWN}/lib.sh; echo x > \"\$D/f\""
}

# `cd` that does not move the shell (an empty name, a folder that is not there) leaves the write where the call stands.
@test "unplaced writes: a write after a cd to a folder not told is judged where the call stands too" {
    local command
    local -a lines=('cd "$X"; cp w.py f' 'cd "$X"; echo x > f' 'cd "$X"; rm -f f' 'cd nowhere; echo x > f' \
        'cd "$(cat place)"; echo x > f' "bash -c 'cd \"\$X\"; echo x > f'")
    for command in "${lines[@]}"; do
        CWD="${OTHER}" refused_each "${command}"
        pass_each "${command}"
    done
    CWD="${OTHER}" pass_each 'cd "$X"; echo x'
}

@test "unplaced writes: a session that read no area writes where it likes" {
    local command
    for command in 'cp memo.md "$X/f"' 'cd "$X" && cp memo.md f'; do
        CWD="${H}" run_line "${command}" fresh
        passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
}

# A `sed` or `awk` script may write by itself (`w`, `print >`): the file it names is written by the call.
@test "unplaced writes: a sed or awk script that writes is judged by the paths it may write" {
    refused_each \
        "sed 'w ${OTHER}/f' memo.md" \
        "sed -n 's/a/b/w ${OTHER}/f' memo.md" \
        "awk '{print > \"${OTHER}/f\"}' memo.md" \
        "awk '{print (\$1 > \"a\"), \$2 > \"${OTHER}/f\"}' memo.md" \
        "python3 -c 'import subprocess; subprocess.run([\"bash\", \"-c\", \"sed \\\"\$1\\\" memo.md\", \"_\", \"w ${OTHER}/f\"])'" \
        "python3 -c 'import subprocess; subprocess.run([\"bash\", \"-c\", \"awk \\\"\$1\\\" memo.md\", \"_\", \"{print > \\\"${OTHER}/f\\\"}\"])'"
    pass_each \
        "sed 'w sub/f' memo.md" \
        'sed -n p memo.md' \
        "awk '\$1 > 5' memo.md" \
        "awk '{print > \"sub/f\"}' memo.md" \
        'N=1; sed -n "${N}p" memo.md' \
        "python3 -c 'import subprocess; subprocess.run([\"bash\", \"-c\", \"sed \\\"\$1\\\" memo.md\", \"_\", \"p\"])'"
    # from a folder the session may not write, a comparison or the text of a pattern is no file written
    CWD="${OTHER}" pass_each \
        "awk '\$1 > \"2026-12-01\" {print \$2}' ${OWN}/memo.md" \
        "awk '{ if (\$3 > \"m\") n++ } END {print n}' ${OWN}/memo.md" \
        "awk '{print (\$1 > \"a\"), \$2}' ${OWN}/memo.md" \
        "sed -E '/\\w \\w+/{s/a/b/;d}' ${OWN}/memo.md" \
        "sed '/how to w it/{p;q}' ${OWN}/memo.md"
}

# `mktemp` makes a file or a folder where its template, `-p` or TMPDIR says: a write there.
@test "unplaced writes: what mktemp makes in another area is another area" {
    # the passing lines first: a line that names another area leaves its mark on the session
    printf '{"areas": ["client"], "tabs": {}}\n' > "${H}/state/s2.json"
    run_line "mktemp -u ${OTHER}/x.XXXX" s2       # only a name is printed
    passed || { echo "refused: mktemp -u: ${output}"; return 1; }
    pass_each \
        "d=\$(mktemp -d ${OWN}/sub/x.XXXX); echo x > \"\$d/f\"" \
        'd=$(mktemp -d); echo x > "$d/f"' \
        'f=$(mktemp); echo x > "$f"'
    refused_each \
        "mktemp -d ${OTHER}/x.XXXX" \
        "d=\"\$(mktemp -d ${OTHER}/x.XXXX)\"; echo x > \"\$d/f\"" \
        "f=\$(mktemp ${OTHER}/x.XXXX)" \
        "d=\$(TMPDIR=${OTHER} mktemp -d)"
}

# A change of mode, owner or flags, and an editor that keeps what it rewrites, are writes of the file.
@test "unplaced writes: a change of mode or a rewrite in place is refused where a write of that file is" {
    printf 'a\n' > "${OTHER}/f"
    refused_each \
        "chmod 644 ${OTHER}/f" \
        "chown me ${OTHER}/f" \
        "chgrp g ${OTHER}/f" \
        "chflags hidden ${OTHER}/f" \
        "chmod -R 700 ${OTHER}" \
        "bash -c 'chmod 644 ${OTHER}/f'" \
        'chmod 644 "$X/f"' \
        "ruby -i -pe 1 ${OTHER}/f" \
        'ruby -i -pe 1 "$X/f"' \
        "ruby -pi.bak -e 1 ${OTHER}/f" \
        "perl -pi -e 1 ${OTHER}/f" \
        'perl -0pi -e 1 "$X/f"' \
        "sed -Ei '' s/a/b/ ${OTHER}/f" \
        "sed -ni p ${OTHER}/f" \
        "ex -sc wq ${OTHER}/f" \
        'ex -sc wq "$X/f"'
}

@test "unplaced writes: a change of mode of the session's own files, and an editor that only reads, pass" {
    printf 'a\n' > "${OTHER}/f"
    pass_each \
        'chmod 644 memo.md' \
        'chmod -R 700 sub' \
        'chmod +x w.py && ./w.py sub/f' \
        'd=$(mktemp -d); chmod 700 "$d"' \
        'chmod 644 /tmp/f' \
        "ex -sc '/^a/d' -c x memo.md"
    # what only reads another area's file leaves its mark on the session, so these come after the writes
    pass_each \
        "ruby -ne 'puts \$_' ${OTHER}/f" \
        "ruby -rdigest -e 1 ${OTHER}/f" \
        "perl -MList::Util -e 1 ${OTHER}/f" \
        "sed -nE s/a/b/p ${OTHER}/f" \
        "ex -sc '%p|q!' ${OTHER}/f" \
        "ex -s +%p +q ${OTHER}/f"
}
