# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""Settings load tolerantly and save where they are told to."""
import json
import os
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

import pytest

from settings import Settings


def test_the_settings_path_environment_override_wins(monkeypatch, tmp_path):
    override = tmp_path / "custom" / "settings.json"
    monkeypatch.setenv("AGENT_GRANGE_VIZ_SETTINGS", str(override))
    assert Settings.path() == override


def test_a_grange_named_in_the_shell_is_not_one_the_tests_read():
    """The README has AGENT_GRANGE_VIZ_GRANGE set in a shell, and it may be left set there. A
    test that draws the settings screen, run from such a shell, passes as it does from any
    other: what the shell names is taken away before each test (conftest.py)."""
    one = "tests/test_settingsscreen.py::test_s_opens_the_settings_over_the_window_and_esc_returns"
    ran = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", one],
                         cwd=Path(__file__).resolve().parent.parent, capture_output=True, text=True, timeout=120,
                         env={**os.environ, "AGENT_GRANGE_VIZ_GRANGE": "192.168.1.20:7788"})
    assert ran.returncode == 0, ran.stdout[-2000:]


def test_defaults_when_there_is_no_file():
    s = Settings.load()
    assert asdict(s) == {"grange_host": "127.0.0.1", "grange_port": 7788, "grange_tls_keys": {}, "grange_key_file": ""}, \
        "which grange, and the key its calls are signed with, are all there is to set"


def test_saved_settings_come_back(tmp_path):
    s = Settings(grange_port=17981)
    s.save()
    assert Settings.load() == s
    assert json.loads((tmp_path / "settings.json").read_text())["grange_port"] == 17981


def test_the_module_loads_and_saves_them_too(tmp_path):
    """main.py holds the module, not the class: settings.load() and settings.save(s)."""
    import settings
    kept = Settings(grange_port=17982)
    settings.save(kept)
    assert settings.load() == kept == Settings.load()


def test_wrong_types_and_unknown_keys_are_ignored(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps(
        {"grange_port": "7788", "surprise": 1}))
    assert Settings.load().grange_port == 7788


def test_a_file_from_when_the_viewer_asked_docker_still_loads(tmp_path):
    """Up to 0.1.7 the file could say whether to ask Docker, and where its socket was. The
    viewer asks the grange and nothing else now, so those two are passed over."""
    (tmp_path / "settings.json").write_text(json.dumps(
        {"grange_port": 17983, "use_docker": False, "docker_socket": "/var/run/docker.sock"}))
    s = Settings.load()
    assert asdict(s) == {"grange_host": "127.0.0.1", "grange_port": 17983, "grange_tls_keys": {}, "grange_key_file": ""}
    s.save()
    assert json.loads((tmp_path / "settings.json").read_text()) == {
        "grange_host": "127.0.0.1", "grange_port": 17983, "grange_tls_keys": {}, "grange_key_file": ""}


def test_true_is_not_a_port(tmp_path):
    """bool is an int to Python; a file that says `true` must not become port 1."""
    (tmp_path / "settings.json").write_text(json.dumps({"grange_port": True}))
    assert Settings.load().grange_port == 7788


def test_the_port_stays_a_tcp_port(tmp_path):
    """Nothing can answer on port 0 or past 65535: the default is used and the log says so."""
    for written, kept in ((0, 7788), (-5, 7788), (1, 1), (17981, 17981), (65535, 65535), (65536, 7788)):
        (tmp_path / "settings.json").write_text(json.dumps({"grange_port": written}))
        assert Settings.load().grange_port == kept, written


def test_a_port_out_of_range_is_logged(tmp_path, caplog):
    (tmp_path / "settings.json").write_text(json.dumps({"grange_port": 70000}))
    Settings.load()
    assert "grange_port 70000" in caplog.text and "using 7788" in caplog.text


# ---- which grange --------------------------------------------------------------------------------
def test_the_address_of_the_grange_is_kept_beside_its_port(tmp_path):
    Settings(grange_host="192.168.1.20", grange_port=17981).save()
    assert json.loads((tmp_path / "settings.json").read_text()) == {
        "grange_host": "192.168.1.20", "grange_port": 17981, "grange_tls_keys": {}, "grange_key_file": ""}
    s = Settings.load()
    assert (s.grange_host, s.grange_port) == ("192.168.1.20", 17981)


