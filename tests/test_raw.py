# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""The raw gossip pane: a gossip message written out as JSON that is safe to draw, what the pane
does to a text too long to read and a row too wide for it, and what it says when it has no
message to show."""
import json
import pathlib

from rich.cells import cell_len

import raw
import stack
import theme
from demo import DemoSource, message as made_up
from fmt import json_text
from model import Gone, Peer, Raw, Tailnet
from standins import healthy, message, not_running, today

ANSWERS = pathlib.Path(__file__).parent / "answers"      # what a real grange served


def answer(name: str) -> dict:
    return json.loads((ANSWERS / name).read_text())


def shown(snap, name: str = "me", width: int = 54):
    cols = stack.build(snap)
    col = cols[0] if name == "me" else next(c for c in cols if c.name == name)
    return raw.draw(snap, col, width)


# ---- the text ----------------------------------------------------------------------------------------
def test_json_text_is_one_member_to_a_row_with_a_list_of_plain_values_on_one():
    value = {"proto": 2, "from": "djp3", "digest": {"djp3": [1000, 5, 2, 7.2], "alice": [2000, 9, 3, None]},
             "records": [{"grange": "alice", "leaving": False, "key": None, "agents": []}], "empty": {}}
    assert json_text(value).splitlines() == [
        "{", ' "proto": 2,', ' "from": "djp3",', ' "digest": {', '  "djp3": [1000, 5, 2, 7.2],',
        '  "alice": [2000, 9, 3, null]', " },", ' "records": [', "  {", '   "grange": "alice",', '   "leaving": false,',
        '   "key": null,', '   "agents": []', "  }", " ],", ' "empty": {}', "}"]
    assert json.loads(json_text(value)) == value and list(json.loads(json_text(value))) == list(value), "the order it came in"


def test_json_text_writes_what_a_terminal_would_obey_as_its_escape_and_changes_nothing_else():
    """An escape sequence, a mark that turns the text round, a separator that ends a row, half a
    surrogate pair, a character with no meaning: each is the \\u escape JSON has for it, so the
    text reads back as the very same value. Letters of other alphabets stay as they are."""
    value = {"na\u202eme": "a\x1b[2Jb\x7f\u2028c\x9b", "lone": "\ud800", "tag": "\U000e0001x", "kept": "café 日本 😀 naïve"}
    text = json_text(value)
    assert json.loads(text) == value
    assert all(ch == "\n" or ch.isprintable() for ch in text)
    assert '"na\\u202eme": "a\\u001b[2Jb\\u007f\\u2028c\\u009b"' in text and '"lone": "\\ud800"' in text
    assert '"tag": "\\udb40\\udc01x"' in text and '"kept": "café 日本 😀 naïve"' in text


# ---- the pane ----------------------------------------------------------------------------------------
def test_the_pane_is_the_message_row_for_row_under_the_columns_name():
    snap = today([healthy("alice", bound=True)], has_mesh=True)
    body = message("djp3", "alice", agents=[("docs", "idle")], djp3=[1000, 5, 2, 7.2], alice=[2000, 9, 3, 4.0])
    snap.raw = Raw("alice", "ok", json_text(body), 0.3)
    pane = shown(snap, "alice")
    rows = pane.plain.splitlines()
    assert rows[0] == "alice  raw gossip data" and rows[1:] == json_text(body).splitlines()
    assert json.loads("\n".join(rows[1:])) == body, "what is drawn is the answer, and nothing worked out from it"
    lit = [pane.plain[s.start:s.end] for s in pane.spans if "bold" in str(s.style)]
    assert lit == ["alice", '  "alice": ', "[2000, 9, 3, 4.0]"], "the selected grange's digest entry is lit, and no other"

    snap.me.gid = "djp3"                               # your own column asks by your grange's id
    snap.raw = Raw("djp3", "ok", json_text(message("djp3", "djp3", djp3=[1000, 5, 2, 7.2])), 0.3)
    mine = shown(snap).plain.splitlines()
    assert mine[0] == "you  raw gossip data" and '   "grange": "djp3",' in mine


def test_a_text_too_long_to_read_is_shown_by_its_two_ends_with_its_length():
    key = {"signed": {"format_version": 1, "public_key": "ml-dsa-44:" + "QUJD" * 438}, "sig": "c2ln" * 807}
    body = message("djp3", "alice", key=key, djp3=[1000, 5, 2, 7.2], alice=[2000, 9, 3, 4.0])
    body["superuser_public_key_hash"] = "sha256:" + "ab" * 32
    snap = today([healthy("alice", bound=True)], has_mesh=True)
    snap.raw = Raw("alice", "ok", json_text(body), 0.3)
    rows = shown(snap, "alice", 200).plain.splitlines()
    assert '     "public_key": "ml-dsa-44:QUJDQUJDQUJDQUJDQU…QUJDQUJDQUJD"  1762 characters, its ends shown' in rows
    assert '    "sig": "c2lnc2lnc2lnc2lnc2lnc2lnc2ln…c2lnc2lnc2ln"  3228 characters, its ends shown' in rows
    assert f' "superuser_public_key_hash": "sha256:{"ab" * 32}",' in rows, "71 characters can be read: it is whole"
    assert len(rows) < 40


def test_a_row_wider_than_the_pane_goes_on_in_the_next_set_in_and_none_is_cut():
    body = message("djp3", "alice", agents=[("a session with a name that runs well past the edge of a narrow pane", "busy")],
                   djp3=[1000, 5, 2, 7.2], alice=[2000, 9, 3, 4.0])
    snap = today([healthy("alice", bound=True)], has_mesh=True)
    snap.raw = Raw("alice", "ok", json_text(body), 0.3)
    for width in (54, 40, 24):
        rows = shown(snap, "alice", width).plain.splitlines()
        assert all(cell_len(row) <= width for row in rows), width
        at = next(n for n, row in enumerate(rows) if '"name": "a session' in row)
        assert rows[at].startswith(" " * 5 + '"name"') and rows[at + 1].startswith(" " * 7), "two in from where it began"
        assert "".join(rows[1:]).replace(" ", "") == json_text(body).replace("\n", "").replace(" ", ""), "nothing is cut"


def test_without_a_message_the_pane_says_why():
    alice = healthy("alice", bound=True)
    unbound = Peer(key="100.64.0.20:7789", name="zoe", address="100.64.0.20:7789", hostname="grange-zoe", bound=False,
                   tailnet=Tailnet(online=True, path="direct"))
    snap = today([alice, unbound], has_mesh=True)

    def says(name: str = "alice") -> str:
        return " ".join(shown(snap, name).plain.splitlines()[1:])

    assert says() == "Asking your grange…", "nothing has come back yet"
    snap.raw = Raw("bob", "ok", "{}", 0.1)
    assert says() == "Asking your grange…", "a message for another grange is not this one's"
    snap.raw = Raw("alice", "no-route")
    assert says() == "Your grange has not answered GET /v1/mesh/gossip. The viewer asks again every minute."
    snap.raw = Raw("alice", "refused", note="400: grange must be a grange id")
    assert says() == "Your grange would not answer for this id (400: grange must be a grange id)."
    assert says("zoe") == "No grange id is bound to this address yet, so there is no record to ask for."
    snap.me.gid = ""
    assert raw.wanted(snap, stack.build(snap)[0]) is None, "a grange that has not said its id cannot be asked by it"

    snap.raw, snap.reachable = None, False
    assert says() == "Nothing answers on 127.0.0.1:7788."
    down = not_running([alice])
    down.raw = Raw("alice", "ok", "{}", 0.1)
    assert " ".join(shown(down, "alice").plain.splitlines()[1:]) == "Your grange is not running, so it has no gossip to show."
    assert raw.draw(snap, None, 54).plain == ""


def test_an_answer_that_is_no_longer_fresh_says_how_old_it_is():
    snap = today([healthy("alice", bound=True)], has_mesh=True)
    snap.raw = Raw("alice", "ok", "{}", 4.0)
    assert shown(snap, "alice").plain.splitlines()[0] == "alice  raw gossip data"
    snap.raw = Raw("alice", "ok", "{}", 12.0)
    pane = shown(snap, "alice")
    assert pane.plain.splitlines()[0] == "alice  raw gossip data  read 12s ago"
    assert [str(s.style) for s in pane.spans if pane.plain[s.start:s.end].strip() == "read 12s ago"] == [theme.WARN]


def test_which_grange_a_column_asks_about():
    bound, gone = healthy("alice", bound=True), Peer(key="frank", name="frank", gone=Gone("expired", 19.0, 581.0))
    unbound = Peer(key="100.64.0.20:7789", name="zoe", address="100.64.0.20:7789", bound=False)
    snap = today([bound, gone, unbound], has_mesh=True)
    snap.me.gid = "djp3"
    cols = {c.name: c for c in stack.build(snap)}
    assert raw.wanted(snap, cols["you"]) == "djp3" and raw.wanted(snap, cols["alice"]) == "alice"
    assert raw.wanted(snap, cols["frank"]) == "frank", "an id whose record is gone can still be asked about"
    assert raw.wanted(snap, cols["zoe"]) is None and raw.wanted(snap, None) is None

    # A grange older than GET /v1/mesh says nothing of bindings. A column is then named by the id of
    # its record, or only by a guess from its device's hostname. The guess is no id to ask with.
    held = healthy("erin")                                               # a record from GET /v1/agents: its id is real
    guessed = Peer(key="100.64.0.30:7789", name="carol", address="100.64.0.30:7789", hostname="grange-carol",
                   tailnet=Tailnet(online=True, path="direct"))
    old = today([held, guessed, gone])
    cols = {c.name: c for c in stack.build(old)}
    assert (cols["erin"].bound, cols["carol"].bound) == (None, None)
    assert raw.wanted(old, cols["erin"]) == "erin" and raw.wanted(old, cols["frank"]) == "frank"
    assert raw.wanted(old, cols["carol"]) is None
    assert "No grange id is bound to this address yet" in raw.draw(old, cols["carol"], 54).plain


# ---- what a real grange answered, and what the demo makes up -----------------------------------------
def test_the_real_answers_draw_whole():
    own, none = answer("gossip-real-own-id.json"), answer("gossip-real-no-record-held.json")
    snap = today([], has_mesh=True)
    snap.me.gid = "djp3"
    snap.raw = Raw("djp3", "ok", json_text(own), 0.2)
    rows = shown(snap).plain.splitlines()
    assert all(cell_len(row) <= 54 for row in rows) and rows[1] == "{" and rows[-1] == "}"
    assert sum(1 for row in rows if '"owner": "djp3",' in row) == 11, "every agent of the record"
    assert json.loads("".join(row.strip() for row in rows[1:])) == own, "folded rows and all, it is the answer"
    snap.raw = Raw("djp3", "ok", json_text(none), 0.2)
    assert shown(snap).plain.splitlines()[-2:] == [' "records": []', "}"]


def test_the_demo_makes_up_a_message_from_the_numbers_the_stack_draws():
    source = DemoSource(start=165.0)
    snap = source.snapshot()
    assert snap.raw is None, "nobody is watched until a pane is open"
    alice = next(p for p in snap.peers if p.name == "alice")
    source.watch("alice")
    snap = source.snapshot()
    body = json.loads(snap.raw.text)
    assert (snap.raw.gid, snap.raw.state) == ("alice", "ok") and body == made_up(snap, "alice")
    assert list(body) == ["proto", "group", "superuser_public_key_hash", "from", "digest", "records"]
    record = body["records"][0]
    assert list(record) == ["proto", "group", "grange", "incarnation", "counter", "rev", "farm_age_s", "farm_stale",
                            "leaving", "key", "agents"]
    assert (record["grange"], record["rev"], record["counter"]) == ("alice", alice.record.rev, alice.record.counter)
    assert body["digest"]["alice"] == [record["incarnation"], record["counter"], record["rev"], record["farm_age_s"]]
    assert [a["name"] for a in record["agents"]] == [a.name for a in snap.farms["alice"]] and body["from"] == snap.me.gid
    assert snap.me.gid in body["digest"], "its own entry too"
    source.watch("frank")                              # expired: no record held, so no body
    assert json.loads(source.snapshot().raw.text)["records"] == []
