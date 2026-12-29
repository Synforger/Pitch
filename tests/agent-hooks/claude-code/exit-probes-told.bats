#!/usr/bin/env bats
# What a send says through a variable the line sets: read as if it were typed where that is certain, refused where it
# is not. The made-up world is in _internal/exit-probes.bash.

load ../../_internal/helpers
load _internal/exit-probes

# script <name> <text> — a shell script in the folder the commands are typed in.
script() { printf '%s\n' "$2" > "${REPO}/$1"; }

@test "told: a variable the line set for certain is read in the command ssh runs there" {
    demo_machine
    each passed read "T=/srv/run; ssh demo \"python \$T/recv.py \$T/x\" < a.cpp" "cd ${REPO} && T=/srv/run && ssh demo \"ls \${T}\"" \
        "T=/srv/run; for f in a.cpp b.cpp; do ssh demo \"cat > \$T/\$f\" < \$f; done" "T=/srv; U=\$T/run; out=\$(ssh demo \"ls \$U\"); echo \$out"
}

@test "told: ... and what it says is judged" {
    demo_machine
    each denied fresh "T='${NAME}'; ssh ${NAMED_HOST} \"echo \$T\"" "T=${KEY}; ssh demo \"echo \$T\"" \
        "T=${KEYS}; cat \$T/token | ssh demo 'cat > n'" "T='${COPY}'; ssh ${NAMED_HOST} \"echo \$T\""
}

@test "told: a variable that may hold something else is not told" {
    demo_machine
    each denied fresh "false && T=x; ssh demo \"echo \$T\"" "ssh demo \"echo \$T\"; T=x" "T=x true; ssh demo \"echo \$T\"" \
        "T=\$(gh auth token); ssh demo \"echo \$T\"" "(T=x); ssh demo \"echo \$T\"" "T=x | cat; ssh demo \"echo \$T\""
}

@test "told: ... nor one that is set again some other way" {
    demo_machine
    each denied fresh "T=x; read T < ${KEYS}/token; ssh demo \"echo \$T\"" "T=x; for T in ${KEYS}/*; do ssh demo \"echo \$T\"; done" \
        "T=x; T+=\$(gh auth token); ssh demo \"echo \$T\"" "T=x; source env.sh; ssh demo \"echo \$T\"" \
        "f() { T=\$(gh auth token); }; T=x; f; ssh demo \"echo \$T\"" "ssh demo \"echo \${T:-x}\"" \
        "T=x; while true; do ssh demo \"echo \$T\"; T=\$(gh auth token); done"
}

@test "told: a file the line writes under a variable is read, and one it writes anew is not read as the disk holds it" {
    demo_machine
    each passed read $'S=sub; cat > $S-y <<\'E\'\nhi\nE\nssh demo \'cat > n\' < $S-y'
    printf 'hi\n' > "${REPO}/y"
    each denied fresh $'S=.; cat > $S/y <<\'E\'\n'"${KEY}"$'\nE\nssh demo \'cat > n\' < $S/y' \
        "S=.; gh auth token > \$S/z; ssh demo 'cat > n' < \$S/z"
}

@test "told: a name the shell reads itself, set by a loop or by hand, leaves nothing told" {
    demo_machine
    each denied fresh "for PATH in ./bin; do cat a.cpp | ssh demo \"cat > \$PATH\"; done" \
        "for PATH in ./bin; do cat a.cpp | ssh demo 'cat > n'; done" "PATH=./bin; cat a.cpp | ssh demo 'cat > n'" \
        "for HOME in ${KEYS}; do ssh demo \"cat > \$HOME\" < ~/token; done"
}

@test "told: a command behind a leading word sets what it sets" {
    demo_machine
    printf 'T=$(cat %s/token)\n' "${KEYS}" > "${REPO}/env.sh"
    each denied fresh "T=x; A=1 source env.sh; ssh demo \"echo \$T\"" "T=x; builtin source env.sh; ssh demo \"echo \$T\"" \
        "T=x; command . ./env.sh; ssh demo \"echo \$T\"" "T=x; builtin eval \"\$C\"; ssh demo \"echo \$T\"" \
        "T=x; command eval \"\$C\"; ssh demo \"echo \$T\"" "T=x; A=1 eval \"\$C\"; ssh demo \"echo \$T\"" \
        "S='source env.sh'; T=x; \$S; ssh demo \"echo \$T\""
}

@test "told: a name set through another word than its own" {
    demo_machine
    each denied fresh "T=x; N=T; read -r \$N < ${KEYS}/token; ssh demo \"echo \$T\"" \
        "T=x; N=T; declare \"\$N=\$(gh auth token)\"; ssh demo \"echo \$T\"" \
        "T=x; N=T; printf -v \"\$N\" %s \"\$(gh auth token)\"; ssh demo \"echo \$T\"" \
        "T=x; printf -vT %s \"\$(gh auth token)\"; ssh demo \"echo \$T\"" \
        "T=x; declare -n R=T; read -r R < ${KEYS}/token; ssh demo \"echo \$T\"" \
        "T=x; N=T; : \${(P)N::=\$(gh auth token)}; ssh demo \"echo \$T\"" \
        "T=x; mapfile -C 'source env.sh' A < a.cpp; ssh demo \"echo \$T\""
}

