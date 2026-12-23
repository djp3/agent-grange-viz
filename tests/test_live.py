# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""The live source against a stand-in grange: what a Snapshot holds, how its ages tick, and
what it works out when records, paths and the sidecar change. Each test runs the source's
rounds by hand, on a clock it moves itself."""
import copy
import json
import pathlib
import time

import pytest

from grangeapi import Unreachable
from live import LiveSource, path_of
from model import FORGET_S
from standins import STALE_BODY, FakeClock, FakeGrange, closed_port, device, entry, message, no_pong, pong, tailnet

ANSWERS = pathlib.Path(__file__).parent / "answers"      # what a real grange's handler served


@pytest.fixture
def grange():
    g = FakeGrange("djp3")
    yield g
    g.close()


def devices(grange, *listed, **kw) -> None:
    """What the sidecar lists, as the grange relays it in GET /v1/tailnet."""
    grange.tailnet = tailnet(listed, **kw)


def dev(name: str, octet: int, **kw) -> dict:
    return device(f"grange-{name}", f"100.64.0.{octet}", **kw)


def source(grange, **kw):
    clock = FakeClock()
    return LiveSource(port=grange.port, agents_wait=0, clock=clock, **kw), clock


def test_snapshot_carries_the_configured_api_host():
    source = LiveSource(host="grange.example.test")

    assert source.snapshot().host == "grange.example.test"


def by_name(snap) -> dict:
    return {p.name: p for p in snap.peers}


def kinds(snap) -> list:
    return [(e.kind, e.peer) for e in snap.events]


def answer(name: str) -> dict:
    return json.loads((ANSWERS / name).read_text())


def kept(result: dict, age: float) -> dict:
    """A device's `ping` in GET /v1/tailnet: the answer of the last ping the grange sent it,
    without peer and address, and how long ago it was."""
    return {**{k: v for k, v in result.items() if k not in ("peer", "address")}, "age_s": age}


# ---- the picture -----------------------------------------------------------------------------------
def test_records_are_joined_to_devices_by_hostname(grange):
    """A grange that answers GET /v1/tailnet and not GET /v1/mesh: nothing says which address
    is whose but the hostname grange-<id>."""
    grange.set_granges([entry("alice", seen=2.0, farm=8.0, agents=3), entry("bob", seen=4.0, farm=None, stale=True, agents=0)])
    grange.health.update(peers_discovered=2, peers_live=2, last_gossip_age_s=0.5)
    devices(grange, dev("alice", 6, cur_addr="192.168.1.26:41641", handshake=40.0, rx=100, tx=200),
            dev("carol", 13, relay="nyc"))
    src, _ = source(grange)
    assert src.poll_api() and src.poll_tailnet()
    snap = src.snapshot()
    assert snap.reachable and snap.ever_reached and snap.unreachable_for is None
    assert snap.has_tailnet and not snap.has_mesh and not snap.demo and snap.port == grange.port
    assert not hasattr(snap, "clock") and snap.loop == "", "no time of day goes to the window"
    assert not hasattr(snap, "docker"), "nothing is asked of Docker"
    peers = by_name(snap)
    assert set(peers) == {"alice", "bob", "carol"}

    alice = peers["alice"]                               # a record and a device
    assert alice.key == alice.address == "100.64.0.6:7789" and alice.hostname == "grange-alice"
    assert alice.record.seen_age == pytest.approx(2.0) and alice.record.farm_age == pytest.approx(8.0)
    assert alice.record.agents == 3 and not alice.record.farm_stale
    assert alice.record.rev is None and alice.record.counter is None       # needs /v1/mesh
    assert alice.tailnet.online and alice.tailnet.path == "direct" and alice.tailnet.endpoint == "192.168.1.26:41641"
    assert alice.tailnet.handshake_age == pytest.approx(40.0) and (alice.tailnet.rx, alice.tailnet.tx) == (100, 200)
    assert not alice.tailnet.stale
    assert alice.bound is None and alice.gossip is None                    # needs /v1/mesh too

    bob = peers["bob"]                                   # a record, and no device by that name
    assert bob.key == "bob" and bob.tailnet is None and bob.address == ""
    assert bob.record.farm_age is None and bob.record.farm_stale and bob.record.agents == 0

    carol = peers["carol"]                               # a device, and no record
    assert carol.record is None and carol.gone is None
    assert carol.tailnet.path == "derp" and carol.tailnet.relay == "nyc" and carol.tailnet.handshake_age is None

    me = snap.me
    assert (me.gid, me.incarnation, me.cursor) == ("djp3", 1000, 2)
    assert me.address == "100.64.0.5:7789" and me.built == "bf6e87e" and not me.image_stale
    assert me.farm_age == pytest.approx(5.0) and me.agents == 1
    assert me.last_gossip_age == pytest.approx(0.5) and me.peers_discovered == 2 and me.peers_live == 2
    assert me.rejected == {"proto": 0, "group": 0, "identity": 0, "overflow": 0}
    assert me.fresh_polls == 3 and me.fresh_unchanged == 3
    assert me.rev is None and me.sent is None and me.longpolls is None

    sc = snap.sidecar
    assert sc.state == "ok" and sc.backend == "Running" and (sc.home_derp, sc.home_region) == ("hs", 999)
    assert sc.since == pytest.approx(600.0) and sc.path_bytes == {"derp": 2000, "direct": 102000}
    assert snap.events == [] and snap.strangers == [] and snap.note == ""
    assert grange.wrote() == []                          # it reads; farm writes


def test_ages_tick_between_reads(grange):
    grange.set_granges([entry("alice", seen=2.0, farm=8.0)])
    devices(grange, dev("alice", 6, cur_addr="1.2.3.4:5", handshake=40.0))
    src, clock = source(grange)
    src.poll_api(), src.poll_tailnet(), src.poll_ping()
    before = src.snapshot()
    clock.tick(3)
    after = src.snapshot()
    a0, a1 = by_name(before)["alice"], by_name(after)["alice"]
    assert a1.record.seen_age - a0.record.seen_age == pytest.approx(3)
    assert a1.record.farm_age - a0.record.farm_age == pytest.approx(3)
    assert a1.record.held_for - a0.record.held_for == pytest.approx(3)
    assert a1.tailnet.handshake_age - a0.tailnet.handshake_age == pytest.approx(3)
    assert a0.tailnet.rtt_ms == 7.0 and a1.tailnet.rtt_age - a0.tailnet.rtt_age == pytest.approx(3)
    assert after.me.farm_age - before.me.farm_age == pytest.approx(3)
    assert after.me.last_gossip_age - before.me.last_gossip_age == pytest.approx(3)
    assert after.sidecar.since - before.sidecar.since == pytest.approx(3)


def test_a_heartbeat_resets_the_age_without_moving_the_cursor(grange):
    grange.set_granges([entry("alice", seen=9.0)])
    src, clock = source(grange)
    src.poll_api()
    clock.tick(1)
    grange.touch("alice", seen_age_s=0.2)                # refreshed by a digest: the cursor stays (R5.6)
    src.poll_api()
    assert by_name(src.snapshot())["alice"].record.seen_age == pytest.approx(0.2)


# ---- what it works out: left, expired, readmit, join ------------------------------------------------
def test_a_record_that_goes_is_left_or_expired_by_how_old_it_was(grange):
    grange.set_granges([entry("alice", seen=3.0), entry("bob", seen=5.0)])
    src, clock = source(grange)
    src.poll_api()
    assert src.snapshot().events == []                   # the first picture is not news
    clock.tick(1)
    grange.touch("bob", seen_age_s=58.5)
    src.poll_api()
    clock.tick(1)
    grange.set_granges([entry("alice", seen=1.0)])       # bob, last seen a minute ago, is dropped
    src.poll_api()
    snap = src.snapshot()
    bob = by_name(snap)["bob"]
    assert bob.record is None and bob.gone.kind == "expired" and bob.gone.age == pytest.approx(0)
    assert bob.gone.forget_left is None                  # the forget map needs /v1/mesh
    assert kinds(snap) == [("expire", "bob")] and not snap.events[0].ok

    clock.tick(2)
    grange.set_granges([])                               # alice, seen a moment ago, withdraws
    src.poll_api()
    snap = src.snapshot()
    assert by_name(snap)["alice"].gone.kind == "left"
    assert by_name(snap)["bob"].gone.age == pytest.approx(2)
    assert kinds(snap) == [("expire", "bob"), ("leave", "alice")]


def test_coming_back_is_a_readmit_and_a_first_time_is_a_join(grange):
    grange.set_granges([entry("alice")])
    src, clock = source(grange)
    src.poll_api()
    grange.set_granges([])
    src.poll_api()
    clock.tick(10)
    grange.set_granges([entry("alice"), entry("carol")])
    src.poll_api()
    snap = src.snapshot()
    alice, carol = by_name(snap)["alice"], by_name(snap)["carol"]
    assert (alice.back_kind, carol.back_kind) == ("readmit", "join")
    assert alice.gone is None and alice.record is not None and alice.record.held_for == pytest.approx(0)
    assert kinds(snap) == [("leave", "alice"), ("readmit", "alice"), ("join", "carol")]
    clock.tick(30)
    assert by_name(src.snapshot())["carol"].back_age == pytest.approx(30)
    clock.tick(31)                                       # a minute on, it is no longer "lately"
    assert by_name(src.snapshot())["carol"].back_kind == ""


def test_a_gone_record_is_remembered_ten_minutes_and_events_five(grange):
    grange.set_granges([entry("alice")])
    src, clock = source(grange)
    src.poll_api()
    grange.set_granges([])
    src.poll_api()
    clock.tick(299)
    assert kinds(src.snapshot()) == [("leave", "alice")]
    clock.tick(2)
    snap = src.snapshot()
    assert snap.events == [] and "alice" in by_name(snap)
    clock.tick(FORGET_S)
    assert src.snapshot().peers == []


def test_a_gone_record_stays_while_its_device_is_listed(grange):
    grange.set_granges([entry("alice")])
    devices(grange, dev("alice", 6, cur_addr="1.2.3.4:5"))
    src, clock = source(grange)
    src.poll_api(), src.poll_tailnet()
    grange.set_granges([])
    src.poll_api()
    clock.tick(FORGET_S + 100)
    src.poll_tailnet()
    alice = by_name(src.snapshot())["alice"]
    assert alice.gone.kind == "left" and alice.gone.age == pytest.approx(FORGET_S + 100)
    assert alice.tailnet.online and alice.key == "100.64.0.6:7789"


# ---- nothing answers, the image is stale, the grange restarts --------------------------------------
def test_nothing_answering_freezes_the_last_picture(grange):
    """The port is the sidecar's to publish, so a sidecar that stops takes the grange's whole
    API with it, what it said of the tailnet included. What was last read stays, and stops."""
    grange.set_granges([entry("alice", seen=2.0, farm=8.0)])
    devices(grange, dev("alice", 6, cur_addr="1.2.3.4:5", handshake=10.0))
    src, clock = source(grange)
    src.api.timeout = 0.5
    src.poll_api(), src.poll_tailnet()
    clock.tick(4)
    grange.close()
    assert src.poll_api() is False and src.poll_tailnet() is False and src.poll_ping() is False
    clock.tick(6)
    src.poll_api()
    snap = src.snapshot()
    assert not snap.reachable and snap.ever_reached and snap.unreachable_for == pytest.approx(6)
    alice = by_name(snap)["alice"]
    assert alice.record.seen_age == pytest.approx(6.0)   # 2 s, plus the 4 s before it went: then it stops
    assert alice.record.farm_age == pytest.approx(12.0)
    assert snap.me.farm_age == pytest.approx(9.0)
    assert alice.tailnet.stale and alice.tailnet.path == "direct", "last known: nobody to ask"
    assert alice.tailnet.handshake_age == pytest.approx(14.0), "and its ages stopped with the rest"
    assert snap.sidecar.since == pytest.approx(604.0)
    assert snap.sidecar.stale and snap.sidecar.state == "ok", "what your own sidecar was, when last heard of"


def test_a_grange_never_reached_says_so():
    src = LiveSource(port=closed_port(), agents_wait=0, clock=(clock := FakeClock()))
    src.api.timeout = 0.5
    assert src.poll_api() is False and src.poll_tailnet() is False and src.poll_ping() is False
    clock.tick(5)
    snap = src.snapshot()
    assert not snap.reachable and not snap.ever_reached and snap.unreachable_for == pytest.approx(5)
    assert snap.peers == [] and snap.me.gid == ""
    assert not snap.has_tailnet and not snap.has_mesh and snap.sidecar.state == "unknown"


def test_a_stale_image_stops_the_grange_and_nothing_it_said_is_handed_on(grange):
    """The tag moved: every route answers 503 and the grange gossips with nobody (R5.16).
    Nothing keeps up what it said before, so none of it is in the Snapshot. Nor is anything
    of its sidecar: GET /v1/tailnet answers 503 with the rest (R5.19)."""
    grange.set_granges([entry("alice", seen=2.0, farm=8.0, agents=3), entry("bob", seen=4.0)])
    grange.health.update(peers_discovered=2, peers_live=2, last_gossip_age_s=0.5)
    devices(grange, dev("alice", 6, cur_addr="192.168.1.26:41641", handshake=40.0))
    src, clock = source(grange)
    assert src.poll_api() and src.poll_tailnet()
    before = src.snapshot()
    assert not before.refusing and by_name(before)["alice"].record is not None and before.me.agents == 1
    assert before.has_tailnet and by_name(before)["alice"].tailnet.path == "direct"
    assert len(before.farms["alice"]) == 3 and before.farm_watched is not None
    clock.tick(3)
    grange.stale = STALE_BODY                            # the tag moved
    assert src.poll_api() is False
    clock.tick(10)
    src.poll_api()
    assert src.poll_tailnet() is False and src.poll_ping() is False
    snap = src.snapshot()
    assert snap.reachable and snap.unreachable_for is None and snap.refusing
    me = snap.me
    assert me.image_stale and me.built == "bf6e87e" and me.tag_commit == "c0ffee1"
    assert me.fresh_summary == "the tag moved past this image"
    assert me.stale_for == pytest.approx(10.0)
    assert me.gid == "djp3" and me.address == "", "who it is, and no more: where it is came from its sidecar"
    assert me.farm_age is None and me.last_gossip_age is None and me.agents == 0 and me.cursor == 0
    assert me.peers_live is None and me.peers_discovered is None
    assert snap.peers == [], "nothing says who is there now, not even the sidecar"
    assert not snap.has_tailnet and snap.sidecar.state == "unknown" and snap.sidecar.path_bytes == {}
    assert ("refused", 503) in [(e.kind, e.status) for e in snap.events]
    assert snap.farms == {} and snap.farm_news == [] and snap.farm_watched is None, "nor any agent"
    clock.tick(50)
    assert src.snapshot().me.stale_for == pytest.approx(60.0)
    grange.stale = None                                  # make update
    src.poll_api()
    assert src.poll_tailnet(), "asked again the moment it runs, not a minute later"
    snap = src.snapshot()
    assert not snap.refusing and snap.me.stale_for is None
    assert by_name(snap)["alice"].record.seen_age == pytest.approx(2.0) and "bob" in by_name(snap)
    assert snap.has_tailnet and by_name(snap)["alice"].tailnet.path == "direct"
    assert len(snap.farms["alice"]) == 3


def test_a_stale_image_met_with_nothing_but_the_board_leaves_only_that_it_is_stale(grange):
    grange.set_granges([entry("alice", seen=2.0)])
    src, clock = source(grange)
    src.poll_api()
    grange.stale = STALE_BODY
    src.poll_api()
    clock.tick(4)
    snap = src.snapshot()
    assert snap.refusing and snap.peers == [] and not snap.has_tailnet
    assert snap.me.image_stale and snap.me.stale_for == pytest.approx(4.0)


def test_a_grange_first_met_with_a_stale_image_is_refusing_not_waiting(grange):
    grange.stale = STALE_BODY
    src, clock = source(grange)
    assert src.poll_api() is False
    clock.tick(2)
    snap = src.snapshot()
    assert snap.reachable and snap.ever_reached and snap.refusing
    assert snap.me.built == "bf6e87e" and snap.me.stale_for == pytest.approx(2.0) and snap.peers == []


def test_a_restart_is_one_event_not_a_board_of_joins(grange):
    grange.set_granges([entry("alice"), entry("bob")])
    src, clock = source(grange)
    src.poll_api()
    assert src.snapshot().me.cursor == 2
    src._lost()                                          # make down ...
    clock.tick(20)
    grange.set_granges([entry("alice")], incarnation=2000, cursor=1)       # ... make up: cursor from 1 (R5.8)
    src.poll_api()
    clock.tick(1)
    grange.set_granges([entry("alice"), entry("bob"), entry("carol")], cursor=2)   # the board refilling
    src.poll_api()
    snap = src.snapshot()
    assert snap.reachable and (snap.me.incarnation, snap.me.cursor) == (2000, 2)
    assert kinds(snap) == [("restart", "djp3")]             # bob did not "leave": the board started over
    assert by_name(snap)["bob"].gone is None and by_name(snap)["carol"].back_kind == ""
    clock.tick(10)
    grange.set_granges([entry("alice"), entry("bob"), entry("carol"), entry("dave")])
    src.poll_api()
    assert kinds(src.snapshot())[-1] == ("join", "dave")  # later arrivals are news again


# ---- the farm news: one answer compared with the next -----------------------------------------------
def told(snap) -> list:
    return [(c.grange, c.kind, c.name, c.before, c.after) for c in snap.farm_news]


def test_the_farm_news_is_what_changed_between_two_answers(grange):
    grange.set_farm([("viz-pr-9 farm news", "busy")])
    grange.set_granges([entry("alice", agents=[("pr-7 docs", "busy"), ("pr-8 lint", "idle")])])
    src, clock = source(grange)
    src.poll_api()
    snap = src.snapshot()
    assert snap.farm_news == [] and snap.farm_watched == pytest.approx(0), "the first answer is where it starts"
    assert [(a.name, a.state) for a in snap.farms["alice"]] == [("pr-7 docs", "busy"), ("pr-8 lint", "idle")]
    assert [(a.name, a.state) for a in snap.farms["djp3"]] == [("viz-pr-9 farm news", "busy")], "this Mac's farm too"

    clock.tick(4)
    grange.set_granges([entry("alice", agents=[("pr-7 docs", "waiting"), ("pr-11 tests", "busy")])])
    src.poll_api()
    assert told(src.snapshot()) == [("alice", "state", "pr-7 docs", "busy", "waiting"),
                                    ("alice", "started", "pr-11 tests", "", "busy"),
                                    ("alice", "ended", "pr-8 lint", "idle", "")]
    clock.tick(3)
    grange.set_farm([("viz-pr-9 farm news", "waiting")])
    src.poll_api()
    snap = src.snapshot()
    assert told(snap)[-1] == ("djp3", "state", "viz-pr-9 farm news", "busy", "waiting")
    assert [c.age for c in snap.farm_news] == pytest.approx([3, 3, 3, 0]) and snap.farm_watched == pytest.approx(7)
    clock.tick(1)
    grange.touch("alice", seen_age_s=0.5)                # a heartbeat: nothing any farm said changed
    src.poll_api()
    assert len(src.snapshot().farm_news) == 4
    assert grange.wrote() == []


def test_a_grange_leaving_the_board_takes_its_agents_as_one_piece_of_news(grange):
    grange.set_granges([entry("alice", seen=3.0, agents=3), entry("bob", seen=5.0, agents=2)])
    src, clock = source(grange)
    src.poll_api()
    clock.tick(1)
    grange.touch("bob", seen_age_s=58.5)
    src.poll_api()
    clock.tick(1)
    grange.set_granges([entry("alice", seen=1.0, agents=3)])             # bob, silent a minute, is dropped
    src.poll_api()
    clock.tick(2)
    grange.set_granges([])                                               # alice withdraws
    src.poll_api()
    clock.tick(10)
    grange.set_granges([entry("alice", agents=1), entry("carol", agents=4)])
    src.poll_api()
    assert [(c.grange, c.kind, c.agents, c.note) for c in src.snapshot().farm_news] == [
        ("bob", "off", 2, "expired"), ("alice", "off", 3, "left"),
        ("alice", "on", 1, "back on the board"), ("carol", "on", 4, "first record")]


def test_a_restart_refilling_the_board_is_not_farm_news(grange):
    grange.set_granges([entry("alice", agents=2), entry("bob", agents=1)])
    src, clock = source(grange)
    src.poll_api()
    src._lost()                                          # make down ...
    clock.tick(20)
    grange.set_granges([entry("alice", agents=2)], incarnation=2000, cursor=1)   # ... make up
    src.poll_api()
    clock.tick(1)
    grange.set_granges([entry("alice", agents=2), entry("bob", agents=1)], cursor=2)
    src.poll_api()
    assert src.snapshot().farm_news == [], "bob's agent did not end and start: the board started over"
    clock.tick(10)
    grange.set_granges([entry("alice", agents=[("alice-pr-0 task", "idle"), ("alice-pr-1 task", "busy")]),
                        entry("bob", agents=1)])
    src.poll_api()
    assert told(src.snapshot()) == [("alice", "state", "alice-pr-0 task", "busy", "idle")], "later changes are news again"


def test_this_grange_restarting_does_not_start_its_own_agents_again(grange):
    """A grange that has just started has heard nothing from its farm: it lists it with nobody
    in it and no farm age, until agent-farm next pushes, which can take 30 s (R5.2). That is
    long after the board has refilled, and nobody started."""
    mine = [("viz-pr-13 farm news", "busy"), ("viz-pr-9 docs", "idle")]
    grange.set_farm(mine)
    grange.set_granges([entry("alice", agents=2)])
    src, clock = source(grange)
    src.poll_api()
    src._lost()                                          # make down ...
    clock.tick(20)
    grange.restart(2000)                                 # ... make up
    src.poll_api()
    snap = src.snapshot()
    assert snap.farms == {"djp3": None}, "its farm has not reported: not known, which is not nobody"
    clock.tick(1)
    grange.set_granges([entry("alice", agents=2)])       # the board refilling
    src.poll_api()
    clock.tick(24)
    grange.set_farm(mine)                                # agent-farm's next push, long after the quiet
    src.poll_api()
    snap = src.snapshot()
    assert snap.farm_news == [] and [(a.name, a.state) for a in snap.farms["djp3"]] == mine
    clock.tick(3)
    grange.set_farm([("viz-pr-13 farm news", "waiting")])                # and now something did change
    src.poll_api()
    assert told(src.snapshot()) == [("djp3", "state", "viz-pr-13 farm news", "busy", "waiting"),
                                    ("djp3", "ended", "viz-pr-9 docs", "idle", "")]


def test_an_agent_that_ended_while_this_grange_was_down_is_told_when_its_farm_reports(grange):
    grange.set_farm([("a", "busy"), ("b", "idle")])
    src, clock = source(grange)
    src.poll_api()
    src._lost()
    clock.tick(40)
    grange.restart(2000)
    src.poll_api()
    clock.tick(2)                                        # inside the quiet: it is a change, not a refill
    grange.set_farm([("a", "busy")])
    src.poll_api()
    assert told(src.snapshot()) == [("djp3", "ended", "b", "idle", "")]


def test_a_teammates_grange_restarting_does_not_end_and_start_its_agents(grange):
    """Its record comes back with no agents and no farm age; its farm reports again within
    30 s. In between, what its farm says is not known."""
    hers = [("pr-7 docs", "busy"), ("pr-8 lint", "idle")]
    grange.set_granges([entry("alice", agents=hers)])
    src, clock = source(grange)
    src.poll_api()
    clock.tick(5)
    grange.set_granges([entry("alice", farm=None, agents=0)])            # her grange restarted
    src.poll_api()
    snap = src.snapshot()
    assert snap.farm_news == [] and snap.farms["alice"] is None
    assert by_name(snap)["alice"].record.agents == 0, "the Stack still draws what the record says"
    clock.tick(12)
    grange.set_granges([entry("alice", agents=hers)])
    src.poll_api()
    assert src.snapshot().farm_news == []
    clock.tick(3)
    grange.set_granges([entry("alice", agents=[("pr-7 docs", "waiting"), ("pr-8 lint", "idle")])])
    src.poll_api()
    assert told(src.snapshot()) == [("alice", "state", "pr-7 docs", "busy", "waiting")]


def test_a_viewer_opened_just_after_the_grange_does_not_report_its_farms_first_push(grange):
    grange.restart(1000)                                 # up a moment ago: nothing heard from its farm
    src, clock = source(grange)
    src.poll_api()
    assert src.snapshot().farms == {"djp3": None}
    clock.tick(18)
    grange.set_farm([("a", "busy"), ("b", "idle"), ("c", "idle")])
    src.poll_api()
    snap = src.snapshot()
    assert snap.farm_news == [] and len(snap.farms["djp3"]) == 3


def test_a_grange_that_joins_is_told_once_its_farm_is_heard(grange):
    grange.set_granges([entry("alice")])
    src, clock = source(grange)
    src.poll_api()
    clock.tick(10)
    grange.set_granges([entry("alice"), entry("carol", farm=None, agents=0)])
    src.poll_api()
    snap = src.snapshot()
    assert kinds(snap) == [("join", "carol")] and snap.farm_news == [], "on the board; her farm not heard yet"
    clock.tick(9)
    grange.set_granges([entry("alice"), entry("carol", agents=4)])
    src.poll_api()
    assert [(c.grange, c.kind, c.agents, c.note) for c in src.snapshot().farm_news] == [("carol", "on", 4, "first record")]


def test_the_farm_news_stops_ageing_while_nothing_answers(grange):
    grange.set_granges([entry("alice", agents=1)])
    src, clock = source(grange)
    src.poll_api()
    grange.set_granges([entry("alice", agents=2)])
    src.poll_api()
    clock.tick(4)
    src._lost()
    clock.tick(30)
    snap = src.snapshot()
    assert not snap.reachable and [c.age for c in snap.farm_news] == pytest.approx([4])
    assert snap.farm_watched == pytest.approx(4) and len(snap.farms["alice"]) == 2, "the last picture, as it froze"


def test_an_agent_reported_without_a_name_or_a_state_does_not_break_the_reading(grange):
    grange.set_granges([{**entry("alice"), "agents": [{"owner": "alice"}, {"name": 7, "state": None}, "junk"]}])
    src, _ = source(grange)
    assert src.poll_api()
    assert [(a.name, a.state) for a in src.snapshot().farms["alice"]] == [("?", "?"), ("7", "?")]


def test_two_agents_reported_without_a_name_are_told_apart_by_what_they_do(grange):
    """Each reads "?", so they share a name. The busy one ending is the busy one ending."""
    def alice(*states):
        return {**entry("alice"), "agents": [{"owner": "alice", "state": state} for state in states]}
    grange.set_granges([alice("busy", "idle")])
    src, clock = source(grange)
    src.poll_api()
    clock.tick(2)
    grange.set_granges([alice("idle")])
    src.poll_api()
    assert told(src.snapshot()) == [("alice", "ended", "?", "busy", "")]


def test_names_and_states_come_in_as_one_line_with_no_control_character(grange):
    """They were typed on somebody else's Mac and are drawn on this one's terminal. A line
    break would split a row of the pane; an escape sequence would be an order to the terminal."""
    grange.set_granges([entry("alice", agents=[("line one\nline two", "busy"),
                                               ("red\x1b]0;owned\x07 name", "id\x1b[31mle"),
                                               ("\x1b\x07", "\n")])])
    src, clock = source(grange)
    src.poll_api()
    assert [(a.name, a.state) for a in src.snapshot().farms["alice"]] == [
        ("line one line two", "busy"), ("red]0;owned name", "id[31mle"), ("?", "?")]
    clock.tick(2)
    grange.set_granges([entry("alice", agents=[("line one\nline two", "wait\x1bing"),
                                               ("red\x1b]0;owned\x07 name", "id\x1b[31mle"), ("\x1b\x07", "\n")])])
    src.poll_api()
    assert told(src.snapshot()) == [("alice", "state", "line one line two", "busy", "waiting")], "the news likewise"


def test_a_corrected_incarnation_is_not_a_restart(grange):
    grange.set_granges([entry("alice")])
    src, _ = source(grange)
    src.poll_api()
    grange.set_granges([entry("alice")], incarnation=1001)                 # R4.8: the cursor carries on
    src.poll_api()
    snap = src.snapshot()
    assert snap.me.incarnation == 1001 and snap.events == []


# ---- the sidecar, as the grange relays it (GET /v1/tailnet) -----------------------------------------
def test_how_a_device_is_reached_is_read_from_what_the_sidecar_lists():
    a = ("grange-alice", "100.64.0.6")
    assert path_of(device(*a, cur_addr="1.2.3.4:5")) == "direct"
    assert path_of(device(*a)) == "derp"
    assert path_of(device(*a, peer_relay="100.64.0.7:41641:vni:5")) == "peer"
    assert path_of(device(*a, cur_addr="1.2.3.4:5", peer_relay="100.64.0.7:41641:vni:5")) == "direct"
    assert path_of(device(*a, cur_addr="1.2.3.4:5", active=False)) is None, "online with no session: no path in use"
    assert path_of(device(*a, online=False, active=False)) is None


def test_a_sidecar_that_changes_state_is_an_event(grange):
    devices(grange, dev("alice", 6))
    src, clock = source(grange)
    src.poll_api(), src.poll_tailnet()
    assert src.snapshot().sidecar.state == "ok" and src.snapshot().events == []
    clock.tick(5)
    devices(grange, dev("alice", 6), state="no-control", state_age=0.0,
            health=["Unable to connect to the Tailscale coordination server"])
    src.poll_tailnet()
    clock.tick(2)
    snap = src.snapshot()
    assert snap.sidecar.state == "no-control" and snap.sidecar.since == pytest.approx(2)
    assert snap.sidecar.health == ("Unable to connect to the Tailscale coordination server",)
    assert [(e.kind, e.peer, e.ok) for e in snap.events] == [("sidecar", "djp3", False)]
    devices(grange, state="logged-out", state_age=0.0, backend="NeedsLogin")
    src.poll_tailnet()
    assert src.snapshot().sidecar.state == "logged-out"
    devices(grange, dev("alice", 6))
    src.poll_tailnet()
    assert src.snapshot().sidecar.state == "ok" and src.snapshot().events[-1].ok


def test_a_sidecar_the_grange_cannot_reach_leaves_its_devices_as_last_known(grange):
    """The route still answers then, with what the grange last read (R5.26)."""
    devices(grange, dev("alice", 6, cur_addr="1.2.3.4:5", handshake=10.0))
    src, clock = source(grange)
    src.poll_api(), src.poll_tailnet()
    assert src.poll_ping()
    clock.tick(2)
    devices(grange, dev("alice", 6, cur_addr="1.2.3.4:5", handshake=26.0), state="no-socket", state_age=12.0,
            reachable=False, unreachable_for=14.0, status_age=16.0)
    src.poll_tailnet()
    snap = src.snapshot()
    assert snap.has_tailnet and snap.sidecar.state == "no-socket"
    assert not snap.sidecar.stale, "the grange says so now: that the status it holds is old is the point"
    assert snap.sidecar.since == pytest.approx(14.0), "since the first call the daemon did not answer"
    alice = by_name(snap)["alice"]
    assert alice.tailnet.stale and alice.tailnet.path == "direct" and alice.tailnet.handshake_age == pytest.approx(26.0)
    assert [(e.kind, e.ok, e.note) for e in snap.events] == [("sidecar", False, "the grange can't reach its sidecar")]
    asked = len(grange.pinged())
    assert src.poll_ping() is False and len(grange.pinged()) == asked, "a ping would only be answered 502"


def test_a_tailnet_route_that_stops_answering_leaves_your_sidecar_as_last_known_too(grange):
    """The board goes on answering and GET /v1/tailnet does not. Past three rounds nothing
    vouches for the teammates' paths, nor for the state of your own sidecar."""
    grange.set_granges([entry("alice")])
    devices(grange, dev("alice", 6, cur_addr="1.2.3.4:5"))
    src, clock = source(grange)
    src.poll_api(), src.poll_tailnet()
    real = src.api.tailnet

    def silent():
        raise Unreachable("GET /v1/tailnet timed out")
    src.api.tailnet = silent
    clock.tick(4)                                        # two rounds missed: a hiccup
    assert src.poll_api() and src.poll_tailnet() is False
    snap = src.snapshot()
    assert not snap.sidecar.stale and not by_name(snap)["alice"].tailnet.stale
    clock.tick(26)
    assert src.poll_api() and src.poll_tailnet() is False and src.poll_ping() is False
    snap = src.snapshot()
    assert snap.reachable and snap.has_tailnet and by_name(snap)["alice"].tailnet.stale
    assert snap.sidecar.stale and snap.sidecar.state == "ok", "what it was, half a minute ago; not what it is"
    src.api.tailnet = real
    assert src.poll_tailnet()
    snap = src.snapshot()
    assert not snap.sidecar.stale and not by_name(snap)["alice"].tailnet.stale


