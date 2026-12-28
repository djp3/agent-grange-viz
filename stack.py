# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""
The Stack: where in the stack does a peer break?

Every discovered grange gets a column and every layer of the communication plane a row, from
headscale at the top to what the grange reports of itself at the bottom. A column reads top to
bottom like a trace: green marks for as long as the layer holds, one clear break where the
first layer fails, and everything beneath it greyed as the consequence. A closed lid, another
version of the protocol, a stale image and a grange that has gone quiet break at different
heights, so the question answered is not "who is missing" (agent-frolic shows that) but "why,
and whose move is it".

    headscale  the column heads: ★ you, ● online, ○ offline, as headscale tells your sidecar
    tailnet    ● direct, ○ relayed (through DERP, or another device), ✗ no path, beside the round trip in whole ms;
               under it the seconds since the last WireGuard handshake. Your column: your own
               sidecar (★ ok, ◐ no control, ✗ no socket or logged out)
    gossip     ● last exchange good, ✗ failing, ○ never tried, beside its age or the failure's
               code; under it exchanges sent ↑ and received ↓. A grange that does not carry the
               group shown is greyed: the two have nothing to say to each other about it
    report     what the grange says of itself, as yours holds it: the time since it was last
               heard from as a bar against the 60 s expiry; under it its counter
    verdict    one word: where the column breaks, or that it holds

A grange no longer says who its agents are: lead agents do, in statements that any grange
carries (agent-grange 1.2.0). So no row here counts agents by grange.

This module is the logic and the drawing, as functions of a model.Snapshot; main.py is the
window around it. Whatever a Snapshot does not know (None) is drawn as not known, greyed, and
never counts as a break: each peer's gossip and report cells where the grange has not
answered GET /v1/mesh, or answered it in a shape this viewer does not read, as an older grange
does; the headscale and tailnet rows where it has not answered GET /v1/tailnet,
through which it relays its sidecar (docs/openapi.yaml); and every row while its image is out
of date. It then answers 503 to every request and gossips with nobody (R5.16), so nothing it
said before is drawn: nothing keeps it up, and an age that stands still reads as live.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Optional

from rich.style import Style
from rich.text import Text

from address import is_here
from fmt import age, counts, fit, ms_int, secs, short_age, size
from model import EXPIRE_S, RELEASE, Event, Peer, Snapshot
from theme import (AXIS, BREAK_BG, CRIT, DIVIDER, GHOST, GOOD, INK, INK2, MUTED, RAISED, WAITING, WARN,
                   YOU_BG)

LAYERS = ("tailnet", "gossip", "report")
MAX_LINES = {"tailnet": 2, "gossip": 2, "report": 2}              # rows a layer needs at most
SOURCE = {"tailnet": "sidecar", "gossip": ":7789", "report": ""}  # under the row's name
ROLE_ORDER = {"you": 0, "successor": 1, "neighbour": 2, "pool": 3, "outside": 4, "": 5}
TONE = {"ok": GOOD, "warn": WARN, "bad": CRIT, "none": MUTED, "you": WAITING}
MARK = {"ok": "●", "warn": "◐", "bad": "✗", "none": "○", "you": "✗"}
GUTTER = 11
PANEL_H = 11                                   # the liveness and tailnet band, its rule included
PANEL_MIN = 7
DIAG_MIN = 7                                   # the diagnosis keeps its rule, title and five rows
NEWS_MIN = 5                                   # the lead agents under it: a blank line, its title, three rows
STRIP_H = 4                                    # the agents' strip under the grid: its rule and three rows (agentrow.py)
# A verdict that is too wide for its column, shorter. A column leaves the word ten cells at most.
SHORT = {"refused": "refuse", "timeout": "t/o", "offline": "off", "expired": "gone", "outdated": "503",
         "no report": "none", "no sock": "sock?", "log out": "logout", "stopped": "stop",
         "unknown": "?", "old proto": "older", "new proto": "newer"}
OTHER_GROUP = ("other group", "other grp", "other")      # of a grange that does not carry the group shown: the
                                                         # whole word in a tip, and the widest column has room
                                                         # for the second, in the gossip cell and in the verdict
SIDECAR_WORD = {"ok": ("ok",), "no-control": ("no control", "no ctrl", "ctrl?"),
                "no-socket": ("no socket", "no sock", "sock?"), "logged-out": ("logged out", "log out", "logout"),
                "unknown": ("unknown", "?")}
MESH = "GET /v1/mesh"                           # gossip per address, bindings and reports come from it
TAILNET = "GET /v1/tailnet"                     # the sidecar and every device it lists come from it
GRANGE_DOWN = "not known: your grange is not running"     # the pane of lead agents says it of them all then
UNKNOWN = ("fit", "not known", "unknown", "?")  # what a cell reads when nothing can vouch for it
COUNTER_MIN = 5                                 # the digits the narrowest cell has room for after a letter or a …


def _counter(n: int) -> tuple:
    """A counter for a cell: "ctr 535", "c535" where the column is narrow, and where the narrowest
    has no room for the whole number, a … and its last digits. Those are the ones that move
    with every heartbeat, and the … keeps what is left from being read as the number: cut at
    its end, 123457 would read as 12345."""
    digits = str(n)
    whole = ("fit", f"ctr {digits}", f"c{digits}")
    return whole + (f"…{digits[-COUNTER_MIN:]}",) if len(digits) > COUNTER_MIN else whole


@dataclass
class Cell:
    tone: str                                  # ok · warn · bad · none · you
    lines: list                                # str, ("fit", variants…) or ("bar", fraction, tone)
    glyph: Optional[str] = None                # a mark of its own instead of the tone's
    ghost: bool = False                        # stale or not known: drawn like the cells below a break


@dataclass
class Column:
    key: str
    name: str
    bound: Optional[bool]
    role: str
    addr: str
    peer: Optional[Peer] = None                # None for your own column
    cells: list = field(default_factory=list)
    brk: Optional[int] = None
    verdict: str = "ok"
    vtone: str = "ok"
    diag: Optional[tuple] = None               # (tone, layer, evidence, advice)
    online: Optional[bool] = True              # headscale's hint, via the sidecar; None: not known
    stale: bool = False                        # the hint and the tailnet values are last known

    def at(self, layer: str) -> Cell:
        return self.cells[LAYERS.index(layer)]

    @property
    def label(self) -> str:
        """The name, with a ? while no exchange has said who answers there."""
        return self.name + "?" if self.bound is False else self.name


@dataclass
class View:
    """What the window remembers between redraws."""
    sel_key: str = "me"
    view_start: int = 0                        # the first scrolled column beside yours
    follow: bool = True                        # bring the selection into view at the next layout
    by_address: bool = False


def other_proto(snap: Snapshot, g) -> Optional[tuple]:
    """(theirs, yours) when the exchanges with an address fail and a refusal says its grange
    speaks another version of the gossip protocol than yours; else None. Older or newer, the
    two refuse each other (R5.11), and nothing passes until one of them is updated."""
    if g is None or not g.failing or g.proto is None or snap.me.proto is None or g.proto == snap.me.proto:
        return None
    return g.proto, snap.me.proto


def nobody_to_gossip_with(snap: Snapshot) -> Optional[tuple]:
    """(offline, older, newer, elsewhere): how many teammates' granges are out of reach, and which
    way, when there are some and not one of them can be exchanged with now. Offline is
    headscale's word of the device, as of now: not what it last said, and not the hint of the
    grange's last discovery for an address the sidecar lists no device at. Older and newer are
    the version its grange speaks against yours (other_proto). Elsewhere is a grange that has
    said it does not carry the group shown (R5.39): yours sends it nothing about it. None when
    no address is known at all, or when any is left that could answer: a grange that then
    hears from nobody may be at fault itself."""
    offline = older = newer = elsewhere = 0
    for p in snap.peers:
        if not p.address:                              # a report that is gone: there is nobody to try
            continue
        other, tn = other_proto(snap, p.gossip), p.tailnet
        if p.carries is False:
            elsewhere += 1
        elif other is not None:
            older, newer = older + (other[0] < other[1]), newer + (other[0] > other[1])
        elif tn is not None and tn.online is False and not tn.stale and not tn.hint_only:
            offline += 1
        else:
            return None
    return (offline, older, newer, elsewhere) if offline + older + newer + elsewhere else None


def _unknown() -> Cell:
    return Cell("none", [UNKNOWN, ""], glyph="·", ghost=True)


# ---- from a Snapshot to columns ----------------------------------------------------------------
def build(snap: Snapshot, by_address: bool = False) -> list:
    """Your column first, then the peers: successor, neighbours, repair pool, outside, by
    address within each; or all by address, which is the ring R6.10 walks."""
    cols = [_peer(snap, p) for p in snap.peers]
    if by_address:
        cols.sort(key=lambda c: (c.addr or "~", c.name))
    else:
        cols.sort(key=lambda c: (ROLE_ORDER.get(c.role, 5), c.addr or "~", c.name))
    return [_me(snap)] + cols


def _judge(col: Column) -> None:
    for i, cell in enumerate(col.cells):
        if cell.tone in ("bad", "you"):
            col.brk = i
            break
    layer = LAYERS[col.brk] if col.brk is not None else None
    c = col.at
    if layer == "tailnet":
        col.verdict, col.vtone = "offline", "bad"
    elif layer == "gossip":
        first = c("gossip").lines[0]
        word = (first[-1] if isinstance(first, tuple) else first).split()[0]   # the status code
        col.verdict = {"t/o": "timeout", "409": "refused", "403": "refused", "503": "outdated",
                       "old": "old proto", "new": "new proto"}.get(word, word)
        col.vtone = "bad"
    elif layer == "report":                            # the cell says why in a word (expired, left, no report),
        first = c("report").lines[0]                   # or is the bar of a grange held and not heard from
        col.verdict, col.vtone = (first if isinstance(first, str) else "silent"), "bad"
    elif c("report").tone == "warn":
        col.verdict, col.vtone = "quiet", "warn"
    if col.brk is not None and col.cells[col.brk].tone == "you":
        col.vtone = "you"


