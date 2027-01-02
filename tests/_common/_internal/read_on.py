"""read_on.py <the _common folder>: split each line after others that share stretches of it (shell_commands._Stretch),
and again with nothing kept; print how many stretches were taken from those kept and which lines differ.
shell_commands.bats runs it."""
import random
import sys

sys.path.insert(0, sys.argv[1])
import shell_commands as shell

#: (lines split first, a line that holds some of theirs): one set for each thing a stretch must be clear of to be kept.
PAIRS = [
    ("(( a\necho x\n", "(( a\necho x\n# y ))\n"),                  # a look ahead that found no closing
    ("(( a\n# b ))\n", "(( a\n# d ))\n"),                            # a look ahead that found one
    ("cat <<EOF\none\n", "cat <<EOF\none\ntwo\nEOF\n"),            # a heredoc's body cut by the end of the text
    ("cat <<A\nx\nA\necho a\n", "cat <<A\nx\nB\nA\necho a\n"),   # the same first line, another closing line
    ("f() {\necho a\n", "f() {\necho a\necho b}\n"),                # the `{` open where a stretch starts
    ("{ x\ny}\necho\n", "y}\necho\n"),                              # the same line with no `{` open
    # a look ahead made inside a part of the text (a heredoc's body) keeps what the one around it has read
    ("((cat <<A\n$(( # it's\n) )\nA\necho a\n", "((cat <<A\n$(( # it's\n) )\nA\necho a\n' ))))\necho z\n"),
    ("{x\necho\n", "echo\n{x\necho\n"),                            # a line that heads its text, and one that does not
    ("case x in\na) echo\n;;\nesac\necho z\n", "echo q\na) echo\n;;\necho z\n"),      # inside a `case` and outside
    ("y=$(case a in b)#c\n)\necho\n", "x=(\ny=$(case a in b)#c\n)\necho\n"),    # a `)` searched for behind
    ("echo a \\\necho b\n", "echo b\n"),                            # a line that goes on from the one before
    ("function g\n{ a\n}\n", "echo function\ng\n{ a\n}\n"),
    ("echo 'a\nb'\necho c\n", "b'\necho c\n"),                      # a line inside a quote, and outside one
]
FRAGMENTS = [
    "a=1", "echo hi", "ls -l | grep x &&", "true ;", "{", "}", "{ x", "y; }", "f() {", "(", ")", "((", "))",
    "$((1+2))", "$(( a", "((i++))", "(( x << 2 ))", "[1<<2]=3", "$[", "]", "cat <<EOF", "cat <<-'END'", "EOF",
    "END", "\tEND", "x=$(cat <<EOF", "EOF)", ")\"", "cat <<<word", "<<", "< f", "2>&1", "> out", "echo \"two",
    "lines\"", "echo 'one", "quote'", "\"", "'", "`", "$(date)", "\"$(f \"a b\")\"", "$'a\\'b'", "$'",
    "${x:-$(y)}", "${", "}\"", "# a comment ) ' \"", "x # ((", "\\", "<(sort f)", "key}", "{a", "echo {", "{}",
    "case $x in", "a) ;;", "esac", "function g", "a)#b", "$(x)#y", "x\\", "",
]
ROUNDS = 400


def whole(value):
    """A split's result with everything a word and a heredoc's body carry."""
    if isinstance(value, shell.Word):
        return (str(value), value.expands, value.globs, value.found, value.bare)
    if isinstance(value, (tuple, list)):
        return tuple(whole(each) for each in value)
    return value


def outcome(line):
    try:
        return "read", whole(shell._split.__wrapped__(line))
    except ValueError as error:
        return "not read", str(error)


def alone(line):
    """The split of `line` with nothing kept."""
    kept, shell._stretches = shell._stretches, {}
    try:
        return outcome(line)
    finally:
        shell._stretches = kept


def made(rng, count):
    return [rng.choice(FRAGMENTS) + rng.choice(["", "", " ", " x", " ;", " |"]) for _ in range(count)]


def changed(rng, lines):
    """`lines` with one change: a line or a few put in, taken out, moved or repeated."""
    lines = list(lines)
    at, more = rng.randrange(len(lines) + 1), rng.randint(1, 3)
    kind = rng.randrange(4)
    if kind == 0:
        lines[at:at] = made(rng, more)
    elif kind == 1:
        del lines[at:at + more]
    elif kind == 2:
        part = lines[at:at + more]
        del lines[at:at + more]
        to = rng.randrange(len(lines) + 1)
        lines[to:to] = part
    else:
        lines[at:at] = lines[at:at + more]
    return lines


def groups():
    """Lines that share stretches, a list for each set of them."""
    yield from PAIRS
    rng = random.Random(1)
    for _ in range(ROUNDS):
        head = made(rng, rng.randint(0, 14))
        yield ["\n".join(changed(rng, head)) + rng.choice(["", "\n", "\n"]) for _ in range(6)]


found, taken = shell._stretch_at, [0]


def counted(line, at, braces):
    stretch = found(line, at, braces)
    taken[0] += stretch is not None
    return stretch


shell._stretch_at = counted
differ = []
for lines in groups():
    shell._stretches.clear()
    for line in [*lines, *reversed(lines)]:
        if outcome(line) != alone(line):
            differ.append((list(lines), line))
print(f"stretches taken from those kept: {'many' if taken[0] > 5000 else taken[0]}")
print(f"differ: {len(differ)}")
for each in differ[:5]:
    print(repr(each))
