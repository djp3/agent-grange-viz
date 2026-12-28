# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""The settings, which s opens over the window: the address and the port of the grange to
read are typed there, saved, and read at once; and the file of the key the viewer signs its
calls with, and that key's passphrase, which is kept in the system's store and nowhere else."""
from __future__ import annotations

import json
import time

from textual.widgets import Button, Input, Label

import main
import settings
import settingsscreen
import signing
from demo import DemoSource
from model import Signing, Snapshot
from settingsscreen import SettingsScreen
from standins import OTHER_PRINT, PRINT, Scripted, drive, healthy, not_running, sent_nothing, today, turned_away
from test_signing import Store
from test_signkey import OTHER, PASSPHRASE, a_folder, an_entry


def window(source=None, signer=None):
    """A window that reads `source`, and whatever it is told to read after that: `made` holds
    the sources it asked for, each one of a grange that has not answered yet."""
    made = []

    def connect(host: str, port: int):
        made.append(Scripted(Snapshot(reachable=False, ever_reached=False, host=host, port=port)))
        return made[-1]

    return main.GrangeViz(source or Scripted(today([healthy("alice")])), live=False, connect=connect,
                          signer=signer), made


def says(app) -> str:
    return str(app.screen.query_one("#status").render())


def field(app, which: str) -> Input:
    return app.screen.query_one(f"#grange-{which}", Input)


def saved(folder) -> dict:
    return json.loads((folder / "settings.json").read_text())


@drive
async def test_s_opens_the_settings_over_the_window_and_esc_returns():
    app, made = window()
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        await pilot.press("s")
        await pilot.pause()
        assert isinstance(app.screen, SettingsScreen) and app.over
        assert (field(app, "host").value, field(app, "port").value) == ("127.0.0.1", "7788"), "as the settings have them"
        assert app.screen.focused is field(app, "host"), "the address is where typing goes"
        assert says(app) == "● Reading 127.0.0.1:7788: the grange djp3 answers."
        foot = list(app.screen._compositor.render_strips())[-1].text
        assert foot.strip() == "enter Save  tab Next field  esc Back"
        await pilot.press("escape")
        await pilot.pause()
        assert not app.over and app.columns and not made, "back at the window, which reads what it read"


@drive
async def test_an_address_typed_is_saved_and_the_viewer_reads_that_grange_at_once(isolated):
    first = Scripted(today([healthy("alice")]))
    app, made = window(first)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        app.live = True                                  # as a window that runs: its source is started and stopped
        await pilot.press("s")
        await pilot.pause()
        await pilot.press(*"192.168.1.20", "enter")      # the field's text is selected when it gets the keys
        await pilot.pause()
        assert saved(isolated) == {"grange_host": "192.168.1.20", "grange_port": 7788, "grange_tls_keys": {}, "grange_key_file": ""}
        (there,) = made
        assert app.source is there and (there.snap.host, there.snap.port) == ("192.168.1.20", 7788)
        assert first.stopped and there.started, "the one that read the last grange is stopped"
        assert says(app) == "✗ Reading 192.168.1.20:7788: nothing has answered there yet."
        await pilot.press("escape")
        await pilot.pause()
        assert "waiting for the grange on 192.168.1.20:7788" in str(app.query_one("#grid").render())
        assert not app.columns and app.lead is None, "nothing the last grange said is shown as this one's"


@drive
async def test_the_port_is_typed_in_digits_and_saved_the_same_way(isolated):
    app, made = window()
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        await pilot.press("s")
        await pilot.pause()
        await pilot.press("tab")
        assert app.screen.focused is field(app, "port")
        await pilot.press(*"1x7-9 8.1", "enter")
        await pilot.pause()
        assert field(app, "port").value == "17981", "a port has digits and nothing else"
        assert saved(isolated) == {"grange_host": "127.0.0.1", "grange_port": 17981, "grange_tls_keys": {}, "grange_key_file": ""}
        assert [(s.snap.host, s.snap.port) for s in made] == [("127.0.0.1", 17981)]


@drive
async def test_what_is_no_address_or_no_port_is_not_saved_and_the_screen_says_why(isolated):
    app, made = window()
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        await pilot.press("s")
        await pilot.pause()
        await pilot.press(*"192.168.1", "enter")
        await pilot.pause()
        assert says(app) == ("“192.168.1” is not an address: an IP address or a host's name is one. Nothing was "
                             "changed, and the address is still 127.0.0.1.")
        assert not made and not (isolated / "settings.json").exists()
        assert field(app, "host").value == "192.168.1", "what was typed stays, to be put right"
        await pilot.press("end", ".", "2", "0")          # typing more: what was said of the last is over
        assert says(app).startswith("● Reading 127.0.0.1:7788")
        await pilot.press("tab")
        await pilot.pause()
        assert [s.snap.host for s in made] == ["192.168.1.20"]
        await pilot.press("0", "enter")
        await pilot.pause()
        assert says(app) == ("“0” is not a port: a number from 1 to 65535 is one. Nothing was changed, and the port "
                             "is still 7788.")
        assert saved(isolated) == {"grange_host": "192.168.1.20", "grange_port": 7788, "grange_tls_keys": {}, "grange_key_file": ""} and len(made) == 1


@drive
async def test_an_address_may_be_typed_with_https_in_front_and_not_with_http(isolated):
    """As AGENT_GRANGE_VIZ_GRANGE takes it: a grange is asked over an encrypted connection alone."""
    app, made = window()
    async with app.run_test(size=(150, 60)) as pilot:
        await opened(pilot, app)

        async def typed(text: str) -> None:
            field(app, "host").value = text
            await pilot.press("enter")
            await pilot.pause()

        await typed("http://grange.local")
        assert says(app) == ("“http://grange.local” is not taken: http:// is not encrypted, and no grange is asked "
                             "without that: give it as https://. Nothing was changed, and the address is still "
                             "127.0.0.1.")
        await typed("https://:17981")
        assert "is not an address" in says(app)
        assert not made and not (isolated / "settings.json").exists()
        await typed("https://Grange.Local/")
        assert (field(app, "host").value, field(app, "port").value) == ("grange.local", "7788"), "as it is kept"
        await typed("https://[fd7a::5]:17981")
        assert (field(app, "host").value, field(app, "port").value) == ("fd7a::5", "17981"), "its port goes with it"
        assert (saved(isolated)["grange_host"], saved(isolated)["grange_port"]) == ("fd7a::5", 17981)
        assert [(s.snap.host, s.snap.port) for s in made] == [("grange.local", 7788), ("fd7a::5", 17981)]


@drive
async def test_what_was_refused_is_shown_back_on_one_line_and_cut_short(isolated):
    app, made = window()
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        await pilot.press("s")
        await pilot.pause()
        field(app, "host").value = "x\x1b[2J" + "y" * 200 + " z"
        await pilot.press("enter")
        await pilot.pause()
        said = says(app)
        assert said.startswith("“x[2J" + "y" * 36 + "” is not an address") and "\x1b" not in said, "forty of it"
        assert not made


@drive
async def test_an_emptied_field_is_the_usual_one_again(isolated):
    settings.Settings(grange_host="192.168.1.20", grange_port=17981).save()
    app, made = window()
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        await pilot.press("s")
        await pilot.pause()
        assert (field(app, "host").value, field(app, "port").value) == ("192.168.1.20", "17981")
        await pilot.press("delete", "enter")             # the whole of it was selected
        await pilot.pause()
        assert field(app, "host").value == "127.0.0.1"
        await pilot.press("tab", "delete", "enter")
        await pilot.pause()
        assert field(app, "port").value == "7788" and saved(isolated) == {"grange_host": "127.0.0.1", "grange_port": 7788, "grange_tls_keys": {}, "grange_key_file": ""}


@drive
async def test_a_field_left_for_the_other_is_done_and_one_left_by_closing_is_not(isolated):
    app, made = window()
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        await pilot.press("s")
        await pilot.pause()
        await pilot.press(*"grange.local", "tab")
        await pilot.pause()
        assert saved(isolated)["grange_host"] == "grange.local" and [s.snap.host for s in made] == ["grange.local"]
        await pilot.press(*"17981", "escape")            # half a port, perhaps: esc is not Enter
        await pilot.pause()
        assert not app.over and saved(isolated) == {"grange_host": "grange.local", "grange_port": 7788, "grange_tls_keys": {}, "grange_key_file": ""}
        assert len(made) == 1


@drive
async def test_enter_on_what_is_already_set_reads_the_grange_the_settings_name(isolated, monkeypatch):
    """A viewer started with another grange named in the environment says so here, and Enter
    on the field goes over to the one the settings name."""
    monkeypatch.setenv(settings.GRANGE_ENV, "10.0.0.5:17981")
    there = Scripted(Snapshot(reachable=False, ever_reached=True, unreachable_for=12.0, host="10.0.0.5", port=17981))
    app, made = window(there)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        await pilot.press("s")
        await pilot.pause()
        assert says(app).splitlines() == [
            "✗ Reading 10.0.0.5:17981: nothing answers there for 12s.",
            "AGENT_GRANGE_VIZ_GRANGE names 10.0.0.5:17981: a viewer starts with that, over what is saved here."]
        assert field(app, "host").value == "127.0.0.1", "the field holds the setting, not what was named for this run"
        await pilot.press("enter")
        await pilot.pause()
        assert [(s.snap.host, s.snap.port) for s in made] == [("127.0.0.1", 7788)]
        assert not (isolated / "settings.json").exists(), "nothing was changed, so nothing was written"


@drive
async def test_a_variable_that_names_no_grange_is_not_told_to_the_log_again_and_again(isolated, monkeypatch, caplog):
    """The log has it once, from the start. The line under the fields is drawn every second
    and at every key, and each time it said so again: hours of it, in a log that keeps the
    last few megabytes, are all the log then holds."""
    monkeypatch.setenv(settings.GRANGE_ENV, "not a grange")
    app, made = window()
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        with caplog.at_level("WARNING"):
            await pilot.press("s")
            await pilot.pause(1.1)                       # drawn again by its clock,
            await pilot.press("x", "backspace")          # and at a key
            await pilot.pause()
        assert says(app) == "● Reading 127.0.0.1:7788: the grange djp3 answers.", "and it names none to speak of"
        assert [r.getMessage() for r in caplog.records] == []
        assert settings.named() == (None, None)
        assert len(caplog.records) == 1, "the log is told as the viewer starts, which reads it this way"


@drive
async def test_what_the_variable_named_is_said_part_by_part(isolated, monkeypatch):
    """An IPv6 address is written in colons, so ::1:7788 is an address, and nothing tells that
    ::1 and the port 7788 were meant. Said back as it was written it would look right to
    whoever left the brackets out; said as an address with no port, it does not."""
    app, made = window()
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        for given, taken in (("::1:7788", "the address ::1:7788 and no port"), ("[::1]:7788", "[::1]:7788"),
                             ("192.168.1.20", "the address 192.168.1.20 and no port"),
                             (":17981", "the port 17981 and no address"), ("grange:17981", "grange:17981")):
            monkeypatch.setenv(settings.GRANGE_ENV, given)
            await pilot.press("s")
            await pilot.pause()
            assert says(app).splitlines()[1] == (f"AGENT_GRANGE_VIZ_GRANGE names {taken}: a viewer starts with "
                                                 "that, over what is saved here."), given
            await pilot.press("escape")
            await pilot.pause()


@drive
async def test_a_settings_file_that_cannot_be_written_is_said_and_enter_tries_again(isolated, monkeypatch):
    """A folder that cannot be written, or a full disk: the grange typed is read, and is not
    kept. The screen says so where it would say the grange answers, and Enter writes it once
    the file can be written, though nothing in the field has changed since."""
    (isolated / "in-the-way").write_text("a file where the settings' folder would be")
    monkeypatch.setenv("AGENT_GRANGE_VIZ_SETTINGS", str(isolated / "in-the-way" / "settings.json"))
    app, made = window()
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        await pilot.press("s")
        await pilot.pause()
        await pilot.press(*"192.168.1.20", "enter")
        await pilot.pause()
        assert says(app) == ("Not saved: settings.json could not be written, and the log says why. It is lost when "
                             "the viewer stops. Enter tries again.")
        assert [s.snap.host for s in made] == ["192.168.1.20"], "it is read all the same"
        await pilot.press("enter")
        await pilot.pause()
        assert says(app).startswith("Not saved: settings.json could not be written"), "and it still cannot"
        (isolated / "in-the-way").unlink()
        await pilot.press("enter")
        await pilot.pause()
        assert saved(isolated / "in-the-way") == {"grange_host": "192.168.1.20", "grange_port": 7788, "grange_tls_keys": {}, "grange_key_file": ""}
        assert says(app) == "✗ Reading 192.168.1.20:7788: nothing has answered there yet." and len(made) == 1


@drive
async def test_a_field_left_as_it_was_changes_nothing(isolated, monkeypatch):
    """A viewer started on a grange named in the environment stays on it while the settings
    are only looked through: Tab from a field to the other, with nothing typed, is no word to
    go and read the grange the settings name. A field that was changed and then left is one."""
    monkeypatch.setenv(settings.GRANGE_ENV, "10.0.0.5:17981")
    there = Scripted(Snapshot(reachable=False, ever_reached=True, unreachable_for=12.0, host="10.0.0.5", port=17981))
    app, made = window(there)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        await pilot.press("s")
        await pilot.pause()
        await pilot.press("tab", "shift+tab", "tab")
        await pilot.pause()
        assert app.screen.focused is field(app, "port")
        assert not made and app.source is there, "it reads the grange it was started on"
        assert says(app).startswith("✗ Reading 10.0.0.5:17981") and not (isolated / "settings.json").exists()
        await pilot.press(*"17981", "shift+tab")
        await pilot.pause()
        assert [(s.snap.host, s.snap.port) for s in made] == [("127.0.0.1", 17981)]
        assert saved(isolated) == {"grange_host": "127.0.0.1", "grange_port": 17981, "grange_tls_keys": {}, "grange_key_file": ""}


@drive
async def test_in_the_demo_what_is_typed_is_saved_for_the_next_start(isolated):
    """The demo reads no grange, and goes over to none: not when a field is left as it was, and
    not when another address is typed. Its window is given the way to another grange as every
    window is when the viewer starts (main.main), and does not take it."""
    source = DemoSource(start=165.0)
    app, made = window(source)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        assert not app.reads
        await pilot.press("s")
        await pilot.pause()
        assert says(app) == ("The demo is showing, which reads no grange. What is set here is read when the viewer "
                             "next starts without it.")
        await pilot.press("tab", "shift+tab", "enter")   # nothing typed
        await pilot.pause()
        assert not made and app.source is source
        await pilot.press(*"192.168.1.20", "enter")
        await pilot.pause()
        assert saved(isolated)["grange_host"] == "192.168.1.20"
        assert not made and app.source is source, "the demo goes on"
        await pilot.press("escape")
        await pilot.pause()
        assert app.columns and app.snap.demo


@drive
async def test_the_windows_keys_are_not_its_own_while_the_settings_are_over_it():
    """Typed into a field a letter is a letter. Outside one, t orders no columns that nobody
    sees, and q closes the settings, not the viewer."""
    app, made = window()
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        await pilot.press("s")
        await pilot.pause()
        await pilot.press("q", "t", "s")
        assert field(app, "host").value == "qts" and app.over and not app.leaving
        app.screen.set_focus(None)
        await pilot.press("t", "space", "enter", "right")
        await pilot.pause()
        assert not app.view.by_address and not app.show_detail and app.view.sel_key == "me" and app.over
        await pilot.press("q")
        await pilot.pause()
        assert not app.over and not app.leaving and app.return_code is None
        await pilot.press("t")
        assert app.view.by_address, "and they are its own again"


@drive
async def test_the_grange_is_read_on_while_the_settings_are_open_and_drawn_when_they_close():
    source = Scripted(today([healthy("alice")]))
    app, made = window(source)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        await pilot.press("s")
        await pilot.pause()
        source.snap = not_running()
        app.tick()                                       # the window's own parts are not there to draw on
        await pilot.pause(1.1)                           # the line under the fields is drawn again each second
        assert says(app) == "✗ Reading 127.0.0.1:7788: it answers 503 to everything, since its image is out of date."
        await pilot.resize_terminal(120, 40)
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        assert "is not running" in str(app.query_one("#head").render())


@drive
async def test_a_window_that_was_given_no_way_to_another_grange_says_when_the_setting_is_read(isolated):
    app = main.GrangeViz(Scripted(today([healthy("alice")])), live=False)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        await pilot.press("s")
        await pilot.pause()
        assert says(app) == ("● Reading 127.0.0.1:7788: the grange djp3 answers. What is set here is read when the "
                             "viewer next starts.")
        await pilot.press(*"grange", "enter")
        await pilot.pause()
        assert saved(isolated)["grange_host"] == "grange"


# ---- the key the viewer signs its calls with ---------------------------------------------------------
def keys(tmp_path, folder: str, *entries: bytes):
    """A key file in a folder of its own under the test's, with the entry files beside it."""
    (tmp_path / folder).mkdir()
    return a_folder(tmp_path / folder, *entries)


