# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""The live source against a stand-in grange of agent-grange 1.5.0: what a Snapshot holds, how
its ages tick, and what it works out when the board, the list of granges, the paths and the
sidecar change. Each test runs the source's rounds by hand, on clocks it moves itself."""
import dataclasses
import json
import pathlib
import time

import pytest

import news
import signing
from grangeapi import Unreachable
from live import path_of
from model import FORGET_S
from standins import (HELD, HOSTILE, REJECTED, STALE_BODY, WALL, FakeClock, FakeGrange, Signs, a_source, closed_port, device,
                      known, lead, mesh, mesh_peer, message, no_pong, pong, removed, spoiled, tailnet)
from test_signing import Store
from test_signkey import PASSPHRASE, PUBLIC, a_folder, an_entry

ANSWERS = pathlib.Path(__file__).parent / "answers"      # what a grange's handler served, and the examples of
                                                         # agent-grange's requirements (answers/README.md)


@pytest.fixture
def grange():
    g = FakeGrange("djp3")
    yield g
    g.close()


class Clocks(FakeClock):
    """The two clocks of a source, moved together: the one its ages are counted on, and `wall`,
    the time of day that a statement's expiry is held against."""

    def __init__(self):
        super().__init__()
        self.wall = FakeClock(WALL)

    def tick(self, seconds: float) -> None:
        super().tick(seconds)
        self.wall.tick(seconds)


def source(grange, **kw):
    """A source that reads the stand-in grange, and its clocks. The grange stamps its answers
    with the same time of day, as one on this computer does."""
    clock = Clocks()
    grange.clock = clock.wall
    return a_source(grange.port, agents_wait=0, clock=clock, wall=clock.wall, **kw), clock


def devices(grange, *listed, **kw) -> None:
    """What the sidecar lists, as the grange relays it in GET /v1/tailnet."""
    grange.tailnet = tailnet(listed, **kw)


def dev(name: str, octet: int, **kw) -> dict:
    return device(f"grange-{name}", f"100.64.0.{octet}", **kw)


def peer(name: str, octet: int, **kw) -> dict:
    """A discovered address in GET /v1/mesh, bound to the grange `name`. With `seen`, an entry is
    held for it."""
    return mesh_peer(f"100.64.0.{octet}:7789", name, **kw)


def forgot(gid: str, why: str, ago: float) -> dict:
    """One grange in the forget map, as GET /v1/mesh lists it (R5.24)."""
    return {"id": gid, "why": why, "removed_age_s": ago, "forget_left_s": FORGET_S - ago,
            "incarnation": 1763322960091, "counter": 423}


def at(seconds: float) -> int:
    """The time `seconds` after a test starts, as a statement gives it: milliseconds since 1970."""
    return int((WALL + seconds) * 1000)


def by_name(snap) -> dict:
    return {p.name: p for p in snap.peers}


def by_lead(snap) -> dict:
    return {la.name: la for la in snap.leads}


def kinds(snap) -> list:
    return [(e.kind, e.peer) for e in snap.events]


def told(snap) -> list:
    return [(c.lead, c.kind, c.name, c.before, c.after) for c in snap.news]


def answer(name: str) -> dict:
    return json.loads((ANSWERS / name).read_text(encoding="utf-8"))


def kept(result: dict, age: float) -> dict:
    """A device's `ping` in GET /v1/tailnet: the answer of the last ping the grange sent it,
    without peer and address, and how long ago it was."""
    return {**{k: v for k, v in result.items() if k not in ("peer", "address")}, "age_s": age}


# ---- the picture -----------------------------------------------------------------------------------
def test_without_the_mesh_the_columns_are_the_sidecars_devices_alone(grange):
    """A grange that answers GET /v1/tailnet and not GET /v1/mesh. Who is bound to an address,
    and what is held of it, is the mesh's to say: a column is a device, and the rest of it is
    not known. The lead agents are those on the board."""
    grange.set_leads([lead("alice-web", 3), lead("bob-docs", 0)])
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
    assert set(peers) == {"alice", "carol"}, "a lead agent on the board is no column"

    alice = peers["alice"]
    assert alice.key == alice.address == "100.64.0.6:7789" and alice.hostname == "grange-alice"
    assert alice.tailnet.online and alice.tailnet.path == "direct" and alice.tailnet.endpoint == "192.168.1.26:41641"
    assert alice.tailnet.handshake_age == pytest.approx(40.0) and (alice.tailnet.rx, alice.tailnet.tx) == (100, 200)
    assert not alice.tailnet.stale
    assert alice.bound is None and alice.carries is None and alice.gossip is None      # needs /v1/mesh
    assert alice.report is None and alice.gone is None and alice.back_kind == ""

    carol = peers["carol"]
    assert carol.tailnet.path == "derp" and carol.tailnet.relay == "nyc" and carol.tailnet.handshake_age is None

    me = snap.me
    assert (me.gid, me.incarnation, me.cursor) == ("djp3", 1000, 2)
    assert me.address == "100.64.0.5:7789" and me.built == "bf6e87e" and not me.image_stale
    assert (me.group, me.groups) == ("default", ("default",))
    assert me.last_gossip_age == pytest.approx(0.5) and me.peers_discovered == 2 and me.peers_live == 2
    assert me.rejected == REJECTED and len(me.rejected) == 7
    assert me.fresh_polls == 3 and me.fresh_unchanged == 3
    assert me.proto is None and me.counter is None and me.sent is None and me.longpolls is None
    assert me.statements_put is None and me.last_put_age is None and me.neighbours is None

    assert [(la.name, la.count, la.held) for la in snap.leads] == [("alice-web", 3, True), ("bob-docs", 0, True)], \
        "a statement that lists nobody is still a statement"
    sc = snap.sidecar
    assert sc.state == "ok" and sc.backend == "Running" and (sc.home_derp, sc.home_region) == ("hs", 999)
    assert sc.since == pytest.approx(600.0) and sc.path_bytes == {"derp": 2000, "direct": 102000}
    assert snap.events == [] and snap.strangers == [] and snap.news == [] and snap.note == ""
    assert grange.wrote() == []                          # it reads; lead agents and the super user write


def test_ages_tick_between_reads(grange):
    grange.set_leads([lead("alice-web", 1, expires=WALL + 300.0)])
    grange.mesh = mesh("djp3", [peer("alice", 6, seen=2.0, held_for=40.0)])
    devices(grange, dev("alice", 6, cur_addr="1.2.3.4:5", handshake=40.0))
    src, clock = source(grange)
    src.poll_api(), src.poll_tailnet(), src.poll_ping()
    before = src.snapshot()
    clock.tick(3)
    after = src.snapshot()
    a0, a1 = by_name(before)["alice"], by_name(after)["alice"]
    assert a1.report.seen_age - a0.report.seen_age == pytest.approx(3)
    assert a1.report.held_for - a0.report.held_for == pytest.approx(3)
    assert a1.gossip.last_ok_age - a0.gossip.last_ok_age == pytest.approx(3)
    assert a1.tailnet.handshake_age - a0.tailnet.handshake_age == pytest.approx(3)
    assert a0.tailnet.rtt_ms == 7.0 and a1.tailnet.rtt_age - a0.tailnet.rtt_age == pytest.approx(3)
    assert after.me.last_gossip_age - before.me.last_gossip_age == pytest.approx(3)
    assert after.me.last_put_age - before.me.last_put_age == pytest.approx(3)
    assert after.sidecar.since - before.sidecar.since == pytest.approx(3)
    assert before.leads[0].left == pytest.approx(300) and after.leads[0].left == pytest.approx(297), \
        "what a statement has left goes down as the rest goes up"
    assert after.leads[0].term == pytest.approx(300), "and what it is measured against stays"


def test_a_statement_signed_again_is_seen_without_the_cursor_moving(grange):
    """A refresh moves no cursor (R5.6). The board is asked again every second, and not held for
    thirty, so that the new time is seen."""
    grange.set_leads([lead("alice-web", 2, expires=WALL + 300.0)])
    src, clock = source(grange)
    src.poll_api()
    clock.tick(100)
    assert src.snapshot().leads[0].left == pytest.approx(200)
    grange.refresh("alice-web", statement_serial=2, expires_at=at(400))
    src.poll_api()
    snap = src.snapshot()
    assert snap.me.cursor == 2 and snap.leads[0].statement_serial == 2 and snap.leads[0].left == pytest.approx(300)
    assert snap.news == [], "the same agents, signed again: that is how a lead agent stays on the board"


# ---- where the grange is ------------------------------------------------------------------------------
def test_a_snapshot_says_where_the_grange_it_is_of_is_read(grange):
    """At 127.0.0.1 unless the source was given another address: a name, here, that this
    computer answers to."""
    src, _ = source(grange)
    src.poll_api()
    snap = src.snapshot()
    assert (snap.host, snap.port, snap.where) == ("127.0.0.1", grange.port, f"127.0.0.1:{grange.port}")
    src, _ = source(grange, host="localhost")
    assert src.poll_api()
    snap = src.snapshot()
    assert snap.reachable and snap.me.gid == "djp3" and snap.where == f"localhost:{grange.port}"
    nowhere = a_source(closed_port(), host="::1", agents_wait=0)
    assert not nowhere.poll_api() and nowhere.snapshot().where.startswith("[::1]:")


# ---- the board by group: a grange may carry several, and a Snapshot is of one -------------------------
def two_groups(grange) -> None:
    """A grange that carries `default`, with alice-web on its board and alice's grange in its
    mesh, and `staging`, with bob-docs and bob's grange."""
    grange.carry("staging", "default")
    grange.set_leads([lead("alice-web", 2)])
    grange.set_leads([lead("bob-docs", 1)], group="staging")
    both = ["default", "staging"]
    grange.mesh = {"default": mesh("djp3", [peer("alice", 6, seen=1.0)], [known("alice-web", 1, 1, WALL + 300.0, 2)],
                                   groups=both),
                   "staging": mesh("djp3", [peer("bob", 7, seen=2.0)],
                                   [known("bob-docs", 1, 1, WALL + 300.0, 1), known("carol-api")],
                                   group="staging", groups=both)}


def test_a_snapshot_is_of_the_first_group_by_name_until_another_is_chosen(grange):
    two_groups(grange)
    src, _ = source(grange)
    assert src.poll_api()
    snap = src.snapshot()
    assert (snap.me.group, snap.me.groups) == ("default", ("default", "staging")), "in the board's order (R5.5)"
    assert snap.has_mesh and set(by_name(snap)) == {"alice"} and [la.name for la in snap.leads] == ["alice-web"]
    assert grange.asked_mesh() == ["default"], "by name: asked for none, a grange that carries several answers 400"

    src.choose("staging")
    snap = src.snapshot()                                # until its mesh is read the picture is default's, whole:
    assert snap.me.group == "default" and snap.has_mesh and set(by_name(snap)) == {"alice"}       # no board of one
    assert [la.name for la in snap.leads] == ["alice-web"]                                        # group beside
    assert src.poll_group() and grange.asked_mesh() == ["default", "staging"], "asked at once"    # no mesh of it
    snap = src.snapshot()
    assert snap.has_mesh and set(by_name(snap)) == {"bob"}
    assert [(la.name, la.held) for la in snap.leads] == [("bob-docs", True), ("carol-api", False)]
    assert (snap.me.group, snap.me.groups) == ("staging", ("default", "staging"))
    assert not src.poll_group() and grange.asked_mesh() == ["default", "staging"], "it is the one shown: nothing to ask"

    src.choose(None)                                     # the first again
    assert src.poll_api() and grange.asked_mesh()[-1] == "default"
    snap = src.snapshot()
    assert snap.me.group == "default" and set(by_name(snap)) == {"alice"}
    assert snap.events == [], "nobody joined and nobody left: another list was shown"


def test_a_chosen_group_the_grange_does_not_carry_is_as_good_as_none(grange):
    two_groups(grange)
    src, clock = source(grange)
    src.choose("nowhere")
    assert src.poll_api() and src.snapshot().me.group == "default" and grange.asked_mesh() == ["default"]
    src.choose("staging")
    assert src.poll_api() and src.snapshot().me.group == "staging"

    src._lost()                                          # make down, and a group is taken out of its .env ...
    clock.tick(20)
    grange.carry("default")
    grange.mesh = mesh("djp3", [peer("alice", 6, seen=1.0)])
    grange.restart(2000, [lead("alice-web", 2)])         # ... make up: it carries `default` alone
    assert src.poll_api()
    snap = src.snapshot()
    assert (snap.me.group, snap.me.groups) == ("default", ("default",)), "what it carries now, not what was chosen"
    assert snap.has_mesh and [la.name for la in snap.leads] == ["alice-web"] and grange.asked_mesh()[-1] == "default"

    src._lost()                                          # and the group is put back
    clock.tick(20)
    two_groups(grange)
    grange.restart(3000)
    grange.set_leads([lead("bob-docs", 1)], group="staging")
    assert src.poll_api()
    snap = src.snapshot()
    assert snap.me.group == "staging" and grange.asked_mesh()[-1] == "staging", "the one chosen, now it is carried"
    assert [la.name for la in snap.leads] == ["bob-docs", "carol-api"] and snap.news == []


def test_a_group_the_mesh_is_not_answered_for_is_asked_about_again_in_a_minute(grange):
    """404: not known (R5.19). The board of that group is shown all the same, and another group
    is asked about at once."""
    two_groups(grange)
    del grange.mesh["staging"]
    src, clock = source(grange)
    src.choose("staging")
    assert src.poll_api()
    snap = src.snapshot()
    assert not snap.has_mesh and [la.name for la in snap.leads] == ["bob-docs"] and snap.note == ""
    clock.tick(30)
    assert src.poll_api() and grange.asked_mesh() == ["staging"], "its minute is not up"
    src.choose("default")
    assert src.poll_api() and grange.asked_mesh() == ["staging", "default"] and src.snapshot().has_mesh


def test_each_group_has_news_of_its_own(grange):
    two_groups(grange)
    src, clock = source(grange)
    src.poll_api()
    clock.tick(5)
    grange.set_leads([lead("bob-docs", [("bob-docs-pr-0 task", "idle")], statement_serial=2)], group="staging")
    src.poll_api()
    assert src.snapshot().news == [], "nothing changed in the group shown"
    src.choose("staging")
    src.poll_group()
    clock.tick(2)
    snap = src.snapshot()
    assert told(snap) == [("bob-docs", "state", "bob-docs-pr-0 task", "busy", "idle")], "it was watched all along"
    assert snap.news[0].age == pytest.approx(2) and snap.watched == pytest.approx(7)
    src.choose("default")
    src.poll_group()
    assert src.snapshot().news == []


def test_choosing_a_group_is_not_the_mesh_going_quiet(grange):
    """The key that steps to the next group is pressed between two rounds of the grange. Until
    the mesh of the group chosen is read, every Snapshot is of the one shown before, with its
    mesh: no column reads "unknown" for a second, and none is lost with what was selected."""
    two_groups(grange)
    src, _ = source(grange)
    src.poll_api()
    src.choose("staging")
    seen = []
    for step in (lambda: None, src.poll_group, src.poll_api):
        step()
        snap = src.snapshot()
        seen.append((snap.me.group, snap.has_mesh, sorted(by_name(snap)), [la.name for la in snap.leads]))
    assert seen == [("default", True, ["alice"], ["alice-web"]),
                    ("staging", True, ["bob"], ["bob-docs", "carol-api"]),
                    ("staging", True, ["bob"], ["bob-docs", "carol-api"])]


def test_a_group_just_chosen_is_read_at_once_only_while_there_is_a_grange_to_ask(grange):
    """Before any mesh was asked for, the round of the grange asks; nothing is asked of a grange
    that does not answer or is not running; and an answer is not kept when the grange has
    started again since it was asked, or when another group was chosen meanwhile."""
    two_groups(grange)
    src, clock = source(grange)
    src.choose("staging")
    assert not src.poll_group() and grange.asked_mesh() == [], "the first read is the round's"
    src.choose(None)
    src.poll_api()
    src.choose("staging")
    src._lost()
    assert not src.poll_group(), "nothing answers"
    src.poll_api()                                       # it answers again, and the round reads the group chosen
    assert src.snapshot().me.group == "staging"
    src.choose("default")
    grange.stale = STALE_BODY
    src.poll_api()
    assert not src.poll_group(), "it is not running"
    grange.stale = None
    src.poll_api()
    assert src.snapshot().me.group == "default"

    ask = src.api.mesh
    src.choose("staging")
    src.api.mesh = lambda group=None: (src.choose("default"), ask(group))[1]       # another is chosen mid-request
    assert src.poll_group() and src.snapshot().me.group == "default", "staging's answer is not kept"
    assert set(by_name(src.snapshot())) == {"alice"}

    def restarts(group=None):
        src._lost()
        clock.tick(20)
        grange.restart(2000, [lead("alice-web", 2)])
        src._on_picture(dict(grange.picture))            # the round of the grange sees it first
        return ask(group)

    src.api.mesh = restarts
    src.choose("staging")
    src.poll_group()
    assert src.snapshot().me.group == "default", "an answer asked of the grange before it restarted"
    src.api.mesh = ask
    assert src.poll_group() and src.snapshot().me.group == "staging"


