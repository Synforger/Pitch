#!/usr/bin/env bats
# What the entry guard keeps of its readings while it judges one call (_common/path_forms.py, _common/import_folders.py,
# agent-hooks/claude-code/given_variables.py, area-guard.py): none of it answers for another line, another folder or a
# file system that has changed since.

load ../_internal/helpers

setup() {
    H="$(cd -P "${BATS_TEST_TMPDIR}" && pwd)"
    export HOME="${H}/home"
    unset AGENT_PLATFORM_ROOT GUARD_CONFIG_DIR AREA_GUARD_STATE GUARD_CORPUS_CACHE ANON_TRUTH_PATH
    mkdir -p "${HOME}" "${H}/one" "${H}/two"
}

# asked <python> — run the code with the parts of the guard importable, the test's folder as its argument.
asked() {
    run python3 -I -c "
import sys
root, here = sys.argv[1:3]
sys.path[:0] = [root + '/_common', root + '/agent-hooks/claude-code', root + '/git-hooks/_internal']
$1" "${GUARD_ROOT}" "${H}"
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
}

@test "kept readings: where a path leads is asked again once the block that kept it is over" {
    asked "
import os
from path_forms import remembering, resolved
link = here + '/link'
os.symlink(here + '/one', link)
with remembering():
    first = resolved(link)
    again = resolved(link)
os.remove(link)
os.symlink(here + '/two', link)
after = resolved(link)
with remembering():
    next_block = resolved(link)
assert (str(first), str(again)) == (here + '/one', here + '/one'), (first, again)
assert (str(after), str(next_block)) == (here + '/two', here + '/two'), (after, next_block)
"
}

@test "kept readings: a path that is not from the root is asked from the folder the process stands in" {
    asked "
import os
from path_forms import remembering, resolved
for name in ('one', 'two'):
    os.symlink(here, here + '/' + name + '/up')
with remembering():
    os.chdir(here + '/one')
    first = resolved('file')
    os.chdir(here + '/two')
    second = resolved('file')
assert (str(first), str(second)) == (here + '/one/file', here + '/two/file'), (first, second)
"
}

@test "kept readings: each judgement of a call asks the file system anew, and a command of the guard's own keeps nothing" {
    asked "
import importlib.util, os
spec = importlib.util.spec_from_file_location('area_guard', root + '/agent-hooks/claude-code/area-guard.py')
guard = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = guard
spec.loader.exec_module(guard)
link = here + '/link'
os.symlink(here + '/one', link)
told = []
def point(at):
    os.remove(link)
    os.symlink(at, link)
def judge():
    told.append(str(guard.resolved(link)))
    point(here + ('/two' if os.readlink(link) == here + '/one' else '/one'))
    told.append(str(guard.resolved(link)))
    return 0
judged = guard.forgetting_answers(judge)
sys.argv = ['area-guard.py']
judged()        # keeps what it was told first, though the link moves while it runs
judged()        # the next judgement is told where the link leads by then
sys.argv = ['area-guard.py', 'ask']
judged()
one, two = here + '/one', here + '/two'
assert told == [one, one, two, two, one, two], told
"
}

@test "kept readings: the values a line sets are those of that line and of the names asked" {
    asked "
import given_variables
first = given_variables.values_set('export OUT=a.txt; cmd', frozenset({'OUT'}))
other_line = given_variables.values_set('export OUT=b.txt; cmd', frozenset({'OUT'}))
other_name = given_variables.values_set('export OUT=a.txt; cmd', frozenset({'LOG'}))
again = given_variables.values_set('export OUT=a.txt; cmd', frozenset({'OUT'}))
assert (first, other_line, other_name, again) == (('a.txt',), ('b.txt',), (), ('a.txt',)), (first, other_line, other_name, again)
"
}

@test "kept readings: a folder stays in sys.path once, where it first stood" {
    asked "
from import_folders import keep_one_of_each_folder
keep_one_of_each_folder()
keep_one_of_each_folder()
sys.path[:0] = [here + '/two', here + '/one', here + '/two']
for folder, name in (('one', 'in_one'), ('two', 'in_two')):
    open(here + '/' + folder + '/' + name + '.py', 'w').close()
    open(here + '/' + folder + '/in_both.py', 'w').write('WHERE = %r' % folder)
before = list(dict.fromkeys(sys.path))
import in_one, in_two, in_both
assert sys.path == before, sys.path
assert in_both.WHERE == 'two', in_both.WHERE
assert sum(type(finder).__name__ == '_OneOfEach' for finder in sys.meta_path) == 1
"
}

