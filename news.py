# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""
The lead agents, under the diagnosis: who speaks for agents in the group shown, how each one's
statement stands, and what the statements said as they reached this grange.

The rows above say whether each grange can be heard. Granges only carry: who the agents are is
said by lead agents, each of which signs the list of its agents as a statement and puts it to
any grange (agent-grange 1.2.0). So this is where agents are, by name and state.

    lead agents  default · 2 of 3 on the board · ↑ ↓ picks one · enter shows its gossip
    ▸ ● alice-web  ━━━───────  2 agents  ◐ web-pr-102 review  ● web-pr-98 fix tests
      ● bob-docs   ━━━━━━────  1 agent   ○ docs-pr-7 typo
      ○ carol-api  no statement held
       4s  alice-web  ◐ web-pr-102 review     busy → waiting for its human
      12s  bob-docs   − docs-pr-141 invoice   ended · was idle
      77s  carol-api  ✕ 3 agents went off the board · its statement expired

First the lead agents, one to a row, by id. A statement stands until a time its lead agent
signed, and the bar is how much of that time is used: a lead agent that is running signs again
at about a third, so its bar stays short, and one that has stopped fills its bar and then
leaves the board. A lead agent with a key and no statement is on no board, and is listed so
that it can be seen to be known. One whose key was removed is not listed: no source hands one
on (R4.23). One row is picked (↑ ↓): its gossip message is what the raw
gossip pane shows.

Then what changed, newest first: an agent started or ended, one began waiting for its human,
went busy or went idle, a lead agent came onto the board or went off it with its agents. Down
the first column of the pane and then down the next when the window is wide enough for two or
three.

The marks are agent-farm's: ● busy, ◐ waiting, ○ idle. Nothing here is yellow, the colour of
what is yours to act on: no grange says whose a lead agent is, so the viewer does not know
which agents are yours.

`draw` is a function of a model.Snapshot, the lead agent picked and a size; main.py's window
puts it in a panels.Panel. It draws what Snapshot.leads and Snapshot.news hold and works
nothing out. It draws neither where there is no board to draw from, and says "not known"
instead of "nobody" or "no news":

  • while the grange refuses every request: nothing keeps up what it said before;
  • before the grange has answered for the first time: a viewer started while it is down
    still has the tailnet's devices to show, but what the grange holds has never been read;
  • where the grange's board lists no group: one older than agent-grange 1.2.0 answers a board
    that is not by group, and nothing of it is read.

