# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Stack's logic: where each column breaks, what it says about it, and that what is not
known is drawn as not known and never counts as a break."""
from __future__ import annotations

import panels
import stack
import theme
from demo import DemoSource
from model import Event, Gone, Gossip, Peer, Record, Sidecar, Snapshot, Tailnet
from standins import healthy, not_running, today


def demo_at(t: float) -> Snapshot:
    return DemoSource(start=t).snapshot()


def col(cols: list, name: str) -> stack.Column:
    found = [c for c in cols if c.name == name]
    assert len(found) == 1, f"{name}: {len(found)} columns"
    return found[0]


# ------------------------------------------------------------------------------- the demo's moments
def test_every_column_has_one_cell_per_layer_and_you_come_first():
    cols = stack.build(demo_at(165))
    assert cols[0].key == "me" and cols[0].name == "you"
    assert all(len(c.cells) == len(stack.LAYERS) for c in cols)


def test_each_failure_breaks_at_its_own_height():
    cols = stack.build(demo_at(165))
    frank, judy, mira, kenji = (col(cols, n) for n in ("frank", "judy", "mira", "kenji"))
    assert stack.LAYERS[frank.brk] == "gossip" and frank.verdict == "timeout"
    assert stack.LAYERS[judy.brk] == "gossip" and judy.verdict == "refused"
    assert stack.LAYERS[mira.brk] == "gossip" and mira.verdict == "outdated"
    assert stack.LAYERS[kenji.brk] == "farm" and kenji.verdict == "no farm"
    assert "proto-judy" in judy.diag[2] and "R5.11" in judy.diag[2]
    assert "503" in mira.diag[2]
    assert "lid" in frank.diag[3]
    assert col(cols, "alice").brk is None and col(cols, "alice").verdict == "ok"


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


# ------------------------------------------------------------------------- what today's grange gives
def test_without_the_mesh_gossip_is_not_known_and_breaks_nothing():
    cols = stack.build(today([healthy("alice")]))
    alice = col(cols, "alice")
    assert alice.at("gossip").ghost and alice.at("gossip").tone == "none"
    assert alice.brk is None and alice.verdict == "ok"
    assert alice.at("record").lines[1] == "", "no rev or counter to show"
    assert alice.label == "alice", "unknown binding is not shown as unbound"


def test_without_the_mesh_a_tagged_device_with_no_record_still_reads_as_a_break():
    judy = Peer(key="100.64.0.14:7789", name="judy", address="100.64.0.14:7789", hostname="grange-judy",
                tailnet=Tailnet(online=True, path="direct", rtt_ms=5.0, handshake_age=300.0))
    c = col(stack.build(today([judy])), "judy")
    assert stack.LAYERS[c.brk] == "record" and c.verdict == "no body"
    assert "/v1/mesh" in c.diag[3]


def test_a_record_held_and_not_heard_from_reads_silent():
    """Past 45 s a record still held is the column's break, and its cell is a bar. The verdict
    was read off the cell's first line, so it was the bar: the verdict row could not print it,
    and the viewer died each time a teammate went quiet (0.1.1)."""
    quiet = healthy("lightsail-test")
    quiet.record.seen_age = 50.0
    snap = today([quiet])
    cols = stack.build(snap)
    c = col(cols, "lightsail-test")
    assert c.at("record").tone == "bad" and c.at("record").lines[0][0] == "bar"
    assert stack.LAYERS[c.brk] == "record" and c.verdict == "silent" and c.vtone == "bad"
    assert "record seen 50s ago" in c.diag[2] and "expires in 10 s" in c.diag[2] and "R6.4" in c.diag[2]
    assert "/v1/mesh" not in c.diag[3], "that advice is for a column with no record at all"
    assert "silent" in stack.grid(cols, 150, 2, 0, stack.View()).plain
    assert "silent" in stack.tip_for(snap, cols, f"verdict:{c.key}").plain
    said = stack.diagnosis(cols, snap, 148).plain.splitlines()[1]
    assert "lightsail-test record" in said, "a long name does not run into the layer's"
    assert "record seen 50s ago" in said and "no longer reaches yours" in said, "and it fits the usual window"


def test_every_verdict_is_a_word_and_every_state_draws():
    """A cell's first line can be a bar or a set of variants. Whatever the ages, each column's
    verdict is a word, and the grid, the diagnosis, the detail and every tip can be drawn."""
    for mesh in (False, True):
        for seen in range(0, 61, 3):
            for farm in (None, 5.0, 50.0, 70.0):
                p = healthy("alice", **({"bound": True, "gossip": Gossip(role="pool", last_ok_age=1.0)} if mesh else {}))
                p.record.seen_age, p.record.farm_age, p.record.farm_stale = float(seen), farm, farm == 70.0
                snap = today([p], has_mesh=mesh)
                cols = stack.build(snap)
                where = (mesh, seen, farm)
                assert all(isinstance(c.verdict, str) and c.verdict for c in cols), where
                for width in (60, 100, 150):
                    stack.grid(cols, width, 3, 1, stack.View())
                stack.diagnosis(cols, snap, 200)
                for c in cols:
                    stack.detail(c)
                    for kind in ("head", "tailnet", "gossip", "record", "farm", "verdict"):
                        assert stack.tip_for(snap, cols, f"{kind}:{c.key}") is not None, where


def test_a_record_that_went_says_how():
    gone = Peer(key="frank", name="frank", hostname="grange-frank",
                tailnet=Tailnet(online=True, path="direct", rtt_ms=5.0, handshake_age=200.0),
                gone=Gone(kind="expired", age=30.0))
    c = col(stack.build(today([gone])), "frank")
    assert c.verdict == "expired" and "no heartbeat" in c.diag[3]


def test_no_sidecar_data_is_not_a_break():
    alice = Peer(key="alice", name="alice", record=Record(seen_age=3.0, farm_age=8.0, farm_stale=False, agents=2))
    snap = today([alice])
    snap.has_tailnet, snap.sidecar = False, Sidecar(state="unknown")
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
    snap.me.farm_age, snap.me.farm_stale = 90.0, True
    me = stack.build(snap)[0]
    assert stack.LAYERS[me.brk] == "farm" and me.vtone == "you"
    snap = today()
    snap.me.duplicate_id = True
    assert stack.build(snap)[0].verdict == "dup id"


# ------------------------------------------------------------- the grange refuses every request
def device(name: str, octet: int = 9, **kw) -> Peer:
    """A device the sidecar lists, and nothing the grange said: all a source hands on while
    the grange refuses everything."""
    return Peer(key=f"100.64.0.{octet}:7789", name=name, address=f"100.64.0.{octet}:7789", hostname=f"grange-{name}",
                tailnet=Tailnet(online=True, path="derp", relay="hs", rtt_ms=43.0, handshake_age=12.0, **kw))


def test_a_grange_that_refuses_everything_shows_no_record_as_held_or_as_missing():
    cols = stack.build(not_running([device("lightsail-test")]))
    me, peer = cols[0], col(cols, "lightsail-test")
    assert me.verdict == "stopped" and me.vtone == "you" and stack.LAYERS[me.brk] == "gossip"
    assert me.diag[0] == "you" and "not running" in me.diag[2] and "503" in me.diag[2] and me.diag[3] == "make update"
    assert "3f4d4a6" in me.diag[2] and "4fc66bd" in me.diag[2]
    assert me.at("tailnet").ghost and me.at("tailnet").tone == "none", "its sidecar is known through it: not known now"
    assert me.at("gossip").lines == ["stopped", "503"]
    for layer in ("record", "farm"):
        assert me.at(layer).ghost and me.at(layer).tone == "none", layer
    assert peer.at("tailnet").tone == "ok" and not peer.at("tailnet").ghost and peer.at("tailnet").glyph == "○"
    for layer in ("gossip", "record", "farm"):
        cell = peer.at(layer)
        assert cell.ghost and cell.tone == "none" and cell.lines[0] == stack.UNKNOWN, layer
    assert peer.brk is None and peer.diag is None, "not known is not a break"
    assert peer.verdict == "unknown" and peer.vtone == "none", "and it is not ok either"


def test_what_a_source_hands_on_anyway_is_still_not_drawn():
    """The view does not rely on the source: a record, a gone mark or an exchange that comes
    with a refusing Snapshot is last known at best."""
    snap = not_running([healthy("alice", bound=True, gossip=Gossip(role="successor", last_ok_age=1.0)),
                        Peer(key="frank", name="frank", gone=Gone("expired", 30.0)),
                        Peer(key="judy", name="judy", bound=False, tailnet=Tailnet(online=True, path="direct"))])
    cols = stack.build(snap)
    alice, frank, judy = (col(cols, n) for n in ("alice", "frank", "judy"))
    assert all(alice.at(layer).ghost for layer in ("gossip", "record", "farm"))
    assert alice.verdict == "unknown" and alice.peer.record is None and alice.peer.gossip is None
    assert frank.at("record").ghost and frank.verdict == "unknown", "not 'expired': nobody knows that now"
    assert judy.label == "judy", "nor that nobody has answered there"
    drawn = stack.grid(cols, 120, 3, 1, stack.View()).plain
    assert "━" not in drawn and "expired" not in drawn and "agent" not in drawn, "no bar and no word from before"
    for c in cols[1:]:
        said = stack.detail(c).plain + "".join(stack.tip_for(snap, cols, f"{kind}:{c.key}").plain
                                               for kind in ("head", "gossip", "record", "farm", "verdict"))
        for old in ("seen 3", "last push", "agent(s)", "successor", "expired 30", "bound"):
            assert old not in said, (c.name, old)


def test_while_the_grange_refuses_the_tailnet_row_is_still_judged():
    off = Peer(key="100.64.0.13:7789", name="carol", address="100.64.0.13:7789", hostname="grange-carol",
               tailnet=Tailnet(online=False))
    carol = col(stack.build(not_running([off, device("dave")])), "carol")
    assert carol.verdict == "offline" and stack.LAYERS[carol.brk] == "tailnet"
    assert "headscale says offline" in carol.diag[2] and "not known" in carol.diag[2]


def test_tips_say_why_nothing_is_known_while_the_grange_refuses():
    snap = not_running([device("lightsail-test")])
    cols = stack.build(snap)
    key = col(cols, "lightsail-test").key
    for kind in ("gossip", "record", "farm"):
        for which in ("me", key):
            tip = stack.tip_for(snap, cols, f"{kind}:{which}").plain
            assert "not running" in tip and "503" in tip and "make update" in tip, (kind, which)
            assert "/v1/mesh" not in tip, "the mesh is not what is missing"
        assert "not running" in stack.tip_for(snap, cols, f"layer:{kind}").plain
    assert "2h13" in stack.tip_for(snap, cols, "gossip:me").plain
    assert "43ms" in stack.tip_for(snap, cols, f"tailnet:{key}").plain, "live: it is the sidecar's"
    assert "not running" in stack.tip_for(snap, cols, f"verdict:{key}").plain
    assert "not running" in stack.tip_for(snap, cols, f"head:{key}").plain
    assert "not running" in stack.detail(col(cols, "lightsail-test")).plain
    assert "make update" in stack.detail(cols[0]).plain


def test_the_diagnosis_of_a_grange_that_refuses_everything():
    snap = not_running([device("lightsail-test")], port=7788)
    text = stack.not_running(snap, 240).plain
    lines = text.splitlines()
    assert "not running" in lines[0] and "out of date" in lines[0]
    assert "127.0.0.1:7788" in lines[1] and "503" in lines[1] and "2h13" in lines[1]
    assert "1 commit(s) behind" in lines[1] and "3f4d4a6" in lines[1] and "4fc66bd" in lines[1]
    assert "R5.16" in text and "not shown" in text and "nor what its sidecar says" in text
    assert "docker" not in text.replace("cd docker", ""), "nothing is asked of Docker, so nothing is said of it"
    assert lines[-1].split()[:2] == ["▲", "fix"] and "make update" in lines[-1]
    assert len(lines) <= stack.DIAG_MIN - 1, "it fits the smallest diagnosis there is"
    for width in (148, 118, 98, 60):                       # cut to the width, never wrapped onto a row more
        cut = stack.not_running(snap, width)
        assert cut.plain.count("\n") == len(lines) - 1 and all(len(row) <= width for row in cut.plain.splitlines())
        assert "make update" in cut.plain.splitlines()[-1]
    assert all(len(row) <= 98 for row in stack.unreachable(today(reachable=False, unreachable_for=12.0), 98).plain.splitlines())
    assert "4fc66bd" in stack.not_running(snap, 148).plain.splitlines()[1], "the commits fit the usual window"


def test_the_liveness_panel_shows_no_record_while_the_grange_refuses():
    snap = not_running([healthy("alice"), device("lightsail-test")])
    said = "\n".join(t.plain for t in panels.liveness(snap, 72, 10))
    assert "not running" in said and "503" in said and "make update" in said
    assert "alice" not in said and "●" not in said, "no dot for a record nobody can vouch for"
    paths = "\n".join(t.plain for t in panels.tailnet(snap, 72, 10))
    assert "not known" in paths and "not running" in paths and "503" in paths
    assert "lightsail-test" not in paths and "direct" not in paths, "nor a path: the sidecar is known through the grange"


def test_the_liveness_panels_title_is_its_name_alone():
    """The axis under it says what is drawn against what: seconds, and the expiry at 60 s. The
    title gives the panel's name, and at its right how many records are live."""
    for snap in (demo_at(165), not_running([healthy("alice")])):
        title = panels.liveness(snap, 72, 10)[0].plain
        assert title.split()[0] == "liveness" and "R6.4" not in title and "seen age" not in title
        assert not title.split()[1][0].isalnum(), "after the name comes the mark of the count at the right"
    assert "expire 60 s" in "\n".join(t.plain for t in panels.liveness(demo_at(165), 72, 10))


