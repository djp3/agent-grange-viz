# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""
The key the viewer signs with: how its file is opened, what says whose key it is, and how a
call is signed with it.

From agent-grange 1.3.0 a grange answers no call that is not signed, and the viewer signs its
calls as a read-only agent: a name the group's super user makes a key for, as one is made for
a lead agent, which a grange lets read and never write. The key is the same ML-DSA-44 key a
lead agent has, whose file `make new-key` writes in agent-grange (R8.16). This module opens
such a file. It is agent-farm's grange_key.py, the half of it that reads a key, so that the
two apps open a key file the same way and refuse the same things.

The key file is what `openssl genpkey -algorithm ML-DSA-44 -aes256` writes: a PKCS#8 private
key in PEM, under a passphrase. read() opens it. OpenSSL writes the key as its 32-byte seed
and the long key made from it, side by side; the cryptography library, which does the
signing, loads a key file only when it holds the seed alone. So the file is opened here: the
wrapper is PBES2 (a key from the passphrase by PBKDF2, then AES in CBC mode), and inside it
the seed is taken from whichever of the forms holds one. A file wrapped some other way is
refused, never handed to the library to try: make new-key writes no other, and the library
does whatever work such a file asks of it (_other_wrapper()).

Signatures are ML-DSA-44 as FIPS 204 gives it: over the text itself, with an empty context
string. Two signatures of one text differ, so a test checks one rather than comparing it.

A key file says nothing of whose key it holds: a lead agent's, a read-only agent's and a
super user's are the same kind of file. What says it is the key's entry file, which make
new-key writes beside the key file as <id>-entry-<serial>.json and which goes to the key's
user with the key (R8.16, R9.21): the entry the group's super user signed for the key. It is
no secret, and it gives the group, the kind of agent the key is for, that agent's id, the
key serial and the public key. load() finds the one that names the key it has just opened,
by the public half, and hands it on as Key.entry. misfit() then says when the key is not one
the viewer signs with, and call_headers() signs with no other: the viewer only reads, so it
signs with a read-only agent's key and never with one that can write. A lead agent's key is
turned away by its entry. A group's super user's has no entry file at all, and a key with
none beside it is turned away for that.

The viewer holds no super user key, so it cannot check an entry's signature and does not
try. An entry file made by hand could therefore call any key a read-only agent's. It gains
nothing by it: every call the viewer signs says read_only_agent in the text that is signed,
whatever the entry says, and a grange checks such a call against the read-only agent's key
it remembers under that id, which is no key but that agent's own.

Nor does every key file say whether it is whole. The form openssl writes holds the seed and
the key made from it, and a seed that does not make that key is refused as damage. A file
that holds the seed alone has nothing to hold the seed to, and the passphrase's wrapper
checks nothing either: with a byte of the seed changed it opens as another key, as good a key
as any. What tells is the public half: the entry names the key by it, so a key that opened
as another has no entry here, and is turned away as any key with none.

Every call to a grange of 1.3.0 is signed, the ones that only read included (call_text() and
call_headers()). That is section 5.7 of agent-grange's requirements; every name it gives is
in the constants below, so a change there is one here. agent-farm signs its calls the same
way with a lead agent's key (its grange_key.py).

Nothing here logs, and nothing here keeps the passphrase: read() uses it and lets it go. A
Key shows nothing of itself in repr().
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric import mldsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

