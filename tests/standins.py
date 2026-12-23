# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""
A stand-in for the one thing the live source talks to, so its tests need no network beyond
loopback:

  FakeGrange   a grange's local API on 127.0.0.1 at a port of its own: /health, /version,
               /v1/agents with the cursor and the long-poll (R5.7), the 503 "image out of
               date" body on every route, and the three routes of docs/openapi.yaml a newer
               grange has: /v1/mesh and /v1/tailnet when given an answer for them, and the
               ping. Without an answer it says 404 to them, as an older grange does.

It records what was asked of it, so a test can say the viewer never wrote anything. `device`,
`tailnet`, `pong` and `no_pong` make the answers of those routes in the shape the spec gives.

And what the tests of the view and the window share: `healthy`, `today` and `not_running`,
which make a teammate and a picture to draw; `drive`, which runs an async test; `Scripted`,
a source that hands out whatever snapshot it was last given; and `Breaks`, one that fails.
"""
from __future__ import annotations

import json
import re
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STALE_BODY = {"error": "image out of date", "summary": "the tag moved past this image",
              "details": "ahead by 2", "built_commit": "bf6e87e21b0775d37e39f5892a95d358f84f73d1",
              "tag": "agent-grange-latest", "tag_commit": "c0ffee1234567890c0ffee1234567890c0ffee12",
              "fix": "make update", "checked": "2026-11-18T22:00:00+00:00"}


def entry(gid: str, seen: float = 1.0, farm=5.0, stale: bool = False, agents=1) -> dict:
    """One grange as /v1/agents lists it. `agents` is how many it reports, all busy, or who
    they are: (name, state) pairs."""
    listed = [(f"{gid}-pr-{i} task", "busy") for i in range(agents)] if isinstance(agents, int) else agents
    return {"grange": gid, "seen_age_s": seen, "farm_age_s": farm, "farm_stale": stale,
            "agents": [{"owner": gid, "name": name, "state": state} for name, state in listed]}


class FakeClock:
    """A clock a test moves by hand."""

    def __init__(self, at: float = 1000.0):
        self.t = at

    def __call__(self) -> float:
        return self.t

    def tick(self, seconds: float) -> None:
        self.t += seconds


# ---- the grange ------------------------------------------------------------------------------------
NOT_AN_ID = ("grange must be a grange id: 1 to 56 lowercase letters, digits, or hyphens, not starting or ending "
             "with a hyphen")               # a real grange's words (tests/answers/gossip-real-400.json)


def message(sender: str, gid: str = "", agents=(), key=None, **held) -> dict:
    """A gossip message as GET /v1/mesh/gossip answers one (R5.36): the header, a digest entry
    for every grange in `held` (id -> [incarnation, counter, rev, farm_age_s]), and the body
    of `gid`, which must be among them; without `gid`, no body."""
    head = {"proto": 2, "group": "default"}
    records = []
    if gid:
        incarnation, counter, rev, farm_age = held[gid]
        records.append({**head, "grange": gid, "incarnation": incarnation, "counter": counter, "rev": rev,
                        "farm_age_s": farm_age, "farm_stale": False, "leaving": False, "key": key,
                        "agents": [{"owner": gid, "name": name, "state": state} for name, state in agents]})
    return {**head, "superuser_public_key_hash": None, "from": sender, "digest": dict(held), "records": records}


class FakeGrange:
    def __init__(self, gid: str = "me"):
        self.gid = gid
        self.health = {"status": "ok", "grange": gid, "cursor": 1, "incarnation": 1000,
                       "freshness": {"last_polled": None, "last_summary": "current", "recheck_seconds": 30.0,
                                     "polls": 3, "consecutive_unchanged_polls": 3},
                       "peers_discovered": 0, "peers_live": 0, "last_gossip_age_s": 1.5,
                       "rejected": {"proto": 0, "group": 0, "identity": 0, "overflow": 0}, "duplicate_id": False}
        self.version = {"repo": "djp3/agent-grange", "branch": "main",
                        "commit": "bf6e87e21b0775d37e39f5892a95d358f84f73d1", "dirty": False}
        self.picture = {"cursor": 1, "grange": gid, "incarnation": 1000, "granges": [entry(gid, seen=0.0)]}
        self.stale = None                    # a body: every route answers 503 with it
        self.mesh = None                     # a dict: GET /v1/mesh answers it
        self.tailnet = None                  # a dict: GET /v1/tailnet answers it, and the ping works
        self.gossip = None                   # a dict, grange id -> body: GET /v1/mesh/gossip answers with
                                             # that id's, or `no_record` for an id that is not in it
        self.pongs: dict = {}                # address -> the ping's answer, or the status it gets;
                                             # a device with nothing here answers in 7 ms, direct
        self.error = None                    # a status: every route answers it, with no body
        self.requests: list = []             # (method, path with query)
        self._cond = threading.Condition()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def _send(self, code: int, body) -> None:
                raw = b"" if body is None else json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(raw)
                self.close_connection = True

            def do_GET(self):
                fake.requests.append(("GET", self.path))
                url = urllib.parse.urlsplit(self.path)
                if fake.error is not None:
                    return self._send(fake.error, None)
                if fake.stale is not None:
                    return self._send(503, fake.stale)
                if url.path == "/health":
                    return self._send(200, fake.health)
                if url.path == "/version":
                    return self._send(200, fake.version)
                if url.path == "/v1/mesh":
                    return self._send(404, {"error": "no route /v1/mesh"}) if fake.mesh is None \
                        else self._send(200, fake.mesh)
                if url.path == "/v1/tailnet":
                    return self._send(404, {"error": "no route /v1/tailnet"}) if fake.tailnet is None \
                        else self._send(200, fake.tailnet)
                if url.path == "/v1/mesh/gossip":
                    if fake.gossip is None:
                        return self._send(404, {"error": "no route /v1/mesh/gossip"})
                    gid = (urllib.parse.parse_qs(url.query).get("grange") or [""])[-1]
                    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,54}[a-z0-9])?", gid):
                        return self._send(400, {"error": NOT_AN_ID})
                    return self._send(200, fake.gossip.get(gid) or fake.no_record())
                if url.path == "/v1/agents":
                    q = urllib.parse.parse_qs(url.query)
                    after = int(q["after"][0]) if "after" in q else None
                    wait = min(30.0, float(q["wait"][0])) if "wait" in q else 30.0
                    with fake._cond:
                        if after and after == fake.picture["cursor"] and wait > 0:
                            fake._cond.wait_for(lambda: fake.picture["cursor"] != after, wait)
                        body = json.loads(json.dumps(fake.picture))
                    if fake.stale is not None:           # it went stale while we waited
                        return self._send(503, fake.stale)
                    return self._send(200, body)
                self._send(404, {"error": f"no route {url.path}"})

            def do_PUT(self):
                fake.requests.append(("PUT", self.path))
                self._send(204, None)

            do_DELETE = do_PUT

            def do_POST(self):
                fake.requests.append(("POST", self.path))
                url = urllib.parse.urlsplit(self.path)
                if fake.error is not None:
                    return self._send(fake.error, None)
                if fake.stale is not None:
                    return self._send(503, fake.stale)
                if url.path != PING or fake.tailnet is None:
                    return self._send(404, {"error": f"no route {url.path}"})
                peer = (urllib.parse.parse_qs(url.query).get("peer") or [""])[0]
                if not peer or len(peer) > 256:
                    return self._send(400, {"error": "peer is required"})
                known = [d["address"] for d in fake.tailnet["devices"]]
                address = next((a for a in known if peer in (a, a.rsplit(":", 1)[0])), None)
                if address is None:
                    return self._send(404, {"error": f"no discovered address matches {peer!r}"})
                answer = fake.pongs.get(address, pong(address))
                return self._send(answer, {"error": "not now"}) if isinstance(answer, int) else self._send(200, answer)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def no_record(self) -> dict:
        """What GET /v1/mesh/gossip answers for an id no record is held for: the header, the
        digest, and no body (R5.36)."""
        held = next(iter(self.gossip.values()), None) if self.gossip else None
        return {**(held or message(self.gid)), "records": []}

    def asked_gossip(self) -> list:
        """The ids GET /v1/mesh/gossip was asked for, in order."""
        return [urllib.parse.parse_qs(urllib.parse.urlsplit(path).query).get("grange", [""])[-1]
                for method, path in self.requests if path.startswith("/v1/mesh/gossip")]

    # what a test changes
    def set_granges(self, others: list, incarnation=None, cursor=None) -> None:
        """A content change: the peers' entries, and the cursor moves (R5.6)."""
        with self._cond:
            mine = self.picture["granges"][0]
            self.picture["granges"] = [mine] + list(others)
            self.picture["cursor"] = cursor if cursor is not None else self.picture["cursor"] + 1
            if incarnation is not None:
                self.picture["incarnation"] = incarnation
                self.health["incarnation"] = incarnation
            self.health["cursor"] = self.picture["cursor"]
            self._cond.notify_all()

    def restart(self, incarnation: int, others=()) -> None:
        """make up: a new incarnation, the cursor from 1 (R5.8), and nothing heard from its own
        farm yet. A grange that has just started lists its farm with nobody in it and no farm
        age, until the farm next pushes (set_farm)."""
        with self._cond:
            self.picture["granges"] = [entry(self.gid, seen=0.0, farm=None, agents=0)] + list(others)
            self.picture["cursor"] = self.health["cursor"] = 1
            self.picture["incarnation"] = self.health["incarnation"] = incarnation
            self._cond.notify_all()

    def set_farm(self, agents) -> None:
        """This grange's own farm reports: its entry's agents, and the cursor moves (R5.6)."""
        with self._cond:
            self.picture["granges"][0] = entry(self.gid, seen=0.0, agents=agents)
            self.picture["cursor"] += 1
            self.health["cursor"] = self.picture["cursor"]
            self._cond.notify_all()

    def touch(self, gid: str, **fields) -> None:
        """Change an entry's ages without moving the cursor, as a heartbeat does."""
        with self._cond:
            for g in self.picture["granges"]:
                if g["grange"] == gid:
                    g.update(fields)

    def wrote(self) -> list:
        """Everything asked that was not a read. Asking for a ping is not a write: it changes
        nothing the grange holds but the last result it keeps for that device."""
        return [r for r in self.requests if r[0] != "GET" and not r[1].startswith(PING + "?")]

    def pinged(self) -> list:
        """The addresses a ping was asked for, in order."""
        return [urllib.parse.parse_qs(urllib.parse.urlsplit(path).query)["peer"][0]
                for method, path in self.requests if method == "POST" and path.startswith(PING + "?")]

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


