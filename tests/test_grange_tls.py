# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""The encrypted connection to a grange and the key it is held to (agent-grange's requirements,
5.8, from release 1.5.0): that a grange is sent nothing unless it shows the key a person
confirmed for it, and no call that is not signed, and what is said of one that is sent nothing.
The granges are our own, on free ports of this computer, with keys made for the run."""
import hashlib
import json
import logging
import socket
import ssl
import threading
import time
import types

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding
from OpenSSL import SSL

import grange_tls
import grangeapi
import main
import settings
from grangeapi import NotSent, Unreachable
from settings import Settings, held
from standins import FakeGrange, Signs, a_source, an_api, closed_port, lead
from tls_impostor import Impostor
from tls_standins import HELD, TLS, TlsKey
from tls_standins import serve as encrypted

OTHER = "sha256:" + "0" * 64


@pytest.fixture
def grange():
    g = FakeGrange("djp3")
    yield g
    g.close()


@pytest.fixture
def server():
    """A server that does one thing with each connection it is given, and what it was sent."""
    made = []

    def make(serving):
        listening, got = socket.create_server(("127.0.0.1", 0)), []

        def run():
            while True:
                try:
                    sock, _ = listening.accept()
                except OSError:
                    return
                with sock:
                    try:
                        serving(sock, got)
                    except (OSError, SSL.Error):
                        pass

        threading.Thread(target=run, daemon=True).start()
        made.append(listening)
        return listening.getsockname()[1], got

    yield make
    for listening in made:
        listening.close()


def ended(stand_in) -> int:
    """How many connections the stand-in was made, once the first of them has ended there too."""
    end = time.monotonic() + 5
    while not stand_in.server.over and time.monotonic() < end:
        time.sleep(0.01)
    return stand_in.server.over


def not_sent(ask) -> NotSent:
    with pytest.raises(NotSent) as e:
        ask()
    assert not isinstance(e.value, (OSError, grangeapi.ApiError)), "it is no answer, and not nothing answering"
    return e.value


class Counts(Signs):
    """A key that keeps count of what it was asked to sign."""
    asked = 0

    def headers(self, *args):
        self.asked += 1
        return super().headers(*args)


# ---- the key a grange is held to -----------------------------------------------------------

def test_the_hash_is_of_the_keys_1312_bytes_and_not_of_the_certificate():
    """As agent-grange's R5.51 has it: the bytes that follow this head in the certificate."""
    der = TLS.certificate.public_bytes(Encoding.DER)
    at = der.index(bytes.fromhex("30820532300b06096086480165030403110382052100")) + 22
    assert TLS.hash == "sha256:" + hashlib.sha256(der[at:at + 1312]).hexdigest()
    assert len(TLS.hash) == 71 and grange_tls.is_hash(TLS.hash)
    assert not any(map(grange_tls.is_hash, ("", TLS.hash[7:], TLS.hash.upper(), TLS.hash + "0", None, 7)))


def test_a_grange_that_shows_the_key_confirmed_for_it_is_asked(grange):
    key = Counts()
    assert an_api(grange.port, sign=key.headers).health().body["grange"] == "djp3"
    assert grange.requests == [("GET", "/health")] and key.asked == 1


def test_a_grange_whose_key_nobody_has_confirmed_is_sent_nothing_and_its_key_is_said(grange):
    key = Counts()
    wrong = not_sent(an_api(grange.port, sign=key.headers, held="").health)
    assert (wrong.kind, wrong.shown, wrong.held) == ("unconfirmed", HELD, "")
    assert ended(grange) == 1 and grange.requests == [], "it proved its key, and was sent nothing"
    assert key.asked == 0, "and nothing was signed for it"


def test_a_grange_that_shows_another_key_than_the_one_confirmed_is_sent_nothing(grange):
    key = Counts()
    wrong = not_sent(an_api(grange.port, sign=key.headers, held=OTHER).health)
    assert (wrong.kind, wrong.shown, wrong.held) == ("changed", HELD, OTHER)
    assert ended(grange) == 1 and grange.requests == [] and key.asked == 0


def test_a_grange_is_held_to_its_key_with_no_key_here_to_sign_with_too(grange):
    """So that its fingerprint can be seen to while a key is still being made. With the one
    confirmed for it, what is left is that there is nothing to sign with."""
    assert not_sent(an_api(grange.port, sign=None, held="").health).kind == "unconfirmed"
    assert not_sent(an_api(grange.port, sign=None, held=OTHER).health).kind == "changed"
    wrong = not_sent(an_api(grange.port, sign=None, held=HELD).health)
    assert (wrong.kind, wrong.shown, wrong.held) == ("unsigned", "", HELD)
    assert grange.requests == []