def test_a_sidecar_the_grange_says_it_cannot_reach_is_a_state_of_now(grange):
    """That answer is fresh: the grange itself says so. It is last known only once it is old."""
    devices(grange, dev("alice", 6), state="no-socket", state_age=12.0, reachable=False, unreachable_for=14.0)
    src, clock = source(grange)
    src.poll_api(), src.poll_tailnet()
    assert src.snapshot().sidecar.state == "no-socket" and not src.snapshot().sidecar.stale
    clock.tick(30)
    assert src.snapshot().sidecar.stale


def test_a_status_the_grange_read_long_ago_is_last_known_however_fresh_the_answer(grange):
    """`reachable` says the daemon answered the grange's last call of any kind (R5.26). A ping
    or an identity check can succeed while every read of the status fails. The route then
    answers at once, reachable, with the devices of a status it read long ago."""
    devices(grange, dev("alice", 6, cur_addr="1.2.3.4:5"), status_age=1.5)
    src, clock = source(grange)
    src.poll_api(), src.poll_tailnet()
    snap = src.snapshot()
    assert not snap.sidecar.stale and not by_name(snap)["alice"].tailnet.stale
    clock.tick(2)
    devices(grange, dev("alice", 6, cur_addr="1.2.3.4:5"), status_age=25.0)      # reachable, "ok", and 25 s old
    assert src.poll_tailnet()
    snap = src.snapshot()
    alice = by_name(snap)["alice"]
    assert alice.tailnet.stale and alice.tailnet.path == "direct", "the path it had then, greyed"
    assert snap.sidecar.stale and snap.sidecar.state == "ok", "and the state the sidecar had then"
    devices(grange, dev("alice", 6, cur_addr="1.2.3.4:5"), status_age=8.5)       # not old yet ...
    assert src.poll_tailnet() and not src.snapshot().sidecar.stale
    clock.tick(2)                                                                # ... and it ages here between reads
    snap = src.snapshot()
    assert snap.sidecar.stale and by_name(snap)["alice"].tailnet.stale


