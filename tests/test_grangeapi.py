# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""The grange's local API as the viewer reads it, of a grange of agent-grange 1.5.0: answers,
the long-poll, the two routes that are each about one group, the three kinds of "no" (nothing
answers, image out of date, anything else), and that it only ever reads. How the connection is
made, and what is sent on it to whom, is in test_grange_tls.py."""
import json
import re
import time
from pathlib import Path

import pytest

import signing
from grangeapi import ApiError, GrangeApi, NotSent, Refused, Unreachable, cleaned, cut, stamped, without_removed
from standins import (HOSTILE, STALE_BODY, FakeGrange, an_api, closed_port, device, known, lead, mesh, mesh_peer,
                      message, no_pong, pong, spoiled, tailnet)

from test_signing import Store
from test_signkey import OTHER, PASSPHRASE, PUBLIC, a_folder, an_entry

ANSWERS = Path(__file__).parent / "answers"


@pytest.fixture
def grange():
    g = FakeGrange("djp3")
    yield g
    g.close()


def answer(name: str) -> dict:
    return json.loads((ANSWERS / name).read_text(encoding="utf-8"))


def two_groups(grange) -> None:
    """A grange that carries `default` and `staging`: its mesh, and what it holds of the lead
    agent alice-web in each."""
    grange.mesh = {"default": mesh("djp3", [mesh_peer("100.64.0.6:7789", "alice", seen=1.0)]),
                   "staging": mesh("djp3", group="staging")}
    grange.gossip = {("default", "alice-web"): message("djp3", "alice-web", [("docs", "idle")]),
                     ("staging", "alice-web"): message("djp3", "alice-web", group="staging", key_serial=2)}


def test_reads_health_version_and_the_picture(grange):
    api = an_api(grange.port)
    assert api.health().body["grange"] == "djp3"
    assert api.version().body["commit"].startswith("bf6e87e")
    reply = api.agents()
    assert reply.status == 200 and not reply.stale
    assert reply.body["grange"] == "djp3" and reply.body["groups"] == [{"name": "default", "lead_agents": []}]


def test_long_poll_waits_on_an_equal_cursor_and_answers_a_change_at_once(grange):
    api = an_api(grange.port)
    cursor = api.agents().body["cursor"]
    start = time.monotonic()
    same = api.agents(after=cursor, wait=0.3)
    assert 0.25 <= time.monotonic() - start < 2.0          # held for the wait, then the same picture
    assert same.body["cursor"] == cursor
    grange.set_leads([lead("alice-web")])
    start = time.monotonic()
    changed = api.agents(after=cursor, wait=5)
    assert time.monotonic() - start < 1.0                   # the cursor differs: no waiting (R5.7)
    assert changed.body["cursor"] != cursor
    assert [la["lead_agent"] for la in changed.body["groups"][0]["lead_agents"]] == ["alice-web"]


def test_the_socket_outlasts_the_wait(grange):
    api = an_api(grange.port, timeout=0.2)
    cursor = api.agents().body["cursor"]
    assert api.agents(after=cursor, wait=0.5).status == 200  # 0.5 s held with a 0.2 s timeout


def test_mesh_is_none_until_the_grange_has_it(grange):
    api = an_api(grange.port)
    assert api.mesh() is None
    grange.mesh = mesh("djp3")
    assert api.mesh().body["grange"] == "djp3"
    assert grange.requests[-1] == ("GET", "/v1/mesh"), "no group named: a grange that carries one takes that one"


def test_the_mesh_is_asked_for_one_group_by_name(grange):
    """GET /v1/mesh is about one group, since a group is a mesh of its own (R5.19)."""
    api = an_api(grange.port)
    two_groups(grange)
    assert api.mesh("staging").body["group"] == "staging"
    assert grange.requests[-1] == ("GET", "/v1/mesh?group=staging")
    assert api.mesh("default").body["peers"][0]["id"] == "alice"
    assert api.mesh("nowhere") is None, "404: a group this grange does not carry is not known"
    with pytest.raises(ApiError) as refused:
        api.mesh()
    assert refused.value.status == 400, "it carries several, and none was named"
    with pytest.raises(ApiError) as refused:
        api.mesh("Not A Group\x07&group=default")
    assert refused.value.status == 400, "a name that breaks the rule for one"
    assert grange.requests[-1] == ("GET", "/v1/mesh?group=Not%20A%20Group%07%26group%3Ddefault"), \
        "the name goes as one value"


def test_the_tailnet_is_none_until_the_grange_has_it(grange):
    api = an_api(grange.port)
    assert api.tailnet() is None
    grange.tailnet = tailnet([device("grange-alice", "100.64.0.6")])
    assert api.tailnet().body["devices"][0]["address"] == "100.64.0.6:7789"


def test_a_ping_is_asked_of_the_grange_by_address(grange):
    api = an_api(grange.port)
    alice = "100.64.0.6:7789"
    assert api.ping(alice) is None, "a grange without the route: nothing to learn"
    grange.tailnet = tailnet([device("grange-alice", "100.64.0.6")])
    grange.pongs[alice] = pong(alice, 2.9, peer="alice")
    reply = api.ping(alice)
    assert reply.body["ok"] and reply.body["latency_ms"] == 2.9 and reply.body["peer"] == "alice"
    assert grange.requests[-1] == ("POST", "/v1/tailnet/ping?peer=100.64.0.6%3A7789"), "the address is one value"
    grange.pongs[alice] = no_pong(alice)
    reply = api.ping(alice)
    assert reply.status == 200 and reply.body["ok"] is False, "no pong is an answer, not an error"


def test_a_ping_there_is_nothing_to_learn_from_is_none(grange):
    """No such address yet (404), another ping still running (429), the daemon out of reach
    (502). None of them is the grange failing."""
    api = an_api(grange.port)
    grange.tailnet = tailnet([device("grange-alice", "100.64.0.6")])
    assert api.ping("100.64.0.99:7789") is None
    for status in (429, 502):
        grange.pongs["100.64.0.6:7789"] = status
        assert api.ping("100.64.0.6:7789") is None
    grange.pongs["100.64.0.6:7789"] = 500
    with pytest.raises(ApiError):
        api.ping("100.64.0.6:7789")
    with pytest.raises(ApiError) as e:
        api.ping("")
    assert e.value.status == 400


def test_the_socket_outlasts_the_grange_waiting_on_its_sidecar(grange):
    """A grange may read its sidecar for two seconds before it answers, and wait as long for a
    pong (R5.26, R5.27). That is not the grange being gone. The mesh and a gossip message are
    built from memory (R5.20, R5.36), and get no longer than any other answer."""
    seen = []
    api = an_api(grange.port, timeout=0.3)
    ask = api._ask

    def noting(method, path, timeout=None, **kw):
        seen.append((path.split("?")[0], timeout))
        return ask(method, path, timeout, **kw)
    api._ask = noting
    grange.tailnet = tailnet([device("grange-alice", "100.64.0.6")])
    api.health(), api.mesh("default"), api.gossip("alice-web"), api.tailnet(), api.ping("100.64.0.6:7789")
    assert seen == [("/health", None), ("/v1/mesh", None), ("/v1/mesh/gossip", None),
                    ("/v1/tailnet", pytest.approx(2.3)), ("/v1/tailnet/ping", pytest.approx(2.3))]


def test_a_stale_image_is_a_state_not_an_error(grange):
    grange.stale = STALE_BODY
    api = an_api(grange.port)
    for reply in (api.health(), api.agents(), api.version(), api.mesh(), api.mesh("default"), api.tailnet(),
                  api.ping("100.64.0.6:7789"), api.gossip("alice-web", "default")):
        assert reply.stale and reply.status == 503
        assert reply.body["tag_commit"].startswith("c0ffee")
        assert reply.body["fix"] == "make update"


def test_an_answer_says_when_the_grange_sent_it_by_the_granges_clock(grange):
    """A grange stamps each answer with the time of day, to the second. It is the one word of
    its clock, which is another computer's when the grange is."""
    api = an_api(grange.port)
    assert api.health().date is None, "an answer that is not stamped says nothing of it"
    grange.clock = lambda: 1798034400.7                  # 14:00:00.7 UTC on 2026-12-23
    assert api.health().date == api.agents().date == 1798034400.0
    grange.stale = STALE_BODY
    assert api.health().date == 1798034400.0, "the answer of a grange that is not running is stamped as well"


