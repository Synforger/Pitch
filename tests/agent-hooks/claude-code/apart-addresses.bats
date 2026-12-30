#!/usr/bin/env bats
# agent-hooks/claude-code/apart_addresses.py (through area-guard.py) — an endpoint of this machine that a line
# closes is closed however the call puts its address together: a URL a variable is in, a sum of strings, a host, a
# port and a path handed apart, a request written to a raw socket. What asks for another path, another port or
# another machine goes on as it did.
#
# A throwaway HOME holds the lines: 18766 closes one path, `box.example` is a name a proxy brings to it. No line
# says `* outside`, so what cannot be told of a send passes unless the endpoint is found.

load ../../_internal/helpers
load _internal/verdicts

HOOK="${GUARD_ROOT}/agent-hooks/claude-code/area-guard.py"
DOOR="/pty/s1/send"
REQUEST="POST ${DOOR} HTTP/1.1\\r\\n\\r\\n"

setup() {
    setup_words
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)/home"
    mkdir -p "${H}/work" "${H}/org" "${GUARD_CONFIG_DIR}"
    export HOME="${H}"
    export AREA_GUARD_STATE="${H}/state"
    printf 'company ~/org\n' > "${GUARD_CONFIG_DIR}/areas.txt"
    printf 'local:18766/pty/* block\n' > "${GUARD_CONFIG_DIR}/destinations.txt"
    printf 'box.example 8775 18766\nbox.example 443 18766\n' > "${GUARD_CONFIG_DIR}/local-names.txt"
}

closed() { denied && [[ "${output}" == *"is blocked for sending and reading"* ]]; }
passed() { [ "${status}" -eq 0 ] && [ -z "${output}" ]; }

# judged <closed|passed> <command>... — the hook on each command at once, each a call of its own.
judged() {
    local want="$1" n=0 command waited=() out="${BATS_TEST_TMPDIR}/answers"
    shift
    mkdir -p "${out}"
    for command in "$@"; do
        n=$((n + 1))
        jq -n --arg c "${command}" --arg d "${H}/work" \
            '{session_id: "s1", tool_name: "Bash", tool_input: {command: $c}, cwd: $d, hook_event_name: "PreToolUse"}' \
            > "${out}/${n}.event"
        hook_entry "${HOOK}" < "${out}/${n}.event" > "${out}/${n}.answer" &
        waited+=($!)
    done
    for n in "${waited[@]}"; do wait "${n}" || return 1; done
    n=0
    for command in "$@"; do
        n=$((n + 1))
        output="$(cat "${out}/${n}.answer")" status=0
        "${want}" || { echo "not ${want}: ${command}"; echo "${output}"; return 1; }
    done
}

# on_each_host <closed|passed> <command with HOST and PORT>... — by the loopback host, and by the proxy's name.
on_each_host() {
    local want="$1" command commands=()
    shift
    for command in "$@"; do
        for end in 127.0.0.1:18766 localhost:18766 box.example:8775; do
            commands+=("$(sed -e "s/HOST/${end%:*}/g" -e "s/PORT/${end#*:}/g" <<< "${command}")")
        done
    done
    judged "${want}" "${commands[@]}"
}

@test "apart addresses: a URL a variable is in" {
    on_each_host closed "P='${DOOR}'; curl -s -d x \"http://HOST:PORT\$P\"" "B=http://HOST:PORT; curl -s -d x \"\$B${DOOR}\"" \
        "B=http://HOST:PORT; P=${DOOR}; curl -s \"\$B\$P\"" "for p in ${DOOR} /health; do curl -s -d x \"http://HOST:PORT\$p\"; done" \
        "P=${DOOR}; wget -qO- --post-data=x \"http://HOST:PORT\$P\"" "P=${DOOR}; http POST \"http://HOST:PORT\$P\" a=b"
}

@test "apart addresses: code that adds its address up, or hands the host, the port and the path apart" {
    on_each_host closed \
        "python3 -c \"import urllib.request as r; b='http://HOST:PORT'; r.urlopen(b+'${DOOR}', data=b'x')\"" \
        "python3 -c \"import http.client as h; c=h.HTTPConnection('HOST',PORT); c.request('POST','${DOOR}','x')\"" \
        "python3 -c \"import socket; s=socket.create_connection(('HOST',PORT)); s.sendall(b'${REQUEST}')\"" \
        "node -e \"require('http').request({host:'HOST',port:PORT,path:'${DOOR}',method:'POST'}).end('x')\"" \
        "node -e \"const b='http://HOST:PORT'; fetch(b+'${DOOR}',{method:'POST',body:'x'})\""
    judged closed "python3 -c \"import http.client as h; c=h.HTTPSConnection('box.example',timeout=10); c.request('POST','${DOOR}','x')\""
}

@test "apart addresses: a request written to a raw socket" {
    on_each_host closed "printf '${REQUEST}' | nc HOST PORT" "printf '${REQUEST}' | socat - TCP:HOST:PORT" \
        "exec 3<>/dev/tcp/HOST/PORT; printf '${REQUEST}' >&3"
}

@test "apart addresses: another path, another port, another machine and no call at all pass" {
    on_each_host passed "B=http://HOST:PORT; curl -s \"\$B/health\"; grep -n '${DOOR}' notes.txt" \
        "python3 -c \"import http.client as h; c=h.HTTPConnection('HOST',PORT); c.request('GET','/health')\"" \
        "python3 -c \"import http.client as h; c=h.HTTPConnection('HOST',9123); c.request('POST','${DOOR}','x')\"" \
        "node -e \"require('http').get({host:'HOST',port:PORT,path:'/health'})\"" "nc -z HOST PORT && echo ${DOOR}" \
        "python3 -c \"print('HOST', PORT, '${DOOR}')\"" "grep -rn '${DOOR}' .; echo http://HOST:PORT"
    judged passed "P=${DOOR}; curl -s -d x \"https://api.example.com\$P\""
}
