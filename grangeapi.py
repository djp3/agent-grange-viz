# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""
The grange's API as a grange of agent-grange 1.5.0 serves it (docs/openapi.yaml), on
127.0.0.1:<GRANGE_PORT> or at whatever address and port the viewer was given (address.py):
GET /health, /version and /v1/agents, and the four routes the viewer reads the mesh and the
tailnet from: GET /v1/mesh, GET /v1/mesh/gossip, GET /v1/tailnet and POST /v1/tailnet/ping.
It is all the viewer reads. The sidecar is reached through the grange and no other way.

Every call goes over an encrypted connection, and never otherwise: a grange's port speaks
TLS 1.3 and nothing else (its requirements, 5.8), on this computer as on another, and there
is no plain HTTP here to fall back to. No authority vouches for a grange. It shows a key of
its own, and the hash of that key, its fingerprint, is what a person compared with the one
the grange's user has, and confirmed (grange_tls.py). `held` is the one confirmed for the
address, and the key shown is looked at before anything is sent, at every connection.

Every call is signed (signing.py): a grange answers no other, and the viewer makes no other.
What signs is handed in as `sign`, which gives the headers for a method and a request target;
the target goes to the grange exactly as it was signed, since a grange checks the signature
against the request line as it arrived. It is signed once the connection is made: a call is
good for a minute from then.

Five things are told apart, because the viewer draws each differently:

  • nothing answers (refused, reset, timed out): Unreachable is raised. The port is published
    by the sidecar container, so this is what a stopped sidecar looks like;
  • nothing was sent: NotSent is raised, and says which of these it was. What answers does not
    speak TLS ("plain": a grange from before release 1.5.0, or no grange); it speaks it as no
    grange does ("unfit"); it shows a fingerprint that nobody has confirmed ("unconfirmed") or
    another than the one confirmed ("changed"); or there is no key here to sign with
    ("unsigned"). In each the connection was closed with nothing on it but a handshake;
  • the image is out of date: every route answers 503 with one JSON body naming the built
    commit, the tag's commit and the fix (R5.16). That body comes back as a Reply with
    stale=True; it is a state to show, not an error;
  • the grange turns the call away, for its signature (401) or for what the key that signed
    it may ask (403), and says which in a code (R5.42): Refused is raised, with the code and
    the numbers the refusal gives beside it;
  • anything else that is not a 200 raises ApiError.

A 404 from one of the four is told apart too: the method answers None, which the viewer
draws as "not known". A grange answers it for a group it does not carry (R5.19), and a
grange older than the route for the route itself.

Every word in an answer is made safe to draw as it comes in here (`cleaned`), whichever field
it is in. Many were typed on another machine, and a terminal obeys what it is sent: it would
clear the screen for an escape sequence in a teammate's id, or fill the clipboard. One answer
is shown as it is and not read: the gossip message. It leaves here as text, written out again
as JSON in which every such character is its \\u escape (`fmt.json_text`).

The viewer never writes: PUT /v1/statement is a lead agent's and PUT /v1/key a super user's,
and neither is here. Its one POST asks the grange for a ping. That sends a packet and changes
nothing the grange holds but the last result it keeps for that device.
"""
from __future__ import annotations

import errno
import http.client
import json
import socket
import time
import urllib.parse
from dataclasses import dataclass
from datetime import timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable, Optional

import grange_tls
from fmt import json_text, one_id, one_line
from address import written
from model import DEFAULT_HOST, DEFAULT_PORT

MAX_BODY = 32 << 20                      # a board gives each lead agent's key entry, about 5 KB, with its
                                         # agents, and a group has at most 1000 lead agents (R5.17)
BODY_RATE = 64 << 10                     # bytes a second: an answer's body that comes at least this fast is
                                         # waited for, however long it is
BODY_PIECE = 64 << 10                    # bytes read of it at a time, at most
SIDECAR_WAIT = 2.0                       # how long a grange may wait on its sidecar's daemon before it
                                         # answers /v1/tailnet, and for a pong (R5.26, R5.27)
NOT_NOW = (404, 429, 502)                # a ping there is nothing to learn from: no such route or address,
                                         # another ping still running, the daemon out of reach
IDS = ("grange", "id", "lead_agent", "group", "groups", "name")     # the fields that name a grange, a lead
                                                                    # agent or a group (`name`: a board's group)
WORDS_MOST = 400                         # characters kept of what an answer that is no 200 says of itself: a
                                         # grange's own words run to two lines
REASON_MOST = 64                         # and of a refusal's code; the longest a grange has is 27
WHOLE_MOST = (1 << 53) - 1               # a serial, or a time in milliseconds, is a whole number from 1 to
                                         # this, which every JSON reader keeps exact


def cleaned(value: Any, field: str = "") -> Any:
    """An answer with every text in it on one line and free of control characters. All of them,
    and not a list of those known to be drawn: a field that is drawn later is then safe as well.
    A field whose own name has such a character is left out. No grange has one, and with its
    name made safe it could pass for a field that the viewer knows, and take that one's place."""
    if isinstance(value, str):
        return one_id(value) if field in IDS else one_line(value)
    if isinstance(value, dict):
        return {k: cleaned(v, k) for k, v in value.items() if one_line(k) == k}
    if isinstance(value, list):
        return [cleaned(v, field) for v in value]
    return value


