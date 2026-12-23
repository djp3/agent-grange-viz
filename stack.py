# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""
The Stack: where in the stack does a peer break?

Every discovered grange gets a column and every layer of the communication plane a row, from
headscale at the top to the teammate's farm at the bottom. A column reads top to bottom like a
trace: green marks for as long as the layer holds, one clear break where the first layer
fails, and everything beneath it greyed as the consequence. A closed lid, a private build, a
stale image and a silent farm break at different heights, so the question answered is not "who
is missing" (agent-frolic shows that) but "why, and whose move is it".

    headscale  the column heads: ★ you, ● online, ○ offline, as headscale tells your sidecar
    tailnet    ● direct, ○ relayed (through DERP, or another device), ✗ no path, beside the round trip in whole ms;
               under it the seconds since the last WireGuard handshake. Your column: your own
               sidecar (★ ok, ◐ no control, ✗ no socket or logged out)
    gossip     ● last exchange good, ✗ failing, ○ never tried, beside its age or the failure's
               code; under it exchanges sent ↑ and received ↓
    record     the seen age as a bar against the 60 s expiry; under it rev and counter
    farm       the farm age as a bar against the 60 s farm_stale line; under it the agent count
    verdict    one word: where the column breaks, or that it holds

This module is the logic and the drawing, as functions of a model.Snapshot; main.py is the
window around it. Whatever a Snapshot does not know (None) is drawn as not known, greyed, and
never counts as a break: each peer's gossip cell, rev and counter where the grange has not
answered GET /v1/mesh; the headscale and tailnet rows where it has not answered GET /v1/tailnet,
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

import desktop
from fmt import age, counts, fit, ms, ms_int, secs, short_age, size
from model import EXPIRE_S, FARM_STALE_S, Event, Peer, Snapshot
from theme import (AXIS, BREAK_BG, CRIT, DIVIDER, GHOST, GOOD, INK, INK2, MUTED, RAISED, WAITING, WARN,
                   YOU_BG)

LAYERS = ("tailnet", "gossip", "record", "farm")
MAX_LINES = {"tailnet": 2, "gossip": 2, "record": 2, "farm": 2}   # rows a layer needs at most
SOURCE = {"tailnet": "sidecar", "gossip": ":7789", "record": "", "farm": ""}   # under the row's name
ROLE_ORDER = {"you": 0, "successor": 1, "neighbour": 2, "pool": 3, "outside": 4, "": 5}
TONE = {"ok": GOOD, "warn": WARN, "bad": CRIT, "none": MUTED, "you": WAITING}
MARK = {"ok": "●", "warn": "◐", "bad": "✗", "none": "○", "you": "✗"}
GUTTER = 11
PANEL_H = 11                                   # the liveness and tailnet band, its rule included
PANEL_MIN = 7
DIAG_MIN = 7                                   # the diagnosis keeps its rule, title and five rows
NEWS_MIN = 5                                   # the farm news under it: a blank line, its title, three rows
SHORT = {"refused": "refuse", "timeout": "t/o", "offline": "off", "expired": "gone", "no farm": "farm",
         "outdated": "503", "no body": "body?", "no sock": "sock?", "log out": "logout", "stopped": "stop",
         "unknown": "?", "old proto": "older", "new proto": "newer"}
SIDECAR_WORD = {"ok": ("ok",), "no-control": ("no control", "no ctrl", "ctrl?"),
                "no-socket": ("no socket", "no sock", "sock?"), "logged-out": ("logged out", "log out", "logout"),
                "unknown": ("unknown", "?")}
MESH = "GET /v1/mesh"                           # gossip per address, bindings, rev and counter come from it
NO_MESH = f"not known: {MESH} has not answered"
TAILNET = "GET /v1/tailnet"                     # the sidecar and every device it lists come from it
NO_TAILNET = f"not known: {TAILNET} has not answered"
GRANGE_DOWN = "not known: your grange is not running"
UNKNOWN = ("fit", "not known", "unknown", "?")  # what a cell reads when nothing can vouch for it
PATH_WORD = {"direct": "direct", "derp": "derp", "peer": "peer relay"}     # model.PATHS, as the detail says them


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
    detail: list = field(default_factory=list)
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


def agents(n: int) -> tuple:
    return ("fit", f"{n} agent" + ("" if n == 1 else "s"), f"{n} agt" + ("" if n == 1 else "s"), f"{n} ag")


def other_proto(snap: Snapshot, g) -> Optional[tuple]:
    """(theirs, yours) when the exchanges with an address fail and a refusal says its grange
    speaks another version of the gossip protocol than yours; else None. Older or newer, the
    two refuse each other (R5.11), and no record passes until one of them is updated."""
    if g is None or not g.failing or g.proto is None or snap.me.proto is None or g.proto == snap.me.proto:
        return None
    return g.proto, snap.me.proto