def test_a_grange_with_no_sidecar_has_none_to_show(grange):
    """Plain mode. The state is unknown, which is not a sidecar lost: nothing here is drawn as
    broken, and nobody is pinged."""
    grange.tailnet = tailnet(state="unknown", state_age=None, reachable=False, status_age=None, backend="",
                             ip="", relay="", relay_id=None, direct=0, derp=0)
    src, _ = source(grange)
    src.poll_api()
    assert src.poll_tailnet() and src.poll_ping() is False
    snap = src.snapshot()
    assert snap.has_tailnet and snap.sidecar.state == "unknown" and snap.sidecar.since is None
    assert snap.sidecar.path_bytes == {} and snap.me.address == "" and snap.peers == [] and snap.events == []


def test_a_path_that_changes_is_an_event(grange):
    devices(grange, dev("tobias", 11, cur_addr="192.168.51.31:41641"))
    src, clock = source(grange)
    src.poll_api(), src.poll_tailnet()
    clock.tick(5)
    devices(grange, dev("tobias", 11, relay="headscale"))
    src.poll_tailnet()
    snap = src.snapshot()
    assert by_name(snap)["tobias"].tailnet.path == "derp"
    assert [(e.kind, e.peer, e.ok) for e in snap.events] == [("path", "tobias", False)]
    assert "headscale" in snap.events[0].note
    clock.tick(5)
    devices(grange, dev("tobias", 11, relay="headscale", peer_relay="100.64.0.7:41641:vni:5"))
    src.poll_tailnet()
    tobias = by_name(src.snapshot())["tobias"]
    assert tobias.tailnet.path == "peer" and tobias.tailnet.relay == "100.64.0.7:41641:vni:5"
    assert len(src.snapshot().events) == 1, "one relay for another is not news"
    clock.tick(5)
    devices(grange, dev("tobias", 11, cur_addr="192.168.51.31:41641"))
    src.poll_tailnet()
    assert [(e.kind, e.ok) for e in src.snapshot().events] == [("path", False), ("path", True)]


