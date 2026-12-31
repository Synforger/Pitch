#!/usr/bin/env python3
"""same_files -- stop a push that carries a file the private side holds, byte for byte.

pre-push runs it beside corpus-scan.py, which compares text alone and so never sees an image.
The private side is what corpus-scan.py compares text with for the same destination: every area
the destination is outside of (`corpus-scan.py --checked`). No table of its own is kept. A
pushed file is looked for in two places:

    a git repository inside those areas   asked whether it holds the object, in one `cat-file`
                                          call a repository (the same bytes have the same id)
    a document corpus-scan.py lists       one of the same size is read and compared (a PDF or a
                                          text file outside a repository)

A file in no object store and on no list is not found: an image outside a repository, or one a
repository does not track.

What is found passes all the same when it is nobody's: an empty file; a file of a name
corpus-scan.py reads as no one's document (a license text, a lockfile); a blob a public
repository or folder of background.txt holds; a text whose every line is public or allowed;
and a private copy in an ignored or vendored folder.

The check is on trial (trials.py): unless the machine's trials.txt says `same-files stop`, it only
records what it would have stopped, and lets the push go.

The entry, the judgement and the reads are all here: together they are one check. corpus-scan.py,
asked for the areas and the public text, has a name no import takes, so it is loaded from its path.

    same_files.py --range <revspec> [--dest <url>]
        (GUARD_DEST_KNOWN and GUARD_DEST_KIN as dest-known.py writes them; GUARD_PUSH_ID as pre-push
        names the push, so that judging it twice leaves one line of record)

Exit: 0 nothing found, 1 the private side holds a pushed file, 2 it could not be compared; where
the check records only, 0 in all three. What is printed names the pushed paths alone: no path,
repository or area of the private side.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import time
from array import array
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import ModuleType

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
import trials  # noqa: E402

TRIAL = "same-files"
RECORDS_ONLY = "this machine only records this check (trials.txt): the push goes on"
CORPUS = Path(__file__).resolve().with_name("corpus-scan.py")
GIT_TIMEOUT_S = 60
# Questions put at once: the private side is tens of repositories and tens of thousands of folders, and each
# question waits on the machine far longer than it works. Past some 4 nothing more was gained on 8 processors.
ASKED_AT_ONCE = 8
# The modes of a tree entry that are no file: a link (its blob is a path) and a submodule.
NOT_FILES = {"120000", "160000"}
# Kept in an object store by what makes its work tree hold other bytes than its objects.
OTHER_BYTES = ("lfs", "git-crypt")


def load_corpus() -> ModuleType:
    spec = importlib.util.spec_from_file_location("corpus_scan", CORPUS)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- git ----------------------------------------------------------------------

def git(args: list[str], *, stdin: str = "", env: dict[str, str] | None = None) -> bytes:
    """What git prints; a failure or a time-out raises, and the push is not let through."""
    return subprocess.run(["git", *args], input=stdin.encode(), capture_output=True, env=env,
                          timeout=GIT_TIMEOUT_S, check=True).stdout


def private_environment(corpus: ModuleType) -> dict[str, str]:
    """The environment of a question to another repository: the hook's own GIT_DIR would answer for
    the sending one, and a partial clone would go to its remote for an object it lacks."""
    env = {k: v for k, v in os.environ.items() if k not in corpus.REPOSITORY_GIT_VARS}
    env.update(GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1")
    return env


def object_sizes(oids: list[str], store: list[str], env: dict[str, str] | None = None) -> dict[str, int]:
    """oid -> size of those a repository holds as blobs, asked in one call."""
    out = git([*store, "cat-file", "--batch-check"], stdin="".join(f"{oid}\n" for oid in oids), env=env)
    rows = (line.split() for line in out.decode().splitlines())
    return {row[0]: int(row[2]) for row in rows if len(row) == 3 and row[1] == "blob"}


def blob_contents(oids: list[str]) -> dict[str, bytes]:
    """oid -> bytes of blobs of the sending repository, read in one call."""
    out = io.BytesIO(git(["cat-file", "--batch"], stdin="".join(f"{oid}\n" for oid in oids)))
    contents = {}
    for oid in oids:
        size = int(out.readline().split()[2])
        contents[oid] = out.read(size)
        out.read(1)
    return contents


# --- what is pushed -----------------------------------------------------------

def is_nobodys_name(corpus: ModuleType, path: str) -> bool:
    """Whether a file of this name is no one's document (corpus-scan's unit_reader). A database is
    told by its bytes, which are not here to be read."""
    return Path(path).suffix.lower() not in corpus.DATABASES and corpus.unit_reader(Path(path), tracked=True) is None


def pushed_files(corpus: ModuleType, revs: list[str]) -> dict[str, set[str]]:
    """blob id -> paths, for every file a commit of the push adds or changes, one a later commit
    takes out again included. A merge gives what differs from all its parents. Of a rewrite, what
    the destination already holds is left out, as dest-known.py leaves it out of the other checks; so
    is a file the same commit has at another remote of the destination's boundary, at whatever path."""
    sender = corpus.dest_known()
    folder = os.environ.get("GUARD_DEST_KNOWN")
    known = sender.held(Path(folder) if folder else None, sender.OBJECTS)
    kin = sender.kin_file() or {}
    out = git(["log", "--format=%x01%H", "-z", "--raw", "--no-abbrev", "--no-renames", "--root", "-c",
               "--no-show-signature", *revs])
    tokens = iter(out.decode("utf-8", "replace").split("\0"))
    files: dict[str, set[str]] = {}
    commit = ""
    for token in tokens:
        token = token.lstrip("\n")
        if token.startswith("\x01"):
            commit = token[1:]
            continue
        if not token.startswith(":"):
            continue
        parents = len(token) - len(token.lstrip(":"))
        words = token[parents:].split()
        mode, oid = words[parents], words[2 * parents + 1]
        path = next(tokens)
        if (mode in NOT_FILES or not oid.strip("0") or oid in known or is_nobodys_name(corpus, path)
                or (commit in kin and oid in kin[commit].blobs)):
            continue
        files.setdefault(oid, set()).add(path)
    return files


