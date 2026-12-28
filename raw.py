# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""
The raw gossip pane: what your grange holds of the lead agent picked, as the gossip message it
would send at that moment (GET /v1/mesh/gossip, docs/openapi.yaml), shown as JSON.

  proto                   the version of the protocol
  group                   all the message says, of one group:
    name, group_superuser_public_key_hash, sending_grange
                          what your grange puts on every message of the group
    granges               one entry for each grange it holds, its own included:
                          [incarnation, counter, leaving]. The selected column's is lit
    lead_agent_digest     one entry for each lead agent it remembers a key for:
                          [key_serial, statement_serial]. The picked lead agent's is lit.
                          Not those whose key was removed: see below
    key_entries           that lead agent's key entry, or none when none is remembered
    lead_agent_statements its statement, with its agents in full, or none when none is held

Nothing here is worked out by the viewer. The text is the grange's answer written out again one
member to a row (`fmt.json_text`, which also makes it safe to draw), so it can be held against
what the rest of the window says of the same lead agent and the same grange. Two things are
done to it for the pane's sake and say so where they are: a text too long to read, a key or a
signature, is shown by its two ends with its length, and a row too wide for the pane goes on
in the next.

One thing is taken out of it. A grange remembers a removed key as its lead agent's newest
entry, so its digest lists that lead agent too (R4.23), and the viewer shows no lead agent
whose key was removed. The source takes those entries out before the text is made, and the
pane says how many at its head: that they are missing is said, and who they are is not. It is
said after the lead agent's id where the first row has room, and on a row of its own where it
has not, so it is never what the edge of the pane cuts.

The pane asks only while it is open, and only for the lead agent picked: main.py tells the
source whom to watch, with `wanted`.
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


SECTION = re.compile(r'  "([a-z_]+)": [{\[]')    # a member of the group object that opens a map or a list


def wanted(snap: Snapshot, lead: Optional[str]) -> Optional[str]:
    """The lead agent id to ask about, or None when there is none to ask with: none is picked,
    or the one picked is no longer among those the grange knows."""
    if not lead:
        return None
    return lead if any(known.name == lead for known in snap.leads) else None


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


def _head(head: Text, notes: list, width: int) -> list:
    """The pane's first row and what is to be said of the answer under it: each note after the
    one before on the same row while there is room, and whole on the next row, set in, where
    there is not. The first row is the pane's own and the one row that is cut, and with the
    notes kept out of the cut it is only ever the lead agent's id and the pane's name."""
    rows = [head]
    for note in notes:
        if rows[-1].cell_len + 2 + note.cell_len <= width:
            rows[-1] = rows[-1] + "  " + note
        else:
            rows.append(Text("  ") + note)
    rows[0].truncate(width, overflow="ellipsis")
    return rows[:1] + [piece for row in rows[1:] for piece in _fold(row, width)]


def draw(snap: Snapshot, lead: Optional[str], grange: Optional[str], width: int) -> Text:
    """The pane for the lead agent picked, in rows no wider than `width`. `grange` is the id of
    the selected column's grange, whose entry in the list of granges is lit; None for none."""
    width = max(20, width)
    name, raw = wanted(snap, lead), snap.raw
    head = Text()
    if name:
        head.append(name, style=f"bold {INK}").append("  ")
    head.append("raw gossip data", style=MUTED)

    def says(words: str) -> Text:
        head.truncate(width, overflow="ellipsis")
        rows = [head] + [Text(line, style=INK2) for line in textwrap.wrap(words, width)]
        return Text("\n").join(rows)

    if snap.refusing:
        return says("Your grange is not running, so it has no gossip to show.")
    if snap.refusal is not None:                     # it answers, and not this viewer: no message is asked for
        return says("Your grange turns the viewer's calls away, so no gossip is read from it. The settings (s) "
                    "say why.")
    if snap.unsent is not None:                      # something answers there, and is asked nothing
        return says("The viewer sends your grange nothing, so no gossip is read from it. The settings (s) say why.")
    if not snap.ever_reached:                        # nothing was read yet: not "no lead agent", as the pane of
        return says("Your grange has not answered yet, so there is no gossip to show.")     # lead agents has it
    if name is None:
        asked = " A gossip message is asked for by lead agent, so there is none to show."
        if not snap.me.groups:                       # no board was read: not "none", as the pane of lead agents has it
            return says("No lead agent is known: your grange's board lists no group." + asked)
        if not snap.has_mesh:                        # which keys it remembers is GET /v1/mesh's to say
            return says("No lead agent is on the board of this group: your grange holds no statement." + asked)
        return says("No lead agent is known in this group: your grange holds no statement and remembers no key." + asked)
    if raw is None or raw.lead != name or raw.state == "asking":
        return says("Asking your grange…" if snap.reachable else f"Nothing answers on {snap.where}.")
    if raw.state == "no-route":
        return says(f"Your grange has not answered {GOSSIP}. The viewer asks again every minute.")
    if raw.state != "ok":
        return says(f"Your grange would not answer for this id ({raw.note or 'refused'}).")
    notes = []
    if raw.age is not None and raw.age >= OLD_S:
        notes.append(Text(f"read {age(raw.age)} ago", style=WARN))
    if raw.left_out:
        notes.append(Text(f"without {raw.left_out} removed key{'' if raw.left_out == 1 else 's'}", style=MUTED))
    lit = {"granges": f'   "{grange}": [' if grange else None,      # an entry is three levels in: the message,
           "lead_agent_digest": f'   "{name}": ['}                  # its group, and the map it is in
    rows, section = _head(head, notes, width), ""
    for row in raw.text.split("\n"):
        opened = SECTION.match(row)
        if opened:
            section = opened.group(1)
        elif row.startswith('  "') or row.startswith("  }") or row.startswith("  ]"):
            section = ""                                            # a plain member of the group, or a map's end
        mine = lit.get(section)
        rows += _fold(_row(row, bool(mine) and row.startswith(mine)), width)
    return Text("\n").join(rows)


__all__ = ["draw", "wanted", "GOSSIP"]
