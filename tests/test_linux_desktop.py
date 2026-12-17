# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""Linux's side of desktop.py. Nothing here needs Linux to run."""
from pathlib import Path

import pytest

from linux_desktop import LinuxDesktop


def test_the_files_go_where_the_xdg_variables_say(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    assert LinuxDesktop().app_data_dir("app") == tmp_path / "config" / "app"
    assert LinuxDesktop().app_log_dir("app") == tmp_path / "state" / "app"


@pytest.mark.parametrize("value", [None, "", "relative/path"])
def test_a_variable_that_names_no_absolute_folder_is_ignored(monkeypatch, value):
    for name in ("XDG_CONFIG_HOME", "XDG_STATE_HOME"):
        monkeypatch.delenv(name, raising=False) if value is None else monkeypatch.setenv(name, value)
    assert LinuxDesktop().app_data_dir("app") == Path.home() / ".config" / "app"
    assert LinuxDesktop().app_log_dir("app") == Path.home() / ".local" / "state" / "app"
