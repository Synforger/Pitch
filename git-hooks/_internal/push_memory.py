#!/usr/bin/env python3
"""The answer of a push every check passed, taken when the same push is made again.

A push the remote turned away, or one typed a second time, was looked at from the start. Where nothing a check
goes by changed since every check passed it, the checks would answer the same: pre-push takes that answer, with
what the checks said then.

A push with no answer kept for it waits for nothing: the checks run at once, as a child of this program, and a
process of its own keeps their pass afterwards. The mark of the push is made there, once: of the ref lines and
where they go, the environment, git's settings, the programs the checks run, and the stamps of the repository's
refs, the guard's code and settings, the word lists and the scan's tables. No file is read for it. The pass is
kept only where none of that was written or taken away since before the checks started, so what changed while
they ran is never kept beside the answer they gave.

A push with an answer kept for it has the mark made anew and is answered where it is the same and GitHub was not
heard to say otherwise of a repository. Beside the mark, and at the same time, it is asked that no private document
changed (corpus-scan.py's own look) and that no object store same_files.py asks took anything since before the
checks started. An answer is taken no longer than one of GitHub is.

Anything that cannot be read, or is not the same, sends the push to the checks. Only a pass is kept, and only one
this program saw: it has no way to write an answer for a run it did not make. Answers lie under the marks of the
platform root (guard_places.installed_marks), where an agent cannot write one; a guard installed any other way keeps
none.

    push_memory.py <remote> <url>      ref lines on stdin; what the checks say goes to descriptor 3

Prints `passed` or `refused`. Anything else, or nothing, is no answer: pre-push then checks the push itself.
GUARD_PUSH_KEEP_NOW=1 keeps the answer before this program ends, for a caller that asks again at once.
"""

from __future__ import annotations

# A push with no answer kept starts its checks as soon as what has to be taken before them is: what only a later
# step needs is imported where that step starts.
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

GUARD = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(GUARD / "_common"), str(GUARD / "agent-hooks/claude-code")]
import guard_places  # noqa: E402

#: The folders of the guard whose code a push runs or reads.
CODE = ("_common", "agent-hooks", "git-hooks", "scanners")
#: Variables that differ from one push to the next and change no answer.
PASSING = frozenset(("GUARD_PUSH_ID", "OLDPWD", "SHLVL", "_"))
#: The descriptor the checks write to where their pass is not to be kept (pre-push's unkept).
UNKEPT = 9
PROGRAMS = ("bash", "direnv", "gh", "git", "gitleaks", "pdftotext", "perl", "python3", "ssh")


class Stamps:
    """What the files a push goes by are told by, and when the newest of them was written."""

    def __init__(self) -> None:
        self.held: dict[str, list[int] | None] = {}
        self.newest = 0

    def add(self, path: str | Path) -> bool:
        """Stamp one file. False where there is none; one that cannot be asked about raises."""
        try:
            now = os.stat(path)
        except (FileNotFoundError, NotADirectoryError):
            self.held[str(path)] = None
            return False
        self.held[str(path)] = [now.st_ino, now.st_size, now.st_mtime_ns, now.st_ctime_ns]
        self.newest = max(self.newest, now.st_ctime_ns)
        return True

    def add_named(self, path: Path, busy: Path) -> None:
        """A file asked for by its name. Where there is none, its folder says when one was last taken away,
        but for `busy`, a folder written all the time."""
        if not self.add(path) and path.parent != busy:
            self.watch(path.parent)

    def add_tree(self, folder: Path) -> None:
        """Every file under a folder."""
        for path in tree(folder):
            self.add(path)

    def watch(self, folder: str | Path) -> None:
        """A folder whose own stamp says a file came or went."""
        try:
            self.newest = max(self.newest, os.stat(folder).st_ctime_ns)
        except (FileNotFoundError, NotADirectoryError):
            pass


def refuse(error: OSError) -> None:
    raise error


def tree(folder: Path, folders_seen: list[str] | None = None) -> list[str]:
    """Every file under a folder; the folders walked are added to `folders_seen`."""
    held = []
    if not folder.exists():
        return held
    for top, folders, files in os.walk(folder, onerror=refuse, followlinks=True):
        folders[:] = sorted(name for name in folders if name != "__pycache__")
        held += [os.path.join(top, name) for name in sorted(files)]
        if folders_seen is not None:
            folders_seen.append(top)
    return held