HOSTILE = "\x1b]52;c;cHduZWQ=\x07\x1b[2J\x9b2J\nx"         # fill the clipboard, clear the screen, end the row


def spoiled(value):
    """The answer with the hostile words after every text in it."""
    if isinstance(value, dict):
        return {k: spoiled(v) for k, v in value.items()}
    return [spoiled(v) for v in value] if isinstance(value, list) else \
        value + HOSTILE if isinstance(value, str) else value


def closed_port() -> int:
    """A loopback port nothing listens on."""
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


# ---- the answers of GET /v1/tailnet and of the ping, in the shape docs/openapi.yaml gives ----------
PING = "/v1/tailnet/ping"


def device(host: str, ip: str, *, online: bool = True, active: bool = True, cur_addr: str = "", relay: str = "hs",
           peer_relay: str = "", rx: int = 0, tx: int = 0, handshake=None, ping=None) -> dict:
    """One grange device as the sidecar lists it. `handshake` is how long ago the last WireGuard
    handshake was, None for never; `ping` is the last ping's result, None for never pinged."""
    return {"ip": ip, "address": f"{ip}:7789", "hostname": host, "online": online, "active": active,
            "cur_addr": cur_addr, "relay": relay, "peer_relay": peer_relay, "rx": rx, "tx": tx,
            "last_handshake_age_s": handshake, "ping": ping}


