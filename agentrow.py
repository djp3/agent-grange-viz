# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""
The agents, in a strip of its own under the grid: how many there are and what state they are in.

    ──────────┼───────────────────────────────────────────────────────────────────────
     agents   │   all           ● alice-web     ● bob-docs      ◐ kenji-billing  2 ›
     by lead  │   9 agents        3 agents        2 agents        4 agents
              │   ◐2 ●5 ○2        ◐1 ●2           ●1 ○1           ◐1 ●3

The grid above has a column for every grange, and under agent-grange 1.1.0 its last row said how
many agents each grange's farm had. Since 1.2.0 a grange only carries: agents are listed by lead
agents, each in a statement it signs and puts to any grange, and nothing says which computer an
agent runs on. So this row is not under the grid's columns. It has a cell for every lead agent of the
group shown, by id, and before them, when there is more than one, a cell for all of them
together.

A cell is three lines: the lead agent, how many agents its statement lists, and how many of them
are in each state. The mark before the id is how its statement stands, as the pane of lead
agents marks it (news.stands): ● fresh, ◐ not signed again when it should have been, ○ none
held. The marks of the states are agent-farm's (news.look): ◐ waiting, ● busy, ○ idle, and · for
any other word a statement used. Those waiting come first: they are who needs someone.

The cell of the lead agent picked (↑ ↓) is lit, as the grid's selected column is, and brought
into view. More lead agents than the window is wide scroll beside the cell for all, which stays;
the wheel over the strip scrolls them without picking another.

Agents are counted here and never named: their names are in the pane of lead agents and in the
raw gossip pane, and nowhere else.

`draw` and `tip_for` are functions of a model.Snapshot; main.py's window lays the strip out
under the grid. Like the pane of lead agents, it says "not known" and draws no cell where there
is no board to count from (news.unknown): while the grange refuses every request, before it has
answered for the first time, and where its board lists no group.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from rich.cells import cell_len, set_cell_size
from rich.style import Style
from rich.text import Text

import stack
from fmt import age, fit, one_line
from model import Lead, Snapshot
from news import LATE, ORDER, look, nobody, stands, unknown, used
from theme import DIVIDER, GOOD, INK, INK2, MUTED, RAISED, WARN

HEIGHT = stack.STRIP_H                           # the strip, with the rule over it: what the window keeps for it
LINES = HEIGHT - 1                               # a cell: the lead agent, how many agents, their states
SOURCE = "by lead"                               # under the row's name, as the grid's rows have theirs
CELL_MIN, CELL_MAX = 13, 22                      # how wide a cell may be, its mark and its gap included
ID = 16                                          # the most of a lead agent's id that a cell shows
EVERYONE = "all"                                 # the cell for every lead agent together


@dataclass
class View:
    """What the window remembers of the strip between redraws."""
    start: int = 0                               # the first lead agent's cell that is shown
    follow: bool = True                          # bring the one picked into view at the next layout


def tally(agents) -> list:
    """[(state, how many)] for a list of agents: agent-farm's three states in the order the
    pane of lead agents lists them, those waiting first, then any other word a statement
    used, by name. A state nobody is in is left out."""
    seen: dict = {}
    for a in agents or ():
        seen[a.state] = seen.get(a.state, 0) + 1
    return sorted(seen.items(), key=lambda kv: (ORDER.get(kv[0], len(ORDER)), kv[0]))


def _marks(states: list) -> list:
    """A tally as the strip writes it: [(mark, its style, how many)], with every word that is
    none of agent-farm's three counted together under one dot."""
    out, other = [], 0
    for state, n in states:
        if state in ORDER:
            out.append(look(state) + (n,))
        else:
            other += n
    return out + ([look("") + (other,)] if other else [])


def held(leads: list) -> list:
    """The lead agents that are on the board: this grange holds a statement of each."""
    return [lead for lead in leads if lead.held]


def everyone(leads: list) -> tuple:
    """(how many agents, their tally or None) over every lead agent on the board. The tally is
    None when any of them is counted and not listed: the states of some would be left out."""
    on = held(leads)
    n = sum(_count(lead) for lead in on)
    if any(lead.agents is None for lead in on):
        return n, None
    return n, tally([a for lead in on for a in lead.agents])


def _count(lead: Lead) -> int:
    return lead.count if lead.count is not None else len(lead.agents or ())


def _agents(n: int) -> str:
    return f"{n} agent{'' if n == 1 else 's'}"


def _cut(text: str, width: int) -> str:
    """`text` in at most `width` cells, ending in … where it was cut."""
    if cell_len(text) <= width:
        return text
    return set_cell_size(text, max(0, width - 1)).rstrip() + "…"


def _said(states: Optional[list]) -> str:
    """A tally as plain text, to measure it by."""
    if states is None:
        return "states ?"
    return " ".join(f"{mark}{n}" for mark, _, n in _marks(states))


