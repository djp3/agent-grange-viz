# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""
The two panels above the Stack. Each is a function of a model.Snapshot and a size that returns
lines of rich Text, title line first; `Panel` is the widget that draws one.

  liveness   R6.4: how long ago each grange was last heard from, as a dot on a 0–60 s axis with
             the expiry wall, the laggards named, who is not heard from and why, lifecycle counts
             for five minutes, and how the lead agents' statements stand
  tailnet    the sidecars' paths: direct vs relayed by peers and by bytes, the home relay, round
             trips on a log axis with the slowest named, path changes, tailscaled's health
"""
from __future__ import annotations

import math
import statistics
from collections import Counter
from typing import Callable

from rich.text import Text

from rich.cells import cell_len, set_cell_size

from fmt import age
from model import EXPIRE_S, Snapshot
from rows import Drawn
from theme import AXIS, CRIT, DIRECT, GOOD, INK, INK2, MUTED, RELAYED, SERIOUS, WARN


# ---- drawing helpers ----------------------------------------------------------------------------
def T(*parts) -> Text:
    out = Text()
    for p in parts:
        if isinstance(p, Text):
            out.append_text(p)
        elif isinstance(p, tuple):
            out.append(*p)
        else:
            out.append(str(p))
    return out


def spread(left: Text, right: Text, w: int) -> Text:
    """left, then right flush with the edge. Short of room left gives way first: it is cut, and
    left out altogether once there is no room for a letter of it and its ellipsis. right is cut
    only when it is wider than `w` by itself."""
    room = w - right.cell_len - 1                     # for left, with a cell between the two
    if left.cell_len <= room:
        return T(left, " " * (w - left.cell_len - right.cell_len), right)
    if room >= 2:
        left = left.copy()
        left.truncate(room, overflow="ellipsis")
        return T(left, " ", right)
    if right.cell_len > w:
        right = right.copy()
        right.truncate(max(0, w), overflow="ellipsis")
    return T(" " * (w - right.cell_len), right)


def clip(t: Text, w: int) -> Text:
    t = t.copy()
    t.truncate(w, overflow="ellipsis")
    return t


def mark(ok: str) -> tuple:
    """A status mark: good · warn · serious · crit · none."""
    return {"good": ("● ", GOOD), "warn": ("▲ ", WARN), "serious": ("▲ ", SERIOUS),
            "crit": ("✗ ", CRIT), "none": ("○ ", MUTED)}[ok]


def stacked(parts, w: int) -> Text:
    """A stacked horizontal bar from [(value, color)], w cells."""
    total = sum(v for v, _ in parts)
    if not total or w <= 0:
        return Text("─" * max(0, w), style=AXIS)
    out, used = Text(), 0
    for i, (v, color) in enumerate(parts):
        cells = round(v / total * w) if i < len(parts) - 1 else w - used
        cells = max(0, min(cells, w - used))
        out.append("█" * cells, style=color)
        used += cells
    return out


def place(labels, w: int, rows: int = 2) -> list:
    """Put (x, Text) labels on up to `rows` lines without overlap; drop what does not fit."""
    lines = [Text(" " * w) for _ in range(rows)]
    ends = [0] * rows
    for x, label in sorted(labels, key=lambda p: p[0]):
        x = max(0, min(x, w - label.cell_len))
        for r in range(rows):
            if x >= ends[r]:
                line = lines[r]
                lines[r] = T(line[:x], label, line[x + label.cell_len:])
                ends[r] = x + label.cell_len + 1
                break
    return lines


def _title(title: str, right: Text, w: int) -> Text:
    """A panel's first row: its name, and flush with the right edge what it counts."""
    return spread(T((title, f"bold {INK}")), right, w)


def _label(p) -> str:
    return p.name + "?" if p.bound is False else p.name


