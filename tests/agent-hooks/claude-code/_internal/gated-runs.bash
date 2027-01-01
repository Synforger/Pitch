# shellcheck shell=bash
# Runs what the hook makes of a command it put the send gate into, with an ssh, scp and rsync that only write down
# what they are handed. For the exit-probes files that meet the gate, loaded after _internal/exit-probes.

# setup_gate — the company machine and the recorders.
setup_gate() { demo_machine; recorders; }

# recorders — the three programs first on PATH, and a `gh` that prints the key. SENT holds what they were handed: the
# words, each in brackets, then the input of ssh and the files of scp.
recorders() {
    SENT="${H}/sent"
    mkdir -p "${H}/bin" "${H}/as-left"
    local tool
    for tool in ssh scp rsync; do
        cat > "${H}/bin/${tool}" <<RECORDER
#!/bin/bash
{ printf '%s' "${tool}"; printf ' [%s]' "\$@"; printf '\n'
  [ "${tool}" = ssh ] && cat
  [ "${tool}" = scp ] && for each in "\$@"; do [ -f "\${each}" ] && cat "\${each}"; done; } >> "${SENT}"
exit "\${RECORDER_ENDS:-0}"
RECORDER
        chmod +x "${H}/bin/${tool}"
    done
    printf '#!/bin/bash\n[ "$1 $2" = "auth token" ] && cat "%s/token"\n' "${KEYS}" > "${H}/bin/gh"
    chmod +x "${H}/bin/gh"
    export PATH="${H}/bin:${PATH}"
}

# at_gate <session> <command line> [shell] — the hook lets the line run with the gate in it, and the line is run; what
# the run printed is in `output`, its exit code in `status`.
at_gate() {
    local line
    rm -f "${SENT}"
    command_from "$1" "$2"
    line="$(jq -er '.hookSpecificOutput | select(.permissionDecision == null) | .updatedInput.command' <<< "${output}")" \
        || { echo "no gate: $2 :: ${output}"; return 1; }
    cd "${REPO}" || return 1
    run "${3:-bash}" -c "${line}" < /dev/null
}

# sent <text> — what the programs were handed holds the text.
sent() { grep -qF -- "$1" "${SENT}" || { echo "not sent: $1 :: $(cat "${SENT}" 2>&1) :: ${output}"; return 1; }; }

# kept — nothing reached a program, and the gate said so.
kept() {
    [ ! -s "${SENT}" ] || { echo "sent: $(cat "${SENT}")"; return 1; }
    [[ "${output}" == *"send-gate: not sent"* ]] || { echo "the gate said nothing: ${output}"; return 1; }
}

# kept_from <session> <command line>... — each is stopped, by the hook or at the gate, and nothing is handed on. One the
# hook lets go is run by bash and by zsh where it is there (or by GATE_SHELLS), each in the folder as the test left it, and the gate must
# have stopped a send in one of them: a line that sends nothing by itself says nothing of the gate.
kept_from() {
    local session="$1" each line shell
    shift
    cp -R "${REPO}/." "${H}/as-left/"
    for each in "$@"; do
        as_left
        command_from "${session}" "${each}"
        denied && continue
        line="$(jq -er '.hookSpecificOutput.updatedInput.command' <<< "${output}")" || { echo "let run: ${each}"; return 1; }
        : > "${H}/printed"
        for shell in ${GATE_SHELLS:-bash zsh}; do
            command -v "${shell}" > /dev/null || continue
            as_left
            rm -f "${SENT}"
            (cd "${REPO}" && "${shell}" -c "${line}" < /dev/null >> "${H}/printed" 2>&1) || true
            if [ -s "${SENT}" ]; then echo "sent by ${shell}: ${each} :: $(cat "${SENT}")"; return 1; fi
        done
        grep -q "send-gate: not sent" "${H}/printed" || { echo "nothing to stop: ${each} :: $(cat "${H}/printed")"; return 1; }
    done
}

# gate_runs <shell> — the line the hook made of the last command is run in the folder it was typed in.
gate_runs() {
    local line
    line="$(jq -er '.hookSpecificOutput.updatedInput.command' <<< "${output}")" || return 1
    rm -f "${SENT}"
    (cd "${REPO}" && "$1" -c "${line}" < /dev/null > "${H}/printed" 2>&1) || true
}

# as_left — the folder the commands are typed in, as it was when kept_from began.
as_left() {
    find "${REPO}" -mindepth 1 -delete
    cp -R "${H}/as-left/." "${REPO}/"
}

# as_typed <session> <command line>... — each passes with the functions of the gate at its head and the typed line behind
# them, its send reaches the program, and it prints, ends and sends as the typed line does by itself.
as_typed() {
    local session="$1" line hooked before
    shift
    for line in "$@"; do
        command_from "${session}" "${line}"
        hooked="$(jq -er '.hookSpecificOutput.updatedInput.command' <<< "${output}")" \
            || { echo "no head: ${line} :: ${output}"; return 1; }
        [[ "${hooked}" = ". /"*"; export BASH_ENV="*"; ${line}" ]] || { echo "rewritten: ${hooked}"; return 1; }
        rm -f "${SENT}"
        cd "${REPO}" && run bash -c "${line}" < /dev/null
        before="${status} ${output} $(cat "${SENT}")"
        rm -f "${SENT}"
        run bash -c "${hooked}" < /dev/null
        [ -s "${SENT}" ] || { echo "not sent: ${line} :: ${output}"; return 1; }
        [ "${status} ${output} $(cat "${SENT}")" = "${before}" ] \
            || { echo "differs: ${line} :: ${before} :: ${status} ${output} $(cat "${SENT}")"; return 1; }
    done
}