def key_says(app) -> str:
    return str(app.screen.query_one("#signing").render())


async def settled(app, pilot) -> None:
    """Until the key that was named has been tried, off the thread that draws, and the line drawn."""
    await app.workers.wait_for_complete()
    await pilot.pause()


async def to_the_key(app, pilot, named) -> None:
    """Open the settings, and name a key file there."""
    await pilot.pause()
    await pilot.press("s")
    await pilot.pause()
    box = field(app, "key")
    box.focus()
    box.value = str(named)
    await pilot.press("enter")
    await settled(app, pilot)


READY = "● Signing as mira-reader, a read-only agent of the group default (key serial 1)."


@drive
async def test_the_settings_ask_for_a_key_file_and_its_passphrase_and_say_when_no_key_is_named():
    app, _ = window(signer=signing.Signer("", here=Store))
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        await pilot.press("s")
        await pilot.pause()
        assert [box.id for box in app.screen.query(Input)] == main.SETTINGS_FIELDS
        assert field(app, "key").value == "" and field(app, "passphrase").password
        assert key_says(app) == ("No key file is named, so the viewer asks nothing: a grange answers signed calls "
                                 "only, and the viewer makes no other.")
        labels = [str(label.render()) for label in app.screen.query(Label)]
        assert labels[2:] == ["Its file: a read-only agent's private key  (Enter opens it)",
                              "Its passphrase: kept in the stand-in once it opens the key  (Enter tries it)"]
        shown = "\n".join(strip.text for strip in app.screen._compositor.render_strips())
        assert "The key the viewer signs its calls with" in shown


