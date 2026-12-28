# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""
The demo's simulation: a made-up team, and the communication plane as ONE grange (this Mac's,
djp3) sees it. `python main.py --demo` runs the app on it (demo.py maps it onto model.Snapshot),
so that every row can be seen without a team to watch.

It is a simulation of agent-grange 1.5.0, which speaks `proto` 5. A grange says of itself only
that it is there: its entry in the group's list of granges, [incarnation, counter, leaving]
(4.2). Who the agents are is said by lead agents. A lead agent is a program on a teammate's Mac
that holds a private key: it signs the list of its agents as a statement, with the time it
expires, and puts it to the grange on that Mac, and every grange of the group comes to hold it
(R3.12). It stays on the boards by signing again before its statement expires (R4.20).

Every name, address and number is invented; nothing is read from Docker, Tailscale or a
grange. The simulation follows the grange's real rules where they shape what a viewer would
see (the rule numbers are those of agent-grange's requirements): the neighbour choice of R6.10
(successor plus sha256-ranked picks, same code) and the repair peer drawn from the whole live
set, a statement that is a change pushed at once and forwarded once (R5.3, R6.23) and one
signed again with the same agents left to repair (R5.40), an entry that makes a grange known
pushed on once (R6.12), one repair every 3 s (R6.13), the 10 s heartbeat carried only in the
lists of granges (R6.2), failed marks cleared by discovery (R6.20), expiry at 60 s and the
forget map (R6.4 to R6.6), a statement dropped when its time comes or when its lead agent's
key is replaced or removed (R4.20, R4.14, R4.23), a grange that carries another group asked
once and then left alone (R5.39), and the 409 / 403 / 503 refusals.

What the demo may pass on is what the local grange and its sidecar could tell a viewer:

  sim.me                  this grange's own entry and counters           (GET /health, GET /v1/mesh)
  sim.entries             the other granges' entries as it holds them    (GET /v1/mesh, a peer's `entry`)
  sim.forget              the granges it took off its list, and why      (GET /v1/mesh, `forgotten`)
  sim.leads               each lead agent it remembers a key for, or the
                          removal of its key, and the statement it
                          holds of it                                    (GET /v1/mesh, GET /v1/agents)
  sim.links               every discovered address: binding, hint, mark,
                          role, gossip counters, the sidecar's view       (GET /v1/mesh, GET /v1/tailnet)
  sim.events              every exchange and state change, newest last   (an app works these out itself)
  sim.history             one Sample per peer per second, 300 s           (an app keeps this itself)
  sim.rate                gossip bytes per second, out and in, 300 s      (an app keeps this itself)
  sim.reach               who is known to hold the last change put here  (from repair digests)
  sim.overlay()           every grange's neighbours, recomputed locally   (R6.10 is deterministic)

sim.team and sim.team_leads are the truth about every grange and every lead agent, which no
viewer has; demo.py never reads them, nor anything here whose name starts with an underscore.

Each teammate's Mac runs a lead agent for a project, and alice's and this one run two. Their
ids are made in one place (lead_id). A statement stands for 60 s here and is signed again
every 20 s, so that one loop shows it; a real lead agent's default is 300 s (R8.17). The
group's super user is this Mac's user, as in the requirements' worked examples (4.6, 5.6): a
key entry is put to this grange and pushed from here.

The scenario loops every LOOP seconds (times are seconds into the loop):

   10  from the second loop on: carol left the team at 235, and the super user removes the key
       of her lead agent carol-docs. The removal is a key entry with the next serial and no
       key, put to this grange and pushed; every grange drops the statement the old key
       signed and remembers the removal, so that the old key is never taken again (R4.23)
   20  a lead agent on this Mac puts a changed statement to djp3's grange: pushed to the 5
       neighbours, the reach curve fills
   35  frank closes his lid: pushes to him time out, he is marked, re-enters at each
       discovery refresh; his lead agent's statement runs out at ~78 and his entry expires
       at ~88, each by its own time; headscale calls him offline at ~185; back at 210
   50  tobias's home router drops UDP: his path falls back to DERP; direct again at 140
   60  judy starts a build that carries the group proto-judy and no other: each side is
       refused once (409) and asks no more, which is no fault (R5.39); she stops it at 225
   68  the key of alice's lead agent alice-web is replaced: the new entry, key serial 2, is
       put to this grange and pushed; every grange drops the statement the old key signed,
       so alice-web is off the board until it signs with the new key at 74
   80  carol joins the team (discovered at the next refresh): a key for her lead agent, then
       its first statement; at 235 it signs an empty list and she runs make down
   88  headscale is unreachable: tailscaled warns, tunnels already up keep working; back at 108
  110  kenji's lead agent signs once more and stops: its statement runs out at 170 and it is
       off the board; it signs again at 190
  112  the grange loses the sidecar's LocalAPI socket: discovery keeps its last list, every
       incoming exchange fails the whois check (403), outgoing still works; back at 132
  125  bob restarts his grange: an entry that says leaving, then a new incarnation at 131;
       his lead agent's statement stands throughout (R3.12)
  150  an untagged device reaches the gossip port: refused 403 by the whois check
  160  mira's image goes stale (the tag moved): 503 on everything, to her lead agent as well,
       so its statement runs out. Nothing here says so until something is sent her: the push
       of a change that this Mac's other lead agent puts at 162. She updates at 230
  196  this Mac's sidecar container stops: 127.0.0.1:7788 goes with it, so nothing can read
       the grange; make up at 211 recreates both containers (new incarnation, cursor from 1,
       the board refilled by its first repairs)

Each loop gives alice-web the next key serial, and carol-docs the next two: a removal, then
the key it comes back with.

