# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""The demo source: the simulation's scripted moments as model.Snapshots of a grange of
agent-grange 1.3.0, its controls, and that it passes on only what a grange and its sidecar
could know."""
from __future__ import annotations

import base64
import dataclasses
import json
import pathlib
import re
import time

import pytest

import demo
import demosim
from demo import DemoSource
from model import DEFAULT_PORT, PROTO, ROLES, SIDECAR_STATES, Snapshot

ORIGINAL_INCARNATION = 1795040341941
REJECTED = {"proto", "group", "superuser", "identity", "key", "statement", "overflow"}
KINDS = {"started", "ended", "state", "on", "off"}       # what the news tells of


def at(t: float, **kw) -> Snapshot:
    """The snapshot t seconds into the loop; nothing moves by itself (start() is never called)."""
    return DemoSource(start=t, **kw).snapshot()


def peer(snap: Snapshot, name: str):
    found = [p for p in snap.peers if p.name == name]
    assert len(found) == 1, f"{name}: {len(found)} columns"
    return found[0]


def lead(snap: Snapshot, name: str):
    """One lead agent as the grange knows it, or None when it remembers no key for it."""
    found = [known for known in snap.leads if known.name == name]
    assert len(found) <= 1, f"{name}: listed {len(found)} times"
    return found[0] if found else None


def told(snap: Snapshot, name: str) -> list:
    """What the news says of one lead agent, oldest first: (kind, agents, note)."""
    return [(c.kind, c.agents, c.note) for c in snap.news if c.lead == name]


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


# ---------------------------------------------------------------------------------- the shape
def test_a_snapshot_says_it_is_a_demo_with_everything_filled():
    snap = at(100)
    assert snap.demo and snap.has_mesh and snap.has_tailnet and snap.reachable and snap.ever_reached
    assert snap.port == DEFAULT_PORT and snap.unreachable_for is None
    assert snap.loop == "1m40 into the loop"
    me = snap.me
    assert (me.gid, me.address) == ("djp3", "100.64.0.5:7789")
    assert (me.group, me.groups, me.proto) == ("default", ("default",), 4) and PROTO == 4
    assert me.incarnation == ORIGINAL_INCARNATION and me.cursor > 1
    # its entry: a heartbeat every ten seconds since the incarnation, which is the clock on the wall at its start
    assert me.counter == pytest.approx((demosim.EPOCH_MS + 100_000 - me.incarnation) / 10_000, abs=1.5)
    assert me.statements_put > 0 and 0 <= me.last_put_age <= demosim.RESIGN_S, "two lead agents on this Mac sign in turn"
    assert me.sent is not None and set(me.rejected) == REJECTED
    assert me.peers_discovered == len(snap.peers) and me.neighbours == 5 and me.longpolls == 1
    assert not me.image_stale and me.built == me.tag_commit
    assert snap.sidecar.home_derp == "headscale" and snap.sidecar.home_region == 999
    assert snap.sidecar.derp_ms is None, "no grange measures the way to its relay, so the demo shows none"
    assert not hasattr(snap, "docker")
    assert set(snap.sidecar.path_bytes) <= {"direct", "derp"} and snap.sidecar.path_bytes["direct"] > 0
    assert snap.raw is None, "nobody's gossip message is asked for until a pane shows one"


def test_each_link_is_one_column_with_every_layer():
    snap = at(100)
    assert len({p.key for p in snap.peers}) == len(snap.peers)
    alice = peer(snap, "alice")
    assert alice.key == alice.address == "100.64.0.6:7789" and alice.hostname == "grange-alice"
    assert alice.bound is True and alice.carries is True
    assert alice.tailnet.online and alice.tailnet.path == "direct" and alice.tailnet.endpoint
    assert alice.tailnet.rtt_ms > 0 and 0 <= alice.tailnet.rtt_age <= demosim.DISCOVERY_S
    assert 0 <= alice.tailnet.handshake_age
    assert alice.gossip.role == "successor" and not alice.gossip.failing
    assert alice.gossip.last_ok_age is not None and alice.gossip.last_fail_age is None
    assert alice.report is not None and alice.gone is None
    assert alice.report.counter >= 1 and alice.report.incarnation > 0 and alice.report.held_for > 3600
    assert 0 <= alice.report.seen_age <= demosim.EXPIRE_S
    ivan = peer(snap, "ivan")
    assert ivan.tailnet.path == "derp" and ivan.tailnet.relay == "headscale" and ivan.tailnet.endpoint == ""
    assert {p.gossip.role for p in snap.peers} <= set(ROLES)
    assert sum(p.gossip.role == "successor" for p in snap.peers) == 1


# ----------------------------------------------------------------------------- the lead agents
def test_every_teammates_mac_runs_a_lead_agent_and_alices_and_this_one_run_two():
    sim = demosim.Sim()
    macs: dict = {}
    for la in sim.team_leads.values():
        macs.setdefault(la.home, []).append(la.lid)
        assert la.lid == demosim.lead_id(la.home, la.project) == f"{la.home}-{la.project}"
        assert la.project in demosim.PROJECTS
    assert set(macs) == set(sim.team), "each teammate's Mac runs at least one"
    assert {home for home, ids in macs.items() if len(ids) == 2} == {"alice", "djp3"}
    assert not set(sim.team_leads) & set(sim.team), "a lead agent's id is never a grange's"
    # the board lists those whose Macs are there at the start, in order of id; judy's speaks in another group
    there = sorted(la.lid for la in sim.team_leads.values() if la.home not in ("carol", "judy"))
    snap = at(0)
    assert [known.name for known in snap.leads] == there and len(there) == 14
    assert all(known.held and known.key_serial == 1 and known.statement_serial > 0 for known in snap.leads)
    assert sum(known.count for known in snap.leads) == sum(n for home, _, n in demosim.LEADS if home not in ("carol", "judy"))


def test_a_lead_agents_id_is_made_in_one_place(monkeypatch):
    monkeypatch.setattr(demosim, "lead_id", lambda gid, project: f"lead-for-{project}-of-{gid}")
    snap = at(70)
    assert len(snap.leads) == 14 and all(known.name.startswith("lead-for-") for known in snap.leads)
    assert not lead(snap, "lead-for-web-of-alice").held, "the scripted moments follow: its key was replaced at 68"
    assert lead(at(76), "lead-for-web-of-alice").held


def test_the_board_names_as_many_agents_as_each_statement_lists():
    source = DemoSource(start=0)
    for _ in range(0, 485, 5):
        snap = source.snapshot()
        held = {lid: known.held for lid, known in source.sim.leads.items() if known.held is not None}
        assert {known.name: known.count for known in snap.leads if known.held} == {lid: len(s.agents) for lid, s in held.items()}
        assert [known.name for known in snap.leads] == sorted(
            lid for lid, known in source.sim.leads.items() if not known.removed)
        for known in snap.leads:
            if not known.held:
                continue
            assert len(known.agents) == known.count
            assert all(a.name and a.state in demosim.STATES for a in known.agents)
            assert all(known.name.startswith(a.account + "-") for a in known.agents), "its agents are its teammate's"
            assert len({a.name for a in known.agents}) == len(known.agents)
        ages = [c.age for c in snap.news]
        assert ages == sorted(ages, reverse=True) and all(c.kind in KINDS for c in snap.news)
        source.advance(5)


def test_a_statement_runs_down_and_is_signed_again_long_before_it_expires():
    """dave's lead agent is in no scripted moment: it signs a statement that stands for 60 s,
    and signs again every 20 s, or sooner when its agents change."""
    source = DemoSource(start=0)
    serials, lefts, last = [], [], None
    for _ in range(190):
        source.advance(1)
        dave = lead(source.snapshot(), "dave-api")
        assert dave.held and dave.key_serial == 1
        assert 0 < dave.left <= dave.term <= demosim.TERM_S + 1e-9
        if last is not None and dave.statement_serial == last.statement_serial:
            assert dave.left == pytest.approx(last.left - 1.0) and dave.term == last.term, "it runs down by the clock"
        elif last is not None:
            assert dave.statement_serial > last.statement_serial and dave.left > last.left
        serials.append(dave.statement_serial)
        lefts.append(dave.left)
        last = dave
    assert len(set(serials)) >= 190 // demosim.RESIGN_S, "signed again at a third of its term at the latest"
    assert min(lefts) > demosim.TERM_S - demosim.RESIGN_S - 15, "the new one arrives by repair, a few seconds on"
    assert demosim.TERM_S == 60.0 and demosim.RESIGN_S == 20.0


def test_a_statement_signed_again_moves_no_cursor_and_is_no_news():
    """Up to 195 s, while this grange answers: the cursor moves exactly when there is news, and
    statements are put and taken in between without either."""
    source = DemoSource(start=0)
    before = source.snapshot()
    quiet_puts = quiet_refreshes = 0
    for _ in range(195):
        source.advance(1)
        snap = source.snapshot()
        moved = snap.me.cursor != before.me.cursor
        assert moved == (len(snap.news) != len(before.news))
        if not moved:
            quiet_puts += snap.me.statements_put - before.me.statements_put
            was = {known.name: known.statement_serial for known in before.leads}
            quiet_refreshes += sum(known.statement_serial > was.get(known.name, 0) for known in snap.leads)
            assert [(k.name, k.agents) for k in snap.leads] == [(k.name, k.agents) for k in before.leads]
        before = snap
    assert quiet_puts >= 5, "this Mac's lead agents signed again"
    assert quiet_refreshes >= 30, "and so did the others, which reached this grange by repair"


def test_a_changed_statement_put_here_is_pushed_to_every_neighbour_and_one_signed_again_to_none():
    sim = demosim.Sim()
    sim.advance(100.0)
    puts = [e for e in sim.events if e.kind == "put"]
    assert {e.peer for e in puts} == {"djp3-web", "djp3-infra"} and all(e.status == 204 for e in puts)
    changed = [e for e in puts if e.carried[0][2] == "change"]
    again = [e for e in puts if e.carried[0][2] == "refresh"]
    assert changed and again and len(changed) + len(again) == len(puts)
    assert any(e.t == 20.0 and e.peer == "djp3-web" for e in changed), "the scripted one"

    def pushed(put) -> list:
        """The pushes that carried one statement on from its put."""
        lid, serial, _ = put.carried[0]
        return [e for e in sim.events if e.kind == "push-out" and e.note == "a change put here"
                and e.carried == ((lid, serial, ""),)]

    assert all(len(pushed(e)) == demosim.FANOUT for e in changed)
    assert all(pushed(e) == [] for e in again)
    # a refresh reaches the others by repair: in the push that follows one this grange asked for
    followed = [x for e in sim.events if e.kind == "push-out" and e.note == "follow-up" for x in e.carried]
    assert any((e.carried[0][0], e.carried[0][1], "") in followed for e in again)


def test_kenjis_lead_agent_stops_and_its_statement_runs_out_at_170_until_it_signs_again_at_190():
    last = lead(at(125), "kenji-billing")
    assert last.held and last.left == pytest.approx(45.0), "signed at 110, to stand for 60 s"
    nearly = at(165)
    kenji = lead(nearly, "kenji-billing")
    assert kenji.left == pytest.approx(5.0) and kenji.statement_serial == last.statement_serial and kenji.count == last.count
    assert peer(nearly, "kenji").report is not None and not peer(nearly, "kenji").gossip.failing, "his grange is fine"
    assert lead(at(169.5), "kenji-billing").held
    out = at(171)
    kenji = lead(out, "kenji-billing")
    assert not kenji.held and (kenji.left, kenji.term, kenji.count, kenji.agents) == (None, None, None, None)
    assert (kenji.key_serial, kenji.statement_serial) == (1, last.statement_serial), "its key and its serials are remembered"
    assert told(out, "kenji-billing")[-1] == ("off", last.count, "its statement expired")
    assert peer(out, "kenji").report is not None, "and his grange is still on the list: the two are apart"
    back = at(192)
    kenji = lead(back, "kenji-billing")
    assert kenji.held and kenji.statement_serial == last.statement_serial + 1 and kenji.left > 55
    assert told(back, "kenji-billing")[-1] == ("on", kenji.count, "")


def test_a_lead_agents_key_is_replaced_and_it_is_off_the_board_until_it_signs_with_the_new_one():
    before, between, after = at(67), at(70), at(76)
    old = lead(before, "alice-web")
    assert old.held and old.key_serial == 1 and old.left > 25, "its statement had not run out"
    gone = lead(between, "alice-web")
    assert (gone.key_serial, gone.statement_serial) == (2, 0), "the new key, and nothing signed with it yet"
    assert not gone.held and (gone.left, gone.term, gone.count, gone.agents) == (None, None, None, None)
    assert told(between, "alice-web")[-1] == ("off", old.count, "its key was replaced")
    back = lead(after, "alice-web")
    assert back.held and (back.key_serial, back.statement_serial) == (2, 1) and back.left > 55
    assert told(after, "alice-web")[-2:] == [("off", old.count, "its key was replaced"), ("on", back.count, "")]
    for snap in (before, between, after):
        other = lead(snap, "alice-api")
        assert other.held and other.key_serial == 1, "the other lead agent on her Mac has its own key"
    assert lead(at(195), "alice-web").key_serial == 2
    assert lead(at(240 + 76), "alice-web").key_serial == 3, "and each loop gives it the next serial"


def test_carols_lead_agent_is_given_a_key_signs_stops_and_has_its_key_removed():
    assert lead(at(79), "carol-docs") is None, "no key is remembered for it before she joins"
    keyed = lead(at(80.5), "carol-docs")
    assert (keyed.key_serial, keyed.statement_serial) == (1, 0) and not keyed.held, "a key and no statement: on no board"
    joined = at(90)
    carol = lead(joined, "carol-docs")
    assert carol.held and carol.count == 2 and {a.account for a in carol.agents} == {"carol"}
    assert told(joined, "carol-docs") == [("on", 2, "")]
    had = lead(at(234), "carol-docs").count
    stopping = at(240)                                              # she stops it and runs make down at 235
    carol = lead(stopping, "carol-docs")
    assert carol.held and carol.count == 0 and carol.agents == [], "a statement that lists nobody is still a statement"
    assert peer(stopping, "carol").report is None, "her grange left the list at once"
    assert had > 0 and [c.kind for c in stopping.news if c.lead == "carol-docs" and c.age < 5.5] == ["ended"] * had
    assert lead(at(249), "carol-docs").held, "that one stands for a minute"
    source = DemoSource(start=251)                                  # the super user removes its key at 250
    gone = source.snapshot()
    assert lead(gone, "carol-docs") is None, "a lead agent whose key was removed is nobody the window shows"
    assert told(gone, "carol-docs")[-1] == ("off", 0, "its key was removed")
    known = source.sim.leads["carol-docs"]
    assert (known.removed, known.key_serial, known.statement_serial, known.held) == (True, 2, 0, None), \
        "the grange remembers the removal as its newest entry"
    assert lead(at(240 + 79), "carol-docs") is None, "and it stays away until it is given a key again"
    again = lead(at(240 + 90), "carol-docs")
    assert again.held and (again.key_serial, again.count) == (3, 2), "the next day: a key with the next serial"
    assert told(at(240 + 90), "carol-docs")[-2:] == [("off", 0, "its key was removed"), ("on", 2, "")]


def test_a_lead_agent_whose_key_was_removed_is_counted_and_listed_nowhere():
    source = DemoSource(start=255)
    snap = source.snapshot()
    assert source.sim.leads["carol-docs"].removed
    assert "carol-docs" not in [known.name for known in snap.leads]
    for known in snap.leads:                                        # the message of every lead agent that is shown
        source.watch(known.name)
        raw = source.snapshot().raw
        group = json.loads(raw.text)["group"]
        assert "carol-docs" not in group["lead_agent_digest"] and "carol-docs" not in raw.text
        assert raw.left_out == 1, "and the pane is told that one entry of the digest is not shown"
        assert sorted(group["lead_agent_digest"]) == [k.name for k in snap.leads]
    before = DemoSource(start=165)                                  # the first loop: nobody's key is removed yet
    before.watch("alice-web")
    assert before.snapshot().raw.left_out == 0


def test_a_removal_is_a_key_entry_with_no_key_in_the_message_the_grange_would_send():
    """What a grange answers for a lead agent whose key was removed (R4.23): its digest lists it
    with the removal's serial, its key entry has null for the key, and it holds no statement. The
    demo never shows that message, since nobody can pick such a lead agent."""
    source = DemoSource(start=255)
    source.snapshot()
    group = demo.message(source.sim, "carol-docs")["group"]
    assert group["lead_agent_digest"]["carol-docs"] == [2, 0]
    (entry,) = group["key_entries"]
    assert entry["signed"] == {"format_version": 1, "group": "default", "lead_agent": "carol-docs", "key_serial": 2,
                               "public_key": None}
    assert group["lead_agent_statements"] == []
    source.watch("carol-docs")
    assert source.snapshot().raw is not None, "the source answers whoever it is told to watch"


def test_franks_lead_agent_goes_off_the_board_by_its_statements_time_and_his_grange_off_the_list_by_its_own():
    """His lid closes at 35, and his lead agent sleeps with the Mac. Its last statement expires at
    78; his grange's entry, last refreshed at 28, expires at 88. Neither waits for the other."""
    count = lead(at(77), "frank-infra").count
    between = at(85)
    frank = lead(between, "frank-infra")
    assert not frank.held and frank.key_serial == 1
    assert told(between, "frank-infra")[-1] == ("off", count, "its statement expired")
    assert peer(between, "frank").report is not None and peer(between, "frank").report.seen_age > 50
    assert peer(at(90), "frank").report is None and not lead(at(90), "frank-infra").held


