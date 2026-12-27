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


ROOT = Path(linux_desktop.__file__).parent


def _secret_tool(monkeypatch, code=0, out=b"", there=True, err=b""):
    calls = []

    def run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return subprocess.CompletedProcess(cmd, code, out, err)
    monkeypatch.setattr(linux_desktop.subprocess, "run", run)
    monkeypatch.setattr(linux_desktop, "secret_tool", lambda: linux_desktop.SECRET_TOOL if there else "")
    return calls


def test_a_secret_goes_to_the_keyring_on_standard_input_never_on_a_command_line(monkeypatch):
    calls = _secret_tool(monkeypatch)
    assert REAL_KEEP_SECRET(NAME, "pâté words") == ""
    [(cmd, kwargs)] = calls
    assert cmd == ["/usr/bin/secret-tool", "store", "--label", f"agent-grange-viz: {NAME}",
                   "service", "agent-grange-viz", "account", NAME]
    assert kwargs["input"] == "pâté words".encode("utf-8") and "pâté" not in " ".join(cmd)
    assert "text" not in kwargs and "encoding" not in kwargs    # bytes, as given: no locale has a say


def test_a_secret_is_read_back_from_the_keyring(monkeypatch):
    calls = _secret_tool(monkeypatch, out="pâté words".encode("utf-8"))
    assert REAL_READ_SECRET(NAME) == (("pâté words",), "")
    assert calls[0][0] == ["/usr/bin/secret-tool", "lookup", "service", "agent-grange-viz", "account", NAME]
    assert "text" not in calls[0][1] and "encoding" not in calls[0][1]
    _secret_tool(monkeypatch, code=1)
    assert REAL_READ_SECRET(NAME) == ((), "the keyring holds none")
    _secret_tool(monkeypatch, code=0, out=b"")
    assert REAL_READ_SECRET(NAME) == ((), "the keyring holds none")


def _a_python_of_its_own(tmp_path, body: str, **env) -> str:
    """What `body` prints, run in a Python of its own whose secret-tool is a stand-in that keeps
    what it is given in a file beside itself. The locale it runs under is the test's to say."""
    tool = tmp_path / "secret-tool"
    tool.write_text('#!/bin/sh\ncase "$1" in\n  store) cat > "$0.kept" ;;\n'
                    '  lookup) [ -f "$0.kept" ] && cat "$0.kept" ;;\nesac\n')
    tool.chmod(0o755)
    code = f"import linux_desktop\nlinux_desktop.SECRET_TOOL = {str(tool)!r}\nNAME = {NAME!r}\n" + body
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, encoding="utf-8", cwd=ROOT, timeout=60,
                          env={"PATH": "/usr/bin:/bin", "PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0", **env})
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def test_a_secret_is_kept_and_read_as_utf8_whatever_the_locale_writes_text_in(tmp_path):
    """A locale that has no "â" and no "牧" (C writes ASCII alone) is not asked: the secret
    is its UTF-8 on the way in and on the way out."""
    secret = "pâté 牧场"
    body = (f"print(ascii((linux_desktop.keep_secret(NAME, {secret!a}), linux_desktop.read_secret(NAME))))")
    assert _a_python_of_its_own(tmp_path, body, LC_ALL="C") == ascii(("", ((secret,), "")))
    assert (tmp_path / "secret-tool.kept").read_bytes() == secret.encode("utf-8")


@pytest.mark.parametrize("code, err", [
    (1, b"secret-tool: Cannot autolaunch D-Bus without X11 $DISPLAY\n"),     # no session to ask
    (1, b"secret-tool: The name org.freedesktop.secrets was not provided by any .service files\n"),
    (1, b"secret-tool: secret does not contain a textual password\n"),
    (2, b"usage: secret-tool lookup attribute value ...\n"), (2, b""), (-9, b""), (127, b"")])
def test_a_keyring_that_cannot_be_asked_is_not_one_that_holds_none(monkeypatch, code, err):
    """secret-tool ends with 1 and says nothing when there is no such secret. Anything else is
    a keyring that did not give it: the secret may well be there, and is not to be asked for
    again as if it were not."""
    _secret_tool(monkeypatch, code=code, err=err, out=b"")
    assert REAL_READ_SECRET(NAME) == ((), "the keyring would not give it")
    _secret_tool(monkeypatch, code=1, err=b" \n")
    assert REAL_READ_SECRET(NAME) == ((), "the keyring holds none")


@pytest.mark.parametrize("secret", ["hay\n", "hay\n\n", "\n", "a\rb", "a\r\nb", " hay ", "hay\t"])
def test_a_secret_comes_back_as_it_was_kept_to_its_last_character(tmp_path, secret):
    """secret-tool ends what it writes with a line feed for a terminal and not for a program:
    one at the end of what is read is the secret's own, and is left on it."""
    body = (f"print(ascii((linux_desktop.keep_secret(NAME, {secret!a}), linux_desktop.read_secret(NAME))))")
    assert _a_python_of_its_own(tmp_path, body) == ascii(("", ((secret,), "")))


def test_a_secret_longer_than_secret_tool_reads_is_refused_unrun(monkeypatch):
    """secret-tool reads 8192 bytes of a secret (read_password_stdin, in libsecret's
    tool/secret-tool.c), keeps those and ends well: the first part of a longer one would be
    kept in place of the secret there, and the viewer told it was kept."""
    calls = _secret_tool(monkeypatch)
    assert REAL_KEEP_SECRET(NAME, "h" * 8192) == ""
    [(_, kwargs)] = calls
    assert len(kwargs["input"]) == 8192
    assert REAL_KEEP_SECRET(NAME, "h" * 8193) == "it is too long to keep"
    assert REAL_KEEP_SECRET(NAME, "牧" * 2731) == "it is too long to keep"      # 8193 bytes, not 2731 characters
    assert len(calls) == 1


def test_a_secret_that_cannot_be_written_and_an_item_that_is_not_text_are_said_not_raised(monkeypatch):
    calls = _secret_tool(monkeypatch)
    assert REAL_KEEP_SECRET(NAME, "hay\ud800") == "it holds a character that cannot be written"
    assert calls == []
    _secret_tool(monkeypatch, out=b"caf\xc3")              # cut in the middle of a character
    assert REAL_READ_SECRET(NAME) == ((), "what the keyring holds is not text")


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


@pytest.mark.parametrize("name", ["--help", "-a", "--all", "-", "", "two words", "a" * 201])
def test_a_name_secret_tool_would_read_as_an_option_is_refused_unrun(monkeypatch, name):
    """`secret-tool lookup service agent-grange-viz account --help` prints its help and ends
    well: the help would come back as the secret."""
    calls = _secret_tool(monkeypatch, out=b"Usage: secret-tool ...")
    assert REAL_READ_SECRET(name) == ((), "not a name a secret is kept under")
    assert REAL_KEEP_SECRET(name, "hay") == "that is not a name a secret can be kept under"
    assert calls == []


def test_a_linux_desktop_keeps_secrets_through_the_two_functions_and_a_test_cannot_reach_them():
    with pytest.raises(pytest.fail.Exception):
        LinuxDesktop().read_secret(NAME)
    with pytest.raises(pytest.fail.Exception):
        LinuxDesktop().keep_secret(NAME, "hay")
