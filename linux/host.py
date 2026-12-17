#!/usr/bin/python3
# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Linux app's window: GTK 4 around a VTE terminal, with the viewer (the shared Python core)
running in it. It is the counterpart of macos/Sources, and does what that does: the window's
title is the viewer's, its menu shows the demo, restarts the viewer and sizes the text, the
window closes when the viewer is quit, and a viewer that stopped on its own says so, where its
log is, and how to start it again.

It runs under the system's python3, which GTK's and VTE's bindings are made for, and so imports
nothing of agent-grange-viz's: the core is another program, in a Python of its own."""
from __future__ import annotations

import argparse
import os
import signal
import sys
from pathlib import Path
from typing import Callable, Sequence

# The app's one name. Its desktop entry is the file of this name (GNOME and Wayland look for
# it), and says it as its StartupWMClass, which docks on X11 match with the window's class.
APP_ID = "net.djp3.agent-grange-viz"
NAME = "agent-grange-viz"
# How long a viewer that was asked to end may take before it is made to. Without this a viewer
# that hangs would keep its window open for good. An ordinary one is gone within a second.
STOP_WAIT_S = 5.0
# F34 and F35, which no keyboard has, as a terminal sends them: nobody can see the window, and it can
# be seen again (main.OUT_OF_SIGHT, main.IN_SIGHT). The viewer draws nothing in between.
OUT_OF_SIGHT, IN_SIGHT = b"\x1b[57397u", b"\x1b[57398u"
# How often the window asks to be painted, to find out whether it still is (run, look).
LOOK_S = 5.0
FONT_DEFAULT, FONT_LEAST, FONT_MOST = 12, 6, 32
# The viewer's own plane and ink (theme.py): they show before it starts and when it has stopped.
PLANE, INK = "#0d0d0d", "#f0efec"


def _schedule(delay: float, callback: Callable[[], object]) -> None:
    from gi.repository import GLib

    def once() -> bool:
        callback()
        return False

    GLib.timeout_add(round(delay * 1000), once)


class ViewerSession:
    """One viewer at a time: started, started again, or ended with the window. A start or an end
    that is asked for while another is under way waits for it."""

    def __init__(
        self,
        command: Sequence[str],
        spawn: Callable[[Sequence[str], Callable[[int | None, BaseException | None], None]], None],
        signal_to: Callable[[int, signal.Signals], None] = os.kill,
        on_stopped: Callable[[str], None] | None = None,
        on_quit: Callable[[], None] | None = None,
        schedule: Callable[[float, Callable[[], object]], None] = _schedule,
    ) -> None:
        self.command = list(command)
        self.spawn = spawn
        self.signal_to = signal_to
        self.on_stopped = on_stopped or (lambda why: None)
        self.on_quit = on_quit or (lambda: None)
        self.schedule = schedule
        self.demo = False
        self.starting = False
        self.child_pid: int | None = None
        self.restart_pending = False
        self.quit_pending = False

    @property
    def running(self) -> bool:
        return self.child_pid is not None

    def start(self, demo: bool = False) -> bool:
        if self.starting or self.running or self.quit_pending:
            return False
        self.demo, self.starting = demo, True
        try:
            self.spawn(self.command + (["--demo"] if demo else []), self.spawned)
        except Exception as error:
            self.spawned(None, error)
        return not self.quit_pending and (self.starting or self.running)

    def spawned(self, pid: int | None, error: BaseException | None) -> None:
        """The viewer was started, or could not be."""
        self.starting = False
        if error is None and pid is not None and pid > 0:
            self.child_pid = pid
            if self.quit_pending or self.restart_pending:
                self._end()
            return
        if self.quit_pending:
            self.on_quit()
        else:
            self.restart_pending = False          # what could not be started is not tried again unasked
            self.on_stopped(f"could not be started: {error or 'the terminal gave no process'}")

    def _end(self) -> None:
        asked = self.child_pid
        if asked is None:
            return
        self._signal(asked, signal.SIGTERM)
        self.schedule(STOP_WAIT_S, lambda: self._signal(asked, signal.SIGKILL) if self.child_pid == asked else None)

    def _signal(self, pid: int, which: signal.Signals) -> None:
        try:
            self.signal_to(pid, which)
        except ProcessLookupError:                # it has ended by itself: child_exited is on its way
            pass

    def child_exited(self, status: int) -> None:
        """`status` is as the system gives it: an exit code or a signal, packed in one number."""
        self.child_pid = None
        if self.quit_pending:
            self.on_quit()
        elif self.restart_pending:
            self.restart_pending = False
            self.start(self.demo)
        else:
            code = os.waitstatus_to_exitcode(status)
            if code == 0:                         # q was pressed in the viewer
                self.on_quit()
            else:
                self.on_stopped(f"exited with code {code}" if code > 0 else f"was ended by signal {-code}")

    def restart(self, demo: bool | None = None) -> None:
        if self.quit_pending:
            return
        self.demo = self.demo if demo is None else demo
        if not self.starting and not self.running:
            self.start(self.demo)
        elif not self.restart_pending:
            self.restart_pending = True
            self._end()

    def request_quit(self) -> bool:
        """End the viewer, and then the app (on_quit). False when there was no viewer to wait for."""
        if not self.starting and not self.running:
            self.on_quit()
            return False
        if not self.quit_pending:
            self.quit_pending = True
            self._end()
        return True


