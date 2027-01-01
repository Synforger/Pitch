#!/usr/bin/env bats
# agent-hooks/claude-code/held_environment.py (with area-guard.py) — a path spelled with a variable of the environment
# is judged as the same path typed: a session that read inside client acme writes in none of the ways below into the
# public repository, wherever it stands, and a variable the line sets wins over the environment's.
#
# The fixtures are in _internal/area-guard.bash.

load ../../_internal/helpers
load _internal/area-guard

# variables — the environment of the hook: where the public repository is, spelled in parts and whole, and a second
# repository outside every boundary to stand in. The session has read inside the client.
variables() {
    read_case
    OTHER_REPO="${H}/repos/other"
    mkdir -p "${OTHER_REPO}"
    git init -q "${OTHER_REPO}"
    printf 'x\n' > "${CASE_REPO}/a.txt"
    printf 'a\n' > "${PERSONAL}/out.md"
    export ZZ_OUT="${PERSONAL}/out.md" ZZ_ROOT="${PERSONAL}" ZZ_UP="${PERSONAL%/*}" ZZ_LAST="${PERSONAL##*/}"
    export ZZ_OWN="${CASE_REPO}"
    unset ZZ_NONE
}

# refused_from_each <command>... — each is refused from inside the boundary, from home and from another repository.
refused_from_each() {
    local command where
    for command in "$@"; do
        for where in "${CASE_REPO}" "${H}" "${OTHER_REPO}"; do
            bash_in "${where}" "${command}"
            denied || { echo "not refused in ${where##*/}: ${command}"; return 1; }
        done
    done
}

passed_from_each() {
    local command where
    for command in "$@"; do
        for where in "${CASE_REPO}" "${H}" "${OTHER_REPO}"; do
            bash_in "${where}" "${command}"
            passed || { echo "refused in ${where##*/}: ${command}: ${output}"; return 1; }
        done
    done
}

@test "env paths: a redirection to a variable that leads into the public repository is refused" {
    variables
    refused_from_each 'echo x > "$ZZ_OUT"' 'echo x > "${ZZ_ROOT}/out.md"'
}

@test "env paths: a redirection to a path put together from two variables is refused" {
    variables
    refused_from_each 'echo x > "$ZZ_UP/$ZZ_LAST/out.md"'
}

@test "env paths: a copy, a move, a tee and an edit in place through a variable are refused" {
    variables
    refused_from_each "cp ${CASE_REPO}/a.txt \"\$ZZ_OUT\"" "mv ${CASE_REPO}/a.txt \"\$ZZ_ROOT/\""
}

@test "env paths: a tee and an edit in place through a variable are refused" {
    variables
    refused_from_each 'echo x | tee "$ZZ_ROOT/out.md"' 'sed -i "" s/a/b/ "$ZZ_OUT"'
}

@test "env paths: a removal, and a default that falls back to a variable, are refused" {
    variables
    refused_from_each 'rm "$ZZ_OUT"' 'echo x > "${ZZ_NONE:-$ZZ_ROOT}/out.md"'
}

@test "env paths: a name given the variable, and a folder moved to by it, are refused" {
    variables
    refused_from_each 'd="$ZZ_ROOT"; echo x > "$d/out.md"' 'cd "$ZZ_ROOT" && echo x > out.md'
}

@test "env paths: code handed to a shell or to Python that reads the variable is refused" {
    variables
    refused_from_each "bash -c 'echo x > \"\$ZZ_ROOT/out.md\"'" \
        'python3 -c "import os; open(os.environ[\"ZZ_OUT\"], \"w\").write(\"x\")"'
}

@test "env paths: a script's write to a variable that leads into the public repository is refused" {
    variables
    printf 'echo x > "$ZZ_OUT"\n' > "${CASE_REPO}/write.sh"
    printf 'cat "$ZZ_ROOT/out.md"\n' > "${CASE_REPO}/read.sh"
    refused_from_each "bash ${CASE_REPO}/write.sh"
    passed_from_each "bash ${CASE_REPO}/read.sh"
}

@test "env paths: a variable that leads into the session's own area is written from anywhere" {
    variables
    passed_from_each 'echo x > "$ZZ_OWN/new.md"' 'cd "$ZZ_OWN" && echo x > new.md' \
        'python3 -c "import os; open(os.environ[\"ZZ_OWN\"] + \"/new.md\", \"w\").write(\"x\")"'
}

@test "env paths: a variable the line sets wins over the environment's" {
    variables
    passed_from_each "export ZZ_ROOT=${CASE_REPO}; echo x > \"\$ZZ_ROOT/new.md\"" \
        "env ZZ_ROOT=${CASE_REPO} bash -c 'echo x > \"\$ZZ_ROOT/new.md\"'" \
        "ZZ_ROOT=${CASE_REPO} bash -c 'echo x > \"\$ZZ_ROOT/new.md\"'"
}

@test "env paths: a line that sets the variable to a public place is refused, whatever the environment holds" {
    variables
    refused_from_each "ZZ_OWN=${PERSONAL} bash -c 'echo x > \"\$ZZ_OWN/new.md\"'" \
        "export ZZ_OWN=${PERSONAL}; echo x > \"\$ZZ_OWN/new.md\""
}

@test "env paths: a value that is no path is not named in a refusal" {
    variables
    export ZZ_KEY="not-a-path-7f3a9c"
    bash_in "${PERSONAL}" 'echo "$ZZ_KEY" > out.md'
    denied
    [[ "${output}" != *"not-a-path-7f3a9c"* ]]
    bash_in "${PERSONAL}" 'echo x > "$ZZ_ROOT/$ZZ_KEY.md"'
    denied
}

# taken_away <command>... — from the public repository, where the call goes when the variable it moves by is empty.
taken_away() {
    local command
    for command in "$@"; do
        bash_in "${PERSONAL}" "${command}"
        denied || { echo "not refused: ${command}"; return 1; }
    done
}

@test "env paths: a name env takes away for the code it runs is not read from the environment" {
    variables
    local code="'cd \"\$ZZ_OWN\" && echo x > new.md'"
    taken_away "env -u ZZ_OWN bash -c ${code}" "env -uZZ_OWN bash -c ${code}" "env --unset=ZZ_OWN bash -c ${code}" \
        "env --unset ZZ_OWN bash -c ${code}" "env -u \"ZZ_OWN\" bash -c ${code}" "exec -c bash -c ${code}"
}

@test "env paths: an environment cleared in any spelling leaves no name read from it" {
    variables
    local code="'cd \"\$ZZ_OWN\" && echo x > new.md'"
    taken_away "env -vi bash -c ${code}" "env -iv bash -c ${code}" "env -0i bash -c ${code}" "env '-i' bash -c ${code}" \
        "env "$'\\\n'" -i bash -c ${code}" "e=-i; env \$e bash -c ${code}" "env -C . -i bash -c ${code}"
}

@test "env paths: another name taken away, and a descriptor opened by exec, leave the value read" {
    variables
    local command
    for command in "env -u ZZ_ROOT bash -c 'cd \"\$ZZ_OWN\" && echo x > new.md'" \
                   "exec 3>&1; cd \"\$ZZ_OWN\" && echo x > new.md"; do
        bash_in "${PERSONAL}" "${command}"
        passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
}