Where a board was read and lists nobody it says so, and says that no key is remembered only
when GET /v1/mesh has answered: which keys a grange remembers is that route's to say.
"""
from __future__ import annotations

from typing import Optional

from rich.cells import cell_len, set_cell_size
from rich.text import Text

from fmt import age, one_line, short_age
from model import Change, Lead, Snapshot
from stack import GRANGE_DOWN
from theme import AXIS, GOOD, INK, INK2, MUTED, WARN

ORDER = {"waiting": 0, "busy": 1, "idle": 2}     # agent-farm's tiers: who needs someone comes first
# Every width here is in terminal cells, not characters: a character of Chinese, Japanese or
# Korean, and most emoji, take two. A name is measured, cut and padded by what it takes on screen.
COLUMN = 72                                      # a column of changes is at least this wide
SAID = 28                                        # room for "busy → waiting for its human"
NAME = 40                                        # the most of an agent's name that is shown
WHO = 16                                         # the most of a lead agent's id beside a change or in its row
BAR = 10                                         # how wide a statement's bar is
LATE = 0.5                                       # a statement this far through its time has not been signed again
                                                 # when it should have been: a lead agent signs at about a third
ROLL_MIN = 4                                     # the least of a first agent's name worth showing cut
NEVER_ANSWERED = "not known: your grange has not answered yet"
TURNED_AWAY = "not known: your grange turns the viewer's calls away"
SENT_NOTHING = "not known: the viewer sends your grange nothing"
NO_BOARD = "not known: your grange's board lists no group"
NONE_KNOWN = "none known: no statement is held, and no key is remembered"
NONE_HELD = "none on the board: no statement is held"


def unknown(snap: Snapshot) -> Optional[str]:
    """Why there is no board to draw from, in words; None when there is one. The agents' strip
    asks the same, so the two never disagree."""
    if snap.refusing:
        return GRANGE_DOWN
    if not snap.ever_reached:                        # nothing was read of it: it never answered, or only to say no,
        return (TURNED_AWAY if snap.refusal is not None else             # or was asked nothing
                SENT_NOTHING if snap.unsent is not None else NEVER_ANSWERED)
    if not snap.me.groups:                           # a 1.2.0 grange carries one group at least (R5.39)
        return NO_BOARD
    return None


def nobody(snap: Snapshot) -> str:
    """What a board that was read and lists no lead agent comes to. The board says which
    statements are held; which keys are remembered is GET /v1/mesh's to say, so nothing is
    said of keys until it has answered."""
    return NONE_KNOWN if snap.has_mesh else NONE_HELD


def look(state: str) -> tuple:
    """(mark, style) for an agent's state. Any other word than agent-farm's three is passed on
    as it came (R4.1) and gets no mark of its own: where it is drawn, the word is beside it."""
    return {"busy": ("●", GOOD), "waiting": ("◐", f"bold {INK}"), "idle": ("○", INK2)}.get(state, ("·", MUTED))


def mark_of(c: Change) -> tuple:
    if c.kind == "state":
        return look(c.after)
    return {"started": ("+", f"bold {INK}"), "on": ("+", f"bold {INK}"),
            "ended": ("−", MUTED), "off": ("✕", MUTED)}.get(c.kind, ("·", MUTED))


def said(c: Change) -> str:
    """The change in words."""
    if c.kind == "started":
        return f"started · {c.after}"
    if c.kind == "ended":
        return f"ended · was {c.before}"
    if c.kind == "state":
        return f"{c.before} → {c.after}" + (" for its human" if c.after == "waiting" else "")
    some = f"{c.agents} agent{'' if c.agents == 1 else 's'}"
    where = "came onto the board" if c.kind == "on" else "went off the board"
    return f"{some} {where}" + (f" · {c.note}" if c.note else "")


def used(lead: Lead) -> Optional[float]:
    """How much of its statement's time is used, 0 to 1; None when it holds none, or the time
    is not known. A statement with no time left has used all of it, whatever that is measured
    against: one first seen past its time has nothing to be measured against."""
    if lead.left is None:
        return None
    if lead.left <= 0:
        return 1.0
    if not lead.term:
        return None
    return max(0.0, min(1.0, 1.0 - lead.left / lead.term))


def stands(lead: Lead) -> tuple:
    """(mark, style) for how a lead agent stands on the board: ● a statement that is fresh,
    ◐ one that should have been signed again by now, ○ none held."""
    if not lead.held:
        return "○", MUTED
    spent = used(lead)
    return ("◐", WARN) if spent is not None and spent >= LATE else ("●", GOOD)


def _cut(text: str, width: int) -> str:
    """`text` in at most `width` cells, ending in … where it was cut. A character two cells
    wide is left out whole, never cut through."""
    if cell_len(text) <= width:
        return text
    return set_cell_size(text, max(0, width - 1)).rstrip() + "…"


def _field(text: str, width: int) -> str:
    """`text` cut to `width` cells and padded to one more: a field, and the gap after it."""
    cut = _cut(text, width)
    return cut + " " * (width + 1 - cell_len(cut))


def _named(agent) -> str:
    """An agent in a roll call. A mark says busy, waiting or idle; any other state has no
    mark of its own, so it is said in words beside the name."""
    return agent.name if agent.state in ORDER else f"{agent.name} ({agent.state})"


def _count(n: int) -> str:
    return f"{n} agent{'' if n == 1 else 's'}"


def row(lead: Lead, picked: bool, who_w: int, w: int) -> Text:
    """One lead agent: whether it is the one picked, how it stands, its id, its statement's bar,
    how many agents it lists and who they are, those waiting first, as many as the row holds
    and then how many more there are. The first is cut rather than left out, so that a lead
    agent with agents never shows none of them."""
    mark, style = stands(lead)
    t = Text(no_wrap=True)
    t.append("▸ " if picked else "  ", style=f"bold {INK}")
    t.append(f"{mark} ", style=style)
    t.append(_field(one_line(lead.name), who_w), style=f"bold {INK}" if picked else INK)
    if not lead.held:
        t.append("no statement held", style=MUTED)
        return t
    spent = used(lead)
    if spent is not None:
        fill = max(0, min(BAR, round(spent * BAR)))
        t.append("━" * fill, style=style).append("─" * (BAR - fill), style=AXIS).append("  ")
    count = lead.count if lead.count is not None else len(lead.agents or ())
    t.append(f"{_count(count):<9}", style=INK2)
    rest = sorted(lead.agents or (), key=lambda a: ORDER.get(a.state, 3))    # stable: its own order within a tier
    for i, agent in enumerate(rest):
        more = len(rest) - i - 1                                             # those after this one
        room = w - t.cell_len - 4 - (cell_len(f"  +{more} more") if more else 0)
        named = _named(agent)
        if cell_len(named) > room:
            if i or room < ROLL_MIN:                                         # not the first, or no room for any of it
                t.append(f"  +{more + 1} more", style=MUTED)
                break
            named = _cut(named, room)
        amark, astyle = look(agent.state)
        t.append(f"  {amark} ", style=astyle)
        t.append(named[:len(agent.name)], style=INK2)
        t.append(named[len(agent.name):], style=MUTED)                       # its state in words, where no mark says it
    return t


def line(c: Change, who_w: int, name_w: int) -> Text:
    """One change: its age, whose statement, its mark, the agent and what happened."""
    mark, style = mark_of(c)
    t = Text(no_wrap=True)
    t.append(f"{short_age(c.age):>4}  ", style=MUTED)
    t.append(_field(one_line(c.lead), who_w), style=INK2)
    t.append(f"{mark} ", style=style)
    if c.kind in ("on", "off"):
        t.append(said(c), style=INK2 if c.kind == "on" else MUTED)
    else:
        gone = c.kind == "ended"
        t.append(_field(c.name, name_w), style=INK2 if gone else INK)
        t.append(said(c), style=MUTED if gone else INK2)
    return t


def _title(title: str, subtitle: str) -> Text:
    t = Text(no_wrap=True)
    t.append(title, style=f"bold {INK2}")
    t.append("  " + subtitle, style=MUTED)
    return t


def _window(n: int, at: int, room: int) -> range:
    """Which `room` of `n` rows to show so that row `at` is among them."""
    start = max(0, min(at - room // 2, n - room))
    return range(start, min(n, start + room))


def draw(snap: Snapshot, picked: Optional[str], w: int, h: int) -> list:
    """The pane as lines of Text, title first, for a pane w wide and h high. `picked` is the id
    of the lead agent picked, or None."""
    why = unknown(snap)
    if why:                                           # no board to draw from: neither lead agents nor "none"
        head = _title("lead agents", why)
        head.truncate(w, overflow="ellipsis")
        return [head]
    leads, changes = snap.leads, snap.news[::-1]
    group = one_line(snap.me.group) + " · " if snap.me.group else ""
    if leads:
        on = sum(1 for lead in leads if lead.held)
        head = _title("lead agents", f"{group}{on} of {len(leads)} on the board · ↑ ↓ picks one · enter shows its gossip")
    else:
        head = _title("lead agents", group + nobody(snap))
    head.truncate(w, overflow="ellipsis")
    out = [head]
    rows = max(0, h - 1)
    # the lead agents: half the pane at most while there is news to show under them
    room = min(len(leads), rows if not changes else max(1, (rows + 1) // 2))
    who_w = max((min(WHO, cell_len(one_line(lead.name))) for lead in leads), default=0)
    at = next((i for i, lead in enumerate(leads) if lead.name == picked), 0)
    shown = _window(len(leads), at, room - 1 if room < len(leads) and room > 1 else room)
    for i in shown:
        t = row(leads[i], leads[i].name == picked, who_w, w)
        t.truncate(w, overflow="ellipsis")
        out.append(t)
    if leads and len(shown) < len(leads) and room > 1:
        more = Text(f"    +{len(leads) - len(shown)} more lead agent{'' if len(leads) - len(shown) == 1 else 's'}",
                    style=MUTED, no_wrap=True)
        more.truncate(w, overflow="ellipsis")
        out.append(more)
    rows -= len(out) - 1
    if rows <= 0:
        return out
    if not changes:
        watched = f" in the {age(snap.watched)} this viewer has been watching" if snap.watched is not None else " yet"
        none = Text("  no statement has changed" + watched, style=MUTED, no_wrap=True)
        none.truncate(w, overflow="ellipsis")
        return out + [none]
    across = max(1, min(3, w // COLUMN))
    each = w // across
    told = changes[:rows * across]
    told_w = max((min(WHO, cell_len(one_line(c.lead))) for c in told), default=0)
    fixed = 6 + told_w + 1 + 2 + 1                               # age, whose, mark, the gap after the name
    longest = max((cell_len(c.name) for c in told), default=0)   # no wider than the names in view need
    name_w = max(12, min(longest, NAME, each - 2 - fixed - SAID))
    cells = [line(c, told_w, name_w) for c in told]
    for r in range(min(rows, len(cells))):
        t = Text(no_wrap=True)
        for cell in cells[r::rows]:
            cell.truncate(max(1, each - 2), overflow="ellipsis", pad=True)
            t.append_text(cell)
            t.append("  ")
        t.rstrip()
        t.truncate(w, overflow="ellipsis")
        out.append(t)
    return out


def tip(demo: bool = False) -> Text:
    """What the pane is and what its marks mean, for the pointer."""
    t = Text()
    t.append("lead agents", style=f"bold {INK}")
    t.append(" · who speaks for agents in this group, and what their statements said\n", style=INK2)
    for mark, style, what in (("●", GOOD, "a lead agent whose statement is fresh; in a list of agents, one that is busy"),
                              ("◐", WARN, "a lead agent whose statement is past half its time and not signed again"),
                              ("○", MUTED, "a lead agent with no statement held; in a list of agents, one that is idle"),
                              ("◐", f"bold {INK}", "an agent waiting for its human"),
                              ("+", f"bold {INK}", "an agent started, or a lead agent came onto the board"),
                              ("−", MUTED, "an agent ended"),
                              ("✕", MUTED, "a lead agent went off the board, and its agents with it")):
        t.append(f"{mark} ", style=style)
        t.append(what + "\n", style=INK2)
    t.append("The bar is how much of a statement's time is used. A lead agent that is running signs again at about a "
             "third; one that has stopped fills its bar and leaves the board.", style=MUTED)
    if demo:
        t.append(" Every agent in the demo is made up.", style=MUTED)
    return t


__all__ = ["draw", "tip", "look", "mark_of", "said", "row", "line", "used", "stands", "unknown", "nobody"]
