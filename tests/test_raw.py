# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""The raw gossip pane: the gossip message your grange holds for the lead agent picked, drawn
as it was answered, and what the pane says when there is none to draw."""
import json

from rich.cells import cell_len

import raw
import theme
from demo import DemoSource
from fmt import json_text
from model import Lead, Raw
from standins import healthy, message, not_running, today, turned_away

GRANGES = {"djp3": [1000, 5, False], "alice": [2000, 9, False], "bob": [3000, 7, True]}


def known(*names: str, **kw):
    """A Snapshot whose grange knows these lead agents."""
    snap = today([healthy("alice", bound=True)], has_mesh=True, **kw)
    snap.leads = [Lead(name, 1, 12) for name in names]
    return snap


def shown(snap, lead: str = "alice-web", grange=None, width: int = 54):
    return raw.draw(snap, lead, grange, width)


# ---- the text ----------------------------------------------------------------------------------------
def test_json_text_is_one_member_to_a_row_with_a_list_of_plain_values_on_one():
    value = {"proto": 3, "group": {"name": "default", "granges": {"djp3": [1000, 5, False], "alice": [2000, 9, True]},
                                   "lead_agent_digest": {"alice-web": [1, 12]},
                                   "key_entries": [{"signed": {"lead_agent": "alice-web"}, "sig": None}],
                                   "lead_agent_statements": []}, "empty": {}}
    assert json_text(value).splitlines() == [
        "{", ' "proto": 3,', ' "group": {', '  "name": "default",', '  "granges": {', '   "djp3": [1000, 5, false],',
        '   "alice": [2000, 9, true]', "  },", '  "lead_agent_digest": {', '   "alice-web": [1, 12]', "  },",
        '  "key_entries": [', "   {", '    "signed": {', '     "lead_agent": "alice-web"', "    },", '    "sig": null',
        "   }", "  ],", '  "lead_agent_statements": []', " },", ' "empty": {}', "}"]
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
def test_the_pane_is_the_message_row_for_row_under_the_lead_agents_id():
    snap = known("alice-web", "bob-docs")
    body = message("djp3", "alice-web", [("docs", "idle")], granges=GRANGES, digest={"bob-docs": [2, 40]},
                   statement_serial=12)
    snap.raw = Raw("alice-web", "ok", json_text(body), 0.3)
    pane = shown(snap, grange="alice", width=120)
    rows = pane.plain.splitlines()
    assert rows[0] == "alice-web  raw gossip data" and rows[1:] == json_text(body).splitlines()
    assert json.loads("\n".join(rows[1:])) == body, "what is drawn is the answer, and nothing worked out from it"
    lit = [pane.plain[s.start:s.end] for s in pane.spans if "bold" in str(s.style)]
    assert lit == ["alice-web", '   "alice": ', "[2000, 9, false],", '   "alice-web": ', "[1, 12]"], \
        "the selected grange's entry and the picked lead agent's digest entry are lit, and no other"
    assert [pane.plain[s.start:s.end] for s in shown(snap).spans if "bold" in str(s.style)] == [
        "alice-web", '   "alice-web": ', "[1, 12]"], "with no grange selected, only the lead agent's"


def test_a_grange_and_a_lead_agent_of_one_id_are_each_lit_in_their_own_list():
    """A key made for a grange up to release 1.1.0 is now the key of the lead agent of that
    name, so the two can share an id. The entry in the list of granges is the grange's."""
    snap = known("alice", "djp3")
    body = message("djp3", "alice", [("docs", "idle")], granges=GRANGES, digest={"djp3": [1, 3]}, statement_serial=4)
    snap.raw = Raw("alice", "ok", json_text(body), 0.3)
    lit = [p for p in (shown(snap, "alice", "djp3").plain[s.start:s.end]
                       for s in shown(snap, "alice", "djp3").spans if "bold" in str(s.style))]
    assert lit == ["alice", '   "djp3": ', "[1000, 5, false],", '   "alice": ', "[1, 4]"], \
        "djp3 the grange, and alice the lead agent: not alice the grange, nor djp3 the lead agent"


def test_a_text_too_long_to_read_is_shown_by_its_two_ends_with_its_length():
    body = message("djp3", "alice-web", [("docs", "idle")], granges=GRANGES)
    body["group"]["key_entries"][0]["signed"]["public_key"] = "ml-dsa-44:" + "QUJD" * 438
    body["group"]["key_entries"][0]["sig"] = "c2ln" * 807
    body["group"]["group_superuser_public_key_hash"] = "sha256:" + "ab" * 32
    snap = known("alice-web")
    snap.raw = Raw("alice-web", "ok", json_text(body), 0.3)
    rows = shown(snap, width=200).plain.splitlines()
    assert '     "public_key": "ml-dsa-44:QUJDQUJDQUJDQUJDQU…QUJDQUJDQUJD"  1762 characters, its ends shown' in rows
    assert '    "sig": "c2lnc2lnc2lnc2lnc2lnc2lnc2ln…c2lnc2lnc2ln"  3228 characters, its ends shown' in rows
    assert f'  "group_superuser_public_key_hash": "sha256:{"ab" * 32}",' in rows, "71 characters can be read: it is whole"
    assert len(rows) < 60


