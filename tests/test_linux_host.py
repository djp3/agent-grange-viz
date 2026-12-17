# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Linux window's handling of its viewer (linux/host.py), with the terminal stood in for.
The window itself is opened in test_linux_window.py, on Linux."""
import signal
from pathlib import Path

import pytest

from linux.host import STOP_WAIT_S, ViewerSession, log_path, stopped_text

CORE = "/a/viewer"
BAD_EXIT = 1 << 8                        # exit code 1, as the system packs it


class Window:
    """What a session is given: it starts nothing, and writes down what it was asked to."""

    def __init__(self, at_once: bool = True):
        self.started, self.signals, self.stopped, self.later = [], [], [], []
        self.quits, self.at_once, self.gone = 0, at_once, False
        self.session = ViewerSession([CORE], self.spawn, self.signal_to, self.stopped.append, self.quit,
                                     lambda delay, callback: self.later.append((delay, callback)))

    def spawn(self, argv, done):
        self.started.append(list(argv))
        self.done = done
        if self.at_once:
            done(1000 + len(self.started), None)

    def signal_to(self, pid, which):
        if self.gone:
            raise ProcessLookupError(pid)
        self.signals.append((pid, which))

    def quit(self):
        self.quits += 1


def test_the_demo_is_the_viewer_asked_for_its_made_up_team():
    window = Window()
    assert window.session.start(demo=True) and window.started == [[CORE, "--demo"]]
    assert not window.session.start(), "one is running"


def test_q_in_the_viewer_closes_the_app():
    """As on the Mac. The window used to stay, with the viewer gone from it."""
    window = Window()
    window.session.start()
    window.session.child_exited(0)
    assert window.quits == 1 and window.stopped == []


@pytest.mark.parametrize("status, why", [(BAD_EXIT, "exited with code 1"), (3 << 8, "exited with code 3"),
                                         (9, "was ended by signal 9")])
def test_a_viewer_that_stopped_on_its_own_is_said_so_with_the_code_it_gave(status, why):
    """The system packs the code in the status: 1 was shown as 256."""
    window = Window()
    window.session.start()
    window.session.child_exited(status)
    assert window.stopped == [why] and window.quits == 0 and not window.session.running
    window.session.restart()
    assert len(window.started) == 2


def test_closing_waits_for_the_viewer_to_end():
    window = Window()
    window.session.start()
    assert window.session.request_quit() and window.signals == [(1001, signal.SIGTERM)] and window.quits == 0
    assert window.session.request_quit() and len(window.signals) == 1, "asked twice, it is told once"
    window.session.child_exited(BAD_EXIT)
    assert window.quits == 1 and window.stopped == []


def test_a_viewer_that_does_not_end_when_asked_is_made_to():
    window = Window()
    window.session.start()
    window.session.request_quit()
    (delay, insist), = window.later
    insist()
    assert delay == STOP_WAIT_S and window.signals[-1] == (1001, signal.SIGKILL)
    window.session.child_exited(9)
    assert window.quits == 1


def test_the_viewer_started_since_is_not_the_one_that_is_made_to_end():
    window = Window()
    window.session.start()
    window.session.restart()
    window.session.child_exited(0)
    assert window.session.running and len(window.started) == 2
    window.later[0][1]()
    assert window.signals == [(1001, signal.SIGTERM)]


def test_a_viewer_that_is_gone_before_it_is_told_to_end_is_no_trouble():
    window = Window()
    window.session.start()
    window.gone = True
    window.session.request_quit()
    window.session.child_exited(0)
    assert window.quits == 1


def test_switching_to_the_demo_ends_one_viewer_and_starts_one():
    window = Window()
    window.session.start()
    window.session.restart(demo=True)
    window.session.restart(demo=False)
    window.session.restart(demo=True)                   # the last word counts
    assert len(window.started) == 1 and len(window.signals) == 1
    window.session.child_exited(0)
    assert window.started == [[CORE], [CORE, "--demo"]] and window.quits == 0


@pytest.mark.parametrize("ask, after", [("restart", 2), ("request_quit", 1)])
def test_what_is_asked_while_the_viewer_is_being_started_waits_until_it_has(ask, after):
    window = Window(at_once=False)
    assert window.session.start()
    getattr(window.session, ask)()
    assert window.signals == [] and window.quits == 0
    window.done(77, None)
    assert window.signals == [(77, signal.SIGTERM)]
    window.session.child_exited(0)
    assert len(window.started) == after and window.quits == (ask == "request_quit")


def test_a_viewer_that_cannot_be_started_is_said_so_and_not_tried_for_ever():
    window = Window(at_once=False)
    window.session.start()
    window.session.restart()
    window.done(None, RuntimeError("exec format error"))
    assert window.stopped == ["could not be started: exec format error"] and len(window.started) == 1
    window.session.start()
    window.session.request_quit()
    window.done(None, RuntimeError("exec format error"))
    assert window.quits == 1


def test_closing_with_no_viewer_to_wait_for_closes_at_once():
    window = Window()
    assert not window.session.request_quit() and window.quits == 1


def test_the_window_points_at_the_log_the_viewer_writes(monkeypatch, tmp_path):
    from linux_desktop import LinuxDesktop
    for state in ("", "relative", str(tmp_path / "state")):
        monkeypatch.setenv("XDG_STATE_HOME", state)
        wanted = LinuxDesktop().app_log_dir("agent-grange-viz") / "agent-grange-viz.log"
        assert log_path({"XDG_STATE_HOME": state}, Path.home(), None) == wanted
    assert log_path({}, Path.home(), Path("/src")) == Path("/src/logs/agent-grange-viz.log")
    assert b"/src/a.log" in stopped_text("exited with code 1", Path("/src/a.log"))
