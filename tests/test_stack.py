# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Stack's logic: where each column breaks, what it says about it, and that what is not
known is drawn as not known and never counts as a break."""
from __future__ import annotations

import re

import panels
import pytest

import stack
import theme
from demo import DemoSource
from model import Event, Gone, Gossip, Lead, Peer, Report, Sidecar, Snapshot, Tailnet
from standins import OTHER_PRINT, PRINT, healthy, not_running, sent_nothing, today, turned_away


def demo_at(t: float) -> Snapshot:
    return DemoSource(start=t).snapshot()


def col(cols: list, name: str) -> stack.Column:
    found = [c for c in cols if c.name == name]
    assert len(found) == 1, f"{name}: {len(found)} columns"
    return found[0]


def device(name: str, octet: int = 9, **kw) -> Peer:
    """A device the sidecar lists, and nothing the grange said: all a source hands on while
    the grange refuses everything, or has not answered GET /v1/mesh."""
    return Peer(key=f"100.64.0.{octet}:7789", name=name, address=f"100.64.0.{octet}:7789", hostname=f"grange-{name}",
                tailnet=Tailnet(online=True, path="derp", relay="hs", rtt_ms=43.0, handshake_age=12.0, **kw))


def elsewhere(name: str, octet: int = 13, **kw) -> Peer:
    """A teammate's grange that does not carry the group shown, as GET /v1/mesh tells of it: it
    answered the one repair sent it with 409 and said so, it is not marked failed, and no
    exchange has bound an id to its address (R5.39)."""
    kw.setdefault("tailnet", Tailnet(online=True, path="direct", rtt_ms=5.0, handshake_age=30.0))
    return Peer(key=f"100.64.0.{octet}:7789", name=name, address=f"100.64.0.{octet}:7789", hostname=f"grange-{name}",
                bound=False, carries=False,
                gossip=Gossip(role="outside", last_fail_age=4061.7, last_status=409, fails=1,
                              last_note="this grange does not carry the group 'default'",
                              sent={"push": 0, "repair": 1, "probe": 0}, recv={"push": 0, "repair": 0},
                              bytes_out=428, bytes_in=83), **kw)


def every_kind() -> list:
    """One teammate of each kind a grange that answers GET /v1/mesh can tell of."""
    def at(name: str, octet: int, **kw) -> Peer:
        kw.setdefault("tailnet", Tailnet(online=True, path="direct", rtt_ms=4.0, handshake_age=30.0))
        return Peer(key=f"100.64.0.{octet}:7789", name=name, address=f"100.64.0.{octet}:7789",
                    hostname=f"grange-{name}", **kw)

    def said(status, note: str = "", **kw) -> Gossip:
        return Gossip(role="outside", failed=True, last_fail_age=21.5, last_status=status, last_note=note, fails=7,
                      sent={"probe": 7}, **kw)

    good = Gossip(role="pool", last_ok_age=1.0, sent={"push": 3, "repair": 9}, recv={"push": 2, "repair": 8})
    return [healthy("alice", bound=True, carries=True, gossip=Gossip(role="successor", last_ok_age=0.4)),
            at("bobby", 2, bound=True, gossip=good, report=Report(seen_age=31.0, counter=64258, incarnation=1796384630296)),
            at("carole", 3, bound=True, gossip=good, report=Report(seen_age=50.0, counter=12, incarnation=1796384630297)),
            at("davina", 4, bound=True, gossip=good, back_kind="restart", back_age=12.0,
               report=Report(seen_age=2.0, counter=4, incarnation=1796384630298, held_for=12.0)),
            at("erin", 9, bound=True, gossip=good, report=Report(seen_age=3.0, counter=7),
               tailnet=Tailnet(online=True, path="derp", relay="hs", rtt_ms=140.0, handshake_age=30.0)),
            at("hal", 6, bound=True, tailnet=Tailnet(online=False), report=Report(seen_age=40.0, counter=3),
               gossip=said(None, "timeout", last_ok_age=529500.0)),
            at("frank", 7, bound=True, gossip=said(None, "timeout"), report=Report(seen_age=3.0, counter=88)),
            at("judy", 8, bound=False, gossip=said(409, "another super user key for the group 'default'")),
            at("kenji", 10, bound=False, gossip=said(409, "proto 3, this grange speaks 2", proto=2)),
            at("mira", 11, bound=False, gossip=said(409, "proto 3, this grange speaks 4", proto=4)),
            at("tobias", 12, bound=True, gossip=said(503, "image out of date"), report=Report(seen_age=9.0, counter=5)),
            at("ivan", 14, bound=False, gossip=said(403, "source device does not carry the grange tag")),
            at("dave", 15, bound=False, gossip=Gossip(role="pool"), tailnet=Tailnet(online=True)),
            at("zoe", 16, bound=False),
            at("heidi", 17, bound=True, gossip=good),
            at("peggy", 18, bound=True, gossip=said(None, "timeout"), gone=Gone("left", 40.0, 560.0)),
            Peer(key="100.64.0.19:7789", name="olga", address="100.64.0.19:7789", bound=False, gossip=Gossip(role="pool"),
                 tailnet=Tailnet(online=True, hint_only=True)),
            Peer(key="walt", name="walt", gone=Gone("expired", 19.0, 581.0)),
            Peer(key="gus", name="gus", gone=Gone("left", 200.0)),
            elsewhere("carol")]


def mesh_of(peers: list, **me) -> Snapshot:
    """A Snapshot of a grange that answers both routes and speaks protocol 3."""
    snap = today(peers, has_mesh=True)
    snap.me.proto, snap.me.counter, snap.me.neighbours = 3, 418, 2
    for field, value in me.items():
        setattr(snap.me, field, value)
    return snap


def everything_said(snap: Snapshot) -> list:
    """Every text the Stack and its two panels can draw of a Snapshot: the grid, the diagnosis
    in each of its three forms, both panels, and every tip."""
    cols = stack.build(snap)
    said = [stack.grid(cols, 170, 3, 1, stack.View()).plain, stack.grid(cols, 60, 2, 0, stack.View()).plain,
            stack.diagnosis(cols, snap, 400).plain, stack.not_running(snap, 400).plain, stack.unreachable(snap, 400).plain]
    said += ["\n".join(t.plain for t in panel(snap, 100, 14)) for panel in (panels.liveness, panels.tailnet)]
    for c in cols:
        said += [stack.tip_for(snap, cols, f"{kind}:{c.key}").plain
                 for kind in ("head", "tailnet", "gossip", "report", "verdict")]
    said += [stack.tip_for(snap, cols, f"layer:{layer}").plain
             for layer in ("headscale", "tailnet", "gossip", "report", "verdict")]
    return said


# ------------------------------------------------------------------------------- the demo's moments
def test_every_column_has_one_cell_per_layer_and_you_come_first():
    cols = stack.build(demo_at(165))
    assert cols[0].key == "me" and cols[0].name == "you"
    assert all(len(c.cells) == len(stack.LAYERS) for c in cols)


def test_each_failure_breaks_at_its_own_height():
    cols = stack.build(demo_at(165))
    frank, judy, mira = (col(cols, n) for n in ("frank", "judy", "mira"))
    assert stack.LAYERS[frank.brk] == "gossip" and frank.verdict == "timeout"
    assert stack.LAYERS[mira.brk] == "gossip" and mira.verdict == "outdated"
    assert "503" in mira.diag[2]
    assert "lid" in frank.diag[3]
    assert (judy.brk, judy.verdict, judy.diag) == (None, "other group", None), "a build of another group is no failure"
    assert col(cols, "alice").brk is None and col(cols, "alice").verdict == "ok"
    later = stack.build(demo_at(285))                    # a device that is offline breaks a row above a closed lid
    assert stack.LAYERS[col(later, "carol").brk] == "tailnet" and stack.LAYERS[col(later, "frank").brk] == "gossip"


def test_a_relayed_peer_is_not_a_problem():
    ivan = col(stack.build(demo_at(165)), "ivan")
    assert ivan.at("tailnet").glyph == "○" and ivan.at("tailnet").tone == "ok"
    assert ivan.verdict == "ok" and ivan.diag is None


def test_an_offline_peer_breaks_at_the_tailnet():
    carol = col(stack.build(demo_at(285)), "carol")
    assert carol.online is False
    assert stack.LAYERS[carol.brk] == "tailnet" and carol.verdict == "offline"


def test_your_sidecar_states():
    assert stack.build(demo_at(70))[0].at("tailnet").glyph == "★"
    control = stack.build(demo_at(95))[0]
    assert control.at("tailnet").tone == "warn" and control.brk is None and control.vtone == "warn"
    assert "coordination server" in control.diag[2]
    socket = stack.build(demo_at(120))
    assert socket[0].at("tailnet").tone == "bad" and socket[0].diag[0] == "you"
    assert all(c.stale and c.at("tailnet").ghost and c.brk != 0 for c in socket[1:]), "stale is not a break"


def test_columns_are_ordered_by_role_then_by_address():
    cols = stack.build(demo_at(165))
    roles = [c.role for c in cols[1:]]
    assert roles == sorted(roles, key=stack.ROLE_ORDER.get)
    by_address = stack.build(demo_at(165), by_address=True)
    assert [c.addr for c in by_address[1:]] == sorted(c.addr for c in by_address[1:])


# -------------------------------------------------- what a grange gives that has not answered the mesh
def test_without_the_mesh_gossip_and_the_report_are_not_known_and_break_nothing():
    """A grange that has not answered GET /v1/mesh has said nothing of its exchanges, nor of what
    it holds of anyone. All that is known of a teammate is its device, as the sidecar lists it.
    Its gossip and report cells read as not known and neither is a break: "no report" would say
    that the grange holds none, and nothing says so."""
    snap = today([device("judy", 14)])
    cols = stack.build(snap)
    judy = col(cols, "judy")
    for layer in ("gossip", "report"):
        cell = judy.at(layer)
        assert cell.ghost and cell.tone == "none" and cell.lines[0] == stack.UNKNOWN, layer
    assert judy.brk is None and judy.diag is None
    assert judy.label == "judy", "unknown binding is not shown as unbound"
    said = stack.diagnosis(cols, snap, 300).plain
    assert "judy" not in said and "no report" not in said, "no line for it in the diagnosis"
    assert "the gossip and report rows come from GET /v1/mesh, which this grange has not answered" in said
    assert "no report" not in stack.grid(cols, 100, 2, 0, stack.View()).plain
    assert stack.tip_for(snap, cols, f"report:{judy.key}").plain == (
        "· judy = not known\nThis comes from GET /v1/mesh, which your grange has not answered. The viewer asks "
        "again every minute.")

    assert (judy.verdict, judy.vtone) == ("unknown", "none"), "nor is a column of cells that are not known 'ok'"
    assert stack.tip_for(snap, cols, f"verdict:{judy.key}").plain == (
        "· judy = not known\nOnly the tailnet row is there to judge by: the rest comes from GET /v1/mesh, which "
        "your grange has not answered.")
    assert "reads green" not in said and "no column breaks" in said, \
        "nothing breaks, and nothing is known to be green down to its report either"
    rows = [t.plain for t in panels.liveness(snap, 72, 10)]
    assert rows[0].split()[0] == "liveness" and rows[0].endswith("not known")
    assert rows[1:] == ["  this grange has not answered GET /v1/mesh"], "who is heard from is the mesh's to say"
    snap.leads = [Lead("alice-web", 1, 4, left=200.0, term=300.0, count=2), Lead("bob-docs", 1, 0)]
    assert [t.plain for t in panels.liveness(snap, 72, 10)][2:] == [
        "statements  1 of 2 on the board  next to expire alice-web in 3m20"], \
        "who is on the board is the board's to say, and it has"

    off = Peer(key="100.64.0.13:7789", name="carol", address="100.64.0.13:7789", hostname="grange-carol",
               tailnet=Tailnet(online=False))
    carol = col(stack.build(today([off])), "carol")      # the one row that is known is still judged
    assert carol.verdict == "offline" and stack.LAYERS[carol.brk] == "tailnet"
    assert carol.diag[2] == "headscale says offline · no path · what your grange holds of it is not known"

    bound = healthy("judy", bound=True, gossip=Gossip(role="pool", last_ok_age=1.0))
    bound.report = None                                  # once the mesh answers, none held is what it said
    judy = col(stack.build(today([bound], has_mesh=True)), "judy")
    assert judy.at("report").lines[0] == "no report" and judy.verdict == "no report"


def test_a_report_held_and_not_heard_from_reads_silent():
    """Past 45 s a report still held is the column's break, and its cell is a bar. The verdict
    was read off the cell's first line, so it was the bar: the verdict row could not print it,
    and the viewer died each time a teammate went quiet (0.1.1)."""
    quiet = healthy("lightsail-test", bound=True, gossip=Gossip(role="pool", last_ok_age=48.0))
    quiet.report.seen_age = 50.0
    snap = today([quiet], has_mesh=True)
    cols = stack.build(snap)
    c = col(cols, "lightsail-test")
    assert c.at("report").tone == "bad" and c.at("report").lines[0][0] == "bar"
    assert stack.LAYERS[c.brk] == "report" and c.verdict == "silent" and c.vtone == "bad"
    assert c.diag == ("bad", "report", "hint says online · last heard from 50s ago · expires in 10 s (R6.4)",
                      "its grange has stopped, or no longer reaches yours")
    assert "silent" in stack.grid(cols, 150, 2, 0, stack.View()).plain
    assert "silent" in stack.tip_for(snap, cols, f"verdict:{c.key}").plain
    said = stack.diagnosis(cols, snap, 148).plain.splitlines()[1]
    assert "lightsail-test report" in said, "a long name does not run into the layer's"
    assert "last heard from 50s ago" in said and "no longer reaches yours" in said, "and it fits the usual window"


def test_every_verdict_is_a_word_and_every_state_draws():
    """A cell's first line can be a bar or a set of variants. Whatever the ages, each column's
    verdict is a word, and the grid, the diagnosis and every tip can be drawn."""
    for mesh in (False, True):
        for seen in range(0, 61, 3):
            for carries in (None, True, False):
                for held in (True, False):
                    p = healthy("alice", carries=carries,
                                **({"bound": True, "gossip": Gossip(role="pool", last_ok_age=1.0)} if mesh else {}))
                    p.report.seen_age = float(seen)
                    if not held:
                        p.report = None
                    snap = today([p], has_mesh=mesh)
                    cols = stack.build(snap)
                    where = (mesh, seen, carries, held)
                    assert all(isinstance(c.verdict, str) and c.verdict for c in cols), where
                    for width in (60, 100, 150):
                        stack.grid(cols, width, 3, 1, stack.View())
                    stack.diagnosis(cols, snap, 200)
                    for c in cols:
                        for kind in ("head", "tailnet", "gossip", "report", "verdict"):
                            assert stack.tip_for(snap, cols, f"{kind}:{c.key}") is not None, where


def test_a_report_that_went_says_how():
    gone = Peer(key="frank", name="frank", hostname="grange-frank",
                tailnet=Tailnet(online=True, path="direct", rtt_ms=5.0, handshake_age=200.0),
                gone=Gone(kind="expired", age=30.0))
    left = Peer(key="gus", name="gus", gone=Gone(kind="left", age=200.0))
    cols = stack.build(today([gone, left], has_mesh=True))
    c = col(cols, "frank")
    assert c.verdict == "expired" and "no heartbeat" in c.diag[3]
    assert c.diag[2] == "hint says online · its report expired 30s ago (R6.4, R6.6)"
    c = col(cols, "gus")
    assert c.verdict == "left" and "3m20 ago" in c.diag[2] and c.diag[3] == "make down; it is gone on purpose (R6.16)"


def test_no_sidecar_data_is_not_a_break():
    alice = healthy("alice", bound=True, gossip=Gossip(role="pool", last_ok_age=1.0))
    alice.tailnet = None
    snap = today([alice], has_mesh=True, has_tailnet=False)
    snap.sidecar = Sidecar(state="unknown")
    cols = stack.build(snap)
    assert cols[0].at("tailnet").ghost and cols[0].brk is None
    c = col(cols, "alice")
    assert c.online is None and c.at("tailnet").ghost and c.brk is None


def test_your_own_problems_are_yours():
    snap = today()
    snap.me.image_stale = True
    me = stack.build(snap)[0]
    assert me.diag[0] == "you" and "503" in me.diag[2] and me.diag[3] == "make update"
    assert me.verdict == "stopped"
    snap = today()
    snap.me.duplicate_id = True
    me = stack.build(snap)[0]
    assert stack.LAYERS[me.brk] == "report" and me.vtone == "you" and me.verdict == "dup id"
    assert me.diag == ("you", "report", "another grange runs with your GRANGE_ID (R4.8)", "pick another GRANGE_ID")


# ------------------------------------------------------------- the grange refuses every request
def test_a_grange_that_refuses_everything_shows_no_report_as_held_or_as_missing():
    cols = stack.build(not_running([device("lightsail-test")]))
    me, peer = cols[0], col(cols, "lightsail-test")
    assert me.verdict == "stopped" and me.vtone == "you" and stack.LAYERS[me.brk] == "gossip"
    assert me.diag[0] == "you" and "not running" in me.diag[2] and "503" in me.diag[2] and me.diag[3] == "make update"
    assert "3f4d4a6" in me.diag[2] and "4fc66bd" in me.diag[2]
    assert me.at("tailnet").ghost and me.at("tailnet").tone == "none", "its sidecar is known through it: not known now"
    assert me.at("gossip").lines == ["stopped", "503"]
    assert me.at("report").ghost and me.at("report").tone == "none"
    assert peer.at("tailnet").tone == "ok" and not peer.at("tailnet").ghost and peer.at("tailnet").glyph == "○"
    for layer in ("gossip", "report"):
        cell = peer.at(layer)
        assert cell.ghost and cell.tone == "none" and cell.lines[0] == stack.UNKNOWN, layer
    assert peer.brk is None and peer.diag is None, "not known is not a break"
    assert peer.verdict == "unknown" and peer.vtone == "none", "and it is not ok either"


def test_what_a_source_hands_on_anyway_is_still_not_drawn():
    """The view does not rely on the source: a report, a gone mark, an exchange or a word that
    a grange is of another group, when it comes with a refusing Snapshot, is last known at best."""
    snap = not_running([healthy("alice", bound=True, gossip=Gossip(role="successor", last_ok_age=1.0)),
                        Peer(key="frank", name="frank", gone=Gone("expired", 30.0)),
                        Peer(key="judy", name="judy", bound=False, tailnet=Tailnet(online=True, path="direct")),
                        elsewhere("carol")])
    cols = stack.build(snap)
    alice, frank, judy, carol = (col(cols, n) for n in ("alice", "frank", "judy", "carol"))
    assert all(alice.at(layer).ghost for layer in ("gossip", "report"))
    assert alice.verdict == "unknown" and alice.peer.report is None and alice.peer.gossip is None
    assert frank.at("report").ghost and frank.verdict == "unknown", "not 'expired': nobody knows that now"
    assert judy.label == "judy", "nor that nobody has answered there"
    assert carol.verdict == "unknown" and carol.at("gossip").lines[0] == stack.UNKNOWN, "nor which groups it carries"
    drawn = stack.grid(cols, 120, 3, 1, stack.View()).plain
    assert "━" not in drawn and "expired" not in drawn and "ctr" not in drawn and "other" not in drawn, \
        "no bar and no word from before"
    for c in cols[1:]:
        said = "".join(stack.tip_for(snap, cols, f"{kind}:{c.key}").plain
                       for kind in ("head", "gossip", "report", "verdict"))
        for old in ("heard from", "counter", "incarnation", "successor", "expired 30", "bound", "another group",
                    "other group", "does not carry"):
            assert old not in said, (c.name, old)


def test_while_the_grange_refuses_the_tailnet_row_is_still_judged():
    off = Peer(key="100.64.0.13:7789", name="carol", address="100.64.0.13:7789", hostname="grange-carol",
               tailnet=Tailnet(online=False))
    carol = col(stack.build(not_running([off, device("dave")])), "carol")
    assert carol.verdict == "offline" and stack.LAYERS[carol.brk] == "tailnet"
    assert carol.diag[2] == "headscale says offline · no path · what your grange held of it is not known"


def test_tips_say_why_nothing_is_known_while_the_grange_refuses():
    snap = not_running([device("lightsail-test")])
    cols = stack.build(snap)
    key = col(cols, "lightsail-test").key
    for kind in ("gossip", "report"):
        for which in ("me", key):
            tip = stack.tip_for(snap, cols, f"{kind}:{which}").plain
            assert "not running" in tip and "503" in tip and "make update" in tip, (kind, which)
            assert "/v1/mesh" not in tip, "the mesh is not what is missing"
        assert "not running" in stack.tip_for(snap, cols, f"layer:{kind}").plain
    assert "2h13" in stack.tip_for(snap, cols, "gossip:me").plain
    assert "43ms" in stack.tip_for(snap, cols, f"tailnet:{key}").plain, "live: it is the sidecar's"
    assert "not running" in stack.tip_for(snap, cols, f"verdict:{key}").plain
    assert "not running" in stack.tip_for(snap, cols, f"head:{key}").plain


def test_the_diagnosis_of_a_grange_that_refuses_everything():
    snap = not_running([device("lightsail-test")], port=7788)
    text = stack.not_running(snap, 240).plain
    lines = text.splitlines()
    assert "not running" in lines[0] and "out of date" in lines[0]
    assert "127.0.0.1:7788" in lines[1] and "503" in lines[1] and "2h13" in lines[1]
    assert "1 commit(s) behind" in lines[1] and "3f4d4a6" in lines[1] and "4fc66bd" in lines[1]
    assert "R5.16" in text and "not shown" in text and "nor what its sidecar says" in text
    assert "lead agents and frolic get 503 too" in lines[2] and "(gossip, reports, lead agents)" in lines[3]
    assert "docker" not in text.replace("cd docker", ""), "nothing is asked of Docker, so nothing is said of it"
    assert lines[-1].split()[:2] == ["▲", "fix"] and "make update" in lines[-1]
    assert len(lines) <= stack.DIAG_MIN - 1, "it fits the smallest diagnosis there is"
    for width in (148, 118, 98, 60):                       # cut to the width, never wrapped onto a row more
        cut = stack.not_running(snap, width)
        assert cut.plain.count("\n") == len(lines) - 1 and all(len(row) <= width for row in cut.plain.splitlines())
        assert "make update" in cut.plain.splitlines()[-1]
    assert all(len(row) <= 98 for row in stack.unreachable(today(reachable=False, unreachable_for=12.0), 98).plain.splitlines())
    assert "4fc66bd" in stack.not_running(snap, 148).plain.splitlines()[1], "the commits fit the usual window"


def test_the_liveness_panel_shows_no_report_while_the_grange_refuses():
    snap = not_running([healthy("alice"), device("lightsail-test")])
    snap.leads = [Lead("alice-web", 1, 4, left=200.0, term=300.0, count=2)]
    said = "\n".join(t.plain for t in panels.liveness(snap, 72, 10))
    assert "not running" in said and "503" in said and "make update" in said
    assert "alice" not in said and "●" not in said, "no dot for a report nobody can vouch for, and no statement"
    paths = "\n".join(t.plain for t in panels.tailnet(snap, 72, 10))
    assert "not known" in paths and "not running" in paths and "503" in paths
    assert "lightsail-test" not in paths and "direct" not in paths, "nor a path: the sidecar is known through the grange"


def test_without_the_mesh_the_liveness_panel_says_it_is_not_known():
    """Who is heard from, and how long ago, is the mesh's to say. Of a grange that has not
    answered GET /v1/mesh the panel says that and no more: no dot, no count of who is live or
    of reports held, and nobody listed as one no report is held of. None of that is known."""
    snap = today([device("judy", 14), device("dave", 4)])
    title, *rows = panels.liveness(snap, 72, 10)
    assert title.plain == "liveness" + " " * (72 - 8 - 11) + "○ not known"
    assert [str(span.style) for span in title.spans if title.plain[span.start:span.end] == "○ "] == [theme.MUTED]
    assert [t.plain for t in rows] == ["  this grange has not answered GET /v1/mesh"]
    said = "\n".join(t.plain for t in panels.liveness(snap, 72, 10))
    for gone in ("live of", "found", "report", "●", "▲", "judy", "dave", "expire"):
        assert gone not in said, gone
    told = today([device("judy", 14), device("dave", 4)], has_mesh=True)     # the same two, once the mesh has answered
    for peer in told.peers:                                                  # and said it has discovered neither yet
        peer.bound = False
    said = "\n".join(t.plain for t in panels.liveness(told, 72, 10))
    assert "2 live of 2 found · 0 reports" in said and "no report   judy? no report   dave? no report" in said


def test_the_liveness_panels_title_is_its_name_alone():
    """The axis under it says what is drawn against what: seconds, and the expiry at 60 s. The
    title gives the panel's name, and at its right how many granges are live."""
    for snap in (demo_at(165), not_running([healthy("alice")])):
        title = panels.liveness(snap, 72, 10)[0].plain
        assert title.split()[0] == "liveness" and "R6.4" not in title and "seen age" not in title
        assert not title.split()[1][0].isalnum(), "after the name comes the mark of the count at the right"
    assert "expire 60 s" in "\n".join(t.plain for t in panels.liveness(demo_at(165), 72, 10))