def test_a_row_wider_than_the_pane_goes_on_in_the_next_set_in_and_none_is_cut():
    body = message("djp3", "alice-web", [("a session with a name that runs well past the edge of a narrow pane", "busy")],
                   granges=GRANGES)
    snap = known("alice-web")
    snap.raw = Raw("alice-web", "ok", json_text(body), 0.3)
    for width in (54, 40, 24):
        rows = shown(snap, width=width).plain.splitlines()
        assert all(cell_len(row) <= width for row in rows), width
        assert rows[0] == "alice-web  raw gossip data"[:width] or rows[0].endswith("…"), "its own first row is cut"
        at = next(n for n, row in enumerate(rows) if '"agent_name": ' in row)
        assert rows[at].startswith(" " * 7 + '"agent_name"') and rows[at + 1].startswith(" " * 9), "two in from where it began"
        assert "".join(rows[1:]).replace(" ", "") == json_text(body).replace("\n", "").replace(" ", ""), "nothing is cut"


def test_without_a_message_the_pane_says_why():
    snap = known("alice-web", "bob-docs")

    def says(lead: str = "alice-web") -> str:
        return " ".join(shown(snap, lead).plain.splitlines()[1:])

    assert says() == "Asking your grange…", "nothing has come back yet"
    snap.raw = Raw("bob-docs", "ok", "{}", 0.1)
    assert says() == "Asking your grange…", "a message for another lead agent is not this one's"
    snap.raw = Raw("alice-web", "no-route")
    assert says() == "Your grange has not answered GET /v1/mesh/gossip. The viewer asks again every minute."
    snap.raw = Raw("alice-web", "refused", note="400: lead_agent must be a lead agent id")
    assert says() == "Your grange would not answer for this id (400: lead_agent must be a lead agent id)."

    snap.raw, snap.reachable = None, False
    assert says() == "Nothing answers on 127.0.0.1:7788."
    snap.host, snap.port = "fd7a::5", 17981
    assert says() == "Nothing answers on [fd7a::5]:17981.", "wherever the grange that is read is"
    snap.host, snap.port = "127.0.0.1", 7788
    down = not_running([healthy("alice")])
    down.leads, down.raw = [Lead("alice-web", 1, 12)], Raw("alice-web", "ok", "{}", 0.1)
    assert " ".join(shown(down).plain.splitlines()[1:]) == "Your grange is not running, so it has no gossip to show."


def test_with_no_lead_agent_known_there_is_no_message_to_ask_for():
    """The route is asked by lead agent (R5.36). A group in which nobody has a key yet has none."""
    snap = known()
    for picked in (None, "alice-web"):
        pane = shown(snap, picked).plain.splitlines()
        assert pane[0] == "raw gossip data"
        assert " ".join(pane[1:]).startswith("No lead agent is known in this group: your grange holds no statement "
                                             "and remembers no key.")


def test_before_the_grange_has_answered_it_says_only_that():
    """The viewer was started while the grange is down, and the pane is opened. No board has been
    read, so it does not say that no lead agent is known: it says what the pane beside it says."""
    never = today([healthy("alice")], reachable=False, ever_reached=False)
    never.me.group, never.me.groups = "", ()
    for picked in (None, "alice-web"):
        pane = shown(never, picked, width=200).plain.splitlines()
        assert pane == ["raw gossip data", "Your grange has not answered yet, so there is no gossip to show."]


def test_with_no_lead_agent_it_claims_no_more_than_was_read():
    """Which keys are remembered is GET /v1/mesh's to say; and a board that lists no group, as an
    older grange's does, was not read at all."""
    def says(snap) -> str:
        return " ".join(shown(snap, None, width=200).plain.splitlines()[1:])

    asked = " A gossip message is asked for by lead agent, so there is none to show."
    assert says(today([healthy("alice")])) == \
        "No lead agent is on the board of this group: your grange holds no statement." + asked
    older = today([healthy("alice")])
    older.me.group, older.me.groups = "", ()
    assert says(older) == "No lead agent is known: your grange's board lists no group." + asked


def test_an_answer_that_is_no_longer_fresh_says_how_old_it_is():
    snap = known("alice-web")
    snap.raw = Raw("alice-web", "ok", "{}", 4.0)
    assert shown(snap).plain.splitlines()[0] == "alice-web  raw gossip data"
    snap.raw = Raw("alice-web", "ok", "{}", 12.0)
    pane = shown(snap)
    assert pane.plain.splitlines()[0] == "alice-web  raw gossip data  read 12s ago"
    assert [str(s.style) for s in pane.spans if pane.plain[s.start:s.end].strip() == "read 12s ago"] == [theme.WARN]


