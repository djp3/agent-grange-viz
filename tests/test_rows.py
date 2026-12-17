# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""The parts of the window that draw again only the rows that changed (rows.py): what they show is
what Textual would show of the whole, and they ask for no more than what changed."""
from dataclasses import replace

import pytest
from rich.text import Text
from textual.app import App
from textual.geometry import Offset
from textual.selection import Selection
from textual.widget import Widget
from textual.widgets import Static

import main
from demo import DemoSource
from rows import Drawn, Rows
from standins import Scripted, drive, healthy, not_running, today


def cells(app, box) -> list:
    """What a part of the screen shows, cell by cell: the character, its colors, what it carries
    for the pointer (the key of its tip), and where in its text it says it is. The ink of a blank
    is left out: nobody sees it."""
    out = []
    for strip in app.screen._compositor.render_strips()[box.y:box.bottom]:
        row = []
        for text, style, _ in strip.crop(box.x, box.right):
            at = style.meta.get("offset") if style else None
            ink = (style.color, style.bold, style.underline) if style else None
            row += [(ch, style and style.bgcolor, ink if ch.strip() else None, style and style.meta.get("tip"),
                     at and (at[0] + i, at[1])) for i, ch in enumerate(text)]
        out.append(row)
    return out


# ---- one part, beside Textual's own -----------------------------------------------------------------
class Pair(App):
    """The same text twice: in a Static, and in Rows."""
    CSS = """
    Screen { background: #101010; color: #eeeeee; }
    .fixed { width: 24; height: 5; padding: 1 2; background: #202020; }
    .grows { width: 24; border-bottom: solid #0053aa; }
    """

    def __init__(self, how):
        super().__init__()
        self.how = how

    def compose(self):
        yield Static(id="whole", classes=self.how)
        yield Rows(id="rows", classes=self.how)

    def both(self, text):
        self.query_one("#whole", Static).update(text)
        self.query_one("#rows", Rows).update(text)

    def shown(self, which):
        return cells(self, self.query_one(which).region)


def styled(*rows, style=""):
    return Text("\n", style=style).join(Text.assemble(*row) for row in rows)


TEXTS = [
    styled([("one", "red")], [("two ", ""), ("three", "bold #00ff00 on #333333")], [("four", "underline")]),
    styled([("one", "red")], [("two ", ""), ("tree", "bold #00ff00 on #333333")], [("four", "underline")]),
    styled([("one", "red")], [("two ", ""), ("tree", "bold #0000ff on #333333")], [("four", "underline")]),
    styled([("a row that is much longer than its part has room for", "yellow")], [], [("after a blank", "")]),
    styled([("another row, longer than its part has room for", "yellow")], [], [("after a blank", "")]),
    styled([("fewer", "")]),
    styled([("日本語 and more", "cyan")], [("🐓 a hen", "")], [("x", "")]),
    styled([("more", "")], *([(f"row {n}", "")] for n in range(6))),
    Text("──────────", style="#0053aa"),
    Text("──────────", style="#aa5300"),                              # the same words, in another style
    Text(""),
    Text("back"),
]


@pytest.mark.parametrize("how", ["fixed", "grows"])
@drive
async def test_what_is_drawn_row_by_row_is_what_the_whole_would_be(how):
    app = Pair(how)
    async with app.run_test(size=(40, 30)) as pilot:
        for i, text in enumerate(TEXTS):
            app.both(text)
            await pilot.pause()
            assert app.shown("#rows") == app.shown("#whole"), f"text {i}"
            assert app.query_one("#rows").size == app.query_one("#whole").size


@drive
async def test_only_the_rows_that_changed_are_asked_for_and_none_for_the_same_text(monkeypatch):
    app, asked, real = Pair("fixed"), [], Rows.render_line
    monkeypatch.setattr(Rows, "render_line", lambda self, y: asked.append(y) or real(self, y))
    async with app.run_test(size=(40, 30)) as pilot:
        rows = app.query_one("#rows", Rows)

        async def after(text):
            asked.clear()
            rows.update(text)
            await pilot.pause()
            return asked[:]

        assert await after(TEXTS[0]) == [0, 1, 2]
        assert await after(TEXTS[0].copy()) == []
        assert await after(TEXTS[1]) == [1]                      # other words
        assert await after(TEXTS[2]) == [1]                      # another color


@drive
async def test_text_selected_with_the_mouse_is_shown_and_can_be_copied():
    app = Pair("fixed")
    async with app.run_test(size=(40, 30)) as pilot:
        app.both(TEXTS[0])
        await pilot.pause()
        shown = {}
        for which in ("#whole", "#rows"):
            app.screen.selections = {app.query_one(which): Selection(Offset(1, 0), Offset(3, 1))}
            await pilot.pause()
            assert app.screen.get_selected_text() == "ne\ntwo"
            shown[which] = app.shown(which)
        assert shown["#rows"] == shown["#whole"]


@drive
async def test_a_part_made_for_its_size_is_made_anew_for_another_before_it_is_drawn():
    """With the text of the size before, a panel would be drawn out of shape until the next tick."""
    made = []

    class One(App):
        def compose(self):
            yield Drawn(lambda w, h: made.append((w, h)) or Text(f"{w} by {h}"), id="part")

    app = One()
    async with app.run_test(size=(40, 10)) as pilot:
        await pilot.pause()
        for size in ((40, 10), (30, 8)):
            await pilot.resize_terminal(*size)
            await pilot.pause()
            part = app.query_one("#part")
            first = "".join(cell[0] for cell in cells(app, part.region)[0])
            assert first.strip() == f"{part.size.width} by {part.size.height}" and made[-1] == tuple(part.size)


# ---- the window -------------------------------------------------------------------------------------
def whole(monkeypatch):
    """Every part draws all of itself whenever it is given anything, as Textual's own do."""
    def update(self, text):
        self._take(text)
        self.refresh(layout=True)

    def render_line(self, y):
        if isinstance(self, Drawn):
            self._fit()
        return Widget.render_line(self, y)

    monkeypatch.setattr(Rows, "update", update)
    monkeypatch.setattr(Rows, "render_line", render_line)


def moments():
    """The demo, and what it does not reach: nothing answers, an image out of date, and back."""
    now = [0.0]
    source = DemoSource(start=100.0, clock=lambda: now[0])
    for second in range(0, 240, 3):
        now[0] = float(second)
        yield source.snapshot()
    last = today([healthy("alice"), healthy("bob")], has_mesh=True)
    yield last
    for gone in (1.0, 2.0, 70.0):
        yield replace(last, reachable=False, ever_reached=True, unreachable_for=gone)
    yield last
    yield not_running([healthy("alice")])
    yield last


async def frames(size) -> list:
    """The whole screen at each moment, with keys pressed on the way and the window resized."""
    snaps, out = list(moments()), []
    keys = {10: "right", 20: "enter", 35: "right", 50: "enter", 60: "t", 81: "enter", 84: "left"}
    app = main.GrangeViz(Scripted(snaps[0]), live=False)
    async with app.run_test(size=size) as pilot:
        for i, snap in enumerate(snaps):
            app.source.snap = snap
            app.tick()
            if i in keys:
                await pilot.press(keys[i])
            if i == 70:
                await pilot.resize_terminal(size[0] - 25, size[1] - 6)
            await pilot.pause()
            out.append(cells(app, app.screen.region))
    return out


@pytest.mark.parametrize("size", [(160, 48), (110, 34)])
def test_the_window_shows_what_it_would_if_all_of_it_were_drawn_every_time(monkeypatch, size):
    drawn = drive(frames)(size)
    with monkeypatch.context() as patched:
        whole(patched)
        wanted = drive(frames)(size)
    assert len(drawn) == len(wanted) > 80
    for i, (one, other) in enumerate(zip(drawn, wanted)):
        assert one == other, f"moment {i}, rows {[y for y, (a, b) in enumerate(zip(one, other)) if a != b]}"


@drive
async def test_a_tick_at_which_nothing_moved_draws_nothing_and_lays_nothing_out(monkeypatch):
    app = main.GrangeViz(Scripted(today([healthy("alice")], has_mesh=True)), live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        asked, laid, real, real_layout = [], [], Rows.render_line, type(app.screen)._refresh_layout
        monkeypatch.setattr(Rows, "render_line", lambda self, y: asked.append((self.id, y)) or real(self, y))
        monkeypatch.setattr(type(app.screen), "_refresh_layout",
                            lambda self, *a, **k: laid.append(1) or real_layout(self, *a, **k))
        for _ in range(3):
            app.tick()
            await pilot.pause()
        assert asked == [] and laid == []