# ---- liveness --------------------------------------------------------------------------------------
def liveness(snap: Snapshot, w: int, h: int) -> list:
    if snap.refusing:                                 # no report is drawn: nothing keeps any of them up
        return [_title("liveness", T(mark("crit"), ("not known", INK)), w),
                T(("  your grange is not running: it answers 503 to every request", INK2)),
                T(("  what it held is not shown: it gossips with nobody, so nothing", MUTED)),
                T(("  keeps it up and every age would stand still", MUTED)),
                T(("  cd docker && make update, in agent-grange", MUTED))]
    if not snap.has_mesh:                             # who is heard from, and how long ago, is the mesh's to say;
        return [_title("liveness", T(mark("none"), ("not known", INK)), w),      # the board says who is on it
                T(("  GET /v1/mesh answered in a shape this viewer does not read" if snap.mesh_unread else
                   "  this grange has not answered GET /v1/mesh", MUTED))] + _statements(snap, w)
    seen = {_label(p): p.report.seen_age for p in snap.peers if p.report is not None}
    worst = max(seen.values(), default=0)
    ok = "good" if worst < 20 else ("warn" if worst < 45 else "serious")
    live = snap.me.peers_live
    found = snap.me.peers_discovered if snap.me.peers_discovered is not None else len(snap.peers)
    right = T(mark(ok), (f"{live} live" if live is not None else f"{len(seen)} held", INK),
              (f" of {found} found · {len(seen)} report{'' if len(seen) == 1 else 's'}", MUTED))
    out = [_title("liveness", right, w)]
    h -= 1
    aw = max(10, w - 16)
    cols: dict = {}
    for name, a in seen.items():
        cols.setdefault(min(aw - 1, int(a / EXPIRE_S * aw)), []).append((name, a))

    def tone(a):
        return GOOD if a < 15 else (WARN if a < 40 else SERIOUS)
    stack = 3 if h >= 9 else 2                      # three rows of dots whenever the band is full height
    for r in range(stack - 1, -1, -1):
        line = Text()
        for x in range(aw):
            peers = sorted(cols.get(x, []), key=lambda p: p[1])
            if len(peers) > r:
                more = r == stack - 1 and len(peers) > stack
                line.append("+" if more else "●", style=tone(peers[r][1]))
            else:
                line.append(" ")
        out.append(T("  ", line))
    axis = Text()
    for x in range(aw):
        sec = x / aw * EXPIRE_S
        axis.append("┼" if x and int(sec) % 10 == 0 and int((x - 1) / aw * EXPIRE_S) % 10 == 9 else "─", style=AXIS)
    out.append(T(("  ", MUTED), axis, ("┃", CRIT), (" expire 60 s", MUTED)))
    ticks = [(int(sec / EXPIRE_S * aw), T((f"{sec}s", MUTED))) for sec in range(0, 60, 10)]
    out.append(T("  ", place(ticks, aw, 1)[0]))
    laggards = sorted(((n, a) for n, a in seen.items() if a >= 13), key=lambda p: -p[1])[:3]
    if laggards:
        names = [(int(a / EXPIRE_S * aw), T(("▲", tone(a)), (f"{n} {age(a)}", INK2))) for n, a in laggards]
        out.append(T("  ", place(names, aw, 1)[0]))
    elif seen:
        out.append(T(("  every heartbeat within 13 s: repairs every 3 s carry them", MUTED)))
    else:
        out.append(T(("  no reports held: this grange hears from no other", MUTED)))
    no_report = []
    for p in snap.peers:
        if p.report is not None:
            continue
        if p.gone is not None:
            no_report.append((_label(p), f"{p.gone.kind} {age(p.gone.age)} ago"))
        elif p.carries is False:                      # none is owed: its grange is not of this group
            no_report.append((_label(p), "other group"))
        elif p.gossip is not None and p.gossip.last_fail_age is not None and p.gossip.last_ok_age is None:
            code = "timeout" if p.gossip.last_status is None else p.gossip.last_status
            no_report.append((_label(p), f"never answered ({code})"))
        else:
            no_report.append((_label(p), "no report"))
    if no_report:
        out.append(T(("no report   ", MUTED), *[x for name, why in no_report
                                                for x in ((name, INK2), (f" {why}   ", MUTED))]))
    life = Counter(e.kind for e in snap.events if e.age <= 300)
    words = {"expire": "expired", "leave": "left", "gone": "gone", "restart": "restarted",
             "readmit": "readmitted", "join": "joined"}
    shown = [k for k in words if k != "gone" or life["gone"]]
    out.append(T(("last 5 min  ", MUTED), *[x for i, k in enumerate(shown) for x in
                                            ((" · " if i else "", MUTED), (str(life[k]), INK if life[k] else MUTED),
                                             (f" {words[k]}", INK2 if life[k] else MUTED))]))
    return out + _statements(snap, w)


ID_MIN = 5                               # the least of a lead agent's id worth showing cut


