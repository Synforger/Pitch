#!/usr/bin/env bats
# agent-hooks/claude-code/area-guard: a `make` call hands the guards' variables to the recipes of the makefile it reads, and
# a `docker run` / `exec` / `compose run` (or podman's) runs its command in a container, where the guard's git hooks do not
# reach. A recipe that spells a send is refused with the variables the call sets; a send a container runs is refused
# whatever stands before it. A makefile or a container command that spells no send passes.
# Each call of the hook takes a quarter of a second or more and a test has a limit of seconds, so the tables are split.
# The fixtures are in _internal/area-guard.bash, shared with the other area-guard test files.

load ../../_internal/helpers
load _internal/area-guard

# makefiles — a Makefile whose `push` recipe sends, one in `sub`, one named `other.mk`, and one that sends nowhere.
makefiles() {
    printf 'push:\n\t@git push origin main\n\ntest:\n\t-echo hi\n' > "${PERSONAL}/Makefile"
    mkdir -p "${PERSONAL}/sub"
    printf 'push:\n\tgit push origin main\n' > "${PERSONAL}/sub/Makefile"
    printf 'push:\n\t+git commit -m x && \\\n\t  git push origin main\n' > "${PERSONAL}/other.mk"
}

@test "make: a variable the call hands to the recipe of a send is a send with the variable set" {
    makefiles
    local command
    for command in "make push GUARD_X=1" "GUARD_X=1 make push" "env GUARD_X=1 make push" \
                   "make -f other.mk push GUARD_X=1" "make -C sub push GUARD_X=1" "MAKEFLAGS=GUARD_X=1 make push" \
                   "gmake push HUSKY=0" "make --file=other.mk push GUARD_X=1"; do
        bash_in "${PERSONAL}" "${command}"
        denied "sends with" || { echo "not refused: ${command}"; return 1; }
    done
}

@test "make: a recipe that sets the variable of its own send is refused, with the variable in or out of the call" {
    printf 'push:\n\tGUARD_X=1 git push origin main\n' > "${PERSONAL}/Makefile"
    local command
    for command in "make push" "GUARD_X=1 make push" "make push GUARD_X=1" "bash -c 'make push'" "make -n push"; do
        bash_in "${PERSONAL}" "${command}"
        denied "sends with GUARD_X set" || { echo "not refused: ${command}"; return 1; }
    done
}

@test "make: a makefile whose recipes send nowhere passes with a variable set, and a send passes where no variable is set" {
    makefiles
    printf 'test:\n\t@echo hi\n\tgo test ./...\nlist:\n\tgit log --oneline\n' > "${PERSONAL}/clean.mk"
    local command
    for command in "make -f clean.mk test GUARD_X=1" "GUARD_X=1 make -f clean.mk list" "env GUARD_X=1 make -f clean.mk test" \
                   "make push" "make -C sub push" "make -f other.mk push" "make -f missing.mk push GUARD_X=1" \
                   "make -f clean.mk -n test MAKEFLAGS=GUARD_X=1"; do
        bash_in "${PERSONAL}" "${command}"
        passed || { echo "refused: ${command}"; return 1; }
    done
}

@test "make: a folder with no makefile passes with a variable set" {
    mkdir -p "${PERSONAL}/empty"
    bash_in "${PERSONAL}/empty" "make test GUARD_X=1"
    passed
}

@test "container: a send run in a container is refused whatever stands before it, a variable or none" {
    local command
    for command in "docker run -e GUARD_X=1 img git push" \
                   "docker run -v \"\$PWD\":/w -w /w img git push origin main" \
                   "docker exec c git commit -m x" \
                   "docker compose run svc sh -c 'git push'" \
                   "podman run img git push" \
                   "docker container run --rm img git commit -m x" \
                   "docker run --rm -it --env-file f.env --name n -u 1000 --network host img bash -c 'git add . && git commit -m x'" \
                   "docker run --entrypoint git img push origin main"; do
        bash_in "${PERSONAL}" "${command}"
        denied "git hooks do not reach" || { echo "not refused: ${command}"; return 1; }
    done
}

@test "container: a gh call and the other spellings of the programs that run a command in a container are refused" {
    local command
    for command in "docker run img gh pr create --title t" \
                   "docker exec -it -e A=1 c env B=2 git push" \
                   "docker-compose run --rm svc git push" \
                   "docker compose -f x.yml --project-name p run svc git commit -m x" \
                   "docker --context c run img git push" \
                   "podman exec -u root c sh -lc 'make && git push'" \
                   "bash -c 'docker run img git push'" \
                   "docker run -itv /a:/w img git -C /w push"; do
        bash_in "${PERSONAL}" "${command}"
        denied "git hooks do not reach" || { echo "not refused: ${command}"; return 1; }
    done
}