@drive
async def test_a_key_file_that_is_named_is_saved_and_opened_and_its_passphrase_is_typed_once(isolated, tmp_path, caplog):
    path, store = keys(tmp_path, "keys", an_entry()), Store()
    key = signing.Signer("", here=lambda: store)
    app, _ = window(signer=key)
    async with app.run_test(size=(150, 46)) as pilot:
        await to_the_key(app, pilot, f"  {path} ")
        assert saved(isolated)["grange_key_file"] == str(path) and field(app, "key").value == str(path)
        assert key_says(app) == "✗ mira-reader-private.pem: it needs its passphrase. Type it below, and Enter."
        assert app.screen.focused is field(app, "passphrase"), "which is where the keys go next"
        await pilot.press(*PASSPHRASE)
        await pilot.pause()
        shown = "\n".join(strip.text for strip in app.screen._compositor.render_strips())
        assert PASSPHRASE not in shown and "passphrase for the tests" not in shown, "it is drawn as dots"
        await pilot.press("enter")
        await settled(app, pilot)
        assert key_says(app) == READY + " Its passphrase is kept in the stand-in."
        assert field(app, "passphrase").value == "", "held no longer than the trying of it"
        assert store.kept == {signing.secret_name(path): PASSPHRASE}
        assert key.headers("GET", "/v1/mesh")["Grange-Signer-Id"] == "mira-reader", "the window's calls are signed from now"
    assert PASSPHRASE not in (isolated / "settings.json").read_text() and PASSPHRASE not in caplog.text
    assert "mira-reader" not in caplog.text and str(path) not in caplog.text, "nor is whose key it is in the log"


