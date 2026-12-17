# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""Linux's side of desktop.py: the XDG folders."""
from __future__ import annotations

import os
from pathlib import Path

import desktop


def xdg_folder(name: str, otherwise: str) -> Path:
    """A folder the XDG rules name by a variable. They say a path that is not absolute is to be
    ignored, as one that is not set."""
    value = os.environ.get(name, "")
    return Path(value) if os.path.isabs(value) else Path.home() / otherwise


class LinuxDesktop(desktop.Desktop):
    computer = "computer"

    def app_log_dir(self, app: str) -> Path:
        return xdg_folder("XDG_STATE_HOME", ".local/state") / app

    def app_data_dir(self, app: str) -> Path:
        return xdg_folder("XDG_CONFIG_HOME", ".config") / app
