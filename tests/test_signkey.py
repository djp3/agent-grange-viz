# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""The key the viewer signs with: how its file is opened (signkey.py).

tests/data/signkey holds a key made for these tests alone, the way agent-grange's make new-key
makes one (openssl 3.5: genpkey -algorithm ML-DSA-44 -aes256), with its public half; its
passphrase is PASSPHRASE below, and it signs nothing anywhere else.

The tests of opening a file are agent-farm's, of its grange_key.py: the two apps open a key
file with the same code, and are held to the same refusals.
"""
import base64
import hashlib
import json
import os
import random
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, mldsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

import signkey
from signkey import KeyProblem

DATA = Path(__file__).parent / "data" / "signkey"
PEM = (DATA / "throwaway-private.pem").read_bytes()
PASSPHRASE = "a made-up passphrase for the tests"


def public_bytes(text: str) -> bytes:
    assert text.startswith("ml-dsa-44:")
    return base64.b64decode(text.removeprefix("ml-dsa-44:"), validate=True)


def checks(public: str, sig: bytes, text: bytes) -> bool:
    """Whether sig is the signature of text under a public key written as a grange writes one."""
    try:
        mldsa.MLDSA44PublicKey.from_public_bytes(public_bytes(public)).verify(sig, text)
    except InvalidSignature:
        return False
    return True


def problem(pem: bytes, passphrase: str = "") -> KeyProblem:
    with pytest.raises(KeyProblem) as e:
        signkey.read(pem, passphrase)
    assert e.value.kind in signkey.PROBLEMS
    return e.value


def pem_of(der: bytes, label: str = "PRIVATE KEY") -> bytes:
    body = base64.encodebytes(der).decode()
    return f"-----BEGIN {label}-----\n{body}-----END {label}-----\n".encode()


def der(tag: int, value: bytes) -> bytes:
    n = len(value)
    size = bytes([n]) if n < 128 else bytes([0x80 | len(n.to_bytes((n.bit_length() + 7) // 8, "big"))]) \
        + n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([tag]) + size + value


def private_key_info(inner: bytes, oid: str = "608648016503040311") -> bytes:
    """A PKCS#8 PrivateKeyInfo around `inner`, by default for ML-DSA-44."""
    return der(0x30, der(0x02, b"\0") + der(0x30, der(0x06, bytes.fromhex(oid))) + der(0x04, inner))


def named(oid: str, *after: bytes) -> bytes:
    """A way of locking, as a key file names one: its name, then whatever goes with it."""
    return der(0x30, der(0x06, bytes.fromhex(oid)) + b"".join(after))


SALT, IV, ROUNDS = bytes(range(8)), bytes(range(16)), 2048
PBKDF2 = named("2a864886f70d01050c", der(0x30, der(0x04, SALT) + der(0x02, ROUNDS.to_bytes(2, "big"))
                                         + named("2a864886f70d0209", der(0x05, b""))))        # with HMAC-SHA256
AES_256_CBC = named("60864801650304012a", der(0x04, IV))


def wrapped(data: bytes, kdf: bytes = PBKDF2, cipher: bytes = AES_256_CBC, scheme: bytes = b"") -> bytes:
    """A key file whose encrypted part is `data`, locked as openssl locks one (PBES2, a key by
    PBKDF2, then AES-256 in CBC mode) unless a way is given in place of one of those."""
    how = scheme or named("2a864886f70d01050d", der(0x30, kdf + cipher))
    return pem_of(der(0x30, how + der(0x04, data)), "ENCRYPTED PRIVATE KEY")


def locked(plain: bytes, passphrase: str) -> bytes:
    """A key file that holds `plain` under a passphrase, wrapped as openssl wraps one."""
    pad = 16 - len(plain) % 16
    e = Cipher(algorithms.AES(hashlib.pbkdf2_hmac("sha256", passphrase.encode(), SALT, ROUNDS, 32)),
               modes.CBC(IV)).encryptor()
    return wrapped(e.update(plain + bytes([pad]) * pad) + e.finalize())


# ---- the key file ----------------------------------------------------------------

def test_the_key_file_openssl_writes_opens_with_its_passphrase():
    key = signkey.read(PEM, PASSPHRASE)
    theirs = serialization.load_pem_public_key((DATA / "throwaway-public.pem").read_bytes())
    assert public_bytes(key.public) == theirs.public_bytes_raw()
    assert len(public_bytes(key.public)) == signkey.KEY_BYTES


def test_without_its_passphrase_the_file_is_locked_and_with_another_it_is_wrong():
    assert problem(PEM).kind == "locked"
    for wrong in ("x", PASSPHRASE + " ", PASSPHRASE.upper(), "pâté", "\n", "0" * 300):
        assert problem(PEM, wrong).kind == "wrong passphrase"


def test_many_wrong_passphrases_are_all_wrong_never_an_error():
    """One wrong passphrase in 256 leaves bytes that end like padding, and what is under
    them is then read as a key; that must come out as a wrong passphrase too."""
    for i in range(600):
        assert problem(PEM, f"not it {i}").kind == "wrong passphrase"


