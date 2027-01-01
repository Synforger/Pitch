"""read_on.py <the _common folder>: split each line after an earlier one that begins the same, and again from nothing
kept; print how many went on from a head and which differ. shell_commands.bats runs it."""
import random
import sys

sys.path.insert(0, sys.argv[1])
import shell_commands as shell

#: (an earlier line, a line that begins the same): one pair for each thing a head must be past to be gone on from.
PAIRS = [
    ("(( a\necho x\n", "(( a\necho x\n# y ))\n"),                  # a look ahead that found no closing
    ("(( a\n# b ))\n", "(( a\n# d ))\n"),                            # a look ahead that found one
    ("cat <<EOF\none\n", "cat <<EOF\none\ntwo\nEOF\n"),            # a heredoc's body cut by the end of the text
    ("f() {\necho a\n", "f() {\necho a\necho b}\n"),                # the `{` open at the place gone on from
    # a look ahead made inside a part of the text (a heredoc's body) keeps what the one around it has read
    ("((cat <<A\n$(( # it's\n) )\nA\necho a\n", "((cat <<A\n$(( # it's\n) )\nA\necho a\n' ))))\necho z\n"),
]
FRAGMENTS = [
    "a=1", "echo hi", "ls -l | grep x &&", "true ;", "{", "}", "{ x", "y; }", "f() {", "(", ")", "((", "))",
    "$((1+2))", "$(( a", "((i++))", "(( x << 2 ))", "[1<<2]=3", "$[", "]", "cat <<EOF", "cat <<-'END'", "EOF",
    "END", "\tEND", "x=$(cat <<EOF", "EOF)", ")\"", "cat <<<word", "<<", "< f", "2>&1", "> out", "echo \"two",
    "lines\"", "echo 'one", "quote'", "\"", "'", "`", "$(date)", "\"$(f \"a b\")\"", "$'a\\'b'", "$'",
    "${x:-$(y)}", "${", "}\"", "# a comment ) ' \"", "x # ((", "\\", "<(sort f)", "key}", "{a", "echo {", "{}",
    "case $x in", "a) ;;", "esac", "function g", "",
]
ROUNDS = 300


def whole(value):
    """A split's result with everything a word and a heredoc's body carry."""
    if isinstance(value, shell.Word):
        return (str(value), value.expands, value.globs, value.bare)
    if isinstance(value, (tuple, list)):
        return tuple(whole(each) for each in value)
    return value


def outcome(line):
    try:
        return "read", whole(shell._split.__wrapped__(line))
    except ValueError as error:
        return "not read", str(error)


def made(rng, count):
    return [rng.choice(FRAGMENTS) + rng.choice(["", "", " ", " x", " ;", " |"]) for _ in range(count)]


def groups():
    """Lines that begin alike, a list for each set of them."""
    yield from PAIRS
    rng = random.Random(1)
    for _ in range(ROUNDS):
        head = made(rng, rng.randint(0, 14))
        yield ["\n".join(head[:rng.randint(0, len(head))] + made(rng, rng.randint(0, 6))) + rng.choice(["", "\n"])
               for _ in range(6)]


shell.RESUMABLE = 0     # every line is gone on from, however short
gone_on = 0
differ = []
for lines in groups():
    kept = []
    for line in lines:
        shell._earlier[:] = kept
        gone_on += shell._read_before(line)[4] > 0
        first = outcome(line)
        kept = shell._earlier[:]
        shell._earlier.clear()
        if first != outcome(line):
            differ.append(line)
print(f"gone on from a head: {'many' if gone_on > 500 else gone_on}")
print(f"differ: {len(differ)}")
for line in differ[:5]:
    print(repr(line))