@drive
async def test_a_key_whose_passphrase_is_kept_opens_as_soon_as_its_file_is_named(isolated, tmp_path):
    path = keys(tmp_path, "keys", an_entry(group="staging", serial=4))
    store = Store({signing.secret_name(path): PASSPHRASE})
    app, _ = window(signer=signing.Signer("", here=lambda: store))
    async with app.run_test(size=(150, 46)) as pilot:
        await to_the_key(app, pilot, path)
        assert key_says(app) == ("● Signing as mira-reader, a read-only agent of the group staging (key serial 4). "
                                 "Its passphrase is kept in the stand-in.")


@drive
async def test_enter_on_the_name_of_a_key_that_is_open_leaves_it_open(isolated, tmp_path):
    """Where no store keeps the passphrase, a key that was let go could only be opened again by
    typing it again, and no call would be made until then."""
    path, store = keys(tmp_path, "keys", an_entry()), Store(takes=False)
    key = signing.Signer("", here=lambda: store)
    app, _ = window(signer=key)
    async with app.run_test(size=(150, 46)) as pilot:
        await to_the_key(app, pilot, path)
        await pilot.press(*PASSPHRASE, "enter")
        await settled(app, pilot)
        assert key.status.state == "ready" and store.kept == {}
        asked = len(store.asked)
        field(app, "key").focus()
        await pilot.press("enter")
        await settled(app, pilot)
        assert key.status.state == "ready" and key_says(app).startswith(READY)
        assert key.headers("GET", "/v1/mesh")["Grange-Signer-Id"] == "mira-reader", "the calls are signed as before"
        assert len(store.asked) == asked, "and the store is not asked again for what is in hand"


