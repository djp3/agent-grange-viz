# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""What differs between the Mac and Linux sits behind desktop.py: one Desktop for each, picked
by current(), and no other module looks at the platform itself."""
import ast
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

import agentrow
import desktop
import hints
import linux_desktop
import mac_desktop
import news
import panels
import raw
import stack
from demo import DemoSource
from desktop import current                        # the real one: conftest.py pins the one the app asks
from standins import healthy, today

ROOT = Path(__file__).resolve().parent.parent
PLATFORM_MODULES = {"desktop.py", "mac_desktop.py", "linux_desktop.py"}


@pytest.mark.parametrize("platform, kind, computer", [
    ("darwin", mac_desktop.MacDesktop, "Mac"), ("linux", linux_desktop.LinuxDesktop, "computer")])
def test_current_is_this_platforms_desktop_and_each_is_complete(monkeypatch, platform, kind, computer):
    """Each implements the whole interface: one with a method left out could not be made."""
    monkeypatch.setattr(sys, "platform", platform)
    here = current()
    assert type(here) is kind and here.computer == computer
    monkeypatch.setattr(desktop, "current", current)
    assert desktop.here() == f"this {computer}"


def test_a_platform_without_a_desktop_is_said_so_and_not_taken_for_another(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(RuntimeError, match="no Desktop for 'win32'"):
        current()


def test_no_module_but_the_platform_ones_looks_at_the_platform():
    """A check anywhere else is a difference the interface does not cover yet: it belongs in
    Desktop, with the Mac's answer and Linux's in their modules. A signal's name is one too:
    Windows has no SIGHUP, and naming it there ends the program."""
    found = []
    for path in sorted(ROOT.glob("*.py")):
        if path.name in PLATFORM_MODULES:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), str(path))):
            if isinstance(node, ast.Attribute) and ast.unparse(node) in ("sys.platform", "os.name", "os.uname",
                                                                         "platform.system", "signal.SIGHUP"):
                found.append(f"{path.name}:{node.lineno}")
    assert found == []


def test_the_platform_modules_import_nothing_of_the_viewers_but_the_interface():
    ours = {path.stem for path in ROOT.glob("*.py")}
    for name in PLATFORM_MODULES:
        nodes = list(ast.walk(ast.parse((ROOT / name).read_text(encoding="utf-8"))))
        imported = {alias.name.split(".")[0] for node in nodes if isinstance(node, ast.Import) for alias in node.names}
        imported |= {node.module.split(".")[0] for node in nodes if isinstance(node, ast.ImportFrom) and node.module}
        assert imported & ours <= {"desktop", "mac_desktop", "linux_desktop"}, name


def test_the_package_holds_every_module_of_the_viewer():
    """They lie flat beside main.py, and the spec names each."""
    spec = (ROOT / "packaging" / "agent-grange-viz-core.spec").read_text()
    missing = [path.stem for path in ROOT.glob("*.py") if path.stem != "main" and f'"{path.stem}"' not in spec]
    assert missing == []


@pytest.mark.parametrize("platform, logs, data", [
    ("darwin", "Library/Logs/agent-grange-viz", "Library/Application Support/agent-grange-viz"),
    ("linux", ".local/state/agent-grange-viz", ".config/agent-grange-viz")])
def test_the_packaged_app_loads_and_keeps_its_files_where_the_platform_says(tmp_path, platform, logs, data):
    """The settings ask where they go while they are being loaded, and only in the packaged app
    (sys.frozen), which no other test runs as: a process of its own pretends to be one, on each
    platform in turn. What looks at the platform as it is loaded, to use a part of Python only
    that system has, is loaded before."""
    code = ("import asyncio, subprocess, textual, textual.app, sys\n"
            f"sys.platform = {platform!r}; sys.frozen = True\n"
            "import apppaths, settings, main\n"
            "print(apppaths.log_file().parent); print(settings.Settings.path().parent)\n")
    env = {"HOME": str(tmp_path), "PATH": os.defpath}
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT, env=env, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [str(tmp_path / logs), str(tmp_path / data)]


def test_nothing_on_the_screen_calls_a_computer_a_mac_where_it_is_not_one(monkeypatch):
    """What the window says of the computer it runs on comes from desktop.here(). No tip, no
    diagnosis and no pane names a Mac by itself."""
    monkeypatch.setattr(desktop, "current", linux_desktop.LinuxDesktop)
    snap = today([healthy("alice", bound=True)], has_mesh=True)
    columns = stack.build(snap, False)
    keys = [f"layer:{layer}" for layer in ("headscale", *stack.LAYERS, "verdict")] + \
           [f"{kind}:{c.key}" for kind in ("head", *stack.LAYERS, "verdict") for c in columns]
    said = " ".join(stack.tip_for(snap, columns, key).plain for key in keys) + stack.diagnosis(columns, snap, 300).plain
    assert said and "Mac" not in said


def test_nor_does_the_strip_a_pane_a_panel_or_the_bar_of_keys(monkeypatch):
    """The agents' strip and its tips, the pane of lead agents and its tip, the raw gossip pane,
    the two panels and the bar of keys, of the demo's team and of a grange with nothing to show:
    a teammate's computer is not known to be a Mac either."""
    monkeypatch.setattr(desktop, "current", linux_desktop.LinuxDesktop)
    quiet = today([healthy("alice", bound=True)], has_mesh=True)
    for snap in (DemoSource(start=165.0).snapshot(), quiet):
        picked = snap.leads[0].name if snap.leads else None
        said = [agentrow.draw(snap, picked, 150, agentrow.View()).plain, news.tip(snap.demo).plain,
                raw.draw(snap, picked, None, 60).plain, hints.foot(False, snap.demo, 200, True, True).plain]
        said += [agentrow.tip_for(snap, key).plain for key in
                 ["layer:agents", "all", "more:2", "more:-1"] + [f"lead:{lead.name}" for lead in snap.leads]]
        said += [t.plain for t in news.draw(snap, picked, 150, 20)]
        said += [t.plain for panel in (panels.liveness, panels.tailnet) for t in panel(snap, 72, 11)]
        assert all(said) and "Mac" not in " ".join(said)