def test_the_tailnet_panels_title_is_its_name_alone():
    """As the liveness panel's is. At its right are the paths counted, direct and relayed, or
    that they are not known."""
    for snap in (demo_at(165), not_running([healthy("alice")]), today([healthy("alice")], has_tailnet=False)):
        title = panels.tailnet(snap, 72, 10)[0].plain
        assert title.split()[0] == "tailnet" and "sidecars" not in title and "relayed by your grange" not in title
        assert not title.split()[1][0].isalnum(), "after the name comes the mark of what is at the right"
    assert " direct · " in panels.tailnet(demo_at(165), 72, 10)[0].plain
    def title(width: int) -> str:
        return panels.tailnet(demo_at(165), width, 10)[0].plain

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
            "needs mesh", "no mesh", "would say")


def test_nothing_says_the_mesh_route_does_not_exist():
    """A grange that has not answered GET /v1/mesh has not answered it: the app says what it
    saw, and nothing about what agent-grange has or has not built."""
    snap = today([healthy("alice"),
                  Peer(key="100.64.0.14:7789", name="judy", address="100.64.0.14:7789", hostname="grange-judy",
                       tailnet=Tailnet(online=True, path="direct", rtt_ms=5.0, handshake_age=300.0)),
                  Peer(key="frank", name="frank", gone=Gone("gone", 30.0))])
    cols = stack.build(snap)
    said = [stack.diagnosis(cols, snap, 400).plain, stack.grid(cols, 170, 3, 1, stack.View()).plain]
    said += [stack.detail(c).plain for c in cols]
    for c in cols:
        said += [stack.tip_for(snap, cols, f"{kind}:{c.key}").plain
                 for kind in ("head", "tailnet", "gossip", "record", "farm", "verdict")]
    said += [stack.tip_for(snap, cols, f"layer:{layer}").plain
             for layer in ("headscale", "tailnet", "gossip", "record", "farm", "verdict")]
    for text in said:
        for phrase in OUTDATED:
            assert phrase not in text, (phrase, text)
    alice = col(cols, "alice")
    assert "has not answered" in stack.tip_for(snap, cols, f"gossip:{alice.key}").plain
    assert alice.at("gossip").lines[0] == stack.UNKNOWN
    assert "has not answered" in stack.detail(alice).plain and "has not answered" in stack.detail(cols[0]).plain


