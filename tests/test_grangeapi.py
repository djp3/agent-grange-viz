# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""The grange's local API as the viewer reads it: answers, the long-poll, the three kinds of
"no" (nothing answers, image out of date, anything else), and that it only ever reads."""
import json
import time
from pathlib import Path

import pytest

from grangeapi import ApiError, GrangeApi, Unreachable
from standins import (HOSTILE, STALE_BODY, FakeGrange, closed_port, device, entry, message, no_pong, pong, spoiled,
                      tailnet)


@pytest.fixture
def grange():
    g = FakeGrange("djp3")
    yield g
    g.close()


def test_reads_health_version_and_the_picture(grange):
    api = GrangeApi(grange.port)
    assert api.health().body["grange"] == "djp3"
    assert api.version().body["commit"].startswith("bf6e87e")
    reply = api.agents()
    assert reply.status == 200 and not reply.stale
    assert reply.body["granges"][0]["grange"] == "djp3"


def test_long_poll_waits_on_an_equal_cursor_and_answers_a_change_at_once(grange):
    api = GrangeApi(grange.port)
    cursor = api.agents().body["cursor"]
    start = time.monotonic()
    same = api.agents(after=cursor, wait=0.3)
    assert 0.25 <= time.monotonic() - start < 2.0          # held for the wait, then the same picture
    assert same.body["cursor"] == cursor
    grange.set_granges([entry("alice")])
    start = time.monotonic()
    changed = api.agents(after=cursor, wait=5)
    assert time.monotonic() - start < 1.0                   # the cursor differs: no waiting (R5.7)
    assert changed.body["cursor"] != cursor
    assert [g["grange"] for g in changed.body["granges"]] == ["djp3", "alice"]


def test_the_socket_outlasts_the_wait(grange):
    api = GrangeApi(grange.port, timeout=0.2)
    cursor = api.agents().body["cursor"]
    assert api.agents(after=cursor, wait=0.5).status == 200  # 0.5 s held with a 0.2 s timeout


def test_mesh_is_none_until_the_grange_has_it(grange):
    api = GrangeApi(grange.port)
    assert api.mesh() is None
    grange.mesh = {"grange": "djp3", "peers": []}
    assert api.mesh().body["grange"] == "djp3"


def test_the_tailnet_is_none_until_the_grange_has_it(grange):
    api = GrangeApi(grange.port)
    assert api.tailnet() is None
    grange.tailnet = tailnet([device("grange-alice", "100.64.0.6")])
    assert api.tailnet().body["devices"][0]["address"] == "100.64.0.6:7789"


def test_a_ping_is_asked_of_the_grange_by_address(grange):
    api = GrangeApi(grange.port)
    alice = "100.64.0.6:7789"
    assert api.ping(alice) is None, "a grange without the route: nothing to learn"
    grange.tailnet = tailnet([device("grange-alice", "100.64.0.6")])
    grange.pongs[alice] = pong(alice, 2.9, peer="alice")
    reply = api.ping(alice)
    assert reply.body["ok"] and reply.body["latency_ms"] == 2.9 and reply.body["peer"] == "alice"
    assert grange.requests[-1] == ("POST", "/v1/tailnet/ping?peer=100.64.0.6%3A7789"), "the address is one value"
    grange.pongs[alice] = no_pong(alice)
    reply = api.ping(alice)
    assert reply.status == 200 and reply.body["ok"] is False, "no pong is an answer, not an error"


def test_a_ping_there_is_nothing_to_learn_from_is_none(grange):
    """No such address yet (404), another ping still running (429), the daemon out of reach
    (502). None of them is the grange failing."""
    api = GrangeApi(grange.port)
    grange.tailnet = tailnet([device("grange-alice", "100.64.0.6")])
    assert api.ping("100.64.0.99:7789") is None
    for status in (429, 502):
        grange.pongs["100.64.0.6:7789"] = status
        assert api.ping("100.64.0.6:7789") is None
    grange.pongs["100.64.0.6:7789"] = 500
    with pytest.raises(ApiError):
        api.ping("100.64.0.6:7789")
    with pytest.raises(ApiError) as e:
        api.ping("")
    assert e.value.status == 400


def test_the_socket_outlasts_the_grange_waiting_on_its_sidecar(grange):
    """A grange may read its sidecar for two seconds before it answers, and wait as long for a
    pong (R5.26, R5.27). That is not the grange being gone."""
    seen = []
    api = GrangeApi(grange.port, timeout=0.3)
    ask = api._ask
    api._ask = lambda method, path, timeout=None: (seen.append((path.split("?")[0], timeout)), ask(method, path, timeout))[1]
    grange.tailnet = tailnet([device("grange-alice", "100.64.0.6")])
    api.health(), api.mesh(), api.tailnet(), api.ping("100.64.0.6:7789")
    assert seen == [("/health", None), ("/v1/mesh", None), ("/v1/tailnet", pytest.approx(2.3)),
                    ("/v1/tailnet/ping", pytest.approx(2.3))]


def test_a_stale_image_is_a_state_not_an_error(grange):
    grange.stale = STALE_BODY
    api = GrangeApi(grange.port)
    for reply in (api.health(), api.agents(), api.version(), api.mesh(), api.tailnet(), api.ping("100.64.0.6:7789")):
        assert reply.stale and reply.status == 503
        assert reply.body["tag_commit"].startswith("c0ffee")
        assert reply.body["fix"] == "make update"


def test_nothing_listening_is_unreachable():
    api = GrangeApi(closed_port(), timeout=0.5)
    with pytest.raises(Unreachable):
        api.health()
    with pytest.raises(Unreachable):
        api.agents(after=3, wait=1)


def test_a_grange_that_stops_is_unreachable(grange):
    api = GrangeApi(grange.port, timeout=0.5)
    assert api.health().status == 200
    grange.close()
    with pytest.raises(Unreachable):
        api.health()


def test_anything_else_is_an_api_error(grange):
    api = GrangeApi(grange.port)
    grange.error = 500
    with pytest.raises(ApiError) as e:
        api.health()
    assert e.value.status == 500
    grange.error = None
    with pytest.raises(ApiError) as e:
        api._get("/nowhere")
    assert e.value.status == 404 and "no route" in e.value.message


def test_it_only_reads(grange):
    api = GrangeApi(grange.port)
    api.health(), api.version(), api.agents(), api.agents(after=1, wait=0), api.mesh(), api.tailnet()
    assert grange.wrote() == []
    assert not hasattr(api, "farm")


def test_its_one_post_asks_for_a_ping_and_nothing_else(grange):
    grange.tailnet = tailnet([device("grange-alice", "100.64.0.6")])
    GrangeApi(grange.port).ping("100.64.0.6:7789")
    posts = [path for method, path in grange.requests if method != "GET"]
    assert posts == ["/v1/tailnet/ping?peer=100.64.0.6%3A7789"] and grange.wrote() == []


# ---- words from elsewhere ---------------------------------------------------------------------------
def words(value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from words(v)
    elif isinstance(value, list):
        for v in value:
            yield from words(v)
    elif isinstance(value, str):
        yield value


def test_no_text_of_any_answer_can_tell_the_terminal_to_do_anything(grange):
    """Whatever field it is in, one the viewer does not know included, and any field's name."""
    answers = Path(__file__).parent / "answers"
    grange.mesh = spoiled(json.loads((answers / "mesh-afternoon.json").read_text()))
    grange.tailnet = spoiled(json.loads((answers / "tailnet-with-pings.json").read_text()))
    grange.health, grange.version = spoiled(grange.health), spoiled(grange.version)
    grange.health.update({"new": "a field to come" + HOSTILE, "new" + HOSTILE: "another"})
    grange.set_granges([spoiled(entry("alice", agents=[("pr-7 docs", "busy")]))])
    api = GrangeApi(grange.port)
    replies = [api.health(), api.version(), api.agents(), api.mesh(), api.tailnet()]
    grange.stale = spoiled(STALE_BODY)
    replies.append(api.health())
    for reply in replies:
        said = list(words(reply.body))
        assert len(said) > 5
        assert not [w for w in said if any(ch < " " or "\x7f" <= ch <= "\x9f" for ch in w)]