@drive
async def test_enter_on_the_name_of_a_key_that_is_not_open_tries_it_again(isolated, tmp_path):
    """The way to have a file read again once it was put right: here, its entry file put beside it."""
    path = keys(tmp_path, "keys")                        # the key file, and no entry file beside it
    store = Store({signing.secret_name(path): PASSPHRASE})
    key = signing.Signer("", here=lambda: store)
    app, _ = window(signer=key)
    async with app.run_test(size=(150, 46)) as pilot:
        await to_the_key(app, pilot, path)
        assert key.status.state == "problem"
        (path.parent / "mira-reader-entry-1.json").write_bytes(an_entry())
        field(app, "key").focus()
        await pilot.press("enter")
        await settled(app, pilot)
        assert key.status.state == "ready" and key_says(app).startswith(READY)


@drive
async def test_a_passphrase_that_is_not_the_keys_is_said_and_not_kept(isolated, tmp_path):
    path, store = keys(tmp_path, "keys", an_entry()), Store()
    app, _ = window(signer=signing.Signer("", here=lambda: store))
    async with app.run_test(size=(150, 46)) as pilot:
        await to_the_key(app, pilot, path)
        await pilot.press(*"not it", "enter")
        await settled(app, pilot)
        assert key_says(app) == "✗ mira-reader-private.pem: that is not its passphrase. Type it below, and Enter."
        assert field(app, "passphrase").value == "" and store.kept == {}


@drive
async def test_a_key_that_is_not_a_read_only_agents_is_turned_away_in_the_settings(isolated, tmp_path):
    """A lead agent's, by its entry, and one that no entry beside it names, which is what a
    group's super user's key is. Neither signs a call, and the passphrase of neither is kept."""
    lead_key = keys(tmp_path, "lead", an_entry(kind="lead_agent", agent="mira-web"))
    alone = keys(tmp_path, "alone", an_entry(public=OTHER))
    store = Store()
    key = signing.Signer("", here=lambda: store)
    app, _ = window(signer=key)
    async with app.run_test(size=(150, 46)) as pilot:
        await to_the_key(app, pilot, lead_key)
        await pilot.press(*PASSPHRASE, "enter")
        await settled(app, pilot)
        assert key_says(app).startswith("✗ mira-reader-private.pem: the entry file beside it says it is a lead agent's key")
        assert "READ_ONLY=1" in key_says(app) and key.headers("GET", "/v1/mesh") == {}
        box = field(app, "key")
        box.focus()
        box.value = str(alone)
        await pilot.press("enter")
        await settled(app, pilot)
        await pilot.press(*PASSPHRASE, "enter")
        await settled(app, pilot)
        assert key_says(app).startswith("✗ mira-reader-private.pem: no entry file beside it is this key's")
        assert "a super user's key has none" in key_says(app)
        assert key.headers("GET", "/v1/mesh") == {} and store.kept == {}


@drive
async def test_an_emptied_key_field_names_no_key_and_nothing_is_signed_from_then_on(isolated, tmp_path):
    path = keys(tmp_path, "keys", an_entry())
    store = Store({signing.secret_name(path): PASSPHRASE})
    key = signing.Signer("", here=lambda: store)
    app, _ = window(signer=key)
    async with app.run_test(size=(150, 46)) as pilot:
        await to_the_key(app, pilot, path)
        assert key_says(app).startswith(READY) and key.headers("GET", "/v1/mesh")
        box = field(app, "key")
        box.focus()
        box.value = ""
        await pilot.press("enter")
        await settled(app, pilot)
        assert key_says(app).startswith("No key file is named") and saved(isolated)["grange_key_file"] == ""
        assert key.headers("GET", "/v1/mesh") == {} and store.kept, "the store still has it, for when the file is named again"


