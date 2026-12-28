# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""The window: it draws every moment of the demo at several sizes, its keys work, and it
freezes on the last picture when nothing answers."""
from __future__ import annotations

import json
import logging
import re
import sys
from pathlib import Path

import pytest

import agentrow
import main
import stack
from demo import DemoSource
from model import Agent, Change, Lead, Report, Snapshot
from live import LiveSource
from standins import (HELD, OTHER_PRINT, PRINT, WALL, Breaks, FakeClock, FakeGrange, Scripted, a_source, drive, healthy, lead,
                      not_running, sent_nothing, spoiled, today, turned_away)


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
        first, second = (known.name for known in app.shown.leads[:2])
        assert app.lead == first, "the first lead agent is the one picked until another is"
        await pilot.press("down")
        assert app.lead == second
        await pilot.press("up", "up")
        assert app.lead == app.shown.leads[-1].name, "round the end"
        await pilot.press("enter")
        assert app.query_one("#detail").display and text_of(app, "#raw").startswith(f"{app.lead}  raw gossip data")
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
    source = Scripted(today([healthy("alice", bound=True)], has_mesh=True))
    app = main.GrangeViz(source, live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        assert "ctr 535" in text_of(app, "#grid"), "alice's report: its bar, and her counter under it"
        source.snap = not_running([healthy("alice")])              # a source that hands her report on anyway
        app.tick()
        await pilot.pause()
        head, grid, diag = (text_of(app, wid) for wid in ("#head", "#grid", "#diag"))
        assert "is not running" in head and "503" in head and "make update" in head and "2h13" in head
        assert "djp3" not in head and "cursor" not in head
        assert "ctr" not in grid and "not known" in grid and "stopped" in grid and "unknown" in grid
        assert "not running" in diag and "make update" in diag and "3f4d4a6" in diag and "4fc66bd" in diag
        assert "every column reads green" not in diag
        assert "not running" in text_of(app, "#liveness") and "alice" not in text_of(app, "#liveness")
        assert app.query_one("#grid").styles.text_opacity == 1, "the tailnet rows are live: nothing is dimmed"
        source.snap = today([healthy("alice", bound=True)], has_mesh=True)      # make update
        app.tick()
        await pilot.pause()
        assert "ctr 535" in text_of(app, "#grid") and "djp3" in text_of(app, "#head")


# ---- the lead agents, under the diagnosis ------------------------------------------------------------
def screen_of(app) -> list:
    return [strip.text for strip in app.screen._compositor.render_strips()]


@pytest.mark.parametrize("size", [(150, 46), (120, 36), (190, 60), (230, 70)])
@drive
async def test_the_lead_agents_are_under_the_diagnosis(size):
    app = main.GrangeViz(DemoSource(start=165.0), live=False)
    async with app.run_test(size=size) as pilot:
        await pilot.pause()
        lines = screen_of(app)
        diagnosis = next(i for i, line in enumerate(lines) if line.startswith(" diagnosis"))
        title = next(i for i, line in enumerate(lines) if line.startswith(" lead agents"))
        assert title > diagnosis and lines[title - 1].strip() == "", "below it, after a blank line"
        assert lines[title + 1].lstrip().startswith(f"▸ ● {app.lead}"), "the lead agents first, the one picked marked"
        assert len(lines) - 1 - title >= 4, "its title and at least three rows, above the keys"
        assert all(len(line) <= size[0] for line in lines)
        newest = app.snap.news[-1]
        under = "\n".join(lines[title + 1:])
        assert (newest.name[:12] or "the board") in under, "and under them what the statements said, newest first"


@pytest.mark.parametrize("size", [(150, 46), (120, 36), (100, 30), (190, 60)])
@drive
async def test_the_agents_strip_is_under_the_grid_and_over_the_diagnosis(size):
    app = main.GrangeViz(DemoSource(start=165.0), live=False)
    async with app.run_test(size=size) as pilot:
        await pilot.pause()
        lines = screen_of(app)
        verdict = next(i for i, line in enumerate(lines) if line.startswith(" verdict"))
        strip = next(i for i, line in enumerate(lines) if line.startswith(" agents "))
        diagnosis = next(i for i, line in enumerate(lines) if line.startswith(" diagnosis"))
        assert strip == verdict + 2 and set(lines[verdict + 1].strip()) <= set("─┼‹ 0123456789"), "a rule between them"
        assert diagnosis == strip + agentrow.LINES + 1, "its three rows, then the rule over the diagnosis"
        assert lines[strip + 1].startswith(" by lead") and lines[strip].split("│")[1].split()[0] == "all"
        on = [known for known in app.shown.leads if known.held]
        total = sum(known.count for known in on)
        assert lines[strip + 1].split("│")[1].split()[:2] == [str(total), "agents"], "every agent on the board"
        assert f"● {app.lead}"[:12] in lines[strip], "and the lead agent picked is in view"
        assert all(len(line) <= size[0] for line in lines)


@drive
async def test_the_strip_follows_the_lead_agent_picked_and_the_wheel_scrolls_it_without_picking():
    app = main.GrangeViz(DemoSource(start=165.0), live=False)
    async with app.run_test(size=(100, 40)) as pilot:
        await pilot.pause()
        names = [known.name for known in app.shown.leads]

        def cells() -> list:
            head = text_of(app, "#agents").splitlines()[1]
            return [name for name in names if f" {name} " in head + " "]

        shown = cells()
        assert shown[0] == names[0] and len(shown) < len(names), "more lead agents than this window is wide"
        for _ in range(len(shown)):
            await pilot.press("down")
        assert app.lead == names[len(shown)] and app.lead in cells(), "the one picked is brought into view"
        assert names[0] not in cells() and "‹ 1" in text_of(app, "#agents").splitlines()[0]
        picked = app.lead
        app.query_one("#agents").on_scroll(-1)                       # what the wheel over it calls
        await pilot.pause()
        assert names[0] in cells() and app.lead == picked, "scrolled back, and the pick is where it was"
        await pilot.press("up")
        assert app.lead == names[len(shown) - 1] and app.lead in cells()


@drive
async def test_the_strip_says_what_a_cell_is_under_the_pointer():
    app = main.GrangeViz(DemoSource(start=165.0), live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        strip = app.query_one("#agents")
        await pilot.hover("#agents", offset=(3, 1))
        assert strip.tooltip.plain.startswith("agents · how many agents each lead agent lists")
        await pilot.hover("#agents", offset=(15, 2))
        assert strip.tooltip.plain.startswith("all = ") and "lead agents" in strip.tooltip.plain
        first = app.shown.leads[0]
        await pilot.hover("#agents", offset=(text_of(app, "#agents").splitlines()[1].index("●") + 2, 1))
        assert strip.tooltip.plain.split(" = ")[0].split()[-1] == first.name


@drive
async def test_the_strip_counts_nobody_while_the_grange_refuses_everything_and_dims_when_nothing_answers():
    snap = today([healthy("alice")])
    snap.leads = [Lead("alice-web", 1, 4, left=200.0, term=300.0, count=1, agents=[Agent("pr-7 docs", "busy")])]
    source = Scripted(snap)
    app = main.GrangeViz(source, live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        strip = app.query_one("#agents")
        before = text_of(app, "#agents")
        assert "● alice-web" in before and "1 agent" in before and "●1" in before and "pr-7" not in before
        assert strip.styles.text_opacity == 1
        gone = today([healthy("alice")], reachable=False, unreachable_for=4.0)
        source.snap = gone                                           # nothing answers: the last picture, dimmed
        app.tick()
        await pilot.pause()
        assert text_of(app, "#agents") == before and strip.styles.text_opacity < 1
        stopped = not_running([healthy("alice")])                    # a source that hands the lead agents on anyway
        stopped.leads = snap.leads
        source.snap = stopped
        app.tick()
        await pilot.pause()
        said = text_of(app, "#agents").splitlines()
        assert len(said) == agentrow.HEIGHT and " ".join(said[1].split()) == "agents │ not known: your grange is not running"
        assert "alice-web" not in "\n".join(said)


@drive
async def test_up_and_down_pick_a_lead_agent_and_its_row_is_marked():
    app = main.GrangeViz(DemoSource(start=165.0), live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        names = [known.name for known in app.shown.leads]

        def marked() -> list:
            return [line.split()[2] for line in text_of(app, "#news").splitlines() if line.startswith("▸")]

        assert marked() == [names[0]]
        for name in names[1:4]:
            await pilot.press("down")
            assert app.lead == name and marked() == [name], "one row has the mark, and it is in view"
        await pilot.press("left", "right")
        assert marked() == [names[3]], "← → pick a grange's column, and leave the lead agent as it is"


@drive
async def test_the_pick_is_marked_in_the_very_redraw_in_which_the_window_makes_it():
    """The first lead agents appear, or the one picked goes: the window picks one by itself. The
    pane marks that one at once, as the strip lights its cell, and not one redraw later: a
    picture of one frame would never have the mark."""
    snap = today([healthy("alice", bound=True)], has_mesh=True)
    app = main.GrangeViz(Scripted(snap), live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()

        def marked() -> list:
            return [line.split()[2] for line in text_of(app, "#news").splitlines() if line.startswith("▸")]

        assert app.lead is None and marked() == []
        snap.leads = [Lead("alice-web", 1, 4, left=200.0, term=300.0, count=0, agents=[]),
                      Lead("bob-docs", 1, 4, left=200.0, term=300.0, count=0, agents=[])]
        app.tick()
        assert app.lead == "alice-web" and marked() == ["alice-web"]
        await pilot.press("down")
        assert marked() == ["bob-docs"]
        snap.leads = snap.leads[:1]
        app.tick()
        assert app.lead == "alice-web" and marked() == ["alice-web"]


@drive
async def test_a_lead_agent_that_is_gone_from_the_board_and_the_keys_is_no_longer_the_one_picked():
    """Its key was the only thing known of it, and the grange has started again and forgotten it."""
    snap = today([healthy("alice", bound=True)], has_mesh=True)
    snap.leads = [Lead("alice-web", 1, 4, left=200.0, term=300.0, count=0, agents=[]), Lead("bob-docs", 1, 0)]
    source = Scripted(snap)
    app = main.GrangeViz(source, live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        await pilot.press("down")
        assert app.lead == "bob-docs"
        snap.leads = snap.leads[:1]
        app.tick()
        await pilot.pause()
        assert app.lead == "alice-web"
        snap.leads = []
        app.tick()
        await pilot.pause()
        assert app.lead is None and "none known" in text_of(app, "#news")
        await pilot.press("down", "up")                              # nobody to pick: the keys do nothing
        assert app.lead is None


@drive
async def test_the_raw_gossip_pane_opens_beside_the_lead_agents():
    app = main.GrangeViz(DemoSource(start=165.0), live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        wide = app.query_one("#news").size.width
        await pilot.press("enter")
        app.tick()                                    # the next picture has the message that was asked for
        await pilot.pause()
        assert app.query_one("#detail").display and app.query_one("#news").size.width == wide - 58
        title = next(line for line in screen_of(app) if line.startswith(" lead agents"))
        assert '"' in title[wide - 58:], "the pane's rows run on beside it, to the right"
        assert all(t.cell_len <= wide - 58 for t in app.lead_agents(wide - 58, 9)), "and the lead agents keep to their side"
        assert "pgup pgdn Scroll it" in text_of(app, "#foot"), "its keys are hinted while it is open"
        await pilot.press("enter")
        await pilot.pause()
        assert not app.query_one("#detail").display and "pgup" not in text_of(app, "#foot")


@drive
async def test_a_lead_agent_whose_key_is_removed_leaves_the_window_and_the_pick_moves_on():
    """In the demo carol left the team at 235 and the super user removes her lead agent's key at
    250. Until then it is listed, with no agents. After that it is in no pane, and where it was
    the one picked, another is: nobody is asked about a lead agent that is not shown."""
    source = DemoSource(start=247.0)
    app = main.GrangeViz(source, live=False)
    async with app.run_test(size=(170, 54)) as pilot:
        await pilot.pause()
        names = [known.name for known in app.shown.leads]
        assert "carol-docs" in names and "carol-docs" in text_of(app, "#agents")
        for _ in range(names.index("carol-docs") - names.index(app.lead)):
            await pilot.press("down")
        await pilot.press("enter")
        assert app.lead == "carol-docs" and source._watched == "carol-docs"
        source.advance(8)
        app.tick()
        await pilot.pause()
        left = [known.name for known in app.shown.leads]
        assert "carol-docs" not in left and len(left) == len(names) - 1
        assert app.lead in left and source._watched == app.lead, "another lead agent is picked and watched"
        assert "carol-docs" not in text_of(app, "#agents"), "no cell in the strip"
        assert "carol-docs  raw gossip data" not in text_of(app, "#raw")
        said = text_of(app, "#news")
        assert "carol-docs" in said and "went off the board · its key was removed" in said, "why it went is news"
        assert f"{len(left)} of {len(left)} lead agents on the board" in text_of(app, "#liveness")


@drive
async def test_the_raw_gossip_pane_shows_the_picked_lead_agents_message_and_asks_for_no_other():
    """Enter opens it on the lead agent picked: the source is told whom to watch, and the pane
    draws that lead agent's message as JSON. Another lead agent, another message. Closed, nobody
    is watched."""
    source = DemoSource(start=165.0)
    app = main.GrangeViz(source, live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        assert source._watched is None, "closed: nobody is asked about"
        first, second = (known.name for known in app.shown.leads[:2])
        await pilot.press("enter")
        assert source._watched == first and "Asking your grange" in text_of(app, "#raw")
        app.tick()
        await pilot.pause()
        mine = text_of(app, "#raw")
        assert mine.startswith(f"{first}  raw gossip data\n{{\n \"proto\": 5,\n \"group\": {{")
        assert f'"sending_grange": "{app.shown.me.gid}"' in mine and '"granges": {' in mine
        assert f'"lead_agent": "{first}"' in mine and f'"lead_agent": "{second}"' not in mine, "one lead agent's"

        await pilot.press("down")
        assert source._watched == second and "Asking your grange" in text_of(app, "#raw")
        app.tick()
        await pilot.pause()
        theirs = text_of(app, "#raw")
        assert theirs.startswith(f"{second}  raw gossip data") and f'"lead_agent": "{second}"' in theirs

        quiet = next(known for known in app.shown.leads if not known.held)     # a key, and no statement held
        app.lead = quiet.name
        app.redraw()
        app.tick()
        await pilot.pause()
        assert source._watched == quiet.name and '"lead_agent_statements": []' in text_of(app, "#raw")

        await pilot.press("enter")
        assert source._watched is None and not app.query_one("#detail").display


@drive
async def test_the_raw_gossip_pane_scrolls_by_its_keys_and_starts_at_the_top_for_another_lead_agent():
    app = main.GrangeViz(DemoSource(start=165.0), live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        pane = app.query_one("#detail")
        await pilot.press("pagedown", "shift+down")
        assert pane.scroll_y == 0, "closed: the keys do nothing"
        await pilot.press("enter")
        app.tick()
        await pilot.pause()
        assert app.query_one("#raw").size.height > pane.size.height, "the message is longer than the pane"
        assert not pane.can_focus and app.focused is not pane
        await pilot.press("shift+down", "shift+down", "shift+down")
        await pilot.pause()
        assert pane.scroll_y == 3
        await pilot.press("pagedown")
        await pilot.pause()
        assert pane.scroll_y == 3 + pane.size.height - 1
        await pilot.press("pageup", "shift+up")
        await pilot.pause()
        assert pane.scroll_y == 2
        await pilot.press("right")                    # ← → still pick columns, and the message stays where it is
        await pilot.pause()
        assert app.view.sel_key == app.columns[1].key and pane.scroll_y == 2
        await pilot.press("down")                     # another lead agent: its message from the top
        await pilot.pause()
        assert app.lead == app.shown.leads[1].name and pane.scroll_y == 0


@drive
async def test_the_selected_granges_entry_is_lit_in_the_message():
    app = main.GrangeViz(DemoSource(start=165.0), live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        await pilot.press("enter")
        app.tick()
        await pilot.pause()

        def lit() -> list:
            drawn = app.query_one("#raw").render()
            return [drawn.plain[s.start:s.end].strip() for s in drawn.spans if "bold" in str(s.style)]

        assert f'"{app.shown.me.gid}":' in lit(), "your own column: your grange's entry"
        await pilot.press("right")
        await pilot.pause()
        assert f'"{app.columns[1].name}":' in lit() and f'"{app.shown.me.gid}":' not in lit()


@drive
async def test_g_steps_to_the_next_group_where_the_grange_carries_more_than_one():
    snap = today([healthy("alice", bound=True)], has_mesh=True)
    source = Scripted(snap)
    app = main.GrangeViz(source, live=False)
    async with app.run_test(size=(170, 46)) as pilot:
        await pilot.pause()
        await pilot.press("g")
        assert source.chosen == [] and "g Group" not in text_of(app, "#foot"), "one group: nowhere to step to"
        assert "group default · cursor" in text_of(app, "#head")
        snap.me.groups = ("default", "staging")
        app.tick()
        await pilot.pause()
        assert "group default (1 of 2) · cursor" in text_of(app, "#head") and "g Group" in text_of(app, "#foot")
        await pilot.press("g")
        assert source.chosen == ["staging"]
        snap.me.group = "staging"                                    # the source's next picture is of that one
        app.tick()
        await pilot.pause()
        assert "group staging (2 of 2)" in text_of(app, "#head")
        await pilot.press("g")
        assert source.chosen == ["staging", "default"], "and round to the first"
        snap.me.groups, snap.me.group = ("default", "qa", "staging"), "default"
        app.tick()
        await pilot.pause()
        await pilot.press("g", "g")                                  # twice, before the picture has gone over
        assert source.chosen[-2:] == ["qa", "staging"], "each press steps on from the one last chosen"


@drive
async def test_the_lead_agents_pane_says_what_it_is_under_the_pointer():
    app = main.GrangeViz(DemoSource(start=165.0), live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        tip = app.query_one("#news").tooltip
        assert tip.plain.startswith("lead agents") and "made up" in tip.plain
    app = main.GrangeViz(Scripted(today([healthy("alice")])), live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        assert "made up" not in app.query_one("#news").tooltip.plain


@drive
async def test_the_lead_agents_pane_shows_no_agent_while_the_grange_refuses_everything():
    snap = today([healthy("alice")])
    snap.leads = [Lead("alice-web", 1, 4, left=200.0, term=300.0, count=1, agents=[Agent("pr-7 docs", "busy")])]
    snap.news = [Change(3.0, "alice-web", "started", name="pr-7 docs", after="busy")]
    source = Scripted(snap)
    app = main.GrangeViz(source, live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        assert "pr-7 docs" in text_of(app, "#news")
        stopped = not_running([healthy("alice")])                  # a source that hands the lead agents on anyway
        stopped.leads, stopped.news = snap.leads, snap.news
        source.snap = stopped
        app.tick()
        await pilot.pause()
        assert text_of(app, "#news") == "lead agents  not known: your grange is not running"
        assert "pr-7 docs" not in "\n".join(screen_of(app))


@drive
async def test_the_lead_agents_pane_freezes_and_dims_with_the_rest_when_nothing_answers():
    source = Scripted(DemoSource(start=165.0).snapshot())
    app = main.GrangeViz(source, live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        before = text_of(app, "#news").splitlines()[:2]              # its title, and the lead agent picked
        assert before[1].startswith("▸ ●") and app.query_one("#news").styles.text_opacity == 1
        source.snap = DemoSource(start=203.0).snapshot()
        app.tick()
        await pilot.pause()
        assert text_of(app, "#news").splitlines()[:2] == before, "the last picture stays, its bars where they were"
        assert app.query_one("#news").styles.text_opacity < 1


@drive
async def test_a_long_diagnosis_keeps_its_rows_and_the_lead_agents_get_what_is_left():
    """Where it breaks comes first. Twelve broken columns in a short window leave the lead
    agents no row, and nothing is drawn over the diagnosis or the keys."""
    broken = [healthy(f"peer{i}", bound=True) for i in range(12)]
    for i, peer in enumerate(broken):
        peer.key = peer.address = f"100.64.0.{20 + i}:7789"
        peer.report = Report(seen_age=50.0, counter=7)               # held, and not heard from: it breaks at its report
    app = main.GrangeViz(Scripted(today(broken, has_mesh=True)), live=False)
    async with app.run_test(size=(150, 36)) as pilot:
        await pilot.pause()
        lines = screen_of(app)
        assert sum("expires in" in line for line in lines) >= 5 and "q Quit" in lines[-1]
        assert not any(line.startswith(" lead agents") for line in lines)


@drive
async def test_no_control_character_from_an_agents_name_reaches_the_terminal():
    """From the grange's answer to what the window writes out: a name with a line break takes
    one row, and an escape sequence in a name or a state is not there."""
    grange = FakeGrange("djp3")
    try:
        grange.set_leads([lead("alice-web", [("ok", "busy")])])
        source = a_source(grange.port, agents_wait=0, wall=FakeClock(WALL))
        source.poll_api()
        grange.set_leads([lead("alice-web", [("ok", "busy"), ("line one\nline two", "busy"),
                                             ("red\x1b]0;owned\x07 name", "id\x1b[31mle")], statement_serial=2)])
        source.poll_api()
        app = main.GrangeViz(source, live=False)
        async with app.run_test(size=(150, 46)) as pilot:
            await pilot.pause()
            pane = text_of(app, "#news").splitlines()
            assert len(pane) == 4, "its title, the lead agent's row, and one row for each of the two that started"
            assert "● line one line two" in pane[1] and "red]0;owned name (id[31mle)" in pane[1]
            assert sum("+ line one line two" in row for row in pane[2:]) == 1
            assert sum("+ red]0;owned name" in row for row in pane[2:]) == 1
            written = "".join(segment.text for strip in app.screen._compositor.render_strips() for segment in strip)
            assert not any(ch < " " or "\x7f" <= ch <= "\x9f" for ch in written), "nothing but what the app drew"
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
    number is in the tip on your own report, where it is said what it is."""
    app = main.GrangeViz(DemoSource(start=100.0), live=False)
    async with app.run_test(size=(170, 46)) as pilot:
        await pilot.pause()
        head, me = text_of(app, "#head"), app.shown.me
        assert me.incarnation and str(me.incarnation)[-6:] not in head and "inc " not in head
        assert f"group {me.group} · cursor {me.cursor}" in head, "what stood either side of it now meets"
        tip = stack.tip_for(app.shown, app.columns, "report:me").plain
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
async def test_the_header_tells_a_mesh_in_another_shape_from_one_that_has_not_answered(caplog):
    """An older grange answers GET /v1/mesh. That is not "no answer", in the header or in the log."""
    older = today([healthy("alice")], mesh_unread=True, has_tailnet=False)
    app = main.GrangeViz(Scripted(older), live=False)
    async with app.run_test(size=(170, 46)) as pilot:
        await pilot.pause()
        assert "/v1/tailnet: no answer · /v1/mesh: another shape" in text_of(app, "#head")
    with caplog.at_level("INFO"):
        main.GrangeViz.note_changes(today([healthy("alice")]), older)
        main.GrangeViz.note_changes(older, today([healthy("alice")]))
    said = [r.getMessage() for r in caplog.records if "/v1/mesh" in r.getMessage()]
    assert said == ["GET /v1/mesh answers in a shape this viewer does not read", "GET /v1/mesh has not answered"]