def test_a_digest_shown_without_removed_lead_agents_says_how_many_it_is_without():
    """The grange's digest lists a lead agent whose key was removed, and the viewer shows none.
    The source takes them out; the pane says that it did, by number and not by name."""
    snap = known("alice-web")
    snap.raw = Raw("alice-web", "ok", "{}", 4.0)
    assert shown(snap).plain.splitlines()[0] == "alice-web  raw gossip data", "nothing was taken out: nothing is said"
    snap.raw = Raw("alice-web", "ok", "{}", 4.0, left_out=1)
    pane = shown(snap)                                   # in the pane's usual width, with room to spare
    assert pane.plain.splitlines()[0] == "alice-web  raw gossip data  without 1 removed key"
    assert [str(s.style) for s in pane.spans
            if pane.plain[s.start:s.end].strip() == "without 1 removed key"] == [theme.MUTED]
    snap.raw = Raw("alice-web", "ok", "{}", 12.0, left_out=3)
    assert shown(snap, width=80).plain.splitlines()[0] == \
        "alice-web  raw gossip data  read 12s ago  without 3 removed keys"


def test_what_the_head_says_of_the_answer_is_not_what_the_edge_of_the_pane_cuts():
    """The first row is cut at the pane's edge, and the pane is narrow: after an id of sixteen
    characters it has no room left to say that a removed key was taken out. What has no room
    there is whole on the next row, set in, and the message follows it."""
    mine = "djp3-agent-grange-viz"
    snap = known(mine)
    snap.raw = Raw(mine, "ok", '{\n "proto": 4\n}', 4.0, left_out=1)
    assert shown(snap, mine).plain.splitlines() == [
        f"{mine}  raw gossip data", "  without 1 removed key", "{", ' "proto": 4', "}"]
    snap.raw = Raw(mine, "ok", "{}", 12.0, left_out=1)
    pane = shown(snap, mine)
    assert pane.plain.splitlines() == [f"{mine}  raw gossip data  read 12s ago", "  without 1 removed key", "{}"]
    assert [str(s.style) for s in pane.spans if pane.plain[s.start:s.end] in ("read 12s ago", "without 1 removed key")] \
        == [theme.WARN, theme.MUTED]

    longest = "a" * 56                                   # as long as a lead agent's id may be
    snap = known(longest)
    snap.raw = Raw(longest, "ok", "{}", 12.0, left_out=12)
    assert shown(snap, longest).plain.splitlines() == [
        "a" * 53 + "…", "  read 12s ago  without 12 removed keys", "{}"], "the id is cut, and nothing said of the answer"
    for width in (40, 30, 20):
        rows = shown(snap, longest, width=width).plain.splitlines()
        assert all(cell_len(row) <= width for row in rows), width
        assert "".join(rows[1:]).replace(" ", "") == "read12sagowithout12removedkeys{}", width


def test_which_lead_agent_is_asked_about():
    snap = known("alice-web", "carol-api")
    assert raw.wanted(snap, "alice-web") == "alice-web"
    assert raw.wanted(snap, "carol-api") == "carol-api", "one with a key and no statement can be asked about: its key entry"
    assert raw.wanted(snap, "bob-docs") is None, "one the grange no longer knows is not"
    assert raw.wanted(snap, None) is None and raw.wanted(snap, "") is None


# ---- what the demo makes up ---------------------------------------------------------------------------
def test_the_demo_makes_up_a_message_from_what_the_rest_of_the_window_draws():
    source = DemoSource(start=165.0)
    snap = source.snapshot()
    assert snap.raw is None, "nobody is watched until a pane is open"
    held = next(lead for lead in snap.leads if lead.held)
    source.watch(held.name)
    snap = source.snapshot()
    body = json.loads(snap.raw.text)
    assert (snap.raw.lead, snap.raw.state) == (held.name, "ok")
    assert list(body) == ["proto", "group"] and body["proto"] == 5
    group = body["group"]
    assert list(group) == ["name", "group_superuser_public_key_hash", "sending_grange", "granges", "lead_agent_digest",
                           "key_entries", "lead_agent_statements"]
    assert (group["name"], group["sending_grange"]) == (snap.me.group, snap.me.gid) and snap.me.gid in group["granges"]
    assert all(len(entry) == 3 and isinstance(entry[2], bool) for entry in group["granges"].values())
    statement = group["lead_agent_statements"][0]["signed"]
    assert statement["lead_agent"] == held.name and group["key_entries"][0]["signed"]["lead_agent"] == held.name
    assert [a["agent_name"] for a in statement["agents"]] == [a.name for a in held.agents]
    assert group["lead_agent_digest"][held.name] == [statement["key_serial"], statement["statement_serial"]]
    pane = raw.draw(snap, held.name, snap.me.gid, 54)
    assert pane.plain.splitlines()[0] == f"{held.name}  raw gossip data"


def test_a_grange_that_turns_the_viewer_away_has_no_gossip_read_from_it():
    for snap in (turned_away(), turned_away("key_removed", "ready", ever=True)):
        said = raw.draw(snap, "alice-web", None, 60).plain
        assert "turns the viewer's calls away" in said and "settings (s)" in said and "has not answered" not in said
