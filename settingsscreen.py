# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""
The settings: which grange the viewer reads.

s opens them over the window, as agent-farm's s opens its settings, and esc returns. There
are two: the address of the grange, and its port. Each is saved to the settings file when
Enter says it is done, or when its field is left for the other with something else in it,
and the viewer goes over to that grange at once, with no restart. A field left as it was is
no word at all: looking through the settings changes nothing. What is typed that is no
address, or no port, is not saved, and the line under the fields says why.

That line otherwise says how the reading goes: which grange is read, and whether it answers.
It is where to see that something answers at the address just typed.

AGENT_GRANGE_VIZ_GRANGE (settings.py) names a grange for one run, over what is saved here. A
viewer started with it says so on this screen, since what the fields hold is then not what
it read as it started. What is typed here is read from then on all the same: it is the
newest word, and the file keeps it. So is Enter on a field as it stands: it asks for the
grange the fields name.

Nothing here is drawn as it was typed unless it is an address or a port: what was refused is
shown through fmt.one_line, cut short.
"""
from __future__ import annotations

from typing import Callable, Optional

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.css.query import NoMatches
from textual.screen import Screen
from textual.widgets import Input, Label, Static

import address
import hints
import settings as settings_module
from fmt import age, one_line
from model import DEFAULT_HOST, DEFAULT_PORT, Snapshot
from theme import CRIT, DIVIDER, GOOD, INK, INK2, MUTED, PLANE, RAISED, SURFACE

SHOWN_MOST = 40                          # how much of what was refused is shown back


def reading(snap: Snapshot, reads: bool = True) -> Text:
    """One line on how the reading goes: which grange is read, and whether it answers."""
    if snap.demo:
        return Text("The demo is showing, which reads no grange. What is set here is read when the viewer "
                    "next starts without it.", style=MUTED)
    line = Text()
    if not snap.reachable:
        line.append("✗ ", style=CRIT)
        line.append(f"Reading {snap.where}: ", style=INK)
        if snap.ever_reached:
            gone = f" for {age(snap.unreachable_for)}" if snap.unreachable_for is not None else ""
            line.append(f"nothing answers there{gone}.", style=INK2)
        else:
            line.append("nothing has answered there yet.", style=INK2)
    elif snap.refusing:
        line.append("✗ ", style=CRIT)
        line.append(f"Reading {snap.where}: ", style=INK)
        line.append("it answers 503 to everything, since its image is out of date.", style=INK2)
    else:
        line.append("● ", style=GOOD)
        line.append(f"Reading {snap.where}: ", style=INK)
        line.append(f"the grange {snap.me.gid} answers." if snap.me.gid else "it answers.", style=INK2)
    if not reads:
        line.append(" What is set here is read when the viewer next starts.", style=MUTED)
    return line


class Page(VerticalScroll, can_focus=False):
    """What the settings are laid out in. It scrolls in a window too short for them, by the
    wheel; it never has the keys, which go to the fields."""


class SettingsScreen(Screen):
    """The settings, over the window. `reading()` gives the Snapshot the window has now, and
    `read(address, port)` has the viewer read another grange. With `reads` False the window
    cannot go over to another (the demo, which reads none): what is typed is saved, and read
    when the viewer next starts."""

    BINDINGS = [Binding("escape", "close", "Back"), Binding("s", "close", "Back"), Binding("q", "close", "Back")]
    DEFAULT_CSS = f"""
    SettingsScreen {{ align: center top; background: {PLANE}; color: {INK}; }}
    #settings-scroll {{ align-horizontal: center; }}
    #settings {{ width: 96; max-width: 100%; height: auto; margin: 1 2; padding: 1 2; border: round {DIVIDER}; }}
    #settings .title {{ text-style: bold; margin-bottom: 1; }}
    #settings .section {{ text-style: bold; color: {INK2}; }}
    #settings .row {{ height: 3; }}
    #settings .row Label {{ width: 1fr; padding: 1 1 0 0; color: {INK2}; }}
    #settings Input {{ background: {SURFACE}; color: {INK}; border: tall {DIVIDER}; }}
    #settings #grange-host {{ width: 40; }}
    #settings #grange-port {{ width: 12; }}
    #settings #status {{ height: auto; margin-top: 1; }}
    #settings .hint {{ color: {MUTED}; margin-top: 1; }}
    #settings-foot {{ dock: bottom; height: 1; padding: 0 1; background: {RAISED}; }}
    """
    KEYS = [("enter", "Save"), ("tab", "Next field"), ("esc", "Back")]
    AUTO_FOCUS = "#grange-host"                      # typing goes to the address as the settings open

    def __init__(self, settings: settings_module.Settings, reading: Callable[[], Snapshot],
                 read: Callable[[str, int], None], reads: bool = True) -> None:
        super().__init__()
        self.settings = settings
        self.reading = reading
        self.read = read
        self.reads = reads
        self._named = settings_module.named(quiet=True)    # the grange the environment named as the viewer
                                                     # started, read once: the line under the fields is
                                                     # drawn every second, and it does not change
        self._note: Optional[Text] = None            # why what was typed was not saved, until more is typed
        self._unsaved = False                        # the file could not be written when a field was last done:
                                                     # what the fields hold is not what it holds
        self._leaving = False                        # esc was pressed: what a field holds is left as it is
        self._each_second = None                           # what draws the line under the fields again, each second

    def compose(self) -> ComposeResult:
        with Page(id="settings-scroll"), Vertical(id="settings"):
            yield Static("Settings", classes="title")
            yield Static("The grange to read", classes="section")
            with Horizontal(classes="row"):
                yield Label(f"Its address: {address.ADDRESS_WORDS}  (Enter saves it)")
                yield Input(value=self.settings.grange_host, max_length=address.NAME_MOST + 2, id="grange-host",
                            placeholder=DEFAULT_HOST)
            with Horizontal(classes="row"):
                yield Label(f"Its port: {address.PORT_WORDS}  (Enter saves it)")
                yield Input(value=str(self.settings.grange_port), max_length=5, restrict=r"[0-9]*",
                            id="grange-port", placeholder=str(DEFAULT_PORT))
            yield Static("", id="status")
            yield Static(f"Saved to {settings_module.Settings.path().name} as you change them · the viewer "
                         "reads the grange they name at once", classes="hint")
        yield hints.Bar(lambda width: hints.hint_text(self.KEYS), id="settings-foot")

    def on_mount(self) -> None:
        self._show()
        self._each_second = self.set_interval(1.0, self._show)     # "nothing answers there for 12s" moves with the clock

    # ---------------------------------------------------------------- what it says
    def status(self) -> Text:
        """The line under the fields: why what was typed was not saved, else how the reading
        goes, and under that whether the environment named a grange as the viewer started."""
        out = self._note or reading(self.reading(), self.reads)
        host, port = self._named
        if host or port:                             # said part by part, not as it was written: ::1:7788 is
            named = (address.written(host, port) if host and port else       # one address, and no port
                     f"the address {host} and no port" if host else f"the port {port} and no address")
            out = Text("\n").join([out, Text(f"{settings_module.GRANGE_ENV} names {named}: a viewer starts with "
                                              "that, over what is saved here.", style=MUTED)])
        return out

    def _show(self) -> None:
        try:
            line = self.query_one("#status", Static)
        except NoMatches:                            # closing: its parts go before its clock has stopped
            return
        line.update(self.status())

    def _say(self, words: Optional[str]) -> None:
        self._note = Text(words, style=CRIT) if words else None
        self._show()

    # ---------------------------------------------------------------- what is typed
    def _commit(self, box: Input, asked: bool = True) -> None:
        """A field is done: what it holds is saved when it is an address, or a port, and the
        viewer reads the grange the two fields name. An emptied field is the usual one again.
        `asked` is whether Enter said so. A field that was only left is read when it holds
        something else than it did, and not otherwise: the viewer may have been started on
        another grange than the settings name, and is not to leave it for a Tab."""
        typed = box.value.strip()
        back = one_line(typed)[:SHOWN_MOST]
        if box.id == "grange-host":
            host = address.host_of(typed) if typed else DEFAULT_HOST
            if host is None:
                return self._say(f"“{back}” is not an address: {address.ADDRESS_WORDS} is one. Nothing was "
                                 f"changed, and the address is still {self.settings.grange_host}.")
            changed, self.settings.grange_host = host != self.settings.grange_host, host
            box.value = host                         # as it is kept: a name in lower case, no brackets
        else:
            port = address.port_of(typed) if typed else DEFAULT_PORT
            if port is None:
                return self._say(f"“{back}” is not a port: {address.PORT_WORDS} is one. Nothing was changed, "
                                 f"and the port is still {self.settings.grange_port}.")
            changed, self.settings.grange_port = port != self.settings.grange_port, port
            box.value = str(port)
        if changed or self._unsaved:
            self._unsaved = not self.settings.save()
        self._note = None
        if changed or asked:
            self.read(self.settings.grange_host, self.settings.grange_port)
        if self._unsaved:                            # it is read, and is gone with this window: say so
            return self._say(f"Not saved: {settings_module.Settings.path().name} could not be written, and the "
                             "log says why. It is lost when the viewer stops. Enter tries again.")
        self._show()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self._commit(event.input)

    def on_input_blurred(self, event: Input.Blurred) -> None:
        """A field left for the other is done, as Enter says it is, when it was changed. One
        left because the settings are closing, or because the whole window lost the keyboard,
        is not: half an address is not one to go and read."""
        if self._leaving or self.focused is None or self.focused is event.input:
            return
        self._commit(event.input, asked=False)

    def on_input_changed(self, event: Input.Changed) -> None:
        if self._note is not None:                   # typing another: what was said of the last is over
            self._say(None)

    def action_close(self) -> None:
        self._leaving = True
        if self._each_second is not None:
            self._each_second.stop()
        self.dismiss(None)