KEY_PREFIX = "ml-dsa-44:"       # before a public key's base64
HASH_PREFIX = "sha256:"         # before the hash a grange lists a public key by
KEY_BYTES = 1312                # an ML-DSA-44 public key
SIG_BYTES = 2420                # and a signature
SEED_BYTES = 32                 # what a private key is made from
EXPANDED_BYTES = 2560           # the private key made from it
KEY_FILE_MAX = 64 * 1024        # bytes of a key file read; one is under 4 KB
# An agent's id, and a group's name: 1 to 56 lowercase letters, digits and hyphens, with no
# hyphen first or last (agent-grange's rule for GRANGE_ID, section 7).
ID = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,54}[a-z0-9])?")
FORMAT_VERSION = 1              # which form of signed text an entry is (R4.11)
SERIAL_MAX = (1 << 53) - 1      # a serial or a time is at most this, so every JSON reader keeps it exact
ENTRY_MAX = 16 * 1024           # bytes of an entry file read; one is under 6 KB
ENTRIES_MOST = 64               # entry files read beside one key file; a key has one for each serial it had
ENTRY_FILE = re.compile(r".+-entry-[0-9]+\.json")   # as make new-key names one: <id>-entry-<serial>.json
READ_ONLY_KIND = "read_only_agent"  # the kind of key the viewer signs with (R4.24), and the only one
LEAD_KIND = "lead_agent"            # the other kind a super user signs: one that puts agents on a board
OLD_LEAD_NAME = "grange"            # what an entry file of agent-grange 1.1.0 calls its lead agent (R8.16)
CALL_FIRST_LINE = "agent-grange call v1"    # of the text a call's signature covers (R5.45)
# The six headers a signed call carries (R5.44), in the order they are written.
CALL_GROUP, CALL_KIND, CALL_ID = "Grange-Group", "Grange-Signer-Kind", "Grange-Signer-Id"
CALL_SERIAL, CALL_AT, CALL_SIG = "Grange-Key-Serial", "Grange-Signed-At", "Grange-Signature"
_METHOD = re.compile(r"[A-Z]+")
_TARGET = re.compile(r"/[!-~]*")    # a request target as a request line has one: no space, nothing unseen
ROUNDS_MAX = 10_000_000         # PBKDF2 rounds a file may ask for; openssl writes 2048

PROBLEMS = ("missing", "unreadable", "locked", "wrong passphrase", "not a key", "unsupported")  # KeyProblem.kind
# KeyProblem.kind when the key opens and is not one the viewer signs with (misfit()).
MISFITS = ("no entry", "lead agent's", "another's")
NO_ML_DSA = "the cryptography library in this copy of the viewer has no ML-DSA-44"

_PBES2 = bytes.fromhex("2a864886f70d01050d")
_PBKDF2 = bytes.fromhex("2a864886f70d01050c")
_HMACS = {bytes.fromhex("2a864886f70d0207"): "sha1", bytes.fromhex("2a864886f70d0209"): "sha256",
          bytes.fromhex("2a864886f70d020a"): "sha384", bytes.fromhex("2a864886f70d020b"): "sha512"}
_AES_CBC = {bytes.fromhex("608648016503040102"): 16, bytes.fromhex("608648016503040116"): 24,
            bytes.fromhex("60864801650304012a"): 32}            # the cipher, and its key's bytes
_ML_DSA_44 = bytes.fromhex("608648016503040311")
_SEQUENCE, _OCTETS, _INTEGER, _OID, _SEED_ALONE = 0x30, 0x04, 0x02, 0x06, 0x80
_PEM = re.compile(rb"-----BEGIN ((?:ENCRYPTED )?PRIVATE KEY)-----(.*?)-----END \1-----", re.S)


class KeyProblem(Exception):
    """Why a key file can't be used. `kind` is one of PROBLEMS or of MISFITS; str() says it in
    a few words, and never holds anything from inside the key file. A misfit's words may name
    the agent its entry file gives, so they are shown and never logged."""

    def __init__(self, kind: str, words: str) -> None:
        super().__init__(words)
        self.kind = kind


@dataclass(frozen=True)
class Entry:
    """What an entry file says of a key (R4.11): the group, the kind of agent the key is for
    (READ_ONLY_KIND, or LEAD_KIND), that agent's id, the key serial, and the public key as a
    grange writes one. Its signature is the super user's, which nothing here can check."""
    group: str
    kind: str
    agent: str
    key_serial: int
    public_key: str = field(repr=False)


class Key:
    """A private key, held while the viewer runs. `public` is its other half as a grange
    writes one: ml-dsa-44: and the key's 1312 bytes in base64. `public_hash` is what a grange
    lists a key by where it does not give the key itself (`public_key_hash` in GET /v1/mesh):
    sha256: and the SHA-256 of those bytes, in hexadecimal. `entry` is the entry file's word
    on it, when one lay beside the file it was opened from (load())."""

    def __init__(self, private: mldsa.MLDSA44PrivateKey) -> None:
        self._private = private
        raw = private.public_key().public_bytes_raw()
        self.public = KEY_PREFIX + base64.b64encode(raw).decode("ascii")
        self.public_hash = HASH_PREFIX + hashlib.sha256(raw).hexdigest()
        self.entry: Entry | None = None

    def sign(self, text: bytes) -> bytes:
        return self._private.sign(text)

    def __repr__(self) -> str:
        return "Key(ml-dsa-44)"


