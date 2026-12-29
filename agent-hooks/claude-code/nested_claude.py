"""Whether a command starts a Claude Code session of its own, and which files are Claude Code's settings,
for the entry guard (`area-guard.py`).

A session an agent starts by hand has its own hooks, settings folder and environment: it can leave the
guard's hooks out (`CLAUDE_CONFIG_DIR`, `--setting-sources`, `--settings`), or run with the guard's
settings, marks and work folder swapped for its own (`GUARD_CONFIG_DIR`, `AREA_GUARD_STATE`,
`GUARD_WORK_FOLDER`, `AGENT_CHILD`). A settings file an agent writes can switch the hooks off for the
session that reads it (`disableAllHooks`). So the guard refuses the call that starts a session, whatever
the environment and the flags say, and the call that writes a settings file, whatever it writes.

Only the words of a command are read here: the judgements take no file, no state and no environment, so a
test calls them directly. `area-guard.py` reads the command line into words and the files it runs, and asks
`session_started_by` about each program it finds; it asks `is_claude_settings` about each path a call writes.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shlex
from pathlib import Path

import guard_registration
from calls import program_runs

#: The first arguments of `claude` that start no session: they print, update or sign in and end (`setup-token` is
#: the operator's sign-in, which the credential check judges). A variable set before the program does not change
#: that, so `CLAUDE_CONFIG_DIR=<dir> claude doctor` passes too.
HELPER_ARGUMENTS = frozenset({"--version", "-v", "--help", "-h", "doctor", "update", "setup-token"})
#: What follows `mcp` where `claude mcp` only lists the servers it knows: `mcp serve` and `mcp add` are not these.
MCP_LISTINGS = frozenset({"list", "get"})
#: The package `npx`, `bunx` and `pnpm dlx` run to start a session.
PACKAGE = "@anthropic-ai/claude-code"
#: The file of the launcher of a machine's agents, which starts a session with the settings of its account.
LAUNCHER_FILE = "claude-launch.py"
#: The distribution script: it copies the one settings truth into every config folder.
DISTRIBUTION_SCRIPT = "sync-claude-settings.sh"
#: The test of the distribution script: it runs the script on a throwaway home, so it writes settings files there.
DISTRIBUTION_TEST = "test-sync-claude-settings.sh"
#: The distribution script and its test: the scripts of an agent's tools that may write Claude Code's settings, as
#: that agent committed them. The script is judged by its truths (distribution_refusal); the test runs on made-up ones.
DISTRIBUTION_SCRIPTS = (DISTRIBUTION_SCRIPT, DISTRIBUTION_TEST)

#: The settings truths the distribution script copies, from the root of the agent's repository: the one of every
#: config folder, and the one of the agent's own project settings.
TRUTH_FILES = ("templates/claude-settings.json", "templates/claude-settings.local.json")

_NODE_RUNNERS = frozenset({"node", "bun", "deno"})
_PYTHON = re.compile(r"python[\d.]*")
_CLI_OF_PACKAGE = re.compile(r"claude-code/(?:cli|bin)|" + re.escape(PACKAGE))
_ASSIGNMENT = re.compile(r"[A-Za-z_]\w*\+?=.*", re.S)
_SETTINGS_NAME = re.compile(r"settings[^/]*\.json")
#: The folder a project's or an account's Claude Code settings sit in: `.claude`, `.claude-work`, ...
_SETTINGS_FOLDER_PREFIX = ".claude"

SESSION_WHY = ("a session it starts has its own hooks, settings and environment, so it can leave the guard "
               "out or swap the guard's settings, marks and owner. Open a tab with `tabs new` "
               "(`claude --version`, `-h`, `doctor`, `update` and `mcp list` start no session and pass)")
SETTINGS_WHY = ("Claude Code's settings (the hooks and `disableAllHooks` among them) are written by the "
                "operator or by the distribution script `sync-claude-settings.sh`")
REMOVAL_WHY = ("a tab opened after it has no hooks: Claude Code's settings are kept by the operator and the "
               "distribution script `sync-claude-settings.sh`")
UNPLACED_WHY = ("the folder it comes to is not told (a `..` goes back from a word the command does not spell), so it may "
                "be a `.claude` folder's; " + SETTINGS_WHY)
LINK_WHY = ("a link to Claude Code's settings lets a later write reach them; " + SETTINGS_WHY)
TRUTH_WHY = ("the distribution script copies the settings truths as they are, so it runs only while they keep "
             "the hooks on and register the guard")


def session_started_by(words: list[str], launchers: frozenset[str] = frozenset()) -> str | None:
    """What a simple command starts of a Claude Code session, named as the command spells it, or None.
    `words` start at the program (a variable, `env`, `sudo`, `nice` ... already taken off). `launchers` are
    the names of the commands that start an agent's session from a shell: one is named like the agent's
    folder, so the caller hands over the names of the folders of the agents.

    The session starters are `claude` (by name or by path), the package run by `npx` or `bunx`
    (`program_words` hands it over as the program), a runtime that runs the package's `cli`, the
    launcher file and a command of `launchers`. A runtime or python starts one only when the file it runs is the
    package's cli or the launcher file (`program_runs.run_of` says which file, past the runtime's own options): one named
    after code python reads from standard input (`python3 - <launcher>`), from a word (`-c`) or as a module is an
    argument of that code. The first three start none when their first argument is one of
    HELPER_ARGUMENTS (`claude --version`); the launcher file and a launcher start one whatever they are given."""
    if not words:
        return None
    name = os.path.basename(words[0]).casefold()
    if name == "claude" or words[0].startswith(PACKAGE):
        return _unless_helper(words[0], words[1:])
    if name in _NODE_RUNNERS:
        run = program_runs.run_of(words, "", None)
        return _unless_helper(f"{words[0]} {run[1]}", run[2]) if run and _CLI_OF_PACKAGE.search(run[1]) else None
    if name == LAUNCHER_FILE or (_PYTHON.fullmatch(name) and (run := program_runs.run_of(words, "", None)) is not None
                                 and os.path.basename(run[1]) == LAUNCHER_FILE):
        return LAUNCHER_FILE
    if words[0] in launchers or os.path.basename(words[0]) in launchers:
        return words[0]
    return None


#: The calls whose first argument is the list of words a command is.
_TAKE_A_LIST = frozenset(f"subprocess.{name}" for name in ("run", "Popen", "call", "check_call", "check_output"))
#: The calls of asyncio that run a command: its words one by one, or one string a shell runs.
_TAKE_WORDS = "asyncio.create_subprocess_exec"
_TAKE_A_STRING = "asyncio.create_subprocess_shell"
#: A word of a command line the code does not hold.
_UNHELD = "_"


def python_command_lines(code: str) -> list[str]:
    """The command lines Python code runs in the spellings the guard's reading of code
    (code_writes.python.commands_run) does not put together, for the judgement of what starts a session: asyncio's
    calls, a list of words added up (`+`, `+=`, `append`, `extend`), a program asked of `shutil.which`, and this
    Python (`sys.executable`) running a file. A name is read as what the lines above it gave it. Code that does not
    parse runs nothing it can tell."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return []
    reader = _Commands()
    nodes = [node for node in ast.walk(tree) if hasattr(node, "lineno")]
    for node in sorted(nodes, key=lambda node: (node.lineno, node.col_offset)):
        reader.read(node)
    return reader.lines


