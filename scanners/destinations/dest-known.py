#!/usr/bin/env python3
"""What a push sends: the one place that decides it.

Every check of a push judges what this file says goes out, and none of them reads the history on
its own. Checks that each chose their own commits judged one push three ways: after a history
rewrite they stopped it one after another, for the same reason.

  which commits   the ones no remote of the destination holds yet, less the tips this push has
                  already scanned; a push over a tip it does not descend from, or of a whole
                  history, is a rewrite. A new branch also leaves out what another remote holds
                  when a push there is checked against the same areas (corpus-scan --checked):
                  those commits have crossed every boundary this push crosses (a company's
                  history pushed for the first time to another machine of the company). A remote
                  on a machine areas.txt names no folder of is not counted
  of a rewrite    what the destination already holds is left out, compared by content: a rewrite
                  gives every commit a new hash, colleagues' too, and the destination has carried
                  them all along
                    a file          by its blob (the same bytes are already there)
                    a commit text   by the text itself (an annotated tag's too, judged as a commit's)
                    an author       by the address for the identity check, by name and address
                                    for the word scan (a rewrite that changed only the name sends
                                    the new name)
                  What the rewrite made new is checked as before.
  of the authors  a commit whose author, committer, both dates and text are those of a commit a
                  remote declared in the destination's boundary holds is that remote's own: a
                  history cut out of it (`git filter-repo`) numbers every commit anew and keeps
                  these. The tree is not compared (the cut changes it; the word scan and the
                  document scan read what is in it). Only a `repo:` line of destinations.txt
                  declares a boundary: a remote declared `outside` or not at all is not compared.
                  What a remote holds is read from the tips it reports itself (`git ls-remote`),
                  not from the refs under refs/remotes, which a command can write to anything: a
                  number is a digest of its history, so what is reached from a reported tip is
                  the remote's. The remote is asked at the very address its boundary was drawn
                  from, from a folder outside this repository and with only the environment that
                  is listed (KEPT_VARIABLES, the operator's own home): the repository's own
                  settings (`remote.<name>.url`, `url.*.insteadOf`) and the push line's variables
                  (GIT_SSH_COMMAND, GIT_SSH, GIT_EXEC_PATH, GIT_PROXY_COMMAND, *_PROXY, HOME) can
                  send a question for a name somewhere else. A remote that does not answer holds
                  nothing for this.
                  The question is put once per ref of a rewrite, by `kin`, which writes what it found into a
                  file (GUARD_DEST_KIN); every check of the push reads that file and none asks again: the
                  document scan leaves out the lines the original commit adds too, the word scans (patch,
                  messages, authors) and the identity check leave out the matched commits, and the patch and
                  the history leave out the paths the original commit touches too. A push that only goes
                  further asks the same way when a remote besides the destination is declared in the boundary
                  (a history cut out and sent in pieces: `range` and `ranges` say so in a third line,
                  `beside`), and otherwise only when a check refused it, and is then judged once more (`left`
                  says what that leaves out).

pre-push fetches the destination once, for a rewrite only, and hands every check the folder
`build` wrote. An empty folder argument means the destination is known to hold nothing more than
its remote-tracking refs say.

    dest-known.py range <remote> <local sha> <remote sha> [^<tip>...]
                                            "rewritten" or "follows", then the revspec of the
                                            commits that go out; nothing when none do. A third line,
                                            "beside", when a push that only goes further has a remote
                                            of another repository in the destination's boundary
    dest-known.py ranges <remote>           the same for every ref line pre-push reads (on stdin)
                                            together: one revspec of all they send
    dest-known.py build <dir> <ref>...      write what the refs hold into <dir>
    dest-known.py patch <dir> <rev>...      "+++ b/<path>" for every file a commit leaves changed (the
                                            name of a deleted one is not sent) and "+<line>" for every
                                            line it adds to a file whose blob <dir> does not hold, less
                                            what `kin` wrote
    dest-known.py tags <rev>...             the annotated tags the tips of revs are, one a line
    dest-known.py sent <dir> <out> <rev>...
                                            what the word scan of a push reads, each part into a file of the
                                            folder <out>: `patch` (as above), `messages` ("<sha> <subject>\\n<body>"
                                            of the commits whose text <dir> does not hold) and `authors` ("<name>
                                            <<address>> / <name> <<address>>" of the commits whose author or
                                            committer <dir> does not hold). A part that cannot be answered leaves
                                            no file.
    dest-known.py addresses <dir> <destination> <rev>...
                                            the author and committer addresses of the commits no
                                            remote holds, less those <dir> holds and those of
                                            a commit a remote of <destination>'s boundary holds
                                            (<destination>: a remote's name or a URL; the file
                                            GUARD_DEST_KIN names answers that when it is set)
    dest-known.py kin <destination> <rev>...
                                            write, into a new file, a JSON object of every commit
                                            of the revs a remote of <destination>'s boundary holds
                                            under another hash: its sha -> {"lines", "paths", "blobs"}
                                            that remote's commit adds, touches and holds whole
                                            files as; print the file's path
    dest-known.py left <dir> <rev>...       "<commits> <lines> <paths>": the commits of revs the file
                                            GUARD_DEST_KIN names matches, and the added lines and the
                                            paths of them that are left out for it
"""
from __future__ import annotations

