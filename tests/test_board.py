# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""board.Watch: GET /v1/agents is the whole board every time, so what changed is worked out by
comparing one board with the next. A board here is one group's: lead agent id -> its agents."""
from __future__ import annotations

import pytest

from board import Watch
from model import Agent


def board(**leads) -> dict:
    """lead agent id -> its agents, from "name:state" words."""
    return {lead: [Agent(*word.split(":")) for word in words] for lead, words in leads.items()}


def told(watch: Watch, now: float = 0.0) -> list:
    return [(c.lead, c.kind, c.name, c.before, c.after) for c in watch.news(now)]


def test_the_first_board_is_where_it_starts_not_news():
    watch = Watch()
    assert watch.since is None and watch.news(0.0) == [] and watch.board() == {}
    watch.take(board(alice=["docs:busy", "lint:idle"]), now=10.0)
    assert watch.news(12.0) == [] and watch.since == 10.0
    assert watch.board() == {"alice": [Agent("docs", "busy"), Agent("lint", "idle")]}


def test_an_agent_that_starts_ends_or_changes_state_is_one_change_each():
    watch = Watch()
    watch.take(board(alice=["docs:busy", "lint:idle"], bob=["ci:busy"]), now=0.0)
    watch.take(board(alice=["docs:waiting", "tests:busy"], bob=["ci:busy"]), now=5.0)
    assert told(watch) == [("alice", "state", "docs", "busy", "waiting"),
                           ("alice", "started", "tests", "", "busy"),
                           ("alice", "ended", "lint", "idle", "")]
    assert [c.age for c in watch.news(8.0)] == [3.0, 3.0, 3.0], "an age, as of when it is asked"
    watch.take(board(alice=["docs:waiting", "tests:busy"], bob=["ci:busy"]), now=9.0)
    assert len(watch.news(9.0)) == 3, "the same board again is no news"


def test_a_lead_agent_that_comes_or_goes_is_one_change_with_its_agents():
    """Not one "ended" for each agent it had: they did not end, its statement stopped standing."""
    watch = Watch()
    watch.take(board(alice=["a:busy", "b:idle", "c:busy"]), now=0.0)
    watch.take(board(), now=4.0, why={"alice": "its statement expired"})
    watch.take(board(alice=["a:busy"], carol=["x:idle", "y:idle"]), now=9.0, why={"alice": "it signed again"})
    news = watch.news(9.0)
    assert [(c.lead, c.kind, c.agents, c.note, c.name) for c in news] == [
        ("alice", "off", 3, "its statement expired", ""), ("alice", "on", 1, "it signed again", ""),
        ("carol", "on", 2, "", "")]
    assert [c.age for c in news] == [5.0, 0.0, 0.0], "oldest first"


def test_a_lead_agent_that_lists_nobody_is_still_on_the_board():
    watch = Watch()
    watch.take(board(alice=[]), now=0.0)
    watch.take(board(alice=["a:busy"]), now=1.0)
    watch.take(board(alice=[]), now=2.0)
    assert told(watch) == [("alice", "started", "a", "", "busy"), ("alice", "ended", "a", "busy", "")]
    assert watch.board() == {"alice": []}


# ---- two sessions under one name are told apart by what they are doing -----------------------------
def after(before: list, now: list) -> list:
    """What is told when one lead agent's statement goes from `before` to `now`."""
    watch = Watch()
    watch.take(board(alice=before), now=0.0)
    watch.take(board(alice=now), now=1.0)
    return [(c.kind, c.name, c.before, c.after) for c in watch.news(1.0)]


def test_two_sessions_under_one_name_are_still_two():
    assert after(["task:busy", "task:idle"], ["task:busy"]) == [("ended", "task", "idle", "")]
    assert after(["task:busy"], ["task:waiting", "task:busy"]) == [("started", "task", "", "waiting")], \
        "the busy one is the one that was busy: the other is new"


def test_the_first_of_two_under_one_name_ending_is_that_one_ending():
    """Paired by where they stood in the list, the idle one took the busy one's place: it read
    "busy → idle" and "ended · was idle". One thing happened."""
    assert after(["task:busy", "task:idle"], ["task:idle"]) == [("ended", "task", "busy", "")]