# ---- the lead agents: the keys remembered (/v1/mesh), and the statements held (/v1/agents) -----------
def test_the_lead_agents_are_those_a_key_is_remembered_for_and_those_on_the_board(grange):
    """A lead agent with a key and no statement is on no board (R5.33): its last one expired, or
    none has come. The mesh lists it, with the serials, and the board says who the agents are."""
    grange.set_leads([lead("alice-web", [("acme-web-pr-98 fix tests", "busy"), ("acme-web-pr-102 review", "waiting")],
                           statement_serial=12)])
    grange.mesh = mesh("djp3", lead_agents=[known("alice-web", 1, 12, WALL + 300.0, 2), known("bob-docs", 2, 40),
                                            known("carol-api")])
    src, _ = source(grange)
    src.poll_api()
    alice, bob, carol = src.snapshot().leads             # by id
    assert (alice.name, alice.key_serial, alice.statement_serial) == ("alice-web", 1, 12)
    assert alice.held and alice.count == 2
    assert alice.left == pytest.approx(300) and alice.term == pytest.approx(300)
    assert [(a.name, a.state, a.account) for a in alice.agents] == [("acme-web-pr-98 fix tests", "busy", "alice"),
                                                                    ("acme-web-pr-102 review", "waiting", "alice")]
    assert (bob.name, bob.key_serial, bob.statement_serial) == ("bob-docs", 2, 40), "the last it signed, now expired"
    assert (bob.left, bob.term, bob.count, bob.agents) == (None, None, None, None) and not bob.held
    assert (carol.name, carol.key_serial, carol.statement_serial) == ("carol-api", 1, 0) and not carol.held, \
        "a key, and no statement yet"


def test_the_board_is_the_newer_word_on_which_statements_stand(grange):
    """It is asked every second and answers at once when a statement comes or goes. The mesh is
    read after it, and may be a moment behind or ahead."""
    grange.set_leads([lead("bob-docs", 1, key_serial=2, statement_serial=41)])
    grange.mesh = mesh("djp3", lead_agents=[known("alice-web", 1, 12, WALL + 300.0, 2), known("bob-docs", 2, 40)])
    src, _ = source(grange)
    src.poll_api()
    alice, bob = src.snapshot().leads
    assert not alice.held and alice.count is None, "the mesh counts two agents; the board no longer lists her"
    assert bob.held and bob.count == 1 and (bob.key_serial, bob.statement_serial) == (2, 41), "the board's serials"
    grange.set_leads([lead("bob-docs", 1, key_serial=2, statement_serial=41), lead("frank-ci", 2)])
    grange.mesh["lead_agents"] = []                      # the route answers, and lists nobody
    src.poll_api()
    assert [(la.name, la.held) for la in src.snapshot().leads] == [("bob-docs", True), ("frank-ci", True)]


# ---- a lead agent whose key was removed (R4.23) -----------------------------------------------------
def test_a_lead_agent_whose_key_was_removed_is_in_no_snapshot(grange):
    """The group's super user removed bob-docs's key. Its grange remembers the removal as that
    lead agent's newest entry, and lists it in /v1/mesh with null where the hash of a key would
    be; the board holds no statement of it. The viewer shows nobody for it."""
    grange.set_leads([lead("alice-web", 2, statement_serial=12)])
    grange.mesh = mesh("djp3", lead_agents=[known("alice-web", 1, 12, WALL + 300.0, 2), removed("bob-docs", 2),
                                            known("carol-api")])
    src, _ = source(grange)
    src.poll_api()
    snap = src.snapshot()
    assert [(la.name, la.held) for la in snap.leads] == [("alice-web", True), ("carol-api", False)], \
        "carol-api has a key and no statement yet, and is listed as before"
    assert snap.news == [] and snap.note == ""
    grange.mesh["lead_agents"] = [removed("alice-web", 2), removed("bob-docs", 2), removed("carol-api", 2)]
    grange.set_leads([])
    src.poll_api()
    assert src.snapshot().leads == [], "every key removed: nobody is listed"


def test_a_row_that_does_not_say_whether_it_has_a_key_is_of_a_key(grange):
    """A grange older than removals lists no `public_key_hash`. Nothing in its answer says that
    a key was removed, so none is taken to be."""
    row = known("bob-docs", 2, 40)
    del row["public_key_hash"]
    grange.mesh = mesh("djp3", lead_agents=[row], proto=3)
    src, _ = source(grange)
    src.poll_api()
    snap = src.snapshot()
    assert [(la.name, la.key_serial, la.held) for la in snap.leads] == [("bob-docs", 2, False)]
    assert snap.note == "this grange speaks protocol 3; this viewer reads protocol 5 (agent-grange 1.5.0)"


def test_a_lead_agent_given_a_key_again_is_shown_as_soon_as_it_signs(grange):
    """A removed lead agent comes back when the super user signs it a key with a higher serial
    (R4.23). The board answers at once and the mesh is read after it, so a statement on the
    board is of a key, whatever the mesh in hand says."""
    grange.mesh = mesh("djp3", lead_agents=[removed("bob-docs", 2)])
    src, clock = source(grange)
    src.poll_api()
    assert src.snapshot().leads == []
    clock.tick(5)
    grange.set_leads([lead("bob-docs", 1, key_serial=3)])                 # and the mesh still says removed
    src.poll_api()
    (bob,) = src.snapshot().leads
    assert bob.held and (bob.key_serial, bob.count) == (3, 1)
    grange.mesh["lead_agents"] = [known("bob-docs", 3, 1, WALL + 300.0, 1)]
    src.poll_api()
    (bob,) = src.snapshot().leads
    assert bob.held and (bob.key_serial, bob.count) == (3, 1)
    assert [(c.lead, c.kind, c.agents) for c in src.snapshot().news] == [("bob-docs", "on", 1)]


def test_a_statement_dropped_by_a_removal_is_told_as_its_key_removed(grange):
    """A statement that goes with time to run went because a newer entry was taken for its lead
    agent: another key (R4.14), or a removal (R4.23). The board says neither. The mesh, read
    right after it, shows which entry it was."""
    grange.set_leads([lead("alice-web", 3), lead("bob-docs", 2)])
    grange.mesh = mesh("djp3", lead_agents=[known("alice-web", 1, 1, WALL + 300.0, 3),
                                            known("bob-docs", 1, 1, WALL + 300.0, 2)])
    src, clock = source(grange)
    src.poll_api()
    clock.tick(5)
    grange.set_leads([])
    grange.mesh["lead_agents"] = [known("alice-web", 2), removed("bob-docs", 2)]
    src.poll_api()
    snap = src.snapshot()
    assert [(c.lead, c.kind, c.agents, c.note) for c in snap.news] == [
        ("alice-web", "off", 3, "its key was replaced"), ("bob-docs", "off", 2, "its key was removed")]
    assert [la.name for la in snap.leads] == ["alice-web"], "and of the two only the one with a key is listed"


def test_why_a_statement_went_waits_for_the_mesh_to_show_the_entry_that_was_taken(grange):
    """The mesh in hand may be of a moment before the grange took the newer entry. Until one
    shows it, the statement is told to have gone to another key; a removal that was already in
    hand is told at once."""
    grange.set_leads([lead("bob-docs", 2), lead("carol-api", 1), lead("dave-ci", 4)])
    grange.mesh = mesh("djp3", lead_agents=[known("bob-docs", 1, 1, WALL + 300.0, 2),
                                            known("carol-api", 1, 1, WALL + 300.0, 1), removed("dave-ci", 2)])
    src, clock = source(grange)
    src.poll_api()
    assert [la.name for la in src.snapshot().leads] == ["bob-docs", "carol-api", "dave-ci"], \
        "dave-ci is on the board: the removal has not dropped its statement there yet"

    def off() -> list:
        return [(c.lead, c.note) for c in src.snapshot().news if c.kind == "off"]

    clock.tick(5)
    grange.set_leads([])                                 # the mesh still lists the entries of a moment ago
    src.poll_api()
    assert off() == [("bob-docs", "its key was replaced"), ("carol-api", "its key was replaced"),
                     ("dave-ci", "its key was removed")]
    clock.tick(1)
    grange.mesh["lead_agents"] = [removed("bob-docs", 2), known("carol-api", 2), removed("dave-ci", 2)]
    src.poll_api()
    assert off() == [("bob-docs", "its key was removed"), ("carol-api", "its key was replaced"),
                     ("dave-ci", "its key was removed")]
    assert [la.name for la in src.snapshot().leads] == ["carol-api"]
    clock.tick(30)                                       # and carol-api's is removed long after: another matter
    grange.mesh["lead_agents"] = [removed("bob-docs", 2), removed("carol-api", 3), removed("dave-ci", 2)]
    src.poll_api()
    assert off()[1] == ("carol-api", "its key was replaced") and src.snapshot().leads == []


def test_why_a_statement_went_in_a_group_that_is_not_shown_waits_for_that_groups_mesh(grange):
    """Only the mesh of the group shown is read. A statement that goes before its time in
    another group waits for that group's own mesh to say which entry took its key's place,
    and that mesh is read when the group is next shown: however long after."""
    two_groups(grange)
    src, clock = source(grange)
    src.poll_api()
    clock.tick(5)
    grange.set_leads([], group="staging")                # bob-docs's key is removed, with default shown
    grange.mesh["staging"]["lead_agents"] = [removed("bob-docs", 2), known("carol-api")]
    src.poll_api()
    clock.tick(15)
    src.poll_api()                                       # rounds of default go by, and say nothing of staging
    assert grange.asked_mesh() == ["default"] * 3
    src.choose("staging")
    assert src.poll_group()
    snap = src.snapshot()
    assert [(c.lead, c.kind, c.note) for c in snap.news] == [("bob-docs", "off", "its key was removed")]
    assert [la.name for la in snap.leads] == ["carol-api"]


def test_a_removal_older_than_a_statements_key_is_not_why_the_statement_went(grange):
    """The mesh in hand may be older than the board. A lead agent whose key was removed is
    given another, signs, and that key is replaced in turn, all before a mesh shows any of
    it: the removal in hand is of an older serial than the key the statement was signed
    with, and is not what dropped it. What did is asked of the next mesh, as ever."""
    grange.mesh = mesh("djp3", lead_agents=[removed("bob-docs", 2), removed("carol-api", 2)])
    src, clock = source(grange)
    src.poll_api()
    clock.tick(5)
    grange.set_leads([lead("bob-docs", 1, key_serial=3), lead("carol-api", 1, key_serial=3)])
    src.poll_api()                                       # each has key 3, and the mesh still says removed
    clock.tick(5)
    grange.set_leads([])                                 # and each statement goes before its time
    src.poll_api()

    def off() -> list:
        return [(c.lead, c.note) for c in src.snapshot().news if c.kind == "off"]

    assert off() == [("bob-docs", "its key was replaced"), ("carol-api", "its key was replaced")]
    clock.tick(1)                                        # the mesh catches up: key 4 for one, a removal for the other
    grange.mesh["lead_agents"] = [known("bob-docs", 4), removed("carol-api", 4)]
    src.poll_api()
    assert off() == [("bob-docs", "its key was replaced"), ("carol-api", "its key was removed")]
    assert [la.name for la in src.snapshot().leads] == ["bob-docs"]


def test_a_mesh_read_long_after_a_statement_went_says_why_only_where_nothing_came_between(grange):
    """The mesh shows a lead agent's newest entry. Read more than ten seconds after a statement
    went, that may be a removal of the key that had replaced the statement's: another matter,
    and nothing told is changed. A removal whose serial is the next after the statement's
    key's took that key's place itself, whenever it is read."""
    grange.set_leads([lead("bob-docs", 2), lead("carol-api", 1)])
    whole = mesh("djp3", lead_agents=[known("bob-docs", 1, 1, WALL + 300.0, 2),
                                      known("carol-api", 1, 1, WALL + 300.0, 1)])
    grange.mesh = whole
    src, clock = source(grange)
    src.poll_api()
    clock.tick(5)
    grange.set_leads([])                                 # both go, and the mesh route answers nothing
    grange.mesh = None
    src.poll_api()

    def off() -> list:
        return [(c.lead, c.note) for c in src.snapshot().news if c.kind == "off"]

    assert off() == [("bob-docs", "its key was replaced"), ("carol-api", "its key was replaced")]
    clock.tick(61)                                       # until it is asked again, a minute later: by then
    whole["lead_agents"] = [removed("bob-docs", 3), removed("carol-api", 2)]     # bob-docs's key 2 is removed too
    grange.mesh = whole
    src.poll_api()
    assert src.snapshot().has_mesh and src.snapshot().leads == []
    assert off() == [("bob-docs", "its key was replaced"), ("carol-api", "its key was removed")]


def test_nothing_waits_for_the_mesh_of_a_group_the_grange_no_longer_carries(grange):
    two_groups(grange)
    src, clock = source(grange)
    src.poll_api()
    clock.tick(5)
    grange.set_leads([], group="staging")
    src.poll_api()
    assert list(src._cut_short) == [("staging", "bob-docs")]
    grange.carry("default")                              # staging is taken out of its .env
    grange.set_leads([lead("alice-web", 2)])
    src.poll_api()
    assert src.snapshot().me.groups == ("default",) and not src._cut_short


def test_a_lead_agent_that_expired_before_its_key_was_removed_expired(grange):
    """What is said of why it went is why its statement went. A removal that comes later takes
    it off the list of lead agents and changes nothing that was told."""
    grange.set_leads([lead("bob-docs", 2, expires=WALL + 60.0)])
    grange.mesh = mesh("djp3", lead_agents=[known("bob-docs", 1, 1, WALL + 60.0, 2)])
    src, clock = source(grange)
    src.poll_api()
    clock.tick(61)
    grange.set_leads([])
    grange.mesh["lead_agents"] = [known("bob-docs", 1, 1)]
    src.poll_api()
    assert [la.name for la in src.snapshot().leads] == ["bob-docs"]
    clock.tick(2)
    grange.mesh["lead_agents"] = [removed("bob-docs", 2)]
    src.poll_api()
    snap = src.snapshot()
    assert snap.leads == [] and [(c.lead, c.kind, c.note) for c in snap.news] == [
        ("bob-docs", "off", "its statement expired")]


def test_the_digest_of_the_message_shown_lists_nobody_whose_key_was_removed(grange):
    """A grange's digest lists a removed lead agent too: the removal is its newest entry. The
    message is shown without it, and says how many it is without. An entry with a higher
    serial than the removal the mesh told of is a key given since, and stays."""
    grange.set_leads([lead("alice-web", [("docs", "idle")])])
    grange.mesh = mesh("djp3", lead_agents=[known("alice-web", 1, 1, WALL + 300.0, 1), removed("bob-docs", 2),
                                            known("carol-api"), removed("dave-ci", 5)])
    grange.gossip = {"alice-web": message("djp3", "alice-web", [("docs", "idle")],
                                          digest={"bob-docs": [2, 0], "carol-api": [1, 0], "dave-ci": [6, 0]})}
    src, _ = source(grange)
    src.poll_api()
    src.watch("alice-web")
    assert src.poll_gossip()
    raw = src.snapshot().raw
    assert sorted(json.loads(raw.text)["group"]["lead_agent_digest"]) == ["alice-web", "carol-api", "dave-ci"]
    assert raw.left_out == 1 and "bob-docs" not in raw.text
    grange.mesh["lead_agents"] = [known("alice-web", 1, 1, WALL + 300.0, 1), known("bob-docs", 3)]
    src.poll_api()
    grange.gossip["alice-web"]["group"]["lead_agent_digest"]["bob-docs"] = [3, 0]
    assert src.poll_gossip()
    raw = src.snapshot().raw
    assert raw.left_out == 0 and '   "bob-docs": [3, 0],' in raw.text.splitlines(), "it has a key again"