import fnmatch
import functools
import hashlib
import importlib.util
import json
import os
import pwd
import re
import subprocess
import sys
import tempfile
import traceback
from collections.abc import Iterable
from contextlib import redirect_stdout
from pathlib import Path
from typing import NamedTuple

ZERO = "0" * 40
CORPUS = Path(__file__).resolve().parents[1] / "corpus" / "corpus-scan.py"
# How long a destination's areas may take to tell (a GitHub repository's visibility is asked once).
CHECKED_TIMEOUT_S = 60
# How long a remote may take to report its tips.
LS_REMOTE_TIMEOUT_S = 30
OBJECTS = "objects.txt"
MESSAGES = "messages.txt"
ADDRESSES = "addresses.txt"
IDENTITIES = "identities.txt"
KIN_VARIABLE = "GUARD_DEST_KIN"


def git(*args: str, stdin: str | None = None) -> str:
    """What git prints. A path with a letter outside ASCII is printed as it is, where git would write `\\343...`: the
    words are looked for in the paths too."""
    return subprocess.run(["git", "-c", "core.quotepath=off", *args], input=stdin, capture_output=True, text=True,
                          errors="replace", check=True).stdout


def one_a_line(shas: Iterable[str]) -> str:
    """The numbers of commits as `git --stdin` reads them. A history has more of them than an argument list holds
    (ARG_MAX), so they never go as arguments."""
    return "".join(f"{sha}\n" for sha in shas)


def is_commit(sha: str) -> bool:
    return subprocess.run(["git", "rev-parse", "--verify", "-q", f"{sha}^{{commit}}"],
                          capture_output=True).returncode == 0


def text_id(text: str) -> str:
    """A commit text as compared: its digest (the scans read it with git's own decoding)."""
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()


def log_rows(fields: str, *revs: str, stdin: str | None = None) -> list[list[str]]:
    """One row per commit of `git log`, a column per git placeholder of `fields` (`%H`, `%B`, ...)."""
    names = fields.split()
    placeholders = "".join(f"%x00{name}" for name in names) + "%x00"
    out = git("log", "--date=raw", f"--format={placeholders}", *revs, stdin=stdin).split("\0")
    width = len(names) + 1
    return [out[i:i + len(names)] for i in range(1, len(out) - len(names), width)]


def commits(*revs: str) -> list[tuple[str, str, str, str, str, str]]:
    """(sha, text, author name, author address, committer name, committer address)."""
    return [tuple(row) for row in log_rows("%H %B %an %ae %cn %ce", *revs)]  # type: ignore[misc]


def stamps(*revs: str, stdin: str | None = None) -> list[tuple[str, str, str, tuple[str, ...]]]:
    """(sha, author address, committer address, who and when and what) of each commit: the last is what
    makes two commits the same one under another hash, the tree apart."""
    return [(sha, ae, ce, (an, ae, ad, cn, ce, cd, text_id(text)))
            for sha, text, an, ae, ad, cn, ce, cd in log_rows("%H %B %an %ae %ad %cn %ce %cd", *revs, stdin=stdin)]


def held(folder: Path | None, name: str) -> set[str]:
    if folder is None:
        return set()
    try:
        return set((folder / name).read_text().split("\n")) - {""}
    except OSError:
        return set()


def checked_by(url: str) -> str | None:
    """The areas a push to `url` is checked against, as corpus-scan --checked prints them, or None
    when that cannot be told (no areas, a time-out, an error)."""
    try:
        r = subprocess.run(["python3", str(CORPUS), "--checked", "--dest", url,
                            "--repo", git("rev-parse", "--show-toplevel").strip()],
                           capture_output=True, text=True, timeout=CHECKED_TIMEOUT_S)
    except (subprocess.TimeoutExpired, OSError, subprocess.CalledProcessError):
        return None
    lines = r.stdout.splitlines()
    return lines[-1] if r.returncode == 0 and lines else None