def _peer(snap: Snapshot, p: Peer) -> Column:
    stopped = snap.refusing
    if stopped:                                        # what the grange said before is last known at best
        p = replace(p, bound=None, carries=None, gossip=None, report=None, gone=None, back_kind="", back_age=None)
    col = Column(p.key, p.name, p.bound, p.gossip.role if p.gossip else "", p.address, peer=p)
    tn, g, rep = p.tailnet, p.gossip, p.report
    elsewhere = p.carries is False                     # its grange has said it does not carry this group
    col.online = tn.online if tn else None
    col.stale = bool(tn and (tn.stale or tn.hint_only))    # the head's mark is no word of now either way

    # tailnet
    if tn is None and snap.has_tailnet and not stopped:    # the sidecar was asked, and lists no device for it
        col.cells.append(Cell("none", [("fit", "no device", "none", "—"), ""], glyph="·", ghost=True))
    elif tn is None or tn.hint_only:                   # no device is known there: no path to draw
        col.cells.append(_unknown())
    elif tn.stale:                                     # your grange can't ask its sidecar: last known, greyed
        col.cells.append(Cell("none", ["stale", secs(tn.handshake_age)], glyph="·", ghost=True))
    elif tn.online is False:                           # headscale says offline: no path to it
        col.cells.append(Cell("bad", ["—", secs(tn.handshake_age)]))
    elif tn.path is None:                              # online, and no session to it yet
        col.cells.append(Cell("none", ["idle", secs(tn.handshake_age)], glyph="·"))
    else:
        col.cells.append(Cell("ok", [ms_int(tn.rtt_ms), secs(tn.handshake_age)],
                              glyph="●" if tn.path == "direct" else "○"))

    # gossip
    if g is None and snap.has_mesh and not stopped:    # the grange was asked, and exchanges with no such address
        col.cells.append(Cell("none", [("fit", "none", "—"), ""], glyph="·", ghost=True))
    elif g is None:
        col.cells.append(_unknown())
    else:
        updown = f"↑{sum(g.sent.values())} ↓{sum(g.recv.values())}"
        code = "t/o" if g.last_status is None else str(g.last_status)
        other = other_proto(snap, g)
        if elsewhere:                                  # nothing is sent it about this group, and that is no fault:
            col.cells.append(Cell("none", [("fit",) + OTHER_GROUP, updown],                          # its refusal
                                  glyph="·", ghost=True))                                              # was the answer
        elif other is not None:                        # another version of the protocol: that is why, whatever
            word = "older" if other[0] < other[1] else "newer"     # the last code. Newer: yours is the old one
            col.cells.append(Cell("bad" if word == "older" else "you", [("fit", f"{word} proto", word, word[:3]), updown]))
        elif g.failing:                                # why it failed, and how long ago; never clipped
            ago = g.last_fail_age or 0.0
            col.cells.append(Cell("bad", [("fit", f"{code} {age(ago)}", f"{code} {short_age(ago)}", code), updown]))
        elif g.last_ok_age is not None:                # the mark says ok; the age is enough
            col.cells.append(Cell("ok", [age(g.last_ok_age), updown]))
        else:
            col.cells.append(Cell("none", ["untried", updown]))

    # report
    if stopped:
        col.cells.append(_unknown())
    elif rep is not None:
        tone = "ok" if rep.seen_age < 20 else "warn" if rep.seen_age < 45 else "bad"
        if p.back_age is not None and p.back_age < 60:
            second = f"↻ {age(p.back_age)}"
        else:
            second = _counter(rep.counter) if rep.counter is not None else ""
        col.cells.append(Cell(tone, [("bar", rep.seen_age / EXPIRE_S, tone), second]))
    elif p.gone is not None:
        ago = p.gone.age
        col.cells.append(Cell("bad", [p.gone.kind, ("fit", f"{age(ago)} ago", f"{short_age(ago)} ago", short_age(ago))]))
    elif elsewhere:                                    # none is held, and none is owed: it is not of this group
        col.cells.append(Cell("none", ["—", ""], glyph="·", ghost=True))
    elif not snap.has_mesh:                            # a report is the mesh's to give: nothing says none is held
        col.cells.append(_unknown())
    else:
        col.cells.append(Cell("none" if p.bound is False else "bad",
                              ["no report", "unbound" if p.bound is False else ""]))

    _judge(col)
    if stopped and col.brk is None:                    # only the tailnet row is there to judge by
        col.verdict, col.vtone = "unknown", "none"
    elif elsewhere and col.brk is None:                # nothing breaks, and nothing of this group is there to hold
        col.verdict, col.vtone = "other group", "none"
    elif not snap.has_mesh and col.brk is None:        # gossip and its report are the mesh's to say, and it has not
        col.verdict, col.vtone = "unknown", "none"
    _diagnose(snap, col, p)
    return col


def _rep_state(p: Peer) -> str:
    if p.report is not None:
        return f"last heard from {age(p.report.seen_age)} ago"
    if p.gone is not None:
        return f"its report {p.gone.kind} {age(p.gone.age)} ago"
    return "no report held"


def _hint(p: Peer) -> str:
    online = p.tailnet.online if p.tailnet else None
    return {True: "hint says online", False: "headscale says offline", None: "tailnet not known"}[online]


def _diagnose(snap: Snapshot, col: Column, p: Peer) -> None:
    g, rep = p.gossip, p.report
    rep_state, hint = _rep_state(p), _hint(p)
    if snap.refusing:
        rep_state = "what your grange held of it is not known"
    elif rep is None and p.gone is None and not snap.has_mesh:     # the mesh has not said: "none held" is not known
        rep_state = "what your grange holds of it is not known"
    layer = LAYERS[col.brk] if col.brk is not None else None
    if layer == "tailnet":
        col.diag = ("bad", "tailnet", f"headscale says offline · no path · {rep_state}",
                    "its sidecar is down or the laptop is off; nothing to do here")
    elif layer == "gossip" and other_proto(snap, g) is not None:
        theirs, ours = other_proto(snap, g)
        if theirs < ours:
            col.diag = ("bad", "gossip", f"tailnet fine · its grange speaks protocol {theirs}, an older version than "
                                         f"yours ({ours}): the two refuse each other (R5.11)",
                        "its owner updates it: make update, in agent-grange")
        else:
            col.diag = ("you", "gossip", f"tailnet fine · its grange speaks protocol {theirs}, a newer version than "
                                         f"yours ({ours}): the two refuse each other (R5.11)",
                        "yours is the older one: make update, in agent-grange")
    elif layer == "gossip" and g is not None:
        code = "t/o" if g.last_status is None else str(g.last_status)
        fails = f"{g.fails} failed, last {age(g.last_fail_age)} ago"
        if code == "t/o":
            if p.gone is not None and p.gone.kind == "left" and p.gone.age < 120:
                col.diag = ("bad", "gossip", f"{hint} · exchanges time out ({fails}) · it said it was leaving "
                                             f"{age(p.gone.age)} ago (R6.16)", "make down; it is gone on purpose")
            else:
                col.diag = ("bad", "gossip", f"{hint} · every exchange times out ({fails}) · {rep_state} "
                                             f"(R6.20, R6.4)",
                            "lid probably closed; the hint lags" if p.tailnet and p.tailnet.online else
                            "its sidecar is down or the laptop is off; nothing to do here")
        elif code == "409":
            what = g.last_note or "another protocol, or another super user key for the group"
            col.diag = ("bad", "gossip", f"tailnet fine · refused 409: {what} (R5.11, R5.34)",
                        "the two granges disagree about the group: compare their versions and its super user key")
        elif code == "503":
            col.diag = ("bad", "gossip", f"tailnet fine · answers 503: image out of date (R5.16) · {rep_state}",
                        "they need make update")
        elif code == "403":
            col.diag = ("bad", "gossip", "refused 403 at the identity check (R5.13)" if not g.last_note else
                        f"refused 403: {g.last_note} (R5.13, R5.41)", "check its tag" if not g.last_note else "")
        else:
            col.diag = ("bad", "gossip", f"answers {code} ({fails})", "")
    elif layer == "report":
        if rep is not None:                            # held, and nothing has refreshed it for 45 s
            col.diag = ("bad", "report", f"{hint} · {rep_state} · expires in "
                                         f"{max(0.0, EXPIRE_S - rep.seen_age):.0f} s (R6.4)",
                        "its grange has stopped, or no longer reaches yours")
        elif p.gone is not None:
            col.diag = ("bad", "report", f"{hint} · {rep_state} (R6.4, R6.6)",
                        {"left": "make down; it is gone on purpose (R6.16)",
                         "expired": "no heartbeat reached you for 60 s"}.get(p.gone.kind, ""))
        else:
            col.diag = ("bad", "report", f"{hint} · {rep_state}", "it should follow within a repair (R5.10)")
    elif col.at("report").tone == "warn":
        col.diag = ("warn", "report", f"{rep_state}; expires at {int(EXPIRE_S)}s (R6.4)", "no heartbeat lately")


def sidecar_cell(snap: Snapshot) -> Cell:
    sc = snap.sidecar
    if sc.stale:                                       # what the grange last said of it, some rounds ago: greyed
        return Cell("none", ["stale", ""], glyph="·", ghost=True)
    word = ("fit", *SIDECAR_WORD.get(sc.state, (sc.state,)))
    since = short_age(sc.since) if sc.since is not None else ""
    if sc.state == "ok":
        return Cell("ok", [word, ""], glyph="★")
    if sc.state == "no-control":
        return Cell("warn", [word, since])
    if sc.state == "unknown":
        return Cell("none", [word, ""], glyph="·", ghost=True)
    return Cell("bad", [word, since])