def test_the_answers_given_for_a_removed_key_are_read(grange):
    """What the agent-grange session said a grange of release 1.3.0 answers once bob-docs's key
    is removed (tests/answers): his row in /v1/mesh has null for `public_key_hash`."""
    grange.set_leads([lead("alice-web", 3, statement_serial=15)])
    grange.mesh, grange.tailnet = answer("mesh-1.3-key-removed.json"), answer("tailnet-with-pings.json")
    grange.gossip = {"alice-web": message("djp3", "alice-web", [("docs", "idle")], statement_serial=15,
                                          digest=answer("gossip-1.3-key-removed.json")["group"]["lead_agent_digest"])}
    src, _ = source(grange)
    assert src.poll_api() and src.poll_tailnet()
    snap = src.snapshot()
    assert snap.has_mesh and snap.me.proto == 5 and snap.note == ""
    (alice,) = snap.leads
    assert (alice.name, alice.key_serial, alice.statement_serial, alice.count) == ("alice-web", 1, 15, 3)
    src.watch("alice-web")
    assert src.poll_gossip()
    raw = src.snapshot().raw
    assert json.loads(raw.text)["group"]["lead_agent_digest"] == {"alice-web": [1, 15]} and raw.left_out == 1


def test_what_a_statement_has_left_is_measured_against_what_it_had_when_first_seen(grange):
    """The board gives the one time, when the statement expires. How long that was from its
    signing is not said, so it is learned: a lead agent signs again long before its statement
    expires, and the second one seen is seen whole."""
    grange.set_leads([lead("alice-web", 1, expires=WALL + 100.0)])       # signed a while ago: 100 s of it are left
    src, clock = source(grange)
    src.poll_api()
    alice = src.snapshot().leads[0]
    assert (alice.left, alice.term) == (pytest.approx(100), pytest.approx(100)), "all that is known: it had this much"
    clock.tick(40)
    src.poll_api()
    alice = src.snapshot().leads[0]
    assert (alice.left, alice.term) == (pytest.approx(60), pytest.approx(100)), "read again, it is the same statement"

    grange.refresh("alice-web", statement_serial=2, expires_at=at(340))  # signed again, for five minutes
    src.poll_api()
    clock.tick(100)
    src.poll_api()
    alice = src.snapshot().leads[0]
    assert (alice.left, alice.term) == (pytest.approx(200), pytest.approx(300)), "its whole term"

    grange.refresh("alice-web", key_serial=2, statement_serial=1, expires_at=at(200))    # a new key, and a minute
    src.poll_api()
    alice = src.snapshot().leads[0]
    assert (alice.key_serial, alice.left, alice.term) == (2, pytest.approx(60), pytest.approx(60))


def test_what_a_statement_has_left_is_held_against_the_time_of_day_on_this_mac(grange):
    """`expires_at` is a time of day, signed on another machine (R4.20). The clock the ages are
    counted on says how long ago a thing was read, and not what time it is: it stands still
    while the Mac sleeps."""
    grange.set_leads([lead("alice-web", 1, expires=WALL + 300.0)])
    src, clock = source(grange)
    src.poll_api()
    clock.wall.tick(120)                                 # the lid was shut for two minutes
    alice = src.snapshot().leads[0]
    assert (alice.left, alice.term) == (pytest.approx(180), pytest.approx(300)), "two minutes nearer its time"
    FakeClock.tick(clock, 500)                           # and no age counted here, however long, takes from it
    assert src.snapshot().leads[0].left == pytest.approx(180)
    clock.wall.tick(-170)                                # this Mac's clock is set back: more is left than it ever had
    alice = src.snapshot().leads[0]
    assert (alice.left, alice.term) == (pytest.approx(350), pytest.approx(350)), "never more than it is held against"
    src.poll_api()
    clock.tick(50)
    alice = src.snapshot().leads[0]
    assert (alice.left, alice.term) == (pytest.approx(300), pytest.approx(350))


def test_what_a_statement_has_left_is_never_less_than_nothing(grange):
    """A grange drops a statement within a second of its time (R4.20), by a clock that may be a
    little behind this Mac's (R4.21). Until it does, the statement is on the board."""
    grange.set_leads([lead("alice-web", 1, expires=WALL + 10.0), lead("bob-docs", 1, expires=WALL - 2.0)])
    src, clock = source(grange)
    src.poll_api()
    bob = src.snapshot().leads[1]
    assert (bob.left, bob.term) == (0.0, 0.0) and bob.held, "first seen past its time: nothing left, of nothing"
    clock.tick(12)
    src.poll_api()
    alice = src.snapshot().leads[0]
    assert alice.left == 0.0 and alice.term == pytest.approx(10) and alice.held


def test_a_lead_agent_or_an_agent_listed_with_something_missing_does_not_break_the_reading(grange):
    grange.picture["groups"][0]["lead_agents"] = [
        {**lead("alice-web"), "agents": [{"github_account": "alice"}, {"agent_name": 7, "state": None}, "junk"]},
        {"lead_agent": "bob-docs", "expires_at": "soon"}, {"key_serial": 1}, "junk"]
    src, _ = source(grange)
    assert src.poll_api()
    alice, bob = src.snapshot().leads
    assert [(a.name, a.state, a.account) for a in alice.agents] == [("?", "?", "alice"), ("7", "?", "")]
    assert (bob.name, bob.key_serial, bob.left, bob.term, bob.count) == ("bob-docs", None, None, None, 0), \
        "on the board, and when its statement expires is not known"


# ---- what it works out from one answer of the mesh to the next: who came, and who went ---------------
def test_a_grange_that_goes_off_the_list_left_or_expired_as_the_grange_says(grange):
    """The entry held for it is gone, and the forget map says why (R5.24)."""
    grange.mesh = mesh("djp3", [peer("alice", 6, seen=3.0), peer("bob", 7, seen=5.0)])
    src, clock = source(grange)
    src.poll_api()
    assert src.snapshot().events == []                   # the first answer is where it starts, not news
    clock.tick(56)
    grange.mesh["peers"][1] = peer("bob", 7, failed=True, role="outside")        # bob, silent a minute (R6.4)
    grange.mesh["forgotten"] = [forgot("bob", "expired", 0.4)]
    src.poll_api()
    snap = src.snapshot()
    bob = by_name(snap)["bob"]
    assert bob.report is None and bob.gone.kind == "expired" and bob.gone.age == pytest.approx(0.4)
    assert bob.gone.forget_left == pytest.approx(599.6)
    assert [(e.kind, e.peer, e.ok, e.note) for e in snap.events] == [("expire", "bob", False, "no report for 60 s")]

    clock.tick(2)
    grange.mesh["peers"][0] = peer("alice", 6)           # alice said she was leaving (R6.5)
    grange.mesh["forgotten"] = [forgot("alice", "left", 0.1), forgot("bob", "expired", 2.4)]
    src.poll_api()
    snap = src.snapshot()
    assert by_name(snap)["alice"].gone.kind == "left" and by_name(snap)["bob"].gone.age == pytest.approx(2.4)
    assert kinds(snap) == [("expire", "bob"), ("leave", "alice")]
    assert (snap.events[1].ok, snap.events[1].note) == (False, "it said it was leaving")
    src.poll_api()
    assert len(src.snapshot().events) == 2, "told once"


def test_a_grange_that_starts_again_while_still_on_the_list_is_told_once(grange):
    """A crash and a quick start: the new entry takes the old one's place, and the id is never
    off the list (R6.7). The grange says the entry came by a restart, and its incarnation is
    another one than before."""
    grange.mesh = mesh("djp3", [peer("alice", 6, seen=3.0, incarnation=1000), peer("bob", 7, seen=5.0, incarnation=2000)])
    src, clock = source(grange)
    src.poll_api()
    clock.tick(30)
    grange.mesh["peers"][1] = peer("bob", 7, seen=0.2, incarnation=2500, admitted="restart", held_for=0.2)
    src.poll_api()
    snap = src.snapshot()
    assert [(e.kind, e.peer, e.ok, e.note) for e in snap.events] == [("restart", "bob", True, "it restarted")]
    assert (by_name(snap)["bob"].back_kind, by_name(snap)["bob"].report.incarnation) == ("restart", 2500)
    clock.tick(3)
    grange.mesh["peers"][1] = peer("bob", 7, seen=1.0, incarnation=2500, admitted="restart", held_for=3.2)
    src.poll_api()
    assert len(src.snapshot().events) == 1, "the same life read again is no second restart"


def test_a_grange_that_goes_with_its_address_is_gone_and_is_not_said_to_have_expired(grange):
    """Its device is no longer listed, so the address is no longer discovered and nothing is
    held under it. The forget map does not name it: whether it left or expired is not said."""
    grange.mesh = mesh("djp3", [peer("alice", 6, seen=3.0), peer("bob", 7, seen=5.0)])
    src, clock = source(grange)
    src.poll_api()
    clock.tick(40)
    del grange.mesh["peers"][1]
    grange.mesh["forgotten"] = ["not an entry", forgot("carol", "expired", 500.0)]     # nor does a bad one break it
    src.poll_api()
    snap = src.snapshot()
    assert [(e.kind, e.peer, e.ok, e.note) for e in snap.events] == [("gone", "bob", False, "its device is no longer listed")]
    assert "bob" not in by_name(snap) and by_name(snap)["carol"].gone.kind == "expired"


def test_a_mesh_that_names_no_group_is_not_taken_for_the_one_shown(grange):
    """Every answer of a 1.2.0 grange says which group it is of. One that does not is not read
    as if it were of the group shown."""
    body = mesh("djp3", [peer("alice", 6, seen=3.0)])
    del body["group"]
    grange.mesh = {"default": body}
    src, _ = source(grange)
    src.poll_api()
    snap = src.snapshot()
    assert not snap.has_mesh and snap.peers == [] and snap.me.group == "default"
    assert snap.mesh_unread, "it answered, and what it said is not read: not a route that is silent"


def test_a_grange_that_comes_onto_the_list_came_as_the_grange_admitted_it(grange):
    """`admitted` (R5.23): `first` when nothing was remembered for the id, `restart` when a greater
    incarnation came, `readmit` when the one remembered was heard from again."""
    grange.mesh = mesh("djp3", [peer("alice", 6, seen=1.0), peer("bob", 7), peer("carol", 8), peer("frank", 9)])
    src, clock = source(grange)
    src.poll_api()
    clock.tick(10)
    grange.mesh["peers"][1:] = [peer("bob", 7, seen=0.2, held_for=0.2, admitted="first"),
                                peer("carol", 8, seen=0.2, held_for=0.2, admitted="restart"),
                                peer("frank", 9, seen=0.2, held_for=0.2, admitted="readmit")]
    src.poll_api()
    snap = src.snapshot()
    assert [(e.kind, e.peer, e.ok, e.note) for e in snap.events] == [
        ("join", "bob", True, "its first report"), ("restart", "carol", True, "it restarted"),
        ("readmit", "frank", True, "heard from again")]
    peers = by_name(snap)
    assert [peers[name].back_kind for name in ("alice", "bob", "carol", "frank")] == ["", "join", "restart", "readmit"]
    assert peers["alice"].report.held_for == pytest.approx(900.0), "held a quarter of an hour: not lately"
    clock.tick(30)
    assert by_name(src.snapshot())["carol"].back_age == pytest.approx(30.2)
    clock.tick(31)                                       # a minute on, it is no longer "lately"
    assert by_name(src.snapshot())["carol"].back_kind == ""


def test_an_entry_held_all_along_whose_address_is_bound_only_now_is_no_join(grange):
    """GET /v1/mesh shows an entry under an address bound to its grange, and an address is bound by
    an exchange (R6.19): with a grange that is no neighbour, that may be half a minute after its
    entry came by another's gossip. The grange says how long it has held the entry, and that is
    since before this source was watching."""
    grange.mesh = mesh("djp3", [peer("alice", 6, seen=1.0), mesh_peer("100.64.0.7:7789")])
    src, clock = source(grange)
    src.poll_api()
    clock.tick(30)
    grange.mesh["peers"][1] = peer("bob", 7, seen=2.0, held_for=634.0)
    src.poll_api()
    snap = src.snapshot()
    assert snap.events == [] and by_name(snap)["bob"].report.held_for == pytest.approx(634.0)


def test_after_this_grange_restarts_those_bound_later_did_not_join(grange):
    """Its first repair refills the list within the seconds a restart is given, and the addresses
    of those it does not gossip with directly are bound well after. Each entry was admitted as
    the list refilled, so nobody joined. One admitted later did."""
    grange.mesh = mesh("djp3", [peer("alice", 6, seen=1.0), peer("bob", 7, seen=1.0), peer("carol", 8, seen=1.0)])
    src, clock = source(grange)
    src.poll_api()
    src._lost()
    clock.tick(20)
    grange.restart(2000)
    grange.mesh["peers"] = [peer("alice", 6, seen=0.1, held_for=0.1), mesh_peer("100.64.0.7:7789"),
                            mesh_peer("100.64.0.8:7789"), mesh_peer("100.64.0.9:7789")]
    src.poll_api()
    clock.tick(9)
    grange.mesh["peers"][1] = peer("bob", 7, seen=0.3, held_for=9.4)
    src.poll_api()
    clock.tick(21)
    grange.mesh["peers"][2] = peer("carol", 8, seen=0.3, held_for=29.8)
    src.poll_api()
    assert kinds(src.snapshot()) == [("restart", "djp3")], "bob and carol were on the list within a second of it"
    clock.tick(30)
    grange.mesh["peers"][3] = peer("frank", 9, seen=0.3, held_for=12.0)      # admitted 48 s after the restart
    src.poll_api()
    snap = src.snapshot()
    assert kinds(snap) == [("restart", "djp3"), ("join", "frank")]
    assert snap.events[1].age == pytest.approx(12.0), "told as of when his entry was admitted, not when he was bound"


def test_a_grange_whose_device_changes_address_neither_went_nor_joined(grange):
    """Her device registers again and gets another address. The old one is no longer discovered,
    so she is off the list until an exchange binds the new one. Her entry was held all the
    while, as the grange says when she is listed again: she did not go, and she did not join."""
    grange.mesh = mesh("djp3", [peer("alice", 6, seen=1.0, held_for=600.0), peer("bob", 7, seen=1.0)])
    src, clock = source(grange)
    src.poll_api()
    clock.tick(10)
    grange.mesh["peers"][0] = mesh_peer("100.64.0.16:7789")
    src.poll_api()
    assert kinds(src.snapshot()) == [("gone", "alice")], "all that is known then: her device is no longer listed"
    clock.tick(24)
    grange.mesh["peers"][0] = peer("alice", 16, seen=1.0, held_for=634.0)
    src.poll_api()
    snap = src.snapshot()
    assert snap.events == [] and by_name(snap)["alice"].address == "100.64.0.16:7789"


def test_a_grange_that_went_and_came_back_as_another_life_is_told_both(grange):
    """Her device is gone from the tailnet, and the grange on the one that takes its place has
    started since: its entry was admitted after she went."""
    grange.mesh = mesh("djp3", [peer("alice", 6, seen=1.0, held_for=600.0)])
    src, clock = source(grange)
    src.poll_api()
    clock.tick(10)
    grange.mesh["peers"] = []
    src.poll_api()
    clock.tick(24)
    grange.mesh["peers"] = [peer("alice", 16, seen=1.0, incarnation=2500, admitted="restart", held_for=3.0)]
    src.poll_api()
    assert kinds(src.snapshot()) == [("gone", "alice"), ("restart", "alice")]


def test_a_join_is_told_once_and_in_its_place_however_late_its_address_is_bound(grange):
    """Carol's entry came by gossip 35 s before an exchange bound her address; bob's came between
    the two answers. Events are oldest first. And when carol's device then changes address, the
    entry listed again is the one already told."""
    grange.mesh = mesh("djp3", [peer("alice", 6, seen=1.0), mesh_peer("100.64.0.8:7789")])
    src, clock = source(grange)
    src.poll_api()
    clock.tick(10)
    grange.mesh["peers"].append(peer("bob", 7, seen=0.2, held_for=0.2))
    src.poll_api()
    clock.tick(30)
    grange.mesh["peers"][1] = peer("carol", 8, seen=0.4, held_for=35.0)
    src.poll_api()
    snap = src.snapshot()
    assert [(e.kind, e.peer, round(e.age, 1)) for e in snap.events] == [("join", "carol", 35.0), ("join", "bob", 30.2)]
    clock.tick(10)
    grange.mesh["peers"][1] = mesh_peer("100.64.0.18:7789")
    src.poll_api()
    clock.tick(5)
    grange.mesh["peers"][1] = peer("carol", 18, seen=0.4, held_for=50.0)
    src.poll_api()
    assert kinds(src.snapshot()) == [("join", "carol"), ("join", "bob")], "neither gone, nor joined a second time"


def test_an_entry_that_does_not_say_how_long_it_was_held_is_told_as_it_appears(grange):
    grange.mesh = mesh("djp3", [peer("alice", 6, seen=1.0)])
    src, clock = source(grange)
    src.poll_api()
    clock.tick(10)
    bob = peer("bob", 7, seen=0.2)
    del bob["entry"]["held_for_s"]
    grange.mesh["peers"].append(bob)
    src.poll_api()
    snap = src.snapshot()
    assert kinds(snap) == [("join", "bob")] and snap.events[0].age == pytest.approx(0.0)


