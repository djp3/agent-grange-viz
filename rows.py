# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""
Parts of the window that draw again only the rows that changed.

The window is drawn from scratch at every tick: that keeps it simple. Most of what comes out is
what is there already. Textual's own Static takes each update as wholly new: it styles every
row, lays the screen out again, and sends every row to the terminal, which paints them all.
That was two thirds of the work the app did. (agent-frolic has a file of this name for the same
reason; its parts have sizes of their own, and these may grow with their text.)

  Rows    text set with `update`
  Drawn   text that a function makes for the size the part has at that moment
"""
from __future__ import annotations

from itertools import zip_longest
from typing import Callable, Optional

from rich.text import Text
from textual.geometry import Region, Size
from textual.strip import Strip
from textual.visual import Visual, visualize
from textual.widget import Widget


def same(was: Optional[Text], now: Optional[Text]) -> bool:
    """Whether two rows look the same. (Rich compares the words and the styles laid on them,
    not the style the whole has.)"""
    if was is None or now is None:
        return was is now
    return was == now and was.style == now.style


class Rows(Widget, inherit_bindings=False):
    """Rows of text, set whole with `update`. Text with a row too long for the part is Textual's
    to wrap, and then its rows are not the screen's: it is drawn whole, when it changed at all."""
    DEFAULT_CSS = "Rows { height: auto; }"

    def __init__(self, **kw):
        super().__init__(**kw)
        self.text = Text()
        self.rows: list[Text] = []
        self.longest = 0                              # cells in the longest row

    def _take(self, text: Text) -> None:
        self.text, self.rows = text, list(text.split("\n", allow_blank=True))
        self.longest = max((row.cell_len for row in self.rows), default=0)

    def update(self, text: Text) -> None:
        before, longest = self.rows, self.longest
        self._take(text)
        changed = [y for y, (was, now) in enumerate(zip_longest(before, self.rows)) if not same(was, now)]
        if not changed:
            return
        room = self.content_size.width
        if len(before) != len(self.rows) or max(longest, self.longest) > room:
            self.refresh(layout=True)                 # it may have another height now
        else:
            self.refresh(*(Region(0, y, room, 1) for y in changed))

    def render(self) -> Text:
        """The whole, for Textual: for a text it has to wrap, and for copying a selection."""
        return self.text

    def render_line(self, y: int) -> Strip:
        """One row, as Textual would have drawn it in the whole."""
        room = self.content_size.width
        if self.longest > room or self.text_selection is not None:
            return super().render_line(y)
        style = self.visual_style
        if y >= len(self.rows):
            return Strip.blank(room, style.rich_style)
        drawn = Visual.to_strips(self, visualize(self, self.rows[y]), room, 1, style)
        # Each cell says where in the text it is, which is how a press of the mouse finds where
        # a selection starts. Drawn alone, every row would say it is the first.
        return drawn[0].apply_offsets(0, y) if drawn else Strip.blank(room, style.rich_style)


class Drawn(Rows):
    """Text made by `draw(width, height)`, for the size the part has: asked for anew with
    `redraw`, and by itself when the size is another than it was made for. One made when the
    window last redrew would be a resize behind."""
    DEFAULT_CSS = "Drawn { height: 1fr; }"

    def __init__(self, draw: Callable[[int, int], Text], **kw):
        super().__init__(**kw)
        self.draw = draw
        self._made_for: Optional[Size] = None

    def _make(self) -> Text:
        self._made_for = self.size
        return self.draw(self.size.width, self.size.height)

    def redraw(self) -> None:
        if self.size == self._made_for:
            self.update(self._make())
        else:
            self.refresh()                            # it is made as it is drawn (render, render_line)

    def _fit(self) -> None:
        if self.size != self._made_for:
            self._take(self._make())

    def render(self) -> Text:
        self._fit()
        return super().render()

    def render_line(self, y: int) -> Strip:
        self._fit()
        return super().render_line(y)
