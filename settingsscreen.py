# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""
The settings: which grange the viewer reads, and the key it signs its calls with.

s opens them over the window, as agent-farm's s opens its settings, and esc returns. The
first two are the address of the grange, and its port. Each is saved to the settings file when
Enter says it is done, or when its field is left for the other with something else in it,
and the viewer goes over to that grange at once, with no restart. A field left as it was is
no word at all: looking through the settings changes nothing. What is typed that is no
address, or no port, is not saved, and the line under the fields says why.

That line otherwise says how the reading goes: which grange is read, and whether it answers.
It is where to see that something answers at the address just typed.

AGENT_GRANGE_VIZ_GRANGE (settings.py) names a grange for one run, over what is saved here. A
viewer started with it says so on this screen, since what the fields hold is then not what
it read as it started. What is typed here is read from then on all the same: it is the
newest word, and the file keeps it. So is Enter on a field as it stands: it asks for the
grange the fields name.

Under them is the grange's fingerprint: the hash of the key it shows on its encrypted port
(grange_tls.py). The first time a grange is read, nothing is sent to it: its fingerprint is
shown here, to compare with the one `make up` printed, or the one the grange's user sent, and
a button confirms it for that address and port. From then on the viewer sends nothing to
whatever shows another one there. A grange that does is shown with both, and the button
forgets the old one, which is for when its user says the key is new; the new one is then
asked about as the first was. What is confirmed is saved to the settings file, by address
and port. It is no secret.

The other two are the key: the file of a read-only agent's private key, as agent-grange's
make new-key writes one, and its passphrase. A grange answers signed calls only, and the
viewer makes no other. The file's name is saved like the address; the key is then opened, with the
passphrase the system's store keeps for it if it keeps one, and the line under the two fields
says what came of it: whose key it is, by the entry file beside it, or why it cannot be used.
Nothing but a read-only agent's key is signed with (signkey.misfit). The passphrase is typed
once: when it opens the key it goes to the system's store (the Keychain, the desktop's
keyring) and its field is emptied. It is never saved to the settings file, never drawn, and
never logged. Opening a key reads files and may wait on that store, so it is done off the
thread that draws.

