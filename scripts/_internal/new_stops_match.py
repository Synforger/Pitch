"""Which tool calls a count of new stops takes in, and how it states what two versions of the guard said.

Used by `new_stops.py`. Nothing here reads a file or runs a command, so a test calls it as it is.
"""
from __future__ import annotations

import collections
import fnmatch
import json
import os
import re
from collections.abc import Iterable

#: What a judgement says of a refused call, whatever the hook's own word for it is.
STOP = "stop"
HOOK_REFUSAL = "deny"
#: The head of a call's text that `--show` prints.
SHOWN_CHARACTERS = 80
#: Stands for a refusal whose reason fits no kind.
NO_KIND = "-"
#: Kinds told by words of the reason, the first that fits: a session that read inside an area writing or sending
#: outside it (`carry`), the handoff folder, a word list, a send, a place closed to all, the guard's own lines.
FINER_KINDS = (
    ("handoff", ("passes only as a handoff", "is in a handoff folder")),
    ("carry", ("has read inside",)),
    ("words", ("word list",)),
    ("send", ("not sent to", "blocked for sending")),
    ("closed", ("closed to every session",)),
    ("own", ("an agent does not",)),
)
NOTHING_MATCHED = "no command matched"
NOTHING_COMPARED = "nothing to compare"
#: The seconds one version's judgement of one call is reckoned to take.
SECONDS_PER_JUDGEMENT = 0.5
SECONDS_PER_MINUTE = 60
SHELL_TOOL = "Bash"
#: The argument of each file tool that names the place it works on.
PLACE_ARGUMENTS = {"Read": "file_path", "Edit": "file_path", "Write": "file_path", "MultiEdit": "file_path",
                   "NotebookEdit": "notebook_path", "Grep": "path", "Glob": "path"}


def finer_kind(reason: str) -> str:
    """The kind of a reason by what it says, for one hook_verdicts.py gives no kind; '' when none fits."""
    return next((kind for kind, said in FINER_KINDS if any(words in reason for words in said)), "")


def compile_pattern(text: str) -> re.Pattern[str]:
    """The regular expression a `--match` or `--with` names."""
    return re.compile(text)


def stated(verdict: str) -> str:
    """The verdict as the count writes it: `stop` for the hook's refusal, the hook's own word otherwise."""
    return STOP if verdict == HOOK_REFUSAL else verdict


def named_place(tool: str, arguments: dict, cwd: str) -> str | None:
    """The path a file tool's call names, from the folder of the call; None for another tool, or a call naming none."""
    argument = PLACE_ARGUMENTS.get(tool)
    place = arguments.get(argument) if argument else None
    return os.path.join(cwd, os.path.expanduser(place)) if isinstance(place, str) and place else None


def matched_text(tool: str, arguments: dict, cwd: str) -> str:
    """What `--match` and `--with` search in a call: the command of a shell call, the path of a file tool's (the
    call's folder when a search names none), the input as JSON of any other."""
    if tool == SHELL_TOOL:
        return str(arguments.get("command", ""))
    if tool in PLACE_ARGUMENTS:
        return named_place(tool, arguments, cwd) or cwd
    return json.dumps(arguments, ensure_ascii=False, sort_keys=True)


def is_picked(tool: str, text: str, *, tools: list[str], matches: list[re.Pattern[str]],
              required: re.Pattern[str] | None) -> bool:
    """Whether the count takes a call in: its tool fits a `--tool` glob (every tool when none is given), one of the
    `--match` patterns finds its text, and so does `--with` when given."""
    if tools and not any(fnmatch.fnmatchcase(tool, glob) for glob in tools):
        return False
    return any(pattern.search(text) for pattern in matches) and (required is None or required.search(text) is not None)


def matched_line(*, record_count: int, command_count: int, matched_count: int, replay_counts: list[int],
                 workers: int) -> str:
    """The line that says, before any judging, how many calls the patterns picked, how many are replayed to judge them
    (`replay_counts`: per conversation) and about how long that takes: two versions of every call share the workers,
    and one conversation's calls run one after another."""
    judgements_in_a_row = max(2 * sum(replay_counts) / workers, max(replay_counts, default=0))
    minutes = judgements_in_a_row * SECONDS_PER_JUDGEMENT / SECONDS_PER_MINUTE
    return (f"matched {matched_count} of {command_count} commands in {record_count} records; "
            f"replaying {sum(replay_counts)} calls, judging takes about {minutes:.1f} min")


def kept_line(*, kept_count: int, total_count: int) -> str:
    """How many of the judgements of a conversation by a version are read from earlier runs."""
    return f"new-stops: {kept_count} of {total_count} judgements of a conversation by a version are kept and read again"


def progress_line(*, done_count: int, conversation_count: int) -> str:
    """How many conversations both versions have judged, of those the count replays."""
    return f"judged {done_count} of {conversation_count} conversations"


def pair_text(pairs: Iterable[tuple[str, str]]) -> str:
    """How many calls each pair (verdict before, verdict after) holds: `pass->stop=3 stop->stop=1`."""
    counts = collections.Counter(pairs)
    return " ".join(f"{before}->{after}={count}" for (before, after), count in sorted(counts.items()))


def summary_lines(*, record_count: int, command_count: int, matched_count: int,
                  pairs: Iterable[tuple[str, str]]) -> list[str]:
    """The two lines the count opens with: what was read, and the pairs of verdicts."""
    nothing = NOTHING_COMPARED if matched_count else NOTHING_MATCHED
    return [f"records {record_count} / commands {command_count} / matched {matched_count}", pair_text(pairs) or nothing]


def kind_of_change(before_kind: str, after_kind: str, after_verdict: str) -> str:
    """The kind of the reason of the refusal a change is about: the new version's when it refuses, else the old one's."""
    kind = after_kind if after_verdict == STOP else before_kind
    return kind or NO_KIND


def change_line(number: int, before: str, after: str, kind: str, text: str | None) -> str:
    """One call whose verdict changed: its number, the verdicts, the kind of the reason, and its head when asked."""
    fields = [str(number), before, after, kind]
    if text is not None:
        fields.append(text[:SHOWN_CHARACTERS].replace("\n", " "))
    return "\t".join(fields)


def missing_line(*, missing_count: int, changed_count: int) -> str:
    """How many counted calls name a place that is gone, and how many of those changed their verdict: the others are
    in no pair."""
    return f"missing={missing_count} changed={changed_count}"


def group_lines(label: str, changes: Iterable[tuple[str, str, str]]) -> list[str]:
    """One line for each name among the changes (name, verdict before, verdict after): the label, the name, its pairs."""
    grouped: dict[str, list[tuple[str, str]]] = collections.defaultdict(list)
    for name, before, after in changes:
        grouped[name].append((before, after))
    return [f"{label}\t{name}\t{pair_text(pairs)}" for name, pairs in sorted(grouped.items())]