def test_a_file_from_before_there_was_an_address_reads_this_computers_grange(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({"grange_port": 17981}))
    assert asdict(Settings.load()) == {"grange_host": "127.0.0.1", "grange_port": 17981, "grange_tls_keys": {}, "grange_key_file": ""}


def test_the_address_is_kept_as_an_address_is_written(tmp_path):
    for written, kept in (("Grange.Local", "grange.local"), ("[fd7a::5]", "fd7a::5"), (" 10.0.0.5 ", "10.0.0.5")):
        (tmp_path / "settings.json").write_text(json.dumps({"grange_host": written}))
        assert Settings.load().grange_host == kept, written


def test_what_is_no_address_is_not_read_and_not_written_in_the_log(tmp_path, caplog):
    """The file may hold anything where an address belongs: this computer's grange is read,
    and the log says that it is, without repeating what was there."""
    for written in ("192.168.1", "a b", "http://grange:7788/", "grange\x1b[2J", "", 7788, None, ["grange"]):
        caplog.clear()
        (tmp_path / "settings.json").write_text(json.dumps({"grange_host": written}))
        assert Settings.load().grange_host == "127.0.0.1", written
        if isinstance(written, str):
            assert "grange_host" in caplog.text and "using 127.0.0.1" in caplog.text
            assert not written or written not in caplog.text


def test_the_environment_names_a_grange_for_one_run(tmp_path):
    """AGENT_GRANGE_VIZ_GRANGE: an address, an address and a port, or a colon and a port. What
    it does not name is the settings'. The file is not touched."""
    import settings
    saved = Settings(grange_host="192.168.1.20", grange_port=17981)
    saved.save()
    before = (tmp_path / "settings.json").read_text()
    assert settings.grange(saved, {}) == ("192.168.1.20", 17981), "not set: as the settings have it"
    assert settings.grange(saved, {settings.GRANGE_ENV: "10.0.0.5"}) == ("10.0.0.5", 17981)
    assert settings.grange(saved, {settings.GRANGE_ENV: "10.0.0.5:7788"}) == ("10.0.0.5", 7788)
    assert settings.grange(saved, {settings.GRANGE_ENV: ":7799"}) == ("192.168.1.20", 7799)
    assert settings.grange(saved, {settings.GRANGE_ENV: "[fd7a::5]:7788"}) == ("fd7a::5", 7788)
    assert settings.grange(saved, {settings.GRANGE_ENV: "  "}) == ("192.168.1.20", 17981), "empty is not set"
    assert (tmp_path / "settings.json").read_text() == before


def test_the_environment_is_read_where_none_is_handed_in(monkeypatch):
    import settings
    monkeypatch.setenv(settings.GRANGE_ENV, "grange.local:7799")
    assert settings.named() == ("grange.local", 7799) and settings.grange(Settings()) == ("grange.local", 7799)
    monkeypatch.delenv(settings.GRANGE_ENV)
    assert settings.named() == (None, None) and settings.grange(Settings()) == ("127.0.0.1", 7788)


def test_a_variable_that_names_no_grange_is_passed_over_whole_and_the_log_says_so(caplog):
    """Half of it is not taken: with a port that is none, its address is not used either."""
    import settings
    for held in ("10.0.0.5:70000", "192.168.1", "a b:7788", "token=abc123 x"):
        caplog.clear()
        assert settings.grange(Settings(), {settings.GRANGE_ENV: held}) == ("127.0.0.1", 7788), held
        assert "AGENT_GRANGE_VIZ_GRANGE does not name a grange" in caplog.text and "using the settings" in caplog.text
        assert held not in caplog.text, "what it held is not written out"


def test_the_readme_names_every_setting_with_its_default_and_the_variable():
    import settings
    from dataclasses import fields
    readme = (Path(__file__).parent.parent / "README.md").read_text()
    for setting in fields(Settings):
        assert f"| `{setting.name}` | `{getattr(Settings(), setting.name)}` |" in readme, setting.name
    assert readme.count(f"{settings.GRANGE_ENV}=") == 4, "each form it takes"
    for line in readme.splitlines():                             # and each form is one it does take
        if line.strip().startswith(f"{settings.GRANGE_ENV}="):
            held = line.split()[0].partition("=")[2]
            assert settings.named({settings.GRANGE_ENV: held}) != (None, None), held