def test_bobs_lead_agents_statement_stands_while_his_grange_restarts():
    """Down at 125, back with a new incarnation at 131. A statement depends on no one grange."""
    for t in (124, 128, 133, 140):
        assert lead(at(t), "bob-docs").held
    after = at(140)
    assert peer(after, "bob").back_kind == "restart" and peer(after, "bob").report.held_for < 10
    assert not any(c.kind in ("on", "off") for c in after.news if c.lead == "bob-docs")


def test_miras_lead_agent_has_nowhere_to_put_while_her_image_is_stale_so_its_statement_runs_out():
    stale, later = lead(at(165), "mira-web"), lead(at(195), "mira-web")
    assert stale.held and later.held and later.statement_serial == stale.statement_serial
    assert later.left == pytest.approx(stale.left - 30.0) and later.left < 20
    assert not lead(at(225), "mira-web").held, "it expired while this grange was away, so its first repairs brought none"
    back = at(238)                                                  # she updates at 230
    assert lead(back, "mira-web").held and told(back, "mira-web")[-1][0] == "on"


# ---------------------------------------------------------------------------- scripted moments
def test_frank_times_out_whether_or_not_the_mark_is_on():
    """Lid closed at 35: the hint stays online, exchanges time out, each discovery refresh
    clears the mark and the next attempt sets it again."""
    unmarked, marked = peer(at(61), "frank"), peer(at(70), "frank")
    for frank in (unmarked, marked):
        assert frank.tailnet.online is True                 # headscale has not noticed
        assert frank.gossip.failing and frank.gossip.last_status is None and frank.gossip.last_note == "timeout"
        assert frank.report is not None and frank.report.seen_age > 20      # still on the list, ageing
    assert unmarked.gossip.failed is False and unmarked.gossip.role != "outside"
    assert marked.gossip.failed is True and marked.gossip.role == "outside"
    assert marked.gossip.fails >= 2
    assert any(e.kind == "mark" and e.peer == "frank" and e.status is None for e in at(70).events)


