"""Synthetic Rebet tables. No connection to the phone or the real history."""

import time
import unittest
from dataclasses import replace
from threading import Event
from unittest.mock import patch

import engine  # noqa: F401  # isort: skip
import rebet

from check_cards import frame
from pinned_rebet import BottomLeftFeed
from precompute import Lookahead, identity
from verified_live import LocalServiceError, VerifiedCoach


def opening(n, ahead=1):
    dealer = 1 if n == 2 else (n - 3 - ahead) % n
    small = dealer if n == 2 else (dealer + 1) % n
    big = (small + 1) % n
    seats = []
    actor = (big + 1) % n
    for i in range(n):
        bet = 25 if i == small else 50 if i == big else 0
        seats.append(
            rebet.Seat(
                i, str(i), 5000 - bet, bet, "", None, True, False, i == actor, cards_visible=True
            )
        )
    table = rebet.Table(tuple(seats), dealer, 0, 75, actor, False, None, True, None)
    reader = BottomLeftFeed(None)
    for _ in range(2):
        reader.observe_table(table, b"")
    return reader, table


def advance(table, paid, fold=False, next_actor=0):
    seats = list(table.seats)
    i = table.acting
    seats[i] = replace(
        seats[i],
        stack=seats[i].stack + seats[i].wager - paid,
        wager=paid,
        move="fold" if fold else "",
        cards_visible=not fold,
        acting=False,
    )
    seats[next_actor] = replace(seats[next_actor], acting=True)
    call = max(s.wager for s in seats) - seats[0].wager
    return replace(
        table,
        seats=tuple(seats),
        acting=next_actor,
        hero_turn=next_actor == 0,
        call_amount=call if next_actor == 0 else None,
        visible_raise=True if next_actor == 0 else None,
    )


def idle(stop):
    stop.wait()
    yield None, ""


def sample(coach, reader, table, jpeg):
    rows = reader.observe_table(table, jpeg)
    with coach.change:
        coach.analyzed_at = time.monotonic()
        coach.status = reader.status
        coach.track_activity(reader, rows, jpeg)
        coach.track_hole_cards(reader, None, reader.hole_view, jpeg, coach.analyzed_at)
        coach.revision += 1
        coach.decision = coach.pending = None
        if reader.spot:
            coach.pending = coach.revision, reader.spot, jpeg, time.monotonic()
            coach.change.notify_all()


def fake(spot, hole, board):
    return {
        "source": "test",
        "street": "preflop",
        "screen_cards": (list(hole), list(board)),
        "action": {"type": "call"},
        "amount": spot.call_amount,
    }


