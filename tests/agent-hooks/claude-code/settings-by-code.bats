#!/usr/bin/env bats
# area-guard.py (code_settings_change) and code_writes/python_contents.py — what code writes into the files git reads its
# settings from is judged as what a line writes there.
#
# Nothing here is run: the hook only judges.

load ../../_internal/helpers

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"

setup() {
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    REPO="${H}/repo"
    export HOME="${H}"
    export GUARD_CONFIG_DIR="${H}/.config/guard"
    export GUARD_CORPUS_CACHE="${H}/.cache/guard-corpus"
    export AREA_GUARD_STATE="${H}/state"
    unset GIT_CONFIG_GLOBAL XDG_CONFIG_HOME
    mkdir -p "${GUARD_CONFIG_DIR}" "${AREA_GUARD_STATE}" "${REPO}"
    git init -q "${REPO}"
    # Code that names the settings by the path from the home folder, as most code does.
    P='from pathlib import Path
p = Path.home() / ".gitconfig"'
}

bash_call() {
    local event
    event="$(jq -n --arg command "$1" --arg cwd "${REPO}" \
        '{session_id: "s1", tool_name: "Bash", tool_input: {command: $command}, cwd: $cwd,
          hook_event_name: "PreToolUse", transcript_path: null}')"
    run hook_entry "${HOOK}" <<< "${event}"
}

# python <line of code>... — the command that feeds these lines to Python.
python() { printf "python3 - <<'EOF'\n"; printf '%s\n' "$@"; printf 'EOF'; }

# all_refused <command>... — each is denied; all_pass — each goes through with nothing said.
all_refused() {
    local command
    for command in "$@"; do
        bash_call "${command}"
        [[ "${output}" == *'"deny"'* ]] || { echo "not refused: ${command}: ${output}"; return 1; }
    done
}
all_pass() {
    local command
    for command in "$@"; do
        bash_call "${command}"
        [ "${status}" -eq 0 ] && [ -z "${output}" ] || { echo "not passed: ${command}: ${output}"; return 1; }
    done
}

@test "code that spells a setting that moves a send and writes the operator's settings is refused" {
    all_refused \
        "$(python "$P" 'p.write_text("[credential]\n\thelper = x\n")')" \
        "$(python "$P" 't = p.read_text()' 'p.write_text(t.replace("helper = a", "helper = b"))')" \
        "$(python 'import os' 'open(os.path.expanduser("~/.gitconfig"), "w").write("[core]\n sshCommand = x\n")')" \
        "$(python "$P" 'with p.open("a") as f:' '    f.write("[url \"a\"]\n insteadOf = b\n")')" \
        "$(python "$P" 'import configparser' 'c = configparser.ConfigParser()' 'c["credential"] = {"helper": "x"}' \
            'with p.open("w") as f:' '    c.write(f)')"
}

@test "code that writes the operator's settings with a text it does not spell is refused, and told how to write" {
    all_refused \
        "$(python 'import shutil' 'shutil.copy("/tmp/new", "'"${H}"'/.gitconfig")')" \
        "$(python "$P" 'import os' 'os.replace("/tmp/new", p)')" \
        "$(python "$P" 'p.write_text(Path("/tmp/new").read_text())')" \
        "$(python "$P" 'with p.open("w") as out:' '    for line in open("/tmp/new"):' '        out.write(line)')" \
        "$(python "$P" 'import sys' 'p.write_text(sys.stdin.read())')" \
        "$(python "$P" 'def build():' '    return input()' 'p.write_text(build())')" \
        "$(python "$P" 'import shutil' 'shutil.copy("/tmp/new", "/tmp/t")' 'p.write_text(Path("/tmp/t").read_text())')" \
        "$(python "$P" 'import shutil' 'with open("/tmp/new", "a") as f:' '    f.write("x\n")' \
            'shutil.copy("/tmp/new", p)')" \
        "$(python "$P" 't = p.read_text()' 'old, new = t.split()[0], t.split()[1]' 'p.write_text(t.replace(old, new))')" \
        "$(python "$P" 't = p.read_text()' 'p.write_text(t.replace("!gh auth", "!env gh auth"))')" \
        "$(python 'import subprocess' 'subprocess.run(["cp", "/tmp/new", "'"${H}"'/.gitconfig"])')" \
        "python3 -c 'import sys; open(sys.argv[1], \"w\").write(sys.argv[2])' ~/.gitconfig \"\$V\""
    [[ "${output}" == *'spell what is written in the code'* && "${output}" == *'git config <key> <value>'* ]]
}

@test "a script file that writes the settings is judged as the code of the command, and so is a script it writes" {
    printf 'import shutil\nshutil.copy("/tmp/new", "%s/.gitconfig")\n' "${H}" > "${REPO}/fix.py"
    printf 'from pathlib import Path\nPath.home().joinpath(".config", "git", "config").write_text(input())\n' \
        > "${REPO}/joined.py"
    all_refused "python3 fix.py" "python3 joined.py" \
        "$(printf "cat > %s/w.py <<'E'\nimport shutil\nshutil.move('/tmp/new', '%s/.gitconfig')\nE\npython3 %s/w.py" \
            "${REPO}" "${H}" "${REPO}")" \
        "bash -c 'python3 -c \"import shutil; shutil.copy(\\\"/tmp/new\\\", \\\"${H}/.gitconfig\\\")\"'"
}