def test_judy_carries_another_group_so_each_side_is_refused_once_and_asks_no_more():
    """Her build is discovered at 60 and carries proto-judy alone. Until it has said so it is
    taken to carry this group, and is live by its hint; after one 409 it is known not to."""
    found = peer(at(62), "judy")
    assert found.bound is False and found.hostname == "grange-judy" and found.key == "100.64.0.14:7789"
    assert found.carries is None and found.gossip.role != "outside" and found.gossip.fails == 0
    for t in (165, 195):
        snap = at(t)
        judy = peer(snap, "judy")
        assert judy.bound is False and judy.carries is False
        assert judy.tailnet.online is True and judy.tailnet.path == "direct"
        assert judy.gossip.role == "outside" and judy.gossip.failed is False, "outside the live set, and not marked"
        assert judy.gossip.fails == 1 and sum(judy.gossip.sent.values()) == 1, "asked once"
        assert judy.gossip.last_status == 409
        assert judy.gossip.last_note == "this grange does not carry the group 'default'"
        assert judy.gossip.last_ok_age is None and judy.report is None and judy.gone is None
        assert snap.me.rejected["group"] == 1, "and she asked this grange once"
        refused = [e for e in snap.events if e.status == 409]
        assert [(e.kind, e.note) for e in refused] == [("refused", "this grange does not carry the group 'proto-judy'")]
        assert snap.strangers == [] or all(e.status != 409 for e in snap.strangers), "she is a discovered address"
        assert not any(e.kind == "mark" and e.peer in ("judy", judy.address) for e in snap.events)
        assert lead(snap, "judy-billing") is None, "nothing of her group comes here"
    assert not any(p.name == "judy" for p in at(245).peers), "she stops her build at 225"