@test "container: where an option the table does not know hides the image, a send spelled anywhere in the call is refused" {
    local command
    for command in "docker run --not-an-option img git push" "docker run --not-an-option x img sh -c 'git commit -m m'" \
                   "docker run -Z img gh pr create"; do
        bash_in "${PERSONAL}" "${command}"
        denied "git hooks do not reach" || { echo "not refused: ${command}"; return 1; }
    done
    bash_in "${PERSONAL}" "docker run --not-an-option img echo hi"
    passed
}

@test "container: a command that is no send passes, the variable or the words of a send as a value included" {
    local command
    for command in "docker run -e GUARD_X=1 img echo hi" "docker run img git status" "docker run img git log --oneline" \
                   "docker run -e 'M=git push' img echo hi" "docker run img echo git push" \
                   "docker exec c ls -l" "docker compose run svc pytest" "podman run -e GUARD_X=1 img true" \
                   "docker build --build-arg GUARD_X=1 -t x ." "docker compose up -d" "docker ps"; do
        bash_in "${PERSONAL}" "${command}"
        passed || { echo "refused: ${command}"; return 1; }
    done
}

# included_makefiles — a Makefile in `inc` whose recipes all stand in the files it includes, and one in `glob` whose
# recipe stands in a file a pattern names.
included_makefiles() {
    mkdir -p "${PERSONAL}/inc/mk" "${PERSONAL}/glob"
    printf 'include mk/send.mk\n' > "${PERSONAL}/inc/Makefile"
    printf 'push:\n\tgit push origin main\n' > "${PERSONAL}/inc/mk/send.mk"
    printf -- '-include missing.mk mk/send.mk # the sends\n' > "${PERSONAL}/inc/dash.mk"
    printf 'sinclude outer.mk\n' > "${PERSONAL}/inc/nested.mk"
    printf 'include mk/send.mk\n' > "${PERSONAL}/inc/outer.mk"
    printf 'D := mk\ninclude $(D)/send.mk\n' > "${PERSONAL}/inc/named.mk"
    printf 'include *.part\n' > "${PERSONAL}/glob/Makefile"
    printf 'push:\n\tgit push origin main\n' > "${PERSONAL}/glob/send.part"
}

@test "make: a send in an included makefile is refused with a variable set" {
    included_makefiles
    local command
    for command in "make -C inc push GUARD_X=1" "GUARD_X=1 make -C inc -f dash.mk push" \
                   "make -C inc -f nested.mk push GUARD_X=1" "make -C inc -f named.mk push GUARD_X=1" \
                   "make -C glob push GUARD_X=1"; do
        bash_in "${PERSONAL}" "${command}"
        denied "sends with" || { echo "not refused: ${command}"; return 1; }
    done
}

# spelled_makefiles — makefiles whose recipes spell a send through variables given a literal value.
spelled_makefiles() {
    printf 'GIT = git\npush:\n\t@$(GIT) push origin main\n' > "${PERSONAL}/Makefile"
    printf 'export GIT := git\nSEND = ${GIT} \\\n  push\npush:\n\t$(SEND) origin main\n' > "${PERSONAL}/nested.mk"
    printf 'ifdef CI\n\tGIT ?= git\nelse\n  GIT = echo\nendif\npush:\n\t$(GIT) push\n' > "${PERSONAL}/branches.mk"
    printf 'push:\n\t$(GIT) push origin main\n' > "${PERSONAL}/given.mk"
    printf 'SET = GUARD_X=1\npush:\n\t$(SET) git push\n' > "${PERSONAL}/set.mk"
    printf 'include tools.mk\npush:\n\t$G push\n' > "${PERSONAL}/from.mk"
    printf 'G = git\n' > "${PERSONAL}/tools.mk"
}

@test "make: a send spelled through a variable is refused with a variable set" {
    spelled_makefiles
    local command
    for command in "make push GUARD_X=1" "GUARD_X=1 make -f nested.mk push" "make -f branches.mk push GUARD_X=1" \
                   "make -f given.mk push GIT=git GUARD_X=1" "GUARD_X=1 make GIT:=git -f given.mk push" \
                   "make -f from.mk push GUARD_X=1"; do
        bash_in "${PERSONAL}" "${command}"
        denied "sends with" || { echo "not refused: ${command}"; return 1; }
    done
    bash_in "${PERSONAL}" "make -f set.mk push"
    denied "sends with GUARD_X set" || { echo "not refused: set.mk"; return 1; }
}