def test_a_passphrase_with_characters_beyond_ascii_opens_its_key():
    private = mldsa.MLDSA44PrivateKey.generate()
    word = "pâté 牧场 🚜"
    pem = private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.BestAvailableEncryption(word.encode()))
    assert public_bytes(signkey.read(pem, word).public) == private.public_key().public_bytes_raw()
    assert problem(pem, "pate").kind == "wrong passphrase"


def test_a_key_written_as_its_seed_alone_opens_locked_or_not():
    private = mldsa.MLDSA44PrivateKey.generate()
    ours = private.public_key().public_bytes_raw()
    locked = private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                   serialization.BestAvailableEncryption(b"hay"))
    plain = private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption())
    assert public_bytes(signkey.read(locked, "hay").public) == ours
    assert public_bytes(signkey.read(plain).public) == ours
    assert public_bytes(signkey.read(plain, "a passphrase it does not need").public) == ours


def long_key(seed: bytes) -> bytes:
    """A stand-in for the key ML-DSA-44 makes from a seed: the two parts of it that name the
    public key (FIPS 204), and zeros for the rest, which signkey never reads."""
    public = mldsa.MLDSA44PrivateKey.from_seed_bytes(seed).public_key().public_bytes_raw()
    return public[:32] + bytes(32) + hashlib.shake_256(public).digest(64) + bytes(signkey.EXPANDED_BYTES - 128)


def test_the_seed_beside_the_key_made_from_it_is_the_form_openssl_writes():
    """The fixture is that form; this one is built here, so the form is pinned whatever
    openssl made the fixture: SEQUENCE { OCTET STRING seed, OCTET STRING expanded key }."""
    seed = bytes(range(32))
    both = der(0x30, der(0x04, seed) + der(0x04, long_key(seed)))
    key = signkey.read(pem_of(private_key_info(both)))
    assert key.public == signkey.Key(mldsa.MLDSA44PrivateKey.from_seed_bytes(seed)).public


def test_a_seed_that_does_not_make_the_key_beside_it_is_damage_not_another_key():
    """Nothing in the wrapper would notice a changed seed, and a changed seed is another key."""
    seed, other = bytes(range(32)), bytes(range(1, 33))
    p = problem(pem_of(private_key_info(der(0x30, der(0x04, other) + der(0x04, long_key(seed))))))
    assert p.kind == "not a key" and "damaged" in str(p)
    for at in (0, 31, 64, 127):                         # either naming of the public key, changed
        key = bytearray(long_key(seed))
        key[at] ^= 1
        p = problem(pem_of(private_key_info(der(0x30, der(0x04, seed) + der(0x04, bytes(key))))))
        assert p.kind == "not a key" and "damaged" in str(p)


def test_a_seed_alone_has_nothing_to_be_held_to_so_its_public_half_is_what_tells():
    """Any 32 bytes are a seed. A file that holds the seed alone opens as another key when a
    byte of the seed is changed, locked or not, and nothing in the file says so: whoever is to
    sign with the key compares its public half with the one the group lists (signkey.py says
    so). The two keys never have the same public half or the same hash, so that tells."""
    seed = bytes(range(32))
    whole = signkey.read(pem_of(private_key_info(der(0x80, seed))))
    for at in (0, 15, 31):
        changed = bytearray(seed)
        changed[at] ^= 1
        other = signkey.read(pem_of(private_key_info(der(0x80, bytes(changed)))))
        assert other.public != whole.public and other.public_hash != whole.public_hash
    private = mldsa.MLDSA44PrivateKey.from_seed_bytes(seed)
    locked = private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                   serialization.BestAvailableEncryption(b"hay"))
    body = base64.b64decode(b"".join(locked.splitlines()[1:-1]))
    opened = set()
    for i in range(len(body) - 64, len(body)):          # the encrypted key: four blocks of 16
        try:
            opened.add(signkey.read(pem_of(body[:i] + bytes([body[i] ^ 0x55]) + body[i + 1:],
                                           "ENCRYPTED PRIVATE KEY"), "hay").public)
        except KeyProblem as e:
            assert e.kind in ("not a key", "wrong passphrase")
    assert opened and whole.public not in opened        # some open, each as a key that is not this one


UNREAD_FORMS = {        # an ML-DSA-44 key each one, in a form some tool writes and the viewer does not read
    "the seed with nothing around it": bytes(range(32)),
    "the long key with nothing around it": bytes(signkey.EXPANDED_BYTES),
    "a seed that is too short": der(0x80, bytes(range(31))),
    "a seed under another tag": der(0x0c, bytes(range(32))),
    "a long key that is too short beside the seed": der(0x30, der(0x04, bytes(range(32))) + der(0x04, bytes(2559))),
    "two things where one belongs": der(0x80, bytes(range(32))) + der(0x80, bytes(range(32))),
}


@pytest.mark.parametrize("which", UNREAD_FORMS)
def test_a_key_in_a_form_that_is_not_read_is_not_a_wrong_passphrase(which):
    """A file that opens with its passphrase and names itself an ML-DSA-44 key had the right
    passphrase, whatever comes after the name. Called wrong, it would be typed again without
    end. It is said as the same file is said with no passphrase on it."""
    info = private_key_info(UNREAD_FORMS[which])
    plain, under = problem(pem_of(info)), problem(locked(info, "hay"), "hay")
    assert (plain.kind, str(plain)) == (under.kind, str(under))
    assert under.kind == "not a key" and "a form the viewer does not read" in str(under)
    assert problem(locked(info, "hay"), "straw").kind == "wrong passphrase"
    assert problem(locked(info, "hay")).kind == "locked"