The code began as the design mock-ups' simulation of release 1.1.0, where a grange had a
record that held its farm's agents. Who the agents are is made up from a generator of their
own (agent_rng), apart from the one that times the events.
"""
from __future__ import annotations

import hashlib
import heapq
import random
from collections import Counter, deque
from dataclasses import dataclass, field
from typing import Callable, Optional

# ---- the grange's constants (config.py defaults) -------------------------------------------
ME = "djp3"
GROUP = "default"                # the group this Mac's grange carries, and the only one it does (R5.39)
PROTO = 5                        # the protocol version agent-grange 1.5.0 speaks
GOSSIP_PORT = 7789
FANOUT, HEARTBEAT, REPAIR_S, DISCOVERY_S = 5, 10.0, 3.0, 30.0
EXPIRE_S, FORGET_S, CONNECT_TIMEOUT = 60.0, 600.0, 1.0
LOOP = 240.0
START = 100.0                    # where the demo starts, so there is history to draw
EPOCH_MS = 1795044000000         # the clock on every Mac's wall as the simulation starts, in milliseconds
                                 # since 1970: made up, and about an hour after the granges started

# ---- what a lead agent does -------------------------------------------------------------------
TERM_S = 60.0                    # how long a statement stands. Short, so that one loop shows statements signed
                                 # again and one running out: a real lead agent's default is 300 s (R8.17)
RESIGN_S = TERM_S / 3            # it signs again when a third of that has passed (R4.20)
RETRY_S = 2.0                    # and tries again this soon when its grange would not take what it signed

# ---- sizes on the wire, from the requirements' own examples (4.2, 4.4, 4.5, 5.3, R6.15) -----------
ENTRY_BYTES = 39                 # one grange in `granges`: the list is about 3.9 KB for 100 of them
DIGEST_BYTES = 18                # one lead agent in `lead_agent_digest`: about 1.8 KB for 100
KEY_BYTES = 5104                 # a key entry: an ML-DSA-44 key and the super user's signature over it
STATEMENT_BYTES, AGENT_BYTES = 3387, 83      # a statement with no agents, and what each agent adds
MESSAGE_BYTES = 228              # a message around what it carries: 3779 with a statement of 3551 in it

# ---- who the agents are: made up, in the shape of agent-farm's session names -------------------
PROJECTS = ("web", "api", "infra", "docs", "ios", "billing")
TASKS = ("fix tests", "docs", "refactor", "login bug", "release", "flaky ci", "migration", "onboarding",
         "perf probe", "review", "search index", "export", "dark mode", "rate limiter", "nightly", "lint",
         "cache layer", "i18n", "upgrade deps", "telemetry", "retry logic", "invoice pdf", "a11y pass",
         "webhooks", "feature flag", "db backup")
STATES = ("busy", "waiting", "idle")                 # agent-farm's words; a grange passes any word on (R4.1)
MOVES = {"busy": ("waiting", "idle", "idle"), "waiting": ("busy",), "idle": ("busy",)}


def lead_id(gid: str, project: str) -> str:
    """The id of the lead agent for one project on one teammate's Mac: alice-web. This is the
    one place that says how the demo names them. The grange's id is in the name because this
    made-up team names them so, and for no other reason: a key names a lead agent and not a
    grange, and a lead agent has no grange of its own (R3.12)."""
    return f"{gid}-{project}"


# ---- R6.10, exactly as grange/gossip.py does it ------------------------------------------------
def hash_rank(own_id: str, addr: str) -> bytes:
    return hashlib.sha256(f"{own_id}/{addr}".encode("utf-8")).digest()


def choose_neighbours(own_id: str, own_addr: str, live: list, fanout: int = FANOUT) -> list:
    if not live or fanout < 1:
        return []
    ordered = sorted(live)
    successor = next((a for a in ordered if a > own_addr), ordered[0])
    others = sorted((a for a in ordered if a != successor), key=lambda a: hash_rank(own_id, a))
    return [successor] + others[:fanout - 1]


# ---- the made-up team --------------------------------------------------------------------------
@dataclass
class G:
    """The truth about one grange, which the local grange only partly sees."""
    gid: str
    octet: int
    where: str                   # office · home · travel: shapes latency and path
    access_ms: float             # one-way latency from its laptop to the office core
    relayed: bool = False        # its sidecar reaches us only through DERP
    present: bool = True         # its device is in the tailnet (discoverable by tag)
    running: bool = True         # the grange process answers
    hint: bool = True            # what headscale (via our sidecar) says: online
    group: str = GROUP           # the group it carries; each of the demo's granges carries one
    stale_image: bool = False    # the kill-switch tag moved past its build: 503 on everything
    incarnation: int = 0
    counter: int = 1
    hb_phase: float = 0.0

    @property
    def ip(self) -> str:
        return f"100.64.0.{self.octet}"

    @property
    def addr(self) -> str:
        return f"{self.ip}:{GOSSIP_PORT}"

    @property
    def in_mesh(self) -> bool:
        return self.present and self.running and not self.stale_image and self.group == GROUP


@dataclass
class LA:
    """The truth about one lead agent: a program on a teammate's Mac that holds a private key
    and signs the list of its agents with it."""
    lid: str
    home: str                    # the grange on its Mac, which it puts to; any of its group would do (R3.12)
    project: str
    account: str                 # whose sessions it says its agents are: their `github_account` (R4.1)
    starts: int                  # how many agents it starts with
    group: str = GROUP           # the group its key was signed for (R4.18)
    running: bool = True
    key_serial: int = 1          # of the key it signs with
    serial: int = 0              # of the last statement it signed with that key
    turn: int = 0                # how often it has set about signing: a timer set before the last time is void
    roster: list = field(default_factory=list)   # its sessions now, (name, state)


TEAM = [  # gid, octet, where, access ms, relayed
    ("bob", 1, "office", 1.5, False), ("dave", 2, "home", 11.0, False),
    ("erin", 3, "office", 1.2, False), ("grace", 4, "office", 1.8, False),
    ("djp3", 5, "office", 1.0, False), ("alice", 6, "office", 1.4, False),
    ("heidi", 7, "home", 14.0, False), ("ivan", 8, "travel", 38.0, True),
    ("kenji", 9, "office", 1.6, False), ("mira", 10, "home", 9.0, False),
    ("tobias", 11, "home", 12.0, False), ("frank", 12, "office", 1.3, False),
    ("carol", 13, "home", 16.0, False), ("judy", 14, "office", 1.7, False),
]
LEADS = [  # whose Mac it runs on, its project (one of PROJECTS), how many agents it starts with
    ("bob", "docs", 3), ("dave", "api", 2), ("erin", "infra", 4), ("grace", "ios", 1),
    ("djp3", "web", 4), ("djp3", "infra", 2), ("alice", "web", 3), ("alice", "api", 2),
    ("heidi", "docs", 2), ("ivan", "ios", 1), ("kenji", "billing", 4), ("mira", "web", 3),
    ("tobias", "api", 2), ("frank", "infra", 3), ("carol", "docs", 2), ("judy", "billing", 1),
]
DERP_MS = 31.0                   # extra one-way delay through the relay
REKEY_S = 120.0                  # WireGuard re-keys a session this old when it next sends
UNTAGGED_IP = "100.64.0.40"      # a teammate's second laptop, joined without the tag
REFUSED = {409: f"this grange does not carry the group {GROUP!r}", 503: "image out of date"}   # a refusal's words
ADMITTED = ("first", "restart", "readmit")           # how an entry came to be held (R5.23): pushed on (R6.12)


# ---- what gossip carries -------------------------------------------------------------------------
@dataclass(frozen=True)
class Told:
    """One grange's entry as a push carries it on (4.2, R6.12)."""
    gid: str
    incarnation: int
    counter: int
    leaving: bool = False


@dataclass(frozen=True)
class Key:
    """A key entry (4.4), without the key and the super user's signature over it."""
    lead: str
    serial: int
    removed: bool = False        # it is a removal: an entry with no key at all (R4.23)


@dataclass(frozen=True)
class Stmt:
    """A statement as its lead agent signed it (4.5), without the signature."""
    lead: str
    key_serial: int
    serial: int                  # 0 is no statement at all: only the key is known, and nothing is signed with it yet
    expires: float               # on the simulation's clock, which is every Mac's clock on the wall (R4.20, R4.21)
    agents: tuple = ()           # ((account, name, state), ...), in the order they were signed
    removed: bool = False        # with serial 0: what is known is that the key was removed (R4.23)

    @property
    def version(self) -> tuple:
        """Of two statements of one lead agent the greater is the newer (R4.19)."""
        return self.key_serial, self.serial


def size_of(thing) -> int:
    """How many bytes one thing a message carries adds to it."""
    if isinstance(thing, Stmt):
        return STATEMENT_BYTES + AGENT_BYTES * len(thing.agents)
    return KEY_BYTES if isinstance(thing, Key) else ENTRY_BYTES


def named(thing, outcome: str = "") -> tuple:
    """One thing a message carried, for Ev.carried."""
    if isinstance(thing, Told):
        return thing.gid, thing.counter, outcome
    return thing.lead, thing.serial, outcome


# ---- what the local grange holds and sees ---------------------------------------------------
@dataclass
class Entry:
    """Another grange's entry in the group's list, as this grange holds it (R4.5, R5.23)."""
    gid: str
    incarnation: int
    counter: int
    seen_at: float               # sim time a newer entry for it was last taken
    first_at: float              # when this incarnation came to be held
    admitted: str = "first"      # first · restart · readmit


@dataclass
class Known:
    """What this grange remembers of one lead agent (R4.14, R4.19)."""
    lead: str
    key_serial: int              # of the key entry remembered for it
    statement_serial: int = 0    # of the newest statement taken under that key; 0: none yet
    held: Optional[Stmt] = None  # the statement on the board; None: none is held
    taken_at: float = 0.0        # when that statement was taken here
    removed: bool = False        # that entry is a removal: the lead agent has no key (R4.23)


@dataclass
class Link:
    """One discovered address: the gossip core's view plus the sidecar's view of the peer."""
    addr: str
    ip: str
    hostname: str
    gid: Optional[str] = None    # binding, from the `sending_grange` of the last good exchange (R6.19)
    hint: bool = True            # online hint from the sidecar's status
    failed: bool = False         # R6.20 mark
    carries: Optional[bool] = None       # whether it carries the group: True once an exchange went well, False
                                         # once it has said it does not (R5.39), None until either
    discovered_at: float = 0.0
    # sidecar (tailscale status, ping)
    path: str = "direct"         # direct · derp
    cur_addr: str = ""           # the peer's UDP endpoint when direct
    latency_ms: float = 0.0
    rx: int = 0
    tx: int = 0
    handshake_at: float = 0.0
    # gossip core: the exchange ledger (R5.22)
    last_ok: Optional[float] = None
    last_fail: Optional[float] = None
    last_status: Optional[int] = None    # of the latest request: 200 / 204 / 403 / 409 / 503 / None for a timeout
    last_fail_status: Optional[int] = None       # of the last request sent there that failed
    last_error: str = ""                 # and its reason: `timeout`, or what the refusal said
    sent: Counter = field(default_factory=Counter)      # push · repair · probe
    recv: Counter = field(default_factory=Counter)      # push · repair
    fails: int = 0
    bytes_out: int = 0
    bytes_in: int = 0
    lag: Optional[int] = None    # key entries and statements it lacked at the last repair
    role: str = "outside"        # successor · neighbour · pool · outside


@dataclass
class Ev:
    """One line of what happened, as the local grange would log or count it."""
    t: float
    kind: str      # push-out push-in repair-out repair-in probe refused discover expire leave
                   # readmit restart join put key lapse path neighbours fresh mark sidecar
    peer: str      # a grange id, or an address when no binding exists; for put, key and lapse,
                   # the lead agent
    ok: bool = True
    status: Optional[int] = None
    out_b: int = 0
    in_b: int = 0
    rtt_ms: Optional[float] = None
    note: str = ""
    carried: tuple = ()          # ((id, number, outcome), ...): a grange with its counter, a key entry with
                                 # its serial, a statement with its serial. outcome: first · restart · readmit ·
                                 # live · dup · ignored · leaving · key · change · refresh · late

    @property
    def lane(self) -> str:
        return self.peer