def test_a_grange_alone_on_the_tailnet_is_not_failing():
    snap = today()
    snap.me.last_gossip_age = None
    me = stack.build(snap)[0]
    assert me.brk is None and me.at("gossip").lines[0] == "alone"


def test_a_stale_farm_is_a_break_and_a_slow_one_a_warning():
    slow = healthy("dave")
    slow.record.farm_age = 50.0
    stale = healthy("kenji")
    stale.record.farm_age, stale.record.farm_stale = 80.0, True
    cols = stack.build(today([slow, stale]))
    assert col(cols, "dave").vtone == "warn" and col(cols, "dave").verdict == "farm"
    assert col(cols, "kenji").vtone == "bad" and col(cols, "kenji").verdict == "no farm"


def test_gossip_failing_means_marked_or_last_thing_failed():
    assert Gossip(role="pool", failed=True).failing
    assert Gossip(role="pool", last_ok_age=10.0, last_fail_age=3.0).failing
    assert not Gossip(role="pool", last_ok_age=3.0, last_fail_age=10.0).failing
    assert not Gossip(role="pool", last_ok_age=3.0).failing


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
        for kind in ("head", "tailnet", "gossip", "record", "farm", "verdict"):
            assert f"{kind}:{c.key}" in keys
            tip = stack.tip_for(snap, cols, f"{kind}:{c.key}")
            assert tip is not None and tip.plain.strip(), f"{kind}:{c.key}"
    for layer in ("headscale", "tailnet", "gossip", "record", "farm", "verdict"):
        assert f"layer:{layer}" in keys and stack.tip_for(snap, cols, f"layer:{layer}") is not None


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

    def old(name: str, proto: int = 1) -> Peer:
        return Peer(key=name, name=name, address=f"100.64.0.{len(name)}:7789", bound=False,
                    tailnet=Tailnet(online=True, path="direct"),
                    gossip=Gossip(role="outside", failed=True, last_fail_age=21.5, last_status=409, fails=7,
                                  last_note=f"proto 2, this grange speaks {proto}", proto=proto))

    def mine(peers: list, **me):
        snap = today(peers, has_mesh=True)
        snap.me.proto, snap.me.last_gossip_age, snap.me.peers_discovered, snap.me.peers_live = 2, None, len(peers), 0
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
    gone = Peer(key="frank", name="frank", gone=Gone("expired", 19.0, 581.0))          # a record that is gone is nobody to try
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
    col_, tip, said = mine([off("aa"), old("bbb", proto=3), old("cccc", proto=3)])
    assert col_.at("gossip").lines[0] == ("fit", "older proto", "older", "old") and col_.at("gossip").tone == "you"
    assert (col_.verdict, col_.vtone) == ("old proto", "you")
    assert col_.diag == ("you", "gossip", "your grange speaks protocol 2, an older version than 2 teammates' granges: "
                                         "they refuse each other (R5.11)", "make update, in agent-grange")
    assert tip.plain.splitlines()[:2] == ["✗ you = older protocol than 2 teammates' granges",
                                          "Yours speaks protocol 2 and theirs a newer one, so they refuse each other. "
                                          "make update, in agent-grange."]
    assert tip.spans[0].style == theme.WAITING and "docker compose logs" not in said


