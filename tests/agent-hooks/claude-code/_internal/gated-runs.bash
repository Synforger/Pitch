# shellcheck shell=bash
# Runs what the hook makes of a command it put the send gate into, with an ssh, scp and rsync that only write down
# what they are handed. For exit-probes-gate.bats, loaded after _internal/exit-probes.

# recorders — the three programs first on PATH, and a `gh` that prints the key. SENT holds what they were handed: the
# words, each in brackets, then the input of ssh and the files of scp.
recorders() {
    SENT="${H}/sent"
    mkdir -p "${H}/bin"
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

# kept_from <session> <command line>... — each is stopped, by the hook or at the gate, and nothing is handed on.
kept_from() {
    local session="$1" each line
    shift
    for each in "$@"; do
        rm -f "${SENT}"
        command_from "${session}" "${each}"
        denied && continue
        line="$(jq -er '.hookSpecificOutput.updatedInput.command' <<< "${output}")" || { echo "let run: ${each}"; return 1; }
        (cd "${REPO}" && bash -c "${line}" < /dev/null > "${H}/printed" 2>&1) || true
        if [ -s "${SENT}" ]; then echo "sent: ${each} :: $(cat "${SENT}")"; return 1; fi
    done
}
