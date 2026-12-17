# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""A window nobody can see draws nothing. It says when that is (macos/Sources, linux/host.py) with
two keys that no keyboard has."""
import re
from dataclasses import replace
from pathlib import Path

from textual._xterm_parser import XTermParser
from textual.drivers.headless_driver import HeadlessDriver

import linux.host as host
import main
from rows import Rows
from standins import Scripted, drive, healthy, today

ROOT = Path(__file__).resolve().parent.parent
GONE, BACK = "\x1b[57397u", "\x1b[57398u"


def says(app, sent: str) -> None:
    """The window sends the viewer some bytes, as its terminal would."""
    for event in XTermParser().feed(sent):
        app.post_message(event)


def screen(app) -> str:
    return "\n".join(strip.text for strip in app.screen._compositor.render_strips())


def test_both_windows_send_the_keys_the_viewer_listens_for():
    assert (host.OUT_OF_SIGHT.decode(), host.IN_SIGHT.decode()) == (GONE, BACK)
    mac = (ROOT / "macos" / "Sources" / "AgentGrangeViz" / "AppDelegate.swift").read_text()
    seen, gone = re.search(r'inSight \? "(.+?)" : "(.+?)"\)\.utf8', mac).groups()
    assert (gone.replace("\\u{1b}", "\x1b"), seen.replace("\\u{1b}", "\x1b")) == (GONE, BACK)
    assert [e.key for e in XTermParser().feed(GONE + BACK)] == [main.OUT_OF_SIGHT, main.IN_SIGHT]


@drive
async def test_out_of_sight_nothing_is_drawn_and_back_in_sight_all_of_it_is_at_once(monkeypatch):
    app = main.GrangeViz(Scripted(today([healthy("alice")], has_mesh=True)), live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        says(app, GONE)
        await pilot.pause()
        drawn, real = [], Rows.render_line
        monkeypatch.setattr(Rows, "render_line", lambda self, y: drawn.append(self.id) or real(self, y))
        app.source.snap = today([healthy("alice"), healthy("late")], has_mesh=True)
        for _ in range(3):
            app.tick()
            await pilot.pause()
        assert drawn == [] and not app.in_sight and app.snap is app.source.snap, "it is read all the same"
        says(app, BACK)
        await pilot.pause()
        assert "late" in screen(app) and app.in_sight


@drive
async def test_what_the_grange_said_out_of_sight_is_there_though_it_is_gone_when_the_window_is_back():
    """Nothing that answers leaves the last picture, dimmed: the last, not the last one drawn."""
    app = main.GrangeViz(Scripted(today([healthy("alice")], has_mesh=True)), live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        says(app, GONE)
        await pilot.pause()
        last = today([healthy("alice"), healthy("late")], has_mesh=True)
        for snap in (last, replace(last, reachable=False, ever_reached=True, unreachable_for=9.0)):
            app.source.snap = snap
            app.tick()
        says(app, BACK)
        await pilot.pause()
        assert "late" in screen(app) and "nothing answers" in screen(app)


@drive
async def test_started_out_of_sight_it_shows_what_came_though_the_grange_is_gone_by_then():
    app = main.GrangeViz(Scripted(replace(today(), reachable=False)), live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        says(app, GONE)
        await pilot.pause()
        last = today([healthy("late")], has_mesh=True)
        for snap in (last, replace(last, peers=[], reachable=False, ever_reached=True, unreachable_for=9.0)):
            app.source.snap = snap
            app.tick()
        says(app, BACK)
        await pilot.pause()
        assert "late" in screen(app)


@drive
async def test_the_title_and_the_log_are_kept_up_out_of_sight(monkeypatch, caplog):
    """The Dock and the window lists show the title whether or not the window can be seen."""
    snap = today([healthy("alice", bound=True)], has_mesh=True)
    app = main.GrangeViz(Scripted(snap), live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        says(app, GONE)
        await pilot.pause()
        written = []
        monkeypatch.setattr(HeadlessDriver, "write", lambda self, data: written.append(data))
        app.source.snap = replace(snap, reachable=False, ever_reached=True, unreachable_for=1.0)
        with caplog.at_level("INFO", logger="agent_grange_viz"):
            app.tick()
        assert written == [main.title_sequence(main.window_title(0))] and "does not answer" in caplog.text


@drive
async def test_a_key_or_a_click_brings_it_back_whatever_the_window_said_last():
    """So a word of the window's that got lost cannot leave a viewer that stands still."""
    app = main.GrangeViz(Scripted(today([healthy("alice")], has_mesh=True)), live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        for back in (lambda: pilot.press("right"), lambda: pilot.click("#grid")):
            says(app, GONE)
            await pilot.pause()
            assert not app.in_sight
            await back()
            assert app.in_sight
