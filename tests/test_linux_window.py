# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Linux app's window for real: linux/host.py under the system's python3, on a screen that is
not there (Xvfb). Only on Linux, with what DEVELOPMENT.md says to install."""
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = [
    pytest.mark.skipif(sys.platform != "linux", reason="the window is GTK's, on Linux"),
    pytest.mark.skipif(any(shutil.which(tool) is None for tool in ("xvfb-run", "xprop", "dbus-run-session", "xdotool")),
                       reason="needs xvfb, x11-utils, dbus-daemon and xdotool"),
]
READY = r"printf '\033]0;a made-up title\007'"                # a viewer that sets its title is up
FIND = "ID=$(xdotool search --sync --onlyvisible --name 'a made-up title' | tail -1)"


def on_a_screen(tmp_path, core: str, then: str, options: str = "") -> subprocess.CompletedProcess:
    """Open the window around a made-up viewer, then run some shell with $HOST its process. The
    screen and the session bus, on which a second start finds the first, are the test's own."""
    program = tmp_path / "core"
    program.write_text(f'#!/bin/bash\necho "$*" >> "{tmp_path}/starts"\n{core}\n')
    program.chmod(0o755)
    script = tmp_path / "script"
    script.write_text(f'''export GDK_BACKEND=x11 GSK_RENDERER=cairo HOME="{tmp_path}"
start() {{ /usr/bin/python3 "{ROOT}/linux/host.py" --core "{program}" {options}; }}
started() {{ for _ in $(seq 100); do [ "$(wc -l < "{tmp_path}/starts" 2>/dev/null || echo 0)" -ge "$1" ] && break; sleep 0.2; done; }}
start & HOST=$!
started 1
{then}
''')
    return subprocess.run(["xvfb-run", "-a", "dbus-run-session", "--", "bash", str(script)], capture_output=True,
                          text=True, timeout=90, cwd=tmp_path)


def starts(tmp_path) -> list:
    return (tmp_path / "starts").read_text().splitlines()


def test_the_window_has_the_viewers_title_and_the_menu_entrys_name(tmp_path):
    done = on_a_screen(tmp_path, f"{READY}; exec sleep 60", f"{FIND}; xprop -id $ID WM_CLASS; kill $HOST")
    assert '"net.djp3.agent-grange-viz", "net.djp3.agent-grange-viz"' in done.stdout, done.stdout + done.stderr


def test_the_window_closes_when_the_viewer_is_quit(tmp_path):
    done = on_a_screen(tmp_path, "sleep 1", 'wait $HOST; echo "ended with $?"')
    assert "ended with 0" in done.stdout, done.stderr


def test_the_window_stays_when_the_viewer_stopped_on_its_own_and_return_starts_it_again(tmp_path):
    done = on_a_screen(tmp_path, f'{READY}; sleep 1; [ "$(wc -l < "{tmp_path}/starts")" -gt 1 ] && exec sleep 60; exit 3',
                       """ID=$(xdotool search --sync --onlyvisible --class net.djp3.agent-grange-viz | tail -1)
sleep 4; kill -0 $HOST && echo "still open with $(wc -l < starts)"
xdotool windowfocus $ID; sleep 1; xdotool key Return; started 2; kill $HOST""")
    assert "still open with 1" in done.stdout.replace("  ", " "), done.stdout + done.stderr
    assert starts(tmp_path) == ["", ""], "and it was started again only when asked"


def test_starting_it_again_opens_no_second_window_and_starts_no_second_viewer(tmp_path):
    done = on_a_screen(tmp_path, "exec sleep 60", """
timeout 20 bash -c "$(declare -f start); start"; echo "the second ended with $?"
sleep 1; kill -0 $HOST && echo "the first is open"; kill $HOST""")
    assert "the second ended with 0" in done.stdout and "the first is open" in done.stdout, done.stderr
    assert starts(tmp_path) == [""]


def test_closing_the_window_hides_it_at_once_and_lets_the_viewer_end_by_itself(tmp_path):
    done = on_a_screen(tmp_path, f"""trap 'sleep 2; echo "by itself" > "{tmp_path}/ended"; exit 0' TERM
{READY}
while :; do sleep 0.1; done""", f"""{FIND}
xdotool windowfocus $ID; sleep 1; xdotool key ctrl+q; sleep 1
[ -n "$(xdotool search --onlyvisible --name 'a made-up title')" ] || echo "off the screen"
wait $HOST; echo "ended with $?\"""")
    assert "off the screen" in done.stdout and "ended with 0" in done.stdout, done.stdout + done.stderr
    assert (tmp_path / "ended").read_text() == "by itself\n"