def test_the_order_a_lead_agent_lists_its_agents_in_is_not_news():
    assert after(["task:busy", "task:idle"], ["task:idle", "task:busy"]) == []
    assert after(["a:busy", "b:idle", "c:waiting"], ["c:waiting", "a:busy", "b:idle"]) == []
    assert after(["task:busy", "x:idle", "task:idle"], ["task:idle", "task:busy", "x:busy"]) == [
        ("state", "x", "idle", "busy")], "and what did change beside a reorder is still told"


def test_what_is_left_over_under_a_name_is_what_changed():
    assert after(["task:busy", "task:idle"], ["task:waiting", "task:idle"]) == [("state", "task", "busy", "waiting")]
    assert after(["task:busy", "task:idle"], ["task:waiting", "task:waiting"]) == [
        ("state", "task", "busy", "waiting"), ("state", "task", "idle", "waiting")]
    assert after(["task:busy", "task:busy", "task:idle"], ["task:busy", "task:waiting"]) == [
        ("state", "task", "busy", "waiting"), ("ended", "task", "idle", "")], "one stayed, one changed, one ended"
    assert after(["task:idle"], ["task:busy", "task:busy", "task:idle"]) == [
        ("started", "task", "", "busy"), ("started", "task", "", "busy")]
    assert after(["task:busy", "task:idle"], []) == [("ended", "task", "busy", ""), ("ended", "task", "idle", "")]


def test_while_the_board_refills_nobody_comes_or_goes():
    watch = Watch()
    watch.take(board(alice=["a:busy"], bob=["b:busy"]), now=0.0)
    watch.forget()                                       # the grange restarted: the board starts over
    assert watch.board() == {}
    watch.take(board(), now=20.0, quiet=True)
    watch.take(board(alice=["a:busy"]), now=21.0, quiet=True)
    watch.take(board(alice=["a:busy"], bob=["b:busy"], dave=["d:idle"]), now=22.0, quiet=True)
    assert watch.news(22.0) == [], "bob did not leave and come back, and dave, new here, is where his starts"
    watch.take(board(alice=["a:busy"], bob=["b:busy"], dave=["d:idle"], erin=["e:busy"]), now=30.0)
    assert [(c.lead, c.kind, c.agents) for c in watch.news(30.0)] == [("erin", "on", 1)], "from there on it is news"
    assert watch.since == 0.0, "and it has been watching since the first board"


def test_a_lead_agent_whose_statement_is_back_with_the_refill_neither_went_nor_came():
    """The refill is quiet for a few seconds, and the first repair brings every statement the
    other grange has (R5.31). What each lead agent said before the restart is still known, so
    there is nothing to tell."""
    watch = Watch()
    watch.take(board(alice=["a:busy"], bob=["b:busy"]), now=0.0)
    watch.forget()
    watch.take(board(alice=["a:busy"]), now=20.0, quiet=True)
    watch.take(board(alice=["a:busy"], bob=["b:busy"]), now=21.0, quiet=True)
    watch.take(board(alice=["a:busy"], bob=["b:busy"]), now=45.0)        # long after the quiet
    assert watch.news(45.0) == []


def test_a_lead_agent_that_is_not_back_once_the_board_has_refilled_went_off_it():
    """Its statement expired while this grange was down, or no grange it has reached holds it."""
    watch = Watch()
    watch.take(board(alice=["a:busy"], bob=["b:busy", "c:idle"]), now=0.0)
    watch.forget()
    watch.take(board(alice=["a:busy"]), now=20.0, quiet=True)
    assert watch.news(20.0) == [], "not yet: the board is still refilling"
    watch.take(board(alice=["a:busy"]), now=26.0)
    assert [(c.lead, c.kind, c.agents) for c in watch.news(26.0)] == [("bob", "off", 2)]
    watch.take(board(alice=["a:busy"], bob=["b:busy"]), now=40.0, why={"bob": "it signed again"})
    assert [(c.lead, c.kind, c.agents, c.note) for c in watch.news(40.0)][1:] == [("bob", "on", 1, "it signed again")]


