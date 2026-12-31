#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard: a command that writes a word into an area's repository without a `>` (an extended
# attribute, an archive's entry name) holds that word to the area's word list as written text is. A git message, note, tag
# or config value passes: the words of a commit leave the machine only by a push, which the git hooks judge by the
# destination's words. A hard link and a copy hold the file and no path, so they pass.
# The fixtures are in _internal/area-guard.bash and _internal/agent-words.bash.

load ../../_internal/helpers
load _internal/area-guard
load _internal/agent-words

@test "repository writes: an extended attribute or an archive entry written into an area holds the word it is given" {
    agent_words
    every denied "xattr -w k ${AGENT}/_scratch/x ${C}/notes.md" "xattr -rw k ${AGENT}/_scratch/x ${C}/notes.md" \
        "cd ${C} && xattr -w k ${AGENT}/_scratch/x notes.md" "pax -w -f ${C}/a.pax ${AGENT}/_scratch/in.txt" \
        "pax -wf ${C}/a.pax ${AGENT}/_scratch/in.txt" "cd ${C} && pax -w -f a.pax ${AGENT}/_scratch/in.txt"
}

@test "repository writes: a git message, note, tag, stash or config value passes, as the push that sends it is judged by the git hooks" {
    agent_words
    every passed "git -C ${C} commit --allow-empty -m ${AGENT}/_scratch/x" "git -C ${C} notes add -m ${AGENT}/_scratch/x" \
        "git -C ${C} config x.y ${AGENT}/_scratch/x" "git -C ${C} tag -a v1 -m ${AGENT}/_scratch/x" \
        "git -C ${C} stash push -m ${AGENT}/_scratch/x" "cd ${C} && git commit --allow-empty -m ${AGENT}/_scratch/x" \
        "git -C ${C} commit --allow-empty -m 'plain sentence'"
}

@test "repository writes: what holds no word of the area's list, or only the file a link or a copy carries, passes" {
    agent_words
    every passed "xattr -w k plain ${C}/notes.md" "pax -w -f ${C}/a.pax ${C}/notes.md" \
        "ln ${AGENT}/_scratch/in.txt ${C}/doc.txt" "link ${AGENT}/_scratch/in.txt ${C}/doc.txt" \
        "cp ${AGENT}/_scratch/in.txt ${C}/doc.txt" "cp -l ${AGENT}/_scratch/in.txt ${C}/doc.txt"
}

@test "repository writes: a call that only reads an attribute or an archive writes none of the words it is handed" {
    agent_words
    every passed "xattr -p k ${C}/notes.md" "xattr -l ${C}/notes.md" "pax -r -f ${AGENT}/_scratch/in.pax"
}

@test "repository writes: a call that opens an archive writes the archive's own name at most, unless the line keeps what it prints" {
    agent_words
    every passed "tar -xf ${AGENT}/_scratch/in.tar" "tar xf ${AGENT}/_scratch/in.tar" "tar --extract --file=${AGENT}/_scratch/in.tar" \
        "tar -xf${AGENT}/_scratch/in.tar -C ${C}" "unzip ${AGENT}/_scratch/in.zip" "unzip -d ${C} ${AGENT}/_scratch/in.zip" \
        "7z x ${AGENT}/_scratch/in.7z" "pax -rf ${AGENT}/_scratch/in.pax"
    every denied "tar -xf ${H}/handlename.tar" "tar -xf ${AGENT}/_scratch/in.tar -C ${C}/handlename" \
        "tar -cf ${C}/a.tar ${AGENT}/_scratch/in.txt" "pax -r -f ${AGENT}/_scratch/in.pax -s ,^,handlename/," \
        "tar -xf ${AGENT}/_scratch/in.tar && echo ${AGENT} > ${C}/x.md" "unzip ${H}/handlename.zip" \
        "unzip ${AGENT}/_scratch/in.zip > ${C}/log.txt" "(cd ${C}; unzip ${AGENT}/_scratch/in.zip) > ${C}/log.txt" \
        "tar -xf ${AGENT}/_scratch/in.tar 2> ${C}/log.txt" "unzip ${AGENT}/_scratch/in.zip | tee ${C}/log.txt" \
        "X=\$(unzip ${AGENT}/_scratch/in.zip); echo \"\${X}\" > ${C}/log.txt"
}

@test "repository writes: a folder an archive is opened into, and what script or \$_ takes of the call, are held as written" {
    agent_words
    every denied "7z x handlename/in -o${C}/handlename/in" "unzip handlename/in.zip -d ${C}/handlename/in.zip" \
        "tar -xf handlename/in -C ${C}/handlename/in" "tar -xfhandlename/in -C handlename/in" "unzip -d handlename/in handlename/in" \
        "script -q ${C}/log.txt unzip ${AGENT}/_scratch/in.zip" "/usr/bin/script -q ${C}/log.txt tar -xf ${AGENT}/_scratch/in.tar" \
        "unzip ${AGENT}/_scratch/in.zip && ln -s \$_ ${C}/l" "unzip ${AGENT}/_scratch/in.zip; ln -s \"\${_%.zip}\" ${C}/l"
    every passed "unzip ${AGENT}/_scratch/in.zip -d ${C}/in" "7z x ${AGENT}/_scratch/in.7z -o${C}/in" \
        "unzip ${AGENT}/_scratch/in.zip && bash script.sh" "tar -xf ${AGENT}/_scratch/in.tar && ls \$_x"
}