class PrecomputeTests(unittest.TestCase):
    def setUp(self):
        self.coach = VerifiedCoach(idle)
        self.jpeg = frame(self.coach.faces, ("As", "Kd"))

    def tearDown(self):
        self.coach.close()
        if self.coach.preparer:
            self.coach.preparer.join(2)

    def test_match_and_miss(self):
        for n in (2, 3, 6, 7, 8):
            for pay in (50, 100, 125, 150, 177):
                reader, table = opening(n)
                keyset = {identity(spot) for spot in reader.scenarios}
                self.assertEqual(reader.history.round.actor, n - 1)
                self.assertEqual(len(reader.history.round.actions), 2)
                self.assertIsNone(reader.spot)
                reader.observe_table(advance(table, pay), b"")
                self.assertIsNotNone(reader.spot)
                self.assertEqual(identity(reader.spot) in keyset, pay != 177)
        for n in (6, 8):
            reader, table = opening(n, 2)
            spots = {identity(s) for s in reader.scenarios}
            table = advance(table, 0, True, n - 1)
            reader.observe_table(table, b"")
            reader.observe_table(advance(table, 50), b"")
            self.assertIn(identity(reader.spot), spots)
        self.assertFalse(opening(8, 3)[0].scenarios)

    def test_postflop(self):
        reader, table = opening(2)
        reader.observe_table(advance(table, 50), b"")
        seats = tuple(replace(s, wager=0, acting=s.position == 0, stack=4950) for s in table.seats)
        flop = replace(
            table,
            seats=seats,
            board_count=3,
            pot=100,
            acting=0,
            hero_turn=True,
            call_amount=0,
            visible_raise=True,
        )
        reader.observe_table(flop, b"")
        checked = advance(flop, 0, next_actor=1)
        reader.observe_table(checked, b"")
        keys = {identity(s) for s in reader.scenarios}
        reader.observe_table(advance(checked, 50), b"")
        self.assertIn(identity(reader.spot), keys)

    def test_incomplete_or_changed_table(self):
        reader, table = opening(8)
        self.assertTrue(reader.scenarios)
        missing = replace(table.seats[-1], stack=None)
        reader.observe_table(replace(table, seats=table.seats[:-1] + (missing,)), b"")
        self.assertFalse(reader.scenarios)
        reader.observe_table(replace(table, pot=None), b"")
        self.assertFalse(reader.scenarios)
        reader.observe_table(replace(table, acting=None), b"")
        self.assertFalse(reader.scenarios)

    def test_failure_keeps_live_solver_available(self):
        reader, table = opening(6)
        coach = self.coach
        with patch("verified_live.solve_rebet", side_effect=LocalServiceError("busy")) as solve:
            for _ in range(2):
                sample(coach, reader, table, self.jpeg)
            with coach.change:
                self.assertTrue(
                    coach.change.wait_for(
                        lambda: not coach.ahead.jobs and coach.ahead.active is None, 2
                    )
                )
                self.assertFalse(coach.ahead.results)
            sample(coach, reader, table, self.jpeg)
            self.assertEqual(solve.call_count, 5)
            solve.side_effect = fake
            sample(coach, reader, advance(table, 50), self.jpeg)
            with coach.change:
                self.assertTrue(coach.change.wait_for(lambda: coach.decision is not None, 2))
                self.assertEqual(solve.call_count, 6)
                self.assertNotIn("Prepared in advance", coach.status)

    def test_exact_only(self):
        reader, _ = opening(8)
        spot = reader.scenarios[0]
        cache = Lookahead()
        hole, board = ("As", "Kd"), ()
        key = reader.activity_hand
        scope = (key, hole, board)
        cache.plan(scope, (spot,))
        store, ident, *_ = cache.take()
        cache.finish(store, ident, fake(spot, hole, board))
        self.assertTrue(cache.lookup(spot, key, hole, board))
        for different in (
            replace(spot, visible_raise=False),
            replace(spot, call_amount=99),
            replace(spot, request={**spot.request, "pot": 123}),
            replace(spot, board_count=3),
            replace(spot, engine="sharingan"),
        ):
            self.assertIsNone(cache.lookup(different, key, hole, board))
        self.assertIsNone(cache.lookup(spot, key, ("Ac", "Kd"), board))
        self.assertIsNone(cache.lookup(spot, key, hole, ("5s", "6d", "2h")))
        self.assertIsNone(cache.lookup(spot, object(), hole, board))
        cache.plan(None)
        cache.plan(scope, (spot,))
        cache.finish(store, ident, fake(spot, hole, board))
        self.assertFalse(cache.results)

    def test_no_early_display_or_writes(self):
        reader, table = opening(6)
        coach = self.coach
        with patch("verified_live.solve_rebet", side_effect=fake) as solve:
            sample(coach, reader, table, self.jpeg)
            self.assertFalse(solve.called)
            sample(coach, reader, table, self.jpeg)
            with coach.change:
                self.assertTrue(coach.change.wait_for(lambda: len(coach.ahead.results) == 5, 2))
            for _ in range(3):
                sample(coach, reader, table, self.jpeg)
            self.assertEqual(solve.call_count, 5)
            self.assertIsNone(coach.snapshot()[1])
            self.assertIn("scenarios ready", coach.snapshot()[2])
            self.assertEqual(coach.current_activity["decisions"], [])
            sample(coach, reader, advance(table, 50), self.jpeg)
            with coach.change:
                self.assertTrue(coach.change.wait_for(lambda: coach.decision is not None, 2))
            self.assertEqual(solve.call_count, 5)
            self.assertIn("Prepared in advance", coach.status)
            self.assertEqual(len(coach.current_activity["decisions"]), 1)
            self.assertEqual(coach.decision["amount"], 50)
            self.assertEqual(coach.current_activity["decisions"][0]["request"], reader.spot.request)

    def test_background_does_not_block_real_move(self):
        begin, release = Event(), Event()

        def slow(spot, hole, board):
            if spot.call_amount != 177:
                begin.set()
                release.wait(3)
            return fake(spot, hole, board)

        reader, table = opening(6)
        coach = self.coach
        with patch("verified_live.solve_rebet", side_effect=slow):
            try:
                for _ in range(2):
                    sample(coach, reader, table, self.jpeg)
                self.assertTrue(begin.wait(1))
                sample(coach, reader, advance(table, 177), self.jpeg)
                with coach.change:
                    self.assertTrue(coach.change.wait_for(lambda: coach.decision is not None, 1))
                    self.assertEqual(coach.decision["amount"], 177)
                    self.assertFalse(coach.ahead.jobs)
                coach.invalidate("Disconnected")
            finally:
                release.set()
            coach.close()
            coach.preparer.join(2)
            self.assertIsNone(coach.snapshot()[1])
            self.assertFalse(coach.ahead.results)


if __name__ == "__main__":
    unittest.main()