def load(path: Path, passphrase: str = "") -> Key:
    """The key in a file, or KeyProblem. With it, as Key.entry, what the entry file beside
    the key file says of it, when there is one that names this key."""
    try:
        with open(path, "rb") as f:
            pem = f.read(KEY_FILE_MAX + 1)
    except FileNotFoundError:
        raise KeyProblem("missing", "there is no such file") from None
    except OSError as e:
        raise KeyProblem("unreadable", e.strerror or type(e).__name__) from None
    except ValueError:                                  # a NUL in it, or half of a two-part character:
        raise KeyProblem("unreadable", "that is not a name a file can have") from None      # the system is not asked
    if len(pem) > KEY_FILE_MAX:
        raise KeyProblem("not a key", "it is too long to be a key file")
    key = read(pem, passphrase)
    key.entry = entry_for(key.public, entries_beside(Path(path)))
    return key


def read(pem: bytes, passphrase: str = "") -> Key:
    """The key in a key file's bytes, or KeyProblem: "locked" when it needs a passphrase and
    none was given, "wrong passphrase", "not a key" for anything that isn't an ML-DSA-44
    private key with its seed, or "unsupported" where the file is such a key and this copy of
    the viewer cannot use one (cannot_sign())."""
    block = _PEM.search(pem)
    if block is None:
        raise KeyProblem("not a key", "it is not a private key in PEM")
    try:
        der = base64.b64decode(block[2], validate=False)
    except (binascii.Error, ValueError):
        raise KeyProblem("not a key", "it is not a private key in PEM") from None
    if block[1] == b"PRIVATE KEY":                      # no passphrase on it
        try:
            return _key(der)
        except ValueError:
            raise KeyProblem("not a key", "it does not hold a private key") from None
    if not passphrase:
        raise KeyProblem("locked", "it needs its passphrase")
    try:
        plain = _unwrap(der, passphrase.encode("utf-8"))
    except ValueError:
        raise KeyProblem("not a key", "it does not hold a private key") from None
    try:
        return _key(plain)
    except KeyProblem:
        raise
    except ValueError:                                  # what a wrong key leaves is not a key
        raise KeyProblem("wrong passphrase", "that is not its passphrase") from None


def _items(der: bytes) -> list[tuple[int, bytes]]:
    """The (tag, value) items that make up `der`, end to end; ValueError unless they fill it
    exactly. Short tags and definite lengths only, which is all DER has here."""
    out, i, n = [], 0, len(der)
    while i < n:
        if i + 2 > n or der[i] & 0x1F == 0x1F:
            raise ValueError("der")
        tag, size, i = der[i], der[i + 1], i + 2
        if size & 0x80:
            k = size & 0x7F
            if not 1 <= k <= 4 or i + k > n:
                raise ValueError("der")
            size, i = int.from_bytes(der[i:i + k], "big"), i + k
        if i + size > n:
            raise ValueError("der")
        out.append((tag, der[i:i + size]))
        i += size
    return out


def _one(der: bytes, tag: int) -> bytes:
    """The value of the single item `der` is, which must have this tag."""
    found = _items(der)
    if len(found) != 1 or found[0][0] != tag:
        raise ValueError("der")
    return found[0][1]


def _fields(der: bytes, *tags: int) -> list[bytes]:
    """The values of a sequence's first items, which must have these tags; more may follow."""
    found = _items(der)
    if len(found) < len(tags) or any(t != tag for (t, _), tag in zip(found, tags)):
        raise ValueError("der")
    return [v for _, v in found[:len(tags)]]


