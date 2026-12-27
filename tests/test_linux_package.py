# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Linux package: what it asks for, and, on Linux, the package itself, built and unpacked."""
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import linux_desktop

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / "VERSION").read_text().strip()


def control() -> dict[str, list[str]]:
    fields = dict(line.split(": ", 1) for line in (ROOT / "packaging/debian/control").read_text().splitlines()
                  if ": " in line and not line.startswith(" "))
    return {name: [one.strip() for one in value.split(",")] for name, value in fields.items()}


def test_the_package_asks_for_what_its_window_is_made_with():
    asks = control()
    assert {"python3", "python3-gi", "gir1.2-gtk-4.0", "gir1.2-vte-3.91"} <= set(asks["Depends"])
    host = (ROOT / "linux" / "host.py").read_text()
    assert 'require_version("Gtk", "4.0")' in host and 'require_version("Vte", "3.91")' in host
    assert asks["Maintainer"] == ["djp3"]


def test_the_package_asks_for_the_tool_that_reaches_the_keyring():
    """secret-tool is libsecret-tools', which a new Ubuntu does not have. The package recommends
    it, so that it comes along unless it is turned away: the viewer runs without it, and
    says then that it has nowhere to keep a passphrase."""
    asks = control()
    assert asks["Recommends"] == ["libsecret-tools"] and "libsecret-tools" not in asks["Depends"]
    assert linux_desktop.SECRET_TOOL == "/usr/bin/secret-tool"


def test_the_menu_entry_and_the_window_have_one_name():
    """The entry's file, its StartupWMClass and the window's id: a dock ties the two by them."""
    entry, = (ROOT / "linux").glob("*.desktop")
    app_id = re.search(r'^APP_ID = "(.*)"$', (ROOT / "linux" / "host.py").read_text(), re.MULTILINE)[1]
    assert entry.stem == app_id == "net.djp3.agent-grange-viz"
    assert f"StartupWMClass={app_id}\n" in entry.read_text()


# ---- the package itself ------------------------------------------------------------------

on_linux = pytest.mark.skipif(sys.platform != "linux" or shutil.which("dpkg-deb") is None,
                              reason="the package is built on Linux")


@pytest.fixture(scope="module")
def unpacked(tmp_path_factory):
    folder = tmp_path_factory.mktemp("deb")
    subprocess.run([str(ROOT / "scripts/build_deb.sh")], cwd=ROOT, check=True, timeout=900,
                   env={**os.environ, "AGENT_GRANGE_VIZ_DIST_DIR": str(folder), "PYTHON": sys.executable,
                        "ANY_ARCH": "1"})
    package, = folder.glob(f"agent-grange-viz_{VERSION}_*.deb")
    subprocess.run(["dpkg-deb", "-x", str(package), str(folder / "root")], check=True)
    fields = subprocess.run(["dpkg-deb", "-f", str(package)], check=True, capture_output=True, text=True).stdout
    return folder / "root", fields


@on_linux
def test_the_package_is_this_version_and_holds_the_app_its_command_and_its_menu_entry(unpacked):
    root, fields = unpacked
    machine = subprocess.run(["dpkg", "--print-architecture"], capture_output=True, text=True).stdout.strip()
    assert f"Version: {VERSION}\n" in fields and f"Architecture: {machine}\n" in fields
    entry = (root / "usr/share/applications/net.djp3.agent-grange-viz.desktop").read_text()
    command, = shlex.split(re.search(r"^Exec=(.*)$", entry, re.MULTILINE)[1])
    launcher = root / command.lstrip("/")
    assert os.access(launcher, os.X_OK)
    named = [word for word in shlex.split(launcher.read_text(), comments=True) if word.startswith("/usr/lib/")]
    assert len(named) == 2 and all(os.access(root / path.lstrip("/"), os.X_OK) for path in named), named
    assert (root / "usr/lib/agent-grange-viz/VERSION").read_text().strip() == VERSION


@on_linux
def test_the_icon_is_in_a_folder_the_systems_theme_looks_in(unpacked):
    root, _ = unpacked
    icon, = (root / "usr/share/icons/hicolor").rglob("agent-grange-viz.png")
    folder = icon.parent.relative_to(root / "usr/share/icons/hicolor").as_posix()
    theme = Path("/usr/share/icons/hicolor/index.theme").read_text()
    assert f"[{folder}]" in theme, folder


@on_linux
def test_the_license_and_the_notice_go_with_it(unpacked):
    doc = unpacked[0] / "usr/share/doc/agent-grange-viz"
    assert (doc / "copyright").read_text() == (ROOT / "LICENSE").read_text() and (doc / "NOTICE").is_file()


@on_linux
def test_the_core_starts_from_where_the_package_puts_it_and_is_whole(unpacked, tmp_path):
    root, _ = unpacked
    core = root / "usr/lib/agent-grange-viz/agent-grange-viz-core/agent-grange-viz-core"
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "LANG": "C.UTF-8"}
    done = subprocess.run([str(core), "--selfcheck"], capture_output=True, text=True, env=env, timeout=120)
    assert done.returncode == 0 and f"agent-grange-viz {VERSION}: self-check passed" in done.stdout, done.stderr
