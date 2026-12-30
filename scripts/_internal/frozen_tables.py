"""The tables of private documents as the machine has them, for a version's scan to judge with: a small copy of
them, and the scan told neither to walk nor to rebuild.

Used by `after_notices.py`. The copy a hook judges in names other folders than the machine's, so the scan would take
its tables for another machine's and build them anew, which takes minutes. Only the exported tree, thrown away with
the count, is changed: definitions put ahead of its entry point take the place of those that walk, catch up, rebuild
or write. The prints kept per document, a file for every document, are read where the machine keeps them and not
copied; nothing that would write them is left in the changed scan.
"""
from __future__ import annotations

import re
import sys
import textwrap
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
import guard_places  # noqa: E402
import new_stops_cache  # noqa: E402
import new_stops_clone  # noqa: E402
import new_stops_versions  # noqa: E402

SCAN_FILE = Path("scanners/corpus/corpus-scan.py")
ENTRY_LINE = 'if __name__ == "__main__":'
#: What of the tables a scan that writes none of them reads: the files at the top, the lists of the Drive folders,
#: each store's tables and its two lists of documents.
READ_FILES = ("*", "drive/**/*", "prints-*/*", "prints-*/docs/index.json", "prints-*/docs/folders.json")
#: Each function replaced, and what stands in for it. Each takes whatever a version's scan hands it.
STAND_INS = {
    "catch_up": "def catch_up(areas, summary, *arguments, **options):\n    return summary\n",
    "fits": "def fits(*arguments, **options):\n    return True\n",
    "walk_apart": "def walk_apart(summary, *arguments, **options):\n    return summary\n",
    "current_public": ("def current_public(*arguments, **options):\n"
                       "    table = read_table(public_table()) if public_table().is_file() else array(\"Q\")\n"
                       "    return table, read_public_id()\n"),
    "rebuild_public_apart": "def rebuild_public_apart():\n    return None\n",
    "_build_locked": "def _build_locked(*arguments, **options):\n    raise NotBuilt(\"the tables are frozen\")\n",
    "document_prints": "def document_prints(*arguments, **options):\n    raise NotBuilt(\"the tables are frozen\")\n",
}


def copy_tables(copy: Path) -> None:
    """Clone into `copy` what a frozen scan reads of the machine's tables."""
    real = guard_places.corpus_folder()
    copy.mkdir(parents=True, exist_ok=True)
    for pattern in READ_FILES:
        for source in real.glob(pattern):
            if not source.is_file():
                continue
            target = copy / source.relative_to(real)
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                new_stops_clone.clone_file(str(source), str(target))
            except new_stops_clone.CloneError as error:
                raise new_stops_cache.CacheError(f"the tables of private documents cannot be copied as clones "
                                                 f"({error}): nothing is counted") from None


def freeze(tree: Path) -> None:
    """Put the stand-ins into the scan of the version in `tree`, to take effect where the machine has tables (where
    it has none, the scan builds them in the copy as it would anywhere). A version without a scan is left as it is;
    one whose scan lacks a function to stand in for is refused, since it would rebuild or write the tables."""
    scan = tree / SCAN_FILE
    if not scan.is_file():
        return
    text = scan.read_text(encoding="utf-8")
    missing = [name for name in STAND_INS if len(re.findall(rf"^def {name}\(", text, re.MULTILINE)) != 1]
    if missing:
        raise new_stops_versions.VersionError(f"{SCAN_FILE} of the version has no single {', '.join(missing)}: "
                                              "its tables would be built anew, nothing is counted")
    documents = f"    DOCS = Path({str(guard_places.corpus_folder())!r}) / PRINTS.name / \"docs\"\n"
    block = "if SUMMARY.is_file():\n" + documents + textwrap.indent("".join(STAND_INS.values()), "    ")
    new_stops_versions.replace_line(tree, SCAN_FILE, ENTRY_LINE, f"{block}\n\n{ENTRY_LINE}")