def _statements(snap: Snapshot, w: int) -> list:
    """The liveness panel's last row: how many of the lead agents have a statement standing, and
    which statement is the next to expire. No row where no lead agent is known. It is written
    for a panel `w` wide: where the whole row has no room its words are fewer, then the id of
    the lead agent is cut, and when it expires is never cut off the end."""
    if not snap.leads:
        return []
    held = [lead for lead in snap.leads if lead.held]
    whole = f"{len(held)} of {len(snap.leads)} lead agent{'' if len(snap.leads) == 1 else 's'} on the board"
    brief = f"{len(held)} of {len(snap.leads)} on the board"
    label, room = ("statements  ", MUTED), w - len("statements  ")
    soonest = min((lead for lead in held if lead.left is not None), key=lambda lead: lead.left, default=None)
    if soonest is None:
        return [T(label, (whole if len(whole) <= room else brief, INK2))]
    when = f" in {age(soonest.left)}"
    for some, next_is in ((whole, "  next to expire "), (brief, "  next to expire "), (brief, "  next: ")):
        if len(some) + len(next_is) + cell_len(soonest.name) + len(when) <= room:
            return [T(label, (some, INK2), (next_is, MUTED), (soonest.name + when, INK2))]
    spare = room - len(brief) - len("  next: ") - len(when)          # what is left for the id
    if spare >= ID_MIN + 1:
        return [T(label, (brief, INK2), ("  next: ", MUTED),
                  (set_cell_size(soonest.name, spare - 1).rstrip() + "…" + when, INK2))]
    return [T(label, (brief, INK2))]


# ---- tailnet ---------------------------------------------------------------------------------------
RELAYS = ("derp", "peer")                # the paths that are relayed: by a relay server, by another device


