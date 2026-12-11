"""Rebet can show an explicit fold even when there is nothing to call."""

from dataclasses import replace
from types import SimpleNamespace

from poker_history import STREETS, BettingHistory, BettingRound, next_pending


class _FoldReplay(BettingRound):
    """Used only inside the matcher, which requests folds from the observed set."""

    def apply(self, target, *, fold=False):
        seat = self.actor
        if (not fold or seat is None or target != self.current[seat]
                or target != max(self.current)):
            return super().apply(target, fold=fold)
        folded = self.folded | {seat}
        pending = self.pending - {seat} if len(self.current) - len(folded) > 1 else frozenset()
        move = {"seat": seat, "type": "fold", "free": True}
        return replace(self, folded=folded, pending=pending,
                       actor=next_pending(seat, pending, len(self.current)),
                       actions=self.actions + (move,))

    def with_late_badges(self, folded):
        # Rebet can move the highlight a frame before showing FOLD. Before
        # anyone bets, the trailing actions of players no longer pending are
        # this street's checks. Never rewrite earlier streets or paid actions.
        if not self.board_count or max(self.current):
            return self
        checked = self.active_seats() - self.pending
        late = checked & folded
        if not late or len(self.current) - len(self.folded | late) < 2:
            return self
        tail = self.actions[-len(checked):]
        if any(m["type"] != "check" for m in tail) or {m["seat"] for m in tail} != checked:
            return self
        moves = tuple({"seat": m["seat"], "type": "fold", "free": True}
                      if m["seat"] in late else m for m in tail)
        return replace(self, folded=self.folded | late, actions=self.actions[:-len(tail)] + moves)


class RebetHistory(BettingHistory):
    """Keep plain rounds outside observe so a hidden avatar cannot imply a free fold."""

    def __init__(self):
        super().__init__(allow_all_in=True)
        self.fold_street = {}

    def observe(self, sample):
        previous = self.round
        if not previous or not sample or not sample.get("folded") or sample["folded"] <= previous.folded:
            return super().observe(sample)
        state = previous
        if sample["board_count"] != state.board_count:
            state = self._next_street(sample)
            if state is None:
                return None
        self.round = _FoldReplay(**vars(state)).with_late_badges(sample["folded"])
        try:
            matched = super().observe(sample)
        finally:
            self.round = previous
        if matched is not None:
            self.round = BettingRound(**vars(matched))
            return self.round
        return None

    def _next_street(self, sample):
        """A fold can already be visible in the first readable frame of a street."""
        state = self.round
        street = sample["board_count"]
        if street not in STREETS or STREETS.index(street) != STREETS.index(state.board_count) + 1:
            return None
        if tuple(sample["positions"]) != self.seats:
            return None
        end = tuple(start - left - bet for start, left, bet in
                    zip(self.starts, sample["remaining"], sample["commitments"]))
        if sum(end) != sample["collected"]:
            return None
        wanted = tuple(total - prior for total, prior in zip(end, state.before))
        # A badge seen before the board changed belongs to the closing round,
        # even if no new player was highlighted between that fold and the deal.
        closing = state.folded | {i for i in sample["folded"]
                                  if self.fold_street.get(i) == state.board_count
                                  or wanted[i] < min(max(wanted), state.limits[i])}
        closed = _FoldReplay(**vars(state)).match(wanted, None, closing)
        if closed is None:
            return None
        limits = tuple(start - spent for start, spent in zip(self.starts, end))
        pending = frozenset(i for i, left in enumerate(limits) if left > 0) - closed.folded
        if len(pending) < 2:
            return None
        return BettingRound(street, end, (0,) * len(end), pending,
                            next_pending(self.dealer, pending, len(end)), self.blinds[1],
                            closed.actions, closed.folded, limits)


def project_fold(state):
    """An isolated hypothesis. Only the live matcher may confirm the fold."""
    folded = _FoldReplay(**vars(state)).apply(state.current[state.actor], fold=True)
    return BettingRound(**vars(folded)) if folded else None


def has_free_fold(state):
    return state is not None and any(move.get("free") for move in state.actions)


def verified_spot(feed, spot, visible_raise):
    state = feed.history.round
    if spot.engine == "sharingan" and has_free_fold(state):
        # Sharingan-2 interprets a zero-cost fold as a check. Use the local
        # state-based engine for this hand, retaining the player's earlier chips.
        seats = [SimpleNamespace(stack=limit - bet) for limit, bet in zip(state.limits, state.current)]
        spot = replace(spot, engine="poker_calculations", request=feed.multiway_state(seats, state))
    return replace(spot, visible_raise=visible_raise)