def test_the_liveness_panel_counts_the_reports_held_and_names_the_laggards():
    late = healthy("bob")
    late.report.seen_age = 31.0
    snap = mesh_of([healthy("alice"), late, elsewhere("carol")])
    rows = [t.plain for t in panels.liveness(snap, 72, 10)]
    assert rows[0].split()[0] == "liveness" and rows[0].endswith("▲ 3 live of 3 found · 2 reports")
    assert "expire 60 s" in rows[4] and rows[6].strip() == "▲bob 31s"
    one = [t.plain for t in panels.liveness(mesh_of([healthy("alice")]), 72, 10)]
    assert one[0].endswith("● 1 live of 1 found · 1 report"), "one report is not 'reports'"
    assert one[6] == "  every heartbeat within 13 s: repairs every 3 s carry them"
    none = [t.plain for t in panels.liveness(mesh_of([]), 72, 10)]
    assert none[0].endswith("● 0 live of 0 found · 0 reports")
    assert none[6] == "  no reports held: this grange hears from no other"


def test_the_liveness_panel_says_of_whom_no_report_is_held_and_why():
    """A grange of another group owes none, and that is said of it: it is not listed as one
    that has gone, or as one that never answered."""
    never = Peer(key="100.64.0.14:7789", name="judy", address="100.64.0.14:7789", bound=False,
                 gossip=Gossip(role="outside", failed=True, last_fail_age=5.0, last_status=403, fails=3))
    silent = Peer(key="100.64.0.12:7789", name="frank", address="100.64.0.12:7789", bound=False,
                  gossip=Gossip(role="outside", failed=True, last_fail_age=5.0, last_note="timeout", fails=3))
    new = Peer(key="100.64.0.20:7789", name="zoe", address="100.64.0.20:7789", bound=False)
    snap = mesh_of([healthy("alice", bound=True), elsewhere("carol"), never, silent, new,
                    Peer(key="gus", name="gus", gone=Gone("left", 200.0)),
                    Peer(key="walt", name="walt", gone=Gone("expired", 19.0, 581.0))])
    row = next(t for t in panels.liveness(snap, 100, 10) if t.plain.startswith("no report"))
    assert " ".join(row.plain.split()) == ("no report carol? other group judy? never answered (403) frank? never "
                                           "answered (timeout) zoe? no report gus left 3m20 ago walt expired 19s ago")
    assert "alice" not in row.plain, "one that is held is not in the row"
    assert not [t for t in panels.liveness(mesh_of([healthy("alice", bound=True)]), 100, 10)
                if t.plain.startswith("no report")], "and with every report held there is no such row"


def test_the_liveness_panels_last_row_is_how_the_lead_agents_statements_stand():
    """How many lead agents are on the board, of those the grange remembers a key for, and whose
    statement expires next. With no lead agent known there is no row."""
    def last(*leads) -> str:
        snap = mesh_of([healthy("alice", bound=True)])
        snap.leads = list(leads)
        return panels.liveness(snap, 100, 10)[-1].plain

    web = Lead("alice-web", 1, 4, left=200.0, term=300.0, count=3)
    docs = Lead("bob-docs", 1, 2, left=95.0, term=300.0, count=1)
    keyed = Lead("carol-api", 1, 0)                        # a key remembered, and no statement held
    assert last(web, docs, keyed) == "statements  2 of 3 lead agents on the board  next to expire bob-docs in 1m35"
    assert last(web) == "statements  1 of 1 lead agent on the board  next to expire alice-web in 3m20"
    assert last(keyed) == "statements  0 of 1 lead agent on the board", "none is held: none is next"
    assert last().startswith("last 5 min"), "no lead agent, no row"
    for gone in ("farm", "oldest", "stale"):
        assert gone not in last(web, docs, keyed), gone


def test_the_statements_row_is_never_cut_before_the_time():
    """The panel is 72 cells wide in a window of 150 columns, and narrower in a smaller one. Where
    the whole row has no room it says less, then cuts the lead agent's id, and it ends with
    when that statement expires for as long as there is any room to name it."""
    def last(w: int, *leads) -> str:
        snap = mesh_of([healthy("alice", bound=True)])
        snap.leads = list(leads)
        row = panels.liveness(snap, w, 10)[-1].plain
        assert len(row) <= w, (w, row)
        return row

    web = Lead("alice-web", 1, 4, left=200.0, term=300.0, count=3)
    docs = Lead("bob-docs", 1, 2, left=95.0, term=300.0, count=1)
    assert last(87, web, docs) == "statements  2 of 2 lead agents on the board  next to expire bob-docs in 1m35"
    assert last(72, web, docs) == "statements  2 of 2 on the board  next to expire bob-docs in 1m35"
    assert last(56, web, docs) == "statements  2 of 2 on the board  next: bob-docs in 1m35"
    long = Lead("kenji-billing-and-invoicing-for-the-eu", 1, 2, left=35.0, term=300.0, count=4)
    assert last(72, web, long) == "statements  2 of 2 on the board  next: kenji-billing-and-invoici… in 35s"
    assert last(52, web, long) == "statements  2 of 2 on the board  next: kenji… in 35s"
    assert last(51, web, long) == "statements  2 of 2 on the board", "no room to name it: it is not named"
    assert last(40, Lead("carol-api", 1, 0)) == "statements  0 of 1 on the board"
    for t in (100, 165, 240):                            # the demo's team, in the panel of the usual window
        row = panels.liveness(demo_at(t), 72, 10)[-1].plain
        assert re.search(r"  next(:| to expire) \S+ in \d+(s|m\d\d)$", row), row


def test_the_tailnet_panels_title_is_its_name_alone():
    """As the liveness panel's is. At its right are the paths counted, direct and relayed, or
    that they are not known."""
    for snap in (demo_at(165), not_running([healthy("alice")]), today([healthy("alice")], has_tailnet=False)):
        title = panels.tailnet(snap, 72, 10)[0].plain
        assert title.split()[0] == "tailnet" and "sidecars" not in title and "relayed by your grange" not in title
        assert not title.split()[1][0].isalnum(), "after the name comes the mark of what is at the right"
    assert " direct · " in panels.tailnet(demo_at(165), 72, 10)[0].plain


def test_two_devices_of_one_name_with_the_same_round_trip_do_not_break_the_tailnet_panel():
    """A teammate with two devices under one name, each with a pong of the same latency, one of
    them idle: it has no path in use, and no path is not compared with one."""
    direct, idle = healthy("alice"), healthy("alice")
    idle.key = "100.64.0.19:7789"
    idle.tailnet = Tailnet(online=True, path=None, rtt_ms=direct.tailnet.rtt_ms, handshake_age=400.0)
    for peers in ([direct, idle], [idle, direct]):
        lines = [t.plain for t in panels.tailnet(today(peers), 72, 12)]
        assert any(line.startswith("       min 4.2 · median 4.2 · max 4 ms alice") for line in lines), lines


def test_the_tailnet_panels_title_gives_way_to_its_count_in_a_narrow_panel():
    relayed = healthy("ivan")
    relayed.tailnet = Tailnet(online=True, path="derp", relay="headscale", rtt_ms=38.0, handshake_age=30.0)
    direct = [healthy(name) for name in ("alice", "bob", "carol", "dave", "erin", "frank", "gus", "hal", "judy",
                                         "kenji", "mira", "tobias")]
    snap = today(direct + [relayed])

    def title(width: int) -> str:
        return panels.tailnet(snap, width, 10)[0].plain

    count = "○ 12 direct · 1 relayed"                    # 23 cells
    assert title(72) == "tailnet" + " " * (72 - 7 - 23) + count
    assert title(31) == "tailnet " + count, "the two just fit, with a cell between"
    assert title(30) == "tailn… " + count, "a narrower panel cuts the name first, and keeps the count"
    assert title(26) == "t… " + count
    assert title(25) == "  " + count and title(24) == " " + count, "no room for the name: the count alone, at the edge"
    assert title(23) == count and title(12) == "○ 12 direct…", "the count is cut only when it is wider than the panel"
    assert all(len(title(width)) == width for width in range(8, 80)), "and the row is never wider than the panel"


