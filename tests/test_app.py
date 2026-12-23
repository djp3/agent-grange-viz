# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""The window: it draws every moment of the demo at several sizes, its keys work, and it
freezes on the last picture when nothing answers."""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

import pytest

import main
import stack
from demo import DemoSource
from model import Snapshot
from live import LiveSource
from standins import Breaks, FakeGrange, Scripted, drive, entry, healthy, not_running, spoiled, today


def text_of(app, wid: str) -> str:
    return str(app.query_one(wid).render())


@pytest.mark.parametrize("size", [(150, 46), (120, 36), (100, 30), (190, 60)])
@drive
async def test_it_draws_the_whole_demo_loop(size):
    for t in (0, 40, 70, 95, 120, 133, 165, 203, 216, 240, 285, 480):
        app = main.GrangeViz(DemoSource(start=float(t)), live=False)
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            assert app.columns, f"t={t}"
            assert "headscale" in text_of(app, "#grid"), f"t={t}"


@drive
async def test_keys_move_the_selection_scroll_and_open_the_raw_gossip_pane():
    app = main.GrangeViz(DemoSource(start=165.0), live=False)
    async with app.run_test(size=(100, 34)) as pilot:
        await pilot.pause()
        assert app.view.sel_key == "me"
        await pilot.press("right")
        assert app.view.sel_key == app.columns[1].key
        await pilot.press("shift+right", "shift+right")
        assert app.view.view_start == 2 and app.view.sel_key == app.columns[1].key
        await pilot.press("enter")
        assert app.query_one("#detail").display and app.columns[1].name in text_of(app, "#raw")
        await pilot.press("t")
        assert app.view.by_address
        await pilot.press("left")
        assert app.view.sel_key in {c.key for c in app.columns}


@drive
async def test_demo_keys_pause_speed_and_jump():
    source = DemoSource(start=100.0)
    app = main.GrangeViz(source, live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        await pilot.press("space")
        assert source.paused
        await pilot.press("plus")
        assert source.speed == 4
        await pilot.press("minus")
        assert source.speed == 1
        before = source.snapshot().loop
        await pilot.press("e")
        assert source.snapshot().loop != before


@drive
async def test_nothing_answering_freezes_the_last_picture_and_says_so():
    source = Scripted(DemoSource(start=165.0).snapshot())
    app = main.GrangeViz(source, live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        names = [c.name for c in app.columns]
        source.snap = DemoSource(start=203.0).snapshot()
        assert not source.snap.reachable
        app.tick()
        await pilot.pause()
        assert [c.name for c in app.columns] == names, "the last picture stays"
        assert app.shown.reachable and not app.snap.reachable
        assert "nothing answers" in text_of(app, "#head")
        assert "make up" in text_of(app, "#diag")
        assert app.query_one("#grid").styles.text_opacity < 1


@drive
async def test_a_grange_that_refuses_everything_is_said_to_be_not_running():
    """Its image is out of date: 503 on every route. The top line and the diagnosis say it is
    not running, and the rows it would fill show nothing, not what it said before."""
    source = Scripted(today([healthy("alice")]))
    app = main.GrangeViz(source, live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        assert "━" in text_of(app, "#grid"), "alice's record, as a bar"
        source.snap = not_running([healthy("alice")], host="grange.example.test", port=17981)
        app.tick()
        await pilot.pause()
        head, grid, diag = (text_of(app, wid) for wid in ("#head", "#grid", "#diag"))
        assert "is not running" in head and "grange.example.test:17981" in head
        assert "503" in head and "make update" in head and "2h13" in head
        assert "djp3" not in head and "cursor" not in head
        assert "━" not in grid and "not known" in grid and "stopped" in grid and "unknown" in grid
        assert "not running" in diag and "make update" in diag and "3f4d4a6" in diag and "4fc66bd" in diag
        assert "every column reads green" not in diag
        assert "not running" in text_of(app, "#liveness") and "alice" not in text_of(app, "#liveness")
        assert app.query_one("#grid").styles.text_opacity == 1, "the tailnet rows are live: nothing is dimmed"
        source.snap = today([healthy("alice")])                    # make update
        app.tick()
        await pilot.pause()
        assert "━" in text_of(app, "#grid") and "djp3" in text_of(app, "#head")


# ---- the farm news, under the diagnosis --------------------------------------------------------------
def screen_of(app) -> list:
    return [strip.text for strip in app.screen._compositor.render_strips()]


@pytest.mark.parametrize("size", [(150, 46), (120, 36), (190, 60), (230, 70)])
@drive
async def test_the_farm_news_is_under_the_diagnosis(size):
    app = main.GrangeViz(DemoSource(start=165.0), live=False)
    async with app.run_test(size=size) as pilot:
        await pilot.pause()
        lines = screen_of(app)
        diagnosis = next(i for i, line in enumerate(lines) if line.startswith(" diagnosis"))
        title = next(i for i, line in enumerate(lines) if line.startswith(" farm news"))
        assert title > diagnosis and lines[title - 1].strip() == "", "below it, after a blank line"
        newest = app.snap.farm_news[-1]
        assert newest.name in lines[title + 1] and lines[title + 1].split()[0] == "4s"
        assert len(lines) - 1 - title >= 4, "its title and at least three rows, above the keys"
        assert all(len(line) <= size[0] for line in lines)


@drive
async def test_picking_a_column_shows_that_granges_agents_and_its_own_news():
    app = main.GrangeViz(DemoSource(start=165.0), live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        assert text_of(app, "#news").startswith("farm news")
        await pilot.press("right")
        picked = app.columns[1]
        pane = text_of(app, "#news").splitlines()
        agents = app.snap.farms[picked.name]
        assert pane[0].startswith(f"{picked.label}'s farm  {len(agents)} agents now:")
        assert all(a.name in pane[0] for a in agents)
        others = {a.name for gid, farm in app.snap.farms.items() if gid != picked.name for a in farm}
        assert not any(name in "\n".join(pane) for name in others), "nobody else's"
        await pilot.press("left")
        assert text_of(app, "#news").startswith("farm news")


@drive
async def test_the_raw_gossip_pane_opens_beside_the_farm_news():
    app = main.GrangeViz(DemoSource(start=165.0), live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        wide = app.query_one("#news").size.width
        await pilot.press("enter")
        app.tick()                                    # the next picture has the message that was asked for
        await pilot.pause()
        assert app.query_one("#detail").display and app.query_one("#news").size.width == wide - 58
        title = next(line for line in screen_of(app) if line.startswith(" farm news"))
        assert '"' in title[wide - 58:], "the pane's rows run on beside it, to the right"
        assert all(t.cell_len <= wide - 58 for t in app.farm_news(wide - 58, 9)), "and the news keeps to its side"
        assert "↑↓ Scroll it" in text_of(app, "#foot"), "its keys are hinted while it is open"
        await pilot.press("enter")
        await pilot.pause()
        assert not app.query_one("#detail").display and "↑↓" not in text_of(app, "#foot")


@drive
async def test_the_raw_gossip_pane_shows_the_selected_columns_message_and_asks_for_no_other():
    """Enter opens it on the selected column's grange: the source is told whom to watch, and the
    pane draws that grange's message as JSON. Another column, another grange. Closed, nobody is
    watched. An address that no exchange has named has no id to ask with, and is not asked about."""
    source = DemoSource(start=165.0)
    app = main.GrangeViz(source, live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        assert source._watched is None, "closed: nobody is asked about"
        await pilot.press("enter")
        assert source._watched == app.shown.me.gid and "Asking your grange" in text_of(app, "#raw")
        app.tick()
        await pilot.pause()
        mine = text_of(app, "#raw")
        assert mine.startswith("you  raw gossip data\n{\n \"proto\": 2,") and f'"from": "{app.shown.me.gid}"' in mine
        assert f'"grange": "{app.shown.me.gid}"' in mine and '"owner"' in mine and '"digest": {' in mine

        await pilot.press("right")
        alice = app.columns[1]
        assert source._watched == alice.name == "alice" and "Asking your grange" in text_of(app, "#raw")
        app.tick()
        await pilot.pause()
        theirs = text_of(app, "#raw")
        assert theirs.startswith("alice  raw gossip data") and '"grange": "alice"' in theirs
        assert f'"grange": "{app.shown.me.gid}"' not in theirs, "one record: the selected grange's"

        judy = next(c for c in app.columns if c.name == "judy")
        assert judy.bound is False
        app.view.sel_key = judy.key
        app.redraw()
        assert source._watched is None and "No grange id is bound to this address yet" in text_of(app, "#raw")

        await pilot.press("enter")
        assert source._watched is None and not app.query_one("#detail").display


@drive
async def test_the_raw_gossip_pane_scrolls_by_its_keys_and_starts_at_the_top_for_another_column():
    app = main.GrangeViz(DemoSource(start=165.0), live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        pane = app.query_one("#detail")
        await pilot.press("down")
        assert pane.scroll_y == 0, "closed: the keys do nothing"
        await pilot.press("enter")
        app.tick()
        await pilot.pause()
        assert app.query_one("#raw").size.height > pane.size.height, "the message is longer than the pane"
        assert not pane.can_focus and app.focused is not pane
        await pilot.press("down", "down", "down")
        await pilot.pause()
        assert pane.scroll_y == 3
        await pilot.press("pagedown")
        await pilot.pause()
        assert pane.scroll_y == 3 + pane.size.height - 1
        await pilot.press("pageup", "up")
        await pilot.pause()
        assert pane.scroll_y == 2
        await pilot.press("right")                    # ← → still pick columns: the pane has no key of its own
        await pilot.pause()
        assert app.view.sel_key == app.columns[1].key and pane.scroll_y == 0


@drive
async def test_the_farm_news_says_what_it_is_under_the_pointer():
    app = main.GrangeViz(DemoSource(start=165.0), live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        tip = app.query_one("#news").tooltip
        assert "GET /v1/agents" in tip.plain and "made up" in tip.plain
    app = main.GrangeViz(Scripted(today([healthy("alice")])), live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        assert "made up" not in app.query_one("#news").tooltip.plain


@drive
async def test_the_farm_news_shows_no_agent_while_the_grange_refuses_everything():
    from model import Agent, FarmChange
    snap = today([healthy("alice")])
    snap.farms = {"alice": [Agent("pr-7 docs", "busy")]}
    snap.farm_news = [FarmChange(3.0, "alice", "started", name="pr-7 docs", after="busy")]
    source = Scripted(snap)
    app = main.GrangeViz(source, live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        assert "pr-7 docs" in text_of(app, "#news")
        stopped = not_running([healthy("alice")])                  # a source that hands the farms on anyway
        stopped.farms, stopped.farm_news = snap.farms, snap.farm_news
        source.snap = stopped
        app.tick()
        await pilot.pause()
        assert text_of(app, "#news") == "farm news  not known: your grange is not running"
        assert "pr-7 docs" not in "\n".join(screen_of(app))


@drive
async def test_the_farm_news_freezes_and_dims_with_the_rest_when_nothing_answers():
    source = Scripted(DemoSource(start=165.0).snapshot())
    app = main.GrangeViz(source, live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        newest = text_of(app, "#news").splitlines()[1][:60]
        assert newest.split()[0] == "4s" and app.query_one("#news").styles.text_opacity == 1
        source.snap = DemoSource(start=203.0).snapshot()
        app.tick()
        await pilot.pause()
        assert text_of(app, "#news").splitlines()[1][:60] == newest, "the last picture stays, its ages where they were"
        assert app.query_one("#news").styles.text_opacity < 1


@drive
async def test_a_long_diagnosis_keeps_its_rows_and_the_farm_news_gets_what_is_left():
    """Where it breaks comes first. Twelve broken columns in a short window leave the news no
    row, and nothing is drawn over the diagnosis or the keys."""
    from model import Record
    broken = [healthy(f"peer{i}") for i in range(12)]
    for i, peer in enumerate(broken):
        peer.key = peer.address = f"100.64.0.{20 + i}:7789"
        peer.record = Record(seen_age=3.0, farm_age=200.0, farm_stale=True, agents=1)
    app = main.GrangeViz(Scripted(today(broken)), live=False)
    async with app.run_test(size=(150, 36)) as pilot:
        await pilot.pause()
        lines = screen_of(app)
        assert sum("farm_stale" in line for line in lines) >= 5 and "q Quit" in lines[-1]
        assert not any(line.startswith(" farm news") for line in lines)


@drive
async def test_no_control_character_from_an_agents_name_reaches_the_terminal():
    """From the grange's answer to what the window writes out: a name with a line break takes
    one row, and an escape sequence in a name or a state is not there."""
    from live import LiveSource
    from standins import FakeGrange, entry
    grange = FakeGrange("djp3")
    try:
        grange.set_granges([entry("alice", agents=[("ok", "busy")])])
        source = LiveSource(port=grange.port, agents_wait=0)
        source.poll_api()
        grange.set_granges([entry("alice", agents=[("ok", "busy"), ("line one\nline two", "busy"),
                                                   ("red\x1b]0;owned\x07 name", "id\x1b[31mle")])])
        source.poll_api()
        app = main.GrangeViz(source, live=False)
        async with app.run_test(size=(150, 46)) as pilot:
            await pilot.pause()
            pane = text_of(app, "#news").splitlines()
            assert len(pane) == 3, "its title, and one row for each of the two that started"
            assert sum("+ line one line two" in row for row in pane[1:]) == 1
            assert sum("+ red]0;owned name" in row for row in pane[1:]) == 1
            written = "".join(segment.text for strip in app.screen._compositor.render_strips() for segment in strip)
            assert not any(ch < " " or "\x7f" <= ch <= "\x9f" for ch in written), "nothing but what the app drew"
            await pilot.press("right")
            await pilot.pause()
            written = "".join(segment.text for strip in app.screen._compositor.render_strips() for segment in strip)
            assert "id[31mle" in written and not any(ch < " " or "\x7f" <= ch <= "\x9f" for ch in written)
    finally:
        grange.close()


TIME_OF_DAY = re.compile(r"\b\d{1,2}:\d\d(:\d\d)?\b")


@drive
async def test_the_top_line_shows_no_clock():
    """The menu bar has one. The top line ends with what the grange says, and with nothing at
    all when the grange cannot be asked."""
    for snap in (today([healthy("alice")]), not_running([healthy("alice")]),
                 today(reachable=False, unreachable_for=12.0)):
        app = main.GrangeViz(Scripted(snap), live=False)
        async with app.run_test(size=(170, 46)) as pilot:
            await pilot.pause()
            head = text_of(app, "#head")
            assert not TIME_OF_DAY.search(head), head
            assert head == head.rstrip(), "and no gap is left where it was"
    assert not hasattr(Snapshot(), "clock"), "a source has nowhere to put one"


@drive
async def test_the_top_line_names_the_app_and_no_view():
    """There is one view, so the top line does not name it: after the app's name comes the
    grange, and before that the word demo when it is one."""
    app = main.GrangeViz(DemoSource(start=100.0), live=False)
    async with app.run_test(size=(170, 46)) as pilot:
        await pilot.pause()
        head = text_of(app, "#head")
        assert head.startswith("agent-grange-viz   demo   ") and "stack" not in head


@drive
async def test_the_top_line_does_not_give_the_incarnation():
    """It gave the last six digits of a thirteen-digit number, which told nobody much. The whole
    number is in the tip on your own record, where it is said what it is."""
    app = main.GrangeViz(DemoSource(start=100.0), live=False)
    async with app.run_test(size=(170, 46)) as pilot:
        await pilot.pause()
        head, me = text_of(app, "#head"), app.shown.me
        assert me.incarnation and str(me.incarnation)[-6:] not in head and "inc " not in head
        assert f"group {me.group} · cursor {me.cursor}" in head, "what stood either side of it now meets"
        tip = stack.tip_for(app.shown, app.columns, "record:me").plain
        assert str(me.incarnation) in tip and "top line" not in tip


@drive
async def test_the_demo_still_says_where_it_is_in_its_loop():
    app = main.GrangeViz(DemoSource(start=100.0), live=False)
    async with app.run_test(size=(170, 46)) as pilot:
        await pilot.pause()
        head = text_of(app, "#head")
        assert "1m40 into the loop" in head and "▶ 1×" in head


@drive
async def test_the_header_does_not_say_the_mesh_route_is_missing():
    app = main.GrangeViz(Scripted(today([healthy("alice")])), live=False)
    async with app.run_test(size=(170, 46)) as pilot:
        await pilot.pause()
        head = text_of(app, "#head")
        assert "no /v1/mesh" not in head and "/v1/mesh: no answer" in head


@drive
async def test_the_header_names_each_route_the_grange_has_not_answered():
    """An older grange answers neither GET /v1/mesh nor GET /v1/tailnet; one that serves both
    leaves the header nothing to say."""
    app = main.GrangeViz(Scripted(today([healthy("alice")], has_tailnet=False)), live=False)
    async with app.run_test(size=(170, 46)) as pilot:
        await pilot.pause()
        assert "/v1/mesh, /v1/tailnet: no answer" in text_of(app, "#head")
    app = main.GrangeViz(Scripted(today([healthy("alice", bound=True)], has_mesh=True)), live=False)
    async with app.run_test(size=(170, 46)) as pilot:
        await pilot.pause()
        assert "no answer" not in text_of(app, "#head")


@drive
async def test_a_teammate_going_quiet_does_not_end_the_viewer():
    """What 0.1.1 died of: a record still held, and not refreshed for 45 s."""
    alice = healthy("alice")
    source = Scripted(today([alice]))
    app = main.GrangeViz(source, live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        for seen in (30.0, 44.0, 45.0, 50.0, 59.9):
            alice.record.seen_age = seen
            app.tick()
            await pilot.pause()
        assert "silent" in text_of(app, "#grid") and app.return_code is None


@drive
async def test_a_crash_is_written_to_the_log(caplog):
    """Textual prints the traceback on the terminal as the app ends, and nothing else: the Mac
    app then points at a log that would hold only "exiting (return code 1)"."""
    app = main.GrangeViz(Breaks(today()), live=False)
    with caplog.at_level(logging.ERROR, logger="agent_grange_viz"):
        try:
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.pause()
                app.call_later(app.tick)                           # the second reading raises, inside the app
                await pilot.pause(0.2)
        except RuntimeError as died:                               # Textual hands it back as the test ends
            assert "the source broke" in str(died)
        else:
            raise AssertionError("the source did not break: nothing was tested")
    crashed = [r for r in caplog.records if "crashed" in r.getMessage()]
    assert crashed and crashed[0].exc_info and "the source broke" in str(crashed[0].exc_info[1])
    assert app.return_code == 1


@drive
async def test_before_the_grange_has_ever_answered_it_waits():
    source = Scripted(Snapshot(host="grange.example.test", reachable=False, ever_reached=False, port=17981))
    app = main.GrangeViz(source, live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        assert not app.columns
        assert "waiting for the grange on grange.example.test:17981" in text_of(app, "#grid")
        assert "nothing answers on grange.example.test:17981" in text_of(app, "#head")
        assert "is the grange running" in text_of(app, "#head")
        assert text_of(app, "#news") == "" and app.query_one("#news").tooltip is None


@drive
async def test_startup_log_names_the_configured_host(caplog):
    source = Scripted(Snapshot(host="grange.example.test", port=17981))
    app = main.GrangeViz(source, live=True)
    with caplog.at_level(logging.INFO, logger="agent_grange_viz"):
        async with app.run_test(size=(150, 46)) as pilot:
            await pilot.pause()

    assert any("started: the grange on grange.example.test:17981" in r.getMessage() for r in caplog.records)


def test_reachability_log_names_the_configured_host(caplog):
    before = Snapshot(host="grange.example.test", reachable=False, ever_reached=False, port=17981)
    now = Snapshot(host="grange.example.test", reachable=True, ever_reached=True, port=17981)

    with caplog.at_level(logging.INFO, logger="agent_grange_viz"):
        main.GrangeViz.note_changes(before, now)

    assert any("the grange on grange.example.test:17981 answers" in r.getMessage() for r in caplog.records)


@drive
async def test_started_while_the_grange_is_down_the_farm_news_claims_nothing():
    """The sidecar still lists the tailnet's devices, so there are columns, and one can be
    picked. Of a board that has never been read the pane says only that it is not known:
    not that no farm reported a change, nor that the grange holds no record of the one
    picked. Once the grange answers, it is the news."""
    from model import Agent
    device = healthy("alice")
    device.record = None                                           # known to the tailnet, and no more than that
    source = Scripted(Snapshot(reachable=False, ever_reached=False, unreachable_for=4.0, port=17981,
                               has_tailnet=True, peers=[device]))
    app = main.GrangeViz(source, live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        assert [c.name for c in app.columns if c.key != "me"] == ["alice"], "the devices are drawn"
        assert "nothing has answered yet" in text_of(app, "#diag")
        assert text_of(app, "#news") == "farm news  not known: your grange has not answered yet"
        await pilot.press("right")
        await pilot.pause()
        assert app.view.sel_key != "me"
        assert text_of(app, "#news") == "farm news  not known: your grange has not answered yet"
        screen = "\n".join(screen_of(app))
        assert "no record of it" not in screen and "reported a change" not in screen
        up = today([healthy("alice")])
        up.farms, up.farm_watched = {"alice": [Agent("pr-7 docs", "busy")]}, 2.0
        source.snap = up
        app.tick()
        await pilot.pause()
        assert text_of(app, "#news").splitlines()[0] == "alice's farm  1 agent now:  ● pr-7 docs"


@drive
async def test_the_tip_under_the_pointer_follows_it():
    app = main.GrangeViz(DemoSource(start=165.0), live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        grid = app.query_one("#grid")
        await pilot.hover("#grid", offset=(3, 0))
        assert grid.tooltip is not None and "headscale" in grid.tooltip.plain
        await pilot.hover("#grid", offset=(16, 2))
        assert "your sidecar" in grid.tooltip.plain


def test_the_command_line():
    args = main.parse(["--demo", "--at", "70"])
    assert args.demo and args.at == 70.0 and args.port is None
    assert main.parse(["--port", "17981"]).port == 17981
    with pytest.raises(SystemExit):
        main.parse(["--no-docker"])                                # there is no Docker to leave unasked
    assert isinstance(main.make_source(main.parse(["--demo"])), DemoSource)


@drive
async def test_nothing_another_machine_says_is_an_order_to_the_terminal():
    """Every text of every answer carries one: to fill the clipboard, to clear the screen. Each
    column is drawn with its detail open, and nothing but words reaches the screen."""
    answers = Path(__file__).parent / "answers"
    grange = FakeGrange("djp3")
    try:
        grange.mesh = spoiled(json.loads((answers / "mesh-afternoon.json").read_text()))
        grange.tailnet = spoiled(json.loads((answers / "tailnet-with-pings.json").read_text()))
        grange.health = spoiled(grange.health)
        grange.set_granges([spoiled(entry("alice", agents=[("pr-7 docs", "busy")]))])
        source = LiveSource(grange.port)
        source.poll_api(), source.poll_tailnet()
        app = main.GrangeViz(source, live=False)
        async with app.run_test(size=(200, 60)) as pilot:
            await pilot.press("enter")
            assert len(app.columns) > 3
            for column in app.columns:
                await pilot.press("right")
                drawn = "".join(screen_of(app))
                assert "diagnosis" in drawn and not re.findall(r"[\x00-\x1f\x7f-\x9f]", drawn), column.name
    finally:
        grange.close()
