# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""
What agent-grange-viz needs from the computer it runs on, behind one interface.

The viewer is the same everywhere: it reads the grange's local port and draws. The little that
differs from one system to another is here: where the packaged app keeps its files, what the
app's own window sends the viewer to end it, and what to call the computer on screen. Each
system has one implementation:

  mac_desktop      ~/Library, "Mac"
  linux_desktop    the XDG folders, "computer"

Shared code asks current() and never looks at sys.platform itself (tests/test_desktop.py holds
every module to that). A platform module imports nothing of agent-grange-viz's but this one.
Another system, Windows say, is a third module beside the two, named in current():
DEVELOPMENT.md lists what else it brings. agent-farm and agent-frolic have the same file, each
with what it needs.
"""
from __future__ import annotations

import signal
import sys
from abc import ABC, abstractmethod
from pathlib import Path


class Desktop(ABC):
    """The computer agent-grange-viz runs on. Stateless: current() makes a new one whenever asked."""

    computer: str = ""          # what to call it: "agent-farm on this Mac"

    @abstractmethod
    def app_log_dir(self, app: str) -> Path:
        """Where the packaged app keeps its log (a checkout keeps it next to the code)."""

    @abstractmethod
    def app_data_dir(self, app: str) -> Path:
        """Where the packaged app keeps its settings."""

    def quit_signals(self) -> tuple[signal.Signals, ...]:
        """What a window that closes sends the viewer, and a terminal that does: it is to end
        cleanly on each. SIGHUP is Unix's, and is not even a name on a system without it."""
        return tuple(getattr(signal, name) for name in ("SIGTERM", "SIGHUP") if hasattr(signal, name))


def current() -> Desktop:
    """This computer's Desktop. The platform modules are imported here, when first asked for,
    since each imports this one. A system without one is said so, not taken for another."""
    if sys.platform == "darwin":
        from mac_desktop import MacDesktop
        return MacDesktop()
    if sys.platform == "linux":
        from linux_desktop import LinuxDesktop
        return LinuxDesktop()
    raise RuntimeError(f"agent-grange-viz has no Desktop for {sys.platform!r} (desktop.py says how to add one)")


def here() -> str:
    """This computer, as a sentence says it: "this Mac"."""
    return f"this {current().computer}"