def test_a_viewer_that_will_not_end_does_not_keep_the_app_open(tmp_path):
    done = on_a_screen(tmp_path, f"trap '' TERM HUP\n{READY}\nwhile :; do sleep 0.1; done", f"""{FIND}
xdotool windowfocus $ID; sleep 1; xdotool key ctrl+q; wait $HOST; echo "ended with $?\"""")
    assert "ended with 0" in done.stdout, done.stdout + done.stderr


def test_the_menus_keys_show_the_demo_and_restart_the_viewer(tmp_path):
    done = on_a_screen(tmp_path, f"{READY}; exec sleep 60", f"""{FIND}
xdotool windowfocus $ID; sleep 1; xdotool key ctrl+shift+d; started 2
sleep 1; xdotool key ctrl+shift+r; started 3
sleep 1; xdotool key ctrl+shift+d; started 4; kill $HOST""")
    assert starts(tmp_path) == ["", "--demo", "--demo", ""], done.stderr


def test_it_can_be_started_with_the_demo(tmp_path):
    on_a_screen(tmp_path, "exec sleep 60", "kill $HOST", options="--demo")
    assert starts(tmp_path) == ["--demo"]


def test_keys_go_to_the_viewer_at_once_and_again_after_the_menu_was_open(tmp_path):
    done = on_a_screen(tmp_path, f"""stty raw -echo
{READY}
exec cat > "{tmp_path}/heard\"""", f"""{FIND}
xdotool windowfocus $ID; sleep 1; xdotool key t; sleep 1
xdotool key F10; sleep 1; xdotool key Escape; sleep 1; xdotool key e; sleep 1; kill $HOST""")
    assert (tmp_path / "heard").read_bytes() == b"te", done.stderr


def test_opened_again_while_it_is_still_closing_it_comes_back_with_a_new_viewer(tmp_path):
    """The window is gone at once, and its viewer takes a moment to end. The app's icon, pressed in
    that moment, reaches the app that is closing: nothing opened, and nothing was said."""
    done = on_a_screen(tmp_path, f"trap 'sleep 3; exit 0' TERM\n{READY}\nwhile :; do sleep 0.1; done", f"""{FIND}
xdotool windowfocus $ID; sleep 1; xdotool key ctrl+q; sleep 1
[ -n "$(xdotool search --onlyvisible --name 'a made-up title')" ] || echo "off the screen"
timeout 20 bash -c "$(declare -f start); start"; echo "the second ended with $?"
started 2; {FIND}; [ -n "$ID" ] && echo "on the screen again"
xdotool windowfocus $ID; sleep 1; xdotool key ctrl+q; wait $HOST; echo "closed with $?\"""", options="--demo")
    for said in ("off the screen", "the second ended with 0", "on the screen again", "closed with 0"):
        assert said in done.stdout, done.stdout + done.stderr
    assert starts(tmp_path) == ["--demo", ""], "and as a new start would be: the demo is never remembered"


# ---- in sight, and out of it ------------------------------------------------------------------------
# Runs the window in this process, so as to reach it: each step does something at its second, and
# note(name) keeps what the viewer has heard by then. The window looks every second, not every five.
IN_HAND = """
import ctypes, pathlib, shutil, sys
sys.path.insert(0, {root!r})
import linux.host as host
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib
host.LOOK_S = 1.0
here, over = pathlib.Path({folder!r}), []

def app():
    return Gio.Application.get_default()

def window():
    return next(each for each in app().get_windows() if each not in over)

def note(name):
    shutil.copy(here / "heard", here / name)

def on_screen(there):                  # as an X11 window manager minimizes a window, and puts it back
    from gi.repository import GdkX11
    x = ctypes.CDLL("libX11.so.6"); x.XOpenDisplay.restype = ctypes.c_void_p
    display = ctypes.c_void_p(x.XOpenDisplay(None))
    (x.XMapWindow if there else x.XUnmapWindow)(display, ctypes.c_ulong(window().get_surface().get_xid()))
    x.XCloseDisplay(display)

def cover():
    from gi.repository import Gtk
    over.append(Gtk.Window(application=app(), title="over it")); over[0].fullscreen(); over[0].present()

def at(second, do, *given):
    GLib.timeout_add(round(second * 1000), lambda: (do(*given), False)[1])

{steps}
sys.exit(host.run([str(here / "core")], pathlib.Path("/nowhere"), one_copy=False))
"""
X11 = ["xvfb-run", "-a", "dbus-run-session", "--"]
WAYLAND = ["dbus-run-session", "--", "mutter", "--headless", "--wayland", "--no-x11", "--virtual-monitor", "1280x720",
           "--"]                       # GNOME's own compositor, with a screen that is not there
