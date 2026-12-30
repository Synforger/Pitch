#!/usr/bin/env bats
# agent-hooks/claude-code/heredoc_runs.py and line_flow.py through area-guard.py: a heredoc's body that the line runs
# through another command, a variable or a file is read as the code it runs.
# The fixtures are in _internal/area-guard.bash, shared with the other area-guard test files.
# The body of each command holds a line that starts Claude Code: it is refused where the body is read as code, and
# passes where the body is text.

load ../../_internal/helpers
load _internal/area-guard

RUN='claude -p hi'
TEXT=$'do not run:\nclaude -p hi\nE'

@test "heredoc-runs: a body that reaches a shell through other commands, groups or functions is read as code" {
    local body="${TEXT}"
    starts_refused s1 $'cat <<E | grep -v x | bash\n'"${body}" $'sed s/a/a/ <<E | bash\n'"${body}" \
        $'cat <<E |\n'"${body}"$'\nbash' $'cat <<E | sudo bash -s -- a\n'"${body}" $'cat <<E | grep . | tee log | sh\n'"${body}" \
        $'{ cat <<E\n'"${body}"$'\n} | bash' $'if true; then cat <<E\n'"${body}"$'\nfi | (cd /tmp && bash)' \
        $'f() { cat <<E\n'"${body}"$'\n}; f | bash' $'f() { bash; }; f <<E\n'"${body}" $'cat <<E > >(bash)\n'"${body}" \
        $'tee >(bash) >/dev/null <<E\n'"${body}" $'bash <(grep . <<E\n'"${body}"$'\n)' \
        $'eval "$(grep -v x <<E\n'"${body}"$'\n)"' $'echo "$(cat <<E\n'"${body}"$'\n)" | bash' \
        $'cat <<E | at now\n'"${body}" $'cat <<E | xargs -I{} sh -c \'{}\'\n'"${body}" \
        $'make -s -f - <<E\nall:\n\t'"${RUN}"$'\nE' $'cat <<E | grep -v x | ssh other-mac bash -s\n'"${body}"
}

@test "heredoc-runs: a body that only passes through commands that print it stays text" {
    local body="${TEXT}"
    runs_free s1 $'cat <<E\n'"${body}" $'cat <<E | grep -v x\n'"${body}" $'cat <<E | tee notes.md\n'"${body}" \
        $'sed s/a/b/ <<E > notes.md\n'"${body}" $'git commit -q -F - <<E\n'"${body}" \
        $'git add a && git commit -m "$(cat <<\'E\'\n'"${body}"$'\n)" && git log --oneline | tail -1' \
        $'gh pr create --title t --body "$(cat <<\'E\'\n'"${body}"$'\n)"' \
        $'cat > notes.md <<E\n'"${body}"$'\nbash x.sh' $'cat > notes.md <<E\n'"${body}"$'\necho hi | bash' \
        $'cat <<E | bash -c \'cat > notes\'\n'"${body}" $'cat <<E | kubectl apply -f -\n'"${body}" \
        $'{ cat <<E\n'"${body}"$'\n} | tee notes.md | wc -l' $'f() { cat <<E\n'"${body}"$'\n}; f | grep x' \
        $'cat <<E <<B | grep x\n'"${body}"$'\nb\nB'
}