def test_every_call_is_held_to_the_key_whatever_it_asks(grange):
    api = an_api(grange.port, held=OTHER)
    for ask in (api.health, api.version, api.agents, api.mesh, api.tailnet, lambda: api.gossip("alice-web"),
                lambda: api.ping("100.64.0.6:7789")):
        assert not_sent(ask).kind == "changed"
    assert grange.requests == []


def addresses(monkeypatch, *ports) -> None:
    """The system's lookup, stood in for: a name whose addresses lead to these ports here."""
    monkeypatch.setattr(grangeapi.socket, "getaddrinfo", lambda *args, **kwargs: [
        (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("127.0.0.1", port)) for port in ports])


@pytest.mark.parametrize("first", ["says nothing", "shows another key", "speaks plain HTTP", "hangs up", "is shut"])
def test_a_name_whose_first_address_is_not_the_confirmed_grange_is_reached_at_its_second(
        grange, server, monkeypatch, first):
    sent, other = [], None
    if first == "shows another key":
        other = FakeGrange("someone-else", key=TlsKey())
        port = other.port
    elif first == "is shut":
        port = closed_port()
    else:
        def serving(sock, got):
            got.append(sock.recv(65536))
            if first == "says nothing":
                time.sleep(1.5)
            elif first == "speaks plain HTTP":
                sock.sendall(b"HTTP/1.0 400 Bad Request\r\n\r\n")
        port, sent = server(serving)
    addresses(monkeypatch, port, grange.port)
    try:
        assert an_api(7788, "two.example", timeout=0.5).health().body["grange"] == "djp3"
    finally:
        if other is not None:
            other.close()
    assert all(b"GET" not in part and b"Grange-" not in part for part in sent), "the start of a handshake, and no more"
    assert other is None or other.requests == []


def test_a_name_none_of_whose_addresses_is_the_confirmed_grange_says_what_tells_the_most(server, monkeypatch):
    a, b = (FakeGrange(name, key=TlsKey()) for name in ("a", "b"))
    web, _ = server(lambda sock, got: sock.sendall(b"HTTP/1.0 400 Bad Request\r\n\r\n"))
    nothing = closed_port()

    def said(*ports, held=HELD):
        addresses(monkeypatch, *ports)
        wrong = not_sent(an_api(7788, "two.example", held=held, timeout=0.5).health)
        return wrong.kind, wrong.shown

    try:
        changed = ("changed", a.server.key.hash)
        assert said(web, a.port) == said(a.port, web) == said(a.port, nothing) == said(nothing, a.port) == changed
        assert said(web, nothing) == said(nothing, web) == ("plain", "")
        made = b.server.over
        assert said(a.port, b.port, held="") == ("unconfirmed", a.server.key.hash)
        assert b.server.over == made, "with none confirmed, the first one shown is the one to ask about"
        addresses(monkeypatch, nothing, nothing)
        with pytest.raises(Unreachable, match=r"two\.example:7788/health: ConnectionRefusedError"):
            an_api(7788, "two.example", timeout=0.5).health()
        assert a.requests == b.requests == []
    finally:
        a.close()
        b.close()


def test_every_connection_is_held_to_the_key_and_not_the_first_alone(grange):
    """The grange's key changes between two calls, and then the first one is back: nothing is
    asked meanwhile, and the next call goes on by itself."""
    api = an_api(grange.port)
    assert api.health().status == 200
    grange.server.key = TlsKey()                    # make new-tls-key, or something else at the address
    for _ in range(3):
        wrong = not_sent(api.health)
        assert (wrong.kind, wrong.shown, wrong.held) == ("changed", grange.server.key.hash, HELD)
    assert grange.requests == [("GET", "/health")]
    grange.server.key = TLS
    assert api.health().status == 200 and len(grange.requests) == 2


def test_a_copy_of_a_granges_certificate_is_no_use_without_its_key():
    """The certificate is no secret: any caller is shown it. Whoever shows it has to sign the
    handshake with the key it carries, which is checked though the certificate is not."""
    impostor = Impostor(TLS.certificate, TlsKey().key)
    wrong = not_sent(an_api(impostor.port).health)
    impostor.close()
    assert impostor.answer == 21, "it was told no, in the handshake"
    assert (wrong.kind, wrong.words) == ("unfit", "the encrypted connection failed: bad signature")


