# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""
User settings for agent-grange-viz, persisted as settings.json next to the code, or, when
running as the packaged app, where the platform keeps such files (apppaths.data_dir)
(override the path with AGENT_GRANGE_VIZ_SETTINGS). Add a setting by adding a field with a
default; unknown or malformed keys in the file are ignored so an old file never breaks
startup.

Which grange is read is set here: its address and its port, 127.0.0.1:7788 until another is
given. The settings screen (settingsscreen.py) writes them as they are typed. One run can be
given another grange without the file being touched, in the environment:

    AGENT_GRANGE_VIZ_GRANGE=192.168.1.20          another address, the port as the file has it
    AGENT_GRANGE_VIZ_GRANGE=192.168.1.20:17981    another address and another port
    AGENT_GRANGE_VIZ_GRANGE=:17981                another port, the address as the file has it
    AGENT_GRANGE_VIZ_GRANGE=[fd7a::5]:7788        an IPv6 address is in brackets before a port

The key the viewer signs its calls with is named here too: the file of a read-only agent's
private key, as agent-grange's make new-key writes one (signkey.py). Its name is all that is
kept here. Nothing secret belongs in this file: the key's passphrase goes to the system's own
store of secrets (signing.py), and is in no file of the viewer's.

The fingerprint a person confirmed for each grange is kept here as well, by the grange's
address and port, so that one is asked about once, whichever way the grange was named
(grange_tls.py). It is no secret. A grange that has none here is sent nothing.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import ClassVar, Mapping, Optional

import address
import grange_tls
from apppaths import data_dir, write_json
from model import DEFAULT_HOST, DEFAULT_PORT

log = logging.getLogger("agent_grange_viz.settings")

DEFAULT_PATH = data_dir() / "settings.json"
GRANGE_ENV = "AGENT_GRANGE_VIZ_GRANGE"   # names the grange to read, for one run: an address, an address
                                         # and a port, or a colon and a port (address.parse)


_unwritten: dict = {}                    # the fingerprints confirmed and forgotten in this run that could not
                                         # be written: the file's path -> {the grange: its fingerprint, "" for
                                         # one forgotten}. load() puts them over what the file has


@dataclass
class Settings:
    grange_host: str = DEFAULT_HOST     # where the grange's API is: an IP address or a host's name
    grange_port: int = DEFAULT_PORT     # and its port there: GRANGE_PORT in its .env (1 to PORT_MOST)
    grange_tls_keys: dict = field(default_factory=dict)     # the TLS key each grange is held to: its address
                                        # and port, as address.written() has them, and the hash of the key,
                                        # its fingerprint, that a person confirmed for it (grange_tls.py). A
                                        # grange that is not here is sent nothing. agent-farm and
                                        # agent-frolic keep the same, by this name
    grange_key_file: str = ""           # the file of the read-only agent's private key the calls are signed
                                        # with; "": none, and no call is made

    PORT_DEFAULT: ClassVar[int] = DEFAULT_PORT
    PORT_MOST: ClassVar[int] = address.PORT_MOST
    KEY_FILE_MOST: ClassVar[int] = 1024             # characters of a key file's name that are kept

    @classmethod
    def path(cls) -> Path:
        return Path(os.environ.get("AGENT_GRANGE_VIZ_SETTINGS") or DEFAULT_PATH)

    @classmethod
    def load(cls) -> "Settings":
        """The settings as the file has them, and what this run could not write there of the
        granges' fingerprints."""
        s = cls._read()
        for where, print_ in _unwritten.get(cls.path(), {}).items():
            s._hold(where, print_)
        return s

    @classmethod
    def _read(cls) -> "Settings":
        s = cls()
        p = cls.path()
        try:
            data = json.loads(p.read_text())
        except FileNotFoundError:
            return s
        except Exception as e:
            log.warning("could not read %s: %r (using defaults)", p, e)
            return s
        if not isinstance(data, dict):
            return s
        for f in fields(cls):
            if f.name in data and type(data[f.name]) is type(getattr(s, f.name)):
                setattr(s, f.name, data[f.name])
        if not 1 <= s.grange_port <= cls.PORT_MOST:          # not a TCP port: nothing could answer there
            log.warning("grange_port %d in %s is not a port (1 to %d); using %d",
                        s.grange_port, p, cls.PORT_MOST, cls.PORT_DEFAULT)
            s.grange_port = cls.PORT_DEFAULT
        host = address.host_of(s.grange_host)                # as it is kept: a name in lower case
        if host is None:                                     # what it holds is not written out: it may be anything
            log.warning("grange_host in %s is not %s; using %s", p, address.ADDRESS_WORDS, DEFAULT_HOST)
        s.grange_host = host or DEFAULT_HOST
        s.grange_tls_keys = _tls_keys(s.grange_tls_keys, p)
        s.grange_key_file = key_file_of(s.grange_key_file) or ""
        return s

    def save(self) -> bool:
        """Write them to the file. False when it could not be written: the log says why, and
        the file is as it was."""
        saved = write_json(self.path(), asdict(self))
        if saved:
            _unwritten.pop(self.path(), None)                # the file has them now
        return saved

    def _hold(self, where: str, print_: str) -> None:
        if print_:
            self.grange_tls_keys[where] = print_
        else:
            self.grange_tls_keys.pop(where, None)

    def hold(self, where: str, print_: str) -> bool:
        """Hold the grange at `where`, its address and port as address.written() has them, to a
        fingerprint a person confirmed, or to none ("") once it was forgotten, and write the
        file. False when that could not be written: it holds for this run all the same,
        whichever grange is read in between."""
        self._hold(where, print_)
        saved = self.save()
        if not saved:
            _unwritten.setdefault(self.path(), {})[where] = print_
        return saved


