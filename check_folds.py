"""Rebet free folds, using synthetic seats and the installed local calculator."""

import unittest
from dataclasses import replace
from unittest.mock import patch

from check_cards import frame
from check_precompute import advance, fake, idle, opening, sample
from live_stats import calculate_batch
from precompute import identity
from verified_live import VerifiedCoach, solve_rebet


def flop(n=3, first=None, see=True):
    first = n - 1 if first is None else first
    reader, table = opening(n, (n - first - 2) % n)
    for _ in range(n - 1):
        table = advance(table, 50, next_actor=(table.acting + 1) % n)
        reader.observe_table(table, b"")
    seats = tuple(replace(s, stack=4950, wager=0, acting=s.position == first) for s in table.seats)
    table = replace(table, seats=seats, board_count=3, pot=50*n, acting=first,
                    hero_turn=False, call_amount=None, visible_raise=None)
    if see:
        reader.observe_table(table, b"")
    return reader, table


class FoldTests(unittest.TestCase):
    def test_verified_and_prepared(self):
        for n in range(3, 9):
            with self.subTest(n=n):
                reader, table = flop(n)
                plans = {identity(s): s for s in reader.scenarios}
                after = advance(table, 0, fold=True)
                activity = reader.observe_table(after, b"")
                self.assertIn("Poker-Calculations", dict(activity)["Engine"])
                self.assertEqual(reader.history.round.actor, 0)
                self.assertEqual(reader.history.round.folded, {n - 1})
                self.assertEqual(reader.history.round.actions[-1]["type"], "fold")
                self.assertEqual(reader.facts.opponents, n - 2)
                self.assertEqual(reader.facts.pot, n * 50)
                self.assertEqual(reader.facts.call, 0)
                self.assertTrue(reader.spot.request["players"][-1]["folded"])
                prepared = plans[identity(reader.spot)]
                cards = ("As", "Kd"), ("4d", "9h", "Qs")
                moves, _ = calculate_batch([prepared], *cards)
                self.assertEqual(moves[0], solve_rebet(reader.spot, *cards))
                self.assertTrue(moves[0]["legal"]["check"])
                reader.observe_table(replace(after, call_amount=50), b"")
                self.assertIsNone(reader.spot)

    def test_late_badge_and_hidden_avatar(self):
        reader, table = flop()
        after = advance(table, 0, fold=True)
        hidden = replace(after.seats[-1], move="")
        reader.observe_table(replace(after, seats=after.seats[:-1] + (hidden,)), b"")
        self.assertFalse(reader.history.round.folded)
        self.assertEqual(reader.spot.engine, "sharingan")
        checked_key = identity(reader.spot)
        reader.observe_table(after, b"")
        self.assertEqual(reader.history.round.folded, {2})
        self.assertNotEqual(checked_key, identity(reader.spot))
        self.assertEqual(reader.spot.engine, "poker_calculations")
        reader.observe_table(after, b"")
        self.assertEqual(sum(m["type"] == "fold" for m in reader.history.round.actions), 1)

    def test_at_board_change_and_after_vanishing(self):
        reader, table = flop(4, first=2, see=False)
        first = advance(table, 0, fold=True, next_actor=3)
        reader.observe_table(first, b"")
        self.assertEqual(reader.history.round.folded, {2})
        self.assertTrue(reader.scenarios)
        self.assertTrue(all(s.engine == "poker_calculations" for s in reader.scenarios))
        after = advance(first, 0, fold=True)
        reader.observe_table(after, b"")
        self.assertEqual(reader.history.round.folded, {2, 3})
        self.assertEqual(reader.facts.opponents, 1)
        turn = replace(after, board_count=4, seats=after.seats[:2])
        reader.observe_table(turn, b"")
        self.assertEqual(reader.history.round.board_count, 4)
        self.assertEqual(reader.spot.engine, "poker_calculations")
        self.assertEqual(reader.facts.pot, 200)
        self.assertEqual(reader.facts.opponents, 1)

    def test_last_action_before_turn(self):
        reader, table = flop()
        hero = advance(table, 0)
        reader.observe_table(hero, b"")
        dealer = advance(hero, 0, next_actor=1)
        reader.observe_table(dealer, b"")
        change = advance(dealer, 0, fold=True, next_actor=2)
        reader.observe_table(replace(change, acting=None), b"")
        reader.observe_table(replace(change, board_count=4), b"")
        self.assertEqual(reader.history.round.folded, {1})
        self.assertEqual(reader.history.round.board_count, 4)
        reader.observe_table(advance(replace(change, board_count=4), 0), b"")
        self.assertEqual(reader.spot.engine, "poker_calculations")

    def test_opponent_bets_after_fold(self):
        reader, table = flop(4, first=2)
        first = advance(table, 0, fold=True, next_actor=3)
        after = advance(first, 125)
        reader.observe_table(after, b"")
        self.assertEqual(reader.facts.opponents, 2)
        self.assertEqual(reader.facts.call, 125)
        self.assertEqual(reader.facts.pot, 325)
        self.assertTrue(reader.spot.request["players"][2]["folded"])

    def test_hero_fold_and_end_of_hand(self):
        for n in (3, 8):
            reader, table = flop(n)
            after = advance(table, 0, fold=True)
            reader.observe_table(after, b"")
            reader.observe_table(advance(after, 0, fold=True, next_actor=1), b"")
            self.assertFalse(reader.hole_view)
            self.assertFalse(reader.spot or reader.scenarios)
            self.assertIn("Hand folded", reader.status)
            reader, table = flop(n)
            seats = tuple(replace(s, move="fold", cards_visible=False) if s.position else s
                          for s in after.seats)
            reader.observe_table(replace(after, seats=seats), b"")
            self.assertIsNone(reader.spot)
            self.assertIsNone(reader.facts.opponents)
            self.assertIsNone(reader.hole_view)
            self.assertIn("Hand over", reader.status)

    def test_mixed_engine_preparation(self):
        reader, table = flop()
        coach = VerifiedCoach(idle)
        jpeg = frame(coach.faces, ("As", "Kd"))
        try:
            with (patch.object(coach.faces, "board", return_value=("4d", "9h", "Qs")),
                  patch("verified_live.solve_rebet", side_effect=fake)):
                for _ in range(2):
                    sample(coach, reader, table, jpeg)
                self.assertEqual({s.engine for s in reader.scenarios}, {"sharingan", "poker_calculations"})
                with coach.change:
                    self.assertTrue(coach.change.wait_for(
                        lambda: len(coach.ahead.results) == len(reader.scenarios), 4))
                    self.assertIsNone(coach.decision)
                sample(coach, reader, advance(table, 0, fold=True), jpeg)
                with coach.change:
                    self.assertTrue(coach.change.wait_for(lambda: coach.decision is not None, 2))
                    self.assertTrue(coach.was_prepared)
                    self.assertEqual(coach.decision["source"], "poker_calculations")
                    self.assertEqual(coach.facts.opponents, 1)
        finally:
            coach.close()

    def test_card_recovery_during_fold(self):
        reader, table = flop()
        with patch("live.Thread.start"):
            coach = VerifiedCoach(None)
        pair, board = ("As", "Kd"), ("4d", "9h", "Qs")
        try:
            jpeg = frame(coach.faces, pair)
            with patch.object(coach.faces, "board", return_value=board), coach.change:
                def show(data):
                    coach.track_hole_cards(reader, None, reader.hole_view, data, 1.0)
                show(jpeg)
                show(jpeg)
                self.assertEqual(coach.confirmed_board, board)
                coach.decision = {"screen_cards": (pair, board)}
                reader.observe_table(advance(table, 0, fold=True), jpeg)
                show(b"unreadable")
                self.assertFalse(coach.decision or coach.hole_cards)
                self.assertIn("clear view", coach.card_notice)
                show(jpeg)
                self.assertFalse(coach.card_notice)
                self.assertEqual(coach.hole_cards, pair)
                self.assertEqual(coach.confirmed_board, board)
                self.assertEqual(coach.facts.opponents, 1)
                self.assertIsNone(coach.decision)
                show(b"unreadable")
                reader.clear()
                reader.activity_board = (3, None)
                reader.hole_view = True
                show(jpeg)
                self.assertFalse(coach.hole_cards)
        finally:
            coach.close()