# ------------------------------------------------------------- what is said when the mesh is silent
OUTDATED = ("not served", "does not serve", "served yet", "serve it", "today's grange", "needs GET", "need GET",
            "needs mesh", "no mesh", "would say", "not implemented", "unimplemented")


def test_nothing_says_the_mesh_route_does_not_exist():
    """A grange that has not answered GET /v1/mesh has not answered it: the app says what it
    saw, and nothing about what agent-grange has or has not built."""
    snap = today([healthy("alice"), device("judy", 14), Peer(key="frank", name="frank", gone=Gone("gone", 30.0))])
    cols = stack.build(snap)
    for text in everything_said(snap):
        for phrase in OUTDATED:
            assert phrase not in text, (phrase, text)
    alice, judy = col(cols, "alice"), col(cols, "judy")
    assert "has not answered" in stack.tip_for(snap, cols, f"gossip:{alice.key}").plain
    assert "has not answered" in stack.tip_for(snap, cols, f"report:{judy.key}").plain
    assert alice.at("gossip").lines[0] == stack.UNKNOWN and judy.at("report").lines[0] == stack.UNKNOWN


def test_a_mesh_that_answered_in_another_shape_is_not_said_to_be_silent():
    """An older grange answers GET /v1/mesh, and the protocol it speaks is read from that answer.
    The line above that one does not say the route has not answered; nor does the panel, nor
    any tip. Asking again in a minute will not change a shape, so nothing promises it."""
    note = "this grange speaks protocol 2; this viewer reads protocol 3 (agent-grange 1.2.0)"
    snap = today([healthy("alice"), device("judy", 14)], mesh_unread=True, note=note)
    cols = stack.build(snap)
    for text in everything_said(snap):
        for line in text.split("\n"):
            assert not ("/v1/mesh" in line and ("has not answered" in line or "asks again" in line)), line
    assert stack.diagnosis(cols, snap, 400).plain.split("\n")[-2:] == [
        " · the gossip and report rows come from GET /v1/mesh, which this grange answered in a shape this viewer does "
        "not read: they read as not known; --demo shows them on made-up data", " · " + note]
    judy = col(cols, "judy")
    assert stack.tip_for(snap, cols, f"report:{judy.key}").plain == (
        "· judy = not known\nThis comes from GET /v1/mesh, which your grange answered in a shape this viewer does not "
        "read.")
    assert stack.tip_for(snap, cols, "report:me").plain.split("\n")[1] == (
        "Its counter comes from GET /v1/mesh, which your grange answered in a shape this viewer does not read.")
    assert [t.plain for t in panels.liveness(snap, 72, 10)][1] == \
        "  GET /v1/mesh answered in a shape this viewer does not read"

    snap.has_tailnet = False                              # and a route that is silent is still said to be
    said = stack.diagnosis(stack.build(snap), snap, 400).plain.split("\n")
    assert said[-3].startswith(" · the headscale and tailnet rows come from GET /v1/tailnet, which this grange has "
                               "not answered:")
    assert said[-2].startswith(" · the gossip and report rows come from GET /v1/mesh, which this grange answered in")


def test_nothing_speaks_of_a_grange_as_release_1_1_did():
    """A grange of 1.2.0 holds no record with a body and a rev, and has no farm: it reports
    itself, and lead agents say who the agents are. No text of the Stack or of its panels has
    those words, whatever the grange tells of, has not answered, or refuses."""
    old = re.compile(r"\brecord|\bfarm|\brev\b|\bbod(y|ies)\b", re.IGNORECASE)
    leads = [Lead("alice-web", 1, 4, left=200.0, term=300.0, count=3), Lead("carol-api", 1, 0)]
    strangers = [Event(age=30, kind="refused", peer="100.64.0.40", ok=False, status=403,
                       note="source device does not carry the grange tag"),
                 Event(age=9, kind="refused", peer="100.64.0.41", ok=False, status=409, note="proto 2, this grange speaks 3")]
    told = mesh_of(every_kind(), rejected={"proto": 1, "group": 2, "superuser": 3, "identity": 4, "key": 5,
                                           "statement": 6, "overflow": 7})
    quiet = mesh_of(every_kind(), last_gossip_age=None, duplicate_id=True)
    silent = today([device("judy", 14), device("dave", 4, stale=True)])
    neither = today([Peer(key="alice", name="alice")], has_tailnet=False)
    down = not_running([device("lightsail-test"), healthy("alice")])
    lost = today([healthy("alice")], reachable=False, unreachable_for=12.0)
    for snap in (told, quiet, silent, neither, down, lost):
        snap.leads, snap.strangers = leads, strangers
        for text in everything_said(snap):
            found = old.search(text)
            assert found is None, (found.group(), text)


def test_a_grange_alone_on_the_tailnet_is_not_failing():
    snap = today()
    snap.me.last_gossip_age = None
    me = stack.build(snap)[0]
    assert me.brk is None and me.at("gossip").lines[0] == "alone"


def test_gossip_failing_means_marked_or_last_thing_failed():
    assert Gossip(role="pool", failed=True).failing
    assert Gossip(role="pool", last_ok_age=10.0, last_fail_age=3.0).failing
    assert not Gossip(role="pool", last_ok_age=3.0, last_fail_age=10.0).failing
    assert not Gossip(role="pool", last_ok_age=3.0).failing


# ------------------------------------------------------------------------- the report row's cells
def test_a_teammates_report_cell_is_a_bar_with_its_counter_or_a_word_for_why_there_is_none():
    """The bar fills toward the 60 s expiry and turns at 20 s and at 45 s. Under it is the
    counter, or for a minute after the grange came back how long ago that was. With no report
    held the cell says why in a word, and that word is the column's verdict when it breaks there."""
    cols = stack.build(mesh_of(every_kind()))

    def cell(name: str) -> stack.Cell:
        return col(cols, name).at("report")

    def judged(name: str) -> tuple:
        c = col(cols, name)
        return c.verdict, c.vtone, None if c.brk is None else stack.LAYERS[c.brk]

    assert cell("alice").lines == [("bar", 3.0 / 60, "ok"), ("fit", "ctr 535", "c535")] and cell("alice").tone == "ok"
    assert cell("bobby").lines == [("bar", 31.0 / 60, "warn"), ("fit", "ctr 64258", "c64258")]
    assert judged("bobby") == ("quiet", "warn", None), "past 20 s it is a warning, and the column still holds"
    assert cell("carole").lines[0] == ("bar", 50.0 / 60, "bad") and judged("carole") == ("silent", "bad", "report")
    assert cell("davina").lines[1] == "↻ 12s", "it came back within the minute: that, in place of its counter"
    assert cell("walt").lines == ["expired", ("fit", "19s ago", "19s ago", "19s")]
    assert judged("walt") == ("expired", "bad", "report")
    assert cell("gus").lines == ["left", ("fit", "3m20 ago", "3m ago", "3m")] and judged("gus") == ("left", "bad", "report")
    assert cell("heidi").lines == ["no report", ""] and judged("heidi") == ("no report", "bad", "report")
    assert col(cols, "heidi").diag == ("bad", "report", "hint says online · no report held",
                                       "it should follow within a repair (R5.10)")
    assert cell("zoe").lines == ["no report", "unbound"] and cell("zoe").tone == "none"
    assert judged("zoe")[2] is None, "no exchange has named who answers there: none is owed yet, and it is no break"

    def alone(seen: float = 3.0, **kw) -> stack.Cell:
        peer = healthy("alice", bound=True, **kw)
        peer.report.seen_age = seen
        return col(stack.build(mesh_of([peer])), "alice").at("report")

    assert [alone(seen).tone for seen in (19.9, 20.0, 44.9, 45.0)] == ["ok", "warn", "warn", "bad"]
    assert alone(back_kind="join", back_age=59.0).lines[1] == "↻ 59s"
    assert alone(back_kind="join", back_age=60.0).lines[1] == ("fit", "ctr 535", "c535"), "a minute on, the counter again"

    drawn = stack.grid(cols, 13 * len(cols) + stack.GUTTER, 2, 0, stack.View()).plain
    assert "ctr 64258" in drawn and "↻ 12s" in drawn and "━━━━━━━━─" in drawn and "3m20 ago" in drawn
    narrow = stack.grid([cols[0], col(cols, "bobby")], 29, 2, 0, stack.View()).plain
    assert "c64258" in narrow and "ctr" not in narrow, "a narrow cell keeps the whole counter, under a shorter name"


def test_a_counter_too_long_for_a_narrow_column_is_not_cut_into_another_number():
    """A grange up twelve days is past 100000 heartbeats. Fourteen columns in a window of 150 leave
    a cell six cells for it: "c123457" has seven. Its end is not cut off, which would read as
    12345: it is a … and the digits that move, in a teammate's column and in your own."""
    old = healthy("alice", bound=True)
    old.report.counter = 123457
    snap = mesh_of([old], counter=9876543)
    cols = stack.build(snap)
    assert col(cols, "alice").at("report").lines[1] == ("fit", "ctr 123457", "c123457", "…23457")
    assert cols[0].at("report").lines[0] == ("fit", "ctr 9876543", "c9876543", "…76543")
    wide = stack.grid(cols, 150, 2, 0, stack.View()).plain
    assert "ctr 123457" in wide and "c9876543" in wide, "whole where there is room, under a shorter name if need be"
    crowd = cols + [col(stack.build(mesh_of([healthy(f"n{i}", bound=True)])), f"n{i}") for i in range(12)]
    narrow = stack.grid(crowd, 150, 2, 0, stack.View()).plain
    assert "…23457" in narrow and "…76543" in narrow and "c12345" not in narrow and "c98765" not in narrow
    assert "counter 123457" in stack.tip_for(snap, cols, f"report:{col(cols, 'alice').key}").plain, "whole in its tip"


def test_your_own_report_cell_is_your_counter():
    """Your grange reports itself: its counter when GET /v1/mesh has said it, the word
    "reporting" when it has not, and "dup id" when another grange runs under your id."""
    snap = mesh_of([healthy("alice", bound=True)])
    me = stack.build(snap)[0]
    assert me.at("report").lines == [("fit", "ctr 418", "c418"), ""] and me.at("report").tone == "ok"
    assert "ctr 418" in stack.grid([me], 40, 2, 0, stack.View()).plain
    quiet = today([healthy("alice")])
    me = stack.build(quiet)[0]
    assert me.at("report").lines == [("fit", "reporting", "ok"), ""] and me.at("report").tone == "ok"
    assert (me.brk, me.verdict) == (None, "you")
    snap.me.duplicate_id = True
    me = stack.build(snap)[0]
    assert me.at("report").lines == ["dup id", ""] and me.at("report").tone == "you"
    assert (stack.LAYERS[me.brk], me.verdict, me.vtone) == ("report", "dup id", "you")
    said = stack.diagnosis([me], snap, 200).plain.splitlines()[1]
    assert said == " ✗ you      report  another grange runs with your GRANGE_ID (R4.8)  — pick another GRANGE_ID"


# ------------------------------------------------------------- a grange that carries another group
def test_a_grange_that_does_not_carry_the_group_shown_is_greyed_and_is_no_fault():
    """A grange may carry several groups, and a teammate's need not carry the one shown. Its 409
    was an answer and no failure. Its gossip cell says "other group" and its report cell has a
    dash, both greyed; its verdict is "other group", in grey; and the diagnosis has no line
    for it. What is known of its device is drawn as for anyone."""
    snap = mesh_of([elsewhere("carol"), healthy("alice", bound=True, carries=True,
                                                gossip=Gossip(role="successor", last_ok_age=1.0))])
    cols = stack.build(snap)
    c = col(cols, "carol")
    gossip, report = c.at("gossip"), c.at("report")
    assert gossip.lines == [("fit", "other group", "other grp", "other"), "↑1 ↓0"]
    assert (gossip.tone, gossip.glyph, gossip.ghost) == ("none", "·", True)
    assert report.lines == ["—", ""] and (report.tone, report.glyph, report.ghost) == ("none", "·", True)
    assert c.at("tailnet").tone == "ok" and not c.at("tailnet").ghost
    assert (c.brk, c.verdict, c.vtone, c.diag) == (None, "other group", "none", None)
    said = stack.diagnosis(cols, snap, 300).plain
    assert "carol" not in said and "409" not in said and "refused" not in said
    assert "no column breaks" in said and "reads green" not in said, "one column is grey: not every one is green"

    rows = stack.grid(cols, 150, 2, 0, stack.View()).plain.splitlines()
    assert rows[4].rstrip().endswith("· other grp"), "the widest cell there is has no room for the whole word"
    assert rows[6].rstrip().endswith("· —") and rows[-1].rstrip().endswith("· other grp"), "the verdict as the cell"
    narrow = stack.grid(cols, 38, 2, 0, stack.View()).plain.splitlines()
    assert narrow[4].rstrip().endswith("· other") and narrow[-1].rstrip().endswith("· other")
    for li in (1, 2):                                    # the dot and the word in the grid's greys, not in red
        drawn = stack._cell(c, li, 0, 13, False)
        assert {str(span.style) for span in drawn.spans if drawn.plain[span.start:span.end].strip()} == {
            theme.AXIS, theme.GHOST}

    def tip(kind: str) -> tuple:
        t = stack.tip_for(snap, cols, f"{kind}:{c.key}")
        for gone in ("failing", "refused", "409", "not known", "not running", "R5."):
            assert gone not in t.plain, (kind, gone)
        return t.plain.splitlines(), t.spans[0].style

    assert tip("gossip") == (["· carol = other group",
                              "Its grange does not carry default, so the two exchange nothing about it.",
                              "No exchange has yet named who answers at this address.",
                              "Sent ↑      probe 0 · push 0 · repair 1", "Received ↓  push 0 · repair 0",
                              "Bytes       428B out · 83B in"], theme.MUTED)
    assert tip("report") == (["· carol = other group",
                              "Its grange does not carry default, so yours holds no report of it there."], theme.MUTED)
    assert tip("verdict") == (["· carol = other group",
                               "Its grange does not carry default, so the two exchange nothing about it."], theme.MUTED)
    assert tip("tailnet")[0][0] == "● carol = direct" and tip("head")[0][0] == "● carol = online"
    snap.me.group = ""                                   # a grange that has not said which group this is
    cols = stack.build(snap)
    assert tip("gossip")[0][1] == "Its grange does not carry this group, so the two exchange nothing about it."
    assert tip("report")[0][1] == "Its grange does not carry this group, so yours holds no report of it there."
    assert tip("verdict")[0][1] == "Its grange does not carry this group, so the two exchange nothing about it."


def test_a_grange_of_another_group_still_breaks_where_its_device_does():
    off = elsewhere("carol", tailnet=Tailnet(online=False))
    c = col(stack.build(mesh_of([off])), "carol")
    assert (c.verdict, c.vtone, stack.LAYERS[c.brk]) == ("offline", "bad", "tailnet")
    assert c.diag[2].startswith("headscale says offline · no path")


def test_a_grange_of_another_group_is_nobody_who_could_answer():
    """Yours sends it nothing about the group shown, so it is no one a silent grange could have
    heard from. It is counted apart from those that are offline and those on another version of
    the protocol, and the tip of your own gossip cell says so of it."""
    def off(name: str) -> Peer:
        return Peer(key=name, name=name, address=f"100.64.0.{len(name)}:7789", bound=False, tailnet=Tailnet(online=False),
                    gossip=Gossip(role="outside", failed=True, last_fail_age=5.0, last_note="timeout", fails=9))

    def other(name: str, proto: int) -> Peer:
        return Peer(key=name, name=name, address=f"100.64.0.{len(name)}:7789", bound=False,
                    tailnet=Tailnet(online=True, path="direct"),
                    gossip=Gossip(role="outside", failed=True, last_fail_age=21.5, last_status=409, fails=7,
                                  last_note=f"proto 3, this grange speaks {proto}", proto=proto))

    def mine(peers: list) -> tuple:
        snap = mesh_of(peers, last_gossip_age=None, peers_live=0)
        cols = stack.build(snap)
        return stack.nobody_to_gossip_with(snap), cols[0], stack.tip_for(snap, cols, "gossip:me").plain.splitlines()

    counts, me, tip = mine([elsewhere("carol")])
    assert counts == (0, 0, 0, 1)
    assert me.at("gossip").lines[0] == ("fit", "nobody", "none") and me.at("gossip").tone == "none"
    assert (me.brk, me.verdict, me.diag) == (None, "you", None), "nothing of yours is broken"
    assert tip[:2] == ["○ you = nobody to gossip with", "The one teammate's grange does not carry this group."]
    counts, me, tip = mine([elsewhere("carol"), elsewhere("dave", 24)])
    assert counts == (0, 0, 0, 2) and tip[1] == "Of 2 teammates' granges, 2 do not carry this group."
    counts, me, tip = mine([off("aa"), elsewhere("carol")])
    assert counts == (1, 0, 0, 1) and tip[1] == "Of 2 teammates' granges, 1 is offline and 1 does not carry this group."
    counts, me, tip = mine([off("aa"), off("bbb"), other("cccc", 2), elsewhere("carol"), elsewhere("dave", 24)])
    assert counts == (2, 1, 0, 2)
    assert tip[1] == ("Of 5 teammates' granges, 2 are offline, 1 speaks an older protocol than yours and 2 do not "
                      "carry this group.")

    counts, me, tip = mine([elsewhere("carol"), other("cccc", 4)])     # and one is ahead of yours: that is yours to fix
    assert counts == (0, 0, 1, 1) and me.verdict == "old proto" and tip[0] == "✗ you = older protocol than 1 teammate's grange"
    quiet = healthy("alice", bound=True, carries=True, gossip=Gossip(role="pool", last_fail_age=5.0, fails=1))
    counts, me, tip = mine([elsewhere("carol"), quiet])                # somebody is left who could answer
    assert counts is None and (me.verdict, me.vtone) == ("fix me", "you")