def guard_folders() -> list[Path]:
    return [*(GUARD / name for name in CODE), guard_places.settings_folder(),
            guard_places.marks_folder() / "left-outside", guard_places.words_folder()]


def kept_folder() -> Path | None:
    marks = guard_places.installed_marks()
    return marks / "pushes" if marks else None


def corpus():
    """corpus-scan.py, loaded from its path: its name is one no import takes."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("corpus_scan", GUARD / "scanners/corpus/corpus-scan.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def running(*command: str) -> subprocess.Popen:
    return subprocess.Popen(["git", *command], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                            errors="surrogateescape")


def said_by(process: subprocess.Popen) -> str:
    said = process.communicate()[0]
    if process.returncode:
        raise RuntimeError("git did not answer")
    return said


def repository(files: Stamps) -> list:
    """What git goes by in this repository: its settings as git lists them, and the stamps of its refs and of
    the files beside them."""
    places = said_by(running("rev-parse", "--path-format=absolute", "--git-common-dir", "--show-toplevel", "--git-dir"))
    common, top, own = (Path(line) for line in places.splitlines())
    listing = running("config", "--list", "--show-origin", "-z")
    attributes = running("-C", str(top), "ls-files", "-z", "--", ":(glob)**/.gitattributes")
    settings, tracked = said_by(listing), said_by(attributes)

    folders: list[str] = []
    for refs in (common / "refs", common / "reftable", own / "refs"):
        for path in tree(refs, folders):
            files.add(path)
    for folder in folders:
        files.watch(folder)
    named = [common / name for name in ("packed-refs", "config", "info/grafts", "shallow", "info/attributes",
                                        "objects/info/alternates")]
    named += [own / "HEAD", own / "config.worktree"]
    # each record is `<origin> NUL <name> LF <value> NUL`: every file a setting came from is stamped
    named += [Path(os.path.abspath(origin.removeprefix("file:")))
              for origin in sorted(set(settings.split("\0")[0::2])) if origin.startswith("file:")]
    named += [top / name for name in sorted({".gitattributes", *tracked.split("\0")} - {""})]
    named += [Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "git/attributes"]
    # ssh's settings say what host an alias stands for
    named += [Path(os.path.expanduser("~/.ssh/config"))]
    for path in named:
        files.add_named(path, common)
    return [str(top), str(own), settings]


def set_to(settings: str, name: str) -> str:
    """What `git config --get <name>` prints, read from git's listing of its settings (`repository`): the last
    value of the name, "" where there is none."""
    records = (record.partition("\n") for record in settings.split("\0")[1::2])
    return next((value for found, _, value in reversed(list(records)) if found == name), "")


def private_roots(scan, areas: dict) -> list[Path]:
    return [root for name, placed in areas.items() if name not in scan.UNSCANNED for root in placed]


def mark_of(push: list[str], scan) -> tuple[str, Stamps]:
    """(the mark of everything a push's answer goes by, the stamps it was made of).

    The mark is written in decimal digits: sixty-four hex letters beside a name are what the key scan of the
    looks after a call takes for a key."""
    import looked_files
    files = Stamps()
    git = repository(files)
    for folder in guard_folders():
        files.add_tree(folder)
    named = os.environ.get("ANON_WORDS_FILE")
    # the list anon-scan.sh picks when none is named, the operator's, and the one that is named
    for words in (looked_files.list_named(set_to(git[2], "guard.wordlist"), Path.cwd()), guard_places.master_words(),
                  Path(named) if named else None):
        if words is not None:
            files.add_named(Path(words).absolute(), Path(git[0]))
    for table in (scan.public_id_path(), scan.public_table(), scan.public_heads_path(), scan.INDEX,
                  *sorted(scan.PRINTS.glob("*.bin"))):
        files.add(table)
    material = [push,
                sorted([name, value] for name, value in os.environ.items()
                       if name not in PASSING and not name.startswith("GIT_TRACE")),
                git,
                [scan.area_lines(), {name: [str(root) for root in roots] for name, roots in scan.load_areas().items()}],
                [looked_files.program_mark(name) for name in PROGRAMS],
                files.held]
    return str(int(hashlib.sha256(json.dumps(material, default=str).encode()).hexdigest(), 16)), files


def documents_unchanged(scan) -> None:
    """Raises where a private document is not what the scan's tables hold: the scan reads it first."""
    areas = scan.load_areas()
    roots = private_roots(scan, areas)
    if not roots:
        return
    checked = json.loads(scan.SUMMARY.read_text())["checked"]
    index = json.loads(scan.INDEX.read_text()) if scan.INDEX.is_file() else {}
    # asked without recording: the scan that reads a changed document has to find it changed too
    found = scan.found_changes(roots, checked, index, record=False)
    if found is None:
        raise RuntimeError("the documents have to be walked")
    changed, removed = found
    if removed:
        raise RuntimeError("a document is gone")
    ignored, repositories = scan.ignored_folders(areas), scan.Repos()
    for path, _, root in scan.placed_changes(areas, scan.read_names(changed), ignored):
        now = scan.document(path, repositories, root=root)
        if (now[0] if now else None) != (index.get(str(path)) or [None])[0]:
            raise RuntimeError("a document changed")


def object_folders(store: Path) -> list[Path]:
    """The folders a repository's objects lie in: `store` is its git folder. Those it borrows from count too
    (`objects/info/alternates`), since git answers from them as from its own."""
    found = [store / "objects"]
    for folder in found:    # one that is borrowed from may borrow in turn
        try:
            lines = (folder / "info/alternates").read_text(errors="surrogateescape").splitlines()
        except FileNotFoundError:
            continue
        found += [lent for line in lines if line and not line.startswith("#")
                  and (lent := Path(os.path.normpath(folder / line.strip('"')))) not in found]
    return found


def store_changed_since(store: Path, since: int) -> bool:
    """Whether a repository took an object at or after `since`: an object is written into one of the 256 folders
    under `objects`, whose own stamp then says so, or comes in a pack. The git folder is looked at beside them."""
    for folder in (store, *(place for objects in object_folders(store) for place in (objects, objects / "pack"))):
        try:
            with os.scandir(folder) as entries:
                stamps = [folder.stat(), *(entry.stat() for entry in entries)]
        except FileNotFoundError:
            continue
        if any(max(stamp.st_mtime_ns, stamp.st_ctime_ns) >= since for stamp in stamps):
            return True
    return False


def private_stores(scan) -> list[Path]:
    """The object stores of the private repositories same_files.py asks, whatever the destination."""
    areas = scan.load_areas()
    if not private_roots(scan, areas):
        return []
    import repository_stores   # corpus-scan.py has put its folder on the path
    index = json.loads(scan.INDEX.read_text()) if scan.INDEX.is_file() else {}
    return list(repository_stores.private_repositories(scan, areas, set(areas) - scan.UNSCANNED, index))


def private_unchanged(scan, since: int) -> None:
    """Raises where a private document or a private repository may hold what the checks did not see."""
    documents_unchanged(scan)
    if any(store_changed_since(store, since) for store in private_stores(scan)):
        raise RuntimeError("an object store took something")


def beside(function, *arguments):
    """Start function(*arguments) beside this thread. The call of what is returned waits for it to end and raises
    what it raised."""
    import threading
    raised: list[BaseException] = []

    def run() -> None:
        try:
            function(*arguments)
        except BaseException as error:   # a SystemExit of corpus-scan.py too: it is the waiter's to hear
            raised.append(error)

    thread = threading.Thread(target=run)
    thread.start()

    def wait() -> None:
        thread.join()
        if raised:
            raise raised[0]

    return wait


def known_of_github(name: str) -> dict:
    try:
        return json.loads((guard_places.corpus_folder() / name).read_text())
    except FileNotFoundError:
        return {}


def visibility() -> dict[str, str]:
    return {name: answer for name, (answer, _) in known_of_github("visibility.json").items()}


def learned_otherwise(was: dict) -> bool:
    """Whether GitHub answered otherwise for a repository since `was` was read."""
    now = visibility()
    return any(name in now and now[name] != answer for name, answer in was.items())


def kept(entry_file: Path, push: list[str]) -> str | None:
    """What the checks said when they passed this push, or None where that is not to be taken."""
    if not entry_file.is_file():
        return None
    try:
        entry = json.loads(entry_file.read_text())
        if not entry["written"] <= time.time() < entry["until"]:
            return None
        scan = corpus()
        # the documents and the stores are asked while git answers for the mark
        unchanged = beside(private_unchanged, scan, entry["started"])
        if mark_of(push, scan)[0] != entry["mark"]:
            return None
        unchanged()
        if learned_otherwise(entry["visibility"]):
            return None
        if known_of_github("clones.json").get("map", entry["clones"]) != entry["clones"]:
            return None
        said = entry["said"]
    except (Exception, SystemExit):   # no mark, no answer (corpus-scan.py exits on a bad setting)
        return None
    return said if isinstance(said, str) else None


def now_of_the_disk(folder: Path) -> int:
    """The time the file system would give a file written now."""
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    marker = folder / f"{os.getpid()}.started"
    marker.touch(mode=0o600)
    written = marker.stat().st_ctime_ns
    marker.unlink()
    return written


def keep(entry_file: Path, push: list[str], before: tuple[int, set[str], dict], said: str) -> None:
    """Keep the pass of the checks, where everything they went by is what it was before they started: `before`
    is the time then, the files of the guard's folders, and what was known of GitHub."""
    started, listed, seen = before
    scan = corpus()
    mark, files = mark_of(push, scan)
    # written since, or taken away since: the checks may have gone by what is no longer there
    if files.newest >= started or not listed <= files.held.keys() or learned_otherwise(seen):
        return
    now = time.time()
    asked = [when for _, when in known_of_github("visibility.json").values() if now - when < scan.VISIBILITY_TTL]
    entry = {"mark": mark, "started": started, "written": now, "until": min([now, *asked]) + scan.VISIBILITY_TTL,
             "said": said, "visibility": visibility(),
             "clones": known_of_github("clones.json").get("map", {})}
    folder = entry_file.parent
    partial = folder / f"{entry_file.stem}.{os.getpid()}.partial"
    partial.touch(mode=0o600)
    partial.write_text(json.dumps(entry))
    os.replace(partial, entry_file)
    for old in folder.iterdir():
        try:
            if now - old.stat().st_mtime > scan.VISIBILITY_TTL:
                old.unlink()
        except FileNotFoundError:
            pass


def keep_apart(entry_file: Path, push: list[str], before: tuple[int, set[str], dict], said: str) -> None:
    """keep(), in a process of its own, so that the push does not wait for it. It holds none of the push's
    descriptors, and what goes wrong in it keeps nothing."""
    apart = os.environ.get("GUARD_PUSH_KEEP_NOW") != "1"
    if apart:
        if os.fork():
            return
        os.setsid()
        null = os.open(os.devnull, os.O_RDWR)
        for descriptor in (0, 1, 2, 3):
            os.dup2(null, descriptor)
    try:
        keep(entry_file, push, before, said)
    except (Exception, SystemExit):   # nothing is kept; the answer stands, the checks ran
        pass
    if apart:
        os._exit(0)


def run_checks(remote: str, url: str, refs: str) -> tuple[int, str, bool]:
    """Run pre-push's checks on the push: (their exit, what they said, whether they keep it from being kept)."""
    flag_read, flag_write = os.pipe()
    os.dup2(flag_write, UNKEPT)
    said = bytearray()
    child = subprocess.Popen(["bash", str(GUARD / "git-hooks/pre-push"), remote, url, "--checks"],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, pass_fds=(UNKEPT,))
    child.stdin.write(refs.encode(errors="surrogateescape"))
    child.stdin.close()
    while chunk := child.stdout.read1(65536):
        os.write(3, chunk)
        said += chunk
    status = child.wait()
    os.close(UNKEPT)
    os.close(flag_write)
    os.set_blocking(flag_read, False)
    try:
        unkept = bool(os.read(flag_read, 16))
    except BlockingIOError:
        unkept = True   # something still holds the descriptor: nothing is known of what it will say
    return status, said.decode(errors="replace"), unkept


def main(argv: list[str]) -> int:
    folder = kept_folder()
    if folder is None or len(argv) != 2:
        return 0
    refs = sys.stdin.read()
    push = [*argv, refs]
    place = json.dumps([push, os.getcwd(), os.environ.get("GIT_DIR")])
    entry_file = folder / f"{hashlib.sha256(place.encode()).hexdigest()}.json"
    said = kept(entry_file, push)
    if said is not None:
        os.write(3, (said + "[pre-push] this push passed every check a moment ago and nothing they go by has "
                     "changed: they were not run again\n").encode(errors="replace"))
        print("passed")
        return 0
    before = (now_of_the_disk(folder), {path for place in guard_folders() for path in tree(place)}, visibility())
    status, said, unkept = run_checks(*argv, refs)
    print("passed" if status == 0 else "refused", flush=True)
    if status == 0 and not unkept:
        keep_apart(entry_file, push, before, said)
    return 0


if __name__ == "__main__":
    try:
        status = main(sys.argv[1:])
    except (Exception, SystemExit):   # no mark, no answer: the checks run
        status = 1
    sys.exit(status)
