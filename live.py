# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""
The live source: Snapshots of a real grange, read from its API and from nowhere else
(grangeapi.py): on 127.0.0.1:<port>, or at the address it is given. The grange is one of
agent-grange 1.5.0, which speaks `proto` 5; no older shape is read. Such a grange answers
over an encrypted connection alone, and signed calls only. It is held to the fingerprint a
person confirmed for its address (`held`, grange_tls.py), and every call is signed with the
key the viewer was given (signing.py). What answers there and is not that grange, or cannot
be asked for want of a key, is sent nothing, which is a state of its own with what was seen
of it (`Snapshot.unsent`); so is a grange that turns the calls away all the same, with the
reason it gives (`Snapshot.refusal`).

  GET /v1/agents, /health, /version   the board, the summary, the build
  GET /v1/mesh                        what the grange knows itself of one group: each discovered
                                      address, how its exchanges went, the entry held for it, the
                                      lead agents it remembers a key for, what was forgotten and
                                      what was refused
  GET /v1/tailnet                     what its Tailscale sidecar reports, relayed: the sidecar's
                                      state, its bytes by path, each grange device and its path
  POST /v1/tailnet/ping               one ping to one device, which the grange asks its sidecar for
  GET /v1/mesh/gossip                 one lead agent's gossip message, while a pane shows it

The sidecar is reached through the grange and no other way. Nothing is asked of Docker.

A grange may carry several groups, each a mesh of its own (R5.39). The board lists every one,
and a Snapshot is of one: the one chosen (`choose`), or the first by name. /v1/mesh is asked
for that group by name. The Snapshots go over to a group that was chosen once its mesh has
been read, which is asked for at once: none is of one group's board with nothing of its mesh.

A lead agent whose key its group's super user removed is in no Snapshot (R4.23). /v1/mesh
still lists it, with null for `public_key_hash`, because the removal is what the grange
remembers of it; the board holds no statement of it. It is not among the lead agents, its
entry is taken out of the digest of a gossip message that is shown, and the one word said of
it is why it went off the board, if it was on it.

A column is an address of /v1/mesh joined to its device in /v1/tailnet by `address`, the same
string in each; a device the grange has not discovered yet gets a column of its own. A grange
that answers 404 to one of those routes is asked again once a minute, and at once when it
restarts, and what it would have said is None in the Snapshot: "not known". Without /v1/mesh
the columns are the sidecar's devices alone.

How it reads:

  • /v1/agents is long-polled on the cursor with a wait of one second, not thirty: a change
    answers at once, and a statement signed again with the same agents, which moves no cursor
    (R5.6), is seen within the second;
  • /health every 2 s; /version once and again after the grange restarts; /v1/mesh with them;
  • /v1/tailnet every 2 s, on a thread of its own: the grange may wait up to two seconds on its
    sidecar before it answers (R5.26), and that must not hold up the board;
  • one ping a second, to the online devices in turn. A grange pings nobody unless asked
    (R5.27), so the round trips on the screen are there because this viewer is open.

What it works out for itself, having no history to ask for: a grange that comes onto this
grange's list of the group, or goes off it, between one answer of /v1/mesh and the next; a
path that changes between direct and relayed; a sidecar that changes state. Those are events,
kept five minutes. /v1/mesh shows an entry only once an exchange has bound its grange to an
address (R6.19), which may be long after the entry was taken. So a grange that appears is
told by when its entry was admitted, which the grange says (R5.23), and not by when it
appeared: one held since before this source was watching has not joined. The newest ping that
brought a pong is remembered here as well, whether
this viewer asked for it or read it in what the grange had kept: the grange keeps only the
last ping, answered or not.

What the lead agents say is worked out the same way. Every answer of /v1/agents is the whole
board, each lead agent's agents by name and state, so one answer is compared with the next
(board.py): an agent that started, one that ended, one whose state changed, a lead agent that
came onto the board or went off it. Only what changed while this source was reading is known.

A statement expires at a time its lead agent signed, in milliseconds since 1970 (R4.20). How
long it has left is that time held against this Mac's clock, which is the clock the grange
beside it goes by. What that is measured against is learned by watching: how long a statement
had left when it was first seen here. A lead agent signs again long before its statement
expires, so that is the statement's whole term from the second one seen onwards.

snapshot() only reads what the threads cached and works every age out as of now, so ages tick
between reads. When nothing answers, the last picture is kept and its ages stop where they
were: the view freezes and dims it.

When the image is out of date, every route answers 503 and the grange gossips with nobody
(R5.16). That is an answer, so the grange is reachable; but nothing keeps up what it said
before, and a report whose age stands still reads as live. So the Snapshot then holds none of
it, whichever route it came from: no report, no lead agent, no agent, no gossip, no count, no
device. It holds that the image is stale and for how long.

