#!/usr/bin/env bats
# scripts/guard-alive.sh — whether the guard still stands, asked of the hook the settings register.
#
# A throwaway HOME holds a clone of this working tree whose origin/develop is that tree, installed there by
# install.sh with one Claude Code config folder.

load ../_internal/helpers

setup() {
    T="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)"
    H="${T}/home"
    CLONE="${T}/clone"
    mkdir -p "${H}/.claude" "${CLONE}" "${H}/.config/guard"

    export HOME="${H}"
    export GUARD_CONFIG_DIR="${H}/.config/guard"
    export GUARD_CORPUS_CACHE="${H}/.cache/guard-corpus"
    export AREA_GUARD_STATE="${H}/marks"
    export ANON_TRUTH_PATH="${H}/.config/anon-words/master.txt"
    unset GIT_CONFIG_GLOBAL CLAUDE_CONFIG_DIR PWA_SID
    mkdir -p "$(dirname "${ANON_TRUTH_PATH}")"
    printf 'zz-sentinel-word\n' > "${ANON_TRUTH_PATH}"

    # doctor asks tailscale what this machine serves; a tailscale that cannot answer keeps the machine out.
    mkdir -p "${H}/no-tailscale"
    printf '#!/bin/sh\nexit 1\n' > "${H}/no-tailscale/tailscale"
    chmod +x "${H}/no-tailscale/tailscale"
    export PATH="${H}/no-tailscale:${PATH}"

    cp -R "${GUARD_ROOT}/_common" "${GUARD_ROOT}/agent-hooks" "${GUARD_ROOT}/gh-shim" "${GUARD_ROOT}/git-hooks" \
        "${GUARD_ROOT}/scanners" "${GUARD_ROOT}/scripts" "${CLONE}/"
    find "${CLONE}" -name __pycache__ -prune -exec rm -r {} +
    printf '__pycache__/\n' > "${CLONE}/.gitignore"
    git -C "${CLONE}" init -q -b develop
    commit_clone "the guard"
    git -C "${CLONE}" update-ref refs/remotes/origin/develop HEAD

    SETTINGS="${H}/.claude/settings.json"
    "${CLONE}/scripts/install.sh" --claude-settings "${SETTINGS}" > /dev/null
}

commit_clone() {
    git -C "${CLONE}" add -A
    git -C "${CLONE}" -c core.hooksPath=/dev/null -c user.name=t -c user.email=t@example.com commit -q -m "$1"
}

alive() { run "${CLONE}/scripts/guard-alive.sh"; }

# edit_settings <jq filter>
edit_settings() {
    jq "$1" "${SETTINGS}" > "${SETTINGS}.new"
    mv "${SETTINGS}.new" "${SETTINGS}"
}

# cut_for <words> — the check ends red on one line that has these words.
cut_for() {
    [ "${status}" -eq 1 ] && [ "${#lines[@]}" -eq 1 ] && [[ "${output}" == "guard-alive: CUT since "* ]] \
        && [[ "${output}" == *"$1"* ]] || { echo "status ${status}, not cut for '$1': ${output}"; return 1; }
}

@test "guard alive: an installed guard stands, and nothing is written where the probe asks" {
    alive
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
    [[ "${output}" == "guard-alive: standing (1 config folders"* ]]
    [ ! -e "${AREA_GUARD_STATE}/guard-alive-probe.json" ]
}

@test "guard alive: the operator's switch is told with the time it was set" {
    touch "${H}/.config/guard/agent-off"
    alive
    cut_for "switch: ${H}/.config/guard/agent-off has switched the guard off since "
}

@test "guard alive: settings with no guard hook, or with hooks disabled, are cut at the hook line" {
    edit_settings 'del(.hooks.PreToolUse)'
    alive
    cut_for "registers no guard hook for every tool"
    "${CLONE}/scripts/install.sh" --claude-settings "${SETTINGS}" > /dev/null
    edit_settings '.disableAllHooks = true'
    alive
    cut_for "sets disableAllHooks"
}