Nothing here is drawn as it was typed unless it is an address or a port: what was refused is
shown through fmt.one_line, cut short.
"""
from __future__ import annotations

import time
from typing import Callable, Optional

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.css.query import NoMatches
from textual.screen import Screen
from textual.widgets import Button, Input, Label, Static

import address
import hints
import settings as settings_module
import signing as signing_module
import stack
from fmt import age, one_line
from model import DEFAULT_HOST, DEFAULT_PORT, Signing, Snapshot
from theme import CRIT, DIVIDER, GOOD, INK, INK2, MUTED, PLANE, RAISED, SURFACE, WARN

SHOWN_MOST = 40                          # how much of what was refused is shown back
SETTLE_S = 2.0                           # how long the fingerprint's button must be left alone, after what it
                                         # would do has changed, before it does that: the second click of a
                                         # double click, and an Enter held down, land on a button that has since
                                         # become another. A held key first repeats after up to 1.8 s on a Mac
ADDRESS_MOST = len("https://[]:65535/") + address.NAME_MOST      # characters taken of an address: the longest
                                         # name, with all that may be written around it
PASSPHRASE_MOST = 1024                   # characters of a passphrase that are taken: a secret's bytes are
                                         # bounded by what each system's store takes of one


def reading(snap: Snapshot, reads: bool = True) -> Text:
    """One line on how the reading goes: which grange is read, and whether it answers."""
    if snap.demo:
        return Text("The demo is showing, which reads no grange. What is set here is read when the viewer "
                    "next starts without it.", style=MUTED)
    line = Text()
    if snap.unsent is not None:
        line.append("✗ ", style=CRIT)
        line.append(f"Reading {snap.where}: ", style=INK)
        what = stack.unsent_words(snap)[0]
        line.append(f"nothing is sent to it. {what[:1].upper()}{what[1:]}.", style=INK2)
    elif snap.refusal is not None:
        line.append("✗ ", style=CRIT)
        line.append(f"Reading {snap.where}: ", style=INK)
        line.append(f"it turns the viewer's calls away. {stack.refusal_words(snap)[0].capitalize()}.", style=INK2)
    elif not snap.reachable:
        line.append("✗ ", style=CRIT)
        line.append(f"Reading {snap.where}: ", style=INK)
        if snap.ever_reached:
            gone = f" for {age(snap.unreachable_for)}" if snap.unreachable_for is not None else ""
            line.append(f"nothing answers there{gone}.", style=INK2)
        else:
            line.append("nothing has answered there yet.", style=INK2)
    elif snap.refusing:
        line.append("✗ ", style=CRIT)
        line.append(f"Reading {snap.where}: ", style=INK)
        line.append("it answers 503 to everything, since its image is out of date.", style=INK2)
    else:
        line.append("● ", style=GOOD)
        line.append(f"Reading {snap.where}: ", style=INK)
        line.append(f"the grange {snap.me.gid} answers." if snap.me.gid else "it answers.", style=INK2)
    if not reads:
        line.append(" What is set here is read when the viewer next starts.", style=MUTED)
    return line


CONFIRM, FORGET_OLD, FORGET = "Confirm this fingerprint", "Forget the old one", "Forget it"


def fingerprint(snap: Snapshot, reads: bool = True) -> tuple:
    """(what the settings say of the grange's fingerprint, what its button says): the one it
    shows, to compare and confirm; the one confirmed and the other it shows now; or the one it
    is held to. The button says nothing where there is nothing to confirm or forget, and is
    then not shown. A fingerprint is on a line of its own: it is what is compared, digit by
    digit."""
    if snap.demo or not reads:
        return Text("The demo reads no grange, and holds none to a fingerprint.", style=MUTED), ""
    no, out = snap.unsent, Text()
    if stack.looked_at_again(snap):                  # what was seen of it is from before what was just done here
        if snap.held:
            out.append("● ", style=GOOD)
            out.append("This fingerprint is confirmed, and the grange is being looked at again:\n", style=INK)
            out.append(f"  {snap.held}", style=f"bold {INK}")
            return out, FORGET
        out.append("The one confirmed is forgotten, and the grange is being looked at again. What it shows is then "
                   "asked about here.", style=INK2)
        return out, FORGET_OLD if no.kind == "changed" else FORGET
    if no is not None and no.kind == "unconfirmed":
        out.append("? ", style=WARN)
        out.append("It shows this fingerprint, which nobody has confirmed here. Nothing is sent to it until "
                   "somebody has.\n", style=INK)
        out.append(f"  {no.shown}\n", style=f"bold {INK}")
        out.append(f"Compare it with {stack.compare_with(snap)}. If they are the same, confirm it: the viewer then "
                   "reads that grange, sends nothing to any other at its address, and does not ask again.", style=INK2)
        return out, CONFIRM
    if no is not None and no.kind == "changed":
        out.append("✗ ", style=CRIT)
        out.append("It shows another fingerprint than the one confirmed here, and nothing is sent to it.\n", style=INK)
        out.append("  confirmed   ", style=MUTED).append(f"{no.held}\n", style=f"bold {INK}")
        out.append("  shown now   ", style=MUTED).append(f"{no.shown}\n", style=f"bold {INK}")
        known = ("you know that its key is new (after make new-tls-key, or when the grange's volume was lost), or "
                 "its user says so of a grange that a tunnel brings here" if address.is_here(snap.host) else
                 "the grange's user says that its key is new")
        out.append("Either it has a new key or something else answers there, and the viewer cannot tell which. It "
                   f"looks again by itself, and goes on once the confirmed one is back. Forget the old one only if "
                   f"{known}. The new one is then shown here, to compare and confirm.", style=INK2)
        return out, FORGET_OLD
    if snap.held:
        out.append("● ", style=GOOD)
        out.append("Held to the fingerprint that was confirmed here:\n", style=INK)
        out.append(f"  {snap.held}\n", style=f"bold {INK}")
        out.append("The viewer sends nothing to whatever shows another at this address. Forget it when the grange's "
                   "user says its key is new: the one it shows then is asked about here.", style=INK2)
        return out, FORGET
    return Text(f"None is confirmed for {snap.where}. The one a grange shows there is asked about here, once one "
                "answers over an encrypted connection.", style=MUTED), ""


def signing(status: Signing) -> Text:
    """What became of the key the viewer signs with, in a line or two: whose it is, or why it
    cannot be used. A key file's name is shown without its folder, and cut short."""
    name = one_line(signing_module.key_path(status.key_file).name)[:SHOWN_MOST] if status.key_file else ""
    if status.state == "none":
        return Text("No key file is named, so the viewer asks nothing: a grange answers signed calls only, and "
                    "the viewer makes no other.", style=MUTED)
    if status.state == "unopened":
        return Text(f"Opening {name}…", style=INK2)
    line = Text()
    words = one_line(status.words)
    if status.state == "ready":
        line.append("● ", style=GOOD)
        line.append(f"Signing as {status.agent}", style=INK)
        line.append(f", a read-only agent of the group {status.group} (key serial {status.key_serial}).", style=INK2)
        if status.kept:
            line.append(f" Its passphrase is kept in {status.kept}.", style=INK2)
        if words:
            line.append(f" {words[:1].upper()}{words[1:]}.", style=WARN)
        return line
    line.append("✗ ", style=CRIT)
    line.append(f"{name}: ", style=INK)
    line.append(f"{words}.", style=INK2)
    if status.state == "locked":
        line.append(" Type it below, and Enter.", style=MUTED)
    return line


class Page(VerticalScroll, can_focus=False):
    """What the settings are laid out in. It scrolls in a window too short for them, by the
    wheel; it never has the keys, which go to the fields."""


class SettingsScreen(Screen):
    """The settings, over the window. `reading()` gives the Snapshot the window has now, and
    `read(address, port)` has the viewer read another grange. With `reads` False the window
    cannot go over to another (the demo, which reads none): what is typed is saved, and read
    when the viewer next starts. `signer` is what signs the window's calls: a key file that is
    named here is opened by it, so the calls are signed with that key from then on. A window
    that was given none signs nothing, and its settings open no key. `hold(fingerprint)` has
    the window hold the grange it reads to a fingerprint that was just confirmed here, or to
    none ("") once the one confirmed was forgotten."""

    BINDINGS = [Binding("escape", "close", "Back"), Binding("s", "close", "Back"), Binding("q", "close", "Back")]
    DEFAULT_CSS = f"""
    SettingsScreen {{ align: center top; background: {PLANE}; color: {INK}; }}
    #settings-scroll {{ align-horizontal: center; }}
    #settings {{ width: 96; max-width: 100%; height: auto; margin: 1 2; padding: 1 2; border: round {DIVIDER}; }}
    #settings .title {{ text-style: bold; margin-bottom: 1; }}
    #settings .section {{ text-style: bold; color: {INK2}; }}
    #settings .second {{ margin-top: 1; }}
    #settings .row {{ height: 3; }}
    #settings .row Label {{ width: 1fr; padding: 1 1 0 0; color: {INK2}; }}
    #settings Input {{ background: {SURFACE}; color: {INK}; border: tall {DIVIDER}; }}
    #settings #grange-host {{ width: 40; }}
    #settings #grange-port {{ width: 12; }}
    #settings #grange-key {{ width: 58; }}
    #settings #grange-passphrase {{ width: 40; }}
    #settings #status {{ height: auto; margin-top: 1; }}
    #settings #fingerprint {{ height: auto; }}
    #settings #fingerprint-do {{ margin-top: 1; }}
    #settings #signing {{ height: auto; margin-top: 1; }}
    #settings .hint {{ color: {MUTED}; margin-top: 1; }}
    #settings-foot {{ dock: bottom; height: 1; padding: 0 1; background: {RAISED}; }}
    """
    KEYS = [("enter", "Save"), ("tab", "Next field"), ("esc", "Back")]
    AUTO_FOCUS = "#grange-host"                      # typing goes to the address as the settings open

    KEY_FIELDS = ("grange-key", "grange-passphrase")

    def __init__(self, settings: settings_module.Settings, reading: Callable[[], Snapshot],
                 read: Callable[[str, int], None], reads: bool = True,
                 signer: Optional[signing_module.Signer] = None,
                 hold: Optional[Callable[[str], None]] = None) -> None:
        super().__init__()
        self.settings = settings
        self.reading = reading
        self.read = read
        self.reads = reads
        self.hold = hold
        self._seen: tuple = ()                       # what the fingerprint's part said when it was last drawn:
                                                     # (the grange, what it shows that it is not held to, what it
                                                     # is held to, what the button says). The button answers for
        self._seen_at = 0.0                          # that, and for nothing newer, and not within SETTLE_S of
                                                     # when it came to say it, or of the last press since then
        self._print_note: Optional[Text] = None      # what came of the button, until the part says another thing;
        self._note_stays = False                     # that it could not be saved stays until the button is next used,
                                                     # or another grange is read
        self.signer = signer if signer is not None else signing_module.Signer("")
        self._key_note: Optional[Text] = None        # why what was typed of the key was not taken, until more is
        self._named = settings_module.named(quiet=True)    # the grange the environment named as the viewer
                                                     # started, read once: the line under the fields is
                                                     # drawn every second, and it does not change
        self._note: Optional[Text] = None            # why what was typed was not saved, until more is typed
        self._unsaved = False                        # the file could not be written when a field was last done:
                                                     # what the fields hold is not what it holds
        self._leaving = False                        # esc was pressed: what a field holds is left as it is
        self._each_second = None                           # what draws the line under the fields again, each second

    def compose(self) -> ComposeResult:
        with Page(id="settings-scroll"), Vertical(id="settings"):
            yield Static("Settings", classes="title")
            yield Static("The grange to read", classes="section")
            with Horizontal(classes="row"):
                yield Label(f"Its address: {address.ADDRESS_WORDS}  (Enter saves it)")
                yield Input(value=self.settings.grange_host, max_length=ADDRESS_MOST, id="grange-host",
                            placeholder=DEFAULT_HOST)
            with Horizontal(classes="row"):
                yield Label(f"Its port: {address.PORT_WORDS}  (Enter saves it)")
                yield Input(value=str(self.settings.grange_port), max_length=5, restrict=r"[0-9]*",
                            id="grange-port", placeholder=str(DEFAULT_PORT))
            yield Static("", id="status")
            yield Static("Its fingerprint", classes="section second")
            yield Static("", id="fingerprint")
            yield Button(CONFIRM, id="fingerprint-do")
            yield Static("The key the viewer signs its calls with", classes="section second")
            with Horizontal(classes="row"):
                yield Label("Its file: a read-only agent's private key  (Enter opens it)")
                yield Input(value=self.settings.grange_key_file, max_length=settings_module.Settings.KEY_FILE_MOST,
                            id="grange-key", placeholder="~/agent-grange-keys/default/<id>/<id>-private.pem")
            with Horizontal(classes="row"):
                kept = self.signer.store
                yield Label(f"Its passphrase: kept in {kept} once it opens the key  (Enter tries it)" if kept else
                            "Its passphrase: asked for at each start, with nowhere here to keep it  (Enter tries it)")
                yield Input(password=True, max_length=PASSPHRASE_MOST, id="grange-passphrase")
            yield Static("", id="signing")
            yield Static(f"Saved to {settings_module.Settings.path().name} as you change them, but for the "
                         "passphrase · the viewer reads the grange they name at once", classes="hint")
        yield hints.Bar(lambda width: hints.hint_text(self.KEYS), id="settings-foot")

    def on_mount(self) -> None:
        self._show()
        self._each_second = self.set_interval(1.0, self._show)     # "nothing answers there for 12s" moves with the clock
        if self.signer.status.state == "unopened":   # a key file is named and nothing has tried it: the demo, which
            self._open("")                           # reads no grange and so opened none

    # ---------------------------------------------------------------- what it says
    def status(self) -> Text:
        """The line under the fields: why what was typed was not saved, else how the reading
        goes, and under that whether the environment named a grange as the viewer started."""
        out = self._note or reading(self.reading(), self.reads)
        host, port = self._named
        if host or port:                             # said part by part, not as it was written: ::1:7788 is
            named = (address.written(host, port) if host and port else       # one address, and no port
                     f"the address {host} and no port" if host else f"the port {port} and no address")
            out = Text("\n").join([out, Text(f"{settings_module.GRANGE_ENV} names {named}: a viewer starts with "
                                              "that, over what is saved here.", style=MUTED)])
        return out

    def key_status(self) -> Text:
        """The line under the key's two fields: why what was typed was not taken, else what
        became of the key."""
        return self._key_note or signing(self.signer.status)

    def _show(self) -> None:
        try:
            line, key = self.query_one("#status", Static), self.query_one("#signing", Static)
            print_, button = self.query_one("#fingerprint", Static), self.query_one("#fingerprint-do", Button)
        except NoMatches:                            # closing: its parts go before its clock has stopped
            return
        line.update(self.status())
        key.update(self.key_status())
        snap = self.reading()
        said, does = fingerprint(snap, self.reads)
        seen = (snap.where, snap.unsent.shown if snap.unsent is not None else "", snap.held, does)
        if self._seen and seen[0] != self._seen[0]:  # another grange: nothing said of the last is said of it
            self._note_stays = False
        if seen != self._seen:                       # it says another thing: what the button did is over, and
            if not self._note_stays:                 # for a moment it does nothing. Not as the settings open:
                self._print_note = None              # nothing was under the pointer before
            if self._seen:
                self._seen_at = time.monotonic()
            self._seen = seen
        print_.update(Text("\n").join([said, self._print_note]) if self._print_note is not None else said)
        if button.display != bool(does):
            button.display = bool(does)
        if does and str(button.label) != does:
            button.label = does

    # ---------------------------------------------------------------- the fingerprint
    def on_button_pressed(self, event: Button.Pressed) -> None:
        """Confirm the fingerprint the grange shows, or forget the one confirmed for it. What is
        done is about what the screen said when the button was pressed, and nothing newer: a
        grange that has since shown another, or gone back to the confirmed one, is left as it
        is, and the screen says what it shows now."""
        event.stop()
        if event.button.id != "fingerprint-do" or not self._seen or self.hold is None:
            return
        if time.monotonic() - self._seen_at < SETTLE_S:
            self._seen_at = time.monotonic()         # the button has only just come to say this, and is still being
            return                                   # pressed: an Enter held down does nothing however long it is held
        where, shown, held, does = self._seen
        snap = self.reading()
        now = (snap.where, snap.unsent.shown if snap.unsent is not None else "", snap.held,
               fingerprint(snap, self.reads)[1])
        if now != self._seen or not does:
            return self._show()
        print_ = shown if does == CONFIRM else ""
        saved = self.settings.hold(where, print_)
        self.hold(print_)
        words = "Confirmed." if does == CONFIRM else "Forgotten."
        self._print_note = Text(f"{words} The grange is being looked at again." if saved else
                                f"{words} It holds for this run alone: {settings_module.Settings.path().name} "
                                "could not be written, and the log says why.", style=GOOD if saved else CRIT)
        self._note_stays = not saved
        self._seen_at = time.monotonic()             # and for a moment the button does nothing more
        self._show()

    def _say(self, words: Optional[str]) -> None:
        self._note = Text(words, style=CRIT) if words else None
        self._show()

    # ---------------------------------------------------------------- what is typed
    def _commit(self, box: Input, asked: bool = True) -> None:
        """A field is done: what it holds is saved when it is an address, or a port, and the
        viewer reads the grange the two fields name. An emptied field is the usual one again.
        An address may be typed as it is often given, https://grange:7788: a port that comes with
        it goes to the port's field. One with http:// is refused, as address.parse says why.
        `asked` is whether Enter said so. A field that was only left is read when it holds
        something else than it did, and not otherwise: the viewer may have been started on
        another grange than the settings name, and is not to leave it for a Tab."""
        if box.id == "grange-key":
            return self._commit_key(box, asked)
        if box.id == "grange-passphrase":
            return self._try(box) if asked else None
        typed = box.value.strip()
        back = one_line(typed)[:SHOWN_MOST]
        if box.id == "grange-host":
            port = None                              # one comes with the address only when that is written whole
            if "://" in typed:
                try:
                    host, port = address.parse(typed)
                except ValueError as why:
                    return self._say(f"“{back}” is not taken: {why}. Nothing was changed, and the address is still "
                                     f"{self.settings.grange_host}.")
            else:
                host = address.host_of(typed) if typed else DEFAULT_HOST
            if host is None:
                return self._say(f"“{back}” is not an address: {address.ADDRESS_WORDS} is one. Nothing was "
                                 f"changed, and the address is still {self.settings.grange_host}.")
            port = port or self.settings.grange_port
            changed = (host, port) != (self.settings.grange_host, self.settings.grange_port)
            self.settings.grange_host, self.settings.grange_port = host, port
            box.value = host                         # as it is kept: a name in lower case, no brackets, no https://
            self.query_one("#grange-port", Input).value = str(port)
        else:
            port = address.port_of(typed) if typed else DEFAULT_PORT
            if port is None:
                return self._say(f"“{back}” is not a port: {address.PORT_WORDS} is one. Nothing was changed, "
                                 f"and the port is still {self.settings.grange_port}.")
            changed, self.settings.grange_port = port != self.settings.grange_port, port
            box.value = str(port)
        if changed or self._unsaved:
            self._unsaved = not self.settings.save()
        self._note = None
        if changed or asked:
            self.read(self.settings.grange_host, self.settings.grange_port)
        if self._unsaved:                            # it is read, and is gone with this window: say so
            return self._say(f"Not saved: {settings_module.Settings.path().name} could not be written, and the "
                             "log says why. It is lost when the viewer stops. Enter tries again.")
        self._show()

    # ---------------------------------------------------------------- the key
    def _say_key(self, words: Optional[str]) -> None:
        self._key_note = Text(words, style=CRIT) if words else None
        self._show()

    def _commit_key(self, box: Input, asked: bool) -> None:
        """The key file's field is done: its name is saved, and the key in it is opened. An
        emptied field names none, and no call is made from then on. A field that was only left
        is read when it holds something else than it did, as the address is. Enter on the name
        of the key that is open leaves it open: it would be let go to be opened again, and where
        its passphrase is in no store that takes typing it again. One that is not open is tried
        again, which is how a file that was put right is read."""
        named = settings_module.key_file_of(box.value)
        if named is None:
            return self._say_key("That is not the name of a file: it is too long, or holds a character that is "
                                 "not seen. Nothing was changed.")
        changed = named != self.settings.grange_key_file
        if not (changed or asked):
            return
        self.settings.grange_key_file = named
        box.value = named
        if changed or self._unsaved:
            self._unsaved = not self.settings.save()
        self._key_note = None
        status = self.signer.status
        if changed or status.key_file != named or status.state != "ready":
            self.signer.name(named)
            self._open("")
        else:
            self._show()
        if self._unsaved:
            self._say(f"Not saved: {settings_module.Settings.path().name} could not be written, and the "
                      "log says why. It is lost when the viewer stops. Enter tries again.")

    def _try(self, box: Input) -> None:
        """The passphrase's field is done: what it holds is tried on the key file, and the field
        is emptied whatever comes of it. It is held no longer than that, and is drawn nowhere."""
        typed, box.value = box.value, ""
        if not typed:
            return
        if not self.settings.grange_key_file:
            return self._say_key("Name the key file first: a passphrase is some file's.")
        self._key_note = None
        self._open(typed)

    def _open(self, passphrase: str) -> None:
        """Open the key file that is named, off the thread that draws: it reads files, and may
        wait on the system's store of secrets, which may be asking the user."""
        signer = self.signer

        def work() -> None:
            signer.open(passphrase)
            try:
                self.app.call_from_thread(self._opened)
            except Exception:                        # the window closed while the store was asked: nobody to tell
                pass

        self._show()
        self.run_worker(work, thread=True, group="key")

    def _opened(self) -> None:
        """The key was tried. A key that wants its passphrase has the keys go to that field."""
        self._show()
        if self._leaving or self.signer.status.state != "locked":
            return
        try:
            field = self.query_one("#grange-passphrase", Input)
        except NoMatches:
            return
        if self.focused is None or self.focused.id == "grange-key":
            field.focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self._commit(event.input)

    def on_input_blurred(self, event: Input.Blurred) -> None:
        """A field left for the other is done, as Enter says it is, when it was changed. One
        left because the settings are closing, or because the whole window lost the keyboard,
        is not: half an address is not one to go and read."""
        if self._leaving or self.focused is None or self.focused is event.input:
            return
        self._commit(event.input, asked=False)

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id in self.KEY_FIELDS:        # typing another: what was said of the last is over
            if self._key_note is not None and (event.value or event.input.id != "grange-passphrase"):
                self._say_key(None)                  # (the passphrase's field emptied is this screen's own doing)
        elif self._note is not None:
            self._say(None)

    def action_close(self) -> None:
        self._leaving = True
        if self._each_second is not None:
            self._each_second.stop()
        self.dismiss(None)
