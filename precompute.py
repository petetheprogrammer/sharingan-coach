"""Bounded, in-memory lookahead for verified Rebet rounds."""

from collections import deque
from copy import copy
from dataclasses import replace

from rebet import RebetFeed

from rebet_betting import project_fold, verified_spot


def _moves(state, big, raises):
    """Use the reader's betting rules for folds, calls, checks and common sizes."""
    actor = state.actor
    paid, wager = state.current[actor], max(state.current)
    ceiling = state.limits[actor]
    yield project_fold(state)
    yield state.apply(min(wager, ceiling))
    if not raises or ceiling <= wager:
        return
    minimum = wager + state.min_raise
    if not state.board_count and wager == big:
        targets = (minimum, 3 * big, (5 * big + 1) // 2)
    else:
        after_call = sum(state.before) + sum(state.current) + wager - paid
        targets = (wager + (after_call + 1) // 2, wager + after_call, minimum)
    for target in dict.fromkeys(min(ceiling, max(minimum, t)) for t in targets):
        yield state.apply(target)


def _project(feed, table, state):
    """Build a spot with the real tracker's code, using an isolated copy of the round."""
    simulated = RebetFeed(None)
    simulated.deal = feed.deal
    simulated.history = copy(feed.history)
    simulated.history.round = state
    positions = simulated.history.seats
    simulated.folds = {positions[i] for i in state.folded}
    index = {position: i for i, position in enumerate(positions)}
    remaining = [limit - paid for limit, paid in zip(state.limits, state.current)]
    seats = tuple(
        replace(
            s,
            stack=remaining[index[s.position]],
            wager=state.current[index[s.position]],
            acting=s.position == 0,
        )
        for s in table.seats
        if s.position in index
    )
    cost = min(remaining[0], max(state.current) - state.current[0])
    can_raise = remaining[0] > cost and 0 not in state.raise_locked and bool(state.active_seats() - {0})
    projected = replace(
        table, seats=seats, acting=0, hero_turn=True, call_amount=cost, visible_raise=can_raise
    )
    simulated.track(projected, b"")
    if simulated.spot:
        yield verified_spot(simulated, simulated.spot, can_raise)


def forecasts(feed, table):
    history = feed.history
    state = history.round
    if (
        state is None
        or not state.limits
        or state.actor in (None, 0)
        or not table.hero_verified
        or table.hero_turn
        or not table.seats[0].cards_visible
        or state.board_count != table.board_count
        or table.acting != history.seats[state.actor]
        or 0 not in state.active_seats()
        or (table.dealer is not None and table.dealer != history.seats[history.dealer])
        or (
            table.pot != sum(state.before)
            if state.board_count
            else table.pot not in (0, sum(history.blinds))
        )
    ):
        return
    # Don't speculate on a stale history if this frame has missing or conflicting chips.
    seats = {seat.position: seat for seat in table.seats}
    for i, pos in enumerate(history.seats):
        if (pos in feed.folds) != (i in state.folded):
            return
        if pos not in seats and i in state.folded:
            continue
        s = seats.get(pos)
        if (
            s is None
            or s.stack != state.limits[i] - state.current[i]
            or s.wager not in (None, state.current[i])
        ):
            return
    # Even if we already checked, a subsequent bet can reopen the action.
    # Only an actual transition back to seat 0 produces a candidate.
    distance = sum(i >= state.actor for i in state.pending)
    if distance > 2:
        return
    for first in _moves(state, history.blinds[1], raises=distance == 1):
        if first is None or first.actor is None:
            continue
        if first.actor == 0:
            yield from _project(feed, table, first)
        else:
            for second in _moves(first, history.blinds[1], raises=False):
                if second and second.actor == 0:
                    yield from _project(feed, table, second)


def identity(spot):
    # ScreenSpot.key includes the entire request, alternatives and raise control.
    return spot.key, spot.call_amount, spot.board_count, spot.engine, spot.amount_scale


class Lookahead:
    """All accesses are under the live session's condition lock. No frames retained."""

    LIMIT = 12

    def __init__(self):
        self.scope = None
        self.jobs = deque()
        self.wanted = ()
        self.active = None
        self.results = {}
        self.tried = set()

    def plan(self, scope, spots=()):
        if self.scope != scope:
            self.scope = scope
            self.results = {}
            self.tried.clear()
            self.active = None
        self.wanted = tuple(identity(spot) for spot in spots)
        self.jobs.clear()
        budget = self.LIMIT - len(self.tried)
        if budget > 0:
            for key, spot in zip(self.wanted, spots):
                if key not in self.tried:
                    self.jobs.append((key, spot))
                    if len(self.jobs) == budget:
                        break

    def take(self):
        key, spot = self.jobs.popleft()
        self.tried.add(key)
        self.active = key
        return self.results, key, spot, self.scope[-2], self.scope[-1]

    def finish(self, cache, key, result):
        # A reset swaps out the cache even if the same physical cards reappear.
        if cache is self.results:
            self.active = None
            if result is not None:
                cache[key] = result

    def lookup(self, spot, hand, hole, board):
        if not self.scope or self.scope[0] is not hand or self.scope[-2:] != (hole, board):
            return None
        return self.results.get(identity(spot))