def test_no_control_at_95():
    snap = at(95)
    assert snap.reachable and snap.sidecar.state == "no-control"
    assert snap.sidecar.since == pytest.approx(7.0) and snap.sidecar.backend == "Running"
    assert any("coordination" in h for h in snap.sidecar.health)
    assert not any(p.tailnet.stale for p in snap.peers)             # tunnels and status keep working
    assert any(e.kind == "sidecar" and not e.ok for e in snap.events)
    frank = peer(snap, "frank")                                     # expired at 88
    assert frank.report is None and frank.gone.kind == "expired"
    assert frank.gone.age == pytest.approx(7.0) and frank.gone.forget_left == pytest.approx(593.0)
    carol = peer(snap, "carol")                                     # discovered at 90, not yet named
    assert carol.bound is False and carol.carries is None and carol.report is None and carol.gossip.last_ok_age is None


def test_no_socket_at_120_stales_the_tailnet_and_refuses_at_the_whois_check():
    snap = at(120)
    assert snap.reachable and snap.sidecar.state == "no-socket" and snap.sidecar.since == pytest.approx(8.0)
    assert snap.peers and all(p.tailnet.stale for p in snap.peers)
    assert all(p.tailnet.online is not None for p in snap.peers)    # the last known hint stays
    assert snap.me.rejected["identity"] > 0
    refused = [e for e in snap.events if e.kind == "refused" and e.status == 403]
    assert refused and all("whois" in e.note for e in refused)
    assert snap.strangers == []                                     # every refusal is from a peer
    alice = peer(snap, "alice")                                     # outgoing still works
    assert not alice.gossip.failing and alice.gossip.last_ok_age < 15
    assert alice.tailnet.rtt_age == pytest.approx(30.0)             # taken at 90: the refresh at 120 failed
    assert all(known.left > 0 for known in snap.leads if known.held), "and its repairs still bring the statements"
    assert not any(p.tailnet.stale for p in at(135).peers)          # the socket is back at 132


