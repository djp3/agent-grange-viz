# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""Linux's side of desktop.py. Nothing here needs Linux to run."""
import subprocess
import sys
from pathlib import Path

import pytest

import linux_desktop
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


@pytest.mark.parametrize("frozen, env, expected", [
    (True, {"LD_LIBRARY_PATH": "/app/_internal"}, None),
    (True, {"LD_LIBRARY_PATH": "/app/_internal", "LD_LIBRARY_PATH_ORIG": "/opt/mine"}, "/opt/mine"),
    (True, {}, None),
    (False, {"LD_LIBRARY_PATH": "/opt/mine"}, "/opt/mine"),          # from a checkout it is the user's own
])
def test_programs_the_packaged_app_starts_use_the_systems_libraries(frozen, env, expected):
    """The packaged app is started with its own libraries first on the path, and secret-tool,
    started from here, is the system's: it gets the path from before."""
    code = (f"import os, sys; sys.frozen = {frozen}; import linux_desktop\n"
            "print(os.environ.get('LD_LIBRARY_PATH'), 'LD_LIBRARY_PATH_ORIG' in os.environ)")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                          cwd=Path(linux_desktop.__file__).parent, env={"PATH": "/usr/bin:/bin", **env})
    assert done.stdout.strip() == f"{expected} False", done.stderr


# ---- the secrets the viewer keeps for itself: the desktop's keyring ---------------------------------
REAL_READ_SECRET, REAL_KEEP_SECRET = linux_desktop.read_secret, linux_desktop.keep_secret   # conftest bars the module's
NAME = "sign-key/mira-reader"


def _secret_tool(monkeypatch, code=0, out="", there=True):
    calls = []

    def run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return subprocess.CompletedProcess(cmd, code, out, "")
    monkeypatch.setattr(linux_desktop.subprocess, "run", run)
    monkeypatch.setattr(linux_desktop, "secret_tool", lambda: linux_desktop.SECRET_TOOL if there else "")
    return calls


def test_a_secret_goes_to_the_keyring_on_standard_input_never_on_a_command_line(monkeypatch):
    calls = _secret_tool(monkeypatch)
    assert REAL_KEEP_SECRET(NAME, "pâté words") == ""
    [(cmd, kwargs)] = calls
    assert cmd == ["/usr/bin/secret-tool", "store", "--label", f"agent-grange-viz: {NAME}",
                   "service", "agent-grange-viz", "account", NAME]
    assert kwargs["input"] == "pâté words" and "pâté" not in " ".join(cmd)


def test_a_secret_is_read_back_from_the_keyring(monkeypatch):
    calls = _secret_tool(monkeypatch, out="pâté words\n")
    assert REAL_READ_SECRET(NAME) == (("pâté words",), "")
    assert calls[0][0] == ["/usr/bin/secret-tool", "lookup", "service", "agent-grange-viz", "account", NAME]
    _secret_tool(monkeypatch, code=1)
    assert REAL_READ_SECRET(NAME) == ((), "the keyring holds none")
    _secret_tool(monkeypatch, code=0, out="")
    assert REAL_READ_SECRET(NAME) == ((), "the keyring holds none")


def test_without_secret_tool_there_is_nowhere_to_keep_a_secret_and_the_desktop_says_so(monkeypatch):
    calls = _secret_tool(monkeypatch, there=False)
    assert "secret-tool is not installed" in REAL_KEEP_SECRET(NAME, "hay")
    assert REAL_READ_SECRET(NAME) == ((), "secret-tool is not installed")
    assert calls == [] and LinuxDesktop().secret_store == ""
    _secret_tool(monkeypatch)
    assert LinuxDesktop().secret_store == "your keyring"


def test_the_keyring_refusing_or_a_bad_name_is_said_not_raised(monkeypatch):
    calls = _secret_tool(monkeypatch, code=1)
    assert REAL_KEEP_SECRET(NAME, "hay") == "the keyring would not take it"
    assert REAL_KEEP_SECRET("two words", "hay") != "" and REAL_KEEP_SECRET(NAME, "") != ""
    assert REAL_READ_SECRET("two words")[0] == () and len(calls) == 1


def test_a_linux_desktop_keeps_secrets_through_the_two_functions_and_a_test_cannot_reach_them():
    with pytest.raises(pytest.fail.Exception):
        LinuxDesktop().read_secret(NAME)
    with pytest.raises(pytest.fail.Exception):
        LinuxDesktop().keep_secret(NAME, "hay")