@drive
async def test_a_passphrase_with_no_key_file_named_is_some_files_and_is_asked_for_that_first(isolated):
    store = Store()
    app, _ = window(signer=signing.Signer("", here=lambda: store))
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        await pilot.press("s")
        await pilot.pause()
        field(app, "passphrase").focus()
        await pilot.press(*"hay", "enter")
        await settled(app, pilot)
        assert key_says(app) == "Name the key file first: a passphrase is some file's."
        assert field(app, "passphrase").value == "" and store.asked == []
        await pilot.press("h")
        await pilot.pause()
        assert key_says(app).startswith("No key file is named"), "typing another: what was said of the last is over"


@drive
async def test_a_key_file_that_is_not_there_is_said_with_its_name_and_no_folder(isolated, tmp_path):
    app, _ = window(signer=signing.Signer("", here=Store))
    async with app.run_test(size=(150, 46)) as pilot:
        await to_the_key(app, pilot, tmp_path / "nowhere" / "mira-reader-private.pem")
        assert key_says(app) == "✗ mira-reader-private.pem: there is no such file."
        assert str(tmp_path) not in key_says(app)


@drive
async def test_the_demo_which_reads_no_grange_still_opens_the_key_its_settings_name(isolated, tmp_path):
    """Nothing else would: a source that reads a grange opens the key before its first call."""
    path = keys(tmp_path, "keys", an_entry())
    store = Store({signing.secret_name(path): PASSPHRASE})
    key = signing.Signer(str(path), here=lambda: store)
    app = main.GrangeViz(DemoSource(start=165.0), live=False, signer=key)
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        assert key.status.state == "unopened"
        await pilot.press("s")
        await settled(app, pilot)
        assert key_says(app).startswith(READY)


@drive
async def test_a_window_that_was_given_no_signer_opens_no_key_from_its_settings(isolated, tmp_path):
    """The self-check and a shot of the window: neither is to ask the system's store of secrets."""
    opened = settings.Settings.load()
    opened.grange_key_file = str(keys(tmp_path, "keys", an_entry()))
    opened.save()
    app, _ = window()
    async with app.run_test(size=(150, 46)) as pilot:
        await pilot.pause()
        await pilot.press("s")
        await settled(app, pilot)
        assert field(app, "key").value == opened.grange_key_file and key_says(app).startswith("No key file is named")


def test_the_line_on_the_key_says_whose_it_is_or_why_it_cannot_be_used():
    ready = Signing("ready", "", "~/keys/mira-reader-private.pem", "mira-reader", "default", 3, "the Keychain")
    assert settingsscreen.signing(ready).plain == ("● Signing as mira-reader, a read-only agent of the group default "
                                                   "(key serial 3). Its passphrase is kept in the Keychain.")
    unkept = Signing("ready", "its passphrase was not kept (the Keychain would not take it), and is asked for when "
                              "the viewer next starts", "k.pem", "mira-reader", "default", 3)
    assert settingsscreen.signing(unkept).plain.endswith("(key serial 3). Its passphrase was not kept (the Keychain "
                                                         "would not take it), and is asked for when the viewer next "
                                                         "starts.")
    assert settingsscreen.signing(Signing("unopened", "", "/a/b/k.pem")).plain == "Opening k.pem…"
    hostile = Signing("problem", "it is\x1b[2J not\na key", "/a/b/k\x1b[2J.pem" + "x" * 80)
    said = settingsscreen.signing(hostile).plain
    assert "\x1b" not in said and "\n" not in said and len(said) < 80


def test_the_line_on_the_reading_says_when_the_grange_turns_the_viewer_away():
    assert settingsscreen.reading(turned_away()).plain == (
        "✗ Reading 127.0.0.1:7788: it turns the viewer's calls away. It answers signed calls only, and the viewer "
        "has no key.")
    assert "Mira-reader's key was removed (serial 4)" in settingsscreen.reading(
        turned_away("key_removed", "ready", key_serial_remembered=4)).plain


# ---- the grange's fingerprint: compared, confirmed, forgotten -------------------------------------------
class Holds(Scripted):
    """A source that keeps what it was told to hold its grange to."""

    def __init__(self, snap):
        super().__init__(snap)
        self.holds: list = []

    def hold(self, held: str) -> None:
        self.holds.append(held)


def print_says(app) -> str:
    return str(app.screen.query_one("#fingerprint").render())


def button(app) -> Button:
    return app.screen.query_one("#fingerprint-do", Button)


async def opened(pilot, app) -> None:
    await pilot.pause()
    await pilot.press("s")
    await pilot.pause()
    assert isinstance(app.screen, SettingsScreen)


async def a_moment_later(pilot, app) -> None:
    """The time in which the fingerprint's button does nothing is over, and so is the moment a
    button of Textual's takes no click after one (while it is drawn as pressed)."""
    await pilot.pause(0.4)
    app.screen._seen_at -= settingsscreen.SETTLE_S


