# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""
A stand-in for the one thing the live source talks to, so its tests need no network beyond
loopback:

  FakeGrange   a grange's local API on 127.0.0.1 at a port of its own, as agent-grange 1.5.0
               serves it: over TLS 1.3 with a key of its own (tls_standins.py), and there
               /health, /version, /v1/agents with the cursor and the long-poll
               (R5.7), the 503 "image out of date" body on every route, and the four routes
               of section 5.5: /v1/mesh and /v1/mesh/gossip, each about one group, /v1/tailnet
               and the ping, when given an answer for them. Without an answer it says 404.
               Given `signers`, it checks every call's signature as such a grange does, in
               the order R5.46 gives, and turns away what does not check with the code and
               the fields of R5.42.

It records what was asked of it, so a test can say the viewer never wrote anything. `device`,
`tailnet`, `pong` and `no_pong` make the answers of those routes in the shape the spec gives,
`lead` a lead agent as the board lists it, `mesh` and `mesh_peer` an answer of /v1/mesh, and
`message` one of /v1/mesh/gossip.

And what the tests of the view and the window share: `healthy`, `today` and `not_running`,
which make a teammate and a picture to draw; `drive`, which runs an async test; `Scripted`,
a source that hands out whatever snapshot it was last given; and `Breaks`, one that fails.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import threading
import time
import urllib.parse
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler
from typing import Optional

from cryptography.hazmat.primitives.asymmetric import mldsa

from tls_standins import HELD, TLS, TlsKey, TlsServer

STALE_BODY = {"error": "image out of date", "summary": "the tag moved past this image",
              "details": "ahead by 2", "built_commit": "bf6e87e21b0775d37e39f5892a95d358f84f73d1",
              "tag": "agent-grange-latest", "tag_commit": "c0ffee1234567890c0ffee1234567890c0ffee12",
              "fix": "make update", "checked": "2026-11-18T22:00:00+00:00"}


WALL = 1798034400.0                      # the time on the wall where a test starts: 14:00:00 UTC on
                                         # 2026-12-23, in seconds since 1970


def lead(name: str, agents=1, *, key_serial: int = 1, statement_serial: int = 1, expires: float = WALL + 300.0,
         account: str = "") -> dict:
    """One lead agent as /v1/agents lists it: the statement held of it. `agents` is how many it
    lists, all busy, or who they are: (name, state) pairs. `expires` is when the statement
    expires, in seconds since 1970; the board gives it in milliseconds (R5.9)."""
    listed = [(f"{name}-pr-{i} task", "busy") for i in range(agents)] if isinstance(agents, int) else agents
    return {"lead_agent": name, "key_serial": key_serial, "statement_serial": statement_serial,
            "expires_at": int(expires * 1000), "key": {"signed": {"lead_agent": name, "key_serial": key_serial}},
            "agents": [{"github_account": account or name.split("-")[0], "agent_name": agent, "state": state}
                       for agent, state in listed]}


KEY_HASH = "sha256:" + "9f2c" * 16       # of nobody's key: what a lead agent with a key has in /v1/mesh


def known(name: str, key_serial: int = 1, statement_serial: int = 0, expires=None, agents=None,
          public_key_hash=KEY_HASH) -> dict:
    """One lead agent as /v1/mesh lists it: the key remembered for it, and the statement held of
    it when there is one (`expires` in seconds since 1970, `agents` a count)."""
    return {"lead_agent": name, "key_serial": key_serial, "public_key_hash": public_key_hash,
            "statement_serial": statement_serial,
            "expires_at": None if expires is None else int(expires * 1000), "agents": agents}


def removed(name: str, key_serial: int = 2) -> dict:
    """A lead agent whose key was removed, as /v1/mesh lists it (R4.23): the removal's serial,
    null where the hash of a key would be, and no statement."""
    return known(name, key_serial, public_key_hash=None)