@test "guard alive: a hook command that names the guard and lets the call through is cut" {
    edit_settings '.hooks.PreToolUse[].hooks[].command = "true # .git-hooks/agent-hooks/claude-code/area-guard.py"'
    alive
    cut_for "the hook let the probe call through"
}

@test "guard alive: a guard that refuses only because it broke is cut" {
    printf 'raise RuntimeError("broken")\n' >> "${CLONE}/agent-hooks/claude-code/records.py"
    alive
    cut_for "the guard refuses without judging"
}

@test "guard alive: a part the guard loads only when a call asks for it is cut when broken, whoever places it" {
    local part
    # placed by the entry guard, by outgoing.py, by a package, by a part of a package, by the scan, and out of gh-shim
    for part in agent-hooks/claude-code/ssh_routes.py agent-hooks/claude-code/bucket_copies.py \
        agent-hooks/claude-code/children/command.py agent-hooks/claude-code/service_reads/drive_lists.py \
        scanners/corpus/_internal/link_heads.py gh-shim/_internal/call_words.py; do
        printf '\nraise RuntimeError("broken")\n' >> "${CLONE}/${part}"
    done
    alive
    for part in ssh_routes bucket_copies children.command service_reads.drive_lists link_heads call_words; do
        cut_for "the guard refuses without judging: ${part}, which it loads when a call asks for it, cannot be loaded (RuntimeError)"
    done
}

# deploy_clone <message> — the clone's tree as it is becomes what origin/develop holds.
deploy_clone() {
    commit_clone "$1"
    git -C "${CLONE}" update-ref refs/remotes/origin/develop HEAD
}

@test "guard alive: a broken after-call hook is cut, and stands again once it is mended" {
    local part="${CLONE}/agent-hooks/claude-code/cleared_files.py"   # the entry guard does not load it
    cp "${part}" "${T}/whole"
    printf 'raise RuntimeError("broken")\n' >> "${part}"
    deploy_clone "a broken after-call check"
    alive
    cut_for "the after-call hook did not run to its end (exit 1): RuntimeError: broken"
    cp "${T}/whole" "${part}"
    deploy_clone "mended"
    alive
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
}

@test "guard alive: a look after the call that catches its own error, and so ends well, is cut" {
    local part="${CLONE}/agent-hooks/claude-code/hand_after.py"
    printf 'tell\n' > "${GUARD_CONFIG_DIR}/hand-writes.txt"
    cp "${part}" "${T}/whole"
    printf '\ndef _broken(*_, **__): raise RuntimeError("broken")\n_repository = _broken\n' >> "${part}"
    deploy_clone "a look that breaks inside"
    alive
    cut_for "the after-call hook could not look: hand-after: the files this call changed could not be looked at"
    cp "${T}/whole" "${part}"
    deploy_clone "mended"
    alive
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
}

@test "guard alive: a part the after-call hook loads only for a file left to be handed on is cut when broken" {
    local part="${CLONE}/agent-hooks/claude-code/outgoing.py"
    cp "${part}" "${T}/whole"
    printf '\nraise RuntimeError("broken")\n' >> "${part}"
    deploy_clone "a part that does not load"
    alive
    cut_for "the after-call hook could not look: handed: the look at the files left for the operator (handed) failed (RuntimeError) in outgoing.py: broken"
    cp "${T}/whole" "${part}"
    deploy_clone "mended"
    alive
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
}

@test "guard alive: an after-call command that ends well having looked at nothing is cut" {
    edit_settings '.hooks.PostToolUse[].hooks[].command = "true # .git-hooks/agent-hooks/claude-code/handed.py"'
    alive
    cut_for "the after-call hook did not tell of the probe's file: it said nothing"
}

