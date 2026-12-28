# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""What signs the viewer's calls (signing.py): the key the settings name, opened with the
passphrase the system's store keeps, and with no key but a read-only agent's.

The store here is a stand-in that keeps what it is given in a dict. No test reaches the real
one (conftest.py), and a Signer that was given no stand-in would."""
import base64
import threading
from pathlib import Path

import pytest

import desktop
import linux_desktop
import mac_desktop
import signing
import signkey
from test_signkey import OTHER, PASSPHRASE, PEM, a_folder, an_entry, checks, der, pem_of, private_key_info


class Store(desktop.Desktop):
    """A system's store of secrets, as far as a Signer knows one."""
    secret_store = "the stand-in"

    def __init__(self, kept=None, takes=True, forms=None):
        self.kept = dict(kept or {})
        self.takes, self.forms, self.asked = takes, forms, []

    def app_log_dir(self, app):
        return Path(app)

    def app_data_dir(self, app):
        return Path(app)

    def read_secret(self, name):
        self.asked.append(("read", name))
        if name not in self.kept:
            return (), "the stand-in holds none"
        return (self.forms(self.kept[name]) if self.forms else (self.kept[name],)), ""

    def keep_secret(self, name, secret):
        self.asked.append(("keep", name))
        if not self.takes:
            return "the stand-in would not take it"
        self.kept[name] = secret
        return ""


def signer(path, store, wall=lambda: 1798362000.5) -> signing.Signer:
    return signing.Signer(str(path), wall=wall, here=lambda: store)


def test_with_no_key_file_named_nothing_is_signed_and_nothing_is_asked_of_the_store():
    store = Store()
    none = signer("", store)
    assert none.status.state == "none" and none.open().state == "none"
    assert none.headers("GET", "/v1/mesh") == {} and store.asked == []
    assert signer("   ", store).status.state == "none"


def test_a_key_file_that_is_named_is_unopened_until_it_is_tried(tmp_path):
    path = a_folder(tmp_path, an_entry())
    waiting = signer(path, Store())
    assert (waiting.status.state, waiting.status.key_file) == ("unopened", str(path))
    assert waiting.headers("GET", "/v1/mesh") == {}


def test_a_passphrase_that_is_typed_opens_the_key_and_is_kept_for_the_next_start(tmp_path):
    path, store = a_folder(tmp_path, an_entry(group="staging", serial=4)), Store()
    first = signer(path, store)
    assert first.open().state == "locked" and first.status.words == "it needs its passphrase"
    said = first.open(PASSPHRASE)
    assert (said.state, said.words, said.agent, said.group, said.key_serial) == ("ready", "", "mira-reader", "staging", 4)
    assert said.kept == "the stand-in" and store.kept == {signing.secret_name(path): PASSPHRASE}
    again = signer(path, store)                                    # the viewer, started again
    assert again.open().state == "ready" and again.status.kept == "the stand-in"
    assert again.status.agent == "mira-reader"


def test_a_call_is_signed_by_this_computers_clock_in_milliseconds(tmp_path):
    key = signer(a_folder(tmp_path, an_entry()), Store())
    key.open(PASSPHRASE)
    headers = key.headers("GET", "/v1/agents?after=9&wait=1")
    assert headers["Grange-Signed-At"] == "1798362000500" and headers["Grange-Signer-Kind"] == "read_only_agent"
    text = signkey.call_text(signkey.entry(an_entry()), 1798362000500, "GET", "/v1/agents?after=9&wait=1")
    assert checks(signkey.read(PEM, PASSPHRASE).public, base64.b64decode(headers["Grange-Signature"]), text)


def test_a_passphrase_that_is_not_the_keys_is_not_kept(tmp_path):
    path, store = a_folder(tmp_path, an_entry()), Store()
    wrong = signer(path, store)
    assert (wrong.open("not it").state, wrong.status.words) == ("locked", "that is not its passphrase")
    assert store.kept == {} and wrong.headers("GET", "/v1/mesh") == {}


