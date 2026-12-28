# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""
agent-grange-viz: watch agent-grange's communication plane, and see where it breaks.

One window, read top to bottom:

- The top line: this Mac's grange (id, tailnet address, group, cursor), and how
  many granges were found and are live. In the demo, where the demo is in its loop.
- Two panels. Left, liveness: how long ago each grange was last heard from, as a dot on a
  0–60 s axis against the expiry wall. Right, tailnet: direct vs DERP, round trips, path
  changes, tailscaled's health.
- The Stack (stack.py): a column for every grange, a row for every layer, a verdict under each
  column. Hovering any cell gives its mark, what the mark says and the exact numbers.
- The agents (agentrow.py), in a strip under the Stack: a cell for every lead agent of the
  group shown, with how many agents it lists and what state they are in, and before them a cell
  for all of them together.
- The diagnosis: every column that breaks or degrades, in plain words.
- The lead agents (news.py): who speaks for agents in the group shown, how each one's
  statement stands, and what the statements said as they reached this grange. An agent
  started or ended, one began waiting, went busy or went idle, a lead agent came onto the
  board or went off it.
- The raw gossip pane (raw.py), which enter opens beside the diagnosis: what your grange holds
  of the lead agent picked, as the gossip message it would send, in JSON.

It reads the grange's API and nothing else, as a grange of agent-grange 1.5.0 serves it, on
127.0.0.1 or at the address the settings give (settingsscreen.py, which s opens): GET /health, /v1/agents and /version, GET /v1/mesh and GET /v1/tailnet, and GET
/v1/mesh/gossip while the raw gossip pane is open. The sidecar is known through the grange
alone; nothing is asked of Docker. It never writes: its one POST asks the grange for a ping.
Every call goes over an encrypted connection, to the grange whose fingerprint a person confirmed
in the settings (grange_tls.py), and is signed, as such a grange asks, with the read-only agent's key the settings name
(signing.py), and with no key that can write; a grange that turns the calls away is said so,
with its reason.
It shows no pull request: those are agent-frolic's. Agents appear in two places, by name and
state: under the lead agents, as GET /v1/agents serves them, and in the statement in the raw
gossip pane. The strip under the Stack counts them and names none. The log never names one.

    python main.py                 the grange on 127.0.0.1:7788, or where the settings say
    python main.py --port 17981    another port
    AGENT_GRANGE_VIZ_GRANGE=192.168.1.20:7788 python main.py    another grange, for this run
    python main.py --demo          a made-up team on a four-minute loop, every row filled

Keys: ← → pick a column, shift+← → (or the wheel) scroll the columns, ↑ ↓ pick a lead agent
(the wheel over the agents' strip scrolls its cells), enter open / close the raw gossip pane,
page up / down (or the wheel over it) scroll it, g the
next group when the grange carries more than one, t order by role or by address, s the
settings, q quit. In the demo also: space pause, e next scripted moment, + / - speed.

The terminal's title (the Mac app's title bar) reads 🐓 agent-grange-viz and the version, then
one 📡 for each teammate's grange that is bound and still heard from, up to ten.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Callable, Optional

from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll

import agentrow
import desktop
import hints
import news
import raw
import stack
from address import PORT_WORDS, is_here, port_of
from apppaths import APP_NAME, LOG_NAME, app_version, log_dir
from fmt import age, one_line
from model import DEFAULT_PORT, Snapshot
from panels import Panel, liveness, tailnet
from rows import Rows
from theme import CRIT, DIVIDER, INK, INK2, MUTED, PLANE, RAISED, SURFACE, WAITING


log = logging.getLogger("agent_grange_viz")
# The terminal's title: the Mac app shows it in its title bar (and so in the Dock, Mission
# Control and the window switcher), iTerm2 in its tab. After the rooster, the name and the
# version, a radar dish for each teammate's grange that is bound: how many this one reaches.
VERSION = app_version()
WINDOW_TITLE = f"🐓 {APP_NAME} v{VERSION}" if VERSION else f"🐓 {APP_NAME}"
DISH = "📡"
MAX_DISHES = 10                          # a team past this many reads as this many
TICK_S = 0.5                             # how often the window is drawn. A key or the wheel draws it at once
RAW_WIDTH = 58                           # the raw gossip pane, its padding and its scrollbar included
# What the app's own window presses when it goes out of everyone's sight (minimized, wholly behind
# others, on another desktop, on a screen that is off) and when it comes back: macos/Sources' tellSight,
# linux/host.py's tell_sight. Keys, since keys are what a terminal can send a program, and these two
# because no keyboard has them. A terminal that is not ours says nothing, and the window is always drawn.
OUT_OF_SIGHT, IN_SIGHT = "f34", "f35"