def test_a_grange_on_an_older_protocol_is_said_to_be_in_its_column_and_not_just_refused():
    """Its grange answers 409 to every exchange because it speaks another version of the protocol
    than yours. The gossip cell, the verdict, the diagnosis and the tips say that, and whose
    move it is: theirs when theirs is the older, yours (yellow) when yours is."""
    def other(name: str, proto, **kw) -> Peer:
        kw = {"role": "outside", "failed": True, "last_fail_age": 21.5, "last_status": 409, "fails": 7,
              "last_note": f"proto 2, this grange speaks {proto}", "sent": {"probe": 7}, "proto": proto, **kw}
        return Peer(key=name, name=name, address=f"100.64.0.{len(name)}:7789", hostname=f"grange-{name}", bound=False,
                    tailnet=Tailnet(online=True, path="direct", rtt_ms=4.0, handshake_age=30.0), gossip=Gossip(**kw))

    back = other("carol", 1, failed=False, last_ok_age=3.0, last_fail_age=900.0)      # it has updated since
    snap = today([other("alice", 1), other("zoe-new", 3), back, healthy("erin", bound=True, gossip=Gossip(role="pool", last_ok_age=1.0))],
                 has_mesh=True)
    snap.me.proto = 2
    cols = stack.build(snap)
    alice, zoe, carol = col(cols, "alice"), col(cols, "zoe-new"), col(cols, "carol")

    cell = alice.at("gossip")
    assert cell.lines[0] == ("fit", "older proto", "older", "old") and cell.tone == "bad"
    assert (alice.verdict, alice.vtone, stack.LAYERS[alice.brk]) == ("old proto", "bad", "gossip")
    assert alice.diag == ("bad", "gossip", "tailnet fine · its grange speaks protocol 1, an older version than yours (2): "
                                           "the two refuse each other (R5.11)",
                          "its owner updates it: make update, in agent-grange")
    assert stack.tip_for(snap, cols, f"gossip:{alice.key}").plain.splitlines()[:3] == [
        "✗ alice = failing: older protocol (1; yours is 2), 21s ago",
        "Its grange and yours refuse each other until it is updated.", "No good exchange yet · 7 failures in all"]
    assert stack.tip_for(snap, cols, f"record:{alice.key}").plain.splitlines()[-1] == (
        "Its grange speaks protocol 1 and yours 2, so no record passes between them.")
    assert stack.tip_for(snap, cols, f"verdict:{alice.key}").plain.splitlines()[:2] == [
        "✗ alice = old proto: breaks at gossip",
        "tailnet fine · its grange speaks protocol 1, an older version than yours (2): the two refuse each other"]
    said = stack.diagnosis(cols, snap, 300).plain
    assert "its grange speaks protocol 1, an older version than yours (2)" in said and "refused 409" not in said
    assert "older" in stack.grid(cols, 60, 3, 1, stack.View()).plain, "a narrow grid still says which way"

    cell = zoe.at("gossip")                                               # yours is the old one: yours to fix
    assert cell.lines[0] == ("fit", "newer proto", "newer", "new") and cell.tone == "you"
    assert (zoe.verdict, zoe.vtone) == ("new proto", "you") and zoe.diag[0] == "you"
    assert zoe.diag[3] == "yours is the older one: make update, in agent-grange"
    tip = stack.tip_for(snap, cols, f"gossip:{zoe.key}")
    assert tip.plain.startswith("✗ zoe-new = failing: newer protocol (3; yours is 2), 21s ago\nIts grange and yours "
                                "refuse each other until yours is updated")
    assert tip.spans[0].style == theme.WAITING

    assert carol.at("gossip").tone == "ok" and carol.verdict != "old proto", "it answers again: what it once said is past"
    assert "protocol" not in stack.tip_for(snap, cols, f"gossip:{carol.key}").plain.splitlines()[0]
    snap.me.proto = None                                                  # a grange that does not say its own version
    assert col(stack.build(snap), "alice").verdict == "refused", "nothing to hold theirs against"