@test "code of another language has each of its strings read as the text of a settings file" {
    all_refused \
        "node -e 'const p = process.env.HOME + \"/.gitconfig\"; require(\"fs\").appendFileSync(p, \"[credential]\\n helper = x\\n\")'" \
        "ruby -e 'p = File.expand_path(\"~/.gitconfig\"); File.write(p, \"[core]\\n sshCommand = x\\n\")'"
}

@test "a harmless setting spelled in the code passes, however the file is written back" {
    all_pass \
        "$(python "$P" 'p.write_text("[user]\n\tname = x\n")')" \
        "$(python "$P" 'with p.open("a") as f:' '    f.write("[alias]\n\tst = status\n")')" \
        "$(python "$P" 't = p.read_text()' 'p.write_text(t.replace("name = a", "name = b"))')" \
        "$(python "$P" 't = p.read_text()' 't += "[alias]\n\tco = checkout\n"' 'p.write_text(t)')" \
        "$(python "$P" 'tmp = p.with_suffix(".tmp")' 'tmp.write_text(p.read_text().replace("name = a", "name = b"))' \
            'tmp.replace(p)')" \
        "$(python "$P" 'import shutil' 'Path("/tmp/new").write_text("[user]\n\tname = x\n")' 'shutil.copy("/tmp/new", p)')"
}

@test "a read, a copy kept elsewhere, a throwaway folder and a repository's own settings pass as before" {
    all_pass \
        "$(python "$P" 'print(p.read_text())')" \
        "$(python "$P" 'import shutil' 'shutil.copy(p, "/tmp/gitconfig.bak")')" \
        "$(python "$P" 'Path("/tmp/gitconfig.bak").write_text(p.read_text())')" \
        "$(python 'import subprocess' \
            'subprocess.run(["git", "config", "--file", "'"${H}"'/.gitconfig", "--get", "credential.helper"])')" \
        "d=\$(mktemp -d); python3 -c 'import sys; open(sys.argv[1], \"w\").write(\"[credential]\")' \"\$d/.gitconfig\"" \
        "HOME=\$(mktemp -d) $(python "$P" 'p.write_text(input())')" \
        "$(python 'import shutil' 'shutil.copy("/tmp/new", ".git/config")')" \
        "$(python 'open(".git/config", "a").write("[remote \"o\"]\n url = /tmp/x\n")')" \
        "node -e 'console.log(require(\"fs\").readFileSync(process.env.HOME + \"/.gitconfig\", \"utf8\"))'"
}

@test "a setting that moves a send is found past a newline a line spells as two characters" {
    # A harmless key ahead, whose value must not take in the section and the key behind it.
    local two='[user]\n name=a\n[credential]\n helper=x\n'
    all_refused \
        "printf '${two}' >> ~/.gitconfig" \
        "echo -e '${two}' >> ~/.gitconfig" \
        "echo \$'${two}' >> ~/.gitconfig" \
        "printf '%b' \"${two}\" > ~/.config/git/config" \
        "$(printf "cat >> ~/.gitconfig <<'EOF'\n[user]\n name=a\n[credential]\n helper=x\nEOF")" \
        "printf '${two}' | tee -a ~/.gitconfig" \
        "printf ' a=1\\n sshCommand=x\\n' >> ~/.gitconfig" \
        "printf '[user]\\n name=a\\n[http]\\n proxy=x\\n' >> .git/config"
}

@test "a harmless setting with a newline spelled as two characters, in a line or in a value, passes" {
    all_pass \
        "printf '[user]\\n name=a\\n[alias]\\n st=status\\n' >> ~/.gitconfig" \
        "$(printf "cat >> ~/.gitconfig <<'EOF'\n[alias]\n\thello = \"!printf 'a%sn'\"\nEOF" '\')" \
        "$(printf "cat >> ~/.gitconfig <<'EOF'\n[alias]\n\tshow = \"!printf 'a%snurl=x' y\"\nEOF" '\')" \
        "printf '[remote \"o\"]\\n url = /tmp/x\\n' >> .git/config" \
        "grep -c name ~/.gitconfig | tr '\\n' ' '"
}

@test "a Write that changes a value only past a newline spelled inside it is still a change" {
    local old='[credential]\n\thelper = "!printf '\''a\\n'\''; one"\n'
    printf '%b' "${old}" > "${H}/.gitconfig"
    local event
    event="$(jq -n --arg path "${H}/.gitconfig" --arg content "$(printf '%b' "${old/one/two}")" --arg cwd "${REPO}" \
        '{session_id: "s1", tool_name: "Write", tool_input: {file_path: $path, content: $content}, cwd: $cwd,
          hook_event_name: "PreToolUse", transcript_path: null}')"
    run hook_entry "${HOOK}" <<< "${event}"
    [[ "${output}" == *'"deny"'* && "${output}" == *'credential.helper'* ]] || { echo "not refused: ${output}"; return 1; }
}
