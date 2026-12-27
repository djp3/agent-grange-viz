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


def test_a_system_without_sighup_is_left_with_the_signals_it_has(monkeypatch):
    here = mac_desktop.MacDesktop()
    assert here.quit_signals() == (signal.SIGTERM, signal.SIGHUP)
    monkeypatch.delattr(signal, "SIGHUP")
    assert here.quit_signals() == (signal.SIGTERM,)