def mesh_peer(address: str, gid=None, *, seen=None, counter: int = 7, incarnation: int = 1763322000047,
              held_for: float = 900.0, admitted: str = "first", role: str = "neighbour", carries=True,
              hint: bool = True, failed: bool = False, **more) -> dict:
    """One discovered address as /v1/mesh lists it (R5.21). With `seen`, an entry is held for
    the grange bound there, last refreshed that long ago; without, none is."""
    entry = None if seen is None else {"incarnation": incarnation, "counter": counter, "seen_age_s": seen,
                                       "held_for_s": held_for, "admitted": admitted}
    return {"address": address, "id": gid, "hostname": f"grange-{gid}" if gid else "", "hint": hint,
            "failed": failed, "carries": carries, "role": role, "last_ok_age_s": 0.8, "last_status": 204,
            "fails": 0, "last_fail_age_s": None, "last_fail_status": None, "last_error": "",
            "sent": {"push": 3, "repair": 1, "probe": 0}, "recv": {"push": 2, "repair": 4},
            "bytes_out": 1800, "bytes_in": 1700, "lag": 0, "entry": entry, **more}


def mesh(gid: str = "me", peers=(), lead_agents=(), *, group: str = "default", groups=None, **more) -> dict:
    """GET /v1/mesh: what a grange knows itself of one group (R5.20)."""
    return {"grange": gid, "address": "100.64.0.5:7789", "proto": 5, "group": group,
            "groups": list(groups or [group]), "group_superuser_public_key_hash": None,
            "incarnation": 1000, "counter": 418, "cursor": 1, "uptime_s": 4063.5,
            "local_api": {"long_polls": 1, "statements_put": 12, "last_put_age_s": 7.0},
            "lead_agents": list(lead_agents),
            "gossip": {"sent": {"push": 9, "repair": 30, "probe": 0}, "outstanding": 0,
                       "neighbours": [p["address"] for p in peers if p.get("role") in ("successor", "neighbour")],
                       "discovered": len(peers), "live": len([p for p in peers if p.get("role") != "outside"]),
                       "last_ok_age_s": 0.3, "discovery_age_s": 12.0, "resumes": 0, "corrections": 0},
            "duplicate_id": False, "duplicate_source": None, "peers": list(peers), "forgotten": [],
            "rejected": dict(REJECTED), "refusals": [], **more}


REJECTED = {"proto": 0, "group": 0, "superuser": 0, "identity": 0, "key": 0, "statement": 0, "overflow": 0}


class FakeClock:
    """A clock a test moves by hand."""

    def __init__(self, at: float = 1000.0):
        self.t = at

    def __call__(self) -> float:
        return self.t

    def tick(self, seconds: float) -> None:
        self.t += seconds


# ---- the grange ------------------------------------------------------------------------------------
NOT_AN_ID = ("lead_agent must be a lead agent id: 1 to 56 lowercase letters, digits, or hyphens, not starting or "
             "ending with a hyphen")
ID = r"[a-z0-9](?:[a-z0-9-]{0,54}[a-z0-9])?"


def message(sender: str, name: str = "", agents=None, *, group: str = "default", granges=None, digest=None,
            key_serial: int = 1, statement_serial: int = 1, expires: float = WALL + 300.0) -> dict:
    """A gossip message as GET /v1/mesh/gossip answers one for the lead agent `name` (R5.36):
    `proto`, and one group object with the whole list of granges, the whole digest of lead
    agents, and that lead agent's key entry and its statement. With `agents` None no statement
    is held of it, and without `name` no key entry either."""
    granges = granges if granges is not None else {sender: [1763323200123, 418, False]}
    digest = dict(digest or {})
    keys, statements = [], []
    if name:
        digest.setdefault(name, [key_serial, statement_serial if agents is not None else 0])
        keys.append({"signed": {"format_version": 1, "group": group, "lead_agent": name, "key_serial": key_serial,
                                "public_key": "ml-dsa-44:" + "A" * 40}, "sig": "B" * 40})
        if agents is not None:
            statements.append({"signed": {"format_version": 1, "group": group, "lead_agent": name,
                                          "key_serial": key_serial, "statement_serial": statement_serial,
                                          "expires_at": int(expires * 1000),
                                          "agents": [{"github_account": name.split("-")[0], "agent_name": agent,
                                                      "state": state} for agent, state in agents]},
                               "sig": "C" * 40})
    return {"proto": 5, "group": {"name": group, "group_superuser_public_key_hash": None, "sending_grange": sender,
                                  "granges": granges, "lead_agent_digest": digest, "key_entries": keys,
                                  "lead_agent_statements": statements}}