def test_what_really_changed_while_this_grange_was_down_is_told_when_it_is_heard_again():
    watch = Watch()
    watch.take(board(alice=["a:busy", "b:idle"]), now=0.0)
    watch.take(board(alice=["a:idle", "b:idle"]), now=1.0)
    watch.forget()
    watch.take(board(alice=["a:idle"]), now=20.0, quiet=True)            # b ended while it was down
    assert told(watch) == [("alice", "state", "a", "busy", "idle"), ("alice", "ended", "b", "idle", "")]
    assert [c.age for c in watch.news(20.0)] == [19.0, 0.0], "what already happened is still what happened"


# ---- coming onto the board, and going off it --------------------------------------------------------
def test_a_lead_agent_that_comes_onto_the_board_is_told_at_once_with_its_agents():
    watch = Watch()
    watch.take(board(alice=["a:busy"]), now=0.0)
    watch.take(board(alice=["a:busy"], carol=["x:idle", "y:idle"]), now=5.0, why={"carol": "its first statement"})
    assert [(c.lead, c.kind, c.agents, c.note, c.age) for c in watch.news(5.0)] == [
        ("carol", "on", 2, "its first statement", 0.0)], "one line, with her agents, and how she came"
    watch.take(board(alice=["a:busy"]), now=20.0, why={"carol": "its key was replaced"})
    watch.take(board(alice=["a:busy"], carol=["x:idle"]), now=41.0)
    assert [(c.kind, c.agents, c.note) for c in watch.news(41.0)][1:] == [("off", 2, "its key was replaced"),
                                                                          ("on", 1, "")]


def test_a_statement_signed_again_with_the_same_agents_is_no_news():
    """That is how a lead agent stays on the board (R4.20): every few minutes, the same list."""
    watch = Watch()
    watch.take(board(alice=["a:busy", "b:idle"]), now=0.0)
    for at in (100.0, 200.0, 300.0):
        watch.take(board(alice=["a:busy", "b:idle"]), now=at)
    assert watch.news(300.0) == []


def test_why_a_lead_agent_went_can_be_said_after_it_was_told_to_have_gone():
    """A board says that a statement is gone, and not why. Where the source learns why a moment
    later, it says so of the going it told last, and of nothing else."""
    watch = Watch()
    watch.take(board(alice=["docs:busy"], bob=["ci:busy"], carol=["api:idle"]), now=0.0)
    watch.take(board(carol=["api:idle"]), now=5.0, why={"alice": "its key was replaced", "bob": "its key was replaced"})
    watch.explain("bob", "its key was removed")
    assert [(c.lead, c.kind, c.note) for c in watch.news(6.0)] == [("alice", "off", "its key was replaced"),
                                                                   ("bob", "off", "its key was removed")]
    assert [c.age for c in watch.news(6.0)] == [1.0, 1.0], "when it went is when it went"
    watch.explain("carol", "its key was removed")                  # it is on the board: nothing went
    watch.explain("dave", "its key was removed")                   # nothing was ever told of it
    watch.take(board(alice=["docs:busy"], carol=["api:busy"]), now=8.0)
    watch.explain("alice", "its key was removed")                  # it has come back since: that going is past
    assert [(c.lead, c.kind, c.note) for c in watch.news(9.0)] == [
        ("alice", "off", "its key was replaced"), ("bob", "off", "its key was removed"),
        ("alice", "on", ""), ("carol", "state", "")]


def test_only_the_newest_changes_are_kept():
    watch = Watch(kept=3)
    watch.take(board(alice=["a:s0"]), now=0.0)
    for i in range(1, 8):
        watch.take(board(alice=[f"a:s{i}"]), now=float(i))
    assert [c.after for c in watch.news(7.0)] == ["s5", "s6", "s7"]


def test_what_it_hands_out_is_a_copy():
    watch = Watch()
    given = board(alice=["a:busy"])
    watch.take(given, now=0.0)
    given["alice"].append(Agent("b", "busy"))
    watch.board()["alice"].clear()
    assert watch.board() == {"alice": [Agent("a", "busy")]}
    with pytest.raises(Exception):
        watch.board()["alice"][0].state = "idle"         # an Agent is not changed after it is reported