def _unwrap(der: bytes, passphrase: bytes) -> bytes:
    """What an EncryptedPrivateKeyInfo holds, decrypted: PBES2 with PBKDF2 and AES-CBC, the
    wrapper openssl writes. KeyProblem for any other wrapper (_other_wrapper()), for one that
    asks for more rounds than ROUNDS_MAX, and when what comes out is not padded as an
    encrypted key is, which is what a wrong passphrase gives nearly every time. ValueError
    when the file is not such a structure. Each way is known by its name, and what follows a
    name is read only once the name is one opened here: another way lays out what follows
    its own (AES-GCM has a nonce and a length where CBC has 16 bytes)."""
    how, data = _fields(_one(der, _SEQUENCE), _SEQUENCE, _OCTETS)
    if _fields(how, _OID)[0] != _PBES2:
        raise _other_wrapper()
    kdf, enc = _fields(_fields(how, _OID, _SEQUENCE)[1], _SEQUENCE, _SEQUENCE)
    kdf_oid, enc_oid = _fields(kdf, _OID)[0], _fields(enc, _OID)[0]
    if kdf_oid != _PBKDF2 or enc_oid not in _AES_CBC:
        raise _other_wrapper()
    kdf_params, iv = _fields(kdf, _OID, _SEQUENCE)[1], _fields(enc, _OID, _OCTETS)[1]
    salt, rounds = _fields(kdf_params, _OCTETS, _INTEGER)
    digest = "sha1"                                     # PBKDF2's own default
    for tag, value in _items(kdf_params)[2:]:
        if tag == _SEQUENCE:
            digest = _HMACS.get(_fields(value, _OID)[0], "")
    rounds = int.from_bytes(rounds, "big")
    if not digest:
        raise _other_wrapper()
    if not 1 <= rounds <= ROUNDS_MAX:                   # the file names the count: this is the limit on it
        raise KeyProblem("not a key", "it asks for more work to open than a key file does")
    if len(iv) != 16 or not data or len(data) % 16:
        raise ValueError("der")
    key = hashlib.pbkdf2_hmac(digest, passphrase, salt, rounds, _AES_CBC[enc_oid])
    d = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
    plain = d.update(data) + d.finalize()
    pad = plain[-1]
    if not 1 <= pad <= 16 or plain[-pad:] != bytes([pad]) * pad:
        raise KeyProblem("wrong passphrase", "that is not its passphrase")
    return plain[:-pad]


def _key(der: bytes) -> Key:
    """The key in a PrivateKeyInfo. ValueError when it is not one; KeyProblem when it is one
    that can't be used: another kind of key, or an ML-DSA-44 key in a form that is not read
    here, the one written without its seed among them. What names itself an ML-DSA-44 key is
    one, so nothing past that name is a ValueError: read() takes a ValueError from a file it
    has unlocked for the leavings of a wrong passphrase, and no wrong passphrase leaves the
    name."""
    _version, algorithm, private = _fields(_one(der, _SEQUENCE), _INTEGER, _SEQUENCE, _OCTETS)
    if _fields(algorithm, _OID)[0] != _ML_DSA_44:
        raise KeyProblem("not a key", "it is not an ML-DSA-44 key")
    try:
        seed, expanded = _seed(private)
    except ValueError:
        raise KeyProblem("not a key", "it holds an ML-DSA-44 key in a form the viewer does not read") from None
    try:
        private = mldsa.MLDSA44PrivateKey.from_seed_bytes(seed)
    except UnsupportedAlgorithm:                        # the library, built on an OpenSSL older than 3.5
        raise KeyProblem("unsupported", NO_ML_DSA) from None
    if expanded is not None:
        # The wrapper has no check of its own, so a damaged byte in the seed would open as
        # some other key. The long key names its public key twice over (FIPS 204: it begins
        # with rho, which begins the public key too, and after K holds tr, SHAKE256 of the
        # public key to 64 bytes), and the seed must make that public key.
        public = private.public_key().public_bytes_raw()
        if expanded[:32] != public[:32] or expanded[64:128] != hashlib.shake_256(public).digest(64):
            raise KeyProblem("not a key", "it is damaged: its seed does not make the key beside it")
    return Key(private)


def _seed(private: bytes) -> tuple[bytes, bytes | None]:
    """The seed in what a PrivateKeyInfo holds for an ML-DSA-44 key, and the long key beside
    it, or None where the seed is alone. ValueError when it is in neither form; KeyProblem
    for the long key by itself."""
    (tag, value), = _items(private)
    expanded = None
    if tag == _SEQUENCE:                                # the seed and the key made from it
        seed, expanded = _fields(value, _OCTETS, _OCTETS)
        if len(expanded) != EXPANDED_BYTES:
            raise ValueError("der")
    elif tag == _SEED_ALONE:                            # with nothing beside it to hold it to: whoever
        seed = value                                    # uses the key compares its public half (above)
    elif tag == _OCTETS:
        raise KeyProblem("not a key", "it holds the key without the seed it was made from, "
                                      "which the viewer needs")
    else:
        raise ValueError("der")
    if len(seed) != SEED_BYTES:
        raise ValueError("der")
    return seed, expanded