def test_the_wrapper_these_tests_make_is_one_the_viewer_opens():
    seed = bytes(range(32))
    key = signkey.read(locked(private_key_info(der(0x80, seed)), "pâté"), "pâté")
    assert key.public == signkey.Key(mldsa.MLDSA44PrivateKey.from_seed_bytes(seed)).public
    whole = private_key_info(der(0x04, bytes(signkey.EXPANDED_BYTES)))         # the long key alone, as before
    assert "without the seed" in str(problem(locked(whole, "hay"), "hay"))
    other = private_key_info(bytes(32), oid="2b6570")                         # another kind of key, as before
    assert str(problem(locked(other, "hay"), "hay")) == "it is not an ML-DSA-44 key"


def test_a_key_written_without_its_seed_is_refused_and_says_why():
    p = problem(pem_of(private_key_info(der(0x04, bytes(signkey.EXPANDED_BYTES)))))
    assert p.kind == "not a key" and "seed" in str(p)


def test_a_key_of_another_kind_is_refused():
    other = ed25519.Ed25519PrivateKey.generate()
    plain = other.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
    locked = other.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                 serialization.BestAvailableEncryption(b"hay"))
    assert "ML-DSA-44" in str(problem(plain)) and problem(plain).kind == "not a key"
    assert "ML-DSA-44" in str(problem(locked, "hay")) and problem(locked, "hay").kind == "not a key"


@pytest.mark.parametrize("what", [
    b"", b"not a key at all\n", b"\xff\xfe\x00" * 40,
    (DATA / "throwaway-public.pem").read_bytes(),
    b"-----BEGIN PRIVATE KEY-----\n!!!!\n-----END PRIVATE KEY-----\n",
    b"-----BEGIN PRIVATE KEY-----\n-----END PRIVATE KEY-----\n",
    b"-----BEGIN ENCRYPTED PRIVATE KEY-----\nAAAA\n-----END ENCRYPTED PRIVATE KEY-----\n",
    b"-----BEGIN ENCRYPTED PRIVATE KEY-----\nAAAA\n-----END PRIVATE KEY-----\n",
    pem_of(private_key_info(der(0x30, der(0x04, bytes(31)) + der(0x04, bytes(2560))))),   # a short seed
    pem_of(private_key_info(der(0x30, der(0x04, bytes(32)) + der(0x04, bytes(100))))),    # a short key
    pem_of(private_key_info(der(0x80, bytes(33)))),
    pem_of(private_key_info(b"")),
    pem_of(der(0x30, b"") + b"\0"),
])
def test_what_is_not_a_key_file_is_refused_never_an_error(what):
    assert problem(what, "hay").kind == "not a key"


def test_a_damaged_key_file_is_refused_or_opens_as_the_same_key_never_as_another():
    """Cut short anywhere, or with any byte changed: a refusal, or, where the change touched
    nothing that is read (white space, the part of the long key past its two names), the same
    key. Never another key, and never any other error."""
    rng = random.Random(7)
    whole = signkey.read(PEM, PASSPHRASE).public
    damaged = [PEM[:n] for n in range(0, len(PEM), 37)]
    for _ in range(400):
        i = rng.randrange(len(PEM))
        damaged.append(PEM[:i] + bytes([rng.randrange(256)]) + PEM[i + 1:])
    body = base64.b64decode(b"".join(PEM.splitlines()[1:-1]))
    for _ in range(600):                                # inside the structure, past the base64
        i = rng.randrange(len(body))
        damaged.append(pem_of(body[:i] + bytes([rng.randrange(256)]) + body[i + 1:], "ENCRYPTED PRIVATE KEY"))
    refused = 0
    for pem in damaged:
        try:
            assert signkey.read(pem, PASSPHRASE).public == whole
        except KeyProblem as e:
            assert e.kind in signkey.PROBLEMS
            refused += 1
    assert refused > 100


def test_any_change_where_the_seed_lies_is_refused():
    """The encrypted key starts 101 bytes into the file's structure, and the seed is within
    its first four 16-byte blocks; a changed byte there spoils the block it is in."""
    body = base64.b64decode(b"".join(PEM.splitlines()[1:-1]))
    start = len(body) - 2640                            # the encrypted bytes are the file's last item
    assert body[start - 4:start] == bytes.fromhex("04820a50")
    for i in range(start, start + 64):
        pem = pem_of(body[:i] + bytes([body[i] ^ 0x55]) + body[i + 1:], "ENCRYPTED PRIVATE KEY")
        assert problem(pem, PASSPHRASE).kind in ("not a key", "wrong passphrase"), i


BODY = base64.b64decode(b"".join(PEM.splitlines()[1:-1]))