def test_a_kept_passphrase_that_is_another_files_is_said_and_the_right_one_takes_its_place(tmp_path):
    path = a_folder(tmp_path, an_entry())
    store = Store({signing.secret_name(path): "the one before"})
    stale = signer(path, store)
    assert stale.open().state == "locked" and "kept in the stand-in is not this file's" in stale.status.words
    assert stale.open(PASSPHRASE).state == "ready" and store.kept == {signing.secret_name(path): PASSPHRASE}


def test_each_form_the_store_gives_a_secret_back_in_is_tried(tmp_path):
    """The Keychain may give one back as the hex of its bytes (desktop.Desktop.read_secret)."""
    path = a_folder(tmp_path, an_entry())
    store = Store({signing.secret_name(path): PASSPHRASE}, forms=lambda kept: (kept.encode().hex(), kept))
    assert signer(path, store).open().state == "ready"


def test_a_key_with_no_passphrase_on_it_opens_without_the_store_being_asked(tmp_path):
    plain = pem_of(private_key_info(der(0x80, bytes(range(32)))))
    public = signkey.read(plain).public
    store = Store()
    open_key = signer(a_folder(tmp_path, an_entry(public=public), key=plain), store)
    assert (open_key.open().state, open_key.status.kept) == ("ready", "") and store.asked == []


@pytest.mark.parametrize("entries, kind", [
    ((), "no entry"), ((an_entry(kind="lead_agent", agent="mira-web"),), "lead agent's"),
    ((an_entry(public=OTHER),), "no entry")])
def test_a_key_that_is_not_a_read_only_agents_signs_nothing_and_its_passphrase_is_not_kept(tmp_path, entries, kind):
    """It opens, so the passphrase was right, and it is still not kept: the store holds the
    passphrase of no key the viewer will not sign with."""
    path, store = a_folder(tmp_path, *entries), Store()
    turned = signer(path, store)
    said = turned.open(PASSPHRASE)
    assert said.state == "problem" and said.words == str(signkey.misfit(signkey.load(path, PASSPHRASE)))
    assert signkey.misfit(signkey.load(path, PASSPHRASE)).kind == kind
    assert turned.headers("GET", "/v1/mesh") == {} and store.kept == {} and (said.agent, said.group) == ("", "")


def test_a_file_that_is_no_key_file_is_a_problem_with_the_key_readers_words(tmp_path):
    store = Store()
    missing = signer(tmp_path / "nowhere-private.pem", store)
    assert (missing.open().state, missing.status.words) == ("problem", "there is no such file")
    (tmp_path / "notes-private.pem").write_text("not a key")
    notes = signer(tmp_path / "notes-private.pem", store)
    assert notes.open(PASSPHRASE).state == "problem" and "PEM" in notes.status.words
    assert store.asked == []


def test_a_store_that_would_not_take_the_passphrase_leaves_the_key_open_and_says_so(tmp_path):
    path, store = a_folder(tmp_path, an_entry()), Store(takes=False)
    key = signer(path, store)
    said = key.open(PASSPHRASE)
    assert said.state == "ready" and said.kept == "" and "was not kept (the stand-in would not take it)" in said.words
    assert key.headers("GET", "/v1/mesh") != {}


def test_where_there_is_no_store_the_passphrase_is_asked_for_at_each_start(tmp_path):
    class Bare(Store):
        secret_store = ""
        read_secret, keep_secret = desktop.Desktop.read_secret, desktop.Desktop.keep_secret

    path = a_folder(tmp_path, an_entry())
    key = signer(path, Bare())
    assert key.open().state == "locked"
    assert key.open(PASSPHRASE).state == "ready" and "was not kept" in key.status.words
    assert signer(path, Bare()).open().state == "locked"


class Waits(Store):
    """A store that answers when it is let, with what it held when it was asked: the Keychain
    with its dialog up."""

    def __init__(self, kept=None, on: str = "read"):
        super().__init__(kept)
        self.on, self.asked_it, self.let = on, threading.Event(), threading.Event()

    def _wait(self, what: str) -> None:
        if what == self.on:
            self.asked_it.set()
            assert self.let.wait(5)

    def read_secret(self, name):
        answer = super().read_secret(name)
        self._wait("read")
        return answer

    def keep_secret(self, name, secret):
        self._wait("keep")
        return super().keep_secret(name, secret)