def test_mira_kenji_bob_and_the_stranger_at_165():
    snap = at(165)
    mira = peer(snap, "mira")
    assert mira.tailnet.online and mira.gossip.failed and mira.gossip.last_status == 503
    assert mira.gossip.last_note == "image out of date" and mira.gossip.last_ok_age > mira.gossip.last_fail_age
    assert mira.report is not None and mira.report.seen_age > 5     # ageing towards expiry
    kenji = peer(snap, "kenji")
    assert kenji.report is not None and not kenji.gossip.failing    # it is his lead agent that stopped
    bob = peer(snap, "bob")
    assert bob.back_kind == "restart" and 25 < bob.back_age <= 60
    assert bob.report.held_for == pytest.approx(bob.back_age)       # a new incarnation, held since then
    assert bob.report.incarnation == demosim.EPOCH_MS + 131_000 and bob.report.counter < 10
    tobias = peer(snap, "tobias")
    assert tobias.tailnet.path == "direct"
    moved = [e for e in snap.events if e.kind == "path" and e.peer == "tobias"]
    assert [e.ok for e in moved] == [False, True]                   # to DERP at 50, direct again at 140
    assert [(e.peer, e.status) for e in snap.strangers] == [("100.64.0.40", 403)]
    assert snap.sidecar.state == "ok" and not any(p.tailnet.stale for p in snap.peers)


def test_unreachable_at_203():
    before, snap = at(197), at(203)                                 # the sidecar container stops at 196
    assert snap.reachable is False and snap.unreachable_for == pytest.approx(7.0)
    assert snap.sidecar.state == "unknown" and snap.sidecar.state in SIDECAR_STATES
    # what the grange last said stays as it was, while nothing can ask it
    assert [p.key for p in snap.peers] == [p.key for p in before.peers]
    assert snap.me.cursor == before.me.cursor and snap.me.incarnation == ORIGINAL_INCARNATION
    assert snap.me.counter == before.me.counter and snap.me.rejected == before.me.rejected
    assert [p.report is not None for p in snap.peers] == [p.report is not None for p in before.peers]
    assert [p.gossip.fails for p in snap.peers] == [p.gossip.fails for p in before.peers]
    # and its times stop where it stopped answering: no statement runs down unseen
    assert snap.leads == before.leads and snap.news == before.news and snap.watched == before.watched
    assert snap.me == before.me and [p.report for p in snap.peers] == [p.report for p in before.peers]
    assert snap.raw is None


def test_make_up_at_211_starts_the_grange_afresh():
    before, snap = at(195), at(216)
    assert snap.reachable and snap.unreachable_for is None and snap.sidecar.state == "ok"
    assert snap.me.incarnation == demosim.EPOCH_MS + 211_000 != ORIGINAL_INCARNATION
    assert snap.me.cursor < before.me.cursor and snap.me.cursor < 20
    assert snap.me.counter <= 2 and snap.me.statements_put <= 2 and sum(snap.me.rejected.values()) == 0
    assert any(e.kind == "restart" and e.peer == "djp3" for e in snap.events)
    unbound = [p for p in snap.peers if p.bound is False]
    assert unbound and all(p.report is None and p.gone is None and p.carries is None for p in unbound)
    assert all(p.gossip.last_fail_age is None for p in snap.peers)  # a new grange remembers no failure
    assert all(p.tailnet.rtt_age == pytest.approx(5.0) for p in snap.peers)   # measured at startup
    assert sum(p.bound is True for p in at(240).peers) > len(snap.peers) - len(unbound)
    # it kept no key and no statement: its first repairs brought back every key and every statement that stands
    assert [known.name for known in snap.leads] == [known.name for known in before.leads]
    assert sum(known.held for known in snap.leads) >= 13
    assert all(known.term <= demosim.TERM_S - 5 for known in snap.leads
               if known.held and known.statement_serial == lead(before, known.name).statement_serial), \
        "one it had before is measured from when it came this time"


