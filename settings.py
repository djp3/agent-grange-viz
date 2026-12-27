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

Nothing secret belongs here, and the viewer has none: the grange's API asks for no token, and
it is all the viewer reads.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import ClassVar, Mapping, Optional

import address
from apppaths import data_dir, write_json
from model import DEFAULT_HOST, DEFAULT_PORT

log = logging.getLogger("agent_grange_viz.settings")

DEFAULT_PATH = data_dir() / "settings.json"
GRANGE_ENV = "AGENT_GRANGE_VIZ_GRANGE"   # names the grange to read, for one run: an address, an address
                                         # and a port, or a colon and a port (address.parse)


@dataclass
class Settings:
    grange_host: str = DEFAULT_HOST     # where the grange's API is: an IP address or a host's name
    grange_port: int = DEFAULT_PORT     # and its port there: GRANGE_PORT in its .env (1 to PORT_MOST)

    PORT_DEFAULT: ClassVar[int] = DEFAULT_PORT
    PORT_MOST: ClassVar[int] = address.PORT_MOST

    @classmethod
    def path(cls) -> Path:
        return Path(os.environ.get("AGENT_GRANGE_VIZ_SETTINGS") or DEFAULT_PATH)

    @classmethod
    def load(cls) -> "Settings":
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
        return s

    def save(self) -> bool:
        """Write them to the file. False when it could not be written: the log says why, and
        the file is as it was."""
        return write_json(self.path(), asdict(self))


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
