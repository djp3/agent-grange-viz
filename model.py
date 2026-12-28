# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""
What the viewer draws: one Snapshot of the communication plane, as this Mac's grange reports it
and its Tailscale sidecar, which the grange relays. Sources build Snapshots (live.py from the
grange's local API, demo.py from a simulation); the views read Snapshots and nothing else.

It is the picture of a grange of agent-grange 1.5.0, which speaks `proto` 5. A grange says of
itself only that it is there: when it started, and how many heartbeats on it is. Who the
agents are is said by lead agents: each signs the list of its agents as a statement, with the
time it expires, and puts it to any grange of its group. A grange may carry several groups,
each a mesh of its own, and a Snapshot is of one of them.

A group's super user can remove a lead agent's key (R4.23). A grange remembers the removal as
that lead agent's newest key entry, so that no older key is taken again, and holds no
statement of it. Such a lead agent is nobody the viewer shows: no Snapshot lists it.

Two rules hold everywhere:

  • None means "not known from the sources at hand", never "zero" or "no". What a grange
    knows of each other grange comes from GET /v1/mesh, the agents by name from GET
    /v1/agents, and everything of the sidecar's from GET /v1/tailnet (docs/openapi.yaml).
    Where a grange has not answered one of them the views draw None as "not known" rather
    than guessing.
  • Every time is a number of seconds, already worked out by the source at the moment the
    Snapshot was built: an age, or how long is left. Nothing here is a timestamp. One of them
    does rest on a clock: a statement expires at a time its lead agent signed, and how long it
    has left is that time held against this Mac's clock, as the grange beside it holds it
    (R4.20).

Who the agents are is here for the lead agents under the diagnosis: each lead agent's agents
by name and state (GET /v1/agents serves them), and what changed from one answer to the next.

A source is anything with:

    start()                 begin reading (threads, timers); returns at once
    stop()                  stop reading
    snapshot() -> Snapshot  cheap, callable several times a second; ages are as of now
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Protocol

from address import written

# The grange's defaults (agent-grange content/grange/config.py); the views measure against them.
PROTO = 5                        # the protocol version this viewer reads,
RELEASE = "1.5.0"                # and the release of agent-grange that the viewer reads: it speaks that
                                 # protocol, as 1.3.0 and 1.4.0 did, and its port speaks TLS, as theirs did not
EXPIRE_S = 60.0                  # R6.4: a grange not heard from for this long is taken off the group's list
FORGET_S = 600.0                 # R6.6: how long a grange taken off the list is remembered
REKEY_S = 120.0                  # WireGuard re-keys a session this old when it next sends
DEFAULT_HOST = "127.0.0.1"       # where a grange serves its API: on its own computer, unless it is opened further
DEFAULT_PORT = 7788              # GRANGE_PORT: the port of that API
GOSSIP_PORT = 7789               # GRANGE_GOSSIP_PORT, on the tailnet only

ROLES = ("successor", "neighbour", "pool", "outside")           # R6.10
PATHS = ("direct", "derp", "peer")       # straight to the device, through a relay server, through another device
SIDECAR_STATES = ("ok", "no-control", "no-socket", "logged-out", "unknown")


@dataclass
class Report:
    """What the local grange holds of another grange: that grange's entry in the group's list
    of granges (GET /v1/mesh, a peer's `entry`). It is all a grange says of itself (4.2)."""
    seen_age: float                      # since a newer entry for it was last taken (R5.23)
    counter: Optional[int] = None        # its liveness version: one more at every heartbeat
    incarnation: Optional[int] = None    # chosen at that grange's start
    held_for: Optional[float] = None     # how long it has been held here without a break


@dataclass
class Gone:
    """A grange whose entry was held and no longer is."""
    kind: str                            # expired · left (R5.24)
    age: float                           # how long ago it went
    forget_left: Optional[float] = None  # how much longer the forget map remembers it


@dataclass
class Tailnet:
    """The local sidecar's view of one peer device, as the grange relays it (/v1/tailnet)."""
    online: Optional[bool] = None        # headscale's hint, as the sidecar relays it
    path: Optional[str] = None           # one of PATHS; None when there is no path to speak of
    endpoint: str = ""                   # the peer's UDP endpoint when direct (CurAddr)
    relay: str = ""                      # the DERP region code of its home relay; by a peer relay, that relay
    rtt_ms: Optional[float] = None       # round trip of the last ping that brought a pong
    rtt_age: Optional[float] = None      # how long ago that ping was
    handshake_age: Optional[float] = None  # since the last WireGuard handshake; None: never
    tx: int = 0                          # bytes sent to it over WireGuard
    rx: int = 0
    stale: bool = False                  # last known: the sidecar is not answering the grange right now
    hint_only: bool = False              # no device is known behind the address: `online` is the hint of the
                                         # grange's last discovery, and there is no path to speak of


@dataclass
class Gossip:
    """The local grange's own dealings with one address, about the group shown (/v1/mesh)."""
    role: str                            # one of ROLES
    failed: bool = False                 # the R6.20 mark
    last_ok_age: Optional[float] = None
    last_fail_age: Optional[float] = None
    last_status: Optional[int] = None    # of the last failure: 409, 503, 403…; None is a timeout
    last_note: str = ""                  # what the refusal said, e.g. "group 'proto-judy'"
    fails: int = 0
    sent: dict = field(default_factory=dict)       # push · repair · probe -> count
    recv: dict = field(default_factory=dict)       # push · repair -> count
    bytes_out: int = 0
    bytes_in: int = 0
    proto: Optional[int] = None          # the protocol version the grange at this address speaks, when a
                                         # refusal over the protocol says so: its own of a request from
                                         # here, or this grange's of a request from there. None: nothing says

    @property
    def failing(self) -> bool:
        """Marked failed, or the last thing that happened was a failure."""
        if self.failed:
            return True
        if self.last_fail_age is None:
            return False
        return self.last_ok_age is None or self.last_fail_age < self.last_ok_age


@dataclass
class Peer:
    """One column: a teammate's grange, by whatever the sources know of it."""
    key: str                             # stable for the life of the column: its address, else its id
    name: str                            # the grange id; before any is known, the hostname's guess
    address: str = ""                    # tailnet ip:port, when known
    hostname: str = ""                   # the sidecar's hostname, grange-<id>
    bound: Optional[bool] = None         # an exchange has named who answers there (R6.19); None: unknown
    carries: Optional[bool] = None       # whether the grange there carries the group shown: True once an
                                         # exchange about it went well, False once it has said it does not
                                         # (R5.39); None until either
    tailnet: Optional[Tailnet] = None    # None: no sidecar data at all
    gossip: Optional[Gossip] = None      # None: not known (it comes from /v1/mesh)
    report: Optional[Report] = None      # None: no entry held for it (see gone)
    gone: Optional[Gone] = None
    back_kind: str = ""                  # restart · readmit · join, when that happened lately
    back_age: Optional[float] = None


@dataclass
class Sidecar:
    """This Mac's own Tailscale sidecar, as the grange relays it (/v1/tailnet)."""
    state: str = "unknown"               # one of SIDECAR_STATES
    since: Optional[float] = None        # how long it has been in that state
    health: tuple = ()                   # tailscaled's warnings, in its own words
    backend: str = ""                    # tailscaled's BackendState: Running, NeedsLogin…
    home_derp: str = ""                  # the home relay's region code
    home_region: Optional[int] = None
    derp_ms: Optional[float] = None      # round trip to the home relay; no grange measures it
    path_bytes: dict = field(default_factory=dict)   # direct · derp -> bytes, both ways. "derp" is all
                                                     # that was relayed, a peer relay's bytes with it
    stale: bool = False                  # last known: the grange has not answered for its sidecar lately


@dataclass
class Me:
    """This Mac's grange (GET /health, /version, /v1/agents and /v1/mesh)."""
    gid: str = ""
    address: str = ""                    # tailnet ip:gossip port, when known
    group: str = ""                      # the group this Snapshot is of, when known
    groups: tuple = ()                   # every group this grange carries, by name, as its board lists them
    incarnation: int = 0
    cursor: int = 0
    proto: Optional[int] = None          # the protocol version this grange speaks (/v1/mesh)
    counter: Optional[int] = None        # /v1/mesh
    statements_put: Optional[int] = None      # statements taken on its local API since it started, for
                                              # any group (/v1/mesh)
    last_put_age: Optional[float] = None      # since the last of them; None: none yet, or not known
    last_gossip_age: Optional[float] = None   # last good exchange, either direction; None: never
    rejected: dict = field(default_factory=dict)   # proto · group · superuser · identity · key · statement ·
                                                   # overflow -> count
    sent: Optional[dict] = None          # push · repair · probe -> count (/v1/mesh)
    peers_discovered: Optional[int] = None
    peers_live: Optional[int] = None
    neighbours: Optional[int] = None     # /v1/mesh
    longpolls: Optional[int] = None      # long-polls held on /v1/agents (/v1/mesh)
    duplicate_id: bool = False
    image_stale: bool = False            # the kill-switch tag moved: every route answers 503
    stale_for: Optional[float] = None    # how long it has answered 503, as far as the viewer saw
    built: str = ""                      # the commit this image was built from
    tag_commit: str = ""                 # the commit the tag points at, when the grange says
    fresh_polls: int = 0
    fresh_unchanged: int = 0
    fresh_summary: str = ""


@dataclass
class Event:
    """Something that happened, for the panels' counts and the diagnosis's "since"."""
    age: float                           # seconds ago
    kind: str                            # join · restart · readmit · expire · leave · gone · back ·
                                         # path · refused · sidecar · mark
    peer: str                            # a grange id, or an address when none is known
    ok: bool = True                      # path: False is "fell back to a relay", a server's or a device's
    status: Optional[int] = None
    note: str = ""


@dataclass(frozen=True)
class Agent:
    """One agent as its lead agent lists it (GET /v1/agents). Its words were typed on another
    Mac: a source hands them on as one line each, with no control character (fmt.one_line)."""
    name: str                            # `agent_name`
    state: str                           # agent-farm's words are busy · waiting · idle; a grange
                                         # passes any word on as it came (R4.1)
    account: str = ""                    # `github_account`: whose session its lead agent says it is


@dataclass
class Lead:
    """One lead agent of the group shown, as the local grange knows it: the key it remembers
    for it (GET /v1/mesh, `lead_agents`), and the statement it holds of it, with its agents by
    name (GET /v1/agents). A lead agent with a key and no statement is on no board (R5.33).
    One whose key was removed is not a Lead at all: no source hands one on (R4.23)."""
    name: str                            # the lead agent id
    key_serial: Optional[int] = None     # of the key entry remembered for it; None: not known
    statement_serial: Optional[int] = None    # of the newest statement taken under that key; 0: none yet
    left: Optional[float] = None         # until the statement held expires (R4.20); None: none is held
    term: Optional[float] = None         # how long that statement had left when it was first seen here: what
                                         # `left` is measured against. None: none is held
    count: Optional[int] = None          # how many agents that statement lists; None: none is held
    agents: Optional[list] = None        # [Agent], who they are; None: none is held, or the board has not
                                         # answered for them

    @property
    def held(self) -> bool:
        """This grange holds a statement of it: it is on the board."""
        return self.left is not None or self.count is not None or self.agents is not None


@dataclass
class Change:
    """One thing a lead agent's statements said, as it reached this grange. A source works
    these out by comparing one answer of GET /v1/agents with the next (board.py)."""
    age: float                           # seconds ago it was seen here
    lead: str                            # which lead agent
    kind: str                            # started · ended · state · on · off
    name: str = ""                       # started, ended, state: the agent
    before: str = ""                     # ended, state: the state it was in
    after: str = ""                      # started, state: the state it is in
    agents: int = 0                      # on, off: how many agents came or went with the lead agent
    note: str = ""                       # on, off: why, when the source can tell (its statement expired…)


@dataclass
class Raw:
    """What the grange holds of one lead agent, as one gossip message (GET /v1/mesh/gossip):
    what it puts on every message of the group, its whole list of granges and its whole digest
    of lead agents, and that lead agent's key entry and statement. It is asked for only while
    the pane that shows it is open, and only for the lead agent selected there."""
    lead: str = ""                       # whose it is
    state: str = "asking"                # asking: no answer yet · ok: `text` is the message ·
                                         # no-route: the grange has not answered the route (404) ·
                                         # refused: it would not answer for this id; `note` says how
    text: str = ""                       # the message as JSON, written out to be read and safe to draw
    age: Optional[float] = None          # how long ago it was answered
    note: str = ""
    left_out: int = 0                    # how many lead agents whose key was removed are not in its digest
                                         # as written out here: the grange lists them, and the viewer shows none


@dataclass
class Refusal:
    """A grange that turns the viewer's calls away: for their signature, or for what the key
    that signed them may ask (agent-grange R5.42, R5.46, R5.47). It answers, and says no."""
    status: int = 401
    reason: str = ""                     # its code for why: call_not_signed, no_key_entry, key_removed, ...
    words: str = ""                      # and its own words, which are shown for a code not known here
    key_serial_remembered: Optional[int] = None    # the serial it remembers for the signer, where it says one
    signed_at: Optional[int] = None      # when the call was signed, and what the grange's clock said as it
    grange_clock: Optional[int] = None   # refused it, both in milliseconds: how far apart the two clocks are.
                                         # The source hands on words of a bounded length, and numbers from 1
                                         # to 2**53 - 1 (grangeapi.Refused): they are drawn, and reckoned with


@dataclass
class Unsent:
    """A grange the viewer sends nothing to. Something answers at its address, over an encrypted
    connection or not, and either it is not known to be the grange a person confirmed, or the
    viewer has no key to sign a call with (grange_tls.py; agent-grange R5.50 to R5.52). Nothing
    but a handshake went to it."""
    kind: str = ""                       # plain: it does not speak TLS, as a grange before release 1.5.0 does
                                         # not. unfit: it speaks TLS as no grange does, and `words` says how.
                                         # unconfirmed: nobody has confirmed the fingerprint it shows. changed:
                                         # it shows another than the one confirmed. unsigned: it showed the one
                                         # confirmed, and there is no key here to sign with
    shown: str = ""                      # the fingerprint it showed, when that is not the one it is held to
    held: str = ""                       # the one a person confirmed for its address; "": none
    words: str = ""                      # unfit: how, in words that are bounded and safe to draw


@dataclass
class Signing:
    """The key the viewer signs its calls with, as far as it has got with it (signing.py)."""
    state: str = "none"                  # none: no key file is named. unopened: one is, and has not been
                                         # tried yet. locked: it needs its passphrase. problem: it cannot be
                                         # used, and `words` says why. ready: calls are signed with it
    words: str = ""                      # why not, for locked and problem; else nothing
    key_file: str = ""                   # the file that is named, as it was named
    agent: str = ""                      # whose key it is, of which group and with which serial, by the entry
    group: str = ""                      # file beside it: what a call is signed under
    key_serial: int = 0
    kept: str = ""                       # where its passphrase is kept ("the Keychain"); "": nowhere, or the
                                         # key has none


@dataclass
class Snapshot:
    me: Me = field(default_factory=Me)
    sidecar: Sidecar = field(default_factory=Sidecar)
    peers: list = field(default_factory=list)        # [Peer], in no particular order
    events: list = field(default_factory=list)       # [Event], oldest first, the last five minutes
    strangers: list = field(default_factory=list)    # [Event]: refusals of sources that are no peer
    leads: list = field(default_factory=list)        # [Lead], by id: every lead agent of the group
                                                     # shown that this grange remembers a key for or
                                                     # holds a statement of. None whose key was removed
    news: list = field(default_factory=list)         # [Change], oldest first, of that group
    watched: Optional[float] = None                  # how long answers have been compared; None: not yet
    raw: Optional[Raw] = None            # the gossip message for the lead agent the source was told to watch
    reachable: bool = True               # the grange answered on its local API, with something to read:
                                         # False as well while it turns the viewer's calls away (`refusal`),
                                         # and while nothing is sent to it (`unsent`)
    refusal: Optional[Refusal] = None    # it answers, and only to turn the viewer's calls away: why
    unsent: Optional[Unsent] = None      # something answers there, and the viewer sends it nothing: why
    held: str = ""                       # the fingerprint a person confirmed for this address and port, which
                                         # the grange there is held to (grange_tls.py); "": none yet
    signing: Signing = field(default_factory=Signing)    # the key the calls are signed with
    unreachable_for: Optional[float] = None   # how long nothing has answered
    ever_reached: bool = True            # False until the first answer: "not started" reads differently
    has_mesh: bool = False               # GET /v1/mesh answered: gossip, bindings and reports are real
    mesh_unread: bool = False            # GET /v1/mesh answered, and not in a shape this viewer reads: it names
                                         # no group the board lists, as an older grange's does not. has_mesh
                                         # is then False, and the views say which of the two it is
    has_tailnet: bool = False            # GET /v1/tailnet answered: the sidecar and the devices are real
    demo: bool = False                   # every name and number is made up
    host: str = DEFAULT_HOST             # where the grange that is read serves its API: an IP address or a
    port: int = DEFAULT_PORT             # host's name, and the port
    loop: str = ""                       # the demo's place in its loop, for the top line; else nothing
    note: str = ""                       # one line a source wants shown, e.g. what the grange answered oddly

    @property
    def where(self) -> str:
        """The address and port of the grange that is read, as they are written together:
        127.0.0.1:7788, and [fd7a::5]:7788 for an IPv6 address."""
        return written(self.host, self.port)

    @property
    def refusing(self) -> bool:
        """The grange answers, and refuses everything: its image is out of date, so every route
        is 503 and it gossips with nobody (R5.16). It is not running in any way that matters,
        and nothing it said before is known to be true now."""
        return self.reachable and self.me.image_stale


class Source(Protocol):
    def start(self) -> None: ...
    def stop(self) -> None: ...
    def snapshot(self) -> Snapshot: ...
    def watch(self, lead: Optional[str]) -> None:
        """Whose gossip message `Snapshot.raw` is to be, by lead agent id; None for nobody's."""

    def choose(self, group: Optional[str]) -> None:
        """Which of the grange's groups the Snapshots are to be of; None for its first."""