def title_sequence(title: str) -> str:
    """OSC 0 sets the terminal's window title; Textual never sets one itself. An empty
    title hands the choice back to the terminal.

    The terminal ends the sequence at the first BEL or ESC, and prints what follows into the
    screen. So no control character goes inside it, whatever the version file or the
    environment held: a line break is written as a space, and the rest are left out
    (fmt.one_line, which the names of other people's agents go through too)."""
    return f"\x1b]0;{one_line(title)}\x07"


def clear_title_left_behind(app, out) -> None:
    """After the app has ended: if it did not get to clear its title (it raised, and Textual
    ends such an app without going through exit), clear it now, so a terminal's tab does not
    go on showing dishes for a viewer that is gone. The Mac app takes its own title back
    whenever the viewer ends; this is for a viewer run in a terminal."""
    if not app.title_shown:
        return
    try:
        out.write(title_sequence(""))
        out.flush()
    except Exception:                    # no terminal there to tell
        pass
    app.title_shown = ""


def window_title(bound: int) -> str:
    return f"{WINDOW_TITLE} {DISH * min(bound, MAX_DISHES)}" if bound > 0 else WINDOW_TITLE


def bound_nodes(snap: Snapshot) -> int:
    """How many teammates' granges this one reaches: those that are bound (an exchange has
    named who answers at their address, R6.19) and whose report is still held. A binding is
    never cleared, so by itself it outlives the grange it named; the report is what expires
    when a teammate goes away. Only GET /v1/mesh says either, so where a grange has not
    answered it nothing is known to be reached. While nothing answers on
    the local port, nothing is known to be bound; and while this grange's image is out of
    date it answers 503 to everything and has stopped gossiping (R5.16), so it reaches nobody
    whatever the last picture said.

    Granges are counted, not columns: a teammate is one grange however many devices carry
    its name or addresses are bound to its id (a sidecar registered again beside its old
    self), so the count is of distinct names."""
    if not snap.reachable or snap.me.image_stale:
        return 0
    return len({p.name for p in snap.peers if p.bound and p.report is not None})


class GridView(Rows):
    """The grid. Whatever the pointer rests on says what it is, as a tooltip; the wheel and
    the trackpad scroll the columns."""

    def __init__(self, tip_for, on_scroll, **kw):
        super().__init__(**kw)
        self.tip_for = tip_for
        self.on_scroll = on_scroll
        self._tip: Optional[str] = None

    def on_mouse_move(self, event: events.MouseMove) -> None:
        tip = event.style.meta.get("tip")
        if tip != self._tip:
            self._tip = tip
            self.tooltip = self.tip_for(tip) if tip else None

    def on_leave(self, event: events.Leave) -> None:
        self._tip = None
        self.tooltip = None

    def _scroll(self, event, d: int) -> None:
        event.stop()
        self.on_scroll(d)

    def on_mouse_scroll_down(self, event: events.MouseScrollDown) -> None:
        self._scroll(event, 1)

    def on_mouse_scroll_up(self, event: events.MouseScrollUp) -> None:
        self._scroll(event, -1)

    def on_mouse_scroll_right(self, event: events.MouseScrollRight) -> None:
        self._scroll(event, 1)

    def on_mouse_scroll_left(self, event: events.MouseScrollLeft) -> None:
        self._scroll(event, -1)


class Pane(VerticalScroll, can_focus=False):
    """The raw gossip pane: it scrolls, by the wheel over it and by the app's own keys. It never
    has the focus, so no key is its own and the arrows go on picking columns."""