# --- the private side ---------------------------------------------------------

def checked_areas(corpus: ModuleType, dest: str, sender: str) -> set[str]:
    """The areas corpus-scan compares a send to `dest` with."""
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        status = corpus.main(["--checked", "--dest", dest, "--repo", sender])
    if status != 0:
        raise RuntimeError("corpus-scan.py --checked failed")
    return set(said.getvalue().strip().split(",")) - {"", corpus.EXEMPT}


def object_store(folder: Path) -> Path | None:
    """The git folder that holds the objects of the repository at `folder`, the one its worktrees
    share; None when what lies there is no repository (a worktree whose clone is gone)."""
    store = folder / ".git"
    if store.is_file():
        line = store.read_text(errors="replace").strip()
        if not line.startswith("gitdir:"):
            return None
        store = folder / line.removeprefix("gitdir:").strip()
    if (store / "commondir").is_file():
        store = store / (store / "commondir").read_text().strip()
    return store.resolve() if (store / "objects").is_dir() else None


def private_repositories(corpus: ModuleType, areas: dict, checked: set[str], index: dict) -> dict[Path, list[Path]]:
    """object store -> its work trees, for the repositories that hold files of the checked areas:
    the folders the last walk saw, and those of documents listed since."""
    folders = set(json.loads(corpus.FOLDERS.read_text()))
    found = {Path(folder) for folder in holding_git(list(folders))}
    repos = corpus.Repos()
    newer = {os.path.dirname(key) for key, entry in index.items() if entry[2] in checked} - folders
    found |= {repo for folder in newer if (repo := repos.of(Path(folder)))}
    roots = [root for name in checked for root in areas[name]]
    stores: dict[Path, list[Path]] = {}
    for repo in sorted(found):
        place = corpus.area_root(areas, corpus.composed(repo))
        if ((place and place[0] in checked) or any(corpus.holds_below(repo, root) for root in roots)) \
                and (store := object_store(repo)):
            stores.setdefault(store, []).append(repo)
    return stores


