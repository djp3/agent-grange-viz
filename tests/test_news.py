# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""The lead agents under the diagnosis: what the pane draws from a Snapshot, the lead agents
first and then what their statements said, and what it does not draw while the grange refuses
everything."""
from __future__ import annotations

import pytest
from rich.cells import cell_len

import news
from demo import DemoSource
from model import Agent, Change, Lead
from standins import healthy, not_running, today, turned_away
from theme import GOOD, MUTED, WAITING, WARN


def lead(name: str, *agents: str, left: float = 200.0, term: float = 300.0) -> Lead:
    """A lead agent whose statement stands, from "name:state" words."""
    listed = [Agent(*word.split(":")) for word in agents]
    return Lead(name, 1, 4, left=left, term=term, count=len(listed), agents=listed)


def keyed(name: str) -> Lead:
    """A lead agent with a key and no statement held."""
    return Lead(name, 1, 0)


def snap_with(changes=(), leads=(), watched=90.0):
    snap = today([healthy("alice"), healthy("bob")])
    snap.news, snap.leads, snap.watched = list(changes), list(leads), watched
    return snap


def plain(lines) -> list:
    return [t.plain for t in lines]


def words(lines) -> list:
    return [" ".join(t.plain.split()) for t in lines]


LEADS = [lead("alice-web", "pr-7 docs:busy", "pr-11 tests:idle", "pr-12 ci:waiting"),
         lead("bob-docs", "pr-3 typo:idle", left=95.0),
         keyed("carol-api")]
CHANGES = [Change(70.0, "bob-docs", "on", agents=2),
           Change(50.0, "alice-web", "started", name="pr-11 tests", after="busy"),
           Change(31.0, "alice-web", "ended", name="pr-8 lint", before="idle"),
           Change(9.0, "alice-web", "state", name="pr-7 docs", before="busy", after="waiting"),
           Change(4.0, "carol-api", "off", agents=2, note="its statement expired")]


# ---- the lead agents, one to a row --------------------------------------------------------------------
def test_the_title_says_the_group_and_how_many_are_on_the_board():
    head = plain(news.draw(snap_with(leads=LEADS), "alice-web", 120, 8))[0]
    assert head == "lead agents  default · 2 of 3 on the board · ↑ ↓ picks one · enter shows its gossip"


def test_each_lead_agent_is_a_row_with_its_bar_its_count_and_its_agents_those_waiting_first():
    lines = words(news.draw(snap_with(leads=LEADS), "alice-web", 120, 8))
    assert lines[1:4] == ["▸ ● alice-web ━━━─────── 3 agents ◐ pr-12 ci ● pr-7 docs ○ pr-11 tests",
                          "◐ bob-docs ━━━━━━━─── 1 agent ○ pr-3 typo",
                          "○ carol-api no statement held"]


def test_the_rows_line_up_whatever_the_ids_and_the_counts():
    lines = plain(news.draw(snap_with(leads=LEADS), None, 120, 8))[1:4]
    assert len({line.index("━") for line in lines[:2]}) == 1, "the bars begin in one column"
    assert lines[0].index("◐ pr-12") == lines[1].index("○ pr-3"), "and so do the agents"
    assert all(line.startswith("  ") for line in lines), "nobody is picked: no row has the mark"


def test_the_bar_is_how_much_of_the_statements_time_is_used():
    assert news.used(lead("a", left=300.0)) == 0.0 and news.used(lead("a", left=0.0)) == 1.0
    assert news.used(lead("a", left=75.0)) == 0.75
    assert news.used(keyed("a")) is None and news.used(Lead("a", 1, 1, left=10.0, term=None, count=0, agents=[])) is None
    assert news.used(lead("a", left=400.0)) == 0.0, "more left than it was measured against is none used, not less"
    for left, bar in ((300.0, "──────────"), (200.0, "━━━───────"), (30.0, "━━━━━━━━━─"), (0.0, "━━━━━━━━━━")):
        assert bar in news.row(lead("a", "x:busy", left=left), False, 1, 80).plain


def test_a_statement_past_half_its_time_is_marked_as_not_signed_again():
    """A lead agent that is running signs again at about a third of the time (R4.20)."""
    assert news.stands(lead("a", left=151.0)) == ("●", GOOD)
    assert news.stands(lead("a", left=150.0)) == ("◐", WARN)
    assert news.stands(keyed("a")) == ("○", MUTED)
    assert news.stands(Lead("a", 1, 1, left=5.0, term=None, count=1)) == ("●", GOOD), "with nothing to measure against"


def test_a_statement_first_seen_past_its_time_is_not_drawn_as_fresh():
    """The grange's clock is a little behind this Mac's, and a lead agent that has stopped is
    first seen after its statement's time: none is left, and there is no term to measure it
    against. All of its time is used."""
    late = Lead("bob-docs", 1, 1, left=0.0, term=0.0, count=1, agents=[Agent("pr-3 typo", "idle")])
    assert news.used(late) == 1.0 and news.stands(late) == ("◐", WARN)
    assert news.used(Lead("a", 1, 1, left=0.0, term=None, count=0, agents=[])) == 1.0
    assert " ".join(news.row(late, False, 8, 80).plain.split()) == "◐ bob-docs ━━━━━━━━━━ 1 agent ○ pr-3 typo"


def test_a_lead_agent_that_lists_nobody_is_still_on_the_board():
    line = words(news.draw(snap_with(leads=[lead("alice-web")]), None, 100, 4))[1]
    assert line == "● alice-web ━━━─────── 0 agents"


def test_no_lead_agent_at_all_says_so():
    """Which keys a grange remembers is GET /v1/mesh's to say: with it, none is remembered; without
    it, all that is known is that the board lists nobody."""
    snap = snap_with()
    snap.has_mesh = True
    lines = plain(news.draw(snap, None, 120, 6))
    assert lines == ["lead agents  default · none known: no statement is held, and no key is remembered",
                     "  no statement has changed in the 1m30 this viewer has been watching"]
    assert plain(news.draw(snap_with(), None, 120, 6))[0] == "lead agents  default · none on the board: no statement is held"


def test_a_board_that_lists_no_group_is_not_known_rather_than_empty():
    """A grange older than agent-grange 1.2.0: its board is not by group, so none of it is read.
    That nobody was read is not that nobody is there."""
    older = snap_with()
    older.me.group, older.me.groups = "", ()
    assert plain(news.draw(older, None, 120, 6)) == ["lead agents  not known: your grange's board lists no group"]
    assert news.unknown(older) == news.NO_BOARD and news.unknown(snap_with()) is None


def test_more_lead_agents_than_rows_keeps_the_one_picked_in_view_and_counts_the_rest():
    leads = [lead(f"team-{i:02d}", "x:busy") for i in range(12)]
    lines = plain(news.draw(snap_with(leads=leads), "team-07", 100, 6))
    assert len(lines) == 6 and lines[-1] == "    +8 more lead agents"
    assert any(line.startswith("▸ ● team-07") for line in lines), lines
    first = plain(news.draw(snap_with(leads=leads), "team-00", 100, 6))
    assert first[1].startswith("▸ ● team-00") and first[-1] == "    +8 more lead agents"
    assert plain(news.draw(snap_with(leads=leads), "team-11", 100, 6))[4].startswith("▸ ● team-11")
    roomy = plain(news.draw(snap_with(leads=leads), "team-07", 100, 14))
    assert len(roomy) == 14 and "more lead agent" not in "".join(roomy), "all twelve when there is room"
    assert roomy[-1].startswith("  no statement has changed")


def test_with_news_to_show_the_lead_agents_take_half_the_pane_at_most():
    leads = [lead(f"team-{i:02d}", "x:busy") for i in range(12)]
    lines = plain(news.draw(snap_with(CHANGES, leads), "team-03", 100, 9))
    assert len(lines) == 9
    rows = [line for line in lines[1:] if "team-" in line and "━" in line]
    assert len(rows) == 3 and lines[4] == "    +9 more lead agents" and "carol-api" in lines[5]


# ---- what the statements said ------------------------------------------------------------------------
def test_the_news_is_newest_first_in_words():
    lines = words(news.draw(snap_with(CHANGES), None, 100, 10))
    assert lines[1:] == [
        "4s carol-api ✕ 2 agents went off the board · its statement expired",
        "9s alice-web ◐ pr-7 docs busy → waiting for its human",
        "31s alice-web − pr-8 lint ended · was idle",
        "50s alice-web + pr-11 tests started · busy",
        "1m bob-docs + 2 agents came onto the board"]


def test_nothing_is_yellow_because_nothing_says_which_agents_are_yours():
    """Yellow means one thing in this app: yours to act on, on this Mac. No grange says whose
    a lead agent is, so no agent is known to be yours."""
    lines = news.draw(snap_with(CHANGES, LEADS), "alice-web", 120, 12)
    assert not any(WAITING in str(span.style) for t in lines for span in t.spans)


def test_no_news_says_for_how_long_it_has_been_watching():
    assert plain(news.draw(snap_with(leads=LEADS[:1], watched=12.0), None, 120, 6))[2] == \
        "  no statement has changed in the 12s this viewer has been watching"
    assert plain(news.draw(snap_with(leads=LEADS[:1], watched=None), None, 120, 6))[2] == \
        "  no statement has changed yet"


def test_a_state_that_is_not_one_of_agent_farms_words_is_passed_on_as_it_came():
    """The grange passes any word on (R4.1): the pane does too, with no mark of its own."""
    change = Change(3.0, "alice-web", "state", name="pr-7 docs", before="busy", after="compacting")
    lines = words(news.draw(snap_with([change], [lead("alice-web", "pr-7 docs:compacting")]), None, 100, 4))
    assert lines[1] == "● alice-web ━━━─────── 1 agent · pr-7 docs (compacting)", "the word, since no mark says it"
    assert lines[2] == "3s alice-web · pr-7 docs busy → compacting"


@pytest.mark.parametrize("w, h", [(40, 3), (72, 4), (98, 6), (148, 9), (228, 23), (300, 40)])
def test_it_fits_the_pane_it_is_given(w, h):
    snap = DemoSource(start=165.0).snapshot()
    for picked in (None, snap.leads[0].name, snap.leads[-1].name):
        lines = news.draw(snap, picked, w, h)
        assert 1 <= len(lines) <= h and all(t.cell_len <= w for t in lines), (picked, [t.cell_len for t in lines])
    for made in (snap_with(CHANGES, LEADS), snap_with(), snap_with(CHANGES)):
        lines = news.draw(made, "alice-web", w, h)
        assert 1 <= len(lines) <= h and all(t.cell_len <= w for t in lines)


def test_a_wide_pane_holds_two_and_three_columns_of_news_read_downward():
    changes = [Change(float(60 - i), "alice-web", "started", name=f"pr-{i:02d} task", after="busy") for i in range(12)]
    one, two, three = (news.draw(snap_with(changes), None, w, 5) for w in (100, 150, 230))
    assert len(one) == len(two) == len(three) == 5
    first = [f"pr-{i:02d} task" for i in range(11, -1, -1)]                # newest first
    assert all(first[i] in one[1 + i].plain for i in range(4))
    assert all(first[i] in two[1 + i].plain and first[4 + i] in two[1 + i].plain for i in range(4))
    assert all(first[8 + i] in three[1 + i].plain for i in range(4))


# ---- a lead agent's agents: the roll call ---------------------------------------------------------------
def roll_call(agents, w=100) -> str:
    return news.row(Lead("alice-web", 1, 1, left=300.0, term=300.0, count=len(agents), agents=list(agents)),
                    False, 9, w).plain


HEAD = "  ● alice-web ──────────  "                      # what stands before the count


def test_the_roll_call_says_a_state_in_words_only_where_no_mark_says_it():
    head = roll_call([Agent("pr-7 docs", "busy"), Agent("pr-9 lint", "compacting"), Agent("pr-11 tests", "idle"),
                      Agent("pr-12 ci", "waiting")], w=120)
    assert head == HEAD + "4 agents   ◐ pr-12 ci  ● pr-7 docs  ○ pr-11 tests  · pr-9 lint (compacting)"


def test_the_state_in_words_counts_toward_what_fits():
    """Two agents whose names would both fit, were the word not there."""
    agents = [Agent("pr-7 docs", "compacting"), Agent("pr-9 lint", "compacting")]
    whole = HEAD + "2 agents   · pr-7 docs (compacting)  · pr-9 lint (compacting)"
    assert roll_call(agents, w=cell_len(whole)) == whole
    short = roll_call(agents, w=cell_len(whole) - 1)
    assert short == HEAD + "2 agents   · pr-7 docs (compacting)  +1 more"


@pytest.mark.parametrize("w", [70, 80, 100, 137, 180])
def test_wide_names_in_the_roll_call_leave_the_count_in_view(w):
    """A name in Japanese takes twice the cells it has characters. Counted in characters, too
    many were let onto the line, and what ran off its end was the count of the rest."""
    head = roll_call([Agent(f"{WIDE * 3} {i}", "busy") for i in range(6)], w=w)
    shown = head.count("●") - 1                          # the lead agent's own mark is one
    assert cell_len(head) <= w and 1 <= shown < 6, head
    assert head.endswith(f"+{6 - shown} more"), "every agent is on the line or in the count"


def test_a_first_name_too_long_for_the_line_is_cut_not_left_out():
    """Left out, the line read '2 agents  +2 more' and named nobody."""
    head = roll_call([Agent("x" * 150, "busy"), Agent("pr-2 short", "idle")])
    assert head.startswith(HEAD + "2 agents   ● xxxx") and head.endswith("x…  +1 more") and cell_len(head) <= 100
    alone = roll_call([Agent(WIDE * 20, "waiting")])
    assert alone.startswith(HEAD + f"1 agent    ◐ {WIDE}") and alone.endswith("…") and cell_len(alone) <= 100
    assert all(ch in WIDE + "…" for ch in alone.split("◐ ")[1]), "and no wide character is cut through"


def test_only_the_first_is_ever_cut_and_a_line_with_no_room_for_it_counts_everyone():
    head = roll_call([Agent("pr-1 short", "busy"), Agent("x" * 150, "busy"), Agent("pr-3 short", "idle")])
    assert head == HEAD + "3 agents   ● pr-1 short  +2 more"
    assert roll_call([Agent("pr-1 short", "busy"), Agent("pr-2 short", "busy")], w=42) == HEAD + "2 agents   +2 more"


def test_a_long_name_is_cut_and_a_long_lead_agent_id_too():
    change = Change(3.0, "the-lightsail-test-lead-agent", "started", name="x" * 60, after="busy")
    line = plain(news.draw(snap_with([change]), None, 100, 4))[1]
    assert "the-lightsail-t…" in line and "x" * 39 + "…" in line and "x" * 40 not in line
    assert line.rstrip().endswith("started · busy")
    row = plain(news.draw(snap_with(leads=[lead("the-lightsail-test-lead-agent", "a:busy")]), None, 100, 4))[1]
    assert "the-lightsail-t…" in row and "lead-agent" not in row


# ---- widths are terminal cells, not characters -------------------------------------------------------
WIDE = "修正テスト"                                    # five characters, ten cells


def test_a_name_in_wide_characters_is_cut_so_that_what_happened_stays_on_its_row():
    """Forty characters of Japanese are eighty cells. Counted as forty they were not cut, the
    row ran past the pane, and what was trimmed off was what happened."""
    change = Change(3.0, "alice-web", "state", name=WIDE * 8, before="busy", after="waiting")
    line = news.draw(snap_with([change]), None, 100, 4)[1].plain
    assert cell_len(line) <= 100 and line.rstrip().endswith("busy → waiting for its human")
    assert WIDE * 4 not in line and "…" in line, "the name gave way, to the forty cells a name may have"


def test_rows_with_wide_and_plain_names_line_up():
    changes = [Change(9.0, "alice-web", "started", name=WIDE, after="busy"),
               Change(6.0, "bob-docs", "started", name="pr-7 docs 🐓", after="busy"),
               Change(3.0, "carol", "started", name="pr-8 plain text", after="busy")]
    lines = [t.plain for t in news.draw(snap_with(changes), None, 100, 6)[1:]]
    assert len({cell_len(line[:line.index("started")]) for line in lines}) == 1, lines
    assert len({cell_len(line[:line.index("+ ")]) for line in lines}) == 1, "the lead agent's id is a field too"


def test_a_wide_character_is_never_cut_through():
    for width in range(1, 12):
        cut = news._cut(WIDE, width)
        assert cell_len(cut) <= width and all(ch in WIDE + "…" for ch in cut), (width, cut)
        assert cut == WIDE or cut.endswith("…")
    assert news._cut(WIDE, 10) == WIDE and news._cut(WIDE, 9) == "修正テス…" and news._cut(WIDE, 4) == "修…"
    assert news._field("ab", 4) == "ab   " and cell_len(news._field(WIDE, 6)) == 7


def test_a_lead_agents_id_is_drawn_as_one_line_with_no_control_character():
    """A grange holds every id to its rule (R5.28), and an agent's name is cleaned where it
    comes in (live.py). The pane cleans the id itself all the same: it draws what the Snapshot
    holds, whoever made it."""
    hostile = "ali\x1b[31m\nce"
    lines = news.draw(snap_with([Change(3.0, hostile, "started", name="pr-7 docs", after="busy")], [lead(hostile)]),
                      None, 100, 4)
    assert len(lines) == 3 and all("\x1b" not in t.plain and "\n" not in t.plain for t in lines)
    assert words(lines)[1:] == ["● ali[31m ce ━━━─────── 0 agents", "3s ali[31m ce + pr-7 docs started · busy"]


# ---- where there is no board to draw from ---------------------------------------------------------------
def test_while_the_grange_refuses_everything_no_agent_is_drawn():
    """Its image is out of date: nothing keeps up what it said before. Even from a source that
    handed the lead agents on anyway, the pane says only that it is not known."""
    snap = not_running([healthy("alice")])
    snap.news, snap.leads, snap.watched = list(CHANGES), list(LEADS), 90.0
    assert plain(news.draw(snap, "alice-web", 120, 8)) == ["lead agents  not known: your grange is not running"]


def test_before_the_grange_has_ever_answered_nothing_is_said_of_what_it_holds():
    """Started while the grange is down, the viewer still has the tailnet's devices as
    columns. With no board ever read, 'none known' and 'no statement has changed' would both
    be claims about a grange that has said nothing."""
    snap = today([healthy("alice")], reachable=False, ever_reached=False, unreachable_for=4.0)
    assert plain(news.draw(snap, None, 120, 8)) == ["lead agents  not known: your grange has not answered yet"]
    assert news.draw(snap, None, 30, 8)[0].cell_len <= 30


def test_a_grange_that_answered_and_then_went_quiet_keeps_its_last_picture():
    """Not reachable now is another thing than never reached: the last picture is still drawn."""
    snap = snap_with(CHANGES, LEADS)
    snap.reachable, snap.unreachable_for = False, 6.0
    lines = plain(news.draw(snap, "alice-web", 120, 10))
    assert lines[1].startswith("▸ ● alice-web") and "went off the board · its statement expired" in lines[4]


def test_the_tip_says_what_the_marks_mean():
    tip = news.tip().plain
    assert all(mark in tip for mark in "+−◐●○✕") and "made up" not in tip
    assert "signs again at about a third" in tip
    assert "made up" in news.tip(demo=True).plain


def test_a_grange_that_only_ever_turned_the_viewer_away_is_not_one_that_never_answered():
    assert news.unknown(turned_away()) == "not known: your grange turns the viewer's calls away"
    assert news.unknown(turned_away(ever=True)) != news.TURNED_AWAY, "a board was read before: it is still shown"
