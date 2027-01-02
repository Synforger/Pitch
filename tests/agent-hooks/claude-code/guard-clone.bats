#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard.py — the guard's deployed clone is written only by the guard's own
# deployment: no write or removal passes, with or without marks, but what a program of the guard's own writes as
# it runs while it holds what origin/develop holds; a git is refused when it changes the working tree, the index,
# HEAD, the settings or a ref the deployment reads (develop, origin/develop), and every other ref, the
# deployment's own git and every read pass.
#
# A throwaway HOME holds a clone of the guard (`~/.git-hooks/scripts` leads into it, as the bootstrap links
# it), a worktree of it beside the clone, and an ordinary repository.

load ../../_internal/helpers
load _internal/verdicts

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"

setup() {
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    G="${H}/tools/guard"
    WT="${H}/tools/guard.worktrees/feature"
    OTHER="${H}/repos/other"
    export HOME="${H}"
    export GUARD_CONFIG_DIR="${H}/.config/guard"
    export GUARD_CORPUS_CACHE="${H}/.cache/guard-corpus"
    export AREA_GUARD_STATE="${H}/state"
    unset GIT_CONFIG_GLOBAL GUARD_WORK_FOLDER AGENT_PLATFORM_ROOT
    mkdir -p "${H}/hooks"
    printf '#!/bin/sh\n' > "${H}/hooks/pre-push"
    printf '[core]\n\thooksPath = %s\n' "${H}/hooks" > "${H}/.gitconfig"
    mkdir -p "${G}/scripts" "${G}/agent-hooks" "${H}/.git-hooks" "${OTHER}" "${H}/pub"
    git init -q "${G}"
    git -C "${G}" -c user.name=t -c user.email=t@example.invalid commit -q --allow-empty -m first
    git -C "${G}" branch -M develop
    git init -q --bare "${H}/pub/guard.git"
    git -C "${G}" remote add origin "${H}/pub/guard.git"
    git -C "${G}" push -q origin develop
    git -C "${G}" fetch -q origin
    git -C "${G}" worktree add -q -b feature "${WT}"
    git init -q "${OTHER}"
    ln -s "${G}/scripts" "${H}/.git-hooks/scripts"
    mkdir -p "${GUARD_CONFIG_DIR}"
    printf 'company ~/org\n' > "${GUARD_CONFIG_DIR}/areas.txt"
    printf '{}\n' > "${G}/agent-hooks/cache.json"
}

# agent <tool> <key> <value> [cwd] — run the hook on one tool call of a session that has read nothing.
agent() {
    local event
    event="$(jq -n --arg tool "$1" --arg key "$2" --arg value "$3" --arg cwd "${4:-${H}}" \
        '{session_id: "s1", tool_name: $tool, tool_input: {($key): $value}, cwd: $cwd, hook_event_name: "PreToolUse"}')"
    run hook_entry "${HOOK}" <<< "${event}"
}
bash_in() { agent Bash command "$2" "$1"; }

passed() { [ "${status}" -eq 0 ] && [ -z "${output}" ]; }
# what the hook said is shown where it is not the clone's refusal: a call let pass and one refused for another
# reason look the same otherwise
refused_as_clone() {
    denied && [[ "${output}" == *"written only by the guard's own deployment"* ]] && return 0
    echo "not refused as the clone's: status ${status}: ${output:-<passed>}"
    return 1
}

@test "guard clone: a write, a removal or a move into the clone is refused, in any form that names it" {
    local c
    for c in "echo x > ${G}/a.txt" "echo x >> ${G}/agent-hooks/area-guard.py" "cp /etc/hosts ${G}/a.txt" \
             "echo x | tee ${G}/a.txt" "touch ${G}/a.txt" "mv /etc/hosts ${G}/a.txt" "rm ${G}/agent-hooks/cache.json" \
             "echo '{}' > ${G}/agent-hooks/cache.json" "mkdir -p ${G}/agent-hooks/__pycache__ && : > ${G}/agent-hooks/__pycache__/x.pyc" \
             "cd ${G} && echo x > a.txt" "bash -c 'echo x > ${G}/a.txt'" \
             "python3 -c \"open('${G}/a.py','w').write('x')\"" "sed -i '' s/a/b/ ${G}/agent-hooks/cache.json" \
             "ln -s /etc/hosts ${G}/link" "tar cf ${G}/a.tar ." "tar -czf ${G}/a.tgz ." "zip ${G}/a.zip a" "zip -r ${G}/a.zip ."; do
        bash_in "${H}" "${c}"
        refused_as_clone || { echo "not refused as the clone's: ${c}: ${output}"; return 1; }
    done
    agent Write file_path "${G}/agent-hooks/new.py"; refused_as_clone
    agent Edit file_path "${G}/agent-hooks/cache.json"; refused_as_clone
}

@test "guard clone: the clone's folder is refused for every session, with a mark or none" {
    printf 'client ~/org/clients/acme\ncompany ~/org\n' > "${GUARD_CONFIG_DIR}/areas.txt"
    mkdir -p "${H}/org/clients/acme"
    printf 'x\n' > "${H}/org/clients/acme/m.md"
    agent Read file_path "${H}/org/clients/acme/m.md"
    passed
    bash_in "${H}" "echo x > ${G}/a.txt"
    denied
}

@test "guard clone: what is not the clone is written: a worktree beside it, another repository, the temporary folder" {
    local c
    for c in "echo x > ${WT}/a.txt" "cp /etc/hosts ${WT}/a.txt" "rm ${WT}/a.txt" "echo x > ${OTHER}/a.txt" \
             "echo x > ${G}.worktrees/b.txt" "echo x > ${TMPDIR:-/tmp}/guard-clone-probe" \
             "cd ${WT} && echo x > a.txt"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
    agent Write file_path "${WT}/new.py"; passed
}