def test_events_are_kept_five_minutes_and_a_grange_that_went_for_as_long_as_the_grange_remembers_it(grange):
    grange.mesh = mesh("djp3", [peer("alice", 6, seen=1.0)])
    src, clock = source(grange)
    src.poll_api()
    grange.mesh["peers"] = []                            # her device is off the tailnet as well
    grange.mesh["forgotten"] = [forgot("alice", "left", 0.0)]
    src.poll_api()
    clock.tick(299)
    assert kinds(src.snapshot()) == [("leave", "alice")]
    clock.tick(2)
    snap = src.snapshot()
    alice = by_name(snap)["alice"]
    assert snap.events == [] and alice.key == "alice" and alice.address == "" and alice.bound is None
    assert alice.gone.age == pytest.approx(301) and alice.gone.forget_left == pytest.approx(299)
    clock.tick(FORGET_S)
    assert by_name(src.snapshot())["alice"].gone.forget_left == 0.0, "never less than nothing"
    grange.mesh["forgotten"] = []                        # the grange's forget map has let her go (R6.6)
    src.poll_api()
    assert src.snapshot().peers == []


def test_a_forgotten_grange_whose_address_is_still_discovered_keeps_its_column(grange):
    """A closed laptop: headscale still lists the device, so the address is still a peer, bound
    to him, with no entry. He is one column, at his address, and not a second one by his id."""
    grange.mesh = mesh("djp3", [peer("frank", 9, hint=False, failed=True, role="outside")])
    grange.mesh["forgotten"] = [forgot("frank", "expired", 30.2)]
    devices(grange, dev("frank", 9, online=False, active=False))
    src, clock = source(grange)
    src.poll_api(), src.poll_tailnet()
    clock.tick(2)
    snap = src.snapshot()
    assert len(snap.peers) == 1
    frank = snap.peers[0]
    assert frank.key == frank.address == "100.64.0.9:7789" and frank.bound and frank.report is None
    assert frank.gone.kind == "expired" and frank.gone.age == pytest.approx(32.2)
    assert frank.gone.forget_left == pytest.approx(567.8) and frank.tailnet.online is False
    grange.mesh["peers"][0] = peer("frank", 9, seen=0.1, held_for=0.1, admitted="readmit")       # the lid is opened
    src.poll_api()
    frank = src.snapshot().peers[0]
    assert frank.report is not None and frank.gone is None and frank.back_kind == "readmit"


def test_changing_the_group_shown_is_not_every_grange_of_it_coming_and_going(grange):
    two_groups(grange)
    src, clock = source(grange)
    src.poll_api()
    src.choose("staging")
    src.poll_api()
    assert src.snapshot().events == [], "bob did not join, and alice did not leave: it is another list"
    clock.tick(10)
    grange.mesh["staging"]["peers"].append(peer("carol", 8, seen=0.3, held_for=0.3))
    src.poll_api()
    assert kinds(src.snapshot()) == [("join", "carol")], "within a group, it is news as ever"
    src.choose("default")
    src.poll_api()
    assert kinds(src.snapshot()) == [("join", "carol")]


# ---- whether a grange carries the group, and what this grange says of itself -------------------------
def test_whether_a_teammates_grange_carries_the_group_is_as_this_grange_knows_it(grange):
    """True once an exchange about the group with it went well, False once it has said it does
    not, and not known until either (R5.21)."""
    grange.mesh = mesh("djp3", [peer("alice", 6, seen=1.0), peer("bob", 7, carries=False, role="outside"),
                                mesh_peer("100.64.0.8:7789", carries=None), peer("frank", 9, carries="yes")])
    src, _ = source(grange)
    src.poll_api()
    peers = by_name(src.snapshot())
    assert [peers[name].carries for name in ("alice", "bob", "100.64.0.8:7789", "frank")] == [True, False, None, None]
    assert peers["alice"].report is not None and peers["bob"].report is None, "no entry is held for one that does not"


def test_a_grange_that_no_statement_was_put_to_has_no_age_for_the_last_one(grange):
    grange.mesh = mesh("djp3", local_api={"long_polls": 0, "statements_put": 0, "last_put_age_s": None})
    src, _ = source(grange)
    src.poll_api()
    me = src.snapshot().me
    assert (me.statements_put, me.last_put_age, me.longpolls) == (0, None, 0)
    assert (me.proto, me.counter) == (5, 418)


def test_the_last_good_exchange_is_that_of_the_group_shown(grange):
    """/health counts an exchange about any group (R5.14). A group that no other grange carries
    has had none, however well another of this grange's groups is doing."""
    grange.health["last_gossip_age_s"] = 0.5
    grange.mesh = mesh("djp3")
    grange.mesh["gossip"]["last_ok_age_s"] = None
    src, _ = source(grange)
    src.poll_api()
    assert src.snapshot().me.last_gossip_age is None, "never, for this group"
    grange.mesh["gossip"]["last_ok_age_s"] = 42.0
    src.poll_api()
    assert src.snapshot().me.last_gossip_age == pytest.approx(42.0)


# ---- a grange this viewer does not read ---------------------------------------------------------------
def test_a_grange_that_speaks_another_protocol_is_said_to_in_one_line(grange):
    grange.mesh = mesh("djp3", proto=6)
    src, _ = source(grange)
    src.poll_api()
    snap = src.snapshot()
    assert snap.me.proto == 6
    assert snap.note == "this grange speaks protocol 6; this viewer reads protocol 5 (agent-grange 1.5.0)"
    grange.mesh["proto"] = 5
    src.poll_api()
    assert src.snapshot().note == ""


def test_a_board_that_is_not_by_group_is_said_to_be_in_one_line_and_nobody_is_read_from_it(grange):
    """Up to release 1.1.0 a board listed granges, each with its agents. No such shape is read."""
    grange.picture = {"cursor": 5, "grange": "djp3", "incarnation": 1000, "granges": [
        {"grange": "djp3", "seen_age_s": 0.0, "farm_age_s": 5.0, "farm_stale": False,
         "agents": [{"owner": "djp3", "name": "pr-7 docs", "state": "busy"}]},
        {"grange": "alice", "seen_age_s": 2.0, "farm_age_s": 8.0, "farm_stale": False, "agents": []}]}
    devices(grange, dev("alice", 6))
    src, clock = source(grange)
    assert src.poll_api() and src.poll_tailnet()
    snap = src.snapshot()
    assert snap.note == "this grange's board is not by group; this viewer reads protocol 5 (agent-grange 1.5.0)"
    assert snap.leads == [] and snap.news == [] and snap.watched is None and (snap.me.group, snap.me.groups) == ("", ())
    assert news.unknown(snap) == "not known: your grange's board lists no group", "so no view says nobody is there"
    assert not snap.has_mesh and not snap.mesh_unread, "404: that route has not answered"
    alice = by_name(snap)["alice"]
    assert len(snap.peers) == 1 and alice.report is None and alice.tailnet is not None, "her device, and no record"
    assert grange.asked_mesh() == [None], "no group is known to ask about"

    grange.mesh = {"grange": "djp3", "address": "100.64.0.5:7789", "group": "default", "proto": 2, "rev": 14,
                   "counter": 912, "peers": [], "forgotten": [], "refusals": []}
    clock.tick(61)
    src.poll_api()
    snap = src.snapshot()
    assert snap.note == "this grange speaks protocol 2; this viewer reads protocol 5 (agent-grange 1.5.0)"
    assert snap.leads == []
    assert not snap.has_mesh and snap.mesh_unread, "it answered: the protocol is read from that answer, and no more"


# ---- nothing answers, the image is stale, the grange restarts --------------------------------------
def test_nothing_answering_freezes_the_last_picture(grange):
    """The port is the sidecar's to publish, so a sidecar that stops takes the grange's whole
    API with it, what it said of the tailnet included. What was last read stays, and stops."""
    grange.set_leads([lead("alice-web", 2, expires=WALL + 300.0)])
    grange.mesh = mesh("djp3", [peer("alice", 6, seen=2.0)])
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
    assert alice.report.seen_age == pytest.approx(6.0)   # 2 s, plus the 4 s before it went: then it stops
    assert alice.report.held_for == pytest.approx(904.0)
    assert snap.me.last_put_age == pytest.approx(11.0) and snap.me.last_gossip_age == pytest.approx(4.3)
    assert alice.tailnet.stale and alice.tailnet.path == "direct", "last known: nobody to ask"
    assert alice.tailnet.handshake_age == pytest.approx(14.0), "and its ages stopped with the rest"
    assert snap.sidecar.since == pytest.approx(604.0)
    assert snap.sidecar.stale and snap.sidecar.state == "ok", "what your own sidecar was, when last heard of"
    assert snap.leads[0].left == pytest.approx(296.0) and snap.leads[0].count == 2, \
        "nor does a statement run out while nobody says it still stands"
    assert snap.watched == pytest.approx(4.0)


def test_a_grange_never_reached_says_so():
    src = a_source(closed_port(), agents_wait=0, clock=(clock := FakeClock()))
    src.api.timeout = 0.5
    assert src.poll_api() is False and src.poll_tailnet() is False and src.poll_ping() is False
    clock.tick(5)
    snap = src.snapshot()
    assert not snap.reachable and not snap.ever_reached and snap.unreachable_for == pytest.approx(5)
    assert snap.peers == [] and snap.leads == [] and snap.me.gid == "" and snap.me.groups == ()
    assert not snap.has_tailnet and not snap.has_mesh and snap.sidecar.state == "unknown"


def test_a_stale_image_stops_the_grange_and_nothing_it_said_is_handed_on(grange):
    """The tag moved: every route answers 503 and the grange gossips with nobody (R5.16).
    Nothing keeps up what it said before, so none of it is in the Snapshot. Nor is anything
    of its sidecar: GET /v1/tailnet answers 503 with the rest (R5.19)."""
    grange.set_leads([lead("alice-web", 3), lead("bob-docs", 1)])
    grange.health.update(peers_discovered=2, peers_live=2, last_gossip_age_s=0.5)
    devices(grange, dev("alice", 6, cur_addr="192.168.1.26:41641", handshake=40.0))
    src, clock = source(grange)
    assert src.poll_api() and src.poll_tailnet()
    before = src.snapshot()
    assert not before.refusing and len(before.leads) == 2 and before.watched is not None
    assert before.has_tailnet and by_name(before)["alice"].tailnet.path == "direct"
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
    assert me.last_gossip_age is None and me.cursor == 0 and (me.group, me.groups) == ("", ())
    assert me.peers_live is None and me.peers_discovered is None
    assert snap.peers == [], "nothing says who is there now, not even the sidecar"
    assert not snap.has_tailnet and snap.sidecar.state == "unknown" and snap.sidecar.path_bytes == {}
    assert ("refused", 503) in [(e.kind, e.status) for e in snap.events]
    assert snap.leads == [] and snap.news == [] and snap.watched is None, "nor any lead agent, nor any agent"
    clock.tick(50)
    assert src.snapshot().me.stale_for == pytest.approx(60.0)
    grange.stale = None                                  # make update
    src.poll_api()
    assert src.poll_tailnet(), "asked again the moment it runs, not a minute later"
    snap = src.snapshot()
    assert not snap.refusing and snap.me.stale_for is None
    assert [(la.name, la.count) for la in snap.leads] == [("alice-web", 3), ("bob-docs", 1)]
    assert snap.has_tailnet and by_name(snap)["alice"].tailnet.path == "direct"


def test_a_stale_image_met_with_nothing_but_the_board_leaves_only_that_it_is_stale(grange):
    grange.set_leads([lead("alice-web", 2)])
    src, clock = source(grange)
    src.poll_api()
    grange.stale = STALE_BODY
    src.poll_api()
    clock.tick(4)
    snap = src.snapshot()
    assert snap.refusing and snap.peers == [] and snap.leads == [] and not snap.has_tailnet
    assert snap.me.image_stale and snap.me.stale_for == pytest.approx(4.0)


def test_a_grange_first_met_with_a_stale_image_is_refusing_not_waiting(grange):
    grange.stale = STALE_BODY
    src, clock = source(grange)
    assert src.poll_api() is False
    clock.tick(2)
    snap = src.snapshot()
    assert snap.reachable and snap.ever_reached and snap.refusing
    assert snap.me.built == "bf6e87e" and snap.me.stale_for == pytest.approx(2.0) and snap.peers == []


def test_a_restart_is_one_event_not_a_list_of_joins(grange):
    """A grange that has just started holds no entry, and its startup repairs bring it every
    one. Nobody joined, and nobody who is not back yet has left."""
    grange.mesh = mesh("djp3", [peer("alice", 6, seen=1.0), peer("bob", 7, seen=1.0), peer("carol", 8),
                                peer("frank", 9)])
    src, clock = source(grange)
    src.poll_api()
    src._lost()                                          # make down ...
    clock.tick(20)
    grange.restart(2000)                                 # ... make up: cursor from 1 (R5.8)
    grange.mesh["peers"][:2] = [peer("alice", 6, seen=0.1, held_for=0.1), peer("bob", 7)]
    src.poll_api()
    clock.tick(1)
    grange.mesh["peers"][1:3] = [peer("bob", 7, seen=0.2, held_for=0.2), peer("carol", 8, seen=0.2, held_for=0.2)]
    src.poll_api()                                       # its list refilling
    snap = src.snapshot()
    assert snap.reachable and (snap.me.incarnation, snap.me.cursor) == (2000, 1)
    assert [(e.kind, e.peer, e.ok) for e in snap.events] == [("restart", "djp3", True)]
    assert by_name(snap)["bob"].gone is None and by_name(snap)["carol"].report is not None
    clock.tick(10)
    grange.mesh["peers"][3] = peer("frank", 9, seen=0.1, held_for=0.1)
    src.poll_api()
    assert kinds(src.snapshot())[-1] == ("join", "frank")  # later arrivals are news again


def test_a_corrected_incarnation_is_not_a_restart(grange):
    grange.set_leads([lead("alice-web")])
    grange.mesh = mesh("djp3", [peer("alice", 6, seen=1.0)])
    src, _ = source(grange)
    src.poll_api()
    grange.set_leads([lead("alice-web")], incarnation=1001)               # R4.8: the cursor carries on
    src.poll_api()
    snap = src.snapshot()
    assert snap.me.incarnation == 1001 and snap.events == [] and snap.news == []


# ---- the news: one answer of the board compared with the next ---------------------------------------
def test_the_news_is_what_changed_between_two_answers(grange):
    bob = lead("bob-docs", [("pr-9 news", "busy")])
    grange.set_leads([lead("alice-web", [("pr-7 docs", "busy"), ("pr-8 lint", "idle")]), bob])
    src, clock = source(grange)
    src.poll_api()
    snap = src.snapshot()
    assert snap.news == [] and snap.watched == pytest.approx(0), "the first answer is where it starts"
    assert [(a.name, a.state) for a in by_lead(snap)["alice-web"].agents] == [("pr-7 docs", "busy"),
                                                                              ("pr-8 lint", "idle")]

    clock.tick(4)
    alice = lead("alice-web", [("pr-7 docs", "waiting"), ("pr-11 tests", "busy")], statement_serial=2)
    grange.set_leads([alice, bob])
    src.poll_api()
    assert told(src.snapshot()) == [("alice-web", "state", "pr-7 docs", "busy", "waiting"),
                                    ("alice-web", "started", "pr-11 tests", "", "busy"),
                                    ("alice-web", "ended", "pr-8 lint", "idle", "")]
    clock.tick(3)
    grange.set_leads([alice, lead("bob-docs", [("pr-9 news", "waiting")], statement_serial=2)])
    src.poll_api()
    snap = src.snapshot()
    assert told(snap)[-1] == ("bob-docs", "state", "pr-9 news", "busy", "waiting")
    assert [c.age for c in snap.news] == pytest.approx([3, 3, 3, 0]) and snap.watched == pytest.approx(7)
    clock.tick(1)
    grange.refresh("alice-web", statement_serial=3, expires_at=at(308))  # signed again: nothing it said changed
    src.poll_api()
    assert len(src.snapshot().news) == 4
    assert grange.wrote() == []


def test_a_lead_agent_going_off_the_board_takes_its_agents_as_one_piece_of_news(grange):
    """Its statement expired (R4.20), or a newer key for it was taken (R4.14). The board does not
    say which. The time the statement had left does: one that goes with minutes to run did not
    expire."""
    grange.set_leads([lead("alice-web", 3, expires=WALL + 300.0), lead("bob-docs", 2, expires=WALL + 60.0)])
    src, clock = source(grange)
    src.poll_api()
    clock.tick(61)
    grange.set_leads([lead("alice-web", 3, expires=WALL + 300.0)])       # bob-docs stopped signing: it ran out
    src.poll_api()
    clock.tick(2)
    grange.set_leads([])                                                 # with 237 s to run: a new key for alice-web
    src.poll_api()
    clock.tick(10)
    grange.set_leads([lead("alice-web", 1, key_serial=2, expires=WALL + 373.0), lead("carol-api", 4)])
    src.poll_api()
    assert [(c.lead, c.kind, c.agents, c.note) for c in src.snapshot().news] == [
        ("bob-docs", "off", 2, "its statement expired"), ("alice-web", "off", 3, "its key was replaced"),
        ("alice-web", "on", 1, ""), ("carol-api", "on", 4, "")]