@functools.lru_cache(maxsize=None)
def same_boundary(remote: str) -> tuple[str, ...]:
    """The other remotes a push to `remote` is checked against the same areas as. What they hold has
    already crossed every boundary this push crosses, so it carries nothing new across one. A remote on a
    machine areas.txt names no folder of is not among them: what it holds may never have been judged (fetched
    from there, or written there).
    `remote` is a remote's name, or the URL itself when the push names one (`git push host:/x.git`)."""
    names = git("remote").split()
    url = {name: git("remote", "get-url", "--push", name).strip() for name in names}
    this = checked_by(url.get(remote, remote))
    if this is None:
        return ()
    return tuple(name for name in names if name != remote and not corpus_scan().on_unnamed_machine(url[name])
                 and checked_by(url[name]) == this)


@functools.lru_cache(maxsize=None)
def corpus_scan():
    """corpus-scan.py as a module (its name is no identifier): it reads the `repo:` lines."""
    spec = importlib.util.spec_from_file_location("corpus_scan", CORPUS)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def declared_place(url: str) -> str | None:
    """The boundary the first `repo:` line that fits the GitHub repository at `url` declares, or None
    when no line fits, the address is no GitHub one, or the line says `outside`: what sits outside is
    in no boundary, and a repository nothing declares is in none we know of."""
    corpus = corpus_scan()
    slug = corpus.github_repo(url)
    place = next((target for pattern, target, _ in corpus.repo_rules()
                  if slug and fnmatch.fnmatchcase(slug, pattern)), None)
    return None if place is None or place.lower() == "outside" else place


def boundary_remotes(destination: str) -> tuple[str, list[str]]:
    """(the destination's address, the push addresses of the remotes whose `repo:` line declares the boundary the
    destination's does, its own among them); `destination` is a remote's name, or the URL itself. Read from the
    settings alone: no remote is asked."""
    url = {name: git("remote", "get-url", "--push", name).strip() for name in git("remote").split()}
    target = url.get(destination, destination)
    place = declared_place(target)
    if place is None:
        return target, []
    return target, sorted({address for address in url.values() if declared_place(address) == place})


def beside_another(remote: str) -> bool:
    """Whether a repository other than the destination is a remote declared in its boundary: a history cut out
    of that one is what a push that only goes further may be sending in pieces. Looked at only when a remote is
    checked against the same areas (same_boundary, which the range already asked), so a push from a repository
    with no such remote does nothing more."""
    if not same_boundary(remote):
        return False
    target, urls = boundary_remotes(remote)
    return any(corpus_scan().github_repo(address) != corpus_scan().github_repo(target) for address in urls)


def kin_urls(destination: str) -> list[str]:
    """The remotes of the destination's boundary to ask (boundary_remotes): the address a boundary is drawn from
    is the one to ask."""
    target, urls = boundary_remotes(destination)
    # A `repo:` line names a boundary, but a public repository is outside every boundary whatever a line says
    # (corpus-scan's destination): only a destination GitHub answers is private has remotes of its boundary.
    slug = corpus_scan().github_repo(target)
    if not urls or slug is None:
        return []
    seen = corpus_scan().visibility(slug)
    if seen == "private":
        return urls
    if seen != "public":       # no answer about it, which is not the same as public: the one who pushes is told
        sys.stderr.write(f"dest-known.py: could not tell whether {without_userinfo(target)} is private, so nothing "
                         "a remote of its boundary holds is left out: every line, text and author is judged\n")
    return []


# What the question to a remote keeps of the environment. A push line can carry any variable, and it
# passes from git to the hook to this question: the ones that move the program that talks to the remote
# (GIT_SSH_COMMAND, GIT_SSH, GIT_PROXY_COMMAND, GIT_EXEC_PATH's helpers, *_PROXY with GIT_SSL_*) answer
# the question as a remote that is not the one the push goes to, while the push itself goes the real way.
# So nothing is taken out by name: only what is listed stays. A fake `ssh` or `git` first in PATH would
# subvert the hook's own git and the push too, which is for the guard of the command line, not this.
KEPT_VARIABLES = (
    "PATH", "LANG",
    "SSH_AUTH_SOCK",               # ssh's keys
    "GH_TOKEN", "GITHUB_TOKEN",    # the credential helper `gh auth git-credential` reads them
)


