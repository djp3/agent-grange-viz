# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""
What agent-grange-viz needs from the computer it runs on, behind one interface.

The viewer is the same everywhere: it reads the grange's API and draws. The little that
differs from one system to another is here: where the packaged app keeps its files, what the
app's own window sends the viewer to end it, what to call the computer on screen, and where a
secret is kept: the passphrase of the key the viewer signs with, which goes in no file of the
viewer's. Each system has one implementation:

  mac_desktop      ~/Library, "Mac", the Keychain
  linux_desktop    the XDG folders, "computer", the desktop's keyring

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

    secret_store: str = ""      # where keep_secret() keeps one ("the Keychain"); "" for nowhere

    def read_secret(self, name: str) -> tuple[tuple[str, ...], str]:
        """A secret the viewer kept under this name with keep_secret(), from the system's own
        store: (the forms it may have come back in, why not), the first empty when there is
        none. More than one form when the store may have written the secret another way than
        it was given; the caller tries each. The store may ask the user first, so never on
        the thread that draws."""
        return (), "there is nowhere on this system that keeps one"

    def keep_secret(self, name: str, secret: str) -> str:
        """Keep a secret under a name in the system's own store, in place of the one already
        there: "" when it is kept, else why not. The secret is never put on a command line,
        where any program could read it. Never on the thread that draws."""
        return "there is nowhere on this system for the viewer to keep it"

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