def test_every_cells_tip_opens_with_the_mark_the_grid_draws_in_that_cell():
    """Not the mark the cell would have had: the one that is drawn. A cell is greyed when its
    column breaks higher up or nothing vouches for it, and the grid then draws a dot; so does
    its tip, in the tips' own grey (the grid's is too faint on a tip's background). Checked for
    every cell of the rows through the demo's loop, and with the grange stopped."""
    def as_drawn(column, li: int) -> tuple:
        cell = stack._cell(column, li, 0, 12, False)
        colour = next(str(span.style) for span in cell.spans if span.start <= 1 < span.end)
        return cell.plain[1], colour.split(" on ")[0]    # the mark's own colour: a break also has a background

    seen = set()
    snaps = [demo_at(t) for t in (0, 40, 70, 95, 120, 133, 165, 203, 216, 240, 285, 480)]
    snaps.append(not_running([healthy("alice"), device("lightsail-test")]))
    lost = demo_at(165)                                # your own column breaks at the top: all under it is greyed
    lost.sidecar = Sidecar(state="no-socket", since=40.0)
    for snap in snaps + [lost]:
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
    assert {mark for mark, _ in seen} >= {"●", "○", "◐", "✗", "★", "·"}, "every mark the rows have was met"
    assert ("·", True) in seen and any(not greyed for _, greyed in seen)


def test_the_verdict_rows_tips_give_the_cells_mark_and_only_say_more_when_a_column_does_not_hold():
    """A column that holds has its mark and its name, and nothing after them. One that breaks or
    is degraded has the verdict's word and the row it happens at, then the diagnosis's own
    evidence and advice without their rule numbers. No legend in a cell's tip, and no line
    saying that the app worked it out."""
    def held(name: str, **kw) -> Peer:
        kw.setdefault("record", Record(seen_age=2.0, farm_age=8.0, farm_stale=False, agents=2, rev=2, counter=9))
        return Peer(key=name, name=name, address=f"100.64.0.{len(name)}:7789", bound=True,
                    tailnet=Tailnet(online=True, path="direct"), gossip=Gossip(role="pool", last_ok_age=1.0), **kw)

    quiet_farm = held("kenji", record=Record(seen_age=2.0, farm_age=84.0, farm_stale=True, agents=2, rev=2, counter=9))
    late = held("bobby", record=Record(seen_age=31.0, farm_age=8.0, farm_stale=False, agents=2, rev=2, counter=9))
    off = Peer(key="hal", name="hal", address="100.64.0.21:7789", bound=True, tailnet=Tailnet(online=False))
    snap = today([held("alice"), quiet_farm, late, off], has_mesh=True)
    cols = stack.build(snap)

    def tip(name: str):
        c = cols[0] if name == "me" else col(cols, name)
        t = stack.tip_for(snap, cols, f"verdict:{c.key}")
        for gone in ("Source:", "worked out", "● ok  ◐", "every row holds", "every layer holds", "(R", ", R"):
            assert gone not in t.plain, (name, gone)
        assert t.spans[0].style == stack.TONE[c.vtone], "the mark has the colour the grid gives it"
        return t.plain.splitlines()

    assert tip("me") == ["● you"] and tip("alice") == ["● alice"]
    rows = tip("kenji")
    assert rows[0] == "✗ kenji = no farm: breaks at farm" and rows[1] == "farm silent 1m24 · farm_stale" and len(rows) == 3
    assert rows[2] == col(cols, "kenji").diag[3], "the advice as the diagnosis gives it"
    rows = tip("bobby")
    assert rows[0] == "◐ bobby = quiet: degraded at record" and "expires at 60s" in rows[1]
    assert tip("hal")[0] == "✗ hal = offline: breaks at tailnet"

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


def test_the_farm_rows_tips_give_the_cells_mark_then_the_agents_reported():
    """The cell's own mark in its colour and when the farm last pushed, then how many agents it
    reports. No legend in a cell's tip, no line of where the data comes from, no rule numbers,
    no count of pushes, and nothing of how an age is relayed."""
    def farm(name: str, age_s, stale: bool = False, agents: int = 5) -> Peer:
        return Peer(key=name, name=name, address=f"100.64.0.{len(name)}:7789", bound=True,
                    tailnet=Tailnet(online=True, path="direct"), gossip=Gossip(role="pool", last_ok_age=1.0),
                    record=Record(seen_age=2.0, farm_age=age_s, farm_stale=stale, agents=agents))

    none = Peer(key="hal", name="hal", address="100.64.0.21:7789", bound=True, tailnet=Tailnet(online=False))
    snap = today([farm("alice", 12.4), farm("bobby", 52.0), farm("kenji", 84.0, True), farm("carole", None, True, 0),
                  farm("davina", None, agents=1), none], has_mesh=True)
    snap.me.farm_age, snap.me.agents, snap.me.farm_pushes = 7.2, 11, 55008
    cols = stack.build(snap)

    def tip(name: str):
        cols = stack.build(snap)
        t = stack.tip_for(snap, cols, f"farm:{name if name == 'me' else col(cols, name).key}")
        for gone in ("Source:", "pushed < 45 s", "R6.", "R5.", "pushes", "relayed", "breaks at", "(s)", "on this"):
            assert gone not in t.plain, (name, gone)
        return t.plain.splitlines(), t.spans[0].style

    assert tip("alice") == (["● alice = pushed 12 s ago", "5 agents reported"], theme.GOOD)
    assert tip("bobby") == (["◐ bobby = pushed 52 s ago", "5 agents reported"], theme.WARN)
    assert tip("kenji") == (["✗ kenji = farm_stale: last push 1m24 ago", "5 agents reported"], theme.CRIT)
    assert tip("carole") == (["✗ carole = farm_stale: never pushed", "0 agents reported"], theme.CRIT)
    assert tip("davina") == (["● davina = no push yet", "1 agent reported"], theme.GOOD)
    assert tip("hal") == (["· hal = no record"], theme.MUTED), "greyed: its column breaks at the tailnet row"

    assert tip("me") == (["● you = pushed 7 s ago", "11 agents reported"], theme.GOOD)
    snap.me.farm_age = 41.0
    assert tip("me") == (["◐ you = pushed 41 s ago", "11 agents reported"], theme.WARN)
    snap.me.farm_age = 84.0
    assert tip("me") == (["✗ you = farm_stale: no push for 1m24", "Is agent-farm running?", "11 agents reported"],
                         theme.WAITING)
    snap.me.farm_age, snap.me.agents = None, 0
    assert tip("me") == (["◐ you = no push yet", "0 agents reported"], theme.WARN)
    snap.me.farm_stale = True
    assert tip("me")[0][:2] == ["✗ you = farm_stale: no push since your grange started", "Is agent-farm running?"]

    down = not_running([device("lightsail-test")])
    cols_down = stack.build(down)
    for which, name in (("me", "you"), (col(cols_down, "lightsail-test").key, "lightsail-test")):
        said = stack.tip_for(down, cols_down, f"farm:{which}").plain.splitlines()
        assert said[0] == f"· {name} = not known" and "not running" in said[1] and "503" in said[1]
        assert said[-1] == "cd docker && make update, in agent-grange, starts it again."

    name = stack.tip_for(snap, cols, "layer:farm").plain.splitlines()
    assert name == ["farm · each teammate's agent-farm, as their grange relays it",
                    "● pushed < 45 s ago  ◐ 45–60 s  ✗ farm_stale  ○ no record  · not known",
                    "first line   the bar: time since that farm last pushed its list, filling toward the 60 s "
                    "farm_stale line",
                    "second line  how many agents that farm reports",
                    f"Your own column: agent-farm on {stack.desktop.here()}, pushing to your grange"]


