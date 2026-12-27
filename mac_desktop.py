# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Mac's side of desktop.py: ~/Library, and the Keychain.

A secret of the viewer's is a generic password in the login Keychain, under the service
agent-grange-viz and the name it is kept by. It is put there and read back with Apple's own
`security`, as agent-farm does it: an item `security` made is one `security` reads back
without macOS asking."""
from __future__ import annotations

import logging
import re
import subprocess
from pathlib import Path

import desktop

log = logging.getLogger("agent_grange_viz.mac")

SECURITY = "/usr/bin/security"
KEYCHAIN_TIMEOUT_S = 120        # macOS may be showing the user a dialog, to allow it or to unlock the
#                                 Keychain, when a secret is kept as much as when one is read
SECRET_SERVICE = "agent-grange-viz"     # the Keychain items the viewer keeps for itself
# What a name may be. It goes into a command, where one that begins with a hyphen could be
# read as an option: a name begins with a letter or a digit, as on Linux.
SECRET_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}")
SECURITY_LINE_MOST = 4095       # characters of a line `security -i` takes, its line feed among them: what
#                                 is past them it runs as another command


def read_secret(name: str) -> tuple[tuple[str, ...], str]:
    """A secret keep_secret() put in the Keychain, as (forms, why not). `security` prints a
    secret that is not plain ASCII as hex digits, and one that is plain as it stands, so what
    comes back as an even run of hex digits may be either: both are given, the text first."""
    if not SECRET_NAME.fullmatch(name):
        return (), "not a name a secret is kept under"
    cmd = [SECURITY, "find-generic-password", "-s", SECRET_SERVICE, "-a", name, "-w"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=KEYCHAIN_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return (), "the Keychain did not answer"
    except OSError:
        return (), "the security tool is missing"
    if r.returncode == 44:              # errSecItemNotFound
        return (), "the Keychain holds none"
    if r.returncode != 0:
        return (), "the Keychain would not give it"
    said = r.stdout[:-1] if r.stdout.endswith("\n") else r.stdout
    if not said:                        # an item with nothing in it: keep_secret() keeps no such one
        return (), "the Keychain holds none"
    forms = [said]
    if len(said) % 2 == 0 and re.fullmatch(r"[0-9a-fA-F]+", said):
        try:
            forms.append(bytes.fromhex(said).decode("utf-8"))
        except ValueError:
            pass
    return tuple(forms), ""


def keep_secret(name: str, secret: str) -> str:
    """Put a secret in the Keychain under a name, in place of the one there; "" when done.
    It goes to `security` on its standard input, as the hex of its bytes, never as an argument:
    a command line can be read by any program on the Mac, and hex needs no quoting. The item is
    made by `security`, so `security` reads it back without macOS asking. A secret too long
    for the one line `security` takes is refused before anything is run: cut in two, its first
    part would be kept in place of the secret already there."""
    if not SECRET_NAME.fullmatch(name):
        return "that is not a name a secret can be kept under"
    if not secret:
        return "there is nothing to keep"
    try:
        sent = secret.encode("utf-8").hex()
    except UnicodeEncodeError:          # half of a character that takes two, by itself
        return "it holds a character that cannot be written"
    line = f"add-generic-password -U -s {SECRET_SERVICE} -a {name} -X {sent}\n"
    if len(line) > SECURITY_LINE_MOST:
        return "it is too long to keep"
    try:
        r = subprocess.run([SECURITY, "-i"], input=line, capture_output=True, text=True,
                           timeout=KEYCHAIN_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return "the Keychain did not answer"
    except OSError:
        return "the security tool is missing"
    if r.returncode != 0:
        log.info("keeping a secret in the Keychain failed (exit %d)", r.returncode)
        return "the Keychain would not take it"
    return ""


class MacDesktop(desktop.Desktop):
    computer = "Mac"
    secret_store = "the Keychain"

    def app_log_dir(self, app: str) -> Path:
        return Path.home() / "Library" / "Logs" / app

    def app_data_dir(self, app: str) -> Path:
        return Path.home() / "Library" / "Application Support" / app

    def read_secret(self, name: str) -> tuple[tuple[str, ...], str]:
        return read_secret(name)

    def keep_secret(self, name: str, secret: str) -> str:
        return keep_secret(name, secret)