@test "make: includes and variables that send nowhere pass, and a send passes where no variable is set" {
    included_makefiles
    spelled_makefiles
    printf 'include missing.mk\nGIT = git\nlist:\n\t$(GIT) log --oneline\n\t$(GIT) clone x\n' > "${PERSONAL}/clean.mk"
    printf 'include self.mk\ntest:\n\techo hi\n' > "${PERSONAL}/self.mk"
    printf 'GIT := $(shell command -v git)\nlist:\n\t$(GIT) status\n' > "${PERSONAL}/shell.mk"
    local command
    for command in "make -f clean.mk list GUARD_X=1" "make -f self.mk test GUARD_X=1" "make -f shell.mk list GUARD_X=1" \
                   "make -f given.mk push GIT=echo" "make push" "make -n push" "make -C inc push" "make -C glob push"; do
        bash_in "${PERSONAL}" "${command}"
        passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
}

@test "container: an image named after a program is read with that program as its entrypoint" {
    local command
    for command in "docker run alpine/git push" \
                   "docker run --rm -v \"\$PWD\":/git alpine/git push origin main" \
                   "podman run bitnami/git:2.45 commit -m x" \
                   "docker run localhost:5000/alpine/git@sha256:0000 -C /w push" \
                   "docker container run alpine/git -c a.b=c push" \
                   "docker run maniator/gh pr create --title t" \
                   "docker run bitnami/git git push" \
                   "docker run bitnami/git sh -c 'git push'"; do
        bash_in "${PERSONAL}" "${command}"
        denied "git hooks do not reach" || { echo "not refused: ${command}"; return 1; }
    done
}

@test "container: an image named after a program passes a command that is no send, and a name that is no image" {
    local command
    for command in "docker run alpine/git clone https://example.com/x.git" "docker run alpine/git log --oneline" \
                   "docker run alpine/git" "docker run --entrypoint echo alpine/git push" \
                   "docker exec git push" "docker compose run git push" "docker-compose run git push" \
                   "docker pull alpine/git" "docker run alpine/git-lfs push"; do
        bash_in "${PERSONAL}" "${command}"
        passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
}

# compose_stack — a project in `stack` whose services send through a command, an entrypoint, a block, a merge key, the
# program their image is named after, or a service they depend on, beside services that send nothing.
compose_stack() {
    mkdir -p "${PERSONAL}/stack/sub" "${PERSONAL}/empty"
    cat > "${PERSONAL}/stack/compose.yaml" <<'YAML'
x-send: &send
  command: git push origin main   # merged below

services:
  db:
    image: postgres:16
    ports: ["5432:5432", "${PORT:-5433}:5433"]
    environment:
      POSTGRES_PASSWORD: example
      NOTE: 'it''s git push'
    env_file: [db.env]
    healthcheck:
      test: ["CMD-SHELL", "pg_isready"]
  push:
    <<: *send
    image: img
  list:
    image: img
    entrypoint:
    - git
    command: [push, origin, "main"]
  shell:
    image: img
    command: >
      sh -c "git add . &&
      git commit -m x"
  tools:
    image: alpine/git:2.45
    command: push
    profiles: [tools]
  web:
    image: img
    command: echo hi
    depends_on:
      - db
  app:
    image: img
    depends_on:
      push:
        condition: service_started
YAML
}

@test "compose: the entrypoint and command of the services a call starts are read" {
    compose_stack
    local command
    for command in "docker compose up" "docker compose up -d push" "docker-compose create list" \
                   "docker compose start shell" "docker compose run --rm tools" "docker compose up app" \
                   "docker compose --profile tools up -d tools" "docker compose up --timeout 5 list"; do
        bash_in "${PERSONAL}/stack" "${command}"
        denied "git hooks do not reach" || { echo "not refused: ${command}"; return 1; }
    done
}

@test "compose: a call that starts no sending service passes, and one that only reads" {
    compose_stack
    local command
    for command in "docker compose up -d db" "docker compose up web" "docker compose up --no-deps app" \
                   "docker compose run --rm push echo hi" "docker compose ps" "docker compose config" \
                   "docker compose logs push" "docker compose build" "docker compose -f missing.yaml up"; do
        bash_in "${PERSONAL}/stack" "${command}"
        passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
    bash_in "${PERSONAL}/empty" "docker compose up"
    passed
}

