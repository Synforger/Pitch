#!/usr/bin/env bats
# agent-hooks/claude-code + scanners: a relative path in a text about to be written into a file, or written into
# one, is read from that file's folder, whatever folder the call is made in. A path to a place of the
# destination's own area is no copy of another area's document; a path out of it is compared as text.
#
# The home is that of the files handed to people (_internal/handed_fixture): the clients `acme` and `beta`,
# a third area in a folder whose name is too short to be a name, so that only the path reading answers for it,
# and the `handout/` folder of every area.

load ../../_internal/helpers
load _internal/handed_fixture

PREVIOUS="- 前の会: [定例](../2026-01-05_採寸表の読み直しの打ち合わせ/打ち合わせの控え.md)"
SOURCE="- 原典: [文字起こし](./原典の文字起こしとメモの置き場/会の文字起こし.md)"
OTHER_FILE="荷捌き場の開け方の控えと打ち合わせの覚え.md"
OUTSIDE="- 参考: [資料](../../../../q7/received/${OTHER_FILE})"
SENTENCE="荷捌き場は二度目の鐘が鳴り終わってから開けること"
ANCHORED="- 参考: [定例](../2026-01-05_採寸表の読み直しの打ち合わせ/打ち合わせの控え.md#${SENTENCE})"

setup() {
    handed_home
    recipients
    mkdir -p "${H}/org/clients/q7/received"
    printf 'gamma ~/org/clients/q7\n' >> "${GUARD_CONFIG_DIR}/areas.txt"
    # the other client's document names the same files the same way
    printf '%s\n' "${PREVIOUS}" "${SOURCE}" "${OUTSIDE}" "${SENTENCE}" > "${H}/org/clients/q7/received/notes.md"
    echo "a note" > "${H}/org/clients/q7/received/${OTHER_FILE}"
}

# meetings <folder> — the folder of an earlier meeting and its note under <folder>; NEW is the next one's,
# not made yet.
meetings() {
    mkdir -p "$1/2026-01-05_採寸表の読み直しの打ち合わせ"
    echo "a note" > "$1/2026-01-05_採寸表の読み直しの打ち合わせ/打ち合わせの控え.md"
    NEW="$1/2026-01-12_次の回の打ち合わせ"
}

# source_of_new — make the new meeting's folder and the source file its note links to.
source_of_new() {
    mkdir -p "${NEW}/原典の文字起こしとメモの置き場"
    echo "words" > "${NEW}/原典の文字起こしとメモの置き場/会の文字起こし.md"
}

@test "paths from the file: links to the area's own files pass into a file about to be written" {
    meetings "${H}/org/clients/acme/handout/minutes"
    write "${NEW}/控え.md" "${PREVIOUS}"
    passed || { echo "a folder not made yet: ${output}"; return 1; }
    source_of_new
    write "${NEW}/控え.md" "${PREVIOUS}
${SOURCE}"
    passed || { echo "${output}"; return 1; }
    printf '%s\n%s\n' "${PREVIOUS}" "${SOURCE}" > "${NEW}/控え.md"
    after
    passed || { echo "after the write: ${output}"; return 1; }
}

@test "paths from the file: a link out of the area, and words behind a path of it, stay copies" {
    meetings "${H}/org/clients/acme/handout/minutes"
    source_of_new
    local line
    for line in "${OUTSIDE}" "${ANCHORED}"; do
        write "${NEW}/控え.md" "${line}"
        denied || { echo "passed: ${line}: ${output}"; return 1; }
    done
    printf '%s\n' "${OUTSIDE}" > "${NEW}/控え.md"
    after
    reported || { echo "after the write: ${output}"; return 1; }
}

@test "paths from the file: a handoff folder reads a link from the folder of the file written there" {
    printf '%s\n' '~/org/clients/acme/team/journal' > "${GUARD_CONFIG_DIR}/handoff.txt"
    meetings "${H}/org/clients/acme/team/journal"
    mkdir -p "${H}/org/clients/acme/team"
    call Read "$(jq -n --arg f "${H}/org/clients/q7/received/notes.md" '{file_path: $f}')"
    passed
    write "${NEW}/控え.md" "${PREVIOUS}"
    passed || { echo "${output}"; return 1; }
    write "${NEW}/控え.md" "- 参考: [資料](../../../../q7/received/${OTHER_FILE})"
    denied || { echo "a file out of the area passed: ${output}"; return 1; }
}