def test_the_apps_own_windows_hand_the_variable_on_to_the_viewer():
    """The Mac app starts the viewer with an environment it makes itself, so what is to reach
    the viewer is named there. The Linux one hands on its own, whole."""
    import settings
    root = Path(__file__).parent.parent
    swift = (root / "macos" / "Sources" / "AgentGrangeViz" / "AppDelegate.swift").read_text()
    made = swift[swift.index("private func childEnvironment()"):swift.index("private func startCore()")]
    assert f'mine["{settings.GRANGE_ENV}"]' in made and f'env.append("{settings.GRANGE_ENV}=\\(grange)")' in made
    host = (root / "linux" / "host.py").read_text()
    assert "terminal.spawn_async(Vte.PtyFlags.DEFAULT, None, list(argv), None," in host, "no environment of its own"


def test_the_mac_app_says_why_it_asks_for_the_local_network():
    """macOS asks before an app reaches a computer on the network it is on, and holds the
    viewer, which the app starts, to the app's leave. The request shows the app's own words
    for why, from Info.plist, and the README says where the switch is afterwards: refused, a
    grange on the network does not answer, and nothing in the window can tell why."""
    import plistlib
    root = Path(__file__).parent.parent
    why = plistlib.loads((root / "macos" / "Info.plist").read_bytes()).get("NSLocalNetworkUsageDescription", "")
    assert "the grange at the address in its settings" in why and "another computer on your network" in why
    assert "System Settings ▸ Privacy & Security ▸ Local Network" in (root / "README.md").read_text()


def test_a_broken_file_gives_defaults(tmp_path):
    (tmp_path / "settings.json").write_text("{not json")
    assert Settings.load() == Settings()


def test_a_file_that_is_not_an_object_gives_defaults(tmp_path):
    (tmp_path / "settings.json").write_text("[7788]")
    assert Settings.load() == Settings()


def files(folder):
    return {p.name: p.read_text() for p in folder.iterdir()}


def test_a_save_leaves_the_file_and_nothing_beside_it(tmp_path):
    Settings(grange_port=7799).save()
    assert sorted(files(tmp_path)) == ["settings.json"]
    assert files(tmp_path)["settings.json"].endswith("}\n")


def test_a_save_that_cannot_finish_keeps_the_last_file_whole_and_leaves_nothing_behind(tmp_path, monkeypatch,
                                                                                        caplog):
    settings = Settings(grange_port=7799)
    settings.save()
    before = files(tmp_path)

    def refuse(src, dst):                                       # a read-only folder, a full disk
        raise OSError(30, "Read-only file system")

    monkeypatch.setattr(os, "replace", refuse)
    settings.grange_port = 7800
    settings.save()
    assert files(tmp_path) == before                            # the same file, as it was
    assert caplog.text.count("could not write") == 1
    assert settings.grange_port == 7800                         # the app goes on with it


def test_the_name_of_the_key_file_is_kept_and_nothing_of_the_key(tmp_path):
    """Its name alone: the passphrase goes to the system's store, and the key stays in its file."""
    s = Settings.load()
    s.grange_key_file = "~/agent-grange-keys/default/mira-reader/mira-reader-private.pem"
    assert s.save()
    kept = json.loads((tmp_path / "settings.json").read_text())
    assert kept == {"grange_host": "127.0.0.1", "grange_port": 7788, "grange_tls_keys": {},
                    "grange_key_file": "~/agent-grange-keys/default/mira-reader/mira-reader-private.pem"}
    assert Settings.load().grange_key_file == s.grange_key_file


@pytest.mark.parametrize("held, kept", [
    ("  ~/keys/mira-reader-private.pem \n", "~/keys/mira-reader-private.pem"), ("", ""), ("   ", ""),
    ("/keys/with spaces/mira-reader-private.pem", "/keys/with spaces/mira-reader-private.pem"),
    ("/keys/a\x1b[2Jb.pem", ""), ("/keys/a\nb.pem", ""), ("k" * 1025, ""), (7, ""), (None, ""), (["a"], "")])
def test_a_key_files_name_in_the_file_is_one_or_is_passed_over(tmp_path, held, kept):
    (tmp_path / "settings.json").write_text(json.dumps({"grange_key_file": held}))
    assert Settings.load().grange_key_file == kept
