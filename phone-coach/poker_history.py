"""Track an exact betting sequence from verified opening blinds."""

from dataclasses import dataclass, replace


STREETS = (0, 3, 4, 5)


def next_pending(after, pending, count):
    for distance in range(1, count + 1):
        seat = (after + distance) % count
        if seat in pending:
            return seat
    return None


@dataclass(frozen=True)
class BettingRound:
    board_count: int
    before: tuple
    current: tuple
    pending: frozenset
    actor: int | None
    min_raise: int
    actions: tuple
    folded: frozenset = frozenset()
    limits: tuple = ()
    raise_locked: frozenset = frozenset()

    def active_seats(self):
        return frozenset(seat for seat, paid in enumerate(self.current)
                         if seat not in self.folded and (not self.limits or paid < self.limits[seat]))

    def apply(self, target, *, fold=False):
        if self.actor is None:
            return None
        count = len(self.current)
        seat = self.actor
        paid = self.current[seat]
        pending = self.pending - {seat}
        if fold:
            # The solver normalizes a free fold to a check. That would change this replay.
            if target != paid or paid >= max(self.current):
                return None
            folded = self.folded | {seat}
            if count - len(folded) == 1:
                pending = frozenset()
            return replace(self, pending=pending, actor=next_pending(seat, pending, count),
                           actions=self.actions + ({"seat": seat, "type": "fold"},), folded=folded)

        wager = max(self.current)
        limit = self.limits[seat] if self.limits else None
        call_target = min(wager, limit) if limit is not None else wager
        if target < call_target or target < paid or (limit is not None and target > limit):
            return None
        next_paid = list(self.current)
        next_paid[seat] = target
        step = {"seat": seat}
        minimum = self.min_raise
        raise_locked = self.raise_locked
        if target > wager:
            others = self.active_seats() - {seat}
            increment = target - wager
            if not others or seat in raise_locked or (increment < minimum and target != limit):
                return None
            step.update(type="raise" if wager else "bet", to=target)
            if increment >= minimum:
                minimum = increment
                raise_locked = frozenset()
            else:
                raise_locked |= others - self.pending
            pending = others
        elif target > paid:
            step.update(type="call")
        else:
            step.update(type="check")
        return replace(self, current=tuple(next_paid), pending=pending,
                       actor=next_pending(seat, pending, count), min_raise=minimum,
                       actions=self.actions + (step,), raise_locked=raise_locked)

    def match_hidden_raise(self, wanted, actor, folded):
        """Accept a frame with several payments only when its legal action sequence is unique."""
        budget = 1024
        unexplored = [self]
        solution = None
        while unexplored:
            state = unexplored.pop()
            budget -= 1
            if budget <= 0:
                return None
            if state.actor == actor and state.current == wanted and state.folded == folded:
                if solution is not None:
                    return None
                solution = state
                continue
            seat = state.actor
            if seat is None:
                continue
            paid = state.current[seat]
            if seat in folded and wanted[seat] == paid:
                if next_state := state.apply(paid, fold=True):
                    unexplored.append(next_state)
            wager = max(state.current)
            limit = state.limits[seat] if state.limits else None
            call_target = min(wager, limit) if limit is not None else wager
            if wanted[seat] < call_target:
                continue
            raise_floor = wager + state.min_raise
            if limit is not None:
                raise_floor = max(wager + 1, min(raise_floor, limit))
            can_raise = seat not in state.raise_locked and bool(state.active_seats() - {seat})
            target = wanted[seat]
            # An intermediate raise requires another player to raise over it
            # before this seat can add chips again on the same street.
            other_max = max(value for index, value in enumerate(wanted) if index != seat)
            partial_raises = range(raise_floor, min(target, other_max)) if can_raise else ()
            final_raise = (target,) if can_raise and target >= raise_floor else ()
            if len(partial_raises) + len(final_raise) + len(unexplored) >= budget:
                return None
            for amount in (call_target, *partial_raises, *final_raise):
                next_state = state.apply(amount)
                if next_state:
                    unexplored.append(next_state)
        return solution


    def match(self, wanted, actor, folded=None):
        """Advance to independently read chips, folds, and the active seat."""
        count = len(self.current)
        folded = self.folded if folded is None else folded
        if not self.folded <= folded or any(end < current for end, current in zip(wanted, self.current)):
            return None
        if folded != self.folded or (max(wanted) > max(self.current) and sum(
            end != current for end, current in zip(wanted, self.current)
        ) > 1):
            return self.match_hidden_raise(wanted, actor, folded)
        state = self
        for _ in range(2 * count + 1):
            if state.actor == actor and state.current == wanted:
                return state
            if state.actor is None:
                return None
            state = state.apply(wanted[state.actor])
            if state is None:
                return None
        return None