SIGNED_WITH = ("Grange-Group", "Grange-Signer-Kind", "Grange-Signer-Id", "Grange-Key-Serial", "Grange-Signed-At",
               "Grange-Signature")      # the six headers of a signed call (R5.44)


class Signs:
    """What signs the calls to a stand-in in a test that is not about signing: a key that is
    open, and six headers a stand-in that checks none takes. `state` is how far the viewer has
    got with its key: with any other than "ready" it signs nothing, as a signer does."""

    def __init__(self, state: str = "ready"):
        from model import Signing
        ready = state == "ready"
        self.status = Signing(state=state, key_file="" if state == "none" else "~/keys/mira-reader-private.pem",
                              agent="mira-reader" if ready else "", group="default" if ready else "",
                              key_serial=3 if ready else 0)

    def headers(self, method: str, target: str, body=None) -> dict:
        if self.status.state != "ready":
            return {}
        return dict(zip(SIGNED_WITH, ("default", "read_only_agent", "mira-reader", "3", "1798034400000", "c2lnbmVk")))

    def open(self, passphrase: str = ""):
        return self.status


def an_api(port: int, host: str = "127.0.0.1", **kw):
    """The viewer's reader of a stand-in grange: held to the stand-ins' key, and signing as
    Signs does, unless the test says otherwise."""
    from grangeapi import GrangeApi
    kw.setdefault("sign", Signs().headers)
    kw.setdefault("held", HELD)
    return GrangeApi(port, host, **kw)


def a_source(port: int, **kw):
    """The live source on a stand-in grange: held to the stand-ins' key, and signing as Signs
    does, unless the test says otherwise."""
    from live import LiveSource
    kw.setdefault("signer", Signs())
    kw.setdefault("held", HELD)
    return LiveSource(port=port, **kw)