def holding_git(folders: list[str]) -> list[str]:
    """Those of the folders that hold a `.git`, asked now: a repository made in a folder since the walk counts."""
    def of(share: list[str]) -> list[str]:
        return [folder for folder in share if os.path.lexists(os.path.join(folder, ".git"))]

    with ThreadPoolExecutor(ASKED_AT_ONCE) as pool:      # a share a thread: a folder each would cost more than it asks
        shares = pool.map(of, (folders[start::ASKED_AT_ONCE] for start in range(ASKED_AT_ONCE)))
        return [folder for share in shares for folder in share]


def areas_holding(corpus: ModuleType, areas: dict, checked: set[str], ignored: list[Path],
                  trees: list[Path], oids: set[str], env: dict[str, str]) -> dict[str, set[str]]:
    """oid -> the checked areas one repository holds it for. A blob its work trees track counts
    where it lies; one tracked nowhere (history, the index of another day) counts for the areas
    the repository lies in."""
    tracked: dict[str, list[tuple[Path, str]]] = {}
    for tree in trees:
        listed = git(["-C", str(tree), "ls-files", "-s", "-z"], env=env).decode("utf-8", "replace")
        for row in listed.split("\0"):
            meta, _, name = row.partition("\t")
            if name and meta.split()[1] in oids:
                tracked.setdefault(meta.split()[1], []).append((tree, name))

    def area_of(path: Path) -> str | None:
        place = corpus.area_root(areas, corpus.composed(path))
        return place[0] if place and place[0] in checked else None

    def counts(tree: Path, name: str) -> bool:
        path = tree / name
        return not (corpus.is_ignored(corpus.composed(path), ignored) or is_nobodys_name(corpus, str(path))
                    or any(part.lower() in corpus.VENDORED for part in Path(name).parts[:-1]))

    found: dict[str, set[str]] = {}
    for oid in oids:
        copies = [tree / name for tree, name in tracked[oid] if counts(tree, name)] if oid in tracked else trees
        if names := {area for path in copies if (area := area_of(path))}:
            found[oid] = names
    return found


def held_by_repositories(corpus: ModuleType, areas: dict, checked: set[str], stores: dict[Path, list[Path]],
                         oids: list[str], sender: str) -> dict[str, set[str]]:
    env = private_environment(corpus)
    stores = dict(stores)
    # The sending repository holds all it sends. Lying outside the areas it is no evidence, though a
    # work tree of it put inside one shares its objects.
    place = corpus.area_root(areas, corpus.composed(Path(sender)))
    if not (place and place[0] in checked) and (own := object_store(Path(sender))):
        stores.pop(own, None)
    ignored = corpus.ignored_folders(areas)
    found: dict[str, set[str]] = {}
    with ThreadPoolExecutor(ASKED_AT_ONCE) as pool:      # a question that fails raises here, as it would alone
        sizes = pool.map(lambda store: object_sizes(oids, [f"--git-dir={store}"], env), stores)
        for trees, held in zip(stores.values(), sizes):
            if held:
                for oid, names in areas_holding(corpus, areas, checked, ignored, trees, set(held), env).items():
                    found.setdefault(oid, set()).update(names)
    return found


def blob_id(data: bytes, algorithm: str) -> str:
    return hashlib.new(algorithm, b"blob %d\0" % len(data) + data).hexdigest()


def listed_of_size(corpus: ModuleType, checked: set[str], index: dict, sizes: set[int],
                   repositories: set[str]) -> list[str]:
    """The listed documents worth asking the size of: those of the checked areas whose kept size is a
    pushed one, and every one that could not be read, of which no size is kept. What lies in one of
    `repositories` is left to the question put to it; an Office file, a PDF or a database is listed
    there untracked too (corpus.ANYWHERE), so it is read wherever it lies."""
    keys = []
    inside: dict[str, bool] = {}
    for key, entry in index.items():
        if entry[2] not in checked:
            continue
        stamp = corpus.stamp_stat(entry[0])
        suffix = os.path.splitext(key)[1].lower()
        # A database's stamp counts its write-ahead log in, so its size is asked of the file.
        if stamp and stamp[1] not in sizes and suffix not in corpus.DATABASES:
            continue
        folder = os.path.dirname(key)
        if folder not in inside:
            above = folder
            while above not in repositories and above != os.path.dirname(above):
                above = os.path.dirname(above)
            inside[folder] = above in repositories
        if suffix in corpus.ANYWHERE or not inside[folder]:
            keys.append(key)
    return keys + [entry[0] for entry in json.loads(corpus.SUMMARY.read_text())["unreadable"]]


