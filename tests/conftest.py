# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared test setup: no test ever touches the real settings, none reads the grange that the
shell it is run from names, none reaches the network, and none reaches the Keychain or a
keyring. A grange or a Docker a test talks to is a stand-in on this machine (standins.py)."""
import socket

import pytest

import desktop
import linux_desktop
import mac_desktop

LOOPBACK = ("127.0.0.1", "localhost", "::1")


@pytest.fixture(autouse=True)
def one_platform(monkeypatch):
    """The shared code is tested as it is on the Mac, whichever system the tests run on, so that
    what it says on screen can be written down in them. What differs on Linux is tested in
    test_linux_desktop.py, and the choice between the two in test_desktop.py."""
    monkeypatch.setattr(desktop, "current", mac_desktop.MacDesktop)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """Settings are read from and written to a folder of the test's own, and no grange is named
    for the run unless the test names one: AGENT_GRANGE_VIZ_GRANGE may be set in the shell the
    tests are run from, for the viewer, and is not for them."""
    monkeypatch.setenv("AGENT_GRANGE_VIZ_SETTINGS", str(tmp_path / "settings.json"))
    monkeypatch.delenv("AGENT_GRANGE_VIZ_GRANGE", raising=False)
    yield tmp_path


@pytest.fixture(autouse=True)
def no_secret_store(monkeypatch):
    """A test never reads or writes the system's store of secrets: the Keychain of whoever
    runs the tests is theirs. A test of the two functions themselves keeps the real ones by
    name and gives them a `security` or a `secret-tool` of its own."""
    def reached(*args, **kwargs):
        pytest.fail("a test reached the system's store of secrets")

    for module in (mac_desktop, linux_desktop):
        monkeypatch.setattr(module, "read_secret", reached)
        monkeypatch.setattr(module, "keep_secret", reached)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """A test may talk to this machine only (a stand-in grange on 127.0.0.1). Anything else
    is a mistake in the test, and fails loudly instead of reaching out."""
    real = socket.create_connection

    def local_only(address, *args, **kwargs):
        host = address[0]
        if host not in LOOPBACK:
            raise AssertionError(f"a test tried to reach {host}")
        return real(address, *args, **kwargs)

    monkeypatch.setattr(socket, "create_connection", local_only)

    # A grange is connected to address by address (grangeapi.py), and each of those is looked up first
    looked_up = socket.getaddrinfo

    def local_names_only(host, *args, **kwargs):
        if host not in LOOPBACK + (None, ""):
            raise AssertionError(f"a test tried to reach {host}")
        return looked_up(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", local_names_only)