def cut(words: str, most: int) -> str:
    """Words no longer than `most` characters: longer ones end in … where they were cut."""
    return words if len(words) <= most else words[:most - 1] + "…"


def _tells(wrong: Exception) -> int:
    """How much a failure at one address of a name tells, against one at another."""
    return TELLS.get(wrong.kind, 0) if isinstance(wrong, NotSent) else 0


def _query(**named) -> str:
    """?name=value&… for every one that has a value; nothing when none has."""
    pairs = [f"{name}={urllib.parse.quote(str(value), safe='')}" for name, value in named.items() if value]
    return "?" + "&".join(pairs) if pairs else ""


class Unreachable(OSError):
    """Nothing answered where the grange's API is: refused, reset, or silent past the timeout."""


TELLS = {"changed": 3, "plain": 2, "unfit": 1}      # of what went wrong at each address of a name, what tells
                                                    # the most


class NotSent(Exception):
    """Something answers where the grange's API is, and nothing was sent to it. `kind` says why:

      plain         it does not speak TLS: a grange from before release 1.5.0, or no grange
      unfit         it speaks TLS as no grange does, and `words` says how
      unconfirmed   it shows a key that nobody has confirmed: `shown` is its hash, its fingerprint
      changed       it shows another key than the one confirmed, `held`
      unsigned      it showed the key it is held to, and there is no key here to sign a call with

    Trying again comes to the same until something is done about it, by a person for all but
    "plain" and "changed": an older grange may be updated, and the confirmed one may be back."""

    def __init__(self, kind: str, shown: str = "", held: str = "", words: str = ""):
        super().__init__(f"nothing was sent ({kind})" + (f": {words}" if words else ""))
        self.kind, self.shown, self.held, self.words = kind, shown, held, words


class ApiError(Exception):
    """The grange answered, with something the viewer has no use for."""

    def __init__(self, status: int, message: str):
        super().__init__(f"HTTP {status}: {message}")
        self.status = status
        self.message = message


class Refused(ApiError):
    """The grange turned the call away: for its signature (401), or for what the key that
    signed it may ask (403). `reason` is its code for why (R5.42), and `said` the whole of
    its answer, made safe to draw: the numbers it speaks of are fields there."""

    def __init__(self, status: int, message: str, reason: str, said: dict):
        super().__init__(status, message)
        self.reason = reason
        self.said = said

    def number(self, name: str) -> Optional[int]:
        """A serial or a time it gave beside its reason, or None when it gave none there. One that
        no grange could mean is none: it is what answers on the port that says it, and a number
        of hundreds of digits is one no sum can be done with, and no row can hold."""
        value = self.said.get(name)
        return value if isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= WHOLE_MOST else None


@dataclass
class Reply:
    status: int
    body: Any                            # the parsed JSON
    stale: bool = False                  # the 503 "image out of date" body (R5.16)
    left_out: int = 0                    # of a gossip message: how many lead agents whose key was removed
                                         # were taken out of its digest before it was written out
    date: Optional[float] = None         # the grange's clock as it sent this, in seconds since 1970: what
                                         # its Date header says, to the second. None: it was not stamped


def stamped(header: Optional[str]) -> Optional[float]:
    """When an answer was sent by the clock of whoever sent it: its Date header as seconds since
    1970, or None when there is none or it is no date."""
    if not header:
        return None
    try:
        when = parsedate_to_datetime(header)
        return (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).timestamp()
    except (TypeError, ValueError, OverflowError):
        return None


def without_removed(message: Any, removed: dict) -> int:
    """Take out of a gossip message's digest of lead agents each one whose key was removed, and
    say how many went. `removed` is lead agent id -> the key serial of its removal. An entry
    goes only where its key serial is that removal's: a lead agent given a key since then has
    a higher one, and is nobody removed any more."""
    group = message.get("group") if isinstance(message, dict) else None
    digest = group.get("lead_agent_digest") if isinstance(group, dict) else None
    if not isinstance(digest, dict):
        return 0
    gone = [lead for lead, said in digest.items()
            if lead in removed and isinstance(said, list) and said[:1] == [removed[lead]]]
    for lead in gone:
        del digest[lead]
    return len(gone)