@drive
async def test_the_settings_show_the_fingerprint_a_grange_shows_and_a_button_confirms_it(isolated):
    source = Holds(sent_nothing())
    app, _ = window(source)
    async with app.run_test(size=(150, 60)) as pilot:
        await opened(pilot, app)
        assert says(app) == ("✗ Reading 127.0.0.1:7788: nothing is sent to it. It shows a fingerprint that nobody has "
                             "confirmed here.")
        said = print_says(app).split("\n")
        assert said[0].startswith("? It shows this fingerprint, which nobody has confirmed here.")
        assert said[1].strip() == PRINT, "on a line of its own: it is what is compared, digit by digit"
        assert "the TLS key that make up prints in agent-grange on this computer" in said[2]
        assert button(app).display and str(button(app).label) == "Confirm this fingerprint"
        assert "grange_tls_keys" not in (saved(isolated) if (isolated / "settings.json").exists() else {})
        await pilot.click("#fingerprint-do")
        await pilot.pause()
        assert saved(isolated)["grange_tls_keys"] == {"127.0.0.1:7788": PRINT} and source.holds == [PRINT]
        assert print_says(app).endswith("Confirmed. The grange is being looked at again.")


def test_what_was_seen_before_a_fingerprint_was_confirmed_or_forgotten_is_not_said_of_it_after():
    """The grange is asked again at once, and until it has been the last thing seen of it is old."""
    snap = sent_nothing()
    snap.held = PRINT
    said, does = settingsscreen.fingerprint(snap)
    assert said.plain == f"● This fingerprint is confirmed, and the grange is being looked at again:\n  {PRINT}"
    assert does == "Forget it", "and the button is not the one that was just pressed"
    assert settingsscreen.reading(snap).plain == ("✗ Reading 127.0.0.1:7788: nothing is sent to it. Its fingerprint "
                                                  "was confirmed just now.")
    snap = sent_nothing("changed")
    snap.held = ""
    said, does = settingsscreen.fingerprint(snap)
    assert said.plain.startswith("The one confirmed is forgotten") and does == "Forget the old one"
    assert "was forgotten just now" in settingsscreen.reading(snap).plain
    for kind in ("unconfirmed", "changed"):          # and once it has been asked, what it shows is what counts
        assert "just now" not in settingsscreen.reading(sent_nothing(kind)).plain


@drive
async def test_the_button_is_reached_by_tab_and_pressed_by_enter(isolated):
    source = Holds(sent_nothing())
    app, made = window(source)
    async with app.run_test(size=(150, 60)) as pilot:
        await opened(pilot, app)
        await pilot.press("tab", "tab")
        assert app.screen.focused is button(app) and made == [], "past the address and the port, which were left as they were"
        await pilot.press("enter")
        await pilot.pause()
        assert saved(isolated)["grange_tls_keys"] == {"127.0.0.1:7788": PRINT} and source.holds == [PRINT]


@drive
async def test_a_second_click_lands_on_nothing_once_the_button_has_come_to_say_another_thing(isolated):
    """Confirmed, the button is the one that forgets, in the same place: the second click of a
    double click, or Enter held down, must not undo what the first did."""
    source = Holds(sent_nothing())
    app, _ = window(source)
    async with app.run_test(size=(150, 60)) as pilot:
        await opened(pilot, app)
        await pilot.click("#fingerprint-do")
        await pilot.click("#fingerprint-do")
        await pilot.pause()
        assert source.holds == [PRINT], "at once after the first: nothing"
        source.snap = today(held=PRINT)              # the grange is read, and the button says Forget it
        app.tick()
        app.screen._show()
        await pilot.pause()
        assert str(button(app).label) == "Forget it" and print_says(app).startswith("● Held to the fingerprint")
        assert "Confirmed." not in print_says(app), "what the button did is over once its part says another thing"
        await pilot.click("#fingerprint-do")
        await pilot.pause()
        assert saved(isolated)["grange_tls_keys"] == {"127.0.0.1:7788": PRINT} and source.holds == [PRINT]
        await a_moment_later(pilot, app)
        await pilot.click("#fingerprint-do")
        await pilot.pause()
        assert saved(isolated)["grange_tls_keys"] == {} and source.holds == [PRINT, ""], "a moment later it forgets"


@drive
async def test_an_enter_held_down_on_forget_never_goes_on_to_confirm_what_is_shown_next(isolated, monkeypatch):
    """The old fingerprint forgotten, the same button confirms the new one, which nobody has
    compared yet: a key that is still held is no word that somebody has."""
    monkeypatch.setattr(settingsscreen, "SETTLE_S", 0.5)
    assert settings.Settings(grange_tls_keys={"127.0.0.1:7788": PRINT}).save()
    source = Holds(sent_nothing("changed", ever=True))
    app, _ = window(source)
    async with app.run_test(size=(150, 60)) as pilot:
        await opened(pilot, app)
        await pilot.press("tab", "tab", "enter")
        await pilot.pause()
        assert source.holds == [""]
        source.snap = sent_nothing()
        source.snap.unsent.shown = OTHER_PRINT
        app.tick()
        app.screen._show()
        until = time.monotonic() + 3 * settingsscreen.SETTLE_S
        while time.monotonic() < until:
            await pilot.press("enter")
            await pilot.pause(0.05)
        assert str(button(app).label) == "Confirm this fingerprint" and source.holds == [""], "held on: nothing"
        assert saved(isolated)["grange_tls_keys"] == {}
        await a_moment_later(pilot, app)
        await pilot.press("enter")
        await pilot.pause()
        assert source.holds == ["", OTHER_PRINT], "let go, and pressed again: it is confirmed"