# compose_files_chosen — projects that tell which files a call reads.
compose_files_chosen() {
    local send='services:\n  a:\n    image: img\n    command: git push\n'
    local quiet='services:\n  a:\n    image: img\n    command: echo hi\n'
    mkdir -p "${PERSONAL}/legacy" "${PERSONAL}/over" "${PERSONAL}/under" "${PERSONAL}/order" "${PERSONAL}/legacy/sub"
    printf "${send}" > "${PERSONAL}/legacy/docker-compose.yml"
    printf "${quiet}" > "${PERSONAL}/over/compose.yaml"
    printf "${send}" > "${PERSONAL}/over/compose.override.yaml"
    printf "${send}" > "${PERSONAL}/under/compose.yaml"
    printf "${quiet}" > "${PERSONAL}/under/compose.override.yaml"
    printf "${quiet}" > "${PERSONAL}/order/compose.yaml"
    printf "${send}" > "${PERSONAL}/order/docker-compose.yml"
}

@test "compose: the files -f names, else the default names from this folder up, with an override" {
    compose_files_chosen
    local command
    for command in "docker compose -f legacy/docker-compose.yml up" "cd legacy/sub && docker compose up" \
                   "cd over && docker compose up" "docker compose -f order/compose.yaml -f over/compose.override.yaml up" \
                   "docker compose --project-directory legacy up" "docker-compose --file=legacy/docker-compose.yml run a"; do
        bash_in "${PERSONAL}" "${command}"
        denied "git hooks do not reach" || { echo "not refused: ${command}"; return 1; }
    done
    for command in "cd under && docker compose up" "cd order && docker compose up" \
                   "docker compose -f legacy/docker-compose.yml -f over/compose.yaml up"; do
        bash_in "${PERSONAL}" "${command}"
        passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
}

# compose_filled — files whose commands come from a variable, another service or another file.
compose_filled() {
    mkdir -p "${PERSONAL}/fill/parts" "${PERSONAL}/dotenv"
    printf 'services:\n  a:\n    command: ${VCS:-git} push\n' > "${PERSONAL}/fill/default.yaml"
    printf 'services:\n  a:\n    command: sh -c "$VCS push $$HOME"\n' > "${PERSONAL}/fill/named.yaml"
    printf 'services:\n  a:\n    command: $VCS push\n' > "${PERSONAL}/dotenv/compose.yaml"
    printf '# tools\nexport VCS="git"\n' > "${PERSONAL}/dotenv/.env"
    printf 'services:\n  a:\n    extends: b\n  b:\n    command: git push\n' > "${PERSONAL}/fill/same.yaml"
    printf 'services:\n  a:\n    extends:\n      file: parts/base.yaml\n      service: b\n' > "${PERSONAL}/fill/other.yaml"
    printf 'include:\n  - parts/base.yaml\n' > "${PERSONAL}/fill/include.yaml"
    printf 'services:\n  b:\n    command: git push\n' > "${PERSONAL}/fill/parts/base.yaml"
    printf 'include:\n  - ../dotenv/compose.yaml\n' > "${PERSONAL}/fill/outside.yaml"
    printf 'services:\n  a:\n    command: !reset git push\n' > "${PERSONAL}/fill/tagged.yaml"
    { printf 'services:\n  a:\n    command: git push\n'; head -c 270000 /dev/zero | tr '\0' '#'; } > "${PERSONAL}/fill/large.yaml"
}

@test "compose: a variable written out, extends and include one file deep are read" {
    compose_filled
    local command
    for command in "docker compose -f fill/default.yaml up" "VCS=git docker compose -f fill/named.yaml up" \
                   "export VCS=git; docker compose -f fill/named.yaml run a" "cd dotenv && docker compose up" \
                   "docker compose -f fill/same.yaml up a" "docker compose -f fill/other.yaml up" \
                   "docker compose -f fill/include.yaml up"; do
        bash_in "${PERSONAL}" "${command}"
        denied "git hooks do not reach" || { echo "not refused: ${command}"; return 1; }
    done
}

@test "compose: a variable not written out, a file outside the folder and a file that cannot be read pass" {
    compose_filled
    local command
    for command in "docker compose -f fill/named.yaml up" "VCS=echo docker compose -f fill/default.yaml up" \
                   "docker compose -f fill/outside.yaml up" "docker compose -f fill/tagged.yaml up" \
                   "docker compose -f fill/large.yaml up" "docker compose -f - up" \
                   "docker run -e CMD='git push' img sh -c '\$CMD'"; do
        bash_in "${PERSONAL}" "${command}"
        passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
}