@pytest.mark.parametrize("confirmed", [HELD, ""], ids=["confirmed", "not confirmed"])
def test_a_grange_with_the_right_key_over_a_classical_key_exchange_is_sent_nothing(confirmed):
    """One built or set up wrong, since a grange takes the post-quantum one alone. Nobody is asked
    to confirm such a one either."""
    impostor = Impostor(TLS.certificate, TLS.key)                   # it knows X25519 and no other
    wrong = not_sent(an_api(impostor.port, held=confirmed).health)
    impostor.close()
    assert (wrong.kind, wrong.words) == ("unfit", "its key exchange is not the post-quantum one that a grange takes")
    assert impostor.answer == 20, "the handshake was good, and that was all it got"


def test_the_connection_is_tls_1_3_with_the_exchange_a_grange_takes(server):
    def serving(sock, got):
        over = encrypted(sock)
        got.append((over._tls.get_protocol_version_name(), over._tls.get_group_name(), over._tls.get_servername()))

    port, got = server(serving)
    with pytest.raises(Unreachable):
        an_api(port, "localhost", timeout=2).health()
    assert got == [("TLSv1.3", "X25519MLKEM768", None)], "and the name asked for is not sent in the clear"


# ---- what is no grange, or an older one ----------------------------------------------------

def test_a_grange_that_speaks_plain_http_is_told_nothing_and_there_is_no_going_back_to_it(server):
    """One from before 1.5.0: it takes the start of a handshake for a bad request."""
    port, got = server(lambda sock, got: (got.append(sock.recv(65536)),
                                          sock.sendall(b"HTTP/1.0 400 Bad Request\r\n\r\n")))
    key = Counts()
    wrong = not_sent(an_api(port, sign=key.headers).health)
    assert (wrong.kind, wrong.shown, wrong.words) == ("plain", "", "") and key.asked == 0
    [hello] = got
    assert hello[0] == 0x16 and not any(word in hello for word in (b"HTTP", b"GET", b"Grange", b"mira"))


@pytest.mark.parametrize("says", [b"HTTP/1.0 400 Bad Request\r\n\r\n", b"<!DOCTYPE HTML>\n<html>", b"SSH-2.0-barn\r\n"])
@pytest.mark.parametrize("first", [True, False])
def test_what_does_not_speak_tls_is_told_apart_however_soon_it_answers(server, says, first):
    """Its answer can be there before the handshake first looks for one, or only after a wait."""
    def serving(sock, got):
        if not first:
            sock.recv(65536)
            time.sleep(0.1)
        sock.sendall(says)
        sock.recv(65536)

    port, _ = server(serving)
    sock = socket.create_connection(("127.0.0.1", port))
    if first:
        sock.recv(1, socket.MSG_PEEK)                    # it has come
    with sock, pytest.raises(grange_tls.NotEncrypted):
        grange_tls.connect(sock, HELD, time.monotonic() + 5)


def test_a_server_with_another_kind_of_key_is_not_a_grange(server):
    web = TlsKey(rsa.generate_private_key(public_exponent=65537, key_size=2048))
    assert web.hash == ""
    port, got = server(lambda sock, got: got.append(encrypted(sock, web).makefile().read(1)))
    for confirmed in ("", HELD):
        wrong = not_sent(an_api(port, held=confirmed).health)
        assert (wrong.kind, wrong.words) == ("unfit", "an answer that is not a grange's")
    assert not any(got)


def test_a_certificate_that_cannot_be_read_is_not_a_granges(server):
    """Of a version there is none of: the library raises an error of its own over that."""
    odd = TlsKey()
    der = odd.certificate.public_bytes(Encoding.DER).replace(b"\xa0\x03\x02\x01\x02", b"\xa0\x03\x02\x01\x04", 1)
    odd.certificate = types.SimpleNamespace(public_bytes=lambda _: ssl.DER_cert_to_PEM_cert(der).encode())
    port, got = server(lambda sock, got: got.append(encrypted(sock, odd).makefile().read(1)))
    wrong = not_sent(an_api(port).health)
    assert (wrong.kind, wrong.words) == ("unfit", "an answer that is not a grange's") and not any(got)