class BettingHistory:
    def __init__(self, *, allow_all_in=False):
        self.allow_all_in = allow_all_in
        self.seats = ()
        self.blinds = ()
        self.dealer = None
        self.starts = ()
        self.round = None

    def start(self, sample):
        self.round = None
        self.seats = tuple(sample["positions"])
        self.blinds = sample["small"], sample["big"]
        self.dealer = sample["dealer"]
        current = tuple(sample["commitments"])
        self.starts = tuple(left + paid for left, paid in zip(sample["remaining"], current))
        small, big = self.blinds
        count = len(current)
        sb = self.dealer if count == 2 else (self.dealer + 1) % count
        bb = (sb + 1) % count
        expected = tuple(small if seat == sb else big if seat == bb else 0 for seat in range(count))
        if (sample["board_count"] or sample["collected"] or current != expected
                or not all(sample["live_seats"])):
            return
        actions = ({"seat": sb, "type": "post_sb", "to": small}, {"seat": bb, "type": "post_bb", "to": big})
        limits = self.starts if self.allow_all_in else ()
        pending = frozenset(seat for seat in range(count) if not limits or current[seat] < limits[seat])
        if len(pending) == 1 and current[next(iter(pending))] >= big:
            pending = frozenset()
        self.round = BettingRound(0, (0,) * count, current, pending,
                                  next_pending(bb, pending, count), big, actions, limits=limits)

    def observe(self, sample):
        state = self.round
        if state is None or sample is None or sample["acting"] is None:
            return None
        if tuple(sample["positions"]) != self.seats or (sample["small"], sample["big"]) != self.blinds:
            return None
        minimum_stack = 0 if self.allow_all_in else 1
        if sample["dealer"] != self.dealer or min(sample["remaining"]) < minimum_stack:
            return None
        folded = sample.get("folded")
        if folded is None and not all(sample["live_seats"]):
            return None
        paid = tuple(start - left for start, left in zip(self.starts, sample["remaining"]))
        street = sample["board_count"]
        current = tuple(sample["commitments"])
        collected = sample["collected"] if sample["collected"] is not None else 0
        if street != state.board_count:
            if STREETS.index(street) != STREETS.index(state.board_count) + 1:
                return None
            end = tuple(total - current_bet for total, current_bet in zip(paid, current))
            wanted = tuple(value - before for value, before in zip(end, state.before))
            if sum(end) != collected:
                return None
            closing_folds = state.folded
            if folded is not None:
                # A visible fold with an unpaid bet belongs to the street being closed.
                wager = max(wanted)
                closing_folds |= {
                    seat for seat in folded
                    if wanted[seat] < (min(wager, state.limits[seat]) if state.limits else wager)
                }
            closed = state.match(wanted, None, closing_folds)
            if closed is None:
                return None
            count = len(paid)
            pending = frozenset(range(count)) - closed.folded
            limits = tuple(start - spent for start, spent in zip(self.starts, end)) if self.allow_all_in else ()
            if limits:
                pending = frozenset(seat for seat in pending if limits[seat] > 0)
                if len(pending) <= 1:
                    pending = frozenset()
            state = BettingRound(street, end, (0,) * count, pending,
                                 next_pending(self.dealer, pending, count), self.blinds[1],
                                 closed.actions, closed.folded, limits)
        if sum(state.before) != collected:
            return None
        wanted = tuple(total - before for total, before in zip(paid, state.before))
        if any(seen and seen != actual for seen, actual in zip(current, wanted)):
            return None
        matched = state.match(wanted, sample["acting"], folded)
        if matched is not None:
            self.round = matched
        return matched


def resume_record(sample, actions):
    """Replay explicit visible hand-log moves and verify the resulting table against the capture."""
    count = len(sample["remaining"])
    small, big, dealer = sample["small"], sample["big"], sample["dealer"]
    sb = dealer if count == 2 else (dealer + 1) % count
    bb = (sb + 1) % count
    blind_posts = [{"seat": sb, "type": "post_sb", "to": small},
                   {"seat": bb, "type": "post_bb", "to": big}]
    if list(actions[:2]) != blind_posts or not all(sample["live_seats"]):
        return None
    forced = tuple(small if seat == sb else big if seat == bb else 0 for seat in range(count))
    state = BettingRound(0, (0,) * count, forced, frozenset(range(count)), (bb + 1) % count,
                         big, tuple(blind_posts))

    def next_street(previous):
        index = STREETS.index(previous.board_count)
        if index >= len(STREETS) - 1 or STREETS[index + 1] > sample["board_count"]:
            return None
        spent = tuple(prior + street for prior, street in zip(previous.before, previous.current))
        return BettingRound(STREETS[index + 1], spent, (0,) * count, frozenset(range(count)),
                            (dealer + 1) % count, big, previous.actions)

    for move in actions[2:]:
        if state.actor is None:
            state = next_street(state)
        if state is None or state.actor != move.get("seat"):
            return None
        verb = move["type"]
        if verb in ("check", "call"):
            target = max(state.current) if verb == "call" else state.current[state.actor]
            if "to" in move and move["to"] != target:
                return None
        elif verb in ("bet", "raise") and type(move.get("to")) is int:
            target = move["to"]
        else:
            return None
        state = state.apply(target)
        if state is None or state.actions[-1]["type"] != verb:
            return None
    if state.actor is None and state.board_count < sample["board_count"]:
        state = next_street(state)
    if not state or state.actor != sample["acting"] or state.board_count != sample["board_count"]:
        return None
    if state.current != tuple(sample["commitments"]) or sum(state.before) != (sample["collected"] or 0):
        return None
    recovered = BettingHistory()
    recovered.seats = tuple(sample["positions"])
    recovered.blinds = small, big
    recovered.dealer = dealer
    recovered.starts = tuple(left + prior + street for left, prior, street
                             in zip(sample["remaining"], state.before, state.current))
    recovered.round = state
    return recovered