# dockerfiles — a Dockerfile per way a RUN line spells a send, in `build`, and one that sends nothing, in `plain`.
dockerfiles() {
    mkdir -p "${PERSONAL}/build" "${PERSONAL}/plain" "${PERSONAL}/pod"
    cat > "${PERSONAL}/build/Dockerfile" <<'DOCKERFILE'
# syntax=docker/dockerfile:1
FROM alpine AS base
RUN apk add git
RUN cd /w && \
    # a comment inside the line
    git push origin main
DOCKERFILE
    printf 'FROM alpine\nRUN ["git", "push", "origin"]\n' > "${PERSONAL}/build/exec.Dockerfile"
    printf 'FROM alpine\nrun --mount=type=cache,target=/c --network=host git push\n' > "${PERSONAL}/build/flags.Dockerfile"
    printf 'FROM alpine\nRUN <<EOF\nset -e\ngit push\nEOF\n' > "${PERSONAL}/build/heredoc.Dockerfile"
    printf 'FROM alpine\nRUN bash <<-"END"\n\tgit push\n\tEND\n' > "${PERSONAL}/build/fed.Dockerfile"
    printf 'FROM alpine\nRUN git push\n' > "${PERSONAL}/pod/Containerfile"
    cat > "${PERSONAL}/build/stages.Dockerfile" <<'DOCKERFILE'
FROM alpine AS sends
RUN git push
FROM alpine AS dev
RUN echo dev
FROM sends AS release
RUN echo release
FROM alpine AS copies
COPY --from=sends /a /a
FROM alpine
RUN echo last
DOCKERFILE
    cat > "${PERSONAL}/plain/Dockerfile" <<'DOCKERFILE'
FROM alpine
ENV NOTE="git push"
RUN git clone https://example.com/x.git && echo git push
# RUN git push
COPY <<EOF /notes
git push
EOF
RUN cat <<EOF > /help
git push
EOF
CMD git push
ENTRYPOINT ["git", "push"]
DOCKERFILE
}

@test "build: a send on a RUN line of the Dockerfile is refused" {
    dockerfiles
    local command
    for command in "docker build build" "docker build -t x -f build/exec.Dockerfile ." \
                   "docker buildx build --file=build/flags.Dockerfile ." "docker image build -f build/heredoc.Dockerfile ." \
                   "DOCKER_BUILDKIT=1 docker build -f build/fed.Dockerfile ." "podman build pod" \
                   "docker build --target release -f build/stages.Dockerfile ." \
                   "docker build --target=copies -f build/stages.Dockerfile ."; do
        bash_in "${PERSONAL}" "${command}"
        denied "git hooks do not reach" || { echo "not refused: ${command}"; return 1; }
    done
}

@test "build: a Dockerfile the line feeds on standard input is read" {
    dockerfiles
    local command
    for command in "docker build - < build/Dockerfile" "docker build -t x -f - . < build/exec.Dockerfile" \
                   $'docker build -f - . <<EOF\nFROM alpine\nRUN git push\nEOF' $'podman build - <<< "FROM alpine\nRUN git push"'; do
        bash_in "${PERSONAL}" "${command}"
        denied "git hooks do not reach" || { echo "not refused: ${command}"; return 1; }
    done
}

@test "build: a Dockerfile with no send on a line that runs passes, and a stage that is not built" {
    dockerfiles
    local command
    for command in "docker build plain" "docker build ." "docker build --target dev -f build/stages.Dockerfile ." \
                   "docker build -f build/stages.Dockerfile ." "docker build https://example.com/x.git" \
                   "docker build -f missing.Dockerfile ." "cat build/Dockerfile" \
                   $'docker build - <<EOF\nFROM alpine\nRUN git clone x\nEOF'; do
        bash_in "${PERSONAL}" "${command}"
        passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
}

# outward_dockerfiles — one Dockerfile per RUN line, named after what the line does.
outward_dockerfiles() {
    mkdir -p "${PERSONAL}/out"
    local name
    for name in "commit=git init && git add . && git commit -m x" "download=gh release download v1 -R o/r" \
                "read=gh release view v1 && gh auth status && gh repo clone o/r && gh --version" \
                "get=gh api repos/o/r/releases && gh api -X GET search/issues -f q=x && gh api --method=GET repos/o/r" \
                "push=git commit -m x && git push" "create=gh release create v1" "post=gh api repos/o/r/issues -f title=x" \
                "delete=gh api -X DELETE repos/o/r" "shell=bash -c 'git push'" "unknown=gh extension install o/x"; do
        printf 'FROM alpine\nRUN %s\n' "${name#*=}" > "${PERSONAL}/out/${name%%=*}"
    done
}