def test_a_server_of_an_older_tls_is_refused(server):
    def serving(sock, got):
        context = TlsKey(rsa.generate_private_key(public_exponent=65537, key_size=2048)).context()
        context.set_min_proto_version(SSL.TLS1_2_VERSION)
        context.set_max_proto_version(SSL.TLS1_2_VERSION)
        tls = SSL.Connection(context, sock)
        tls.set_accept_state()
        tls.do_handshake()
        got.append("connected")

    port, got = server(serving)
    wrong = not_sent(an_api(port).health)
    assert wrong.kind == "unfit" and wrong.words.startswith("the encrypted connection failed: ") and got == []


def test_what_it_says_of_itself_in_a_handshake_that_fails_is_kept_to_a_length_and_to_one_line(server, monkeypatch):
    """The words are OpenSSL's, for whatever answered: they are drawn, and logged."""
    def failing(sock, held, until, shown_by=None):
        raise OSError(grangeapi.errno.EPROTO, "the encrypted connection failed: no\x1b[2J\nway " + "x" * 1000)

    monkeypatch.setattr(grange_tls, "connect", failing)
    port, _ = server(lambda sock, got: sock.recv(65536))
    wrong = not_sent(an_api(port).health)
    assert wrong.kind == "unfit" and len(wrong.words) == 400 and wrong.words.endswith("…")
    assert "\x1b" not in wrong.words and "\n" not in wrong.words


def test_a_port_that_takes_the_connection_and_closes_it_is_one_where_nothing_answers(server):
    """As Docker's does while the grange behind it is starting. It is no word on what is there."""
    port, _ = server(lambda sock, got: sock.recv(65536))
    with pytest.raises(Unreachable, match=rf"127\.0\.0\.1:{port}/health: ConnectionResetError"):
        an_api(port).health()


def test_an_answer_cut_short_is_no_answer(server):
    """Whoever is on the way can end a connection, and must not pass off half of an answer as
    the whole of it: with no length given, the end has to be said on the encrypted side."""
    def serving(whole):
        def go(sock, got):
            over = encrypted(sock)
            over.makefile().readline()
            over.sendall(b'HTTP/1.0 200 OK\r\n\r\n{"cursor": 7, "groups": []}')
            if whole:
                over._tls.shutdown()
        return go

    assert an_api(server(serving(True))[0]).health().body == {"cursor": 7, "groups": []}
    with pytest.raises(Unreachable, match="ConnectionResetError"):
        an_api(server(serving(False))[0]).health()


# ---- how long it may take --------------------------------------------------------------------

def test_a_grange_that_never_ends_the_handshake_is_given_up_on(server):
    port, _ = server(lambda sock, got: time.sleep(1.5))
    began = time.monotonic()
    with pytest.raises(Unreachable, match="TimeoutError"):
        an_api(port, timeout=0.3).health()
    assert time.monotonic() - began < 1.2


def test_a_grange_that_answers_a_byte_at_a_time_gets_no_longer_than_one_that_does_not_answer(server):
    def serving(sock, got):
        over = encrypted(sock)
        over.makefile().readline()
        over.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 500\r\n\r\n")
        for _ in range(60):
            over.sendall(b" ")
            time.sleep(0.05)

    began = time.monotonic()
    with pytest.raises(Unreachable, match="TimeoutError"):
        an_api(server(serving)[0], timeout=0.4).health()
    assert time.monotonic() - began < 1.5


def in_pieces(pieces: int, size: int, every: float, whole: int = 0):
    """A grange that sends a JSON string of `pieces` pieces, one `every` so many seconds, and says
    that `whole` bytes are to come: as many, unless another number is given."""
    def serving(sock, got):
        over = encrypted(sock)
        over.makefile().readline()
        over.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % (whole or pieces * size + 2))
        over.sendall(b'"')
        for _ in range(pieces):
            over.sendall(b"x" * size)
            time.sleep(every)
        over.sendall(b'"')
        time.sleep(2.0 if whole else 0.2)
    return serving


def test_a_long_answer_over_a_slow_link_is_read_to_its_end(server):
    """A board of a thousand lead agents is some megabytes: it comes for longer than a call may
    go without an answer, and it does come."""
    began = time.monotonic()
    reply = an_api(server(in_pieces(12, 50_000, 0.1))[0], timeout=0.5).health()
    assert reply.body == "x" * 600_000 and time.monotonic() - began > 1.0


