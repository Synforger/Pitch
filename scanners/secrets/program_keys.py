"""Which of the strings of a program the key scanner is shown. Called by the gate of handed files
(agent-hooks' handed_gate.py), for what is no document inside a program or a package. Touches no file.

A program is full of the markers keys are told by, with no key after them (the header a library looks
for, the word `password` in its messages), so the scanner is shown only what has the shape of a key:
a line with a key that begins in a fixed way, and a private key with its body. A key with no shape of
its own (`password = ...`) is not looked for in a program. It is in a settings file, which is shown
whole (is_settings). Whether a thing shown is a key stays the scanner's judgement.

Gigabytes are looked through, so a pattern is run only on the lines that hold the words a key begins
with."""

from __future__ import annotations

import re

# A settings file larger than this is narrowed as a program is.
SETTINGS_BYTES = 1 << 20
SETTINGS_SUFFIXES = frozenset({".env", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".plist",
                               ".properties", ".xml", ".pem"})
# (the words a key of the kind begins with, the shape that has to follow)
KINDS = (
    ((b"AKIA", b"ASIA", b"ABIA", b"ACCA"), rb"(?:AKIA|ASIA|ABIA|ACCA)[A-Z2-7]{16}"),        # AWS
    ((b"ghp_", b"gho_", b"ghu_", b"ghs_", b"ghr_"), rb"gh[pousr]_[0-9A-Za-z]{36}"),         # GitHub
    ((b"github_pat_",), rb"github_pat_\w{20}"),
    ((b"glpat-", b"gldt-", b"glrt-", b"glptt-"), rb"gl(?:pat|dt|rt|ptt)-[\w-]{20}"),         # GitLab
    ((b"xox",), rb"xox[abeoprs]-[\w-]{10}"),                                                  # Slack
    ((b"xapp-",), rb"xapp-\d-[\w-]{10}"),
    ((b"hooks.slack.com",), rb"hooks\.slack\.com/(?:services|workflows|triggers)/[\w/+-]{20}"),
    ((b"sk-",), rb"sk-(?:ant-|proj-|svcacct-|admin-)[\w-]{20}|sk-[A-Za-z0-9]{20}"),           # Anthropic, OpenAI
    ((b"AIza",), rb"AIza[\w-]{35}"),                                                          # Google
    ((b"GOCSPX-",), rb"GOCSPX-[\w-]{20}"),
    ((b"k_live_", b"k_test_", b"k_prod_"), rb"[sr]k_(?:live|test|prod)_[0-9A-Za-z]{10}"),     # Stripe
    ((b"npm_",), rb"npm_[0-9A-Za-z]{36}"),
    ((b"pypi-AgE",), rb"pypi-AgE[\w-]{40}"),
    ((b"SG.",), rb"SG\.[\w-]{16,}\.[\w-]{16}"),                                               # SendGrid
    ((b"hf_",), rb"hf_[A-Za-z0-9]{34}"),                                                      # Hugging Face
    ((b"eyJ",), rb"eyJ[\w-]{15,}\.eyJ[\w-]{10}"),                                             # JSON Web Token
    ((b"AccountKey=",), rb"AccountKey=[A-Za-z0-9+/=]{40}"),                                   # Azure
    ((b"shpat_", b"shpca_", b"shppa_", b"shpss_"), rb"shp(?:at|ca|pa|ss)_[0-9a-fA-F]{32}"),   # Shopify
    ((b"dop_v1_", b"doo_v1_", b"dor_v1_"), rb"do[opr]_v1_[0-9a-f]{64}"),                      # DigitalOcean
    ((b"AGE-SECRET-KEY-1",), rb"AGE-SECRET-KEY-1[0-9A-Z]{58}"),                               # age
)
SHAPES = tuple((words, re.compile(shape)) for words, shape in KINDS)
# A line ends by a newline (two where a program wrote CR LF), or by one spelled out in a string of code.
_END = rb"(?:\n|\\r|\\n)+"
_BODY = rb"[A-Za-z0-9+/=]{40,}"
_END_MARK = b"-----END PRIVATE KEY-----"
PRIVATE_KEY = re.compile(
    rb"-----BEGIN[ A-Z0-9_-]{0,100}PRIVATE KEY(?: BLOCK)?-----" + _END
    # what an encrypted key and an armoured one say ahead of their body
    + rb"(?:(?:Proc-Type|DEK-Info|Version|Comment|Charset|MessageID|Hash):[^\n\\]*" + _END + rb")*"
    # two lines of body, or one with the closing mark after it (a key of the shortest kind has one line)
    + rb"(?:" + _BODY + _END + rb"(?:" + _BODY + _END + rb")*" + _BODY
    + rb"|" + _BODY + rb"(?=" + _END + rb"-----END))")


def found(strings: bytes) -> list[bytes]:
    """What of the strings of a program (name_scan.NameScan.strings_of) has the shape of a key: each
    such line, and each private key with its body, closed so that the scanner reads it as one."""
    lines: dict[int, bytes] = {}
    for words, shape in SHAPES:
        for word in words:
            at = strings.find(word)
            while at >= 0:
                start = strings.rfind(b"\n", 0, at) + 1
                end = strings.find(b"\n", at)
                end = len(strings) if end < 0 else end
                if shape.search(strings, start, end):
                    lines[start] = strings[start:end]
                at = strings.find(word, end)
    keys = []
    at = strings.find(b"-----BEGIN")
    while at >= 0:
        if key := PRIVATE_KEY.match(strings, at):
            keys.append(key[0] + b"\n" + _END_MARK)
        at = strings.find(b"-----BEGIN", at + 1)
    return [lines[start] for start in sorted(lines)] + keys


def is_settings(name: str) -> bool:
    """Whether a file of this name is where settings are written, keys with no shape of their own
    among them."""
    name = name.lower()
    return name.startswith(".env.") or name.endswith(tuple(SETTINGS_SUFFIXES))