def test_a_sidecar_new_to_its_state_and_an_idle_link_are_not_path_news(grange):
    devices(grange, dev("alice", 6), dev("bob", 1, cur_addr="1.2.3.4:5"), state_age=5.0)        # just up
    src, _ = source(grange)
    src.poll_api(), src.poll_tailnet()
    devices(grange, dev("alice", 6, cur_addr="9.9.9.9:1"), dev("bob", 1, active=False), state_age=7.0)
    src.poll_tailnet()                                   # DERP first, then direct: how every start goes
    snap = src.snapshot()
    assert snap.events == []
    assert by_name(snap)["bob"].tailnet.path is None, "online with no session is idle, not relayed"
    devices(grange, dev("alice", 6, cur_addr="9.9.9.9:1"), dev("bob", 1, cur_addr="1.2.3.4:5"))
    src.poll_tailnet()
    assert src.snapshot().events == []                   # idle and back: nothing was relayed


def test_what_was_relayed_is_counted_together_whichever_way_it_went(grange):
    devices(grange, direct=1000, derp=200, peer_relay=50)
    src, _ = source(grange)
    src.poll_api(), src.poll_tailnet()
    assert src.snapshot().sidecar.path_bytes == {"direct": 1000, "derp": 250}


# ---- the pings, which the grange sends when asked (POST /v1/tailnet/ping) ----------------------------
def test_pings_go_round_the_online_devices(grange):
    devices(grange, dev("alice", 6, cur_addr="1.1.1.1:1"), dev("bob", 1, cur_addr="2.2.2.2:2"),
            dev("frank", 12, online=False, active=False))
    src, clock = source(grange)
    src.poll_api(), src.poll_tailnet()
    assert src.poll_ping() and src.poll_ping() and src.poll_ping()
    assert grange.pinged() == ["100.64.0.1:7789", "100.64.0.6:7789", "100.64.0.1:7789"], "in turn, never the offline one"
    clock.tick(2)
    peers = by_name(src.snapshot())
    assert peers["alice"].tailnet.rtt_ms == 7.0 and peers["alice"].tailnet.rtt_age == pytest.approx(2)
    assert peers["frank"].tailnet.rtt_ms is None and peers["frank"].tailnet.path is None
    assert not peers["frank"].tailnet.online
    assert grange.wrote() == [], "asking for a ping writes nothing"


def test_a_ping_with_no_pong_keeps_the_last_round_trip(grange):
    """The grange keeps the last ping for a device, answered or not. The last one that brought
    a pong is remembered here, with its age."""
    a = "100.64.0.6:7789"
    devices(grange, dev("alice", 6, cur_addr="1.1.1.1:1"))
    src, clock = source(grange)
    src.poll_api(), src.poll_tailnet()
    grange.pongs[a] = pong(a, 4.5, peer="alice")
    assert src.poll_ping()
    clock.tick(3)
    grange.pongs[a] = no_pong(a, peer="alice")
    lost = {k: v for k, v in no_pong(a).items() if k not in ("peer", "address")}
    devices(grange, dev("alice", 6, cur_addr="1.1.1.1:1", ping={**lost, "age_s": 0.2}))
    src.poll_tailnet()
    assert src.poll_ping() is False
    alice = by_name(src.snapshot())["alice"]
    assert alice.tailnet.rtt_ms == 4.5 and alice.tailnet.rtt_age == pytest.approx(3)
    for nothing_to_learn in (429, 502, 404):             # one still running; no daemon; no such address yet
        grange.pongs[a] = nothing_to_learn
        assert src.poll_ping() is False
    assert by_name(src.snapshot())["alice"].tailnet.rtt_ms == 4.5 and src.snapshot().note == ""