def test_an_answer_that_stops_coming_is_waited_for_no_longer_than_one_that_never_came(server):
    began = time.monotonic()
    with pytest.raises(Unreachable, match="TimeoutError"):       # what came of it earned it seconds more
        an_api(server(in_pieces(1, 1_000_000, 0.0, whole=2_000_000))[0], timeout=0.5).health()
    assert time.monotonic() - began < 1.5


# ---- the live source: nothing is sent, and what it says of that ------------------------------

def test_the_source_says_what_a_grange_showed_that_nobody_has_confirmed_and_reads_it_once_somebody_has(grange):
    grange.set_leads([lead("alice-web", 2)])
    src = a_source(grange.port, agents_wait=0, held="")
    src.watch("alice-web")
    assert not src.poll_api()
    snap = src.snapshot()
    assert not snap.reachable and not snap.ever_reached and snap.refusal is None and snap.held == ""
    assert (snap.unsent.kind, snap.unsent.shown, snap.unsent.held) == ("unconfirmed", HELD, "")
    assert not (src.poll_tailnet() or src.poll_ping() or src.poll_gossip() or src.poll_group())
    assert ended(grange) == 1 and grange.requests == [], "one look, by the board's round, and nothing sent"
    src.hold(HELD)                                   # a person compared it, and confirmed it
    assert src.poll_api()
    snap = src.snapshot()
    assert snap.reachable and snap.unsent is None and snap.held == HELD and [la.name for la in snap.leads] == ["alice-web"]


def test_the_source_stops_the_picture_at_another_key_and_goes_on_once_the_confirmed_one_is_back(grange):
    grange.set_leads([lead("alice-web", 2)])
    src = a_source(grange.port, agents_wait=0)
    assert src.poll_api() and len(src.snapshot().leads) == 1
    asked = len(grange.requests)
    grange.server.key = TlsKey()
    assert not src.poll_api()
    snap = src.snapshot()
    assert not snap.reachable and snap.ever_reached and snap.unreachable_for is not None
    assert (snap.unsent.kind, snap.unsent.shown, snap.unsent.held) == ("changed", grange.server.key.hash, HELD)
    assert [la.name for la in snap.leads] == ["alice-web"], "what was read before stays, as when nothing answers"
    assert len(grange.requests) == asked
    grange.server.key = TLS
    assert src.poll_api()
    snap = src.snapshot()
    assert snap.reachable and snap.unsent is None


def test_a_fingerprint_that_is_forgotten_is_asked_about_as_the_first_was(grange):
    src = a_source(grange.port, agents_wait=0)
    assert src.poll_api()
    grange.server.key = TlsKey()                     # make new-tls-key
    assert not src.poll_api() and src.snapshot().unsent.kind == "changed"
    src.hold("")                                     # its user says the key is new: the old one is forgotten
    assert not src.poll_api()
    snap = src.snapshot()
    assert (snap.unsent.kind, snap.unsent.shown, snap.unsent.held) == ("unconfirmed", grange.server.key.hash, "")
    src.hold(grange.server.key.hash)
    assert src.poll_api() and src.snapshot().unsent is None


def test_the_source_tells_what_does_not_speak_tls_from_nothing_answering(server):
    port, _ = server(lambda sock, got: (sock.recv(65536), sock.sendall(b"HTTP/1.0 400 Bad Request\r\n\r\n")))
    src = a_source(port, agents_wait=0)
    assert not src.poll_api()
    snap = src.snapshot()
    assert not snap.reachable and (snap.unsent.kind, snap.unsent.shown) == ("plain", "")
    nowhere = a_source(closed_port(), agents_wait=0)
    assert not nowhere.poll_api() and nowhere.snapshot().unsent is None


def test_a_round_that_was_sent_nothing_waits_longer_and_no_longer_than_until_something_is_done(grange, monkeypatch):
    """What answers shows the same until a person has seen to it, so it is looked at again every
    few seconds and not every second; and at once when the fingerprint is confirmed."""
    import live
    monkeypatch.setattr(live, "UNSENT_S", 30.0)
    src = a_source(grange.port, agents_wait=0.2, held="")
    src.start()
    try:
        deadline = time.monotonic() + 5
        while src.snapshot().unsent is None and time.monotonic() < deadline:
            time.sleep(0.02)
        assert src.snapshot().unsent.kind == "unconfirmed"
        time.sleep(1.2)
        assert grange.server.over == 1, "one look in that time, where a grange that does not answer is asked each second"
        src.hold(HELD)
        deadline = time.monotonic() + 5
        while not src.snapshot().reachable and time.monotonic() < deadline:
            time.sleep(0.02)
        assert src.snapshot().reachable, "read at once, and not when the half minute was up"
    finally:
        src.stop()


