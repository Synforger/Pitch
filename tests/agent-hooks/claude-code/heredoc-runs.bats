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

@test "heredoc-runs: a body kept in a variable is read as code where the line runs a word it does not spell" {
    local body="${TEXT}"
    starts_refused s1 $'v=$(cat <<E\n'"${body}"$'\n); eval "$v"' $'v="$(cat <<E\n'"${body}"$'\n)"; bash -c "$v"' \
        $'v=$(cat <<E\n'"${body}"$'\n); echo "$v" | bash' $'v=$(cat <<E\n'"${body}"$'\n); bash <<< "$v"' \
        $'read -r cmd <<E\n'"${RUN}"$'\nE\n$cmd' $'read -r -d \'\' s <<E\n'"${body}"$'\neval "$s"' \
        $'while read -r line; do eval "$line"; done <<E\n'"${body}" $'cat <<E | while read -r l; do eval "$l"; done\n'"${body}" \
        $'mapfile -t a <<E\n'"${body}"$'\nfor l in "${a[@]}"; do eval "$l"; done' \
        $'a=($(cat <<E\n'"${RUN}"$'\nE\n)); "${a[@]}"' $'$BASH <<E\n'"${body}" $'cat <<E | $SHELL\n'"${body}" \
        $'run() { "$@"; }; run bash <<E\n'"${body}"
}

@test "heredoc-runs: a body kept in a variable stays text where the line runs only words it spells" {
    local body="${TEXT}"
    runs_free s1 $'body=$(cat <<\'E\'\n'"${body}"$'\n); gh pr create --title t --body "$body"' \
        $'read -r -d \'\' body <<\'E\'\n'"${body}"$'\necho "$body"' \
        $'body=$(cat <<\'E\'\n'"${body}"$'\n); "$GH" pr view "$body"' \
        $'body=$(cat <<\'E\'\n'"${body}"$'\n); eval "$(brew shellenv)"; echo "$body"' \
        $'mapfile -t a <<E\n'"${body}"$'\nprintf \'%s\\n\' "${a[@]}"' \
        $'while read -r l; do echo "$l"; done <<E\n'"${body}" $'cat <<E | grep x\n'"${body}"$'\neval "$SOMETHING"' \
        $'trap \'rm -rf "${T}"\' EXIT\nwhile read -r l; do echo "$l"; done <<E\n'"${body}" \
        $'check() { "$@"; }\nwhile read -r l; do check echo "$l"; done <<E\n'"${body}" \
        $'check() { "$@"; }\ncheck a bash x.sh\ncheck b grep x <<E\n'"${body}" \
        $'v=$(cat <<E\n'"${body}"$'\n); bash -c \'echo "$1"\' _ "$v"'
}

@test "heredoc-runs: a file the line writes and a later command runs is read as what it runs" {
    local recipes=$'all:\n\t'"${RUN}"$'\nE' body="${TEXT}"
    starts_refused s1 $'cat > Makefile <<E\n'"${recipes}"$'\nmake -s' $'tee Makefile <<E\n'"${recipes}"$'\nmake all' \
        $'mkdir -p d; cat > d/Makefile <<E\n'"${recipes}"$'\nmake -C d' $'cat > x.mk <<E\n'"${recipes}"$'\nmake -f x.mk' \
        $'cat > package.json <<E\n{"scripts": {"x": "'"${RUN}"$'"}}\nE\nnpm run -s x' \
        $'cat > t <<E\n* * * * * '"${RUN}"$'\nE\ncrontab t' $'cat <<E | crontab -\n* * * * * '"${RUN}"$'\nE' \
        $'cat > t <<E\nrun-shell \''"${RUN}"$'\'\nE\ntmux source-file t' $'cat > t.txt <<E\n'"${body}"$'\nat -f t.txt now' \
        $'cat > t <<E\n'"${body}"$'\nssh host < t' $'cat > t.txt <<E\n'"${body}"$'\ncat t.txt | ssh host' \
        $'cat > .git/hooks/pre-commit <<E\n#!/bin/sh\n'"${RUN}"$'\nE\ngit commit -qm x' \
        $'cat > .husky/pre-commit <<E\n'"${RUN}"$'\nE\ngit commit -m x' $'sed s/a/a/ > r.sh <<E\n'"${body}"$'\nbash r.sh' \
        $'cat > t <<E\n'"${recipes}"$'\ncp t Makefile && make' $'f() { make; }\ncat > Makefile <<E\n'"${recipes}"$'\nf'
}

@test "heredoc-runs: a file the line writes and no later command runs stays text" {
    local body="${TEXT}"
    runs_free s1 $'cat > body.md <<\'E\'\n'"${body}"$'\ngh pr create --title t --body-file body.md' \
        $'cat > notes.md <<E\n'"${body}"$'\nmake lint' $'cat > notes.md <<E\n'"${body}"$'\nnpm test' \
        $'cat > notes.md <<E\n'"${body}"$'\ngit commit -q -m x' $'cat > notes.md <<E\n'"${body}"$'\nat -f job.sh now' \
        $'cat > t.txt <<E\n'"${body}"$'\nbash run.sh t.txt' \
        $'cat > .git/hooks/pre-commit <<E\n#!/bin/sh\necho ok\nE\ngit commit -qm x'
}