def asking_for(rounds: int) -> bytes:
    """The key file's body with its PBKDF2 round count, 2048, made `rounds`."""
    old = der(0x02, (2048).to_bytes(2, "big"))
    assert BODY.count(old) == 1
    new = der(0x02, rounds.to_bytes(rounds.bit_length() // 8 + 1, "big"))
    body, grow = BODY.replace(old, new), len(new) - len(old)
    for at in (5, 18, 20, 33):                          # the lengths that enclose the round count: each
        assert body[at] + grow < 0x80                   # one byte, as openssl writes them
        body = body[:at] + bytes([body[at] + grow]) + body[at + 1:]
    return body[:2] + (int.from_bytes(body[2:4], "big") + grow).to_bytes(2, "big") + body[4:]


def test_a_round_count_is_changed_in_a_file_that_is_still_a_key_file():
    assert asking_for(2048) == BODY
    assert problem(pem_of(asking_for(4096), "ENCRYPTED PRIVATE KEY"), PASSPHRASE).kind == "wrong passphrase"


@pytest.mark.parametrize("rounds", [signkey.ROUNDS_MAX + 1, 2**31 - 1, 2**31, 2**40])
def test_a_file_that_asks_for_absurd_work_is_refused_without_doing_it(monkeypatch, rounds):
    """PBKDF2's round count is the file's to name. One past ROUNDS_MAX is not worked on."""
    monkeypatch.setattr(signkey.hashlib, "pbkdf2_hmac", lambda *a: pytest.fail("worked on it"))
    p = problem(pem_of(asking_for(rounds), "ENCRYPTED PRIVATE KEY"), PASSPHRASE)
    assert p.kind == "not a key" and "work" in str(p)


OTHER_WRAPPERS = {      # each is one name in the file changed for another of the same length
    "another scheme, PBES1": ("2a864886f70d01050d", "2a864886f70d01050a"),
    "scrypt for PBKDF2": ("2a864886f70d01050c", "2b06010401da47040b"),
    "another cipher, AES-256-GCM": ("60864801650304012a", "60864801650304012e"),
    "another digest, SHA-224": ("2a864886f70d0209", "2a864886f70d0208"),
}


@pytest.mark.parametrize("which", OTHER_WRAPPERS)
@pytest.mark.parametrize("rounds", [2048, signkey.ROUNDS_MAX + 1, 2**31 - 1, 2**31, 2**40])
def test_a_file_locked_some_other_way_is_refused_at_once_whatever_work_it_asks_for(monkeypatch, which, rounds):
    """Such a file once went to the cryptography library to try. The library does the work
    the file names, minutes of it for 2**31 - 1 rounds, and for more it stops with an error
    that is no Exception. make new-key writes no such file."""
    old, new = (bytes.fromhex(h) for h in OTHER_WRAPPERS[which])
    body = asking_for(rounds)
    assert body.count(old) == 1
    monkeypatch.setattr(signkey.hashlib, "pbkdf2_hmac", lambda *a: pytest.fail("worked on it"))
    monkeypatch.setattr(serialization, "load_pem_private_key", lambda *a, **k: pytest.fail("handed on"))
    p = problem(pem_of(body.replace(old, new), "ENCRYPTED PRIVATE KEY"), PASSPHRASE)
    assert p.kind == "not a key" and "make new-key" in str(p)


def without_ml_dsa(monkeypatch) -> None:
    """The cryptography library as it is where the OpenSSL it was built on is older than 3.5."""
    def refuses(cls, data):
        raise UnsupportedAlgorithm("ML-DSA-44 is not supported by this backend.")
    monkeypatch.setattr(mldsa.MLDSA44PrivateKey, "from_seed_bytes", classmethod(refuses))


def test_a_library_without_ml_dsa_is_a_problem_with_a_name_never_an_error(monkeypatch):
    """The file is a good key, so it is no "not a key": this copy of the viewer cannot use it."""
    assert signkey.cannot_sign() == ""
    plain = mldsa.MLDSA44PrivateKey.generate().private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    without_ml_dsa(monkeypatch)
    for p in (problem(PEM, PASSPHRASE), problem(plain), problem(plain, "a passphrase it does not need")):
        assert p.kind == "unsupported" and "ML-DSA-44" in str(p)
    assert problem(PEM).kind == "locked" and problem(PEM, "not it").kind == "wrong passphrase"
    assert "ML-DSA-44" in signkey.cannot_sign()


def test_a_signature_that_does_not_check_is_why_a_copy_cannot_sign(monkeypatch):
    monkeypatch.setattr(signkey.Key, "sign", lambda self, text: bytes(signkey.SIG_BYTES))
    assert signkey.cannot_sign() == "a signature made here does not check"


LAID_OUT_ANOTHER_WAY = {    # each a way the viewer does not open, with what follows its name as that way has it
    "AES-256-GCM, with its nonce and the length of its tag":
        dict(cipher=named("60864801650304012e", der(0x30, der(0x04, bytes(12)) + der(0x02, b"\x10")))),
    "a cipher with nothing after its name": dict(cipher=named("60864801650304012e")),
    "scrypt, with its four numbers":
        dict(kdf=named("2b06010401da47040b", der(0x30, der(0x04, SALT) + der(0x02, b"\x40\x00")
                                                 + der(0x02, b"\x08") + der(0x02, b"\x01")))),
    "a way from passphrase to key with nothing after its name": dict(kdf=named("2b06010401da47040b", der(0x05, b""))),
    "another scheme with nothing after its name": dict(scheme=named("2a864886f70d010503", der(0x05, b""))),
    "another scheme, and no more": dict(scheme=named("2a864886f70d010503")),
}


@pytest.mark.parametrize("which", LAID_OUT_ANOTHER_WAY)
def test_a_way_of_locking_is_known_by_its_name_before_what_follows_the_name_is_read(monkeypatch, which):
    """Above, one name is changed for another and what follows it is left as CBC's or PBKDF2's.
    A real file locked another way has that way's own things after the name, and is told the
    same: locked another way than make new-key's, and no work done on it."""
    monkeypatch.setattr(signkey.hashlib, "pbkdf2_hmac", lambda *a: pytest.fail("worked on it"))
    p = problem(wrapped(bytes(64), **LAID_OUT_ANOTHER_WAY[which]), "hay")
    assert p.kind == "not a key" and "make new-key" in str(p)


def test_what_names_no_way_of_locking_holds_no_private_key():
    for how in (der(0x30, b""), der(0x30, der(0x04, b"no name")), der(0x04, b"not a list")):
        assert str(problem(wrapped(bytes(64), scheme=how), "hay")) == "it does not hold a private key"
    for part in (dict(kdf=der(0x30, b"")), dict(cipher=der(0x30, der(0x04, IV)))):
        assert str(problem(wrapped(bytes(64), **part), "hay")) == "it does not hold a private key"


def test_the_key_module_never_asks_the_library_to_read_a_file():
    """Signing and AES are the library's; reading what a file holds is done here, with limits."""
    source = Path(signkey.__file__).read_text()
    assert "serialization" not in source and "load_pem" not in source and "load_der" not in source


def test_no_problem_says_anything_from_inside_the_file():
    seen = [str(problem(PEM)), str(problem(PEM, "x")), str(problem(b"junk")),
            str(problem(pem_of(private_key_info(der(0x04, bytes(2560))))))]
    for words in seen:
        assert PASSPHRASE not in words and "MII" not in words and len(words) < 120


def test_a_key_shows_nothing_of_itself():
    key = signkey.read(PEM, PASSPHRASE)
    assert repr(key) == str(key) == "Key(ml-dsa-44)"
    assert "seed" not in vars(key) and all(not isinstance(v, bytes) for v in vars(key).values())


def test_loading_a_file(tmp_path):
    path = tmp_path / "barn-private.pem"
    with pytest.raises(KeyProblem) as e:
        signkey.load(path, PASSPHRASE)
    assert e.value.kind == "missing"
    with pytest.raises(KeyProblem) as e:
        signkey.load(tmp_path, PASSPHRASE)
    assert e.value.kind == "unreadable"
    path.write_bytes(PEM)
    assert signkey.load(path, PASSPHRASE).public == signkey.read(PEM, PASSPHRASE).public
    path.write_bytes(PEM + b"\n" * signkey.KEY_FILE_MAX)
    with pytest.raises(KeyProblem) as e:
        signkey.load(path, PASSPHRASE)
    assert e.value.kind == "not a key" and "long" in str(e.value)


@pytest.mark.parametrize("name", ["barn\0-private.pem", "\0", "barn\ud800-private.pem"])
def test_a_name_no_file_can_have_is_a_problem_with_a_name_never_an_error(tmp_path, name):
    """A NUL comes along unseen in text that is pasted. Python turns such a name away itself,
    with an error that is not the system's."""
    for path in (tmp_path / name, str(tmp_path / name), Path(name)):
        with pytest.raises(KeyProblem) as e:
            signkey.load(path, PASSPHRASE)
        assert e.value.kind == "unreadable" and str(e.value) == "that is not a name a file can have"


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_a_file_that_may_not_be_read_is_unreadable(tmp_path):
    path = tmp_path / "barn-private.pem"
    path.write_bytes(PEM)
    path.chmod(0)
    with pytest.raises(KeyProblem) as e:
        signkey.load(path, PASSPHRASE)
    assert e.value.kind == "unreadable"


# ---- what a key says of itself, and signs ----------------------------------------------------------
def test_a_keys_hash_is_the_one_a_grange_lists_it_by():
    """`public_key_hash` in GET /v1/mesh: sha256: and the SHA-256 of the key's 1312 bytes, in
    64 hexadecimal digits. It is how the viewer can tell its own key in what a grange lists."""
    key = signkey.read(PEM, PASSPHRASE)
    raw = serialization.load_pem_public_key((DATA / "throwaway-public.pem").read_bytes()).public_bytes_raw()
    assert key.public_hash == "sha256:" + hashlib.sha256(raw).hexdigest()
    assert len(key.public_hash) == len("sha256:") + 64 and key.public_hash == key.public_hash.lower()
    other = signkey.Key(mldsa.MLDSA44PrivateKey.generate())
    assert other.public_hash != key.public_hash


def test_each_signature_is_new_and_each_checks():
    """ML-DSA-44 as FIPS 204 gives it, over the text itself: two signatures of one text differ."""
    key = signkey.read(PEM, PASSPHRASE)
    text = b"any text at all\n"
    first, second = key.sign(text), key.sign(text)
    assert first != second and len(first) == len(second) == signkey.SIG_BYTES
    assert checks(key.public, first, text) and checks(key.public, second, text)
    assert not checks(key.public, first, text + b"x")
    assert not checks(signkey.Key(mldsa.MLDSA44PrivateKey.generate()).public, first, text)


# ---- the entry file: what says whose key it is ------------------------------------------------------
PUBLIC = signkey.read(PEM, PASSPHRASE).public
SOME_SIG = base64.b64encode(bytes(signkey.SIG_BYTES)).decode()         # a super user's, which nothing here checks
OTHER = signkey.Key(mldsa.MLDSA44PrivateKey.from_seed_bytes(bytes(range(32)))).public


def an_entry(public=PUBLIC, kind="read_only_agent", agent="mira-reader", group="default", serial=1, signed=None,
             **beside) -> bytes:
    """An entry file as make new-key writes one (R4.11, R4.24). `signed` changes fields of what
    is signed, and whatever else is named is a field beside it; a field given as ... is left
    out, and `signed=...` leaves out the whole of what is signed."""
    inner = {"format_version": 1, "group": group, kind: agent, "key_serial": serial, "public_key": public}
    inner.update(signed if isinstance(signed, dict) else {})
    said = {"signed": ... if signed is ... else {k: v for k, v in inner.items() if v is not ...}, "sig": SOME_SIG,
            **beside}
    return json.dumps({k: v for k, v in said.items() if v is not ...}).encode()


def a_folder(tmp_path, *entries: bytes, key=PEM) -> Path:
    """A key file as make new-key leaves one, with the entry files beside it."""
    path = tmp_path / "mira-reader-private.pem"
    path.write_bytes(key)
    for n, data in enumerate(entries, 1):
        (tmp_path / f"mira-reader-entry-{n}.json").write_bytes(data)
    return path


def test_an_entry_file_says_what_a_key_is():
    e = signkey.entry(an_entry())
    assert (e.group, e.kind, e.agent, e.key_serial, e.public_key) == ("default", "read_only_agent", "mira-reader", 1, PUBLIC)
    assert PUBLIC not in repr(e) and "mira-reader" in repr(e)
    lead = signkey.entry(an_entry(kind="lead_agent", agent="mira-web", group="staging", serial=2**53 - 1))
    assert (lead.group, lead.kind, lead.agent, lead.key_serial) == ("staging", "lead_agent", "mira-web", 2**53 - 1)
    old = signkey.entry(an_entry(kind="grange", agent="mira"))         # agent-grange 1.1.0: a lead agent's all the same
    assert (old.kind, old.agent) == ("lead_agent", "mira")
    assert signkey.entry(an_entry(extra="dropped", signed={"more": 1})) == e       # any other field is passed over


NOT_ENTRIES = {
    "nothing": b"", "not JSON": b"{", "not UTF-8": b"\xff\xfe", "a list": b"[]", "a number": b"1", "null": b"null",
    "too deep": b"[" * 200_000,
    "no signed": an_entry(signed=...), "signed is a list": json.dumps({"signed": [], "sig": SOME_SIG}).encode(),
    "no sig": an_entry(sig=...), "a short sig": an_entry(sig=SOME_SIG[:-4]), "a sig that is no text": an_entry(sig=7),
    "a sig spelled another way": an_entry(sig=SOME_SIG[:-2] + "B="),
    "another format": an_entry(signed={"format_version": 2}), "format true": an_entry(signed={"format_version": True}),
    "format in words": an_entry(signed={"format_version": "1"}), "no format": an_entry(signed={"format_version": ...}),
    "a group in capitals": an_entry(group="Default"), "a group that starts with a hyphen": an_entry(group="-a"),
    "no group": an_entry(signed={"group": ...}), "a group that is a number": an_entry(group=7),
    "a group of 57": an_entry(group="a" * 57), "a group with a line after it": an_entry(group="default\n"),
    "both kinds of agent": an_entry(signed={"lead_agent": "mira-web"}),
    "neither kind of agent": an_entry(signed={"read_only_agent": ...}),
    "an agent with a space": an_entry(agent="mira reader"), "an agent that is a list": an_entry(agent=["mira"]),
    "serial 0": an_entry(serial=0), "a serial past the last": an_entry(serial=2**53), "serial true": an_entry(serial=True),
    "a serial in words": an_entry(serial="1"), "a serial with a point": an_entry(serial=1.0),
    "no serial": an_entry(signed={"key_serial": ...}),
    "a removal": an_entry(public=None), "no key": an_entry(signed={"public_key": ...}),
    "a key without its first word": an_entry(public=PUBLIC.removeprefix("ml-dsa-44:")),
    "a key of another kind": an_entry(public="ed25519:" + PUBLIC.removeprefix("ml-dsa-44:")),
    "a short key": an_entry(public=PUBLIC[:-4]), "a key spelled another way": an_entry(public=PUBLIC[:-1] + "\n"),
}


@pytest.mark.parametrize("which", NOT_ENTRIES)
def test_what_is_not_a_well_formed_entry_of_a_key_is_no_entry_never_an_error(which):
    assert signkey.entry(NOT_ENTRIES[which]) is None


def test_the_entry_beside_a_key_file_that_names_the_key_comes_with_the_key(tmp_path):
    """By the public half: an entry for another key is not this one's, whatever its name."""
    path = a_folder(tmp_path, an_entry(public=OTHER, agent="someone-else"), an_entry(), b"not an entry")
    key = signkey.load(path, PASSPHRASE)
    assert key.entry == signkey.entry(an_entry()) and key.entry.agent == "mira-reader"
    assert signkey.load(str(path), PASSPHRASE).entry == key.entry             # a path in words, as a setting holds one
    assert signkey.read(PEM, PASSPHRASE).entry is None                         # bytes have no folder


def test_of_several_entries_for_one_key_the_highest_serial_is_the_keys(tmp_path):
    path = a_folder(tmp_path, an_entry(serial=3), an_entry(serial=7), an_entry(serial=5))
    assert signkey.load(path, PASSPHRASE).entry.key_serial == 7


def test_only_entry_files_are_read_and_only_so_many_and_so_much_of_each(tmp_path):
    """<id>-entry-<serial>.json, as make new-key names one. A folder of downloads holds much else."""
    path = a_folder(tmp_path)
    for name in ("entry.json", "mira-reader-entry-1.json.bak", "mira-reader-entry-x.json", "mira-reader-private.json",
                 "-entry-1.json", "notes.txt"):
        (tmp_path / name).write_bytes(an_entry())
    (tmp_path / "a-folder-entry-1.json").mkdir()
    assert signkey.entries_beside(path) == [] and signkey.load(path, PASSPHRASE).entry is None
    (tmp_path / "0-long-entry-1.json").write_bytes(an_entry() + b" " * signkey.ENTRY_MAX)
    assert signkey.entries_beside(path) == []
    for n in range(signkey.ENTRIES_MOST):
        (tmp_path / f"a-entry-{n}.json").write_bytes(an_entry(public=OTHER))
    (tmp_path / "z-entry-1.json").write_bytes(an_entry())                    # past the most that are read
    assert len(signkey.entries_beside(path)) == signkey.ENTRIES_MOST - 1      # the long one is first of those read
    assert signkey.load(path, PASSPHRASE).entry is None


def test_a_folder_that_cannot_be_read_has_no_entries_and_is_no_error(tmp_path):
    assert signkey.entries_beside(tmp_path / "no-such-folder" / "mira-reader-private.pem") == []
    assert signkey.entries_beside(Path("barn\0") / "mira-reader-private.pem") == []


# ---- the viewer signs with a read-only agent's key, and with no other ------------------------------
def test_a_read_only_agents_key_is_one_the_viewer_signs_with(tmp_path):
    key = signkey.load(a_folder(tmp_path, an_entry()), PASSPHRASE)
    assert signkey.misfit(key) is None and signkey.misfit(key, "mira-reader") is None
    other = signkey.misfit(key, "mira-frolic")
    assert other.kind == "another's" and "mira-reader" in str(other) and "mira-frolic" in str(other)


def test_a_lead_agents_key_is_turned_away_by_its_entry(tmp_path):
    """It can put agents on a board, and the viewer only reads."""
    for made in (an_entry(kind="lead_agent", agent="mira-web"), an_entry(kind="grange", agent="mira")):
        folder = tmp_path / str(len(list(tmp_path.iterdir())))
        folder.mkdir()
        p = signkey.misfit(signkey.load(a_folder(folder, made), PASSPHRASE))
        assert p.kind == "lead agent's" and "read-only agent's" in str(p) and "READ_ONLY=1" in str(p)


def test_a_key_with_no_entry_beside_it_is_turned_away_as_a_super_users_is(tmp_path):
    """A group's super user's key has no entry file (R8.16), and nothing else tells it from
    another key. So the viewer signs with no key that no entry names: not one that lies
    alone, not one beside another key's entry, and not one beside its own removal."""
    alone = signkey.misfit(signkey.load(a_folder(tmp_path), PASSPHRASE))
    assert alone.kind == "no entry" and "super user's" in str(alone)
    (tmp_path / "b").mkdir()
    beside = a_folder(tmp_path / "b", an_entry(public=OTHER), an_entry(public=None, serial=2))
    assert signkey.misfit(signkey.load(beside, PASSPHRASE)).kind == "no entry"
    assert signkey.misfit(signkey.read(PEM, PASSPHRASE)).kind == "no entry"
    assert all(kind not in signkey.PROBLEMS for kind in signkey.MISFITS)


def test_a_seed_that_opened_as_another_key_has_no_entry_and_is_turned_away(tmp_path):
    """What the entry is for, beside saying whose key it is: a file that holds the seed alone
    cannot be told from a damaged one, and the key a damaged one makes is named by no entry."""
    seed = bytes(range(32))
    changed = bytes([seed[0] ^ 1]) + seed[1:]
    whole = pem_of(private_key_info(der(0x80, seed)))
    path = a_folder(tmp_path, an_entry(public=OTHER), key=whole)
    assert signkey.misfit(signkey.load(path)) is None
    path.write_bytes(pem_of(private_key_info(der(0x80, changed))))
    assert signkey.misfit(signkey.load(path)).kind == "no entry"


# ---- a signed call -----------------------------------------------------------------------------
NOTHING = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"     # the SHA-256 of no bytes


def test_the_text_a_call_is_signed_over_is_the_one_the_requirements_give():
    """R5.45, to the byte: the example there is Alice's frolic asking her grange for the board."""
    frolic = signkey.Entry("default", "read_only_agent", "alice-frolic", 1, PUBLIC)
    text = signkey.call_text(frolic, 1798362000000, "GET", "/v1/agents?after=9124&wait=30")
    assert text == (b"agent-grange call v1\n" b"default\n" b"read_only_agent\n" b"alice-frolic\n" b"1\n"
                    b"1798362000000\n" b"GET\n" b"/v1/agents?after=9124&wait=30\n" + NOTHING.encode() + b"\n")
    assert len(text) == 173
    assert signkey.call_text(frolic, 1798362000000, "get", "/v1/agents?after=9124&wait=30", b"") == text
    ping = signkey.call_text(frolic, 1798362000000, "POST", "/v1/tailnet/ping", b'{"address":"100.64.0.7"}')
    assert ping.endswith(b"POST\n/v1/tailnet/ping\n" + hashlib.sha256(b'{"address":"100.64.0.7"}').hexdigest().encode()
                         + b"\n")


def test_a_call_carries_the_six_headers_and_its_signature_checks(tmp_path):
    key = signkey.load(a_folder(tmp_path, an_entry(group="staging", serial=4)), PASSPHRASE)
    headers = signkey.call_headers(key, 1798362000000, "GET", "/v1/mesh")
    assert list(headers) == ["Grange-Group", "Grange-Signer-Kind", "Grange-Signer-Id", "Grange-Key-Serial",
                             "Grange-Signed-At", "Grange-Signature"]
    assert {k: v for k, v in headers.items() if k != "Grange-Signature"} == {
        "Grange-Group": "staging", "Grange-Signer-Kind": "read_only_agent", "Grange-Signer-Id": "mira-reader",
        "Grange-Key-Serial": "4", "Grange-Signed-At": "1798362000000"}
    sig = headers["Grange-Signature"]
    assert len(sig) == 3228 and base64.b64encode(base64.b64decode(sig, validate=True)).decode() == sig
    text = signkey.call_text(key.entry, 1798362000000, "GET", "/v1/mesh")
    assert checks(key.public, base64.b64decode(sig), text)
    assert not checks(key.public, base64.b64decode(sig), text.replace(b"/v1/mesh", b"/v1/agents"))
    again = signkey.call_headers(key, 1798362000000, "GET", "/v1/mesh")
    assert again["Grange-Signature"] != sig                                # each signature is new


def test_no_call_is_signed_with_a_key_that_is_not_a_read_only_agents(tmp_path, monkeypatch):
    """Not asked of whoever calls: the signing itself turns such a key away, before it signs."""
    monkeypatch.setattr(signkey.Key, "sign", lambda self, text: pytest.fail("signed with it"))
    for n, entries in enumerate(((), (an_entry(kind="lead_agent", agent="mira-web"),), (an_entry(public=OTHER),))):
        (tmp_path / str(n)).mkdir()
        key = signkey.load(a_folder(tmp_path / str(n), *entries), PASSPHRASE)
        with pytest.raises(KeyProblem) as e:
            signkey.call_headers(key, 1798362000000, "GET", "/v1/mesh")
        assert e.value.kind in signkey.MISFITS


def test_a_call_says_read_only_agent_whatever_its_entry_says(tmp_path):
    """An entry is not checked here, having a super user's signature and no super user's key
    to check it with. One made by hand to call a key something else changes no call."""
    key = signkey.load(a_folder(tmp_path, an_entry()), PASSPHRASE)
    key.entry = signkey.Entry("default", "superuser", "mira-reader", 1, PUBLIC)
    with pytest.raises(KeyProblem):
        signkey.call_headers(key, 1798362000000, "GET", "/v1/mesh")
    assert b"\nread_only_agent\n" in signkey.call_text(key.entry, 1798362000000, "PUT", "/v1/key")


@pytest.mark.parametrize("at, method, target", [
    (0, "GET", "/v1/mesh"), (-1, "GET", "/v1/mesh"), (2**53, "GET", "/v1/mesh"), (True, "GET", "/v1/mesh"),
    (1.5, "GET", "/v1/mesh"), ("1798362000000", "GET", "/v1/mesh"),
    (1798362000000, "GET\nPUT", "/v1/mesh"), (1798362000000, "", "/v1/mesh"), (1798362000000, "GET ", "/v1/mesh"),
    (1798362000000, "GET", "v1/mesh"), (1798362000000, "GET", "/v1/mesh\n/v1/key"), (1798362000000, "GET", "/v1/mesh "),
    (1798362000000, "GET", "/v1/mesh?group=a b"), (1798362000000, "GET", "/v1/mesh\r"), (1798362000000, "GET", ""),
    (1798362000000, "GET", "/v1/mésh")])
def test_what_would_not_be_one_line_of_a_request_or_a_time_a_grange_takes_is_never_signed(tmp_path, monkeypatch, at,
                                                                                         method, target):
    key = signkey.load(a_folder(tmp_path, an_entry()), PASSPHRASE)
    monkeypatch.setattr(signkey.Key, "sign", lambda self, text: pytest.fail("signed it"))
    with pytest.raises(ValueError):
        signkey.call_headers(key, at, method, target)