GONE, BACK = b"\x1b[57397u", b"\x1b[57398u"
on_gnome = pytest.mark.skipif(shutil.which("mutter") is None, reason="needs mutter, GNOME's compositor")


def heard(tmp_path, screen: list, steps: str) -> dict:
    """What a viewer hears from its window by each note. It draws once a second, as the real one
    does at least."""
    core, runtime = tmp_path / "core", tmp_path / "runtime"
    core.write_text(f"""#!/bin/bash
stty raw -echo
{READY}
(while sleep 1; do date; done) &
exec cat > "{tmp_path}/heard"
""")
    core.chmod(0o755)
    runtime.mkdir(mode=0o700)
    (tmp_path / "window.py").write_text(IN_HAND.format(root=str(ROOT), folder=str(tmp_path), steps=steps))
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(tmp_path), "XDG_RUNTIME_DIR": str(runtime),
           "GSK_RENDERER": "cairo", "LANG": "C.UTF-8", "GDK_BACKEND": "x11" if screen is X11 else "wayland"}
    done = subprocess.run([*screen, "/usr/bin/python3", str(tmp_path / "window.py")], capture_output=True, text=True,
                          timeout=90, env=env)
    notes = [path for path in tmp_path.iterdir() if path.suffix == ".note"]
    assert notes, done.stdout + done.stderr
    return {path.stem: re.findall(rb"\x1b\[5739[78]u", path.read_bytes()) for path in notes}


def test_the_viewer_hears_when_its_window_is_minimized_and_when_it_is_back(tmp_path):
    assert heard(tmp_path, X11, """
at(5, note, "seen.note"); at(5.1, on_screen, False); at(9, note, "gone.note")
at(9.1, on_screen, True); at(12, note, "back.note"); at(12.1, lambda: window().close())""") \
        == {"seen": [], "gone": [GONE], "back": [GONE, BACK]}


@on_gnome
def test_on_wayland_it_hears_when_its_window_is_covered_and_uncovered(tmp_path):
    """The desktop tells GTK, which often does not pass it on: so this goes by the frames."""
    assert heard(tmp_path, WAYLAND, """
at(5, note, "seen.note"); at(5.1, cover); at(14, note, "covered.note")
at(14.1, lambda: over[0].destroy()); at(17, note, "back.note"); at(17.1, lambda: window().close())""") \
        == {"seen": [], "covered": [GONE], "back": [GONE, BACK]}


@on_gnome
def test_on_wayland_it_hears_when_its_window_is_minimized(tmp_path):
    assert heard(tmp_path, WAYLAND, """
at(5, note, "seen.note"); at(5.1, lambda: window().minimize()); at(14, note, "minimized.note")
at(14.1, lambda: window().close())""") == {"seen": [], "minimized": [GONE]}


@on_gnome
def test_a_viewer_started_while_the_window_is_out_of_sight_is_told_once_it_listens(tmp_path):
    """Restarted from its menu, say, and covered before it was up. The one before it was told,
    and this one takes it that it can be seen."""
    said = heard(tmp_path, WAYLAND, """
at(5, cover); at(12, note, "first.note")
at(12.1, lambda: app().activate_action("restart", None)); at(17, note, "second.note")
at(17.1, lambda: over[0].destroy()); at(20, note, "back.note"); at(20.1, lambda: window().close())""")
    assert said == {"first": [GONE], "second": [GONE], "back": [GONE, BACK]}, "each writes its file anew"


def test_a_window_opened_again_while_it_was_closing_still_tells_when_it_is_out_of_sight(tmp_path):
    """It was hidden and is shown again: what watches whether it is painted has to go on."""
    said = heard(tmp_path, X11, """
at(4, lambda: (window().close(), app().activate()))
at(9, note, "back.note"); at(9.1, on_screen, False); at(13, note, "gone.note")
at(13.1, on_screen, True); at(16, note, "seen.note"); at(16.1, lambda: window().close())""")
    assert said == {"back": [], "gone": [GONE], "seen": [GONE, BACK]}
