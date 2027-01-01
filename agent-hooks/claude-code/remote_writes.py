"""Whether a command run on another machine by ssh keeps to the folders of areas there: it writes only into them, or
only reads them.

outgoing.py (shell_sends) asks, for an ssh line that names such a folder. Where the answer is no, or it cannot be told,
the send is judged by the machine's own line too: a folder's name in an argument, a comment or the input is no send
into it.

Judgement of the text of a command: it reads no file and asks no one. What it does not know (another program, a path a
variable spells, a substitution, a comment) counts as leaving the folders.
"""
from __future__ import annotations

import posixpath
import re
import shlex
from collections.abc import Callable
from later import later_pattern

#: Programs that change each path they name.
CHANGERS = frozenset({"mkdir", "touch", "rm", "rmdir", "truncate"})
#: Programs that print what they read: of the paths they name, or of what a pipe feeds them.
READERS = frozenset({"cat", "ls", "head", "tail", "wc", "stat", "file", "du", "grep", "sed", "find", "diff", "cmp",
                     "sort", "uniq", "cut", "nl", "sha256sum", "shasum", "md5sum", "readlink", "realpath", "test", "["})
#: Their options whose value is the next word.
VALUED = {"head": frozenset({"-n", "-c"}), "tail": frozenset({"-n", "-c"}), "truncate": frozenset({"-s"}),
          "mkdir": frozenset({"-m"}), "du": frozenset({"-d"}), "cut": frozenset({"-d", "-f", "-c"}),
          "grep": frozenset({"-A", "-B", "-C", "-m"})}
#: Of `find`, what runs a command or writes a file.
FIND_ACTS = frozenset({"-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls"})
#: Of git, what reads or changes the repository it runs in and sends nothing anywhere else.
GIT_STAYING = frozenset({"status", "log", "diff", "show", "branch", "rev-parse", "ls-files", "add", "commit",
                         "checkout", "switch", "merge", "pull", "fetch", "init"})
#: A shell that reads the commands it runs from its input.
SHELL_OF_INPUT = later_pattern(r"(?:bash|sh|zsh)(?:\s+-[eux]*s?[eux]*(?:\s+pipefail)?)*")
ENDS = frozenset({";", "&&", "||", "|", "&", "|&", "(", ")", ";;"})
HEREDOC = re.compile(r"(?<!<)<<-?\s*(\\?)(['\"]?)([A-Za-z_]\w*)\2")


def keeps_inside(command: str, fed: str, inside: Callable[[str], bool]) -> bool:
    """Whether `command`, run there with `fed` on its standard input ("" for none), writes only into folders `inside`
    takes, or only reads them, and uses one of them at all. `inside` is asked about a path written from / or ~/."""
    if fed and (not command.strip() or SHELL_OF_INPUT.fullmatch(command.strip())):
        command, fed = fed, ""
    if "$(" in command or "`" in command:
        return False
    try:
        text, bodies = _without_heredocs(command.replace("\\\n", ""))
        words = _words(text)
    except ValueError:
        return False
    walk = _Walk(inside, fed=bool(fed or bodies))
    segment: list[str] = []
    for word in [*words, ";"]:
        if word not in ENDS:
            segment.append(word)
            continue
        if not walk.run(segment, piped_on=word in ("|", "|&")):
            return False
        segment = []
        walk.group(word)
    return walk.used and not walk.held


def _without_heredocs(command: str) -> tuple[str, int]:
    """(the command with the bodies of its heredocs taken out, how many it has): a body is input of the command its
    opening line runs."""
    kept, waiting, count = [], [], 0
    for line in command.split("\n"):
        if waiting:
            if line.strip() == waiting[0]:
                waiting.pop(0)
            continue
        for found in HEREDOC.finditer(line):
            if not (found.group(1) or found.group(2)) and re.search(r"\$\(|`", command):
                raise ValueError("a body the shell runs part of")
            waiting.append(found.group(3))
            count += 1
        kept.append(HEREDOC.sub(" ", line))
    if waiting:
        raise ValueError("a heredoc that is not closed")
    return "\n".join(kept), count


def _words(text: str) -> list[str]:
    """The words of a command, its operators as words of their own. Raises ValueError on a comment."""
    words: list[str] = []
    for line in text.split("\n"):
        lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        lexer.commenters = ""
        found = list(lexer)
        if any(word.startswith("#") for word in found):
            raise ValueError("a comment goes with the command")
        words += [*found, ";"]
    return words