def test_a_viewer_just_opened_takes_the_round_trip_the_grange_last_measured(grange):
    def last(result: dict, age: float) -> dict:          # a device's ping: the answer without peer and address
        return {**{k: v for k, v in result.items() if k not in ("peer", "address")}, "age_s": age}
    devices(grange, dev("alice", 6, cur_addr="1.1.1.1:1", ping=last(pong("100.64.0.6:7789", 2.9), 3.0)),
            dev("bob", 1, ping=last(no_pong("100.64.0.1:7789"), 1.0)), dev("carol", 13))
    src, clock = source(grange)
    src.poll_api(), src.poll_tailnet()
    clock.tick(1)
    peers = by_name(src.snapshot())
    assert peers["alice"].tailnet.rtt_ms == 2.9 and peers["alice"].tailnet.rtt_age == pytest.approx(4.0)
    assert peers["bob"].tailnet.rtt_ms is None and peers["carol"].tailnet.rtt_ms is None


def test_a_round_trip_read_from_the_grange_is_kept_when_the_next_ping_brings_no_pong(grange):
    """It was measured before this viewer opened. The viewer's first ping to her then brings no
    pong, and what the grange keeps for her becomes that failure."""
    a = "100.64.0.6:7789"
    devices(grange, dev("alice", 6, cur_addr="1.1.1.1:1", ping=kept(pong(a, 2.9), 3.0)))
    src, clock = source(grange)
    src.poll_api(), src.poll_tailnet()
    grange.pongs[a] = no_pong(a)
    assert src.poll_ping() is False
    clock.tick(2)
    devices(grange, dev("alice", 6, cur_addr="1.1.1.1:1", ping=kept(no_pong(a), 2.0)))
    src.poll_tailnet()
    alice = by_name(src.snapshot())["alice"]
    assert alice.tailnet.rtt_ms == 2.9 and alice.tailnet.rtt_age == pytest.approx(5.0), "the last one that came back"


def test_the_newest_pong_is_shown_whoever_asked_for_it(grange):
    a = "100.64.0.6:7789"
    devices(grange, dev("alice", 6, cur_addr="1.1.1.1:1"))
    src, clock = source(grange)
    src.poll_api(), src.poll_tailnet()
    grange.pongs[a] = pong(a, 9.0)
    assert src.poll_ping()
    clock.tick(4)
    devices(grange, dev("alice", 6, cur_addr="1.1.1.1:1", ping=kept(pong(a, 3.0), 1.0)))    # asked by another, a second ago
    src.poll_tailnet()
    alice = by_name(src.snapshot())["alice"]
    assert alice.tailnet.rtt_ms == 3.0 and alice.tailnet.rtt_age == pytest.approx(1.0)
    grange.pongs[a] = pong(a, 5.0)
    assert src.poll_ping()                               # and this viewer's own, newer still
    clock.tick(1)
    devices(grange, dev("alice", 6, cur_addr="1.1.1.1:1", ping=kept(pong(a, 3.0), 2.0)))    # the older one, read again
    src.poll_tailnet()
    alice = by_name(src.snapshot())["alice"]
    assert alice.tailnet.rtt_ms == 5.0 and alice.tailnet.rtt_age == pytest.approx(1.0)


# ---- a grange that does not have the routes ----------------------------------------------------------
def test_a_grange_without_the_routes_still_shows_its_records(grange):
    """An older grange answers 404 to GET /v1/mesh and GET /v1/tailnet. Its board is read as
    ever; of its sidecar nothing is known, and nothing else is asked for it."""
    grange.set_granges([entry("alice", seen=2.0)])
    src, clock = source(grange)
    assert src.poll_api() and src.poll_tailnet() is False and src.poll_ping() is False
    snap = src.snapshot()
    alice = by_name(snap)["alice"]
    assert alice.record.seen_age == pytest.approx(2.0) and alice.key == "alice"
    assert alice.tailnet is None and alice.gossip is None and alice.bound is None
    assert not snap.has_tailnet and not snap.has_mesh and snap.sidecar.state == "unknown" and snap.me.address == ""
    assert snap.note == ""

    def asked(path: str) -> int:
        return sum(1 for _, p in grange.requests if p == path)
    assert (asked("/v1/mesh"), asked("/v1/tailnet")) == (1, 1) and grange.pinged() == []
    clock.tick(30)
    src.poll_api(), src.poll_tailnet()
    assert (asked("/v1/mesh"), asked("/v1/tailnet")) == (1, 1), "each is asked again once a minute, not every round"
    clock.tick(31)
    devices(grange, dev("alice", 6))
    src.poll_api()
    assert src.poll_tailnet() and src.snapshot().has_tailnet and asked("/v1/mesh") == 2


def test_a_viewer_opened_before_the_grange_reads_its_routes_as_soon_as_it_answers(grange):
    """Nothing answering is no word on which routes a grange has. Only a grange that has said
    it lacks one is left alone for a minute."""
    grange.set_granges([entry("alice")])
    grange.mesh = MESH
    devices(grange, dev("alice", 6, cur_addr="1.2.3.4:5"))
    src = LiveSource(port=closed_port(), agents_wait=0, clock=(clock := FakeClock()))
    src.api.timeout = 0.5
    assert src.poll_api() is False and src.poll_tailnet() is False       # the grange is not up yet ...
    clock.tick(3)
    src.api.port = grange.port                                           # ... and now it is: make up
    assert src.poll_api() and src.poll_tailnet(), "at the next round, not a minute later"
    snap = src.snapshot()
    assert snap.has_mesh and snap.has_tailnet and by_name(snap)["alice"].tailnet.path == "direct"


def test_a_grange_that_drops_out_between_two_reads_is_asked_for_the_mesh_at_the_next_round(grange):
    grange.set_granges([entry("alice")])
    grange.mesh = MESH
    src, clock = source(grange)
    real = src.api.mesh

    def nobody():
        raise Unreachable("the grange went away after the board was read")
    src.api.mesh = nobody
    assert src.poll_api() is False and not src.snapshot().has_mesh
    src.api.mesh = real
    clock.tick(1)
    assert src.poll_api() and src.snapshot().has_mesh, "the same grange, back: not a minute later"


def test_an_answer_asked_of_the_grange_before_it_restarted_is_not_taken(grange):
    """The tailnet is read on a thread of its own. An answer of the old grange's ("no such
    route") that lands after the board's thread has met the new one must not put the new
    grange off for a minute."""
    grange.set_granges([entry("alice")])
    src, clock = source(grange)
    src.poll_api(), src.poll_tailnet()                   # an old grange: no such route, asked again in a minute
    clock.tick(61)
    real = src.api.tailnet

    def overtaken():
        reply = real()                                   # the old grange's answer is on its way ...
        src._lost()
        devices(grange, dev("alice", 6, cur_addr="1.2.3.4:5"))
        grange.restart(2000, [entry("alice")])
        src.poll_api()                                   # ... and the board's thread meets the new grange first
        return reply
    src.api.tailnet = overtaken
    assert src.poll_tailnet() is False
    src.api.tailnet = real
    clock.tick(2)
    assert src.poll_tailnet(), "at the next round, not a minute after the old grange's answer"
    assert by_name(src.snapshot())["alice"].tailnet.path == "direct"


def test_a_grange_that_restarts_is_asked_at_once_what_it_serves(grange):
    """make update: the new grange may have routes the old one had not."""
    grange.set_granges([entry("alice")])
    src, clock = source(grange)
    src.poll_api(), src.poll_tailnet()
    assert not src.snapshot().has_mesh and not src.snapshot().has_tailnet
    clock.tick(5)
    src._lost()                                          # make down ...
    grange.mesh = MESH
    devices(grange, dev("alice", 6, cur_addr="1.2.3.4:5"))
    grange.restart(2000, [entry("alice")])               # ... make up, five seconds after the last time it was asked
    src.poll_api()
    assert src.poll_tailnet()
    snap = src.snapshot()
    assert snap.has_mesh and snap.has_tailnet and by_name(snap)["alice"].gossip is not None


# ---- GET /v1/mesh, joined to GET /v1/tailnet by address ----------------------------------------------
MESH = {
    "grange": "djp3", "address": "100.64.0.5:7789", "group": "default", "proto": 1, "incarnation": 1000, "rev": 14,
    "counter": 912, "cursor": 2, "uptime_s": 5321.4,
    "image": {"commit": "bf6e87e21b0775d37e39f5892a95d358f84f73d1", "tag": "agent-grange-latest",
              "tag_commit": "bf6e87e21b0775d37e39f5892a95d358f84f73d1", "verdict": "fresh"},
    "freshness": {"last_polled": None, "last_summary": "current", "recheck_seconds": 30.0, "polls": 3,
                  "consecutive_unchanged_polls": 3},
    "farm": {"last_push_age_s": 7.2, "pushes": 180, "stale": False, "agents": 1},
    "local_api": {"long_polls": 1},
    "gossip": {"sent": {"push": 812, "repair": 1774, "probe": 59}, "outstanding": 0,
               "neighbours": ["100.64.0.6:7789"], "discovered": 2, "live": 1, "last_ok_age_s": 0.8,
               "discovery_age_s": 12.0, "resumes": 0, "corrections": 0},
    "duplicate_id": False, "duplicate_source": None,
    "peers": [
        {"address": "100.64.0.14:7789", "id": None, "hostname": "grange-judy", "hint": True, "failed": True,
         "role": "outside", "last_ok_age_s": None, "last_status": 409, "fails": 3, "last_fail_age_s": 20.0,
         "last_fail_status": 409, "last_error": "group 'default' is not 'proto-judy'",
         "sent": {"push": 0, "repair": 3, "probe": 0}, "recv": {"push": 0, "repair": 0},
         "bytes_out": 2574, "bytes_in": 6681, "lag": None, "record": None},
        {"address": "100.64.0.6:7789", "id": "alice", "hostname": "grange-alice", "hint": True, "failed": False,
         "role": "successor", "last_ok_age_s": 0.8, "last_status": 204, "fails": 1, "last_fail_age_s": 40.0,
         "last_fail_status": None, "last_error": "timeout",
         "sent": {"push": 61, "repair": 40, "probe": 0}, "recv": {"push": 58, "repair": 37},
         "bytes_out": 74120, "bytes_in": 69311, "lag": 0,
         "record": {"incarnation": 1795040000047, "rev": 9, "counter": 530, "seen_age_s": 0.8, "farm_age_s": 12.0,
                    "farm_stale": False, "agents": 5, "held_for_s": 12.0, "admitted": "restart"}},
    ],
    "forgotten": [{"id": "frank", "why": "expired", "removed_age_s": 30.2, "forget_left_s": 569.8,
                   "incarnation": 1795040000091, "counter": 418}],
    "rejected": {"proto": 0, "group": 9, "identity": 1, "overflow": 0},
    "refusals": [
        {"source": "100.64.0.14", "address": "100.64.0.14:7789", "kind": "group", "status": 409, "count": 9,
         "last_age_s": 2.0, "note": "group 'proto-judy' is not 'default'"},
        {"source": "100.64.0.40", "address": None, "kind": "identity", "status": 403, "count": 1,
         "last_age_s": 15.0, "note": "source device does not carry the grange tag"},
    ],
}
ALICES_LAST_PING = {"ok": True, "latency_ms": 2.9, "path": "direct", "endpoint": "192.168.1.26:41641",
                    "derp_region_id": None, "derp_region_code": "", "error": "", "age_s": 3.0}