def source_command(root: Path | None = None) -> list[str]:
    root = Path(root) if root is not None else Path(__file__).resolve().parent.parent
    return [str(root / ".venv/bin/python"), str(root / "main.py")]


def log_path(environ, home: Path, checkout: Path | None) -> Path:
    """Where the viewer keeps its log, for the line that says it stopped: as apppaths.py has it."""
    if checkout is not None:
        return checkout / "logs" / f"{NAME}.log"
    state = environ.get("XDG_STATE_HOME", "")
    return (Path(state) if os.path.isabs(state) else home / ".local" / "state") / NAME / f"{NAME}.log"


def stopped_text(why: str, log: Path) -> bytes:
    """What the terminal says once the viewer has ended on its own."""
    return (f"\r\n\x1b[31m  agent-grange-viz-core {why}\x1b[0m\r\n  details: {log}\r\n"
            "  return starts the viewer again.\r\n").encode()


def version() -> str:
    for folder in (Path(__file__).resolve().parent, Path(__file__).resolve().parent.parent):
        try:
            return (folder / "VERSION").read_text(encoding="utf-8").strip()
        except OSError:
            pass
    return ""


def run(command: Sequence[str], log: Path, demo: bool = False, one_copy: bool = True) -> int:
    """Open the window and stay until it is closed. With `one_copy`, only one of them runs: a
    second start finds the first, has it come forward, and ends."""
    import gi

    gi.require_version("Gdk", "4.0")
    gi.require_version("Gtk", "4.0")
    gi.require_version("Vte", "3.91")
    from gi.repository import Gio, GLib

    # Before Gtk loads: the window's class is made from the program's name, which is otherwise
    # this script's, and no dock could tie that to the menu entry.
    GLib.set_prgname(APP_ID)
    GLib.set_application_name(NAME)
    from gi.repository import Gdk, Gtk, Pango, Vte

    os.environ.setdefault("AGENT_GRANGE_VIZ_VERSION", version())
    flags = Gio.ApplicationFlags.DEFAULT_FLAGS if one_copy else Gio.ApplicationFlags.NON_UNIQUE
    app = Gtk.Application(application_id=APP_ID, flags=flags)
    window = terminal = session = None
    stopped = again = False
    font_size = FONT_DEFAULT
    listening = False                                      # whether the viewer is up: it has set its title
    told = True                                            # what it was last told: that it can be seen
    looks = 0                                              # how many there were since it was started
    painted = None                                         # whether the window was since the last look; None: never yet
    shown = True                                           # and what the last look made of that

    def spawn(argv, done) -> None:
        nonlocal stopped, listening, told, looks
        stopped, listening, told, looks = False, False, True, 0     # a new viewer takes it that it can be seen
        terminal.reset(True, True)
        # A viewer that crashed leaves its title up. It is taken away, or it would pass for the new one's.
        terminal.feed(b"\x1b]0;\x07")
        terminal.spawn_async(Vte.PtyFlags.DEFAULT, None, list(argv), None, GLib.SpawnFlags.DEFAULT, None, None, -1,
                             None, lambda _terminal, pid, error: done(None if error else pid, error))

    def title_changed(_terminal) -> None:
        nonlocal listening
        title = terminal.get_window_title()
        window.set_title(title or NAME)
        listening = bool(title)
        tell_sight()                                       # one started while the window was out of sight is told now

    def tell_sight() -> None:
        """Tell the viewer when nobody can see its window, and when it can be seen again. It
        stops drawing in between, which is nearly all the work it does, and goes on reading the
        grange. (The Mac's window does so too: tellSight.)"""
        nonlocal told
        seen = shown and not window.is_suspended()
        if listening and session.running and seen != told:
            told = seen
            terminal.feed_child(IN_SIGHT if seen else OUT_OF_SIGHT)

    def look() -> bool:
        """GTK's own word for a window that cannot be seen ("suspended") often does not come. On
        Wayland the desktop says it, of a window minimized or wholly covered, but GTK takes it in
        with the window's next frame, and one that cannot be seen is given none. That is the sign
        to go by: the window asks to be painted, and by the next look it was, or it cannot be
        seen. What it asked for stays asked, so it is painted the moment it comes back
        (after_paint). On X11 GTK does say minimized; whether a covered window is painted depends
        on the desktop. One that was never painted at all says nothing and is taken to be seen: a
        viewer that rests while someone looks at it is worse than one that never does.

        It is also where a viewer is found to be up whose title was not heard of. Out of sight VTE
        reads what it is sent in batches (0.76, Ubuntu 24.04's), and the title of the viewer before
        it, taken away and set again in one batch, is no change to tell of."""
        nonlocal painted, shown, listening, looks
        if painted is not None:
            shown, painted = painted, False
        looks += 1
        if looks > 1 and not stopped and terminal.get_window_title():
            listening = True
        terminal.queue_draw()
        tell_sight()
        return True

    def after_paint(_clock) -> None:
        nonlocal painted, shown
        painted = True
        if not shown:
            shown = True
            tell_sight()

    def viewer_stopped(why: str) -> None:
        nonlocal stopped, listening
        stopped, listening = True, False
        window.set_title(NAME)                             # its last title told of granges it no longer watches
        terminal.feed(stopped_text(why, log))

    def key_pressed(_keys, keyval, _keycode, _state) -> bool:
        if stopped and keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            session.restart()
            return True
        return False

    def close(_window=None) -> bool:
        window.set_visible(False)                          # at once: the viewer ends out of sight
        session.request_quit()
        return True

    def give_keys_back() -> bool:
        terminal.grab_focus()
        return False

    def ended() -> None:
        """The viewer has ended, and the app with it, unless it was opened again meanwhile: then it
        is as a new start would be, on the real grange."""
        nonlocal again, session
        if not again:
            app.quit()
            return
        again = False
        app.lookup_action("demo").set_state(GLib.Variant.new_boolean(False))
        session = ViewerSession(command, spawn, on_stopped=viewer_stopped, on_quit=ended)
        window.present()
        terminal.grab_focus()
        session.start()

    def size_text(size: int) -> None:
        nonlocal font_size
        font_size = max(FONT_LEAST, min(FONT_MOST, size))
        terminal.set_font(Pango.FontDescription.from_string(f"Monospace {font_size}"))

    def show_demo(action, wanted) -> None:
        action.set_state(wanted)
        session.restart(demo=wanted.get_boolean())

    def open_log_folder() -> None:
        log.parent.mkdir(parents=True, exist_ok=True)
        Gio.AppInfo.launch_default_for_uri(log.parent.as_uri(), None)

    def menu() -> Gio.Menu:
        """What the Mac app has in its menu bar, with the same words, and the keys beside them."""
        def entry(name: str, act: Callable[[], object], *keys: str) -> None:
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda _action, _value: act())
            app.add_action(action)
            app.set_accels_for_action(f"app.{name}", list(keys))

        toggle = Gio.SimpleAction.new_stateful("demo", None, GLib.Variant.new_boolean(demo))
        toggle.connect("change-state", show_demo)
        app.add_action(toggle)
        app.set_accels_for_action("app.demo", ["<Control><Shift>d"])
        entry("restart", lambda: session.restart(), "<Control><Shift>r")
        entry("log", open_log_folder)
        entry("copy", lambda: terminal.copy_clipboard_format(Vte.Format.TEXT), "<Control><Shift>c")
        entry("bigger", lambda: size_text(font_size + 1), "<Control>plus", "<Control>equal")
        entry("smaller", lambda: size_text(font_size - 1), "<Control>minus")
        entry("usual", lambda: size_text(FONT_DEFAULT), "<Control>0")
        entry("quit", close, "<Control>q")
        whole = Gio.Menu()
        for part in ((("Show the Demo", "demo"), ("Restart Viewer", "restart"), ("Open Log Folder", "log")),
                     (("Copy", "copy"),),
                     (("Bigger Text", "bigger"), ("Smaller Text", "smaller"), ("Default Text Size", "usual")),
                     (("Quit", "quit"),)):
            section = Gio.Menu()
            for label, name in part:
                section.append(label, f"app.{name}")
            whole.append_section(None, section)
        return whole

    def color(value: str) -> Gdk.RGBA:
        made = Gdk.RGBA()
        made.parse(value)
        return made

    def open_window() -> None:
        nonlocal window, terminal, session
        Gtk.Window.set_default_icon_name(NAME)
        Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", True)     # as the viewer is
        window = Gtk.ApplicationWindow(application=app, title=NAME)
        window.set_default_size(1280, 800)
        bar = Gtk.HeaderBar()
        button = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu(), tooltip_text="Menu", primary=True)
        # The keys went nowhere once the menu had closed. GTK settles where they go after it says
        # that it closed, so the terminal asks for them after that.
        button.get_popover().connect("closed", lambda _menu: GLib.idle_add(give_keys_back))
        bar.pack_end(button)
        window.set_titlebar(bar)
        terminal = Vte.Terminal()
        terminal.set_scrollback_lines(0)                   # the viewer fills the screen: there is nothing above it
        terminal.set_audible_bell(False)
        terminal.set_hexpand(True)
        terminal.set_vexpand(True)
        terminal.set_colors(color(INK), color(PLANE), None)
        size_text(font_size)
        session = ViewerSession(command, spawn, on_stopped=viewer_stopped, on_quit=ended)
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", key_pressed)
        terminal.add_controller(keys)
        terminal.connect("window-title-changed", title_changed)
        terminal.connect("child-exited", lambda _terminal, status: session.child_exited(status))
        window.connect("close-request", close)
        window.connect("notify::suspended", lambda *_what: tell_sight())
        window.connect("realize", lambda _window: window.get_frame_clock().connect("after-paint", after_paint))
        GLib.timeout_add(round(LOOK_S * 1000), look)
        window.set_child(terminal)
        window.present()
        terminal.grab_focus()
        session.start(demo)

    def activate(_app) -> None:
        """The app was started: for the first time, or again while it runs."""
        nonlocal again
        if window is None:
            open_window()
        elif window.get_visible():
            window.present()
        else:
            again = True                                   # its viewer is still ending: it opens again after that

    app.connect("activate", activate)
    return app.run(None)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=NAME, description="Watch agent-grange's communication plane.")
    parser.add_argument("--core", type=Path, default=None,
                        help="the packaged viewer (default: the one in this checkout)")
    parser.add_argument("--demo", action="store_true", help="start with a made-up team; nothing real is read")
    args = parser.parse_args(argv)
    # From a checkout the window is one of its own beside the installed app's, and keeps its
    # files next to the code.
    checkout = Path(__file__).resolve().parent.parent if args.core is None else None
    command = source_command() if args.core is None else [str(args.core)]
    try:
        return run(command, log_path(os.environ, Path.home(), checkout), args.demo, one_copy=checkout is None)
    except (ImportError, ValueError) as error:             # GTK 4 or VTE's bindings are not installed
        print(f"{NAME}: the window could not be opened: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