class _Walk:
    """The commands of one line, in order: where they stand, and whether what was sent is still to be put somewhere."""

    def __init__(self, inside: Callable[[str], bool], *, fed: bool) -> None:
        self._inside = inside
        self._folder = "~"
        self._outer: list[str] = []
        self.used = False       # a folder of an area was read or written
        self.held = fed         # what was sent stands in the input or a pipe, not yet written into a folder
        self._piped = False

    def group(self, word: str) -> None:
        if word == "(":
            self._outer.append(self._folder)
        elif word == ")" and self._outer:
            self._folder = self._outer.pop()

    def run(self, segment: list[str], *, piped_on: bool) -> bool:
        """Whether one command keeps inside."""
        words, outputs, inputs, here = self._redirects(segment)
        if words is None or not all(self._takes(target) or target == "/dev/null" for target in outputs + inputs):
            return False
        writes = any(target != "/dev/null" for target in outputs)
        self.used = self.used or writes or any(target != "/dev/null" for target in inputs)
        self.held = self.held or here
        piped, self._piped = self._piped, piped_on
        if not words:
            return not writes or not self.held
        program, args = posixpath.basename(words[0]), words[1:]
        paths = self._paths(program, args)
        if program in ("echo", "printf"):
            self.held = not writes
            return writes or piped_on
        if program in ("true", ":") and not args or program == "set" and all(
                word.startswith("-") or word == "pipefail" for word in args):
            return True
        if program == "cd":
            if paths is None or len(paths) != 1 or not self._takes(paths[0]):
                return False
            self._folder, self.used = self._absolute(paths[0]), True
            return True
        if paths is None or not all(map(self._takes, paths)):
            return False
        self.used = self.used or bool(paths)
        if program == "tee":
            self.held = False
            return bool(paths)
        if program in READERS:
            takes_input = not paths or "-" in args
            if takes_input and writes:
                self.held = False
            if takes_input and not (writes or piped or here or inputs or self.held):
                return False
            return True
        if program == "tar" and any("x" in word for word in args[:1]):
            self.held = False
        if program == "dd":
            self.held = False
        return program in CHANGERS or program in ("chmod", "cp", "mv", "tar", "dd", "git") and bool(paths)

    def _redirects(self, segment: list[str]) -> tuple[list[str] | None, list[str], list[str], bool]:
        """(the words of a command, where its output goes, what `<` reads, whether a here-string feeds it); None for
        the words where a redirection has no target."""
        words, outputs, inputs, here = [], [], [], False
        at = 0
        while at < len(segment):
            word = segment[at]
            if word and set(word) <= set("<>&") and set(word) & set("<>"):
                if words and words[-1].isdigit():
                    words.pop()
                if at + 1 >= len(segment):
                    return None, [], [], False
                target = segment[at + 1]
                if word == "<<<":
                    here = True
                elif word.startswith("<"):
                    inputs.append(target)
                elif not (word.endswith("&") and target.isdigit()):
                    outputs.append(target)
                at += 2
                continue
            words.append(word)
            at += 1
        return words, outputs, inputs, here

    def _paths(self, program: str, args: list[str]) -> list[str] | None:
        """The words of a command that name paths, or None where one of its words does something else."""
        # an option may hold the place it writes to (`--output=/tmp/x`, `-o/tmp/x`, `cp -t /tmp`)
        if any(word.startswith("-") and "/" in word for word in args) or program in ("cp", "mv") and any(
                re.fullmatch(r"-[A-Za-z]*t|--target-directory", word) for word in args):
            return None
        if program == "git":
            folder = args[1] if args[:1] == ["-C"] and len(args) > 2 else None
            rest = args[2:] if folder else args
            return [folder or "."] if rest and rest[0] in GIT_STAYING else None
        if program == "find":
            if FIND_ACTS & set(args):
                return None
            ends = next((at for at, word in enumerate(args) if word.startswith("-")), len(args))
            return args[:ends]
        if program == "dd":
            return [word[3:] for word in args if word.startswith(("of=", "if="))]
        if program == "tar":
            places = [args[at + 1] for at, word in enumerate(args[:-1]) if word == "-C"]
            archives = [args[at + 1] for at, word in enumerate(args[:-1]) if word.lstrip("-").endswith("f")]
            return places + [name for name in archives if name != "-"] if places else None
        operands, valued = [], False
        for word in args:
            if valued:
                valued = False
            elif word in VALUED.get(program, ()):
                valued = True
            elif program == "sed" and word.startswith(("-i", "--in-place")):
                return None
            elif not word.startswith("-") or word == "-":
                operands.append(word)
        if program == "chmod":
            return operands[1:]
        if program in ("grep", "sed") and operands:
            if program == "sed" and re.search(r"(?:^|[;/}\s])[we]\s", operands[0]):
                return None
            operands = operands[1:]
        if program == "cp":
            return operands[-1:] if len(operands) > 1 else None
        if program == "test" or program == "[":
            return [word for word in operands if "/" in word]
        return [word for word in operands if word != "-"]

    def _absolute(self, path: str) -> str:
        """`path` from / or ~/, as the folder the line stands in leads it."""
        if not path.startswith(("/", "~")):
            path = posixpath.join(self._folder, path)
        if path.startswith("~/"):
            return "~" + posixpath.normpath("/" + path[2:])
        return posixpath.normpath(path)

    def _takes(self, path: str) -> bool:
        return "$" not in path and self._inside(self._absolute(path))