def test_a_statement_that_goes_within_seconds_of_its_time_expired(grange):
    """The grange's clock and this computer's are within a few seconds when they are one clock,
    or two that are kept right (R4.21)."""
    grange.set_leads([lead("alice-web", 1, expires=WALL + 104.0), lead("bob-docs", 1, expires=WALL + 106.0)])
    src, clock = source(grange)
    src.poll_api()
    clock.tick(100)
    grange.set_leads([])
    src.poll_api()
    assert [(c.lead, c.note) for c in src.snapshot().news] == [("alice-web", "its statement expired"),
                                                               ("bob-docs", "its key was replaced")]


def test_a_statement_is_held_against_the_granges_clock_where_that_is_another(grange):
    """A grange on another computer drops a statement by its own clock, and stamps each answer
    with it. Here it is 90 s ahead of this computer's: a statement with 300 s left by this
    clock has 210, and one that goes at its time expired, 90 s before this clock says so."""
    grange.set_leads([lead("alice-web", 1, expires=WALL + 300.0), lead("bob-docs", 1, expires=WALL + 100.0)])
    src, clock = source(grange)
    grange.clock = lambda: clock.wall() + 90.0
    src.poll_api()
    leads = by_lead(src.snapshot())
    assert (leads["alice-web"].left, leads["alice-web"].term) == (210.0, 210.0)
    assert (leads["bob-docs"].left, leads["bob-docs"].term) == (10.0, 10.0)
    clock.tick(10)
    grange.set_leads([lead("alice-web", 1, expires=WALL + 300.0)])
    src.poll_api()
    snap = src.snapshot()
    assert [(c.lead, c.note) for c in snap.news] == [("bob-docs", "its statement expired")]
    assert (by_lead(snap)["alice-web"].left, by_lead(snap)["alice-web"].term) == (200.0, 210.0)


def test_a_granges_clock_that_is_behind_gives_a_statement_more_time(grange):
    grange.set_leads([lead("alice-web", 1, expires=WALL + 300.0)])
    src, clock = source(grange)
    grange.clock = lambda: clock.wall() - 45.0
    src.poll_api()
    assert by_lead(src.snapshot())["alice-web"].left == 345.0


def test_clocks_within_a_few_seconds_are_one_clock(grange):
    """Clocks are kept within a few seconds of the true time (R4.21), and the time on an answer
    is in whole seconds and took a moment to come. So a few seconds between the two is no
    difference to act on: a grange on this computer is read as it always was, however slow
    its answer. Nor is an answer with no time on it held against anything but this clock."""
    grange.set_leads([lead("alice-web", 1, expires=WALL + 300.0)])
    src, clock = source(grange)
    for theirs in (lambda: clock.wall() + 4.5, lambda: clock.wall() - 3.5, None):
        grange.clock = theirs
        clock.tick(2)                                    # /health is asked again
        src.poll_api()
        assert by_lead(src.snapshot())["alice-web"].left == 300.0 - (clock.wall() - WALL)


def test_a_clock_that_is_set_is_followed_and_one_that_wavers_is_not(grange):
    """What is heard of a grange's clock is short of the truth by up to a second, and by a
    different amount each time. The most that was heard stands, so the time a statement has
    left does not waver with it. A clock that is set is another matter, and is followed."""
    grange.set_leads([lead("alice-web", 1, expires=WALL + 300.0)])
    src, clock = source(grange)
    for ahead, left_at_the_start in ((89.2, 211.0), (90.5, 210.0), (89.0, 210.0), (30.0, 270.0), (0.0, 300.0)):
        grange.clock = lambda: clock.wall() + ahead
        clock.tick(2)
        src.poll_api()
        assert by_lead(src.snapshot())["alice-web"].left + (clock.wall() - WALL) == left_at_the_start, ahead


def test_a_restart_refilling_the_board_is_not_news(grange):
    """A board is empty when its grange starts, until the first repair has refilled it (R5.31)."""
    grange.set_leads([lead("alice-web", 2), lead("bob-docs", 1)])
    src, clock = source(grange)
    src.poll_api()
    src._lost()                                          # make down ...
    clock.tick(20)
    grange.restart(2000)                                 # ... make up
    src.poll_api()
    assert src.snapshot().leads == [] and src.snapshot().news == []
    clock.tick(1)
    grange.set_leads([lead("alice-web", 2)])
    src.poll_api()
    clock.tick(1)
    grange.set_leads([lead("alice-web", 2), lead("bob-docs", 1)])
    src.poll_api()
    assert src.snapshot().news == [], "no lead agent went off the board and came back: the board started over"
    clock.tick(10)
    grange.set_leads([lead("alice-web", [("alice-web-pr-0 task", "idle"), ("alice-web-pr-1 task", "busy")],
                           statement_serial=2), lead("bob-docs", 1)])
    src.poll_api()
    assert told(src.snapshot()) == [("alice-web", "state", "alice-web-pr-0 task", "busy", "idle")], \
        "later changes are news again"


def test_a_lead_agent_that_is_not_back_once_the_board_has_refilled_went_off_it(grange):
    """Its statement expired while this grange was down, or no grange it has reached holds it.
    Which, nothing says."""
    grange.set_leads([lead("alice-web", 2), lead("bob-docs", 1)])
    src, clock = source(grange)
    src.poll_api()
    src._lost()
    clock.tick(20)
    grange.restart(2000, [lead("alice-web", 2)])
    src.poll_api()
    assert src.snapshot().news == [], "not yet: the board is still refilling"
    clock.tick(6)
    src.poll_api()
    assert [(c.lead, c.kind, c.agents, c.note) for c in src.snapshot().news] == [("bob-docs", "off", 1, "")]


def test_an_agent_that_ended_while_this_grange_was_down_is_told_when_its_lead_agent_is_heard_again(grange):
    grange.set_leads([lead("alice-web", [("a", "busy"), ("b", "idle")])])
    src, clock = source(grange)
    src.poll_api()
    src._lost()
    clock.tick(40)
    grange.restart(2000)
    src.poll_api()
    clock.tick(2)                                        # inside the quiet: it is a change, not a refill
    grange.set_leads([lead("alice-web", [("a", "busy")], statement_serial=2)])
    src.poll_api()
    assert told(src.snapshot()) == [("alice-web", "ended", "b", "idle", "")]


def test_the_news_stops_ageing_while_nothing_answers(grange):
    grange.set_leads([lead("alice-web", 1)])
    src, clock = source(grange)
    src.poll_api()
    grange.set_leads([lead("alice-web", 2, statement_serial=2)])
    src.poll_api()
    clock.tick(4)
    src._lost()
    clock.tick(30)
    snap = src.snapshot()
    assert not snap.reachable and [c.age for c in snap.news] == pytest.approx([4])
    assert snap.watched == pytest.approx(4) and snap.leads[0].count == 2, "the last picture, as it froze"


def test_two_agents_listed_without_a_name_are_told_apart_by_what_they_do(grange):
    """Each reads "?", so they share a name. The busy one ending is the busy one ending."""
    def alice(*states):
        return {**lead("alice-web"), "agents": [{"github_account": "alice", "state": state} for state in states]}
    grange.set_leads([alice("busy", "idle")])
    src, clock = source(grange)
    src.poll_api()
    clock.tick(2)
    grange.set_leads([alice("idle")])
    src.poll_api()
    assert told(src.snapshot()) == [("alice-web", "ended", "?", "busy", "")]


# ---- words from other machines ------------------------------------------------------------------------
AS_AN_ID = r"\x1b]52;c;cHduZWQ=\x07\x1b[2J\x9b2J\x0ax"   # HOSTILE after an id: every character of it written out
AS_A_WORD = "]52;c;cHduZWQ=[2J2J x"                        # and after any other word: one line, with what a
                                                           # terminal would obey left out


def unsafe(word: str) -> bool:
    """It has a character a terminal would obey, or one that would end the row."""
    return any(ch < " " or "\x7f" <= ch <= "\x9f" for ch in word)


def words(value):
    """Every text in a Snapshot, wherever it is."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield from words(k)
            yield from words(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from words(v)
    elif isinstance(value, str):
        yield value


def test_names_states_and_accounts_come_in_as_one_line_with_no_control_character(grange):
    """They were typed on somebody else's Mac and are drawn on this one's terminal. A line
    break would split a row of the pane; an escape sequence would be an order to the terminal."""
    def alice(state: str, serial: int) -> dict:
        return lead("alice-web", [("line one\nline two", state), ("red\x1b]0;owned\x07 name", "id\x1b[31mle"),
                                  ("\x1b\x07", "\n")], statement_serial=serial, account="al\x1b[2Jice\n")
    grange.set_leads([alice("busy", 1)])
    src, clock = source(grange)
    src.poll_api()
    assert [(a.name, a.state, a.account) for a in src.snapshot().leads[0].agents] == [
        ("line one line two", "busy", "al[2Jice"), ("red]0;owned name", "id[31mle", "al[2Jice"), ("?", "?", "al[2Jice")]
    clock.tick(2)
    grange.set_leads([alice("wait\x1bing", 2)])
    src.poll_api()
    assert told(src.snapshot()) == [("alice-web", "state", "line one line two", "busy", "waiting")], "the news likewise"


def test_hostnames_and_what_a_refusal_said_come_in_as_one_line_with_no_control_character(grange):
    """A sidecar's hostname and what a refusal said were typed on somebody else's machine."""
    said = afternoon()
    said["peers"][0].update(hostname="grange-ca\x1b[31mrol\n", last_error="group\x1b]0;owned\x07 'x'\nis not 'y'")
    said["refusals"][1].update(source="100.64.0.40\n", note="no\ttag\x1b[2J")
    grange.mesh = said
    devices(grange, dev("ca\x1b[31mrol\n", 13, relay="hs\x1b[0m"), health=["warn\x07ing\nmore"])
    src, _ = source(grange)
    src.poll_api(), src.poll_tailnet()
    snap = src.snapshot()
    carol = next(p for p in snap.peers if p.address == "100.64.0.13:7789")
    assert carol.hostname == "grange-ca[31mrol" and carol.name == "ca[31mrol"
    assert carol.gossip.last_note == "group]0;owned 'x' is not 'y'" and carol.tailnet.relay == "hs[0m"
    assert [(e.peer, e.note) for e in snap.strangers] == [("100.64.0.40", "no tag[2J")]
    assert snap.sidecar.health == ("warning more",)


def test_an_id_keeps_every_character_written_out_so_two_that_differ_still_differ(grange):
    """A lead agent's id and a grange's. A grange holds every id to the rule for one (R5.28), so
    none has such a character; whatever answers on the port is not trusted to be a grange."""
    grange.set_leads([lead("bob-docs", 1), lead("bob-docs\x07", 2), lead("bob-docs\x1b[2J", 3)])
    grange.mesh = mesh("djp3", [peer("alice", 6, seen=1.0), peer("alice\x07", 7, seen=1.0)],
                       [known("bob-docs"), known("bob-docs\x07"), known("carol-api\n")])
    src, _ = source(grange)
    src.poll_api()
    snap = src.snapshot()
    assert [(la.name, la.count) for la in snap.leads] == [
        ("bob-docs", 1), (r"bob-docs\x07", 2), (r"bob-docs\x1b[2J", 3), (r"carol-api\x0a", None)]
    assert sorted(p.name for p in snap.peers) == ["alice", r"alice\x07"]


def test_no_word_of_a_snapshot_can_tell_the_terminal_to_do_anything(grange):
    """Every text of the board, the mesh and the tailnet with an escape sequence and a line
    break after it: ids, agents' names, states and accounts, hostnames, what a refusal said.
    The names of the group are left as they are, so that the mesh is still that of the group
    shown."""
    def board(state: str, serial: int) -> list:
        return spoiled([lead("alice-web", [("pr-7 docs", state)], statement_serial=serial), lead("bob-docs", 1)])

    def spoiled_mesh(*more) -> dict:
        said = afternoon()
        said["peers"] += more
        return {**spoiled(said), "group": "default", "groups": ["default"]}
    grange.picture["grange"] += HOSTILE
    grange.set_leads(board("busy", 1))
    grange.mesh, grange.tailnet = spoiled_mesh(), spoiled(team())
    src, clock = source(grange)
    assert src.poll_api() and src.poll_tailnet()
    clock.tick(5)
    grange.set_leads(board("idle", 2))                                   # something to tell: a change of state,
    grange.mesh = spoiled_mesh(peer("frank", 9, seen=0.2, held_for=0.2))  # and a grange that joins
    assert src.poll_api()
    snap = src.snapshot()
    assert snap.has_mesh and snap.has_tailnet and len(snap.peers) == 4 and len(snap.strangers) == 1
    assert snap.me.gid == "djp3" + AS_AN_ID
    assert [la.name for la in snap.leads] == ["alice-web" + AS_AN_ID, "bob-docs" + AS_AN_ID], \
        "the same id on the board and in the mesh is still one lead agent"
    assert [(c.lead, c.kind, c.name, c.before, c.after) for c in snap.news] == [
        ("alice-web" + AS_AN_ID, "state", "pr-7 docs" + AS_A_WORD, "busy" + AS_A_WORD, "idle" + AS_A_WORD)]
    assert kinds(snap) == [("join", "frank" + AS_AN_ID)]
    said = list(words(dataclasses.asdict(snap)))
    assert len(said) > 100 and [w for w in said if unsafe(w)] == []


def test_a_groups_name_is_drawn_with_nothing_a_terminal_would_obey(grange):
    """A grange holds its groups' names to the rule for an id when it starts (R5.39), so none has
    such a character. Whatever answers on the port is not trusted to be a grange."""
    grange.picture["groups"] = [{"name": "default" + HOSTILE, "lead_agents": [lead("alice-web", 1)]},
                                {"name": "staging", "lead_agents": []}]
    src, _ = source(grange)
    src.poll_api()
    snap = src.snapshot()
    assert len(snap.me.groups) == 2 and snap.me.group == snap.me.groups[0] and snap.me.group.startswith("default")
    assert [la.name for la in snap.leads] == ["alice-web"]
    assert [w for w in words(dataclasses.asdict(snap)) if unsafe(w)] == []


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
    devices(grange, dev("frank", 9, cur_addr="192.168.51.31:41641"))
    src, clock = source(grange)
    src.poll_api(), src.poll_tailnet()
    clock.tick(5)
    devices(grange, dev("frank", 9, relay="headscale"))
    src.poll_tailnet()
    snap = src.snapshot()
    assert by_name(snap)["frank"].tailnet.path == "derp"
    assert [(e.kind, e.peer, e.ok) for e in snap.events] == [("path", "frank", False)]
    assert "headscale" in snap.events[0].note
    clock.tick(5)
    devices(grange, dev("frank", 9, relay="headscale", peer_relay="100.64.0.7:41641:vni:5"))
    src.poll_tailnet()
    frank = by_name(src.snapshot())["frank"]
    assert frank.tailnet.path == "peer" and frank.tailnet.relay == "100.64.0.7:41641:vni:5"
    assert len(src.snapshot().events) == 1, "one relay for another is not news"
    clock.tick(5)
    devices(grange, dev("frank", 9, cur_addr="192.168.51.31:41641"))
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
    devices(grange, dev("alice", 6, cur_addr="1.1.1.1:1", ping=kept(no_pong(a), 0.2)))
    src.poll_tailnet()
    assert src.poll_ping() is False
    alice = by_name(src.snapshot())["alice"]
    assert alice.tailnet.rtt_ms == 4.5 and alice.tailnet.rtt_age == pytest.approx(3)
    for nothing_to_learn in (429, 502, 404):             # one still running; no daemon; no such address yet
        grange.pongs[a] = nothing_to_learn
        assert src.poll_ping() is False
    assert by_name(src.snapshot())["alice"].tailnet.rtt_ms == 4.5 and src.snapshot().note == ""


def test_a_viewer_just_opened_takes_the_round_trip_the_grange_last_measured(grange):
    devices(grange, dev("alice", 6, cur_addr="1.1.1.1:1", ping=kept(pong("100.64.0.6:7789", 2.9), 3.0)),
            dev("bob", 1, ping=kept(no_pong("100.64.0.1:7789"), 1.0)), dev("carol", 13))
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


# ---- a grange that answers 404 to the routes ----------------------------------------------------------
def test_a_grange_that_does_not_answer_the_routes_still_shows_its_board(grange):
    """It answers 404 to GET /v1/mesh and GET /v1/tailnet. Its board is read as ever; of the
    granges and of its sidecar nothing is known, and nothing else is asked for them."""
    grange.set_leads([lead("alice-web", 2)])
    src, clock = source(grange)
    assert src.poll_api() and src.poll_tailnet() is False and src.poll_ping() is False
    snap = src.snapshot()
    assert [(la.name, la.count) for la in snap.leads] == [("alice-web", 2)] and snap.peers == []
    assert not snap.has_tailnet and not snap.has_mesh and snap.sidecar.state == "unknown" and snap.me.address == ""
    assert snap.me.proto is None and snap.note == ""

    def asked(route: str) -> int:
        return sum(1 for _, path in grange.requests if path.split("?")[0] == route)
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
    grange.mesh = mesh("djp3", [peer("alice", 6, seen=1.0)])
    devices(grange, dev("alice", 6, cur_addr="1.2.3.4:5"))
    src = a_source(closed_port(), agents_wait=0, clock=(clock := FakeClock()))
    src.api.timeout = 0.5
    assert src.poll_api() is False and src.poll_tailnet() is False       # the grange is not up yet ...
    clock.tick(3)
    src.api.port = grange.port                                           # ... and now it is: make up
    assert src.poll_api() and src.poll_tailnet(), "at the next round, not a minute later"
    snap = src.snapshot()
    assert snap.has_mesh and snap.has_tailnet and by_name(snap)["alice"].tailnet.path == "direct"


def test_a_grange_that_drops_out_between_two_reads_is_asked_for_the_mesh_at_the_next_round(grange):
    grange.mesh = mesh("djp3", [peer("alice", 6, seen=1.0)])
    src, clock = source(grange)
    real = src.api.mesh

    def nobody(group=None):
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
    src, clock = source(grange)
    src.poll_api(), src.poll_tailnet()                   # no such route: asked again in a minute
    clock.tick(61)
    real = src.api.tailnet

    def overtaken():
        reply = real()                                   # the old grange's answer is on its way ...
        src._lost()
        devices(grange, dev("alice", 6, cur_addr="1.2.3.4:5"))
        grange.restart(2000)
        src.poll_api()                                   # ... and the board's thread meets the new grange first
        return reply
    src.api.tailnet = overtaken
    assert src.poll_tailnet() is False
    src.api.tailnet = real
    clock.tick(2)
    assert src.poll_tailnet(), "at the next round, not a minute after the old grange's answer"
    assert by_name(src.snapshot())["alice"].tailnet.path == "direct"


def test_a_grange_that_restarts_is_asked_at_once_what_it_serves(grange):
    """make update: the new grange may answer routes the old one did not."""
    src, clock = source(grange)
    src.poll_api(), src.poll_tailnet()
    assert not src.snapshot().has_mesh and not src.snapshot().has_tailnet
    clock.tick(5)
    src._lost()                                          # make down ...
    grange.mesh = mesh("djp3", [peer("alice", 6, seen=1.0)])
    devices(grange, dev("alice", 6, cur_addr="1.2.3.4:5"))
    grange.restart(2000)                                 # ... make up, five seconds after the last time it was asked
    src.poll_api()
    assert src.poll_tailnet()
    snap = src.snapshot()
    assert snap.has_mesh and snap.has_tailnet and by_name(snap)["alice"].gossip is not None


# ---- GET /v1/mesh, joined to GET /v1/tailnet by address ----------------------------------------------
def afternoon() -> dict:
    """GET /v1/mesh of the group `default`, written out field by field as section 5.5 of
    agent-grange's requirements gives it. Carol's grange answers, and refuses: it carries another
    group. Alice's is the successor, and restarted twelve seconds ago. Frank's entry expired, and
    his device is off the tailnet. A device without the tag was refused once."""
    return {
        "grange": "djp3", "address": "100.64.0.5:7789", "proto": 3, "group": "default", "groups": ["default"],
        "group_superuser_public_key_hash": None, "incarnation": 1000, "counter": 912, "cursor": 2, "uptime_s": 5321.4,
        "image": {"commit": "bf6e87e21b0775d37e39f5892a95d358f84f73d1", "tag": "agent-grange-latest",
                  "tag_commit": "bf6e87e21b0775d37e39f5892a95d358f84f73d1", "verdict": "fresh"},
        "freshness": {"last_polled": None, "last_summary": "current", "recheck_seconds": 30.0, "polls": 3,
                      "consecutive_unchanged_polls": 3},
        "local_api": {"long_polls": 1, "statements_put": 147, "last_put_age_s": 7.2},
        "lead_agents": [
            {"lead_agent": "alice-web", "key_serial": 1, "statement_serial": 12, "expires_at": at(300), "agents": 2},
            {"lead_agent": "bob-docs", "key_serial": 2, "statement_serial": 40, "expires_at": None, "agents": None}],
        "gossip": {"sent": {"push": 812, "repair": 1774, "probe": 59}, "outstanding": 0,
                   "neighbours": ["100.64.0.6:7789"], "discovered": 2, "live": 1, "last_ok_age_s": 0.8,
                   "discovery_age_s": 12.0, "resumes": 0, "corrections": 0},
        "duplicate_id": False, "duplicate_source": None,
        "peers": [
            {"address": "100.64.0.13:7789", "id": None, "hostname": "grange-carol", "hint": True, "failed": True,
             "carries": False, "role": "outside", "last_ok_age_s": None, "last_status": 409, "fails": 3,
             "last_fail_age_s": 20.0, "last_fail_status": 409,
             "last_error": "this grange does not carry the group 'default'",
             "sent": {"push": 0, "repair": 3, "probe": 0}, "recv": {"push": 0, "repair": 0},
             "bytes_out": 2574, "bytes_in": 6681, "lag": None, "entry": None},
            {"address": "100.64.0.6:7789", "id": "alice", "hostname": "grange-alice", "hint": True, "failed": False,
             "carries": True, "role": "successor", "last_ok_age_s": 0.8, "last_status": 204, "fails": 1,
             "last_fail_age_s": 40.0, "last_fail_status": None, "last_error": "timeout",
             "sent": {"push": 61, "repair": 40, "probe": 0}, "recv": {"push": 58, "repair": 37},
             "bytes_out": 74120, "bytes_in": 69311, "lag": 0,
             "entry": {"incarnation": 1795040000047, "counter": 530, "seen_age_s": 0.8, "held_for_s": 12.0,
                       "admitted": "restart"}},
        ],
        "forgotten": [{"id": "frank", "why": "expired", "removed_age_s": 30.2, "forget_left_s": 569.8,
                       "incarnation": 1795040000091, "counter": 418}],
        "rejected": {"proto": 0, "group": 9, "superuser": 0, "identity": 1, "key": 0, "statement": 0, "overflow": 0},
        "refusals": [
            {"source": "100.64.0.13", "address": "100.64.0.13:7789", "kind": "group", "status": 409, "count": 9,
             "last_age_s": 2.0, "note": "this grange does not carry the group 'staging'"},
            {"source": "100.64.0.40", "address": None, "kind": "identity", "status": 403, "count": 1,
             "last_age_s": 15.0, "note": "source device does not carry the grange tag"},
        ],
    }


ALICES_LAST_PING = {"ok": True, "latency_ms": 2.9, "path": "direct", "endpoint": "192.168.1.26:41641",
                    "derp_region_id": None, "derp_region_code": "", "error": "", "age_s": 3.0}


def team() -> dict:
    """GET /v1/tailnet beside `afternoon`: carol and alice, whom the grange has discovered, and
    bob, whose device the sidecar lists and the grange's next discovery has yet to find."""
    return tailnet([dev("carol", 13, active=False, relay="headscale"),
                    dev("alice", 6, cur_addr="192.168.1.26:41641", relay="headscale", rx=81233, tx=86010,
                        handshake=61.0, ping=ALICES_LAST_PING),
                    dev("bob", 7, cur_addr="10.9.9.9:41641", relay="headscale")],
                   relay="headscale", direct=1882113, derp=20211, peer_relay=100)