def test_a_viewer_whose_key_opens_reads_the_grange_without_waiting_out_the_pause(grange, monkeypatch):
    import live
    monkeypatch.setattr(live, "UNSENT_S", 30.0)
    key = Signs("locked")
    src = a_source(grange.port, agents_wait=0.2, signer=key)
    src.start()
    try:
        deadline = time.monotonic() + 5
        while src.snapshot().unsent is None and time.monotonic() < deadline:
            time.sleep(0.02)
        assert src.snapshot().unsent.kind == "unsigned" and grange.requests == []
        key.status = Signs().status                  # its passphrase was typed, in the settings
        deadline = time.monotonic() + 5
        while not src.snapshot().reachable and time.monotonic() < deadline:
            time.sleep(0.02)
        assert src.snapshot().reachable
    finally:
        src.stop()


# ---- what is kept ----------------------------------------------------------------------------

def test_the_fingerprints_confirmed_are_kept_by_address_and_port(isolated):
    kept = {"127.0.0.1:7788": HELD, "barn.example:17981": OTHER, "[fd7a::5]:7788": OTHER}
    assert Settings(grange_tls_keys=dict(kept)).save()
    loaded = Settings.load()
    assert loaded.grange_tls_keys == kept
    assert Settings().grange_tls_keys == {} and Settings().grange_tls_keys is not Settings().grange_tls_keys
    assert held(loaded, "127.0.0.1", 7788) == HELD and held(loaded, "fd7a::5", 7788) == OTHER
    assert held(loaded, "127.0.0.1", 7789) == held(loaded, "localhost", 7788) == "", "an address is the host and the " \
        "port as the viewer was given them (R5.52)"


def test_what_could_not_be_written_holds_for_the_run_whichever_grange_is_read_in_between(isolated, monkeypatch):
    """The viewer goes to another grange and comes back: each time, the settings are read anew."""
    assert settings.Settings(grange_tls_keys={"barn.example:7788": HELD}).save()
    write = settings.write_json
    monkeypatch.setattr(settings, "write_json", lambda path, value: False)
    assert not settings.load().hold("127.0.0.1:7788", HELD) and not settings.load().hold("barn.example:7788", "")
    assert main.live_source("127.0.0.1", 7788).api.held == HELD, "confirmed"
    assert main.live_source("barn.example", 7788).api.held == "", "and forgotten"
    monkeypatch.setattr(settings, "write_json", write)
    assert settings.load().save(), "once the file can be written it has them, and is what counts again"
    assert json.loads(settings.Settings.path().read_text())["grange_tls_keys"] == {"127.0.0.1:7788": HELD}
    settings.Settings.path().unlink()
    assert settings.load().grange_tls_keys == {}


def test_an_entry_that_is_no_fingerprint_of_a_grange_is_passed_over(isolated, caplog):
    """The file can be written by hand. An address there is taken as it is looked up."""
    (isolated / "settings.json").write_text(
        '{"grange_tls_keys": {"Barn.Example.:7788": "%s", "barn.example": "%s", "a:1": "sha256:12", "b:1": 7, '
        '"c:x": "%s", "http://d:1": "%s"}}' % (HELD, HELD, HELD, HELD))
    with caplog.at_level(logging.WARNING):
        assert Settings.load().grange_tls_keys == {"barn.example:7788": HELD}
    assert caplog.text.count("it is passed over") == 5 and HELD not in caplog.text
    (isolated / "settings.json").write_text('{"grange_tls_keys": ["%s"], "grange_port": 7790}' % HELD)
    loaded = Settings.load()
    assert (loaded.grange_tls_keys, loaded.grange_port) == ({}, 7790)


# ---- the copy of the app itself --------------------------------------------------------------

def test_this_copy_can_make_the_connection():
    assert grange_tls.cannot_connect() == ""


def test_a_copy_that_cannot_make_the_connection_says_why(monkeypatch):
    monkeypatch.setattr(grange_tls, "EXCHANGE", "one it does not have")
    assert grange_tls.cannot_connect() == ("this copy cannot reach a grange: its key exchange is not the post-quantum "
                                           "one that a grange takes")
    monkeypatch.setattr(grange_tls.mldsa.MLDSA44PrivateKey, "generate", lambda: 1 / 0)
    assert grange_tls.cannot_connect() == "this copy cannot reach a grange: division by zero"