class GrangeViz(App):
    TITLE = "agent-grange-viz"
    CSS = f"""
    Screen {{ background: {PLANE}; color: {INK}; }}
    #head {{ height: 2; padding: 0 1; border-bottom: solid {DIVIDER}; }}
    #panels {{ height: {stack.PANEL_H}; border-bottom: double {DIVIDER}; }}
    #liveness {{ width: 1fr; padding: 0 1; border-right: solid {DIVIDER}; }}
    #tailnet {{ width: 1fr; padding: 0 1; }}
    #grid {{ height: auto; }}
    #agents {{ height: auto; }}
    Tooltip {{ max-width: 64; background: {RAISED}; color: {INK2}; border: round {DIVIDER}; padding: 0 1; }}
    #bottom {{ height: 1fr; border-top: solid {DIVIDER}; }}
    #left {{ width: 1fr; }}
    #diag {{ width: 1fr; height: auto; padding: 0 1; }}
    #news {{ width: 1fr; height: 1fr; padding: 0 1; margin-top: 1; }}
    #detail {{ width: {RAW_WIDTH}; padding: 0 1; background: {SURFACE}; display: none; scrollbar-size-vertical: 1;
               scrollbar-background: {SURFACE}; scrollbar-color: {DIVIDER}; }}
    #foot {{ height: 1; padding: 0 1; background: {RAISED}; text-wrap: nowrap; text-overflow: ellipsis; }}
    """
    BINDINGS = [("left", "step(-1)", "column"), ("right", "step(1)", "column"),
                ("shift+left", "scroll_cols(-1)", "scroll"), ("shift+right", "scroll_cols(1)", "scroll"),
                ("up", "lead(-1)", "lead agent"), ("down", "lead(1)", "lead agent"),
                ("enter", "detail", "raw gossip"), ("shift+up", "raw(-1)", "scroll"), ("shift+down", "raw(1)", "scroll"),
                ("pageup", "raw_page(-1)", "scroll"), ("pagedown", "raw_page(1)", "scroll"),
                ("g", "group", "next group"), ("t", "order", "order"), ("s", "settings", "settings"),
                ("space", "pause", "pause"),
                ("e", "next", "next moment"), ("plus,equals_sign", "speed(4)", "faster"),
                ("minus", "speed(1)", "slower"), ("q", "quit", "quit")]
    # What those keys do, leaving apart: none of it is done while the settings lie over the window.
    ITS_OWN = frozenset(action.partition("(")[0] for _key, action, _does in BINDINGS) - {"quit"}

    def __init__(self, source, live: bool = True, connect: Optional[Callable] = None, signer=None):
        super().__init__()
        self.source = source
        self.live = live                              # False: one frame, nothing moves (headless shots, tests)
        self.signer = signer                          # what signs the calls of every source this window
                                                      # reads with (signing.Signer); None: nothing does
        self.connect = connect                        # (address, port) -> a source that reads the grange there;
                                                      # None: this window reads the source it was given, and no other
        self.snap: Snapshot = source.snapshot()
        self.shown: Snapshot = self.snap              # the last one the grange answered for: what is drawn
        self.answered = False                         # whether there is such a one
        self.columns: list = []
        self.view = stack.View()
        self.group: Optional[str] = None              # the group last chosen with g; None: none was
        self.lead: Optional[str] = None               # the lead agent picked, by id
        self.strip = agentrow.View()                  # where the agents' strip is scrolled to
        self.show_detail = False                      # whether the raw gossip pane is open
        self.raw_of: Optional[str] = None             # the lead agent whose message it last drew
        self.title_shown: Optional[str] = None       # the terminal title last written
        self.leaving = False
        self.in_sight = True                         # whether anyone can see the window, as far as it has said

    def compose(self) -> ComposeResult:
        yield Rows(id="head")
        with Horizontal(id="panels"):
            yield Panel(lambda w, h: self.panel(liveness, "liveness", w, h), id="liveness")
            yield Panel(lambda w, h: self.panel(tailnet, "tailnet", w, h), id="tailnet")
        yield GridView(lambda key: stack.tip_for(self.shown, self.columns, key), self.action_scroll_cols, id="grid")
        yield GridView(lambda key: agentrow.tip_for(self.shown, key), self.action_scroll_leads, id="agents")
        with Horizontal(id="bottom"):
            with Vertical(id="left"):                 # the diagnosis takes the rows it needs, the news the rest
                yield Rows(id="diag")
                yield Panel(self.lead_agents, id="news")
            with Pane(id="detail"):
                yield Rows(id="raw")
        yield hints.Bar(lambda w: hints.foot(self.view.by_address, self.snap.demo, w, self.show_detail,
                                             len(self.shown.me.groups) > 1), id="foot")

    def on_mount(self) -> None:
        if self.live:
            loop = asyncio.get_running_loop()
            for sig in desktop.current().quit_signals():    # the app's window stops the viewer this way: leave cleanly
                try:
                    loop.add_signal_handler(sig, self.exit)
                except (NotImplementedError, RuntimeError, ValueError):
                    pass
            self.source.start()
            self.set_interval(TICK_S, self.tick)
            log.info("started: %s", "the demo" if self.snap.demo else f"the grange on {self.snap.where}")
        self.redraw()

    def on_unmount(self) -> None:
        if self.live:
            self.source.stop()

    def _handle_exception(self, error: Exception) -> None:
        """Textual prints the traceback on the terminal as the app ends, and nowhere else: the
        log the Mac app points at would say only that it exited. Put it there first."""
        log.error("%s crashed", APP_NAME, exc_info=error)
        super()._handle_exception(error)

    def set_window_title(self, title: str) -> None:
        """Write the terminal's title when it has changed (the redraw runs at every tick, and an
        escape each time would be wasted). Once the app is quitting it is left cleared."""
        driver = self._driver
        if driver is None or self.leaving or title == self.title_shown:
            return
        try:
            driver.write(title_sequence(title))
            self.title_shown = title
        except Exception:                 # headless, or already out of application mode
            log.debug("window title not set", exc_info=True)

    def exit(self, *args, **kwargs) -> None:
        self.set_window_title("")         # the Mac app goes back to its own title, iTerm2's tab to its
        self.leaving = True
        super().exit(*args, **kwargs)

    def on_resize(self) -> None:
        self.redraw()

    def tick(self) -> None:
        before, self.snap = self.snap, self.source.snapshot()
        self.note_changes(before, self.snap)
        self.redraw()

    @staticmethod
    def note_changes(before: Snapshot, now: Snapshot) -> None:
        """The log gets what changed about reaching the grange and its sidecar, never who is on
        the board, nor any agent or lead agent."""
        if now.demo:
            return
        said, says = (snap.refusal.reason if snap.refusal is not None else None for snap in (before, now))
        kept, keeps = ((snap.unsent.kind, snap.unsent.shown) if snap.unsent is not None else None
                       for snap in (before, now))
        if (before.reachable != now.reachable or before.ever_reached != now.ever_reached or said != says
                or kept != keeps):
            # A fingerprint is no secret (agent-grange R5.51), and the log is where to find when it changed
            log.info("the grange on %s %s", now.where, "answers" if now.reachable else
                     f"turns the viewer's calls away ({says})" if says else
                     f"is sent nothing ({keeps[0]}{': it shows ' + keeps[1] if keeps[1] else ''})" if keeps else
                     "does not answer")
        if before.sidecar.state != now.sidecar.state:
            log.info("sidecar: %s (was %s)%s", now.sidecar.state, before.sidecar.state,
                     f": {', '.join(now.sidecar.health)}" if now.sidecar.health else "")
        if (before.has_mesh, before.mesh_unread) != (now.has_mesh, now.mesh_unread) and not now.refusing:
            log.info("GET /v1/mesh %s", "answers: gossip and reports are live" if now.has_mesh else
                     "answers in a shape this viewer does not read" if now.mesh_unread else "has not answered")
        if before.has_tailnet != now.has_tailnet and not now.refusing:
            log.info("GET /v1/tailnet %s", "answers: the sidecar and its devices are live" if now.has_tailnet else
                     "has not answered")
        if before.me.image_stale != now.me.image_stale:
            log.info("the grange's image is %s", "out of date (503)" if now.me.image_stale else "current again")
        if before.note != now.note and now.note:
            log.info("%s", now.note)

    async def on_event(self, event: events.Event) -> None:
        """The window's word on whether it can be seen stops here: to Textual it would be a key
        the user pressed. Anything else typed or clicked comes from someone who sees the window,
        whatever it said last."""
        if isinstance(event, events.Key) and event.key in (OUT_OF_SIGHT, IN_SIGHT):
            self.see(event.key == IN_SIGHT)
            return
        if isinstance(event, (events.Key, events.MouseDown)):
            self.see(True)
        await super().on_event(event)

    def see(self, in_sight: bool) -> None:
        """The window can be seen, or no longer can. Out of sight nothing is drawn, which is
        nearly all the work the app does; the grange is read as ever, so what went on meanwhile
        is there when the window comes back, and it is drawn at once."""
        if in_sight != self.in_sight:
            self.in_sight = in_sight
            if in_sight:
                self.redraw()

    # ---------------------------------------------------------------- the settings, and another grange
    @property
    def over(self) -> bool:
        """Whether a screen lies over the window (the settings). Nothing of the window is drawn
        meanwhile, and its keys are not its own."""
        return len(self.screen_stack) > 1

    def check_action(self, action: str, parameters: tuple) -> Optional[bool]:
        """The window's keys do nothing while the settings are over it: a t or a space typed
        there, outside a field, orders no columns and pauses no demo that nobody can see."""
        return not (self.over and action in self.ITS_OWN)

    def action_settings(self) -> None:
        """Open the settings: which grange is read."""
        import settings as settings_module
        from settingsscreen import SettingsScreen
        self.push_screen(SettingsScreen(settings_module.load(), lambda: self.snap, self.read_grange,
                                        reads=self.reads, signer=self.signer, hold=self.hold_grange),
                         callback=lambda _: self.redraw())

    def hold_grange(self, held: str) -> None:
        """Hold the grange that is read to another fingerprint from now on: the one a person has
        just confirmed in the settings, or none once the one confirmed was forgotten there. A
        source that reads no grange has nothing to hold."""
        hold = getattr(self.source, "hold", None)
        if hold is not None:
            hold(held)

    @property
    def reads(self) -> bool:
        """Whether this window can go over to another grange. One that was given no way to
        another cannot, and nor can one that shows the demo, whatever it was given: the demo
        reads no grange, and is not left for one because a setting was typed."""
        return self.connect is not None and not self.snap.demo

    def read_grange(self, host: str, port: int) -> None:
        """Read the grange at this address and port from now on. The source that read the last
        one is stopped, and nothing it said is kept: another grange has another board, another
        list of granges and other groups, and the window starts over as it does when it opens."""
        if not self.reads or (host, port) == (self.snap.host, self.snap.port):
            return
        before, self.source = self.source, self.connect(host, port)
        if self.live:
            before.stop()
            self.source.start()
        self.snap = self.source.snapshot()
        self.shown, self.answered, self.columns = self.snap, False, []
        self.view, self.strip = stack.View(by_address=self.view.by_address), agentrow.View()
        self.group = self.lead = self.raw_of = None
        log.info("reading the grange on %s", self.snap.where)
        self.redraw()

    # ---------------------------------------------------------------- actions
    def action_step(self, d: int) -> None:
        keys = [c.key for c in self.columns]
        if not keys:
            return
        i = keys.index(self.view.sel_key) if self.view.sel_key in keys else 0
        self.view.sel_key = keys[(i + d) % len(keys)]
        self.view.follow = True
        self.redraw()

    def action_scroll_cols(self, d: int) -> None:
        """Scroll the columns without moving the selection (shift+arrows, the wheel, the trackpad)."""
        self.view.view_start += d
        self.redraw()

    def action_lead(self, d: int) -> None:
        """Pick the next lead agent, or the one before: the one whose gossip the raw pane shows."""
        names = [lead.name for lead in self.shown.leads]
        if not names:
            return
        i = names.index(self.lead) if self.lead in names else 0
        self.lead = names[(i + d) % len(names)] if self.lead in names else names[0]
        self.strip.follow = True
        self.redraw()

    def action_scroll_leads(self, d: int) -> None:
        """Scroll the cells of the agents' strip without picking another lead agent (the wheel,
        the trackpad)."""
        self.strip.start += d
        self.redraw()

    def action_group(self) -> None:
        """Show the next of the groups the grange carries. With one there is nothing to step to."""
        groups = list(self.shown.me.groups)
        if len(groups) < 2:
            return
        # from the one last chosen: the picture goes over to it once its mesh is read, a moment after the key
        at = self.group if self.group in groups else self.shown.me.group
        self.group = groups[(groups.index(at) + 1 if at in groups else 0) % len(groups)]
        self.source.choose(self.group)
        self.tick()

    def action_detail(self) -> None:
        """Open or close the raw gossip pane. The source is told whom to watch as the window is
        drawn, so a closed pane has nobody asked about."""
        self.show_detail = not self.show_detail
        self.query_one("#detail").display = self.show_detail
        self.redraw()

    def action_raw(self, rows: int) -> None:
        if self.show_detail:
            self.query_one("#detail").scroll_relative(y=rows, animate=False)

    def action_raw_page(self, pages: int) -> None:
        if self.show_detail:
            pane = self.query_one("#detail")
            pane.scroll_relative(y=pages * max(1, pane.size.height - 1), animate=False)

    def action_order(self) -> None:
        self.view.by_address = not self.view.by_address
        self.view.follow = True
        self.redraw()

    def action_pause(self) -> None:
        if self.snap.demo:
            self.source.paused = not self.source.paused
            self.redraw()

    def action_next(self) -> None:
        if self.snap.demo:
            self.source.next_moment()
            self.tick()

    def action_speed(self, s: int) -> None:
        if self.snap.demo:
            self.source.speed = s
            self.redraw()

    # ---------------------------------------------------------------- drawing
    def redraw(self) -> None:
        width, height = self.size.width or 150, self.size.height or 46
        snap = self.snap
        self.set_window_title(window_title(bound_nodes(snap)))
        down = not snap.reachable
        if not down:
            self.shown, self.answered = snap, True
        elif snap.refusal is not None and self.answered and self.shown.refusing:
            # The last it said was 503, and it turns a call away only once its image is current: it
            # is not stopped any more, and what it said before the 503 went when that came
            self.shown, self.answered, self.columns = snap, False, []
        if not self.in_sight or self.over:            # the Dock and the window lists still show the title; and
            return                                    # what the grange says is kept, should it be gone by then
        dim = 0.35 if down and (self.columns or snap.peers) else 1.0
        for wid in ("#liveness", "#tailnet", "#grid", "#agents", "#news"):
            w = self.query_one(wid)
            if w.styles.text_opacity != dim:
                w.styles.text_opacity = dim
        if not self.answered and snap.peers:          # started while it was down: the source's last picture
            self.shown, self.answered = snap, True
        if self.answered:                             # nothing to read keeps the last picture, dimmed
            self.columns = stack.build(self.shown, self.view.by_address)
        if self.view.sel_key not in {c.key for c in self.columns}:
            self.view.sel_key = "me"
        names = [lead.name for lead in self.shown.leads]
        if self.lead not in names:                    # the one picked is gone, or none was: the first there is.
            self.lead = names[0] if names else None   # Before anything is drawn: the pane marks it, the strip
            self.strip.follow = True                  # lights it, and the raw pane shows its message
        band, lines, gap = stack.fit_height(height)
        panels = self.query_one("#panels")
        if panels.styles.height is None or panels.styles.height.value != band:
            panels.styles.height = band
        for p in self.query(Panel):
            p.redraw()
        diag_width = width - 2 - (RAW_WIDTH + 2 if self.show_detail else 0)
        self.query_one("#head", Rows).update(self.head(width))
        if self.columns:
            self.query_one("#grid", Rows).update(stack.grid(self.columns, width, lines, gap, self.view))
        else:
            self.query_one("#grid", Rows).update(self.waiting())
        self.query_one("#diag", Rows).update(stack.sent_nothing(snap, diag_width, bool(self.columns))
                                               if snap.unsent is not None else
                                               stack.turned_away(snap, diag_width, bool(self.columns))
                                               if snap.refusal is not None else
                                               stack.unreachable(snap, diag_width) if down else
                                               stack.not_running(snap, diag_width) if snap.refusing else
                                               stack.diagnosis(self.columns, snap, diag_width))
        sel = next((c for c in self.columns if c.key == self.view.sel_key), None)
        strip = self.query_one("#agents", Rows)
        if strip.display != bool(self.columns):       # under a grid only: it has no place of its own before one
            strip.display = bool(self.columns)
        if self.columns:
            strip.update(agentrow.draw(self.shown, self.lead, width, self.strip))
        self.source.watch(raw.wanted(self.shown, self.lead) if self.show_detail else None)
        if self.show_detail:
            pane = self.query_one("#detail")
            if self.lead != self.raw_of:              # another lead agent: its message from the top
                self.raw_of = self.lead
                pane.scroll_home(animate=False)
            room = pane.scrollable_content_region.width or RAW_WIDTH - 3     # not laid out yet: as it will be
            grange = None if sel is None else self.shown.me.gid if sel.key == "me" else sel.name if sel.bound else None
            self.query_one("#raw", Rows).update(raw.draw(snap, self.lead, grange, room))
        pane = self.query_one("#news")
        if (pane.tooltip is None) == bool(self.columns):     # it has a tip for as long as it has anything to show
            pane.tooltip = news.tip(snap.demo) if self.columns else None
        self.query_one("#foot", hints.Bar).redraw()

    def head(self, width: int) -> Text:
        snap, me = self.snap, self.shown.me
        t = Text()
        t.append("agent-grange-viz", style=f"bold {INK}")
        t.append("   ", style=MUTED)
        if snap.demo:
            t.append("demo", style=f"bold {INK2}")
            t.append("   ", style=MUTED)
        right = Text()
        if snap.unsent is not None:                   # something answers there, and is sent nothing
            t.append("✗ ", style=CRIT)
            t.append(f"nothing is sent to the grange on {snap.where}", style=f"bold {INK}")
            t.append(f" · {stack.unsent_words(snap)[0]} · settings: s", style=INK2)
        elif snap.refusal is not None:                # it answers, to turn the viewer's calls away
            t.append("✗ ", style=CRIT)
            t.append(f"the grange on {snap.where} turns the viewer's calls away", style=f"bold {INK}")
            t.append(f" · {stack.refusal_words(snap)[0]} · settings: s", style=INK2)
        elif not snap.reachable:
            gone = age(snap.unreachable_for) if snap.unreachable_for is not None else "a while"
            t.append("✗ ", style=CRIT)
            if snap.ever_reached:
                t.append(f"nothing answers on {snap.where} for {gone}", style=f"bold {INK}")
                # Nothing is shown of one whose last picture the window let go (redraw): it was read
                # once, and what it said then was that its image was out of date
                t.append((" · connection refused" if is_here(snap.host) else "") +
                         (f" · showing what the grange said {gone} ago" if self.columns else ""), style=INK2)
            else:
                t.append(f"nothing answers on {snap.where}", style=f"bold {INK}")
                t.append(" · is the grange running?", style=INK2)
        elif snap.refusing:                           # it answers, and only to say no
            since = f" for {age(snap.me.stale_for)}" if snap.me.stale_for is not None else ""
            t.append("✗ ", style=CRIT)
            t.append(f"the grange on {snap.where} is not running", style=f"bold {INK}")
            t.append(f" · image out of date · make update · 503 to every request{since}", style=INK2)
        else:
            t.append(me.gid or "?", style=f"bold {INK}")
            several = f" ({me.groups.index(me.group) + 1} of {len(me.groups)})" if len(me.groups) > 1 and \
                me.group in me.groups else ""
            bits = ([f" @ {me.address}"] if me.address else []) + \
                   [x for x in (f"group {me.group}{several}" if me.group else "", f"cursor {me.cursor}") if x]
            t.append((bits[0] if me.address else "") + "".join(f" · {b}" for b in bits[1 if me.address else 0:]), style=INK2)
            if width >= 140:
                found = me.peers_discovered if me.peers_discovered is not None else len(self.shown.peers)
                right.append(f"{found} found" + (f" · {me.peers_live} live" if me.peers_live is not None else ""), style=MUTED)
                silent = [route for route, has in (("/v1/mesh", snap.has_mesh or snap.mesh_unread),
                                                   ("/v1/tailnet", snap.has_tailnet)) if not has and not snap.demo]
                if silent:
                    right.append(f" · {', '.join(silent)}: no answer", style=MUTED)
                if snap.mesh_unread and not snap.has_mesh and not snap.demo:     # it answered, and is not read
                    right.append(" · /v1/mesh: another shape", style=MUTED)
        if snap.demo:                                 # where the demo is in its loop, and how fast it runs
            right.append(("   " if right.cell_len else "") + snap.loop, style=INK2)
            paused = getattr(self.source, "paused", False)
            right.append("  ❚❚" if paused else f"  ▶ {getattr(self.source, 'speed', 1)}×", style=WAITING if paused else MUTED)
        if not right.cell_len:                        # nothing for the right-hand end: the line is all the left's
            t.truncate(max(0, width - 2), overflow="ellipsis")
            return t
        pad = max(1, width - 2 - t.cell_len - right.cell_len)
        if pad == 1 and t.cell_len + right.cell_len + 3 > width:
            t.truncate(max(0, width - 3 - right.cell_len), overflow="ellipsis")
            pad = max(1, width - 2 - t.cell_len - right.cell_len)
        t.append(" " * pad)
        t.append_text(right)
        return t

    def panel(self, draw, title: str, w: int, h: int) -> list:
        """A panel, or only its name until the grange has answered once."""
        if not self.columns:
            return [Text(title, style=f"bold {MUTED}"), Text("  nothing to show yet", style=MUTED)]
        return draw(self.shown, w, h)

    def lead_agents(self, w: int, h: int) -> list:
        """The lead agents for the pane's size. Nothing while there is no column to draw; with
        columns from the tailnet alone, before the grange has answered once, news.draw says
        that they are not known."""
        if not self.columns:
            return []
        return news.draw(self.shown, self.lead, w, h)

    def waiting(self) -> Text:
        """The grid's place before the grange has ever answered."""
        t = Text("\n")
        if self.snap.unsent is not None:              # something answers there: the diagnosis says what was seen
            t.append(f"   something answers on {self.snap.where}, and the viewer sends it nothing\n",
                     style=f"bold {INK2}")
            t.append(f"   {stack.unsent_words(self.snap)[0]}\n", style=MUTED)
            t.append("   its fingerprint, and the key the viewer signs with: s opens the settings · "
                     "a made-up team: --demo\n", style=MUTED)
            return t
        if self.snap.refusal is not None:             # it is up, and answers: the diagnosis says why not this
            t.append(f"   the grange on {self.snap.where} answers, and turns the viewer's calls away\n",
                     style=f"bold {INK2}")
            t.append("   it is read once the viewer signs its calls with a read-only agent's key\n", style=MUTED)
            t.append("   the key file and its passphrase: s opens the settings · a made-up team: --demo\n", style=MUTED)
            return t
        t.append(f"   waiting for the grange on {self.snap.where}\n", style=f"bold {INK2}")
        t.append("   it answers GET /health there once it is up: cd docker && make up, in agent-grange\n", style=MUTED)
        t.append("   another address or port: s opens the settings · a made-up team: --demo\n", style=MUTED)
        return t