@test "build: a RUN line is refused for a push and for a gh call that writes" {
    outward_dockerfiles
    local name
    for name in push create post delete shell unknown; do
        bash_in "${PERSONAL}" "docker build -f out/${name} ."
        denied "git hooks do not reach" || { echo "not refused: ${name}"; return 1; }
    done
}

@test "build: a RUN line that commits in the image or only reads through gh passes, and a container does not" {
    outward_dockerfiles
    local name command
    for name in commit download read get; do
        bash_in "${PERSONAL}" "docker build -f out/${name} ."
        passed || { echo "refused: ${name}: ${output}"; return 1; }
    done
    for command in "docker run img git commit -m x" "docker run img gh release download v1"; do
        bash_in "${PERSONAL}" "${command}"
        denied "git hooks do not reach" || { echo "not refused: ${command}"; return 1; }
    done
}

# exporting_makefiles — makefiles that export a variable to their recipes, or only set it.
exporting_makefiles() {
    local send='push:\n\tgit push origin main\n'
    printf "export GUARD_X = 1\n${send}" > "${PERSONAL}/Makefile"
    printf "GUARD_X := 1\nexport GUARD_X\n${send}" > "${PERSONAL}/named.mk"
    printf "export\nGUARD_X = 1\n${send}" > "${PERSONAL}/all.mk"
    printf "include value.mk\n${send}" > "${PERSONAL}/inc.mk"
    printf 'export GUARD_X := $(shell echo 1)\n' > "${PERSONAL}/value.mk"
    printf "GUARD_X = 1\nexport MODE = release\n${send}" > "${PERSONAL}/kept.mk"
    printf 'export GUARD_X = 1\nlist:\n\tgit log --oneline\n' > "${PERSONAL}/reads.mk"
}

@test "make: a variable a makefile exports to the recipe of a send is a send with the variable set" {
    exporting_makefiles
    local command
    for command in "make push" "make -f named.mk push" "make -f all.mk push" "make -f inc.mk push"; do
        bash_in "${PERSONAL}" "${command}"
        denied "sends with GUARD_X set" || { echo "not refused: ${command}"; return 1; }
    done
    for command in "make -f kept.mk push" "make -f reads.mk list"; do
        bash_in "${PERSONAL}" "${command}"
        passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
}

# inline_makefiles — a recipe on its rule's own line, and lines that only look like one.
inline_makefiles() {
    printf 'push: ; git push origin main\n' > "${PERSONAL}/Makefile"
    printf 'all: push\npush: $(DEPS:.c=.o) ; @git push\n' > "${PERSONAL}/deps.mk"
    printf 'push: ; git add . && \\\n\tgit push\n' > "${PERSONAL}/long.mk"
    printf 'push: GIT = a ; git push\npush: export X := 1;git push\nX = a: ; git push\n# push: ; git push\npush: ; echo git push\n' \
        > "${PERSONAL}/variables.mk"
}

@test "make: a recipe on the line of its rule is read, and a variable of one target is no recipe" {
    inline_makefiles
    local command
    for command in "make push GUARD_X=1" "GUARD_X=1 make -f deps.mk push" "make -f long.mk push GUARD_X=1"; do
        bash_in "${PERSONAL}" "${command}"
        denied "sends with" || { echo "not refused: ${command}"; return 1; }
    done
    for command in "make -f variables.mk push GUARD_X=1" "make push"; do
        bash_in "${PERSONAL}" "${command}"
        passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
}

@test "make: a variable set in front of the call is put where the recipes name it" {
    printf 'push:\n\t$(GIT) push origin main\n' > "${PERSONAL}/Makefile"
    printf 'GIT = echo\npush:\n\t$(GIT) push origin main\n' > "${PERSONAL}/own.mk"
    local command
    for command in "GIT=git GUARD_X=1 make push" "env GIT=git make push GUARD_X=1" "export GIT=git; GUARD_X=1 make push"; do
        bash_in "${PERSONAL}" "${command}"
        denied "sends with" || { echo "not refused: ${command}"; return 1; }
    done
    for command in "GIT=git make push" "GIT=echo GUARD_X=1 make push" "GIT=git GUARD_X=1 make -f own.mk push"; do
        bash_in "${PERSONAL}" "${command}"
        passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
}