def nobody_to_gossip_with(snap: Snapshot) -> Optional[tuple]:
    """(offline, older, newer): how many teammates' granges are out of reach, and which way, when
    there are some and not one of them can be exchanged with now. Offline is headscale's word of
    the device, as of now: not what it last said, and not the hint of the grange's last
    discovery for an address the sidecar lists no device at. Older and newer are the version
    its grange speaks against yours
    (other_proto). None when no address is known at all, or when any is left that could answer:
    a grange that then hears from nobody may be at fault itself."""
    offline = older = newer = 0
    for p in snap.peers:
        if not p.address:                              # a record that is gone: there is nobody to try
            continue
        other, tn = other_proto(snap, p.gossip), p.tailnet
        if other is not None:
            older, newer = older + (other[0] < other[1]), newer + (other[0] > other[1])
        elif tn is not None and tn.online is False and not tn.stale and not tn.hint_only:
            offline += 1
        else:
            return None
    return (offline, older, newer) if offline + older + newer else None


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
    elif layer == "record":                            # the cell says why in a word (expired, left, no body),
        first = c("record").lines[0]                   # or is the bar of a record held and not heard from
        col.verdict, col.vtone = (first if isinstance(first, str) else "silent"), "bad"
    elif layer == "farm":
        col.verdict, col.vtone = "no farm", "bad"
    elif c("record").tone == "warn":
        col.verdict, col.vtone = "quiet", "warn"
    elif c("farm").tone == "warn":
        col.verdict, col.vtone = "farm", "warn"
    if col.brk is not None and col.cells[col.brk].tone == "you":
        col.vtone = "you"


def _peer(snap: Snapshot, p: Peer) -> Column:
    stopped = snap.refusing
    if stopped:                                        # what the grange said before is last known at best
        p = replace(p, bound=None, gossip=None, record=None, gone=None, back_kind="", back_age=None)
    col = Column(p.key, p.name, p.bound, p.gossip.role if p.gossip else "", p.address, peer=p)
    tn, g, rec = p.tailnet, p.gossip, p.record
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
        if other is not None:                          # another version of the protocol: that is why, whatever
            word = "older" if other[0] < other[1] else "newer"     # the last code. Newer: yours is the old one
            col.cells.append(Cell("bad" if word == "older" else "you", [("fit", f"{word} proto", word, word[:3]), updown]))
        elif g.failing:                                # why it failed, and how long ago; never clipped
            ago = g.last_fail_age or 0.0
            col.cells.append(Cell("bad", [("fit", f"{code} {age(ago)}", f"{code} {short_age(ago)}", code), updown]))
        elif g.last_ok_age is not None:                # the mark says ok; the age is enough
            col.cells.append(Cell("ok", [age(g.last_ok_age), updown]))
        else:
            col.cells.append(Cell("none", ["untried", updown]))

    # record
    if stopped:
        col.cells.append(_unknown())
    elif rec is not None:
        tone = "ok" if rec.seen_age < 20 else "warn" if rec.seen_age < 45 else "bad"
        if p.back_age is not None and p.back_age < 60:
            second = f"↻ {age(p.back_age)}"
        else:
            second = f"r{rec.rev} c{rec.counter}" if rec.rev is not None and rec.counter is not None else ""
        col.cells.append(Cell(tone, [("bar", rec.seen_age / EXPIRE_S, tone), second]))
    elif p.gone is not None:
        ago = p.gone.age
        col.cells.append(Cell("bad", [p.gone.kind, ("fit", f"{age(ago)} ago", f"{short_age(ago)} ago", short_age(ago))]))
    else:
        col.cells.append(Cell("none" if p.bound is False else "bad",
                              ["no body", "unbound" if p.bound is False else ""]))

    # farm
    if rec is not None:
        fa = rec.farm_age
        tone = "bad" if rec.farm_stale else ("warn" if fa is not None and fa > 45 else "ok")
        col.cells.append(Cell(tone, [("bar", (fa or 0) / FARM_STALE_S, tone), agents(rec.agents)]))
    else:
        col.cells.append(_unknown() if stopped else Cell("none", ["—", ""]))

    _judge(col)
    if stopped and col.brk is None:                    # only the tailnet row is there to judge by
        col.verdict, col.vtone = "unknown", "none"
    _diagnose(snap, col, p)
    col.detail = _detail_peer(snap, p)
    return col


def _rec_state(p: Peer) -> str:
    if p.record is not None:
        return f"record seen {age(p.record.seen_age)} ago"
    if p.gone is not None:
        return f"record {p.gone.kind} {age(p.gone.age)} ago"
    return "no record held"