Words that were typed on another machine (a sidecar's hostname, what a refusal said) are one
line with no control character in it: grangeapi.py makes every answer so as it comes in. What
is made so here as well is so whoever hands the answers on.

The poll_*() methods each do one round and are what the threads loop on; tests call them
directly with a clock of their own.
"""
from __future__ import annotations

import re
import threading
import time
from collections import deque
from typing import Callable, Optional

from board import Watch
from fmt import one_line
from grangeapi import ApiError, GrangeApi, NotSent, Refused, Unreachable
from model import (DEFAULT_HOST, DEFAULT_PORT, EXPIRE_S, FORGET_S, GOSSIP_PORT, PROTO, RELEASE, ROLES, SIDECAR_STATES, Agent, Event, Gone,
                   Gossip, Lead, Me, Peer, Raw, Refusal, Report, Sidecar, Signing, Snapshot, Tailnet, Unsent)

EVENTS_S = 300.0                         # how long an event is kept
UNSENT_S = 5.0                           # how long until what answers is looked at again, while nothing is sent
                                         # to it: it shows the same until something is done about it
BACK_S = 60.0                            # how long a return counts as "lately"
EXPIRY_SLACK_S = 5.0                     # a statement that left the board this close to its time expired
CLOCKS_AGREE_S = 5.0                     # a grange's clock this close to this computer's is taken to be the
                                         # same: clocks are kept within a few seconds of the true time
                                         # (R4.21), and the time on an answer is in whole seconds and took a
                                         # moment to come, never as long as this
ADMITTED = {"first": "join", "restart": "restart", "readmit": "readmit"}     # how an entry came to be held
                                                                             # (R5.23), as an event's kind
CAME = {"join": "its first report", "restart": "it restarted", "readmit": "heard from again"}
CUT_SHORT_S = 10.0                       # how long the mesh is waited on to say what took the place of a key
                                         # whose statement went off the board before its time
SAME_S = 2.0                             # two readings of when an entry was admitted that are this close are of
                                         # one admission: each is the time of an answer less an age in it
PATH_SETTLE_S = 30.0                     # a sidecar this new to its state is still finding its direct paths
STATUS_OLD_S = 10.0                      # a daemon status the grange read this long ago is no picture of now:
                                         # while it is asked, a grange reads its sidecar every two seconds
HOSTNAME_PREFIX = "grange-"
PROTO_SAID = re.compile(r"proto (\d+), this grange speaks (\d+)")     # a 409's words (R5.11): the version that
                                                                    # was sent, then the refuser's own
REFUSAL_FRESH_S = 90.0                   # a refusal of theirs this recent says what they speak now: a grange on
                                         # another version is refused again at every probe, each 30 s
GRANGE_ID = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,54}[a-z0-9])?\Z")    # the rule for GRANGE_ID, which a lead agent
                                                                     # id follows too: a grange remembers no
                                                                     # key under any other, and answers 400
SIDECAR_SAYS = {"ok": "the sidecar is fine again",
                "no-control": "tailscaled can't reach the coordination server",
                "logged-out": "tailscaled is logged out",
                "no-socket": "the grange can't reach its sidecar",
                "unknown": "the sidecar's state is not known"}


def _name_of(hostname: str) -> str:
    return hostname[len(HOSTNAME_PREFIX):] if hostname.startswith(HOSTNAME_PREFIX) else hostname


def _plus(value, extra: float):
    """An age that has grown `extra` seconds since it was read; None stays None."""
    return None if value is None else float(value) + max(0.0, extra)


class Said:
    """One lead agent on the board: the statement the grange holds of it (GET /v1/agents)."""
    __slots__ = ("key_serial", "statement_serial", "expires_at", "agents")

    def __init__(self, lead: dict):
        self.key_serial = lead.get("key_serial")
        self.statement_serial = lead.get("statement_serial")
        at = lead.get("expires_at")
        self.expires_at = at if isinstance(at, (int, float)) and not isinstance(at, bool) else None
        # A name, a state and an account are words typed on somebody else's Mac, and they are
        # drawn on this one's terminal. Each is made one line with no control character in it
        # here, where it comes in, so no row is broken in two and no escape sequence reaches
        # the terminal.
        self.agents = tuple(Agent(one_line(a.get("agent_name") or "") or "?", one_line(a.get("state") or "") or "?",
                                  one_line(a.get("github_account") or ""))
                            for a in lead.get("agents") or () if isinstance(a, dict))


def removed_in(mesh: dict) -> dict:
    """The lead agents whose key was removed, in a /v1/mesh answer: id -> the removal's key
    serial. A removal is a row of `lead_agents` that has `public_key_hash` and null for it
    (R4.23). A row without the field is of a grange older than removals, and of a key."""
    return {la["lead_agent"]: la.get("key_serial") for la in mesh.get("lead_agents") or ()
            if isinstance(la, dict) and la.get("lead_agent")
            and "public_key_hash" in la and la["public_key_hash"] is None}


def _newer(serial, than) -> bool:
    """Whether the key entry with `serial` is a newer one than the entry with the serial `than`
    (R4.14). An entry whose serial is not a number is newer than none."""
    return isinstance(serial, int) and (not isinstance(than, int) or serial > than)


def boards(picture: dict) -> dict:
    """group -> {lead agent id -> Said}, for every group a /v1/agents answer lists, in its order."""
    out: dict = {}
    for g in picture.get("groups") or ():
        if not isinstance(g, dict) or not g.get("name"):
            continue
        out[g["name"]] = {la["lead_agent"]: Said(la) for la in g.get("lead_agents") or ()
                          if isinstance(la, dict) and la.get("lead_agent")}
    return out


def path_of(device: dict) -> Optional[str]:
    """How the sidecar reaches a device, from what its daemon lists of it (docs/openapi.yaml,
    Device). No path is in use unless the device is online and the daemon has a session with
    it. Then it is direct when the device has an endpoint, through another device when a peer
    relay is named, and through a relay server otherwise."""
    if not (device.get("online") and device.get("active", True)):
        return None
    if device.get("cur_addr"):
        return "direct"
    return "peer" if device.get("peer_relay") else "derp"


class LiveSource:
    def __init__(self, port: int = DEFAULT_PORT, *, host: str = DEFAULT_HOST, agents_wait: float = 1.0,
                 health_every: float = 2.0, probe_every: float = 60.0, tailnet_every: float = 2.0,
                 ping_every: float = 1.0, gossip_every: float = 1.0,
                 clock: Callable[[], float] = time.monotonic, wall: Callable[[], float] = time.time,
                 api: Optional[GrangeApi] = None, signer=None, held: str = ""):
        self.host, self.port = host, port
        self.signer = signer                         # what signs the calls (signing.Signer); None: there is
                                                     # no key, and no call is made
        # `held` is the fingerprint a person confirmed for this address and port, "" for none: the
        # grange is held to it at every connection, and without one nothing is sent (hold)
        self.api = api or GrangeApi(port, host, sign=signer.headers if signer is not None else None, held=held)
        self.agents_wait, self.health_every, self.probe_every = agents_wait, health_every, probe_every
        self.tailnet_every, self.ping_every, self.gossip_every = tailnet_every, ping_every, gossip_every
        self._clock = clock
        self._wall = wall                            # this computer's clock. A statement's expiry is held
        self._ahead = 0.0                            # against the grange's, which is this far ahead of it
                                                     # (behind: below 0) as its /health answers are stamped
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._key_tried = threading.Event()          # the key was opened, or could not be: until then no
                                                     # reader asks, so that none is held back for want of
                                                     # a moment's patience
        self._again = threading.Event()              # the round of the grange need wait no longer: something
                                                     # was done about what kept it from reading
        self._first_round = threading.Event()        # the round of the grange has been through once: until then
                                                     # no other reader asks, so that what is sent nothing, or
                                                     # turns the calls away, is met once and not by each of them
        self._threads: list = []
        now = clock()
        # the grange
        self._reachable = False
        self._ever = False
        self._lost_at: Optional[float] = now         # since when nothing answers
        self._was_lost = False                       # nothing answered at some point since the last picture
        self._frozen_at: Optional[float] = None      # since when the picture is not being refreshed
        self._picture: Optional[dict] = None
        self._picture_at = now
        self._boards: dict = {}                      # group -> {lead agent id -> Said}, of that picture
        self._group_wanted: Optional[str] = None     # the group chosen; None: the first by name
        self._cursor: Optional[int] = None
        self._incarnation: Optional[int] = None
        self._health: Optional[dict] = None
        self._health_at = now
        self._health_due = now
        self._version: Optional[dict] = None
        self._refusal: Optional[Refusal] = None      # it turns the viewer's calls away: why (R5.42)
        self._unsent: Optional[Unsent] = None        # nothing is sent to what answers there: why
        self._stale: Optional[dict] = None           # the 503 body while the image is out of date
        self._stale_at: Optional[float] = None       # since when, as far as this source saw
        self._void = False                           # the image was out of date, and the grange has not been
                                                     # read since: what it said before is handed on no more
        self._mesh: Optional[dict] = None
        self._mesh_at = now
        self._mesh_due = now                         # when a grange that answered 404 is asked again
        self._mesh_asked: Optional[str] = None       # the group it was last asked for: the one the Snapshots
                                                     # are of, while the grange carries it
        self._has_mesh = False
        self._api_note = ""
        # the sidecar, as the grange relays it
        self._tailnet: Optional[dict] = None
        self._tailnet_at = now
        self._tailnet_due = now
        self._has_tailnet = False
        self._pings: dict = {}                       # address -> (rtt ms, at): the newest pong heard of, from
                                                     # a ping asked for here or one the grange had kept
        self._ping_turn = 0
        self._side_state: Optional[str] = None       # the sidecar's state at the last read; None: never read
        self._epoch = 0                              # moves when the grange restarts, goes stale or runs again:
                                                     # an answer asked for before that is not the grange's of now
        self._paths: dict = {}                       # address -> the path last seen in use
        # one lead agent's gossip message, for as long as a pane shows it
        self._watched: Optional[str] = None          # whose, by lead agent id
        self._raw: Optional[tuple] = None            # (lead, state, text, at, note, left out): model.Raw, with when
        self._gossip_due = now                       # when a grange without the route is asked again,
        self._gossip_epoch = -1                      # and the epoch that wait belongs to
        self._wake = threading.Event()               # another id to watch is asked about at once
        # what it works out for itself
        self._listed: Optional[dict] = None          # id -> incarnation, for every id an entry was held for at
        self._listed_group: Optional[str] = None     # the last /v1/mesh answer, and the group that answer was
                                                     # of; None: none yet
        self._listed_from = now                      # since when that group's list has been read without a break
        self._events: deque = deque()                # (at, kind, peer, ok, status, note)
        self._baseline_until = now                   # appearances before this are not news
        self._watches: dict = {}                     # group -> board.Watch: what its lead agents say, one
                                                     # answer against the next
        self._terms: dict = {}                       # (group, lead agent id) -> (key serial, statement serial,
                                                     # how long that statement had left when first seen)
        self._cut_short: dict = {}                   # (group, lead agent id) -> (the key serial of a statement
                                                     # that went off the board before its time, when): the mesh
                                                     # of that group has yet to say what took that key's place

    # ------------------------------------------------------------------ model.Source
    def start(self) -> None:
        if self._threads:
            return
        self._stop.clear()
        for name, fn in (("grange-key", self._open_key), ("grange-api", self._api_loop),
                         ("grange-tailnet", self._tailnet_loop),
                         ("grange-ping", self._ping_loop), ("grange-gossip", self._gossip_loop)):
            t = threading.Thread(target=fn, name=name, daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self._again.set()
        self._threads = []

    def hold(self, held: str) -> None:
        """Hold the grange to another fingerprint from now on: the one a person has just
        confirmed, or none ("") once the one confirmed was forgotten. The next connection goes
        by it, and is made at once."""
        self.api.held = held
        self._again.set()

    def watch(self, lead: Optional[str]) -> None:
        """Whose gossip message `Snapshot.raw` is to be, by lead agent id, or None for nobody's. It
        is asked for once a second for as long as it is watched, which is while the pane that
        shows it is open, and never otherwise."""
        with self._lock:
            if lead == self._watched:
                return
            self._watched, self._raw = lead, None
        self._wake.set()

    def choose(self, group: Optional[str]) -> None:
        """Which of the grange's groups the Snapshots are to be of; None for the first by name.
        A group the grange does not carry is as good as None. The Snapshots are of it once its
        mesh has been read, which is asked for at once (`poll_group`)."""
        with self._lock:
            if group == self._group_wanted:
                return
            self._group_wanted = group
        self._wake.set()

    def _carried(self) -> list:
        """The groups this grange carries, in the board's order, which is by name (R5.5)."""
        return list(self._boards)

    def _target(self) -> Optional[str]:
        """The group to read: the one chosen while the grange carries it, else its first. None
        while no board has said which it carries."""
        carried = self._carried()
        if self._group_wanted in carried:
            return self._group_wanted
        return carried[0] if carried else None

    def _group(self) -> Optional[str]:
        """The group the Snapshots are of: the one /v1/mesh was last asked for, so that what a
        Snapshot holds of the mesh is of the same group as its board. Before any was asked,
        and once that one is no longer carried, it is the group to read."""
        return self._mesh_asked if self._mesh_asked in self._carried() else self._target()

    # ------------------------------------------------------------------ the threads
    def _open_key(self) -> None:
        """Open the key the calls are signed with, once, before any is made. It reads files and
        may wait on the system's store of secrets, so it has a thread of its own."""
        try:
            if self.signer is not None and self.signer.status.state == "unopened":
                self.signer.open()
        finally:
            self._key_tried.set()

    def _held(self, first: bool = False) -> bool:
        """Hold a reader until the key has been tried, and any but the round of the grange (`first`)
        until that has been through once. True when the source was stopped first."""
        for done in (self._key_tried,) if first else (self._key_tried, self._first_round):
            while not done.wait(0.1):
                if self._stop.is_set():
                    return True
        return self._stop.is_set()

    def _api_loop(self) -> None:
        if self._held(first=True):
            return
        while not self._stop.is_set():
            ok = self._guard(self.poll_api)
            self._first_round.set()
            if not ok:
                self._pause()                        # nothing answers, or 503, or nothing is sent: do not spin

    def _pause(self) -> None:
        """Wait before the grange is asked again, after a round that read nothing: a second, and
        UNSENT_S while nothing is sent to it, since what answers shows the same until something
        is done about it. No longer than until that is done: a fingerprint confirmed or
        forgotten (hold), or the key opened that there was none of."""
        with self._lock:
            unsent = self._unsent
        end = time.monotonic() + (1.0 if unsent is None else UNSENT_S)
        while not self._stop.is_set():
            left = end - time.monotonic()
            if left <= 0 or self._again.wait(min(left, 0.2)):
                break
            if (unsent is not None and unsent.kind == "unsigned" and self.signer is not None
                    and self.signer.status.state == "ready"):
                break
        self._again.clear()

    def _tailnet_loop(self) -> None:
        if self._held():
            return
        while not self._stop.is_set():
            self._guard(self.poll_tailnet)
            self._stop.wait(self.tailnet_every)

    def _ping_loop(self) -> None:
        if self._held():
            return
        while not self._stop.is_set():
            self._guard(self.poll_ping)
            self._stop.wait(self.ping_every)

    def _gossip_loop(self) -> None:
        if self._held():
            return
        while not self._stop.is_set():
            self._guard(self.poll_group)             # a group just chosen first: whose message, depends on it
            self._guard(self.poll_gossip)
            self._wake.wait(self.gossip_every)
            self._wake.clear()

    def _guard(self, fn) -> bool:
        try:
            return bool(fn())
        except Exception as e:                       # a reader thread must not die
            with self._lock:
                self._api_note = f"{fn.__name__}: {type(e).__name__}: {e}"
            return False

    # ------------------------------------------------------------------ one round of the grange
    def poll_api(self) -> bool:
        """One read of /v1/agents (held up to agents_wait when nothing changed), then /health,
        /version and /v1/mesh when they are due. False when nothing answered or the image is
        stale, so the loop can pause."""
        try:
            reply = self.api.agents(after=self._cursor, wait=self.agents_wait)
        except NotSent as e:
            self._not_sent(e)
            return False
        except Unreachable:
            self._lost()
            return False
        except Refused as e:
            self._turned_away(e)
            return False
        except ApiError as e:
            self._note(f"/v1/agents: {e}")
            return False
        if reply.stale:
            self._on_stale(reply.body)
            return False
        restarted = self._on_picture(reply.body)
        now = self._clock()
        try:
            if now >= self._health_due:
                self._health_due = now + self.health_every
                health = self.api.health()
                if health.stale:
                    self._on_stale(health.body)
                    return False
                with self._lock:
                    self._health, self._health_at = health.body, self._clock()
                    self._hear_clock(health.date)
            if self._version is None or restarted:
                version = self.api.version()
                if not version.stale:
                    with self._lock:
                        self._version = version.body
            with self._lock:
                group = self._target()
                due = self._has_mesh or now >= self._mesh_due or group != self._mesh_asked
            if due:
                self._read_mesh(group)
        except NotSent as e:
            self._not_sent(e)
            return False
        except Unreachable:
            self._lost()
            return False
        except Refused as e:
            self._turned_away(e)
            return False
        except ApiError as e:
            self._note(str(e))
        else:
            self._note("")
        return True

    def _read_mesh(self, group: Optional[str]) -> None:
        """One GET /v1/mesh, for the group to read. With its answer the Snapshots are of that
        group, whichever they were of before."""
        with self._lock:
            asked_in = self._epoch
        mesh = self.api.mesh(group)
        with self._lock:
            if self._epoch != asked_in or group != self._target():
                return                               # the grange has since restarted, gone stale or run again,
            now = self._clock()                      # or another group was chosen: not an answer to keep
            if group != self._mesh_asked:
                self._raw = None                     # the gossip message in hand is of the group shown until now
            self._mesh_asked = group
            self._has_mesh = mesh is not None and not mesh.stale and isinstance(mesh.body, dict)
            if self._has_mesh:
                self._on_mesh(mesh.body, group, now)
            else:                                    # it answered, and does not serve this: in a minute, then.
                self._mesh_due = now + self.probe_every      # Nothing answering is no such word

    def poll_group(self) -> bool:
        """Read the mesh of a group that was just chosen, so that the Snapshots go over to it at
        once: the round of the grange may be held a second on the board before it asks. False
        when nothing was asked: the group to read is the one shown, no mesh has been asked for
        yet, or the grange is not answering or not running."""
        with self._lock:
            group = self._target()
            if (group is None or self._mesh_asked is None or group == self._mesh_asked
                    or not self._reachable or self._stale is not None):
                return False
        try:
            self._read_mesh(group)
        except (Unreachable, NotSent, ApiError):     # the round of the grange asks again, and says what came of it
            return False
        return True

    def _note(self, text: str) -> None:
        with self._lock:
            self._api_note = text

    def _lost(self) -> None:
        with self._lock:
            self._gone(None)

    def _not_sent(self, why: NotSent) -> None:
        """Something answers there, and nothing was sent to it (grangeapi.NotSent). Nothing is
        read of it while that lasts, so the picture stops as it does when nothing answers, and
        what was seen of it is kept to be shown. Only the round of the grange looks again
        meanwhile, every UNSENT_S: each look is a handshake, and no more."""
        with self._lock:
            self._gone(None, Unsent(why.kind, why.shown, why.held, why.words))
            self._api_note = ""

    def _turned_away(self, refused: Refused) -> None:
        """The grange answered, to turn the call away (R5.46, R5.47). Nothing is read of it while
        it does, so the picture stops as it does when nothing answers, and why is kept to be
        shown. Only the round of the grange asks again while it lasts, once a second: each call
        that is turned away is one the grange counts."""
        with self._lock:
            # A grange looks at a signature only once its image is current (R5.46): one that was out
            # of date is so no longer. What it said before that is no more known to be true than it
            # was (_on_stale), and stays out of the Snapshots until the grange is read again.
            if self._stale is not None:
                self._stale, self._stale_at, self._void = None, None, True
            self._gone(Refusal(refused.status, refused.reason, refused.message,
                               refused.number("key_serial_remembered"), refused.number("signed_at"),
                               refused.number("grange_clock")))
            self._api_note = ""

    def _gone(self, refusal: Optional[Refusal], unsent: Optional[Unsent] = None) -> None:
        """Nothing is read of the grange from now: nothing answers, or it turns the calls away,
        or nothing is sent to what answers there."""
        now = self._clock()
        if self._reachable or self._lost_at is None:
            self._lost_at = now
        self._reachable = False
        self._was_lost = True
        self._refusal, self._unsent = refusal, unsent
        if self._frozen_at is None and self._picture is not None:
            self._frozen_at = now

    def _on_stale(self, body: dict) -> None:
        with self._lock:
            now = self._clock()
            self._reachable, self._ever, self._lost_at, self._refusal, self._unsent = True, True, None, None, None
            if self._stale is None:
                self._stale_at = now
                self._event(now, "refused", self._gid(), False, 503,
                            "this grange's image is out of date: every route answers 503 (R5.16)")
            if self._stale is None:                  # what it said is gone with it; asked again when
                self._has_mesh = self._has_tailnet = False     # it runs again
                self._epoch += 1
                self._mesh, self._tailnet, self._raw = None, None, None
            self._stale = body
            if self._frozen_at is None and self._picture is not None:
                self._frozen_at = now

    def _hear_clock(self, date: Optional[float]) -> None:
        """Take the time a /health answer was stamped with as the grange's clock.

        A grange drops a statement when its own clock reaches the statement's `expires_at`, and
        a grange on another computer has another clock. /health is asked every two seconds and
        answered at once, so the time on it, held against this computer's, says how far ahead
        the grange's clock is. What is heard is never more than the truth: the time is cut to
        the second, and took a moment to come. So the most that was heard is kept, until an
        answer is CLOCKS_AGREE_S from it: one of the clocks was set. An answer with no time on
        it is of a clock that is taken to be this one.

        A statement's term was measured against the clock as it was known then, and moves with
        it, so that the time a statement has left is not shown against a term of another clock."""
        before = self._their_lead()
        heard = 0.0 if date is None else date - self._wall()
        self._ahead = heard if abs(heard - self._ahead) >= CLOCKS_AGREE_S else max(self._ahead, heard)
        moved = self._their_lead() - before
        if moved:
            self._terms = {key: (k, s, left - moved) for key, (k, s, left) in self._terms.items()}

    def _their_lead(self) -> float:
        """How far the grange's clock is ahead of this computer's, as it is used: nothing while
        the two agree within CLOCKS_AGREE_S, which is every grange on this computer."""
        return self._ahead if abs(self._ahead) >= CLOCKS_AGREE_S else 0.0

    def _there(self) -> float:
        """The time of day by the grange's clock: what a statement's expiry is held against."""
        return self._wall() + self._their_lead()

    def _gid(self) -> str:
        if self._picture:
            return self._picture.get("grange", "")
        return (self._health or {}).get("grange", "")

    def _on_picture(self, body: dict) -> bool:
        """Take a /v1/agents answer; True when the grange behind it has restarted."""
        with self._lock:
            now, wall = self._clock(), self._there()
            first = self._picture is None
            self._reachable, self._ever, self._lost_at, self._refusal, self._unsent = True, True, None, None, None
            if self._stale is not None or self._void:        # it runs again: ask what it serves now
                self._mesh_due = self._tailnet_due = now
                self._epoch += 1
            self._stale, self._stale_at, self._frozen_at, self._void = None, None, None, False
            incarnation, cursor = body.get("incarnation"), body.get("cursor")
            # A restart starts the cursor again from 1 with a new incarnation (R5.8). A new
            # incarnation with the cursor carrying on, and no gap in contact, is a correction (R4.8).
            changed = not first and incarnation != self._incarnation
            restarted = changed and (self._was_lost or (cursor or 0) < (self._cursor or 0))
            self._was_lost = False
            if restarted:
                self._event(now, "restart", body.get("grange", ""), True, None,
                            "this grange restarted: new incarnation, cursor from 1")
                self._baseline_until = now + 5.0     # the list and the board refilling are not news,
                self._listed = None                  # and who was on the old list did not "leave"
                for watch in self._watches.values():
                    watch.forget()                   # nor did any lead agent go off the board
                self._cut_short.clear()
                self._mesh_due = self._tailnet_due = now     # and it may serve routes the old one had not
                self._epoch += 1
                self._raw = None                             # nor is the old one's gossip message this one's
            quiet = first or now < self._baseline_until
            said = boards(body)
            for group, leads in said.items():
                # A statement leaves the board when it expires, or when a newer key entry for its
                # lead agent is taken (R5.6). Which it was is told by the time it had left. A newer
                # entry is another key or a removal (R4.23), and the mesh says which: as it was
                # last read here, and as it is read next (_on_mesh), which is where a removal that
                # was just taken shows. The mesh in hand may be older than the statement: a removal
                # it shows is the newer entry only with a higher serial than the statement's key.
                why, removed = {}, self._removed(group)
                for lead, was in self._boards.get(group, {}).items():
                    if lead not in leads and was.expires_at is not None:
                        expired = was.expires_at / 1000.0 <= wall + EXPIRY_SLACK_S
                        gone = _newer(removed.get(lead), was.key_serial)
                        why[lead] = ("its statement expired" if expired else
                                     "its key was removed" if gone else "its key was replaced")
                        if not expired and not quiet and not gone:
                            self._cut_short[(group, lead)] = (was.key_serial, now)
                self._watches.setdefault(group, Watch()).take({lead: s.agents for lead, s in leads.items()}, now,
                                                              quiet=quiet, why=why)
                for lead, s in leads.items():        # what each statement's time left is measured against
                    self._cut_short.pop((group, lead), None)     # on the board: why it went before is settled
                    if s.expires_at is None:
                        continue
                    left, known = s.expires_at / 1000.0 - wall, self._terms.get((group, lead))
                    if known is None or known[:2] != (s.key_serial, s.statement_serial) or left > known[2]:
                        self._terms[(group, lead)] = (s.key_serial, s.statement_serial, left)
            for key in [k for k in self._terms if k[1] not in said.get(k[0], ())]:
                del self._terms[key]
            for group in [g for g in self._watches if g not in said]:     # a group it no longer carries
                del self._watches[group]
            for key in [k for k in self._cut_short if k[0] not in said]:  # and its mesh will not be read
                del self._cut_short[key]
            self._picture, self._picture_at, self._boards = body, now, said
            self._cursor, self._incarnation = cursor, incarnation
            return restarted

    def _on_mesh(self, body: dict, group: Optional[str], now: float) -> None:
        """Take a /v1/mesh answer, with the lock held: which granges came onto this grange's list
        of the group since the last answer, which went off it, and which started again while
        still on it. The grange says how each came (R5.23), and why each went (R5.24). One that
        went and that the grange does not remember went with its address: its device is no
        longer listed, and whether it left or expired is not said."""
        listed = {p["id"]: p["entry"] for p in body.get("peers") or ()
                  if isinstance(p, dict) and p.get("id") and isinstance(p.get("entry"), dict)}
        before = self._listed if self._listed_group == group else None
        if before is None:                           # another list than the last, or the first: read from now
            self._listed_from = now
        if before is not None and now >= self._baseline_until:
            went = {f.get("id"): f.get("why") for f in body.get("forgotten") or () if isinstance(f, dict)}
            for gid in sorted(listed.keys() - before.keys()):
                self._appeared(gid, listed[gid], now)
            for gid in sorted(listed.keys() & before.keys()):        # still on the list, and another life of it
                if listed[gid].get("admitted") == "restart" and listed[gid].get("incarnation") != before[gid]:
                    self._event(now, "restart", gid, True, None, CAME["restart"])
            for gid in sorted(before.keys() - listed.keys()):
                kind = {"left": "leave", "expired": "expire"}.get(went.get(gid), "gone")
                self._event(now, kind, gid, False, None,
                            {"leave": "it said it was leaving", "expire": f"no report for {EXPIRE_S:.0f} s",
                             "gone": "its device is no longer listed"}[kind])
        self._listed, self._listed_group = {gid: entry.get("incarnation") for gid, entry in listed.items()}, group
        self._mesh, self._mesh_at = body, now
        self._why_cut_short(body, group, now)

    def _why_cut_short(self, mesh: dict, group: Optional[str], now: float) -> None:
        """A statement that went off the board before its time was told to have gone because its
        key was replaced. With a mesh answer in hand, say so where the key was removed instead
        (R4.23). An answer may be of a moment before the grange took the newer entry, so the
        question stays open until one shows that entry, or CUT_SHORT_S have passed.

        Only the mesh of the group shown is read. What went in another group waits for that
        group's own mesh, however long it is until that group is shown.

        An answer that comes later than CUT_SHORT_S shows the newest entry of now, which may
        have come after the one that took the key's place: a removal of a key that had itself
        replaced the statement's. Then a removal is taken for what took the key's place only
        where its serial is the next after that key's, since nothing came between the two. It
        is the serial agent-grange's own tool gives a removal (R8.16)."""
        removed = removed_in(mesh)
        serial = {la.get("lead_agent"): la.get("key_serial") for la in mesh.get("lead_agents") or ()
                  if isinstance(la, dict)}
        for (of, lead), (was, at) in list(self._cut_short.items()):
            if of != group:
                continue                             # of another group, whose own mesh is to say
            newer = _newer(serial.get(lead), was)
            late = now - at > CUT_SHORT_S
            if not newer and not late:
                continue                             # the entry that took its place is not in this answer yet
            took = newer and lead in removed and (not late or (isinstance(was, int) and serial[lead] == was + 1))
            watch = self._watches.get(group)
            if took and watch is not None:
                watch.explain(lead, "its key was removed")
            del self._cut_short[(of, lead)]

    def _appeared(self, gid: str, entry: dict, now: float) -> None:
        """A grange is on the list that was not at the last answer. It is told as the grange
        admitted it (R5.23), at the moment its entry was admitted: `held_for_s` ago. That
        moment says whether it is news at all. An entry is listed only under an address bound
        to its grange, so one may appear long after it was taken: when an exchange first
        binds its address, or when its device has another address than before."""
        kind = ADMITTED.get(entry.get("admitted"), "join")
        held = entry.get("held_for_s")
        if not isinstance(held, (int, float)) or isinstance(held, bool):
            self._event(now, kind, gid, True, None, CAME[kind])      # nothing says when: as it appeared
            return
        at = min(now, now - held)
        # Held since before it was last said to be gone: it never went, and only its address did.
        self._events = deque(e for e in self._events if not (e[1] == "gone" and e[2] == gid and e[0] >= at))
        if at < max(self._baseline_until, self._listed_from):    # admitted before this list was being read, or
            return                                               # as this grange's own list refilled
        if now - at > EVENTS_S:                                  # too long ago to be kept
            return
        if any(e[1] == kind and e[2] == gid and abs(e[0] - at) <= SAME_S for e in self._events):
            return                                               # told when it was admitted; it is bound again
        self._event(at, kind, gid, True, None, CAME[kind])

    # ------------------------------------------------------------------ one round of the sidecar
    def poll_tailnet(self) -> bool:
        """One read of GET /v1/tailnet when it is due: every round once the grange answers it,
        once a minute after a grange has said it does not have the route. False when nothing
        was read."""
        with self._lock:
            if (self._refusal is not None or self._unsent is not None
                    or not (self._has_tailnet or self._clock() >= self._tailnet_due)):
                return False
            asked_in = self._epoch
        try:
            reply = self.api.tailnet()
        except (Unreachable, NotSent, Refused):      # the board's loop says so; what was read stays, and ages.
            return False                             # It is no word on the route: asked again next round
        with self._lock:
            if self._epoch != asked_in:              # the board's thread has since seen the grange restart, go
                return False                         # stale or run again: this is the answer of the one before,
            now = self._clock()                      # and what that reset is left as it is
            if reply is None or reply.stale or not isinstance(reply.body, dict):
                self._has_tailnet, self._tailnet = False, None
                self._tailnet_due = now + self.probe_every       # it answered, and does not serve this
                return False
            self._has_tailnet, self._tailnet, self._tailnet_at = True, reply.body, now
            self._notice(reply.body, now)
            for d in reply.body.get("devices") or ():    # a pong the grange has kept: from before this viewer
                last = d.get("ping") if isinstance(d, dict) else None     # opened, or asked for by another
                if isinstance(last, dict) and d.get("address"):
                    self._pong(d["address"], last, now - float(last.get("age_s") or 0.0))
        return True

    def _pong(self, address: str, result: dict, at: float) -> bool:
        """Keep a ping's round trip when a pong came back and none newer is held for the address.
        The grange keeps the last ping, answered or not; the last one answered is kept here."""
        if not result.get("ok") or result.get("latency_ms") is None:
            return False
        held = self._pings.get(address)
        if held is None or at >= held[1]:
            self._pings[address] = (float(result["latency_ms"]), at)
        return True

    def _notice(self, tn: dict, now: float) -> None:
        """What changed since the last read of the sidecar: its state, and a device's path."""
        state = tn.get("state") or "unknown"
        if state != self._side_state:
            if self._side_state is not None:         # the first reading is not a change
                self._event(now, "sidecar", self._gid(), state == "ok", None,
                            SIDECAR_SAYS.get(state, one_line(state)))
            self._side_state = state
        if tn.get("reachable") is False:             # the devices are the last the grange read: nothing new
            return
        # A sidecar that has just come up reaches everyone through DERP first, and an idle link
        # has no path in use: neither is a path change worth telling. Nor is a change from one
        # kind of relay to the other.
        state_age = tn.get("state_age_s")
        settled = state_age is None or state_age >= PATH_SETTLE_S
        for d in tn.get("devices") or ():
            if not isinstance(d, dict) or not d.get("address"):
                continue
            path, was = path_of(d), self._paths.get(d["address"])
            if path and was and (path == "direct") != (was == "direct") and settled:
                self._event(now, "path", _name_of(one_line(d.get("hostname") or "")) or d["address"],
                            path == "direct", None,
                            "direct again" if path == "direct" else
                            "direct UDP lost: relayed through another device" if path == "peer" else
                            f"direct UDP lost: relayed through DERP '{one_line(d.get('relay') or '')}'")
            if path:
                self._paths[d["address"]] = path

    def poll_ping(self) -> bool:
        """One ping, asked of the grange, to the next online device in turn. True when a pong
        came back."""
        with self._lock:
            now = self._clock()
            tn = self._tailnet if self._has_tailnet and self._stale is None else None
            fresh = tn is not None and tn.get("reachable") is not False and not self._answer_old(now)
            online = sorted(d["address"] for d in (tn.get("devices") or () if fresh else ())
                            if isinstance(d, dict) and d.get("online") and d.get("address"))
            if not online or self._unsent is not None:           # nothing is sent: the board's loop looks again
                return False
            address = online[self._ping_turn % len(online)]
            self._ping_turn += 1
        try:
            reply = self.api.ping(address)
        except (Unreachable, NotSent, Refused):
            return False
        if reply is None or reply.stale or not isinstance(reply.body, dict):
            return False
        with self._lock:
            return self._pong(address, reply.body, self._clock())

    # ------------------------------------------------------------------ events
    # ------------------------------------------------------------------ one grange's gossip message
    def poll_gossip(self) -> bool:
        """One GET /v1/mesh/gossip for the lead agent that is watched. False when nothing was
        asked: nobody is watched, the grange is not answering or not running (the round of the
        grange says so), or it answered 404 and its minute is not up."""
        now = self._clock()
        with self._lock:
            lead, epoch, group = self._watched, self._epoch, self._group()
            if not lead or not self._reachable or self._stale is not None:
                return False
            if self._gossip_epoch == epoch and now < self._gossip_due:
                return False
            removed = self._removed(group)
        if not GRANGE_ID.match(lead):
            self._keep(lead, epoch, group, "refused", note="it is not a lead agent id")
            return False
        try:
            reply = self.api.gossip(lead, group, removed)
        except (Unreachable, NotSent, Refused):
            return False
        except ApiError as e:
            return self._keep(lead, epoch, group, "refused", note=f"{e.status}: {e.message}"[:160])
        if reply is None:
            return self._keep(lead, epoch, group, "no-route")
        if reply.stale:
            return False
        return self._keep(lead, epoch, group, "ok", text=reply.body, left_out=reply.left_out)

    def _keep(self, lead: str, epoch: int, group: Optional[str], state: str, text: str = "", note: str = "",
              left_out: int = 0) -> bool:
        with self._lock:
            if lead != self._watched or epoch != self._epoch or group != self._group():
                return False                         # another is selected by now, or another group is shown, or
            now = self._clock()                      # the grange has restarted, gone stale or come back: not an
                                                     # answer of now
            self._raw = (lead, state, text, now, note, left_out)
            if state == "no-route":                  # asked again in a minute, and at once if it restarts
                self._gossip_due, self._gossip_epoch = now + self.probe_every, epoch
        return True

    def _event(self, at: float, kind: str, peer: str, ok: bool, status: Optional[int], note: str) -> None:
        self._events.append((at, kind, peer or "", ok, status, note))
        if len(self._events) > 1 and self._events[-2][0] > at:   # of a moment before the last one told: in its
            self._events = deque(sorted(self._events, key=lambda e: e[0]))     # place, oldest first
        newest = self._events[-1][0]
        while self._events and newest - self._events[0][0] > EVENTS_S:
            self._events.popleft()

    # ------------------------------------------------------------------ the Snapshot
    def snapshot(self) -> Snapshot:
        with self._lock:
            now = self._clock()
            snap = Snapshot(host=self.host, port=self.port)
            snap.reachable = self._reachable
            snap.refusal, snap.unsent, snap.held = self._refusal, self._unsent, self.api.held
            snap.signing = self.signer.status if self.signer is not None else Signing()
            snap.ever_reached = self._ever
            snap.unreachable_for = None if self._reachable or self._lost_at is None else now - self._lost_at
            stale = self._stale is not None           # 503 on every route: nothing it said is handed on,
            void = stale or self._void                # nor when it then turns the calls away, until it is read
            group = self._group()
            answered = self._has_mesh and self._mesh is not None and not void
            snap.has_mesh = answered and group is not None and self._mesh.get("group") == group    # of the group shown
            # It was asked for the group shown, or for none where the board lists none, and is not of it
            snap.mesh_unread = answered and not snap.has_mesh and self._mesh_asked == group
            snap.has_tailnet = self._has_tailnet and self._tailnet is not None and not void
            snap.me = (self._me_stale(now) if stale else Me(gid=self._gid()) if void else
                       self._me(now, group, snap.has_mesh, snap.has_tailnet))
            snap.sidecar = self._sidecar(now) if snap.has_tailnet else Sidecar()
            if not void:
                snap.peers = (self._peers_mesh(now, snap.has_tailnet) if snap.has_mesh else
                              self._peers_devices(now, snap.has_tailnet))
            snap.events = [Event(now - at, kind, peer, ok, status, note)
                           for at, kind, peer, ok, status, note in self._events if now - at <= EVENTS_S]
            if not void and group is not None:        # as of the picture: its times stop where it froze
                as_of = self._frozen_at or now
                snap.leads = self._leads(group, self._there() - (now - as_of), snap.has_mesh)
                watch = self._watches.get(group)
                if watch is not None:
                    snap.news = watch.news(as_of)
                    snap.watched = None if watch.since is None else as_of - watch.since
            if snap.has_mesh:                         # refusals of sources that are no discovered address
                extra = (self._frozen_at or now) - self._mesh_at
                snap.strangers = [Event(_plus(r.get("last_age_s") or 0.0, extra), "refused",
                                        one_line(r.get("source") or "?"), False, r.get("status"),
                                        one_line(r.get("note") or r.get("kind") or ""))
                                  for r in self._mesh.get("refusals") or ()
                                  if isinstance(r, dict) and not r.get("address")]
            if self._watched and not void:
                held = self._raw if self._raw is not None and self._raw[0] == self._watched else None
                if held is not None:
                    snap.raw = Raw(held[0], held[1], held[2], now - held[3], held[4], held[5])
                elif self._gossip_epoch == self._epoch and now < self._gossip_due:
                    snap.raw = Raw(self._watched, "no-route")    # it is the route that is missing, whoever is
                else:                                            # watched: nobody is asked until its minute is up
                    snap.raw = Raw(lead=self._watched)
            snap.note = self._api_note or self._other_shape()
            return snap

    def _other_shape(self) -> str:
        """One line when the grange that answers is not one this viewer reads: it speaks another
        `proto`, or its board is not by group."""
        proto = (self._mesh or {}).get("proto") if self._has_mesh else None
        if isinstance(proto, int) and proto != PROTO:
            return f"this grange speaks protocol {proto}; this viewer reads protocol {PROTO} (agent-grange {RELEASE})"
        if self._picture is not None and not isinstance(self._picture.get("groups"), list):
            return f"this grange's board is not by group; this viewer reads protocol {PROTO} (agent-grange {RELEASE})"
        return ""

    def _removed(self, group: Optional[str]) -> dict:
        """The lead agents of the group whose key was removed, as the mesh last read says: id ->
        the removal's key serial. None is known of where the mesh in hand is not of that group."""
        mesh = self._mesh if self._has_mesh else None
        return removed_in(mesh) if mesh is not None and group is not None and mesh.get("group") == group else {}

    def _leads(self, group: str, wall: float, has_mesh: bool) -> list:
        """Every lead agent of the group that this grange remembers a key for (/v1/mesh) or holds
        a statement of (/v1/agents), by id. The board is the newer word on which statements
        stand: it is asked every second and answers at once when one comes or goes.

        One whose key was removed is left out (R4.23): the grange remembers the removal, and
        the viewer shows nobody for it. One the board holds a statement of is not removed,
        whatever the mesh said when it was last read: it was given a key since, and signed."""
        said = self._boards.get(group, {})
        known = {la["lead_agent"]: la for la in (self._mesh.get("lead_agents") or () if has_mesh else ())
                 if isinstance(la, dict) and la.get("lead_agent")}
        removed = removed_in(self._mesh) if has_mesh else {}
        out = []
        for name in sorted(known.keys() | said.keys()):
            la, s = known.get(name, {}), said.get(name)
            if s is None and name in removed:
                continue
            lead = Lead(name=name, key_serial=la.get("key_serial"), statement_serial=la.get("statement_serial"))
            if s is not None:
                if s.key_serial is not None:
                    lead.key_serial = s.key_serial
                if s.statement_serial is not None:
                    lead.statement_serial = s.statement_serial
                lead.agents, lead.count = list(s.agents), len(s.agents)
                if s.expires_at is not None:
                    lead.left = max(0.0, s.expires_at / 1000.0 - wall)
                    term = self._terms.get((group, name))
                    lead.term = max(lead.left, term[2]) if term is not None else lead.left
            out.append(lead)
        return out

    def _me(self, now: float, group: Optional[str], has_mesh: bool, has_tailnet: bool) -> Me:
        me = Me()
        pic, health = self._picture or {}, self._health or {}
        me.gid = pic.get("grange") or health.get("grange") or ""
        me.incarnation = int(pic.get("incarnation") or health.get("incarnation") or 0)
        me.cursor = int(pic.get("cursor") or health.get("cursor") or 0)
        me.group, me.groups = group or "", tuple(self._carried())
        if health:
            me.last_gossip_age = _plus(health.get("last_gossip_age_s"), (self._frozen_at or now) - self._health_at)
            me.rejected = dict(health.get("rejected") or {})
            me.peers_discovered = health.get("peers_discovered")
            me.peers_live = health.get("peers_live")
            me.duplicate_id = bool(health.get("duplicate_id"))
            fresh = health.get("freshness") or {}
            me.fresh_polls = int(fresh.get("polls") or 0)
            me.fresh_unchanged = int(fresh.get("consecutive_unchanged_polls") or 0)
            me.fresh_summary = fresh.get("last_summary") or ""
        me.built = ((self._version or {}).get("commit") or "")[:7]
        if has_tailnet and self._tailnet.get("ip"):
            me.address = f"{one_line(self._tailnet['ip'])}:{GOSSIP_PORT}"
        if has_mesh:
            self._me_mesh(me, self._mesh, (self._frozen_at or now) - self._mesh_at)
        return me

    def _me_stale(self, now: float) -> Me:
        """This grange while its image is out of date: who it is, what the 503 says, and for
        how long. Nothing it counted or held before, and nothing of its sidecar: that route
        answers 503 as well."""
        stale = self._stale or {}
        me = Me(gid=self._gid(), image_stale=True,
                stale_for=None if self._stale_at is None else now - self._stale_at,
                built=(stale.get("built_commit") or (self._version or {}).get("commit") or "")[:7],
                tag_commit=(stale.get("tag_commit") or "")[:7], fresh_summary=stale.get("summary") or "")
        return me

    @staticmethod
    def _me_mesh(me: Me, mesh: dict, extra: float) -> None:
        me.address = mesh.get("address") or me.address
        me.group = mesh.get("group") or me.group
        me.counter = mesh.get("counter")
        me.proto = mesh.get("proto") if isinstance(mesh.get("proto"), int) else None
        gossip = mesh.get("gossip") or {}
        me.sent = dict(gossip.get("sent") or {}) if "sent" in gossip else None
        if isinstance(gossip.get("neighbours"), list):
            me.neighbours = len(gossip["neighbours"])
        if gossip.get("discovered") is not None:
            me.peers_discovered = gossip["discovered"]
        if gossip.get("live") is not None:
            me.peers_live = gossip["live"]
        if "last_ok_age_s" in gossip:                    # of this group, and None until its first; /health's
            me.last_gossip_age = _plus(gossip["last_ok_age_s"], extra)       # is of any
        local = mesh.get("local_api") or {}
        me.longpolls = local.get("long_polls")
        me.statements_put = local.get("statements_put")
        me.last_put_age = _plus(local.get("last_put_age_s"), extra)
        if isinstance(mesh.get("rejected"), dict):
            me.rejected = dict(mesh["rejected"])

    # ---- the sidecar and its devices, from GET /v1/tailnet
    def _sidecar(self, now: float) -> Sidecar:
        """The sidecar as the grange last relayed it; its ages have gone on from there."""
        tn = self._tailnet
        extra = (self._frozen_at or now) - self._tailnet_at
        state = tn.get("state")
        sc = Sidecar(state=state if state in SIDECAR_STATES else "unknown",
                     since=_plus(tn.get("state_age_s"), extra),
                     health=tuple(one_line(h) for h in tn.get("health") or ()),
                     backend=one_line(tn.get("backend") or ""), home_derp=one_line(tn.get("home_derp") or ""),
                     home_region=tn.get("home_derp_id"))
        if sc.state == "no-socket" and tn.get("unreachable_for_s") is not None:
            sc.since = _plus(tn["unreachable_for_s"], extra)     # since the first call it did not answer
        # What it was, when last heard of. A sidecar the grange says it cannot reach is not that:
        # it is the state of now, however old the status the grange still holds.
        sc.stale = self._answer_old(now) or (self._status_old(now) and sc.state != "no-socket")
        counts = tn.get("bytes")
        if isinstance(counts, dict) and tn.get("status_age_s") is not None:
            sc.path_bytes = {"direct": int(counts.get("direct") or 0),      # relayed: by a server or a device
                             "derp": int(counts.get("derp") or 0) + int(counts.get("peer_relay") or 0)}
        return sc

    def _answer_old(self, now: float) -> bool:
        """The answer in hand is past its freshness: nothing has answered GET /v1/tailnet for
        three rounds. What it says of the sidecar and its devices is then last known, not live,
        whether the whole grange went quiet or that one route did."""
        return now - self._tailnet_at >= 3 * self.tailnet_every

    def _status_old(self, now: float) -> bool:
        """The answer may be fresh, and the daemon status it was built from is not. `reachable`
        says the daemon answered the grange's last call of any kind (R5.26): a ping or an
        identity check can succeed while every read of the status fails. The grange then
        answers at once, reachable, with the devices of a status it read long ago, and says how
        long ago in `status_age_s`. That age goes on here between reads."""
        age = self._tailnet.get("status_age_s")
        return age is not None and float(age) + (now - self._tailnet_at) >= STATUS_OLD_S

    def _devices(self, now: float, has_tailnet: bool) -> dict:
        """address -> (the device as the grange relayed it, its Tailnet), for every grange device
        the sidecar lists; nothing while the grange has not answered GET /v1/tailnet."""
        if not has_tailnet:
            return {}
        tn = self._tailnet
        extra = (self._frozen_at or now) - self._tailnet_at
        # Last known, not live: the grange could not reach its sidecar for this answer; or the
        # answer is old because nothing has answered this viewer since; or the status behind
        # the answer is.
        stale = tn.get("reachable") is False or self._answer_old(now) or self._status_old(now)
        return {d["address"]: (d, self._device(d, now, extra, stale))
                for d in tn.get("devices") or () if isinstance(d, dict) and d.get("address")}

    def _device(self, d: dict, now: float, extra: float, stale: bool) -> Tailnet:
        path = path_of(d)
        tn = Tailnet(online=None if d.get("online") is None else bool(d["online"]), path=path,
                     endpoint=one_line(d.get("cur_addr") or ""),
                     relay=one_line((d.get("peer_relay") if path == "peer" else d.get("relay")) or ""),
                     handshake_age=_plus(d.get("last_handshake_age_s"), extra),
                     tx=int(d.get("tx") or 0), rx=int(d.get("rx") or 0), stale=stale)
        pong = self._pings.get(d["address"])           # the newest pong heard of, wherever it was read
        if pong is not None:
            tn.rtt_ms, tn.rtt_age = pong[0], now - pong[1]
        return tn

    # ---- columns without the mesh: the sidecar's devices alone
    def _peers_devices(self, now: float, has_tailnet: bool) -> list:
        """A column for each device the sidecar lists. Who answers there, and whether anything is
        held of it, is the mesh's to say: not known."""
        peers = []
        for address, (d, tn) in sorted(self._devices(now, has_tailnet).items()):
            host = one_line(d.get("hostname") or "")
            peers.append(Peer(key=address, name=_name_of(host) or address, address=address, hostname=host, tailnet=tn))
        return peers

    # ---- columns from GET /v1/mesh, each joined to its device in GET /v1/tailnet by address
    def _peers_mesh(self, now: float, has_tailnet: bool) -> list:
        mesh = self._mesh or {}
        extra = (self._frozen_at or now) - self._mesh_at
        devices = self._devices(now, has_tailnet)
        peers, by_id, joined = [], {}, set()
        sent_here = {}                               # address -> (the version its grange sent this one, refused
        for r in mesh.get("refusals") or ():         # here; how long ago)
            if isinstance(r, dict) and r.get("kind") == "proto" and r.get("address"):
                said, ago = PROTO_SAID.search(str(r.get("note") or "")), _plus(r.get("last_age_s") or 0.0, extra)
                if said and ago <= REFUSAL_FRESH_S:
                    sent_here[r["address"]] = (int(said.group(1)), ago)
        for p in mesh.get("peers") or ():
            if not isinstance(p, dict):
                continue
            address, gid, host = p.get("address") or "", p.get("id"), one_line(p.get("hostname") or "")
            carries = p.get("carries")
            peer = Peer(key=address or gid or host, name=gid or _name_of(host) or address, address=address,
                        hostname=host, bound=gid is not None, carries=carries if isinstance(carries, bool) else None)
            role = p.get("role")
            peer.gossip = Gossip(role=role if role in ROLES else "outside", failed=bool(p.get("failed")),
                                 last_ok_age=_plus(p.get("last_ok_age_s"), extra),
                                 last_fail_age=_plus(p.get("last_fail_age_s"), extra),
                                 last_status=p.get("last_fail_status"),        # null is a timeout
                                 last_note=one_line(p.get("last_error") or ""), fails=int(p.get("fails") or 0),
                                 sent=dict(p.get("sent") or {}), recv=dict(p.get("recv") or {}),
                                 bytes_out=int(p.get("bytes_out") or 0), bytes_in=int(p.get("bytes_in") or 0))
            said = PROTO_SAID.search(peer.gossip.last_note) if peer.gossip.last_status == 409 else None
            heard, ok = sent_here.get(address), peer.gossip.last_ok_age
            if said:
                peer.gossip.proto = int(said.group(2))
            elif heard is not None and (ok is None or ok > heard[1]):    # an exchange that went well since then
                peer.gossip.proto = heard[0]                              # says more: it speaks this one's version now
            if address in devices:
                peer.tailnet = devices[address][1]
                joined.add(address)
            elif "hint" in p:                          # no device is listed there, or the grange has not said
                peer.tailnet = Tailnet(online=bool(p.get("hint")), hint_only=True)    # of its sidecar: all that is
                                                       # known is the hint of its last discovery. Nothing is stale
            entry = p.get("entry")
            if isinstance(entry, dict):
                peer.report = Report(seen_age=_plus(entry.get("seen_age_s") or 0.0, extra),
                                     counter=entry.get("counter"), incarnation=entry.get("incarnation"),
                                     held_for=_plus(entry.get("held_for_s"), extra))
                admitted = ADMITTED.get(entry.get("admitted"))
                if admitted and peer.report.held_for is not None and peer.report.held_for <= BACK_S:
                    peer.back_kind, peer.back_age = admitted, peer.report.held_for
            if gid:
                by_id[gid] = peer
            peers.append(peer)
        for address, (d, tn) in sorted(devices.items()):   # a device the grange has not discovered yet:
            if address not in joined:                      # nobody is bound there, and nothing is held
                host = one_line(d.get("hostname") or "")
                peers.append(Peer(key=address, name=_name_of(host) or address, address=address, hostname=host,
                                  bound=False, tailnet=tn))
        for f in mesh.get("forgotten") or ():
            if not isinstance(f, dict):
                continue
            gid = f.get("id")
            age = _plus(f.get("removed_age_s") or 0.0, extra)
            left = f.get("forget_left_s")
            gone = Gone(f.get("why") or "gone", age,
                        max(0.0, FORGET_S - age) if left is None else max(0.0, left - extra))
            if gid in by_id:
                if by_id[gid].report is None:
                    by_id[gid].gone = gone
            elif gid:
                peers.append(Peer(key=gid, name=gid, gone=gone))
        return peers