def _tls_keys(saved: dict, path: Path) -> dict:
    """What the settings file holds of the granges' fingerprints, with each address as it is
    looked up. An entry that is not an address, a port and a key's hash is left out, and the
    log says that one was: the grange it was meant for is asked about again, and never sent to
    on half an entry."""
    out = {}
    for where, held in saved.items():
        try:
            host, port = address.parse(where)
        except ValueError:
            host = port = None
        if host is None or port is None or not grange_tls.is_hash(held):
            log.warning("grange_tls_keys in %s has an entry that is not an address, a port and a key's hash "
                        "(sha256: and 64 digits); it is passed over", path)
            continue
        out[address.written(host, port)] = held
    return out


def held(settings: Settings, host: str, port: int) -> str:
    """The fingerprint a person confirmed for the grange at an address and a port, "" for none."""
    return settings.grange_tls_keys.get(address.written(host, port), "")


def key_file_of(text: str) -> Optional[str]:
    """The name of a key file as it is kept: what was typed, without the space around it.
    None for what is no name of a file: too long, or with a character that is not seen in
    it. "" names none."""
    name = text.strip()
    if len(name) > Settings.KEY_FILE_MOST or any(ord(c) < 32 or ord(c) == 127 for c in name):
        return None
    return name


def load() -> Settings:
    """The settings as the file has them, for a caller that holds the module: Settings.load()."""
    return Settings.load()


def named(environ: Optional[Mapping] = None, quiet: bool = False) -> tuple:
    """(address, port) as AGENT_GRANGE_VIZ_GRANGE names them, each None where it names none.
    Both are None when it is not set, and when what it holds names no grange: the log says
    so, and nothing is taken from half of it. `quiet` is for a caller that only shows what
    was named, after the viewer has started: the log has it from the start, once."""
    text = (os.environ if environ is None else environ).get(GRANGE_ENV, "").strip()
    if not text:
        return None, None
    try:
        return address.parse(text)
    except ValueError as why:                                # what it holds is not written out either
        if not quiet:
            log.warning("%s does not name a grange (%s); using the settings", GRANGE_ENV, why)
        return None, None


def grange(settings: Settings, environ: Optional[Mapping] = None) -> tuple:
    """(address, port) of the grange a viewer reads as it starts: what the environment names,
    and the settings' for whatever it does not."""
    host, port = named(environ)
    return host or settings.grange_host, port or settings.grange_port


def save(settings: Settings) -> bool:
    return settings.save()