# ---- starting ------------------------------------------------------------------------------------------
def make_source(args, signer=None):
    """The demo's simulation, or the real grange, its calls signed by `signer`."""
    if args.demo:
        from demo import DemoSource
        return DemoSource(start=args.at if args.at is not None else 100.0)
    import settings as settings_module
    host, port = settings_module.grange(settings_module.load())
    return live_source(host, args.port or port, signer)


def live_source(host: str, port: int, signer=None):
    """The real grange at an address and a port, held to the fingerprint the settings keep
    for that address: what a person confirmed there, and with none nothing is sent to it.
    `signer` signs every call (signing.Signer); with none no call is made."""
    import settings as settings_module
    from live import LiveSource
    return LiveSource(port=port, host=host, signer=signer, held=settings_module.held(settings_module.load(), host, port))


def the_signer():
    """What signs this viewer's calls, for as long as it runs: the key in the file the
    settings name, which is not opened here. The source that reads the grange opens it before
    its first call, and the settings screen when another file is named."""
    import settings as settings_module
    import signing
    return signing.Signer(settings_module.load().grange_key_file)


def a_port(given: str) -> int:
    """What --port was given, when it is a port. When it is not, the viewer does not start, and
    says what a port is: the settings and the environment are held to the same."""
    port = port_of(given)
    if port is None:
        raise argparse.ArgumentTypeError(f"not a port: {PORT_WORDS} is one")
    return port