def question_environment() -> dict[str, str]:
    """The environment of the question to a remote: the listed variables and the locale, the operator's own
    home (not the variable, which a push line moves: the settings git reads there hold the credentials) and
    no prompt."""
    env = {k: v for k, v in os.environ.items() if k in KEPT_VARIABLES or k.startswith("LC_")}
    env["HOME"] = pwd.getpwuid(os.getuid()).pw_dir
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def without_userinfo(text: str) -> str:
    """`text` with the user and password of every URL in it taken out (`https://user:secret@host/` -> `https://host/`)."""
    return re.sub(r"(\w+://)[^/@\s]+@", r"\1", text)


def say_no_answer(url: str, why: str) -> None:
    sys.stderr.write(
        f"dest-known.py: {without_userinfo(url)}, a remote of the destination's boundary, did not answer git ls-remote "
        f"({without_userinfo(why)}): nothing it holds is left out, so every line, text and author is judged. "
        "A token in the environment the remote refuses (GH_TOKEN, GITHUB_TOKEN) is one cause\n")


def reported_tips(url: str) -> list[str]:
    """The commits at the tips of the branches and tags the remote at `url` itself reports (`git ls-remote`)
    that this repository holds; none when it does not answer. A ref under refs/remotes says what a command
    wrote there, and a tip it names is a commit of the remote only when the remote reports it too.

    The question is put from an empty folder outside any repository, so what this repository's settings say of
    the address (`remote.*.url`, `url.*.insteadOf`) does not move it, and with the environment of
    question_environment, so what the push line says of the program that talks to the remote does not either;
    the operator's own settings (credentials) are the ones git reads there.

    A remote that does not answer is told on stderr: nothing it holds is left out then, and the one who pushes
    can tell "the remote was not asked" from "the remote holds none of it"."""
    try:
        with tempfile.TemporaryDirectory() as outside:
            r = subprocess.run(["git", "ls-remote", url, "refs/heads/*", "refs/tags/*"], capture_output=True,
                               text=True, timeout=LS_REMOTE_TIMEOUT_S, env=question_environment(), cwd=outside)
    except subprocess.TimeoutExpired:
        say_no_answer(url, f"no answer in {LS_REMOTE_TIMEOUT_S}s")
        return []
    except OSError as error:
        say_no_answer(url, str(error))
        return []
    if r.returncode != 0:
        # the first line names the cause (`remote: Repository not found.`); git's last is the tail of its advice
        first = next((line.strip() for line in r.stderr.splitlines() if line.strip()), "")
        say_no_answer(url, f"exit {r.returncode}" + (f": {first}" if first else ""))
        return []
    # the peeled line of an annotated tag (`<sha> refs/tags/x^{}`) is its commit
    shas = sorted({line.split("\t")[0] for line in r.stdout.splitlines() if "\t" in line})
    if not shas:
        return []
    kinds = subprocess.run(["git", "cat-file", "--batch-check=%(objecttype) %(objectname)"], input="\n".join(shas) + "\n",
                           capture_output=True, text=True).stdout.splitlines()
    return [line.split()[1] for line in kinds if line.startswith("commit ")]


def object_type(name: str) -> str:
    return git("cat-file", "-t", name).strip()


def tags(revs: list[str]) -> list[tuple[str, str, str]]:
    """(sha, header, text) of each annotated tag a tip of revs is, a tag inside a tag too."""
    found = []
    for tip in (word.rpartition("..")[2] for word in revs if not word.startswith("^")):
        while object_type(tip) == "tag":
            header, _, text = git("cat-file", "tag", tip).partition("\n\n")
            found.append((tip, header, text))
            tip = header.split("\n", 1)[0].removeprefix("object ")
    return found


def tag_messages(folder: Path | None, revs: list[str]) -> list[tuple[str, str]]:
    """(sha, text) of each annotated tag of revs, less the texts <folder> holds. A tag's text goes out with it as a
    commit's does, and no log of commits shows it."""
    known = held(folder, MESSAGES)
    return [(sha, text) for sha, _, text in tags(revs) if text_id(text) not in known]


def taggers(found: list[tuple[str, str, str]]) -> list[tuple[str, str]]:
    """(name, address) of who made each of the annotated tags (`tags`): published with the tag as an author is with a commit."""
    lines = [re.search(r"^tagger (.*?) ?<([^>]*)>", header, re.MULTILINE) for _, header, _ in found]
    return [(line[1], line[2]) for line in lines if line]


def commit_messages(folder: Path | None, revs: list[str]) -> list[tuple[str, str]]:
    """(sha, text) of each commit of revs, less the texts the destination holds."""
    known, kin = held(folder, MESSAGES), kin_file() or {}
    # a matched commit has the text of the original: the text is part of what matched
    return [(sha, text) for sha, text, *_ in commits(*revs) if text_id(text) not in known and sha not in kin]