def _me(snap: Snapshot) -> Column:
    me, sc = snap.me, snap.sidecar
    stopped = snap.refusing
    col = Column("me", "you", True, "you", me.address)
    alone = me.peers_discovered == 0 and not snap.peers
    quiet = not alone and (me.last_gossip_age is None or me.last_gossip_age > 30)
    last = age(me.last_gossip_age) if me.last_gossip_age is not None else ("alone" if alone else "never")
    if me.duplicate_id:
        report = Cell("you", ["dup id", ""])
    elif me.counter is not None:
        report = Cell("ok", [_counter(me.counter), ""])
    else:
        report = Cell("ok", [("fit", "reporting", "ok"), ""])
    nobody = nobody_to_gossip_with(snap) if quiet else None
    rejected = f"rej {sum(me.rejected.values())}"
    if nobody is not None and nobody[2]:               # a teammate's grange is ahead: yours is the old one
        gossip = Cell("you", [("fit", "older proto", "older", "old"), rejected])
    elif nobody is not None:                           # nobody can answer, and none of that is yours to fix
        gossip = Cell("none", [("fit", "nobody", "none"), rejected])
    else:
        gossip = Cell("you" if quiet else ("none" if alone and me.last_gossip_age is None else "ok"), [last, rejected])
    if stopped:                                        # it says nothing now, and what it said is not kept up
        gossip, report = Cell("you", ["stopped", "503"]), _unknown()
    col.cells = [sidecar_cell(snap), gossip, report]
    _judge(col)
    since = age(sc.since) if sc.since is not None else "a while"
    if col.brk is not None:
        layer = LAYERS[col.brk]
        col.verdict = {"tailnet": SIDECAR_WORD.get(sc.state, ("tailnet",))[-1],
                       "gossip": "stopped" if stopped else "old proto" if nobody is not None else "fix me",
                       "report": "dup id"}.get(layer, "fix me")
        socket_lost = (f"the grange can't reach its sidecar's LocalAPI for {since}: discovery is frozen on its last "
                       f"list and every incoming exchange fails the whois check "
                       f"({me.rejected.get('identity', 0)} refused, R5.13); outgoing gossip still works")
        col.diag = ("you", layer,
                    {"tailnet": socket_lost if sc.state == "no-socket" else
                                f"tailscaled is logged out for {since}: no tailnet at all",
                     "gossip": (f"your grange is not running: its image is out of date (built from "
                                f"{me.built or '?'}, the tag is at {me.tag_commit or '?'}), so it answers 503 to "
                                f"every request and gossips with nobody (R5.16)") if stopped else
                               (f"your grange speaks protocol {me.proto}, an older version than "
                                f"{_granges(nobody[2])}: they refuse each other (R5.11)") if nobody is not None else
                               "your grange has not gossiped in a while",
                     "report": "another grange runs with your GRANGE_ID (R4.8)"}[layer],
                    {"tailnet": "docker compose logs tailscale; make up if it stays wedged"
                                if sc.state == "no-socket" else
                                "was the node removed on headscale (R9.5)? ask the admin, then make up",
                     "gossip": "make update" if stopped else "make update, in agent-grange" if nobody is not None
                               else "docker compose logs grange",
                     "report": "pick another GRANGE_ID"}[layer])
    elif sc.state == "no-control" and not sc.stale:
        col.verdict, col.vtone = "ctrl?", "warn"
        col.diag = ("warn", "tailnet", f"tailscaled can't reach the coordination server (headscale) for {since}; "
                                       f"tunnels already up keep working, online marks stop updating",
                    "nothing to do unless it lasts; nobody new can join meanwhile")
    else:
        col.verdict = "you"
    return col


def strangers(snap: Snapshot) -> list:
    """The latest refusal from each source that is no discovered address."""
    out: dict = {}
    for e in snap.strangers:
        out[e.peer] = e
    return list(out.values())


# ---- the height budget -----------------------------------------------------------------------------
def fit_height(height: int) -> tuple:
    """(panel band, lines per cell, blank line between layers): the most the window can hold
    while leaving the agents' strip its rows under the grid, the diagnosis at least a few, and
    the lead agents under it a few more."""
    rest = height - 3 - DIAG_MIN - NEWS_MIN - STRIP_H     # the top line, its rule, and the keys
    for lines, gap in ((3, 1), (3, 0), (2, 1), (2, 0)):
        body = sum(min(lines, MAX_LINES.get(layer, lines)) for layer in LAYERS)
        if PANEL_H + 4 + body + (len(LAYERS) - 1) * gap <= rest:
            return PANEL_H, lines, gap
    return max(PANEL_MIN, rest - 4 - 2 * len(LAYERS)), 2, 0