class FakeGrange:
    def __init__(self, gid: str = "me", key: TlsKey = TLS):
        self.gid = gid
        self.health = {"status": "ok", "grange": gid, "cursor": 1, "incarnation": 1000,
                       "freshness": {"last_polled": None, "last_summary": "current", "recheck_seconds": 30.0,
                                     "polls": 3, "consecutive_unchanged_polls": 3},
                       "peers_discovered": 0, "peers_live": 0, "last_gossip_age_s": 1.5,
                       "rejected": dict(REJECTED), "duplicate_id": False}
        self.version = {"repo": "djp3/agent-grange", "branch": "main",
                        "commit": "bf6e87e21b0775d37e39f5892a95d358f84f73d1", "dirty": False}
        self.picture = {"cursor": 1, "grange": gid, "incarnation": 1000,
                        "groups": [{"name": "default", "lead_agents": []}]}
        self.stale = None                    # a body: every route answers 503 with it
        self.mesh = None                     # GET /v1/mesh answers it: one body, of the group it names, or
                                             # a dict of them, group -> body, for a grange that carries several
        self.tailnet = None                  # a dict: GET /v1/tailnet answers it, and the ping works
        self.gossip = None                   # a dict, lead agent id -> body: GET /v1/mesh/gossip answers with
                                             # that id's, or `no_key` for an id that is not in it. A body
                                             # under (group, lead agent id) is that group's alone
        self.pongs: dict = {}                # address -> the ping's answer, or the status it gets;
                                             # a device with nothing here answers in 7 ms, direct
        self.error = None                    # a status: every route answers it, with no body
        self.clock = None                    # what gives the time of day by this grange's clock: every answer
                                             # is stamped with it, to the second, as a grange's is. None: no
                                             # answer is stamped
        self.signers = None                  # a dict, read-only agent id -> (key serial, the public key as a
                                             # grange writes one, or None after a removal): every call's
                                             # signature is then checked (turned_away). None: no call is
                                             # checked, for a test that is not about signing
        self.signs_for = "default"           # the one group it carries, and checks calls for
        self.refuses = None                  # (status, body): what every call that checks is still turned
                                             # away with: 403, for what its key may not ask
        self.signed: list = []               # the six headers of each call that came with them, in order
        self.requests: list = []             # (method, path with query)
        self._cond = threading.Condition()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def _send(self, code: int, body) -> None:
                raw = b"" if body is None else json.dumps(body).encode()
                self.send_response_only(code)            # and no Date of the day the test is run on
                if code == 401:
                    self.send_header("WWW-Authenticate", "Grange-Signature")
                if fake.clock is not None:
                    self.send_header("Date", formatdate(fake.clock(), usegmt=True))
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
                no = fake.turned_away("GET", self.path, self.headers)
                if no is not None:
                    return self._send(*no)
                if url.path == "/health":
                    return self._send(200, fake.health)
                if url.path == "/version":
                    return self._send(200, fake.version)
                if url.path == "/v1/mesh":
                    if fake.mesh is None:
                        return self._send(404, {"error": "no route /v1/mesh"})
                    code, body = fake.of_group(urllib.parse.parse_qs(url.query))
                    return self._send(code, body)
                if url.path == "/v1/tailnet":
                    return self._send(404, {"error": "no route /v1/tailnet"}) if fake.tailnet is None \
                        else self._send(200, fake.tailnet)
                if url.path == "/v1/mesh/gossip":
                    if fake.gossip is None:
                        return self._send(404, {"error": "no route /v1/mesh/gossip"})
                    q = urllib.parse.parse_qs(url.query)
                    name = (q.get("lead_agent") or [""])[-1]
                    if not re.fullmatch(ID, name):
                        return self._send(400, {"error": NOT_AN_ID})
                    if fake.mesh is not None:            # the group is held to the same rule as /v1/mesh's
                        code, body = fake.of_group(q)
                        if code != 200:
                            return self._send(code, body)
                    group = (q.get("group") or [None])[-1]
                    return self._send(200, fake.gossip.get((group, name)) or fake.gossip.get(name) or fake.no_key())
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
                no = fake.turned_away("POST", self.path, self.headers)
                if no is not None:
                    return self._send(*no)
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

        self.server = TlsServer(("127.0.0.1", 0), Handler, key)      # `server.key` may be changed as it runs
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def turned_away(self, method: str, target: str, headers, body: bytes = b"") -> Optional[tuple]:
        """What a grange of 1.3.0 turns this call away with, as (status, body), or None when it
        checks: the headers, the group, the entry remembered and its serial, the signature
        over the text of R5.45, and the time of signing, in that order (R5.46). The text is
        written out here from the rule, and not taken from the viewer's own."""
        if self.signers is None:
            return None

        def no(reason: str, words: str, **beside) -> tuple:
            return 401, {"error": words, "refusal_reason": reason, **beside}

        got = [headers.get_all(name) or [] for name in SIGNED_WITH]
        if any(len(values) != 1 for values in got):
            return no("call_not_signed", "the call is not signed: it has no Grange-Group header")
        group, kind, agent, serial, signed_at, sig = (values[0].strip(" \t") for values in got)
        self.signed.append(dict(zip(SIGNED_WITH, (group, kind, agent, serial, signed_at, sig))))
        if group != self.signs_for:
            return no("group_not_carried", f"this grange does not carry the group {group!r}")
        if kind != "read_only_agent" or agent not in self.signers:
            return no("no_key_entry", f"this grange remembers no key entry for the read-only agent {agent!r}")
        remembered, public = self.signers[agent]
        if public is None:
            return no("key_removed", f"the key of {agent!r} was removed", key_serial_remembered=remembered)
        if serial != str(remembered):
            return no("key_serial_mismatch", f"this grange remembers serial {remembered} for {agent!r}",
                      key_serial_remembered=remembered)
        text = "".join(row + "\n" for row in ("agent-grange call v1", group, kind, agent, serial, signed_at, method,
                                              target, hashlib.sha256(body).hexdigest())).encode("utf-8")
        try:
            key = mldsa.MLDSA44PublicKey.from_public_bytes(base64.b64decode(public.removeprefix("ml-dsa-44:")))
            key.verify(base64.b64decode(sig, validate=True), text)
        except Exception:
            return no("signature_invalid", "the call's signature does not check")
        now = int((self.clock() if self.clock is not None else time.time()) * 1000)
        if int(signed_at) < now - 60_000:
            return no("signed_too_long_ago", "the call was signed more than 60 seconds before this grange's clock",
                      signed_at=int(signed_at), grange_clock=now)
        if int(signed_at) > now + 60_000:
            return no("signed_too_far_ahead", "the call was signed more than 60 seconds ahead of this grange's clock",
                      signed_at=int(signed_at), grange_clock=now)
        return self.refuses

    def of_group(self, query: dict) -> tuple:
        """(status, body) of GET /v1/mesh for the `group` a query names, as R5.19 has it: the one
        group when none is named and one is carried; 400 naming the groups when several are and
        none is named, or the name breaks the rule; 404 for a group that is not carried."""
        bodies = {self.mesh.get("group", "default"): self.mesh} if "grange" in self.mesh else self.mesh
        name = (query.get("group") or [None])[-1]
        if name is None:
            if len(bodies) == 1:
                return 200, next(iter(bodies.values()))
            return 400, {"error": "this grange carries several groups: name one with group=", "groups": list(bodies)}
        if not re.fullmatch(ID, name):
            return 400, {"error": "group must be a group's name", "groups": list(bodies)}
        if name not in bodies:
            return 404, {"error": f"this grange does not carry the group {name!r}"}
        return 200, bodies[name]

    def no_key(self) -> dict:
        """What GET /v1/mesh/gossip answers for an id no key entry is remembered for: the list of
        granges and the digest whole, and neither a key entry nor a statement (R5.36)."""
        held = next(iter(self.gossip.values()), None) if self.gossip else None
        body = json.loads(json.dumps(held or message(self.gid)))
        body["group"]["key_entries"], body["group"]["lead_agent_statements"] = [], []
        return body

    def asked_gossip(self) -> list:
        """The lead agent ids GET /v1/mesh/gossip was asked for, in order."""
        return [urllib.parse.parse_qs(urllib.parse.urlsplit(path).query).get("lead_agent", [""])[-1]
                for method, path in self.requests if path.startswith("/v1/mesh/gossip")]

    def asked_mesh(self) -> list:
        """The groups GET /v1/mesh was asked for, in order; None where none was named."""
        return [(urllib.parse.parse_qs(urllib.parse.urlsplit(path).query).get("group") or [None])[-1]
                for method, path in self.requests if urllib.parse.urlsplit(path).path == "/v1/mesh"]

    # what a test changes
    def _group(self, name: str) -> dict:
        for g in self.picture["groups"]:
            if g["name"] == name:
                return g
        self.picture["groups"].append({"name": name, "lead_agents": []})
        self.picture["groups"].sort(key=lambda g: g["name"])             # a board lists them by name (R5.5)
        return self._group(name)

    def set_leads(self, leads: list, group: str = "default", incarnation=None, cursor=None) -> None:
        """A change on the board: the statements held of a group's lead agents, and the cursor
        moves (R5.6)."""
        with self._cond:
            self._group(group)["lead_agents"] = sorted(leads, key=lambda la: la["lead_agent"])
            self.picture["cursor"] = cursor if cursor is not None else self.picture["cursor"] + 1
            if incarnation is not None:
                self.picture["incarnation"] = incarnation
                self.health["incarnation"] = incarnation
            self.health["cursor"] = self.picture["cursor"]
            self._cond.notify_all()

    def carry(self, *groups: str) -> None:
        """The groups this grange carries, each with nobody on its board yet."""
        with self._cond:
            self.picture["groups"] = [{"name": name, "lead_agents": []} for name in sorted(groups)]

    def restart(self, incarnation: int, leads=()) -> None:
        """make update: a new incarnation, the cursor from 1 (R5.8), and a board that is empty
        until the first repair has refilled it (R5.31): `leads` are those it holds by then."""
        with self._cond:
            for g in self.picture["groups"]:
                g["lead_agents"] = []
            if leads:
                self._group("default")["lead_agents"] = sorted(leads, key=lambda la: la["lead_agent"])
            self.picture["cursor"] = self.health["cursor"] = 1
            self.picture["incarnation"] = self.health["incarnation"] = incarnation
            self._cond.notify_all()

    def refresh(self, name: str, group: str = "default", **fields) -> None:
        """A statement signed again with the same agents: its serial and its time change, and the
        cursor does not move (R5.6)."""
        with self._cond:
            for la in self._group(group)["lead_agents"]:
                if la["lead_agent"] == name:
                    la.update(fields)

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
    """A teammate with nothing wrong: online, a direct path, a fresh report. Keyword
    arguments are the Peer's own (bound=True, gossip=...)."""
    from model import Peer, Report, Tailnet
    return Peer(key=f"100.64.0.9:7789-{name}", name=name, address="100.64.0.9:7789", hostname=f"grange-{name}",
                tailnet=Tailnet(online=True, path="direct", endpoint="192.168.1.9:41641", rtt_ms=4.2,
                                handshake_age=40.0),
                report=Report(seen_age=3.0, counter=535, incarnation=1763322000047, held_for=900.0), **kw)