@test "kept readings: a reading of a text no call imports is made once, and each asker gets values of its own" {
    asked "
import text_reads
made = []
@text_reads.kept('words_of_text', encode=lambda found: list(found), decode=lambda kept: list(kept),
                 unless=lambda code: code.startswith('now'))
def words(code, *, upper=False):
    made.append(code)
    return [word.upper() if upper else word for word in code.split()]
first = words('a b')
first.append('changed by its asker')
again = words('a b')
again.append('changed too')
assert words('a b') == ['a', 'b'] and again[:2] == ['a', 'b'], (first, again)
assert words('a b', upper=True) == ['A', 'B'] and words('c') == ['c']
words('now x'), words('now x')
assert made == ['a b', 'a b', 'c', 'now x', 'now x'], made
"
}

@test "kept readings: the entry guard's real path of a name is asked again once the judgement is over, and for another folder" {
    asked "
import importlib.util, os
from path_forms import remembering
spec = importlib.util.spec_from_file_location('area_guard', root + '/agent-hooks/claude-code/area-guard.py')
guard = importlib.util.module_from_spec(spec)
sys.modules['area_guard'] = guard
spec.loader.exec_module(guard)
here = os.path.realpath(here)
link = here + '/one/link'
os.symlink(here + '/one', link)
os.symlink(here + '/two', here + '/two/link')
with remembering():
    assert str(guard.real(link)) == here + '/one' == str(guard.real('link', here + '/one'))
    assert str(guard.real('link', here + '/two')) == here + '/two'
    os.chdir(here + '/one')
    first = guard.real('link')
    os.chdir(here + '/two')
    assert (first.name, guard.real('link').name) == ('one', 'two'), 'a name from no folder was kept'
    os.remove(link)
    os.symlink(here + '/two', link)
    assert str(guard.real(link)) == here + '/one'
assert str(guard.real(link)) == here + '/two'
with remembering():
    assert str(guard.real(link)) == here + '/two'
"
}

@test "kept readings: PYTHONPATH and a line's own PWD are read again for another line or folder, a folder each time" {
    asked "
import os
import command_folder
from calls import python_imports
line = ('PYTHONPATH=lib python3 -c 1',)
assert python_imports.pythonpath_of(line, here + '/one') == ()
os.mkdir(here + '/one/lib')
assert python_imports.pythonpath_of(line, here + '/one') == (('PYTHONPATH', 'lib'),)
assert python_imports.pythonpath_of(line, here + '/two') == ()
assert python_imports.pythonpath_of(('PYTHONPATH=other python3 -c 1',), here + '/one') == ()
assert not command_folder.sets_own('PWD', 'cd a && echo \$PWD')
assert command_folder.sets_own('PWD', 'PWD=/x; echo \$PWD')
assert not command_folder.sets_own('OLDPWD', 'PWD=/x; echo \$PWD')
"
}

@test "kept readings: what is kept while a line is judged is asked again for another line, other words and outside one" {
    asked "
import calls, heredoc_runs
from calls import shell_assignments
from shell_commands import Word

made = []
def ask():
    made.append(1)
    return ''
def asked_of(times):
    calls.once_for_the_line(('q',), ask)
    calls.once_for_the_line(('q',), ask)
    assert len(made) == times, (len(made), times)
asked_of(2)                                 # no line is judged
calls.judging('a', here)
asked_of(3)
with calls.judged_as('b', here):
    asked_of(4)
asked_of(4)
calls.judging('c', here)
asked_of(5)

# words that differ only in what a Word holds are asked apart
runner = lambda words: 'flow' if getattr(words[0], 'expands', False) else ''
assert heredoc_runs.input_runner(['x'], runner) == ''
assert heredoc_runs.input_runner([Word('x', expands=True)], runner) == 'flow'
assert heredoc_runs.input_runner([Word('x')], runner) == ''

first = list(shell_assignments.steps('A=1'))
assert [step.word for step in first] == ['A=1'] and list(shell_assignments.steps('A=1')) == first
assert [step.word for step in shell_assignments.steps('B=2')] == ['B=2']
"
}