def test_what_a_ping_answers_is_made_safe_as_well(grange):
    grange.tailnet = tailnet([device("grange-alice", "100.64.0.6")])
    grange.pongs = {"100.64.0.6:7789": spoiled(pong("100.64.0.6:7789"))}
    said = list(words(GrangeApi(grange.port).ping("100.64.0.6").body))
    assert said and not [w for w in said if "\x1b" in w or "\x07" in w]


def test_ids_made_to_look_like_anothers_stay_apart(grange):
    grange.set_granges([entry("bob"), entry("bob\x07"), entry("bob\x1b")])
    assert [g["grange"] for g in GrangeApi(grange.port).agents().body["granges"]] == \
        ["djp3", "bob", r"bob\x07", r"bob\x1b"]


def test_a_field_cannot_pass_for_another_once_its_name_is_made_safe(grange):
    grange.set_granges([entry("alice") | {"grange\x07": "bob", "gra\nnge": "bob"}])
    alice = GrangeApi(grange.port).agents().body["granges"][1]
    assert alice == entry("alice")


# ---- one grange's gossip message ---------------------------------------------------------------------
def test_the_gossip_message_comes_back_as_text_that_says_all_of_it_and_is_safe_to_draw(grange):
    """It is shown and not read, so nothing in it is left out or replaced as `cleaned` would:
    what a terminal would obey is written as the escape JSON has for it. Read back, the text is
    the answer the grange gave."""
    grange.gossip = {"alice": message("djp3", "alice", agents=[("fix \x1b[2J tests\u202e", "busy"), ("docs", "idle")],
                                      djp3=[1000, 5, 2, 7.2], alice=[2000, 9, 3, None])}
    api = GrangeApi(grange.port)
    reply = api.gossip("alice")
    assert reply.status == 200 and isinstance(reply.body, str) and not reply.stale
    assert json.loads(reply.body) == grange.gossip["alice"]
    assert "\x1b" not in reply.body and "\u202e" not in reply.body
    assert '"name": "fix \\u001b[2J tests\\u202e",' in reply.body
    rows = reply.body.splitlines()
    assert rows[:5] == ["{", ' "proto": 2,', ' "group": "default",', ' "superuser_public_key_hash": null,', ' "from": "djp3",']
    assert '  "alice": [2000, 9, 3, null]' in rows, "a digest entry is one row"
    assert grange.requests[-1] == ("GET", "/v1/mesh/gossip?grange=alice")

    none = api.gossip("nobody")                       # no record held: 200, the digest, and no body (R5.36)
    assert json.loads(none.body)["records"] == [] and '"alice": [2000, 9, 3, null]' in none.body


def test_a_grange_without_the_gossip_route_answers_none_and_one_with_it_refuses_what_is_no_id(grange):
    api = GrangeApi(grange.port)
    assert api.gossip("alice") is None, "404: a grange older than the route"
    grange.gossip = {}
    with pytest.raises(ApiError) as refused:
        api.gossip("Not An Id\x07")
    assert refused.value.status == 400 and refused.value.message.startswith("grange must be a grange id")
    assert grange.requests[-1] == ("GET", "/v1/mesh/gossip?grange=Not%20An%20Id%07"), "the id goes as one value"
    grange.stale = STALE_BODY
    assert api.gossip("alice").stale, "503 while the image is out of date, like every route"