@test "told: a name the shell writes by itself" {
    demo_machine
    each denied fresh "REPLY=x; read -r < ${KEYS}/token; ssh demo \"echo \$REPLY\"" \
        "MAPFILE=x; mapfile < ${KEYS}/token; ssh demo \"echo \$MAPFILE\"" "_=x; : \"\$(gh auth token)\"; ssh demo \"echo \$_\"" \
        "PWD=.; cd ${KEYS}; cat \$PWD/token | ssh demo 'cat > n'"
}

@test "told: a group or a list that ends in a shell of its own leaves the name as it was" {
    demo_machine
    each denied fresh "T=\$(gh auth token); { T=x; } | cat; ssh demo \"echo \$T\"" "T=\$(gh auth token); { T=x; echo; } | cat; ssh demo \"echo \$T\"" \
        "T=\$(gh auth token); { T=x; } & ssh demo \"echo \$T\"" "T=\$(gh auth token); T=x && true & ssh demo \"echo \$T\"" \
        "T=\$(gh auth token); { T=x; } && true & ssh demo \"echo \$T\"" "T=\$(gh auth token); { { T=x; }; } | cat; ssh demo \"echo \$T\""
}

@test "told: in a loop, what stands after the send runs before it too" {
    demo_machine
    each denied fresh "T=x; while :; do ssh demo \"echo \$T\"; source env.sh; done" "T=x; for i in \$L; do ssh demo \"echo \$T\"; . ./env.sh; done" \
        "T=x; for i in \$L; do ssh demo \"echo \$T\"; eval \"\$C\"; done" \
        "T=x; N=T; while :; do ssh demo \"echo \$T\"; read -r \$N < ${KEYS}/token; done"
}

@test "told: a value for one command, one that is held, and one filled in before the name beside it is set" {
    demo_machine
    each denied fresh "T=x; T=\$(gh auth token) eval 'ssh demo \"echo \$T\"'" \
        "readonly T=\$(gh auth token)"$'\n'"T=x"$'\n'"ssh demo \"echo \$T\"" \
        "T=\$(gh auth token); export T=x U=\$T; ssh demo \"echo \$U\"" "T=x; T=\$(gh auth token) U=\$(ssh demo \"echo \$T\")"
}

@test "told: ... and the plain forms beside them go" {
    demo_machine
    each passed read "{ T=/srv; ssh demo \"ls \$T\"; }" "export T=/srv && ssh demo \"ls \$T\"" "readonly T=/srv; ssh demo \"ls \$T\"" \
        "T=/srv; { U=\$T/run; }; ssh demo \"ls \$U\"" "set -e; T=/srv; printf '%s\n' a; ssh demo \"ls \$T\"" \
        "T=/srv; while read -r l; do ssh -n demo \"ls \$T\"; done < a.cpp" "T=/srv; eval 'ssh demo \"ls \$T\"'"
}

@test "told: a file that is there and that the line writes through a variable is not read as the disk holds it" {
    demo_machine
    each denied fresh "S=b.cpp; cat ${KEYS}/token > \$S; ssh demo 'cat > n' < b.cpp" \
        "S=b.cpp; cat ${KEYS}/token > \$S; cat b.cpp | ssh demo 'cat > n'"
}

@test "told: a script's own variables are read as a line's are, and the words it is handed are not" {
    demo_machine
    script own.sh $'set -euo pipefail\nT=/srv\nssh demo "ls $T"'
    script key.sh "T=${KEY}"$'\nssh demo "echo $T"'
    script handed.sh $'cat "$1" | ssh demo "cat > n"'
    each passed read "bash own.sh"
    each denied fresh "bash key.sh" "bash handed.sh a.cpp" "bash handed.sh ${KEYS}/token"
}

@test "told: a command no plain word names leaves nothing told" {
    demo_machine
    each denied fresh "T=x; time -p source env.sh; ssh demo \"echo \$T\"" "T=x; {source,./env.sh}; ssh demo \"echo \$T\"" \
        "T=x; \$'source' env.sh; ssh demo \"echo \$T\"" "T=x; A=\${ source ./env.sh; }; ssh demo \"echo \$T\"" \
        "T=x; A=\${| source ./env.sh; }; ssh demo \"echo \$T\"" "T=x; V=\$(cat list); builtin export A=\$V; ssh demo \"echo \$T\"" \
        "T=x; E=export; \$E A=\$V; ssh demo \"echo \$T\""
}

@test "told: a quoted word is no assignment and opens no group, and one that may not have run sets nothing" {
    demo_machine
    each denied fresh "T=\$(gh auth token); 'T=x'; ssh demo \"echo \$T\"" "T=\$(gh auth token); '{' T=x; ssh demo \"echo \$T\"" \
        "T=\$(gh auth token); { T=x; } < missing; ssh demo \"echo \$T\"" "T=\$(gh auth token); T=x > no/f; ssh demo \"echo \$T\""
}

@test "told: a send in the condition of a loop, and a loop or a read that sets the name beside another" {
    demo_machine
    each denied fresh "T=x; while ssh demo \"echo \$T\"; do source env.sh; done" "T=x; until ! ssh demo \"echo \$T\"; do T=\$(gh auth token); done" \
        "T=x; for U T in \$L; do :; done; ssh demo \"echo \$T\"" "T=x; read {S..U} < ${KEYS}/token; ssh demo \"echo \$T\"" \
        "T=x; getln T; ssh demo \"echo \$T\""
    each passed read "T=/srv; while ! ssh demo \"ls \$T\"; do sleep 1; done" "T=/srv; for i in 1 2 3; do ssh demo \"ls \$T\" && break; sleep 1; done"
}
