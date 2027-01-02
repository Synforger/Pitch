"""What the words of a `gh` call say, read once: called by gh-guard.sh, which asks it whether the call only
reads, and which files and inputs the call sends beside its words. The entry guard imports it for the first of
the two (only_reads, from send_program_variables.gh_sends), so that both read a call the same way.

    call_words.py <gh argument>...

Prints pairs of NUL-ended strings, a key and its value:

    command  the command (`pr`, `api`), "" for a bare `gh`
    read     the call sends nothing
    stored   the call puts a value into a repository's secret store
    stdin    what the call takes from the standard input is sent
    piped    the same, where the standard input is no terminal: gh asks for the value at one
    file     a path the call may send the contents of (one pair each; the caller passes over what is no file)
    end      the last pair: without it the reading is not whole

Options are read as gh's parser (pflag) reads them: `--name=value`, `--name value`, `-Xvalue`, `-X=value`,
`-X value`, and short letters run together, the first that takes a value taking the rest. Which options of
a command take a value comes from the help of gh 2.98.0 (`gh help reference`). Only the commands with an
option that sends a file or the input are listed; any other is read with UNLISTED.

Where the reading could be wrong it errs toward a send: a call is a read only when its command and verb are
surely told -- no option took the word after it before they were (gh and this reader could take that word
differently), and no `-`, `--` or empty word stands among them.
"""

from __future__ import annotations

import sys
from typing import NamedTuple

#: The value options of the commands that send a file or the input: `<letter>:<name>`, or `<name>` alone.
VALUE_OPTIONS = {
    "agent-task create": "b:base a:custom-agent F:from-file",
    "api": "cache F:field H:header hostname input q:jq X:method p:preview f:raw-field t:template",
    "discussion comment": "b:body F:body-file",
    "discussion create": "b:body F:body-file c:category l:label t:title",
    "discussion edit": "add-label b:body F:body-file c:category remove-label t:title",
    "gist create": "d:desc f:filename",
    "gist edit": "a:add d:desc f:filename r:remove",
    "issue comment": "b:body F:body-file",
    "issue create": "a:assignee blocked-by blocking b:body F:body-file l:label m:milestone parent p:project "
                    "recover T:template t:title type",
    "issue edit": "add-assignee add-blocked-by add-blocking add-label add-project add-sub-issue b:body "
                  "F:body-file m:milestone parent remove-assignee remove-blocked-by remove-blocking remove-label "
                  "remove-project remove-sub-issue t:title type",
    "pr comment": "b:body F:body-file",
    "pr create": "a:assignee B:base b:body F:body-file H:head l:label m:milestone p:project recover "
                 "r:reviewer T:template t:title",
    "pr edit": "add-assignee add-label add-project add-reviewer B:base b:body F:body-file m:milestone "
               "remove-assignee remove-label remove-project remove-reviewer t:title",
    "pr merge": "A:author-email b:body F:body-file match-head-commit t:subject",
    "pr revert": "b:body F:body-file t:title",
    "pr review": "b:body F:body-file",
    "release create": "discussion-category n:notes F:notes-file notes-start-tag target t:title",
    "release edit": "discussion-category n:notes F:notes-file tag target t:title",
    "secret set": "a:app b:body e:env f:env-file o:org r:repos v:visibility",
    "variable set": "b:body e:env f:env-file o:org r:repos v:visibility",
    "workflow run": "F:field f:raw-field r:ref",
}
#: A command that is not listed (a new one, an alias, an extension): the letters that name a file or a
#: field elsewhere, and their long names.
UNLISTED = "F:body-file T:template f:raw-field body-file notes-file template input field"
#: The option every command that works on a repository takes.
EVERYWHERE = "R:repo repo"
#: Options whose value names a file the call sends (`-`: the standard input).
FILE_OPTIONS = frozenset({"add", "body-file", "env-file", "from-file", "input", "notes-file", "recover", "template"})
#: Options that give a field: `key=@path` of a typed one sends the file at `path`.
FIELD_OPTIONS = frozenset({"field", "raw-field"})
#: The field option that reads `@-` from the standard input (a raw field sends those two characters).
TYPED_FIELD = "field"
#: The options of `gh api` that make it more than a GET, and how each is written.
API_SEND_OPTIONS = frozenset({"method", "raw-field", "field", "input"})
API_SEND_SHORT = ("-X", "-f", "-F")
API_SEND_LONG = frozenset({"--method", "--raw-field", "--field", "--input"})
#: The options that take no value before any command is named.
ROOT_FLAGS = frozenset({"-h", "--help", "--version"})
#: Verbs that send nothing; every other, one this file has never heard of among them, sends.
READ_VERBS = frozenset({"view", "list", "status", "checks", "diff", "download", "clone", "watch", "token", "show"})
#: Commands that are read whole by their first word.
ONE_WORD = frozenset({"api", "search"})