# ----------------------------------------------------------- what the diagnosis says of an exchange
def test_each_way_an_exchange_fails_has_its_own_line_in_the_diagnosis():
    """A refusal is told by its status and by what the other grange said. A 409 is a
    disagreement about the group: another version of the protocol, or another super user key.
    A 403 is the identity check, or a key entry or statement that does not verify."""
    def failing(name: str, status, note: str = "", **kw) -> Peer:
        kw = {"bound": True, "report": Report(seen_age=3.0, counter=88), **kw}
        return Peer(key=name, name=name, address=f"100.64.0.{len(name)}:7789",
                    tailnet=Tailnet(online=True, path="direct"),
                    gossip=Gossip(role="outside", failed=True, last_fail_age=5.0, last_status=status, last_note=note,
                                  fails=9), **kw)

    def diag(peer: Peer) -> tuple:
        c = col(stack.build(mesh_of([peer])), peer.name)
        assert stack.LAYERS[c.brk] == "gossip" and c.diag[:2] == ("bad", "gossip")
        return c.verdict, c.diag[2], c.diag[3]

    key = "another super user key for the group 'default'"
    assert diag(failing("judy", 409, key)) == (
        "refused", f"tailnet fine · refused 409: {key} (R5.11, R5.34)",
        "the two granges disagree about the group: compare their versions and its super user key")
    assert diag(failing("judy", 409))[1] == (
        "tailnet fine · refused 409: another protocol, or another super user key for the group (R5.11, R5.34)")
    assert diag(failing("ivan", 403)) == ("refused", "refused 403 at the identity check (R5.13)", "check its tag")
    assert diag(failing("ivan", 403, "a key entry that is not verified")) == (
        "refused", "refused 403: a key entry that is not verified (R5.13, R5.41)", "")
    assert diag(failing("mira", 503, "image out of date")) == (
        "outdated", "tailnet fine · answers 503: image out of date (R5.16) · last heard from 3s ago", "they need make update")
    assert diag(failing("frank", None, "timeout")) == (
        "timeout", "hint says online · every exchange times out (9 failed, last 5s ago) · last heard from 3s ago "
                   "(R6.20, R6.4)", "lid probably closed; the hint lags")
    assert diag(failing("gus", None, "timeout", report=None, gone=Gone("left", 40.0, 560.0))) == (
        "timeout", "hint says online · exchanges time out (9 failed, last 5s ago) · it said it was leaving 40s ago "
                   "(R6.16)", "make down; it is gone on purpose")
    assert diag(failing("hal", 500)) == ("500", "answers 500 (9 failed, last 5s ago)", "")

    snap = mesh_of([failing("judy", 409, key, bound=False, report=None), failing("ivan", 403, "a key entry that is not verified")])
    rows = stack.diagnosis(stack.build(snap), snap, 300).plain.splitlines()
    assert rows[1:] == [" ✗ ivan     gossip  refused 403: a key entry that is not verified (R5.13, R5.41)",
                        f" ✗ judy?    gossip  tailnet fine · refused 409: {key} (R5.11, R5.34)  — the two granges "
                        "disagree about the group: compare their versions and its super user key"]


def test_the_requests_your_grange_refused_are_said_by_reason():
    """The tip of your own gossip cell says why each was refused, in words: the seven reasons a
    grange of 1.2.0 counts. A reason this viewer has no words for is given by the grange's
    own name for it, and one with none refused is left out."""
    snap = mesh_of([healthy("alice", bound=True, gossip=Gossip(role="pool", last_ok_age=1.0))])

    def refused(**counts) -> str:
        snap.me.rejected = counts
        return stack.tip_for(snap, stack.build(snap), "gossip:me").plain.splitlines()[-1]

    assert refused() == "Refused here: none"
    assert refused(proto=0, group=0, superuser=0, identity=0, key=0, statement=0, overflow=0) == "Refused here: none"
    assert refused(proto=2) == "Refused here: 2 of another protocol version"
    assert refused(group=9) == "Refused here: 9 about a group yours does not carry"
    assert refused(superuser=3) == "Refused here: 3 under another super user key"
    assert refused(identity=1) == "Refused here: 1 failed the identity check"
    assert refused(key=4) == "Refused here: 4 with a key entry that does not verify"
    assert refused(statement=5) == "Refused here: 5 with a statement whose signature does not check"
    assert refused(overflow=6) == "Refused here: 6 over the size limits"
    assert refused(proto=0, group=9, superuser=3, identity=0, key=4, statement=5, overflow=0, quota=2) == (
        "Refused here: 9 about a group yours does not carry · 4 with a key entry that does not verify · 2 quota · "
        "5 with a statement whose signature does not check · 3 under another super user key")
    assert stack.build(snap)[0].at("gossip").lines[1] == "rej 23", "the cell has their sum"


# --------------------------------------------------------------------------------------- drawing
def test_the_grid_draws_every_column_when_they_fit_and_scrolls_when_they_do_not():
    cols = stack.build(demo_at(165))
    view = stack.View()
    cw, shown, before, after = stack.layout(cols, 170, view)
    assert shown == cols and before == after == 0
    cw, shown, before, after = stack.layout(cols, 100, view)
    assert shown[0].key == "me" and before == 0 and after == len(cols) - len(shown)
    view.view_start = 3
    cw, shown, before, after = stack.layout(cols, 100, view)
    assert shown[0].key == "me" and shown[1] is cols[4] and before == 3, "your column stays pinned"
    view.sel_key, view.follow = cols[-1].key, True
    cw, shown, before, after = stack.layout(cols, 100, view)
    assert shown[-1] is cols[-1] and after == 0, "a key brings the selection into view"


def test_every_cell_of_the_grid_has_a_tip():
    snap = demo_at(165)
    cols = stack.build(snap)
    text = stack.grid(cols, 170, 2, 0, stack.View())
    keys = {span.style.meta.get("tip") for span in text.spans if hasattr(span.style, "meta") and span.style.meta}
    for c in cols:
        for kind in ("head", "tailnet", "gossip", "report", "verdict"):
            assert f"{kind}:{c.key}" in keys
            tip = stack.tip_for(snap, cols, f"{kind}:{c.key}")
            assert tip is not None and tip.plain.strip(), f"{kind}:{c.key}"
    for layer in ("headscale", "tailnet", "gossip", "report", "verdict"):
        assert f"layer:{layer}" in keys and stack.tip_for(snap, cols, f"layer:{layer}") is not None


def test_the_grid_has_the_three_rows_of_a_grange_of_1_2_0_and_a_tip_for_each_cell():
    """Tailnet, gossip, report: a grange no longer says who its agents are, so there is no row
    of farms, and no tip for one."""
    snap = mesh_of(every_kind())
    cols = stack.build(snap)
    assert stack.LAYERS == ("tailnet", "gossip", "report")
    text = stack.grid(cols, 13 * len(cols) + stack.GUTTER, 2, 0, stack.View())
    names = [row.split("│")[0].strip() for row in text.plain.splitlines() if "│" in row]
    assert names == ["headscale", "tailnet", "sidecar", "gossip", ":7789", "report", "", "verdict"]
    keys = {span.style.meta.get("tip") for span in text.spans if hasattr(span.style, "meta") and span.style.meta}
    for c in cols:
        for kind in ("head", "tailnet", "gossip", "report", "verdict"):
            assert f"{kind}:{c.key}" in keys
            tip = stack.tip_for(snap, cols, f"{kind}:{c.key}")
            assert tip is not None and tip.plain.strip(), f"{kind}:{c.key}"
        for gone in ("record", "farm"):
            assert stack.tip_for(snap, cols, f"{gone}:{c.key}") is None, gone
    assert {key for key in keys if key.startswith("layer:")} == {
        f"layer:{layer}" for layer in ("headscale", "tailnet", "gossip", "report", "verdict")}
    assert stack.tip_for(snap, cols, "layer:farm") is None and stack.tip_for(snap, cols, "layer:record") is None


def test_the_tip_on_the_headscale_rows_name_does_not_say_where_the_row_comes_from():
    """It says what the row is, what its marks mean and how a column gets its name. Where the
    row comes from is said only while it is missing: the row then reads as not known, and the
    tip names the route that has not answered."""
    snap = demo_at(165)
    tip = stack.tip_for(snap, stack.build(snap), "layer:headscale").plain
    assert "who headscale says is on the tailnet" in tip and "● online" in tip and "R6.19" in tip
    assert "Source:" not in tip
    quiet = today([healthy("alice")], has_tailnet=False)
    assert "GET /v1/tailnet has not answered" not in tip
    assert "GET /v1/tailnet" in stack.tip_for(quiet, stack.build(quiet), "layer:headscale").plain


def test_a_grange_with_nobody_to_gossip_with_is_not_told_to_fix_itself():
    """Your grange has heard from nobody. When every teammate's grange is offline, by headscale's
    word, or speaks an older version of the protocol, that is not yours to fix: your column
    holds, and the gossip cell and its tip say who is out of reach and why. While anybody is left
    who could answer, or nothing says they could not, the old warning stands."""
    def off(name: str) -> Peer:
        return Peer(key=name, name=name, address=f"100.64.0.{len(name)}:7789", bound=False, tailnet=Tailnet(online=False),
                    gossip=Gossip(role="outside", failed=True, last_fail_age=5.0, last_note="timeout", fails=9))

    def old(name: str, proto: int = 2) -> Peer:
        return Peer(key=name, name=name, address=f"100.64.0.{len(name)}:7789", bound=False,
                    tailnet=Tailnet(online=True, path="direct"),
                    gossip=Gossip(role="outside", failed=True, last_fail_age=21.5, last_status=409, fails=7,
                                  last_note=f"proto 3, this grange speaks {proto}", proto=proto))

    def mine(peers: list, **me):
        snap = today(peers, has_mesh=True)
        snap.me.proto, snap.me.last_gossip_age, snap.me.peers_discovered, snap.me.peers_live = 3, None, len(peers), 0
        for field, value in me.items():
            setattr(snap.me, field, value)
        cols = stack.build(snap)
        return cols[0], stack.tip_for(snap, cols, "gossip:me"), stack.diagnosis(cols, snap, 300).plain

    col_, tip, said = mine([off("aa"), off("bbb"), off("cccc"), off("ddddd"), old("eeeeee")])
    cell = col_.at("gossip")
    assert cell.lines[0] == ("fit", "nobody", "none") and cell.tone == "none"
    assert (col_.brk, col_.verdict, col_.diag) == (None, "you", None), "the column holds: nothing of yours is broken"
    assert tip.plain.splitlines()[:2] == ["○ you = nobody to gossip with",
                                          "Of 5 teammates' granges, 4 are offline and 1 speaks an older protocol than yours."]
    assert tip.spans[0].style == theme.MUTED and " you " not in said.splitlines()[1], "and it is not in the diagnosis"
    assert "fix me" not in said and "has not gossiped" not in said

    assert mine([off("aa"), off("bbb")])[1].plain.splitlines()[1] == "Of 2 teammates' granges, 2 are offline."
    assert mine([old("aa"), old("bbb")])[1].plain.splitlines()[1] == (
        "Of 2 teammates' granges, 2 speak an older protocol than yours.")
    assert mine([off("aa")])[1].plain.splitlines()[1] == "The one teammate's grange is offline."
    assert mine([old("aa")])[1].plain.splitlines()[1] == "The one teammate's grange speaks an older protocol than yours."
    gone = Peer(key="frank", name="frank", gone=Gone("expired", 19.0, 581.0))          # a report that is gone is nobody to try
    assert mine([off("aa"), gone])[0].verdict == "you"
    assert mine([off("aa")], last_gossip_age=600.0)[0].at("gossip").lines[0] == ("fit", "nobody", "none"), "nor once it had"

    # Somebody could answer, or nothing says they could not: a grange that hears from nobody may be at fault itself.
    online = Peer(key="zz", name="zz", address="100.64.0.9:7789", bound=False, tailnet=Tailnet(online=True, path="direct"),
                  gossip=Gossip(role="outside", failed=True, last_fail_age=5.0, last_note="timeout", fails=9))
    unsaid = Peer(key="yy", name="yy", address="100.64.0.8:7789", bound=False,
                  gossip=Gossip(role="outside", failed=True, last_fail_age=5.0, last_note="timeout", fails=9))
    last_known = Peer(key="xx", name="xx", address="100.64.0.7:7789", bound=False, tailnet=Tailnet(online=False, stale=True),
                      gossip=Gossip(role="outside", failed=True, last_fail_age=5.0, last_note="timeout", fails=9))
    hinted = Peer(key="ww", name="ww", address="100.64.0.6:7789", bound=False, tailnet=Tailnet(online=False, hint_only=True),
                  gossip=Gossip(role="outside", failed=True, last_fail_age=5.0, last_note="timeout", fails=9))
    for other in (online, unsaid, last_known, hinted):    # hinted: no device is listed there; discovery's last word only
        col_, tip, said = mine([off("aa"), old("bbb"), other])
        assert (col_.verdict, col_.vtone) == ("fix me", "you"), other.name
        assert tip.plain.startswith("✗ you = no good exchange yet") and "your grange has not gossiped in a while" in said
    assert mine([off("aa")], last_gossip_age=2.0)[0].at("gossip").tone == "ok", "an exchange two seconds ago is no silence"

    # A teammate's grange is ahead of yours: that one is yours to fix, and it says how.
    col_, tip, said = mine([off("aa"), old("bbb", proto=4), old("cccc", proto=4)])
    assert col_.at("gossip").lines[0] == ("fit", "older proto", "older", "old") and col_.at("gossip").tone == "you"
    assert (col_.verdict, col_.vtone) == ("old proto", "you")
    assert col_.diag == ("you", "gossip", "your grange speaks protocol 3, an older version than 2 teammates' granges: "
                                         "they refuse each other (R5.11)", "make update, in agent-grange")
    assert tip.plain.splitlines()[:2] == ["✗ you = older protocol than 2 teammates' granges",
                                          "Yours speaks protocol 3 and theirs a newer one, so they refuse each other. "
                                          "make update, in agent-grange."]
    assert tip.spans[0].style == theme.WAITING and "docker compose logs" not in said