def team() -> dict:
    """GET /v1/tailnet beside MESH: judy and alice, whom the grange has discovered, and zoe,
    whose device the sidecar lists and the grange's next discovery has yet to find."""
    return tailnet([dev("judy", 14, active=False, relay="headscale"),
                    dev("alice", 6, cur_addr="192.168.1.26:41641", relay="headscale", rx=81233, tx=86010,
                        handshake=61.0, ping=ALICES_LAST_PING),
                    dev("zoe", 20, cur_addr="10.9.9.9:41641", relay="headscale")],
                   relay="headscale", direct=1882113, derp=20211, peer_relay=100)


def test_the_mesh_and_the_tailnet_are_joined_by_address(grange):
    grange.set_granges([entry("alice", seen=0.8, agents=5)])
    src, clock = source(grange)
    src.poll_api(), src.poll_tailnet()
    assert not src.snapshot().has_mesh and not src.snapshot().has_tailnet
    grange.mesh, grange.tailnet = MESH, team()
    clock.tick(60)                                       # the next time each is asked
    src.poll_api(), src.poll_tailnet()
    clock.tick(2)
    snap = src.snapshot()
    assert snap.has_mesh and snap.has_tailnet
    peers = by_name(snap)
    assert set(peers) == {"alice", "judy", "frank", "zoe"}

    alice = peers["alice"]
    assert alice.bound is True and alice.key == alice.address == "100.64.0.6:7789"
    assert alice.gossip.role == "successor" and not alice.gossip.failing, "it failed once, and has answered since"
    assert alice.gossip.last_ok_age == pytest.approx(2.8) and alice.gossip.last_fail_age == pytest.approx(42.0)
    assert alice.gossip.last_status is None and alice.gossip.last_note == "timeout" and alice.gossip.fails == 1
    assert alice.gossip.sent == {"push": 61, "repair": 40, "probe": 0} and alice.gossip.bytes_out == 74120
    assert (alice.record.rev, alice.record.counter, alice.record.incarnation) == (9, 530, 1795040000047)
    assert alice.record.seen_age == pytest.approx(2.8) and alice.record.agents == 5
    assert alice.record.held_for == pytest.approx(14.0) and (alice.back_kind, alice.back_age) == ("restart", pytest.approx(14.0))
    assert alice.tailnet.path == "direct" and alice.tailnet.endpoint == "192.168.1.26:41641" and not alice.tailnet.stale
    assert alice.tailnet.rtt_ms == 2.9 and alice.tailnet.rtt_age == pytest.approx(5.0)
    assert alice.tailnet.handshake_age == pytest.approx(63.0) and (alice.tailnet.rx, alice.tailnet.tx) == (81233, 86010)

    judy = peers["judy"]                                 # answers, refused: never bound
    assert judy.bound is False and judy.record is None and judy.hostname == "grange-judy"
    assert judy.gossip.failing and judy.gossip.failed and judy.gossip.last_status == 409 and judy.gossip.fails == 3
    assert "proto-judy" in judy.gossip.last_note
    assert judy.tailnet.online and judy.tailnet.path is None and judy.tailnet.handshake_age is None

    frank = peers["frank"]                               # in the forget map only
    assert frank.gone.kind == "expired" and frank.gone.age == pytest.approx(32.2)
    assert frank.gone.forget_left == pytest.approx(567.8)

    zoe = peers["zoe"]                                   # a device, and not yet an address of the grange's
    assert zoe.key == zoe.address == "100.64.0.20:7789" and zoe.bound is False
    assert zoe.gossip is None and zoe.record is None and zoe.tailnet.path == "direct"

    me = snap.me
    assert (me.rev, me.counter, me.group, me.address) == (14, 912, "default", "100.64.0.5:7789")
    assert me.sent == {"push": 812, "repair": 1774, "probe": 59} and me.neighbours == 1 and me.longpolls == 1
    assert me.farm_pushes == 180 and me.farm_age == pytest.approx(9.2)
    assert me.rejected == {"proto": 0, "group": 9, "identity": 1, "overflow": 0}
    assert (me.peers_discovered, me.peers_live) == (2, 1)
    assert [(e.peer, e.status) for e in snap.strangers] == [("100.64.0.40", 403)], "judy's refusals are hers, above"
    sc = snap.sidecar
    assert sc.state == "ok" and (sc.home_derp, sc.home_region) == ("headscale", 999)
    assert sc.path_bytes == {"direct": 1882113, "derp": 20311}
    assert grange.wrote() == []


def test_a_discovered_address_the_sidecar_does_not_list_has_only_the_hint(grange):
    """The grange discovered judy's address at its last look (every 30 s) and the sidecar's
    list, read just now, has no device there. Nothing is wrong with the sidecar, and nothing
    of hers has gone stale: there is only no device to speak of."""
    grange.mesh = MESH
    devices(grange, dev("alice", 6, cur_addr="192.168.1.26:41641"))
    src, _ = source(grange)
    assert src.poll_api() and src.poll_tailnet()
    snap = src.snapshot()
    judy, alice = by_name(snap)["judy"], by_name(snap)["alice"]
    assert judy.tailnet.hint_only and judy.tailnet.online is True and not judy.tailnet.stale and judy.tailnet.path is None
    assert not alice.tailnet.hint_only and alice.tailnet.path == "direct"
    assert snap.sidecar.state == "ok" and not snap.sidecar.stale


def test_a_stale_image_drops_what_the_mesh_and_the_tailnet_said(grange):
    grange.set_granges([entry("alice", seen=0.8, agents=5)])
    grange.mesh, grange.tailnet = MESH, team()
    src, clock = source(grange)
    assert src.poll_api() and src.poll_tailnet()
    before = src.snapshot()
    assert before.has_mesh and by_name(before)["judy"].gossip.failing and before.me.rev == 14
    grange.stale = STALE_BODY
    assert src.poll_api() is False
    clock.tick(5)
    src.poll_tailnet()
    snap = src.snapshot()
    assert snap.refusing and not snap.has_mesh and not snap.has_tailnet and snap.peers == []
    assert snap.me.rev is None and snap.me.sent is None and snap.me.group == "" and snap.strangers == []
    grange.stale = None                                  # make update
    assert src.poll_api() and src.poll_tailnet()
    snap = src.snapshot()
    assert snap.has_mesh and snap.has_tailnet and by_name(snap)["alice"].gossip is not None


def test_the_mesh_without_the_tailnet_has_the_hint_of_the_last_discovery(grange):
    grange.mesh = MESH
    src, _ = source(grange)
    assert src.poll_api() and src.poll_tailnet() is False
    snap = src.snapshot()
    alice = by_name(snap)["alice"]
    assert alice.gossip is not None and alice.tailnet.online is True and alice.tailnet.path is None
    assert alice.tailnet.hint_only and not alice.tailnet.stale, "a hint, and nothing that has gone stale"
    assert snap.sidecar.state == "unknown" and snap.me.address == "100.64.0.5:7789", "the grange says where it is"


def test_words_from_other_machines_come_in_as_one_line_with_no_control_character(grange):
    """A sidecar's hostname and what a refusal said were typed on somebody else's machine."""
    mesh = copy.deepcopy(MESH)
    mesh["peers"][0].update(hostname="grange-ju\x1b[31mdy\n", last_error="group\x1b]0;owned\x07 'x'\nis not 'y'")
    mesh["refusals"][1].update(source="100.64.0.40\n", note="no\ttag\x1b[2J")
    grange.mesh = mesh
    devices(grange, dev("ju\x1b[31mdy\n", 14, relay="hs\x1b[0m"), health=["warn\x07ing\nmore"])
    src, _ = source(grange)
    src.poll_api(), src.poll_tailnet()
    snap = src.snapshot()
    judy = next(p for p in snap.peers if p.address == "100.64.0.14:7789")
    assert judy.hostname == "grange-ju[31mdy" and judy.name == "ju[31mdy"
    assert judy.gossip.last_note == "group]0;owned 'x' is not 'y'" and judy.tailnet.relay == "hs[0m"
    assert [(e.peer, e.note) for e in snap.strangers] == [("100.64.0.40", "no tag[2J")]
    assert snap.sidecar.health == ("warning more",)


