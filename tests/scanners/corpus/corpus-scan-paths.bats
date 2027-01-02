#!/usr/bin/env bats
# scanners/corpus/corpus-scan: a Markdown link does not make an area's file name anything but its text, where
# the line goes outside that area. The fixtures are in _internal/corpus-scan.bash.

load ../../_internal/helpers
load _internal/corpus-scan

@test "corpus: a Markdown link from outside every area to an area's file is still the area's text" {
    local deck="the-fitting-room-schedule-for-the-winter-collection.txt"
    local plan="冬の展示に向けた試着室の割り当ての表.md"
    mkdir -p "${CLIENT}/slides"
    echo "a deck" > "${CLIENT}/slides/${deck}"
    echo "a plan" > "${CLIENT}/slides/${plan}"
    printf 'the decks are slides/%s and slides/%s\n' "${deck}" "${plan}" >> "${CLIENT}/received/notes.md"
    mk_repo other
    local line
    for line in "[deck](../../slides/${deck})" "[控え](slides/${plan})" \
        "[deck](../../slides/${deck}) [控え](slides/${plan})"; do
        commit_line "${line}"
        scan_last
        [ "$status" -eq 1 ] || { echo "passed: ${line}: ${output}"; return 1; }
    done
}
