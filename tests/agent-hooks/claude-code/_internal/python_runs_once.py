"""python_runs_once.py <area-guard.py> <empty folder>: asks python_runs of scripts that call scripts, and asks again
after a file, the folder or the judged line changes. Prints one line a question. code-walks.bats runs it. The hook's
file has a name no `import` takes, so it is loaded by its path."""
import importlib.util
import sys
from pathlib import Path

hook, folder = sys.argv[1], Path(sys.argv[2])
sys.path.insert(0, str(Path(hook).parent))
spec = importlib.util.spec_from_file_location("area_guard", hook)
guard = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = guard
spec.loader.exec_module(guard)

one, other = folder / "one", folder / "other"
for at, said in ((one, "first"), (other, "elsewhere")):
    at.mkdir()
    (at / "leaf.sh").write_text(f"python3 -c 'print(\"{said}\")' word\n")
    (at / "mid.sh").write_text("bash leaf.sh\n" * 5)
    (at / "top.sh").write_text("bash mid.sh\n" * 5)

read = []       # the (command, folder) of each reading
really = guard._python_runs_of


def counted(command, cwd, depth, source, filled):
    read.append((command, cwd, depth))
    return really(command, cwd, depth, source, filled)


guard._python_runs_of = counted


def ask(command, here, judged=None):
    """The codes python_runs gives, each once, and how many it gives; as the hook would ask for `judged` (the command)."""
    if judged is not False:
        guard.calls.judging(judged or command, str(here))
    found = list(guard.python_runs(command, str(here)))
    return f"{len(found)} of {sorted({code for code, _, _, _ in found})}"


print("scripts that call scripts:", ask("bash top.sh", one))
print("read once each:", len(read) == len(set(read)), len(read))
print("the same name in another folder:", ask("bash top.sh", other, judged=False))
(one / "leaf.sh").write_text("python3 -c 'print(\"changed\")' word\n")
print("after the file changed, judged anew:", ask("bash top.sh", one))
print("a line that writes the file it runs:",
      ask("bash top.sh", one, judged="echo \"python3 -c 'print(1)'\" >> leaf.sh; bash top.sh"))
words = next(guard.python_runs("bash top.sh", str(one)))[1]
words.append("added by a caller")
print("a caller's words are its own:", next(guard.python_runs("bash top.sh", str(one)))[1] != words)
first = guard._python_runs.__wrapped__.__code__.co_varnames[0]
print("forgotten as the other readings are:", first, hasattr(guard._python_runs, "cache_clear"))
