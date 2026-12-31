#!/usr/bin/env bash
# The word scan: prints every place where a file holds a word of the word list. Run by the git hooks, the entry
# guard, the send check, the gh shim and the audits, and by hand from a repository.
#
#   anon-scan.sh [--pass-words <file>] [--report-fd <n>]     (see _internal/scan_files.pl; anything else is ignored)
#
# The files:
#   --report-fd given      the ones named on standard input, NUL-separated, so that a name may hold any character;
#                          what the scan says of each is written to the descriptor, by its number from 0
#   ANON_SCAN_PATHS set    the ones it names, one a line. A name that is no file is said, and is an error when it
#                          leaves nothing to read: a caller must not take that for clean.
#   inside a work tree     the tracked files of the folder it is run in, as they lie on the disk
#   anywhere else          every file below the folder, without what git, a package manager or a build put there
#
# The list: ANON_WORDS_FILE, else the repository's `git config guard.wordlist`, else the operator's own
# (_common/guard_places.py master-words), else anon-words.txt beside this script. anon-pattern.sh reads it.
#
# Exit status: 0 nothing found; 1 a word was found, or a file could not be read; 2 the scan could not be made.
# The hits go to standard output, what went wrong to standard error.

set -uo pipefail

HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
COMMON="${HERE}/../../_common"
# shellcheck source=anon-pattern.sh
source "${HERE}/anon-pattern.sh"

complain() { printf 'anon-scan: %s\n' "$*" >&2; }

stop() {
    complain "$*"
    exit 2
}

# word_list — the path of the list to scan for.
word_list() {
    local list="${ANON_WORDS_FILE:-}"
    if [ -z "${list}" ]; then
        list="$(git config --get guard.wordlist 2>/dev/null)"
        # git hands a setting over as it was typed, so the home folder may still be spelled short.
        list="${list/#\~/${HOME}}"
        list="${list/#\$HOME/${HOME}}"
    fi
    if [ -z "${list}" ]; then
        list="$(python3 "${COMMON}/guard_places.py" master-words)"
        [ -f "${list}" ] || list="${HERE}/anon-words.txt"
    fi
    printf '%s\n' "${list}"
}

# holds_no_prose <path> — whether a file is left out by its name.
holds_no_prose() {
    case "${1##*/}" in
        # Files whose work is to name what must not appear.
        anon-words.txt | guards.toml) return 0 ;;
        # Written by a package manager or a minifier.
        *.lock | package-lock.json | *.min.js) return 0 ;;
        # Pictures, pages and compressed bytes, which keep no text as it was typed, and what a compiler wrote.
        *.png | *.jpg | *.jpeg | *.gif | *.pdf | *.gz) return 0 ;;
        *.so | *.dylib | *.dll | *.exe) return 0 ;;
    esac
    return 1
}

files=()
missing=0

# take_named — the files ANON_SCAN_PATHS names.
take_named() {
    local path
    while IFS= read -r path; do
        if [ -z "${path}" ] || holds_no_prose "${path}"; then
            continue
        elif [ -f "${path}" ]; then
            files+=("${path}")
        else
            complain "not a file, not scanned: ${path}"
            missing=$((missing + 1))
        fi
    done <<< "${ANON_SCAN_PATHS}"
}

# take_given — the NUL-separated paths on standard input, each with its number. One left out by its name goes to
# the scan with no path, which answers for it that nothing was found.
given=()
take_given() {
    local path number=0
    while IFS= read -r -d '' path; do
        if holds_no_prose "${path}"; then
            given+=("${number}" "")
        elif [ -f "${path}" ]; then
            files+=("${path}")
            given+=("${number}" "${path}")
        else
            complain "not a file, not scanned: ${path}"
            missing=$((missing + 1))
        fi
        number=$((number + 1))
    done
}

# take_found <file> — the NUL-separated paths in <file>. One that is no file is a submodule, a link to a folder, or
# a tracked file taken away since: there is nothing of it to read.
take_found() {
    local path
    while IFS= read -r -d '' path; do
        if [ -f "${path}" ] && ! holds_no_prose "${path}"; then
            files+=("${path}")
        fi
    done < "$1"
}

# list_folder — the files of the folder, NUL-separated: git quotes a name with a letter outside ASCII otherwise,
# and a quoted name is no file.
list_folder() {
    if [ "$(git rev-parse --is-inside-work-tree 2>/dev/null)" = true ]; then
        git ls-files -z
    else
        find . -type d \( -name .git -o -name node_modules -o -name .venv -o -name venv -o -name __pycache__ \
            -o -name dist -o -name build -o -name target \) -prune -o -type f -print0
    fi
}

passed=()
report=""
while :; do
    case "${1:-}" in
        --pass-words)
            [ -r "${2:-}" ] || stop "--pass-words names no file that can be read: ${2:-}"
            passed=(--pass-words "$2")
            ;;
        --report-fd)
            [[ "${2:-}" =~ ^[0-9]+$ ]] || stop "--report-fd names no descriptor: ${2:-}"
            report="$2"
            ;;
        *) break ;;
    esac
    shift 2
done

list="$(word_list)"
[ -f "${list}" ] || stop "word list not found: ${list}"
ANON_PATTERN="$(build_anon_pattern "${list}")" || stop "the word list holds no word: ${list}"
export ANON_PATTERN

if [ -n "${report}" ]; then
    take_given
elif [ -n "${ANON_SCAN_PATHS:-}" ]; then
    take_named
else
    listing="$(mktemp -t anon-scan.XXXXXX)" || stop "no temporary file could be made"
    trap 'rm -f "${listing}"' EXIT
    list_folder > "${listing}" || stop "the files of $(pwd) could not be listed"
    take_found "${listing}"
fi
if [ "${missing}" -gt 0 ] && [ "${#files[@]}" -eq 0 ]; then
    stop "nothing scanned (${missing} named paths are not files)"
fi

# Run with no file as well: a broken list is told on the first scan, not on the first one that has something to read.
options=(${passed[@]+"${passed[@]}"})
[ -z "${report}" ] || options+=(--report-fd "${report}")
if [ -n "${report}" ]; then
    printf '%s\0' ${given[@]+"${given[@]}"}
else
    printf '%s\0' ${files[@]+"${files[@]}"}
fi | perl "${HERE}/_internal/scan_files.pl" ${options[@]+"${options[@]}"} --stdin0
case "${PIPESTATUS[1]}" in
    0)
        echo "anon-scan: clean"
        ;;
    1)
        printf '\nPersonal identifiers detected. Rewrite the lines named above, or keep the value in a file git ignores.\n'
        python3 "${COMMON}/words_file.py"
        exit 1
        ;;
    *)
        stop "the scan did not finish; word list: ${list}"
        ;;
esac