def tailnet(devices=(), *, state: str = "ok", state_age=600.0, reachable: bool = True, unreachable_for=None,
            status_age=0.5, backend: str = "Running", health=(), ip: str = "100.64.0.5", relay: str = "hs",
            relay_id=999, direct: int = 102000, derp: int = 2000, peer_relay: int = 0) -> dict:
    """GET /v1/tailnet: the sidecar, and the devices it lists."""
    return {"state": state, "state_age_s": state_age, "reachable": reachable, "unreachable_for_s": unreachable_for,
            "status_age_s": status_age, "backend": backend, "version": "1.104.7", "health": list(health),
            "ip": ip, "home_derp": relay, "home_derp_id": relay_id,
            "bytes": {"direct": direct, "derp": derp, "peer_relay": peer_relay}, "devices": list(devices)}


def pong(address: str, ms: float = 7.0, *, peer=None, path: str = "direct", endpoint: str = "10.0.0.9:41641",
         region=None, code: str = "") -> dict:
    """The ping's answer when a pong came back. Through a relay server there is no endpoint, and
    the relay's region is given; through another device there is neither."""
    direct = path == "direct"
    return {"peer": peer, "address": address, "ok": True, "latency_ms": ms, "path": path,
            "endpoint": endpoint if direct else "", "derp_region_id": region, "derp_region_code": code, "error": ""}


