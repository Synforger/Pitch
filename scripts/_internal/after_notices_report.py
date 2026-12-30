"""What after-notices prints of the writes it replayed: counts and times, never a path, a word or a line.

Used by `after_notices.py`. Nothing here reads a file, so a test calls it as it is.
"""
from __future__ import annotations

import collections
import math
import re
import statistics

from after_notices_replay import ERROR, FAILED, REPLAYED, STOPPED, UNKNOWN, Written

#: The kinds of a notice, each with what a notice of it says. A watch may also name the kind itself, in brackets.
KINDS = {
    "names": re.compile(r"word list|holds? a word|flagged identifier|\bit names\b|\[names\]"),
    "copies": re.compile(r"private area|private documents|belongs to a boundary other than|\[copies\]"),
    "place": re.compile(r"belongs? to another boundary|outside what (?:it|this session) read|\[place\]"),
    "secret": re.compile(r"\bsecrets?\b|\[secret\]"),
}
#: A notice of no kind above, such as a file that could not be read.
OTHER_KIND = "other"
#: A word that is a path: a folder's name must not give a notice its kind.
PATH_WORD = re.compile(r"\S*/\S*")
#: The share of the calls the higher of the two times holds.
HIGH_SHARE = 0.95
#: The seconds one write, or one other call, is reckoned to take.
SECONDS_PER_WRITE = 0.8
SECONDS_PER_OTHER_CALL = 0.5
SECONDS_PER_MINUTE = 60


def kinds_of(notice: str) -> set[str]:
    """The kinds a notice tells of."""
    text = PATH_WORD.sub(" ", notice)
    return {kind for kind, said in KINDS.items() if said.search(text)} or {OTHER_KIND}


def plan_line(*, record_count: int, call_count: int, write_count: int, other_count: int, workers: int,
              sample_count: int) -> str:
    """The line that says, before any judging, how much there is to replay and about how long that takes."""
    side_by_side = (write_count * SECONDS_PER_WRITE + other_count * SECONDS_PER_OTHER_CALL) / workers
    minutes = (side_by_side + min(sample_count, write_count) * SECONDS_PER_WRITE) / SECONDS_PER_MINUTE
    return (f"{write_count} writing calls of {call_count} calls in {record_count} records; {other_count} other calls "
            f"are replayed for what they mark; takes about {minutes:.1f} min")


def time_line(label: str, seconds: list[float]) -> str:
    """The median and the high share of some times."""
    ordered = sorted(seconds)
    high = ordered[math.ceil(HIGH_SHARE * len(ordered)) - 1]
    return f"seconds {label}\tmedian={statistics.median(ordered):.2f} p95={high:.2f}"


def report_lines(written: list[Written], timed: list[Written], *, record_count: int, call_count: int,
                 shell_count: int) -> list[str]:
    """The lines of the count: what became of the writes of `written`, and the times of those of `timed`, which were
    judged one at a time."""
    outcomes = collections.Counter(each.outcome for each in written)
    notices = [each for each in written if each.notice]
    kinds = collections.Counter(kind for each in notices for kind in kinds_of(each.notice))
    lines = [
        f"records {record_count} / calls {call_count} / writes {len(written)}",
        f"replayed={outcomes[REPLAYED]} stopped={outcomes[STOPPED]} failed={outcomes[FAILED]} errors={outcomes[ERROR]}",
        f"not replayed={outcomes[UNKNOWN] + shell_count} edit={outcomes[UNKNOWN]} bash={shell_count}",
        f"heredoc={sum(each.heredoc for each in written)} notices={sum(each.heredoc for each in notices)}",
        f"partial={sum(each.partial for each in written)} notices={sum(each.partial for each in notices)}",
        f"refused={sum(each.refused for each in written)} notices={sum(each.refused for each in notices)}",
        f"notices={len(notices)} notes={sum(each.noted for each in written)}",
        "kind\t" + " ".join(f"{kind}={kinds[kind]}" for kind in (*KINDS, OTHER_KIND)),
    ]
    days: dict[str, list[Written]] = collections.defaultdict(list)
    for each in written:
        days[each.day].append(each)
    lines += [f"day\t{day}\twrites={len(found)} notices={sum(bool(each.notice) for each in found)}"
              for day, found in sorted(days.items())]
    both = [each for each in timed if each.before_seconds is not None and each.after_seconds is not None]
    if both:
        lines.append(f"timed {len(both)} writes one at a time")
        lines.append(time_line("before", [each.before_seconds for each in both]))
        lines.append(time_line("after", [each.after_seconds for each in both]))
        lines.append(time_line("both", [each.before_seconds + each.after_seconds for each in both]))
    return lines