# ---- the secrets the viewer keeps for itself: the Mac's Keychain -------------------------------------
REAL_READ_SECRET, REAL_KEEP_SECRET = mac_desktop.read_secret, mac_desktop.keep_secret   # conftest bars the module's
NAME = "sign-key/mira-reader"


def _security(monkeypatch, code=0, out=""):
    calls = []

    def run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return subprocess.CompletedProcess(cmd, code, out, "")
    monkeypatch.setattr(mac_desktop.subprocess, "run", run)
    return calls


def test_a_secret_goes_to_security_on_its_standard_input_as_hex_never_on_a_command_line(monkeypatch):
    calls = _security(monkeypatch)
    secret = 'pâté "quoted" \\back; rm -rf'
    assert REAL_KEEP_SECRET(NAME, secret) == ""
    [(cmd, kwargs)] = calls
    assert cmd == ["/usr/bin/security", "-i"]             # nothing of the secret, in any form
    assert kwargs["input"] == f"add-generic-password -U -s agent-grange-viz -a {NAME} -X {secret.encode().hex()}\n"
    assert kwargs["input"].count("\n") == 1 and "pâté" not in kwargs["input"]


@pytest.mark.parametrize("name", ["", "two words", 'a"b', "a;b", "a\nb", "a\\b", "$HOME", "ü", "a" * 201,
                                  "-a", "--help", "-", "/etc", ".hidden"])
def test_a_name_that_would_not_go_into_a_command_as_one_word_is_refused_unrun(monkeypatch, name):
    """Nor one a command could take for an option of its own: a name begins with a letter or a digit."""
    calls = _security(monkeypatch)
    assert REAL_KEEP_SECRET(name, "hay") != "" and REAL_READ_SECRET(name)[0] == ()
    assert REAL_KEEP_SECRET(NAME, "") != ""               # and nothing is not a secret
    assert calls == []
    assert REAL_KEEP_SECRET("a" * 200, "hay") == "" and REAL_KEEP_SECRET("7/a-b.c", "hay") == ""
    assert len(calls) == 2                                # the longest name, and every character one may hold


