#!/usr/bin/env python3
"""GTK/VTE desktop host for the shared Textual viewer."""
from __future__ import annotations

import argparse
import os
import signal
import sys
from pathlib import Path
from typing import Callable, Sequence

DEFAULT_CORE = Path("/usr/lib/agent-grange-viz/agent-grange-viz-core/agent-grange-viz-core")


def _vte_spawned(
    _terminal: object,
    pid: int,
    error: BaseException | None,
    callback: Callable[[int | None, BaseException | None], None],
) -> None:
    callback(pid if error is None else None, error)


def core_command(core_path: Path, demo: bool = False) -> list[str]:
    core_path = Path(core_path)
    if not core_path.is_file():
        raise FileNotFoundError(f"Viewer core not found at {core_path}. Reinstall agent-grange-viz.")
    if not os.access(core_path, os.X_OK):
        raise PermissionError(f"Viewer core at {core_path} is not executable. Reinstall agent-grange-viz.")
    return [str(core_path), "--demo"] if demo else [str(core_path)]


class ViewerSession:
    """Track one viewer process and serialize restart/quit around its exit."""

    def __init__(
        self,
        core_path: Path,
        spawn: Callable[[Sequence[str], Callable[[int | None, BaseException | None], None]], None],
        terminate: Callable[[int], None],
        on_change: Callable[[ViewerSession], None] | None = None,
        on_quit: Callable[[], None] | None = None,
    ) -> None:
        self.core_path = Path(core_path)
        self.spawn = spawn
        self.terminate = terminate
        self.on_change = on_change or (lambda session: None)
        self.on_quit = on_quit or (lambda: None)
        self.running = False
        self.starting = False
        self.child_pid: int | None = None
        self.error: str | None = None
        self.demo = False
        self.restart_pending = False
        self.restart_demo = False
        self.quit_pending = False
        self._generation = 0

    def start(self, demo: bool = False) -> bool:
        if self.starting or self.running or self.quit_pending:
            return False
        try:
            command = core_command(self.core_path, demo)
            self.starting = True
            self.error = None
            self.demo = demo
            self._generation += 1
            generation = self._generation
            self.on_change(self)
            self.spawn(command, lambda pid, error: self.spawn_completed(generation, pid, error))
            return True
        except Exception as error:
            self.starting = False
            self.child_pid = None
            self.error = f"Could not start viewer: {error}"
            self._finish_failed_start()
            return False

    def spawn_completed(self, generation: int, pid: int | None, error: BaseException | None) -> None:
        if generation != self._generation or not self.starting:
            if pid is not None and pid > 0:
                try:
                    self.terminate(pid)
                except OSError:
                    pass
            return
        self.starting = False
        if error is not None or pid is None or pid <= 0:
            self.child_pid = None
            self.error = f"Could not start viewer: {error or 'VTE returned no process ID'}"
            self._finish_failed_start()
            return

        self.child_pid = pid
        self.running = True
        self.on_change(self)
        if self.quit_pending or self.restart_pending:
            self._terminate_pending()

    def _finish_failed_start(self) -> None:
        self.running = False
        if self.quit_pending:
            self.on_quit()
            return
        if self.restart_pending:
            demo = self.restart_demo
            self.restart_pending = False
            self.start(demo)
            return
        self.on_change(self)

    def _terminate_pending(self) -> None:
        if self.child_pid is None:
            return
        try:
            self.terminate(self.child_pid)
        except OSError as error:
            if self.quit_pending:
                self.quit_pending = False
                self.error = f"Could not stop viewer: {error}"
            else:
                self.restart_pending = False
                self.error = f"Could not stop viewer for restart: {error}"
            self.on_change(self)

    def child_exited(self, status: int) -> None:
        self._generation += 1
        self.starting = False
        self.running = False
        self.child_pid = None
        if self.quit_pending:
            self.on_quit()
            return
        restart = self.restart_pending
        demo = self.restart_demo
        self.restart_pending = False
        if restart:
            self.start(demo)
            return
        if status != 0:
            self.error = f"Viewer exited with status {status}. Restart the viewer to try again."
        else:
            self.error = "Viewer exited. Use Restart, Demo, or Live to start it again."
        self.on_change(self)

    def restart(self, demo: bool | None = None) -> None:
        if self.quit_pending:
            return
        if self.starting or self.running:
            self.restart_pending = True
            self.restart_demo = self.demo if demo is None else demo
            if self.running:
                self._terminate_pending()
            return
        self.start(self.demo if demo is None else demo)

    def request_quit(self) -> bool:
        if not self.starting and not self.running:
            self.on_quit()
            return False
        self.quit_pending = True
        self.restart_pending = False
        if self.running:
            self._terminate_pending()
        return True


