# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""
The raw gossip pane: what your grange holds of the selected grange, as the gossip message it
would send at that moment (GET /v1/mesh/gossip, docs/openapi.yaml), shown as JSON.

  the header    proto, group, superuser_public_key_hash and from: what it puts on every message
  the digest    one entry for each grange it holds a record for, its own included:
                [incarnation, counter, rev, farm_age_s]. The selected grange's is lit
  the records   one body, the selected grange's record with its agents in full, or none when
                your grange holds no record for it

Nothing here is worked out by the viewer. The text is the grange's answer written out again one
member to a row (`fmt.json_text`, which also makes it safe to draw), so it can be held against
what the rows of the Stack say of the same grange. Two things are done to it for the pane's
sake and say so where they are: a text too long to read, a key or a signature, is shown by its
two ends with its length, and a row too wide for the pane goes on in the next.

The pane asks only while it is open, and only for the column selected: main.py tells the source
whom to watch, with `wanted`.
"""
from __future__ import annotations

import re
import textwrap
from typing import Optional

from rich.cells import chop_cells
from rich.text import Text

from fmt import age
from model import Snapshot
from theme import INK, INK2, MUTED, WARN

GOSSIP = "GET /v1/mesh/gossip"
LONG = 96                                # a text longer than this is shown by its two ends
ENDS = (28, 12)                          # how much of each end
OLD_S = 5.0                              # an answer this old is said to be
STRING = re.compile(r'"(?:[^"\\]|\\.)*"')
MEMBER = re.compile(r'( *)("(?:[^"\\]|\\.)*")(: )(.*)\Z', re.S)


def wanted(snap: Snapshot, col) -> Optional[str]:
    """The grange id to ask about for a column, or None when there is none to ask with: no
    column, or an address that no exchange has named. A column's name is a grange id when an
    exchange bound it to the address, and when it is the id of a record that is held or was.
    It is only a guess from the device's hostname otherwise, and that is not asked with."""
    if col is None:
        return None
    if col.key == "me":
        return snap.me.gid or None
    p = col.peer
    known = col.bound is True or (col.bound is None and p is not None and (p.record is not None or p.gone is not None))
    return col.name if known and col.name else None


def _short(row: str) -> tuple:
    """A row with each text longer than LONG cut to its two ends, and how long the longest
    was, or 0 when none was cut."""
    cut = 0

    def ends(m) -> str:
        nonlocal cut
        text = m.group()
        if len(text) - 2 <= LONG:
            return text
        cut = max(cut, len(text) - 2)
        return f"{text[:1 + ENDS[0]]}…{text[-1 - ENDS[1]:]}"

    return STRING.sub(ends, row), cut


def _row(row: str, lit: bool) -> Text:
    row, cut = _short(row)
    member = MEMBER.match(row)
    value = f"bold {INK}" if lit else INK2
    out = Text()
    if member:
        pad, key, sep, rest = member.groups()
        out.append(pad + key + sep, style=f"bold {INK}" if lit else MUTED).append(rest, style=value)
    else:
        out.append(row, style=MUTED if row.strip(" ,") in ("{", "}", "[", "]") else value)
    if cut:
        out.append(f"  {cut} characters, its ends shown", style=MUTED)
    return out


def _fold(row: Text, width: int) -> list:
    """A row as the rows it takes in `width` cells, the later ones set in under the first."""
    if row.cell_len <= width:
        return [row]
    plain = row.plain
    lead = min(len(plain) - len(plain.lstrip(" ")) + 2, max(0, width - 12))
    first = chop_cells(plain, width)[0]
    out, at = [row[:len(first)]], len(first)
    for piece in chop_cells(plain[at:], max(1, width - lead)):
        out.append(Text(" " * lead) + row[at:at + len(piece)])
        at += len(piece)
    return out


def draw(snap: Snapshot, col, width: int) -> Text:
    """The pane for the selected column, in rows no wider than `width`."""
    width = max(20, width)
    if col is None:
        return Text("")
    head = Text().append(col.name, style=f"bold {INK}").append("  raw gossip data", style=MUTED)
    gid, raw = wanted(snap, col), snap.raw

    def says(words: str) -> Text:
        rows = [head] + [Text(line, style=INK2) for line in textwrap.wrap(words, width)]
        return Text("\n").join(rows)

    if snap.refusing:
        return says("Your grange is not running, so it has no gossip to show.")
    if gid is None:
        return says("No grange id is bound to this address yet, so there is no record to ask for.")
    if raw is None or raw.gid != gid or raw.state == "asking":
        return says("Asking your grange…" if snap.reachable else f"Nothing answers on 127.0.0.1:{snap.port}.")
    if raw.state == "no-route":
        return says(f"Your grange has not answered {GOSSIP}. The viewer asks again every minute.")
    if raw.state != "ok":
        return says(f"Your grange would not answer for this id ({raw.note or 'refused'}).")
    if raw.age is not None and raw.age >= OLD_S:
        head.append(f"  read {age(raw.age)} ago", style=WARN)
    mine = f'  "{gid}": ['                           # its entry in the digest, two levels in
    rows = [head]
    for row in raw.text.split("\n"):
        rows += _fold(_row(row, row.startswith(mine)), width)
    return Text("\n").join(rows)


__all__ = ["draw", "wanted", "GOSSIP"]
