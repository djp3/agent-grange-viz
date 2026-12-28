# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""
What signs the viewer's calls: the key the settings name, opened once, and held while the
viewer runs.

A grange of agent-grange 1.3.0 answers no call that is not signed. The viewer signs as a
read-only agent, with the key in the file the settings name (settings.grange_key_file) and
with no other kind of key: signkey.py opens the file, finds the entry file beside it that
says whose key it is, and turns away a key that is not a read-only agent's. A Signer is that
key and what became of opening it: its `status` is what the settings screen and the window
say of it, and `headers()` signs one call.

The key's file is under a passphrase. It is typed once, in the settings, and kept from then
on in the system's own store of secrets (desktop.py: the Keychain, the desktop's keyring),
under a name made from the file's path; it is in no file of the viewer's, and it is never
logged. open() reads it from there. Where there is no such store it is asked for at each
start.

open() reads files and may wait on the store, which may ask the user: it is never called on
the thread that draws. headers() only signs, and may be called from any thread.
"""
from __future__ import annotations

import hashlib
import logging
import os
import threading
import time
from pathlib import Path
from typing import Callable, Optional

import desktop
import signkey
from model import Signing

log = logging.getLogger("agent_grange_viz.signing")

SECRET_PREFIX = "sign-key/"             # before the name a key file's passphrase is kept under
ASKING = ("locked", "wrong passphrase")  # the two ways a key file says it wants a passphrase it was not given


def key_path(named: str) -> Path:
    """The file a setting names, with ~ as the user's home. Never raises."""
    try:
        return Path(named).expanduser()
    except RuntimeError:                # ~name, for a user this computer does not have: as it is written
        return Path(named)


def secret_name(path: Path) -> str:
    """The name a key file's passphrase is kept under in the system's store: made from where
    the file is, so that a viewer given another key file keeps both, and says nothing of
    either. It is letters and digits, which every store takes as a name."""
    return SECRET_PREFIX + hashlib.sha256(os.path.abspath(path).encode("utf-8", "surrogatepass")).hexdigest()[:32]


class Signer:
    """The key the viewer signs its calls with. With no key file named it signs nothing, and
    a grange that wants a signature says so."""

    def __init__(self, key_file: str = "", *, wall: Callable[[], float] = time.time,
                 here: Optional[Callable[[], desktop.Desktop]] = None) -> None:
        self.key_file = key_file.strip()
        self._wall = wall
        self._here = here or (lambda: desktop.current())
        self._lock = threading.Lock()
        self._key: Optional[signkey.Key] = None
        self._status = Signing(state="unopened" if self.key_file else "none", key_file=self.key_file)
        self._tries = 0                 # how many times the key file was tried (open), each with its number,
        self._heard = 0                 # and the newest of them that has said what came of it

    @property
    def status(self) -> Signing:
        with self._lock:
            return self._status

    @property
    def store(self) -> str:
        """What this computer's store of secrets is called ("the Keychain"); "" where it has none."""
        return self._here().secret_store

    def name(self, key_file: str) -> Signing:
        """Sign with the key in this file from now on, or with none (""): what the settings
        screen says when another file is typed. The key held until now is let go at once, and
        the file is not opened here: open() does that."""
        with self._lock:
            self.key_file = key_file.strip()
            self._key = None
            self._status = Signing(state="unopened" if self.key_file else "none", key_file=self.key_file)
            return self._status

    def _is(self, state: str, words: str, key: Optional[signkey.Key], kept: str, of: str, nth: int) -> Signing:
        """What came of the `nth` try at the file `of`, taken unless it is out of date. The tries
        are not in a row: one waits on the store, which may be asking the user, while another has
        the passphrase that was just typed. A key that opened is the file's key whenever it comes.
        Anything else is the word of that moment only, and is not taken once a later try has
        said what came of it: the store's "I keep none" does not close a key the passphrase
        opened while it was being asked."""
        entry = key.entry if key is not None else None
        with self._lock:
            if of != self.key_file:                         # another file was named while this one was being
                return self._status                         # opened: what came of this one is no longer asked
            if state != "ready" and nth < self._heard:
                return self._status
            self._heard = max(self._heard, nth)
            status = Signing(state=state, words=words, key_file=of, kept=kept,
                             agent=entry.agent if entry else "", group=entry.group if entry else "",
                             key_serial=entry.key_serial if entry else 0)
            self._key, self._status = (key if state == "ready" else None), status
        log.info("the key the viewer signs with: %s", state)        # and no more: a problem's words may name an agent
        return status

    def open(self, passphrase: str = "") -> Signing:
        """Open the key file, and say what came of it. With a passphrase, it is the one just
        typed: when it opens the key it is kept in the system's store. With none, the key is
        tried as it is, and if it wants a passphrase the store is asked for the one it keeps.
        A key that opens is still turned away when it is not a read-only agent's
        (signkey.misfit). Never raises, and never on the thread that draws. It may be called
        while another call of it waits on the store: _is says whose word is taken, and what is
        returned is the key's status as it then is."""
        with self._lock:
            named = self.key_file
            self._tries += 1
            nth = self._tries

        def came(state: str, words: str = "", key: Optional[signkey.Key] = None, kept: str = "") -> Signing:
            return self._is(state, words, key, kept, named, nth)

        if not named:
            return came("none")
        path, store = key_path(named), self._here()
        typed, kept, key = bool(passphrase), "", None
        try:
            key = signkey.load(path, passphrase)
        except signkey.KeyProblem as problem:
            if typed or problem.kind != "locked":
                return came("locked" if problem.kind in ASKING else "problem", str(problem))
        if key is None:                         # it wants a passphrase, and none was typed: the one that is kept
            forms, why_not = store.read_secret(secret_name(path))
            for form in forms:
                try:
                    key = signkey.load(path, form)
                except signkey.KeyProblem as problem:
                    if problem.kind not in ASKING:
                        return came("problem", str(problem))
                    continue
                kept = store.secret_store
                break
            else:
                if forms:
                    return came("locked", f"the passphrase kept in {store.secret_store or 'the store'} is not "
                                          "this file's: it needs its own")
                return came("locked", "it needs its passphrase")
        problem = signkey.misfit(key)
        if problem is not None:
            return came("problem", str(problem))
        if typed:
            why_not = store.keep_secret(secret_name(path), passphrase)
            kept = "" if why_not else store.secret_store
            if why_not:                         # the key is open all the same: it is asked for again next time
                log.info("the passphrase was not kept: %s", why_not)
                return came("ready", f"its passphrase was not kept ({why_not}), and is asked for when the "
                                     "viewer next starts", key)
        return came("ready", "", key, kept)

    def headers(self, method: str, target: str, body: Optional[bytes] = None) -> dict:
        """The headers that sign one call (signkey.call_headers), by this computer's clock;
        none while there is no key to sign with."""
        with self._lock:
            key = self._key
        if key is None:
            return {}
        return signkey.call_headers(key, int(self._wall() * 1000), method, target, body)