def test_the_record_rows_tips_give_the_cells_mark_then_the_records_three_numbers():
    """The cell's own mark in its colour and what it says. Then rev, counter and incarnation, each
    with what moves it: yours and a teammate's read alike. No legend in a cell's tip, no line of
    where the data comes from, no rule numbers, nothing of when it expires or how long it has
    been held, and no word that the column breaks higher up."""
    def held(name: str, seen: float, **kw) -> Peer:
        return Peer(key=name, name=name, address=f"100.64.0.{len(name)}:7789", bound=True,
                    tailnet=Tailnet(online=True, path="direct"), gossip=Gossip(role="pool", last_ok_age=1.0),
                    record=Record(seen_age=seen, farm_age=8.0, farm_stale=False, agents=2, rev=2, counter=64258,
                                  incarnation=1796384630296, held_for=2130.0), **kw)

    late = held("bobby", 31.0)
    later = held("carole", 50.0)
    back = held("davina", 2.0, back_kind="restart", back_age=12.0)
    plain = healthy("erin")                              # as GET /v1/agents alone gives it: no rev
    frank = Peer(key="frank", name="frank", gone=Gone("expired", 19.0, 581.0))
    left = Peer(key="gus", name="gus", gone=Gone("left", 200.0))
    zoe = Peer(key="zoe", name="zoe", address="100.64.0.20:7789", bound=False, tailnet=Tailnet(online=True, path="direct"))
    none = Peer(key="hal", name="hal", address="100.64.0.21:7789", bound=True, tailnet=Tailnet(online=False))
    snap = today([held("alice", 1.4), late, later, back, plain, frank, left, zoe, none], has_mesh=True)
    snap.me.rev, snap.me.counter, snap.me.incarnation = 1249, 113706, 1796781196036
    cols = stack.build(snap)

    def tip(name: str):
        cols = stack.build(snap)
        t = stack.tip_for(snap, cols, f"record:{name if name == 'me' else col(cols, name).key}")
        for gone in ("Source:", "seen < 20 s", "R6.", "R4.", "expires", "Held", "= held", "publishes", "on the board",
                     "breaks at", "top line"):
            assert gone not in t.plain, (name, gone)
        return t.plain.splitlines(), t.spans[0].style

    three = ["rev 2 · changes when its farm's list changes", "counter 64258 · moves with every heartbeat",
             "incarnation 1796384630296 · set when its grange started; a restart makes a new one"]
    assert tip("alice") == (["● alice = refreshed 1 s ago"] + three, theme.GOOD)
    assert tip("bobby") == (["◐ bobby = refreshed 31 s ago"] + three, theme.WARN)
    assert tip("carole") == (["✗ carole = refreshed 50 s ago"] + three, theme.CRIT)
    assert tip("davina")[0] == ["● davina = refreshed 2 s ago"] + three + ["↻ It restarted 12s ago."]
    assert tip("erin")[0] == ["● erin = refreshed 3 s ago",
                              "Its rev and counter come from GET /v1/mesh, which your grange has not answered."]
    assert tip("frank") == (["✗ frank = expired 19s ago",
                             "Your grange remembers it for 9m41 more, so an old copy can't bring it back."], theme.CRIT)
    assert tip("gus")[0][1] == "Your grange remembers it for 10 minutes, so an old copy can't bring it back."
    assert tip("zoe") == (["○ zoe = not tied to an id yet", "Records are kept by id. Until an exchange names who "
                                                           "answers at this address, none can be shown here."], theme.MUTED)
    assert tip("hal") == (["· hal = no record held"], theme.MUTED), "greyed: its column breaks at the tailnet row"

    mine = ["rev 1249 · changes when your farm's list changes", "counter 113706 · moves with every heartbeat",
            "incarnation 1796781196036 · set when your grange started; a restart makes a new one"]
    assert tip("me") == (["● you"] + mine, theme.GOOD)
    snap.me.duplicate_id = True
    assert tip("me") == (["✗ you = duplicate id", "Another grange runs with your GRANGE_ID. Pick another."] + mine,
                         theme.WAITING)
    snap.me.duplicate_id, snap.me.rev, snap.me.counter = False, None, None
    assert tip("me")[0][1:] == ["Its rev and counter come from GET /v1/mesh, which your grange has not answered.", mine[2]]

    down = not_running([device("lightsail-test")])
    cols_down = stack.build(down)
    for which, name in (("me", "you"), (col(cols_down, "lightsail-test").key, "lightsail-test")):
        said = stack.tip_for(down, cols_down, f"record:{which}").plain.splitlines()
        assert said[0] == f"· {name} = not known" and "not running" in said[1] and "503" in said[1]
        assert said[-1] == "cd docker && make update, in agent-grange, starts it again."

    name = stack.tip_for(snap, cols, "layer:record").plain.splitlines()
    assert name == ["record · the record your grange holds for each teammate's grange",
                    "● seen < 20 s  ◐ 20–45 s  ✗ > 45 s, gone, or none  ○ not tied to an id yet  · not known",
                    "first line   the bar: time since it was last refreshed, filling toward the 60 s expiry",
                    "second line  r its rev · c its counter · ↻ it came back in the last minute",
                    "Your own column: the rev and counter of the record your grange publishes"]


