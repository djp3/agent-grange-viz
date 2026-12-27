# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""
The demo source: `python main.py --demo` draws the whole Stack on made-up data, so every row
can be seen without a team to watch. It plays demosim.py's simulation and maps what one grange
of agent-grange 1.3.0 could tell a viewer onto model.Snapshot, as GET /v1/mesh, GET /v1/agents
and GET /v1/tailnet would.

It passes on only what a real grange could know, of itself and of its sidecar: the Sim's links,
entries, forget map, lead agents, counters and events. It never reads sim.team or
sim.team_leads, the truth about every grange and every lead agent, so a closed lid shows as
timeouts, a stale image as 503s and a lead agent that stopped as a statement running out, not
as their cause.

The news comes the way the live source gets it: whenever the board's cursor has moved, the
board (each lead agent this grange holds a statement of, with its agents) is compared with the
one before (board.py). Why a lead agent went off the board is told as the live source tells
it, by how long its statement had left: one that had run out expired, and one that had time
left was dropped because its key was replaced, or removed. That happens as the simulation
plays, so a demo started 100 s into the loop already has 100 s of news.

A lead agent whose key was removed is passed on nowhere, as the live source has it: it is not
among the lead agents, and it is taken out of the digest of the gossip message shown (R4.23).

    source = DemoSource()          # 100 s into the loop, so there is history to draw
    source.start()                 # from now on it moves with the wall clock
    source.snapshot()              # cheap; advances the simulation by the time gone by
    source.paused = True           # hold it
    source.speed = 4               # 1 or 4
    source.next_moment()           # jump to the next scripted moment
    source.advance(30)             # move it by hand (tests, headless frames)
    source.watch("alice-web")      # Snapshot.raw is that lead agent's gossip message from now on
    source.choose("default")       # taken, and nothing to do: the demo's grange carries one group

