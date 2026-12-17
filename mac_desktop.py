# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Mac's side of desktop.py: ~/Library."""
from __future__ import annotations

from pathlib import Path

import desktop


class MacDesktop(desktop.Desktop):
    computer = "Mac"

    def app_log_dir(self, app: str) -> Path:
        return Path.home() / "Library" / "Logs" / app

    def app_data_dir(self, app: str) -> Path:
        return Path.home() / "Library" / "Application Support" / app
