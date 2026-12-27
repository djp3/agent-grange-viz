# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""The agents' strip under the grid: a cell for every lead agent with how many agents it lists
and what state they are in, a cell for all of them, and what it says where nothing is known."""
from __future__ import annotations

from rich.cells import cell_len

import agentrow
from demo import DemoSource
from model import Agent, Lead
from standins import healthy, not_running, today
from theme import GOOD, MUTED, RAISED, WARN


def lead(name: str, *agents: str, left: float = 200.0, term: float = 300.0) -> Lead:
    """A lead agent whose statement stands, from "name:state" words."""
    listed = [Agent(*word.split(":")) for word in agents]
    return Lead(name, 1, 4, left=left, term=term, count=len(listed), agents=listed)


def keyed(name: str) -> Lead:
    """A lead agent with a key and no statement held."""
    return Lead(name, 1, 0)


def snap_with(*leads):
    snap = today([healthy("alice"), healthy("bob")])
    snap.leads = list(leads)
    return snap


def drawn(snap, picked=None, width=120, view=None):
    return agentrow.draw(snap, picked, width, view or agentrow.View())


def rows(snap, picked=None, width=120, view=None) -> list:
    return drawn(snap, picked, width, view).plain.split("\n")


def words(line: str) -> str:
    return " ".join(line.split())


def lit(text) -> set:
    """The words of the strip that are on the background of the cell picked."""
    out = set()
    for span in text.spans:
        style = span.style if not isinstance(span.style, str) else None
        back = style.bgcolor.name if style is not None and style.bgcolor is not None else \
            (RAISED if isinstance(span.style, str) and RAISED in span.style else None)
        if back == RAISED:
            out.update(text.plain[span.start:span.end].split())
    return out


ALICE = lead("alice-web", "pr-7 docs:busy", "pr-11 tests:idle", "pr-12 ci:waiting", "pr-13 api:busy")
BOB = lead("bob-docs", "pr-3 typo:idle", left=95.0)
CAROL = keyed("carol-api")


# ---- what a cell says -----------------------------------------------------------------------------------
def test_every_lead_agent_has_a_cell_with_its_count_and_its_states_after_one_for_all():
    lines = rows(snap_with(ALICE, BOB, CAROL))
    assert len(lines) == agentrow.HEIGHT
    assert set(lines[0]) == {"─", "┼"}, "a rule of its own over it"
    assert words(lines[1]) == "agents │ all ● alice-web ◐ bob-docs ○ carol-api"
    assert words(lines[2]) == "by lead │ 5 agents 4 agents 1 agent no statement"
    assert words(lines[3]) == "│ ◐1 ●2 ○2 ◐1 ●2 ○1 ○1"


def test_the_lines_of_a_cell_are_under_one_another():
    lines = rows(snap_with(ALICE, BOB))
    at = lines[1].index("alice-web")
    assert lines[2][at:].startswith("4 agents") and lines[3][at:].startswith("◐1 ●2 ○1")
    assert lines[2][lines[1].index("all"):].startswith("5 agents")


def test_one_lead_agent_has_no_cell_for_all_beside_it():
    lines = rows(snap_with(ALICE))
    assert words(lines[1]) == "agents │ ● alice-web" and words(lines[2]) == "by lead │ 4 agents"


def test_those_waiting_are_counted_first_and_a_state_nobody_is_in_is_left_out():
    assert agentrow.tally(ALICE.agents) == [("waiting", 1), ("busy", 2), ("idle", 1)]
    assert agentrow.tally(BOB.agents) == [("idle", 1)]
    assert agentrow.tally([]) == []


def test_a_word_that_is_none_of_agent_farms_three_is_counted_under_a_dot():
    odd = lead("dave-api", "a:busy", "b:compacting", "c:asleep", "d:asleep")
    assert agentrow.tally(odd.agents) == [("busy", 1), ("asleep", 2), ("compacting", 1)]
    assert words(rows(snap_with(odd))[3]) == "│ ●1 ·3"


def test_a_statement_that_lists_nobody_says_no_agents_and_no_states():
    lines = rows(snap_with(lead("erin-infra")))
    assert words(lines[2]) == "by lead │ 0 agents" and words(lines[3]) == "│"


def test_a_lead_agent_counted_and_not_listed_has_its_states_not_known():
    counted = Lead("frank-ios", 1, 4, left=200.0, term=300.0, count=3, agents=None)
    lines = rows(snap_with(counted, BOB))
    assert words(lines[2]) == "by lead │ 4 agents 3 agents 1 agent"
    assert words(lines[3]) == "│ states ? states ? ○1", "nor does the cell for all count states it has only some of"


def test_the_mark_before_a_lead_agent_is_how_its_statement_stands():
    text = drawn(snap_with(ALICE, BOB, CAROL))

    def colour(mark_of: str) -> str:
        at = text.plain.index(mark_of) - 2
        return next(str(span.style) for span in text.spans if span.start <= at < span.end and "#" in str(span.style)
                    and "meta" not in str(span.style))

    assert text.plain[text.plain.index("alice-web") - 2] == "●" and GOOD in colour("alice-web")
    assert text.plain[text.plain.index("bob-docs") - 2] == "◐" and WARN in colour("bob-docs"), "past half its time"
    assert text.plain[text.plain.index("carol-api") - 2] == "○" and MUTED in colour("carol-api")


def test_no_agent_is_named():
    snap = DemoSource(start=165.0).snapshot()
    names = {a.name for known in snap.leads for a in known.agents or ()}
    assert names, "the demo has agents"
    shown = drawn(snap, width=400).plain
    tips = "\n".join(agentrow.tip_for(snap, key).plain for key in
                     ["layer:agents", "all"] + [f"lead:{known.name}" for known in snap.leads])
    assert not [name for name in names if name in shown or name in tips]


# ---- the one picked, and more than the window is wide ----------------------------------------------------
def test_the_cell_of_the_lead_agent_picked_is_lit_and_no_other():
    text = drawn(snap_with(ALICE, BOB, CAROL), picked="bob-docs")
    on = lit(text)
    assert {"bob-docs", "1", "agent", "○1"} <= on
    assert not on & {"alice-web", "carol-api", "all", "5", "4", "agents", "◐1"}


MANY = [lead(f"lead-{i:02d}", "a:busy") for i in range(12)]


def test_more_lead_agents_than_fit_are_counted_at_the_ends_and_the_cell_for_all_stays():
    view = agentrow.View()
    lines = rows(snap_with(*MANY), picked="lead-00", width=80, view=view)
    assert words(lines[1]) == "agents │ all ● lead-00 ● lead-01 ● lead-02 9 ›"
    assert words(lines[2]) == "by lead │ 12 agents 1 agent 1 agent 1 agent", "all twelve are counted, shown or not"
    assert all(cell_len(line) <= 80 for line in lines)
    lines = rows(snap_with(*MANY), picked="lead-11", width=80, view=agentrow.View())
    assert words(lines[1]) == "agents │ all ● lead-09 ● lead-10 ● lead-11"
    assert lines[0].startswith("─‹ 9─"), "how many are off to the left is said on the rule, as the grid says it"


def test_picking_brings_a_cell_into_view_and_scrolling_leaves_the_pick_alone():
    view, snap = agentrow.View(), snap_with(*MANY)
    rows(snap, picked="lead-00", width=80, view=view)
    assert view.start == 0 and view.follow is False
    view.start += 3                                    # the wheel
    lines = rows(snap, picked="lead-00", width=80, view=view)
    assert view.start == 3 and "lead-00" not in lines[1] and "lead-03" in lines[1]
    view.follow = True                                 # a key picked it again
    assert "lead-00" in rows(snap, picked="lead-00", width=80, view=view)[1] and view.start == 0
    view.start = 99                                    # scrolled past the end: the last ones stay in view
    lines = rows(snap, picked="lead-00", width=80, view=view)
    assert "lead-11" in lines[1] and view.start < 12
    view.start = -5
    assert "lead-00" in rows(snap, picked="lead-00", width=80, view=view)[1] and view.start == 0


def test_every_cell_is_as_wide_as_the_widest_needs_and_a_long_id_is_cut():
    long = lead("a-very-long-lead-agent-id-indeed", "a:busy")
    lines = rows(snap_with(long, BOB), width=200)
    assert "a-very-long-lea…" in lines[1] and "indeed" not in lines[1]
    first, second = lines[1].index("a-very"), lines[1].index("bob-docs")
    assert second - first == lines[1].index("a-very") - lines[1].index("all")


def test_a_narrow_window_gets_narrower_cells_before_it_gets_none():
    for width in range(44, 121):
        lines = rows(snap_with(*MANY), picked="lead-05", width=width)
        assert "all" in lines[1] and "lead-05" in lines[1], width
        assert all(cell_len(line) <= width for line in lines), width


def test_a_tally_too_long_for_its_cell_is_cut_at_a_whole_count():
    crowd = lead("x", *[f"a{i}:waiting" for i in range(120)], *[f"b{i}:busy" for i in range(130)],
                 *[f"c{i}:idle" for i in range(140)], *[f"d{i}:odd" for i in range(150)])
    lines = rows(snap_with(crowd, *MANY), picked="x", width=60)
    assert words(lines[2]) == "by lead │ 552 agents 540 agents"
    assert words(lines[3]) == "│ ◐120 ●142 ○140… ◐120 ●130 ○140…", "no count is cut through: the rest is under the …"
    assert agentrow.tip_for(snap_with(crowd), "lead:x").plain.split("\n")[1:5] == [
        "◐ 120 waiting", "● 130 busy", "○ 140 idle", "· 150 odd"], "and the tip has them all"


# ---- nothing to count -----------------------------------------------------------------------------------
def test_with_no_lead_agent_it_says_so_and_keeps_its_height():
    """As the pane of lead agents says it: nothing of keys until GET /v1/mesh has answered."""
    snap = snap_with()
    snap.has_mesh = True
    lines = rows(snap)
    assert len(lines) == agentrow.HEIGHT
    assert words(lines[1]) == "agents │ none known: no statement is held, and no key is remembered"
    assert words(lines[2]) == "by lead │" and words(lines[3]) == "│"
    assert words(rows(snap_with())[1]) == "agents │ none on the board: no statement is held"


def test_a_board_that_lists_no_group_is_not_known_rather_than_empty():
    """A grange older than agent-grange 1.2.0 answers a board that is not by group."""
    older = snap_with()
    older.me.group, older.me.groups = "", ()
    lines = rows(older)
    assert len(lines) == agentrow.HEIGHT
    assert words(lines[1]) == "agents │ not known: your grange's board lists no group"


def test_while_the_grange_refuses_everything_no_agent_is_counted():
    stopped = not_running([healthy("alice")])
    stopped.leads = [ALICE, BOB]                       # a source that hands the lead agents on anyway
    lines = rows(stopped)
    assert len(lines) == agentrow.HEIGHT
    assert words(lines[1]) == "agents │ not known: your grange is not running"
    assert "alice-web" not in "\n".join(lines) and "agents" not in lines[2]


def test_before_the_grange_has_answered_no_agent_is_counted():
    never = today([healthy("alice")], reachable=False, ever_reached=False)
    never.leads = [ALICE]
    lines = rows(never)
    assert words(lines[1]) == "agents │ not known: your grange has not answered yet" and "alice-web" not in lines[1]


# ---- under the pointer ----------------------------------------------------------------------------------
def tip(snap, key: str) -> list:
    return agentrow.tip_for(snap, key).plain.split("\n")


def test_every_cell_names_its_tip():
    text = drawn(snap_with(ALICE, BOB, CAROL))
    keys = {span.style.meta["tip"] for span in text.spans if not isinstance(span.style, str) and span.style.meta}
    assert keys == {"layer:agents", "all", "lead:alice-web", "lead:bob-docs", "lead:carol-api"}
    assert all(agentrow.tip_for(snap_with(ALICE, BOB, CAROL), key) is not None for key in keys)


def test_a_cells_tip_opens_with_its_mark_and_says_its_agents_by_state():
    assert tip(snap_with(ALICE, BOB), "lead:alice-web") == [
        "● alice-web = 4 agents", "◐ 1 waiting", "● 2 busy", "○ 1 idle", "Its statement expires in 3m20."]


def test_the_tip_of_a_statement_not_signed_again_says_what_follows():
    assert tip(snap_with(ALICE, BOB), "lead:bob-docs") == [
        "◐ bob-docs = 1 agent, statement not signed again", "○ 1 idle",
        "Its statement expires in 1m35, and its agents leave the board with it."]


def test_a_statement_past_its_time_is_not_signed_again_in_the_cell_and_in_its_tip():
    """One first seen here after its time has nothing left and nothing to measure that against."""
    late = Lead("bob-docs", 1, 1, left=0.0, term=0.0, count=1, agents=[Agent("pr-3 typo", "idle")])
    assert words(rows(snap_with(late), picked="bob-docs")[1]) == "agents │ ◐ bob-docs"
    assert tip(snap_with(late), "lead:bob-docs") == [
        "◐ bob-docs = 1 agent, statement not signed again", "○ 1 idle",
        "Its statement is past its time, and its agents leave the board with it."]


def test_the_tip_of_a_lead_agent_with_no_statement_says_it_lists_nobody():
    assert tip(snap_with(ALICE, CAROL), "lead:carol-api") == [
        "○ carol-api = no statement held",
        "Your grange remembers its key and holds no statement of it, so it lists no agents."]


def test_the_tip_of_a_state_in_other_words_gives_the_words():
    odd = lead("dave-api", "a:busy", "b:compacting", "c:asleep", "d:asleep")
    assert tip(snap_with(odd), "lead:dave-api")[1:4] == ["● 1 busy", "· 2 asleep", "· 1 compacting"]


def test_the_tip_of_the_cell_for_all_counts_the_lead_agents_too():
    assert tip(snap_with(ALICE, BOB, CAROL), "all") == [
        "all = 5 agents, listed by 2 lead agents", "◐ 1 waiting", "● 2 busy", "○ 2 idle",
        "1 more lead agent holds no statement."]
    assert tip(snap_with(ALICE, BOB), "all")[-1] == "○ 2 idle"


def test_the_rows_tip_says_what_each_line_is_and_why_it_is_not_under_the_columns():
    lines = tip(snap_with(ALICE), "layer:agents")
    assert lines[0] == "agents · how many agents each lead agent lists, and what state they are in"
    assert lines[1] == "● statement fresh  ◐ not signed again when due  ○ no statement held"
    assert lines[4] == "third line   how many of them are ◐ waiting · ● busy · ○ idle"
    assert lines[-1] == "A cell is a lead agent, not a grange: no statement says which computer its agents run on."


def test_the_tip_of_those_out_of_view_says_how_many_and_how_to_reach_them():
    assert tip(snap_with(*MANY), "more:9") == ["9 more lead agents off to the right",
                                               "The wheel and the trackpad scroll; ↑ ↓ picks another."]
    assert tip(snap_with(*MANY), "more:-1")[0] == "1 more lead agent off to the left"


def test_a_lead_agent_no_longer_there_has_no_tip():
    assert agentrow.tip_for(snap_with(ALICE), "lead:gone") is None
    assert agentrow.tip_for(snap_with(ALICE), "nothing") is None