def parse(argv) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="agent-grange-viz", description="Watch agent-grange's communication plane.")
    ap.add_argument("--version", action="store_true", help="print the version and exit")
    ap.add_argument("--selfcheck", action="store_true", help="check that this copy of the app is whole, and exit")
    ap.add_argument("--demo", action="store_true", help="a made-up team on a four-minute loop; nothing real is read")
    ap.add_argument("--port", type=a_port, default=None, help=f"the grange's port (default {DEFAULT_PORT}, or the settings)")
    ap.add_argument("--shot", metavar="FILE.svg", help="draw one frame headless, write it, and exit")
    ap.add_argument("--at", type=float, default=None, help="with --demo: seconds into the scenario to start at")
    ap.add_argument("--size", default="150x46", help="with --shot: columns x rows")
    return ap.parse_args(argv)


def shoot(source, path: str, size: str, settle: float) -> None:
    w, h = (int(x) for x in size.split("x"))

    async def go():
        app = GrangeViz(source, live=False)
        async with app.run_test(size=(w, h)) as pilot:
            if settle:                                # the real grange: give the readers a moment
                source.start()
                await asyncio.sleep(settle)
                app.tick()
                source.stop()
            await pilot.pause(0.3)
            svg = app.export_screenshot()
        with open(path, "w") as f:
            f.write(svg)

    asyncio.run(go())
    print(path)


