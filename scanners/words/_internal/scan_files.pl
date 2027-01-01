#!/usr/bin/env perl
# The word-list scan of files, run once by anon-scan.sh for all the files it scans: a text file line
# by line, a binary file by the runs of text inside it, a zip archive (an .aar, a .jar) member by
# member, an Office document element by element.
#
#   ANON_PATTERN=<alternation> perl scan_files.pl --stdin0 < <NUL-separated paths>
#
# `--report-fd <n>`, ahead of `--stdin0`, adds an answer a program reads, written to the descriptor <n> once every
# file has been read. Standard input then holds `<number> NUL <path> NUL` for each file, an empty path for one
# the caller left out by its name, and the answer is a line a file, `<number> <flags> <lines>`, then `end`:
# `h` words were found, `u` the file could not be read, `m` words were found in a member of an archive, `x` a
# member could not be read, `-` none of these; the lines are the numbers of the hits in order, 0 for a hit with no line, `-` for no hit. What is
# printed and the exit status are the same with it as without.
#
# `--pass-words <file>`, ahead of those, names words (one a line, a line starting with `#` a
# comment) whose own hits in a line of text are not counted: a hit whose whole text is one of them,
# in either case. A longer reading of a row and a hit of another row are counted as ever, in the
# same line as well, and so is any hit in the host of a mail address, which names a person. A binary
# file and an Office document are read as without it. No environment variable turns this on: only the
# caller's own command line does.
#
# Prints `<label>:<line>:<text>` for each hit (`<label>!<member>` inside an archive, `text <n>` for
# the n-th run of a binary), and exits 1 when anything was found or could not be read, else 0. Exits 2,
# having read nothing, when the pattern does not compile or the file of --pass-words cannot be read.
# With ANON_SHOW_MATCH set, `<text>` is the word hit, a tab, and the text around it: a refusal of
# a send names the word to rewrite (send-scan.py).
# Compressed bytes are never read as text: three letters of a word list fall in them by chance.
# One process reads every file: started once per file, it spent most of a repository of many
# small assets starting up.
use strict;
use warnings;
use Encode qw(decode);
use Unicode::Normalize qw(NFKC);

# git's own test: a NUL in the first 8000 bytes makes a file binary.
my $PROBE = 8000;
# A run of text inside a binary: twelve or more printable ASCII characters, or three or more
# Japanese ones (UTF-8 of three bytes, with short ASCII between them). A path or a name a build
# wrote into it is one. In 100 MB of random bytes runs of eight held three-letter words by chance;
# runs of twelve held none, and three Japanese characters none.
my $ASCII_RUN = qr/[\x09\x20-\x7e]{12,}/;
my $WIDE_RUN = qr/(?:[\xe3-\xe9][\x80-\xbf]{2})+(?:[\x20-\x7e]{0,8}(?:[\xe3-\xe9][\x80-\xbf]{2})+)*/;
my $WIDE_LENGTH = 3;
my $CHUNK = 1 << 20;
# How much of a run reaching the end of a chunk is carried into the next one.
my $CARRY_MAX = 1 << 16;
# The lines of a large text file are read in several processes, at most $MOST_PROCESSES of them, each
# with $LINES_A_PROCESS lines or more (about 0.1 s of work); a file too small for two, at
# $BYTES_A_LINE a line, is read as it comes, and so is one over $SHARED_BYTES_MAX, which is not held
# in memory whole.
my $MOST_PROCESSES = 4;
my $LINES_A_PROCESS = 5_000;
my $BYTES_A_LINE = 40;
my $SHARED_BYTES_MAX = 1 << 26;
# How many archives deep a member is opened (an .aar holds a classes.jar).
my $NESTED = 3;
# What a hit in a binary shows: this many characters, starting a little before the match.
my $SHOWN = 200;
my $LEAD = 60;
my $ZIP = "PK\x03\x04";
# An Office document is a zip whose words lie in its XML parts, the targets of its links in the .rels ones.
my $OFFICE = qr/\.(?:pptx|pptm|potx|docx|docm|dotx|xlsx|xlsm|xltx)\z/;
my $OFFICE_PART = qr/\.(?:xml|rels)\z/;

sub refuse {
    print STDERR "$_[0]\n";
    exit 2;
}

