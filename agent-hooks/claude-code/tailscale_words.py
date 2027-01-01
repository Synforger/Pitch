"""What a `tailscale` command line sends, said as the command that sends the same way.

outgoing.py (other_sends) asks it, and reads the answer with the readers of ssh, nc and scp. The program inside the
macOS app is `Tailscale`, so that spelling names it too. A call that sends nothing (`status`, `ip`, `ping`,
`file get`, `serve status`) is none of these.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import NamedTuple

NAMES = frozenset({"tailscale", "Tailscale"})
#: The global options whose next word is their value.
GLOBAL_VALUED = frozenset({"--socket", "-socket"})


class TailscaleSend(NamedTuple):
    """`tool`: "ssh" or "nc" with the words `args`; "file" for `file cp`, with the files and then the machine in
    `args`, and `name` the name the file is given there."""

    tool: str
    args: list[str]
    name: str = ""


def tailscale_send(args: Sequence[str]) -> TailscaleSend | None:
    """The send of the words after `tailscale`, or None where they send nothing read here."""
    words = list(args)
    while words and words[0].startswith("-"):
        words = words[2 if words[0] in GLOBAL_VALUED else 1:]
    if words[:1] in (["ssh"], ["nc"]):
        return TailscaleSend(words[0], words[1:])
    if words[:2] != ["file", "cp"]:
        return None
    operands: list[str] = []
    name = ""
    rest = iter(words[2:])
    for word in rest:
        option, equals, value = word.lstrip("-").partition("=")
        if word == "-" or not word.startswith("-"):
            operands.append(word)
        elif option == "name":
            name = value if equals else next(rest, "")
    return TailscaleSend("file", operands, name) if len(operands) > 1 else None