class GrangeApi:
    def __init__(self, port: int = DEFAULT_PORT, host: str = DEFAULT_HOST, timeout: float = 3.0,
                 sign: Optional[Callable[[str, str, Optional[bytes]], dict]] = None, held: str = ""):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.sign = sign                 # (method, request target, body) -> the headers that sign that call;
                                         # None, or no headers: there is no key, and the call is not made
        self.held = held                 # the fingerprint a person confirmed for this address and port: the
                                         # grange is held to it at every connection. "": none, and nothing
                                         # is sent. It may be set while calls are made: the next one goes by it

    # ------------------------------------------------------------------ routes
    def health(self) -> Reply:
        return self._get("/health")

    def version(self) -> Reply:
        return self._get("/version")

    def agents(self, after: Optional[int] = None, wait: Optional[float] = None) -> Reply:
        """The whole merged picture. With `after` equal to the grange's cursor the request is
        held up to `wait` seconds (R5.7); the socket waits a little longer than that."""
        query = []
        if after is not None:
            query.append(f"after={int(after)}")
        if wait is not None:
            query.append(f"wait={wait:g}")
        path = "/v1/agents" + ("?" + "&".join(query) if query else "")
        held = wait if (after is not None and wait is not None) else 0.0
        return self._get(path, timeout=self.timeout + max(0.0, held))

    def mesh(self, group: Optional[str] = None) -> Optional[Reply]:
        """GET /v1/mesh, what the grange knows itself of one group: `group`, or the one it
        carries when none is named. None when it answers 404: it does not carry that group, or
        has not the route. A grange that carries several and is asked for none answers 400
        (R5.19), which raises ApiError."""
        return self._unless(("GET", "/v1/mesh" + _query(group=group)), (404,))

    def gossip(self, lead_agent: str, group: Optional[str] = None, removed: Optional[dict] = None) -> Optional[Reply]:
        """GET /v1/mesh/gossip?lead_agent=<id>: what this grange holds of one lead agent, as the
        gossip message it would send: what it puts on every message of the group, its whole
        list of granges and its whole digest of lead agents, and that lead agent's key entry
        and statement, or neither when it holds none (R5.36). The Reply's body is text: the
        message as JSON, to be shown and not read (`fmt.json_text`). None when the grange
        answers 404, as `mesh` says. An id it will not answer for is a 400, and raises
        ApiError.

        The digest lists a lead agent whose key was removed too, since the removal is what the
        grange remembers of it (R4.23), and the viewer shows no such lead agent. `removed` says
        which they are, as GET /v1/mesh has them: lead agent id -> the removal's key serial.
        Each is taken out of the digest, and the Reply's `left_out` says how many were."""
        path = "/v1/mesh/gossip" + _query(lead_agent=lead_agent, group=group)
        reply = self._unless(("GET", path), (404,), clean=False)
        if reply is not None and not reply.stale:
            reply.left_out = without_removed(reply.body, removed or {})
            reply.body = json_text(reply.body)
        return reply

    def tailnet(self) -> Optional[Reply]:
        """GET /v1/tailnet, what the sidecar reports as the grange relays it; None while the
        grange does not have the route (404). The grange may read its sidecar first, for up
        to two seconds, so the socket waits that much longer."""
        return self._unless(("GET", "/v1/tailnet"), (404,), timeout=self.timeout + SIDECAR_WAIT)

    def ping(self, peer: str) -> Optional[Reply]:
        """POST /v1/tailnet/ping: one ping to one grange device, named by its address. The
        answer says whether a pong came back within two seconds, how long it took and by what
        path. None when there is nothing to learn: the grange has no such route or knows no
        such address (404), another ping is still running (429), or the grange cannot reach
        its sidecar (502)."""
        path = "/v1/tailnet/ping?peer=" + urllib.parse.quote(peer, safe="")
        return self._unless(("POST", path), NOT_NOW, timeout=self.timeout + SIDECAR_WAIT)

    # ------------------------------------------------------------------ plumbing
    def _unless(self, request: tuple, statuses: tuple, timeout: Optional[float] = None,
                clean: bool = True) -> Optional[Reply]:
        """The Reply to a request, or None when the grange answered one of `statuses`."""
        try:
            return self._ask(*request, timeout=timeout) if clean else self._ask(*request, timeout=timeout, clean=False)
        except ApiError as e:
            if e.status in statuses:
                return None
            raise

    def _get(self, path: str, timeout: Optional[float] = None) -> Reply:
        return self._ask("GET", path, timeout)

    def _connect(self, path: str = "") -> tuple:
        """(the encrypted connection, its socket) to the grange, which has proved the key it is held
        to. Nothing has been sent on it. The socket is the caller's to close. `path` is what the
        connection is for, and is in the words of an Unreachable.

        A name can have several addresses, and each is tried in turn: one has failed too when
        what answers there does not show the key held to, since nothing was sent to it. When
        none is left the call fails for what tells the most: another key, then no encryption,
        then whatever went wrong last. With no key held to, the first shown is the one to ask
        a person about."""
        there = written(self.host, self.port) + path
        failed: Optional[Exception] = None
        try:
            found = socket.getaddrinfo(self.host, self.port, type=socket.SOCK_STREAM)
        except OSError as e:
            raise Unreachable(f"{there}: {type(e).__name__}: {e}") from None
        for family, kind, proto, _, where in found:
            try:
                sock = socket.socket(family, kind, proto)
            except OSError as e:                       # with IPv6 turned off there is no making one for it
                failed = failed or Unreachable(f"{there}: {type(e).__name__}: {e}")
                continue
            try:
                sock.settimeout(self.timeout)
                sock.connect(where)
                try:
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)     # as http.client sets it
                except OSError:
                    pass
                return grange_tls.connect(sock, self.held, time.monotonic() + self.timeout), sock
            except grange_tls.NotHeld as e:
                wrong: Exception = NotSent("changed" if e.held else "unconfirmed", e.shown, e.held)
            except grange_tls.NotEncrypted:
                wrong = NotSent("plain")
            except OSError as e:
                if e.errno == errno.EPROTO:            # it answered, and as no grange does: in a few words
                    wrong = NotSent("unfit", words=cut(one_line(e.strerror or ""), WORDS_MOST))
                else:
                    wrong = Unreachable(f"{there}: {type(e).__name__}: {e}")
            sock.close()
            if isinstance(wrong, NotSent) and wrong.kind == "unconfirmed":
                raise wrong
            if failed is None or _tells(wrong) >= _tells(failed):
                failed = wrong
        raise failed or Unreachable(f"{there}: no address to connect to")

    def _ask(self, method: str, path: str, timeout: Optional[float] = None, clean: bool = True) -> Reply:
        """`clean=False` hands a 200's body on as it was parsed, for the one caller that writes it
        out again as text that is safe. Every other body, and every error's words, is cleaned.

        A call has `timeout` seconds from its connection being made, the viewer's own unless
        another is given, and its answer's body one more for every BODY_RATE bytes of it that
        have come, but never more than `timeout` without a byte: a whole board over a slow link
        is read, and a grange that answers a byte at a time gets no longer than one that does
        not answer."""
        over, sock = self._connect(path)
        try:
            headers = {"Accept": "application/json", "Connection": "close"}
            if method != "GET":
                headers["Content-Length"] = "0"            # the ping has no body
            # Signed now, over the target as it is sent and no body: the connection is there, and
            # the grange on it is the one a person confirmed
            signed = self.sign(method, path, None) if self.sign is not None else None
            if not signed:
                raise NotSent("unsigned", held=self.held)
            headers.update(signed)
            most = timeout or self.timeout
            began = time.monotonic()
            over.until = began + most
            conn = http.client.HTTPConnection(self.host, self.port)
            conn.default_port = http.client.HTTPS_PORT     # which its Host header goes by
            conn.sock = over                               # connected already: http.client makes none itself
            conn.request(method, path, headers=headers)
            resp = conn.getresponse()
            pieces, got = [], 0
            while got <= MAX_BODY and (piece := resp.read1(BODY_PIECE)):
                pieces.append(piece)
                got += len(piece)
                over.until = most + min(began + got / BODY_RATE, time.monotonic())
            raw = b"".join(pieces)
            status, date = resp.status, stamped(resp.getheader("Date"))
        except (OSError, http.client.HTTPException, grange_tls.Stopped) as e:
            raise Unreachable(f"{written(self.host, self.port)}{path}: {type(e).__name__}: {e}") from None
        finally:
            sock.close()
        try:
            parsed = json.loads(raw.decode("utf-8")) if raw else None
        except (UnicodeDecodeError, ValueError):
            parsed = None
        body = cleaned(parsed)
        if status == 200:
            if parsed is None:
                raise ApiError(status, f"{path} did not answer JSON")
            return Reply(status, body if clean else parsed, date=date)
        if status == 503 and isinstance(body, dict) and "built_commit" in body:
            return Reply(status, body, stale=True, date=date)
        message = body.get("error", "") if isinstance(body, dict) else ""
        message = message if isinstance(message, str) and message else one_line(raw[:120].decode("utf-8", "replace"))
        message = cut(message, WORDS_MOST)             # they are drawn, and logged: of any length they are neither
        reason = body.get("refusal_reason") if isinstance(body, dict) else None
        if status in (401, 403) and isinstance(reason, str) and reason:
            raise Refused(status, message, cut(reason, REASON_MOST), body)
        raise ApiError(status, message)