Nothing runs in the background: the simulation moves inside snapshot(), by the wall-clock
time since the last call times the speed. Until start(), and after stop(), it moves only
when advance() or next_moment() say so.
"""
from __future__ import annotations

import math
import threading
import time
from collections import deque
from typing import Callable, Optional

from board import Watch
from demosim import DISCOVERY_S, FORGET_S, LOOP, ME, PROTO, START, Ev, Link, Sim
from fmt import json_text
from grangeapi import without_removed
from model import (DEFAULT_PORT, Agent, Event, Gone, Gossip, Lead, Me, Peer, Raw, Report, Sidecar, Snapshot,
                   Tailnet)

KEPT = ("join", "restart", "readmit", "expire", "leave", "path", "refused", "sidecar", "mark")
WINDOW = 300.0                   # how far back Snapshot.events reach
BACK_S = 60.0                    # how long a restart, readmit or join counts as "lately"
MAX_STEP = 5.0                   # the most wall-clock time one snapshot() makes up for
BACK = ("restart", "readmit", "join")
REFILL_S = 5.0                   # after this grange restarts, the board refilling is not news
EXPIRY_SLACK_S = 5.0             # a statement that left the board this close to its time expired
KEY_CHARS, SIGNATURE_CHARS = 1752, 3228     # an ML-DSA-44 key of 1312 bytes and a signature of 2420, in
                                            # base64 (R4.11): what is made up here is as long as the real thing
SUPERUSER_KEY_HASH = "sha256:" + "0123456789abcdef" * 4      # of nobody's key: the sixteen digits, four times


def _age(seconds: float) -> str:
    s = max(0, int(seconds))
    if s < 60:
        return f"{s}s"
    return f"{s // 60}m{s % 60:02d}" if s < 3600 else f"{s // 3600}h{(s % 3600) // 60:02d}"


def _made_up(says: str, chars: int, end: str) -> str:
    """A key or a signature that nobody made: base64 of the length a real one has, which says
    what it stands for and then `demo` over and over, and ends as base64 of that many bytes
    must (`end`: its last four characters). A lead agent id's hyphens are written as slashes,
    since base64 has no hyphen."""
    start = says.replace("-", "/") + "/"
    room = chars - len(start) - len(end)
    return start + ("demo" * (room // 4 + 1))[-room:] + end


def message(sim: Sim, lead: str) -> dict:
    """The gossip message the simulation's grange would answer for one lead agent (GET
    /v1/mesh/gossip, R5.36): what it puts on every message of its group, its whole list of
    granges with its own entry first, its whole digest of lead agents, and that lead agent's
    key entry and statement, each whole. One list or both are empty when it holds less. A
    removal is in the digest like any entry, and as a key entry it has null for the key
    (R4.23). Made up like the rest: the same numbers the Stack draws, and keys and signatures
    nobody made."""
    me = sim.me
    granges = {me.gid: [me.incarnation, me.counter, False]}
    for gid, entry in sorted(sim.entries.items()):
        granges[gid] = [entry.incarnation, entry.counter, False]
    group, keys, statements = me.groups[0], [], []
    known = sim.leads.get(lead)
    if known is not None:
        serial, said = known.key_serial, known.held
        key = None if known.removed else "ml-dsa-44:" + _made_up(f"made/up/key/{serial}/of/{lead}", KEY_CHARS, "AA==")
        keys.append({"signed": {"format_version": 1, "group": group, "lead_agent": lead, "key_serial": serial,
                                "public_key": key},
                     "sig": _made_up(f"made/up/signature/of/the/super/user/on/key/{serial}/of/{lead}",
                                     SIGNATURE_CHARS, "AAA=")})
        if said is not None:
            statements.append({"signed": {"format_version": 1, "group": group, "lead_agent": lead,
                                          "key_serial": said.key_serial, "statement_serial": said.serial,
                                          "expires_at": sim.wall_ms(said.expires),
                                          "agents": [{"github_account": account, "agent_name": name, "state": state}
                                                     for account, name, state in said.agents]},
                               "sig": _made_up(f"made/up/signature/of/{lead}/on/statement/{said.serial}",
                                               SIGNATURE_CHARS, "AAA=")})
    return {"proto": PROTO, "group": {
        "name": group, "group_superuser_public_key_hash": SUPERUSER_KEY_HASH, "sending_grange": me.gid,
        "granges": granges,
        "lead_agent_digest": {lid: [k.key_serial, k.statement_serial] for lid, k in sorted(sim.leads.items())},
        "key_entries": keys, "lead_agent_statements": statements}}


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
        self._back: dict = {}                    # peer -> its last restart, readmit or join
        self._failed_refresh: set = set()        # discovery refreshes the sidecar did not answer
        self._watch = Watch()                    # what the lead agents say, one board against the next
        self._looked: Optional[tuple] = None     # (incarnation, cursor) of the board last compared
        self._until: dict = {}                   # lead agent id -> when the statement last seen of it expires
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

    def watch(self, lead: Optional[str]) -> None:
        """Whose gossip message `Snapshot.raw` is to be, by lead agent id; None for nobody's."""
        with self._lock:
            self._watched = lead

    def choose(self, group: Optional[str]) -> None:
        """Which of the grange's groups the Snapshots are to be of. The demo's grange carries
        one, so there is nothing to choose between: every Snapshot is of that one."""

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
        if ev.kind in BACK:
            self._back[ev.peer] = ev
        elif ev.kind == "discover" and not ev.ok:
            self._failed_refresh.add(math.floor(ev.t / DISCOVERY_S) * DISCOVERY_S)
        if ev.kind == "restart" and ev.peer == ME:   # the board started over: nobody went off it
            self._watch.forget()
            self._quiet_until = ev.t + REFILL_S
        self._look()

    def _look(self) -> None:
        """What a viewer that long-polls GET /v1/agents with a wait of a second would be handed:
        the board, compared with the last one whenever its cursor has moved, and the time each
        statement expires, which a lead agent that signs again moves without moving the cursor
        (R5.6). While nothing answers, nothing is."""
        sim, me = self.sim, self.sim.me
        if sim.down:
            return
        board = {lid: known.held for lid, known in sim.leads.items() if known.held is not None}
        at = (me.incarnation, me.cursor)
        if at != self._looked:
            self._looked = at
            # A statement leaves the board when it expires, or when a newer key entry for its
            # lead agent is taken (R5.6). Which it was is told by the time it had left, and a
            # newer entry is another key or a removal (R4.23)
            removed = {lid for lid, known in sim.leads.items() if known.removed}
            why = {lid: ("its statement expired" if until <= sim.now + EXPIRY_SLACK_S else
                         "its key was removed" if lid in removed else "its key was replaced")
                   for lid, until in self._until.items() if lid not in board}
            self._watch.take({lid: [Agent(name, state, account) for account, name, state in said.agents]
                              for lid, said in board.items()}, sim.now, quiet=sim.now < self._quiet_until, why=why)
        self._until = {lid: said.expires for lid, said in board.items()}

    # ---------------------------------------------------------------- the mapping
    def _build(self) -> Snapshot:
        sim, me, now = self.sim, self.sim.me, self.sim.now
        down = sim.down
        since = None if me.sidecar_since is None else now - me.sidecar_since
        at = me.sidecar_since if down else now       # what the grange last said stops where it stopped answering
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
            me=self._me(at), sidecar=self._sidecar(since),
            peers=[self._peer(link, at) for link in sim.links.values()],
            events=events, strangers=list(strangers.values()),
            leads=self._leads(at), news=self._watch.news(at),
            watched=None if self._watch.since is None else at - self._watch.since,
            reachable=not down, unreachable_for=since if down else None, ever_reached=True,
            has_mesh=True, has_tailnet=True, demo=True, port=DEFAULT_PORT,
            loop=f"{_age(now % LOOP)} into the loop")
        if self._watched and not down and not snap.refusing:
            said = message(sim, self._watched)
            left_out = without_removed(said, {lid: k.key_serial for lid, k in sim.leads.items() if k.removed})
            snap.raw = Raw(self._watched, "ok", json_text(said), 0.0, left_out=left_out)
        return snap

    def _me(self, at: float) -> Me:
        sim, me = self.sim, self.sim.me
        return Me(
            gid=me.gid, address=me.addr, group=me.groups[0], groups=tuple(me.groups),
            incarnation=me.incarnation, cursor=me.cursor, proto=PROTO, counter=me.counter,
            statements_put=me.statements_put, last_put_age=None if me.last_put is None else at - me.last_put,
            last_gossip_age=None if me.last_gossip is None else at - me.last_gossip,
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

    def _leads(self, at: float) -> list:
        """Every lead agent this grange remembers a key for, by id: the key's serial, the serial
        of the newest statement taken under it, and of the statement it holds how long it has
        left, what that is measured against, and its agents. One with a key and no statement
        is on no board (R5.33), and has none of the four. One whose key was removed is not
        among them (R4.23)."""
        leads = []
        for lid, known in sorted(self.sim.leads.items()):
            if known.removed:
                continue
            lead = Lead(name=lid, key_serial=known.key_serial, statement_serial=known.statement_serial)
            said = known.held
            if said is not None:
                lead.left = max(0.0, said.expires - at)
                lead.term = max(lead.left, said.expires - known.taken_at)    # what it had left when it came
                lead.agents = [Agent(name, state, account) for account, name, state in said.agents]
                lead.count = len(lead.agents)
            leads.append(lead)
        return leads

    def _measured_at(self, link: Link, at: float) -> float:
        """When the link's round trip was last taken: the last discovery refresh that worked."""
        tick = math.floor(at / DISCOVERY_S) * DISCOVERY_S
        while tick in self._failed_refresh and tick > link.discovered_at:
            tick -= DISCOVERY_S
        return max(tick, link.discovered_at)

    def _peer(self, link: Link, at: float) -> Peer:
        sim, me = self.sim, self.sim.me
        relayed = link.path == "derp"
        tailnet = Tailnet(
            online=link.hint, path=link.path if link.hint else None,
            endpoint="" if relayed else link.cur_addr, relay=me.home_derp if relayed else "",
            rtt_ms=link.latency_ms, rtt_age=at - self._measured_at(link, at),
            handshake_age=at - link.handshake_at, tx=link.tx, rx=link.rx,
            stale=me.sidecar in ("no-socket", "logged-out"))

        gossip = Gossip(                         # the grange's own ledger for the address (R5.22)
            role=link.role, failed=link.failed,
            last_ok_age=None if link.last_ok is None else at - link.last_ok,
            last_fail_age=None if link.last_fail is None else at - link.last_fail,
            last_status=link.last_fail_status, last_note=link.last_error, fails=link.fails,
            sent=dict(link.sent), recv=dict(link.recv), bytes_out=link.bytes_out, bytes_in=link.bytes_in)

        report = gone = None
        entry = sim.entries.get(link.gid) if link.gid else None
        if entry is not None:
            report = Report(seen_age=at - entry.seen_at, counter=entry.counter,
                            incarnation=entry.incarnation, held_for=at - entry.first_at)
        elif link.gid and link.gid in sim.forget:
            _, when, why = sim.forget[link.gid]
            gone = Gone(kind=why, age=at - when, forget_left=max(0.0, FORGET_S - (at - when)))

        back = self._back.get(link.gid) if link.gid else None
        lately = back is not None and at - back.t <= BACK_S
        return Peer(
            key=link.addr, name=link.gid or link.hostname.removeprefix("grange-"),
            address=link.addr, hostname=link.hostname, bound=link.gid is not None, carries=link.carries,
            tailnet=tailnet, gossip=gossip, report=report, gone=gone,
            back_kind=back.kind if lately else "", back_age=at - back.t if lately else None)