@test "guard alive: asking the after-call hook keeps nothing in the marks and takes no file for judged" {
    mkdir -p "${H}/handout"
    printf 'file:~/handout/* outside\n' > "${GUARD_CONFIG_DIR}/destinations.txt"
    printf 'tell\n' > "${GUARD_CONFIG_DIR}/hand-writes.txt"
    printf 'a\n' > "${H}/handout/a.txt"
    mkdir -p "${AREA_GUARD_STATE}/handed"
    printf '["%s"]' "${H}/handout/a.txt" > "${AREA_GUARD_STATE}/handed/held.json"
    find "${AREA_GUARD_STATE}" -type f | sort > "${T}/before"
    GUARD_WORK_FOLDER="${H}/handout" alive
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
    diff "${T}/before" <(find "${AREA_GUARD_STATE}" -type f | sort)
    [ "$(cat "${AREA_GUARD_STATE}/handed/held.json")" = "[\"${H}/handout/a.txt\"]" ]
}

@test "guard alive: a clone that does not hold origin/develop's code is cut at the clone version" {
    printf '# changed\n' >> "${CLONE}/agent-hooks/claude-code/records.py"
    commit_clone "a change that is not on develop"
    alive
    cut_for "clone version: ${CLONE} (develop "
}

# advance <seconds ago> — origin/develop moves one commit of the guard past the clone, as fetched that long ago.
advance() {
    git -C "${CLONE}" checkout -q -B next refs/remotes/origin/develop
    printf '# newer %s\n' "$1" >> "${CLONE}/agent-hooks/claude-code/records.py"
    commit_clone "a newer guard"
    GIT_COMMITTER_DATE="@$(($(date +%s) - $1)) +0000" \
        git -C "${CLONE}" update-ref refs/remotes/origin/develop HEAD
    git -C "${CLONE}" checkout -q develop
}

@test "guard alive: a clone only just left behind by origin/develop still stands" {
    advance 60
    alive
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
}

@test "guard alive: a clone left behind for more than an hour is cut, counted from when it first fell behind" {
    advance 7200
    alive
    cut_for "clone version: ${CLONE} (develop "
    cut_for "is behind origin/develop since "
    advance 60
    alive
    cut_for "is behind origin/develop since "
}

@test "guard alive: a clone behind with a change of its own in the guard is cut at once" {
    advance 60
    printf '# by hand\n' >> "${CLONE}/agent-hooks/claude-code/records.py"
    alive
    cut_for "differs from origin/develop"
    git -C "${CLONE}" checkout -q -- agent-hooks
    printf '# by hand\n' >> "${CLONE}/gh-shim/gh-guard.sh"
    alive
    cut_for "differs from origin/develop"
}

@test "guard alive: a clone behind with no record of when origin/develop moved is cut" {
    advance 60
    rm "${CLONE}/.git/logs/refs/remotes/origin/develop"
    alive
    cut_for "when it fell behind cannot be told"
}

@test "guard alive: git's hooksPath taken away is told in doctor's words" {
    git config --global --unset core.hooksPath
    alive
    cut_for "doctor: global core.hooksPath = <unset>"
}

@test "guard alive: a cut line says when it last stood" {
    alive
    [ "${status}" -eq 0 ]
    local kept="${H}/.local/state/guard-dispatcher/guard-alive.json"
    jq '.stood_at = "2000-01-01 09:00"' "${kept}" > "${kept}.new" && mv "${kept}.new" "${kept}"
    touch "${H}/.config/guard/agent-off"
    alive
    cut_for "(last seen standing: 2000-01-01 09:00)"
}

# cut_since_a_day — the line is cut, and what it keeps says since a day long gone.
cut_since_a_day() {
    local kept="$1"
    touch "${H}/.config/guard/agent-off"
    alive
    jq '.cut_since = "2000-01-02 09:00"' "${kept}" > "${kept}.new" && mv "${kept}.new" "${kept}"
}

@test "guard alive: the line keeps since when it has been cut" {
    local kept="${H}/.local/state/guard-dispatcher/guard-alive.json"
    cut_since_a_day "${kept}"
    alive
    cut_for "CUT since 2000-01-02 09:00"
}

@test "guard alive: ... and drops it once it stands" {
    local kept="${H}/.local/state/guard-dispatcher/guard-alive.json"
    cut_since_a_day "${kept}"
    rm "${H}/.config/guard/agent-off"
    alive
    [ "${status}" -eq 0 ]
    [ "$(jq -r '.cut_since // "none"' "${kept}")" = "none" ]
}
