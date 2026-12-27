# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""Linux's side of desktop.py: the XDG folders, and the desktop's keyring.

A secret of the viewer's is kept in the keyring the desktop has (GNOME Keyring, KWallet),
through libsecret's secret-tool, as agent-farm does it. Where that tool is not installed
there is nowhere to keep one, and the Desktop says so. A secret goes to the tool and comes
back from it as the bytes of its UTF-8, whatever the session's locale writes text in: one
kept under one locale is the same one under another."""
from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
from pathlib import Path

import desktop

log = logging.getLogger("agent_grange_viz.linux")

SECRET_TOOL = "/usr/bin/secret-tool"    # libsecret-tools: the desktop's keyring (GNOME Keyring, KWallet)
SECRET_SERVICE = "agent-grange-viz"     # the keyring items the viewer keeps for itself
# What a name may be. It is an argument of secret-tool's, which reads one that begins with a
# hyphen as an option of its own: a name begins with a letter or a digit.
SECRET_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}")
SECRET_TIMEOUT_S = 30           # the keyring may be asking the user to unlock it
SECRET_BYTES_MOST = 8192        # what secret-tool reads of a secret: it keeps those, leaves the rest, and ends well


def _use_system_libraries() -> None:
    """PyInstaller's Linux bootloader puts the packaged app's own libraries on LD_LIBRARY_PATH,
    and every program started from here would load those: the system's secret-tool with the
    libraries of the day the package was built. Give them back the path from before. This
    process is not affected, since the loader read the variable when it started."""
    if getattr(sys, "frozen", False) and "LD_LIBRARY_PATH" in os.environ:
        before = os.environ.pop("LD_LIBRARY_PATH_ORIG", None)
        if before is None:
            del os.environ["LD_LIBRARY_PATH"]
        else:
            os.environ["LD_LIBRARY_PATH"] = before


_use_system_libraries()         # while loading: before anything here or elsewhere starts a program


def xdg_folder(name: str, otherwise: str) -> Path:
    """A folder the XDG rules name by a variable. They say a path that is not absolute is to be
    ignored, as one that is not set."""
    value = os.environ.get(name, "")
    return Path(value) if os.path.isabs(value) else Path.home() / otherwise


def secret_tool() -> str:
    """libsecret's command-line tool, which talks to the desktop's keyring; "" when it is not
    installed. Ubuntu has it in the libsecret-tools package."""
    return SECRET_TOOL if os.access(SECRET_TOOL, os.X_OK) else ""


def read_secret(name: str) -> tuple[tuple[str, ...], str]:
    """A secret keep_secret() put in the keyring, as (forms, why not). It is what secret-tool
    writes, whole: the tool ends it with a line feed for a terminal and not for a program, so
    a line feed at the end is the secret's own. Where there is none the tool ends with 1 and
    says nothing; it ends with 1 as well when the keyring cannot be reached or stays locked,
    and then says why, which is how the two are told apart."""
    tool = secret_tool()
    if not tool:
        return (), "secret-tool is not installed"
    if not SECRET_NAME.fullmatch(name):
        return (), "not a name a secret is kept under"
    try:
        r = subprocess.run([tool, "lookup", "service", SECRET_SERVICE, "account", name],
                           capture_output=True, timeout=SECRET_TIMEOUT_S, check=False)
    except subprocess.TimeoutExpired:
        return (), "the keyring did not answer"
    except OSError:
        return (), "secret-tool would not run"
    if r.returncode != 0 and (r.returncode != 1 or r.stderr.strip()):
        log.info("reading a secret from the keyring failed (exit %d)", r.returncode)
        return (), "the keyring would not give it"
    if r.returncode != 0 or not r.stdout:
        return (), "the keyring holds none"
    try:
        return (r.stdout.decode("utf-8"),), ""
    except UnicodeDecodeError:          # not one keep_secret() put there
        return (), "what the keyring holds is not text"


def keep_secret(name: str, secret: str) -> str:
    """Put a secret in the keyring under a name, in place of the one there; "" when done.
    secret-tool reads it from its standard input, so it is on no command line. One longer
    than the tool reads is refused before the tool is run: its first part would be kept, in
    place of the secret already there, and nothing would say so."""
    tool = secret_tool()
    if not tool:
        return "secret-tool is not installed (the libsecret-tools package), so there is nowhere to keep it"
    if not SECRET_NAME.fullmatch(name):
        return "that is not a name a secret can be kept under"
    if not secret:
        return "there is nothing to keep"
    try:
        sent = secret.encode("utf-8")
    except UnicodeEncodeError:          # half of a character that takes two, by itself
        return "it holds a character that cannot be written"
    if len(sent) > SECRET_BYTES_MOST:
        return "it is too long to keep"
    try:
        r = subprocess.run([tool, "store", "--label", f"{SECRET_SERVICE}: {name}",
                            "service", SECRET_SERVICE, "account", name],
                           input=sent, capture_output=True, timeout=SECRET_TIMEOUT_S, check=False)
    except subprocess.TimeoutExpired:
        return "the keyring did not answer"
    except OSError:
        return "secret-tool would not run"
    if r.returncode != 0:
        log.info("keeping a secret in the keyring failed (exit %d)", r.returncode)
        return "the keyring would not take it"
    return ""


class LinuxDesktop(desktop.Desktop):
    computer = "computer"

    def app_log_dir(self, app: str) -> Path:
        return xdg_folder("XDG_STATE_HOME", ".local/state") / app

    def app_data_dir(self, app: str) -> Path:
        return xdg_folder("XDG_CONFIG_HOME", ".config") / app

    @property
    def secret_store(self) -> str:
        return "your keyring" if secret_tool() else ""

    def read_secret(self, name: str) -> tuple[tuple[str, ...], str]:
        return read_secret(name)

    def keep_secret(self, name: str, secret: str) -> str:
        return keep_secret(name, secret)