def test_what_is_no_date_is_no_word_of_a_clock():
    assert stamped("Wed, 23 Dec 2026 14:00:00 GMT") == 1798034400.0
    assert stamped("Wed, 23 Dec 2026 15:00:00 +0100") == 1798034400.0
    assert stamped("Wed, 23 Dec 2026 14:00:00 -0000") == 1798034400.0, "no zone given is taken as UTC"
    for header in (None, "", "yesterday", "0", "\x1b[2J", "99 Foo 2026 25:61:61 GMT"):
        assert stamped(header) is None, header


def test_nothing_listening_is_unreachable():
    api = an_api(closed_port(), timeout=0.5)
    with pytest.raises(Unreachable):
        api.health()
    with pytest.raises(Unreachable):
        api.agents(after=3, wait=1)


def test_the_grange_is_asked_at_the_address_it_was_given(grange):
    """By a host's name as well as by its address: the stand-in listens on 127.0.0.1, which is
    what localhost names. What could not be reached is named as an address is written."""
    assert an_api(grange.port, "localhost").health().body["grange"] == "djp3"
    assert (GrangeApi().host, GrangeApi().port) == ("127.0.0.1", 7788), "this computer's own, unless told"
    port = closed_port()
    for host, where in (("127.0.0.1", f"127.0.0.1:{port}"), ("::1", f"[::1]:{port}"), ("localhost", f"localhost:{port}")):
        with pytest.raises(Unreachable, match=re.escape(f"{where}/health: ")):
            an_api(port, host, timeout=0.5).health()