SETTINGS_FIELDS = ["grange-host", "grange-port", "grange-key", "grange-passphrase"]     # what the settings
                                         # screen asks, in its order: the self-check holds a build to them
LOG_BYTES = 2_000_000                    # the log starts afresh past this size,
LOG_KEPT = 3                             # and this many before it are kept beside it


def start_log(folder: Path) -> logging.Handler:
    """The log, agent-grange-viz.log in `folder`: what changed about reaching the grange and
    its sidecar, and why anything failed. Past LOG_BYTES it starts afresh, with the LOG_KEPT
    before it kept, so a viewer left open for months does not fill the disk."""
    folder.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(folder / LOG_NAME, maxBytes=LOG_BYTES, backupCount=LOG_KEPT, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    return handler


def selfcheck() -> int:
    """For the build (scripts/build_app.sh): prove this copy of the app is whole, and say so.

    It loads every part a packaged copy could be missing, the live readers included, signs
    once with the library the viewer signs with, makes one encrypted connection as to a grange,
    to itself, and draws the demo without a screen, then the settings over it: they are loaded
    only when s is pressed, so nothing else here would miss them. It reads no grange. Returns 0
    when a signature made here checked, the connection was made, the Stack drew with its rows
    and a verdict for every column, and the settings with their fields."""
    import grangeapi  # noqa: F401  only that they load
    import live       # noqa: F401
    import grange_tls  # and with it pyOpenSSL, over an OpenSSL that must have a grange's key exchange and its kind of key
    import signkey    # and with it the cryptography library, which a build must not leave out or have without ML-DSA-44
    from demo import DemoSource
    from settingsscreen import SettingsScreen

    async def look() -> str:
        app = GrangeViz(DemoSource(start=165.0), live=False)
        async with app.run_test(size=(150, 46)) as pilot:
            await pilot.pause()
            if not app.columns or any(len(c.cells) != len(stack.LAYERS) for c in app.columns):
                return "the Stack has no columns"
            shown = "\n".join(strip.text for strip in app.screen._compositor.render_strips())
            missing = [word for word in ("headscale", "tailnet", "gossip", "report", "verdict", agentrow.SOURCE,
                                         "diagnosis", "lead agents")
                       if word not in shown]
            if missing:
                return f"not drawn: {', '.join(missing)}"
            await pilot.press("s")
            await pilot.pause()
            fields = [box.id for box in app.screen.query("Input")] if isinstance(app.screen, SettingsScreen) else None
            return "" if fields == SETTINGS_FIELDS else "the settings did not open with their fields"

    trouble = signkey.cannot_sign() or grange_tls.cannot_connect() or asyncio.run(look())
    print(f"{APP_NAME} {app_version() or '(no version)'}: "
          + (f"self-check FAILED: {trouble}" if trouble else "self-check passed"))
    return 1 if trouble else 0


def main(argv=None) -> int:
    """Run the viewer. `--version` prints the version and `--selfcheck` checks a packaged copy;
    both return without starting it. The return value is the exit code: not zero after a
    crash, so the Mac app knows to say so instead of closing."""
    args = parse(sys.argv[1:] if argv is None else argv)
    if args.version:
        print(app_version() or "(no version)")
        return 0
    if args.selfcheck:
        return selfcheck()
    signer = the_signer()
    source = make_source(args, signer)
    if args.shot:
        shoot(source, args.shot, args.size, settle=0.0 if args.demo else 4.0)
        return 0
    start_log(log_dir())
    app = GrangeViz(source, connect=lambda host, port: live_source(host, port, signer), signer=signer)
    try:
        app.run()
        return app.return_code or 0
    except Exception:                    # trouble outside Textual's own handling: starting, the terminal
        log.exception("%s crashed", APP_NAME)
        raise
    finally:
        clear_title_left_behind(app, sys.__stdout__)
        log.info("exiting (return code %s)", app.return_code)
        logging.shutdown()


if __name__ == "__main__":
    sys.exit(main())