def test_the_gossip_rows_tips_give_the_cells_mark_then_the_ledger():
    """The cell's own mark in its colour and what it says, then the exchanges with that address.
    No legend in a cell's tip, no line of where the data comes from, no place in the protocol,
    no rule numbers, and no word that the column breaks higher up."""
    good = healthy("alice", bound=True, gossip=Gossip(
        role="successor", last_ok_age=0.3, last_fail_age=1588.0, last_note="timeout", fails=33140,
        sent={"push": 3044, "repair": 90428, "probe": 26807}, recv={"push": 2357, "repair": 84201},
        bytes_out=32_000_000, bytes_in=32_400_000))
    down = Peer(key="bob", name="bob", address="100.64.0.8:7789", bound=True, tailnet=Tailnet(online=False),
                record=Record(seen_age=3.0, farm_age=8.0, farm_stale=False, agents=2),
                gossip=Gossip(role="outside", failed=True, last_ok_age=529500.0, last_fail_age=136.0, fails=1,
                              last_note="timeout", sent={"probe": 5}, recv={}))
    refused = Peer(key="judy", name="judy", address="100.64.0.14:7789", bound=False, tailnet=Tailnet(online=True, path="direct"),
                   gossip=Gossip(role="outside", last_fail_age=120.0, last_status=409,
                                 last_note="group 'default' is not 'proto-judy'", fails=9, sent={"probe": 9}))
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
    assert tip("judy")[0][:4] == ["✗ judy = failing: refused (409), 2m00 ago", "It said: group 'default' is not 'proto-judy'",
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
    assert colour == theme.WAITING and rows[-1] == "Refused here: 9 from another group · 1 failed the identity check · 2 key"
    snap.me.last_gossip_age = None
    assert tip("me")[0][0] == "✗ you = no good exchange yet"
    alone = today([], has_mesh=True)
    alone.me.last_gossip_age, alone.me.peers_discovered = None, 0
    said = stack.tip_for(alone, stack.build(alone), "gossip:me")
    assert said.plain.splitlines()[:2] == ["○ you = alone", "No other grange has been found, so there is nobody to exchange with."]
    assert said.spans[0].style == theme.MUTED

    quiet = today([healthy("alice")])                                     # a grange older than the mesh route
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
                    "● last exchange good  ✗ failing  ○ never tried  · not known",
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
    it is then headscale's hostname or a record's id. No legend, no source, and nothing of the
    binding of a name an exchange did give: that is gossip's row to tell."""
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
    assert rows[2] == "The name is the id of a record your grange held; no address is bound to that id now."

    silent = today([Peer(key="alice", name="alice", record=Record(seen_age=3.0, farm_age=8.0, farm_stale=False, agents=2))],
                   has_tailnet=False)
    said = stack.tip_for(silent, stack.build(silent), "head:alice").plain.splitlines()
    assert said[:2] == ["· alice = not known",
                        "Your grange relays its sidecar through GET /v1/tailnet, which it has not answered."]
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
    """A grange older than GET /v1/tailnet says nothing of its sidecar, and nobody else is
    asked. The headscale and tailnet rows read as not known; they are never drawn as down."""
    alice = Peer(key="alice", name="alice", record=Record(seen_age=3.0, farm_age=8.0, farm_stale=False, agents=2))
    snap = today([alice], has_tailnet=False)
    snap.sidecar = Sidecar()
    cols = stack.build(snap)
    me, c = cols[0], col(cols, "alice")
    assert me.at("tailnet").ghost and me.brk is None and me.verdict == "you"
    assert c.at("tailnet").ghost and c.at("tailnet").lines[0] == stack.UNKNOWN and c.brk is None and c.verdict == "ok"
    for key in ("layer:headscale", "layer:tailnet", "head:alice", "tailnet:alice", "tailnet:me"):
        assert "GET /v1/tailnet" in stack.tip_for(snap, cols, key).plain, key
    assert "GET /v1/tailnet has not answered" in stack.detail(c).plain
    note = stack.diagnosis(cols, snap, 400).plain
    assert "the headscale, tailnet and gossip rows, rev and counter come from GET /v1/mesh and GET /v1/tailnet" in note
    assert "which this grange has not answered" in note
    panel = "\n".join(t.plain for t in panels.tailnet(snap, 72, 10))
    assert "not known" in panel and "has not answered GET /v1/tailnet" in panel
    everything = note + panel + "".join(stack.tip_for(snap, cols, key).plain for key in ("layer:tailnet", "tailnet:me"))
    assert "Docker" not in everything and "not implemented" not in everything

    snap = today([alice], has_mesh=True, has_tailnet=False)            # only the one route silent
    assert "the headscale and tailnet rows come from GET /v1/tailnet, which" in stack.diagnosis(stack.build(snap), snap, 400).plain
    snap = today([healthy("alice")])                                    # and only the other
    assert "the gossip row, rev and counter come from GET /v1/mesh, which" in stack.diagnosis(stack.build(snap), snap, 400).plain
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
    for said in (head, cell, stack.detail(c).plain):
        assert "can't ask its sidecar" not in said and "the last values it gave" not in said, said
    assert "no device is known at this address" in stack.detail(c).plain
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
                record=Record(seen_age=3.0, farm_age=8.0, farm_stale=False, agents=1))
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
               record=Record(seen_age=3.0, farm_age=8.0, farm_stale=False, agents=1))
    snap = today([via, healthy("alice")])
    cols = stack.build(snap)
    c = col(cols, "tobias")
    assert c.at("tailnet").glyph == "○" and c.at("tailnet").tone == "ok" and c.brk is None
    assert col(cols, "alice").at("tailnet").glyph == "●"
    tip = stack.tip_for(snap, cols, f"tailnet:{c.key}").plain
    assert tip.startswith("○ tobias = relayed\nNo direct path: everything goes through another device "
                          "(100.64.0.7:41641:vni:5).") and "DERP" not in tip and "the relay '" not in tip
    assert "peer relay · via the device at 100.64.0.7:41641:vni:5" in stack.detail(c).plain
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
    binding, no gossip and no device: its record expired, and no address is bound to its id.
    That is what the grange said. It is not something the grange has yet to say."""
    gone = Peer(key="frank", name="frank", gone=Gone("expired", 19.0, 581.0))
    new = Peer(key="100.64.0.20:7789", name="zoe", address="100.64.0.20:7789", hostname="grange-zoe", bound=False,
               tailnet=Tailnet(online=True, path="direct", endpoint="10.9.9.9:41641", handshake_age=12.0))
    alice = healthy("alice", bound=True, gossip=Gossip(role="successor", last_ok_age=1.0))
    snap = today([gone, new, alice], has_mesh=True)
    cols = stack.build(snap)

    frank = col(cols, "frank")
    said = [stack.detail(frank).plain] + [stack.tip_for(snap, cols, f"{kind}:{frank.key}").plain
                                           for kind in ("head", "tailnet", "gossip", "record", "farm", "verdict")]
    assert not [text for text in said if "has not answered" in text], "both routes have answered"
    detail = dict(frank.detail)
    assert detail["binding"] == "none: no address is bound to this id now"
    assert detail["gossip"] == "none: no address is known for it, so there is nobody to exchange with"
    assert detail["tailnet"] == "no device: your sidecar lists none for it"
    assert frank.at("gossip").lines[0] == ("fit", "none", "—") and frank.at("gossip").ghost
    assert frank.at("tailnet").lines[0][1] == "no device" and frank.at("tailnet").ghost
    assert "The name is the id of a record your grange held" in said[1] and "lists no device for it" in said[1]
    assert said[3].startswith("· frank = none\nNo address is known for this grange now")
    assert stack.LAYERS[frank.brk] == "record" and frank.verdict == "expired", "what it breaks at is unchanged"

    zoe = col(cols, "zoe")                               # a device the grange's next discovery has yet to find
    assert dict(zoe.detail)["gossip"] == "none yet: your grange has not discovered this address"
    tip = stack.tip_for(snap, cols, f"gossip:{zoe.key}").plain
    assert "none yet" in tip and "has not discovered this address" in tip and "has not answered" not in tip

    snap = today([gone])                                 # where a route has not answered, that is still what is said
    frank = col(stack.build(snap), "frank")
    assert dict(frank.detail)["gossip"] == dict(frank.detail)["binding"] == stack.NO_MESH
    assert dict(frank.detail)["tailnet"] == "no device: your sidecar lists none for it"
    assert frank.at("gossip").lines[0] == stack.UNKNOWN
    snap = today([gone], has_tailnet=False)
    frank = col(stack.build(snap), "frank")
    assert dict(frank.detail)["tailnet"] == stack.NO_TAILNET and frank.at("tailnet").lines[0] == stack.UNKNOWN


def test_tips_say_what_is_not_known_without_the_mesh():
    snap = today([healthy("alice")])
    cols = stack.build(snap)
    key = col(cols, "alice").key
    assert "/v1/mesh" in stack.tip_for(snap, cols, f"gossip:{key}").plain
    assert "GET /v1/tailnet" not in stack.tip_for(snap, cols, f"tailnet:{key}").plain, "it answered: nothing to say of it"
    assert "4ms" in stack.tip_for(snap, cols, f"tailnet:{key}").plain and "40 s" in stack.tip_for(snap, cols, f"tailnet:{key}").plain


def test_a_cell_below_a_break_does_not_say_so_in_its_tip():
    """It is drawn greyed, which is the grid's to show. Where the column breaks is said by the
    verdict's tip, and by the diagnosis."""
    snap = demo_at(165)
    cols = stack.build(snap)
    frank = col(cols, "frank")
    assert frank.brk is not None and stack.LAYERS[frank.brk] != "farm"
    for kind in ("tailnet", "gossip", "record", "farm"):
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


