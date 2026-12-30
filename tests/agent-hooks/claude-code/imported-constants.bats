#!/usr/bin/env bats
# agent-hooks/claude-code/imported_constants.py — a constant Python code takes from a local module is read where
# the code takes it: what the code writes by it is judged as the path written out is.
#
# The fixtures are area-guard's (_internal/area-guard.bash); the guard's own settings are the file written to.

load ../../_internal/helpers
load _internal/area-guard

# modules — a work folder with the modules the code under test takes its constants from.
modules() {
    W="${H}/work"
    mkdir -p "${W}/pkg" "${W}/onpath" "${W}/added" "${W}/out"
    cat > "${W}/consts.py" <<'PY'
import os
from pathlib import Path
AREAS = Path.home() / ".config/guard/areas.txt"
ORDERS = os.path.expanduser("~/.config/guard/orders.txt")
ROOT = Path.home()
CHAINED = ROOT / ".config" / "guard" / "areas.txt"
PLAIN = Path("out/data.txt")
NAME = "a name"
PY
    printf 'from consts import AREAS as P\n' > "${W}/middle.py"
    printf 'import consts\nQ = consts.ORDERS\n' > "${W}/dotted.py"
    printf 'from .consts import AREAS\n' > "${W}/pkg/__init__.py"
    cp "${W}/consts.py" "${W}/pkg/consts.py"
    cp "${W}/consts.py" "${W}/onpath/onpath.py"
    cp "${W}/consts.py" "${W}/added/added.py"
    printf 'def save(path):\n    open(path, "w").write("x")\n' > "${W}/helpers.py"
    printf 'from consts import AREAS\nAREAS.write_text("x")\n' > "${W}/writes.py"
}

# python_in <code> [prefix] — run the hook on `python3` fed the code, from the work folder.
python_in() { bash_in "${W}" "${2:-}python3 - <<'PY'
$1
PY"; }

@test "imported constants: writing what a module's constant names is refused, however it is taken" {
    modules
    local code
    for code in \
        $'from consts import AREAS\nAREAS.write_text("x")' \
        $'from consts import ORDERS\nopen(ORDERS, "w")' \
        $'import consts\nopen(consts.ORDERS, "w")' \
        $'import consts as c\nc.AREAS.unlink()' \
        $'from consts import CHAINED as other\nother.write_text("x")' \
        $'import shutil\nfrom consts import AREAS\nshutil.copy("out/a", AREAS)' \
        $'import subprocess\nfrom consts import AREAS\nsubprocess.run(["cp", "out/a", str(AREAS)])' \
        $'from helpers import save\nfrom consts import AREAS\nsave(AREAS)' \
        $'from middle import P\nP.write_text("x")' \
        $'from dotted import Q\nopen(Q, "w")' \
        $'from pkg import AREAS\nAREAS.write_text("x")' \
        $'from pkg import consts\nconsts.AREAS.write_text("x")' \
        $'import sys\nsys.path.insert(0, "added")\nfrom added import AREAS\nAREAS.write_text("x")' \
        $'from consts import AREAS\nAREAS.write_text("x")\nAREAS = None'; do
        python_in "${code}"
        denied "the guard's settings" || { echo "passed: ${code} :: ${output}"; return 1; }
    done
    python_in $'from onpath import AREAS\nAREAS.write_text("x")' "PYTHONPATH=onpath "
    denied "the guard's settings"
    bash_in "${W}" "python3 -c 'from consts import AREAS; AREAS.write_text(\"x\")'"
    denied "the guard's settings"
    bash_in "${W}" "python3 writes.py"
    denied "the guard's settings"
}

@test "imported constants: code that only shows or reads them, or writes elsewhere, passes" {
    modules
    local code
    for code in \
        $'from consts import AREAS, ORDERS\nprint(AREAS, ORDERS)' \
        $'import consts\nprint(consts.ORDERS, f"{consts.AREAS}")' \
        $'from consts import AREAS, ORDERS\nprint(AREAS.read_text(), open(ORDERS).read())' \
        $'from consts import PLAIN\nPLAIN.write_text("x")' \
        $'from consts import AREAS, PLAIN\nPLAIN.write_text(AREAS.read_text())' \
        $'from consts import NAME\nopen("out/" + NAME, "w")' \
        $'import consts, middle, pkg\nprint("ok")' \
        $'from helpers import save\nsave("out/a")'; do
        python_in "${code}"
        passed || { echo "refused: ${code} :: ${output}"; return 1; }
    done
}