@drive
async def test_a_grange_that_shows_another_fingerprint_is_shown_with_both_and_the_old_one_can_be_forgotten(isolated):
    assert settings.Settings(grange_tls_keys={"127.0.0.1:7788": PRINT, "barn.example:7788": OTHER_PRINT}).save()
    source = Holds(sent_nothing("changed", ever=True))
    app, _ = window(source)
    async with app.run_test(size=(150, 60)) as pilot:
        await opened(pilot, app)
        said = print_says(app)
        assert said.startswith("✗ It shows another fingerprint than the one confirmed here, and nothing is sent to it.")
        assert f"confirmed   {PRINT}" in said and f"shown now   {OTHER_PRINT}" in said
        assert "Forget the old one only if you know that its key is new (after make new-tls-key" in said.replace("\n", " ")
        assert str(button(app).label) == "Forget the old one"
        await pilot.click("#fingerprint-do")
        await pilot.pause()
        assert saved(isolated)["grange_tls_keys"] == {"barn.example:7788": OTHER_PRINT}, "that grange's, and no other's"
        assert source.holds == [""] and print_says(app).endswith("Forgotten. The grange is being looked at again.")
        source.snap = sent_nothing()                 # it is asked about as the first was
        source.snap.unsent.shown = OTHER_PRINT
        app.tick()
        app.screen._show()
        await pilot.pause()
        assert str(button(app).label) == "Confirm this fingerprint" and OTHER_PRINT in print_says(app)
        await a_moment_later(pilot, app)
        await pilot.click("#fingerprint-do")
        await pilot.pause()
        assert saved(isolated)["grange_tls_keys"] == {"barn.example:7788": OTHER_PRINT, "127.0.0.1:7788": OTHER_PRINT}
        assert source.holds == ["", OTHER_PRINT]


@drive
async def test_the_button_answers_for_what_was_on_the_screen_and_for_nothing_newer(isolated):
    """The confirmed grange is back before the screen has drawn that: the one that is right is
    not forgotten."""
    assert settings.Settings(grange_tls_keys={"127.0.0.1:7788": PRINT}).save()
    source = Holds(sent_nothing("changed", ever=True))
    app, _ = window(source)
    async with app.run_test(size=(150, 60)) as pilot:
        await opened(pilot, app)
        source.snap = today(held=PRINT)
        app.tick()
        await pilot.click("#fingerprint-do")
        await pilot.pause()
        assert saved(isolated)["grange_tls_keys"] == {"127.0.0.1:7788": PRINT} and source.holds == []
        assert str(button(app).label) == "Forget it", "and the screen says what the grange shows now"


@drive
async def test_a_fingerprint_that_cannot_be_saved_holds_for_the_run_and_the_screen_says_so(isolated, monkeypatch):
    (isolated / "in-the-way").write_text("a file where the settings' folder would be")
    monkeypatch.setenv("AGENT_GRANGE_VIZ_SETTINGS", str(isolated / "in-the-way" / "settings.json"))
    source = Holds(sent_nothing())
    app, _ = window(source)
    async with app.run_test(size=(150, 60)) as pilot:
        await opened(pilot, app)
        await pilot.click("#fingerprint-do")
        await pilot.pause()
        assert source.holds == [PRINT], "the grange is read all the same"
        told = "Confirmed. It holds for this run alone: settings.json could not be written, and the log says why."
        assert print_says(app).replace("\n", " ").endswith(told)
        source.snap = today(held=PRINT)
        app.tick()
        app.screen._show()
        await pilot.pause()
        assert print_says(app).replace("\n", " ").endswith(told), "it stays, where a word that it was saved would go"
        source.snap = sent_nothing(host="10.0.0.5")
        app.tick()
        app.screen._show()
        await pilot.pause()
        assert print_says(app).startswith("? It shows this fingerprint, which nobody has confirmed here.")
        assert "Confirmed." not in print_says(app), "and is not said of another grange"


@drive
async def test_there_is_no_button_where_there_is_nothing_to_confirm_or_forget(isolated):
    for source, words in ((Holds(Snapshot(reachable=False, ever_reached=False)), "None is confirmed for 127.0.0.1:7788."),
                          (Holds(sent_nothing("plain")), "None is confirmed for 127.0.0.1:7788."),
                          (DemoSource(start=165.0), "The demo reads no grange, and holds none to a fingerprint.")):
        app, _ = window(source)
        async with app.run_test(size=(150, 60)) as pilot:
            await opened(pilot, app)
            assert print_says(app).startswith(words) and not button(app).display
            await pilot.press("tab", "tab")
            assert app.screen.focused is field(app, "key"), "and Tab passes it by"


@drive
async def test_a_window_that_cannot_hold_a_grange_to_anything_changes_nothing(isolated):
    """A source with no way to hold its grange to a fingerprint: nothing is saved that would
    not be gone by."""
    app = main.GrangeViz(Scripted(sent_nothing()), live=False)
    app.hold_grange = None
    async with app.run_test(size=(150, 60)) as pilot:
        await pilot.pause()
        app.push_screen(SettingsScreen(settings.load(), lambda: app.snap, app.read_grange))
        await pilot.pause()
        await pilot.click("#fingerprint-do")
        await pilot.pause()
        assert not (isolated / "settings.json").exists()