# ---- what a real grange's handler served (tests/answers) --------------------------------------------
def test_the_answers_a_real_grange_gave_are_read(grange):
    grange.mesh, grange.tailnet = answer("mesh-afternoon.json"), answer("tailnet-with-pings.json")
    src, _ = source(grange)
    assert src.poll_api() and src.poll_tailnet()
    snap = src.snapshot()
    assert snap.has_mesh and snap.has_tailnet and snap.note == ""
    peers = {p.address: p for p in snap.peers}
    assert set(peers) == {"100.64.0.6:7789", "100.64.0.9:7789", "100.64.0.10:7789"}

    alice = peers["100.64.0.6:7789"]                     # bound and healthy, with a record, reached directly
    assert alice.name == "alice" and alice.bound and alice.gossip.role == "successor" and not alice.gossip.failing
    assert alice.gossip.last_ok_age == pytest.approx(3.0) and alice.gossip.sent == {"push": 2, "repair": 0, "probe": 0}
    assert (alice.record.rev, alice.record.counter, alice.record.agents) == (2, 2, 1)
    assert (alice.back_kind, alice.back_age) == ("join", pytest.approx(3.0))
    assert alice.tailnet.path == "direct" and alice.tailnet.rtt_ms == 2.9 and alice.tailnet.rtt_age == pytest.approx(3.0)

    frank = peers["100.64.0.9:7789"]                     # failed with a timeout; his record has expired
    assert frank.name == "frank" and frank.bound and frank.gossip.failing and frank.gossip.role == "outside"
    assert frank.gossip.last_status is None and frank.gossip.last_note == "timeout" and frank.gossip.fails == 1
    assert frank.record is None and frank.gone.kind == "expired" and frank.gone.forget_left == pytest.approx(566.8)
    assert frank.tailnet.online is False and frank.tailnet.path is None and frank.tailnet.handshake_age is None

    ivan = peers["100.64.0.10:7789"]                     # discovered, never yet bound: named by his hostname
    assert ivan.name == "ivan" and ivan.bound is False and ivan.record is None
    assert ivan.gossip.role == "neighbour" and ivan.gossip.last_ok_age is None and not ivan.gossip.failing
    assert ivan.tailnet.path == "derp" and ivan.tailnet.relay == "headscale"
    assert ivan.tailnet.rtt_ms is None, "his last ping brought no pong"

    me = snap.me
    assert (me.gid, me.address, me.group, me.rev, me.counter) == ("djp3", "100.64.0.5:7789", "default", 2, 2)
    assert me.farm_pushes == 1 and me.neighbours == 2 and me.longpolls == 0
    assert [(e.peer, e.status, e.note) for e in snap.strangers] == [
        ("100.64.0.40", 403, "source device does not carry the grange tag")]
    sc = snap.sidecar
    assert sc.state == "ok" and sc.backend == "Running" and (sc.home_derp, sc.home_region) == ("headscale", 999)
    assert sc.path_bytes == {"direct": 1882113, "derp": 20221}


def test_a_real_grange_that_has_done_nothing_yet_is_all_unbound(grange):
    grange.mesh, grange.tailnet = answer("mesh-empty.json"), answer("tailnet-first-read.json")
    src, _ = source(grange)
    assert src.poll_api() and src.poll_tailnet()
    peers = {p.address: p for p in src.snapshot().peers}
    assert sorted(p.name for p in peers.values()) == ["alice", "frank", "ivan"], "by hostname: no exchange has named anyone"
    assert all(p.bound is False and p.record is None and p.gone is None for p in peers.values())
    assert all(p.gossip.last_ok_age is None and not p.gossip.failing for p in peers.values())
    assert {p.gossip.role for p in peers.values()} == {"successor", "neighbour", "outside"}
    assert all(p.tailnet.rtt_ms is None for p in peers.values())
    assert peers["100.64.0.6:7789"].tailnet.path == "direct" and peers["100.64.0.9:7789"].tailnet.online is False


def test_a_real_granges_answers_without_a_sidecar_that_answers(grange):
    grange.tailnet = answer("tailnet-daemon-silent.json")
    src, _ = source(grange)
    assert src.poll_api() and src.poll_tailnet()
    snap = src.snapshot()
    assert snap.sidecar.state == "no-socket" and snap.sidecar.since == pytest.approx(0.0)
    assert len(snap.peers) == 3 and all(p.tailnet.stale for p in snap.peers)
    assert src.poll_ping() is False and grange.pinged() == []

    grange.tailnet = answer("tailnet-plain-mode.json")
    assert src.poll_tailnet()
    snap = src.snapshot()
    assert snap.sidecar.state == "unknown" and snap.peers == [] and snap.sidecar.path_bytes == {}


def test_the_answers_of_a_real_grange_with_a_real_sidecar_are_read(grange):
    """tests/answers/*-real-*.json: a running grange with tailscale 1.104.7 behind it, names and
    addresses replaced. One teammate is healthy. The other's device is listed online and never
    answers: its address is bound to nobody, and the record once held under its id has expired."""
    grange.mesh, grange.tailnet = answer("mesh-real-grange.json"), answer("tailnet-real-daemon.json")
    src, clock = source(grange)
    assert src.poll_api() and src.poll_tailnet()
    snap = src.snapshot()
    assert snap.has_mesh and snap.has_tailnet and snap.note == "" and snap.strangers == []
    peers = {p.key: p for p in snap.peers}
    assert set(peers) == {"100.64.0.2:7789", "100.64.0.3:7789", "teammate-1"}

    well = peers["100.64.0.2:7789"]                      # bound, the successor, reached through the relay
    assert well.name == "teammate-2" and well.bound and well.gossip.role == "successor" and not well.gossip.failing
    assert (well.record.rev, well.record.counter, well.record.agents) == (994, 4479, 3)
    assert well.tailnet.path == "derp" and well.tailnet.relay == "headscale" and well.tailnet.endpoint == ""
    assert well.tailnet.rtt_ms == 192.1 and well.tailnet.rtt_age == pytest.approx(3.0)
    assert well.tailnet.handshake_age == pytest.approx(74.4) and not well.tailnet.stale

    silent = peers["100.64.0.3:7789"]                    # online and active by the daemon's list, and no answer
    assert silent.name == "teammate-1" and silent.bound is False and silent.record is None
    assert silent.gossip.role == "outside" and silent.gossip.failed and silent.gossip.failing
    assert silent.gossip.fails == 4 and silent.gossip.last_status is None and silent.gossip.last_note == "timeout"
    assert silent.tailnet.online and silent.tailnet.path == "derp", "what its traffic would go by"
    assert silent.tailnet.handshake_age is None and silent.tailnet.rtt_ms is None, "no handshake, and no pong"
    assert (silent.tailnet.rx, silent.tailnet.tx) == (0, 2496)

    gone = peers["teammate-1"]                           # the record held under that id: expired, bound to no address
    assert gone.gone.kind == "expired" and gone.gone.forget_left == pytest.approx(581.1)
    assert gone.address == "" and gone.bound is None and gone.gossip is None and gone.tailnet is None

    me = snap.me
    assert (me.gid, me.address, me.group, me.rev, me.counter) == ("djp3", "100.64.0.1:7789", "default", 6, 14)
    assert me.sent == {"push": 17, "repair": 28, "probe": 0} and me.neighbours == 1 and me.longpolls == 2
    assert (me.peers_discovered, me.peers_live) == (2, 1) and me.farm_pushes == 6
    sc = snap.sidecar
    assert sc.state == "ok" and not sc.stale and sc.backend == "Running" and sc.health == ()
    assert (sc.home_derp, sc.home_region) == ("headscale", 999) and sc.path_bytes == {"direct": 0, "derp": 134976}

    grange.pongs["100.64.0.2:7789"] = answer("ping-real-through-relay.json")
    grange.pongs["100.64.0.3:7789"] = answer("ping-real-no-pong.json")
    assert src.poll_ping() is True and src.poll_ping() is False, "each in turn: one pong, and none"
    clock.tick(1)
    peers = {p.key: p for p in src.snapshot().peers}
    assert peers["100.64.0.2:7789"].tailnet.rtt_ms == 190.4 and peers["100.64.0.2:7789"].tailnet.rtt_age == pytest.approx(1.0)
    assert peers["100.64.0.3:7789"].tailnet.rtt_ms is None
    assert grange.wrote() == []


# ---- the threads -----------------------------------------------------------------------------------
def test_start_reads_and_stop_stops(grange):
    grange.set_granges([entry("alice", seen=2.0)])
    devices(grange, dev("alice", 6, cur_addr="1.2.3.4:5"))
    src = LiveSource(port=grange.port, agents_wait=0.2, tailnet_every=0.2, ping_every=0.1)
    src.start()
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            snap = src.snapshot()
            peers = by_name(snap)
            if snap.reachable and snap.has_tailnet and "alice" in peers and peers["alice"].tailnet \
                    and peers["alice"].tailnet.rtt_ms is not None:
                break
            time.sleep(0.05)
        assert snap.reachable and peers["alice"].tailnet.rtt_ms == 7.0 and peers["alice"].record is not None
    finally:
        src.stop()
    time.sleep(0.5)
    asked = len(grange.requests)
    time.sleep(0.6)
    assert len(grange.requests) <= asked + 1             # a request in flight may land; no more follow
    assert grange.wrote() == []


# ---- a grange on another version of the protocol -----------------------------------------------------
def test_the_version_a_teammates_grange_speaks_is_read_from_the_refusals(grange):
    """A real grange alone on proto 2 (tests/answers). The teammate that answers refuses it with
    "proto 2, this grange speaks 1", and is refused by it in the same words turned round. One
    that is offline says nothing, so nothing is known of its version."""
    grange.mesh, grange.tailnet = answer("mesh-real-alone-on-proto-2.json"), answer("tailnet-real-online-tagged.json")
    src, _clock = source(grange)
    src.poll_api(), src.poll_tailnet()
    snap = src.snapshot()
    assert snap.me.proto == 2
    by = {p.address: p for p in snap.peers}
    answers, silent = by["100.64.0.3:7789"], by["100.64.0.2:7789"]
    assert (answers.gossip.last_status, answers.gossip.proto, answers.gossip.failing) == (409, 1, True)
    assert (silent.gossip.last_status, silent.gossip.proto) == (None, None)
    assert [p.gossip.proto for p in snap.peers].count(1) == 1 and all(p.bound is False for p in snap.peers)