def test_a_grange_that_stops_is_unreachable(grange):
    api = an_api(grange.port, timeout=0.5)
    assert api.health().status == 200
    grange.close()
    with pytest.raises(Unreachable):
        api.health()


def test_anything_else_is_an_api_error(grange):
    api = an_api(grange.port)
    grange.error = 500
    with pytest.raises(ApiError) as e:
        api.health()
    assert e.value.status == 500
    grange.error = None
    with pytest.raises(ApiError) as e:
        api._get("/nowhere")
    assert e.value.status == 404 and "no route" in e.value.message


def test_it_only_reads(grange):
    api = an_api(grange.port)
    api.health(), api.version(), api.agents(), api.agents(after=1, wait=0), api.tailnet()
    api.mesh(), api.mesh("default"), api.gossip("alice-web"), api.gossip("alice-web", "default")
    assert grange.wrote() == []
    assert not hasattr(api, "statement") and not hasattr(api, "key"), "a lead agent's to put, and a super user's"


def test_its_one_post_asks_for_a_ping_and_nothing_else(grange):
    grange.tailnet = tailnet([device("grange-alice", "100.64.0.6")])
    an_api(grange.port).ping("100.64.0.6:7789")
    posts = [path for method, path in grange.requests if method != "GET"]
    assert posts == ["/v1/tailnet/ping?peer=100.64.0.6%3A7789"] and grange.wrote() == []