def run(core_path: Path = DEFAULT_CORE, demo: bool = False) -> int:
    if not sys.platform.startswith("linux"):
        raise RuntimeError("The GTK/VTE desktop host is available on Linux only.")

    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Vte", "3.91")
    from gi.repository import GLib, Gtk, Pango, Vte

    application = Gtk.Application(application_id="com.agentgrange.AgentGrangeViz")
    state: dict[str, object] = {}

    def activate(app: object) -> None:
        if state:
            state["window"].present()
            return

        window = Gtk.ApplicationWindow(application=app, title="Agent Grange Viz")
        window.set_default_size(1100, 720)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        toolbar.set_margin_top(8)
        toolbar.set_margin_bottom(8)
        toolbar.set_margin_start(8)
        toolbar.set_margin_end(8)
        terminal = Vte.Terminal()
        terminal.set_hexpand(True)
        terminal.set_vexpand(True)
        terminal.set_font(Pango.FontDescription.from_string("Monospace 12"))
        status = Gtk.Label(xalign=0)
        status.set_margin_start(8)
        status.set_margin_end(8)
        status.set_margin_bottom(6)

        def update(session: ViewerSession) -> None:
            if session.error:
                message = session.error
            elif session.starting:
                message = "Starting demo" if session.demo else "Starting"
            elif session.running:
                message = "Running demo" if session.demo else "Running"
            else:
                message = "Ready"
            status.set_text(message)

        def spawn(command: Sequence[str], callback: Callable[[int | None, BaseException | None], None]) -> None:
            terminal.spawn_async(
                Vte.PtyFlags.DEFAULT,
                None,
                list(command),
                None,
                GLib.SpawnFlags.DEFAULT,
                None,
                None,
                -1,
                None,
                _vte_spawned,
                callback,
            )

        def terminate(pid: int) -> None:
            os.kill(pid, signal.SIGTERM)

        session = ViewerSession(core_path, spawn, terminate, update, app.quit)
        state.update(window=window, session=session)

        def action(label: str, callback: Callable[[], None]) -> None:
            button = Gtk.Button(label=label)
            button.connect("clicked", lambda _button: callback())
            toolbar.append(button)

        action("Live", lambda: session.restart(demo=False))
        action("Demo", lambda: session.restart(demo=True))
        action("Restart", lambda: session.restart())
        font_size = [12]

        def resize_font(delta: int) -> None:
            font_size[0] = max(6, min(32, font_size[0] + delta))
            terminal.set_font(Pango.FontDescription.from_string(f"Monospace {font_size[0]}"))

        action("A−", lambda: resize_font(-1))
        action("A+", lambda: resize_font(1))
        action("Copy", terminal.copy_clipboard)
        action("Paste", terminal.paste_clipboard)
        action("Quit", session.request_quit)

        terminal.connect("window-title-changed", lambda term: window.set_title(term.get_window_title() or "Agent Grange Viz"))
        terminal.connect("child-exited", lambda _term, code: session.child_exited(code))
        window.connect("close-request", lambda _window: session.request_quit())
        outer.append(toolbar)
        outer.append(terminal)
        outer.append(status)
        window.set_child(outer)
        session.start(demo)
        window.present()

    application.connect("activate", activate)
    return application.run([])


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Linux desktop host for Agent Grange Viz")
    parser.add_argument("--core", type=Path, default=DEFAULT_CORE, help="path to the packaged viewer core")
    parser.add_argument("--demo", action="store_true", help="start the viewer in demo mode")
    args = parser.parse_args(argv)
    try:
        return run(args.core, args.demo)
    except (ImportError, ValueError, RuntimeError) as error:
        print(f"Could not start Agent Grange Viz desktop: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
