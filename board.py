# Copyright (C) 2026 Don Patterson
# SPDX-License-Identifier: GPL-3.0-or-later
"""
What the lead agents say, and what changed.

Gossip exists to carry each lead agent's statement: the list of its agents, each with a name
and a state, signed, with the time it expires. GET /v1/agents answers with the whole board
every time, never with a difference, so the news is worked out here: a source hands every
answer to a Watch, which compares it with the one before and keeps what changed. A grange may
carry several groups, each with a board of its own: a Watch is of one of them.

    watch = Watch()
    watch.take({"alice-web": [Agent("pr-7 docs", "busy")], …}, now)    # the first one is where it starts
    watch.take({…}, later)                                              # every change since is news
    watch.news(now)                                                     # [Change], oldest first
    watch.board()                                                       # what every lead agent says now

What counts as a change:

  started   an agent that was not in its lead agent's last statement
  ended     one that was, and no longer is
  state     one whose state is another word than before
  on        a lead agent came onto the board, and its agents with it: one change, not one each
  off       a lead agent went off the board, and its agents with it

A lead agent is on the board while this grange holds a statement of it. It goes off when the
statement expires with no newer one, or when its key is replaced or removed (R4.14, R4.20,
R4.23), and it comes back when it signs again. A statement that lists nobody is still a
statement: that lead agent is on the board, with no agents.

A change is news only where the viewer knew what was there before:

  • a lead agent on the first board handed in is where its comparing starts, not news;
  • after this grange restarts (forget), its board is empty until its first repair has
    refilled it, so nobody is told to have come or gone meanwhile. What each lead agent last
    said is still known: what really changed while the grange was down is told as it is heard
    again, and a lead agent that is still not back once the board has refilled went off it.

Agents are known by name. Where a lead agent lists two sessions under one name, they are told
apart by what they are doing, not by where they stand in the list: one that has the name and
the state of one in the last statement is that one, unchanged, and only what is left over is
news. So the order a lead agent lists its agents in is never news by itself (a grange does not
count a reorder as a change either, R5.3). Nor is a statement signed again with the same
agents, which is how a lead agent stays on the board.

It only knows what changed while it was being handed answers: nothing here asks a grange for
its history, because there is none to ask for.
"""
from __future__ import annotations

from collections import deque
from dataclasses import replace
from typing import Iterable, Optional

from model import Change

KEPT = 200                               # the most changes remembered; the oldest go first


def _by_name(agents: Iterable) -> dict:
    """name -> the states of the sessions listed under it, in the order they came."""
    out: dict = {}
    for agent in agents:
        out.setdefault(agent.name, []).append(agent.state)
    return out


class Watch:
    def __init__(self, kept: int = KEPT):
        self._board: Optional[dict] = None           # lead agent id -> (Agent, …), as last handed in
        self._said: dict = {}                        # lead agent id -> (Agent, …): what it last said
        self._changes: deque = deque(maxlen=kept)    # (at, Change with no age yet), oldest first
        self.since: Optional[float] = None           # when the first answer was taken

    def forget(self) -> None:
        """This grange restarted, and its board started over: who is on it is not known until it
        has refilled. What each lead agent last said is still known, and what already happened
        is still what happened."""
        self._board = None

    def take(self, board: dict, now: float, quiet: bool = False, why: Optional[dict] = None) -> None:
        """One whole board as of `now` on the source's clock: lead agent id -> its agents. With
        `quiet` no lead agent is told to have come or gone (the board is refilling after a
        restart). `why` may say, for a lead agent that came or went, how: id -> a few words."""
        board = {lead: tuple(agents) for lead, agents in board.items()}
        known = self._board is not None and not quiet
        self._board = board
        if self.since is None:
            self.since = now
        why = why or {}
        if known:
            for lead in sorted(self._said.keys() - board.keys()):     # went off it, with whatever it last said
                self._add(now, lead, "off", agents=len(self._said.pop(lead)), note=why.get(lead, ""))
        for lead in sorted(board):
            agents = board[lead]
            if lead in self._said:
                self._compare(now, lead, self._said[lead], agents)
            elif known:
                self._add(now, lead, "on", agents=len(agents), note=why.get(lead, ""))
            self._said[lead] = agents                                 # else: the first it is known to say

    def explain(self, lead: str, note: str) -> None:
        """Why the lead agent went off the board, where the source learned it only after it had
        told that it went: a board says that a statement is gone, and not why. Nothing changes
        unless the newest thing told of it is that it went."""
        for i in range(len(self._changes) - 1, -1, -1):
            at, change = self._changes[i]
            if change.lead == lead:
                if change.kind == "off":
                    self._changes[i] = (at, replace(change, note=note))
                return

    def _compare(self, now: float, lead: str, before: tuple, after: tuple) -> None:
        """One lead agent's statement against its last one."""
        if before == after:
            return
        was, now_is = _by_name(before), _by_name(after)
        gone = {}                                    # name -> the states of those that ended
        for name, states in now_is.items():
            old, new = list(was.get(name, ())), []
            for state in states:                     # the same name doing the same thing: that one, unchanged
                if state in old:
                    old.remove(state)
                else:
                    new.append(state)
            for then, state in zip(old, new):        # what is left over on both sides changed state
                self._add(now, lead, "state", name=name, before=then, after=state)
            for state in new[len(old):]:
                self._add(now, lead, "started", name=name, after=state)
            gone[name] = old[len(new):]
        for name, states in was.items():
            for state in gone.get(name, states):     # a name in neither: every one of them ended
                self._add(now, lead, "ended", name=name, before=state)

    def _add(self, at: float, lead: str, kind: str, **what) -> None:
        self._changes.append((at, Change(0.0, lead, kind, **what)))

    def news(self, now: float) -> list:
        """Every change kept, oldest first, each with its age as of `now`."""
        return [Change(max(0.0, now - at), c.lead, c.kind, c.name, c.before, c.after, c.agents, c.note)
                for at, c in self._changes]

    def board(self) -> dict:
        """The last answer: lead agent id -> [Agent]."""
        return {lead: list(agents) for lead, agents in (self._board or {}).items()}