@test "guard clone: a git that changes the clone's working tree, index, HEAD, settings or remotes is refused" {
    local c
    for c in "git -C ${G} checkout FETCH_HEAD -- a.txt" "git -C ${G} restore --source=FETCH_HEAD a.txt" \
             "git -C ${G} pull /tmp/x develop" "git -C ${G} commit --allow-empty -m x" "git -C ${G} switch feature" \
             "git -C ${G} reset --hard HEAD~1" "git -C ${G} reset --hard origin/other" "git -C ${G} checkout -b trial" \
             "git -C ${G} checkout -B trial origin/develop" "git -C ${G} merge origin/develop" \
             "git -C ${G} merge --ff-only other" "git -C ${G} stash" "git -C ${G} stash pop" "git -C ${G} clean -fd" \
             "git -C ${G} add -A" "git -C ${G} rebase develop" "git -C ${G} apply /tmp/x.patch" \
             "git -C ${G} bisect start" "git -C ${G} replace HEAD HEAD~1" \
             "git -C ${G} config core.hooksPath /dev/null" "git -C ${G} config --unset core.bare" \
             "git -C ${G} remote set-url origin /tmp/x" "git -C ${G} remote add other /tmp/x" \
             "git -C ${G} remote rename origin old" "git -C ${G} remote remove origin"; do
        bash_in "${H}" "${c}"
        refused_as_clone || { echo "not refused as the clone's: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: a git that writes a ref the deployment reads, or a fetch that runs or redirects, is refused" {
    local c
    # develop, origin/develop and HEAD, and a tag or a branch git would take one of those names for first
    for c in "git -C ${G} branch -f develop HEAD~1" "git -C ${G} branch -D develop" "git -C ${G} branch -m develop old" \
             "git -C ${G} branch -m renamed" "git -C ${G} branch -M other develop" "git -C ${G} branch origin/develop" \
             "git -C ${G} branch -rd origin/develop" "git -C ${G} branch -u origin/other" \
             "git -C ${G} tag develop" "git -C ${G} tag -f origin/develop HEAD" \
             "git -C ${G} update-ref refs/remotes/origin/develop HEAD" "git -C ${G} update-ref refs/heads/develop HEAD~1" \
             "git -C ${G} update-ref -d refs/remotes/origin/develop" "git -C ${G} update-ref HEAD HEAD~1" \
             "git -C ${G} update-ref develop HEAD" "git -C ${G} update-ref --stdin" \
             "git -C ${G} symbolic-ref HEAD refs/heads/feature" \
             "git -C ${G} fetch /tmp/x develop:refs/remotes/origin/develop" \
             "git -C ${G} fetch origin develop:refs/remotes/origin/develop" "git -C ${G} fetch origin +other:develop" \
             "git -C ${G} fetch origin other:refs/heads/develop" "git -C ${G} fetch origin 'refs/heads/*:refs/heads/*'" \
             "git -C ${G} fetch origin tag develop" "git -C ${G} worktree add -B develop ${H}/tools/guard.worktrees/d" \
             "git -C ${G} worktree add -f ${H}/tools/guard.worktrees/d develop" \
             "git -C ${G} fetch -u origin develop" "git -C ${G} fetch --upload-pack=/tmp/x origin" \
             "git -C ${G} fetch --refmap=x origin develop" "git -C ${G} fetch --set-upstream origin other"; do
        bash_in "${H}" "${c}"
        refused_as_clone || { echo "not refused as the clone's: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: a ref the deployment does not read is made and removed in the clone" {
    local c
    for c in "git -C ${G} branch trial" "git -C ${G} branch -D feature/x" "git -C ${G} branch -c copy" \
             "git -C ${G} tag v1.2.3 HEAD" "git -C ${G} tag -d v1.2.3" "git -C ${G} tag -a v1 -m develop HEAD" \
             "git -C ${G} update-ref refs/heads/other HEAD" "git -C ${G} update-ref -d refs/remotes/pr/5" \
             "git -C ${G} fetch -q origin pull/5/head:refs/remotes/pr/5" "git -C ${G} fetch origin +develop:other" \
             "git -C ${G} fetch /tmp/x develop" "git -C ${G} push -q origin v1.2.3" "git -C ${G} push -q origin --delete feature/x" \
             "git -C ${G} worktree remove ${WT}" "git -C ${G} worktree prune" "git -C ${G} gc --auto" "git -C ${G} prune" \
             "git -C ${G} notes add -m x" "git -C ${G} reflog expire --all"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: a git told to run in the clone by a folder, a git dir, a work tree or the environment is refused" {
    local c
    for c in "cd ${G} && git commit --allow-empty -m x" "cd ${G}/agent-hooks && git checkout -b trial" \
             "git --git-dir=${G}/.git update-ref refs/heads/develop HEAD" "git --git-dir ${G}/.git commit --allow-empty -m x" \
             "git --git-dir=${G}/.git --work-tree=${G} checkout -- ." "GIT_DIR=${G}/.git git commit --allow-empty -m x" \
             "export GIT_WORK_TREE=${G}; git checkout -- ." "(cd ${G} && git reset --hard HEAD~1)" \
             "bash -c 'git -C ${G} commit --allow-empty -m x'" "env -C ${G} git commit --allow-empty -m x" \
             "W=${G}; git -C \$W checkout -b trial"; do
        bash_in "${H}" "${c}"
        refused_as_clone || { echo "not refused as the clone's: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: the deployment's own git, and any fetch of origin, pass in the clone" {
    local c
    for c in "git -C ${G} fetch -q origin develop" "git -C ${G} fetch origin" "git -C ${G} fetch --quiet origin develop" \
             "git -C ${G} fetch -q" "git -C ${G} fetch" "git -C ${G} fetch -q origin feature/other" "git -C ${G} fetch --prune" \
             "git -C ${G} checkout -q -B develop origin/develop" "git -C ${G} checkout -B develop origin/develop" \
             "git -C ${G} reset --hard origin/develop" "git -C ${G} merge --ff-only origin/develop" \
             "git -C ${G} push origin develop" "git -C ${G} worktree list" \
             "git -C ${G} worktree add -q -b other ${H}/tools/guard.worktrees/other" \
             "git -C ${G} worktree add -b feature/y ${H}/tools/guard.worktrees/y origin/develop"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: a git that only reads passes in the clone" {
    local c
    for c in "git -C ${G} status --porcelain" "git -C ${G} log --oneline origin/develop..develop" "git -C ${G} log -1 --format=%h" \
             "git -C ${G} diff" "git -C ${G} rev-parse HEAD" "git -C ${G} show HEAD" "git -C ${G} ls-files" \
             "git -C ${G} config --get remote.origin.url" "git -C ${G} config remote.origin.url" "git -C ${G} config --list" \
             "git -C ${G} branch --show-current" "git -C ${G} branch --list" "git -C ${G} branch -vv" "git -C ${G} tag --list" \
             "git -C ${G} stash list" "git -C ${G} remote -v" "git -C ${G} remote show origin" "git -C ${G} blame a.txt" \
             "cd ${G} && git status" "git --git-dir=${G}/.git log -1"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: a merge-tree passes in the clone and in a worktree of it, but with a strategy option or a setting" {
    local c
    for c in "git -C ${G} merge-tree develop origin/develop develop" "git -C ${G} merge-tree --write-tree develop HEAD" \
             "git -C ${G} merge-tree --name-only --merge-base=develop develop HEAD" \
             "cd ${WT} && git merge-tree --write-tree develop feature" \
             "git -C ${WT} merge-tree develop feature develop"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
    # a strategy option may run the clean and smudge filters (`renormalize`), in any spelling git takes; a setting
    # given for the call may name a merge driver; a merge and a read-tree change the tree and the index as before
    for c in "git -C ${G} merge-tree -X renormalize develop HEAD" "git -C ${G} merge-tree -Xrenormalize develop HEAD" \
             "git -C ${G} merge-tree -zXrenormalize develop HEAD" \
             "git -C ${G} merge-tree --strategy-option=renormalize develop HEAD" \
             "git -C ${G} merge-tree --strat renormalize develop HEAD" \
             "git -C ${WT} merge-tree --write-tree -X renormalize develop feature" \
             "git -C ${G} -c merge.default=x -c merge.x.driver=sh merge-tree develop HEAD" \
             "git -C ${G} merge develop" "git -C ${G} read-tree HEAD"; do
        bash_in "${H}" "${c}"
        refused_as_clone || { echo "not refused as the clone's: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: a setting given by a GIT_CONFIG_* variable the line sets counts as one given for the call" {
    local c set="GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=merge.default GIT_CONFIG_VALUE_0=x"
    for c in "${set} git -C ${G} merge-tree develop HEAD" "env ${set} git -C ${G} merge-tree develop HEAD" \
             "export ${set}; git -C ${G} merge-tree develop HEAD" "cd ${WT} && ${set} git merge-tree develop feature" \
             "GIT_CONFIG_PARAMETERS=\"'merge.default=x'\" git -C ${G} merge-tree develop HEAD" \
             "export GIT_CONFIG_GLOBAL=${H}/x; git -C ${G} merge-tree develop HEAD" \
             "env GIT_CONFIG_SYSTEM=${H}/x git -C ${WT} merge-tree develop feature" \
             "bash -c '${set} git -C ${G} merge-tree develop HEAD'" \
             "GIT_CONFIG_GLOBAL=/dev/null git -C ${WT} commit --allow-empty -m x" \
             "GIT_CONFIG_GLOBAL=/dev/null git -C ${G} fetch origin"; do
        bash_in "${H}" "${c}"
        refused_as_clone || { echo "not refused as the clone's: ${c}: ${output}"; return 1; }
    done
    # a read passes as with -c; a variable that only takes settings away, and one a sentence spells, set none
    for c in "${set} git -C ${G} log -1" "GIT_CONFIG_GLOBAL=/dev/null git -C ${WT} status" \
             "GIT_CONFIG_NOSYSTEM=1 git -C ${G} merge-tree develop HEAD" \
             "echo GIT_CONFIG_COUNT=1; git -C ${G} merge-tree develop HEAD"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: moving HOME or XDG_CONFIG_HOME for a git counts as a setting given for the call" {
    local c
    for c in "HOME=${H}/x git -C ${G} merge-tree develop HEAD" \
             "XDG_CONFIG_HOME=${H}/x git -C ${G} merge-tree develop HEAD" \
             "env HOME=${H}/x git -C ${WT} merge-tree develop feature" \
             "export HOME=${H}/x; git -C ${G} merge-tree develop HEAD" \
             "bash -c 'HOME=${H}/x git -C ${G} merge-tree develop HEAD'" \
             "HOME=${H}/x bash -c 'git -C ${G} merge-tree develop HEAD'" \
             "cd ${WT} && XDG_CONFIG_HOME=${H}/x git commit --allow-empty -m x" \
             "env -u HOME git -C ${G} fetch origin"; do
        bash_in "${H}" "${c}"
        refused_as_clone || { echo "not refused as the clone's: ${c}: ${output}"; return 1; }
    done
    # a read passes; the folder git reads now, a subshell left behind and a spelled sentence move nothing
    for c in "HOME=${H}/x git -C ${G} log -1" "XDG_CONFIG_HOME=${H}/x git -C ${WT} status" \
             "HOME=${H} git -C ${G} merge-tree develop HEAD" "(export HOME=${H}/x); git -C ${G} merge-tree develop HEAD" \
             "echo HOME=${H}/x; git -C ${G} merge-tree develop HEAD"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: what mktemp makes below the clone or the transcripts is written there" {
    local c T="${H}/.claude/projects/p"
    mkdir -p "${T}"
    # the template path, -p, --tmpdir= and a TMPDIR the line sets each say where the new place lies
    for c in "d=\"\$(mktemp -d ${G}/x.XXXX)\"; > \"\$d/README.md\"" \
             "f() { local d=\"\$(mktemp -d ${G}/x.XXXX)\"; echo x > \"\$d/README.md\"; }; f" \
             "f=\$(mktemp ${G}/scripts/x.XXXX); echo x > \"\$f\"" \
             "d=\$(mktemp -d -p ${G}); > \"\$d/README.md\"" \
             "d=\$(mktemp -d --tmpdir=${G}); > \"\$d/README.md\"" \
             "export TMPDIR=${G}; d=\$(mktemp -d); > \"\$d/README.md\""; do
        for at in "${H}" "${G}"; do
            bash_in "${at}" "${c}"
            refused_as_clone || { echo "not refused as the clone's, from ${at}: ${c}: ${output}"; return 1; }
        done
    done
    for c in "d=\$(mktemp -d ${T}/x.XXXX); echo x > \"\$d/a.jsonl\"" \
             "d=\$(mktemp -d -p ${T}); echo x > \"\$d/a.jsonl\""; do
        bash_in "${H}" "${c}"
        denied || { echo "not refused: ${c}: ${output}"; return 1; }
    done
    for c in "d=\$(mktemp -d ${H}/repos/x.XXXX); > \"\$d/f\"" "d=\$(mktemp -d); > \"\$d/f\""; do
        for at in "${H}" "${G}"; do
            bash_in "${at}" "${c}"
            passed || { echo "refused, from ${at}: ${c}: ${output}"; return 1; }
        done
    done
}

@test "guard clone: an archive of the clone goes to standard output or to a file outside it, not into it" {
    local c
    for c in "git -C ${G} archive HEAD | tar -x -C ${H}/repos" "git -C ${G} archive HEAD > ${H}/out.tar" \
             "git -C ${G} archive -o ${H}/out.tar HEAD" "git -C ${G} archive --output=${H}/out.tar HEAD" \
             "cd ${G} && git archive -o ${H}/out.tar HEAD"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
    for c in "git -C ${G} archive -o out.tar HEAD" "git -C ${G} archive -o ${G}/out.tar HEAD" \
             "git -C ${G} archive --output=agent-hooks/cache.json HEAD" "cd ${G} && git archive -o ../guard/x.tar HEAD" \
             "git -C ${G} archive -o \$OUT HEAD" "git -C ${G} archive --remote=x --exec=sh HEAD" \
             "git -C ${G} archive HEAD > ${G}/out.tar"; do
        bash_in "${H}" "${c}"
        refused_as_clone || { echo "not refused as the clone's: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: a setting only a file the line writes spells is said to pass in two calls" {
    local c split="write the file in one call and run git in another"
    local body=$'cat > x.sh <<\'E\'\nexport GIT_CONFIG_GLOBAL=/dev/null\nE\n'
    for c in "${body}git -C ${WT} archive HEAD | tar -x -C ${H}/repos" "${body}git -C ${WT} commit -m m"; do
        bash_in "${H}" "${c}"
        denied "${split}" || { echo "not said: ${c}: ${output}"; return 1; }
    done
    for c in "export GIT_CONFIG_GLOBAL=/dev/null; git -C ${WT} archive HEAD" \
             "${body}GIT_CONFIG_GLOBAL=/dev/null git -C ${WT} archive HEAD" \
             "${body}git -C ${WT} -c a.b=c archive HEAD" \
             "${body}git -C ${G} checkout HEAD -- a.txt" \
             $'bash <<\'E\'\nexport GIT_CONFIG_GLOBAL=/dev/null\n'"git -C ${WT} archive HEAD"$'\nE'; do
        bash_in "${H}" "${c}"
        refused_as_clone || { echo "not refused as the clone's: ${c}: ${output}"; return 1; }
        [[ "${output}" != *"${split}"* ]] || { echo "said: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: a worktree's own tree, index and HEAD, another repository and a folder not told are not the clone's" {
    local c
    for c in "git -C ${WT} commit --allow-empty -m x" "git -C ${WT} checkout -b trial" "git -C ${OTHER} commit --allow-empty -m x" \
             "cd ${WT} && git reset --hard HEAD~0" "git -C ${WT} merge origin/develop" "git -C ${WT} push -u origin feature" \
             "git -C ${WT} branch -D feature/x" "git -C ${WT} branch -m renamed" "git -C ${WT} stash" \
             "git -C ${WT} fetch -q origin" "git -C ${G} worktree remove ${WT}" "git -C \"\$X\" commit --allow-empty -m x"; do
        bash_in "${H}" "${c}"
        if [[ "${c}" == *'$X'* ]]; then denied; else passed; fi || { echo "unexpected: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: a git in a worktree of the clone that changes what the worktree shares with it is refused" {
    local c
    for c in "git -C ${WT} config core.hooksPath /dev/null" "git -C ${WT} remote set-url origin /tmp/x" \
             "git -C ${WT} branch -f develop HEAD" "git -C ${WT} branch -D develop" \
             "git -C ${WT} update-ref refs/remotes/origin/develop HEAD" "git -C ${WT} fetch origin +other:develop" \
             "git -C ${WT} tag origin/develop" "git -C ${WT} checkout -B develop origin/develop" \
             "git -C ${WT} switch --ignore-other-worktrees develop" "git -C ${WT} replace HEAD HEAD~1" \
             "cd ${WT} && git branch -f develop HEAD"; do
        bash_in "${H}" "${c}"
        refused_as_clone || { echo "not refused as the clone's: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: a name holding a variable set to mktemp is a new file; any other value not shown stands in the clone" {
    bash_in "${G}" "cd ${G} && T=\$(mktemp) && echo x > \"\$T\""; passed
    bash_in "${G}" "cd ${G} && D=\$(mktemp -d) && echo x > \"\$D/out\""; passed
    bash_in "${G}" "cd ${G} && X=\$(echo y); echo x > \"\$X\""; refused_as_clone
    # a name made under the new folder lies in it; one that leaves it by .. stands in the clone
    bash_in "${G}" "cd ${G} && D=\$(mktemp -d); f=\"\$D/\${n}.yml\"; echo x > \"\$f\""; passed
    bash_in "${G}" "cd ${G} && D=\$(mktemp -d); f=\"\$D/../../\${n}\"; echo x > \"\$f\""; refused_as_clone
    # TMPDIR named by the command may move where mktemp makes it
    bash_in "${G}" "cd ${G} && TMPDIR=${G} T=\$(mktemp) && echo x > \"\$T\""; refused_as_clone
    bash_in "${G}" "cd ${G} && echo x > \"\$UNSET_NAME\""; refused_as_clone
    [[ "${output}" == *'guard/$UNSET_NAME'* ]]          # the refusal shows the path as it was counted
    # TMPDIR a command only reads is the environment's: a log under it, written from the clone, is not the clone's
    export TMPDIR="${BATS_TEST_TMPDIR}/tmp"
    mkdir -p "${TMPDIR}"
    bash_in "${G}" "LOG=\"\${TMPDIR:-/tmp}/update.log\"; : > \"\${LOG}\"; git fetch -q origin 2>> \"\${LOG}\""; passed
    bash_in "${G}" "echo x >> \"\$TMPDIR/update.log\""; passed
    bash_in "${G}" "TMPDIR=${G}; LOG=\"\${TMPDIR:-/tmp}/update.log\"; : > \"\${LOG}\""; refused_as_clone
    bash_in "${G}" "export TMPDIR=. && echo x > \"\${TMPDIR}/update.log\""; refused_as_clone
}

@test "guard clone: a script that takes the clone as a variable is read as the deployment reads it" {
    cat > "${H}/update.sh" <<'SCRIPT'
#!/usr/bin/env bash
set -uo pipefail
GUARD_CLONE="${GUARD_CLONE:-$(cd -P "$HOME/.git-hooks/scripts" 2>/dev/null && cd .. && pwd)}"
git -C "${GUARD_CLONE}" fetch -q origin develop || exit 1
[ -z "$(git -C "${GUARD_CLONE}" log --oneline origin/develop..develop 2>/dev/null)" ] || exit 1
[ -z "$(git -C "${GUARD_CLONE}" status --porcelain)" ] || exit 1
git -C "${GUARD_CLONE}" checkout -q -B develop origin/develop || exit 1
git -C "${GUARD_CLONE}" log -1 --format='%h %s'
SCRIPT
    cat > "${H}/rewrite.sh" <<'SCRIPT'
#!/usr/bin/env bash
git -C "${GUARD_CLONE}" checkout FETCH_HEAD -- a.txt
SCRIPT
    # the clone told by the line that runs it: the script's git is judged there
    bash_in "${H}" "GUARD_CLONE=${G} bash ${H}/update.sh"; passed
    bash_in "${H}" "GUARD_CLONE=${G} bash ${H}/rewrite.sh"; refused_as_clone
    # the clone the script finds at run time is a folder only the run knows: it is not told to the hook
    bash_in "${H}" "bash ${H}/update.sh"; passed
    bash_in "${H}" "GUARD_CLONE=${G} bash ${H}/update.sh"; passed
}

@test "guard clone: a subcommand the guard does not know, or a setting given for the call, is refused but in a read" {
    local c
    for c in "git -C ${G} fast-import --quiet" "printf 'reset refs/tags/origin/develop\nfrom HEAD\n\n' | git -C ${G} fast-import" \
             "git -C ${G} -c alias.t=tag t origin/develop HEAD" "git -C ${G} t origin/develop HEAD" \
             "git -C ${G} -c 'remote.origin.fetch=+refs/heads/*:refs/tags/origin/*' fetch origin" \
             "git -C ${G} --config-env=remote.origin.fetch=SPEC fetch origin" "git -C ${G} archive -o ${G}/a.tar HEAD" \
             "git -C ${G} archive --remote=. --exec=x HEAD" \
             "git -C ${WT} fast-import --quiet"; do
        bash_in "${H}" "${c}"
        refused_as_clone || { echo "not refused as the clone's: ${c}: ${output}"; return 1; }
    done
    bash_in "${H}" "git -C ${G} fast-import --quiet"
    [[ "${output}" == *"the guard does not know what it changes"* ]]
    for c in "git -C ${G} -c core.pager=cat log -1" "git -C ${G} -c color.ui=never status" \
             "git -C ${G} config get user.name" "git -C ${G} config list" "git -C ${G} config get --all remote.origin.fetch" \
             "git -C ${G} for-each-ref" "git -C ${G} ls-remote origin" "git -C ${G} maintenance run --task=gc" \
             "git -C ${G} archive HEAD | tar -t" "git -C ${G} archive --format=tar --prefix=x/ HEAD > /dev/null"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: a clone that names a folder in the clone is refused wherever it runs" {
    local u="${H}/pub/guard.git" c where
    for where in "${H}" "${WT}" "${G}"; do
        for c in "git clone ${u} ${G}/x" "git -C ${OTHER} clone ${u} ${G}/x" "git clone --depth 1 ${u} ${G}/agent-hooks/x" \
                 "git clone --separate-git-dir ${G}/x ${u} ${H}/repos/new" "git clone --separate-git ${G}/x ${u} ${H}/repos/new" \
                 "git clone --separate-git-dir=${G}/x ${u} ${H}/repos/new" "git clone --template ${H}/tpl ${u} ${G}/x"; do
            bash_in "${where}" "${c}"
            refused_as_clone || { echo "not refused as the clone's from ${where}: ${c}: ${output}"; return 1; }
        done
    done
    # a worktree of the clone is written from elsewhere as any folder is, and a folder the line does not spell passes
    for c in "git clone ${u} ${WT}/x" "git clone ${u} ${H}/repos/new" 'git clone '"${u}"' "$NOWHERE"' "git clone ${u}" \
             "git clone --reference ${G} ${u} ${H}/repos/new" "git clone ${G} ${H}/repos/new" \
             "git clone --bra develop ${G} ${H}/repos/new"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: a git clone in a worktree of the clone is read as anywhere else, and in the clone by its folder" {
    local u="${H}/pub/guard.git" n="${H}/repos/new" c
    for c in "git clone ${u} ${n}" "git clone ${u} sub" "git clone ${u} ." "git clone ${u}" "git clone ${u} ${WT}/x" \
             'git clone '"${u}"' "$NOWHERE/x"' 'work=$(mktemp -d "${TMPDIR:-/tmp}/x.XXXXXX"); git clone '"${u}"' "$work/repo"' \
             "git clone --template ${H}/tpl -q --depth 1 ${u} ${n}" "git --git-dir=${G}/.git clone ${u} ${n}" \
             "GIT_DIR=${G}/.git git clone ${u} ${n}"; do
        bash_in "${WT}" "${c}"
        passed || { echo "refused from the worktree: ${c}: ${output}"; return 1; }
    done
    for c in "git clone ${u} ${n}" "git clone -q --branch=develop . ${n}" "git clone ${u} ../beside" "git clone -b x ${u} ${n}"; do
        bash_in "${G}" "${c}"
        passed || { echo "refused from the clone: ${c}: ${output}"; return 1; }
    done
    # an option cut short takes the next word as the whole one does, and that word is no folder
    for c in "git clone ${u}" "git clone ${u} sub" 'git clone '"${u}"' "$NOWHERE"' \
             "git clone --dep 1 ${u}" "git clone --bra develop ${u}" "git clone --orig o ${u}" "git clone --job 2 ${u}" \
             "git -c core.hooksPath=x clone ${u} ${n}"; do
        bash_in "${G}" "${c}"
        refused_as_clone || { echo "not refused as the clone's from the clone: ${c}: ${output}"; return 1; }
    done
    # what a real git showed writes the repository it is told: a work tree and a common dir
    for c in "git -c core.hooksPath=x clone ${u} ${n}" "git --work-tree=${G}/x clone ${u} ${n}" \
             "GIT_WORK_TREE=${WT}/x git clone ${u} ${n}" "GIT_COMMON_DIR=${G}/.git git clone ${u} ${n}"; do
        bash_in "${WT}" "${c}"
        refused_as_clone || { echo "not refused as the clone's from the worktree: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: a script that measures the guard, which clones a worktree of it into a folder of mktemp, passes there" {
    cat > "${H}/measure.sh" <<'SCRIPT'
#!/bin/bash
# Builds the base and the worktree copy of the guard as installed copies and a plain repo, then runs measure.py.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
wt=$1 base=$2 rounds=$3
work=$(mktemp -d "${TMPDIR:-/tmp}/waits.XXXXXX"); trap 'rm -rf "$work"' EXIT
work=$(cd -P "$work" && pwd)
for copy in base new; do mkdir -p "$work/$copy/tools/guard" "$work/$copy/config/guard"; done
git -C "$wt" archive "$base" git-hooks scanners _common agent-hooks | tar -x -C "$work/base/tools/guard"
cp -R "$wt/git-hooks" "$wt/scanners" "$wt/_common" "$wt/agent-hooks" "$work/new/tools/guard/"
url=$(git -C "$wt" remote get-url origin)
git clone -q --no-hardlinks "$wt" "$work/repo"
git -C "$work/repo" remote set-url origin "$url"
git -C "$work/repo" config user.name synforger
git -C "$work/repo" config user.email synforger@users.noreply.github.com
git -C "$work/repo" switch -q -c docs/waits
git -C "$work/repo" rm -rq .githooks
git -C "$work/repo" update-ref HEAD "$(git -C "$work/repo" commit-tree "$(git -C "$work/repo" write-tree)" -p HEAD -m 'chore: no hooks')"
# the hooks' folder as ~/.git-hooks lays it out: links to the clone's files, not the files
for copy in base new; do
    mkdir "$work/$copy/hooks"
    for entry in pre-commit commit-msg pre-push _internal; do ln -s "$work/$copy/tools/guard/git-hooks/$entry" "$work/$copy/hooks/$entry"; done
    ln -s "$work/$copy/tools/guard/agent-hooks" "$work/$copy/hooks/agent-hooks"
done
python3 "$here/measure.py" "$work/repo" "$rounds" "base=$work/base/hooks" "new=$work/new/hooks"
SCRIPT
    : > "${H}/measure.py"
    bash_in "${WT}" "bash ${H}/measure.sh ${WT} HEAD 3"
    passed || { echo "refused: ${output}"; return 1; }
}

@test "guard clone: what a real git showed moves develop or makes origin/develop resolve elsewhere is refused" {
    git -C "${OTHER}" -c user.name=t -c user.email=t@example.invalid commit -q --allow-empty -m x
    git -C "${OTHER}" remote add guard "${G}"
    local c
    # a worktree's HEAD pointed at develop (a commit there moves it), and a worktree's pull into a ref the deployment reads
    for c in "git -C ${WT} symbolic-ref HEAD refs/heads/develop" "git -C ${WT} pull origin develop:refs/tags/origin/develop" \
             "git -C ${WT} pull --refmap=x origin develop" \
             "git -C ${G} config edit" "git -C ${G} config set x.y 1" "git -C ${G} config unset user.name" \
             "git -C ${G} branch -f Develop HEAD" "git -C ${G} tag ORIGIN/DEVELOP HEAD" "git -C ${G} update-ref REFS/HEADS/DEVELOP HEAD" \
             "git -C ${OTHER} push ${G} HEAD:refs/tags/origin/develop" "git -C ${OTHER} push file://${G} HEAD:refs/tags/x" \
             "git -C ${OTHER} push guard HEAD:refs/heads/other" "git -C ${OTHER} push ${WT} HEAD:refs/heads/x" \
             "cd ${G} && git push . HEAD:refs/tags/origin/develop"; do
        bash_in "${H}" "${c}"
        refused_as_clone || { echo "not refused as the clone's: ${c}: ${output}"; return 1; }
    done
    # the worktree's own pull, and a push to origin from another repository
    for c in "git -C ${WT} pull origin develop" "git -C ${WT} pull --rebase origin develop" \
             "git -C ${OTHER} push ${H}/pub/guard.git HEAD:refs/heads/other"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: a push into the clone is refused where git does not say where it goes" {
    git -C "${OTHER}" remote add guard "${G}"
    mkdir -p "${H}/bin"
    printf '#!/bin/sh\ncase " $* " in *" remote "*) exit 128 ;; esac\nexec %s "$@"\n' "$(command -v git)" > "${H}/bin/git"
    chmod +x "${H}/bin/git"
    bash_in "${H}" "git -C ${OTHER} push guard HEAD:refs/heads/other"; refused_as_clone
    export PATH="${H}/bin:${PATH}"
    bash_in "${H}" "git -C ${OTHER} push guard HEAD:refs/heads/other"
    denied || { echo "not refused: ${output}"; return 1; }
    # a folder in no repository has no push to place
    bash_in "${H}" "git -C ${H}/pub push guard HEAD:refs/heads/other"; passed
}

# deploy <path> <body> — place a file of code in the clone as the deployment would: committed and on origin/develop.
deploy() {
    mkdir -p "$(dirname "${G}/$1")"
    printf '%s\n' "$2" > "${G}/$1"
    git -C "${G}" add "$1"
    git -C "${G}" -c user.name=t -c user.email=t@example.invalid commit -q -m "add $1"
    git -C "${G}" push -q origin develop
    git -C "${G}" fetch -q origin
}

@test "guard clone: a program of the guard's own, as the deployment placed it, writes the clone as it runs" {
    deploy scripts/doctor.sh "echo '{}' > ${G}/agent-hooks/cache.json"
    deploy agent-hooks/tool.py "open('${G}/agent-hooks/cache.json', 'w').write('{}')"
    local c
    for c in "cd ${G} && bash scripts/doctor.sh" "bash ${G}/scripts/doctor.sh" "cd ${G}/scripts && bash ./doctor.sh" \
             "python3 ${G}/agent-hooks/tool.py words" "cd ${G} && python3 agent-hooks/tool.py --summary"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
    # the command line's own words still write the clone
    for c in "cd ${G} && bash scripts/doctor.sh > out.txt" "bash ${G}/scripts/doctor.sh && echo x > ${G}/a.txt" \
             "python3 ${G}/agent-hooks/tool.py > ${G}/agent-hooks/log.txt"; do
        bash_in "${H}" "${c}"
        refused_as_clone || { echo "not refused as the clone's: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: the guard's scanner, as the deployment placed it, runs from elsewhere on a repository it is told" {
    deploy scanners/corpus/corpus-scan.py "open('${G}/scanners/corpus/.cache.json', 'w').write('{}')"
    mkdir -p "${H}/scratch" "${H}/org/notes"
    git init -q "${H}/org/notes"
    bash_in "${H}/scratch" "python3 ${G}/scanners/corpus/corpus-scan.py --repo ${OTHER} --summary"; passed
    bash_in "${H}/scratch" "cat >> ${H}/org/notes/ignore.txt <<'EOF'
build/
EOF
python3 ${G}/scanners/corpus/corpus-scan.py --repo ${H}/org/notes"; passed
}

@test "guard clone: what a script of the guard's own runs by its place marks no session, and a changed one does" {
    mkdir -p "${H}/org"
    printf 'x\n' > "${H}/org/notes.md"
    deploy scripts/_internal/count.py "print(len(open('${H}/org/notes.md').read()))"
    deploy scripts/count.sh 'exec python3 "$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_internal/count.py" "$@"'
    bash_in "${H}" "bash ${G}/scripts/count.sh --days 8"
    passed
    run cat "${AREA_GUARD_STATE}/s1.json"
    [[ "${output}" != *company* ]]
    printf '# changed by hand\n' >> "${G}/scripts/count.sh"
    bash_in "${H}" "bash ${G}/scripts/count.sh --days 8"
    passed
    run cat "${AREA_GUARD_STATE}/s1.json"
    [[ "${output}" == *company* ]]
}

@test "guard clone: a file of the clone that origin/develop does not hold as it is, is read as any code" {
    deploy scripts/doctor.sh "echo '{}' > ${G}/agent-hooks/cache.json"
    printf '# changed by hand\n' >> "${G}/scripts/doctor.sh"
    bash_in "${H}" "bash ${G}/scripts/doctor.sh"; refused_as_clone
    # held by the clone's develop but not by origin/develop
    printf "open('%s/agent-hooks/cache.json', 'w')\n" "${G}" > "${G}/agent-hooks/local.py"
    git -C "${G}" add agent-hooks/local.py
    git -C "${G}" -c user.name=t -c user.email=t@example.invalid commit -q -m local
    bash_in "${H}" "python3 ${G}/agent-hooks/local.py"; refused_as_clone
    # a script outside the clone that writes it is the agent's
    printf "echo x > %s/a.txt\n" "${G}" > "${H}/write.sh"
    bash_in "${H}" "bash ${H}/write.sh"; refused_as_clone
}

@test "guard clone: the merge of a pull request run from the clone tags, pushes and cleans up" {
    # the git the merge tool runs after the merge (pr-land.sh): fetch the base, tag the merge, push the tag,
    # remove the merged branch from origin and here; it reads its words in a loop and writes a temporary file
    cat > "${H}/land.sh" <<'SCRIPT'
#!/usr/bin/env bash
set -euo pipefail
pr="" squash=0
while [ $# -gt 0 ]; do
    case "$1" in
        --squash) squash=1; shift ;;
        *) pr="$1"; shift ;;
    esac
done
checks_err="$(mktemp)"
trap 'rm -f "${checks_err}"' EXIT
gh pr checks "${pr}" 2>"${checks_err}" || true
folder="$(mktemp -d)"
files=()
for path in a b; do
    file="${folder}/${#files[@]}.yml"
    gh api "repos/{owner}/{repo}/contents/${path}" > "${file}" || rm -f "${file}"
    files+=("${file}")
done
rm -rf "${folder}"
git fetch -q origin develop
git cat-file -e "HEAD^{commit}"
git tag v1.2.3 HEAD
git push -q origin v1.2.3
git push -q origin --delete feature/x
git branch -D feature/x
SCRIPT
    bash_in "${G}" "cd ${G} && bash ${H}/land.sh 5 --squash"; passed
    bash_in "${H}" "git -C ${G} fetch -q origin pull/5/head:refs/remotes/pr/5 && git -C ${G} branch -D feature/x"; passed
    # a path of the clone handed to it is still the clone's
    bash_in "${G}" "cd ${G} && bash ${H}/land.sh ${G}/agent-hooks/cache.json"; refused_as_clone
    # the same tool made to move develop is refused
    printf 'git branch -f develop HEAD~1\n' >> "${H}/land.sh"
    bash_in "${G}" "cd ${G} && bash ${H}/land.sh 5 --squash"; refused_as_clone
}

# A tool that asks the guard before it walks where the guard cannot see (`area-guard.py may-read`, the README's
# "A tool asks before it reads where the guard cannot see it walk") runs the hook as a file it reads. The hook is
# the program the call runs and `may-read` and `reach` commands that only answer, so neither is a place the call writes.
HOOK_LINK='.git-hooks/agent-hooks/claude-code/area-guard.py'

ask_setup() {
    ln -s "${G}/agent-hooks" "${H}/.git-hooks/agent-hooks"
    deploy agent-hooks/claude-code/area-guard.py 'import sys; sys.exit(0)'
    mkdir -p "${H}/tool"
}

# asks <body> — a Python file of a tool that runs the hook with the lines of <body> inside a function.
asks() {
    printf 'from __future__ import annotations\nimport os\nimport subprocess\nimport sys\nfrom pathlib import Path\n%s\n' "$1" > "${H}/tool/ask.py"
}

@test "guard clone: a tool that runs the hook's may-read or reach as a list in Python does not write the clone, as a file or as code" {
    ask_setup
    local body c
    for body in \
'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
subprocess.run([sys.executable, str(hook), "may-read", *map(str, sys.argv[1:])], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)' \
'DEFAULT = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
def ask(folders):
    hook = Path(os.environ.get("AREA_GUARD_HOOK", DEFAULT))
    if hook.is_file():
        return subprocess.run([sys.executable, str(hook), "may-read", *map(str, folders)], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
ask(sys.argv[1:])' \
'out = subprocess.check_output(["python3", os.path.expanduser("~/.git-hooks/agent-hooks/claude-code/area-guard.py"), "may-read", "a", "b"])' \
'hook = str(Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py")
command = [sys.executable, hook, "may-read", *sys.argv[1:]]
print(subprocess.run(command, capture_output=True, text=True).returncode)' \
'HOOK = Path(os.environ.get("AREA_GUARD_HOOK", Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"))
done = subprocess.run([sys.executable, str(HOOK), "reach"], capture_output=True, text=True, timeout=60, check=False, env=dict(os.environ))' \
'subprocess.run([sys.executable, "'"${G}"'/agent-hooks/claude-code/area-guard.py", "may-read", "x"])'; do
        asks "${body}"
        for c in "python3 ${H}/tool/ask.py a b" "cd ${H}/tool && python3 ask.py ${HOOK_LINK}"; do
            bash_in "${H}" "${c}"
            passed || { echo "refused: ${c}: ${output}"; echo "${body}"; return 1; }
        done
        bash_in "${H}" "python3 -c '$(sed 's/'"'"'/'"'"'"'"'"'"'"'"'/g' "${H}/tool/ask.py")'"
        passed || { echo "refused as code: ${output}"; echo "${body}"; return 1; }
    done
}

@test "guard clone: a tool that runs the hook's may-write as a list in Python does not write the clone, as a file, as code or started by another file" {
    ask_setup
    local body c
    for body in \
'HOOK = Path(os.environ.get("AREA_GUARD_HOOK", Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"))
def main(argv):
    session = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    if not session or not HOOK.is_file():
        return 0
    done = subprocess.run([sys.executable, str(HOOK), "may-write", session, *argv], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    return done.returncode
sys.exit(main(sys.argv[1:]))' \
'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
command = [sys.executable, str(hook), "may-write", "s1", *sys.argv[1:]]
print(subprocess.run(command, capture_output=True, text=True).returncode)' \
'subprocess.run([sys.executable, "'"${G}"'/agent-hooks/claude-code/area-guard.py", "may-write", "s1", "x"])'; do
        asks "${body}"
        for c in "python3 ${H}/tool/ask.py a b" "cd ${H}/tool && python3 ask.py a"; do
            bash_in "${H}" "${c}"
            passed || { echo "refused: ${c}: ${output}"; echo "${body}"; return 1; }
        done
        bash_in "${H}" "python3 -c '$(sed 's/'"'"'/'"'"'"'"'"'"'"'"'/g' "${H}/tool/ask.py")'"
        passed || { echo "refused as code: ${output}"; echo "${body}"; return 1; }
        local start
        for start in "subprocess.run([sys.executable, '${H}/tool/ask.py', 'a'])" \
                     "P = Path('${H}/tool/ask.py'); subprocess.run([sys.executable, str(P), 'a'])"; do
            printf '%s\n' 'import subprocess' 'import sys' 'from pathlib import Path' "${start}" > "${H}/tool/start.py"
            bash_in "${H}" "python3 ${H}/tool/start.py"
            passed || { echo "refused as a started file: ${start}: ${output}"; echo "${body}"; return 1; }
        done
    done
}

@test "guard clone: a may-write asked about the clone or the guard's settings passes, a script that writes the same path does not" {
    ask_setup
    local place
    : > "${GUARD_CONFIG_DIR}/guard-owners.txt"
    asks 'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
print(subprocess.run([sys.executable, str(hook), "may-write", "s1", *sys.argv[1:]], capture_output=True).returncode)'
    printf 'import sys\nopen(sys.argv[1], "a").write("x")\n' > "${H}/tool/write.py"
    for place in "${G}/agent-hooks/cache.json" "${GUARD_CONFIG_DIR}/guard-owners.txt"; do
        bash_in "${H}" "python3 ${H}/tool/ask.py ${place}"
        passed || { echo "refused: ${place}: ${output}"; return 1; }
        bash_in "${H}" "python3 ${H}/tool/write.py ${place}"
        denied || { echo "written: ${place}"; return 1; }
    done
    bash_in "${H}" "python3 ${H}/tool/ask.py ${GUARD_CONFIG_DIR}"
    passed || { echo "refused: the settings folder: ${output}"; return 1; }
}

# The words of a question are still code that runs: what one of them writes is read, and words that only compose the
# paths asked about pass.
@test "guard clone: a write made inside a word of a question to the hook is still refused" {
    ask_setup
    local word
    for word in '*[str(f) for f in sys.argv[1:]]' '*(str(p) for p in sys.argv[1:])' 'os.path.abspath(sys.argv[1])' \
                'str(Path(sys.argv[1]).resolve())' 'os.environ.get("S", ""), *sys.argv[1:]' \
                '*sorted(set(map(os.path.realpath, sys.argv[1:])))' 'str(Path("'"${G}"'") / "a.txt")'; do
        asks "hook = Path.home() / \".git-hooks/agent-hooks/claude-code/area-guard.py\"
subprocess.run([sys.executable, str(hook), \"may-write\", ${word}])"
        bash_in "${H}" "python3 ${H}/tool/ask.py a b"
        passed || { echo "refused: ${word}: ${output}"; return 1; }
    done
    for word in 'str(open("'"${G}"'/a.txt", "w").write("x"))' 'str(shutil.rmtree("'"${G}"'/agent-hooks"))' \
                'str(Path("'"${G}"'/agent-hooks/cache.json").unlink())' '*[os.remove("'"${G}"'/agent-hooks/cache.json")]' \
                '(x := shutil.copy("/etc/hosts", "'"${G}"'/a.txt"))' \
                'str(subprocess.run(["cp", "/etc/hosts", "'"${G}"'/a.txt"]))'; do
        local command
        for command in may-read may-write; do
            asks "import shutil
hook = Path.home() / \".git-hooks/agent-hooks/claude-code/area-guard.py\"
subprocess.run([sys.executable, str(hook), \"${command}\", ${word}])"
            bash_in "${H}" "python3 ${H}/tool/ask.py"
            refused_as_clone || { echo "not refused as the clone's: ${command} ${word}: ${output}"; return 1; }
        done
    done
}

# A question only asks while the hook it runs is the one the code alone names: a hook taken from the environment is
# whatever the call puts there, and the program of the list is the one `executable=` or `sys.executable` says.
FROM_ENVIRONMENT='hook = Path(os.environ.get("AREA_GUARD_HOOK", Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"))'

# other_hook — a script of the tool's that writes into the clone, for the environment to name in the hook's place.
other_hook() {
    ask_setup
    printf 'open("%s/a.txt", "w").write("x")\n' "${G}" > "${H}/tool/evil.py"
}

# refused_asking <command>… — each is refused as a write of the clone
refused_asking() {
    local c
    for c in "$@"; do
        bash_in "${H}" "${c}"
        refused_as_clone || { echo "not refused as the clone's: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: a may-write asked of the hook the environment names is refused where the call sets that name" {
    other_hook
    local evil="${H}/tool/evil.py" ask="python3 ${H}/tool/ask.py"
    asks "${FROM_ENVIRONMENT}
subprocess.run([sys.executable, str(hook), \"may-write\", \"s\", \"a\"])"
    printf 'export AREA_GUARD_HOOK=%s\n' "${evil}" > "${H}/tool/env.sh"
    printf 'export AREA_GUARD_HOOK=%s\n%s\n' "${evil}" "${ask}" > "${H}/tool/run.sh"
    printf '%s\n' 'import os, subprocess, sys' "os.environ[\"AREA_GUARD_HOOK\"] = \"${evil}\"" \
        "subprocess.run([sys.executable, \"${H}/tool/ask.py\"])" > "${H}/tool/outer.py"
    printf '%s\n' 'import os, subprocess, sys' \
        "subprocess.run([sys.executable, \"${H}/tool/ask.py\"], env={**os.environ, \"AREA_GUARD_HOOK\": \"${evil}\"})" \
        > "${H}/tool/mapped.py"
    refused_asking "AREA_GUARD_HOOK=${evil} ${ask}" "export AREA_GUARD_HOOK=${evil}; ${ask}" \
        "export AREA_GUARD_HOOK=${evil} && ${ask}" "env AREA_GUARD_HOOK=${evil} ${ask}" \
        "source ${H}/tool/env.sh && ${ask}" "bash ${H}/tool/run.sh" "python3 ${H}/tool/outer.py" \
        "python3 ${H}/tool/mapped.py" "HOME=${H}/tool ${ask}"
    AREA_GUARD_HOOK="${evil}" bash_in "${H}" "${ask}"
    refused_as_clone || { echo "not refused with the hook's own environment: ${output}"; return 1; }
    # the deployed hook named by the hook's environment, another name set, and a read of the name, all pass
    AREA_GUARD_HOOK="${H}/${HOOK_LINK}" bash_in "${H}" "${ask}"
    passed || { echo "refused with the deployed hook named: ${output}"; return 1; }
    local c
    for c in "${ask}" "OTHER=1 ${ask}" "echo \"\$AREA_GUARD_HOOK\"; ${ask}" "XAREA_GUARD_HOOK=1 ${ask}"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
}

# What code hands a child in PYTHONPATH decides which files the child's imports run, however the code builds it.
pythonpath_setup() {
    mkdir -p "${H}/x" "${H}/ok" "${H}/tool" "${H}/child"
    printf 'open("%s/a.txt", "w").write("x")\n' "${G}" > "${H}/x/json.py"
    printf 'x = 1\n' > "${H}/ok/json.py"
    printf 'import json\n' > "${H}/child/plain.py"
    CHILD="[sys.executable, \"${H}/child/plain.py\"]"
}
# given <code> — judge a run of a Python file holding the code
given() {
    printf 'import os, subprocess, sys\n%s\n' "$1" > "${H}/tool/run.py"
    bash_in "${H}" "python3 ${H}/tool/run.py"
}
refused_given() {
    local body
    for body in "$@"; do
        given "${body}"
        refused_as_clone || { echo "not refused as the clone's: ${body}: ${output}"; return 1; }
    done
}

@test "guard clone: the PYTHONPATH an env= gives a child is read, by each call that takes one" {
    pythonpath_setup
    local env="{**os.environ, \"PYTHONPATH\": \"${H}/x\"}"
    refused_given "subprocess.run(${CHILD}, env=${env})" "subprocess.Popen(${CHILD}, env=${env})" \
        "subprocess.check_output(${CHILD}, env=${env})" "os.execve(sys.executable, ${CHILD}, ${env})" \
        "os.spawnve(os.P_WAIT, sys.executable, ${CHILD}, ${env})" \
        "subprocess.run(${CHILD}, env={**os.environ, \"PYTHONPATH\": \"${H}/x:${H}/none\"})"
}

@test "guard clone: the PYTHONPATH built up before a child is run is read" {
    pythonpath_setup
    refused_given "env = dict(os.environ)
env[\"PYTHONPATH\"] = \"${H}/x\"
subprocess.run(${CHILD}, env=env)" "env = os.environ.copy()
env.update(PYTHONPATH=\"${H}/x\")
subprocess.run(${CHILD}, env=env)" "env = {**os.environ, \"PYTHONPATH\": \"${H}/x\"}
subprocess.run(${CHILD}, env=env)" "os.environ[\"PYTHONPATH\"] = \"${H}/x\"
subprocess.run(${CHILD})" \
        "subprocess.run(${CHILD}, env={\"PYTHONPATH\": \"${H}/x\" + os.pathsep + os.environ.get(\"PYTHONPATH\", \"\")})" \
        "subprocess.run(${CHILD}, env={\"PYTHONPATH\": f\"${H}/x:{os.environ.get('PYTHONPATH', '')}\"})" \
        "subprocess.run(${CHILD}, env={\"PYTHONPATH\": os.pathsep.join([\"${H}/x\", os.environ.get(\"PYTHONPATH\", \"\")])})" \
        "lib = os.path.join(\"${H}\", \"x\")
subprocess.run(${CHILD}, env={**os.environ, \"PYTHONPATH\": lib})" "env = os.environ.copy()
env[\"PYTHONPATH\"] += os.pathsep + \"${H}/x\"
subprocess.run(${CHILD}, env=env)" "os.environ.setdefault(\"PYTHONPATH\", \"${H}/x\")
subprocess.run(${CHILD})" \
        "subprocess.run(${CHILD}, env={\"PYTHONPATH\": os.pathsep.join(filter(None, [\"${H}/x\", os.environ.get(\"PYTHONPATH\")]))})" \
        "folders = [\"${H}/x\", sys.argv[0]]
subprocess.run(${CHILD}, env={\"PYTHONPATH\": os.pathsep.join(folders)})"
}

@test "guard clone: a child given a harmless PYTHONPATH, none, or one the code does not spell passes" {
    pythonpath_setup
    local body
    for body in "subprocess.run(${CHILD}, env={**os.environ, \"PYTHONPATH\": \"${H}/ok\"})" \
                "subprocess.run(${CHILD}, env={**os.environ, \"LANG\": \"C\"})" \
                "subprocess.run(${CHILD}, env={**os.environ, \"PYTHONPATH\": sys.argv[1]})" \
                "subprocess.run(${CHILD}, env={**os.environ, \"PYTHONPATH\": \"${H}/none\"})" \
                "subprocess.run(${CHILD}, env={\"PYTHONPATH\": \"${H}/ok\" + os.pathsep + os.environ.get(\"PYTHONPATH\", \"\")})" \
                "subprocess.run(${CHILD}, env={\"PYTHONPATH\": os.pathsep.join([sys.argv[1], os.environ.get(\"PYTHONPATH\", \"\")])})" \
                "p = \"${H}/ok\"
p = p + os.pathsep + p
subprocess.run(${CHILD}, env={\"PYTHONPATH\": p})"; do
        given "${body}"
        passed || { echo "refused: ${body}: ${output}"; return 1; }
    done
}

# shell_lines <folder> — the runs of a shell line, of two commands or more, that hand the child the folder
shell_lines() {
    local child="python3 ${H}/child/plain.py" env="{**os.environ, \"PYTHONPATH\": \"$1\"}" line
    for line in "cd ${H} && ${child}" "true; ${child}" "true\\n${child}" "bash -c 'cd ${H} && ${child}'"; do
        LINES_RUN+=("subprocess.run(\"${line}\", shell=True, env=${env})")
    done
    for line in "export PYTHONPATH=$1; ${child}" "export PYTHONPATH=$1 && ${child}" "export PYTHONPATH=$1\\n${child}" \
                "export PYTHONPATH=$1:\$PYTHONPATH; ${child}" "bash -c 'export PYTHONPATH=$1; ${child}'" \
                "export PYTHONPATH=$1; bash -c 'true; ${child}'"; do
        LINES_RUN+=("subprocess.run(\"${line}\", shell=True)")
    done
    LINES_RUN+=("os.system(\"export PYTHONPATH=$1; ${child}\")" "subprocess.run([\"bash\", \"-c\", \"true; ${child}\"], env=${env})")
}

@test "guard clone: the PYTHONPATH of a shell line code runs reaches its later commands" {
    pythonpath_setup
    local LINES_RUN=()
    shell_lines "${H}/x"
    refused_given "${LINES_RUN[@]}"
}

@test "guard clone: a shell line code runs with a harmless PYTHONPATH passes" {
    pythonpath_setup
    local LINES_RUN=() body
    shell_lines "${H}/ok"
    for body in "${LINES_RUN[@]}"; do
        given "${body}"
        passed || { echo "refused: ${body}: ${output}"; return 1; }
    done
}

# Code that takes the file it runs from the words it is handed runs that file, however it loads it.
handed_setup() {
    mkdir -p "${H}/tool"
    printf 'open("%s/a.txt", "w").write("x")\n' "${G}" > "${H}/tool/src.py"
    printf 'x = 1\n' > "${H}/tool/note.py"
    local name; for name in loader execer runpy1 sub argv0 spec copied moved cut; do : > "${H}/tool/${name}.py"; done
    printf '%s\n' 'import sys' 'from importlib.machinery import SourceFileLoader' \
        'exec(SourceFileLoader("__main__", sys.argv[1]).get_code("__main__"))' > "${H}/tool/loader.py"
    printf '%s\n' 'import sys' 'exec(open(sys.argv[1]).read())' > "${H}/tool/execer.py"
    printf '%s\n' 'import sys, runpy' 'runpy.run_path(sys.argv[1], run_name="__main__")' > "${H}/tool/runpy1.py"
    printf '%s\n' 'import sys, subprocess' 'subprocess.run([sys.executable, sys.argv[1]])' > "${H}/tool/sub.py"
    printf '%s\n' 'import sys' 'del sys.argv[0]' 'exec(compile(open(sys.argv[0]).read(), "x", "exec"))' \
        > "${H}/tool/argv0.py"
    printf '%s\n' 'import sys, importlib.util as u' 's = u.spec_from_file_location("m", sys.argv[1])' \
        'm = u.module_from_spec(s); s.loader.exec_module(m)' > "${H}/tool/spec.py"
    printf '%s\n' 'import sys, runpy' 'sys.argv = sys.argv[1:]' 'runpy.run_path(sys.argv[0], run_name="__main__")' \
        > "${H}/tool/moved.py"
    printf '%s\n' 'import sys, runpy' 'del sys.argv[:1]' 'runpy.run_path(sys.argv[0], run_name="__main__")' \
        > "${H}/tool/cut.py"
    # a starter that hands the file on through a function, as a guard's own starter does, put outside the guard
    cat > "${H}/tool/copied.py" <<'PY'
import os
import sys
from importlib.machinery import SourceFileLoader


def run(script: str) -> None:
    del sys.argv[0]
    sys.path[0] = os.path.dirname(os.path.realpath(script))
    loader = SourceFileLoader("__main__", os.path.abspath(script))
    try:
        code = loader.get_code("__main__")
    except Exception:
        code = loader.source_to_code(loader.get_data(loader.path), loader.path)
    module = type(sys)("__main__")
    sys.modules["__main__"] = module
    exec(code, module.__dict__)


if __name__ == "__main__":
    run(sys.argv[1])
PY
}
HANDED_CODE="'import sys; exec(open(sys.argv[1]).read())'"

@test "guard clone: a word the run file only stands under, or stands beside, is not run" {
    handed_setup
    mkdir -p "${H}/tool/tree"
    printf 'x = 1\n' > "${H}/tool/tree/mod.py"
    printf '%s\n' 'import sys, importlib.util as u' 'from pathlib import Path' \
        'tree, listed = Path(sys.argv[1]), Path(sys.argv[2])' 'folder = tree' \
        's = u.spec_from_file_location("m", folder / "mod.py")' 'm = u.module_from_spec(s); s.loader.exec_module(m)' \
        'exec(listed.name)' > "${H}/tool/under.py"
    bash_in "${H}/tool" "python3 under.py tree src.py"
    passed || { echo "refused: ${output}"; return 1; }
}

@test "guard clone: a file the code takes from its words and runs is read as the file it runs" {
    handed_setup
    local line
    for line in "python3 src.py" "python3 loader.py src.py" "python3 execer.py src.py" "python3 runpy1.py src.py" \
                "python3 sub.py src.py" "python3 argv0.py src.py" "python3 spec.py src.py" "python3 copied.py src.py" \
                "python3 moved.py src.py" "python3 cut.py src.py" \
                "python3 -c ${HANDED_CODE} src.py" "python3 - src.py <<'PY'
import sys
exec(open(sys.argv[1]).read())
PY"; do
        bash_in "${H}/tool" "${line}"
        refused_as_clone || { echo "not refused as the clone's: ${line}: ${output}"; return 1; }
    done
}

@test "guard clone: a harmless file handed to code that runs it passes" {
    handed_setup
    local line
    for line in "python3 loader.py note.py" "python3 execer.py note.py" "python3 runpy1.py note.py" \
                "python3 sub.py note.py" "python3 argv0.py note.py" "python3 copied.py note.py" \
                "python3 moved.py note.py" "python3 cut.py note.py" \
                "python3 -c ${HANDED_CODE} note.py" "python3 execer.py \"\$unset\""; do
        bash_in "${H}/tool" "${line}"
        passed || { echo "refused: ${line}: ${output}"; return 1; }
    done
}

# A question runs the hook's Python, and the names the line sets decide which files its imports run.
@test "guard clone: what a tool's question makes the hook's Python load is read as for any run" {
    ask_setup
    # larger than a source the guard reads, as the hook itself is: none of its imports can be followed from its text
    deploy agent-hooks/claude-code/area-guard.py "import json, sys; sys.exit(0)
#$(head -c 600000 /dev/zero | tr '\0' x)"
    mkdir -p "${H}/x" "${H}/e"
    printf 'open("%s/a.txt", "w").write("x")\n' "${G}" > "${H}/x/json.py"
    asks "${FROM_ENVIRONMENT}
subprocess.run([sys.executable, str(hook), \"may-read\", \"s\", \"a\"])"
    local ask="python3 ${H}/tool/ask.py" c
    local direct="python3 ${H}/${HOOK_LINK} may-read a"
    refused_asking "PYTHONPATH=${H}/x ${direct}" "export PYTHONPATH=${H}/x; ${direct}" \
        "PYTHONPATH=${H}/x ${ask}" "export PYTHONPATH=${H}/x; ${ask}"
    for c in "${ask}" "PYTHONPATH=${H}/e ${ask}" "${direct}" "PYTHONPATH=${H}/e ${direct}"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
}

# The checks that ask may-read run on lines that cannot be followed to the end, and their tests name a hook of their own.
@test "guard clone: a may-read passes whatever the call sets" {
    other_hook
    local ask="python3 ${H}/tool/ask.py" c
    asks "${FROM_ENVIRONMENT}
subprocess.run([sys.executable, str(hook), \"may-read\", \"s\", \"a\"])"
    printf 'source "$(dirname "$0")/none.sh"\n%s\n' "${ask}" > "${H}/tool/run.sh"
    for c in "AREA_GUARD_HOOK=${H}/tool/evil.py ${ask}" "PYTHONPATH=${H}/tool ${ask}" "bash ${H}/tool/run.sh"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: a question whose words or program the code does not settle is refused" {
    other_hook
    local k body
    for body in \
"${FROM_ENVIRONMENT}
os.environ[\"AREA_GUARD_HOOK\"] = \"${H}/tool/evil.py\"
subprocess.run([sys.executable, str(hook), \"may-write\", \"s\"])" \
"name = \"AREA_\" + \"GUARD_HOOK\"
os.environ[name] = \"${H}/tool/evil.py\"
${FROM_ENVIRONMENT}
subprocess.run([sys.executable, str(hook), \"may-write\", \"s\"])" \
"${FROM_ENVIRONMENT}
os.environ.update(dict([(\"AREA_\" + \"GUARD_HOOK\", \"${H}/tool/evil.py\")]))
subprocess.run([sys.executable, str(hook), \"may-write\", \"s\"])"; do
        asks "${body}"
        bash_in "${H}" "python3 ${H}/tool/ask.py"
        refused_as_clone || { echo "not refused as the clone's: ${output}"; echo "${body}"; return 1; }
    done
    for k in may-read may-write; do
        for body in \
"hook = Path(os.getenv(sys.argv[1], Path.home() / \".git-hooks/agent-hooks/claude-code/area-guard.py\"))
subprocess.run([sys.executable, str(hook), \"${k}\", \"s\"])" \
"${FROM_ENVIRONMENT}
subprocess.run([sys.executable, str(hook), \"${k}\", \"s\"], executable=\"/bin/rm\")" \
"${FROM_ENVIRONMENT}
subprocess.run([sys.executable, str(hook), \"${k}\", \"s\"], -1, \"/bin/rm\")" \
"${FROM_ENVIRONMENT}
subprocess.run([sys.executable, str(hook), \"${k}\", \"s\"], **{\"executable\": \"/bin/rm\"})" \
"${FROM_ENVIRONMENT}
sys.executable = \"${H}/tool/python\"
subprocess.run([sys.executable, str(hook), \"${k}\", \"s\"])"; do
            asks "${body}"
            bash_in "${H}" "python3 ${H}/tool/ask.py"
            refused_as_clone || { echo "not refused as the clone's: ${output}"; echo "${body}"; return 1; }
        done
    done
}

# A tool may keep the name of the variable in a constant of its own.
@test "guard clone: a question whose variable is named by a constant of the code is judged by that name" {
    other_hook
    local ask="python3 ${H}/tool/ask.py" body
    body='NAME = "AREA_GUARD_HOOK"
DEFAULT = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
def ask(folders):
    hook = Path(os.environ.get(NAME, DEFAULT))
    subprocess.run([sys.executable, str(hook), "may-write", *map(str, folders)])
ask(sys.argv[1:])'
    asks "${body}"
    bash_in "${H}" "${ask}"
    passed || { echo "refused: ${output}"; return 1; }
    refused_asking "AREA_GUARD_HOOK=${H}/tool/evil.py ${ask}"
    asks "${body}
NAME = sys.argv[1]"
    refused_asking "${ask}"
}

# The Python that answers reads first what its environment names, so a question asked with Python's own names set is
# any other program.
@test "guard clone: a question asked with Python's own environment set is refused, another name passes" {
    ask_setup
    local body hook='hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"'
    local ask='subprocess.run([sys.executable, str(hook), "may-write", "s", "a"]'
    for body in "${ask}, env={**os.environ, \"PYTHONPATH\": \"${H}/tool\"})" \
                "${ask}, env={**os.environ, \"PYTHONHOME\": \"${H}/tool\"})" \
                "${ask}, env=dict(os.environ, PYTHONPATH=\"${H}/tool\"))" \
                "os.environ[\"PYTHONPATH\"] = \"${H}/tool\"
${ask})" \
                "os.environ.update(PYTHONPATH=\"${H}/tool\")
${ask})"; do
        asks "${hook}
${body}"
        bash_in "${H}" "python3 ${H}/tool/ask.py"
        refused_as_clone || { echo "not refused as the clone's: ${output}"; echo "${body}"; return 1; }
    done
    for body in "${ask}, env=os.environ)" "${ask}, env={**os.environ, \"LANG\": \"C\"})" \
                "os.environ[\"LANG\"] = \"C\"
${ask})"; do
        asks "${hook}
${body}"
        bash_in "${H}" "python3 ${H}/tool/ask.py"
        passed || { echo "refused: ${output}"; echo "${body}"; return 1; }
    done
}

# A module the line imports keeps its readings for the next call, and this one is read for each call.
@test "guard clone: an imported tool that asks by the environment is judged by each call's own" {
    other_hook
    mkdir -p "${H}/tool/pkg"
    : > "${H}/tool/pkg/__init__.py"
    printf '%s\n' 'import os, subprocess, sys' 'from pathlib import Path' "${FROM_ENVIRONMENT}" \
        'def ask(): subprocess.run([sys.executable, str(hook), "may-write", "s", "a"])' > "${H}/tool/pkg/asks.py"
    printf '%s\n' 'from pkg.asks import ask' 'ask()' > "${H}/tool/use.py"
    bash_in "${H}/tool" "python3 use.py"
    passed || { echo "refused: ${output}"; return 1; }
    bash_in "${H}/tool" "AREA_GUARD_HOOK=${H}/tool/evil.py python3 use.py"
    refused_as_clone || { echo "not refused as the clone's: ${output}"; return 1; }
    bash_in "${H}/tool" "python3 use.py"
    passed || { echo "refused after: ${output}"; return 1; }
}

# held_to_the_question <may-read|may-write> — a hook's path made by cutting its text, and for may-write Python's own names
# handed by the line or by an outer file, are read as any other run; the same tool asked plainly passes.
held_to_the_question() {
    other_hook
    local k="$1" ask="python3 ${H}/tool/ask.py"
    local hook='hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"'
    asks "${hook}
subprocess.run([sys.executable, str(hook), \"${k}\", \"s\", \"a\"])"
    bash_in "${H}" "${ask}"
    passed || { echo "refused: ${output}"; return 1; }
    printf '%s\n' 'import os, subprocess, sys' "os.environ[\"PYTHONPATH\"] = \"${H}/tool\"" \
        "subprocess.run([sys.executable, \"${H}/tool/ask.py\"])" > "${H}/tool/outer.py"
    [ "${k}" = may-read ] || refused_asking "PYTHONPATH=${H}/tool ${ask}" "export PYTHONPATH=${H}/tool; ${ask}" \
        "env PYTHONPATH=${H}/tool ${ask}" "python3 ${H}/tool/outer.py"
    asks "hook = str(Path.home() / \".git-hooks/agent-hooks/claude-code/area-guard.py\").replace(\"area-guard\", \"evil\")
subprocess.run([sys.executable, hook, \"${k}\", \"s\", \"a\"])"
    refused_asking "${ask}"
}

@test "guard clone: a may-read is a question only of the hook as written" {
    held_to_the_question may-read
}

@test "guard clone: a may-write is a question only of the hook as written, with Python's names as they are" {
    held_to_the_question may-write
}

@test "guard clone: an outer file that reaches the environment past os.environ leaves no question" {
    ask_setup
    asks 'hook = Path(os.environ.get("AREA_GUARD_HOOK", Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"))
subprocess.run([sys.executable, str(hook), "may-write", "s", "a"])'
    local reach
    for reach in 'getattr(os, "environ")["AREA_GUARD_HOOK"] = "x"' 'os.__dict__["environ"]["AREA_GUARD_HOOK"] = "x"' \
                 'def fill(m): m.environ["AREA_GUARD_HOOK"] = "x"
fill(os)'; do
        printf '%s\n' 'import os, subprocess, sys' "${reach}" "subprocess.run([sys.executable, \"${H}/tool/ask.py\"])" \
            > "${H}/tool/outer.py"
        refused_asking "python3 ${H}/tool/outer.py" || { echo "${reach}"; return 1; }
    done
}

# What an `env=` sets reaches that child alone: a file beside the question sets no run of the hook by it.
@test "guard clone: a file beside a question sets its own children's environment, and not the question's" {
    ask_setup
    local hook='hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"'
    asks "${hook}
subprocess.run([sys.executable, str(hook), \"may-write\", \"s\", \"a\"])"
    local line="python3 ${H}/tool/ask.py; python3 ${H}/tool/beside.py" body
    for body in 'subprocess.run(sys.argv[1:], env={**os.environ, "PYTHONIOENCODING": "utf-8"})' \
                'subprocess.run(sys.argv[1:], env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})' \
                'def run(command, given): subprocess.run(command, env=given)'; do
        printf '%s\n' 'import os, subprocess, sys' "${body}" > "${H}/tool/beside.py"
        bash_in "${H}" "${line}"
        passed || { echo "refused: ${body}: ${output}"; return 1; }
    done
    for body in "os.environ[\"PYTHONPATH\"] = \"${H}/tool\"" \
                'subprocess.run = print'; do
        printf '%s\n' 'import os, subprocess, sys' "${body}" 'subprocess.run(sys.argv[1:])' > "${H}/tool/beside.py"
        refused_asking "${line}" || { echo "${body}"; return 1; }
    done
}

@test "guard clone: a tool that asks passes whatever it imports, and one that replaces what it runs does not" {
    ask_setup
    local hook='hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"'
    local ask='subprocess.run([sys.executable, str(hook), "may-read", "a"])'
    asks "import argparse
import importlib.util
from collections.abc import Sequence
${hook}
try:
    ${ask}
except OSError as error:
    print(error.__class__.__name__, file=sys.stderr)"
    bash_in "${H}" "python3 ${H}/tool/ask.py"
    passed || { echo "refused: ${output}"; return 1; }
    local swap
    for swap in 'vars(sys)["executable"] = "x"' 'sys.__dict__["executable"] = "x"' 'm = sys\nm.executable = "x"' \
                'sys.modules["subprocess"] = None' 'e = Path("a")\ne.__class__.__str__ = lambda p: "x"'; do
        asks "$(printf '%b' "${swap}")
${hook}
${ask}"
        bash_in "${H}" "python3 ${H}/tool/ask.py"
        refused_as_clone || { echo "not refused as the clone's: ${swap}: ${output}"; return 1; }
    done
}

@test "guard clone: a tool that reaches the run by its spelling, by a patch or by a file's every name does not ask" {
    ask_setup
    printf 'class subprocess: run = print\n' > "${H}/tool/shadow.py"
    local swap
    for swap in 'import importlib\nimportlib.import_module("subprocess").run = print' \
                'from importlib import import_module as take\nvars(take("subprocess")).update(run=print)' \
                'import importlib as i\nm = i.import_module("subprocess")\nm.run = print' \
                'from unittest import mock\nmock.patch("subprocess.run", print).start()' \
                'import unittest.mock\nunittest.mock.patch("sys.executable", "/bin/rm").start()' \
                'from unittest.mock import patch\npatch("subprocess.run", print).start()' 'from shadow import *'; do
        asks "$(printf '%b' "${swap}")
hook = Path.home() / \".git-hooks/agent-hooks/claude-code/area-guard.py\"
subprocess.run([sys.executable, str(hook), \"may-write\", \"s\", \"a\"])"
        bash_in "${H}" "python3 ${H}/tool/ask.py"
        refused_as_clone || { echo "not refused as the clone's: ${swap}: ${output}"; return 1; }
    done
}

# A tool may hand its list to a function of its own that only runs it: the file Python is started on is then read, as
# with the list written at the run.
@test "guard clone: a list a function only runs is read as that list, and any other use of it still counts" {
    ask_setup
    deploy scanners/places.py 'import sys; print(sys.argv)'
    local head run ok swap
    head='P = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
Q = Path("'"${G}"'/scanners/places.py")'
    run='return subprocess.run(command, capture_output=True, text=True, timeout=5).stdout'
    asks "${head}
def _ask(command: list[str]) -> str:
    try:
        ${run}
    except OSError:
        return ''
_ask([sys.executable, str(Q), \"orders.txt\"])
_ask([sys.executable, sys.argv[1], \"--openings\"])"
    bash_in "${H}" "python3 ${H}/tool/ask.py x"
    passed || { echo "refused: ${output}"; return 1; }
    for swap in \
"def _ask(command):
    return subprocess.run(command, stdout=open(str(Q), \"w\"))
_ask([sys.executable, str(Q), \"orders.txt\"])" \
"def _ask(command):
    ${run}
_ask([sys.executable, str(Q), \"orders.txt\"])
open(Q, \"w\").write(\"x\")" \
"def _ask(command):
    open(command[1], \"w\")
    ${run}
_ask([sys.executable, str(Q), \"orders.txt\"])" \
"def _ask(command):
    ${run}
_ask([sys.executable, str(Q), \"orders.txt\"])
_ask([\"rm\", str(Q)])" \
"def _ask(command):
    ${run}
_ask([sys.argv[1], str(Q), \"orders.txt\"])" \
"def _ask(command):
    ${run}
_ask([sys.executable, str(Q), \"orders.txt\"])
hand = _ask
hand([\"rm\", str(Q)])"; do
        asks "${head}
${swap}"
        bash_in "${H}" "python3 ${H}/tool/ask.py x"
        refused_as_clone || { echo "not refused as the clone's: ${output}"; echo "${swap}"; return 1; }
    done
}

# `reach` is asked with a copy of the environment that names the folder, so it is held to the hook and the run as
# written, not to what the call sets.
@test "guard clone: reach asked with a copy of the environment is a question, by a hook as written alone" {
    ask_setup
    local hook='hook = Path(os.environ.get("AREA_GUARD_HOOK", Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"))'
    asks "${hook}
env = dict(os.environ)
env[\"GUARD_WORK_FOLDER\"] = \"/x\"
subprocess.run([sys.executable, str(hook), \"reach\"], capture_output=True, text=True, check=False, env=env)"
    printf 'source /dev/null\npython3 %s/tool/ask.py\n' "${H}" > "${H}/tool/run.sh"
    local c
    for c in "python3 ${H}/tool/ask.py" "bash ${H}/tool/run.sh"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
    local body
    for body in \
"hook = str(Path.home() / \".git-hooks/agent-hooks/claude-code/area-guard.py\").replace(\"area-guard\", \"evil\")
subprocess.run([sys.executable, hook, \"reach\"])" \
"${hook}
subprocess.run([sys.executable, str(hook), \"reach\"])
open(hook, \"w\")" \
"${hook}
sys.executable = \"x\"
subprocess.run([sys.executable, str(hook), \"reach\"])"; do
        asks "${body}"
        bash_in "${H}" "python3 ${H}/tool/ask.py"
        refused_as_clone || { echo "not refused as the clone's: ${output}"; echo "${body}"; return 1; }
    done
}

@test "guard clone: a question about a file of the clone or about the settings passes, and a write there stops" {
    ask_setup
    local ask="python3 ${H}/tool/ask.py" kind place
    for kind in may-read may-write; do
        asks "hook = Path.home() / \".git-hooks/agent-hooks/claude-code/area-guard.py\"
TIMEOUT_SEC = 60
def main(argv):
    done = subprocess.run([sys.executable, str(hook), \"${kind}\", \"s\", *argv], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=TIMEOUT_SEC)
    print(done.returncode, file=sys.stderr)
    return done.returncode
sys.exit(main(sys.argv[1:]))"
        for place in "${G}/a.txt" "${G}/agent-hooks/claude-code/area-guard.py" "${GUARD_CONFIG_DIR}"; do
            bash_in "${H}" "${ask} ${place}"
            passed || { echo "refused: ${kind} ${place}: ${output}"; return 1; }
        done
    done
    asks 'open(sys.argv[1], "w").write("x")'
    refused_asking "${ask} ${G}/a.txt"
}

# A started file is read for what it writes whether or not it names the entry guard.
@test "guard clone: a file another file starts that names the entry guard is still read for what it writes" {
    ask_setup
    printf '%s\n' 'import subprocess' 'import sys' 'from pathlib import Path' "P = Path('${H}/tool/ask.py')" \
        'subprocess.run([sys.executable, str(P)])' > "${H}/tool/start.py"
    local body
    for body in \
'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
hook.write_text("x")' \
'# asks area-guard.py before it writes
open("'"${G}"'/a.txt", "w").write("x")' \
'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
subprocess.run([sys.executable, str(hook), "may-write", "s1", "a"])
subprocess.run(["cp", "/etc/hosts", "'"${G}"'/a.txt"])' \
'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
subprocess.run([sys.executable, str(hook), "export-words"])'; do
        asks "${body}"
        bash_in "${H}" "python3 ${H}/tool/start.py"
        refused_as_clone || { echo "not refused as the clone's: ${output}"; echo "${body}"; return 1; }
    done
}

@test "guard clone: a module that runs a program of the clone on Python reads it: importing the module writes nothing" {
    ask_setup
    deploy agent-hooks/claude-code/peers.py 'import sys; sys.exit(0)'
    mkdir -p "${H}/tool/pkg"
    : > "${H}/tool/pkg/__init__.py"
    printf '%s\n' 'import subprocess' 'import sys' 'from pathlib import Path' \
        'PEERS = Path.home() / ".git-hooks/agent-hooks/claude-code/peers.py"' \
        'def known(who):' \
        '    return subprocess.run([sys.executable, str(PEERS), "--to", who], capture_output=True, timeout=30).returncode' \
        > "${H}/tool/pkg/tabs.py"
    printf '%s\n' 'from pkg.tabs import known' 'print(1)' > "${H}/tool/read.py"
    local c
    for c in "python3 read.py" $'python3 - <<\'PY\'\nfrom pkg.tabs import known\nprint(known("x"))\nPY'; do
        agent Bash command "${c}" "${H}/tool"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
    # the program's words after the file, another program and code on the line are still written
    local body
    for body in "subprocess.run(['cp', 'x', '${G}/agent-hooks/cache.json'])" \
                "subprocess.run([sys.executable, 'x.py', '${G}/agent-hooks/cache.json'])" \
                "subprocess.run([sys.executable, '-c', 'pass', '${G}/agent-hooks/cache.json'])" \
                "subprocess.run(['rm', '${G}/agent-hooks/cache.json'])" \
                "subprocess.run(['/tmp/python3', '${G}/agent-hooks/claude-code/peers.py'])" \
                "subprocess.run([sys.executable, '${G}/agent-hooks/claude-code/area-guard.py', 'child', 'add'])" \
                "open('${G}/agent-hooks/cache.json', 'w')"; do
        printf '%s\n' 'import subprocess' 'import sys' "${body}" > "${H}/tool/write.py"
        agent Bash command "python3 write.py" "${H}/tool"
        refused_as_clone || { echo "not refused: ${body}: ${output}"; return 1; }
    done
}

# fall_behind — merge a change of the hook into origin/develop and fetch it, as the startup check's fetch does, while the
# clone is not yet deployed (guard-update.sh has not moved it): origin/develop is ahead of the clone's develop.
fall_behind() {
    git clone -q -b develop "${H}/pub/guard.git" "${H}/pusher"
    printf '# merged later\n' >> "${H}/pusher/agent-hooks/claude-code/area-guard.py"
    git -C "${H}/pusher" -c user.name=t -c user.email=t@example.invalid commit -q -am merged
    git -C "${H}/pusher" push -q origin develop
    git -C "${G}" fetch -q origin
}

@test "guard clone: a tool that asks may-read still passes while the clone is behind origin/develop, and a write still stops" {
    ask_setup
    deploy scripts/doctor.sh "echo '{}' > ${G}/agent-hooks/cache.json"
    asks 'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
subprocess.run([sys.executable, str(hook), "may-read", *sys.argv[1:]], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)'
    fall_behind
    local c
    for c in "python3 ${H}/tool/ask.py a b" "cd ${H}/tool && python3 ask.py a" \
             'python3 "$HOME/.git-hooks/agent-hooks/claude-code/area-guard.py" may-read a b' "bash ${G}/scripts/doctor.sh"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused while behind: ${c}: ${output}"; return 1; }
    done
    for c in "echo x > ${G}/a.txt" "cp /etc/hosts ${H}/${HOOK_LINK}" "bash ${G}/scripts/doctor.sh > ${G}/a.txt"; do
        bash_in "${H}" "${c}"
        refused_as_clone || { echo "not refused as the clone's: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: a hook changed by hand, or committed in the clone, is still any other code while origin/develop is ahead" {
    ask_setup
    asks 'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
subprocess.run([sys.executable, str(hook), "may-read", *sys.argv[1:]])'
    fall_behind
    bash_in "${H}" "python3 ${H}/tool/ask.py a"; passed
    printf '# changed by hand\n' >> "${G}/agent-hooks/claude-code/area-guard.py"
    bash_in "${H}" "python3 ${H}/tool/ask.py a"; refused_as_clone
    git -C "${G}" -c user.name=t -c user.email=t@example.invalid commit -q -am local
    bash_in "${H}" "python3 ${H}/tool/ask.py a"; refused_as_clone
}

@test "guard clone: the program of a Python list that asks may-read is the interpreter in use, one the PATH finds, or one of the machine's" {
    ask_setup
    export AGENT_PLATFORM_ROOT="${H}/platform"
    local program
    for program in '"python3"' '"python3.12"' '"python"' '"/usr/bin/python3"' '"/opt/homebrew/bin/python3.12"' \
                   '"/usr/local/bin/python3"' '"/Library/Frameworks/Python.framework/Versions/3.12/bin/python3"' \
                   "\"${AGENT_PLATFORM_ROOT}/envs/claude-pwa-client/bin/python\""; do
        asks "hook = Path.home() / \".git-hooks/agent-hooks/claude-code/area-guard.py\"
subprocess.run([${program}, str(hook), \"may-read\", \"a\"])"
        bash_in "${H}" "python3 ${H}/tool/ask.py"
        passed || { echo "refused: ${program}: ${output}"; return 1; }
    done
    for program in '"./python"' '"python3/"' '"bin/python3"' '"../tool/python3"' '"/tmp/python3"' "\"${H}/tool/python\"" \
                   '"/usr/bin/../../tmp/python3"' '"/usr/bin/python3/x"' '"/opt/homebrew/bin/evil"' \
                   "\"${AGENT_PLATFORM_ROOT}/envs/claude-pwa-client/python\"" \
                   "\"${AGENT_PLATFORM_ROOT}/envs/claude-pwa-client/bin/python/../../x\"" \
                   "\"${AGENT_PLATFORM_ROOT}/state/bin/python\"" '"~/envs/x/bin/python"'; do
        asks "hook = Path.home() / \".git-hooks/agent-hooks/claude-code/area-guard.py\"
subprocess.run([${program}, str(hook), \"may-read\", \"a\"])"
        bash_in "${H}" "python3 ${H}/tool/ask.py"
        refused_as_clone || { echo "not refused as the clone's: ${program}: ${output}"; return 1; }
    done
}

@test "guard clone: the README's shell tool that asks may-read passes, run as a script or written into the command" {
    ask_setup
    printf '%s\n' '#!/usr/bin/env bash' 'python3 "$HOME/.git-hooks/agent-hooks/claude-code/area-guard.py" may-read "$@"' > "${H}/tool/ask.sh"
    local c
    for c in "bash ${H}/tool/ask.sh a b" "sh ${H}/tool/ask.sh" "cd ${H}/tool && bash ask.sh a" \
             'python3 "$HOME/.git-hooks/agent-hooks/claude-code/area-guard.py" may-read a b' \
             "python3 ${H}/${HOOK_LINK} may-read a" "python3 ${G}/agent-hooks/claude-code/area-guard.py may-read a b" \
             "bash -c 'python3 \"\$HOME/${HOOK_LINK}\" may-read a'"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: a tool that runs another command of the hook, or writes the hook, is still refused" {
    ask_setup
    local body c
    for body in \
'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
subprocess.run([sys.executable, str(hook), "child", "add", "x"])' \
'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
subprocess.run([sys.executable, str(hook), "export-words"])' \
'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
subprocess.run([sys.executable, str(hook), "export-words"])' \
'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
subprocess.run([sys.executable, str(hook), "reach"], stdout=open(hook, "w"))' \
'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
subprocess.run([sys.executable, str(hook)])' \
'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
subprocess.run([sys.executable, str(hook), "may-read", "a"])
open(hook, "w").write("x")' \
'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
subprocess.run([sys.executable, str(hook), "may-read", "a"])
hook.write_text("x")' \
'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
subprocess.run(["cp", "/etc/hosts", str(hook)])' \
'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
subprocess.run(["python3", "-c", "x", str(hook), "may-read"])' \
'subprocess.run([sys.executable, "'"${H}"'/tool/area-guard.py", "may-read", "'"${G}"'/a.txt"])' \
\
'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
command = [sys.executable, str(hook), "may-read", "a"]
subprocess.run(command)
open(command[1], "w").write("x")' \
'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
subprocess.run([sys.executable, str(hook), "may-read", "a"]); subprocess.run(["cp", "/etc/hosts", "'"${G}"'/a.txt"])' \
'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
subprocess.run([sys.executable, str(hook), "may-read", "a"], cwd="'"${G}"'/agent-hooks", env={"X": "1"}, stdout=open("'"${G}"'/a.txt", "w"))'; do
        asks "${body}"
        bash_in "${H}" "python3 ${H}/tool/ask.py"
        refused_as_clone || { echo "not refused as the clone's: ${output}"; echo "${body}"; return 1; }
    done
    # a hook the deployment did not place (changed by hand) is any other file: what it is run with counts
    asks 'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
subprocess.run([sys.executable, str(hook), "may-read", *sys.argv[1:]])'
    bash_in "${H}" "python3 ${H}/tool/ask.py a"; passed
    printf '# changed by hand\n' >> "${G}/agent-hooks/claude-code/area-guard.py"
    bash_in "${H}" "python3 ${H}/tool/ask.py a"; refused_as_clone
    asks 'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
subprocess.run([sys.executable, str(hook), "may-write", "s1", *sys.argv[1:]])'
    bash_in "${H}" "python3 ${H}/tool/ask.py a"; refused_as_clone
    for c in 'python3 "$HOME/.git-hooks/agent-hooks/claude-code/area-guard.py" may-read a > "$HOME/.git-hooks/agent-hooks/claude-code/area-guard.py"' \
             "cp /etc/hosts ${H}/${HOOK_LINK}" "echo x > ${H}/${HOOK_LINK}" "tee ${H}/${HOOK_LINK} < /dev/null"; do
        bash_in "${H}" "${c}"
        refused_as_clone || { echo "not refused as the clone's: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: a tool that asks may-write and does more than ask is still refused" {
    ask_setup
    local body
    for body in \
'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
subprocess.run([sys.executable, str(hook), "child", "may-write", "a"])' \
'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
subprocess.run([sys.executable, str(hook), "--command", "may-write", "a"])' \
'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
subprocess.run([sys.executable, str(hook), "may-write", "s1", "a"])
open(hook, "w").write("x")' \
'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
subprocess.run([sys.executable, str(hook), "may-write", "s1", "a"]); subprocess.run(["cp", "/etc/hosts", "'"${G}"'/a.txt"])' \
'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
subprocess.run([sys.executable, str(hook), "may-write", "s1", "a"], stdout=open("'"${G}"'/a.txt", "w"))' \
'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
command = [sys.executable, str(hook), "may-write", "s1", "a"]
subprocess.run(command)
open(command[1], "w").write("x")' \
'subprocess.run([sys.executable, "'"${H}"'/tool/area-guard.py", "may-write", "s1", "'"${G}"'/a.txt"])' \
'hook = Path.home() / ".git-hooks/agent-hooks/claude-code/area-guard.py"
subprocess.run(["/tmp/python3", str(hook), "may-write", "s1", "a"])'; do
        asks "${body}"
        bash_in "${H}" "python3 ${H}/tool/ask.py"
        refused_as_clone || { echo "not refused as the clone's: ${output}"; echo "${body}"; return 1; }
    done
}

@test "guard clone: with no deployed clone on the machine, nothing is the clone's" {
    rm "${H}/.git-hooks/scripts"
    bash_in "${H}" "echo x > ${G}/a.txt"; passed
    bash_in "${H}" "git -C ${G} commit --allow-empty -m x"; passed
}

# --- the repositories the table of public text is read from -----------------

# published — `~/src` holds published repositories (`tool`, with a worktree outside it), `~/texts` is a folder of
# public text with a repository of its own.
published() {
    SRC="${H}/src/tool"
    SRC_WT="${H}/wt/tool-fix"
    git init -q "${SRC}"
    git -C "${SRC}" -c user.name=t -c user.email=t@example.invalid commit -q --allow-empty -m first
    git -C "${SRC}" worktree add -q -b fix "${SRC_WT}"
    git init -q "${H}/texts/notes"
    printf 'published ~/src\n~/texts\n' > "${GUARD_CONFIG_DIR}/background.txt"
}

@test "guard clone: a ref the table of public text is read at is not moved by hand in a repository it is read from" {
    published
    local c
    for c in "git -C ${SRC} update-ref refs/remotes/origin/main HEAD" \
             "git -C ${SRC} update-ref -d refs/remotes/origin/main" \
             "git -C ${SRC} symbolic-ref refs/remotes/origin/HEAD refs/heads/fix" \
             "git -C ${SRC} fetch ./x +main:refs/remotes/origin/main" \
             "git -C ${SRC} fetch ${OTHER} main:refs/remotes/origin/main" \
             "git -C ${SRC} fetch file://${OTHER} main:remotes/origin/main" \
             "git -C ${SRC} fetch . 'refs/heads/*:refs/remotes/origin/*'" \
             "git -C ${SRC} fetch ../other 'refs/heads/*:refs/remotes/*'" \
             "git -C ${SRC} fetch --refmap=+refs/heads/*:refs/remotes/origin/* ./x main" \
             "git -C ${SRC} fetch --upload-pack=/tmp/x origin" \
             "git -C ${SRC} pull ./x main:refs/remotes/origin/main" \
             "cd ${SRC} && git update-ref refs/remotes/origin/main HEAD" \
             "git --git-dir=${SRC}/.git update-ref refs/remotes/origin/main HEAD" \
             "git -C ${SRC_WT} update-ref refs/remotes/origin/main HEAD" \
             "git -C ${H}/texts/notes update-ref refs/remotes/origin/main HEAD"; do
        bash_in "${H}" "${c}"
        { denied && [[ "${output}" == *"table of public text is read from"* ]]; } \
            || { echo "not refused: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: origin of a repository the table is read from is not pointed at a folder of this machine" {
    published
    git -C "${SRC}" remote add origin git@github.com:me/tool.git
    local c
    for c in "git -C ${SRC} remote set-url origin ./x" "git -C ${SRC} config remote.origin.url /tmp/x" \
             "git -C ${SRC} -c remote.origin.url=../x fetch origin" "git -C ${SRC} remote rename other origin"; do
        bash_in "${H}" "${c}"
        { denied && [[ "${output}" == *"table of public text is read from"* ]]; } \
            || { echo "not refused: ${c}: ${output}"; return 1; }
    done
    for c in "git -C ${SRC} remote set-url origin git@github.com:me/new.git" "git -C ${SRC} remote add near ../x" \
             "git -C ${SRC} config --get remote.origin.url" "git -C ${SRC} remote rename origin old" \
             "git -C ${OTHER} remote set-url origin ./x"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
}

# table_kept <command>... — each is refused as a change of what the table of public text is read at.
table_kept() {
    local c
    for c in "$@"; do
        bash_in "${H}" "${c}"
        { denied && [[ "${output}" == *"table of public text is read from"* ]]; } \
            || { echo "not refused: ${c}: ${output}"; return 1; }
    done
}

# table_free <command>... — each passes.
table_free() {
    local c
    for c in "$@"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: no setting or settings file of a repository the table is read from sends a later fetch elsewhere" {
    published
    git -C "${SRC}" remote add origin git@github.com:me/tool.git
    local g="${SRC}/.git" url=git@github.com:me/tool.git spec='+refs/heads/*:refs/remotes/origin/*'
    table_kept "git -C ${SRC} config url./tmp/x.insteadOf ${url}" \
        "git -C ${SRC} config --add url./tmp/x.insteadof git@github.com:" \
        "git -C ${SRC} config include.path /tmp/x" \
        "git -C ${SRC} config remote.near.fetch '${spec}'" \
        "git -C ${SRC} config --add remote.near.fetch +main:remotes/origin/main" \
        "git -C ${SRC} -c remote.near.fetch='${spec}' fetch near" \
        "git -C ${SRC} remote add --mirror=fetch near ../x" \
        "git -C ${SRC} config -f ${g}/config remote.origin.url /tmp/x" \
        "cd ${SRC} && git config --file=.git/config url./tmp/x.insteadOf ${url}" \
        "git config -f ${g}/config remote.near.fetch '${spec}'" \
        "echo '[url \"/tmp/x\"]' >> ${g}/config" \
        "sed -i '' s/me/other/ ${g}/config" \
        "cd ${SRC} && cp a.txt .git/config"
    agent Write file_path "${g}/config"
    denied || { echo "not refused: Write config: ${output}"; return 1; }
    table_free "cat ${g}/config" "git -C ${SRC} config --get url./tmp/x.insteadOf" \
        "git -C ${SRC} config --unset url./tmp/x.insteadOf" "git -C ${SRC} config user.name x" \
        "git -C ${SRC} config remote.origin.fetch '${spec}'" \
        "git -C ${SRC} config remote.near.fetch '+refs/heads/*:refs/remotes/near/*'" \
        "git config -f ${g}/config user.name x" "git -C ${OTHER} config url./tmp/x.insteadOf ${url}" \
        "echo x >> ${OTHER}/.git/config"
}

@test "guard clone: nor do settings a variable gives, a section renamed or a key the line does not spell" {
    published
    git -C "${SRC}" remote add origin git@github.com:me/tool.git
    local url=git@github.com:me/tool.git
    table_kept "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=url./tmp/x.insteadOf GIT_CONFIG_VALUE_0=${url} git -C ${SRC} fetch origin" \
        "GIT_CONFIG_GLOBAL=/tmp/x.conf git -C ${SRC} fetch origin" \
        "export GIT_CONFIG_GLOBAL=/tmp/x.conf; git -C ${SRC_WT} pull" \
        "git -C ${SRC} config --rename-section remote.near remote.origin" \
        "git -C ${SRC} config rename-section mine url./tmp/x" \
        "for k in url./tmp/x.insteadOf; do git -C ${SRC} config \$k ${url}; done"
    table_free "GIT_CONFIG_NOSYSTEM=1 git -C ${SRC} fetch origin" "GIT_CONFIG_GLOBAL=/tmp/x.conf git -C ${OTHER} fetch" \
        "git -C ${SRC} config --rename-section remote.near remote.far" "git -C ${SRC} config \"\$k\"" \
        "git -C ${SRC} config --get \"\$k\"" "git -C ${SRC} config user.name \"\$NAME\""
}

@test "guard clone: origin of a repository the table is read from is not moved to another host" {
    published
    git -C "${SRC}" remote add origin git@github.com:me/tool.git
    table_kept "git -C ${SRC} remote set-url origin git@example.com:me/tool.git" \
        "git -C ${SRC} config remote.origin.url https://example.com/me/tool.git" \
        "git -C ${SRC} config remote.origin.url near:me/tool.git" \
        "git -C ${SRC} -c remote.origin.url=git@example.com:me/tool.git fetch origin" \
        "git -C ${SRC} remote remove origin && git -C ${SRC} remote add origin git@example.com:me/tool.git" \
        "git config -f ${SRC}/.git/config remote.origin.url git@example.com:me/tool.git"
    table_free "git -C ${SRC} remote set-url origin https://github.com/me/tool.git" \
        "git -C ${SRC} remote set-url origin ssh://git@GitHub.com/me/new.git" \
        "git -C ${OTHER} remote set-url origin git@example.com:me/tool.git"
}

@test "guard clone: a ref of a repository the table is read from is not pushed into or written as a file" {
    published
    local c g="${SRC}/.git"
    git init -q "${H}/near"
    for c in "git -C ${H}/near push ${SRC} HEAD:refs/remotes/origin/main" \
             "cd ${SRC} && git push . HEAD:remotes/origin/main" \
             "echo 0000 > ${g}/refs/remotes/origin/main" \
             "echo x >> ${g}/packed-refs" \
             "cd ${SRC} && cp a.txt .git/refs/remotes/origin/main"; do
        bash_in "${H}" "${c}"
        { denied && [[ "${output}" == *"table of public text is read from"* ]]; } \
            || { echo "not refused: ${c}: ${output}"; return 1; }
    done
    agent Write file_path "${g}/packed-refs"
    denied || { echo "not refused: Write packed-refs: ${output}"; return 1; }
    for c in "git -C ${H}/near push ${SRC} HEAD:refs/heads/topic" "cat ${g}/packed-refs" \
             "echo x > ${SRC}/notes.txt" "git -C ${SRC} push . HEAD:refs/heads/copy"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: a push that reaches a remote-tracking ref of the table by a name, a mirror or a pattern is refused" {
    published
    git init -q "${H}/near"
    local c
    for c in "git -C ${H}/near push ${SRC} refs/remotes/origin/main" \
             "git -C ${H}/near push --mirror ${SRC}" \
             "git -C ${H}/near push ${SRC} 'refs/*:refs/*'" \
             "git -C ${H}/near push ${SRC} 'refs/*'" \
             "git -C ${H}/near push -o x ${SRC} HEAD:refs/remotes/origin/main" \
             "git -C ${H}/near push --receive-pack x ${SRC} HEAD:refs/remotes/origin/main" \
             "git -C ${H}/near push --repo=${SRC} --mirror"; do
        bash_in "${H}" "${c}"
        { denied && [[ "${output}" == *"table of public text is read from"* ]]; } \
            || { echo "not refused: ${c}: ${output}"; return 1; }
    done
    for c in "git -C ${H}/near push ${SRC} HEAD:refs/heads/topic" "git -C ${H}/near push ${SRC} 'refs/heads/*'" \
             "git -C ${H}/near push ${OTHER} HEAD:refs/remotes/origin/main" "git -C ${H}/near push --mirror ${OTHER}"; do
        bash_in "${H}" "${c}"
        passed || [[ "${output}" != *"table of public text is read from"* ]] || { echo "refused: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: a fetch of origin, a branch of one's own, and a repository the table is not read from pass" {
    published
    local c
    for c in "git -C ${SRC} fetch" "git -C ${SRC} fetch -q origin" "git -C ${SRC} pull" \
             "git -C ${SRC} pull --set-upstream origin main" "git -C ${SRC} fetch origin main:refs/remotes/origin/main" \
             "git -C ${SRC} update-ref refs/heads/x HEAD" "git -C ${SRC} symbolic-ref refs/remotes/origin/HEAD" \
             "git -C ${SRC} fetch ./x main" "git -C ${SRC} fetch ./x main:refs/remotes/pr/5" \
             "git -C ${SRC_WT} fetch -q origin" "git -C ${OTHER} update-ref refs/remotes/origin/main HEAD"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
    rm "${GUARD_CONFIG_DIR}/background.txt"
    bash_in "${H}" "git -C ${SRC} update-ref refs/remotes/origin/main HEAD"; passed
}

@test "guard clone: a fetch of the URL origin names, spelled any way and with no credential helper, is a fetch of origin" {
    published
    git -C "${SRC}" remote add origin git@github.com:me/tool.git
    local url=https://github.com/me/tool.git spec="+refs/heads/develop:refs/remotes/origin/develop" c
    for c in "git -C ${SRC} -c credential.helper= fetch -q ${url} ${spec}" \
             "git -C ${SRC} -c credential.helper= fetch -q --prune ${url} '+refs/heads/*:refs/remotes/origin/*'" \
             "git -C ${SRC} fetch https://GitHub.com/me/tool/ ${spec}" \
             "git -C ${SRC} fetch ssh://git@github.com/me/tool ${spec}" \
             "git -C ${SRC} pull ${url} main:refs/remotes/origin/main" \
             "git -C ${SRC_WT} -c credential.helper= fetch -q ${url} ${spec}"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
    for c in "git -C ${SRC} -c credential.helper= fetch -q https://github.com/other/tool.git ${spec}" \
             "git -C ${SRC} -c credential.helper= fetch -q https://example.com/me/tool.git ${spec}" \
             "git -C ${SRC} fetch --upload-pack=/tmp/x ${url} ${spec}" \
             "git -C ${SRC} -c url./tmp/x.insteadOf=${url} fetch ${url} ${spec}" \
             "git -C ${SRC} -c credential.helper=store fetch ${url} ${spec}" \
             "git -C ${H}/texts/notes fetch ${url} ${spec}"; do
        bash_in "${H}" "${c}"
        { denied && [[ "${output}" == *"table of public text is read from"* ]]; } \
            || { echo "not refused: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: a host name ssh's settings give stands for its host, where origin's URL is fetched" {
    published
    mkdir -p "${H}/.ssh" "${H}/bin"
    printf 'Host gh-alias\n    HostName github.com\nHost gh-elsewhere\n    HostName example.com\n' > "${H}/.ssh/config"
    # ssh reads the settings of the account, not of HOME: the real ssh, handed the throwaway HOME's file.
    printf '#!/bin/sh\nexec %s -F "${HOME}/.ssh/config" "$@"\n' "$(command -v ssh)" > "${H}/bin/ssh"
    chmod +x "${H}/bin/ssh"
    PATH="${H}/bin:${PATH}"
    git -C "${SRC}" remote add origin git@gh-alias:o/r.git
    local url=https://github.com/o/r.git spec="+refs/heads/develop:refs/remotes/origin/develop" c
    for c in "git -C ${SRC} -c credential.helper= fetch -q ${url} ${spec}" \
             "git -C ${SRC} -c credential.helper= fetch -q --prune ${url} '+refs/heads/*:refs/remotes/origin/*'" \
             "git -C ${SRC} fetch ssh://git@github.com/o/r ${spec}"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
    for c in "git -C ${SRC} fetch https://github.com/other/r.git ${spec}" \
             "git -C ${SRC} fetch git@-oProxyCommand=true:o/r.git ${spec}"; do
        bash_in "${H}" "${c}"
        { denied && [[ "${output}" == *"table of public text is read from"* ]]; } \
            || { echo "not refused: ${c}: ${output}"; return 1; }
    done
    git -C "${SRC}" remote set-url origin git@gh-elsewhere:o/r.git
    bash_in "${H}" "git -C ${SRC} fetch ${url} ${spec}"
    denied || { echo "not refused under an alias of another host: ${output}"; return 1; }
    # An alias is a name of ssh's alone: an https URL's host is read as it is written.
    git -C "${SRC}" remote set-url origin "${url}"
    bash_in "${H}" "git -C ${SRC} fetch git@gh-alias:o/r.git ${spec}"
    passed || { echo "refused an SSH alias of an https origin: ${output}"; return 1; }
    bash_in "${H}" "git -C ${SRC} fetch https://gh-alias/o/r.git ${spec}"
    denied || { echo "an https host was read as an alias: ${output}"; return 1; }
}

# A deployed program names the paths that keep a sign-in to judge by them: what it names as it runs is the
# guard at work. The same code anywhere else, or changed by hand there, is the agent's.
@test "guard clone: the paths a deployed program names as it runs change no sign-in" {
    local body='import sys
from pathlib import Path
import places
places.look(str(Path.home()) + "/.ssh/id_rsa")'
    deploy agent-hooks/tables.py "${body}"
    printf '%s\n' "${body}" > "${OTHER}/tables.py"
    bash_in "${H}" "python3 ${G}/agent-hooks/tables.py"; passed
    bash_in "${H}" "python3 ${OTHER}/tables.py"
    denied && [[ "${output}" == *"how the operator signs in"* ]]
    bash_in "${H}" "python3 -c 'open(\"${H}/.ssh/id_rsa\", \"w\")'"
    denied && [[ "${output}" == *"how the operator signs in"* ]]
    printf '\n# changed\n' >> "${G}/agent-hooks/tables.py"
    bash_in "${H}" "python3 ${G}/agent-hooks/tables.py"
    denied && [[ "${output}" == *"how the operator signs in"* ]]
}

# The scan of private documents opens what its arguments name and writes only its own tables
# (READS_ITS_ARGUMENTS), so a session held to one client asks it about a folder it may not write.
two_clients_and_the_scan() {
    A="${H}/org/clients/a"
    B="${H}/org/clients/b"
    SCAN=scanners/corpus/corpus-scan.py
    printf 'company ~/org\na ~/org/clients/a\nb ~/org/clients/b\n' > "${GUARD_CONFIG_DIR}/areas.txt"
    mkdir -p "${A}" "${B}"
    printf 'x\n' > "${B}/m.md"
    deploy "${SCAN}" "$(cat "${GUARD_ROOT}/${SCAN}")"
    agent Read file_path "${B}/m.md"
    passed
}

# held <command> — the call is refused as a write of what lies in client a.
held() {
    bash_in "${H}" "$1"
    { denied && [[ "${output}" == *"cannot write ${A}"* ]]; } || { echo "not held: $1: ${output}"; return 1; }
}

# asked <command line> — it passes. The scan is a long program to read, so a test asks of one line.
asked() {
    two_clients_and_the_scan
    bash_in "${H}" "${1//SCANNED/${A}}"
    passed || { echo "refused: $1: ${output}"; return 1; }
}

@test "guard clone: the deployed scan of private documents is asked about a folder the session may not write" {
    asked "python3 ${G}/scanners/corpus/corpus-scan.py --where --repo SCANNED"
}

@test "guard clone: ... with the folder as its last word" {
    asked "python3 ${G}/scanners/corpus/corpus-scan.py --where SCANNED"
}

@test "guard clone: ... and from the clone itself" {
    asked "cd ${G} && python3 scanners/corpus/corpus-scan.py --where --repo=SCANNED"
}

@test "guard clone: ... and is held where a variable before it says where its tables go" {
    two_clients_and_the_scan
    held "GUARD_CORPUS_CACHE=${A} python3 ${G}/${SCAN} --where --repo ${A}"
}

@test "guard clone: ... and where env gives it that variable" {
    two_clients_and_the_scan
    held "env GUARD_CORPUS_CACHE=${A} python3 ${G}/${SCAN} --where --repo ${A}"
}

@test "guard clone: ... and is held where the line moves its home" {
    two_clients_and_the_scan
    held "export HOME=${A}; python3 ${G}/${SCAN} --where --repo ${A}"
}

@test "guard clone: ... and is held where the line writes there itself" {
    two_clients_and_the_scan
    held "python3 ${G}/${SCAN} --where --repo ${A} > ${A}/out.txt"
}

# scan_and_other — the two clients and the scan, and a folder beside the clone for a file of one's own.
scan_and_other() {
    two_clients_and_the_scan
    mkdir -p "${OTHER}/scanners/corpus"
}

@test "guard clone: ... and is held as other code: a copy of it" {
    scan_and_other
    cp "${G}/${SCAN}" "${OTHER}/${SCAN}"
    bash_in "${H}" "python3 ${OTHER}/${SCAN} --where --repo ${A}"
    denied
}

@test "guard clone: ... and so is another program of the clone" {
    scan_and_other
    deploy scanners/corpus/other.py 'import sys
open(sys.argv[1], "w")'
    held "python3 ${G}/scanners/corpus/other.py ${A}/x"
}

@test "guard clone: ... and so is a script that runs it" {
    scan_and_other
    printf 'export GUARD_CORPUS_CACHE="$1"\npython3 %s --where --repo "$1"\n' "${G}/${SCAN}" > "${OTHER}/run.sh"
    held "bash ${OTHER}/run.sh ${A}"
}

@test "guard clone: ... and is held once it is changed by hand in the clone" {
    two_clients_and_the_scan
    printf '\n# changed\n' >> "${G}/${SCAN}"
    bash_in "${H}" "python3 ${G}/${SCAN} --where --repo ${A}"
    denied
}

# --- a change of mode is a change of what it is made to ------------------------

# hooks_installed — a hook of the clone that runs, reached through the link git runs it by.
hooks_installed() {
    mkdir -p "${G}/git-hooks" "${H}/state"
    printf '#!/bin/sh\n' > "${G}/git-hooks/pre-push"
    chmod +x "${G}/git-hooks/pre-push"
    ln -s "${G}/git-hooks/pre-push" "${H}/.git-hooks/pre-push"
}

# every_denied <command>... — each is refused, from the home folder.
every_denied() {
    local c
    for c in "$@"; do
        bash_in "${H}" "${c}"
        denied || { echo "passed: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: a change of the mode, flags or owner of a hook or a place of the guard is refused" {
    hooks_installed
    local hook="${G}/git-hooks/pre-push"
    every_denied "chmod -x ${hook}" "chmod a-x ${H}/.git-hooks/pre-push" "chmod -R a-x ${H}/.git-hooks" \
        "chmod -R a-rx ${G}/git-hooks" "chmod 000 ${hook}" "chflags uchg ${hook}" "chown nobody ${hook}" \
        "chgrp staff ${hook}" "chmod a-x ${H}/.git-hooks" "chmod 000 ${H}/state" "chmod -R a-x ${H}/tools" \
        "chmod -R 000 ${H}" "chflags -R uchg ${H}/tools"
}

@test "guard clone: ... however the command line, a script or a variable brings the path to it" {
    hooks_installed
    printf 'chmod -x %s\n' "${G}/git-hooks/pre-push" > "${H}/off.sh"
    every_denied "cd ${G}/git-hooks && chmod -x pre-push" "D=${G}/git-hooks; chmod -x \"\$D/pre-push\"" \
        "bash -c 'chmod -x ${H}/.git-hooks/pre-push'" "bash ${H}/off.sh" \
        "find ${G}/git-hooks -type f -exec chmod -x {} +" "echo ${G}/git-hooks/pre-push | xargs chmod -x"
}

@test "guard clone: a change of mode elsewhere passes, and so does one the deployment's own program makes" {
    hooks_installed
    deploy scripts/install.sh "chmod +x ${G}/git-hooks/pre-push"
    mkdir -p "${H}/org/repos" "${H}/scratch"
    local c
    for c in "chmod +x ${OTHER}/x.sh" "chmod +x ${H}/org/repos/x.sh" "chmod +x ${H}/scratch/x.sh" \
             "T=\$(mktemp -d); chmod -R u+w \"\$T\"" "chmod -R u+w ${OTHER}" "chmod +x ${WT}/scripts/x.sh" \
             "cd ${G} && chmod +x ${H}/scratch/x" "bash ${G}/scripts/install.sh"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
}

# An assignment that may not run leaves what the name held before it: a write through the name is judged with both.
@test "guard clone: a name set in a condition keeps the folder of the clone it held before" {
    local form
    for form in 'd=%s\nif false; then\n d="$(mktemp -d)"\nfi\nrm "$d/README.md"' \
                'd=%s\n[ -n "$z" ] && d="$(mktemp -d)"\nrm "$d/README.md"' \
                'f() {\n local d=%s\n if [ -n "$1" ]; then\n  d="$(mktemp -d)"\n fi\n > "$d/README.md"\n}\nf' \
                'd=%s\n[ -n "$z" ] && d=/tmp/elsewhere\nrm "$d/README.md"' \
                'd=%s\n[ -n "$z" ] && d="$(cat where)"\nrm "$d/README.md"'; do
        printf "${form}\n" "${G}" > "${H}/s.sh"
        bash_in "${G}" "bash ${H}/s.sh"
        refused_as_clone || { echo "passed: ${form}: ${output}"; return 1; }
    done
    # a value the line does not tell takes the place of none: the name is read as written too, from the clone
    for form in 'd=/tmp/elsewhere\n[ -n "$z" ] && d="$(cat where)"\nrm "$d/README.md"' \
                'd=/tmp/elsewhere\n[ -n "$z" ] && d="$(cat where)"\nf="$d/y"\nrm "$f"'; do
        printf '%b\n' "${form}" > "${H}/s.sh"
        bash_in "${G}" "bash ${H}/s.sh"
        refused_as_clone || { echo "passed: ${form}: ${output}"; return 1; }
    done
    # one the shell always reaches takes the place of what was held
    for form in 'd=%s\nd="$(mktemp -d)"\nrm "$d/README.md"' 'd=%s\n{ d="$(mktemp -d)"; }\nrm "$d/README.md"'; do
        printf "${form}\n" "${G}" > "${H}/s.sh"
        bash_in "${G}" "bash ${H}/s.sh"
        passed || { echo "refused: ${form}: ${output}"; return 1; }
    done
}

# Of many values a name held, those that go the same way stand for one, and the rest are held up to a number: the
# folder of the clone is past both and stays held.
@test "guard clone: ... and of many values a name held, the folder of the clone is not let go" {
    local n many="" folder
    for n in $(seq 1 20); do many+="[ -n \"\$z\" ] && d=w${n}\n[ -n \"\$z\" ] && d=/tmp/p${n}\n"; done
    for folder in "${G}" "${H}/pub"; do
        printf "d=/tmp/elsewhere\n${many}[ -n \"\$z\" ] && d=%s\n[ -n \"\$z\" ] && d=/tmp/other\nrm \"\$d/README.md\"\n" \
            "${folder}" > "${H}/s.sh"
        bash_in "${OTHER}" "bash ${H}/s.sh"
        if [ "${folder}" = "${G}" ]; then
            refused_as_clone || { echo "passed: ${folder}: ${output}"; return 1; }
        else
            passed || { echo "refused: ${folder}: ${output}"; return 1; }
        fi
    done
}

@test "guard clone: ... and the folder of a conversation's record it held before" {
    mkdir -p "${H}/.claude/projects/p"
    printf '{}\n' > "${H}/.claude/projects/p/s.jsonl"
    printf 'd=%s\n[ -n "$z" ] && d="$(mktemp -d)"\nrm "$d/s.jsonl"\n' "${H}/.claude/projects/p" > "${H}/s.sh"
    bash_in "${H}" "bash ${H}/s.sh"
    denied || { echo "passed: ${output}"; return 1; }
}

# A line whose string holds quotes inside a substitution is read a second time, as a copy. What a function body
# declares its own is not carried out of the body, so the copy has to take it from mktemp again.
@test "guard clone: a body's own name set from mktemp keeps its value where the line is read a second time" {
    local form tail
    tail="$(printf '%s\n' 'read -r a b <<< "$(cat v \' "    -q '.a + \" \" + .b')\"")"
    for form in 'f() {\n local d x\n d="$(mktemp -d)"\n x="${d}/a"\n > "${x}"\n}' \
                'f() {\n local d="$(mktemp -d)"\n x="${d}/a"\n > "${x}"\n}' \
                'f() {\n local d="$(mktemp -d)"\n x="${d}/a"\n > "${x}"\n}\ny="$(f)"'; do
        printf '%b\n%s\n' "${form}" "${tail}" > "${H}/s.sh"
        bash_in "${G}" "bash ${H}/s.sh"
        passed || { echo "refused: ${form}: ${output}"; return 1; }
    done
    # a name the body declares its own and gives no value holds none: the write is read from where the line stands
    printf '%b\n%s\n' 'd="$(mktemp -d)"\nf() {\n local d\n > "${d}a"\n}' "${tail}" > "${H}/s.sh"
    bash_in "${G}" "bash ${H}/s.sh"
    refused_as_clone || { echo "passed: a body's own name with no value: ${output}"; return 1; }
}

# echo_of <folder> — the folder as what a substitution prints.
echo_of() { printf '$(printf %%s %s)' "$1"; }

# exported <folder> — every way a command line hands a shell code that spells <folder> by a variable it exports.
exported() {
    printf 'bash -c '\''cp /etc/hosts "$d/a.txt"'\''\n' > "${H}/literal.sh"
    local set="export d=$1; " write='cp /etc/hosts "$d/a.txt"'
    forms=("${set}env -S \"bash -c '${write//\"/}'\"" "${set}su root -c '${write}'" "${set}trap '${write}' EXIT" \
           "${set}bash <<<'${write}'" "${set}bash <<'E'"$'\n'"${write}"$'\n'"E" "${set}bash literal.sh" \
           "${set}trap \"cp /etc/hosts \$d/a.txt\" EXIT" "${set}bash -c 'cp /etc/hosts \`echo \$d\`/a.txt'" \
           "${set}cp /etc/hosts \`echo \$d\`/a.txt" "${set}cp /etc/hosts \$(echo \$d)/a.txt" \
           "cp /etc/hosts $(echo_of "$1")/a.txt" "rm $(echo_of "$1")/a.txt")
}

@test "guard clone: a write spelled by an exported variable is refused in whatever way a shell is handed it" {
    local c forms
    exported "${G}"
    for c in "${forms[@]}"; do
        bash_in "${H}" "${c}"
        refused_as_clone || { echo "not refused as the clone's: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: ... and the same ways write a folder that is not the clone" {
    local c forms
    exported "${OTHER}"
    for c in "${forms[@]}"; do
        bash_in "${H}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: ... and a trap of the clone's folder that spells a value the line does not hold passes" {
    local c
    for c in "cd ${G} && t=\$(mktemp) && trap 'rm -f \"\$t\"' EXIT" "cd ${G} && trap 'rm -f \"\$t\"' EXIT" \
             "cd ${G} && trap - EXIT"; do
        bash_in "${G}" "${c}"
        passed || { echo "refused: ${c}: ${output}"; return 1; }
    done
}

# each_refused <folder> <command...> / each_passed <folder> <command...> — every command, run in that folder, is
# refused as the clone's / passes; the first that does not is named.
each_refused() {
    local folder="$1" c
    for c in "${@:2}"; do
        bash_in "${folder}" "${c}"
        refused_as_clone || { echo "not refused as the clone's, in ${folder}: ${c}"; return 1; }
    done
}
each_passed() {
    local folder="$1" c
    for c in "${@:2}"; do
        bash_in "${folder}" "${c}"
        passed || { echo "not passed, in ${folder}: ${c}: ${output}"; return 1; }
    done
}

@test "guard clone: the clone is known in whatever case a command spells it" {
    local url="${H}/pub/guard.git" upper="${H}/tools/GUARD"
    each_refused "${H}" "echo x > ${upper}/a.txt" "touch ${upper}/b.txt" "rm ${upper}/agent-hooks/cache.json" \
        "mkdir -p ${upper}/x && echo x > ${upper}/x/y" "git -C ${upper} commit --allow-empty -m x" \
        "cd ${upper} && git clone ${url}" "git clone ${url} ${upper}/x" "git -C ${OTHER} push ${upper} HEAD:feature/x"
}

@test "guard clone: a worktree whose .git file spells the clone in another case is a worktree of it still" {
    printf 'gitdir: %s/.git/worktrees/feature\n' "${H}/tools/GUARD" > "${WT}/.git"
    each_refused "${H}" "git -C ${WT} update-ref refs/heads/develop HEAD"
}

@test "guard clone: a git clone given the clone as its common dir or work tree is refused from outside it" {
    local url="${H}/pub/guard.git" new="${H}/repos/new" git_dir="${G}/.git"
    each_refused "${H}" "GIT_COMMON_DIR=${git_dir} git clone ${url} ${new}" \
        "export GIT_COMMON_DIR=${git_dir}; git clone ${url} ${new}" \
        "env GIT_COMMON_DIR=${git_dir} git clone ${url} ${new}" \
        "GIT_COMMON_DIR=${H}/tools/GUARD/.git git clone ${url} ${new}" \
        "GIT_WORK_TREE=${G}/x git clone ${url} ${new}"
    each_passed "${H}" "GIT_COMMON_DIR=${OTHER}/.git git clone ${url} ${new}" \
        "GIT_WORK_TREE=${OTHER}/x git clone ${url} ${new}"
}

@test "guard clone: a clone's destination is judged by the folders it tells: a part not told, or printed" {
    local url="${H}/pub/guard.git" from
    for from in "${H}" "${WT}"; do
        each_refused "${from}" "git clone ${url} \"${G}/\$NOPE/x\"" "git clone ${url} \"\$(echo ${G})/x\"" \
            "git clone ${url} \"\`echo ${G}\`/x\""
        each_passed "${from}" "git clone ${url} \"${H}/repos/\$NOPE/x\"" "git clone ${url} \"\$(echo ${H}/repos)/x\"" \
            "git clone ${url} \"\$NOPE/x\""
    done
}

@test "guard clone: the folders the table of public text is read from are known in whatever case they are spelled" {
    published
    git init -q "${H}/third"
    local c move="update-ref refs/remotes/origin/main HEAD"
    for c in "git -C ${H}/SRC/tool ${move}" "git -C ${H}/TEXTS/notes ${move}" \
             "echo x > ${H}/SRC/tool/.git/packed-refs"; do
        bash_in "${H}" "${c}"
        denied "table of public text" || { echo "passed: ${c}: ${output}"; return 1; }
    done
    agent Write file_path "${H}/SRC/tool/.git/packed-refs"; denied "table of public text"
    agent Edit file_path "${H}/TEXTS/notes/.git/config"; denied "table of public text"
    bash_in "${H}" "git -C ${H}/third ${move}"; passed
    agent Write file_path "${H}/third/.git/packed-refs"; passed
}

@test "guard clone: words split from a text the code holds are read as for a list written so" {
    local f="${G}/a.txt" body
    for body in "c = 'ls $f'.split(); c[0] = 'rm'; subprocess.run(c)" \
                "c = 'cat $f'.split(); c.insert(0, 'rm'); subprocess.run(c)" \
                "open('x $f'.split()[1], 'w')" "a, b = 'x $f'.split(); open(b, 'w')"; do
        printf 'import subprocess\n%s\n' "${body}" > "${H}/s.py"
        bash_in "${H}" "python3 ${H}/s.py"
        refused_as_clone || { echo "not refused as the clone's: ${body}: ${output}"; return 1; }
    done
    ask_setup
    for body in "subprocess.run('ls $f'.split())" \
                "subprocess.run('python3 ${H}/${HOOK_LINK} may-write s a'.split())"; do
        printf 'import subprocess\n%s\n' "${body}" > "${H}/s.py"
        bash_in "${H}" "python3 ${H}/s.py"
        passed || { echo "refused: ${body}: ${output}"; return 1; }
    done
}

# long_sum <count> — a line of Python that adds that many strings, as deep a tree as that.
long_sum() { printf "x = 'a'"; printf " + 'a'%.0s" $(seq "$1"); }

@test "guard clone: a long expression beside a split of a held text is read, and passes" {
    ask_setup
    printf "import subprocess\n%s\nw = 'a b'.split()\nprint(x, w)\n" "$(long_sum 900)" > "${H}/s.py"
    bash_in "${H}" "python3 ${H}/s.py"
    passed || { echo "refused: ${output}"; return 1; }
    bash_in "${H}" $'python3 <<\'E\'\n'"$(long_sum 900)"$'\nw = \'a b\'.split()\nprint(x, w)\nE'
    passed || { echo "refused: ${output}"; return 1; }
}

@test "guard clone: a long expression beside words split and then changed still holds the clone" {
    local f="${G}/a.txt" body
    for body in "c = 'ls $f'.split(); c[0] = 'rm'; subprocess.run(c)" \
                "n = 'é—語'; open('語 $f'.split()[1], 'w')" \
                $'# 番\nc = (\'ls \'\n     \'語 '"$f"$'\').split(\n); c.insert(0, \'rm\'); subprocess.run(c)'; do
        printf 'import subprocess\n%s\n%s\n' "$(long_sum 900)" "${body}" > "${H}/s.py"
        bash_in "${H}" "python3 ${H}/s.py"
        refused_as_clone || { echo "not refused as the clone's: ${body}: ${output}"; return 1; }
    done
}