@dataclass
class Sample:
    t: float
    seen_age: Optional[float]    # None: no entry held
    hint: bool
    failed: bool
    live: bool
    role: str
    path: str
    latency_ms: float
    beat: bool                   # its counter moved in this second (a heartbeat arrived)


@dataclass
class Me:
    gid: str = ME
    addr: str = f"100.64.0.5:{GOSSIP_PORT}"
    groups: tuple = (GROUP,)     # every group this grange carries
    incarnation: int = 1795040341941
    counter: int = 1
    cursor: int = 1              # of the board: it moves when a statement changes, expires or is dropped (R5.6)
    rejected: Counter = field(default_factory=lambda: Counter(
        proto=0, group=0, superuser=0, identity=0, key=0, statement=0, overflow=0))
    sent: Counter = field(default_factory=Counter)
    outstanding: int = 0
    duplicate_id: bool = False
    corrections: int = 0
    resumes: int = 0
    fresh_polls: int = 0
    fresh_unchanged: int = 0
    last_fresh: float = 0.0
    built: str = "bf6e87e"
    tag_commit: str = "bf6e87e"
    home_derp: str = "headscale"
    derp_ms: float = 9.0
    health: tuple = ()
    sidecar: str = "ok"          # ok · no-control · no-socket · logged-out · down (7788 unreachable)
    sidecar_since: Optional[float] = None
    restarts: int = 0            # make up after the sidecar stopped
    statements_put: int = 0      # statements taken through PUT /v1/statement since it started
    last_put: Optional[float] = None
    longpolls: int = 1           # frolic's long-poll held open
    last_gossip: Optional[float] = None