def _hint(p: Peer) -> str:
    online = p.tailnet.online if p.tailnet else None
    return {True: "hint says online", False: "headscale says offline", None: "tailnet not known"}[online]


def _diagnose(snap: Snapshot, col: Column, p: Peer) -> None:
    g, rec = p.gossip, p.record
    rec_state, hint = _rec_state(p), _hint(p)
    if snap.refusing:
        rec_state = "what your grange held for it is not known"
    layer = LAYERS[col.brk] if col.brk is not None else None
    if layer == "tailnet":
        col.diag = ("bad", "tailnet", f"headscale says offline · no path · {rec_state}",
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
                col.diag = ("bad", "gossip", f"{hint} · exchanges time out ({fails}) · sent a leaving body "
                                             f"{age(p.gone.age)} ago (R6.16)", "make down; it is gone on purpose")
            else:
                col.diag = ("bad", "gossip", f"{hint} · every exchange times out ({fails}) · {rec_state} "
                                             f"(R6.20, R6.4)",
                            "lid probably closed; the hint lags" if p.tailnet and p.tailnet.online else
                            "its sidecar is down or the laptop is off; nothing to do here")
        elif code == "409":
            m = re.search(r"group '([^']+)'", g.last_note)
            what = f"group '{m.group(1)}'" if m else (g.last_note or "another group or protocol")
            col.diag = ("bad", "gossip", f"tailnet fine · refused 409: {what} (R5.11) · "
                                         f"{snap.me.rejected.get('group', 0)} of theirs refused here",
                        "on a private build (R6.21)")
        elif code == "503":
            col.diag = ("bad", "gossip", f"tailnet fine · answers 503: image out of date (R5.16, R6.18) · {rec_state}",
                        "they need make update")
        elif code == "403":
            col.diag = ("bad", "gossip", "refused 403 at the identity check (R5.13)", "check its tag")
        else:
            col.diag = ("bad", "gossip", f"answers {code} ({fails})", "")
    elif layer == "record":
        if rec is not None:                            # held, and nothing has refreshed it for 45 s
            col.diag = ("bad", "record", f"{hint} · {rec_state} · expires in "
                                         f"{max(0.0, EXPIRE_S - rec.seen_age):.0f} s (R6.4)",
                        "its grange has stopped, or no longer reaches yours")
        elif p.gone is not None:
            col.diag = ("bad", "record", f"{hint} · {rec_state} (R6.4, R6.6)",
                        {"left": "make down; it is gone on purpose (R6.16)",
                         "expired": "no heartbeat reached you for 60 s"}.get(
                            p.gone.kind, f"expired or left: {MESH} says which, and has not answered"))
        else:
            col.diag = ("bad", "record", f"{hint} · {rec_state}",
                        "a body should follow within a repair (R5.10)" if snap.has_mesh else
                        f"its grange is not reaching yours, or runs another group; {MESH} says which, and has "
                        f"not answered")
    elif layer == "farm" and rec is not None:
        col.diag = ("bad", "farm", f"farm silent {age(rec.farm_age)} · farm_stale (R6.3)",
                    "grange alive, its farm is not; agents stay on boards, flagged")
    elif col.at("record").tone == "warn":
        col.diag = ("warn", "record", f"{rec_state}; expires at {int(EXPIRE_S)}s (R6.4)", "no heartbeat lately")
    elif col.at("farm").tone == "warn" and rec is not None:
        fa = rec.farm_age or 0
        col.diag = ("warn", "farm", f"farm last pushed {age(fa)} ago; " +
                    (f"stale at {int(FARM_STALE_S)}s (R6.3)" if fa < FARM_STALE_S
                     else "its grange has not flagged it stale yet (R6.3)"),
                    "a farm pushes every 30s at least (R5.2)")


def _missing(snap: Snapshot, p: Peer, what: str) -> str:
    """Why a column has no binding, gossip or tailnet to show, for its detail. A grange that is
    not running or has not answered the route is one thing. A grange that answered, and has
    nothing of the kind for this column, is another: then that is what is said."""
    if snap.refusing:
        return GRANGE_DOWN
    if what == "tailnet":
        return "no device: your sidecar lists none for it" if snap.has_tailnet else NO_TAILNET
    if not snap.has_mesh:
        return NO_MESH
    if what == "binding":
        return "none: no address is bound to this id now"
    return ("none: no address is known for it, so there is nobody to exchange with" if not p.address else
            "none yet: your grange has not discovered this address")


def _detail_peer(snap: Snapshot, p: Peer) -> list:
    tn, g, rec = p.tailnet, p.gossip, p.record
    rows = [("address", " · ".join(x for x in (p.address, p.hostname) if x) or "not known"),
            ("binding", {True: p.name, False: "none (no good exchange yet)", None: _missing(snap, p, "binding")}[p.bound]
             + (f" · {g.role}" if g else ""))]
    if tn is None:
        rows.append(("tailnet", _missing(snap, p, "tailnet")))
    elif tn.hint_only:
        rows += [("hint", ("online" if tn.online else "offline") + " · from your grange's last discovery"),
                 ("tailnet", "no device is known at this address, so no path to it is")]
    else:
        by = {"peer": f"via the device at {tn.relay}"}.get(tn.path, f"via relay {tn.relay}") if tn.relay else ""
        rows += [("hint", {True: "online", False: "offline", None: "not known"}[tn.online]
                  + (" · last known" if tn.stale else "")),
                 ("path", " · ".join(x for x in (PATH_WORD.get(tn.path, "none"), tn.endpoint or by, ms(tn.rtt_ms)) if x)),
                 ("wireguard", f"handshake {age(tn.handshake_age)} ago · tx {size(tn.tx)} rx {size(tn.rx)}")]
    if g is None:
        rows.append(("gossip", _missing(snap, p, "gossip")))
    else:
        fail = ("never" if g.last_fail_age is None else
                f"{age(g.last_fail_age)} ago ({'timeout' if g.last_status is None else g.last_status})")
        rows += [("mark", f"{'marked failed' if g.failed else 'no mark'} · {g.fails} fail(s)"),
                 ("last", f"ok {age(g.last_ok_age) + ' ago' if g.last_ok_age is not None else 'never'} · fail {fail}"),
                 ("sent ↑", counts(g.sent)), ("received ↓", counts(g.recv)),
                 ("gossip bytes", f"out {size(g.bytes_out)} · in {size(g.bytes_in)}")]
    if rec is not None:
        if rec.rev is not None:
            rows.append(("record", f"inc …{str(rec.incarnation)[-6:]} · rev {rec.rev} · counter {rec.counter}"))
        rows += [("ages", f"seen {age(rec.seen_age)} · farm {age(rec.farm_age)}"
                          f"{' · farm_stale' if rec.farm_stale else ''}"),
                 ("agents", f"{rec.agents} (who they are: the farm news, under the diagnosis)")]
    elif p.gone is not None:
        more = f", remembered for {age(p.gone.forget_left)} more" if p.gone.forget_left is not None else ""
        rows.append(("record", f"{p.gone.kind} {age(p.gone.age)} ago{more}"))
    elif snap.refusing:
        rows.append(("record", GRANGE_DOWN))
    return rows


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
    fa = me.farm_age
    if me.duplicate_id:
        record = Cell("you", ["dup id", ""])
    elif me.rev is not None and me.counter is not None:
        record = Cell("ok", [f"rev {me.rev}", f"ctr {me.counter}"])
    else:
        record = Cell("ok", [("fit", "on board", "ok"), ""])
    if fa is None:
        farm = Cell("you" if me.farm_stale else "warn", [("fit", "no farm yet", "never"), agents(me.agents)])
    else:
        stale = me.farm_stale or fa > FARM_STALE_S
        farm = Cell("you" if stale else ("warn" if fa > 30 else "ok"),
                    [("bar", fa / FARM_STALE_S, "ok" if fa <= 30 else "warn"), agents(me.agents)])
    nobody = nobody_to_gossip_with(snap) if quiet else None
    rejected = f"rej {sum(me.rejected.values())}"
    if nobody is not None and nobody[2]:               # a teammate's grange is ahead: yours is the old one
        gossip = Cell("you", [("fit", "older proto", "older", "old"), rejected])
    elif nobody is not None:                           # nobody can answer, and none of that is yours to fix
        gossip = Cell("none", [("fit", "nobody", "none"), rejected])
    else:
        gossip = Cell("you" if quiet else ("none" if alone and me.last_gossip_age is None else "ok"), [last, rejected])
    if stopped:                                        # it says nothing now, and what it said is not kept up
        gossip, record, farm = Cell("you", ["stopped", "503"]), _unknown(), _unknown()
    col.cells = [sidecar_cell(snap), gossip, record, farm]
    _judge(col)
    since = age(sc.since) if sc.since is not None else "a while"
    if col.brk is not None:
        layer = LAYERS[col.brk]
        col.verdict = {"tailnet": SIDECAR_WORD.get(sc.state, ("tailnet",))[-1],
                       "gossip": "stopped" if stopped else "old proto" if nobody is not None else "fix me",
                       "record": "dup id", "farm": "no farm"}.get(layer, "fix me")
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
                     "record": "another grange runs with your GRANGE_ID (R4.8)",
                     "farm": "your farm has not pushed in a minute (R6.3)" if fa is not None else
                             "your farm has never pushed to this grange (R6.3)"}[layer],
                    {"tailnet": "docker compose logs tailscale; make up if it stays wedged"
                                if sc.state == "no-socket" else
                                "was the node removed on headscale (R9.5)? ask the admin, then make up",
                     "gossip": "make update" if stopped else "make update, in agent-grange" if nobody is not None
                               else "docker compose logs grange",
                     "record": "pick another GRANGE_ID", "farm": "is agent-farm running?"}[layer])
    elif sc.state == "no-control" and not sc.stale:
        col.verdict, col.vtone = "ctrl?", "warn"
        col.diag = ("warn", "tailnet", f"tailscaled can't reach the coordination server (headscale) for {since}; "
                                       f"tunnels already up keep working, online marks stop updating",
                    "nothing to do unless it lasts; nobody new can join meanwhile")
    else:
        col.verdict = "you"
    if stopped:
        col.detail = [("address", me.address or "not known"),
                      ("grange", "not running: 503 to every request"
                                 + (f" for {age(me.stale_for)}" if me.stale_for is not None else "")),
                      ("image", f"built from {me.built or '?'} · the tag is at {me.tag_commit or '?'}"),
                      ("why", me.fresh_summary or "the image is out of date"),
                      ("fix", "cd docker && make update, in agent-grange"),
                      ("home DERP", f"{sc.home_derp or '?'} · {ms(sc.derp_ms)}"),
                      ("health", ", ".join(sc.health) or "no warnings")]
        return col
    col.detail = [("address", me.address or "not known"), ("group", me.group or NO_MESH),
                  ("incarnation", str(me.incarnation)),
                  ("rev · counter", f"{me.rev} · {me.counter}" if me.rev is not None else NO_MESH),
                  ("cursor", str(me.cursor)),
                  ("farm", (f"pushed {age(fa)} ago" if fa is not None else "never pushed")
                           + (f" · {me.farm_pushes} pushes" if me.farm_pushes is not None else "")),
                  ("frolic", f"{me.longpolls} long-poll(s) held" if me.longpolls is not None else NO_MESH),
                  ("sent", counts(me.sent) if me.sent is not None else NO_MESH),
                  ("rejected", counts(me.rejected)),
                  ("duplicate id", "yes" if me.duplicate_id else "no"),
                  ("image", f"{me.built or '?'} · tag {me.tag_commit or '?'} · {me.fresh_unchanged} polls unchanged"),
                  ("home DERP", f"{sc.home_derp or '?'} · {ms(sc.derp_ms)}"),
                  ("health", ", ".join(sc.health) or "no warnings")]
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
    while leaving the diagnosis at least a few rows, and the farm news under it a few more."""
    rest = height - 3 - DIAG_MIN - NEWS_MIN           # the top line, its rule, and the keys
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
        word.append(f"{fit(cw - 3, c.verdict, SHORT.get(c.verdict, c.verdict)):<{cw - 3}}",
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
    if not rows and not snap.strangers:
        t = Text(" ● ", style=GOOD)
        t.append("every column reads green down to the farm", style=INK2)
        lines.append(t)
    silent = tuple(route for route, has in ((MESH, snap.has_mesh), (TAILNET, snap.has_tailnet)) if not has)
    if silent and not snap.demo:
        t = Text(" · ", style=MUTED)
        what = {(MESH,): "the gossip row, rev and counter come", (TAILNET,): "the headscale and tailnet rows come",
                (MESH, TAILNET): "the headscale, tailnet and gossip rows, rev and counter come"}[silent]
        t.append(f"{what} from {' and '.join(silent)}, which this grange has not answered: "
                 f"they read as not known until it does; --demo shows them on made-up data", style=MUTED)
        lines.append(t)
    if snap.note:
        t = Text(" · ", style=MUTED)
        t.append(snap.note, style=MUTED)
        lines.append(t)
    for t in lines:
        t.truncate(width, overflow="ellipsis")
    return Text("\n").join(lines)


def unreachable(snap: Snapshot, width: int) -> Text:
    """The diagnosis while the local API is gone. The port is all the viewer reads, so that it
    is silent is all the viewer knows: whether the containers are stopped, were never started,
    or Docker itself is down is for `docker compose ps` to say."""
    gone = age(snap.unreachable_for) if snap.unreachable_for is not None else "a while"
    where = f"127.0.0.1:{snap.port}"
    rows = [("✗", CRIT, where, f"connection refused for {gone}" if snap.ever_reached else
             "nothing has answered yet", INK2),
            ("", MUTED, "why", "not known from here: the viewer reads this port and nothing else · the sidecar "
                               "publishes it, so a sidecar that is down takes the grange's port with it", INK2),
            ("", MUTED, "look", "cd docker && docker compose ps, in agent-grange: which of the two containers is up",
             INK2)]
    rows.append(("", MUTED, "so", "farm and frolic can't reach it either, and your teammates' boards drop you "
                                  "within 60 s (R6.4)", INK2))
    rows.append(("▲", WAITING, "fix", "nothing restarts by itself (R8.9): cd docker && make up", WAITING))
    return _facts("the grange can't be reached", rows, width)


def not_running(snap: Snapshot, width: int) -> Text:
    """The diagnosis while the grange refuses every request because its image is out of date:
    what it answers, what follows, what is not shown and why, and the fix. Five rows at most,
    so the fix is in view in the smallest window."""
    me = snap.me
    since = f" for {age(me.stale_for)}" if me.stale_for is not None else ""
    rows = [("✗", CRIT, f"127.0.0.1:{snap.port}",
             f"answers 503 to every request{since} · built {me.built or '?'}, tag at {me.tag_commit or '?'} · "
             f"{me.fresh_summary or 'image out of date'}", INK2)]
    rows.append(("", MUTED, "so", "it gossips with nobody (R5.16): farm and frolic get 503 too, and your "
                                  "teammates' boards drop you within 60 s (R6.4)", INK2))
    rows.append(("", MUTED, "not shown", "what it held before (gossip, records, farms): nothing keeps it up · nor "
                                         "what its sidecar says: that comes through the grange, and is 503 too", INK2))
    rows.append(("▲", WAITING, "fix", "cd docker && make update, in agent-grange", WAITING))
    return _facts("your grange is not running: its image is out of date", rows, width)


def _facts(subtitle: str, rows: list, width: int) -> Text:
    """A diagnosis that is about the grange itself: (mark, its style, key, text, its style) rows."""
    head = Text()
    head.append("diagnosis", style=f"bold {INK2}")
    head.append("  " + subtitle, style=MUTED)
    lines = [head]
    for mark, mstyle, key, text, tstyle in rows:
        line = Text(f" {mark or ' '} ", style=mstyle)
        line.append(f"{key:<16}", style=f"bold {INK}" if mark else MUTED)
        line.append(text, style=tstyle)
        lines.append(line)
    for line in lines:                                # a row is cut, never wrapped: the fix stays in view
        line.truncate(width, overflow="ellipsis")
    return Text("\n").join(lines)


def detail(c: Column) -> Text:
    t = Text(no_wrap=True, overflow="ellipsis")
    t.append(c.label, style=f"bold {INK}")
    t.append("  " + " · ".join(x for x in (c.role, c.addr) if x) + "\n", style=MUTED)
    for k, v in c.detail:
        t.append(f"{k:<13}", style=MUTED)
        t.append(f"{v}\n", style=INK2)
    return t


# ---- what a hover explains ---------------------------------------------------------------------------
LEGEND = {   # what the marks in each row mean, for the end of every tip in that row
    "head": (("★ ", GOOD), ("you  ", INK2), ("● ", GOOD), ("online  ", INK2), ("○ ", CRIT), ("offline  ", INK2),
             ("● ", MUTED), ("last known  ", INK2), ("· ", MUTED), ("not known", INK2)),
    "tailnet": (("● ", GOOD), ("direct  ", INK2), ("○ ", GOOD), ("relayed  ", INK2), ("✗ ", CRIT), ("no path  ", INK2),
                ("· ", MUTED), ("not known", INK2)),
    "sidecar": (("★ ", GOOD), ("ok  ", INK2), ("◐ ", WARN), ("no control  ", INK2), ("✗ ", CRIT),
                ("no socket or logged out", INK2)),
    "gossip": (("● ", GOOD), ("last exchange good  ", INK2), ("✗ ", CRIT), ("failing  ", INK2), ("○ ", MUTED),
               ("never tried  ", INK2), ("· ", MUTED), ("not known", INK2)),
    "record": (("● ", GOOD), ("seen < 20 s  ", INK2), ("◐ ", WARN), ("20–45 s  ", INK2), ("✗ ", CRIT),
               ("> 45 s, gone, or none  ", INK2), ("○ ", MUTED), ("not tied to an id yet  ", INK2), ("· ", MUTED),
               ("not known", INK2)),
    "farm": (("● ", GOOD), ("pushed < 45 s ago  ", INK2), ("◐ ", WARN), ("45–60 s  ", INK2), ("✗ ", CRIT),
             ("farm_stale  ", INK2), ("○ ", MUTED), ("no record  ", INK2), ("· ", MUTED), ("not known", INK2)),
    "verdict": (("● ", GOOD), ("ok  ", INK2), ("◐ ", WARN), ("degraded  ", INK2), ("✗ ", CRIT), ("breaks  ", INK2),
                ("· ", MUTED), ("not known  ", INK2), ("yellow: ", MUTED), ("yours to fix", WAITING)),
}
NO_MESH_TIP = (f"Not known: this comes from {MESH}, which this grange has not answered. The viewer asks again "
               f"every minute and fills it in when it does. Run with --demo to see this row on made-up data.")
NO_TAILNET_TIP = (f"Not known: this comes from {TAILNET}, through which a grange relays what its sidecar says. This "
                  f"grange has not answered it. The viewer asks again every minute and fills it in when it does. "
                  f"Run with --demo to see this row on made-up data.")
STOPPED_TIP = ("Not known: your grange is not running. Its image is out of date, so it answers 503 to every "
               "request and gossips with nobody (R5.16). What it held before is not shown, because nothing keeps "
               "it up. cd docker && make update, in agent-grange, starts it again.")


REFUSED = {"proto": "of another protocol version", "group": "from another group",
           "identity": "failed the identity check", "overflow": "over the size limits"}


def _versions(rev, counter, incarnation, whose: str) -> list:
    """A record's three numbers, each with what moves it: rows of (text, style) parts. `whose` is
    "your" or "its"."""
    rows = []
    if rev is not None and counter is not None:
        rows += [(("rev ", MUTED), (str(rev), INK), (f" · changes when {whose} farm's list changes", INK2)),
                 (("counter ", MUTED), (str(counter), INK), (" · moves with every heartbeat", INK2))]
    else:
        rows.append(((f"Its rev and counter come from {MESH}, which your grange has not answered.", MUTED),))
    if incarnation:
        rows.append((("incarnation ", MUTED), (str(incarnation), INK),
                     (f" · set when {whose} grange started; a restart makes a new one", INK2)))
    return rows


RULES = re.compile(r"\s*\(R\d+\.\d+(?:, R\d+\.\d+)*\)|, R\d+\.\d+(?=\))")


def _no_rules(text: str) -> str:
    """A sentence of the diagnosis without the numbers of the rules it cites: "(R6.3)", and the
    one at the end of "(1 refused, R5.13)"."""
    return RULES.sub("", text)


def _since(seconds: float) -> str:
    """A farm's age: whole seconds under a minute, then as every other age is written."""
    return f"{seconds:.0f} s" if seconds < 60 else age(seconds)


