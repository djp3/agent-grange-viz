# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""
The demo source: `python main.py --demo` draws the whole Stack on made-up data, so every row
can be seen without a team to watch. It plays demosim.py's simulation and maps what one grange
could tell a viewer onto model.Snapshot, as GET /v1/mesh and GET /v1/tailnet would.

It passes on only what a real grange could know, of itself and of its sidecar: the Sim's links,
records, forget map, counters and events. It never reads sim.team, the truth about every
grange, so a closed lid shows as timeouts and a stale image as 503s, not as their cause.

The farm news comes the way the live source gets it: whenever the board's cursor has moved,
the board (this grange's agents and those in each record held) is compared with the one
before (farms.py). That happens as the simulation plays, so a demo started 100 s into the
loop already has 100 s of news.

    source = DemoSource()          # 100 s into the loop, so there is history to draw
    source.start()                 # from now on it moves with the wall clock
    source.snapshot()              # cheap; advances the simulation by the time gone by
    source.paused = True           # hold it
    source.speed = 4               # 1 or 4
    source.next_moment()           # jump to the next scripted moment
    source.advance(30)             # move it by hand (tests, headless frames)

Nothing runs in the background: the simulation moves inside snapshot(), by the wall-clock
time since the last call times the speed. Until start(), and after stop(), it moves only
when advance() or next_moment() say so.
"""
from __future__ import annotations

import math
import re
import threading
import time
from collections import deque
from typing import Callable, Optional

from demosim import DISCOVERY_S, FORGET_S, LOOP, ME, START, Ev, Link, Sim
from farms import Watch
from fmt import json_text
from model import (DEFAULT_PORT, Agent, Event, Gone, Gossip, Me, Peer, Raw, Record, Sidecar,
                   Snapshot, Tailnet)

KEPT = ("join", "restart", "readmit", "expire", "leave", "path", "refused", "sidecar", "mark")
WINDOW = 300.0                   # how far back Snapshot.events reach
BACK_S = 60.0                    # how long a restart, readmit or join counts as "lately"
MAX_STEP = 5.0                   # the most wall-clock time one snapshot() makes up for
FAILED = ("push-out", "repair-out", "probe", "mark")
BACK = ("restart", "readmit", "join")
REFILL_S = 5.0                   # after this grange restarts, the board refilling is not news
WHY = {"leave": "left", "expire": "expired", "join": "first record", "readmit": "back on the board",
       "restart": "back after a restart"}
GROUP = re.compile(r"group '([^']+)'")


def _age(seconds: float) -> str:
    s = max(0, int(seconds))
    if s < 60:
        return f"{s}s"
    return f"{s // 60}m{s % 60:02d}" if s < 3600 else f"{s // 3600}h{(s % 3600) // 60:02d}"


def message(snap: Snapshot, gid: str) -> dict:
    """The gossip message a grange holding this picture would answer for one grange (GET
    /v1/mesh/gossip): its header, a digest entry for itself and for each grange whose record it
    holds, and that one grange's record with its agents, or none when it holds no record for
    it. Made up like the rest: the same numbers the Stack draws, and nobody's key."""
    me = snap.me
    held = {me.gid: (me.incarnation, me.counter, me.rev, me.farm_age, me.farm_stale)}
    for p in snap.peers:
        if p.bound and p.record is not None and p.record.rev is not None:
            held[p.name] = (p.record.incarnation, p.record.counter, p.record.rev, p.record.farm_age, p.record.farm_stale)
    digest = {g: [inc, counter, rev, None if farm is None else round(farm, 1)]
              for g, (inc, counter, rev, farm, _stale) in held.items()}
    head = {"proto": 2, "group": me.group or "default"}
    records = []
    if gid in held:
        inc, counter, rev, _farm, stale = held[gid]
        records.append({**head, "grange": gid, "incarnation": inc, "counter": counter, "rev": rev,
                        "farm_age_s": digest[gid][3], "farm_stale": stale, "leaving": False, "key": None,
                        "agents": [{"owner": gid, "name": a.name, "state": a.state} for a in snap.farms.get(gid) or ()]})
    return {**head, "superuser_public_key_hash": None, "from": me.gid, "digest": digest, "records": records}


class DemoSource:
    def __init__(self, start: float = START, seed: int = 7, clock: Callable[[], float] = time.monotonic):
        self.sim = Sim(seed)
        self.speed = 1
        self._paused = False
        self._clock = clock
        self._running = False
        self._last = clock()
        self._lock = threading.Lock()
        # what a viewer would have kept from the events it was sent
        self._events: deque = deque()            # the KEPT kinds, oldest first
        self._failure: dict = {}                 # peer -> its last failed exchange
        self._gone: dict = {}                    # peer -> its last leave or expire
        self._back: dict = {}                    # peer -> its last restart, readmit or join
        self._group: dict = {}                   # peer -> the group its refusals named
        self._failed_refresh: set = set()        # discovery refreshes the sidecar did not answer
        self._farms = Watch()                    # what the farms say, one board against the next
        self._looked: Optional[tuple] = None     # (incarnation, cursor) of the board last compared
        self._quiet_until = -1.0                 # the board is refilling until then
        self._watched: Optional[str] = None      # whose gossip message a pane is showing
        self.sim.listeners.append(self._heard)
        self.sim.advance(float(start))

    # ---------------------------------------------------------------- the Source
    def start(self) -> None:
        with self._lock:
            self._running = True
            self._last = self._clock()

    def stop(self) -> None:
        with self._lock:
            self._running = False

    def watch(self, gid: Optional[str]) -> None:
        with self._lock:
            self._watched = gid

    def snapshot(self) -> Snapshot:
        with self._lock:
            self._catch_up()
            return self._build()

    # ---------------------------------------------------------------- the demo's controls
    @property
    def paused(self) -> bool:
        return self._paused

    @paused.setter
    def paused(self, value: bool) -> None:
        with self._lock:
            self._catch_up()                     # what ran before the switch still counts
            self._paused = bool(value)

    def next_moment(self) -> None:
        """Jump to just before the next scripted moment."""
        with self._lock:
            self.sim.advance(self.sim.now + self.sim.next_scenario())
            self._last = self._clock()

    def advance(self, seconds: float) -> None:
        with self._lock:
            self.sim.advance(self.sim.now + max(0.0, seconds))
            self._last = self._clock()

    def _catch_up(self) -> None:
        now = self._clock()
        gone, self._last = now - self._last, now
        if self._running and not self._paused and gone > 0:
            self.sim.advance(self.sim.now + min(gone, MAX_STEP) * self.speed)

    # ---------------------------------------------------------------- what the viewer heard
    def _heard(self, ev: Ev) -> None:
        if ev.kind in KEPT:
            self._events.append(ev)
        if not ev.ok and ev.kind in FAILED:
            self._failure[ev.peer] = ev
        if ev.kind in ("leave", "expire"):
            self._gone[ev.peer] = ev
        elif ev.kind in BACK:
            self._back[ev.peer] = ev
        elif ev.kind == "discover" and not ev.ok:
            self._failed_refresh.add(math.floor(ev.t / DISCOVERY_S) * DISCOVERY_S)
        found = GROUP.search(ev.note)
        if found and (ev.kind == "refused" or not ev.ok):
            self._group[ev.peer] = found.group(1)
        if ev.kind == "restart" and ev.peer == ME:   # the board started over: its agents did not end
            self._farms.forget()
            self._quiet_until = ev.t + REFILL_S
        self._look()

    def _look(self) -> None:
        """Compare the board with the last one looked at, when its cursor has moved: what a
        viewer long-polling GET /v1/agents would be handed. While nothing answers, nothing is."""
        sim, me = self.sim, self.sim.me
        at = (me.incarnation, me.cursor)
        if sim.down or at == self._looked:
            return
        self._looked = at
        board = {me.gid: me.roster, **{gid: rec.roster for gid, rec in sim.records.items()}}
        why = {gid: WHY[ev.kind] for index in (self._back, self._gone) for gid, ev in index.items()
               if (gid in board) == (index is self._back) and sim.now - ev.t < 1.0}    # said as it happened
        self._farms.take({gid: [Agent(name, state) for name, state in roster] for gid, roster in board.items()},
                         sim.now, quiet=sim.now < self._quiet_until, why=why)

    def _latest(self, index: dict, link: Link) -> Optional[Ev]:
        """The newest indexed event filed under the link's id or its address."""
        hits = [index[k] for k in (link.gid, link.addr) if k and k in index]
        return max(hits, key=lambda e: e.t) if hits else None

    # ---------------------------------------------------------------- the mapping
    def _build(self) -> Snapshot:
        sim, me, now = self.sim, self.sim.me, self.sim.now
        down = sim.down
        since = None if me.sidecar_since is None else now - me.sidecar_since
        while self._events and now - self._events[0].t > WINDOW:
            self._events.popleft()
        self._look()

        known = set()
        for link in sim.links.values():
            known |= {link.gid, link.hostname.removeprefix("grange-"), link.addr, link.ip}
        events, strangers = [], {}
        for ev in self._events:
            event = Event(now - ev.t, ev.kind, ev.peer, ev.ok, ev.status, ev.note)
            events.append(event)
            if ev.kind == "refused" and ev.peer not in known:
                strangers.pop(ev.peer, None)     # the latest from each source, oldest source first
                strangers[ev.peer] = event

        snap = Snapshot(
            me=self._me(), sidecar=self._sidecar(since),
            peers=[self._peer(link) for link in sim.links.values()],
            events=events, strangers=list(strangers.values()),
            farms=self._farms.board(), farm_news=self._farms.news(now),
            farm_watched=None if self._farms.since is None else now - self._farms.since,
            reachable=not down, unreachable_for=since if down else None, ever_reached=True,
            has_mesh=True, has_tailnet=True, demo=True, port=DEFAULT_PORT,
            loop=f"{_age(now % LOOP)} into the loop")
        if self._watched and not down and not snap.refusing:
            snap.raw = Raw(self._watched, "ok", json_text(message(snap, self._watched)), 0.0)
        return snap

    def _me(self) -> Me:
        sim, me, now = self.sim, self.sim.me, self.sim.now
        return Me(
            gid=me.gid, address=me.addr, group="default", incarnation=me.incarnation, cursor=me.cursor,
            rev=me.rev, counter=me.counter, farm_age=now - me.last_farm, farm_stale=me.farm_stale,
            agents=me.agents, farm_pushes=me.farm_pushes,
            last_gossip_age=None if me.last_gossip is None else now - me.last_gossip,
            rejected=dict(me.rejected), sent=dict(me.sent),
            peers_discovered=len(sim.links), peers_live=len(sim.live_addrs()),
            neighbours=len(sim.neighbours), longpolls=me.longpolls, duplicate_id=me.duplicate_id,
            image_stale=me.built != me.tag_commit, built=me.built, tag_commit=me.tag_commit,
            fresh_polls=me.fresh_polls, fresh_unchanged=me.fresh_unchanged,
            fresh_summary="tag unchanged (304, free)" if me.fresh_polls else "verified at startup")

    def _sidecar(self, since: Optional[float]) -> Sidecar:
        me = self.sim.me
        state = "unknown" if me.sidecar == "down" else me.sidecar     # down: nothing can be asked
        backend = {"logged-out": "NeedsLogin", "down": ""}.get(me.sidecar, "Running")
        return Sidecar(state=state, since=since, health=tuple(me.health), backend=backend,
                       home_derp=me.home_derp, home_region=999,       # no grange measures the way to its relay
                       path_bytes=dict(self.sim.path_bytes))

    def _measured_at(self, link: Link) -> float:
        """When the link's round trip was last taken: the last discovery refresh that worked."""
        tick = math.floor(self.sim.now / DISCOVERY_S) * DISCOVERY_S
        while tick in self._failed_refresh and tick > link.discovered_at:
            tick -= DISCOVERY_S
        return max(tick, link.discovered_at)

    def _peer(self, link: Link) -> Peer:
        sim, me, now = self.sim, self.sim.me, self.sim.now
        relayed = link.path == "derp"
        tailnet = Tailnet(
            online=link.hint, path=link.path if link.hint else None,
            endpoint="" if relayed else link.cur_addr, relay=me.home_derp if relayed else "",
            rtt_ms=link.latency_ms, rtt_age=now - self._measured_at(link),
            handshake_age=now - link.handshake_at, tx=link.tx, rx=link.rx,
            stale=me.sidecar in ("no-socket", "logged-out"))

        status, note = None, ""
        if link.last_fail is not None:
            if link.last_ok is None or link.last_fail >= link.last_ok:
                status = link.last_status        # the mark wrote it last
            else:
                failure = self._latest(self._failure, link)
                status = failure.status if failure is not None else None
            group = next((self._group[k] for k in (link.gid, link.addr) if k and k in self._group), None)
            note = {None: "", 409: f"group '{group}'" if group else "another group or protocol",
                    503: "image out of date", 403: "not a tagged grange"}.get(status, "")
        gossip = Gossip(
            role=link.role, failed=link.failed,
            last_ok_age=None if link.last_ok is None else now - link.last_ok,
            last_fail_age=None if link.last_fail is None else now - link.last_fail,
            last_status=status, last_note=note, fails=link.fails,
            sent=dict(link.sent), recv=dict(link.recv), bytes_out=link.bytes_out, bytes_in=link.bytes_in)

        record = gone = None
        rec = sim.records.get(link.gid) if link.gid else None
        if rec is not None:
            record = Record(seen_age=now - rec.seen_at, farm_age=sim.farm_age(link.gid),
                            farm_stale=rec.farm_stale, agents=rec.agents, rev=rec.rev,
                            counter=rec.counter, incarnation=rec.incarnation, held_for=now - rec.first_at)
        elif link.gid and link.gid in sim.forget:
            went = now - sim.forget[link.gid][1]
            last = self._gone.get(link.gid)
            gone = Gone(kind="left" if last is not None and last.kind == "leave" else "expired",
                        age=went, forget_left=max(0.0, FORGET_S - went))

        back = self._back.get(link.gid) if link.gid else None
        lately = back is not None and now - back.t <= BACK_S
        return Peer(
            key=link.addr, name=link.gid or link.hostname.removeprefix("grange-"),
            address=link.addr, hostname=link.hostname, bound=link.gid is not None,
            tailnet=tailnet, gossip=gossip, record=record, gone=gone,
            back_kind=back.kind if lately else "", back_age=now - back.t if lately else None)