class Sim:
    def __init__(self, seed: int = 7):
        self.rng = random.Random(seed)
        self.agent_rng = random.Random(f"farms {seed}")  # who the agents are; never the events' generator. The
                                                         # seed's wording is from when a farm reported them
        self._pr = 40                    # the last made-up pull request number
        self.now = 0.0
        self._q: list = []
        self._seq = 0
        self.team = {gid: G(gid, o, w, ms, rel, incarnation=1795040000000 + o * 7919,
                            hb_phase=(o * 1.37) % HEARTBEAT)
                     for gid, o, w, ms, rel in TEAM}
        self.team_leads: dict = {}       # lead agent id -> LA
        self.me = Me()
        self.entries: dict = {}          # grange id -> Entry
        self.forget: dict = {}           # grange id -> ((incarnation, counter), when, expired · left)
        self.leads: dict = {}            # lead agent id -> Known
        self.links: dict = {}            # addr -> Link
        self.neighbours: list = []       # addresses
        self.events: deque = deque(maxlen=2000)
        self.history: dict = {}          # gid -> deque[Sample]
        self.rate: deque = deque(maxlen=300)   # (t, out_bytes, in_bytes) per second
        self.path_bytes = Counter()      # direct · derp, sidecar totals
        self.reach: dict = {}            # gid -> seconds after the last change put here it was known to hold it
        self.reach_of: Optional[tuple] = None   # that change: (lead agent id, (key serial, statement serial))
        self.reach_at: Optional[float] = None
        self.prop: deque = deque(maxlen=60)     # (t, origin, seconds until it reached us, copies)
        self._sec_out = 0
        self._sec_in = 0
        self._last_second = -1
        self._beats: set = set()
        self._logged_refusals: set = set()
        self._held = {gid: {} for gid in self.team if gid != ME}     # the truth of what every other grange
                                                                     # holds: lead agent id -> Stmt
        self._keys: dict = {}            # lead agent id -> the serial of the last key the super user signed for it
        self._no_key: set = set()        # the lead agents for which that last entry is a removal
        self._told: set = set()          # granges of another group that have been told this one's groups
        self.listeners: list = []

        # judy and carol are not around at t=0
        self.team["carol"].present = self.team["carol"].running = False
        self.team["judy"].present = self.team["judy"].running = False
        self.team["judy"].group = "proto-judy"
        # start: everyone known, as if the mesh had been up a while. A counter is a heartbeat
        # every ten seconds since the incarnation (R6.2), and the rest is in keeping
        up = (EPOCH_MS - self.me.incarnation) / 1000.0
        self.me.counter = 1 + int(up / HEARTBEAT)
        for g in self.team.values():
            g.counter = 1 + int((EPOCH_MS - g.incarnation) / 1000.0 / HEARTBEAT)
            if g.gid == ME or not g.present:
                continue
            self.entries[g.gid] = Entry(g.gid, g.incarnation, g.counter, 0.0, -3600.0)
        for home, project, agents in LEADS:
            g = self.team[home]
            la = LA(lead_id(home, project), home, project, account=home, starts=agents, group=g.group,
                    running=g.present)
            self.team_leads[la.lid] = la
            if not la.running:
                continue
            la.roster = self._sessions(la)
            la.serial = self.agent_rng.randrange(180, 400)
            signed = -self.rng.uniform(0, RESIGN_S)      # every grange holds its last statement
            stmt = Stmt(la.lid, la.key_serial, la.serial, signed + TERM_S, self._listed(la))
            self._keys[la.lid] = la.key_serial
            for held in self._held.values():
                held[la.lid] = stmt
            self.leads[la.lid] = Known(la.lid, la.key_serial, la.serial, stmt, signed)
            self.at(stmt.expires, self._lapse, stmt)
            self.at(signed + RESIGN_S, self._sign, la.lid, la.turn)
            if home == ME:
                self.me.statements_put += int(up / RESIGN_S)
                self.me.last_put = signed if self.me.last_put is None else max(signed, self.me.last_put)
        self.me.cursor = 1 + int(up / 55.0) * len(self.leads)
        self._discover(quiet=True)
        for link in self.links.values():
            link.gid = link.hostname[len("grange-"):]
            link.carries = True
        self._recompute(quiet=True)
        self._schedule_all()

    # ------------------------------------------------------------------ scheduling
    def at(self, t: float, fn: Callable, *args) -> None:
        self._seq += 1
        heapq.heappush(self._q, (t, self._seq, fn, args))

    def every(self, start: float, period: float, fn: Callable, *args) -> None:
        def run(*a):
            fn(*a)
            self.at(self.now + period, run, *a)
        self.at(start, run, *args)

    def advance(self, to: float) -> None:
        while self._q and self._q[0][0] <= to:
            t, _, fn, args = heapq.heappop(self._q)
            self._tick_seconds(t)
            self.now = t
            fn(*args)
        self._tick_seconds(to)
        self.now = to

    def _tick_seconds(self, t: float) -> None:
        while self._last_second + 1 <= t:
            self._last_second += 1
            self.now = float(self._last_second)
            self._second()

    def _schedule_all(self) -> None:
        self.every(0.7, REPAIR_S, self._my_repair_tick)
        self.every(0.0, DISCOVERY_S, self._my_discovery_tick)
        self.every(4.0, 30.0, self._fresh_poll)
        for g in self.team.values():
            if g.gid != ME:
                self.every(g.hb_phase, HEARTBEAT, self._heartbeat, g.gid)
                self.every(1.3 + (g.octet * 0.61) % REPAIR_S, REPAIR_S, self._their_repair_tick, g.gid)
        for lid in self.team_leads:
            self.at(self.rng.expovariate(1 / 50.0), self._change, lid)
        self.every(self.me.incarnation % 10 / 1.0, HEARTBEAT, self._my_heartbeat)
        mine, other = lead_id(ME, "web"), lead_id(ME, "infra")
        rekeyed, quiet = lead_id("alice", "web"), lead_id("kenji", "billing")
        left = lead_id("carol", "docs")
        for base in range(0, 40):
            o = base * LOOP
            for t, fn, args in [
                (20, self._change, (mine, True)), (35, self._lid, ("frank", False)),
                (185, self._hint, ("frank", False)), (210, self._lid, ("frank", True)),
                (50, self._path, ("tobias", True)), (140, self._path, ("tobias", False)),
                (60, self._judy, (True,)), (225, self._judy, (False,)),
                (68, self._key, (rekeyed,)), (74, self._rekeyed, (rekeyed,)),
                (80, self._carol, (True,)), (235, self._carol, (False,)), (10, self._remove, (left,)),
                (110, self._lead_stops, (quiet, True)), (190, self._lead_stops, (quiet, False)),
                (125, self._restart_leave, ("bob",)), (131, self._restart_back, ("bob",)),
                (150, self._untagged, ()), (160, self._stale, ("mira", True)), (162, self._change, (other, True)),
                (88, self._sidecar, ("no-control",)), (108, self._sidecar, ("ok",)),
                (112, self._sidecar, ("no-socket",)), (132, self._sidecar, ("ok",)),
                (196, self._container, (False,)), (211, self._container, (True,)),
                (230, self._stale, ("mira", False)),
            ]:
                self.at(o + t, fn, *args)

    # ------------------------------------------------------------------ helpers
    def log(self, ev: Ev) -> Ev:
        self.events.append(ev)
        self._sec_out += ev.out_b
        self._sec_in += ev.in_b
        link = self.link_for(ev.peer)
        if link is not None:
            link.bytes_out += ev.out_b
            link.bytes_in += ev.in_b
            overhead = 1.18
            link.tx += int(ev.out_b * overhead) + 64
            link.rx += int(ev.in_b * overhead) + 64
            self.path_bytes[link.path] += int((ev.out_b + ev.in_b) * overhead) + 128
            if ev.ok and (ev.out_b or ev.in_b) and ev.t - link.handshake_at > REKEY_S:
                link.handshake_at = ev.t              # traffic on an old session re-keys it
        for fn in self.listeners:
            fn(ev)
        return ev

    def link_for(self, who: str) -> Optional[Link]:
        if who in self.links:
            return self.links[who]
        for link in self.links.values():
            if link.gid == who or link.hostname == f"grange-{who}":
                return link
        return None

    def lat(self, a: str, b: str) -> float:
        """One-way seconds between two granges."""
        ga, gb = self.team[a], self.team[b]
        ms = ga.access_ms + gb.access_ms + (DERP_MS if (ga.relayed or gb.relayed) else 0.0)
        return ms / 1000.0

    def wall_ms(self, t: Optional[float] = None) -> int:
        """The clock on the wall at sim time `t`, or now, in milliseconds since 1970: what a
        grange takes its incarnation from when it starts (R6.17), and what a statement's
        `expires_at` is written in (R4.20). Every clock in the demo is right (R4.21)."""
        return EPOCH_MS + int(round((self.now if t is None else t) * 1000))

    def _session(self, project: str) -> str:
        """A made-up session name no lead agent has yet: project, pull request, what it is about."""
        self._pr += self.agent_rng.randrange(1, 9)
        return f"{project}-pr-{self._pr} {self.agent_rng.choice(TASKS)}"

    def _sessions(self, la: LA) -> list:
        """The sessions a lead agent starts with, (name, state)."""
        return [(self._session(la.project), self.agent_rng.choices(STATES, (5, 1, 4))[0]) for _ in range(la.starts)]

    @staticmethod
    def _listed(la: LA) -> tuple:
        """A lead agent's agents as it signs them: (account, name, state) each (4.1)."""
        return tuple((la.account, name, state) for name, state in la.roster)

    def _agents_change(self, la: LA, agents: int) -> None:
        """A lead agent's agents changed and it now has `agents`. When the count stayed as it
        was, and half the time anyway, one of its sessions changes state; then they are brought
        to that many: one starts, or an idle one ends. Only agent_rng is drawn from."""
        rng, roster = self.agent_rng, la.roster
        if roster and (len(roster) == agents or rng.random() < 0.5):
            i = rng.randrange(len(roster))
            name, state = roster[i]
            roster[i] = (name, rng.choice(MOVES[state]))
        while len(roster) < agents:
            roster.append((self._session(la.project), "busy"))
        while len(roster) > agents:
            idle = [i for i, (_, state) in enumerate(roster) if state == "idle"]
            roster.pop(rng.choice(idle) if idle else rng.randrange(len(roster)))

    def list_bytes(self) -> int:
        """A repair's request or answer with nothing more in it: the whole list of granges, this
        grange's own entry included, and the digest of lead agents (R5.10)."""
        return MESSAGE_BYTES + ENTRY_BYTES * (len(self.entries) + 1) + DIGEST_BYTES * len(self.leads)

    def live_addrs(self) -> list:
        """The group's live set (R6.10): an unexpired entry or an online hint, no failed mark,
        and not known to carry other groups than this one."""
        ids = set(self.entries)
        return sorted(a for a, l in self.links.items()
                      if not l.failed and l.carries is not False and ((l.gid in ids) or l.hint))

    def _recompute(self, quiet: bool = False) -> None:
        live = self.live_addrs()
        new = choose_neighbours(ME, self.me.addr, live)
        if new != self.neighbours:
            gone = [a for a in self.neighbours if a not in new]
            came = [a for a in new if a not in self.neighbours]
            self.neighbours = new
            if not quiet and (gone or came):
                name = lambda a: self.links[a].gid or a  # noqa: E731
                self.log(Ev(self.now, "neighbours", ME, note=" ".join(
                    [f"+{name(a)}" for a in came] + [f"−{name(a)}" for a in gone])))
        for a, l in self.links.items():
            if a == (new[0] if new else None):
                l.role = "successor"
            elif a in new:
                l.role = "neighbour"
            elif a in live:
                l.role = "pool"
            else:
                l.role = "outside"

    def overlay(self) -> dict:
        """Every grange's neighbours as R6.10 picks them, assuming each sees our live set.
        Keys and values are grange ids; computed from addresses and bindings alone."""
        live = [a for a in self.live_addrs()] + [self.me.addr]
        by_addr = {a: (self.links[a].gid if a in self.links else ME) for a in live}
        out = {}
        for a in live:
            gid = by_addr[a]
            if gid is None:
                continue
            out[gid] = [by_addr[n] for n in choose_neighbours(gid, a, [x for x in live if x != a])]
        return out

    def _true_neighbours(self, gid: str) -> list:
        """What a grange really picks, from the granges really in the mesh."""
        mesh = [g for g in self.team.values() if g.in_mesh or g.gid == ME]
        own = self.team[gid]
        live = [g.addr for g in mesh if g.gid != gid]
        by_addr = {g.addr: g.gid for g in mesh}
        return [by_addr[a] for a in choose_neighbours(gid, own.addr, live)]

    def _status_from(self, gid: str) -> Optional[int]:
        """What an exchange to this grange gets: None is a timeout."""
        g = self.team[gid]
        if not g.present or not g.running:
            return None
        if g.stale_image:
            return 503
        if g.group != GROUP:
            return 409
        return 200

    # ------------------------------------------------------------------ discovery & marks
    def _discover(self, quiet: bool = False) -> None:
        seen = set()
        for g in self.team.values():
            if g.gid == ME or not g.present:
                continue
            seen.add(g.addr)
            link = self.links.get(g.addr)
            if link is None:
                link = Link(g.addr, g.ip, f"grange-{g.gid}", discovered_at=self.now,
                            handshake_at=self.now - self.rng.uniform(0, REKEY_S))
                self.links[g.addr] = link
                if not quiet:
                    self.log(Ev(self.now, "discover", g.gid, note=f"{g.ip} tagged, online"))
            if link.hint != g.hint and not quiet:
                self.log(Ev(self.now, "discover", link.gid or g.gid,
                            note=f"hint {'online' if g.hint else 'offline'}"))
            link.hint = g.hint
            if g.hint and link.failed:
                link.failed = False              # R6.20: the refresh reporting it online
            link.path = "derp" if g.relayed else "direct"
            link.cur_addr = "" if g.relayed else f"192.168.{1 if g.where == 'office' else 40 + g.octet}.{20 + g.octet}:41641"
            link.latency_ms = 2 * self.lat(ME, g.gid) * 1000 + self.rng.uniform(0.1, 0.6)
        for a in [a for a in self.links if a not in seen]:
            del self.links[a]                    # and its ledger with it (R5.22)

    def _failed(self, link: Link, status: Optional[int], error: str) -> None:
        """A request sent to an address did not get a 2xx answer (R6.20). The address is marked
        failed for it, unless it answered 409 because it carries other groups than this one,
        which is the only 409 the demo has: then it is known not to carry this group, which no
        refresh should undo, and it is outside the live set without a mark (R5.39)."""
        link.fails += 1
        link.last_fail = self.now
        link.last_status = link.last_fail_status = status
        link.last_error = error
        if status == 409:
            if link.carries is not False:
                link.carries = False
                self._recompute()
            return
        was, link.failed = link.failed, True
        if not was:
            self.log(Ev(self.now, "mark", link.gid or link.addr, ok=False, status=status,
                        note="timeout" if status is None else f"answered {status}"))
            self._recompute()

    def _ok(self, link: Link, gid: str, status: int) -> None:
        link.failed = False
        link.carries = True
        link.last_ok = self.now
        link.last_status = status
        if link.gid != gid:
            link.gid = gid
        self.me.last_gossip = self.now

    # ------------------------------------------------------------------ our timers
    @property
    def down(self) -> bool:
        return self.me.sidecar == "down"

    def _my_discovery_tick(self) -> None:
        if self.down:
            return
        if self.me.sidecar == "no-socket":           # a failed refresh keeps the last list
            self.log(Ev(self.now, "discover", ME, ok=False,
                        note="refresh failed: the sidecar's LocalAPI does not answer; kept the last list"))
        else:
            self._discover()
        self._recompute()
        outside = [a for a, l in self.links.items() if l.role == "outside" and l.carries is not False]
        if outside:                                  # the probe; never to one that carries other groups (R5.39)
            self._repair_to(self.rng.choice(outside), "probe")

    def _my_repair_tick(self) -> None:
        if self.down:
            return
        live = self.live_addrs()
        if not live:
            outside = [a for a, l in self.links.items() if l.carries is not False]
            if outside:
                self._repair_to(self.rng.choice(outside), "probe")
            return
        self._repair_to(self.rng.choice(live), "repair")     # from the whole live set, neighbours included (R6.10)

    def _my_heartbeat(self) -> None:
        if not self.down:
            self.me.counter += 1

    def _fresh_poll(self) -> None:
        if self.down:
            return
        self.me.fresh_polls += 1
        self.me.fresh_unchanged += 1
        self.me.last_fresh = self.now
        self.log(Ev(self.now, "fresh", ME, status=304, note="tag unchanged (304, free)"))

    # ------------------------------------------------------------------ exchanges we start
    def _repair_to(self, addr: str, kind: str) -> None:
        link = self.links.get(addr)
        if link is None:
            return
        g = next((x for x in self.team.values() if x.addr == addr), None)
        if g is None:
            return
        link.sent[kind] += 1
        self.me.sent[kind] += 1
        req = self.list_bytes()
        status = self._status_from(g.gid)
        if status is None:
            self.at(self.now + CONNECT_TIMEOUT, self._repair_timeout, link, kind)
            return
        rtt = 2 * self.lat(ME, g.gid) + self.rng.uniform(0.002, 0.009)
        if status != 200:
            self.at(self.now + rtt, self._repair_refused, link, kind, status, req, rtt)
            return
        self.at(self.now + rtt, self._repair_back, link, g.gid, kind, req, rtt, self._digest())

    def _repair_timeout(self, link: Link, kind: str) -> None:
        self.log(Ev(self.now, "probe" if kind == "probe" else "repair-out", link.gid or link.addr,
                    ok=False, out_b=0, rtt_ms=CONNECT_TIMEOUT * 1000, note="timeout"))
        self._failed(link, None, "timeout")

    def _repair_refused(self, link: Link, kind: str, status: int, req: int, rtt: float) -> None:
        self.log(Ev(self.now, "probe" if kind == "probe" else "repair-out", link.gid or link.addr,
                    ok=False, status=status, out_b=req, in_b=180, rtt_ms=rtt * 1000, note=REFUSED.get(status, "")))
        self._failed(link, status, REFUSED.get(status, f"HTTP {status}"))

    def _repair_back(self, link: Link, gid: str, kind: str, req: int, rtt: float, digest: dict) -> None:
        """The answer to a repair this grange asked for (R5.10): the peer's whole list of
        granges, its digest of lead agents, and the key entries and statements that the digest
        in the request showed this grange to lack. What the answer's digest shows the peer to
        lack follows in one push."""
        self._ok(link, gid, 200)
        self._note_reach(gid)
        brought = self._newer_there(gid, digest)
        heard, fresh = self._hear_list(gid)
        carried, more = self._absorb(brought, gid)
        lacks = self._newer_here(gid)
        link.lag = len(lacks)
        self.log(Ev(self.now, "probe" if kind == "probe" else "repair-out", gid, status=200, out_b=req,
                    in_b=self.list_bytes() + sum(map(size_of, brought)), rtt_ms=rtt * 1000,
                    carried=tuple(heard + carried),
                    note=f"the answer brought {len(brought)} of the lead agents' key entries and statements" if brought else ""))
        self._pass_on(fresh + more, link.addr, f"forward from {gid}")
        if lacks:
            self.at(self.now + 0.004, self._push_to, link.addr, lacks, "follow-up")

    def _hear_list(self, peer: str) -> tuple:
        """What a peer's whole list of granges brings (R4.5): each grange on it is made known,
        replaced after a restart, brought back, or kept alive. Returns what was taken, for
        Ev.carried, and the entries that are to be pushed on (R6.12)."""
        carried, fresh = [], []
        for g in self.team.values():
            if g.gid == ME or not g.in_mesh:
                continue
            if g.gid == peer or self._knows(peer, g.gid):
                how = self._accept(g.gid, source=peer)
                if how in ADMITTED:
                    told = Told(g.gid, g.incarnation, g.counter)
                    carried.append(named(told, how))
                    fresh.append(told)
        return carried, fresh

    def _knows(self, holder: str, gid: str) -> bool:
        """Does `holder` hold gid's current counter? Close enough: if both are in the mesh."""
        h = self.team.get(holder)
        return h is not None and h.in_mesh

    def _digest(self) -> dict:
        """This grange's digest of lead agents, as a repair carries it (R5.40): for each one a
        key entry is remembered for, its serial and that of the newest statement taken under it."""
        return {lid: (k.key_serial, k.statement_serial) for lid, k in self.leads.items()}

    def _newer_there(self, peer: str, digest: dict) -> list:
        """The key entries and statements `peer` holds that a digest of this grange's shows it
        to lack (R5.40): each key entry with a higher serial or for a lead agent not listed, and
        each statement that is newer and has not expired. Key entries first, since a statement
        needs its entry (R5.41)."""
        keys, statements = [], []
        for lid, st in sorted(self._held[peer].items()):
            mine = digest.get(lid)
            if mine is None or st.key_serial > mine[0]:
                keys.append(Key(lid, st.key_serial, st.removed))
            if st.serial and st.expires > self.now and (mine is None or st.version > mine):
                statements.append(st)
        return keys + statements

    def _newer_here(self, peer: str) -> list:
        """Those this grange holds that `peer` lacks, by the peer's digest."""
        theirs, keys, statements = self._held[peer], [], []
        for lid, k in sorted(self.leads.items()):
            t = theirs.get(lid)
            if t is None or k.key_serial > t.key_serial:
                keys.append(Key(lid, k.key_serial, k.removed))
            if k.held is not None and (t is None or k.held.version > t.version):
                statements.append(k.held)
        return keys + statements

    def _note_reach(self, peer: str) -> None:
        """A peer's digest shows whether it holds the last change put here."""
        if self.reach_at is None or peer in self.reach:
            return
        lid, version = self.reach_of
        theirs = self._held[peer].get(lid)
        if theirs is not None and theirs.version >= version:
            self.reach[peer] = self.now - self.reach_at

    def _push_to(self, addr: str, things: list, why: str = "") -> None:
        link = self.links.get(addr)
        if link is None:
            return
        g = next((x for x in self.team.values() if x.addr == addr), None)
        if g is None:
            return
        link.sent["push"] += 1
        self.me.sent["push"] += 1
        size_ = MESSAGE_BYTES + sum(map(size_of, things))
        status = self._status_from(g.gid)
        carried = tuple(named(x) for x in things)
        if status is None:
            self.at(self.now + CONNECT_TIMEOUT, self._push_failed, link, None, size_, carried, why)
            return
        rtt = 2 * self.lat(ME, g.gid) + self.rng.uniform(0.001, 0.004)
        if status != 200:
            self.at(self.now + rtt, self._push_failed, link, status, size_, carried, why)
            return
        self.at(self.now + rtt, self._push_done, link, g.gid, size_, tuple(things), rtt, why)

    def _push_done(self, link, gid, size_, things, rtt, why) -> None:
        self._ok(link, gid, 204)
        self.log(Ev(self.now, "push-out", gid, status=204, out_b=size_, rtt_ms=rtt * 1000,
                    carried=tuple(named(x) for x in things), note=why))
        self._gave(gid, things)
        if self.reach_at is not None and gid not in self.reach and any(
                isinstance(x, Stmt) and (x.lead, x.version) == self.reach_of for x in things):
            self.reach[gid] = self.now - self.reach_at

    def _push_failed(self, link, status, size_, carried, why) -> None:
        error = "timeout" if status is None else REFUSED.get(status, f"HTTP {status}")
        self.log(Ev(self.now, "push-out", link.gid or link.addr, ok=False, status=status,
                    out_b=0 if status is None else size_, carried=carried,
                    rtt_ms=CONNECT_TIMEOUT * 1000 if status is None else None, note=error))
        self._failed(link, status, error)

    def _pass_on(self, things: list, source: Optional[str], why: str) -> None:
        """What was just taken goes on once, in one push to every neighbour but the address it
        came from (R6.12, R6.23)."""
        if not things:
            return
        for a in list(self.neighbours):
            if a != source:
                self._push_to(a, things, why)

    # ------------------------------------------------------------------ the Store
    def _accept(self, gid: str, source: str) -> str:
        """Take a grange's entry as it stands (R4.5). Says how: first, restart or readmit when it
        came to be held (R5.23), live for a heartbeat, dup for nothing newer, ignored when the
        forget map remembers as much (R6.6). No board changes for it and no cursor moves (R5.6)."""
        g = self.team[gid]
        e = self.entries.get(gid)
        if e is None:
            fg = self.forget.get(gid)
            if fg is not None and (g.incarnation, g.counter) <= fg[0]:
                return "ignored"
            how = "first" if fg is None else ("restart" if g.incarnation > fg[0][0] else "readmit")
            self.forget.pop(gid, None)
            self.entries[gid] = Entry(gid, g.incarnation, g.counter, self.now, self.now, how)
            self._beats.add(gid)
            if how == "first" and gid in ("carol",):
                self.log(Ev(self.now, "join", gid, note=f"first entry, via {source}"))
            elif how != "first":
                self.log(Ev(self.now, how, gid, note=f"incarnation {'new' if how == 'restart' else 'same'}, via {source}"))
            self._recompute()
            return how
        if g.incarnation > e.incarnation:                # R6.7: a new life of the same grange
            e.incarnation, e.counter, e.admitted = g.incarnation, g.counter, "restart"
            e.seen_at = e.first_at = self.now
            self.log(Ev(self.now, "restart", gid, note=f"new incarnation, via {source}"))
            self._beats.add(gid)
            return "restart"
        if g.incarnation == e.incarnation and g.counter > e.counter:     # a heartbeat (R6.2)
            e.counter, e.seen_at = g.counter, self.now
            self._beats.add(gid)
            return "live"
        return "dup"

    def _take_key(self, lid: str, serial: int, source: Optional[str], removed: bool = False) -> bool:
        """A key entry, put to this grange or come by gossip (R4.14): taken when it is the
        first for its lead agent or has a higher serial. A higher serial drops the statement
        the older key signed, so the lead agent is off the board until it signs with the new
        one. A removal is taken in the same way and is remembered as the newest entry, with
        no key for anything to be signed with (R4.23). True when it was taken, and so is to
        be pushed on (R6.23)."""
        k = self.leads.get(lid)
        if k is not None and serial <= k.key_serial:
            return False
        dropped = k is not None and k.held is not None
        if k is None:
            self.leads[lid] = Known(lid, serial, removed=removed)
        else:
            k.key_serial, k.statement_serial, k.held, k.removed = serial, 0, None, removed
        if dropped:
            self.me.cursor += 1
        self.log(Ev(self.now, "key", lid, note=("removal, " if removed else "") + f"key serial {serial}, " + (
            "put to this grange" if source is None else f"via {source}") + (
            ": the statement the older key signed is dropped" if dropped else "")))
        return True

    def _take(self, stmt: Stmt) -> str:
        """A statement, put to this grange or come by gossip (R4.19, R5.3). change: its agents
        differ from those of the one it replaces, or it is the first held of its lead agent,
        so the cursor moves and it is to be pushed on. refresh: the same agents signed again,
        which moves nothing. late: it is passed over (R5.41), being no newer than the newest
        taken, signed with a key that is not the one remembered, or expired."""
        k = self.leads.get(stmt.lead)
        if k is None or stmt.key_serial != k.key_serial:
            return "late"
        if stmt.serial <= k.statement_serial or stmt.expires <= self.now:
            return "late"
        change = k.held is None or Counter(k.held.agents) != Counter(stmt.agents)
        k.statement_serial, k.held, k.taken_at = stmt.serial, stmt, self.now
        self.at(stmt.expires, self._lapse, stmt)
        if change:
            self.me.cursor += 1
        return "change" if change else "refresh"

    def _lapse(self, stmt: Stmt) -> None:
        """A statement's time has come (R4.20): if it is still the one held, it is dropped, the
        cursor moves, and its lead agent is off the board."""
        k = self.leads.get(stmt.lead)
        if self.down or k is None or k.held is not stmt:
            return
        k.held = None
        self.me.cursor += 1
        self.log(Ev(self.now, "lapse", stmt.lead, ok=False,
                    note=f"statement {stmt.serial} expired, and its lead agent signed no other"))

    def _absorb(self, things, source: str) -> tuple:
        """Take what a message brought, in the order R5.41 gives: entries of granges, then key
        entries, then statements. Returns what became of each, for Ev.carried, and those that
        are to be pushed on (R6.12, R6.23)."""
        carried, fresh = [], []
        for x in things:
            if isinstance(x, Told):
                how = self._accept(x.gid, source)
                new = how in ADMITTED
            elif isinstance(x, Key):
                new = self._take_key(x.lead, x.serial, source, x.removed)
                how = "key" if new else "late"
            else:
                how = self._take(x)
                new = how == "change"
            carried.append(named(x, how))
            if new:
                fresh.append(x)
        return carried, fresh

    def _gave(self, gid: str, things) -> None:
        """Another grange now holds what a message brought it of the lead agents: a newer key
        entry, which drops the statement the older key signed there as well, and a newer
        statement."""
        held = self._held.get(gid)
        if held is None:
            return
        for x in things:
            if isinstance(x, Key):
                if x.lead not in held or x.serial > held[x.lead].key_serial:
                    held[x.lead] = Stmt(x.lead, x.serial, 0, 0.0, removed=x.removed)
            elif isinstance(x, Stmt):
                if x.lead not in held or x.version > held[x.lead].version:
                    held[x.lead] = x

    def _merge(self, a: str, b: str) -> None:
        """A repair between two other granges: each comes to hold the newer of what the two
        held of every lead agent (R5.40). This is how a statement signed again crosses the mesh."""
        ha, hb = self._held[a], self._held[b]
        for lid in ha.keys() | hb.keys():
            x, y = ha.get(lid), hb.get(lid)
            ha[lid] = hb[lid] = x if y is None or (x is not None and x.version >= y.version) else y

    # ------------------------------------------------------------------ their timers
    def _heartbeat(self, gid: str) -> None:
        g = self.team[gid]
        if g.running and not g.stale_image:
            g.counter += 1

    def _their_repair_tick(self, gid: str) -> None:
        """Another grange's repair tick. Its peer is drawn from its whole live set (R6.10): when
        that is this grange the exchange lands here, and otherwise it is between the two of them."""
        g = self.team[gid]
        if not g.present or not g.running or g.stale_image:
            return
        if g.group != GROUP:
            # A build that carries a group of its own and no other (R6.21). It found this grange
            # by the tag and takes it to carry its group until told otherwise: its first message
            # here is refused 409 with the groups this grange does carry, and it sends no more (R5.39)
            if gid in self._told or self.down or self.rng.random() >= 0.18:
                return
            if self.me.sidecar == "no-socket":
                self._refused(g.ip, "identity", 403, "whois failed: the sidecar's LocalAPI does not answer")
                return
            self._told.add(gid)
            self._refused(g.ip, "group", 409, f"this grange does not carry the group {g.group!r}")
            return
        mesh = [x.gid for x in self.team.values() if (x.in_mesh or x.gid == ME) and x.gid != gid]
        pick = self.rng.choice(mesh) if mesh else None
        if pick == ME:
            self._repair_from(gid)
        elif pick is not None:
            self._merge(gid, pick)

    def _repair_from(self, gid: str) -> None:
        """A repair another grange asks of this one (R5.10). Its request carries its whole list
        of granges and its digest of lead agents; the answer carries what the digest shows it
        to lack, and it then pushes here what this grange's digest shows this one to lack."""
        link = self.link_for(gid)
        if link is None or self.down:
            return
        if self.me.sidecar == "no-socket":
            self._refused(self.team[gid].ip, "identity", 403, "whois failed: the sidecar's LocalAPI does not answer")
            return
        link.recv["repair"] += 1
        rtt = 2 * self.lat(ME, gid)
        self._ok(link, gid, 200)
        self._note_reach(gid)
        asked = self.list_bytes()
        heard, fresh = self._hear_list(gid)
        lacks = self._newer_here(gid)
        self._gave(gid, lacks)
        link.lag = len(lacks)
        self.log(Ev(self.now, "repair-in", gid, status=200, in_b=asked,
                    out_b=self.list_bytes() + sum(map(size_of, lacks)), rtt_ms=rtt * 1000, carried=tuple(heard),
                    note=f"the answer took it {len(lacks)} of the lead agents' key entries and statements" if lacks else ""))
        self._pass_on(fresh, link.addr, f"forward from {gid}")
        brought = self._newer_there(gid, self._digest())
        if brought:
            self.at(self.now + rtt / 2 + 0.004, self._push_in, gid, tuple(brought), "follow-up")

    def _startup(self, gid: str) -> None:
        """A grange that has just started repairs at once with its neighbours (6.1, step 5), and
        so does one that has just woken (R6.22): what each side lacked of the lead agents, the
        other gives it. A repair of those that lands on this grange is one like any other."""
        for n in self._true_neighbours(gid):
            if n == ME:
                self._repair_from(gid)
            else:
                self._merge(gid, n)

    # ------------------------------------------------------------------ the lead agents
    def _change(self, lid: str, scripted: bool = False) -> None:
        """A lead agent's agents change: one starts, one ends, one changes state. It signs the
        new list at once (R5.2)."""
        la = self.team_leads[lid]
        if not scripted:
            self.at(self.now + self.rng.expovariate(1 / (55.0 if la.home != ME else 70.0)), self._change, lid)
        if not la.running:
            return
        step = self.rng.choice((-1, 1) if la.home == ME else (-1, 0, 1))
        self._agents_change(la, max(1 if la.home == ME else 0, min(9, len(la.roster) + step)))
        self._sign(lid)

    def _takes(self, la: LA) -> bool:
        """Whether the grange on its Mac would take a statement of this lead agent now (R5.1):
        it answers, its image is current, and the key entry it remembers for the lead agent is
        the one that signs."""
        if la.home == ME:
            known = None if self.down else self.leads.get(la.lid)
            return known is not None and known.key_serial == la.key_serial
        g = self.team[la.home]
        there = self._held[la.home].get(la.lid) if g.present and g.running and not g.stale_image else None
        return there is not None and there.key_serial == la.key_serial

    def _sign(self, lid: str, turn: Optional[int] = None) -> None:
        """A lead agent signs the list of its agents as a statement that stands for TERM_S, and
        puts it to the grange on its Mac (5.1). It does so at every change in its agents, and
        again when a third of the term has passed with none (R4.20, R5.2). While its grange
        does not take what it signs, it tries again every RETRY_S."""
        la = self.team_leads[lid]
        if turn is not None and turn != la.turn:
            return                               # it has signed since this timer was set
        if not la.running or la.group != GROUP:
            return                               # one that speaks in another group is not heard of here (R4.18)
        la.turn += 1
        if not self._takes(la):
            self.at(self.now + RETRY_S, self._sign, lid, la.turn)
            return
        la.serial += 1
        stmt = Stmt(lid, la.key_serial, la.serial, self.now + TERM_S, self._listed(la))
        self.at(self.now + RESIGN_S, self._sign, lid, la.turn)
        if la.home == ME:
            self._put(stmt)
            return
        was, self._held[la.home][lid] = self._held[la.home][lid], stmt
        stands = was.serial > 0 and was.expires > self.now       # what its grange held of it until now
        if not (stands and Counter(was.agents) == Counter(stmt.agents)):
            self._spread(la.home, stmt)          # a change is pushed at once and forwarded once (R5.3, R6.23);
                                                 # a refresh spreads by repair alone (R5.40)

    def _put(self, stmt: Stmt) -> None:
        """A lead agent on this Mac puts a statement to this grange (PUT /v1/statement). A
        change moves the cursor and is pushed to the neighbours at once; a refresh is neither."""
        self.me.statements_put += 1
        self.me.last_put = self.now
        how = self._take(stmt)
        self.log(Ev(self.now, "put", stmt.lead, status=204, carried=(named(stmt, how),),
                    note=f"statement {stmt.serial}, {len(stmt.agents)} agent(s): " + (
                        "a change, pushed" if how == "change" else "the same agents signed again, not pushed")))
        if how != "change":
            return
        self.reach, self.reach_of, self.reach_at = {}, (stmt.lead, stmt.version), self.now
        self._pass_on([stmt], None, "a change put here")
        self._spread(ME, stmt)

    def _key(self, lid: str, removed: bool = False) -> None:
        """The group's super user signs a key for a lead agent, its first or one in place of the
        last, and puts the entry to this grange (PUT /v1/key). It is pushed at once (R6.23). A
        higher serial drops, on every grange, the statement the older key signed (R4.14). With
        `removed` the entry is a removal: it has the next serial and no key (R4.23)."""
        if self.down:
            return
        self._keys[lid] = self._keys.get(lid, 0) + 1
        (self._no_key.add if removed else self._no_key.discard)(lid)
        key = Key(lid, self._keys[lid], removed)
        self._take_key(lid, key.serial, None, removed)
        self._pass_on([key], None, "a removal put here" if removed else "a key entry put here")
        self._spread(ME, key)

    def _remove(self, lid: str) -> None:
        """The group's super user removes a lead agent's key (R4.23). Every grange drops the
        statement that key signed and remembers the removal, so the lead agent is on no board
        and no older key of its is taken again. Nothing happens where it has no key to remove."""
        if lid in self._keys and lid not in self._no_key:
            self._key(lid, removed=True)

    def _rekeyed(self, lid: str) -> None:
        """A lead agent is given the private key of its newest entry and signs with it: the
        statements under a new key count from 1 again (4.6, step 8)."""
        la = self.team_leads[lid]
        if la.key_serial != self._keys.get(lid, la.key_serial):
            la.key_serial, la.serial = self._keys[lid], 0
        self._sign(lid)

    def _spread(self, origin: str, thing) -> None:
        """Forward-once over every grange's real neighbours (Dijkstra on per-hop latency): how an
        entry that makes a grange known, a newer key entry or a changed statement crosses the
        mesh (R6.12, R6.23). Every grange it reaches holds it from then on. The copies that
        reach this one arrive as push-in events: the first is taken, the rest are passed over."""
        mesh = {g.gid for g in self.team.values() if g.in_mesh and not (g.gid == ME and self.down)}
        nb = {x: self._true_neighbours(x) for x in mesh}
        arr = {origin: self.now}
        pred = {origin: None}
        todo = [(self.now, origin)]
        while todo:
            t, u = heapq.heappop(todo)
            if t > arr.get(u, 1e18):
                continue
            for v in nb.get(u, []):
                if v not in mesh or v == pred.get(u):
                    continue
                tv = t + self.lat(u, v) + self.rng.uniform(0.003, 0.02)
                if tv < arr.get(v, 1e18):
                    arr[v] = tv
                    pred[v] = u
                    heapq.heappush(todo, (tv, v))
        for v in arr:
            self._gave(v, (thing,))
        if origin == ME or ME not in arr:
            return
        copies = []
        for u in sorted(mesh):
            if u == ME or u not in arr or ME not in nb.get(u, []):
                continue
            if pred.get(u) == ME:
                continue
            copies.append((arr[u] + self.lat(u, ME) + self.rng.uniform(0.002, 0.01), u))
        copies.sort()
        for t, u in copies:
            self.at(t, self._push_in, u, (thing,))

    def _push_in(self, sender: str, things: tuple, why: str = "") -> None:
        link = self.link_for(sender)
        if link is None or self.down:
            return
        if self.me.sidecar == "no-socket":
            self._refused(self.team[sender].ip, "identity", 403, "whois failed: the sidecar's LocalAPI does not answer")
            return
        link.recv["push"] += 1
        self._ok(link, sender, 204)
        carried, fresh = self._absorb(things, sender)
        self.log(Ev(self.now, "push-in", sender, status=204, in_b=MESSAGE_BYTES + sum(map(size_of, things)),
                    rtt_ms=self.lat(sender, ME) * 1000, carried=tuple(carried), note=why))
        self._pass_on(fresh, link.addr, f"forward from {sender}")

    # ------------------------------------------------------------------ the scenario
    def _on(self, gid: str) -> list:
        """The lead agents on one teammate's Mac."""
        return [la for la in self.team_leads.values() if la.home == gid]

    def _back(self, gid: str, after: float) -> None:
        """A grange is in the mesh again, started or woken: its entry is pushed across (R6.12),
        and it repairs with its neighbours at once."""
        g = self.team[gid]
        self.at(self.now + after, self._spread, gid, Told(gid, g.incarnation, g.counter))
        self.at(self.now + after, self._startup, gid)

    def _lid(self, gid: str, open_: bool) -> None:
        g = self.team[gid]
        g.running = open_
        for la in self._on(gid):                 # his lead agent sleeps and wakes with the Mac
            la.running = open_
            if open_:
                self.at(self.now + 0.6, self._sign, la.lid)
        if open_:
            g.hint = True
            g.counter += 3
            self._back(gid, 0.4)

    def _hint(self, gid: str, online: bool) -> None:
        self.team[gid].hint = online

    def _path(self, gid: str, relayed: bool) -> None:
        g = self.team[gid]
        g.relayed = relayed
        link = self.link_for(gid)
        if link:
            link.path = "derp" if relayed else "direct"
            link.cur_addr = "" if relayed else f"192.168.{40 + g.octet}.{20 + g.octet}:41641"
            link.latency_ms = 2 * self.lat(ME, gid) * 1000
            link.handshake_at = self.now
        self.log(Ev(self.now, "path", gid, ok=not relayed,
                    note="direct UDP lost: relayed through DERP 'headscale'" if relayed else "direct again"))

    def _judy(self, on: bool) -> None:
        g = self.team["judy"]
        g.present = g.running = on
        g.hint = on
        for la in self._on("judy"):              # hers speaks in her group: nothing of it comes here
            la.running = on
        if not on:
            self._told.discard("judy")           # a build started again finds this grange anew

    def _carol(self, on: bool) -> None:
        g = self.team["carol"]
        if on:
            g.present = g.running = g.hint = True
            g.incarnation = self.wall_ms()
            g.counter = 1
            self._held["carol"] = {}
            self._back("carol", 0.6)
            for la in self._on("carol"):
                la.running, la.roster = True, self._sessions(la)
                if la.lid not in self._keys or la.lid in self._no_key:
                    self._key(la.lid)            # her first day, or her first since its key was removed: the
                self.at(self.now + 1.5, self._rekeyed, la.lid)       # super user signs a key for her lead agent
        else:
            for la in self._on("carol"):         # a lead agent that is stopping signs an empty list, and shows
                la.roster = []                   # with no agents until that expires (R4.20)
                self._sign(la.lid)
                la.running = False
            g.running = False
            self.at(self.now + 0.2, self._leave_spread, "carol")
            self.at(self.now + 12, self._hint, "carol", False)

    def _lead_stops(self, lid: str, stops: bool) -> None:
        """A lead agent signs once more and stops without a word, so its last statement stands
        until its time and then runs out (R4.20); or it starts again, and signs."""
        la = self.team_leads[lid]
        la.running = True
        self._sign(lid)
        la.running = not stops

    def _restart_leave(self, gid: str) -> None:
        g = self.team[gid]
        g.running = False
        self._leave_spread(gid)

    def _leave_spread(self, gid: str) -> None:
        """An entry that says leaving, forwarded to us by whoever had it first (R6.5, R6.16)."""
        e = self.entries.get(gid)
        if e is None or self.down:
            return
        via = next((x for x in self._true_neighbours(gid) if x != ME and self.team[x].in_mesh), gid)
        if self.me.sidecar == "no-socket":
            self._refused(self.team[via].ip, "identity", 403, "whois failed: the sidecar's LocalAPI does not answer")
            return
        told = Told(gid, e.incarnation, e.counter + 1, leaving=True)
        link = self.link_for(via)
        if link:
            link.recv["push"] += 1
            self.log(Ev(self.now, "push-in", via, status=204, in_b=MESSAGE_BYTES + ENTRY_BYTES,
                        carried=(named(told, "leaving"),)))
        del self.entries[gid]
        self.forget[gid] = ((e.incarnation, e.counter + 1), self.now, "left")
        self.log(Ev(self.now, "leave", gid, note=f"an entry that says leaving, via {via}"))
        self._recompute()
        self._pass_on([told], link.addr if link else None, f"forward from {via}")

    def _restart_back(self, gid: str) -> None:
        g = self.team[gid]
        g.running = True
        g.incarnation = self.wall_ms()
        g.counter = 1
        self._held[gid] = {}                     # a grange keeps nothing over a restart (R6.17)
        self._back(gid, 0.5)

    def _sidecar(self, state: str) -> None:
        """This Mac's tailscaled: the coordination server lost, or its socket lost to the grange."""
        was, self.me.sidecar = self.me.sidecar, state
        self.me.sidecar_since = self.now
        if state == "no-control":
            self.me.health = ("can't reach the coordination server",)
            self.log(Ev(self.now, "sidecar", ME, ok=False,
                        note="tailscaled: can't reach the coordination server; tunnels already up keep working"))
        elif state == "no-socket":
            self.log(Ev(self.now, "sidecar", ME, ok=False,
                        note="the sidecar's LocalAPI socket does not answer: no discovery, no whois"))
        else:
            self.me.health = ()
            self.log(Ev(self.now, "sidecar", ME, note={"no-control": "coordination server reachable again",
                                                       "no-socket": "the sidecar's LocalAPI answers again"}.get(was, "ok")))

    def _container(self, up: bool) -> None:
        """The sidecar container stops, taking the published port with it; make up brings both back."""
        me = self.me
        if not up:
            me.sidecar, me.sidecar_since = "down", self.now
            return
        me.sidecar, me.sidecar_since, me.health = "ok", self.now, ()
        me.restarts += 1
        me.incarnation = self.wall_ms()
        me.counter = me.cursor = 1
        me.rejected = Counter(proto=0, group=0, superuser=0, identity=0, key=0, statement=0, overflow=0)
        me.sent = Counter()
        me.last_gossip = None
        me.statements_put, me.last_put = 0, None
        me.fresh_polls = me.fresh_unchanged = 0
        self.entries.clear()
        self.forget.clear()
        self.leads.clear()                            # no key entry and no statement is kept (R5.31): its
        self.links.clear()                            # first repairs bring them all back
        self.neighbours = []
        self.reach, self.reach_at = {}, None
        self._logged_refusals.clear()
        self._discover(quiet=True)                    # startup: discovery once, then repairs
        self._recompute(quiet=True)
        self.log(Ev(self.now, "restart", ME, note="make up: both containers recreated; new incarnation, cursor from 1"))
        for a in list(self.neighbours):
            self._repair_to(a, "repair")

    def _untagged(self) -> None:
        self._refused(UNTAGGED_IP, "identity", 403, "device does not carry tag:grange")

    def _refused(self, source: str, kind: str, status: int, msg: str) -> None:
        self.me.rejected[kind] += 1
        first = (kind, source) not in self._logged_refusals
        self._logged_refusals.add((kind, source))
        # the grange knows only the source address, and a binding if an exchange ever made one
        link = next((l for l in self.links.values() if l.ip == source), None)
        peer = (link.gid or link.addr) if link is not None else source
        self.log(Ev(self.now, "refused", peer, ok=False, status=status, in_b=self.list_bytes(),
                    note=msg + ("" if first else " (counted, logged once)")))

    def _stale(self, gid: str, stale: bool) -> None:
        g = self.team[gid]
        if stale:
            g.stale_image = True            # nothing says so until something answers 503
        else:
            g.stale_image = False
            g.incarnation = self.wall_ms()
            g.counter = 1
            self._held[gid] = {}
            self._back(gid, 0.8)

    # ------------------------------------------------------------------ once a second
    def _second(self) -> None:
        now = self.now
        if self.down:                                 # nobody can read the grange: no samples
            self.rate.append((now, 0, 0))
            self._beats.clear()
            return
        # the ticker: expiry, forget map. No board changes when a grange goes: a statement
        # stands until its own time, whichever granges are up (R6.4)
        for gid in [gid for gid, e in self.entries.items() if now - e.seen_at > EXPIRE_S]:
            e = self.entries.pop(gid)
            self.forget[gid] = ((e.incarnation, e.counter), now, "expired")
            self.log(Ev(now, "expire", gid, ok=False, note=f"seen {int(now - e.seen_at)}s ago"))
            self._recompute()
        for gid in [g for g, (_, at, _) in self.forget.items() if now - at > FORGET_S]:
            del self.forget[gid]
        # history
        live = set(self.live_addrs())
        for g in self.team.values():
            if g.gid == ME:
                continue
            e = self.entries.get(g.gid)
            link = self.link_for(g.gid)
            if e is None and link is None and g.gid not in self.history:
                continue
            h = self.history.setdefault(g.gid, deque(maxlen=300))
            h.append(Sample(
                now,
                None if e is None else now - e.seen_at,
                bool(link and link.hint), bool(link and link.failed), bool(link and link.addr in live),
                link.role if link else "gone", link.path if link else "",
                (link.latency_ms + self.rng.uniform(-0.3, 0.3) * (link.latency_ms / 10)) if link else 0.0,
                g.gid in self._beats))
        self._beats.clear()
        self.rate.append((now, self._sec_out, self._sec_in))
        self._sec_out = self._sec_in = 0
        for l in self.links.values():     # disco pings and WireGuard keepalives
            if l.hint and not l.failed:
                self.path_bytes[l.path] += 96

    # ------------------------------------------------------------------ for the mock-ups
    def gid_of(self, addr: str) -> str:
        l = self.links.get(addr)
        return (l.gid or l.hostname) if l else addr

    def seen_age(self, gid: str) -> Optional[float]:
        e = self.entries.get(gid)
        return None if e is None else self.now - e.seen_at

    def rate_last(self, seconds: int = 60):
        """(out, in) bytes per second, averaged over the last `seconds`."""
        rows = list(self.rate)[-seconds:]
        if not rows:
            return 0.0, 0.0
        return sum(r[1] for r in rows) / len(rows), sum(r[2] for r in rows) / len(rows)

    def recent(self, seconds: float, kinds: Optional[set] = None) -> list:
        return [e for e in self.events if e.t >= self.now - seconds and (kinds is None or e.kind in kinds)]

    def next_scenario(self) -> float:
        """Seconds until the next scripted moment, for an `e` key that jumps to it. The one at 10
        is of every loop but the first, where carol-docs has no key to remove yet."""
        marks = (10, 20, 35, 50, 60, 68, 74, 80, 88, 108, 110, 112, 125, 131, 132, 140, 150, 160, 162, 170, 185,
                 190, 196, 210, 211, 225, 230, 235)
        pos = self.now % LOOP
        ahead = [m for m in marks if m > pos + 0.5 and (m != 10 or self.now >= LOOP)]
        nxt = ahead[0] if ahead else marks[0] + LOOP     # into the next loop, which is not the first
        return nxt - pos - 0.5