def in_a_thread(work) -> tuple:
    said = []
    thread = threading.Thread(target=lambda: said.append(work()), daemon=True)
    thread.start()
    return thread, said


def test_a_store_that_answers_late_does_not_close_a_key_the_passphrase_opened_meanwhile(tmp_path):
    """The key is tried with no passphrase as the viewer starts, and the store is asked. While
    it is, the passphrase is typed in the settings and opens the key. The store then says it
    keeps none, which was so when it was asked."""
    path, store = a_folder(tmp_path, an_entry()), Waits()
    key = signer(path, store)
    first, said = in_a_thread(key.open)
    assert store.asked_it.wait(5)
    assert key.open(PASSPHRASE).state == "ready"
    store.let.set()
    first.join(5)
    assert key.status.state == "ready" and key.headers("GET", "/v1/mesh") != {}
    assert said[0].state == "ready", "the late try is told how the key is now, not what it found"


def test_what_a_late_try_found_does_not_take_the_place_of_what_a_later_one_said(tmp_path):
    path, store = a_folder(tmp_path, an_entry()), Waits()
    key = signer(path, store)
    first, _ = in_a_thread(key.open)
    assert store.asked_it.wait(5)
    assert key.open("not it").words == "that is not its passphrase"
    store.let.set()
    first.join(5)
    assert (key.status.state, key.status.words) == ("locked", "that is not its passphrase")


def test_a_key_that_opened_is_taken_though_a_later_try_came_back_before_it(tmp_path):
    """The passphrase is typed and opens the key, and the store is slow to take it. A try with
    no passphrase, begun after it, comes back first: locked. The key is open all the same."""
    path, store = a_folder(tmp_path, an_entry()), Waits(on="keep")
    key = signer(path, store)
    typed, said = in_a_thread(lambda: key.open(PASSPHRASE))
    assert store.asked_it.wait(5)
    assert key.open().state == "locked"
    store.let.set()
    typed.join(5)
    assert said[0].state == "ready" and key.status.state == "ready" and key.status.kept == "the stand-in"
    assert key.headers("GET", "/v1/mesh") != {}


def test_a_key_that_stops_being_usable_stops_signing(tmp_path):
    path, store = a_folder(tmp_path, an_entry()), Store()
    key = signer(path, store)
    assert key.open(PASSPHRASE).state == "ready" and key.headers("GET", "/v1/mesh")
    (tmp_path / "mira-reader-entry-1.json").unlink()
    assert key.open().state == "problem" and key.headers("GET", "/v1/mesh") == {}


def test_the_name_a_passphrase_is_kept_under_is_one_either_store_takes_and_says_nothing_of_the_file(tmp_path):
    one, other = signing.secret_name(tmp_path / "mira-reader-private.pem"), signing.secret_name(tmp_path / "b.pem")
    assert one != other and one == signing.secret_name(tmp_path / "x" / ".." / "mira-reader-private.pem")
    assert one.startswith("sign-key/") and "mira" not in one and len(one) == len("sign-key/") + 32
    assert mac_desktop.SECRET_NAME.fullmatch(one) and linux_desktop.SECRET_NAME.fullmatch(one)
    assert signing.secret_name(Path("barn\ud800.pem"))            # a name no file has still makes one


def test_a_key_file_named_from_the_home_folder_is_found_there(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    a_folder(tmp_path, an_entry())
    assert signing.key_path("~/mira-reader-private.pem") == tmp_path / "mira-reader-private.pem"
    assert signer("~/mira-reader-private.pem", Store()).open(PASSPHRASE).state == "ready"
    assert signing.key_path("~nobody-of-that-name/k.pem") == Path("~nobody-of-that-name/k.pem")


def test_a_signer_given_no_store_would_ask_the_systems_and_a_test_cannot(tmp_path):
    key = signing.Signer(str(a_folder(tmp_path, an_entry())))
    with pytest.raises(pytest.fail.Exception):
        key.open()
