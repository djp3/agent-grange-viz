# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""The settings, which s opens over the window: the address and the port of the grange to
read are typed there, saved, and read at once."""
from __future__ import annotations

import json

from textual.widgets import Input

import main
import settings
from demo import DemoSource
from model import Snapshot
from settingsscreen import SettingsScreen
from standins import Scripted, drive, healthy, not_running, today


def window(source=None):
    """A window that reads `source`, and whatever it is told to read after that: `made` holds
    the sources it asked for, each one of a grange that has not answered yet."""
    made = []

    def connect(host: str, port: int):
        made.append(Scripted(Snapshot(reachable=False, ever_reached=False, host=host, port=port)))
        return made[-1]

    return main.GrangeViz(source or Scripted(today([healthy("alice")])), live=False, connect=connect), made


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
        assert saved(isolated) == {"grange_host": "192.168.1.20", "grange_port": 7788}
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
        assert saved(isolated) == {"grange_host": "127.0.0.1", "grange_port": 17981}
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
        assert saved(isolated) == {"grange_host": "192.168.1.20", "grange_port": 7788} and len(made) == 1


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
        assert field(app, "port").value == "7788" and saved(isolated) == {"grange_host": "127.0.0.1", "grange_port": 7788}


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
        assert not app.over and saved(isolated) == {"grange_host": "grange.local", "grange_port": 7788}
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
        assert saved(isolated / "in-the-way") == {"grange_host": "192.168.1.20", "grange_port": 7788}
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
        assert saved(isolated) == {"grange_host": "127.0.0.1", "grange_port": 17981}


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