def held_by_listed(corpus: ModuleType, areas: dict, checked: set[str], index: dict,
                   sizes: dict[str, int], repositories: set[str], algorithm: str) -> dict[str, set[str]]:
    """oid -> the checked areas with a listed document of the same bytes. Only a document of a
    pushed size is read."""
    wanted = set(sizes.values())
    ignored = corpus.ignored_folders(areas)
    found: dict[str, set[str]] = {}
    for key in listed_of_size(corpus, checked, index, wanted, repositories):
        try:
            if os.stat(key).st_size not in wanted:
                continue
            data = Path(key).read_bytes()
        except (FileNotFoundError, NotADirectoryError):
            continue
        oid = blob_id(data, algorithm)
        if oid not in sizes:
            continue
        # The list keeps the area of its last walk: a match is placed by the areas as they are now.
        path = corpus.composed(Path(key))
        place = corpus.area_root(areas, path)
        if place and place[0] in checked and not corpus.is_ignored(path, ignored):
            found.setdefault(oid, set()).add(place[0])
    return found


# --- what is found but nobody's -----------------------------------------------

def public_blobs(corpus: ModuleType, areas: dict, contents: dict[str, bytes], algorithm: str) -> set[str]:
    """Those of the found blobs a public repository or folder of background.txt holds too: a
    published repository as its remote's default branch has it, never its work tree."""
    source = corpus.guard_places.setting("background.txt")
    if not source.is_file():
        return set()
    public: set[str] = set()
    for repo, commit in corpus.heads_to_read(source).read.items():
        public |= {oid for _, oid, _, _ in corpus.tree_files(repo, commit, areas) if oid in contents}
    sizes = {len(data) for data in contents.values()}
    for entry in corpus.read_lines(source):
        if entry.startswith("published "):
            continue
        for key, stamp, _, _ in corpus.walked_files(corpus.expand(entry)):
            if int(stamp.split(":")[0]) in sizes:
                with contextlib.suppress(OSError):
                    public.add(blob_id(Path(key).read_bytes(), algorithm))
    return public & set(contents)


def is_clear_text(corpus: ModuleType, data: bytes, public: array, allowed: list) -> bool:
    """Whether the file is text with no line left unexplained: each is taken out by an allowed
    phrase or is in the table of public text. A short line has no print there, so a file with one
    that no phrase takes out is not clear."""
    if b"\0" in data or len(data) > corpus.MAX_FILE:
        return False
    try:
        lines = data.decode().splitlines()
    except UnicodeDecodeError:
        return False
    for line in lines:
        left = corpus.without_phrases(line, allowed)
        if not corpus.WORD.search(left):
            continue
        whole = corpus.line_print(left)
        if whole is None:
            return False
        if corpus.present(public, whole):
            continue
        runs = [corpus.digest(w) for w in corpus.windows(corpus.COMMENT_MARKS.sub("", corpus.normalize(left)))]
        if not runs or not all(corpus.present(public, run) for run in runs):
            return False
    return True


def still_private(corpus: ModuleType, areas: dict, found: dict[str, set[str]], algorithm: str) -> set[str]:
    """The found blobs that neither a public source nor the allowed phrases clear."""
    contents = blob_contents(sorted(found))
    left = set(found) - public_blobs(corpus, areas, contents, algorithm)
    public = corpus.background_prints()
    shared = corpus.shared_places(areas) + [corpus.normalize(p) for p in corpus.read_lines(
        corpus.guard_places.setting("allow.txt"))]

    def cleared(oid: str) -> bool:
        return all(is_clear_text(corpus, contents[oid], public,
                                 shared + [corpus.normalize(p) for p in corpus.kept_allowed(name, areas)])
                   for name in found[oid])

    return {oid for oid in left if not cleared(oid)}