def today(peers=(), **kw):
    """A Snapshot of a grange that answers GET /v1/tailnet and not GET /v1/mesh: the sidecar
    and the devices are known, and no gossip, no report. Keyword arguments are the Snapshot's
    own; has_mesh=True gives the picture a grange that serves the mesh would."""
    from model import Me, Sidecar, Snapshot
    me = Me(gid="djp3", group="default", groups=("default",), incarnation=1795040341941, cursor=12,
            last_gossip_age=2.0, rejected=dict(REJECTED), peers_discovered=len(peers),
            peers_live=len(peers), built="bf6e87e", tag_commit="bf6e87e")
    kw.setdefault("has_mesh", False)
    kw.setdefault("has_tailnet", True)
    return Snapshot(me=me, sidecar=Sidecar(state="ok", home_derp="headscale"), peers=list(peers), **kw)


def turned_away(reason: str = "call_not_signed", state: str = "none", status: int = 401, ever: bool = False,
                since: float = 12.0, **numbers):
    """A Snapshot of a grange that answers and turns the viewer's calls away (agent-grange 1.3.0),
    with the key the viewer has: none, one it has not opened, or mira-reader's, serial 3 of the
    group default."""
    from model import Refusal, Signing, Snapshot
    ready = state == "ready"
    key = Signing(state=state, words={"locked": "it needs its passphrase", "problem": "there is no such file"}.get(state, ""),
                  key_file="" if state == "none" else "~/keys/mira-reader-private.pem",
                  agent="mira-reader" if ready else "", group="default" if ready else "", key_serial=3 if ready else 0)
    return Snapshot(reachable=False, ever_reached=ever, unreachable_for=since,
                    refusal=Refusal(status, reason, "the grange's own words for it", **numbers), signing=key)