def test_carol_leaves_on_purpose_and_then_goes_offline():
    carol = peer(at(250), "carol")                                  # make down at 235
    assert carol.report is None and carol.gone.kind == "left" and carol.gone.age == pytest.approx(14.8, abs=1)
    carol = peer(at(285), "carol")                                  # the hint catches up at the 270 refresh
    assert carol.tailnet.online is False and carol.tailnet.path is None


# ------------------------------------------------------------------------- the gossip message
GROUP_KEYS = ["name", "group_superuser_public_key_hash", "sending_grange", "granges", "lead_agent_digest",
              "key_entries", "lead_agent_statements"]


def made_up(text: str, bytes_: int) -> bool:
    """Base64 of that many bytes in its one spelling (R4.11), which says that it is made up."""
    raw = base64.b64decode(text, validate=True)
    return len(raw) == bytes_ and base64.b64encode(raw).decode() == text and text.startswith("made/up/") \
        and "demodemodemo" in text


def test_the_gossip_message_of_the_lead_agent_watched_is_one_of_protocol_4():
    source = DemoSource(start=165)
    source.watch("alice-web")
    snap = source.snapshot()
    assert (snap.raw.lead, snap.raw.state, snap.raw.age, snap.raw.note) == ("alice-web", "ok", 0.0, "")
    body = json.loads(snap.raw.text)
    assert list(body) == ["proto", "group"] and body["proto"] == 4
    group = body["group"]
    assert list(group) == GROUP_KEYS
    assert (group["name"], group["sending_grange"]) == ("default", "djp3")
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", group["group_superuser_public_key_hash"])
    # its whole list of granges, its own entry first, and its whole digest of lead agents
    assert list(group["granges"])[0] == "djp3"
    assert group["granges"] == {"djp3": [snap.me.incarnation, snap.me.counter, False],
                                **{p.name: [p.report.incarnation, p.report.counter, False]
                                   for p in snap.peers if p.report is not None}}
    assert list(group["lead_agent_digest"]) == [known.name for known in snap.leads]
    assert group["lead_agent_digest"] == {known.name: [known.key_serial, known.statement_serial] for known in snap.leads}
    # that lead agent's key entry, in the shape of 4.4
    alice = lead(snap, "alice-web")
    [entry] = group["key_entries"]
    assert list(entry) == ["signed", "sig"]
    assert list(entry["signed"]) == ["format_version", "group", "lead_agent", "key_serial", "public_key"]
    assert {k: v for k, v in entry["signed"].items() if k != "public_key"} == {
        "format_version": 1, "group": "default", "lead_agent": "alice-web", "key_serial": 2}
    scheme, _, key = entry["signed"]["public_key"].partition(":")
    assert scheme == "ml-dsa-44" and len(key) == 1752 and made_up(key, 1312)
    assert len(entry["sig"]) == 3228 and made_up(entry["sig"], 2420)
    # and its statement, in the shape of 4.5
    [statement] = group["lead_agent_statements"]
    assert list(statement) == ["signed", "sig"] and len(statement["sig"]) == 3228 and made_up(statement["sig"], 2420)
    signed = statement["signed"]
    assert list(signed) == ["format_version", "group", "lead_agent", "key_serial", "statement_serial", "expires_at", "agents"]
    assert (signed["format_version"], signed["group"], signed["lead_agent"]) == (1, "default", "alice-web")
    assert (signed["key_serial"], signed["statement_serial"]) == (alice.key_serial, alice.statement_serial)
    assert isinstance(signed["expires_at"], int)
    assert (signed["expires_at"] - (demosim.EPOCH_MS + 165_000)) / 1000 == pytest.approx(alice.left, abs=0.001)
    assert signed["agents"] == [{"github_account": "alice", "agent_name": a.name, "state": a.state} for a in alice.agents]
    assert statement["sig"] != entry["sig"], "what the lead agent signed and what the super user signed"


def test_the_gossip_message_holds_less_when_the_grange_holds_less():
    source = DemoSource(start=165)
    whole = None
    for name, keys, statements in (("frank-infra", 1, 0),          # a key, and a statement that expired
                                   ("zoe-web", 0, 0)):              # nobody the grange has heard of
        source.watch(name)
        snap = source.snapshot()
        group = json.loads(snap.raw.text)["group"]
        assert (snap.raw.lead, snap.raw.state) == (name, "ok"), "it answers 200 either way (R5.36)"
        assert (len(group["key_entries"]), len(group["lead_agent_statements"])) == (keys, statements)
        assert list(group) == GROUP_KEYS and len(group["granges"]) == 12 and len(group["lead_agent_digest"]) == 15
        assert whole in (None, (group["granges"], group["lead_agent_digest"])), "the list and the digest are whole"
        whole = group["granges"], group["lead_agent_digest"]
    assert "zoe-web" not in whole[1] and whole[1]["frank-infra"][0] == 1
    source.watch(None)
    assert source.snapshot().raw is None
    source.watch("alice-web")
    source.advance(38)                                              # to 203: nothing answers
    assert source.snapshot().raw is None


def test_choosing_a_group_changes_nothing_for_the_demos_grange_carries_one():
    source = DemoSource(start=100)
    before = dataclasses.asdict(source.snapshot())
    for group in ("default", "staging", None):
        source.choose(group)
        assert dataclasses.asdict(source.snapshot()) == before