my $pattern = NFKC(decode("UTF-8", $ENV{ANON_PATTERN} // ""));
my $re = eval { qr/(?i)$pattern/ } // refuse("the word list does not compile as a pattern: a line of it is broken");
# What a reading of $re that starts at \G must not end as, under --pass-words: one assertion a word.
# /aa keeps each lookbehind as long as its word: without it `ss` may also match one character.
my $NOT_PASSED = "";
if (@ARGV >= 2 && $ARGV[0] eq "--pass-words") {
    my (undef, $file) = splice(@ARGV, 0, 2);
    open(my $handle, "<:raw", $file) or refuse("$file: could not be read ($!)");
    while (defined(my $line = <$handle>)) {
        my $word = decode("UTF-8", $line);
        $word =~ s/\A\s+|\s+\z//g;
        next if $word eq "" || $word =~ /\A#/;
        $word = quotemeta(NFKC($word));
        $NOT_PASSED .= "(?<!\\G(?^aai:$word))";
    }
}
# In a run of a binary a short word counts only where no ASCII letter or digit goes on from it on
# either side: weights and packed data hold twelve printable bytes by chance, and the letters of a
# short word fall between letters in them (in 100 MB of random bytes, three-letter words did; a
# longer one did not). A path a build wrote into a binary has a symbol around the name. A word
# longer than this is found wherever it stands: a long match is no chance, and a pattern that stops
# before the name it looks ahead to (a home folder's prefix) is followed by a letter by its shape.
# A line of a text file is read without this, as a word may be part of a longer one there.
my $SHORT_WORD = 4;
my $ALNUM = qr/[A-Za-z0-9]/;
my $SHOW_MATCH = $ENV{ANON_SHOW_MATCH} // "";
binmode STDOUT, ":encoding(UTF-8)";
binmode STDERR, ":encoding(UTF-8)";
my $found = 0;
# Of the file being read, for --report-fd: its label, the lines of its hits, whether it could not be read, and
# whether a word was found in a member of it or a member could not be read.
my ($current, @hit_lines, $unread, $member_hit, $member_unread) = ("");

sub report {
    my ($label, $where, $text) = @_;
    $text =~ s/\R\z//;
    print "$label:$where:$text\n";
    $found = 1;
    if ($label eq $current) {
        push @hit_lines, $where =~ /\A[0-9]+\z/ ? $where : 0;
    } else {
        $member_hit = 1;
    }
}

sub unreadable {
    my ($label, $why) = @_;
    print STDERR "$label: $why; NOT scanned\n";
    $found = 1;
    if ($label eq $current) {
        $unread = 1;
    } else {
        $member_unread = 1;
    }
}

# The word the match of $re at $begin..$end in $folded hit, a tab, and the text around it
# (ANON_SHOW_MATCH).
sub matched {
    my ($folded, $begin, $end) = @_;
    my $from = $begin > $LEAD ? $begin - $LEAD : 0;
    return substr($folded, $begin, $end - $begin) . "\t" . substr($folded, $from, $SHOWN);
}

# What counts in a run of a binary, as a regex that takes the text of the hit at the position pos()
# is at (see first_hit): a reading of $re longer than $SHORT_WORD characters, or one with no ASCII
# letter or digit right before its start and none right after its end. \G is the start, so the
# lookbehind that holds only for a reading of more than $SHORT_WORD characters is `not within
# $SHORT_WORD characters of \G`. The word is in %+ as guard_hit. The readings of $re at that one
# position are tried in the order the pattern gives them, and the first that counts is kept.
my $LONG = "(?:" . join("", map { "(?<!\\G" . ("(?s:.)" x $_) . ")" } 0 .. $SHORT_WORD) . ")";
my $COUNTING = qr/\G(?:
    (?<![A-Za-z0-9])(?<guard_hit>$re)(?:(?![A-Za-z0-9])|$LONG)
  | (?<guard_hit>$re)$LONG
)/x;

# Where the first hit of $re in a run of a binary is, as (begin, end), or () when there is none: a
# match of more than $SHORT_WORD characters, or a shorter one with no ASCII letter or digit next to
# it, or one of no width: a row that only looks around takes no character whose neighbors could be
# judged, and counts where it stands. The matches are taken one after another from the left, as the pattern chooses them, by a
# lookahead at each position, so the search moves one character at a time by itself. Where the
# reading the pattern chose first does not count, $COUNTING is put on that one position (pos() is
# the position there), so that a later row's reading of it that counts is still found; no position
# is looked at twice and no reading of the text as a whole is collected. A row that reads on to the
# end of the run (`.*`) costs there what it costs at any start of a plain match.
# pos() is only read and @- is not used: on a string of characters each of them counts from the
# start of the run, and a run of many short words between letters took a time that grew with the
# square of its length. The word, the letter after it and the letter before it come back in %+.
# The wrapper's groups come before the row's, so a row of the list must not refer to a group by
# its number.
sub first_hit {
    my ($folded) = @_;
    while ($folded =~ /(?=(?<guard_hit>$re)(?<guard_after>$ALNUM)?)(?:(?<=(?<guard_before>$ALNUM))|)/g) {
        my $begin = pos($folded);
        my $length = length($+{guard_hit});
        return ($begin, $begin + $length)
            if !$length || $length > $SHORT_WORD || !(defined $+{guard_after} || defined $+{guard_before});
        next unless $folded =~ /$COUNTING/gc;
        return ($begin, $begin + length($+{guard_hit}));
    }
    return ();
}

# The host of each mail address in a line, as [first, after last] positions, left to right: the ASCII
# letters, digits, `.` and `-` that follow `@` (or `%40`, as a URL spells it) behind a character of a
# name. A hit that starts anywhere in one, or where it ends, is part of an address.
sub mail_hosts {
    my ($folded) = @_;
    my @hosts;
    while ($folded =~ /(?<=[\w.%+\-])(?:@|%40)([A-Za-z0-9.\-]*)/g) {
        push @hosts, [pos($folded) - length($1), pos($folded)];
    }
    return @hosts;
}

# Where the first hit of $re in a line that --pass-words does not let through is, as (begin, end), or
# () when there is none. Every position a reading starts at is looked at, as a hit may lie further on
# or inside a passed one; at each, the first reading the pattern gives that is not a passed word, and
# in the host of a mail address the first reading of all.
# The match at a position is not a //g one: after the empty match that found the position, //g takes
# no second empty one there, and a row that only looks ahead would be lost.
# The hosts are found once for the line and walked beside the positions: a slice of the line cut at
# every hit took a time that grew with the square of the line's length.
sub first_unpassed {
    my ($folded) = @_;
    my @hosts = mail_hosts($folded);
    my $next = 0;
    while ($folded =~ /(?=$re)/g) {
        my $begin = pos($folded);
        $next++ while $next < @hosts && $hosts[$next][1] < $begin;
        my $in_host = $next < @hosts && $hosts[$next][0] <= $begin;
        # One statement, not two blocks: what a match captures is gone when its block ends.
        next unless $in_host ? $folded =~ /\G(?<guard_hit>$re)/ : $folded =~ /\G(?<guard_hit>$re)$NOT_PASSED/;
        return ($begin, $begin + length($+{guard_hit}));
    }
    return ();
}

# $every: count every hit, whatever --pass-words names. $n: the number of the line ahead of the first.
sub scan_lines {
    my ($label, $next_line, $every, $n) = @_;
    $n //= 0;
    while (defined(my $line = $next_line->())) {
        $n++;
        my $text = decode("UTF-8", $line);
        my $folded = NFKC($text);
        next unless $folded =~ $re;
        my ($begin, $end) = ($-[0], $+[0]);
        if ($NOT_PASSED ne "" && !$every) {
            ($begin, $end) = first_unpassed($folded) or next;
        }
        report($label, $n, $SHOW_MATCH ? matched($folded, $begin, $end) : $text);
    }
}

# The lines of one large file, shared out among forked processes: each takes a stretch of them and reads
# it as scan_lines reads a whole file, and what they print is put out in the order of the lines. A
# process that ends any other way than with its answer ends the scan as one that could not be made.
sub scan_lines_shared {
    my ($label, $lines) = @_;
    # Loaded only for a large file: it costs every start as much as a small scan.
    require IO::Handle;
    require POSIX;
    my $count = int(@$lines / $LINES_A_PROCESS);
    $count = $count > $MOST_PROCESSES ? $MOST_PROCESSES : $count || 1;
    my $size = int((@$lines + $count - 1) / $count);
    my $stretch = sub {
        my ($at, $end) = @_;
        $end = @$lines if $end > @$lines;
        scan_lines($label, sub { $at < $end ? $lines->[$at++] : undef }, 0, $at);
    };
    local $SIG{CHLD} = "DEFAULT";    # a caller that ignores its children's ends would lose their answers
    my @parts;    # [the pipe its hits come through, its process], in the order of the lines
    my $taken = $size;    # the lines with a reader: this process's stretch is the first
    STDOUT->flush();
    STDERR->flush();
    while ($taken < @$lines) {
        my ($reading, $writing);
        pipe($reading, $writing) or last;
        my $child = fork() // last;    # no room for another process: the rest is read here
        if (!$child) {
            close($reading);
            close($_->[0]) for @parts;
            my $done = eval {
                open(STDOUT, ">&", $writing) or die "no pipe\n";
                binmode STDOUT, ":encoding(UTF-8)";
                $found = 0;
                @hit_lines = ();
                $stretch->($taken, $taken + $size);
                print "\0", join(",", @hit_lines);    # behind the hits, for the process that reads them
                close(STDOUT) or die "not written\n";
                1;
            };
            POSIX::_exit($done ? ($found ? 1 : 0) : 2);
        }
        close($writing);
        push @parts, [$reading, $child];
        $taken += $size;
    }
    $stretch->(0, $size);
    for (@parts) {
        my ($reading, $child) = @$_;
        binmode $reading, ":encoding(UTF-8)";
        my $hits = do { local $/; <$reading> };
        close($reading);
        waitpid($child, 0) == $child or refuse("$label: a process of the scan was lost");
        refuse("$label: a process of the scan did not finish its part") if $? != 0 && $? != 1 << 8;
        $found = 1 if $?;
        my $at = rindex($hits // "", "\0");
        refuse("$label: a process of the scan did not say its lines") if $at < 0;
        push @hit_lines, split(/,/, substr($hits, $at + 1));
        print substr($hits, 0, $at);
    }
    $stretch->($taken, scalar @$lines) if $taken < @$lines;
}

sub scan_runs {
    my ($label, $next_chunk) = @_;
    my ($carry, $count) = ("", 0);
    my $flush = sub {
        my ($bytes) = @_;
        my @runs;
        while ($bytes =~ /($ASCII_RUN)/g) {
            push @runs, [$-[0], decode("UTF-8", $1)];
        }
        while ($bytes =~ /($WIDE_RUN)/g) {
            my $text = decode("UTF-8", $1);
            push @runs, [$-[0], $text] if length($text) >= $WIDE_LENGTH;
        }
        for my $run (sort { $a->[0] <=> $b->[0] } @runs) {
            $count++;
            my $folded = NFKC($run->[1]);
            my ($begin, $end) = first_hit($folded) or next;
            my $from = $begin > $LEAD ? $begin - $LEAD : 0;
            report($label, "text $count", $SHOW_MATCH ? matched($folded, $begin, $end) : substr($folded, $from, $SHOWN));
        }
    };
    while (defined(my $chunk = $next_chunk->())) {
        my $buffer = $carry . $chunk;
        # Keep what follows the last byte that cannot be in a run: it may go on in the next chunk.
        my $cut = $buffer =~ /.*[^\x09\x20-\x7e\x80-\xff]/s ? $+[0] : 0;
        $cut = length($buffer) - $CARRY_MAX if length($buffer) - $cut > $CARRY_MAX;
        $flush->(substr($buffer, 0, $cut));
        $carry = substr($buffer, $cut);
    }
    $flush->($carry);
}

# Hand each file of a zip archive to $take, as (name, reference to its bytes). False when the archive, or a file
# of it, could not be read, which is then said.
sub each_member {
    my ($label, $source, $take) = @_;
    # Loaded only for an archive: it costs every start as much as the rest of the scan's modules.
    require IO::Uncompress::Unzip;
    # Not transparent: what is no zip is said, not handed on as if it were a member.
    my $zip = IO::Uncompress::Unzip->new($source, Transparent => 0);
    if (!$zip) {
        unreadable($label, "could not be opened as a zip archive ($IO::Uncompress::Unzip::UnzipError)");
        return 0;
    }
    my $status = 1;
    while ($status > 0) {
        my $name = $zip->getHeaderInfo()->{Name} // "";
        my ($data, $buffer) = ("", "");
        while (($status = $zip->read($buffer, $CHUNK)) > 0) {
            $data .= $buffer;
        }
        last if $status < 0;
        $take->($name, \$data) unless $name =~ m{/\z};
        $status = $zip->nextStream();
    }
    return 1 if $status >= 0;
    unreadable($label, "a member could not be read ($IO::Uncompress::Unzip::UnzipError)");
    return 0;
}

sub scan_zip {
    my ($label, $source, $depth) = @_;
    each_member($label, $source, sub {
        my ($name, $data) = @_;
        scan_bytes("$label!$name", $data, $depth + 1);
    });
}

# An Office document is reported by its own name, with one element a line: a part is one line as it is kept, and
# a hit in it would show the whole part. The lines are counted through all the parts.
sub scan_office {
    my ($label, $path) = @_;
    my ($parts, @lines) = (0);
    my $whole = each_member($label, $path, sub {
        my ($name, $data) = @_;
        return unless $name =~ $OFFICE_PART;
        $parts++;
        push @lines, split(/\n|(?<=>)(?=<)/, $$data);
    });
    unreadable($label, "no XML part in it") if $whole && !$parts;
    scan_lines($label, sub { shift @lines }, 1);
}

sub scan_bytes {
    my ($label, $data, $depth) = @_;
    if (substr($$data, 0, 4) eq $ZIP && $depth < $NESTED) {
        return scan_zip($label, $data, $depth);
    }
    if (index(substr($$data, 0, $PROBE), "\0") >= 0) {
        my $given = 0;
        return scan_runs($label, sub { $given++ ? undef : $$data });
    }
    open(my $handle, "<:raw", $data) or return unreadable($label, "could not be read");
    scan_lines($label, sub { scalar <$handle> });
}

sub scan_path {
    my ($path, $label) = @_;
    return scan_office($label, $path) if $path =~ $OFFICE;
    open(my $handle, "<:raw", $path) or return unreadable($label, "could not be opened ($!)");
    read($handle, my $head, $PROBE);
    $head //= "";
    if (substr($head, 0, 4) eq $ZIP) {
        close($handle);
        return scan_zip($label, $path, 0);
    }
    seek($handle, 0, 0);
    if (index($head, "\0") >= 0) {
        return scan_runs($label, sub { local $/ = \$CHUNK; scalar <$handle> });
    }
    my $size = -s $handle;
    if ($size >= 2 * $LINES_A_PROCESS * $BYTES_A_LINE && $size <= $SHARED_BYTES_MAX) {
        my @lines = <$handle>;
        return scan_lines_shared($label, \@lines);
    }
    scan_lines($label, sub { scalar <$handle> });
}

my $answers;
if (@ARGV >= 2 && $ARGV[0] eq "--report-fd") {
    my (undef, $descriptor) = splice(@ARGV, 0, 2);
    open($answers, ">&=", $descriptor) or refuse("the report could not be opened ($!)");
}
refuse("usage: scan_files.pl [--pass-words <file>] [--report-fd <n>] --stdin0 < <paths>")
    unless @ARGV == 1 && $ARGV[0] eq "--stdin0";

sub read_file {
    my ($path) = @_;
    $current = decode("UTF-8", $path);
    scan_path($path, $current);
}

# The list is read whole first: the files are read by lines, with the usual separator.
my @given = do { local $/ = "\0"; map { chomp; $_ } <STDIN> };
if (!$answers) {
    read_file($_) for grep { length } @given;
} else {
    my @said;
    while (@given >= 2) {
        my ($number, $path) = splice(@given, 0, 2);
        (@hit_lines) = ();
        ($unread, $member_hit, $member_unread) = (0, 0, 0);
        read_file($path) if length $path;
        my $flags = (@hit_lines ? "h" : "") . ($unread ? "u" : "") . ($member_hit ? "m" : "")
            . ($member_unread ? "x" : "");
        push @said, join(" ", $number, $flags || "-", @hit_lines ? join(",", @hit_lines) : "-") . "\n";
    }
    print {$answers} @said, "end\n";
    close($answers) or refuse("the report could not be written ($!)");
}
exit($found ? 1 : 0);