def tailnet(snap: Snapshot, w: int, h: int) -> list:
    sc = snap.sidecar
    # Last known, not live: the grange could not reach its sidecar for this answer and handed on
    # what it read before (R5.26), or nothing fresh has been read since. No path below is one
    # in use now, so none is counted as one, and the health line says what happened. That is the
    # sidecar's own word (the source's, of its answer): it is not worked out from the peers.
    lost = sc.state == "no-socket" and not sc.stale   # the grange says so now, not some rounds ago
    last_known = lost or sc.stale
    # A peer the grange has discovered and the sidecar does not list has no device behind it:
    # only the online hint of the last discovery. No path of it is known, so it is not counted
    # among the paths, and it says nothing of how fresh the sidecar's own answer is.
    known = [p for p in snap.peers if p.tailnet is not None and not p.tailnet.hint_only
             and (last_known or not p.tailnet.stale)]
    online = [p for p in known if p.tailnet.online]
    direct = sum(1 for p in online if p.tailnet.path == "direct")
    derp = sum(1 for p in online if p.tailnet.path in RELAYS)
    idle = len(online) - direct - derp
    offline = sum(1 for p in known if p.tailnet.online is False)
    right = T(mark("good" if not derp else "none"), (f"{direct} direct", INK), (f" · {derp} relayed", MUTED))
    if not snap.has_tailnet:                          # nobody can vouch for a path: none is counted
        right = T(mark("crit" if snap.refusing else "none"), ("not known", INK))
    elif last_known:
        right = T(mark("crit" if lost else "none"), ("last known", INK))
    out = [_title("tailnet", right, w)]
    h -= 1
    if not snap.has_tailnet:
        out.append(T(("  your grange is not running: it answers 503 to this too" if snap.refusing else
                      "  this grange has not answered GET /v1/tailnet", MUTED)))
        out.append(T(("  paths, round trips and handshakes are your sidecar's, and reach", MUTED)))
        out.append(T(("  the viewer through the grange and no other way", MUTED)))
        return out
    n = direct + derp
    pw = max(4, min(w - 30, max(n, 1) * 3))
    peers_bar = stacked([(direct, DIRECT), (derp, RELAYED)], pw) if n else Text("─" * pw, style=AXIS)
    extra = "".join(f"  · {count} {word}" for count, word in ((offline, "offline"), (idle, "idle")) if count)
    extra += "  · last known" if last_known else ""
    out.append(T(("peers  ", MUTED), peers_bar, ("  ", ""), ("■", DIRECT), (" direct  ", INK2),
                 ("■", RELAYED), (" relayed", INK2), (extra, MUTED)))
    pb = sc.path_bytes
    if pb:
        tb = (pb.get("direct", 0) + pb.get("derp", 0)) or 1
        out.append(T(("bytes  ", MUTED), stacked([(pb.get("direct", 0), DIRECT), (pb.get("derp", 0), RELAYED)], pw),
                     (f"  {pb.get('direct', 0) / tb:.0%} direct · {pb.get('derp', 0) / tb:.0%} relayed", INK2),
                     ("  since start", MUTED)))
    else:
        out.append(T(("bytes  ", MUTED), ("by path: not available from this sidecar", MUTED)))
    # by round trip and then by name, and by nothing else: a path is None where none is in use
    rtts = sorted(((p.tailnet.rtt_ms, _label(p), p.tailnet.path) for p in online if p.tailnet.rtt_ms is not None),
                  key=lambda r: r[:2])
    relayed = [f"{name} {v:.0f} ms" for v, name, path in rtts if path in RELAYS]    # not one with no path in use
    home = (f"'{sc.home_derp}'" + (f" {sc.derp_ms:.0f} ms" if sc.derp_ms is not None else "")) if sc.home_derp else "not known"
    out.append(T(("relay  ", MUTED), ("home DERP ", MUTED), (home, INK2),
                 ("   relayed then " if last_known else "   relayed now ", MUTED),
                 (", ".join(relayed) if relayed else "nobody", INK2)))
    if h >= 11:
        out.append(Text(""))
    if rtts:
        aw = max(10, w - 9)
        lo, hi = math.log10(0.5), math.log10(300)

        def x_of(v):
            return int((math.log10(min(300, max(0.5, v))) - lo) / (hi - lo) * (aw - 1))
        line = [Text(" ") for _ in range(aw)]
        for v, _name, path in rtts:
            line[x_of(v)] = Text("│", style=DIRECT if path == "direct" else RELAYED if path in RELAYS else MUTED)
        out.append(T(("rtt    ", MUTED), "  ", *line))
        out.append(T(("       ", MUTED), "  ", ("─" * aw, AXIS)))
        ticks = [(x_of(v), T((lab, MUTED))) for v, lab in ((1, "1 ms"), (3, "3"), (10, "10"), (30, "30"),
                                                           (100, "100"), (300, "300"))]
        out.append(T("         ", place(ticks, aw, 1)[0]))
        med = statistics.median(v for v, _, _ in rtts)
        slow = rtts[-1]
        out.append(T(("       min ", MUTED), (f"{rtts[0][0]:.1f}", INK2), (" · median ", MUTED),
                     (f"{med:.1f}", INK2), (" · max ", MUTED), (f"{slow[0]:.0f} ms ", INK2),
                     (slow[1] + {"derp": " via DERP", "peer": " via a peer relay"}.get(slow[2], ""), INK)))
    else:
        out.append(T(("rtt    ", MUTED), ("no round trips measured yet", MUTED)))
    moved = [e for e in snap.events if e.kind == "path" and e.age <= 300][-3:]
    # a path event is told when a path goes to direct or leaves it: by which relay is in its note
    changes = " · ".join(f"{e.peer} {'→ relayed' if not e.ok else '→ direct'} {age(e.age)} ago" for e in reversed(moved))
    out.append(T(("moved  ", MUTED), (changes or "no path changes in 5 min", INK2 if changes else MUTED)))
    if sc.state == "unknown":
        out.append(T(("health ", MUTED), mark("none"), ("tailscaled could not be asked", MUTED)))
    elif lost:                                        # its last warnings, or none, say nothing of now
        since = f" for {age(sc.since)}" if sc.since is not None else ""
        out.append(T(("health ", MUTED), mark("crit"),
                     (f"your grange can't reach tailscaled{since}: the above is what it last read", INK2)))
    elif last_known:
        out.append(T(("health ", MUTED), mark("none"), ("not read lately: the above is what it last said", MUTED)))
    else:
        out.append(T(("health ", MUTED), mark("warn" if sc.health else "good"),
                     (", ".join(sc.health) if sc.health else "no warnings from tailscaled", INK2)))
    return out


# ---- the widget ------------------------------------------------------------------------------------
class Panel(Drawn):
    """Draws one panel function, `lines(w, h) -> [Text]`, clipped to its size."""

    def __init__(self, lines: Callable[[int, int], list], **kw):
        super().__init__(self.fitted, **kw)
        self.lines = lines

    def fitted(self, w: int, h: int) -> Text:
        if w < 10 or h < 2:
            return Text("")
        return Text("\n").join(clip(t, w) for t in self.lines(w, h)[:h])