def test_the_mesh_and_the_tailnet_are_joined_by_address(grange):
    grange.set_leads([lead("alice-web", 2, statement_serial=12)])
    src, clock = source(grange)
    src.poll_api(), src.poll_tailnet()
    assert not src.snapshot().has_mesh and not src.snapshot().has_tailnet
    grange.mesh, grange.tailnet = afternoon(), team()
    clock.tick(60)                                       # the next time each is asked
    src.poll_api(), src.poll_tailnet()
    clock.tick(2)
    snap = src.snapshot()
    assert snap.has_mesh and snap.has_tailnet
    peers = by_name(snap)
    assert set(peers) == {"alice", "carol", "frank", "bob"}

    alice = peers["alice"]
    assert alice.bound is True and alice.carries is True and alice.key == alice.address == "100.64.0.6:7789"
    assert alice.gossip.role == "successor" and not alice.gossip.failing, "it failed once, and has answered since"
    assert alice.gossip.last_ok_age == pytest.approx(2.8) and alice.gossip.last_fail_age == pytest.approx(42.0)
    assert alice.gossip.last_status is None and alice.gossip.last_note == "timeout" and alice.gossip.fails == 1
    assert alice.gossip.sent == {"push": 61, "repair": 40, "probe": 0} and alice.gossip.bytes_out == 74120
    assert (alice.report.counter, alice.report.incarnation) == (530, 1795040000047)
    assert alice.report.seen_age == pytest.approx(2.8) and alice.report.held_for == pytest.approx(14.0)
    assert (alice.back_kind, alice.back_age) == ("restart", pytest.approx(14.0))
    assert alice.tailnet.path == "direct" and alice.tailnet.endpoint == "192.168.1.26:41641" and not alice.tailnet.stale
    assert alice.tailnet.rtt_ms == 2.9 and alice.tailnet.rtt_age == pytest.approx(5.0)
    assert alice.tailnet.handshake_age == pytest.approx(63.0) and (alice.tailnet.rx, alice.tailnet.tx) == (81233, 86010)

    carol = peers["carol"]                               # answers, and refuses: never bound
    assert carol.bound is False and carol.carries is False and carol.report is None
    assert carol.hostname == "grange-carol" and carol.key == "100.64.0.13:7789"
    assert carol.gossip.failing and carol.gossip.failed and carol.gossip.last_status == 409 and carol.gossip.fails == 3
    assert "does not carry" in carol.gossip.last_note and carol.gossip.proto is None
    assert carol.tailnet.online and carol.tailnet.path is None and carol.tailnet.handshake_age is None

    frank = peers["frank"]                               # in the forget map only
    assert frank.key == "frank" and frank.address == "" and frank.gossip is None and frank.tailnet is None
    assert frank.gone.kind == "expired" and frank.gone.age == pytest.approx(32.2)
    assert frank.gone.forget_left == pytest.approx(567.8)

    bob = peers["bob"]                                   # a device, and not yet an address of the grange's
    assert bob.key == bob.address == "100.64.0.7:7789" and bob.bound is False and bob.carries is None
    assert bob.gossip is None and bob.report is None and bob.tailnet.path == "direct"

    me = snap.me
    assert (me.proto, me.counter, me.group, me.address) == (3, 912, "default", "100.64.0.5:7789")
    assert me.sent == {"push": 812, "repair": 1774, "probe": 59} and me.neighbours == 1 and me.longpolls == 1
    assert me.statements_put == 147 and me.last_put_age == pytest.approx(9.2)
    assert me.last_gossip_age == pytest.approx(2.8), "of this group"
    assert me.rejected == {"proto": 0, "group": 9, "superuser": 0, "identity": 1, "key": 0, "statement": 0,
                           "overflow": 0}
    assert (me.peers_discovered, me.peers_live) == (2, 1)
    assert [(la.name, la.key_serial, la.statement_serial, la.held) for la in snap.leads] == [
        ("alice-web", 1, 12, True), ("bob-docs", 2, 40, False)]
    assert [(e.peer, e.status, e.age) for e in snap.strangers] == [("100.64.0.40", 403, pytest.approx(17.0))], \
        "carol's refusals are hers, above"
    sc = snap.sidecar
    assert sc.state == "ok" and (sc.home_derp, sc.home_region) == ("headscale", 999)
    assert sc.path_bytes == {"direct": 1882113, "derp": 20311}
    assert grange.wrote() == []


def test_a_discovered_address_the_sidecar_does_not_list_has_only_the_hint(grange):
    """The grange discovered carol's address at its last look (every 30 s) and the sidecar's
    list, read just now, has no device there. Nothing is wrong with the sidecar, and nothing
    of hers has gone stale: there is only no device to speak of."""
    grange.mesh = afternoon()
    devices(grange, dev("alice", 6, cur_addr="192.168.1.26:41641"))
    src, _ = source(grange)
    assert src.poll_api() and src.poll_tailnet()
    snap = src.snapshot()
    carol, alice = by_name(snap)["carol"], by_name(snap)["alice"]
    assert carol.tailnet.hint_only and carol.tailnet.online is True and not carol.tailnet.stale
    assert carol.tailnet.path is None
    assert not alice.tailnet.hint_only and alice.tailnet.path == "direct"
    assert snap.sidecar.state == "ok" and not snap.sidecar.stale


def test_a_stale_image_drops_what_the_mesh_and_the_tailnet_said(grange):
    grange.set_leads([lead("alice-web", 2, statement_serial=12)])
    grange.mesh, grange.tailnet = afternoon(), team()
    src, clock = source(grange)
    assert src.poll_api() and src.poll_tailnet()
    before = src.snapshot()
    assert before.has_mesh and by_name(before)["carol"].gossip.failing and before.me.counter == 912
    assert len(before.leads) == 2
    grange.stale = STALE_BODY
    assert src.poll_api() is False
    clock.tick(5)
    src.poll_tailnet()
    snap = src.snapshot()
    assert snap.refusing and not snap.has_mesh and not snap.has_tailnet and snap.peers == []
    assert snap.me.counter is None and snap.me.sent is None and snap.me.proto is None and snap.me.group == ""
    assert snap.me.statements_put is None and snap.strangers == [] and snap.leads == []
    grange.stale = None                                  # make update
    assert src.poll_api() and src.poll_tailnet()
    snap = src.snapshot()
    assert snap.has_mesh and snap.has_tailnet and by_name(snap)["alice"].gossip is not None and len(snap.leads) == 2


def test_the_mesh_without_the_tailnet_has_the_hint_of_the_last_discovery(grange):
    grange.mesh = afternoon()
    src, _ = source(grange)
    assert src.poll_api() and src.poll_tailnet() is False
    snap = src.snapshot()
    alice = by_name(snap)["alice"]
    assert alice.gossip is not None and alice.tailnet.online is True and alice.tailnet.path is None
    assert alice.tailnet.hint_only and not alice.tailnet.stale, "a hint, and nothing that has gone stale"
    assert snap.sidecar.state == "unknown" and snap.me.address == "100.64.0.5:7789", "the grange says where it is"


