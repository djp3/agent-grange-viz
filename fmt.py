# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""How numbers are written, the same everywhere, and how text from elsewhere is made safe to draw."""
from __future__ import annotations

import json
import re
import unicodedata
from typing import Optional


def age(seconds: Optional[float]) -> str:
    """3s · 45s · 2m05 · 1h12 · — for unknown."""
    if seconds is None:
        return "—"
    s = max(0, int(seconds))
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m{s % 60:02d}"
    return f"{s // 3600}h{(s % 3600) // 60:02d}"


def short_age(seconds: float) -> str:
    """Whole units only, for a narrow cell: 45s · 8m · 2h."""
    s = max(0, int(seconds))
    return f"{s}s" if s < 60 else f"{s // 60}m" if s < 3600 else f"{s // 3600}h"


def secs(seconds: Optional[float]) -> str:
    """Whole seconds, capped: the WireGuard handshake age."""
    if seconds is None:
        return "—"
    return ">999s" if seconds >= 999.5 else f"{round(seconds)}s"


def ms_int(v: Optional[float]) -> str:
    """Round trip in whole milliseconds, as the tailnet row shows it."""
    if v is None:
        return "—"
    if v >= 999.5:
        return ">999ms"
    return "<1ms" if v < 0.5 else f"{round(v)}ms"


def ms(v: Optional[float]) -> str:
    if v is None:
        return "—"
    return f"{v:.1f}ms" if v < 10 else f"{v:.0f}ms"


def size(n: float) -> str:
    """812B · 4.1k · 2.3M (bytes)."""
    if n < 1000:
        return f"{int(n)}B"
    if n < 1_000_000:
        return f"{n / 1000:.1f}k"
    return f"{n / 1_000_000:.1f}M"


def one_line(text: str) -> str:
    """Words that came from somewhere else (a session's name typed on a teammate's Mac, a
    version file), made safe to put on one line of a terminal: a line break or a tab is
    written as a space and every other control character is left out. So nothing in them can
    end a row, or tell the terminal to do anything."""
    words = " ".join(str(text).replace("\t", " ").splitlines())
    return "".join(ch for ch in words if not (ch < " " or "\x7f" <= ch <= "\x9f"))


def one_id(text: str) -> str:
    """An id (a grange's, a lead agent's, a group's name), made safe in the same way, but with each
    character that may not be there written out: a BEL is the four characters \\x07. Granges and
    lead agents are told apart by their ids, so two that differ must still differ: with the BEL
    left out, "bob" and a BEL would be bob, and take over his column. A backslash is doubled, or
    an id that has those four would be the same."""
    return "".join("\\\\" if ch == "\\" else
                   f"\\x{ord(ch):02x}" if ch < " " or "\x7f" <= ch <= "\x9f" else
                   f"\\u{ord(ch):04x}" if ch in "\u2028\u2029" else ch for ch in str(text))


def _u(ch: str) -> str:
    """A character as JSON's own escape: one \\uXXXX, or two for one beyond the first plane."""
    n = ord(ch)
    if n < 0x10000:
        return f"\\u{n:04x}"
    n -= 0x10000
    return f"\\u{0xd800 + (n >> 10):04x}\\u{0xdc00 + (n & 0x3ff):04x}"


NOT_PLAIN = re.compile(r"[^\n\x20-\x7e]")          # what is neither printable ASCII nor a row's end
UNSAFE = frozenset(("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"))   # controls, format marks (which can turn text
                                                                 # round), lone surrogates, private and unassigned
                                                                 # ones, and the two separators that end a row


def _json_rows(value, depth: int, lead: str = "") -> list:
    pad = " " * depth
    if isinstance(value, dict) and value:
        rows, last = [f"{pad}{lead}{{"], len(value) - 1
        for at, (key, member) in enumerate(value.items()):
            sub = _json_rows(member, depth + 1, json.dumps(str(key), ensure_ascii=False) + ": ")
            sub[-1] += "" if at == last else ","
            rows += sub
        return rows + [pad + "}"]
    if isinstance(value, list) and any(isinstance(member, (dict, list)) for member in value):
        rows, last = [f"{pad}{lead}["], len(value) - 1
        for at, member in enumerate(value):
            sub = _json_rows(member, depth + 1)
            sub[-1] += "" if at == last else ","
            rows += sub
        return rows + [pad + "]"]
    return [pad + lead + json.dumps(value, ensure_ascii=False)]


def json_text(value) -> str:
    """A JSON value written out to be read, and safe to draw. An object has one member to a row,
    in the order it came. A list of plain values, such as an entry of a gossip digest, stays on
    one row. Each level is indented by one space, for a narrow pane.

    It is JSON still, and says what it was given: every character that a terminal would obey or
    that would not draw as itself (a control character, a mark that turns the text round, half a
    surrogate pair) is written as its \\u escape, which JSON reads as that same character.
    Nothing is left out and nothing is replaced, unlike `one_line`."""
    text = "\n".join(_json_rows(value, 0))
    return NOT_PLAIN.sub(lambda m: _u(m.group()) if unicodedata.category(m.group()) in UNSAFE else m.group(), text)


def fit(width: int, *variants: str) -> str:
    """The first variant that fits, else the last one cut."""
    for v in variants:
        if len(v) <= width:
            return v
    return variants[-1][:width]


def counts(d: Optional[dict]) -> str:
    """push 12 · repair 40, or — when not known."""
    if d is None:
        return "—"
    return " · ".join(f"{k} {v}" for k, v in sorted(d.items())) or "none"