def test_a_secret_too_long_for_one_line_of_securitys_is_refused_unrun(monkeypatch):
    """`security -i` takes 4095 characters of a line and runs the rest as another command: the
    first part of a longer secret would be kept, in place of the one there, and the rest fail."""
    calls = _security(monkeypatch)
    room = (4095 - len(f"add-generic-password -U -s agent-grange-viz -a {NAME} -X \n")) // 2
    assert room > 1900
    assert REAL_KEEP_SECRET(NAME, "h" * room) == ""
    [(_, kwargs)] = calls
    assert len(kwargs["input"]) <= 4095 and kwargs["input"].count("\n") == 1
    assert REAL_KEEP_SECRET(NAME, "h" * (room + 1)) == "it is too long to keep"
    assert REAL_KEEP_SECRET(NAME, "牧" * (room // 3 + 1)) == "it is too long to keep"    # bytes, not characters
    assert REAL_KEEP_SECRET("a" * 200, "h" * 1900) == ""                                # the longest name has room
    assert len(calls) == 2


@pytest.mark.skipif(not os.access(mac_desktop.SECURITY, os.X_OK), reason="the Mac's security tool is not here")
def test_the_line_security_takes_is_as_long_as_the_viewer_holds_it_to():
    """Its `error` command says the words for an error's number and reads no keychain. A line
    of the most characters is one command; two more and what is past them is another."""
    def said(length):
        line = "error " + "0" * (length - 7) + "\n"
        assert len(line) == length
        done = subprocess.run([mac_desktop.SECURITY, "-i"], input=line, capture_output=True, text=True, timeout=30)
        return done.stdout + done.stderr
    assert "unknown command" not in said(mac_desktop.SECURITY_LINE_MOST)
    assert "unknown command" in said(mac_desktop.SECURITY_LINE_MOST + 2)


def test_a_secret_that_cannot_be_written_is_said_not_raised(monkeypatch):
    calls = _security(monkeypatch)
    assert REAL_KEEP_SECRET(NAME, "hay\ud800") == "it holds a character that cannot be written"
    assert calls == []


def test_keeping_a_secret_says_when_the_keychain_would_not_take_it(monkeypatch):
    _security(monkeypatch, code=2)
    assert REAL_KEEP_SECRET(NAME, "hay") == "the Keychain would not take it"

    def gone(cmd, **kwargs):
        raise FileNotFoundError(cmd[0])
    monkeypatch.setattr(mac_desktop.subprocess, "run", gone)
    assert REAL_KEEP_SECRET(NAME, "hay") == "the security tool is missing"
    assert REAL_READ_SECRET(NAME) == ((), "the security tool is missing")

    def silent(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])
    monkeypatch.setattr(mac_desktop.subprocess, "run", silent)
    assert REAL_KEEP_SECRET(NAME, "hay") == "the Keychain did not answer"
    assert REAL_READ_SECRET(NAME) == ((), "the Keychain did not answer")


def test_keeping_a_secret_waits_for_the_keychain_as_long_as_reading_one_does(monkeypatch):
    """A locked Keychain asks for its password before either, and the user is given the same
    time to type it: two minutes, where keeping once gave up after half of one."""
    calls = _security(monkeypatch, out="hay\n")
    assert REAL_KEEP_SECRET(NAME, "hay") == "" and REAL_READ_SECRET(NAME) == (("hay",), "")
    assert [kwargs["timeout"] for _, kwargs in calls] == [120, 120]
    assert mac_desktop.KEYCHAIN_TIMEOUT_S == 120 and not hasattr(mac_desktop, "SECRET_TIMEOUT_S")


def test_a_secret_is_read_back_in_each_form_security_may_print_it(monkeypatch):
    calls = _security(monkeypatch, out="plain ascii words\n")
    assert REAL_READ_SECRET(NAME) == (("plain ascii words",), "")
    assert calls[0][0] == ["/usr/bin/security", "find-generic-password", "-s", "agent-grange-viz", "-a", NAME, "-w"]
    _security(monkeypatch, out="pâté 牧场".encode().hex() + "\n")       # not plain ASCII: printed as hex
    forms, why = REAL_READ_SECRET(NAME)
    assert forms == ("pâté 牧场".encode().hex(), "pâté 牧场") and why == ""
    _security(monkeypatch, out="6869\n")                               # hex digits that may be the secret itself
    assert REAL_READ_SECRET(NAME)[0] == ("6869", "hi")
    _security(monkeypatch, out="cafe\n")                               # hex that is not text: the one form
    assert REAL_READ_SECRET(NAME)[0] == ("cafe",)
    _security(monkeypatch, out="abc\n")                                # an odd count is not hex of anything
    assert REAL_READ_SECRET(NAME)[0] == ("abc",)


def test_no_secret_kept_and_a_keychain_that_would_not_give_it_are_told_apart(monkeypatch):
    _security(monkeypatch, code=44)
    assert REAL_READ_SECRET(NAME) == ((), "the Keychain holds none")
    for nothing in ("\n", ""):                            # an item that is there with nothing in it
        _security(monkeypatch, out=nothing)
        assert REAL_READ_SECRET(NAME) == ((), "the Keychain holds none")
    _security(monkeypatch, code=51)
    assert REAL_READ_SECRET(NAME) == ((), "the Keychain would not give it")


def test_the_mac_keeps_secrets_in_the_keychain_and_a_test_cannot_reach_it():
    mac = mac_desktop.MacDesktop()
    assert mac.secret_store == "the Keychain"
    with pytest.raises(pytest.fail.Exception):
        mac.read_secret(NAME)
    with pytest.raises(pytest.fail.Exception):
        mac.keep_secret(NAME, "hay")


def test_a_desktop_with_no_store_says_there_is_nowhere_to_keep_a_secret():
    """What a system's Desktop says until it has one: nothing is kept, and nothing is claimed."""
    class Bare(desktop.Desktop):
        def app_log_dir(self, app):
            return Path(app)

        def app_data_dir(self, app):
            return Path(app)

    bare = Bare()
    assert bare.secret_store == "" and bare.read_secret(NAME) == ((), "there is nowhere on this system that keeps one")
    assert bare.keep_secret(NAME, "hay") == "there is nowhere on this system for the viewer to keep it"


def test_a_system_without_sighup_is_left_with_the_signals_it_has(monkeypatch):
    here = mac_desktop.MacDesktop()
    assert here.quit_signals() == (signal.SIGTERM, signal.SIGHUP)
    monkeypatch.delattr(signal, "SIGHUP")
    assert here.quit_signals() == (signal.SIGTERM,)