def test_a_grange_on_an_older_protocol_is_said_to_be_in_its_column_and_not_just_refused():
    """Its grange answers 409 to every exchange because it speaks another version of the protocol
    than yours. The gossip cell, the verdict, the diagnosis and the tips say that, and whose
    move it is: theirs when theirs is the older, yours (yellow) when yours is."""
    def other(name: str, proto, **kw) -> Peer:
        kw = {"role": "outside", "failed": True, "last_fail_age": 21.5, "last_status": 409, "fails": 7,
              "last_note": f"proto 3, this grange speaks {proto}", "sent": {"probe": 7}, "proto": proto, **kw}
        return Peer(key=name, name=name, address=f"100.64.0.{len(name)}:7789", hostname=f"grange-{name}", bound=False,
                    tailnet=Tailnet(online=True, path="direct", rtt_ms=4.0, handshake_age=30.0), gossip=Gossip(**kw))

    back = other("carol", 2, failed=False, last_ok_age=3.0, last_fail_age=900.0)      # it has updated since
    snap = today([other("alice", 2), other("zoe-new", 4), back, healthy("erin", bound=True, gossip=Gossip(role="pool", last_ok_age=1.0))],
                 has_mesh=True)
    snap.me.proto = 3
    cols = stack.build(snap)
    alice, zoe, carol = col(cols, "alice"), col(cols, "zoe-new"), col(cols, "carol")

    cell = alice.at("gossip")
    assert cell.lines[0] == ("fit", "older proto", "older", "old") and cell.tone == "bad"
    assert (alice.verdict, alice.vtone, stack.LAYERS[alice.brk]) == ("old proto", "bad", "gossip")
    assert alice.diag == ("bad", "gossip", "tailnet fine · its grange speaks protocol 2, an older version than yours (3): "
                                           "the two refuse each other (R5.11)",
                          "its owner updates it: make update, in agent-grange")
    assert stack.tip_for(snap, cols, f"gossip:{alice.key}").plain.splitlines()[:3] == [
        "✗ alice = failing: older protocol (2; yours is 3), 21s ago",
        "Its grange and yours refuse each other until it is updated.", "No good exchange yet · 7 failures in all"]
    assert stack.tip_for(snap, cols, f"report:{alice.key}").plain.splitlines()[-1] == (
        "Its grange speaks protocol 2 and yours 3, so nothing passes between them.")
    assert stack.tip_for(snap, cols, f"verdict:{alice.key}").plain.splitlines()[:2] == [
        "✗ alice = old proto: breaks at gossip",
        "tailnet fine · its grange speaks protocol 2, an older version than yours (3): the two refuse each other"]
    said = stack.diagnosis(cols, snap, 300).plain
    assert "its grange speaks protocol 2, an older version than yours (3)" in said and "refused 409" not in said
    assert "older" in stack.grid(cols, 60, 3, 1, stack.View()).plain, "a narrow grid still says which way"

    cell = zoe.at("gossip")                                               # yours is the old one: yours to fix
    assert cell.lines[0] == ("fit", "newer proto", "newer", "new") and cell.tone == "you"
    assert (zoe.verdict, zoe.vtone) == ("new proto", "you") and zoe.diag[0] == "you"
    assert zoe.diag[3] == "yours is the older one: make update, in agent-grange"
    tip = stack.tip_for(snap, cols, f"gossip:{zoe.key}")
    assert tip.plain.startswith("✗ zoe-new = failing: newer protocol (4; yours is 3), 21s ago\nIts grange and yours "
                                "refuse each other until yours is updated")
    assert tip.spans[0].style == theme.WAITING

    assert carol.at("gossip").tone == "ok" and carol.verdict != "old proto", "it answers again: what it once said is past"
    assert "protocol" not in stack.tip_for(snap, cols, f"gossip:{carol.key}").plain.splitlines()[0]
    snap.me.proto = None                                                  # a grange that does not say its own version
    assert col(stack.build(snap), "alice").verdict == "refused", "nothing to hold theirs against"


def marks_drawn(snaps: list) -> set:
    """(mark, greyed) for each cell of the rows of each Snapshot, once it is checked that the
    cell's tip opens with the mark the grid draws there: in the cell's own colour, or in the
    tips' grey when the cell is greyed."""
    def as_drawn(column, li: int) -> tuple:
        cell = stack._cell(column, li, 0, 12, False)
        colour = next(str(span.style) for span in cell.spans if span.start <= 1 < span.end)
        return cell.plain[1], colour.split(" on ")[0]    # the mark's own colour: a break also has a background

    seen = set()
    for snap in snaps:
        cols = stack.build(snap)
        for column in cols:
            for li, layer in enumerate(stack.LAYERS):
                mark, colour = as_drawn(column, li)
                tip = stack.tip_for(snap, cols, f"{layer}:{column.key}")
                greyed = colour == theme.AXIS
                where = (snap.loop, column.name, layer, tip.plain.splitlines()[0])
                assert tip.plain[:2] == mark + " ", where
                assert str(tip.spans[0].style) == (theme.MUTED if greyed else colour), where
                assert greyed == (mark == "·" and (column.brk is not None and li > column.brk or column.cells[li].ghost)) \
                    or not greyed, where
                seen.add((mark, greyed))
    return seen


def test_every_cells_tip_opens_with_the_mark_the_grid_draws_in_that_cell():
    """Not the mark the cell would have had: the one that is drawn. A cell is greyed when its
    column breaks higher up or nothing vouches for it, and the grid then draws a dot; so does
    its tip, in the tips' own grey (the grid's is too faint on a tip's background). Checked for
    every cell of the rows through the demo's loop, and with the grange stopped."""
    snaps = [demo_at(t) for t in (0, 40, 70, 95, 120, 133, 165, 203, 216, 240, 285, 480)]
    snaps.append(not_running([healthy("alice"), device("lightsail-test")]))
    lost = demo_at(165)                                # your own column breaks at the top: all under it is greyed
    lost.sidecar = Sidecar(state="no-socket", since=40.0)
    seen = marks_drawn(snaps + [lost])
    assert {mark for mark, _ in seen} >= {"●", "○", "◐", "✗", "★", "·"}, "every mark the rows have was met"
    assert ("·", True) in seen and any(not greyed for _, greyed in seen)


def test_a_cells_tip_opens_with_the_mark_drawn_for_each_kind_of_teammate_a_grange_tells_of():
    """The same, for what the demo may not show at the moments looked at: a grange of another
    group, a device the mesh has not told of, a grange that is gone, an address not yet tried.
    A cell of another group is greyed as one that is not known is, and its tip has the dot."""
    told, silent = mesh_of(every_kind()), today([device("judy", 14), device("dave", 4, stale=True)])
    lost = mesh_of(every_kind())                       # your own column breaks at the top: all under it is greyed
    lost.sidecar = Sidecar(state="no-socket", since=40.0)
    held = mesh_of(every_kind(), duplicate_id=True)
    held.sidecar = Sidecar(state="no-control", since=192.0)
    seen = marks_drawn([told, silent, lost, held, mesh_of(every_kind(), last_gossip_age=None)])
    assert {mark for mark, _ in seen} >= {"●", "○", "◐", "✗", "★", "·"}, "every mark the rows have was met"
    cols = stack.build(told)
    carol = col(cols, "carol")
    for layer in ("gossip", "report"):
        tip = stack.tip_for(told, cols, f"{layer}:{carol.key}")
        assert tip.plain.startswith("· carol = other group") and tip.spans[0].style == theme.MUTED, layer


def test_the_verdict_rows_tips_give_the_cells_mark_and_only_say_more_when_a_column_does_not_hold():
    """A column that holds has its mark and its name, and nothing after them. One that breaks or
    is degraded has the verdict's word and the row it happens at, then the diagnosis's own
    evidence and advice without their rule numbers. One of another group has that word, and why
    nothing of this group is there to hold. No legend in a cell's tip, and no line saying that
    the app worked it out."""
    def held(name: str, seen: float = 2.0, **kw) -> Peer:
        return Peer(key=name, name=name, address=f"100.64.0.{len(name)}:7789", bound=True,
                    tailnet=Tailnet(online=True, path="direct"), gossip=Gossip(role="pool", last_ok_age=1.0),
                    report=Report(seen_age=seen, counter=9), **kw)

    off = Peer(key="hal", name="hal", address="100.64.0.21:7789", bound=True, tailnet=Tailnet(online=False))
    snap = today([held("alice"), held("carole", 50.0), held("bobby", 31.0), off, elsewhere("judy")], has_mesh=True)
    cols = stack.build(snap)

    def tip(name: str):
        c = cols[0] if name == "me" else col(cols, name)
        t = stack.tip_for(snap, cols, f"verdict:{c.key}")
        for gone in ("Source:", "worked out", "● ok  ◐", "every row holds", "every layer holds", "(R", ", R"):
            assert gone not in t.plain, (name, gone)
        assert t.spans[0].style == stack.TONE[c.vtone], "the mark has the colour the grid gives it"
        return t.plain.splitlines()

    assert tip("me") == ["● you"] and tip("alice") == ["● alice"]
    rows = tip("carole")
    assert rows[0] == "✗ carole = silent: breaks at report" and len(rows) == 3
    assert rows[1] == "hint says online · last heard from 50s ago · expires in 10 s"
    assert rows[2] == col(cols, "carole").diag[3], "the advice as the diagnosis gives it"
    rows = tip("bobby")
    assert rows[0] == "◐ bobby = quiet: degraded at report" and "expires at 60s" in rows[1]
    assert tip("hal")[0] == "✗ hal = offline: breaks at tailnet"
    assert tip("judy") == ["· judy = other group", "Its grange does not carry default, so the two exchange nothing about it."]

    snap.sidecar = Sidecar(state="no-socket", since=40.0)             # your own column, with a rule number inside brackets
    snap.me.rejected = {"identity": 3}
    cols = stack.build(snap)
    rows = tip("me")
    assert rows[0] == "✗ you = sock?: breaks at tailnet" and "(3 refused)" in rows[1]

    down = not_running([device("lightsail-test")])
    cols = stack.build(down)
    said = stack.tip_for(down, cols, f"verdict:{col(cols, 'lightsail-test').key}").plain.splitlines()
    assert said[0] == "· lightsail-test = not known" and "your grange is not running" in said[1]
    mine = stack.tip_for(down, cols, "verdict:me").plain.splitlines()
    assert mine[0] == "✗ you = stopped: breaks at gossip" and "503" in mine[1] and mine[2] == "make update"

    name = stack.tip_for(snap, cols, "layer:verdict").plain.splitlines()
    assert name == ["verdict · one word per column: where it breaks, or that it holds",
                    "● ok  ◐ degraded  ✗ breaks  · not known  yellow: yours to fix",
                    "Read a column from the top: the first row that fails names the verdict, and the cells under it "
                    "are greyed."]


def test_the_report_rows_tips_give_the_cells_mark_then_the_reports_two_numbers():
    """The cell's own mark in its colour and what it says. Then the counter and the incarnation,
    each with what moves it: yours and a teammate's read alike. No legend in a cell's tip, no
    line of where the data comes from, no rule numbers, nothing of when it expires or how long it
    has been held, and no word that the column breaks higher up."""
    def held(name: str, seen: float, **kw) -> Peer:
        return Peer(key=name, name=name, address=f"100.64.0.{len(name)}:7789", bound=True,
                    tailnet=Tailnet(online=True, path="direct"), gossip=Gossip(role="pool", last_ok_age=1.0),
                    report=Report(seen_age=seen, counter=64258, incarnation=1796384630296, held_for=2130.0), **kw)

    late = held("bobby", 31.0)
    later = held("carole", 50.0)
    back = held("davina", 2.0, back_kind="restart", back_age=12.0)
    frank = Peer(key="frank", name="frank", gone=Gone("expired", 19.0, 581.0))
    left = Peer(key="gus", name="gus", gone=Gone("left", 200.0))
    zoe = Peer(key="zoe", name="zoe", address="100.64.0.20:7789", bound=False, tailnet=Tailnet(online=True, path="direct"))
    none = Peer(key="hal", name="hal", address="100.64.0.21:7789", bound=True, tailnet=Tailnet(online=False))
    owed = Peer(key="ivan", name="ivan", address="100.64.0.22:7789", bound=True, tailnet=Tailnet(online=True, path="direct"),
                gossip=Gossip(role="pool", last_ok_age=1.0))
    snap = today([held("alice", 1.4), late, later, back, frank, left, zoe, none, owed, elsewhere("judy")], has_mesh=True)
    snap.me.counter, snap.me.incarnation = 113706, 1796781196036
    cols = stack.build(snap)

    def tip(name: str):
        cols = stack.build(snap)
        t = stack.tip_for(snap, cols, f"report:{name if name == 'me' else col(cols, name).key}")
        for gone in ("Source:", "heard from < 20 s", "R6.", "R4.", "expires", "Held", "= held", "publishes", "on the board",
                     "breaks at", "top line", "rev"):
            assert gone not in t.plain, (name, gone)
        return t.plain.splitlines(), t.spans[0].style

    two = ["counter 64258 · moves with every heartbeat",
           "incarnation 1796384630296 · set when its grange started; a restart makes a new one"]
    assert tip("alice") == (["● alice = heard from 1 s ago"] + two, theme.GOOD)
    assert tip("bobby") == (["◐ bobby = heard from 31 s ago"] + two, theme.WARN)
    assert tip("carole") == (["✗ carole = heard from 50 s ago"] + two, theme.CRIT)
    assert tip("davina")[0] == ["● davina = heard from 2 s ago"] + two + ["↻ It restarted 12s ago."]
    for kind, came in (("readmit", "rejoined"), ("join", "joined"), ("", "came back")):
        back.back_kind = kind
        assert tip("davina")[0][-1] == f"↻ It {came} 12s ago.", kind
    back.back_age = 75.0
    assert tip("davina")[0] == ["● davina = heard from 2 s ago"] + two, "a minute on, it is no longer said"
    assert tip("frank") == (["✗ frank = expired 19s ago",
                             "Your grange remembers it for 9m41 more, so an old copy can't bring it back."], theme.CRIT)
    assert tip("gus")[0] == ["✗ gus = left 3m20 ago",
                             "Your grange remembers it for 10 minutes, so an old copy can't bring it back."]
    assert tip("zoe") == (["○ zoe = not tied to an id yet", "Reports are kept by id. Until an exchange names who "
                                                           "answers at this address, none can be shown here."], theme.MUTED)
    assert tip("hal") == (["· hal = no report held"], theme.MUTED), "greyed: its column breaks at the tailnet row"
    assert tip("ivan") == (["✗ ivan = no report held"], theme.CRIT)
    assert tip("judy") == (["· judy = other group",
                            "Its grange does not carry default, so yours holds no report of it there."], theme.MUTED)

    mine = ["counter 113706 · moves with every heartbeat",
            "incarnation 1796781196036 · set when your grange started; a restart makes a new one"]
    assert tip("me") == (["● you"] + mine, theme.GOOD)
    snap.me.duplicate_id = True
    assert tip("me") == (["✗ you = duplicate id", "Another grange runs with your GRANGE_ID. Pick another."] + mine,
                         theme.WAITING)
    quiet = today([device("lightsail-test")])              # the mesh has not answered: no counter, and it says why
    said = stack.tip_for(quiet, stack.build(quiet), "report:me").plain.splitlines()
    assert said == ["● you", "Its counter comes from GET /v1/mesh, which your grange has not answered.",
                    "incarnation 1795040341941 · set when your grange started; a restart makes a new one"]

    down = not_running([device("lightsail-test")])
    cols_down = stack.build(down)
    for which, name in (("me", "you"), (col(cols_down, "lightsail-test").key, "lightsail-test")):
        said = stack.tip_for(down, cols_down, f"report:{which}").plain.splitlines()
        assert said[0] == f"· {name} = not known" and "not running" in said[1] and "503" in said[1]
        assert said[-1] == "cd docker && make update, in agent-grange, starts it again."

    name = stack.tip_for(snap, cols, "layer:report").plain.splitlines()
    assert name == ["report · what each teammate's grange says of itself, as your grange holds it",
                    "● heard from < 20 s ago  ◐ 20–45 s  ✗ > 45 s, gone, or none  ○ not tied to an id yet  "
                    "· not known, or of another group",
                    "first line   the bar: time since it was last heard from, filling toward the 60 s expiry",
                    "second line  its counter · ↻ it came back in the last minute",
                    "Your own column: the counter your grange reports of itself"]


