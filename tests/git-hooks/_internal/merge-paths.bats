#!/usr/bin/env bats
# git-hooks/_internal/merge_paths.py through the pre-commit dispatcher: the commit that closes a merge git stopped
# at a conflict takes what the merge itself put in another tab's work folder, and nothing put there by hand.
#
# A fixture repository stands for an agent's checkout two machines write to: `tiers/one` is the session's folder and
# `tiers/two` another tab's. Both sides changed tiers/one/log.md, so that the merge stops there.

load ../../_internal/helpers

setup() {
    setup_words
    mk_repo other
    REPO="$(pwd -P)"
    mkdir -p tiers/one tiers/two "${GUARD_CONFIG_DIR}"
    printf '%s\n' "${REPO}/tiers/*" > "${GUARD_CONFIG_DIR}/work-folders.txt"
    export GUARD_WORK_FOLDER="${REPO}/tiers/one"
    OURS="$(git symbolic-ref --short HEAD)"
    printf 'start\n' > tiers/one/log.md
    printf '%s\n' a b c d e f g h > tiers/two/both.md
    printf 'first\n' > tiers/two/ours.md
    printf 'first\n' > tiers/two/theirs.md
    printf 'first\n' > tiers/two/old.md
    printf 'first\n' > tiers/two/fought.md
    save "seed"
    git checkout -q -b theirs
    printf 'start\ntheirs\n' > tiers/one/log.md
    printf '%s\n' a b c d e f g theirs > tiers/two/both.md
    printf 'second\n' > tiers/two/theirs.md
    printf 'theirs\n' > tiers/two/fought.md
    printf 'new\n' > tiers/two/new.md
    git rm -q tiers/two/old.md
    save "theirs"
    git checkout -q "${OURS}"
    printf 'start\nours\n' > tiers/one/log.md
    printf '%s\n' ours b c d e f g h > tiers/two/both.md
    printf 'second\n' > tiers/two/ours.md
    save "ours"
}

save() {
    git add -A
    git -c core.hooksPath=/dev/null commit -q -m "$1"
}

# merged: the merge, stopped, with the session's own file put right and the file of the other tab that both sides
# changed taken as the other side has it.
merged() {
    ! git -c core.hooksPath=/dev/null merge -q theirs
    printf 'start\nours\ntheirs\n' > tiers/one/log.md
    git checkout -q --theirs -- tiers/two/fought.md
    git add tiers/one/log.md tiers/two/fought.md
}

go_on() {
    run git -c core.hooksPath="${GUARD_ROOT}/git-hooks" -c core.editor=true merge --continue
}

@test "merge paths: a merge that met a conflict is closed with the other side's files of another tab's folder" {
    printf 'ours\n' > tiers/two/fought.md
    save "fought"
    merged
    go_on
    [ "$status" -eq 0 ] || { echo "refused: ${output}"; return 1; }
    [ "$(git rev-list --count --merges HEAD)" -eq 1 ]
    [ "$(git show HEAD:tiers/two/theirs.md)" = "second" ]
    [[ "$(git show HEAD:tiers/two/both.md)" == ours*theirs ]]
}

# stopped_for <path>: the merge is not closed, for that path of the other tab and no other.
stopped_for() {
    go_on
    [ "$status" -ne 0 ] || { echo "closed with $1"; return 1; }
    [[ "$output" == *"$1 lies in another tab's work folder"* ]] || { echo "${output}"; return 1; }
    [ "$(grep -c "lies in another tab's work folder" <<< "${output}")" -eq 1 ] || { echo "${output}"; return 1; }
}

@test "merge paths: what another tab stages in its folder while the merge stands stops the commit" {
    merged
    printf 'by hand\n' > tiers/two/theirs.md
    git add tiers/two/theirs.md
    stopped_for tiers/two/theirs.md
}

@test "merge paths: a new file another tab stages while the merge stands stops the commit" {
    merged
    printf 'by hand\n' > tiers/two/picture.md
    git add tiers/two/picture.md
    stopped_for tiers/two/picture.md
}

@test "merge paths: a removal another tab stages while the merge stands stops the commit" {
    merged
    git rm -q -f tiers/two/theirs.md
    stopped_for tiers/two/theirs.md
}

@test "merge paths: the other side's older version of a file only this side changed stops the commit" {
    merged
    git checkout -q theirs -- tiers/two/ours.md
    stopped_for tiers/two/ours.md
}

@test "merge paths: a file both sides changed, put together by hand in another tab's folder, stops the commit" {
    printf 'ours\n' > tiers/two/fought.md
    save "fought"
    merged
    printf 'ours\ntheirs\n' > tiers/two/fought.md
    git add tiers/two/fought.md
    stopped_for tiers/two/fought.md
}

@test "merge paths: with no merge under way the same files stop the commit" {
    git checkout -q theirs -- tiers/two/theirs.md
    run_pre_commit
    [ "$status" -eq 1 ]
    [[ "$output" == *"tiers/two/theirs.md lies in another tab's work folder"* ]]
}