class _Commands:
    """What the lines of one file of Python give its names, and the command lines its calls run."""

    def __init__(self) -> None:
        self.lines: list[str] = []
        self._imported: dict[str, str] = {}         # a name an import binds -> what it names
        self._values: dict[str, str | list[str]] = {}

    def read(self, node: ast.AST) -> None:
        if isinstance(node, ast.Import):
            self._imported.update({alias.asname: alias.name for alias in node.names if alias.asname})
        elif isinstance(node, ast.ImportFrom):
            self._imported.update({alias.asname or alias.name: f"{node.module}.{alias.name}" for alias in node.names})
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    self._give(target.id, self._words(node.value) or self._word(node.value))
        elif isinstance(node, ast.AugAssign) and isinstance(node.op, ast.Add) and isinstance(node.target, ast.Name):
            self._add(node.target.id, self._words(node.value))
        elif isinstance(node, ast.Call):
            self._call(node)

    def _give(self, name: str, value: str | list[str] | None) -> None:
        if value is None:
            self._values.pop(name, None)
        else:
            self._values[name] = value

    def _add(self, name: str, words: list[str] | None) -> None:
        if isinstance(held := self._values.get(name), list):
            self._values[name] = [*held, *(words or [_UNHELD])]

    def _call(self, call: ast.Call) -> None:
        func = call.func
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and call.args:
            if func.attr == "append":
                self._add(func.value.id, [self._word(call.args[0]) or _UNHELD])
            elif func.attr == "extend":
                self._add(func.value.id, self._words(call.args[0]))
        name = self._dotted(func)
        if name in _TAKE_A_LIST:
            given = call.args[0] if call.args else next((k.value for k in call.keywords if k.arg == "args"), None)
            self._run(self._words(given))
        elif name == _TAKE_WORDS:
            self._run([word for arg in call.args for word in self._spread(arg)])
        elif name == _TAKE_A_STRING and call.args and (line := self._word(call.args[0])):
            self.lines.append(line)

    def _run(self, words: list[str] | None) -> None:
        if words and words[0] != _UNHELD:
            self.lines.append(shlex.join(words))

    def _dotted(self, node: ast.AST) -> str:
        if isinstance(node, ast.Name):
            return self._imported.get(node.id, node.id)
        if isinstance(node, ast.Attribute) and (base := self._dotted(node.value)):
            return f"{base}.{node.attr}"
        return ""

    def _word(self, node: ast.AST | None) -> str | None:
        """The one word a piece of code stands for, or None when the code does not hold it."""
        if isinstance(node, ast.Constant):
            return node.value if isinstance(node.value, str) else None
        if isinstance(node, ast.Name) and isinstance(held := self._values.get(node.id), str):
            return held
        if isinstance(node, ast.Call) and node.args and self._dotted(node.func) in ("shutil.which", "str"):
            return self._word(node.args[0])
        return "python3" if self._dotted(node) == "sys.executable" else None

    def _words(self, node: ast.AST | None) -> list[str] | None:
        """The list of words a piece of code stands for, or None when it is no list this reads."""
        if isinstance(node, (ast.List, ast.Tuple)):
            return [word for each in node.elts for word in self._spread(each)]
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left = self._words(node.left)
            return None if left is None else [*left, *(self._words(node.right) or [_UNHELD])]
        held = self._values.get(node.id) if isinstance(node, ast.Name) else None
        return list(held) if isinstance(held, list) else None

    def _spread(self, node: ast.AST) -> list[str]:
        """The words one element of a list or one argument stands for."""
        if isinstance(node, ast.Starred):
            return self._words(node.value) or [_UNHELD]
        return [self._word(node) or _UNHELD]