def test_this_granges_own_refusal_says_the_version_too_while_it_is_fresh(grange):
    """Their request reached this grange and was refused for its version, while this grange's
    own requests to them time out. A refusal from long ago says nothing of now: they may have
    updated since. Nor does a refusal for another reason, or one from another address."""
    mesh = answer("mesh-real-alone-on-proto-2.json")
    peer = next(p for p in mesh["peers"] if p["address"] == "100.64.0.3:7789")
    peer.update(last_status=None, last_fail_status=None, last_error="timeout")
    grange.mesh = mesh
    src, _clock = source(grange)

    def speaks():
        src._mesh_due = 0.0
        src.poll_api()
        return {p.address: p.gossip.proto for p in src.snapshot().peers}["100.64.0.3:7789"]

    assert speaks() == 1, "refused here 4 s ago"
    # It has updated since: an exchange went well after that refusal, and the timeout that followed is
    # only a timeout. What the refusal said is past, though it is not a minute and a half old.
    mesh["refusals"][0]["last_age_s"] = 60.0
    peer.update(last_ok_age_s=10.0, last_fail_age_s=1.0)
    assert speaks() is None, "refused 60 s ago, a good exchange 10 s ago"
    peer.update(last_ok_age_s=70.0)
    assert speaks() == 1, "the good exchange was before the refusal: it has gone back, or another grange answers there"
    peer.update(last_ok_age_s=None)
    mesh["refusals"][0]["last_age_s"] = 4.0
    mesh["refusals"][0]["last_age_s"] = 600.0
    assert speaks() is None, "ten minutes ago"
    mesh["refusals"][0].update(last_age_s=4.0, kind="group", note="group 'x' is not 'default'")
    assert speaks() is None, "another reason"
    mesh["refusals"][0].update(kind="proto", note="proto 1, this grange speaks 2", address="100.64.0.9:7789")
    assert speaks() is None, "another address"
    mesh["refusals"][0].update(address="100.64.0.3:7789", note="something a later grange words differently")
    assert speaks() is None, "words this viewer does not know"


def test_the_real_grange_alone_on_its_version_is_not_told_to_fix_itself(grange):
    """The same two real answers, as the Stack draws them: one teammate answers on the older
    version and four are offline, so nobody can be gossiped with and none of it is this grange's
    to fix."""
    import stack
    grange.mesh, grange.tailnet = answer("mesh-real-alone-on-proto-2.json"), answer("tailnet-real-online-tagged.json")
    grange.health["last_gossip_age_s"] = grange.mesh["gossip"]["last_ok_age_s"]       # null: it has had no good exchange
    assert grange.health["last_gossip_age_s"] is None
    src, _clock = source(grange)
    src.poll_api(), src.poll_tailnet()
    snap = src.snapshot()
    cols = stack.build(snap)
    assert stack.nobody_to_gossip_with(snap) == (4, 1, 0)
    assert (cols[0].verdict, cols[0].brk) == ("you", None) and cols[0].at("gossip").lines[0] == ("fit", "nobody", "none")
    assert sorted(c.verdict for c in cols[1:]) == ["offline"] * 4 + ["old proto"]
    assert stack.tip_for(snap, cols, "gossip:me").plain.splitlines()[1] == (
        "Of 5 teammates' granges, 4 are offline and 1 speaks an older protocol than yours.")


# ---- one grange's gossip message, while a pane shows it ----------------------------------------------
def test_a_watched_granges_gossip_message_is_kept_up_and_nobody_is_asked_about_otherwise(grange):
    """The raw gossip pane tells the source whom to watch. Nobody watched, nothing is asked.
    Watched, the grange is asked each round and the answer is in the Snapshot with its age."""
    grange.gossip = {"alice": message("djp3", "alice", agents=[("docs", "idle")], djp3=[1000, 5, 2, 7.2], alice=[2000, 9, 3, 4.0])}
    src, clock = source(grange)
    assert src.poll_api() and not src.poll_gossip()
    assert src.snapshot().raw is None and grange.asked_gossip() == []

    src.watch("alice")
    raw = src.snapshot().raw
    assert (raw.gid, raw.state, raw.text, raw.age) == ("alice", "asking", "", None)
    assert src.poll_gossip() and grange.asked_gossip() == ["alice"]
    clock.t += 2.0
    raw = src.snapshot().raw
    assert (raw.gid, raw.state, raw.age) == ("alice", "ok", 2.0)
    assert json.loads(raw.text) == grange.gossip["alice"] and '  "alice": [2000, 9, 3, 4.0]' in raw.text.splitlines()

    grange.gossip["alice"]["records"][0]["rev"] = 4                       # the next round has what changed
    assert src.poll_gossip() and '"rev": 4,' in src.snapshot().raw.text and src.snapshot().raw.age == 0.0

    src.watch("frank")                                                    # another column: not alice's any more
    assert src.snapshot().raw.state == "asking" and src.snapshot().raw.gid == "frank"
    assert src.poll_gossip() and json.loads(src.snapshot().raw.text)["records"] == [], "no record held: the digest alone"
    src.watch("frank")
    assert src.snapshot().raw.state == "ok", "told the same again, it keeps what it has"

    src.watch(None)                                                       # the pane closed
    assert src.snapshot().raw is None and not src.poll_gossip() and grange.asked_gossip() == ["alice", "alice", "frank"]


def test_an_answer_for_a_grange_no_longer_watched_is_not_kept(grange):
    """The selection can move while the grange is being asked. The answer that then comes back is
    another grange's, and must not be drawn under the new one's name."""
    grange.gossip = {"alice": message("djp3", "alice", djp3=[1000, 5, 2, 7.2], alice=[2000, 9, 3, 4.0])}
    src, _clock = source(grange)
    src.poll_api()
    src.watch("alice")
    ask = src.api.gossip
    src.api.gossip = lambda gid: (src.watch("bob"), ask(gid))[1]          # the selection moves mid-request
    assert not src.poll_gossip()
    raw = src.snapshot().raw
    assert (raw.gid, raw.state, raw.text) == ("bob", "asking", "")


def test_a_grange_without_the_gossip_route_is_asked_again_in_a_minute_and_at_once_when_it_restarts(grange):
    src, clock = source(grange)
    src.poll_api()
    src.watch("alice")
    assert src.poll_gossip() and src.snapshot().raw.state == "no-route"
    clock.t += 30.0
    assert not src.poll_gossip() and len(grange.asked_gossip()) == 1, "its minute is not up"
    src.watch("bob")
    assert not src.poll_gossip() and len(grange.asked_gossip()) == 1, "nor for another grange: it is the route that is missing"
    raw = src.snapshot().raw
    assert (raw.gid, raw.state) == ("bob", "no-route"), "and the pane says so, not that it is asking: nobody is being asked"
    src.watch(None)
    src.watch("alice")                                                    # the pane closed and opened again
    assert src.snapshot().raw.state == "no-route" and not src.poll_gossip()
    src.watch("bob")
    clock.t += 31.0
    grange.gossip = {}
    assert src.poll_gossip() and src.snapshot().raw.state == "ok" and grange.asked_gossip() == ["alice", "bob"]

    grange.gossip = None                                                  # an older image is started in its place
    assert src.poll_gossip() and src.snapshot().raw.state == "no-route"
    grange.set_granges([entry("alice")])                                  # the board moves on, as a running one's does
    assert src.poll_api()
    grange.gossip = {}
    grange.restart(incarnation=2000)                                      # a new incarnation, the cursor from 1
    assert src.poll_api()
    assert src.poll_gossip() and src.snapshot().raw.state == "ok", "a grange that restarted is asked at once"


def test_a_restarted_granges_pane_does_not_show_the_message_of_the_one_before(grange):
    """The grange restarts with a column watched. What the old process answered is not the new
    one's: the pane goes back to asking until the new one has answered."""
    grange.gossip = {"alice": message("djp3", "alice", djp3=[1000, 5, 2, 7.2], alice=[2000, 9, 3, 4.0])}
    src, _clock = source(grange)
    src.poll_api()
    src.watch("alice")
    assert src.poll_gossip() and src.snapshot().raw.state == "ok"
    grange.set_granges([entry("alice")])                                  # the board moves on, as a running one's does
    assert src.poll_api() and src.snapshot().raw.state == "ok"
    grange.gossip = {"alice": message("djp3", "alice", djp3=[5000, 1, 1, None], alice=[2000, 1, 3, 0.2])}
    grange.restart(incarnation=5000)
    assert src.poll_api()
    raw = src.snapshot().raw
    assert (raw.gid, raw.state, raw.text) == ("alice", "asking", ""), "not the old grange's answer under the new one's Stack"
    assert src.poll_gossip() and '"djp3": [5000, 1, 1, null]' in src.snapshot().raw.text


def test_no_gossip_message_is_asked_for_or_shown_while_the_grange_refuses_or_is_gone(grange):
    grange.gossip = {"alice": message("djp3", "alice", djp3=[1000, 5, 2, 7.2], alice=[2000, 9, 3, 4.0])}
    src, _clock = source(grange)
    src.poll_api()
    src.watch("alice")
    assert src.poll_gossip() and src.snapshot().raw.state == "ok"
    grange.stale = STALE_BODY                                             # 503 to every route
    src.poll_api()
    assert src.snapshot().raw is None and not src.poll_gossip() and len(grange.asked_gossip()) == 1
    grange.stale = None
    src.poll_api()
    assert src.snapshot().raw.state == "asking", "what it said before it stopped is not shown as of now"
    assert src.poll_gossip() and src.snapshot().raw.state == "ok"

    src.watch("Not An Id")                                                # nothing a grange could hold a record under
    assert not src.poll_gossip() and len(grange.asked_gossip()) == 2, "it is not asked"
    raw = src.snapshot().raw
    assert raw.state == "refused" and raw.note == "it is not a grange id"


def test_the_real_gossip_answers_are_kept_whole(grange):
    """Three answers a real grange gave (tests/answers): its own record, an id it holds no record
    for, and the refusal of a request with no id."""
    own, none = answer("gossip-real-own-id.json"), answer("gossip-real-no-record-held.json")
    grange.gossip = {"djp3": own, "teammate-1": none}
    src, _clock = source(grange)
    src.poll_api()
    src.watch("djp3")
    assert src.poll_gossip()
    text = src.snapshot().raw.text
    assert json.loads(text) == own and text.count('"name": "acme-web-pr-110 refactor the parser"') == 3
    assert '  "djp3": [1797984356011, 12, 4, 8.4]' in text.splitlines()
    body = own["records"][0]
    assert own["digest"]["djp3"] == [body["incarnation"], body["counter"], body["rev"], body["farm_age_s"]], "one moment"
    src.watch("teammate-1")
    assert src.poll_gossip() and json.loads(src.snapshot().raw.text) == none and none["records"] == []
    assert answer("gossip-real-400.json")["error"].startswith("grange must be a grange id")