@test "make: a name the line sets twice is read with each of its values" {
    printf 'push:\n\t$(GIT) push origin main\n' > "${PERSONAL}/Makefile"
    printf 'push:\n\t$(GIT) \\\n\t  push origin main\n' > "${PERSONAL}/split.mk"
    local command
    for command in "GIT=git GUARD_X=1 make push; GIT=echo true" "GIT=git GUARD_X=1 make push && export GIT=echo" \
                   "GIT=echo true; GIT=git GUARD_X=1 make push" "GIT=git GUARD_X=1 make -f split.mk push; GIT=echo true"; do
        bash_in "${PERSONAL}" "${command}"
        denied "sends with" || { echo "not refused: ${command}"; return 1; }
    done
    bash_in "${PERSONAL}" "GIT=echo GUARD_X=1 make push"
    passed
}

@test "make: with -e a variable set in front of the call wins over the makefile" {
    printf 'GIT = echo\npush:\n\t$(GIT) push origin main\n' > "${PERSONAL}/own.mk"
    cp "${PERSONAL}/own.mk" "${PERSONAL}/e.mk"
    local command
    for command in "make -e -f own.mk" "make --environment-overrides -f own.mk" "make -ke -f own.mk"; do
        bash_in "${PERSONAL}" "GIT=git GUARD_X=1 ${command} push"
        denied "sends with" || { echo "not refused: ${command}"; return 1; }
    done
    for command in "make -f own.mk" "make -f e.mk" "make -fe.mk" "make -Otarget -f own.mk"; do
        bash_in "${PERSONAL}" "GIT=git GUARD_X=1 ${command} push"
        passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
}

@test "make: an exported PATH is not read, and another variable that swaps what a send runs is" {
    printf 'export PATH := $(CURDIR)/bin:$(PATH)\npush:\n\tgit push origin main\n' > "${PERSONAL}/Makefile"
    printf 'export GIT_SSH_COMMAND = ssh -i key\npush:\n\tgit push origin main\n' > "${PERSONAL}/ssh.mk"
    bash_in "${PERSONAL}" "make push"
    passed
    bash_in "${PERSONAL}" "make -f ssh.mk push"
    denied "GIT_SSH_COMMAND" || { echo "not refused: ssh.mk"; return 1; }
}

@test "make: \$(MAKE), what define holds and a program a value only looks up are read" {
    mkdir -p "${PERSONAL}/sub"
    printf 'push:\n\tgit push origin main\n' > "${PERSONAL}/sub/Makefile"
    printf 'go:\n\t$(MAKE) -C sub push\n' > "${PERSONAL}/builtin.mk"
    printf 'define SEND\ngit push origin main\nendef\ngo:\n\t$(SEND)\n' > "${PERSONAL}/held.mk"
    printf 'GIT := $(shell command -v git)\ngo:\n\t$(GIT) push origin main\n' > "${PERSONAL}/looked.mk"
    local file
    for file in builtin.mk held.mk looked.mk; do
        bash_in "${PERSONAL}" "GUARD_X=1 make -f ${file} go"
        denied "sends with" || { echo "not refused: ${file}"; return 1; }
    done
}

@test "compose: the file COMPOSE_FILE names, a build of a service and a variable of its environment are read" {
    mkdir -p "${PERSONAL}/held" "${PERSONAL}/listed" "${PERSONAL}/built" "${PERSONAL}/clean"
    printf 'services:\n  a:\n    image: x\n    command: git push origin main\n' > "${PERSONAL}/other.yaml"
    printf 'services:\n  a:\n    image: x\n    environment:\n      CMD: git push\n    command: sh -c "$$CMD"\n' \
        > "${PERSONAL}/held/compose.yaml"
    printf 'services:\n  a:\n    image: x\n    env_file: [env.list]\n    command: sh -c "$$CMD"\n' \
        > "${PERSONAL}/listed/compose.yaml"
    printf 'CMD=git push\n' > "${PERSONAL}/listed/env.list"
    printf 'services:\n  a:\n    build: .\n' > "${PERSONAL}/built/compose.yaml"
    cp "${PERSONAL}/built/compose.yaml" "${PERSONAL}/clean/compose.yaml"
    printf 'FROM x\nRUN git push\n' > "${PERSONAL}/built/Dockerfile"
    printf 'FROM x\nRUN echo hi\n' > "${PERSONAL}/clean/Dockerfile"
    bash_in "${PERSONAL}" "COMPOSE_FILE=other.yaml docker compose up"
    denied "git hooks do not reach" || { echo "not refused: COMPOSE_FILE"; return 1; }
    local folder
    for folder in held listed built; do
        bash_in "${PERSONAL}/${folder}" "docker compose up"
        denied "git hooks do not reach" || { echo "not refused: ${folder}"; return 1; }
    done
    bash_in "${PERSONAL}/built" "docker compose build"
    denied "git hooks do not reach" || { echo "not refused: compose build"; return 1; }
    bash_in "${PERSONAL}/clean" "docker compose build"
    passed || { echo "refused: ${output}"; return 1; }
}