def only_looks_up(words: list[str]) -> bool:
    """Whether a simple command, as it is written (a variable before it, `command` first), only asks where a
    program is (`command -v claude`): the words after `command -v` name a program and start none."""
    program = [word for word in words if not _ASSIGNMENT.fullmatch(word)]
    return program[:1] == ["command"] and program[1:2] in (["-v"], ["-V"])


def _unless_helper(spelled: str, arguments: list[str]) -> str | None:
    """`spelled` when the arguments start a session, None when they only print (HELPER_ARGUMENTS, `mcp list`)."""
    lists = arguments[:1] == ["mcp"] and arguments[1:2] != [] and arguments[1] in MCP_LISTINGS
    return None if (arguments[:1] and arguments[0] in HELPER_ARGUMENTS) or lists else spelled


def is_settings_name(name: str) -> bool:
    """Whether a file name is one a Claude Code settings file has (`settings*.json`), whatever folder it is in; the name
    is compared without case, as is_claude_settings does."""
    return bool(_SETTINGS_NAME.fullmatch(name.casefold()))


def is_claude_settings(path: Path) -> bool:
    """Whether a path is a Claude Code settings file: `settings*.json` in a folder named `.claude*`
    (a project's `.claude/settings.json` and `settings.local.json`, an account's `~/.claude/settings.json`
    and `~/.claude-work/settings.json`), in whatever folder. The name is compared without case: a file
    system may fold it."""
    return is_settings_name(path.name) and path.parent.name.casefold().startswith(_SETTINGS_FOLDER_PREFIX)


def truth_refusal(main_text: str | None, local_text: str | None) -> str | None:
    """Why the settings truths (TRUTH_FILES, the text of each, None when it cannot be read) are not to be copied, or
    None when they are. Both must be a JSON object that does not set `disableAllHooks`; the one of every config
    folder must also register the guard's entry hook for every tool (`guard_registration`, the answer
    `doctor.sh` gives per config folder)."""
    for name, text in zip(TRUTH_FILES, (main_text, local_text)):
        if text is None:
            return f"{name} cannot be read"
        try:
            settings = json.loads(text)
        except ValueError:
            return f"{name} is not JSON"
        if not isinstance(settings, dict):
            return f"{name} is not a settings object"
        if settings.get("disableAllHooks"):
            return f"{name} sets disableAllHooks"
        if name == TRUTH_FILES[0] and guard_registration.state_of(settings) not in guard_registration.REGISTERED_FOR_EVERY_TOOL:
            return f"{name} does not register the guard's entry hook for every tool"
    return None