def no_pong(address: str, peer=None) -> dict:
    """The ping's answer when none came back within two seconds: a measurement, not an error."""
    return {"peer": peer, "address": address, "ok": False, "latency_ms": None, "path": None, "endpoint": "",
            "derp_region_id": None, "derp_region_code": "", "error": "no reply within 2 s"}


# ---- for the tests of the view and the window ------------------------------------------------------
def healthy(name: str, **kw):
    """A teammate with nothing wrong: online, a direct path, a fresh record. Keyword
    arguments are the Peer's own (bound=True, gossip=...)."""
    from model import Peer, Record, Tailnet
    return Peer(key=f"100.64.0.9:7789-{name}", name=name, address="100.64.0.9:7789", hostname=f"grange-{name}",
                tailnet=Tailnet(online=True, path="direct", endpoint="192.168.1.9:41641", rtt_ms=4.2,
                                handshake_age=40.0),
                record=Record(seen_age=3.0, farm_age=8.0, farm_stale=False, agents=2), **kw)


def today(peers=(), **kw):
    """A Snapshot of a grange that answers GET /v1/tailnet and not GET /v1/mesh: the sidecar
    and the devices are known, and no gossip, no rev. Keyword arguments are the Snapshot's
    own; has_mesh=True gives the picture a grange that serves the mesh would."""
    from model import Me, Sidecar, Snapshot
    me = Me(gid="djp3", incarnation=1795040341941, cursor=12, farm_age=5.0, agents=3, last_gossip_age=2.0,
            rejected={"proto": 0, "group": 0, "identity": 0, "overflow": 0}, peers_discovered=len(peers),
            peers_live=len(peers), built="bf6e87e", tag_commit="bf6e87e")
    kw.setdefault("has_mesh", False)
    kw.setdefault("has_tailnet", True)
    return Snapshot(me=me, sidecar=Sidecar(state="ok", home_derp="headscale"), peers=list(peers), **kw)


def not_running(peers=(), **kw):
    """A Snapshot of a grange whose image is out of date: it has answered 503 to every route
    for a little over two hours, the one its sidecar is known through among them. `peers` are
    handed on as given, so a test can check what the view does with what a source should not
    have sent."""
    from model import Me, Sidecar
    kw.setdefault("has_tailnet", False)
    snap = today(peers, **kw)
    snap.sidecar = Sidecar()
    snap.me = Me(gid="djp3", image_stale=True, stale_for=7980.0, built="3f4d4a6",
                 tag_commit="4fc66bd", fresh_summary="image is 1 commit(s) behind tag 'agent-grange-latest'")
    return snap


def drive(test):
    """Run an async test with plain pytest, the way agent-farm's and agent-frolic's UI tests do."""
    import asyncio
    import functools

    @functools.wraps(test)
    def run(*args, **kwargs):
        return asyncio.run(test(*args, **kwargs))
    return run


class Scripted:
    """A source that hands out whatever snapshot it was last given."""

    def __init__(self, snap):
        self.snap = snap
        self.started = self.stopped = False
        self.watched: list = []              # every id it was told to watch, None for nobody, as it changed

    def watch(self, gid) -> None:
        if not self.watched or self.watched[-1] != gid:
            self.watched.append(gid)

    def start(self) -> None:
        self.started = True

    def stop(self) -> None:
        self.stopped = True

    def snapshot(self):
        return self.snap


class Breaks(Scripted):
    """A source that fails once it has been read `after` times: the viewer dies of it. The
    window reads it once as it opens, so the first tick after that is the one that fails."""

    def __init__(self, snap, after: int = 1):
        super().__init__(snap)
        self.left = after

    def snapshot(self):
        self.left -= 1
        if self.left < 0:
            raise RuntimeError("the source broke")
        return self.snap