def test_the_gossip_rows_tips_give_the_cells_mark_then_the_ledger():
    """The cell's own mark in its colour and what it says, then the exchanges with that address.
    No legend in a cell's tip, no line of where the data comes from, no place in the protocol,
    no rule numbers, and no word that the column breaks higher up."""
    good = healthy("alice", bound=True, gossip=Gossip(
        role="successor", last_ok_age=0.3, last_fail_age=1588.0, last_note="timeout", fails=33140,
        sent={"push": 3044, "repair": 90428, "probe": 26807}, recv={"push": 2357, "repair": 84201},
        bytes_out=32_000_000, bytes_in=32_400_000))
    down = Peer(key="bob", name="bob", address="100.64.0.8:7789", bound=True, tailnet=Tailnet(online=False),
                report=Report(seen_age=3.0, counter=535),
                gossip=Gossip(role="outside", failed=True, last_ok_age=529500.0, last_fail_age=136.0, fails=1,
                              last_note="timeout", sent={"probe": 5}, recv={}))
    refused = Peer(key="judy", name="judy", address="100.64.0.14:7789", bound=False, tailnet=Tailnet(online=True, path="direct"),
                   gossip=Gossip(role="outside", last_fail_age=120.0, last_status=409,
                                 last_note="another super user key for the group 'default'", fails=9, sent={"probe": 9}))
    untried = Peer(key="dave", name="dave", address="100.64.0.4:7789", bound=False, tailnet=Tailnet(online=True),
                   gossip=Gossip(role="pool"))
    zoe = Peer(key="zoe", name="zoe", address="100.64.0.20:7789", bound=False, tailnet=Tailnet(online=True, path="direct"))
    frank = Peer(key="frank", name="frank", gone=Gone("expired", 19.0, 581.0))
    snap = today([good, down, refused, untried, zoe, frank], has_mesh=True)
    snap.me.sent, snap.me.neighbours, snap.me.last_gossip_age = {"push": 6271, "repair": 264134, "probe": 148009}, 1, 0.2
    snap.me.peers_live, snap.me.peers_discovered = 1, 5
    cols = stack.build(snap)

    def tip(name: str, of=None):
        t = stack.tip_for(of or snap, stack.build(of or snap),
                          f"gossip:{name if name == 'me' else col(cols, name).key}")
        for gone in ("Source:", "last exchange good  ✗", "R6.", "R5.", "successor", "live set", "repair pool",
                     "consequence", "breaks at", "100.64."):
            assert gone not in t.plain, (name, gone)
        return t.plain.splitlines(), t.spans[0].style

    assert tip("alice") == (["● alice = last exchange good, just now",
                             "Last failure 26m28 ago: timed out · 33140 failures in all",
                             "Sent ↑      probe 26807 · push 3044 · repair 90428",
                             "Received ↓  push 2357 · repair 84201", "Bytes       32.0M out · 32.4M in"], theme.GOOD)
    rows, colour = tip("bob")
    assert rows[:2] == ["· bob = failing: timed out, 2m16 ago", "Last good exchange 147h05 ago · 1 failure in all"]
    assert colour == theme.MUTED and rows[-1].startswith("Bytes") and len(rows) == 5, "greyed: the dot says so, no words"
    assert col(cols, "bob").brk is not None and stack.LAYERS[col(cols, "bob").brk] == "tailnet"
    assert tip("judy")[0][:4] == ["✗ judy = failing: refused (409), 2m00 ago",
                                  "It said: another super user key for the group 'default'",
                                  "No good exchange yet · 9 failures in all",
                                  "No exchange has yet named who answers at this address."]
    # A request with no answer is not always one that timed out: the grange's own words say how (R5.22).
    for note, said in (("connection refused", "no answer (connection refused)"), ("", "no answer"), ("timeout", "timed out")):
        down.gossip.last_note = good.gossip.last_note = note
        assert tip("bob")[0][0] == f"· bob = failing: {said}, 2m16 ago", note
        assert tip("alice")[0][1] == f"Last failure 26m28 ago: {said} · 33140 failures in all", note
    untried.gossip.sent = {"push": 3, "repair": 0, "probe": 0}       # sent, and no result on record: not "nothing"
    rows = tip("dave")[0]
    assert rows[:2] == ["○ dave = no result yet", "Your grange has sent to it, and nothing has come of it yet: no answer, "
                                                  "and no failure."] and "Sent ↑      probe 0 · push 3 · repair 0" in rows
    untried.gossip.sent = {}
    assert tip("dave")[0][:3] == ["○ dave = never tried", "Your grange has sent it nothing yet.",
                                  "No exchange has yet named who answers at this address."]
    assert tip("zoe") == (["· zoe = none yet", "Your grange has not discovered this address. It looks at its sidecar's "
                                               "list every 30 s, and exchanges begin after that."], theme.MUTED)
    assert tip("frank")[0][0] == "· frank = none"

    assert tip("me") == (["● you = last good exchange just now", "1 of 5 teammates' granges is live · 1 neighbor",
                          "Sent: probe 148009 · push 6271 · repair 264134", "Refused here: none"], theme.GOOD)
    snap.me.rejected = {"proto": 0, "group": 9, "identity": 1, "overflow": 0, "key": 2}
    snap.me.last_gossip_age, snap.me.peers_live, snap.me.neighbours = 45.0, 3, 2
    rows, colour = tip("me")
    assert rows[:2] == ["✗ you = no good exchange for 45s", "3 of 5 teammates' granges are live · 2 neighbors"]
    assert colour == theme.WAITING and rows[-1] == ("Refused here: 9 about a group yours does not carry · 1 failed the "
                                                    "identity check · 2 with a key entry that does not verify")
    snap.me.last_gossip_age = None
    assert tip("me")[0][0] == "✗ you = no good exchange yet"
    alone = today([], has_mesh=True)
    alone.me.last_gossip_age, alone.me.peers_discovered = None, 0
    said = stack.tip_for(alone, stack.build(alone), "gossip:me")
    assert said.plain.splitlines()[:2] == ["○ you = alone", "No other grange has been found, so there is nobody to exchange with."]
    assert said.spans[0].style == theme.MUTED

    quiet = today([healthy("alice")])                                     # a grange that has not answered the mesh
    said = stack.tip_for(quiet, stack.build(quiet), f"gossip:{col(stack.build(quiet), 'alice').key}").plain
    assert said == ("· alice = not known\nThis comes from GET /v1/mesh, which your grange has not answered. The viewer "
                    "asks again every minute.")
    down = not_running([device("lightsail-test")])
    cols_down = stack.build(down)
    mine = stack.tip_for(down, cols_down, "gossip:me").plain.splitlines()
    assert mine[0] == "✗ you = stopped for 2h13" and "built from 3f4d4a6, the tag is at 4fc66bd" in mine[1]
    assert mine[-1] == "cd docker && make update, in agent-grange, starts it again."
    theirs = stack.tip_for(down, cols_down, f"gossip:{col(cols_down, 'lightsail-test').key}").plain
    assert theirs.startswith("· lightsail-test = not known\nYour grange is not running") and "503" in theirs

    name = stack.tip_for(snap, cols, "layer:gossip").plain.splitlines()
    assert name == ["gossip · your grange's exchanges with each teammate's",
                    "● last exchange good  ✗ failing  ○ never tried  · not known, or of another group",
                    "first line   ● time since the last good exchange · ✗ why the last one failed, and how long ago",
                    "second line  exchanges sent ↑ and received ↓",
                    "Your own column: time since your last good exchange with anyone, and how many requests your "
                    "grange refused"]


def test_the_tailnet_rows_tips_give_the_cells_mark_then_the_path_and_its_numbers():
    """As in the row above: the cell's own mark in its colour and what it says, then what is known
    of the path. No legend in a cell's tip, no line of where the data comes from, and nothing of
    how fast a relay is or how often a link re-keys."""
    alice = healthy("alice", bound=True)
    alice.tailnet.rtt_age, alice.tailnet.tx, alice.tailnet.rx = 0.4, 86010, 81233
    relayed = Peer(key="bob", name="bob", address="100.64.0.8:7789", bound=True,
                   tailnet=Tailnet(online=True, path="derp", relay="xyz", rtt_ms=214.0, rtt_age=3.0, handshake_age=75.0))
    off = Peer(key="carol", name="carol", address="100.64.0.7:7789", bound=True, tailnet=Tailnet(online=False, tx=7600))
    idle = Peer(key="dave", name="dave", address="100.64.0.4:7789", bound=True, tailnet=Tailnet(online=True))
    old = Peer(key="erin", name="erin", address="100.64.0.3:7789", bound=True,
               tailnet=Tailnet(online=True, path="direct", rtt_ms=9.0, handshake_age=30.0, stale=True))
    frank = Peer(key="frank", name="frank", gone=Gone("expired", 19.0, 581.0))
    snap = today([alice, relayed, off, idle, old, frank], has_mesh=True)
    snap.sidecar = Sidecar(state="ok", home_derp="xyz", path_bytes={"direct": 1882113, "derp": 20211})
    cols = stack.build(snap)

    def tip(name: str):
        cols = stack.build(snap)
        t = stack.tip_for(snap, cols, f"tailnet:{name if name == 'me' else col(cols, name).key}")
        for gone in ("Source:", "direct  ○", "It works, slower", "re-key", "backend", "tailnet 100."):
            assert gone not in t.plain, (name, gone)
        return t.plain.splitlines(), t.spans[0].style

    assert tip("alice") == (["● alice = direct", "Straight to its sidecar over UDP, at 192.168.1.9:41641.",
                             "4ms  round trip of the last ping that came back, just now",
                             "40 s  since the last WireGuard handshake", "86.0k sent · 81.2k received so far"], theme.GOOD)
    assert tip("bob") == (["○ bob = relayed", "No direct path: everything goes through the relay 'xyz'.",
                           "214ms  round trip of the last ping that came back, 3s ago",
                           "75 s (1m15)  since the last WireGuard handshake", "0B sent · 0B received so far"], theme.GOOD)
    assert tip("carol") == (["✗ carol = no path", "Headscale says its device is offline, so there is no tunnel to it.",
                             "No WireGuard handshake yet.", "7.6k sent · 0B received so far"], theme.CRIT)
    assert tip("dave")[0][:2] == ["· dave = idle", "Online, and no tunnel to it has been opened yet."]
    rows, colour = tip("erin")
    assert rows[:2] == ["· erin = stale", "Your grange can't ask its sidecar right now; these are the last values it gave."]
    assert colour == theme.MUTED and rows[2].startswith("9ms")
    assert tip("frank") == (["· frank = no device", "Your sidecar lists no device for it, so there is no path to show."],
                            theme.MUTED)

    assert tip("me") == (["★ you = your sidecar is up", "It answers your grange and reports no warnings.",
                          "Home relay: 'xyz'. Traffic so far: 1.9M direct, 20.2k relayed."], theme.GOOD)
    snap.sidecar = Sidecar(state="no-control", since=192.0, health=("not in map poll",), home_derp="xyz")
    assert tip("me") == (["◐ you = no control for 3m12", "Your sidecar can't reach headscale. Tunnels already up keep working.",
                          "It warns: not in map poll", "Home relay: 'xyz'."], theme.WARN)
    snap.sidecar = Sidecar(state="logged-out", since=120.0, home_derp="xyz")
    assert tip("me") == (["✗ you = logged out for 2m00",
                          "Your sidecar has no place on the tailnet, so there is no path to anyone."], theme.CRIT)
    snap.sidecar = Sidecar(state="no-socket", since=40.0)
    assert tip("me") == (["✗ you = no socket for 40s",
                          "Your grange can't reach its sidecar, so nothing in this row is fresh."], theme.CRIT)
    snap.sidecar = Sidecar()
    assert tip("me") == (["· you = not known", "Your grange has not asked its sidecar yet, or runs with none."], theme.MUTED)

    name = stack.tip_for(snap, cols, "layer:tailnet").plain.splitlines()
    assert name == ["tailnet · the path from your sidecar to each teammate's",
                    "● direct  ○ relayed  ✗ no path  · not known",
                    "first line   round trip of the last ping that came back",
                    "second line  seconds since the last WireGuard handshake",
                    "Your own column shows your sidecar: ★ ok  ◐ no control  ✗ no socket or logged out"]


def test_the_tip_on_a_teammates_head_gives_its_mark_and_what_headscale_says_of_its_device():
    """Its first row is the head's own mark, in the colour the grid draws it, and what that mark
    says. Then headscale's word on the device. A name that no exchange gave is explained, since
    it is then headscale's hostname, or the id of a grange whose report was held. No legend, no
    source, and nothing of the binding of a name an exchange did give: that is gossip's row to
    tell."""
    alice = healthy("alice", bound=True, gossip=Gossip(role="successor", last_ok_age=1.0))
    bob = Peer(key="bob", name="bob", address="100.64.0.8:7789", hostname="grange-bob", bound=True,
               tailnet=Tailnet(online=False))
    zoe = Peer(key="zoe", name="zoe", address="100.64.0.20:7789", hostname="grange-zoe", bound=False,
               tailnet=Tailnet(online=True, path="direct"))
    judy = Peer(key="judy", name="judy", address="100.64.0.14:7789", bound=False, tailnet=Tailnet(online=True, hint_only=True))
    carol = Peer(key="carol", name="carol", address="100.64.0.7:7789", bound=True, tailnet=Tailnet(online=True, stale=True))
    dave = Peer(key="dave", name="dave", address="100.64.0.4:7789", bound=True, tailnet=Tailnet(online=False, stale=True))
    frank = Peer(key="frank", name="frank", gone=Gone("expired", 19.0, 581.0))
    snap = today([alice, bob, zoe, judy, carol, dave, frank], has_mesh=True)
    cols = stack.build(snap)

    def tip(name: str):
        t = stack.tip_for(snap, cols, f"head:{col(cols, name).key}")
        for gone in ("Source:", "last known  ·", "R6.19", "grange-"):
            assert gone not in t.plain, (name, gone)
        return t.plain.splitlines(), t.spans[0].style

    assert tip("alice") == (["● alice = online", "Headscale says its device, 100.64.0.9, is up.",
                             "A closed lid can still read as online for a long while: headscale is slow to notice one."],
                            theme.GOOD)
    assert tip("bob") == (["○ bob = offline",
                           "Headscale says its device, 100.64.0.8, is gone: laptop off, sidecar stopped, or removed."],
                          theme.CRIT)
    rows, colour = tip("zoe")
    assert rows[0] == "● zoe = online" and colour == theme.GOOD
    assert rows[-1] == "The name is its device's hostname on headscale: no exchange has yet said who answers there."
    rows, colour = tip("judy")
    assert rows[0] == "● judy = last known online" and colour == theme.MUTED and "last discovery" in rows[1]
    rows, colour = tip("carol")
    assert rows[0] == "● carol = last known online" and colour == theme.MUTED
    assert rows[1] == ("Your grange can't ask its sidecar right now, so this is what headscale last said of its "
                       "device, 100.64.0.7.") and len(rows) == 2
    rows, colour = tip("dave")
    assert rows[0] == "○ dave = last known offline" and colour == theme.MUTED
    rows, colour = tip("frank")
    assert rows[0] == "· frank = not known" and colour == theme.MUTED and "lists no device for it" in rows[1]
    assert rows[2] == "The name is the id of a grange your grange held a report of; no address is bound to that id now."

    silent = today([frank], has_mesh=True, has_tailnet=False)
    said = stack.tip_for(silent, stack.build(silent), "head:frank").plain.splitlines()
    assert said[:2] == ["· frank = not known",
                        "Your grange relays its sidecar through GET /v1/tailnet, which it has not answered."]
    quiet = today([device("judy", 14)])                  # the mesh has not answered: the sidecar's hostname is all there is
    said = stack.tip_for(quiet, stack.build(quiet), "head:100.64.0.14:7789").plain.splitlines()
    assert said[0] == "● judy = online" and said[-1] == (
        "The name is its device's hostname. Whether an exchange has named who answers there is in GET /v1/mesh, "
        "which this grange has not answered.")
    down = not_running([Peer(key="alice", name="alice")])
    said = stack.tip_for(down, stack.build(down), "head:alice").plain
    assert said.startswith("· alice = not known\nYour grange is not running, so nobody says")


def test_the_tip_on_your_own_column_head_says_how_you_stand_with_headscale_and_no_more():
    """It is a tip of the headscale row, so it speaks of headscale only: that this column is your
    grange, how your sidecar stands with headscale, and what headscale lists to it. Your address
    and id are on the window's top line; the legend, the source and frolic's long-polls are not
    this row's to tell."""
    lid_closed = Peer(key="bob", name="bob", address="100.64.0.8:7789", tailnet=Tailnet(online=False))
    snap = today([healthy("alice"), lid_closed])
    snap.me.address, snap.me.longpolls = "100.64.0.5:7789", 2
    tip = stack.tip_for(snap, stack.build(snap), "head:me")
    assert tip.plain.splitlines() == ["★ you = your grange",
                                      "headscale: connected. Your sidecar is logged in and reaches it.",
                                      "It lists 2 other devices: 1 online, 1 offline."]
    star = tip.spans[0]
    assert tip.plain[star.start:star.end] == "★ " and star.style == theme.GOOD, "the star is green"

    def said(snap) -> str:
        tip = stack.tip_for(snap, stack.build(snap), "head:me").plain
        assert tip.startswith("★ you = your grange\nheadscale: ")
        for gone in ("100.64.0.5", "grange-djp3", "Source:", "long-poll", "cursor", "last known  ·"):
            assert gone not in tip, gone
        return tip

    snap.sidecar = Sidecar(state="no-control", since=192.0)
    tip = said(snap)
    assert "not reachable for 3m12" in tip and "no longer update" in tip and "It last listed 2 other devices" in tip
    snap.sidecar = Sidecar(state="logged-out", since=120.0)
    tip = said(snap)
    assert "logged out for 2m" in tip and "removed on headscale" in tip and "other device" not in tip
    snap.sidecar = Sidecar(state="no-socket", since=40.0)
    tip = said(snap)
    assert "not known. Your grange can't reach its sidecar for 40s" in tip and "other device" not in tip
    snap.sidecar = Sidecar(state="ok", since=900.0, stale=True)
    assert "last known connected. Nothing new of your sidecar" in said(snap)
    snap.sidecar = Sidecar()
    assert "has not asked its sidecar yet, or runs with none" in said(snap)

    alone = today([])
    assert "It lists no other device." in said(alone)
    one = today([healthy("alice")])
    assert "It lists 1 other device: 1 online, 0 offline." in said(one)
    silent = today([healthy("alice")], has_tailnet=False)
    silent.sidecar = Sidecar()
    assert "not known. Your grange relays its sidecar through GET /v1/tailnet, which it has not answered." in said(silent)
    assert said(not_running([])).endswith("headscale: not known. Your grange is not running.")