def _needs(lead: Lead) -> int:
    """How many cells the widest of a lead agent's three lines takes."""
    name = min(ID, cell_len(one_line(lead.name)))
    if not lead.held:
        return max(name, cell_len("no statement"))
    return max(name, cell_len(_agents(_count(lead))), cell_len(_said(None if lead.agents is None else tally(lead.agents))))


def layout(leads: list, width: int, picked: Optional[str], view: View) -> tuple:
    """(cell width, whether the cell for all is drawn, the lead agents shown, hidden on the left,
    hidden on the right). Every cell is as wide as the widest needs, within limits. The cell
    for all stays at the left; the lead agents scroll beside it."""
    avail = max(0, width - stack.GUTTER)
    whole = len(leads) > 1
    total = everyone(leads)
    need = max([_needs(lead) for lead in leads] +
               ([max(cell_len(_agents(total[0])), cell_len(_said(total[1])))] if whole else []), default=0)
    cw = max(CELL_MIN, min(CELL_MAX, need + 4))
    pinned = 1 if whole else 0
    if avail // cw >= len(leads) + pinned:
        view.start = 0
        return cw, whole, leads, 0, 0
    cw = max(CELL_MIN, min(cw, (avail - 5) // (pinned + 1)))     # a narrow window: narrower cells before none
    room = max(1, (avail - 5) // cw - pinned)        # beside the pinned cell, leaving room for "n ›"
    names = [lead.name for lead in leads]
    if view.follow and picked in names:              # a key picked another: bring it into view
        i = names.index(picked)
        if i < view.start:
            view.start = i
        elif i >= view.start + room:
            view.start = i - room + 1
    view.follow = False
    view.start = max(0, min(view.start, len(leads) - room))
    shown = leads[view.start:view.start + room]
    return cw, whole, shown, view.start, max(0, len(leads) - view.start - room)


def _tip(key: str) -> Style:
    return Style.from_meta({"tip": key})


def _pad(t: Text, cw: int, on: Optional[str]) -> Text:
    """A line of a cell made exactly `cw` cells wide, on the cell's background."""
    t.truncate(cw, overflow="crop", pad=True)
    if on:
        t.stylize(on)
    return t


def _states(states: Optional[list], room: int) -> Text:
    """A tally in at most `room` cells. A count is written whole or not at all: where the
    cell is too narrow for every state, the last it has room for is followed by …."""
    t = Text()
    if states is None:
        return t.append(fit(room, "states ?", "?"), style=MUTED)
    marks = _marks(states)
    for i, (mark, style, n) in enumerate(marks):
        more = i < len(marks) - 1
        if t.cell_len + (1 if i else 0) + cell_len(f"{mark}{n}") + (1 if more else 0) > room:
            return t.append("…", style=MUTED) if t.cell_len < room else t
        t.append(" " if i else "")
        t.append(mark, style=style)
        t.append(str(n), style=INK2)
    return t


def _cell(mark: str, mstyle: str, name: str, count: Optional[str], states, cw: int, lit: bool, known: bool = True) -> list:
    """The three lines of one cell. `count` None: no statement is held, and the cell says so."""
    on = f"on {RAISED}" if lit else None
    head = Text(" ")
    head.append(mark or " ", style=mstyle)
    head.append(" " + _cut(name, min(ID, cw - 4)), style=f"bold {INK}" if known else MUTED)
    second = Text("   ")
    second.append(count if count is not None else fit(cw - 4, "no statement", "none held", "none"),
                  style=INK2 if count is not None else MUTED)
    third = Text("   ")
    if count is not None:
        third.append_text(_states(states, cw - 4))
    return [_pad(line, cw, on) for line in (head, second, third)]


def draw(snap: Snapshot, picked: Optional[str], width: int, view: View) -> Text:
    """The strip, its rule first: HEIGHT rows whatever it has to say, so that nothing under it
    moves when a lead agent comes or goes. Every cell carries a "tip" in its style's meta,
    which names what tip_for() should explain."""
    why = unknown(snap)                              # no board to count from: no cell, and why in words
    leads = [] if why else snap.leads
    cw, whole, shown, before, after = layout(leads, width, picked, view)
    cells = []                                       # (tip key, its three lines)
    if whole:
        n, states = everyone(leads)
        cells.append(("all", _cell("", MUTED, EVERYONE, _agents(n), states, cw, False)))
    for lead in shown:
        mark, style = stands(lead)
        lit = lead.name == picked
        if lead.held:
            cells.append((f"lead:{lead.name}", _cell(mark, style, one_line(lead.name), _agents(_count(lead)),
                                                     None if lead.agents is None else tally(lead.agents), cw, lit)))
        else:
            cells.append((f"lead:{lead.name}", _cell(mark, style, one_line(lead.name), None, None, cw, lit, known=False)))
    scrolled = Text(f"‹ {before}", style=Style.parse(MUTED) + _tip(f"more:{-before}")) if before else None
    out = Text(no_wrap=True, overflow="crop")
    out.append_text(stack.rule(cw * len(cells) if cells else width, width, scrolled))
    for row in range(LINES):
        start = len(out)
        label = ("agents", SOURCE, "")[row]
        out.append(f" {label:<{stack.GUTTER - 2}}", style=f"bold {INK2}" if row == 0 else MUTED)
        out.stylize(_tip("layer:agents"), start, len(out))
        out.append("│", style=DIVIDER)
        if not cells and row == 0:                   # no cell to draw: why, in words
            out.append(" " + (why or nobody(snap)), style=MUTED)
        for key, lines in cells:
            lines[row].stylize(_tip(key))
            out.append_text(lines[row])
        if after and row == 0:
            out.append(f" {after} ›", style=Style.parse(MUTED) + _tip(f"more:{after}"))
        if row < LINES - 1:
            out.append("\n")
    return out


# ---- what a hover explains ---------------------------------------------------------------------------
def _each(t: Text, states: list) -> None:
    """One line for every state, its mark first."""
    for state, n in states:
        mark, style = look(state)
        t.append("\n")
        t.append(f"{mark} ", style=style)
        t.append(f"{n} {one_line(state)}", style=INK2)


def tip_for(snap: Snapshot, key: str) -> Optional[Text]:
    """The tooltip for a hover target: layer:agents, all, lead:<id>, more:<n>."""
    kind, _, which = key.partition(":")
    t = Text()
    if key == "layer:agents":
        t.append("agents", style=f"bold {INK}")
        t.append(" · how many agents each lead agent lists, and what state they are in\n", style=INK2)
        for mark, style, what in (("●", GOOD, "statement fresh  "), ("◐", WARN, "not signed again when due  "),
                                  ("○", MUTED, "no statement held")):
            t.append(f"{mark} ", style=style)
            t.append(what, style=INK2)
        t.append("\nfirst line   the lead agent\n", style=INK2)
        t.append("second line  how many agents its statement lists\n", style=INK2)
        t.append("third line   how many of them are ", style=INK2)
        for i, state in enumerate(sorted(ORDER, key=ORDER.get)):
            mark, style = look(state)
            t.append(" · " if i else "", style=INK2)
            t.append(f"{mark} ", style=style)
            t.append(state, style=INK2)
        t.append("\nA cell is a lead agent, not a grange: no statement says which computer its agents run on.",
                 style=MUTED)
        return t
    if kind == "more":
        n = int(which)
        t.append(f"{abs(n)} more lead agent{'' if abs(n) == 1 else 's'} off to the {'left' if n < 0 else 'right'}\n",
                 style=INK2)
        t.append("The wheel and the trackpad scroll; ↑ ↓ picks another.", style=MUTED)
        return t
    if key == "all":
        on = held(snap.leads)
        n, states = everyone(snap.leads)
        t.append(EVERYONE, style=f"bold {INK}")
        t.append(f" = {_agents(n)}, listed by {len(on)} lead agent{'' if len(on) == 1 else 's'}", style=INK2)
        _each(t, states or [])
        without = len(snap.leads) - len(on)
        if without:
            t.append(f"\n{without} more lead agent{'' if without == 1 else 's'} "
                     f"hold{'s' if without == 1 else ''} no statement.", style=INK2)
        return t
    lead = next((x for x in snap.leads if x.name == which), None) if kind == "lead" else None
    if lead is None:
        return None
    mark, style = stands(lead)
    t.append(f"{mark} ", style=style)
    t.append(one_line(lead.name), style=f"bold {INK}")
    if not lead.held:
        t.append(" = no statement held\n", style=INK2)
        t.append("Your grange remembers its key and holds no statement of it, so it lists no agents.", style=INK2)
        return t
    spent = used(lead)
    late = spent is not None and spent >= LATE
    t.append(f" = {_agents(_count(lead))}" + (", statement not signed again" if late else ""), style=INK2)
    if lead.agents is None:
        t.append("\nTheir states are not known: GET /v1/agents has not answered for them.", style=INK2)
    else:
        _each(t, tally(lead.agents))
    if lead.left is not None and lead.left <= 0:
        t.append("\nIts statement is past its time, and its agents leave the board with it.", style=INK2)
    elif lead.left is not None:
        t.append(f"\nIts statement expires in {age(lead.left)}" +
                 (", and its agents leave the board with it." if late else "."), style=INK2)
    return t


__all__ = ["View", "draw", "tip_for", "layout", "tally", "everyone", "held", "HEIGHT", "LINES"]