# ---- words from elsewhere ---------------------------------------------------------------------------
def words(value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from words(v)
    elif isinstance(value, list):
        for v in value:
            yield from words(v)
    elif isinstance(value, str):
        yield value


def test_no_text_of_any_answer_can_tell_the_terminal_to_do_anything(grange):
    """Whatever field it is in, one the viewer does not know included, and any field's name. The
    mesh is the example of agent-grange's requirements, and the tailnet an answer a grange's
    handler served (tests/answers)."""
    grange.mesh = spoiled(answer("mesh-1.2-example.json"))
    grange.tailnet = spoiled(answer("tailnet-with-pings.json"))
    grange.health, grange.version = spoiled(grange.health), spoiled(grange.version)
    grange.health.update({"new": "a field to come" + HOSTILE, "new" + HOSTILE: "another"})
    grange.set_leads([lead("alice-web", [("pr-7 docs", "busy")])])
    grange.picture = spoiled(grange.picture)
    api = an_api(grange.port)
    replies = [api.health(), api.version(), api.agents(), api.mesh(), api.tailnet()]
    grange.stale = spoiled(STALE_BODY)
    replies.append(api.health())
    for reply in replies:
        said = list(words(reply.body))
        assert len(said) > 5
        assert not [w for w in said if any(ch < " " or "\x7f" <= ch <= "\x9f" for ch in w)]


def test_what_a_ping_answers_is_made_safe_as_well(grange):
    grange.tailnet = tailnet([device("grange-alice", "100.64.0.6")])
    grange.pongs = {"100.64.0.6:7789": spoiled(pong("100.64.0.6:7789"))}
    said = list(words(an_api(grange.port).ping("100.64.0.6").body))
    assert said and not [w for w in said if "\x1b" in w or "\x07" in w]


def test_ids_made_to_look_like_anothers_stay_apart(grange):
    """A lead agent's id on the board; and in the mesh a grange's id, a lead agent's, and the
    names of the groups."""
    api = an_api(grange.port)
    grange.set_leads([lead("bob-docs"), lead("bob-docs\x07"), lead("bob-docs\x1b")])
    assert [la["lead_agent"] for la in api.agents().body["groups"][0]["lead_agents"]] == \
        ["bob-docs", r"bob-docs\x07", r"bob-docs\x1b"]
    grange.mesh = mesh("djp3", [mesh_peer("100.64.0.6:7789", "alice"), mesh_peer("100.64.0.7:7789", "alice\x07")],
                       [known("bob-docs"), known("bob-docs\x07")], groups=["default", "default\x07"])
    said = api.mesh().body
    assert [p["id"] for p in said["peers"]] == ["alice", r"alice\x07"]
    assert [la["lead_agent"] for la in said["lead_agents"]] == ["bob-docs", r"bob-docs\x07"]
    assert (said["group"], said["groups"]) == ("default", ["default", r"default\x07"])


def test_an_id_keeps_every_character_written_out_and_any_other_text_loses_what_a_terminal_would_obey():
    """Two ids that differ must still differ once they are safe to draw: with the BEL left out,
    "alice-web" and a BEL would be alice-web, and take its place. A backslash is doubled, or an
    id that has those four characters would be the same again."""
    said = cleaned({"grange": "djp3\x9b", "id": "bob\\x07", "lead_agent": "alice-web\x07",
                    "group": "default\x1b[2J", "groups": ["default\n", "staging"],
                    "board": [{"name": "default\x07"}, {"name": "default"}],       # two groups of a board
                    "lead_agents": [{"lead_agent": "bob-docs\u2028", "agents": [
                        {"github_account": "al\x1bice", "agent_name": "pr-7\x07 docs\nmore", "state": "bu\tsy"}]}],
                    "last_error": "group\x1b]0;owned\x07 'x'\nis not 'y'", "counter": 7, "leaving": False})
    assert said == {"grange": r"djp3\x9b", "id": r"bob\\x07", "lead_agent": r"alice-web\x07",
                    "group": r"default\x1b[2J", "groups": [r"default\x0a", "staging"],
                    "board": [{"name": r"default\x07"}, {"name": "default"}],
                    "lead_agents": [{"lead_agent": r"bob-docs\u2028", "agents": [
                        {"github_account": "alice", "agent_name": "pr-7 docs more", "state": "bu sy"}]}],
                    "last_error": "group]0;owned 'x' is not 'y'", "counter": 7, "leaving": False}


def test_a_field_cannot_pass_for_another_once_its_name_is_made_safe(grange):
    grange.set_leads([lead("alice-web") | {"lead_agent\x07": "bob-docs", "lead_\nagent": "bob-docs"}])
    alice = an_api(grange.port).agents().body["groups"][0]["lead_agents"][0]
    assert alice == lead("alice-web")


# ---- one lead agent's gossip message -----------------------------------------------------------------
def test_the_gossip_message_comes_back_as_text_that_says_all_of_it_and_is_safe_to_draw(grange):
    """It is shown and not read, so nothing in it is left out or replaced as `cleaned` would:
    what a terminal would obey is written as the escape JSON has for it. Read back, the text is
    the answer the grange gave."""
    grange.gossip = {"alice-web": message("djp3", "alice-web", [("fix \x1b[2J tests\u202e", "busy"), ("docs", "idle")],
                                          granges={"djp3": [1000, 5, False], "alice": [2000, 9, True]},
                                          digest={"bob-docs": [2, 40]})}
    api = an_api(grange.port)
    reply = api.gossip("alice-web")
    assert reply.status == 200 and isinstance(reply.body, str) and not reply.stale
    assert json.loads(reply.body) == grange.gossip["alice-web"]
    assert "\x1b" not in reply.body and "\u202e" not in reply.body
    assert '"agent_name": "fix \\u001b[2J tests\\u202e",' in reply.body
    rows = reply.body.splitlines()
    assert rows[:6] == ["{", ' "proto": 5,', ' "group": {', '  "name": "default",',
                        '  "group_superuser_public_key_hash": null,', '  "sending_grange": "djp3",']
    assert '   "alice": [2000, 9, true]' in rows, "an entry of the list of granges is one row"
    assert '   "bob-docs": [2, 40],' in rows, "and so is one of the digest of lead agents"
    assert grange.requests[-1] == ("GET", "/v1/mesh/gossip?lead_agent=alice-web")

    none = api.gossip("carol-api")                    # no key remembered for it: 200, the list of granges and
    said = json.loads(none.body)["group"]             # the digest whole, and neither a key entry nor a statement
    assert said["key_entries"] == [] and said["lead_agent_statements"] == []        # (R5.36)
    assert '"alice": [2000, 9, true]' in none.body and '"bob-docs": [2, 40]' in none.body


def test_the_gossip_message_is_asked_for_by_lead_agent_and_by_group(grange):
    """GET /v1/mesh/gossip is about one group, as GET /v1/mesh is (R5.19): the same id may be a
    lead agent of two."""
    api = an_api(grange.port)
    two_groups(grange)
    reply = api.gossip("alice-web", "staging")
    assert grange.requests[-1] == ("GET", "/v1/mesh/gossip?lead_agent=alice-web&group=staging")
    assert json.loads(reply.body)["group"]["name"] == "staging"
    assert json.loads(api.gossip("alice-web", "default").body)["group"]["name"] == "default"
    assert api.gossip("alice-web", "nowhere") is None, "404: a group this grange does not carry"
    with pytest.raises(ApiError) as refused:
        api.gossip("alice-web")
    assert refused.value.status == 400, "it carries several, and none was named"


def test_a_grange_without_the_gossip_route_answers_none_and_one_with_it_refuses_what_is_no_id(grange):
    api = an_api(grange.port)
    assert api.gossip("alice-web") is None, "404: a grange without the route"
    grange.gossip = {}
    with pytest.raises(ApiError) as refused:
        api.gossip("Not An Id\x07")
    assert refused.value.status == 400 and refused.value.message.startswith("lead_agent must be a lead agent id")
    assert grange.requests[-1] == ("GET", "/v1/mesh/gossip?lead_agent=Not%20An%20Id%07"), "the id goes as one value"
    grange.stale = STALE_BODY
    assert api.gossip("alice-web").stale, "503 while the image is out of date, like every route"


def test_a_removed_lead_agent_is_taken_out_of_the_digest_and_nobody_else():
    """`removed` is what /v1/mesh says: lead agent id -> the key serial of its removal. A digest
    entry goes when it is that removal's. One with another serial is of a key given since."""
    said = message("djp3", "alice-web", [("docs", "idle")],
                   digest={"bob-docs": [2, 0], "carol-api": [3, 0], "dave-ci": [1, 4], "erin-api": "not a pair"})
    assert without_removed(said, {"bob-docs": 2, "carol-api": 2, "erin-api": 1, "frank-ci": 1}) == 1
    assert sorted(said["group"]["lead_agent_digest"]) == ["alice-web", "carol-api", "dave-ci", "erin-api"]
    assert without_removed(said, {}) == 0 and without_removed(said, {"bob-docs": 2}) == 0, "nobody left to take out"
    for odd in (None, [], "text", {}, {"group": None}, {"group": {}}, {"group": {"lead_agent_digest": [["bob-docs", 2]]}}):
        assert without_removed(odd, {"bob-docs": 2}) == 0, "an answer in another shape is left as it is"


def test_the_gossip_message_is_written_out_without_those_whose_key_was_removed(grange):
    """What the agent-grange session said a grange of release 1.3.0 answers for bob-docs once his
    key is removed (tests/answers): the digest lists him with the removal's serial, his key
    entry has null for the key, and no statement is held."""
    grange.gossip = {"bob-docs": answer("gossip-1.3-key-removed.json")}
    api = an_api(grange.port)
    whole = api.gossip("bob-docs")
    assert whole.left_out == 0 and json.loads(whole.body) == grange.gossip["bob-docs"], "as it came, when not told"
    assert '     "public_key": null' in whole.body.splitlines(), "a removal: a key entry with no key"
    reply = api.gossip("bob-docs", removed={"bob-docs": 2})
    said = json.loads(reply.body)["group"]
    assert reply.left_out == 1 and said["lead_agent_digest"] == {"alice-web": [1, 15]}
    assert said["granges"] == grange.gossip["bob-docs"]["group"]["granges"], "and nothing else is touched"
    assert grange.requests[-1] == ("GET", "/v1/mesh/gossip?lead_agent=bob-docs"), "the grange is asked as before"
    grange.stale = STALE_BODY
    assert api.gossip("bob-docs", removed={"bob-docs": 2}).left_out == 0, "a 503 is no message to take anything out of"


def test_the_gossip_messages_of_the_requirements_come_back_whole(grange):
    """Example 8 of section 5.5 (tests/answers): a key entry and a statement as they are signed,
    their long strings cut short as the requirements cut them."""
    held = answer("gossip-1.2-statement-held.json")
    grange.gossip = {"alice-web": held, "bob-docs": answer("gossip-1.2-key-and-no-statement.json")}
    api = an_api(grange.port)
    text = api.gossip("alice-web").body
    assert json.loads(text) == held
    assert '     "expires_at": 1798034700000,' in text.splitlines(), "a number is as it was signed"
    assert '"sig": "tt0WaE8o2vlSRtfqDbCAM5rA…"' in text, "and a character that draws as itself is itself"
    bobs = json.loads(api.gossip("bob-docs").body)["group"]
    assert [k["signed"]["lead_agent"] for k in bobs["key_entries"]] == ["bob-docs"]
    assert bobs["lead_agent_statements"] == [], "his last statement has expired"


# ---- signed calls: a grange of agent-grange 1.3.0 answers no other -------------------------------------
def a_key(tmp_path, wall=time.time, **entry):
    """A read-only agent's key, open: what the viewer signs with once it was given one."""
    key = signing.Signer(str(a_folder(tmp_path, an_entry(**entry))), wall=wall, here=Store)
    assert key.open(PASSPHRASE).state == "ready"
    return key


def test_every_call_goes_signed_and_a_grange_that_checks_answers_each(grange, tmp_path):
    """The stand-in checks as a grange does (R5.46), over the request line as it arrived: the
    path with its query, and the method."""
    grange.signers = {"mira-reader": (1, PUBLIC)}
    grange.mesh, grange.gossip = mesh("me"), {"alice-web": message("me")}
    grange.tailnet = tailnet([device("grange-alice", "100.64.0.6")])
    api = an_api(grange.port, sign=a_key(tmp_path).headers)
    assert api.health().status == api.version().status == api.agents().status == 200
    assert api.agents(after=7, wait=0).status == 200
    assert api.mesh().status == api.mesh("default").status == api.tailnet().status == 200
    assert api.gossip("alice-web", "default").status == 200
    assert api.ping("100.64.0.6:7789").body["ok"]
    assert len(grange.signed) == len(grange.requests) == 9
    assert {call["Grange-Signer-Kind"] for call in grange.signed} == {"read_only_agent"}
    assert {call["Grange-Signer-Id"] for call in grange.signed} == {"mira-reader"}


def test_with_no_key_to_sign_with_no_call_is_made_whatever_it_would_ask(grange):
    """Every call is signed, or is not made: nothing goes to a grange unsigned. The grange was
    connected to, and showed the key it is held to, so what stands in the way is the key here."""
    grange.signers = {}
    for sign in (None, signing.Signer("").headers):       # nothing to sign with, and a signer with no key
        api = an_api(grange.port, sign=sign)
        for ask in (api.health, api.version, api.agents, api.mesh, api.tailnet, lambda: api.gossip("alice-web"),
                    lambda: api.ping("100.64.0.6:7789")):
            with pytest.raises(NotSent) as e:
                ask()
            assert e.value.kind == "unsigned" and not isinstance(e.value, (ApiError, OSError))
    assert grange.requests == [] and grange.signed == []


def test_a_call_whose_six_headers_do_not_arrive_is_turned_away_and_the_refusal_says_why(grange):
    """401 for a route the grange does not have as for one it has (R5.46): it is no "404, not
    known", and is not taken for one. The viewer sends no such call; one whose headers were
    lost on the way is answered so."""
    grange.signers = {}
    api = an_api(grange.port, sign=lambda method, target, body: {"Grange-Group": "default"})
    for ask in (api.health, api.version, api.agents, api.mesh, api.tailnet, lambda: api.gossip("alice-web"),
                lambda: api.ping("100.64.0.6:7789")):
        with pytest.raises(Refused) as e:
            ask()
        assert (e.value.status, e.value.reason) == (401, "call_not_signed") and "not signed" in e.value.message
    assert isinstance(e.value, ApiError) and grange.signed == []


@pytest.mark.parametrize("why, arrange, beside", [
    ("no_key_entry", lambda g: g.signers.clear(), {}),
    ("key_serial_mismatch", lambda g: g.signers.update({"mira-reader": (2, PUBLIC)}), {"key_serial_remembered": 2}),
    ("key_removed", lambda g: g.signers.update({"mira-reader": (2, None)}), {"key_serial_remembered": 2}),
    ("signature_invalid", lambda g: g.signers.update({"mira-reader": (1, OTHER)}), {}),
    ("group_not_carried", lambda g: setattr(g, "signs_for", "staging"), {}),
])
def test_a_refusal_comes_with_its_code_and_the_numbers_it_speaks_of(grange, tmp_path, why, arrange, beside):
    grange.signers = {"mira-reader": (1, PUBLIC)}
    api = an_api(grange.port, sign=a_key(tmp_path).headers)
    assert api.health().status == 200
    arrange(grange)
    with pytest.raises(Refused) as e:
        api.health()
    assert (e.value.status, e.value.reason) == (401, why)
    assert {name: e.value.said.get(name) for name in beside} == beside


@pytest.mark.parametrize("off, why", [(-300, "signed_too_long_ago"), (300, "signed_too_far_ahead")])
def test_a_call_signed_by_a_clock_that_is_off_is_turned_away_with_both_clocks(grange, tmp_path, off, why):
    grange.signers, grange.clock = {"mira-reader": (1, PUBLIC)}, lambda: 1798362000.0
    api = an_api(grange.port, sign=a_key(tmp_path, wall=lambda: 1798362000.0 + off).headers)
    with pytest.raises(Refused) as e:
        api.health()
    assert e.value.reason == why
    assert (e.value.said["signed_at"], e.value.said["grange_clock"]) == (1798362000000 + off * 1000, 1798362000000)
    within = an_api(grange.port, sign=a_key(tmp_path, wall=lambda: 1798362000.0 + off / 6).headers)
    assert within.health().status == 200, "50 seconds apart is within the 60 a grange allows"


def test_a_call_its_key_may_not_make_is_turned_away_with_403_and_its_code(grange, tmp_path):
    grange.signers = {"mira-reader": (1, PUBLIC)}
    grange.refuses = (403, {"error": "a read-only agent's key may not make this call",
                            "refusal_reason": "key_kind_not_allowed", "signer_kind": "read_only_agent",
                            "signer_kinds_allowed": ["lead_agent", "superuser"]})
    with pytest.raises(Refused) as e:
        an_api(grange.port, sign=a_key(tmp_path).headers).health()
    assert (e.value.status, e.value.reason) == (403, "key_kind_not_allowed")
    assert e.value.said["signer_kinds_allowed"] == ["lead_agent", "superuser"]


def test_a_401_that_gives_no_code_is_an_error_like_any_other_and_a_refusal_is_made_safe_to_draw(grange, tmp_path):
    grange.error = 401
    with pytest.raises(ApiError) as e:
        an_api(grange.port).health()
    assert not isinstance(e.value, Refused) and e.value.status == 401
    grange.error, grange.signers = None, {"mira-reader": (1, PUBLIC)}
    grange.refuses = (403, {"error": "no\x1b[2J\nway", "refusal_reason": "made\x07up", "group": "de\x1bfault"})
    with pytest.raises(Refused) as e:
        an_api(grange.port, sign=a_key(tmp_path).headers).health()
    assert "\x1b" not in e.value.message + e.value.reason + e.value.said["group"] and "\n" not in e.value.message


def test_a_refusal_of_any_length_with_numbers_of_any_size_is_cut_to_what_can_be_drawn(grange, tmp_path):
    """What answers on the port says what it likes. Its words and its code are kept to a length,
    and a number is one a grange could mean, or none: the window draws them, and takes one
    from another to say how far apart two clocks are."""
    grange.signers = {"mira-reader": (1, PUBLIC)}
    grange.refuses = (401, {"error": "no " * 3000, "refusal_reason": "signed_too_far_ahead" * 50,
                            "signed_at": int("9" * 401), "grange_clock": 1798362000000,
                            "key_serial_remembered": 2 ** 53, "a": 0, "b": -7, "c": True, "d": 1e300, "e": "12",
                            "f": 2 ** 53 - 1})
    with pytest.raises(Refused) as e:
        an_api(grange.port, sign=a_key(tmp_path).headers).health()
    no = e.value
    assert len(no.message) == 400 and no.message.endswith("no …")
    assert len(no.reason) == 64 and no.reason.startswith("signed_too_far_ahead") and no.reason.endswith("…")
    assert no.number("grange_clock") == 1798362000000 and no.number("f") == 2 ** 53 - 1
    assert [no.number(name) for name in ("signed_at", "key_serial_remembered", "a", "b", "c", "d", "e", "g")] == [None] * 8


def test_what_an_answer_that_is_no_200_says_of_itself_is_kept_to_a_length_whatever_it_is(grange, tmp_path):
    grange.signers = {"mira-reader": (1, PUBLIC)}
    grange.refuses = (500, {"error": "it broke " * 1000})
    with pytest.raises(ApiError) as e:
        an_api(grange.port, sign=a_key(tmp_path).headers).health()
    assert e.value.status == 500 and len(e.value.message) == 400 and e.value.message.endswith("…")
    assert cut("as it is", 400) == "as it is" and cut("abcdef", 4) == "abc…"