@drive
async def test_the_header_names_each_route_the_grange_has_not_answered():
    """A grange that has answered neither GET /v1/mesh nor GET /v1/tailnet; one that answers
    both leaves the header nothing to say."""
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
    """What 0.1.1 died of: a grange still held, and not heard from for 45 s."""
    alice = healthy("alice", bound=True)
    source = Scripted(today([alice], has_mesh=True))
    app = main.GrangeViz(source, live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        for seen in (30.0, 44.0, 45.0, 50.0, 59.9):
            alice.report.seen_age = seen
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
    source = Scripted(Snapshot(reachable=False, ever_reached=False, port=17981))
    app = main.GrangeViz(source, live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        assert not app.columns
        assert "waiting for the grange on 127.0.0.1:17981" in text_of(app, "#grid")
        assert "is the grange running" in text_of(app, "#head")
        assert text_of(app, "#news") == "" and app.query_one("#news").tooltip is None
        assert not app.query_one("#agents").display, "no grid yet, so no strip under one"
        assert not any(line.startswith(" agents") for line in screen_of(app))


@drive
async def test_started_while_the_grange_is_down_the_lead_agents_pane_claims_nothing():
    """The sidecar still lists the tailnet's devices, so there are columns, and one can be
    picked. Of a board that has never been read the pane says only that it is not known: not
    that no lead agent is known, nor that no statement has changed. Once the grange answers,
    it is the lead agents."""
    device = healthy("alice")
    device.report = None                                           # known to the tailnet, and no more than that
    source = Scripted(Snapshot(reachable=False, ever_reached=False, unreachable_for=4.0, port=17981,
                               has_tailnet=True, peers=[device]))
    app = main.GrangeViz(source, live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        assert [c.name for c in app.columns if c.key != "me"] == ["alice"], "the devices are drawn"
        assert "nothing has answered yet" in text_of(app, "#diag")
        assert text_of(app, "#news") == "lead agents  not known: your grange has not answered yet"
        assert " ".join(text_of(app, "#agents").splitlines()[1].split()) == \
            "agents │ not known: your grange has not answered yet"
        await pilot.press("right", "down")
        await pilot.pause()
        assert app.view.sel_key != "me" and app.lead is None
        assert text_of(app, "#news") == "lead agents  not known: your grange has not answered yet"
        screen = "\n".join(screen_of(app))
        assert "none known" not in screen and "has changed" not in screen and "no report" not in screen
        await pilot.press("enter")                                 # the raw gossip pane claims no more than that
        await pilot.pause()
        said = " ".join(text_of(app, "#raw").split())
        assert said == "raw gossip data Your grange has not answered yet, so there is no gossip to show."
        await pilot.press("enter")
        await pilot.pause()
        up = today([healthy("alice", bound=True)], has_mesh=True)
        up.leads = [Lead("alice-web", 1, 4, left=200.0, term=300.0, count=1, agents=[Agent("pr-7 docs", "busy")])]
        up.watched = 2.0
        source.snap = up
        app.tick()
        await pilot.pause()
        pane = [" ".join(line.split()) for line in text_of(app, "#news").splitlines()]
        assert pane[0] == "lead agents default · 1 of 1 on the board · ↑ ↓ picks one · enter shows its gossip"
        assert pane[1] == "▸ ● alice-web ━━━─────── 1 agent ● pr-7 docs"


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


@drive
async def test_a_grange_at_another_address_is_named_by_it_wherever_the_window_says_what_it_reads():
    """Before it has answered, once it has stopped answering, and while it refuses everything."""
    source = Scripted(Snapshot(reachable=False, ever_reached=False, host="192.168.1.20", port=17981))
    app = main.GrangeViz(source, live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        assert "waiting for the grange on 192.168.1.20:17981" in text_of(app, "#grid")
        assert "another address or port: s opens the settings" in text_of(app, "#grid")
        assert "nothing answers on 192.168.1.20:17981 · is the grange running?" in text_of(app, "#head")
        assert "127.0.0.1" not in "\n".join(screen_of(app))
        source.snap = today([healthy("alice")], host="fd7a::5", port=7788)
        app.tick()
        source.snap = today([healthy("alice")], host="fd7a::5", port=7788, reachable=False, unreachable_for=12.0)
        app.tick()
        await pilot.pause()
        head = text_of(app, "#head")
        assert "nothing answers on [fd7a::5]:7788 for 12s · showing what the grange said 12s ago" in head
        assert "connection refused" not in head, "that is known of this computer's port, and of no other"
        source.snap = not_running(host="grange.local", port=7788)
        app.tick()
        await pilot.pause()
        assert "the grange on grange.local:7788 is not running" in text_of(app, "#head")
        assert "127.0.0.1" not in "\n".join(screen_of(app))


def test_which_grange_a_viewer_reads_as_it_starts(isolated, monkeypatch):
    """The settings' address and port; over them what AGENT_GRANGE_VIZ_GRANGE names for this
    run; and over the port of either, --port."""
    import settings
    monkeypatch.delenv(settings.GRANGE_ENV, raising=False)

    def reads(*argv) -> tuple:
        source = main.make_source(main.parse(list(argv)))
        return source.host, source.port, source.api.host, source.api.port, source.snapshot().where

    assert reads() == ("127.0.0.1", 7788, "127.0.0.1", 7788, "127.0.0.1:7788")
    settings.Settings(grange_host="192.168.1.20", grange_port=17981).save()
    assert reads() == ("192.168.1.20", 17981, "192.168.1.20", 17981, "192.168.1.20:17981")
    assert reads("--port", "7799")[:2] == ("192.168.1.20", 7799)
    monkeypatch.setenv(settings.GRANGE_ENV, "[fd7a::5]:7788")
    assert reads() == ("fd7a::5", 7788, "fd7a::5", 7788, "[fd7a::5]:7788")
    monkeypatch.setenv(settings.GRANGE_ENV, "grange.local")
    assert reads()[:2] == ("grange.local", 17981) and reads("--port", "7799")[:2] == ("grange.local", 7799)
    assert isinstance(main.live_source("10.0.0.5", 7788), LiveSource)


def test_the_self_check_signs_once_and_a_copy_that_cannot_sign_fails_it(monkeypatch, capsys):
    """A build is held to its self-check. One whose cryptography library has no ML-DSA-44
    loads all the same, and would fail only when a key was first opened."""
    assert main.selfcheck() == 0 and "self-check passed" in capsys.readouterr().out
    monkeypatch.setattr(main.asyncio, "run", lambda look: pytest.fail("went on to draw"))
    monkeypatch.setattr("signkey.cannot_sign", lambda: "the cryptography library has no ML-DSA-44")
    assert main.selfcheck() == 1
    assert "self-check FAILED: the cryptography library has no ML-DSA-44" in capsys.readouterr().out


def test_the_command_line():
    args = main.parse(["--demo", "--at", "70"])
    assert args.demo and args.at == 70.0 and args.port is None
    assert main.parse(["--port", "17981"]).port == 17981
    with pytest.raises(SystemExit):
        main.parse(["--no-docker"])                                # there is no Docker to leave unasked
    assert isinstance(main.make_source(main.parse(["--demo"])), DemoSource)


def test_the_self_check_opens_the_settings_too(capsys, monkeypatch):
    """A build runs it to prove a packaged copy is whole. The settings are loaded when s is
    pressed and at no other time, so a copy without them drew its demo and passed, and would
    have ended at the first s. The check opens them, and a copy without them does not pass."""
    assert main.selfcheck() == 0 and "self-check passed" in capsys.readouterr().out
    monkeypatch.setattr(main.GrangeViz, "action_settings", lambda self: None)     # s opens nothing
    assert main.selfcheck() == 1
    assert "self-check FAILED: the settings did not open with their fields" in capsys.readouterr().out
    monkeypatch.setitem(sys.modules, "settingsscreen", None)                       # the copy has no such part
    with pytest.raises(ImportError):
        main.selfcheck()


@pytest.mark.parametrize("given", ["0", "70000", "-1", "1.5", "x", "", " "])
def test_what_is_no_port_on_the_command_line_stops_the_viewer_and_says_why(given, capsys):
    """--port is held to what the settings and the environment are: 70000 would have the window
    wait for ever on a port there is none of, and 0 would be taken, without a word, as the
    settings' own."""
    with pytest.raises(SystemExit) as stopped:
        main.parse(["--port", given])
    assert stopped.value.code == 2
    assert "argument --port: not a port: a number from 1 to 65535 is one" in capsys.readouterr().err


@drive
async def test_nothing_another_machine_says_is_an_order_to_the_terminal():
    """Every text of every answer carries one: to fill the clipboard, to clear the screen. Each
    column and each lead agent is picked in turn with the raw gossip pane open, and nothing but
    words reaches the screen. A group's name is how the mesh is asked for, and a grange holds
    its own to the rule for one at start (R5.39), so that one word is as it would be."""
    answers = Path(__file__).parent / "answers"
    grange = FakeGrange("djp3")
    try:
        grange.mesh = spoiled(json.loads((answers / "mesh-1.2-example.json").read_text()))
        grange.mesh["group"], grange.mesh["groups"] = "default", ["default"]
        grange.tailnet = spoiled(json.loads((answers / "tailnet-with-pings.json").read_text()))
        grange.health = spoiled(grange.health)
        grange.set_leads([spoiled(lead("alice-web", [("pr-7 docs", "busy")])), spoiled(lead("bob-docs", 2))])
        grange.gossip = {}
        source = a_source(grange.port, wall=FakeClock(WALL))
        source.poll_api(), source.poll_tailnet()
        app = main.GrangeViz(source, live=False)
        async with app.run_test(size=(200, 60)) as pilot:
            await pilot.press("enter")
            assert len(app.columns) > 3 and len(app.shown.leads) >= 2
            for column in app.columns:
                await pilot.press("right", "down")
                source.poll_gossip()
                app.tick()
                await pilot.pause()
                drawn = "".join(screen_of(app))
                assert "diagnosis" in drawn and "lead agents" in drawn, column.name
                assert not re.findall(r"[\x00-\x1f\x7f-\x9f]", drawn), column.name
    finally:
        grange.close()


# ---- a grange that answers signed calls only (agent-grange 1.3.0) ---------------------------------------
@drive
async def test_a_grange_that_turns_the_viewer_away_is_said_at_the_top_in_the_grids_place_and_in_the_diagnosis():
    app = main.GrangeViz(Scripted(turned_away()), live=False)
    async with app.run_test(size=(170, 46)) as pilot:
        await pilot.pause()
        assert ("✗ the grange on 127.0.0.1:7788 turns the viewer's calls away · it answers signed calls only, and the "
                "viewer has no key · settings: s") in text_of(app, "#head")
        grid = text_of(app, "#grid")
        assert "the grange on 127.0.0.1:7788 answers, and turns the viewer's calls away" in grid
        assert "s opens the settings" in grid and "waiting for the grange" not in grid
        diag = text_of(app, "#diag")
        assert diag.startswith("diagnosis  the grange turns the viewer's calls away") and "signing as" in diag
        assert "can't be reached" not in diag and not app.columns


@drive
async def test_a_grange_that_takes_the_key_away_leaves_the_last_picture_up_and_says_why():
    source = Scripted(today([healthy("alice", bound=True)], has_mesh=True))
    app = main.GrangeViz(source, live=False)
    async with app.run_test(size=(170, 46)) as pilot:
        await pilot.pause()
        assert app.columns
        gone = turned_away("key_removed", "ready", ever=True, since=7.0, key_serial_remembered=2)
        source.snap = gone
        app.tick()
        await pilot.pause()
        assert app.columns, "what the grange said before is still drawn, as when nothing answers"
        assert "turns the viewer's calls away · mira-reader's key was removed (serial 2)" in text_of(app, "#head")
        assert "make new-key ID=mira-reader READ_ONLY=1" in text_of(app, "#diag")


@drive
async def test_a_grange_that_was_not_running_and_now_turns_the_viewer_away_is_not_drawn_as_stopped():
    """Updated under an open viewer: 503, then 401 until its key is known there again. The last picture is the
    one that says it is not running, and that is over: it is drawn as it is when the viewer
    starts and is turned away, and nothing says make update any more."""
    source = Scripted(today([healthy("alice", bound=True)], has_mesh=True))
    app = main.GrangeViz(source, live=False)
    async with app.run_test(size=(170, 46)) as pilot:
        await pilot.pause()
        source.snap = not_running()
        app.tick()
        await pilot.pause()
        assert "not running" in text_of(app, "#liveness") and "stopped" in text_of(app, "#grid")
        source.snap = turned_away(ever=True, since=5.0)
        app.tick()
        await pilot.pause()
        assert not app.columns and not app.answered
        drawn = "\n".join(screen_of(app))
        assert "not running" not in drawn and "503" not in drawn and "make update" not in drawn
        assert "stopped" not in drawn
        assert "turns the viewer's calls away · it answers signed calls only" in text_of(app, "#head")
        assert "answers, and turns the viewer's calls away" in text_of(app, "#grid")
        diag = text_of(app, "#diag")
        assert "nothing was read of it since its image was out of date" in diag
        assert "the window shows what it said" not in diag
        source.snap = today([healthy("alice", bound=True)], has_mesh=True)      # its key, in the settings
        app.tick()
        await pilot.pause()
        assert app.columns and "ctr 535" in text_of(app, "#grid")


@drive
async def test_the_top_line_says_it_shows_what_the_grange_said_only_while_it_does():
    """503, then 401, and then nothing answers: the window let the 503 picture go, and shows
    nothing. One that still has its last picture up says so, as before."""
    source = Scripted(not_running())
    app = main.GrangeViz(source, live=False)
    async with app.run_test(size=(170, 46)) as pilot:
        await pilot.pause()
        source.snap = turned_away(ever=True, since=5.0)
        app.tick()
        source.snap = Snapshot(reachable=False, ever_reached=True, unreachable_for=9.0)
        app.tick()
        await pilot.pause()
        head = text_of(app, "#head")
        assert "nothing answers on 127.0.0.1:7788 for 9s · connection refused" in head
        assert "showing what the grange said" not in head and not app.columns
        assert "waiting for the grange on 127.0.0.1:7788" in text_of(app, "#grid")
        source.snap = today([healthy("alice")])
        app.tick()
        source.snap = today([healthy("alice")], reachable=False, unreachable_for=4.0)
        app.tick()
        await pilot.pause()
        assert "connection refused · showing what the grange said 4s ago" in text_of(app, "#head")


def test_the_log_says_when_a_grange_turns_the_viewer_away_and_why_by_its_code(caplog):
    caplog.set_level(logging.INFO)
    reads = today([healthy("alice")])
    main.GrangeViz.note_changes(reads, turned_away("no_key_entry", "ready", ever=True))
    assert "the grange on 127.0.0.1:7788 turns the viewer's calls away (no_key_entry)" in caplog.text
    assert "mira-reader" not in caplog.text, "whose key it is is not the log's to keep"
    caplog.clear()
    main.GrangeViz.note_changes(turned_away("no_key_entry", "ready"), turned_away("key_removed", "ready"))
    assert "(key_removed)" in caplog.text
    caplog.clear()
    main.GrangeViz.note_changes(turned_away("key_removed", "ready"), reads)
    assert "the grange on 127.0.0.1:7788 answers" in caplog.text


def test_the_window_is_given_what_signs_its_calls_and_every_source_it_reads_with_signs_with_it(isolated):
    import settings
    kept = settings.Settings.load()
    kept.grange_key_file = "~/keys/mira-reader-private.pem"
    assert kept.save()
    signer = main.the_signer()
    assert (signer.key_file, signer.status.state) == ("~/keys/mira-reader-private.pem", "unopened"), "named, not opened"
    source = main.make_source(main.parse([]), signer)
    assert isinstance(source, LiveSource) and source.signer is signer and source.api.sign == signer.headers
    other = main.live_source("10.0.0.5", 7799, signer)
    assert other.signer is signer and (other.host, other.port) == ("10.0.0.5", 7799)
    keyless = main.live_source("10.0.0.5", 7788)
    assert keyless.signer is None and keyless.api.sign is None, "which makes no call: there is nothing to sign with"
    assert isinstance(main.make_source(main.parse(["--demo"]), signer), DemoSource)
    assert main.GrangeViz(Scripted(today([])), live=False, signer=signer).signer is signer
    assert main.SETTINGS_FIELDS == ["grange-host", "grange-port", "grange-key", "grange-passphrase"]


# ---- a grange the viewer sends nothing to (agent-grange 1.5.0) ------------------------------------------
@drive
async def test_a_grange_that_is_sent_nothing_is_said_at_the_top_in_the_grids_place_and_in_the_diagnosis():
    app = main.GrangeViz(Scripted(sent_nothing()), live=False)
    async with app.run_test(size=(170, 46)) as pilot:
        await pilot.pause()
        assert ("✗ nothing is sent to the grange on 127.0.0.1:7788 · it shows a fingerprint that nobody has confirmed "
                "here · settings: s") in text_of(app, "#head")
        grid = text_of(app, "#grid")
        assert "something answers on 127.0.0.1:7788, and the viewer sends it nothing" in grid
        assert "s opens the settings" in grid and "waiting for the grange" not in grid
        diag = text_of(app, "#diag")
        assert diag.startswith("diagnosis  nothing is sent to the grange") and PRINT in diag
        assert "can't be reached" not in diag and "turns the viewer's calls away" not in diag and not app.columns
        assert "not known: the viewer sends your grange nothing" not in text_of(app, "#news"), "nothing is drawn there yet"


@pytest.mark.parametrize("kind, what", [
    ("changed", "it shows another fingerprint than the one confirmed here"),
    ("plain", "what answers there does not speak TLS"),
    ("unfit", "what answers there makes no encrypted connection as a grange does"),
    ("unsigned", "the viewer has no key to sign its calls with"),
])
@drive
async def test_each_way_a_grange_is_sent_nothing_is_said_in_a_few_words_at_the_top(kind, what):
    app = main.GrangeViz(Scripted(sent_nothing(kind)), live=False)
    async with app.run_test(size=(190, 46)) as pilot:
        await pilot.pause()
        assert f"✗ nothing is sent to the grange on 127.0.0.1:7788 · {what}" in text_of(app, "#head")
        assert what in text_of(app, "#grid") and what in text_of(app, "#diag")


@drive
async def test_a_grange_that_shows_another_fingerprint_leaves_the_last_picture_up_with_both_in_the_diagnosis():
    source = Scripted(today([healthy("alice", bound=True)], has_mesh=True))
    app = main.GrangeViz(source, live=False)
    async with app.run_test(size=(170, 46)) as pilot:
        await pilot.pause()
        assert app.columns
        source.snap = sent_nothing("changed", ever=True, since=7.0)
        app.tick()
        await pilot.pause()
        assert app.columns, "what the grange said before is still drawn, as when nothing answers"
        diag = text_of(app, "#diag")
        assert PRINT in diag and OTHER_PRINT in diag
        assert "nothing is sent to it for 7s · the window shows what it said before" in diag
        assert main.bound_nodes(source.snap) == 0, "and nobody is counted as reached"
        app.show_detail = True
        app.query_one("#detail").display = True
        app.redraw()
        await pilot.pause()
        assert "The viewer sends your grange nothing, so no gossip is read from it." in text_of(app, "#raw").replace("\n", " ")


def test_the_log_says_when_a_grange_is_sent_nothing_and_what_it_showed(caplog):
    read, unconfirmed, changed = today(), sent_nothing(), sent_nothing("changed", ever=True)
    with caplog.at_level(logging.INFO, logger="agent_grange_viz"):
        main.GrangeViz.note_changes(read, unconfirmed)
        main.GrangeViz.note_changes(unconfirmed, unconfirmed)
        main.GrangeViz.note_changes(unconfirmed, changed)
        main.GrangeViz.note_changes(changed, sent_nothing("plain"))
        main.GrangeViz.note_changes(sent_nothing("plain"), read)
    said = [record.getMessage() for record in caplog.records if record.getMessage().startswith("the grange on")]
    assert said == [f"the grange on 127.0.0.1:7788 is sent nothing (unconfirmed: it shows {PRINT})",
                    f"the grange on 127.0.0.1:7788 is sent nothing (changed: it shows {OTHER_PRINT})",
                    "the grange on 127.0.0.1:7788 is sent nothing (plain)",
                    "the grange on 127.0.0.1:7788 answers"]


def test_a_grange_is_held_to_the_fingerprint_the_settings_keep_for_its_address(isolated):
    """By address and port, as the viewer was given them: another port of the same computer is
    another grange, and is held to nothing until somebody has confirmed its own."""
    import settings
    kept = settings.Settings(grange_tls_keys={"127.0.0.1:7788": PRINT, "[fd7a::5]:17981": OTHER_PRINT})
    assert kept.save()
    assert main.live_source("127.0.0.1", 7788).api.held == PRINT
    assert main.live_source("fd7a::5", 17981).api.held == OTHER_PRINT
    assert main.live_source("127.0.0.1", 7789).api.held == main.live_source("10.0.0.5", 7788).api.held == ""


@drive
async def test_a_fingerprint_confirmed_in_the_settings_is_what_the_source_holds_the_grange_to_at_once():
    grange = FakeGrange("djp3")
    try:
        source = a_source(grange.port, agents_wait=0, wall=FakeClock(WALL), held="")
        app = main.GrangeViz(source, live=False, connect=lambda host, port: source)
        async with app.run_test(size=(150, 46)) as pilot:
            assert not source.poll_api()
            app.tick()
            await pilot.pause()
            assert app.snap.unsent.kind == "unconfirmed" and app.snap.unsent.shown == HELD
            app.hold_grange(HELD)
            assert source.poll_api()
            app.tick()
            await pilot.pause()
            assert app.snap.reachable and app.snap.unsent is None and app.snap.held == HELD
            main.GrangeViz(Scripted(today()), live=False).hold_grange(HELD)      # a source that reads no grange
    finally:
        grange.close()