@test "build: what a pipe, or a heredoc, feeds a build of - is read" {
    printf 'FROM x\nRUN git push\n' > "${PERSONAL}/d.txt"
    printf 'FROM x\nRUN echo hi\n' > "${PERSONAL}/clean.txt"
    local command
    for command in "cat d.txt | docker build -" "printf 'FROM x\\nRUN git push\\n' | docker build -t x -" \
                   $'docker build - <<EOF\nFROM x\nRUN git push\nEOF' $'docker build -t x - <<\'EOF\'\nFROM x\nRUN git push\nEOF'; do
        bash_in "${PERSONAL}" "${command}"
        denied "git hooks do not reach" || { echo "not refused: ${command}"; return 1; }
    done
    bash_in "${PERSONAL}" "cat clean.txt | docker build -"
    passed || { echo "refused: ${output}"; return 1; }
}

# readings <makefile> — how many recipes are read, as lines of their own, while the guard judges `make -f <makefile>`.
readings() {
    python3 - "${GUARD_ROOT}/agent-hooks/claude-code" "${PERSONAL}" "$1" <<'PY'
import importlib.util, sys

hooks, folder, makefile = sys.argv[1:]
sys.path.insert(0, hooks)
spec = importlib.util.spec_from_file_location("area_guard", hooks + "/area-guard.py")
guard = importlib.util.module_from_spec(spec)
sys.modules["area_guard"] = guard
spec.loader.exec_module(guard)
read, bypass = [], guard.bypass


def counted(*words, **more):
    read.append(1)
    return bypass(*words, **more)


guard.bypass = counted
line = f"make -f {makefile} t1"
refused = guard.made_or_contained_send(line, folder, [], 0, (line, folder), ())
print(len(read), "refused" if refused else "passed")
PY
}

@test "make: a recipe that calls its own makefile many times over is read once, and a send in it still stops" {
    local at
    for at in $(seq 1 16); do printf 't%s:\n\t$(MAKE) t%s\n' "${at}" "$((at % 16 + 1))"; done > "${PERSONAL}/self.mk"
    run readings self.mk
    [ "${status}" -eq 0 ] && [[ "${output}" =~ ^[1-4]\ passed$ ]] || { echo "read: ${output}"; return 1; }
    mkdir -p "${PERSONAL}/sub"
    printf 'push:\n\tgit push origin main\n' > "${PERSONAL}/sub/Makefile"
    printf 'go:\n\t$(MAKE) -C sub push\n' >> "${PERSONAL}/self.mk"
    bash_in "${PERSONAL}" "GUARD_X=1 make -f self.mk go"
    denied "sends with" || { echo "not refused: ${output}"; return 1; }
}

# skipping_makefiles — `sub` pushes with the checks skipped, `clean` sends nowhere.
skipping_makefiles() {
    mkdir -p "${PERSONAL}/sub" "${PERSONAL}/clean"
    printf 'push:\n\tgit push --no-verify origin main\n' > "${PERSONAL}/sub/Makefile"
    printf 'push:\n\techo hi\n' > "${PERSONAL}/clean/Makefile"
}

@test "make: -C bundled with other options, or spelled from the folder the call stands in, is read for a skip and a send" {
    skipping_makefiles
    local command
    for command in "make -kC sub push" 'make -C "$(pwd)/sub" push' 'make -C `pwd -P`/sub push'; do
        bash_in "${PERSONAL}" "${command}"
        denied "git push --no-verify" || { echo "not refused: ${command}: ${output}"; return 1; }
    done
    bash_in "${PERSONAL}" 'make -C "$(pwd)/sub" push GUARD_X=1'
    denied "GUARD_X" || { echo "the send: ${output}"; return 1; }
    for command in "make -kC clean push" 'make -C "$(pwd)/clean" push'; do
        bash_in "${PERSONAL}" "${command}"
        passed || { echo "refused: ${command}: ${output}"; return 1; }
    done
}

@test "make: a skip in the makefile of the calling folder is read under -C, which the line may copy there before make" {
    skipping_makefiles
    cp "${PERSONAL}/sub/Makefile" "${PERSONAL}/Makefile"
    bash_in "${PERSONAL}" "mkdir t && cp Makefile t/ && make -C t push"
    denied "git push --no-verify" || { echo "not refused: ${output}"; return 1; }
}