# --- the check ----------------------------------------------------------------

def same_paths(revs: list[str], dest: str) -> list[str]:
    """The pushed paths whose content the private side holds."""
    corpus = load_corpus()
    areas = corpus.load_areas()
    if not areas:
        return []
    sender = corpus.sending_repo()
    checked = checked_areas(corpus, dest, sender)
    if not checked or not (files := pushed_files(corpus, revs)):
        return []
    sizes = object_sizes(sorted(files), [])
    if missing := set(files) - set(sizes):
        raise RuntimeError(f"{len(missing)} pushed blobs cannot be read")
    sizes = {oid: size for oid, size in sizes.items() if size}
    if not sizes:
        return []
    algorithm = git(["rev-parse", "--show-object-format"]).decode().strip()
    # corpus-scan has just brought the list up to date; with none there is nothing to compare with.
    index = json.loads(corpus.INDEX.read_text())
    stores = private_repositories(corpus, areas, checked, index)
    found = held_by_repositories(corpus, areas, checked, stores, sorted(sizes), sender)
    rest = {oid: size for oid, size in sizes.items() if oid not in found}
    # The repositories whose objects answer for their files; one that keeps other bytes in its
    # work tree (git-lfs, git-crypt) is read like a plain folder too.
    repositories = {str(tree) for store, trees in stores.items()
                    if not any((store / name).is_dir() for name in OTHER_BYTES) for tree in trees}
    found.update(held_by_listed(corpus, areas, checked, index, rest, repositories, algorithm))
    if not found:
        return []
    return sorted({path for oid in still_private(corpus, areas, found, algorithm) for path in files[oid]})


def could_not_compare(error: BaseException) -> str:
    where = error.__traceback__
    while where.tb_next:
        where = where.tb_next
    # The kind and the place alone: an error's own words can name a folder of the private side.
    return (f"same_files: could not compare ({type(error).__name__} in {where.tb_frame.f_code.co_name}() "
            f"at line {where.tb_lineno})")


def keep_record(paths: list[str], seconds: float, failure: BaseException | None) -> None:
    """One line of the trial's record. A record that cannot be written is said, and stops nothing."""
    answer = trials.UNKNOWN if failure else trials.STOPPED if paths else trials.PASSED
    try:
        trials.add_record(TRIAL, answer=answer, paths=paths, seconds=seconds,
                          error=type(failure).__name__ if failure else None,
                          push=os.environ.get("GUARD_PUSH_ID", ""))
    except Exception as error:
        print(f"same_files: the trial's record could not be written ({type(error).__name__})", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--range", dest="span", required=True)
    parser.add_argument("--dest", default="", help="the remote URL (or owner/repo) pushed to")
    args = parser.parse_args(argv)
    mode, broken = trials.load_mode(TRIAL)
    if broken:
        print(f"same_files: {broken}", file=sys.stderr)
    paths: list[str] = []
    failure = None
    started = time.monotonic()
    try:
        # What corpus-scan.py says on the way can name a folder or an area; its own run of this push
        # has said what is to be said.
        with contextlib.redirect_stderr(io.StringIO()):
            paths = same_paths(args.span.split(), args.dest)
    except (Exception, SystemExit) as error:   # corpus-scan.py exits on a setting it cannot take
        failure = error
    keep_record(paths, time.monotonic() - started, failure)
    if failure:
        if mode != trials.RECORD:
            raise failure
        print(f"{could_not_compare(failure)}: {RECORDS_ONLY}", file=sys.stderr)
        return 0
    if not paths:
        return 0
    print("same_files: a file on the private side has the same content as:", file=sys.stderr)
    for path in paths:
        print(f"    {path}", file=sys.stderr)
    if mode != trials.RECORD:
        return 1
    print(f"same_files: {RECORDS_ONLY}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:   # nothing was compared: never read as clean
        print(f"{could_not_compare(error)}: the push is refused", file=sys.stderr)
        sys.exit(2)