# ---- the entry file ----------------------------------------------------------------

def _base64_of(text: object, size: int) -> bool:
    """Whether `text` is `size` bytes in base64, in the one spelling that decoding and encoding
    again gives back (R4.11)."""
    if not isinstance(text, str) or len(text) != 4 * ((size + 2) // 3):
        return False
    try:
        raw = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        return False
    return len(raw) == size and base64.b64encode(raw).decode("ascii") == text


def entry(data: bytes) -> Entry | None:
    """The entry in an entry file's bytes, or None for anything that is not a well-formed
    entry of a key (R4.11): JSON with `signed` and `sig`, format_version 1, a group, exactly
    one of lead_agent and read_only_agent, a key serial and a public key. A removal, which
    has null where the key would be, is no key's entry. An entry file made with agent-grange
    1.1.0 names its lead agent as `grange`; it is a lead agent's all the same, and is read as
    one. Never raises."""
    try:
        said = json.loads(data)
    except Exception:                       # not JSON, not UTF-8, too deep
        return None
    signed = said.get("signed") if isinstance(said, dict) else None
    if not isinstance(signed, dict) or not _base64_of(said.get("sig"), SIG_BYTES):
        return None
    version, group, serial, public = (signed.get(k) for k in ("format_version", "group", "key_serial", "public_key"))
    names = [(kind, signed[kind]) for kind in (LEAD_KIND, READ_ONLY_KIND) if kind in signed]
    if not names and OLD_LEAD_NAME in signed:
        names = [(LEAD_KIND, signed[OLD_LEAD_NAME])]
    if len(names) != 1:
        return None
    kind, agent = names[0]
    if isinstance(version, bool) or version != FORMAT_VERSION \
            or not isinstance(group, str) or not ID.fullmatch(group) \
            or not isinstance(agent, str) or not ID.fullmatch(agent) \
            or isinstance(serial, bool) or not isinstance(serial, int) or not 1 <= serial <= SERIAL_MAX \
            or not isinstance(public, str) or not public.startswith(KEY_PREFIX) \
            or not _base64_of(public[len(KEY_PREFIX):], KEY_BYTES):
        return None
    return Entry(group, kind, agent, serial, public)


def entries_beside(path: Path) -> list[Entry]:
    """The entries in the entry files that lie in a key file's folder, as make new-key names
    them, <id>-entry-<serial>.json: at most ENTRIES_MOST files, each read to ENTRY_MAX bytes.
    Whatever is not an entry is passed over, and so is a folder that cannot be read. Never
    raises. It reads files, so never on the thread that draws."""
    found: list[Entry] = []
    try:
        with os.scandir(path.parent) as folder:
            files = sorted((f.name, f.path) for f in folder if ENTRY_FILE.fullmatch(f.name) and f.is_file())
    except (OSError, ValueError):
        return found
    for _name, where in files[:ENTRIES_MOST]:
        try:
            with open(where, "rb") as f:
                data = f.read(ENTRY_MAX + 1)
        except (OSError, ValueError):
            continue
        one = entry(data) if len(data) <= ENTRY_MAX else None
        if one is not None:
            found.append(one)
    return found


def entry_for(public: str, entries: list[Entry]) -> Entry | None:
    """The entry that names a key, by its public half: the one with the highest serial when
    several do (an entry made again for a key keeps its serial, so that is rare). None when
    none does: a key whose entry file was not kept with it, a group's super user's key, which
    has none, and a key that opened as another than the one its file held."""
    mine = [e for e in entries if e.public_key == public]
    return max(mine, key=lambda e: e.key_serial) if mine else None


def misfit(key: Key, agent: str = "") -> KeyProblem | None:
    """Why an open key is not one the viewer signs its calls with, or None. The viewer only
    reads. A grange lets a read-only agent's key read and never write (R5.47), so that is the
    key it signs with, and a key that can write is not left lying where only reading is done:
    a lead agent's is turned away, by its entry, and so is any key that no entry file beside
    it names, which is what a group's super user's key is. `agent`, when given, is the
    read-only agent the key is to be: another's is turned away too."""
    e = key.entry
    if e is None:
        return KeyProblem("no entry", "no entry file beside it is this key's, so nothing says it is a read-only "
                                      "agent's. make new-key writes one, <id>-entry-<serial>.json, and it is handed "
                                      "over with the key; a super user's key has none, and the viewer signs with none")
    if e.kind != READ_ONLY_KIND:
        return KeyProblem("lead agent's", "the entry file beside it says it is a lead agent's key, which can put "
                                          "agents on a board. The viewer only reads, and signs with a read-only "
                                          "agent's (make new-key READ_ONLY=1)")
    if agent and e.agent != agent:
        return KeyProblem("another's", f"the entry file beside it says it is {e.agent}'s key, not {agent}'s")
    return None


# ---- what is signed ---------------------------------------------------------------

def call_text(entry: Entry, signed_at: int, method: str, target: str, body: bytes | None = None) -> bytes:
    """The text a call's signature covers (R5.45): nine lines, each ended by a line feed. The
    first is the call's own, so the signature of a call is that of nothing else; then the
    group, the kind of key, the read-only agent's id and its key serial, the time of signing
    in milliseconds, the method in capitals, the request target exactly as the request line
    has it (the path, and the query when there is one), and the SHA-256 of the body as it is
    sent, which for a call with none is the SHA-256 of nothing. So a signature made for one
    call serves no other. The kind is written here and not taken from the entry: whatever an
    entry says, a call of the viewer's is a read-only agent's."""
    rows = [CALL_FIRST_LINE, entry.group, READ_ONLY_KIND, entry.agent, f"{entry.key_serial:d}", f"{signed_at:d}",
            method.upper(), target, hashlib.sha256(body or b"").hexdigest()]
    return ("\n".join(rows) + "\n").encode("utf-8")


def call_headers(key: Key, signed_at: int, method: str, target: str, body: bytes | None = None) -> dict[str, str]:
    """The six headers that sign one call to a grange (R5.44): which key signed it, when, and
    the signature over call_text() in base64. KeyProblem for a key that is not one the viewer
    signs with (misfit()), so no call is ever signed with a key that can write. ValueError
    for a time a grange would refuse, and for a method or a target that is not one line of a
    request: a line break in either would be another line of the text that is signed."""
    problem = misfit(key)
    if problem is not None:
        raise problem
    if isinstance(signed_at, bool) or not isinstance(signed_at, int) or not 1 <= signed_at <= SERIAL_MAX:
        raise ValueError("a time out of range")
    if not _METHOD.fullmatch(method.upper()) or not _TARGET.fullmatch(target):
        raise ValueError("not a method and a target of a request")
    e = key.entry
    sig = key.sign(call_text(e, signed_at, method, target, body))
    return {CALL_GROUP: e.group, CALL_KIND: READ_ONLY_KIND, CALL_ID: e.agent, CALL_SERIAL: f"{e.key_serial:d}",
            CALL_AT: f"{signed_at:d}", CALL_SIG: base64.b64encode(sig).decode("ascii")}


def cannot_sign() -> str:
    """Why this copy of the viewer cannot sign, or "" when it can. It makes a key from a seed,
    signs with it and checks the signature. The library has ML-DSA-44 only where the OpenSSL
    it was built on does (3.5 and later); the ones on PyPI all do, and one built on a
    system's own may not. The self-check asks, so that such a copy is caught where it is
    built and not where a key is first opened."""
    text = b"agent-grange-viz: can this copy sign?"
    try:
        private = mldsa.MLDSA44PrivateKey.from_seed_bytes(bytes(SEED_BYTES))
        private.public_key().verify(Key(private).sign(text), text)
    except UnsupportedAlgorithm:
        return NO_ML_DSA
    except InvalidSignature:
        return "a signature made here does not check"
    return ""


def _other_wrapper() -> KeyProblem:
    """A file locked some other way than the one _unwrap() opens: another scheme, another way
    from passphrase to key, another cipher. It is refused here and now. The cryptography
    library can open some of them, but only for a key written as its seed alone, which
    openssl does not write; and it does whatever work the file asks for, with no limit of
    ours: minutes for the most rounds it takes, and for more than 2**31 - 1 it stops with an
    error that is no Exception, which nothing here catches."""
    return KeyProblem("not a key", "it is locked in another way than make new-key's, the one the viewer opens")