# ---- the examples of the requirements, and what a real grange's handler served (tests/answers) ------
def test_the_example_answers_of_the_requirements_are_read(grange):
    """Section 5.5 of agent-grange's requirements, and the board of 5.2: the grange `djp3`, up
    for 4063.5 seconds. Alice's grange is its successor, Frank shut his lid a minute and a half
    ago, and a laptop without the tag was refused once. They are the examples of release 1.2.0,
    whose rows say nothing of whether a key was removed: they are read as before, and the one
    line says that this grange speaks the protocol before the viewer's."""
    grange.set_leads([lead("alice-web", [("acme-web-pr-98 fix tests", "busy"), ("acme-web-pr-102 review", "waiting")],
                           statement_serial=12, expires=1798034700.0)])
    grange.mesh, grange.tailnet = answer("mesh-1.2-example.json"), answer("tailnet-with-pings.json")
    src, _ = source(grange)
    assert src.poll_api() and src.poll_tailnet()
    snap = src.snapshot()
    assert snap.has_mesh and snap.has_tailnet
    assert snap.note == "this grange speaks protocol 3; this viewer reads protocol 5 (agent-grange 1.5.0)"
    peers = {p.address: p for p in snap.peers}
    assert set(peers) == {"100.64.0.6:7789", "100.64.0.9:7789", "100.64.0.10:7789"}

    alice = peers["100.64.0.6:7789"]                     # bound and healthy, with an entry, reached directly
    assert alice.name == "alice" and alice.bound and alice.carries and not alice.gossip.failing
    assert alice.gossip.role == "successor" and alice.gossip.last_ok_age == pytest.approx(0.8)
    assert alice.gossip.sent == {"push": 96, "repair": 1, "probe": 0}
    assert alice.gossip.recv == {"push": 88, "repair": 204}
    assert (alice.report.counter, alice.report.incarnation) == (535, 1763322000047)
    assert alice.report.seen_age == pytest.approx(0.8) and alice.report.held_for == pytest.approx(4061.9)
    assert alice.back_kind == "", "admitted first, over an hour ago"
    assert alice.tailnet.path == "direct" and alice.tailnet.rtt_ms == 2.9
    assert alice.tailnet.rtt_age == pytest.approx(3.0)

    frank = peers["100.64.0.9:7789"]                     # failed with a timeout; his entry has expired
    assert frank.name == "frank" and frank.bound and frank.gossip.failing and frank.gossip.role == "outside"
    assert frank.gossip.last_status is None and frank.gossip.last_note == "timeout"
    assert frank.gossip.last_fail_age == pytest.approx(11.0) and frank.gossip.sent["probe"] == 2
    assert frank.report is None and frank.gone.kind == "expired" and frank.gone.age == pytest.approx(30.2)
    assert frank.gone.forget_left == pytest.approx(569.8)
    assert frank.tailnet.online is False and frank.tailnet.path is None and frank.tailnet.handshake_age is None

    other = peers["100.64.0.10:7789"]                    # one of the nine addresses the example does not write out
    assert other.name == "ivan" and other.bound is False and other.gossip is None and other.tailnet.path == "derp"

    me = snap.me
    assert (me.gid, me.address, me.proto, me.counter) == ("djp3", "100.64.0.5:7789", 3, 418)
    assert (me.group, me.groups) == ("default", ("default",))
    assert me.statements_put == 147 and me.last_put_age == pytest.approx(7.2) and me.longpolls == 1
    assert me.sent == {"push": 1630, "repair": 1359, "probe": 2} and me.neighbours == 5
    assert (me.peers_discovered, me.peers_live) == (11, 10) and me.last_gossip_age == pytest.approx(0.3)
    assert me.rejected == {**REJECTED, "identity": 1}

    alice_web, bob_docs = snap.leads
    assert (alice_web.name, alice_web.key_serial, alice_web.statement_serial) == ("alice-web", 1, 12)
    assert alice_web.held and alice_web.count == 2
    assert alice_web.left == pytest.approx(300.0), "it expires at 14:05:00 UTC, and the test starts at 14:00:00"
    assert [a.name for a in alice_web.agents] == ["acme-web-pr-98 fix tests", "acme-web-pr-102 review"]
    assert (bob_docs.name, bob_docs.key_serial, bob_docs.statement_serial, bob_docs.held) == ("bob-docs", 2, 40, False)
    assert [(e.peer, e.status, e.note, e.age) for e in snap.strangers] == [
        ("100.64.0.40", 403, "source device does not carry the grange tag", pytest.approx(815.0))]
    sc = snap.sidecar
    assert sc.state == "ok" and sc.backend == "Running" and (sc.home_derp, sc.home_region) == ("headscale", 999)
    assert sc.path_bytes == {"direct": 1882113, "derp": 20221}
    assert grange.wrote() == []


def test_a_grange_that_has_done_nothing_yet_is_all_unbound(grange):
    """Just started: three discovered addresses, and no exchange has named anyone or said whether
    it carries the group. Every field that may be null is null. The sidecar's answer is one a
    grange's handler served (tests/answers)."""
    nothing = dict(carries=None, last_ok_age_s=None, last_status=None, lag=None)
    grange.mesh = mesh("djp3", [mesh_peer("100.64.0.10:7789", role="neighbour", hostname="grange-ivan", **nothing),
                                mesh_peer("100.64.0.6:7789", role="successor", hostname="grange-alice", **nothing),
                                mesh_peer("100.64.0.9:7789", role="outside", hint=False, hostname="grange-frank",
                                          **nothing)],
                       local_api={"long_polls": 0, "statements_put": 0, "last_put_age_s": None})
    grange.mesh["gossip"]["last_ok_age_s"] = None
    grange.tailnet = answer("tailnet-first-read.json")
    src, _ = source(grange)
    assert src.poll_api() and src.poll_tailnet()
    snap = src.snapshot()
    peers = {p.address: p for p in snap.peers}
    assert sorted(p.name for p in peers.values()) == ["alice", "frank", "ivan"], "by hostname: no exchange has named anyone"
    assert all(p.bound is False and p.carries is None and p.report is None and p.gone is None for p in peers.values())
    assert all(p.gossip.last_ok_age is None and not p.gossip.failing for p in peers.values())
    assert {p.gossip.role for p in peers.values()} == {"successor", "neighbour", "outside"}
    assert all(p.tailnet.rtt_ms is None for p in peers.values())
    assert peers["100.64.0.6:7789"].tailnet.path == "direct" and peers["100.64.0.9:7789"].tailnet.online is False
    assert snap.leads == [] and snap.me.statements_put == 0 and snap.me.last_put_age is None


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


def test_the_answers_of_a_real_sidecar_are_read(grange):
    """tests/answers/*-real-*.json: tailscale 1.104.7 behind a running grange, names and
    addresses replaced. Both devices are reached through the relay, and one of them is listed
    online and never answers. That grange's own answer of GET /v1/mesh is of the shape before
    1.2.0 and is not read, so the columns are the devices alone."""
    grange.tailnet = answer("tailnet-real-daemon.json")
    src, clock = source(grange)
    assert src.poll_api() and src.poll_tailnet()
    snap = src.snapshot()
    assert snap.has_tailnet and not snap.has_mesh and snap.note == "" and snap.strangers == []
    peers = {p.key: p for p in snap.peers}
    assert set(peers) == {"100.64.0.2:7789", "100.64.0.3:7789"}

    well = peers["100.64.0.2:7789"]                      # reached through the relay
    assert well.name == "teammate-2" and well.hostname == "grange-teammate-2"
    assert well.tailnet.path == "derp" and well.tailnet.relay == "headscale" and well.tailnet.endpoint == ""
    assert well.tailnet.rtt_ms == 192.1 and well.tailnet.rtt_age == pytest.approx(3.0)
    assert well.tailnet.handshake_age == pytest.approx(74.4) and not well.tailnet.stale

    silent = peers["100.64.0.3:7789"]                    # online and active by the daemon's list, and no answer
    assert silent.name == "teammate-1" and silent.tailnet.online and silent.tailnet.path == "derp", \
        "what its traffic would go by"
    assert silent.tailnet.handshake_age is None and silent.tailnet.rtt_ms is None, "no handshake, and no pong"
    assert (silent.tailnet.rx, silent.tailnet.tx) == (0, 2496)

    assert snap.me.address == "100.64.0.1:7789"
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
    grange.set_leads([lead("alice-web", 2)])
    grange.mesh = mesh("djp3", [peer("alice", 6, seen=2.0)])
    devices(grange, dev("alice", 6, cur_addr="1.2.3.4:5"))
    src = a_source(grange.port, agents_wait=0.2, tailnet_every=0.2, ping_every=0.1, wall=FakeClock(WALL))
    src.start()
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            snap = src.snapshot()
            peers = by_name(snap)
            if snap.reachable and snap.has_mesh and snap.has_tailnet and "alice" in peers and peers["alice"].tailnet \
                    and peers["alice"].tailnet.rtt_ms is not None:
                break
            time.sleep(0.05)
        assert snap.reachable and peers["alice"].tailnet.rtt_ms == 7.0 and peers["alice"].report is not None
        assert [(la.name, la.count) for la in snap.leads] == [("alice-web", 2)]
    finally:
        src.stop()
    time.sleep(0.5)
    asked = len(grange.requests)
    time.sleep(0.6)
    assert len(grange.requests) <= asked + 1             # a request in flight may land; no more follow
    assert grange.wrote() == []


# ---- a grange on another version of the protocol -----------------------------------------------------
def refusing(address: str, **kw) -> dict:
    """A discovered address that no exchange has gone well with."""
    return mesh_peer(address, carries=None, failed=True, role="outside", last_ok_age_s=None, fails=3, **kw)


def refused_here(note: str, ago: float = 4.0, **kw) -> dict:
    """This grange's own refusal of what 100.64.0.3 sent it, as GET /v1/mesh lists it (R5.25)."""
    return {"source": "100.64.0.3", "address": "100.64.0.3:7789", "kind": "proto", "status": 409, "count": 2,
            "last_age_s": ago, "note": note, **kw}


def test_the_version_a_teammates_grange_speaks_is_read_from_the_refusals(grange):
    """A grange alone on proto 5. The teammate that answers refuses it with "proto 5, this grange
    speaks 3", and is refused by it in the same words turned round. One that is offline says
    nothing, so nothing is known of its version."""
    grange.mesh = mesh("djp3", [refusing("100.64.0.2:7789", hint=False, last_status=None, last_fail_age_s=11.0,
                                         last_fail_status=None, last_error="timeout"),
                                refusing("100.64.0.3:7789", last_status=409, last_fail_age_s=20.0,
                                         last_fail_status=409, last_error="proto 5, this grange speaks 3")],
                       refusals=[refused_here("proto 3, this grange speaks 5")])
    src, _ = source(grange)
    src.poll_api()
    snap = src.snapshot()
    assert snap.me.proto == 5 and snap.note == ""
    by = {p.address: p for p in snap.peers}
    answers, silent = by["100.64.0.3:7789"], by["100.64.0.2:7789"]
    assert (answers.gossip.last_status, answers.gossip.proto, answers.gossip.failing) == (409, 3, True)
    assert (silent.gossip.last_status, silent.gossip.proto) == (None, None)
    assert all(p.bound is False for p in snap.peers) and snap.strangers == [], "the refusal is that teammate's"


def test_this_granges_own_refusal_says_the_version_too_while_it_is_fresh(grange):
    """Their request reached this grange and was refused for its version, while this grange's
    own requests to them time out. A refusal from long ago says nothing of now: they may have
    updated since. Nor does a refusal for another reason, or one from another address."""
    them = refusing("100.64.0.3:7789", last_status=None, last_fail_age_s=1.0, last_fail_status=None,
                    last_error="timeout")
    refusal = refused_here("proto 2, this grange speaks 3")
    grange.mesh = mesh("djp3", [them], refusals=[refusal])
    src, _ = source(grange)

    def speaks():
        src.poll_api()
        return {p.address: p.gossip.proto for p in src.snapshot().peers}["100.64.0.3:7789"]

    assert speaks() == 2, "refused here 4 s ago"
    # It has updated since: an exchange went well after that refusal, and the timeout that followed is
    # only a timeout. What the refusal said is past, though it is not a minute and a half old.
    refusal["last_age_s"] = 60.0
    them.update(last_ok_age_s=10.0)
    assert speaks() is None, "refused 60 s ago, a good exchange 10 s ago"
    them.update(last_ok_age_s=70.0)
    assert speaks() == 2, "the good exchange was before the refusal: it has gone back, or another grange answers there"
    them.update(last_ok_age_s=None)
    refusal["last_age_s"] = 600.0
    assert speaks() is None, "ten minutes ago"
    refusal.update(last_age_s=4.0, kind="group", note="this grange does not carry the group 'staging'")
    assert speaks() is None, "another reason"
    refusal.update(kind="proto", note="proto 2, this grange speaks 3", address="100.64.0.9:7789")
    assert speaks() is None, "another address"
    refusal.update(address="100.64.0.3:7789", note="something a later grange words differently")
    assert speaks() is None, "words this viewer does not know"


# ---- one lead agent's gossip message, while a pane shows it -------------------------------------------
def test_a_watched_lead_agents_gossip_message_is_kept_up_and_nobody_is_asked_about_otherwise(grange):
    """The raw gossip pane tells the source whom to watch. Nobody watched, nothing is asked.
    Watched, the grange is asked each round and the answer is in the Snapshot with its age."""
    grange.gossip = {"alice-web": message("djp3", "alice-web", [("docs", "idle")], digest={"bob-docs": [2, 40]},
                                          granges={"djp3": [1000, 5, False], "alice": [2000, 9, False]})}
    src, clock = source(grange)
    assert src.poll_api() and not src.poll_gossip()
    assert src.snapshot().raw is None and grange.asked_gossip() == []

    src.watch("alice-web")
    raw = src.snapshot().raw
    assert (raw.lead, raw.state, raw.text, raw.age) == ("alice-web", "asking", "", None)
    assert src.poll_gossip() and grange.asked_gossip() == ["alice-web"]
    assert grange.requests[-1] == ("GET", "/v1/mesh/gossip?lead_agent=alice-web&group=default"), "of the group shown"
    clock.tick(2)
    raw = src.snapshot().raw
    assert (raw.lead, raw.state, raw.age) == ("alice-web", "ok", 2.0)
    assert json.loads(raw.text) == grange.gossip["alice-web"]
    assert '   "alice": [2000, 9, false]' in raw.text.splitlines(), "an entry of the list of granges is one row"

    held = grange.gossip["alice-web"]["group"]["lead_agent_statements"][0]["signed"]
    held["statement_serial"] = 4                                          # the next round has what changed
    assert src.poll_gossip() and '"statement_serial": 4,' in src.snapshot().raw.text and src.snapshot().raw.age == 0.0

    src.watch("carol-api")                                                # another lead agent: not alice-web's any more
    assert src.snapshot().raw.state == "asking" and src.snapshot().raw.lead == "carol-api"
    assert src.poll_gossip()
    said = json.loads(src.snapshot().raw.text)["group"]
    assert said["key_entries"] == [] and said["lead_agent_statements"] == [], "no key is remembered for it:"
    assert said["granges"] and said["lead_agent_digest"], "the list of granges and the digest alone"
    src.watch("carol-api")
    assert src.snapshot().raw.state == "ok", "told the same again, it keeps what it has"

    src.watch(None)                                                       # the pane closed
    assert src.snapshot().raw is None and not src.poll_gossip()
    assert grange.asked_gossip() == ["alice-web", "alice-web", "carol-api"]


def test_an_answer_for_a_lead_agent_no_longer_watched_is_not_kept(grange):
    """The selection can move while the grange is being asked. The answer that then comes back is
    another lead agent's, and must not be drawn under the new one's name."""
    grange.gossip = {"alice-web": message("djp3", "alice-web", [("docs", "idle")])}
    src, _ = source(grange)
    src.poll_api()
    src.watch("alice-web")
    ask = src.api.gossip
    src.api.gossip = lambda who, *more: (src.watch("bob-docs"), ask(who, *more))[1]         # it moves mid-request
    assert not src.poll_gossip()
    raw = src.snapshot().raw
    assert (raw.lead, raw.state, raw.text) == ("bob-docs", "asking", "")


def test_the_gossip_message_is_that_of_the_group_shown(grange):
    """A lead agent's key is signed for one group (R4.18), and the same id may have one in
    another. The message asked for is the one of the group the Snapshot is of."""
    two_groups(grange)
    grange.gossip = {("default", "alice-web"): message("djp3", "alice-web", [("docs", "idle")]),
                     ("staging", "alice-web"): message("djp3", "alice-web", group="staging", key_serial=2)}
    src, _ = source(grange)
    src.poll_api()
    src.watch("alice-web")
    assert src.poll_gossip() and json.loads(src.snapshot().raw.text)["group"]["name"] == "default"
    src.choose("staging")
    assert json.loads(src.snapshot().raw.text)["group"]["name"] == "default", "the group shown, until staging is read"
    assert src.poll_group()
    raw = src.snapshot().raw
    assert (raw.lead, raw.state, raw.text) == ("alice-web", "asking", ""), "default's message is not shown as staging's"
    assert src.poll_gossip()
    assert grange.requests[-1] == ("GET", "/v1/mesh/gossip?lead_agent=alice-web&group=staging")
    said = json.loads(src.snapshot().raw.text)["group"]
    assert said["name"] == "staging" and said["lead_agent_statements"] == [], "a key there, and no statement"


def test_an_answer_about_a_group_no_longer_shown_is_not_kept(grange):
    """The group shown can change while the grange is being asked, as the selection can."""
    two_groups(grange)
    grange.gossip = {("default", "alice-web"): message("djp3", "alice-web", [("docs", "idle")]),
                     ("staging", "alice-web"): message("djp3", "alice-web", group="staging", key_serial=2)}
    src, _ = source(grange)
    src.poll_api()
    src.watch("alice-web")
    ask = src.api.gossip
    src.api.gossip = lambda who, *more: (src.choose("staging"), src.poll_group(), ask(who, *more))[2]
    assert not src.poll_gossip()
    raw = src.snapshot().raw
    assert (raw.lead, raw.state, raw.text) == ("alice-web", "asking", ""), "what came back is default's message"
    src.api.gossip = ask
    assert src.poll_gossip() and json.loads(src.snapshot().raw.text)["group"]["name"] == "staging"


