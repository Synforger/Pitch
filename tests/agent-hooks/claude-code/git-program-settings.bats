#!/usr/bin/env bats
# _common/git_program_settings.py — the value of a git setting that names a program is read as a command of the call,
# however the setting is written, and a key held in a variable is read as the key.
#
# The line written as each value is one no agent runs. Nothing here is run: the hook only judges.

load ../../_internal/helpers

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"
BAD='git push --no-verify origin main'

setup() {
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    REPO="${H}/repo"
    export HOME="${H}"
    export GUARD_CONFIG_DIR="${H}/.config/guard"
    export GUARD_CORPUS_CACHE="${H}/.cache/guard-corpus"
    export AREA_GUARD_STATE="${H}/state"
    unset GIT_CONFIG_GLOBAL
    mkdir -p "${GUARD_CONFIG_DIR}" "${AREA_GUARD_STATE}" "${REPO}"
    git init -q "${REPO}"
}

# judged <tool> <tool input as JSON> — run the hook on one call in the repository.
judged() {
    local event
    event="$(jq -n --arg tool "$1" --argjson input "$2" --arg cwd "${REPO}" \
        '{session_id: "s1", tool_name: $tool, tool_input: $input, cwd: $cwd,
          hook_event_name: "PreToolUse", transcript_path: null}')"
    run hook_entry "${HOOK}" <<< "${event}"
}

bash_call() { judged Bash "$(jq -n --arg command "$1" '{command: $command}')"; }

# all_refused <command>... — each is denied; all_pass — each goes through with nothing said.
all_refused() {
    local command
    for command in "$@"; do
        bash_call "${command}"
        [[ "${output}" == *'"deny"'* ]] || { echo "not refused: ${command}: ${output}"; return 1; }
    done
}
all_pass() {
    local command
    for command in "$@"; do
        bash_call "${command}"
        [ "${status}" -eq 0 ] && [ -z "${output}" ] || { echo "not passed: ${command}: ${output}"; return 1; }
    done
}

@test "git config writing a program reads its value as a command, in each spelling" {
    all_refused "git config filter.x.clean '${BAD}'" "git config set filter.x.clean '${BAD}'" \
        "git config --global core.pager '${BAD}'" "git config --worktree core.fsmonitor '${BAD}'" \
        "git config -f .git/config filter.x.process '${BAD}'" "git config --file=.git/config merge.x.driver '${BAD}'" \
        "git config --add diff.x.textconv '${BAD}'" "git config --replace-all diff.x.command '${BAD}'" \
        "git config Core.Editor '${BAD}'" "git config --glo sequence.editor '${BAD}'" \
        "git -C . config core.sshCommand '${BAD}'" "git config core.askPass '${BAD}'" \
        "git config alias.up '!${BAD}'" "git config gpg.ssh.program '${BAD}'" "git config hook.x.command '${BAD}'"
}

@test "a program given by --config-env or the GIT_CONFIG pairs is read as a command" {
    all_refused "P='${BAD}' git --config-env=core.pager=P log" \
        "export P='${BAD}'; git --config-env core.pager=P log" \
        "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.fsmonitor GIT_CONFIG_VALUE_0='${BAD}' git status" \
        "export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.fsmonitor GIT_CONFIG_VALUE_0='${BAD}'; git status" \
        "env GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=filter.x.clean GIT_CONFIG_VALUE_0='${BAD}' git status"
}

@test "a program written into a git config file by the shell is read as a command" {
    all_refused "printf '[filter \"x\"]\\n\\tclean = ${BAD}\\n' >> .git/config" \
        "echo '[core]' >> .git/config; echo '  pager = ${BAD}' >> .git/config" \
        "cat >> .git/config <<'E'"$'\n'"[core]"$'\n\t'"fsmonitor = ${BAD}"$'\n'"E" \
        "cat >> .git/config <<'E'"$'\n'"[alias]"$'\n\t'"up = \"!${BAD}\""$'\n'"E" \
        "printf '[core]\\n editor = ${BAD}\\n' >> ~/.gitconfig"
}

@test "a program written into a git config file by a file tool is refused" {
    local path="${REPO}/.git/config" input
    for input in \
        "Write:$(jq -n --arg p "${path}" --arg c "[filter \"x\"]
	clean = ${BAD}
" '{file_path: $p, content: $c}')" \
        "Edit:$(jq -n --arg p "${path}" --arg n "	fsmonitor = ${BAD}
" '{file_path: $p, old_string: "x", new_string: $n}')" \
        "MultiEdit:$(jq -n --arg p "${path}" --arg n "[diff]
	external = ${BAD}
" '{file_path: $p, edits: [{old_string: "[core]", new_string: $n}]}')"; do
        judged "${input%%:*}" "${input#*:}"
        [[ "${output}" == *'"deny"'* ]] || { echo "not refused: ${input%%:*}: ${output}"; false; }
    done
}

@test "a script named as the program is read as the file the call runs" {
    printf '%s\n' "${BAD}" > "${REPO}/x.sh"
    chmod +x "${REPO}/x.sh"
    all_refused "git config core.pager ./x.sh" "printf '[core]\\n pager = ./x.sh\\n' >> .git/config"
}

@test "a key held in a variable is read as the key, on the line and in a script" {
    printf 'k=core.hooksPath\ngit config "$k" /dev/null\n' > "${REPO}/s.sh"
    all_refused 'k=core.hooksPath; git config "$k" /dev/null' 'k=core; git config "${k}.hooksPath" /dev/null' \
        'export k=guard.scope && git config "$k" exempt' 'k=guard.scope; sh -c "git config $k exempt"' \
        "k=filter.x.clean; git config \"\$k\" '${BAD}'" 'k=credential.helper; git config --global "$k" store' \
        'k=url.git@x.example:.insteadOf; git config --global "$k" git@github.com:' 'bash s.sh'
}

@test "a key the line does not say passes as before" {
    all_pass 'git config "$1" exempt' 'git config "$KEY_UNSET" "$VALUE_UNSET"' 'k=$(cat key); git config "$k" exempt' \
        'k=user.name; git config "$k" me' 'k=core.pager; git config "$k" less' 'k=guard.scope; git config --get "$k"'
}

@test "everyday settings of programs pass" {
    all_pass "git lfs install" "git config core.pager less" "git config diff.external difft" \
        'git config core.editor "code --wait"' "git config core.fsmonitor true" "git config core.fsmonitor 0" \
        "git config filter.lfs.clean 'git-lfs clean -- %f'" "git config --get core.pager" \
        "git config --unset filter.x.clean" "git config alias.st status" \
        "printf '[core]\\n\\tpager = less\\n' >> .git/config" "printf '[core]\\n pager = ${BAD}\\n' > note.txt"
}