def test_without_the_tailnet_route_the_sidecars_rows_are_not_known_and_break_nothing():
    """A grange that has not answered GET /v1/tailnet has said nothing of its sidecar, and nobody
    else is asked. The headscale and tailnet rows read as not known; they are never drawn as down."""
    alice = healthy("alice", bound=True, gossip=Gossip(role="pool", last_ok_age=1.0))
    alice.tailnet = None
    snap = today([alice], has_mesh=True, has_tailnet=False)
    snap.sidecar = Sidecar()
    cols = stack.build(snap)
    me, c = cols[0], col(cols, "alice")
    assert me.at("tailnet").ghost and me.brk is None and me.verdict == "you"
    assert c.at("tailnet").ghost and c.at("tailnet").lines[0] == stack.UNKNOWN and c.brk is None and c.verdict == "ok"
    for key in ("layer:headscale", "layer:tailnet", f"head:{c.key}", f"tailnet:{c.key}", "tailnet:me"):
        assert "GET /v1/tailnet" in stack.tip_for(snap, cols, key).plain, key
    note = stack.diagnosis(cols, snap, 400).plain
    assert "the headscale and tailnet rows come from GET /v1/tailnet, which this grange has not answered" in note
    panel = "\n".join(t.plain for t in panels.tailnet(snap, 72, 10))
    assert "not known" in panel and "has not answered GET /v1/tailnet" in panel
    everything = note + panel + "".join(stack.tip_for(snap, cols, key).plain for key in ("layer:tailnet", "tailnet:me"))
    assert "Docker" not in everything and "not implemented" not in everything

    snap = today([], has_tailnet=False)                                 # neither route: your own column is all there is
    assert ("the headscale, tailnet, gossip and report rows come from GET /v1/mesh and GET /v1/tailnet, which this "
            "grange has not answered") in stack.diagnosis(stack.build(snap), snap, 400).plain
    snap = today([device("judy", 14)])                                  # and only the mesh silent
    assert "the gossip and report rows come from GET /v1/mesh, which" in stack.diagnosis(stack.build(snap), snap, 400).plain
    snap = today([healthy("alice", bound=True)], has_mesh=True)         # both answer: nothing to say
    assert "has not answered" not in stack.diagnosis(stack.build(snap), snap, 400).plain


def test_a_sidecar_the_grange_cannot_reach_is_not_drawn_as_live_in_the_tailnet_panel():
    """The grange still answers then, with the devices it read last (R5.26). They are no paths
    in use now, and a health list that was empty then says nothing of now."""
    alice, bob = healthy("alice"), healthy("bob")
    bob.tailnet = Tailnet(online=True, path="derp", relay="headscale", rtt_ms=140.0, handshake_age=30.0)
    live = today([alice, bob])
    said = "\n".join(t.plain for t in panels.tailnet(live, 100, 14))
    assert "1 direct · 1 relayed" in said and "no warnings from tailscaled" in said and "relayed now bob 140 ms" in said

    alice.tailnet.stale = bob.tailnet.stale = True
    lost = today([alice, bob])
    lost.sidecar = Sidecar(state="no-socket", since=14.0, home_derp="headscale")
    said = "\n".join(t.plain for t in panels.tailnet(lost, 100, 14))
    title, health = said.splitlines()[0], said.splitlines()[-1]
    assert "✗ last known" in title and "direct" not in title, "no path is counted as in use"
    assert "· last known" in said and "relayed then bob 140 ms" in said and "relayed now" not in said
    assert "no warnings" not in said
    assert "✗" in health and "your grange can't reach tailscaled for 14s" in health and "last read" in health

    lost.sidecar = Sidecar(state="ok", home_derp="headscale", stale=True)    # an old answer, and no word of a lost sidecar
    said = "\n".join(t.plain for t in panels.tailnet(lost, 100, 14))
    assert "last known" in said.splitlines()[0] and "no warnings" not in said and "not read lately" in said


def test_a_discovered_address_the_sidecar_does_not_list_does_not_make_the_panel_last_known():
    """The grange has discovered an address and the sidecar's fresh answer lists no device for
    it: all that is known of it is the online hint of the last discovery. That is no path, and
    it is no reason to doubt what the sidecar has just said."""
    hint = Peer(key="100.64.0.14:7789", name="judy", address="100.64.0.14:7789", hostname="grange-judy", bound=False,
                tailnet=Tailnet(online=True, hint_only=True))
    alone = today([hint], has_mesh=True)
    said = "\n".join(t.plain for t in panels.tailnet(alone, 100, 14))
    assert "last known" not in said and "not read lately" not in said
    assert "0 direct · 0 relayed" in said.splitlines()[0] and "idle" not in said, "no path of hers is known: none is counted"
    assert "● no warnings from tailscaled" in said, "the sidecar answered just now, and is well"

    beside = today([hint, healthy("alice", bound=True)], has_mesh=True)
    said = "\n".join(t.plain for t in panels.tailnet(beside, 100, 14))
    assert "● 1 direct · 0 relayed" in said.splitlines()[0] and "last known" not in said and "idle" not in said

    stale = today([hint, healthy("alice", bound=True)], has_mesh=True)   # and when the answer itself is old, all of it is
    stale.sidecar = Sidecar(state="ok", home_derp="headscale", stale=True)
    assert "last known" in "\n".join(t.plain for t in panels.tailnet(stale, 100, 14)).splitlines()[0]


def test_a_discovered_address_with_no_device_is_not_drawn_as_a_sidecar_that_cannot_be_asked():
    """Its tailnet cell is not known, greyed: there is no path to draw. Its tips say that no
    device is known there. They do not say the grange cannot ask its sidecar, which it can."""
    hint = Peer(key="100.64.0.14:7789", name="judy", address="100.64.0.14:7789", hostname="grange-judy", bound=False,
                tailnet=Tailnet(online=True, hint_only=True))
    snap = today([hint, healthy("alice", bound=True)], has_mesh=True)
    cols = stack.build(snap)
    c = col(cols, "judy")
    assert c.at("tailnet").ghost and c.at("tailnet").lines[0] == stack.UNKNOWN and c.at("tailnet").tone == "none"
    assert c.online is True and c.stale, "the head keeps the hint, greyed: it is no word of now"
    head, cell = stack.tip_for(snap, cols, f"head:{c.key}").plain, stack.tip_for(snap, cols, f"tailnet:{c.key}").plain
    assert "the hint of your grange's last discovery" in head and "No device is known at this address now" in head
    assert "No device is known at this address" in cell and "handshake to show" in cell
    for said in (head, cell):
        assert "can't ask its sidecar" not in said and "the last values it gave" not in said, said
    assert not col(cols, "alice").stale and col(cols, "alice").at("tailnet").glyph == "●"


def test_your_own_sidecar_is_last_known_once_its_route_has_gone_quiet():
    """The grange answers the board and has not answered GET /v1/tailnet for some rounds. What
    your sidecar was then is not what it is: its cell is greyed like the teammates', and
    nothing it last said is drawn as a state of now."""
    alice = healthy("alice")
    alice.tailnet.stale = True
    snap = today([alice])
    snap.sidecar = Sidecar(state="ok", home_derp="headscale", stale=True)
    cols = stack.build(snap)
    me = cols[0]
    assert me.at("tailnet").ghost and me.at("tailnet").lines[0] == "stale" and me.at("tailnet").glyph == "·"
    assert me.brk is None and me.verdict == "you"
    tip = stack.tip_for(snap, cols, "tailnet:me").plain
    assert tip.startswith("· you = stale\nNothing new of your sidecar has reached the viewer lately")
    assert "GET /v1/tailnet" in tip and "last reported your sidecar as ok" in tip
    assert "your sidecar is up" not in tip and "answers your grange" not in tip and "Home relay" not in tip
    panel = "\n".join(t.plain for t in panels.tailnet(snap, 100, 14))
    assert "last known" in panel.splitlines()[0] and "not read lately" in panel and "no warnings" not in panel

    for was, verdict in (("no-control", "ctrl?"), ("no-socket", "sock?"), ("logged-out", "logout")):
        snap.sidecar = Sidecar(state=was, since=20.0, stale=True)
        me = stack.build(snap)[0]
        assert me.brk is None and me.verdict == "you" and me.at("tailnet").ghost, f"{was}, some rounds ago, is not {verdict} now"
        panel = "\n".join(t.plain for t in panels.tailnet(snap, 100, 14))
        assert "can't reach tailscaled" not in panel and "✗" not in panel.splitlines()[0]
        snap.sidecar = Sidecar(state=was, since=20.0)                 # the same, said just now
        assert stack.build(snap)[0].verdict == verdict


def test_an_idle_device_is_not_listed_as_relayed():
    """Online with no session open has no path in use, whatever round trip is remembered from
    when it had one. The panel counts it as idle, so it does not also call it relayed."""
    idle = Peer(key="100.64.0.11:7789", name="tobias", address="100.64.0.11:7789", hostname="grange-tobias",
                tailnet=Tailnet(online=True, path=None, rtt_ms=12.0, rtt_age=90.0, handshake_age=200.0),
                report=Report(seen_age=3.0, counter=535))
    said = "\n".join(t.plain for t in panels.tailnet(today([idle, healthy("alice")]), 100, 14))
    assert "1 direct · 0 relayed" in said and "· 1 idle" in said
    assert "relayed now nobody" in said and "tobias 12 ms" not in said
    drawn = next(t for t in panels.tailnet(today([idle]), 100, 14) if t.plain.startswith("rtt"))
    ticks = [str(span.style) for span in drawn.spans if drawn.plain[span.start:span.end] == "│"]
    assert ticks == [theme.MUTED], "its round trip is on the scale, in no path's color"


def test_a_path_through_another_device_is_drawn_as_relayed():
    """Tailscale can relay through a teammate's device where it used to need a DERP server.
    Either way no direct path was found, so it is drawn as relayed, and the tip says by what."""
    via = Peer(key="100.64.0.11:7789", name="tobias", address="100.64.0.11:7789", hostname="grange-tobias",
               tailnet=Tailnet(online=True, path="peer", relay="100.64.0.7:41641:vni:5", rtt_ms=31.4, handshake_age=20.0),
               report=Report(seen_age=3.0, counter=535))
    snap = today([via, healthy("alice")])
    cols = stack.build(snap)
    c = col(cols, "tobias")
    assert c.at("tailnet").glyph == "○" and c.at("tailnet").tone == "ok" and c.brk is None
    assert col(cols, "alice").at("tailnet").glyph == "●"
    tip = stack.tip_for(snap, cols, f"tailnet:{c.key}").plain
    assert tip.startswith("○ tobias = relayed\nNo direct path: everything goes through another device "
                          "(100.64.0.7:41641:vni:5).") and "DERP" not in tip and "the relay '" not in tip
    panel = "\n".join(t.plain for t in panels.tailnet(snap, 100, 12))
    assert "1 direct · 1 relayed" in panel and "tobias 31 ms" in panel
    assert "■ direct  ■ relayed" in panel and "max 31 ms tobias via a peer relay" in panel

    snap.events = [Event(40.0, "path", "tobias", False, None, "direct UDP lost: relayed through another device"),
                   Event(5.0, "path", "ivan", True, None, "direct again")]
    moved = next(t.plain for t in panels.tailnet(snap, 100, 12) if t.plain.startswith("moved"))
    assert moved == "moved  ivan → direct 5s ago · tobias → relayed 40s ago"
    assert "DERP" not in "\n".join(t.plain for t in panels.tailnet(snap, 100, 12)).replace("home DERP", "")


def test_what_a_grange_that_answered_does_not_have_is_not_blamed_on_a_route():
    """With GET /v1/mesh and GET /v1/tailnet both answering, a teammate can still have no
    binding, no gossip and no device: its report expired, and no address is bound to its id.
    That is what the grange said. It is not something the grange has yet to say."""
    gone = Peer(key="frank", name="frank", gone=Gone("expired", 19.0, 581.0))
    new = Peer(key="100.64.0.20:7789", name="zoe", address="100.64.0.20:7789", hostname="grange-zoe", bound=False,
               tailnet=Tailnet(online=True, path="direct", endpoint="10.9.9.9:41641", handshake_age=12.0))
    alice = healthy("alice", bound=True, gossip=Gossip(role="successor", last_ok_age=1.0))
    snap = today([gone, new, alice], has_mesh=True)
    cols = stack.build(snap)

    frank = col(cols, "frank")
    said = {kind: stack.tip_for(snap, cols, f"{kind}:{frank.key}").plain
            for kind in ("head", "tailnet", "gossip", "report", "verdict")}
    assert not [text for text in said.values() if "has not answered" in text], "both routes have answered"
    assert frank.at("gossip").lines[0] == ("fit", "none", "—") and frank.at("gossip").ghost
    assert frank.at("tailnet").lines[0][1] == "no device" and frank.at("tailnet").ghost
    assert "The name is the id of a grange your grange held a report of" in said["head"]
    assert "lists no device for it" in said["head"]
    assert said["tailnet"].startswith("· frank = no device\nYour sidecar lists no device for it")
    assert said["gossip"].startswith("· frank = none\nNo address is known for this grange now")
    assert stack.LAYERS[frank.brk] == "report" and frank.verdict == "expired", "what it breaks at is unchanged"

    zoe = col(cols, "zoe")                               # a device the grange's next discovery has yet to find
    tip = stack.tip_for(snap, cols, f"gossip:{zoe.key}").plain
    assert "none yet" in tip and "has not discovered this address" in tip and "has not answered" not in tip

    snap = today([gone])                                 # where a route has not answered, that is still what is said
    frank = col(stack.build(snap), "frank")
    cols = stack.build(snap)
    assert "GET /v1/mesh, which your grange has not answered" in stack.tip_for(snap, cols, f"gossip:{frank.key}").plain
    assert frank.at("gossip").lines[0] == stack.UNKNOWN
    snap = today([gone], has_tailnet=False)
    cols = stack.build(snap)
    frank = col(cols, "frank")
    assert frank.at("tailnet").lines[0] == stack.UNKNOWN
    assert "GET /v1/tailnet, which it has not answered" in stack.tip_for(snap, cols, f"tailnet:{frank.key}").plain


def test_tips_say_what_is_not_known_without_the_mesh():
    snap = today([healthy("alice"), device("judy", 14)])
    cols = stack.build(snap)
    key = col(cols, "alice").key
    assert "/v1/mesh" in stack.tip_for(snap, cols, f"gossip:{key}").plain
    assert "/v1/mesh" in stack.tip_for(snap, cols, f"report:{col(cols, 'judy').key}").plain
    assert "/v1/mesh" in stack.tip_for(snap, cols, "report:me").plain, "nor your own counter"
    assert "GET /v1/tailnet" not in stack.tip_for(snap, cols, f"tailnet:{key}").plain, "it answered: nothing to say of it"
    assert "4ms" in stack.tip_for(snap, cols, f"tailnet:{key}").plain and "40 s" in stack.tip_for(snap, cols, f"tailnet:{key}").plain


def test_a_cell_below_a_break_does_not_say_so_in_its_tip():
    """It is drawn greyed, which is the grid's to show. Where the column breaks is said by the
    verdict's tip, and by the diagnosis."""
    snap = demo_at(165)
    cols = stack.build(snap)
    frank = col(cols, "frank")
    assert frank.brk is not None and stack.LAYERS[frank.brk] != "report"
    for kind in ("tailnet", "gossip", "report"):
        tip = stack.tip_for(snap, cols, f"{kind}:{frank.key}").plain
        assert "consequence" not in tip and "breaks at" not in tip and "Greyed" not in tip, kind
    assert f"breaks at {stack.LAYERS[frank.brk]}" in stack.tip_for(snap, cols, f"verdict:{frank.key}").plain


def test_the_diagnosis_lists_breaks_yours_first_and_strangers_last():
    snap = demo_at(120)
    lines = stack.diagnosis(stack.build(snap), snap, 200).plain.splitlines()
    assert lines[0].startswith("diagnosis") and lines[1].split()[1] == "you"
    snap = demo_at(165)
    text = stack.diagnosis(stack.build(snap), snap, 200).plain
    assert "100.64.0.40" in text and "R5.13" in text