def push_range(remote: str, local: str, remote_sha: str, scanned: list[str]) -> tuple[bool, str] | None:
    """(rewritten, revspec) of what a pushed ref sends, or None when nothing goes out.

    What goes out is what the new tip reaches and neither the old tip nor any tracking ref of the
    remote (or of a remote checked against the same areas) does: a branch brought up to date with
    the default branch carries the default branch's commits, which the remote already holds.
    Ranging a new branch from the default branch would scan published history forever under a
    squash-merge flow; commits an earlier ref of this push already scanned count as published.
    A push over a tip it does not descend from, or of a whole history, is a rewrite."""
    held = [f"--remotes={name}" for name in [remote, *same_boundary(remote)]]
    known_old = remote_sha != ZERO and is_commit(remote_sha)
    old = [f"^{remote_sha}"] if known_old else []
    lines = git("rev-list", "--boundary", local, *old, *scanned, "--not", *held).splitlines()
    if not any(line and not line.startswith("-") for line in lines):
        if object_type(local) != "tag":
            return None
        # a tag put on what the remote holds already sends its own text alone
        target = git("rev-parse", "--verify", f"{local}^{{}}").strip()
        return False, f"{target}..{local}" if object_type(target) == "commit" else local
    bases = sorted({line[1:] for line in lines if line.startswith("-")})
    if len(bases) == 1:
        spec = f"{bases[0]}..{local}"
    elif not bases:
        spec = local                           # nothing reachable is published: the whole history
    else:
        spec = " ".join([local, *(f"^{b}" for b in bases)])
    # The old tip gone here, or one the new tip does not descend from: the history was rewritten.
    replaced = remote_sha != ZERO and (not known_old or subprocess.run(
        ["git", "merge-base", "--is-ancestor", remote_sha, local], capture_output=True).returncode != 0)
    return not bases or replaced, spec


def push_ranges(remote: str, ref_lines: list[str]) -> tuple[bool, str] | None:
    """(rewritten, revspec) of what all the pushed refs send together, or None when nothing goes out.

    Every commit a ref's own range leaves out is one the destination holds, so leaving out all of
    them at once drops nothing new: the union is each tip less everything any ref leaves out."""
    tips: list[str] = []
    bounds: list[str] = []
    rewritten = False
    for line in ref_lines:
        words = line.split()
        if len(words) != 4 or words[1] == ZERO:
            continue
        decided = push_range(remote, words[1], words[3], [])
        if not decided:
            continue
        rewritten = rewritten or decided[0]
        spec = decided[1]
        if ".." in spec:
            base, tip = spec.split("..", 1)
            spec = f"{tip} ^{base}"
        for word in spec.split():
            if word.startswith("^"):
                bounds.append(word)
            else:
                tips.append(word)
    if not tips:
        return None
    return rewritten, " ".join(dict.fromkeys(tips + bounds))


def patch_log(*revs: str, stdin: str | None = None) -> bytes:
    """The commits of revs as `added_by` reads them, each as \\0<sha>\\0<text>\\0, the raw line of every file it
    changes (`-z`: a name as it is, whatever it holds) and its patch. --cc gives a merge the same patch
    `git show` would; --full-index names each blob in full. What a setting of the repository could add to the
    output or leave out of it is said here."""
    return subprocess.run(
        ["git", "-c", "core.quotepath=off", "log", "-z", "--raw", "--format=%x00%H%x00%B%x00", "-p", "--cc", "--full-index", "--root",
         "--no-color", "--no-ext-diff", "--no-relative", "--no-show-signature", "--submodule=short",
         "--src-prefix=a/", "--dst-prefix=b/", *revs],
        input=None if stdin is None else stdin.encode(), capture_output=True, check=True).stdout


def field(log: bytes, at: int) -> tuple[bytes, int]:
    """The bytes from `at` to the next NUL, and where what follows it starts."""
    stop = log.index(b"\0", at)
    return log[at:stop], stop + 1


def as_text(data: bytes) -> str:
    """A commit text as `git` gives it (`commits`): a digest of it is compared with the destination's."""
    return data.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")


def lines_of(line: bytes) -> list[str]:
    """One line of a patch as the checks read it. git ends a line at a newline alone, and a return or another
    line break inside it does not end what is added: each piece it makes is a line, as the documents are read."""
    return line.decode("utf-8", "replace").splitlines() or [""]