def layout(cols: list, width: int, view: View) -> tuple:
    """(column width, columns shown, hidden on the left, hidden on the right). Your column
    stays pinned at the left; the others scroll beside it."""
    avail = width - GUTTER
    cw = max(9, min(13, avail // max(1, len(cols))))
    if avail // cw >= len(cols):
        view.view_start = 0
        return cw, cols, 0, 0
    room = max(1, (avail - 5) // cw - 1)             # beside the pinned column, leaving room for "n ›"
    rest = cols[1:]
    keys = [c.key for c in rest]
    if view.follow and view.sel_key in keys:         # a key moved the selection: bring it into view
        i = keys.index(view.sel_key)
        if i < view.view_start:
            view.view_start = i
        elif i >= view.view_start + room:
            view.view_start = i - room + 1
    view.follow = False
    view.view_start = max(0, min(view.view_start, len(rest) - room))
    shown = cols[:1] + rest[view.view_start:view.view_start + room]
    return cw, shown, view.view_start, max(0, len(rest) - view.view_start - room)


# ---- drawing -----------------------------------------------------------------------------------------
def _bar(fraction: float, width: int, tone: str) -> Text:
    fill = max(0, min(width, round(fraction * width)))
    t = Text()
    t.append("━" * fill, style=TONE[tone])
    t.append("─" * (width - fill), style=AXIS)
    return t


def rule(grid_width: int, width: int, note: Optional[Text] = None) -> Text:
    t = Text()
    if note is not None:
        t.append("─", style=DIVIDER)
        t.append_text(note)
        t.append("─" * max(0, GUTTER - 2 - note.cell_len), style=DIVIDER)
    else:
        t.append("─" * (GUTTER - 1), style=DIVIDER)
    t.append("┼" + "─" * max(0, min(grid_width, width - GUTTER)), style=DIVIDER)
    t.append("\n")
    return t


def _greyed(c: Column, li: int) -> bool:
    """Whether a cell is drawn greyed: its column breaks higher up, so it is a consequence and
    no news of its own, or nothing vouches for what it would say."""
    return (c.brk is not None and li > c.brk) or c.cells[li].ghost


def _drawn(c: Column, layer: str) -> tuple:
    """The mark the grid draws in a column's cell, with its colour, for the head of that cell's
    tip: the cell's own, or a dot when the cell is greyed. The dot is in the tips' grey. The
    grid's own grey for it is too faint to read on a tip's background."""
    li = LAYERS.index(layer)
    if _greyed(c, li):
        return "· ", MUTED
    cell = c.cells[li]
    return (cell.glyph or MARK[cell.tone]) + " ", TONE[cell.tone]


def _cell(c: Column, li: int, row: int, cw: int, selected: bool) -> Text:
    cell = c.cells[li]
    below = _greyed(c, li)
    at_break = c.brk == li
    back = (YOU_BG if cell.tone == "you" else BREAK_BG) if at_break else (RAISED if selected else None)
    on = f" on {back}" if back else ""
    plain = on.strip() or None
    t = Text()
    value = cell.lines[row] if row < len(cell.lines) else ""
    if isinstance(value, tuple) and value[0] == "fit":
        value = fit(cw - 3, *value[1:])
    if row == 0:
        mark = "·" if below else (cell.glyph or MARK[cell.tone])
        t.append(" ", style=plain)
        t.append(mark, style=(AXIS if below else TONE[cell.tone]) + on)
        t.append(" ", style=plain)
        if not isinstance(value, tuple):
            t.append(f"{str(value)[:cw - 3]:<{cw - 3}}", style=(GHOST if below else INK) + on)
            return t
    else:
        t.append("   ", style=plain)
    if isinstance(value, tuple):                          # ("bar", fraction, tone)
        b = _bar(value[1], cw - 4, "none" if below else value[2])
        if below:
            b.stylize(AXIS)
        if on:
            b.stylize(plain)
        t.append_text(b)
        t.append(" ", style=plain)
        return t
    t.append(f"{str(value)[:cw - 3]:<{cw - 3}}", style=(GHOST if below else INK2) + on)
    return t


def _tip(key: str) -> Style:
    return Style.from_meta({"tip": key})


def grid(cols: list, width: int, nlines: int, gap: int, view: View) -> Text:
    """The matrix: the headscale row of heads, the layers, the verdicts. Every cell carries a
    "tip" in its style's meta, which names what tip_for() should explain."""
    cw, shown, before, after = layout(cols, width, view)
    out = Text(no_wrap=True, overflow="crop")

    def gutter(label: str = "", style: str = MUTED, tip: Optional[str] = None) -> None:
        start = len(out)
        out.append(f" {label:<{GUTTER - 2}}", style=style)
        if tip:
            out.stylize(_tip(tip), start, len(out))
        out.append("│", style=DIVIDER)

    def bg(c: Column) -> str:
        return f" on {RAISED}" if c.key == view.sel_key else ""

    gutter("headscale", f"bold {INK2}", tip="layer:headscale")
    for c in shown:
        start = len(out)
        out.append(" ", style=bg(c).strip() or None)
        if c.key == "me":
            out.append("★", style=GOOD + bg(c))
        elif c.online is None:
            out.append("·", style=MUTED + bg(c))
        else:
            out.append("●" if c.online else "○", style=(MUTED if c.stale else GOOD if c.online else CRIT) + bg(c))
        out.append(f" {c.name[:cw - 3]:<{cw - 3}}", style=f"bold {INK}" + bg(c))
        out.stylize(_tip(f"head:{c.key}"), start, len(out))
    if after:
        hidden_bad = sum(1 for c in cols[1 + before + len(shown) - 1:] if c.vtone in ("bad", "you"))
        out.append(f" {after} ›", style=Style.parse(MUTED) + _tip(f"more:{after},{hidden_bad}"))
        if hidden_bad:
            out.append(f"✗{hidden_bad}", style=CRIT)
    out.append("\n")
    scrolled = None                               # columns off to the left, and how many of them break
    if before:
        hidden_bad = sum(1 for c in cols[1:1 + before] if c.vtone in ("bad", "you"))
        scrolled = Text(f"‹ {before}", style=Style.parse(MUTED) + _tip(f"more:{-before},{hidden_bad}"))
        if hidden_bad:
            scrolled.append(f" ✗{hidden_bad}", style=CRIT)
    out.append_text(rule(cw * len(shown), width, scrolled))

    for li, layer in enumerate(LAYERS):
        for row in range(min(nlines, MAX_LINES.get(layer, nlines))):
            if row == 0:
                gutter(layer, f"bold {INK2}", tip=f"layer:{layer}")
            elif row == 1:
                gutter(SOURCE[layer], MUTED, tip=f"layer:{layer}")
            else:
                gutter()
            for c in shown:
                t = _cell(c, li, row, cw, c.key == view.sel_key)
                t.stylize(_tip(f"{layer}:{c.key}"))
                out.append_text(t)
            out.append("\n")
        if gap and li < len(LAYERS) - 1:
            gutter()
            for c in shown:
                out.append(" " * cw, style=bg(c).strip() or None)
            out.append("\n")
    out.append_text(rule(cw * len(shown), width))
    gutter("verdict", f"bold {INK2}", tip="layer:verdict")
    for c in shown:
        word = Text()
        word.append(f" {'●' if c.vtone == 'ok' else '·' if c.vtone == 'none' else MARK[c.vtone]} ",
                    style=TONE[c.vtone] + bg(c))
        shorter = OTHER_GROUP[1:] if c.verdict == OTHER_GROUP[0] else (SHORT.get(c.verdict, c.verdict),)
        word.append(f"{fit(cw - 3, c.verdict, *shorter):<{cw - 3}}",
                    style=(INK2 if c.vtone == "ok" else MUTED if c.vtone == "none" else f"bold {INK}") + bg(c))
        word.stylize(_tip(f"verdict:{c.key}"))
        out.append_text(word)
    return out


def diagnosis(cols: list, snap: Snapshot, width: int) -> Text:
    """Every column that breaks or degrades, in plain words; yours first."""
    lines = []
    head = Text()
    head.append("diagnosis", style=f"bold {INK2}")
    head.append("  where each column breaks, read from the top", style=MUTED)
    lines.append(head)
    rows = [c for c in cols if c.diag]
    rows.sort(key=lambda c: ({"you": 0, "bad": 1, "warn": 2}[c.diag[0]], LAYERS.index(c.diag[1]), c.name))
    for c in rows:
        tone, layer, evidence, advice = c.diag
        t = Text()
        t.append(f" {MARK[tone]} ", style=TONE[tone])
        t.append(f"{c.label:<8} ", style=f"bold {WAITING if tone == 'you' else INK}")
        t.append(f"{layer:<8}", style=INK2)
        t.append(evidence, style=WAITING if tone == "you" else INK2)
        if advice:
            t.append(f"  — {advice}", style=MUTED)
        lines.append(t)
    for e in strangers(snap):
        t = Text()
        t.append(f" {MARK['bad']} ", style=CRIT)
        t.append(f"{e.peer:<17}", style=f"bold {INK}")
        req = {409: "R5.11", 403: "R5.13", 413: "R5.17"}.get(e.status, "R5.12")
        t.append(f"refused {e.status} {age(e.age)} ago: {e.note.split(' (')[0]} ({req})", style=INK2)
        t.append("  — no longer a discovered address" if e.status == 409 else
                 "  — not a discovered address; the ACL should have stopped it", style=MUTED)
        lines.append(t)
    if not rows and not snap.strangers:               # green all the way down only where every column is: one that
        whole = all(c.vtone == "ok" for c in cols)    # is not known, or of another group, breaks nothing either
        t = Text(" ● ", style=GOOD if whole else MUTED)
        t.append("every column reads green down to its report" if whole else "no column breaks", style=INK2)
        lines.append(t)
    unread = snap.mesh_unread and not snap.has_mesh   # it answered: that is not the route being silent
    silent = tuple(route for route, has in ((MESH, snap.has_mesh or unread), (TAILNET, snap.has_tailnet)) if not has)
    if silent and not snap.demo:
        t = Text(" · ", style=MUTED)
        what = {(MESH,): "the gossip and report rows come", (TAILNET,): "the headscale and tailnet rows come",
                (MESH, TAILNET): "the headscale, tailnet, gossip and report rows come"}[silent]
        t.append(f"{what} from {' and '.join(silent)}, which this grange has not answered: "
                 f"they read as not known until it does; --demo shows them on made-up data", style=MUTED)
        lines.append(t)
    if unread and not snap.demo:
        t = Text(" · ", style=MUTED)
        t.append(f"the gossip and report rows come from {mesh_silent(snap, 'this')}: they read as not known; "
                 f"--demo shows them on made-up data", style=MUTED)
        lines.append(t)
    if snap.note:
        t = Text(" · ", style=MUTED)
        t.append(snap.note, style=MUTED)
        lines.append(t)
    for t in lines:
        t.truncate(width, overflow="ellipsis")
    return Text("\n").join(lines)


def unreachable(snap: Snapshot, width: int) -> Text:
    """The diagnosis while the grange's API is gone. The port is all the viewer reads, so that it
    is silent is all the viewer knows: whether the containers are stopped, were never started,
    or Docker itself is down is for `docker compose ps` to say. A grange on another computer
    may also be up and not open to this one, and nothing here tells the two apart."""
    gone = age(snap.unreachable_for) if snap.unreachable_for is not None else "a while"
    here = is_here(snap.host)
    there = "" if here else ", on its computer"
    rows = [("✗", CRIT, snap.where, (f"connection refused for {gone}" if here else f"no answer for {gone}")
             if snap.ever_reached else "nothing has answered yet", INK2),
            ("", MUTED, "why", "not known from here: the viewer reads this port and nothing else · " +
             ("the sidecar publishes it, so a sidecar that is down takes the grange's port with it" if here else
              "a grange opens it to its own computer only, unless it is set up to open it further"), INK2),
            ("", MUTED, "look", f"cd docker && docker compose ps, in agent-grange{there}: which of the two "
                                "containers is up", INK2)]
    rows.append(("", MUTED, "so", "lead agents and frolic can't reach it either, and your teammates' granges drop "
                                  "yours within 60 s (R6.4)" if here else
                                  "nothing is known of it from here: whether it runs, and what its teammates' "
                                  "granges hold of it", INK2))
    rows.append(("▲", WAITING, "fix", "nothing restarts by itself (R8.9): cd docker && make up" + there +
                 ("" if here else " · another address: s"), WAITING))
    return _facts("the grange can't be reached", rows, width)


def refusal_words(snap: Snapshot) -> tuple:
    """(why, so, fix) for a grange that turns the viewer's calls away, each a few words: why
    it does, what that comes to, and what puts it right. By the code the grange gives
    (agent-grange R5.42), with the numbers it gives beside it; a code that is not known here
    is said in the grange's own words, as that rule asks."""
    no, key = snap.refusal, snap.signing
    who = key.agent or "the viewer"
    group = f"the group {key.group}" if key.group else "its group"
    mine = f"serial {key.key_serial}" if key.key_serial else "its serial"
    theirs = no.key_serial_remembered
    new_key = f"the group's super user makes one: make new-key ID={key.agent or '<id>'} READ_ONLY=1"
    if no.reason == "call_not_signed":
        if key.state == "none":
            return ("it answers signed calls only, and the viewer has no key",
                    "a grange answers nothing that is not signed (R5.44)",
                    "name a read-only agent's key file in the settings: s · " + new_key)
        if key.state in ("unopened", "locked"):
            return ("it answers signed calls only, and the viewer's key is not open",
                    key.words or "the key file needs its passphrase", "its passphrase, in the settings: s")
        if key.state == "problem":
            return ("it answers signed calls only, and the viewer's key file cannot be used",
                    key.words or "the settings say why", "another key file, in the settings: s")
        return "it says the call is not signed", no.words, "the settings: s"
    if no.reason == "group_not_carried":
        return (f"it does not carry {group}, which this key is for",
                "a key is signed into one group, and reads a grange of that group and no other (R5.47)",
                "the address of a grange of that group, or a key for a group this one carries: s")
    if no.reason == "group_without_superuser_key":
        return (f"it carries {group} with no super user key, so it can check no call for it",
                "nothing can be read of that group from this grange", "GRANGE_GROUPS in its .env names the key")
    if no.reason == "no_key_entry":
        return (f"it remembers no key for the read-only agent {who} in {group}",
                "the key's entry has not reached this grange, or it has only just started: it comes by gossip "
                "within seconds, and the viewer asks again each second",
                "if it lasts, the entry was never put: " + new_key)
    if no.reason == "key_removed":
        return (f"{who}'s key was removed" + (f" (serial {theirs})" if theirs is not None else ""),
                "every grange of the group turns this key away from now on (R4.23)",
                "a new key for it: " + new_key)
    if no.reason == "key_serial_mismatch":
        newer = theirs is not None and key.key_serial and theirs > key.key_serial
        return (f"it remembers serial {theirs if theirs is not None else '?'} for {who}, and this key is {mine}",
                "a newer key was made for it, and this one is its key no longer" if newer else
                "the entry of this key has not reached this grange yet: it comes by gossip within seconds",
                "the newer key's file, in the settings: s" if newer else "nothing, unless it lasts: then " + new_key)
    if no.reason == "signature_invalid":
        return (f"the signature does not check against the key it remembers for {who}",
                f"the key file is not the key that was signed for {who} with {mine}",
                "the key file that came with that entry, in the settings: s")
    if no.reason in ("signed_too_long_ago", "signed_too_far_ahead"):
        behind = no.reason == "signed_too_long_ago"
        apart = (f"{age(abs(no.grange_clock - no.signed_at) / 1000)} " if no.signed_at is not None
                 and no.grange_clock is not None else "more than 60 s ")
        return (f"this computer's clock is {apart}{'behind' if behind else 'ahead of'} the grange's",
                "a grange takes a call signed within 60 s of its own clock, and no other (R5.46)",
                "set this computer's clock, or the grange's")
    if no.reason == "not_the_signers_group":
        return (f"the viewer asked about another group than {group}, which its key is for",
                "a call is answered for the group it is signed for (R5.47)", "g shows the key's own group")
    return (no.words or f"it answers {no.status}, and says {no.reason or 'no more'}",
            f"the grange's own words, for a reason this viewer does not know ({no.reason or no.status})",
            "the settings: s")


def turned_away(snap: Snapshot, width: int, shows: bool = True) -> Text:
    """The diagnosis while the grange answers and turns the viewer's calls away: why, who the
    viewer signs as, what follows, what is not shown, and the fix. Five rows, so the fix is in
    view in the smallest window. `shows` is whether the window still draws what the grange
    said before: it does not when the last it said was that its image was out of date."""
    no, key = snap.refusal, snap.signing
    why, so, fix = refusal_words(snap)
    since = f" for {age(snap.unreachable_for)}" if snap.unreachable_for else ""
    signs = (f"{key.agent}, a read-only agent of the group {key.group} · key serial {key.key_serial}"
             if key.state == "ready" else "nobody: no key file is named" if key.state == "none"
             else "nobody yet: the key file is not open")
    held = ("anything it holds: nothing was read of it" if not snap.ever_reached else
            f"what it holds now · the window shows what it said {age(snap.unreachable_for or 0.0)} ago" if shows
            else "anything it holds: nothing was read of it since its image was out of date")
    rows = [("✗", CRIT, snap.where, f"answers {no.status} to every call{since} · {why}", INK2),
            ("", MUTED, "signing as", signs, INK2),
            ("", MUTED, "so", so, INK2),
            ("", MUTED, "not shown", held, INK2),
            ("▲", WAITING, "fix", fix, WAITING)]
    return _facts("the grange turns the viewer's calls away", rows, width)


def compare_with(snap: Snapshot) -> str:
    """What a person compares the fingerprint a grange shows with: the one its own start
    printed, where the grange is on this computer, and else the one its user sent."""
    sent = "the one its user sent you, by a way nobody on the network can change"
    return (f"the TLS key that make up prints in agent-grange on this computer (make info prints it again) · "
            f"for a grange a tunnel brings here, {sent}" if is_here(snap.host) else sent)


PRINT_LONG = len("sha256:") + 64         # characters of a fingerprint


def looked_at_again(snap: Snapshot) -> bool:
    """Whether what was seen of a grange's fingerprint is from before a person confirmed one, or
    forgot it: the grange is held to another by now than it was then, and is being asked again."""
    no = snap.unsent
    return no is not None and no.kind in ("unconfirmed", "changed") and snap.held != no.held


def unsent_words(snap: Snapshot) -> tuple:
    """(what, so, fix) for a grange the viewer sends nothing to, each a few words: what was
    seen of it, what that comes to, and what puts it right (agent-grange R5.50 to R5.52)."""
    no, key = snap.unsent, snap.signing
    there = "" if is_here(snap.host) else ", on its computer"
    if looked_at_again(snap):
        return ("its fingerprint was confirmed just now" if snap.held else
                "the fingerprint confirmed for it was forgotten just now",
                "it is being looked at again, and what it shows is held to that", "nothing: it goes on by itself")
    if no.kind == "unconfirmed":
        return ("it shows a fingerprint that nobody has confirmed here",
                "a grange is held to the key a person confirmed for its address, and is sent nothing until one "
                "is (R5.52)",
                "compare it, and confirm it if they are the same, in the settings: s")
    if no.kind == "changed":
        return ("it shows another fingerprint than the one confirmed here",
                "either the grange has a new key or something else answers there, and the viewer cannot tell "
                "which (R5.52) · it looks again by itself, and goes on once the confirmed one is back",
                "forget the old one in the settings, s, only if the grange's user says its key is new")
    if no.kind == "plain":
        return ("what answers there does not speak TLS",
                f"a grange of agent-grange {RELEASE} answers over an encrypted connection alone, and the viewer "
                "asks in no other way (R5.50): this is an older grange, or no grange",
                f"cd docker && make update, in agent-grange{there} · another address: s")
    if no.kind == "unfit":
        return ("what answers there makes no encrypted connection as a grange does" +
                (f" ({no.words})" if no.words else ""),
                "a grange takes TLS 1.3 with one key exchange, X25519MLKEM768, and shows an ML-DSA-44 key of "
                "its own (R5.50): this is not a grange's port",
                "the address and the port of a grange, in the settings: s")
    new_key = f"the group's super user makes one: make new-key ID={key.agent or '<id>'} READ_ONLY=1"
    so = "a grange answers signed calls only, and the viewer makes no other (R5.44)"
    if key.state == "none":
        return "the viewer has no key to sign its calls with", so, \
            "name a read-only agent's key file in the settings: s · " + new_key
    if key.state == "problem":
        return ("the viewer's key file cannot be used", key.words or "the settings say why",
                "another key file, in the settings: s")
    return ("the viewer's key is not open", key.words or "the key file needs its passphrase",
            "its passphrase, in the settings: s")


def sent_nothing(snap: Snapshot, width: int, shows: bool = True) -> Text:
    """The diagnosis while something answers where the grange is and the viewer sends it
    nothing: what was seen of it, the fingerprints there are to compare, what follows, and the
    fix. Five rows, so the fix is in view in the smallest window. `shows` is whether the window
    still draws what the grange said before."""
    no, key = snap.unsent, snap.signing
    what, so, fix = unsent_words(snap)
    since = f" for {age(snap.unreachable_for)}" if snap.unreachable_for else ""
    stays = snap.ever_reached and shows               # the last picture is still drawn, dimmed
    held = (f"what it holds now · the window shows what it said {age(snap.unreachable_for or 0.0)} ago" if stays
            else "anything it holds: nothing was read of it")
    # Where the rows below are for the fingerprints, the first says that the picture is an old one
    before = " · the window shows what it said before" if stays and no.kind in ("unconfirmed", "changed", "unsigned") \
        else ""
    rows = [("✗", CRIT, snap.where, f"{what} · nothing is sent to it{since}{before}", INK2)]
    # A fingerprint is there to be compared, to its last digit: where it does not fit beside the keys'
    # column its own key is a short one, right before it, and it fits in a window of 80 columns, which
    # leaves 78 here
    narrow = width < 19 + PRINT_LONG
    shows_, was, now = ("now", "was", "now") if narrow else ("it shows", "confirmed", "it shows now")
    if no.kind == "unconfirmed":
        rows += [("", MUTED, shows_, no.shown, INK),
                 ("", MUTED, "compare with", compare_with(snap), INK2)]
    elif no.kind == "changed":
        rows += [("", MUTED, was, no.held, INK),
                 ("", MUTED, now, no.shown, INK)]
    elif no.kind == "unsigned":
        rows += [("", MUTED, "signing as", "nobody: no key file is named" if key.state == "none" else
                  "nobody yet: the key file is not open", INK2),
                 ("", MUTED, "its fingerprint", "the one that was confirmed here", INK2)]
    else:
        rows += [("", MUTED, "not shown", held, INK2)]
    rows += [("", MUTED, "so", so, INK2),
             ("▲", WAITING, "fix", fix, WAITING)]
    return _facts("nothing is sent to the grange", rows, width, close=(shows_, was, now) if narrow else ())


def not_running(snap: Snapshot, width: int) -> Text:
    """The diagnosis while the grange refuses every request because its image is out of date:
    what it answers, what follows, what is not shown and why, and the fix. Five rows at most,
    so the fix is in view in the smallest window."""
    me = snap.me
    since = f" for {age(me.stale_for)}" if me.stale_for is not None else ""
    rows = [("✗", CRIT, snap.where,
             f"answers 503 to every request{since} · built {me.built or '?'}, tag at {me.tag_commit or '?'} · "
             f"{me.fresh_summary or 'image out of date'}", INK2)]
    rows.append(("", MUTED, "so", "it gossips with nobody (R5.16): lead agents and frolic get 503 too, and your "
                                  "teammates' granges drop yours within 60 s (R6.4)", INK2))
    rows.append(("", MUTED, "not shown", "what it held before (gossip, reports, lead agents): nothing keeps it up · "
                                         "nor what its sidecar says: that comes through the grange, and is 503 too",
                 INK2))
    rows.append(("▲", WAITING, "fix", "cd docker && make update, in agent-grange" +
                 ("" if is_here(snap.host) else ", on its computer"), WAITING))
    return _facts("your grange is not running: its image is out of date", rows, width)


def _facts(subtitle: str, rows: list, width: int, close: tuple = ()) -> Text:
    """A diagnosis that is about the grange itself: (mark, its style, key, text, its style) rows.
    A key in `close` stands right before its text and not in the keys' column."""
    head = Text()
    head.append("diagnosis", style=f"bold {INK2}")
    head.append("  " + subtitle, style=MUTED)
    lines = [head]
    for mark, mstyle, key, text, tstyle in rows:
        line = Text(f" {mark or ' '} ", style=mstyle)
        # the keys stand in a column of their own, 16 wide; an address that would fill it, or is too long
        # for it, pushes its own row along. One of 15 fits, with a space after it: 127.0.0.1:17788
        line.append(f"{key} " if key in close else f"{key:<16}" if len(key) < 16 else f"{key}  ", style=f"bold {INK}" if mark else MUTED)
        line.append(text, style=tstyle)
        lines.append(line)
    for line in lines:                                # a row is cut, never wrapped: the fix stays in view
        line.truncate(width, overflow="ellipsis")
    return Text("\n").join(lines)


# ---- what a hover explains ---------------------------------------------------------------------------
LEGEND = {   # what the marks in each row mean, for the end of every tip in that row
    "head": (("★ ", GOOD), ("you  ", INK2), ("● ", GOOD), ("online  ", INK2), ("○ ", CRIT), ("offline  ", INK2),
             ("● ", MUTED), ("last known  ", INK2), ("· ", MUTED), ("not known", INK2)),
    "tailnet": (("● ", GOOD), ("direct  ", INK2), ("○ ", GOOD), ("relayed  ", INK2), ("✗ ", CRIT), ("no path  ", INK2),
                ("· ", MUTED), ("not known", INK2)),
    "sidecar": (("★ ", GOOD), ("ok  ", INK2), ("◐ ", WARN), ("no control  ", INK2), ("✗ ", CRIT),
                ("no socket or logged out", INK2)),
    "gossip": (("● ", GOOD), ("last exchange good  ", INK2), ("✗ ", CRIT), ("failing  ", INK2), ("○ ", MUTED),
               ("never tried  ", INK2), ("· ", MUTED), ("not known, or of another group", INK2)),
    "report": (("● ", GOOD), ("heard from < 20 s ago  ", INK2), ("◐ ", WARN), ("20–45 s  ", INK2), ("✗ ", CRIT),
               ("> 45 s, gone, or none  ", INK2), ("○ ", MUTED), ("not tied to an id yet  ", INK2), ("· ", MUTED),
               ("not known, or of another group", INK2)),
    "verdict": (("● ", GOOD), ("ok  ", INK2), ("◐ ", WARN), ("degraded  ", INK2), ("✗ ", CRIT), ("breaks  ", INK2),
                ("· ", MUTED), ("not known  ", INK2), ("yellow: ", MUTED), ("yours to fix", WAITING)),
}


def mesh_silent(snap: Snapshot, whose: str = "your") -> str:
    """GET /v1/mesh and why nothing of it is in hand, to end a sentence with: the grange has not
    answered it, or it has, in a shape this viewer does not read, as an older grange does.
    `whose` is "your" or "this"."""
    if snap.mesh_unread:
        return f"{MESH}, which {whose} grange answered in a shape this viewer does not read"
    return f"{MESH}, which {whose} grange has not answered"


def _asks_again(snap: Snapshot) -> str:
    """What follows it where asking again may bring an answer. Another shape is not that."""
    return "" if snap.mesh_unread else " The viewer asks again every minute."


def no_mesh_tip(snap: Snapshot) -> str:
    return (f"Not known: this comes from {mesh_silent(snap, 'this')}." +
            ("" if snap.mesh_unread else " The viewer asks again every minute and fills it in when it does.") +
            " Run with --demo to see this row on made-up data.")


NO_TAILNET_TIP = (f"Not known: this comes from {TAILNET}, through which a grange relays what its sidecar says. This "
                  f"grange has not answered it. The viewer asks again every minute and fills it in when it does. "
                  f"Run with --demo to see this row on made-up data.")
STOPPED_TIP = ("Not known: your grange is not running. Its image is out of date, so it answers 503 to every "
               "request and gossips with nobody (R5.16). What it held before is not shown, because nothing keeps "
               "it up. cd docker && make update, in agent-grange, starts it again.")


REFUSED = {"proto": "of another protocol version", "group": "about a group yours does not carry",
           "superuser": "under another super user key", "identity": "failed the identity check",
           "key": "with a key entry that does not verify", "statement": "with a statement whose signature does not check",
           "overflow": "over the size limits"}


def _versions(counter, incarnation, whose: str, silent: str) -> list:
    """A report's two numbers, each with what moves it: rows of (text, style) parts. `whose` is
    "your" or "its"; `silent` is mesh_silent()'s words, for a counter that is not known."""
    rows = []
    if counter is not None:
        rows.append((("counter ", MUTED), (str(counter), INK), (" · moves with every heartbeat", INK2)))
    else:
        rows.append(((f"Its counter comes from {silent}.", MUTED),))
    if incarnation:
        rows.append((("incarnation ", MUTED), (str(incarnation), INK),
                     (f" · set when {whose} grange started; a restart makes a new one", INK2)))
    return rows


RULES = re.compile(r"\s*\(R\d+\.\d+(?:, R\d+\.\d+)*\)|, R\d+\.\d+(?=\))")


def _no_rules(text: str) -> str:
    """A sentence of the diagnosis without the numbers of the rules it cites: "(R6.3)", and the
    one at the end of "(1 refused, R5.13)"."""
    return RULES.sub("", text)


def _ago(seconds: float) -> str:
    """How long ago, as a tip's first row says it."""
    return "just now" if seconds < 1 else f"{age(seconds)} ago"


def _granges(n: int) -> str:
    return "1 teammate's grange" if n == 1 else f"{n} teammates' granges"


def _nobody(counts: tuple) -> str:
    """Why nobody can be gossiped with, from nobody_to_gossip_with's counts of those that are
    offline, those on an older version, and those that carry another group."""
    offline, older, _newer, elsewhere = counts
    total = offline + older + elsewhere
    if total == 1:
        return "The one teammate's grange " + ("is offline." if offline else
                                              "speaks an older protocol than yours." if older else
                                              "does not carry this group.")
    parts = ([f"{offline} {'is' if offline == 1 else 'are'} offline"] if offline else []) + \
            ([f"{older} speak{'s' if older == 1 else ''} an older protocol than yours"] if older else []) + \
            ([f"{elsewhere} do{'es' if elsewhere == 1 else ''} not carry this group"] if elsewhere else [])
    return f"Of {total} teammates' granges, " + ", ".join(parts[:-1]) + (" and " if len(parts) > 1 else "") + parts[-1] + "."


def _why(g) -> str:
    """Why the last failed request to an address failed. With a status the other grange refused
    it. Without one it got no answer, and the grange's own word or two say how (R5.22): mostly
    that it timed out, but a refused or reset connection is not a timeout."""
    if g.last_status is not None:
        return f"refused ({g.last_status})"
    if g.last_note == "timeout":
        return "timed out"
    return f"no answer ({g.last_note})" if g.last_note else "no answer"


def _refused(rejected: dict) -> str:
    """The requests this grange refused, by reason, the reasons with none left out. A reason
    this viewer has no words for is given by the grange's own name for it."""
    said = [f"{n} {REFUSED.get(why, why)}" for why, n in sorted(rejected.items()) if n]
    return " · ".join(said) or "none"


def _listed(snap: Snapshot) -> str:
    """The other devices headscale lists to your sidecar, and how it marks them."""
    known = [p.tailnet for p in snap.peers if p.tailnet is not None and not p.tailnet.hint_only]
    if not known:
        return "no other device"
    marks = [f"{sum(t.online is True for t in known)} online", f"{sum(t.online is False for t in known)} offline"]
    unsaid = sum(t.online is None for t in known)
    return (f"{len(known)} other device{'' if len(known) == 1 else 's'}: "
            + ", ".join(marks + ([f"{unsaid} not known"] if unsaid else [])))


def _headscale_you(snap: Snapshot) -> list:
    """How your sidecar stands with headscale, for the tip on your own column's head: rows of
    (text, style) parts. It is all the tip says after its first row."""
    sc = snap.sidecar
    since = age(sc.since) if sc.since is not None else "a while"
    word = {"ok": "connected", "no-control": "not reachable", "logged-out": "logged out"}
    lead = ("headscale: ", INK2)

    def unknown(why: str) -> list:
        return [(lead, ("not known", INK), (f". {why}", INK2))]

    if snap.refusing:
        return unknown("Your grange is not running.")
    if not snap.has_tailnet:
        return unknown(f"Your grange relays its sidecar through {TAILNET}, which it has not answered.")
    if sc.stale:                                       # no word of it for some rounds: nothing here is "now"
        was = f"last known {word[sc.state]}" if sc.state in word else "not known"
        return [(lead, (was, INK), (". Nothing new of your sidecar has reached the viewer lately.", INK2))]
    if sc.state == "ok":
        return [(lead, ("connected", INK), (". Your sidecar is logged in and reaches it.", INK2)),
                ((f"It lists {_listed(snap)}.", INK2),)]
    if sc.state == "no-control":
        return [(lead, ("not reachable", WARN), (f" for {since}.", INK2)),
                (("The online marks in this row are from before that and no longer update. Tunnels already up "
                  "keep working; nobody new can join.", INK2),),
                ((f"It last listed {_listed(snap)}.", MUTED),)]
    if sc.state == "logged-out":
        return [(lead, ("logged out", CRIT), (f" for {since}. Your sidecar has no place on the tailnet.", INK2)),
                (("Was the node removed on headscale? Ask the admin, then make up.", MUTED),)]
    if sc.state == "no-socket":
        return unknown(f"Your grange can't reach its sidecar for {since}, so nothing says how it stands with "
                       f"headscale.")
    return unknown("Your grange has not asked its sidecar yet, or runs with none.")


def tip_for(snap: Snapshot, cols: list, key: str) -> Optional[Text]:
    """The tooltip for a hover target: layer:<name>, head|tailnet|gossip|report|verdict:<column>,
    more:<n>,<bad>."""
    kind, _, which = key.partition(":")
    col = next((c for c in cols if c.key == which), None)
    p = col.peer if col is not None else None
    me, sc = snap.me, snap.sidecar
    stopped = snap.refusing
    # The tip of a cell in the rows opens with the mark the grid draws there, greyed when the cell is.
    drawn = _drawn(col, kind) if col is not None and kind in LAYERS else None
    t = Text()

    def line(*parts) -> None:
        if t.cell_len:
            t.append("\n")
        for text, style in parts:
            t.append(text, style=style)

    if key == "layer:headscale":
        line(("headscale", f"bold {INK}"), (" · who headscale says is on the tailnet", INK2))
        line(*LEGEND["head"])
        if not snap.has_tailnet and not stopped:
            line((NO_TAILNET_TIP, MUTED))
        line(("The name is the grange id from the last good exchange with that address (R6.19); until there is "
              "one, the sidecar's hostname grange-<id>.", MUTED))
    elif key == "layer:tailnet":
        line(("tailnet", f"bold {INK}"), (" · the path from your sidecar to each teammate's", INK2))
        line(*LEGEND["tailnet"])
        line(("first line   round trip of the last ping that came back", INK2))
        line(("second line  seconds since the last WireGuard handshake", INK2))
        line(("Your own column shows your sidecar: ", MUTED), *LEGEND["sidecar"])
        if not snap.has_tailnet and not stopped:
            line((NO_TAILNET_TIP, MUTED))
    elif key == "layer:gossip":
        line(("gossip", f"bold {INK}"), (" · your grange's exchanges with each teammate's", INK2))
        line(*LEGEND["gossip"])
        line(("first line   ● time since the last good exchange · ✗ why the last one failed, and how long ago", INK2))
        line(("second line  exchanges sent ↑ and received ↓", INK2))
        line(("Your own column: time since your last good exchange with anyone, and how many requests your grange "
              "refused", MUTED))
        if stopped:
            line((STOPPED_TIP, MUTED))
        elif not snap.has_mesh:
            line((no_mesh_tip(snap), MUTED))
    elif key == "layer:report":
        line(("report", f"bold {INK}"), (" · what each teammate's grange says of itself, as your grange holds it", INK2))
        line(*LEGEND["report"])
        line(("first line   the bar: time since it was last heard from, filling toward the 60 s expiry", INK2))
        line(("second line  its counter · ↻ it came back in the last minute", INK2))
        line(("Your own column: the counter your grange reports of itself", MUTED))
        if stopped:
            line((STOPPED_TIP, MUTED))
    elif key == "layer:verdict":
        line(("verdict", f"bold {INK}"), (" · one word per column: where it breaks, or that it holds", INK2))
        line(*LEGEND["verdict"])
        line(("Read a column from the top: the first row that fails names the verdict, and the cells under it are "
              "greyed.", INK2))
    elif kind == "more":
        n, bad = (int(x) for x in which.split(","))
        line((f"{abs(n)} more column(s) off to the {'left' if n < 0 else 'right'}", INK2),
             (f" · {bad} of them break" if bad else "", INK2))
        line(("The wheel, the trackpad and shift+← → scroll; ← → moves the selection.", MUTED))
    elif kind == "verdict" and col is not None:        # the cell's mark; when the column does not hold, where and why
        mark = ("● " if col.vtone == "ok" else "· " if col.vtone == "none" else MARK[col.vtone] + " ", TONE[col.vtone])
        if col.diag is not None:                       # the diagnosis's own words, without its rule numbers
            tone, layer, evidence, advice = col.diag
            how = "breaks at" if tone in ("bad", "you") else "degraded at"
            line(mark, (col.name, f"bold {INK}"), (f" = {col.verdict}: {how} {layer}", INK2))
            line((_no_rules(evidence), INK2))
            if advice:
                line((_no_rules(advice), MUTED))
        elif col.vtone == "none" and stopped:
            line(mark, (col.name, f"bold {INK}"), (" = not known", INK2))
            line(("Only the tailnet row is there to judge by: your grange is not running, so nothing else about this "
                  "column is known.", INK2))
        elif col.vtone == "none" and not snap.has_mesh:
            line(mark, (col.name, f"bold {INK}"), (" = not known", INK2))
            line((f"Only the tailnet row is there to judge by: the rest comes from {mesh_silent(snap)}.", INK2))
        elif col.vtone == "none":                      # its grange is of another group: the gossip cell's own words
            line(mark, (col.name, f"bold {INK}"), (f" = {col.verdict}", INK2))
            line((f"Its grange does not carry {me.group or 'this group'}, so the two exchange nothing about it.", INK2))
        else:
            line(mark, (col.name, f"bold {INK}"))
        return t
    elif kind == "head" and which == "me":             # this row is headscale's: nothing else is said here
        line(("★ ", GOOD), ("you", f"bold {INK}"), (" = your grange", INK2))
        for parts in _headscale_you(snap):
            line(*parts)
        return t
    elif kind == "head" and p is not None:             # headscale's row too: its word on this device, no more
        tn = p.tailnet
        device = f", {p.address.rsplit(':', 1)[0]}," if p.address else ""
        mark = (("· ", MUTED) if col.online is None else
                ("● " if col.online else "○ ", MUTED if col.stale else GOOD if col.online else CRIT))
        word = "online" if col.online else "offline"

        def means(what: str) -> None:                  # the head's own mark, in its colour, and what it says
            line(mark, (col.name, f"bold {INK}"), (f" = {what}", INK2))

        if tn is None:
            means("not known")
            line(("Your grange is not running, so nobody says whether its device is online." if stopped else
                  "Your sidecar lists no device for it, so headscale says nothing of it here." if snap.has_tailnet
                  else f"Your grange relays its sidecar through {TAILNET}, which it has not answered.", INK2))
        elif tn.online is None:
            means("not known")
            line((f"Your sidecar lists its device{device} and does not say whether it is online.", INK2))
        elif tn.hint_only:
            means(f"last known {word}")
            line(("That is the hint of your grange's last discovery (it looks every 30 s). No device is known at "
                  "this address now, so nothing fresher says.", INK2))
        elif tn.stale:
            means(f"last known {word}")
            line((f"Your grange can't ask its sidecar right now, so this is what headscale last said of its "
                  f"device{device.rstrip(',')}.", INK2))
        elif tn.online:
            means("online")
            line((f"Headscale says its device{device} is up.", INK2))
            line(("A closed lid can still read as online for a long while: headscale is slow to notice one.", MUTED))
        else:
            means("offline")
            line((f"Headscale says its device{device} is gone: laptop off, sidecar stopped, or removed.", INK2))
        if p.bound is False:                           # a name no exchange gave is headscale's, or a report's
            line(("The name is its device's hostname on headscale: no exchange has yet said who answers there.", MUTED))
        elif p.bound is None and stopped:
            line(("The name is its device's hostname on headscale; your grange is not running, so it cannot say "
                  "who answers there.", MUTED))
        elif p.bound is None and snap.has_mesh:        # in the forget map, and bound to no address
            line(("The name is the id of a grange your grange held a report of; no address is bound to that id now.",
                  MUTED))
        elif p.bound is None:
            line((f"The name is its device's hostname. Whether an exchange has named who answers there is in "
                  f"{mesh_silent(snap, 'this')}.", MUTED))
        return t
    elif kind == "tailnet" and which == "me":          # your own sidecar: the cell's mark, and what it means here
        since = age(sc.since) if sc.since is not None else "a while"

        def you(what: str, more: str) -> None:
            line(drawn, ("you", f"bold {INK}"), (f" = {what}", INK2))
            line((more, INK2))

        if sc.stale:                                   # no word of it for some rounds: nothing below is "now"
            you("stale",
                f"Nothing new of your sidecar has reached the viewer lately: your grange has not answered {TAILNET}, "
                f"or answers it with a status it read a while ago. It last reported your sidecar as "
                f"{SIDECAR_WORD.get(sc.state, (sc.state,))[0]}.")
        elif sc.state == "ok":
            you("your sidecar is up",
                "It answers your grange and reports no warnings." if not sc.health else "It answers your grange.")
        elif sc.state == "no-control":
            you(f"no control for {since}",
                "Your sidecar can't reach headscale. Tunnels already up keep working.")
        elif sc.state == "logged-out":
            you(f"logged out for {since}",
                "Your sidecar has no place on the tailnet, so there is no path to anyone.")
        elif sc.state == "no-socket":
            you(f"no socket for {since}",
                "Your grange can't reach its sidecar, so nothing in this row is fresh.")
        else:
            you("not known",
                "Your grange has not asked its sidecar yet, or runs with none." if snap.has_tailnet else
                "Your grange is not running." if stopped else
                f"Your grange relays its sidecar through {TAILNET}, which it has not answered.")
        if not sc.stale:
            if sc.health:                              # tailscaled's own words
                line(("It warns: ", MUTED), (" · ".join(sc.health), INK2))
            said = ([f"Home relay: '{sc.home_derp}'."] if sc.home_derp else []) + \
                   ([f"Traffic so far: {size(sc.path_bytes.get('direct', 0))} direct, "
                     f"{size(sc.path_bytes.get('derp', 0))} relayed."] if sc.path_bytes else [])
            if said and sc.state in ("ok", "no-control"):
                line((" ".join(said), MUTED))
        return t
    elif kind == "tailnet" and p is not None:          # the path to its sidecar: the cell's mark, then its numbers
        tn = p.tailnet

        def means(what: str, more: str) -> None:
            line(drawn, (col.name, f"bold {INK}"), (f" = {what}", INK2))
            line((more, INK2))

        if tn is None:
            means("not known" if stopped or not snap.has_tailnet else "no device",
                  "Your grange is not running." if stopped else
                  "Your sidecar lists no device for it, so there is no path to show." if snap.has_tailnet else
                  f"Your grange relays its sidecar through {TAILNET}, which it has not answered.")
        elif tn.hint_only:
            means("not known",
                  f"No device is known at this address: your sidecar lists none there now, or your grange has not "
                  f"answered {TAILNET}. So there is no path, round trip or handshake to show. Your grange found the "
                  f"address at its last discovery; nothing here says it has lost its sidecar.")
        else:
            if tn.stale:
                means("stale", "Your grange can't ask its sidecar right now; these are the last values it gave.")
            elif tn.online is False:
                means("no path", "Headscale says its device is offline, so there is no tunnel to it.")
            elif tn.path == "derp":
                means("relayed",
                      f"No direct path: everything goes through the relay '{tn.relay or sc.home_derp}'.")
            elif tn.path == "peer":
                means("relayed", f"No direct path: everything goes through another device ({tn.relay}).")
            elif tn.path == "direct":
                means("direct",
                      "Straight to its sidecar over UDP" + (f", at {tn.endpoint}." if tn.endpoint else "."))
            else:
                means("idle", "Online, and no tunnel to it has been opened yet.")
            if tn.rtt_ms is not None:
                when = "" if tn.rtt_age is None else ", just now" if tn.rtt_age < 1 else f", {age(tn.rtt_age)} ago"
                line((ms_int(tn.rtt_ms), f"bold {INK}"), ("  round trip of the last ping that came back", INK2),
                     (when, MUTED))
            if tn.handshake_age is not None:
                hs = tn.handshake_age
                line((f"{int(hs)} s", f"bold {INK}"), (f" ({age(hs)})" if hs >= 60 else "", MUTED),
                     ("  since the last WireGuard handshake", INK2))
            else:
                line(("No WireGuard handshake yet.", INK2))
            line((f"{size(tn.tx)} sent · {size(tn.rx)} received so far", MUTED))
        return t
    elif stopped and kind in ("gossip", "report") and col is not None:   # nothing it said before is drawn
        if which == "me" and kind == "gossip":
            since = f" for {age(me.stale_for)}" if me.stale_for is not None else ""
            line(drawn, ("you", f"bold {INK}"), (f" = stopped{since}", INK2))
            line((f"Your grange is not running: its image is out of date (built from {me.built or '?'}, the tag is at "
                  f"{me.tag_commit or '?'}), so it answers 503 to every request and gossips with nobody.", INK2))
        else:
            line(drawn, (col.name, f"bold {INK}"), (" = not known", INK2))
            line(("Your grange is not running: its image is out of date, so it answers 503 to every request and "
                  "gossips with nobody. What it held before is not shown, because nothing keeps it up.", INK2))
        line(("cd docker && make update, in agent-grange, starts it again.", MUTED))
        return t
    elif kind == "gossip" and which == "me":           # your grange's exchanges with everyone, and what it refused
        last, alone = me.last_gossip_age, me.peers_discovered == 0 and not snap.peers

        def you(what: str) -> None:
            line(drawn, ("you", f"bold {INK}"), (f" = {what}", INK2))

        nobody = nobody_to_gossip_with(snap) if not alone and (last is None or last > 30) else None
        if nobody is not None and nobody[2]:           # the same reading as the cell's: _me
            you(f"older protocol than {_granges(nobody[2])}")
            line((f"Yours speaks protocol {me.proto} and theirs a newer one, so they refuse each other. "
                  f"make update, in agent-grange.", INK2))
        elif nobody is not None:
            you("nobody to gossip with")
            line((_nobody(nobody), INK2))
        elif not alone and last is None:
            you("no good exchange yet")
        elif not alone and last > 30:
            you(f"no good exchange for {age(last)}")
        elif last is None:
            you("alone")
        else:
            you("last good exchange " + _ago(last))
        if alone:
            line(("No other grange has been found, so there is nobody to exchange with.", INK2))
        elif me.peers_live is not None:
            found = me.peers_discovered if me.peers_discovered is not None else len(snap.peers)
            line((f"{me.peers_live} of {found} teammates' granges {'is' if me.peers_live == 1 else 'are'} live"
                  + ("" if me.neighbours is None else
                     f" · {me.neighbours} neighbor{'' if me.neighbours == 1 else 's'}"), INK2))
        if me.sent is not None:
            line(("Sent: ", MUTED), (counts(me.sent), INK2))
        line(("Refused here: ", MUTED), (_refused(me.rejected), INK2))
        return t
    elif kind == "gossip" and p is not None:           # the cell's mark and what it says, then the ledger
        g = p.gossip

        def means(what: str, more: str = "") -> None:
            line(drawn, (col.name, f"bold {INK}"), (f" = {what}", INK2))
            if more:
                line((more, INK2))

        if g is None and not snap.has_mesh:
            means("not known", f"This comes from {mesh_silent(snap)}.{_asks_again(snap)}")
        elif g is None and not p.address:              # the grange answered: it is in the forget map only
            means("none", "No address is known for this grange now, so yours has nobody to exchange with under "
                               "this name.")
        elif g is None:                                # the sidecar lists the device; discovery has yet to
            means("none yet", "Your grange has not discovered this address. It looks at its sidecar's list "
                                   "every 30 s, and exchanges begin after that.")
        else:
            why = _why(g)
            fails = f"{g.fails} failure{'' if g.fails == 1 else 's'} in all"
            other = other_proto(snap, g)
            if p.carries is False:
                means("other group", f"Its grange does not carry {me.group or 'this group'}, so the two exchange "
                                       f"nothing about it.")
            elif other is not None:
                theirs, ours = other
                when = f", {_ago(g.last_fail_age)}" if g.last_fail_age is not None else ""
                if theirs < ours:
                    means(f"failing: older protocol ({theirs}; yours is {ours}){when}",
                          "Its grange and yours refuse each other until it is updated.")
                else:
                    means(f"failing: newer protocol ({theirs}; yours is {ours}){when}",
                          "Its grange and yours refuse each other until yours is updated: make update, in agent-grange.")
                line(((f"Last good exchange {age(g.last_ok_age)} ago" if g.last_ok_age is not None else
                       "No good exchange yet") + f" · {fails}", INK2))
            elif g.failing:
                when = f", {_ago(g.last_fail_age)}" if g.last_fail_age is not None else ""
                means(f"failing: {why}{when}",
                      f"It said: {g.last_note}" if g.last_status is not None and g.last_note else "")
                line(((f"Last good exchange {age(g.last_ok_age)} ago" if g.last_ok_age is not None else
                       "No good exchange yet") + f" · {fails}", INK2))
            elif g.last_ok_age is not None:
                means(f"last exchange good, {_ago(g.last_ok_age)}")
                if g.last_fail_age is not None:    # a refusal's own words; a request with no answer has
                    said = f" ({g.last_note})" if g.last_status is not None and g.last_note else ""    # them in `why`
                    line((f"Last failure {age(g.last_fail_age)} ago: {why}{said} · {fails}", INK2))
            elif sum(g.sent.values()):                 # sent, and neither an answer nor a failure is on record
                means("no result yet", "Your grange has sent to it, and nothing has come of it yet: "
                                                      "no answer, and no failure.")
            else:
                means("never tried", "Your grange has sent it nothing yet.")
            if p.bound is False:
                line(("No exchange has yet named who answers at this address.", MUTED))
            line(("Sent ↑      ", MUTED), (counts(g.sent), INK2))
            line(("Received ↓  ", MUTED), (counts(g.recv), INK2))
            line(("Bytes       ", MUTED), (f"{size(g.bytes_out)} out · {size(g.bytes_in)} in", INK2))
        return t
    elif kind == "report" and which == "me":           # what your grange reports of itself
        if me.duplicate_id:
            line(drawn, ("you", f"bold {INK}"), (" = duplicate id", INK2))
            line(("Another grange runs with your GRANGE_ID. Pick another.", INK2))
        else:
            line(drawn, ("you", f"bold {INK}"))
        for parts in _versions(me.counter, me.incarnation, "your", mesh_silent(snap)):
            line(*parts)
        return t
    elif kind == "report" and p is not None:           # the cell's mark and what it says, then its versions
        rep = p.report

        def means(what: str, more: str = "") -> None:
            line(drawn, (col.name, f"bold {INK}"), (f" = {what}", INK2))
            if more:
                line((more, INK2))

        if rep is not None:
            means(f"heard from {rep.seen_age:.0f} s ago")
            for parts in _versions(rep.counter, rep.incarnation, "its", mesh_silent(snap)):
                line(*parts)
            if p.back_age is not None and p.back_age < 60:
                came = {"restart": "restarted", "readmit": "rejoined", "join": "joined"}.get(p.back_kind, "came back")
                line((f"↻ It {came} {age(p.back_age)} ago.", INK2))
        elif p.gone is not None:
            means(f"{p.gone.kind} {age(p.gone.age)} ago",
                  "Your grange remembers it for "
                  + (f"{age(p.gone.forget_left)} more" if p.gone.forget_left is not None else "10 minutes")
                  + ", so an old copy can't bring it back.")
        elif p.carries is False:
            means("other group", f"Its grange does not carry {me.group or 'this group'}, so yours holds no report "
                                   f"of it there.")
        elif not snap.has_mesh:                        # as the gossip cell says it: nothing says none is held
            means("not known", f"This comes from {mesh_silent(snap)}.{_asks_again(snap)}")
        elif p.bound is False:
            means("not tied to an id yet",
                  "Reports are kept by id. Until an exchange names who answers at this address, none can be shown here.")
        else:
            means("no report held")
        other = other_proto(snap, p.gossip)
        if rep is None and other is not None:          # and none will come while the two speak different versions
            line((f"Its grange speaks protocol {other[0]} and yours {other[1]}, so nothing passes between them.", INK2))
        return t
    else:
        return None
    return t


def recent(snap: Snapshot, kinds: tuple, within: float = 300.0) -> list:
    """Events of some kinds in the last while, oldest first."""
    return [e for e in snap.events if e.kind in kinds and e.age <= within]


__all__ = ["Cell", "Column", "View", "build", "grid", "diagnosis", "unreachable", "not_running", "turned_away",
           "refusal_words", "sent_nothing", "unsent_words", "looked_at_again", "compare_with", "tip_for",
           "fit_height", "layout", "strangers", "recent", "Event"]