def test_the_diagnosis_says_what_today_cannot_show():
    snap = today([healthy("alice")])
    text = stack.diagnosis(stack.build(snap), snap, 200).plain
    assert "every column reads green" in text and "/v1/mesh" in text


def test_unreachable_says_that_the_port_is_all_it_reads():
    """Which container is down, or whether Docker is, the viewer cannot say: it asks nobody but
    the grange. It says so, and says where to look."""
    snap = today(reachable=False, unreachable_for=12.0, port=7788)
    text = stack.unreachable(snap, 200).plain
    lines = text.splitlines()
    assert "127.0.0.1:7788" in lines[1] and "connection refused for 12s" in lines[1]
    assert "not known from here" in text and "reads this port and nothing else" in text
    assert "docker compose ps" in text, "where to look"
    assert lines[-1].split()[:2] == ["▲", "fix"] and "make up" in lines[-1]
    assert len(lines) <= stack.DIAG_MIN - 1, "it fits the smallest diagnosis there is"
    never = stack.unreachable(today(reachable=False, ever_reached=False, unreachable_for=3.0), 200).plain
    assert "nothing has answered yet" in never


def test_the_height_budget_keeps_room_for_the_diagnosis_and_the_farm_news():
    for height in range(24, 80):
        band, lines, gap = stack.fit_height(height)
        body = sum(min(lines, stack.MAX_LINES.get(layer, lines)) for layer in stack.LAYERS)
        used = 3 + band + 4 + body + (len(stack.LAYERS) - 1) * gap
        assert band >= stack.PANEL_MIN and lines in (2, 3)
        if height >= 36:
            assert height - used >= stack.DIAG_MIN - 1 + stack.NEWS_MIN, height    # and the farm news under it


def test_strangers_are_the_latest_refusal_per_source():
    snap = today()
    snap.strangers = [Event(age=30, kind="refused", peer="100.64.0.40", ok=False, status=403, note="a"),
                      Event(age=5, kind="refused", peer="100.64.0.40", ok=False, status=403, note="b")]
    assert [e.note for e in stack.strangers(snap)] == ["b"]