def added_in(patch: bytes, objects: set[str]) -> list[tuple[str, str]]:
    """(path, line) of every line the patch of one commit adds, less those of a file whose blob `objects` holds.
    Inside a hunk every line opens with its sign, one column a parent, so what a line holds (`++ x`, a NUL, the
    look of a header) is never read as anything but what the file holds."""
    added, path, kept, signs = [], "?", True, 0
    for line in patch.split(b"\n"):
        if line.startswith(b"diff "):
            kept, signs = True, 0
        elif line.startswith(b"@@"):
            signs = len(line) - len(line.lstrip(b"@")) - 1
        elif signs:
            if kept and line.startswith(b"+"):
                added.extend((path, piece) for piece in lines_of(line[signs:]))
        elif line.startswith(b"index ") and b".." in line:
            kept = line.split(b"..", 1)[1].split()[0].decode("ascii", "replace") not in objects
        elif line.startswith(b"+++ "):
            name = line[4:].rstrip(b"\t").strip(b'"')       # a label of the line, not what a name is judged by
            path = name.removeprefix(b"b/").decode("utf-8", "replace")
    return added


def added_by(log: bytes, objects: set[str]) -> list[tuple[str, str, list[tuple[str, str]], list[str]]]:
    """(sha, text, added lines as (path, line), paths) of each commit of `patch_log`: the paths are those of the
    files it leaves changed (a deleted one sends no name), and a file whose blob `objects` holds adds no line."""
    rows: list[tuple[str, str, list[tuple[str, str]], list[str]]] = []
    at = 0
    while at < len(log):
        if log[at] in b"\0\n":                                # what stands between the parts
            at += 1
        elif log.startswith(b":", at):                       # the raw line of one file
            meta, at = field(log, at)
            name, at = field(log, at)
            if meta.rsplit(b" ", 1)[-1].startswith((b"R", b"C")):
                name, at = field(log, at)                    # renamed or copied: the new name follows the old
            parents = len(meta) - len(meta.lstrip(b":"))
            if meta[parents:].split()[parents] != b"000000":  # the mode it is left with
                rows[-1][3].append(name.decode("utf-8", "replace"))
        elif log.startswith(b"diff ", at):                   # the patch: up to the NUL that opens the next commit
            stop = log.find(b"\n\0", at)
            stop = len(log) if stop < 0 else stop + 1
            rows[-1][2].extend(added_in(log[at:stop], objects))
            at = stop
        else:
            sha, at = field(log, at)
            text, at = field(log, at)
            rows.append((sha.decode("ascii"), as_text(text), [], []))
    return rows


class Kin(NamedTuple):
    """What the commit a remote of the boundary holds adds and touches, for one commit sent under another hash:
    the lines, the paths, and the ids of the files as that commit leaves them, wherever they lie."""
    lines: set[str]
    paths: set[str]
    blobs: set[str]


def written_blobs(commits: str) -> dict[str, set[str]]:
    """The ids of the files each of the commits (one_a_line) adds or changes, as it leaves them."""
    found: dict[str, set[str]] = {}
    blobs: set[str] = set()
    for line in git("log", "--no-walk", "--format=%x00%H", "--raw", "--no-abbrev", "--no-renames", "--root", "-c",
                    "--stdin", stdin=commits).splitlines():
        if line.startswith("\0"):
            blobs = found.setdefault(line[1:], set())
        elif line.startswith(":"):
            parents = len(line) - len(line.lstrip(":"))
            blobs.add(line[parents:].split()[2 * parents + 1])
    return found


def kin_commits(destination: str, revs: list[str]) -> dict[str, Kin]:
    """For each commit of revs a remote of the destination's boundary holds under another hash (the same who,
    when and what, as `addresses` compares), what that remote's commit adds and touches: sha -> Kin. Nothing when
    the boundary has no other remote, none answers, or the commit it holds is not here.

    Only the commits that match are read, in two git calls; a line or a path a cut-out commit has that the
    original did not (a `--replace-text` or a `--path-rename` made it) is not among them."""
    urls = kin_urls(destination)
    if not urls or not (tips := [tip for url in urls for tip in reported_tips(url)]):
        return {}
    origins: dict[tuple[str, ...], list[str]] = {}
    for sha, _, _, who in stamps("--stdin", stdin=one_a_line(tips)):
        origins.setdefault(who, []).append(sha)
    matched = {sha: origins[who] for sha, _, _, who in stamps(*revs) if who in origins}
    if not matched:
        return {}
    originals = one_a_line({o for found in matched.values() for o in found})
    blobs = written_blobs(originals)
    read = {sha: Kin({line for _, line in added}, set(paths), blobs.get(sha, set()))
            for sha, _, added, paths in added_by(patch_log("--no-walk", "--stdin", stdin=originals), set())}
    nothing = Kin(set(), set(), set())
    return {sha: Kin(*(set().union(*held) for held in zip(*(read.get(o, nothing) for o in found))))
            for sha, found in matched.items()}