# ------------------------------------------------------------------------------- invariants
def test_a_sweep_of_two_loops_holds_together():
    source = DemoSource(start=0)
    for _ in range(0, 485, 5):
        snap = source.snapshot()
        assert len({p.key for p in snap.peers}) == len(snap.peers)
        ages = [e.age for e in snap.events]
        assert ages == sorted(ages, reverse=True) and all(0 <= a <= demo.WINDOW for a in ages)
        assert all(e.kind in demo.KEPT for e in snap.events)
        assert all(e.kind == "refused" for e in snap.strangers)
        names = {x for p in snap.peers for x in (p.name, p.address)}
        assert not any(e.peer in names for e in snap.strangers)
        assert snap.sidecar.state in SIDECAR_STATES
        assert snap.reachable == (snap.unreachable_for is None)
        assert (snap.me.group, snap.me.groups, snap.me.proto) == ("default", ("default",), 4)
        assert set(snap.me.rejected) == REJECTED
        for p in snap.peers:
            assert p.tailnet is not None and p.gossip is not None and p.gossip.role in ROLES
            assert not (p.report is not None and p.gone is not None)
            assert p.bound or (p.report is None and p.gone is None)
            assert p.tailnet.handshake_age >= 0 and p.tailnet.rtt_age >= 0
            assert (p.tailnet.path is None) == (p.tailnet.online is False)
            assert (p.back_kind == "") == (p.back_age is None)
            if p.report is not None:
                assert 0 <= p.report.seen_age <= demosim.EXPIRE_S + 1
                assert p.report.counter >= 1 and p.report.held_for >= 0
            if p.gossip.last_fail_age is None:
                assert p.gossip.last_status is None and p.gossip.last_note == ""
            if p.carries is False:                                  # known to carry other groups: left alone, unmarked
                assert p.gossip.role == "outside" and not p.gossip.failed and p.report is None
            if p.report is not None or p.gossip.last_ok_age is not None:
                assert p.carries is True
        assert [known.name for known in snap.leads] == sorted(known.name for known in snap.leads)
        for known in snap.leads:
            assert known.key_serial >= 1 and known.statement_serial >= 0
            if known.held:
                assert 0 < known.left <= known.term <= demosim.TERM_S + 1e-9 and known.statement_serial >= 1
                assert known.count == len(known.agents)
            else:
                assert (known.left, known.term, known.count, known.agents) == (None, None, None, None)
        assert snap.watched is not None and all(c.age <= snap.watched for c in snap.news)
        source.advance(5)


def test_the_same_seed_plays_the_same_snapshots():
    one, two = DemoSource(start=0), DemoSource(start=0)
    one.watch("erin-infra")
    two.watch("erin-infra")
    for _ in range(12):
        one.advance(37.5)
        two.advance(37.5)
        assert dataclasses.asdict(one.snapshot()) == dataclasses.asdict(two.snapshot())
    other = DemoSource(start=450, seed=8)
    assert dataclasses.asdict(other.snapshot()) != dataclasses.asdict(one.snapshot())


def test_spot_values_pin_the_simulation_at_165():
    """Whatever changes the simulation on purpose changes these with it."""
    sim = demosim.Sim()
    sim.advance(165.0)
    assert sim.me.cursor == 966 and dict(sim.me.rejected) == {
        "proto": 0, "group": 1, "superuser": 0, "identity": 32, "key": 0, "statement": 0, "overflow": 0}
    assert sorted(sim.entries) == ["alice", "bob", "carol", "dave", "erin", "grace", "heidi", "ivan",
                                   "kenji", "mira", "tobias"]
    assert sorted(lid for lid, known in sim.leads.items() if known.held is None) == ["frank-infra"]
    assert {lid: known.key_serial for lid, known in sim.leads.items() if known.key_serial != 1} == {"alice-web": 2}


# ---------------------------------------------------------------------------------- the news
def test_a_demo_started_into_the_loop_already_has_its_news():
    snap = at(100)
    assert snap.watched == pytest.approx(100, abs=1) and len(snap.news) > 10
    assert {c.kind for c in snap.news} == KINDS
    assert any(c.lead.startswith("djp3-") for c in snap.news), "this Mac's own lead agents are on the board too"
    assert all(c.note == "" for c in snap.news if c.kind != "off")
    assert {c.note for c in snap.news if c.kind == "off"} == {"its statement expired", "its key was replaced"}
    assert told(snap, "carol-docs")[:1] == [("on", 2, "")]
    assert [c for c in snap.news if c.lead in ("judy", "judy-billing")] == []


def test_every_change_in_the_news_is_one_the_board_shows():
    """Played forward from the start, the news accounts for the board: who started, ended and
    changed state adds up to who is there now."""
    source = DemoSource(start=0)
    held = {known.name: {a.name: a.state for a in known.agents} for known in source.snapshot().leads if known.held}
    source.advance(190)                                  # up to just before this grange goes down
    snap = source.snapshot()
    assert len(snap.news) < 200, "nothing has been dropped yet"
    for c in snap.news:
        if c.kind == "off":
            assert len(held.pop(c.lead)) == c.agents
        elif c.kind == "on":
            held[c.lead] = None                          # its agents came with it, unnamed in the news
        elif held.get(c.lead) is not None:
            agents = held[c.lead]
            if c.kind == "started":
                assert c.name not in agents
                agents[c.name] = c.after
            elif c.kind == "ended":
                assert agents.pop(c.name) == c.before
            else:
                assert agents[c.name] == c.before and c.before != c.after
                agents[c.name] = c.after
    assert set(held) == {known.name for known in snap.leads if known.held}
    for name, agents in held.items():
        if agents is not None:
            assert agents == {a.name: a.state for a in lead(snap, name).agents}, name