PRINT, OTHER_PRINT = "sha256:" + "5be1" * 16, "sha256:" + "9c07" * 16       # two fingerprints, of nobody's keys


def sent_nothing(kind: str = "unconfirmed", state: str = "ready", ever: bool = False, since: float = 12.0, **kw):
    """A Snapshot of a grange the viewer sends nothing to (agent-grange 1.5.0). By its kind:
    it shows PRINT, which nobody has confirmed; it shows OTHER_PRINT where PRINT was confirmed;
    it does not speak TLS, or speaks it as no grange does; or it showed PRINT, which was
    confirmed, and the viewer has no key open (`state`, as turned_away has it)."""
    from model import Snapshot, Unsent
    shown, confirmed, words = {"unconfirmed": (PRINT, "", ""), "changed": (OTHER_PRINT, PRINT, ""),
                               "unsigned": ("", PRINT, ""),
                               "unfit": ("", "", "the encrypted connection failed: bad signature")}.get(kind, ("", "", ""))
    return Snapshot(reachable=False, ever_reached=ever, unreachable_for=since, held=confirmed,
                    unsent=Unsent(kind, shown, confirmed, words),
                    signing=turned_away(state="none" if kind == "unsigned" and state == "ready" else state).signing, **kw)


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
        self.chosen: list = []               # every group it was told to show, as it changed

    def watch(self, lead) -> None:
        if not self.watched or self.watched[-1] != lead:
            self.watched.append(lead)

    def choose(self, group) -> None:
        if not self.chosen or self.chosen[-1] != group:
            self.chosen.append(group)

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