def kin_file() -> dict[str, Kin] | None:
    """What `kin` wrote, from the file GUARD_DEST_KIN names; None when the variable is not set. A file that
    cannot be read says nothing is matched (every line, path, text and author is judged), and says so: an
    unreadable answer is never taken for a clean one."""
    path = os.environ.get(KIN_VARIABLE)
    if not path:
        return None
    try:
        return {sha: Kin(set(found["lines"]), set(found["paths"]), set(found.get("blobs", ())))
                for sha, found in json.loads(Path(path).read_text()).items()}
    except (OSError, ValueError, AttributeError, TypeError, KeyError):
        sys.stderr.write(f"dest-known.py: {KIN_VARIABLE} ({path}) cannot be read: nothing is left out for it\n")
        return {}


def read_kin() -> dict[str, set[str]] | None:
    """kin_file as sha -> the lines the original commit adds, for a check that reads lines only."""
    matched = kin_file()
    return None if matched is None else {sha: kin.lines for sha, kin in matched.items()}


def history(folder: Path | None, revs: list[str]
            ) -> tuple[list[tuple[str, str | None, list[tuple[str, str]], list[str]]], int]:
    """(rows, skipped): rows are (sha, text, added lines as (path, line), paths) of each commit of revs, as
    it is sent: a text <folder> holds comes as None, and a file whose blob it holds adds no line. A line a
    commit adds that the commit a remote of its boundary holds under another hash adds too (what `kin`
    wrote) is left out as well, and `skipped` counts those lines; so is a path that commit touches too.

    One git call for the whole range."""
    objects, texts = held(folder, OBJECTS), held(folder, MESSAGES)
    kin = kin_file() or {}
    rows, skipped = [], 0
    for sha, text, added, paths in added_by(patch_log(*revs), objects):
        if sha in kin:
            kept = [(path, line) for path, line in added if line not in kin[sha].lines]
            skipped += len(added) - len(kept)
            added = kept
            paths = [path for path in paths if path not in kin[sha].paths]
        rows.append((sha, None if text_id(text) in texts else text, added, paths))
    rows += [(sha, text, [], []) for sha, text in tag_messages(folder, revs)]
    return rows, skipped


def left_out(folder: Path | None, revs: list[str]) -> tuple[int, int, int]:
    """(commits, added lines, paths) of revs that what `kin` wrote (GUARD_DEST_KIN) takes out of the checks."""
    kin = kin_file() or {}
    commits_matched = lines = paths = 0
    for sha, _, added, touched in added_by(patch_log(*revs), held(folder, OBJECTS)):
        if sha in kin:
            commits_matched += 1
            lines += sum(line in kin[sha].lines for _, line in added)
            paths += sum(path in kin[sha].paths for path in touched)
    return commits_matched, lines, paths