def _reported(n: int) -> str:
    return f"{n} agent{'' if n == 1 else 's'} reported"


def _ago(seconds: float) -> str:
    """How long ago, as a tip's first row says it."""
    return "just now" if seconds < 1 else f"{age(seconds)} ago"


def _granges(n: int) -> str:
    return "1 teammate's grange" if n == 1 else f"{n} teammates' granges"


def _nobody(counts: tuple) -> str:
    """Why nobody can be gossiped with, from nobody_to_gossip_with's counts of those that are
    offline and those on an older version."""
    offline, older, _newer = counts
    if offline + older == 1:
        return "The one teammate's grange " + ("is offline." if offline else "speaks an older protocol than yours.")
    parts = ([f"{offline} {'is' if offline == 1 else 'are'} offline"] if offline else []) + \
            ([f"{older} speak{'s' if older == 1 else ''} an older protocol than yours"] if older else [])
    return f"Of {offline + older} teammates' granges, " + " and ".join(parts) + "."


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
    """The tooltip for a hover target: layer:<name>, head|tailnet|gossip|record|farm|verdict:<column>,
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
            line((NO_MESH_TIP, MUTED))
    elif key == "layer:record":
        line(("record", f"bold {INK}"), (" · the record your grange holds for each teammate's grange", INK2))
        line(*LEGEND["record"])
        line(("first line   the bar: time since it was last refreshed, filling toward the 60 s expiry", INK2))
        line(("second line  r its rev · c its counter · ↻ it came back in the last minute", INK2))
        line(("Your own column: the rev and counter of the record your grange publishes", MUTED))
        if stopped:
            line((STOPPED_TIP, MUTED))
    elif key == "layer:farm":
        line(("farm", f"bold {INK}"), (" · each teammate's agent-farm, as their grange relays it", INK2))
        line(*LEGEND["farm"])
        line(("first line   the bar: time since that farm last pushed its list, filling toward the 60 s farm_stale "
              "line", INK2))
        line(("second line  how many agents that farm reports", INK2))
        line((f"Your own column: agent-farm on {desktop.here()}, pushing to your grange", MUTED))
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
        elif col.vtone == "none":
            line(mark, (col.name, f"bold {INK}"), (" = not known", INK2))
            line(("Only the tailnet row is there to judge by: your grange is not running, so nothing else about this "
                  "column is known.", INK2))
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
        if p.bound is False:                           # a name no exchange gave is headscale's, or a record's
            line(("The name is its device's hostname on headscale: no exchange has yet said who answers there.", MUTED))
        elif p.bound is None and stopped:
            line(("The name is its device's hostname on headscale; your grange is not running, so it cannot say "
                  "who answers there.", MUTED))
        elif p.bound is None and snap.has_mesh:        # in the forget map, and bound to no address
            line(("The name is the id of a record your grange held; no address is bound to that id now.", MUTED))
        elif p.bound is None:
            line((f"The name is its device's hostname, or its record's id. Whether an exchange has named who "
                  f"answers there is in {MESH}, which this grange has not answered.", MUTED))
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
    elif stopped and kind in ("gossip", "record", "farm") and col is not None:   # nothing it said before is drawn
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
            means("not known", f"This comes from {MESH}, which your grange has not answered. The viewer asks "
                                    f"again every minute.")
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
            if other is not None:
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
    elif kind == "record" and which == "me":           # the record your grange publishes about itself
        if me.duplicate_id:
            line(drawn, ("you", f"bold {INK}"), (" = duplicate id", INK2))
            line(("Another grange runs with your GRANGE_ID. Pick another.", INK2))
        else:
            line(drawn, ("you", f"bold {INK}"))
        for parts in _versions(me.rev, me.counter, me.incarnation, "your"):
            line(*parts)
        return t
    elif kind == "record" and p is not None:           # the cell's mark and what it says, then its versions
        rec = p.record

        def means(what: str, more: str = "") -> None:
            line(drawn, (col.name, f"bold {INK}"), (f" = {what}", INK2))
            if more:
                line((more, INK2))

        if rec is not None:
            means(f"refreshed {rec.seen_age:.0f} s ago")
            for parts in _versions(rec.rev, rec.counter, rec.incarnation, "its"):
                line(*parts)
            if p.back_age is not None and p.back_age < 60:
                came = {"restart": "restarted", "readmit": "rejoined", "join": "joined"}.get(p.back_kind, "came back")
                line((f"↻ It {came} {age(p.back_age)} ago.", INK2))
        elif p.gone is not None:
            means(f"{p.gone.kind} {age(p.gone.age)} ago",
                  "Your grange remembers it for "
                  + (f"{age(p.gone.forget_left)} more" if p.gone.forget_left is not None else "10 minutes")
                  + ", so an old copy can't bring it back.")
        elif p.bound is False:
            means("not tied to an id yet",
                  "Records are kept by id. Until an exchange names who answers at this address, none can be shown here.")
        else:
            means("no record held")
        other = other_proto(snap, p.gossip)
        if rec is None and other is not None:          # and none will come while the two speak different versions
            line((f"Its grange speaks protocol {other[0]} and yours {other[1]}, so no record passes between them.", INK2))
        return t
    elif kind == "farm" and which == "me":             # the cell's mark, as _me reads it, and what was pushed
        fa = me.farm_age
        stale = me.farm_stale or (fa is not None and fa > FARM_STALE_S)
        what = (("farm_stale: no push " + ("since your grange started" if fa is None else f"for {age(fa)}")) if stale
                else "no push yet" if fa is None else f"pushed {_since(fa)} ago")
        line(drawn, ("you", f"bold {INK}"), (f" = {what}", INK2))
        if stale:
            line(("Is agent-farm running?", INK2))
        line((_reported(me.agents), INK2))
        return t
    elif kind == "farm" and p is not None:             # the cell's mark, and what their grange relays of their farm
        rec = p.record
        if rec is None:
            what = "no record"
        elif rec.farm_stale:
            what = "farm_stale: " + ("never pushed" if rec.farm_age is None else
                                    f"last push {_since(rec.farm_age)} ago")
        elif rec.farm_age is None:
            what = "no push yet"
        else:
            what = f"pushed {_since(rec.farm_age)} ago"
        line(drawn, (col.name, f"bold {INK}"), (f" = {what}", INK2))
        if rec is not None:
            line((_reported(rec.agents), INK2))
        return t
    else:
        return None
    return t


def recent(snap: Snapshot, kinds: tuple, within: float = 300.0) -> list:
    """Events of some kinds in the last while, oldest first."""
    return [e for e in snap.events if e.kind in kinds and e.age <= within]


__all__ = ["Cell", "Column", "View", "build", "grid", "diagnosis", "unreachable", "not_running", "detail", "tip_for",
           "fit_height", "layout", "strangers", "recent", "Event"]