def test_the_diagnosis_lists_what_is_yours_to_fix_then_the_breaks_row_by_row_then_what_is_late_then_strangers():
    snap = mesh_of(every_kind())
    snap.sidecar = Sidecar(state="no-socket", since=40.0)
    snap.strangers = [Event(age=30, kind="refused", peer="100.64.0.40", ok=False, status=403,
                            note="source device does not carry the grange tag (tagged-devices)"),
                      Event(age=9, kind="refused", peer="100.64.0.41", ok=False, status=409,
                            note="proto 2, this grange speaks 3")]
    rows = stack.diagnosis(stack.build(snap), snap, 300).plain.splitlines()
    assert rows[0].startswith("diagnosis")
    assert [row.split()[1] for row in rows[1:3]] == ["you", "mira?"], "a newer grange is yours to fix, as your sidecar is"
    assert [row.split()[1] for row in rows[3:15]] == ["hal", "frank", "ivan?", "judy?", "kenji?", "peggy", "tobias",
                                                      "carole", "gus", "heidi", "walt", "bobby"]
    assert [row.split()[2] for row in rows[3:15]] == ["tailnet"] + ["gossip"] * 6 + ["report"] * 5, "in the rows' order"
    assert [row.split()[0] for row in rows[1:15]] == ["✗"] * 13 + ["◐"], "and what is only late comes after what breaks"
    assert rows[-2:] == [" ✗ 100.64.0.40      refused 403 30s ago: source device does not carry the grange tag (R5.13)"
                         "  — not a discovered address; the ACL should have stopped it",
                         " ✗ 100.64.0.41      refused 409 9s ago: proto 2, this grange speaks 3 (R5.11)"
                         "  — no longer a discovered address"]
    assert not [row for row in rows if row.split()[1] in ("carol", "carol?")], "a grange of another group has no line"


def test_the_diagnosis_says_what_today_cannot_show():
    snap = today([device("judy", 14)])
    text = stack.diagnosis(stack.build(snap), snap, 200).plain
    assert "/v1/mesh, which this grange has not answered" in text and "not known until it does" in text
    snap = mesh_of([healthy("alice", bound=True, gossip=Gossip(role="pool", last_ok_age=1.0))])
    assert stack.diagnosis(stack.build(snap), snap, 200).plain.splitlines()[1:] == [
        " ● every column reads green down to its report"], "and with both routes answering, that alone"


def test_unreachable_says_that_the_port_is_all_it_reads():
    """Which container is down, or whether Docker is, the viewer cannot say: it asks nobody but
    the grange. It says so, and says where to look."""
    snap = today(reachable=False, unreachable_for=12.0, port=7788)
    text = stack.unreachable(snap, 200).plain
    lines = text.splitlines()
    assert "127.0.0.1:7788" in lines[1] and "connection refused for 12s" in lines[1]
    assert "not known from here" in text and "reads this port and nothing else" in text
    assert "docker compose ps" in text, "where to look"
    assert "lead agents and frolic can't reach it either" in text and "teammates' granges drop yours within 60 s" in text
    assert lines[-1].split()[:2] == ["▲", "fix"] and "make up" in lines[-1]
    assert len(lines) <= stack.DIAG_MIN - 1, "it fits the smallest diagnosis there is"
    never = stack.unreachable(today(reachable=False, ever_reached=False, unreachable_for=3.0), 200).plain
    assert "nothing has answered yet" in never


def test_a_grange_on_another_computer_that_does_not_answer_is_not_said_to_be_down():
    """Its port may be closed to this computer while it runs. Nothing read here tells that from
    a grange that is stopped, so neither is claimed, and what to do is said of its computer."""
    snap = today(reachable=False, unreachable_for=12.0, host="192.168.1.20", port=17981)
    text = stack.unreachable(snap, 200).plain
    lines = text.splitlines()
    assert lines[1].split() == ["✗", "192.168.1.20:17981", "no", "answer", "for", "12s"], "not: connection refused"
    assert "a grange opens it to its own computer only, unless it is set up to open it further" in text
    assert "docker compose ps, in agent-grange, on its computer" in text
    assert "drop yours" not in text and "nothing is known of it from here" in text
    assert lines[-1].split()[:2] == ["▲", "fix"] and "make up, on its computer · another address: s" in lines[-1]
    assert len(lines) <= stack.DIAG_MIN - 1, "it fits the smallest diagnosis there is"
    assert "127.0.0.1" not in text
    for host in ("127.0.0.1", "localhost", "::1"):                  # this computer's own, by any of its names
        here = stack.unreachable(today(reachable=False, unreachable_for=12.0, host=host), 200).plain
        assert "connection refused for 12s" in here and "on its computer" not in here, host


def test_an_address_longer_than_the_diagnosis_column_keeps_clear_of_what_is_said_of_it():
    for host, where in (("fd7a:115c:a1e0::5", "[fd7a:115c:a1e0::5]:7788"), ("grange.tailnet.example", "grange.tailnet.example:7788")):
        row = stack.unreachable(today(reachable=False, unreachable_for=12.0, host=host), 200).plain.splitlines()[1]
        assert row == f" ✗ {where}  no answer for 12s"
        stale = stack.not_running(not_running(host=host), 200).plain.splitlines()
        assert stale[1].startswith(f" ✗ {where}  answers 503 to every request")
        assert stale[-1].endswith("cd docker && make update, in agent-grange, on its computer")
    assert stack.unreachable(today(reachable=False, unreachable_for=12.0), 200).plain.splitlines()[1] == \
        " ✗ 127.0.0.1:7788  connection refused for 12s", "and a short one stands in the column, as ever"


def test_an_address_that_just_fits_the_diagnosis_column_stands_in_it():
    """The README's own tunnel, 127.0.0.1:17788, is 15 characters in a column of 16. What is
    said of it starts where the rows under it start, and one character more pushes it along."""
    def starts(port: int) -> list:
        rows = stack.unreachable(today(reachable=False, unreachable_for=12.0, port=port), 200).plain.splitlines()[1:]
        said = ("connection refused", "not known from here", "cd docker", "lead agents", "nothing restarts")
        return [row.index(word) for row, word in zip(rows, said)]

    assert starts(7788) == starts(17788) == [19] * 5
    assert stack.unreachable(today(reachable=False, unreachable_for=12.0, host="127.0.0.10", port=17788),
                             200).plain.splitlines()[1] == " ✗ 127.0.0.10:17788  connection refused for 12s"


def test_the_height_budget_keeps_room_for_the_diagnosis_and_the_lead_agents():
    for height in range(24, 80):
        band, lines, gap = stack.fit_height(height)
        body = sum(min(lines, stack.MAX_LINES.get(layer, lines)) for layer in stack.LAYERS)
        used = 3 + band + 4 + body + (len(stack.LAYERS) - 1) * gap + stack.STRIP_H    # the agents' strip under it
        assert band >= stack.PANEL_MIN and lines in (2, 3)
        if height >= 40:
            assert height - used >= stack.DIAG_MIN - 1 + stack.NEWS_MIN, height    # and the lead agents under it


def test_strangers_are_the_latest_refusal_per_source():
    snap = today()
    snap.strangers = [Event(age=30, kind="refused", peer="100.64.0.40", ok=False, status=403, note="a"),
                      Event(age=5, kind="refused", peer="100.64.0.40", ok=False, status=403, note="b")]
    assert [e.note for e in stack.strangers(snap)] == ["b"]


# ---- a grange that turns the viewer's calls away (agent-grange 1.3.0) -----------------------------------
@pytest.mark.parametrize("reason, state, numbers, why, fix", [
    ("call_not_signed", "none", {}, "it answers signed calls only, and the viewer has no key", "key file in the settings: s"),
    ("call_not_signed", "locked", {}, "the viewer's key is not open", "its passphrase, in the settings: s"),
    ("call_not_signed", "problem", {}, "the viewer's key file cannot be used", "another key file, in the settings: s"),
    ("no_key_entry", "ready", {}, "it remembers no key for the read-only agent mira-reader in the group default",
     "make new-key ID=mira-reader READ_ONLY=1"),
    ("key_removed", "ready", {"key_serial_remembered": 4}, "mira-reader's key was removed (serial 4)",
     "make new-key ID=mira-reader READ_ONLY=1"),
    ("key_serial_mismatch", "ready", {"key_serial_remembered": 5},
     "it remembers serial 5 for mira-reader, and this key is serial 3", "the newer key's file, in the settings: s"),
    ("key_serial_mismatch", "ready", {"key_serial_remembered": 2},
     "it remembers serial 2 for mira-reader, and this key is serial 3", "nothing, unless it lasts"),
    ("signature_invalid", "ready", {}, "the signature does not check against the key it remembers for mira-reader",
     "the key file that came with that entry"),
    ("signed_too_long_ago", "ready", {"signed_at": 1798362000000, "grange_clock": 1798362300000},
     "this computer's clock is 5m00 behind the grange's", "set this computer's clock"),
    ("signed_too_far_ahead", "ready", {"signed_at": 1798362090000, "grange_clock": 1798362000000},
     "this computer's clock is 1m30 ahead of the grange's", "set this computer's clock"),
    ("signed_too_long_ago", "ready", {}, "this computer's clock is more than 60 s behind the grange's", "clock"),
    ("group_not_carried", "ready", {}, "it does not carry the group default, which this key is for", "a grange of that group"),
    ("group_without_superuser_key", "ready", {}, "it carries the group default with no super user key", "GRANGE_GROUPS"),
    ("not_the_signers_group", "ready", {}, "another group than the group default", "g shows the key's own group"),
    ("a_code_from_a_later_release", "ready", {}, "the grange's own words for it", "the settings: s"),
])
def test_each_way_a_grange_turns_the_viewer_away_is_said_with_what_puts_it_right(reason, state, numbers, why, fix):
    snap = turned_away(reason, state, **numbers)
    said, so, mend = stack.refusal_words(snap)
    assert why in said and fix in mend and so
    rows = stack.turned_away(snap, 200).plain.split("\n")
    assert rows[0] == "diagnosis  the grange turns the viewer's calls away" and len(rows) == 6
    assert rows[1].startswith(" ✗ 127.0.0.1:7788  answers 401 to every call for 12s · ") and why in rows[1]
    assert [row[3:19].strip() for row in rows[2:]] == ["signing as", "so", "not shown", "fix"] and fix in rows[5]
    assert all(len(row) <= 60 for row in stack.turned_away(snap, 60).plain.split("\n")), "cut, never wrapped"


def test_the_diagnosis_says_who_the_viewer_signs_as_and_what_it_still_shows():
    rows = stack.turned_away(turned_away("key_removed", "ready", ever=True, since=75.0), 200).plain.split("\n")
    assert rows[2].endswith("mira-reader, a read-only agent of the group default · key serial 3")
    assert rows[4].endswith("what it holds now · the window shows what it said 1m15 ago")
    rows = stack.turned_away(turned_away(), 200).plain.split("\n")
    assert rows[2].endswith("nobody: no key file is named") and rows[4].endswith("nothing was read of it")
    assert stack.turned_away(turned_away(state="locked"), 200).plain.split("\n")[2].endswith("the key file is not open")
    forbidden = turned_away("key_kind_not_allowed", "ready", status=403)
    assert "answers 403 to every call" in stack.turned_away(forbidden, 200).plain


def test_the_diagnosis_does_not_say_the_window_shows_what_it_no_longer_does():
    """The last the grange said was that its image was out of date: the window let that go."""
    was_read = turned_away("call_not_signed", ever=True, since=75.0)
    rows = stack.turned_away(was_read, 200, False).plain.split("\n")
    assert rows[4].endswith("anything it holds: nothing was read of it since its image was out of date")
    assert stack.turned_away(turned_away(), 200, False).plain.split("\n")[4].endswith("nothing was read of it")


# ---- a grange the viewer sends nothing to (agent-grange 1.5.0) ------------------------------------------
def rows_of(snap, width: int = 220, shows: bool = True) -> list:
    return stack.sent_nothing(snap, width, shows).plain.split("\n")


def test_a_fingerprint_nobody_has_confirmed_is_shown_whole_with_what_to_compare_it_with():
    rows = rows_of(sent_nothing())
    assert rows[0] == "diagnosis  nothing is sent to the grange" and len(rows) == 6, "the fix is in view"
    assert rows[1] == (" ✗ 127.0.0.1:7788  it shows a fingerprint that nobody has confirmed here · nothing is sent to "
                       "it for 12s")
    assert rows[2].split() == ["it", "shows", PRINT]
    assert "the TLS key that make up prints in agent-grange on this computer" in rows[3]
    assert "(R5.52)" in rows[4] and rows[5].endswith("confirm it if they are the same, in the settings: s")
    elsewhere = rows_of(sent_nothing(host="192.168.1.20"))
    assert elsewhere[3].split(None, 2)[2] == "the one its user sent you, by a way nobody on the network can change"


def test_another_fingerprint_than_the_one_confirmed_is_shown_beside_it():
    rows = rows_of(sent_nothing("changed", ever=True, since=42.0))
    assert rows[1].endswith("it shows another fingerprint than the one confirmed here · nothing is sent to it for 42s "
                            "· the window shows what it said before")
    assert not rows_of(sent_nothing("changed", ever=True), shows=False)[1].endswith("said before")
    assert rows[2].split() == ["confirmed", PRINT] and rows[3].split() == ["it", "shows", "now", OTHER_PRINT]
    assert "the viewer cannot tell which (R5.52)" in rows[4] and "looks again by itself" in rows[4]
    assert rows[5].endswith("forget the old one in the settings, s, only if the grange's user says its key is new")


def test_what_does_not_speak_tls_or_not_as_a_grange_does_says_so_and_what_to_do():
    plain = rows_of(sent_nothing("plain"))
    assert plain[1].endswith("what answers there does not speak TLS · nothing is sent to it for 12s")
    assert plain[2].endswith("anything it holds: nothing was read of it")
    assert "a grange of agent-grange 1.5.0 answers over an encrypted connection alone" in plain[3]
    assert plain[4].endswith("cd docker && make update, in agent-grange · another address: s")
    assert rows_of(sent_nothing("plain", host="10.0.0.5"))[4].endswith("in agent-grange, on its computer · another address: s")
    unfit = rows_of(sent_nothing("unfit"))
    assert ("makes no encrypted connection as a grange does (the encrypted connection failed: bad signature) · "
            "nothing is sent to it") in unfit[1]
    assert "X25519MLKEM768" in unfit[3] and unfit[4].endswith("the address and the port of a grange, in the settings: s")
    was_read = rows_of(sent_nothing("plain", ever=True, since=75.0))
    assert was_read[2].endswith("what it holds now · the window shows what it said 1m15 ago")
    assert rows_of(sent_nothing("plain", ever=True, since=75.0), shows=False)[2].endswith("nothing was read of it")


@pytest.mark.parametrize("state, what, fix", [
    ("none", "the viewer has no key to sign its calls with", "name a read-only agent's key file in the settings: s · "
     "the group's super user makes one: make new-key ID=<id> READ_ONLY=1"),
    ("locked", "the viewer's key is not open", "its passphrase, in the settings: s"),
    ("problem", "the viewer's key file cannot be used", "another key file, in the settings: s"),
])
def test_a_viewer_with_no_key_open_says_it_asks_nothing_and_that_the_grange_is_the_one_confirmed(state, what, fix):
    rows = rows_of(sent_nothing("unsigned", state))
    assert rows[1].endswith(f"{what} · nothing is sent to it for 12s") and rows[5].endswith(fix)
    assert rows[3].split(None, 2) == ["its", "fingerprint", "the one that was confirmed here"]
    assert stack.unsent_words(sent_nothing("unsigned", state))[0] == what


def test_a_fingerprint_is_shown_to_its_last_digit_in_a_window_of_80_columns():
    """It is there to be compared, and two may differ in no more than their ends."""
    for width in (78, 88, 89, 90, 120):          # 78 is what such a window has for the diagnosis
        assert rows_of(sent_nothing(), width)[2].endswith(PRINT), width
        changed = rows_of(sent_nothing("changed"), width)
        assert changed[2].endswith(PRINT) and changed[3].endswith(OTHER_PRINT), width
    assert [row.split()[0] for row in rows_of(sent_nothing("changed"), 78)[2:4]] == ["was", "now"]


def test_a_row_of_the_diagnosis_is_cut_and_never_wrapped_however_narrow_the_window():
    for kind in ("unconfirmed", "changed", "plain", "unfit", "unsigned"):
        for width in (60, 100):
            rows = rows_of(sent_nothing(kind), width)
            assert len(rows) <= 6 and all(len(row) <= width for row in rows), (kind, width)