def build(folder: Path, refs: list[str]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    objects = git("rev-list", "--objects", *refs).splitlines()
    (folder / OBJECTS).write_text("\n".join(line.split(" ", 1)[0] for line in objects) + "\n")
    rows = commits(*refs)
    annotated = tags(refs)
    tagged = taggers(annotated)
    texts = [r[1] for r in rows] + [text for _, _, text in annotated]
    (folder / MESSAGES).write_text("\n".join(sorted({text_id(text) for text in texts})) + "\n")
    (folder / ADDRESSES).write_text("\n".join(sorted({a for r in rows for a in (r[3], r[5])}
                                                   | {a for _, a in tagged})) + "\n")
    (folder / IDENTITIES).write_text("\n".join(sorted({f"{n} <{a}>" for r in rows
                                                        for n, a in ((r[2], r[3]), (r[4], r[5]))}
                                                       | {f"{n} <{a}>" for n, a in tagged})) + "\n")


def patch(folder: Path | None, revs: list[str]) -> None:
    for _, _, added, paths in history(folder, revs)[0]:
        # a path goes with the push whatever its blob holds, so only one a remote of the boundary has is left out
        for path in paths:
            sys.stdout.write(f"+++ b/{path}\n")
        for _, line in added:
            sys.stdout.write(f"+{line}\n")


def messages(folder: Path | None, revs: list[str]) -> None:
    for sha, text in [*commit_messages(folder, revs), *tag_messages(folder, revs)]:
        subject, _, body = text.partition("\n")
        sys.stdout.write(f"{sha} {subject}\n{body.strip(chr(10))}\n")


def authors(folder: Path | None, revs: list[str]) -> None:
    known, kin = held(folder, IDENTITIES), kin_file() or {}
    for sha, _, an, ae, cn, ce in commits(*revs):
        # a matched commit has the author and committer of the original: they are part of what matched
        if sha not in kin and (f"{an} <{ae}>" not in known or f"{cn} <{ce}>" not in known):
            sys.stdout.write(f"{an} <{ae}> / {cn} <{ce}>\n")
    for name, address in taggers(tags(revs)):
        if f"{name} <{address}>" not in known:
            sys.stdout.write(f"{name} <{address}>\n")


def sent(folder: Path | None, rest: list[str]) -> None:
    """`patch`, `messages` and `authors` of one range, each into a file of the folder rest[0] named after it. One
    that cannot be answered leaves no file, its error said, and the others are answered all the same."""
    out, revs = Path(rest[0]), rest[1:]
    for name, answer in (("patch", patch), ("messages", messages), ("authors", authors)):
        part = out / f"{name}.part"
        try:
            with part.open("w", encoding=sys.stdout.encoding, errors=sys.stdout.errors) as written, \
                    redirect_stdout(written):
                answer(folder, revs)
        except Exception:  # noqa: BLE001 — the reader of the folder takes a part with no file as not judged
            traceback.print_exc()
        else:
            part.rename(out / name)


def addresses(folder: Path | None, rest: list[str]) -> None:
    # Only commits no remote holds yet were made here: a colleague's commit or a workflow's, fetched
    # from the org and pushed on to another remote, has its own right author. So is one that a remote
    # of the destination's boundary reports holding under another hash (a history cut out of it).
    destination, revs = rest[0], rest[1:]
    known = held(folder, ADDRESSES)
    sent = stamps(*revs, "--not", "--remotes")
    matched = kin_file()
    if matched is not None:
        found = {a for sha, ae, ce, _ in sent if sha not in matched for a in (ae, ce)}
    else:
        kin: set[tuple[str, ...]] = set()
        if sent and (urls := kin_urls(destination)):
            if tips := [tip for url in urls for tip in reported_tips(url)]:
                kin = {row[3] for row in stamps("--stdin", stdin=one_a_line(tips))}
        found = {a for _, ae, ce, who in sent if who not in kin for a in (ae, ce)}
    found |= {address for _, address in taggers(tags(revs))}
    for address in sorted(found - known):
        sys.stdout.write(f"{address}\n")


def write_kin(destination: str, revs: list[str]) -> None:
    """Write kin_commits(destination, revs) into a new file and print its path (the caller removes it)."""
    found = kin_commits(destination, revs)
    handle, path = tempfile.mkstemp(prefix="guard-dest-kin-", suffix=".json")
    with os.fdopen(handle, "w") as out:
        json.dump({sha: {name: sorted(held) for name, held in kin._asdict().items()} for sha, kin in found.items()}, out)
    sys.stdout.write(f"{path}\n")


def main(argv: list[str]) -> int:
    commands = {"range", "ranges", "build", "patch", "sent", "addresses", "kin", "left", "tags"}
    needs = {"range": 4, "addresses": 3, "kin": 3, "sent": 3}
    if not argv or argv[0] not in commands or len(argv) < needs.get(argv[0], 2):
        sys.stderr.write(__doc__ or "")
        return 2
    command = argv[0]
    if command == "tags":
        sys.stdout.write(one_a_line(sha for sha, _ in tag_messages(None, argv[1:])))
        return 0
    if command == "kin":
        write_kin(argv[1], argv[2:])
        return 0
    if command in ("range", "ranges"):
        if command == "range":
            decided = push_range(argv[1], argv[2], argv[3], argv[4:])
        else:
            decided = push_ranges(argv[1], sys.stdin.read().splitlines())
        if decided:
            sys.stdout.write(f"{'rewritten' if decided[0] else 'follows'}\n{decided[1]}\n")
            if not decided[0] and beside_another(argv[1]):
                sys.stdout.write("beside\n")
        return 0
    folder, rest = (Path(argv[1]) if argv[1] else None), argv[2:]
    if command == "left":
        sys.stdout.write("%d %d %d\n" % left_out(folder, rest))
        return 0
    if command == "build":
        if folder is None:
            sys.stderr.write("build needs a folder\n")
            return 2
        build(folder, rest)
    else:
        {"patch": patch, "sent": sent, "addresses": addresses}[command](folder, rest)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