def test_this_grange_restarting_is_not_news():
    """make up at 211: the board starts over and refills. No lead agent came or went."""
    before = at(195).news
    after = at(216).news
    assert len(after) >= len(before)
    assert [c for c in after if c.age < 5 and c.kind in ("on", "off")] == []
    assert not any(c.kind == "off" and 3 < c.age < 21 for c in after), "nor did the board empty when it went down"


def test_it_never_reads_the_truth_about_other_granges():
    code = open(demo.__file__).read().replace(demo.__doc__, "")
    assert ".team" not in code, "neither sim.team nor sim.team_leads"
    assert "sim._" not in code, "nor what the simulation keeps to itself"


# --------------------------------------------------------------------------------- controls
def test_nothing_moves_until_start_and_after_stop():
    clock = Clock()
    source = DemoSource(clock=clock)
    clock.now += 30
    source.snapshot()
    assert source.sim.now == demosim.START
    source.start()
    clock.now += 1.0
    source.snapshot()
    assert source.sim.now == pytest.approx(demosim.START + 1.0)
    source.stop()
    clock.now += 3.0
    source.snapshot()
    assert source.sim.now == pytest.approx(demosim.START + 1.0)
    source.start()                                    # the time it was stopped is not made up
    source.snapshot()
    assert source.sim.now == pytest.approx(demosim.START + 1.0)


def test_speed_pause_and_the_cap_on_one_step():
    clock = Clock()
    source = DemoSource(clock=clock)
    source.start()
    source.speed = 4
    clock.now += 0.25
    source.snapshot()
    assert source.sim.now == pytest.approx(demosim.START + 1.0)
    source.paused = True
    assert source.paused
    clock.now += 60
    source.snapshot()
    assert source.sim.now == pytest.approx(demosim.START + 1.0)
    clock.now += 60
    source.paused = False                             # the pause is not made up either
    source.snapshot()
    assert source.sim.now == pytest.approx(demosim.START + 1.0)
    source.speed = 1
    clock.now += 0.5
    source.paused = True                              # what ran before the switch still counts
    assert source.sim.now == pytest.approx(demosim.START + 1.5)
    source.paused = False
    clock.now += 3600                                 # the Mac slept: one step is capped
    source.snapshot()
    assert source.sim.now == pytest.approx(demosim.START + 1.5 + demo.MAX_STEP)


def test_next_moment_and_advance():
    source = DemoSource()                             # 100 s in: the next scripted moment is 108
    source.next_moment()
    assert source.sim.now == pytest.approx(107.5)
    assert source.snapshot().sidecar.state == "no-control"
    source.advance(1)
    assert source.snapshot().sidecar.state == "ok"
    source.next_moment()
    assert source.sim.now == pytest.approx(109.5)
    source.advance(-5)
    assert source.sim.now == pytest.approx(109.5)     # it never runs backwards
    source.advance(30.5)
    assert source.sim.now == pytest.approx(140.0)


def test_next_moment_stops_before_each_moment_of_the_loop_and_goes_on_into_the_next():
    source = DemoSource(start=0)
    stops = []
    for _ in range(29):
        source.next_moment()
        stops.append(source.sim.now + 0.5)
        source.advance(0.5)
    assert stops[:6] == [20, 35, 50, 60, 68, 74] and stops[-3:] == [235, 240 + 10, 240 + 20]
    assert {110, 162, 170, 190} <= set(stops) and 200 not in stops
    assert 10 not in stops, "nothing happens at 10 in the first loop: carol-docs has no key to remove yet"


def test_next_moment_stops_before_a_key_is_removed():
    source = DemoSource(start=236)                    # carol left at 235
    source.next_moment()
    assert source.sim.now == 240 + 9.5 and lead(source.snapshot(), "carol-docs").held, "half a second before it"
    source.advance(1.0)
    gone = source.snapshot()
    assert lead(gone, "carol-docs") is None and told(gone, "carol-docs")[-1] == ("off", 0, "its key was removed")


def test_the_readme_counts_the_demos_team_as_the_demo_has_it():
    """Under the picture, and where it tells of the demo: your grange is one of them."""
    readme = " ".join((pathlib.Path(__file__).parent.parent / "README.md").read_text().split())
    words = dict(zip(range(10, 21), "ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen "
                                    "nineteen twenty".split()))
    sim = DemoSource(start=0).sim
    granges, leads = words[len(sim.team)], words[len(sim.team_leads)]
    assert re.findall(r"a made-up team of (\w+) granges", readme) == [granges, granges]
    assert f"a made-up team of {granges} granges and {leads} lead agents" in readme


def test_the_readme_tells_of_the_key_the_demo_removes():
    readme = " ".join((pathlib.Path(__file__).parent.parent / "README.md").read_text().split())
    told = readme[readme.index("**The demo** fills every row."):readme.index("## What it reads")]
    assert "a lead agent's key is replaced" in told and "the key of her lead agent is removed" in told
    assert "Every loop after the first" in told, "as the loop has it: carol-docs has no key to remove in the first"


def test_a_snapshot_is_cheap_enough_for_four_a_second():
    source = DemoSource(start=230)                    # late in the loop: the most history to map
    source.watch("alice-web")                         # with a gossip message written out each time
    began = time.perf_counter()
    for _ in range(200):
        source.snapshot()
    assert time.perf_counter() - began < 1.0          # 200 calls; it takes a few milliseconds