def test_a_grange_without_the_gossip_route_is_asked_again_in_a_minute_and_at_once_when_it_restarts(grange):
    src, clock = source(grange)
    src.poll_api()
    src.watch("alice-web")
    assert src.poll_gossip() and src.snapshot().raw.state == "no-route"
    clock.tick(30)
    assert not src.poll_gossip() and len(grange.asked_gossip()) == 1, "its minute is not up"
    src.watch("bob-docs")
    assert not src.poll_gossip() and len(grange.asked_gossip()) == 1, "nor for another: it is the route that is missing"
    raw = src.snapshot().raw
    assert (raw.lead, raw.state) == ("bob-docs", "no-route"), "and the pane says so, not that it is asking"
    src.watch(None)
    src.watch("alice-web")                                                # the pane closed and opened again
    assert src.snapshot().raw.state == "no-route" and not src.poll_gossip()
    src.watch("bob-docs")
    clock.tick(31)
    grange.gossip = {}
    assert src.poll_gossip() and src.snapshot().raw.state == "ok" and grange.asked_gossip() == ["alice-web", "bob-docs"]

    grange.gossip = None                                                  # an older image is started in its place
    assert src.poll_gossip() and src.snapshot().raw.state == "no-route"
    grange.set_leads([lead("alice-web")])                                 # the board moves on, as a running one's does
    assert src.poll_api()
    grange.gossip = {}
    grange.restart(incarnation=2000)                                      # a new incarnation, the cursor from 1
    assert src.poll_api()
    assert src.poll_gossip() and src.snapshot().raw.state == "ok", "a grange that restarted is asked at once"


def test_a_restarted_granges_pane_does_not_show_the_message_of_the_one_before(grange):
    """The grange restarts with a lead agent watched. What the old process answered is not the
    new one's: the pane goes back to asking until the new one has answered."""
    grange.gossip = {"alice-web": message("djp3", "alice-web", [("docs", "idle")], granges={"djp3": [1000, 5, False]})}
    src, _ = source(grange)
    src.poll_api()
    src.watch("alice-web")
    assert src.poll_gossip() and src.snapshot().raw.state == "ok"
    grange.set_leads([lead("alice-web")])                                 # the board moves on, as a running one's does
    assert src.poll_api() and src.snapshot().raw.state == "ok"
    grange.gossip = {"alice-web": message("djp3", "alice-web", granges={"djp3": [5000, 1, False]})}
    grange.restart(incarnation=5000)
    assert src.poll_api()
    raw = src.snapshot().raw
    assert (raw.lead, raw.state, raw.text) == ("alice-web", "asking", ""), "not the old grange's answer, as if of now"
    assert src.poll_gossip() and '"djp3": [5000, 1, false]' in src.snapshot().raw.text


def test_no_gossip_message_is_asked_for_or_shown_while_the_grange_refuses_or_is_gone(grange):
    grange.gossip = {"alice-web": message("djp3", "alice-web", [("docs", "idle")])}
    src, _ = source(grange)
    src.poll_api()
    src.watch("alice-web")
    assert src.poll_gossip() and src.snapshot().raw.state == "ok"
    grange.stale = STALE_BODY                                             # 503 to every route
    src.poll_api()
    assert src.snapshot().raw is None and not src.poll_gossip() and len(grange.asked_gossip()) == 1
    grange.stale = None
    src.poll_api()
    assert src.snapshot().raw.state == "asking", "what it said before it stopped is not shown as of now"
    assert src.poll_gossip() and src.snapshot().raw.state == "ok"
    src._lost()                                                           # and now nothing answers
    assert not src.poll_gossip() and len(grange.asked_gossip()) == 2


def test_an_id_no_grange_remembers_a_key_under_is_refused_without_asking(grange):
    """A grange answers 400 to one (R5.36). So does this, before it asks: an id written out with
    its control characters, as a spoiled board hands one on, is no id to ask about either."""
    grange.gossip = {}
    src, _ = source(grange)
    src.poll_api()
    for not_an_id in ("Not An Id", r"bob-docs\x07", "-alice", "a" * 57):
        src.watch(not_an_id)
        assert not src.poll_gossip()
        raw = src.snapshot().raw
        assert (raw.lead, raw.state, raw.note) == (not_an_id, "refused", "it is not a lead agent id")
    assert grange.asked_gossip() == [], "it is not asked"
    src.watch("a" * 56)
    assert src.poll_gossip() and src.snapshot().raw.state == "ok"


def test_the_gossip_messages_of_the_requirements_are_kept_whole(grange):
    """The three answers of example 8 in section 5.5 (tests/answers): a lead agent with a key
    entry and a statement, one whose statement has expired, and one no key is remembered for."""
    held, expired = answer("gossip-1.2-statement-held.json"), answer("gossip-1.2-key-and-no-statement.json")
    grange.gossip = {"alice-web": held, "bob-docs": expired, "carol-api": answer("gossip-1.2-no-key.json")}
    src, _ = source(grange)
    src.poll_api()
    src.watch("alice-web")
    assert src.poll_gossip()
    text = src.snapshot().raw.text
    assert json.loads(text) == held and text.count('"agent_name": "acme-web-pr-') == 2
    assert '   "alice": [1763322000047, 535, false],' in text.splitlines()
    assert '   "alice-web": [1, 12],' in text.splitlines()
    assert '"public_key": "ml-dsa-44:24egYpRVKL0SEbyvJ0PmWY/j…"' in text, "as the requirements cut it short"
    signed = held["group"]["lead_agent_statements"][0]["signed"]
    assert held["group"]["lead_agent_digest"]["alice-web"] == [signed["key_serial"], signed["statement_serial"]]

    src.watch("bob-docs")
    assert src.poll_gossip() and json.loads(src.snapshot().raw.text) == expired
    assert len(expired["group"]["key_entries"]) == 1 and expired["group"]["lead_agent_statements"] == []
    src.watch("carol-api")
    assert src.poll_gossip()
    said = json.loads(src.snapshot().raw.text)["group"]
    assert said["key_entries"] == [] and said["lead_agent_statements"] == []
    assert said["granges"] == held["group"]["granges"], "the list of granges whole, all the same"


# ---- a grange that answers signed calls only (agent-grange 1.3.0) ---------------------------------------
def a_signer(grange, tmp_path, off: float = 0.0, store=None, **entry):
    """A read-only agent's key file, with its entry beside it, signing by the grange's clock
    (`off` seconds from it); not opened yet."""
    path = a_folder(tmp_path, an_entry(**entry))
    return signing.Signer(str(path), wall=lambda: grange.clock() + off, here=lambda: store or Store())


@pytest.mark.parametrize("signer, state", [(None, "none"), (Signs("none"), "none"), (Signs("locked"), "locked")])
def test_a_viewer_with_no_key_sends_nothing_says_why_and_looks_no_more_than_the_board(grange, signer, state):
    """Every call is signed, or is not made. The grange is connected to all the same, so that
    its fingerprint can be seen to meanwhile: it showed the one it is held to, and was sent
    nothing."""
    grange.signers = {}
    grange.mesh = mesh("djp3")
    devices(grange, dev("alice", 6))
    src, _ = source(grange, signer=signer)
    src.watch("alice-web")
    assert not src.poll_api()
    snap = src.snapshot()
    assert not snap.reachable and not snap.ever_reached and snap.unreachable_for == 0.0
    assert snap.refusal is None and (snap.unsent.kind, snap.unsent.shown, snap.unsent.held) == ("unsigned", "", HELD)
    assert snap.signing.state == state and snap.note == "" and snap.held == HELD
    assert not (src.poll_tailnet() or src.poll_ping() or src.poll_gossip() or src.poll_group())
    deadline = time.monotonic() + 2
    while grange.server.over < 1 and time.monotonic() < deadline:        # the stand-in counts one as it ends
        time.sleep(0.01)
    time.sleep(0.1)
    assert grange.requests == [] and grange.server.over == 1, "one handshake, by the board's round, and no call"


def test_given_its_key_the_viewer_reads_the_grange_and_every_call_it_makes_is_signed(grange, tmp_path):
    grange.signers = {"mira-reader": (1, PUBLIC)}
    grange.mesh, grange.gossip = mesh("djp3", [peer("alice", 6, seen=3.0)]), {"alice-web": message("djp3")}
    grange.picture["groups"][0]["lead_agents"] = [lead("alice-web")]
    devices(grange, dev("alice", 6))
    key = a_signer(grange, tmp_path)
    src, _ = source(grange, signer=key)
    assert key.open(PASSPHRASE).state == "ready"
    src.watch("alice-web")
    assert src.poll_api() and src.poll_tailnet() and src.poll_ping() and src.poll_gossip()
    snap = src.snapshot()
    assert snap.reachable and snap.refusal is None and snap.has_mesh and snap.has_tailnet and snap.raw.state == "ok"
    assert (snap.signing.state, snap.signing.agent, snap.signing.group, snap.signing.key_serial) == (
        "ready", "mira-reader", "default", 1)
    assert len(grange.signed) == len(grange.requests) >= 6
    assert all(method in ("GET", "POST") for method, _ in grange.requests), "and it still writes nothing"


def test_a_key_that_is_taken_away_stops_the_picture_where_it_was_and_a_new_one_starts_it_again(grange, tmp_path):
    """The super user removes the key (R4.23): from then on every call is 401, key_removed, with
    the removal's serial. What was read before is still shown, as when nothing answers."""
    grange.signers = {"mira-reader": (1, PUBLIC)}
    grange.mesh = mesh("djp3", [peer("alice", 6, seen=3.0)])
    grange.picture["groups"][0]["lead_agents"] = [lead("alice-web")]
    key = a_signer(grange, tmp_path)
    src, clock = source(grange, signer=key)
    key.open(PASSPHRASE)
    assert src.poll_api() and [la.name for la in src.snapshot().leads] == ["alice-web"]
    grange.signers["mira-reader"] = (2, None)
    assert not src.poll_api()
    clock.tick(7)
    snap = src.snapshot()
    assert not snap.reachable and snap.ever_reached and snap.unreachable_for == 7.0
    assert (snap.refusal.reason, snap.refusal.key_serial_remembered) == ("key_removed", 2)
    assert [la.name for la in snap.leads] == ["alice-web"], "the picture of before, stopped"
    grange.signers["mira-reader"] = (1, PUBLIC)
    assert src.poll_api()
    snap = src.snapshot()
    assert snap.reachable and snap.refusal is None and snap.unreachable_for is None


def test_a_clock_that_is_off_is_told_by_how_much(grange, tmp_path):
    grange.signers = {"mira-reader": (1, PUBLIC)}
    key = a_signer(grange, tmp_path, off=-300.0)
    src, _ = source(grange, signer=key)
    key.open(PASSPHRASE)
    assert not src.poll_api()
    refusal = src.snapshot().refusal
    assert refusal.reason == "signed_too_long_ago" and refusal.grange_clock - refusal.signed_at == 300_000


def test_a_refusal_with_a_number_no_grange_could_mean_is_one_with_no_number(grange, tmp_path):
    """Whatever answers on the port may say it. A time of hundreds of digits is no time: the
    window says the clocks are more than 60 s apart, and not by how much."""
    import stack
    grange.signers = {"mira-reader": (1, PUBLIC)}
    grange.refuses = (401, {"error": "the call was signed too far ahead", "refusal_reason": "signed_too_far_ahead",
                            "signed_at": int("9" * 401), "grange_clock": 1, "key_serial_remembered": int("9" * 4000)})
    key = a_signer(grange, tmp_path)
    src, _ = source(grange, signer=key)
    key.open(PASSPHRASE)
    assert not src.poll_api()
    snap = src.snapshot()
    refusal = snap.refusal
    assert refusal.reason == "signed_too_far_ahead" and refusal.grange_clock == 1
    assert refusal.signed_at is None and refusal.key_serial_remembered is None
    assert stack.refusal_words(snap)[0] == "this computer's clock is more than 60 s ahead of the grange's"
    assert len(stack.turned_away(snap, 200).plain) < 1200


def test_a_grange_that_stops_answering_at_all_is_no_longer_one_that_turns_the_viewer_away(grange):
    grange.signers = {}
    src, _ = source(grange)
    assert not src.poll_api() and src.snapshot().refusal is not None
    grange.close()
    assert not src.poll_api()
    snap = src.snapshot()
    assert not snap.reachable and snap.refusal is None


def test_a_stale_image_is_said_before_any_signature_is_looked_at(grange):
    """503 comes first (R5.46): a grange that is not running says so to a caller with no key too."""
    grange.signers, grange.stale = {}, STALE_BODY
    src, _ = source(grange)
    assert not src.poll_api()
    snap = src.snapshot()
    assert snap.refusing and snap.refusal is None


def test_a_grange_that_was_out_of_date_and_now_turns_the_viewer_away_is_out_of_date_no_longer(grange, tmp_path):
    """A grange is updated while the viewer is open: 503 while its image is out of date, then
    401 to a viewer whose key it has not heard of yet, as one that has just started has not.
    It looks at a signature only once its image is current (R5.46), so the 503 is over. What
    it said before the 503 is still not handed on."""
    grange.set_leads([lead("alice-web", 3)])
    devices(grange, dev("alice", 6))
    key = a_signer(grange, tmp_path)
    src, clock = source(grange, signer=key)
    assert key.open(PASSPHRASE).state == "ready"
    assert src.poll_api() and src.poll_tailnet() and len(src.snapshot().leads) == 1
    grange.stale = STALE_BODY                            # the tag moved
    assert not src.poll_api()
    clock.tick(600)
    assert src.snapshot().refusing
    grange.stale, grange.signers = None, {}              # make update: it runs, and remembers no key yet
    assert not src.poll_api()
    clock.tick(5)
    snap = src.snapshot()
    assert snap.refusal.reason == "no_key_entry" and not snap.reachable and snap.unreachable_for == 5.0
    assert not snap.refusing and not snap.me.image_stale and snap.me.stale_for is None
    assert snap.me.gid == "djp3" and snap.me.cursor == 0 and snap.me.groups == (), "who it is, and no more"
    assert snap.leads == [] and snap.peers == [] and snap.news == [] and not snap.has_tailnet
    grange.close()                                       # nor when nothing answers after that
    assert not src.poll_api()
    snap = src.snapshot()
    assert snap.refusal is None and not snap.me.image_stale and snap.leads == []


def test_a_grange_that_was_out_of_date_is_read_again_once_the_viewer_has_its_key(grange, tmp_path):
    grange.set_leads([lead("alice-web", 3)])
    devices(grange, dev("alice", 6))
    key = a_signer(grange, tmp_path)
    src, clock = source(grange, signer=key)
    assert key.open(PASSPHRASE).state == "ready"
    assert src.poll_api() and src.poll_tailnet()
    grange.stale = STALE_BODY
    assert not src.poll_api()
    grange.stale, grange.signers = None, {}
    assert not src.poll_api() and src.snapshot().refusal is not None
    grange.signers = {"mira-reader": (1, PUBLIC)}        # the key's entry has reached it
    assert src.poll_api()
    assert src.poll_tailnet(), "asked again the moment it is read, not a minute later"
    snap = src.snapshot()
    assert snap.reachable and snap.refusal is None and not snap.refusing
    assert [(la.name, la.count) for la in snap.leads] == [("alice-web", 3)] and snap.has_tailnet


def test_no_reader_asks_before_the_key_was_tried_so_none_is_held_back_for_want_of_it(grange, tmp_path):
    """Opening the key waits on the system's store, which may be asking the user. A reader that
    went ahead would have nothing to sign with, and the window would say so of a key that is fine."""
    class Slow(Store):
        def read_secret(self, name):
            time.sleep(0.4)
            return super().read_secret(name)

    grange.signers = {"mira-reader": (1, PUBLIC)}
    path = a_folder(tmp_path, an_entry())
    store = Slow({signing.secret_name(path): PASSPHRASE})
    key = signing.Signer(str(path), here=lambda: store)
    src = a_source(grange.port, agents_wait=0, signer=key)
    src.start()
    try:
        time.sleep(0.2)
        assert grange.requests == [] and src.snapshot().signing.state == "unopened"
        deadline = time.monotonic() + 5
        while not src.snapshot().reachable and time.monotonic() < deadline:
            time.sleep(0.05)
        snap = src.snapshot()
        assert snap.reachable and snap.signing.state == "ready" and snap.signing.kept == "the stand-in"
        assert len(grange.signed) == len(grange.requests) > 0
    finally:
        src.stop()


def test_a_source_that_is_stopped_while_its_key_is_being_opened_asks_nothing(grange, tmp_path):
    class Stuck(Store):
        def read_secret(self, name):
            time.sleep(0.5)
            return (), "the stand-in did not answer"

    key = signing.Signer(str(a_folder(tmp_path, an_entry())), here=Stuck)
    src = a_source(grange.port, agents_wait=0, signer=key)
    src.start()
    src.stop()
    time.sleep(0.8)
    assert grange.requests == []