class Call(NamedTuple):
    command: str
    verb: str
    #: The command and its verb are not surely told: an option took the word after it before they were, or
    #: `-`, `--` or an empty word stands among them.
    apart: bool


def command_of(args: list[str]) -> Call:
    """The command and verb of a call, found as gh finds them: before they are told, an option with no `=`
    and no joined value takes the word after it."""
    words: list[str] = []
    apart = False
    at = 0
    while at < len(args) and len(words) < (1 if words[:1] and words[0] in ONE_WORD else 2):
        word = args[at]
        at += 1
        if word in ("-", "--", ""):
            apart = True        # gh and this reader may part here: what the call does is not surely told
            break
        if not word.startswith("-"):
            words.append(word)
        elif word not in ROOT_FLAGS and "=" not in word and (word.startswith("--") or len(word) == 2):
            apart = apart or at < len(args)
            at += 1
    command = words[0] if words else ""
    verb = words[1] if len(words) > 1 else ""
    return Call(command, verb, apart)


def options_of(args: list[str], listed: str) -> list[tuple[str, str]]:
    """(name, value) of every option of `args` that takes a value, and of every other with the value "". A
    letter or a name `listed` does not hold is read as one that takes none, save the long names of the file
    and field options, which take a value with any command."""
    letters: dict[str, str] = {}
    names: set[str] = set(FILE_OPTIONS | FIELD_OPTIONS)
    for item in f"{EVERYWHERE} {listed}".split():
        letter, _, name = item.rpartition(":")
        names.add(name)
        if letter:
            letters[letter] = name
    found: list[tuple[str, str]] = []
    at = 0
    while at < len(args):
        word = args[at]
        at += 1
        if word == "--":
            break
        if word.startswith("--"):
            name, joined, value = word[2:].partition("=")
            if name in names and not joined and at < len(args):
                value = args[at]
                at += 1
            found.append((name, value))
        elif word.startswith("-") and word != "-":
            for place, letter in enumerate(word[1:], 1):
                if letter not in letters:
                    found.append((letter, ""))
                    continue
                value = word[place + 1:].removeprefix("=")
                if place == len(word) - 1 and at < len(args):
                    value = args[at]
                    at += 1
                found.append((letters[letter], value))
                break
    return found


def only_reads(args: list[str], read_verbs: frozenset[str] = READ_VERBS) -> bool:
    """Whether the call `args` surely sends nothing: its command and verb are told, and it is a GET of `api`, a
    search, a bare `gh`, or a verb of `read_verbs`."""
    call = command_of(args)
    if call.apart:
        return False
    if call.command != "api":
        return call.command in ("", "search") or call.verb in read_verbs
    # a word that spells a send counts wherever it stands: the table may be behind a newer gh
    return not (any(name in API_SEND_OPTIONS for name, _ in options_of(args, VALUE_OPTIONS["api"]))
                or any(word.startswith(API_SEND_SHORT) or word.split("=", 1)[0] in API_SEND_LONG for word in args))


def sent_beside(call: Call, args: list[str], options: list[tuple[str, str]]) -> tuple[bool, list[str]]:
    """(whether the standard input is sent, the paths whose contents may be)."""
    stdin = False
    files: list[str] = []
    for name, value in options:
        if name in FIELD_OPTIONS:
            stdin = stdin or (name == TYPED_FIELD and (value == "@-" or value.endswith("=@-")))
            value = value.split("=@", 1)[1] if "=@" in value else value.removeprefix("@")
        elif name in FILE_OPTIONS:
            stdin = stdin or (value == "-" and name != "template")
        else:
            continue
        if value and value != "-":
            files.append(value)
    if (call.command, call.verb) == ("workflow", "run") and any(name == "json" for name, _ in options):
        stdin = True        # the inputs of the run, as JSON
    if call.command == "gist":
        # A gist is its files: `gh gist create|edit <file>...` sends their contents.
        stdin = stdin or "-" in args
        files += [word for word in args if not word.startswith("-")]
    return stdin, files


def reading(args: list[str]) -> list[tuple[str, str]]:
    """The pairs this file prints for the call `args`."""
    call = command_of(args)
    listed = VALUE_OPTIONS.get(call.command if call.command in ONE_WORD else f"{call.command} {call.verb}", UNLISTED)
    options = options_of(args, listed)
    found = [("command", call.command)]
    if only_reads(args):
        found.append(("read", ""))
    if (call.command, call.verb) == ("secret", "set") and not call.apart:
        found.append(("stored", ""))
    stdin, files = sent_beside(call, args, options)
    if stdin:
        found.append(("stdin", ""))
    if (call.command, call.verb) == ("variable", "set") \
            and not any(name in ("body", "env-file") and value for name, value in options):
        found.append(("piped", ""))
    found += [("file", path) for path in files]
    found.append(("end", ""))
    return found


def main(args: list[str]) -> int:
    for key, value in reading(args):
        sys.stdout.buffer.write(key.encode() + b"\0" + value.encode("utf-8", "surrogateescape") + b"\0")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
