"""Local tests with synthetic frames. Never connects to the phone or the real archive."""

import queue
import time
import unittest
from unittest.mock import patch

import engine  # noqa: F401  # isort: skip

from check_cards import table_frame
from check_precompute import advance, fake, idle, opening, sample
from live_stats import TableFacts, calculate_batch
from pinned_rebet import BottomLeftFeed
from rebet_faces import FaceReader
from verified_live import LocalServiceError, UnverifiedTurn, VerifiedCoach, solve_rebet


class StatsTests(unittest.TestCase):
    def stats(self, hole, board):
        _, stats = calculate_batch([], tuple(hole.split()), tuple(board.split()), odds=True)
        for result in stats["byCount"]:
            self.assertTrue(0 <= result["win"] <= result["equity"] <= 1)
        return stats

    def test_split_and_unbeatable(self):
        shared = self.stats("2h 3s", "As Ks Qs Js Ts")
        self.assertIsNone(shared["outs"])
        for players, value in enumerate(shared["byCount"], 2):
            self.assertEqual(value["win"], 0)
            self.assertAlmostEqual(value["equity"], 1 / players)
        nuts = self.stats("As Ks", "Qs Js Ts 4h 2d")
        self.assertTrue(all(x["win"] == x["equity"] == 1 for x in nuts["byCount"]))

    def test_outs(self):
        for hole, board, count in [
            ("Ac Kc", "2c 7c 5h", 9),
            ("8c 9h", "6d 7s Kh", 8),
            ("8c 9c", "6c 7c Kh", 15),
            ("Ts Td", "Tc 5h 2c", 7),
            ("Ts Td", "Tc 5h 2c 9d", 10),
            ("Ac Qs", "3h 4h 5h 6h", 0),
        ]:
            cards = self.stats(hole, board)["outs"]
            self.assertEqual(len(set(cards)), count, (hole, board, cards))
        with self.assertRaises(ValueError):
            self.stats("As Ks", "As Qs Js")

    def test_price(self):
        for n in (6, 8):
            reader, table = opening(n)
            self.assertEqual(reader.facts.opponents, n - 1)
            self.assertIsNone(reader.facts.break_even)
            reader.observe_table(advance(table, 50), b"")
            self.assertEqual(reader.facts, TableFacts(n - 1, 125, 50))
            self.assertAlmostEqual(reader.facts.break_even, 50 / 175)
            reader, table = opening(n)
            reader.observe_table(advance(table, 0, fold=True), b"")
            self.assertEqual(reader.facts, TableFacts(n - 2, 75, 50))
        self.assertIsNone(TableFacts(2, 120, 0).break_even)
        self.assertIsNone(TableFacts(2, 120, 30, True).break_even)

    def test_batch_equivalence(self):
        for n in (7, 8):
            reader, _ = opening(n)
            hole = ("As", "Kd")
            batch, _ = calculate_batch(reader.scenarios, hole, ())
            self.assertEqual(len(batch), 5)
            for spot, result in zip(reader.scenarios, batch, strict=True):
                self.assertEqual(result, solve_rebet(spot, hole, ()))

    def test_batch_in_live_loop(self):
        reader, table = opening(8)
        session = VerifiedCoach(idle)
        jpeg = table_frame(session.faces, ("As", "Kd"))
        try:
            with patch("verified_live.calculate_batch", wraps=calculate_batch) as worker:
                for _ in range(3):
                    sample(session, reader, table, jpeg)
                with session.change:
                    self.assertTrue(
                        session.change.wait_for(
                            lambda: len(session.ahead.results) == 5 and session.odds is not None, 5
                        )
                    )
                    self.assertEqual([len(c.args[0]) for c in worker.call_args_list if c.args[0]], [5])
                    self.assertFalse(session.current_activity["decisions"])
                sample(session, reader, advance(table, 50), jpeg)
                with session.change:
                    self.assertTrue(session.change.wait_for(lambda: session.decision is not None, 1))
                    self.assertTrue(session.was_prepared)
                    self.assertEqual(len(session.current_activity["decisions"]), 1)
                    self.assertIsNotNone(session.solve_ms)
                    self.assertEqual(session.facts.opponents, 7)
                    self.assertEqual(worker.call_count, 2)  # one batch plus one odds simulation
        finally:
            session.close()


class ReliabilityTests(unittest.TestCase):
    def test_board_continuity(self):
        session = VerifiedCoach(idle)
        key = object()
        flop = ("Tc", "4c", "Kd")
        turn = (*flop, "9h")
        bad = ("Ts", "4c", "Kd", "9h")

        def see(board):
            session.update_faces(key, ("As", "5s"), board, len(board))
            return session.confirmed_board

        try:
            with session.change:
                self.assertFalse(see(flop))
                self.assertEqual(see(flop), flop)
                session.decision = {"screen_cards": (("As", "5s"), flop)}
                self.assertFalse(see(bad))
                self.assertIsNone(session.decision)
                self.assertFalse(see(bad))
                self.assertTrue(session.board_conflict)
                self.assertFalse(see(turn))
                self.assertEqual(see(turn), turn)
                self.assertFalse(see(flop))
                self.assertTrue(session.board_conflict)
                key = object()
                self.assertFalse(see(bad))
                self.assertEqual(see(bad), bad)
        finally:
            session.close()

    def run_retry(self, failure, recover=False, disappear=False):
        q = queue.Queue()
        _, table = opening(6)
        jpeg = table_frame(FaceReader(), ("As", "Kd"))
        situation = table
        attempts = []

        def frames(stop, on_status):
            while not stop.is_set():
                data = q.get()
                if data is None:
                    return
                yield data, ""

        async def read(self, data, image):
            return situation

        def solve(spot, hole, board):
            if spot.call_amount == 177:
                attempts.append(time.monotonic())
                if not recover or len(attempts) == 1:
                    raise failure("test failure")
            return fake(spot, hole, board)

        with (
            patch("live.phone_frames", frames),
            patch.object(BottomLeftFeed, "read_frame", read),
            patch("verified_live.solve_rebet", side_effect=solve),
        ):
            session = VerifiedCoach(frames)
            session.RETRY_DELAYS = (0.08, 0.12)

            def send():
                start = time.monotonic()
                q.put(jpeg)
                while session.analyzed_at < start and time.monotonic() - start < 2:
                    time.sleep(0.002)
                with session.change:
                    self.assertGreaterEqual(session.analyzed_at, start)

            try:
                send()
                send()
                situation = advance(table, 177)
                send()
                with session.change:
                    self.assertTrue(session.change.wait_for(lambda: bool(attempts), 1))
                if disappear:
                    situation = None
                for _ in range(14):
                    send()
                    time.sleep(0.015)
                self.assertEqual(bool(session.decision), recover and not disappear)
                return len(attempts)
            finally:
                session.close()
                q.put(None)

    def test_recover_and_limit_retries(self):
        self.assertEqual(self.run_retry(LocalServiceError, recover=True), 2)
        self.assertEqual(self.run_retry(LocalServiceError), 3)
        self.assertEqual(self.run_retry(UnverifiedTurn), 1)
        self.assertEqual(self.run_retry(LocalServiceError, disappear=True), 1)


if __name__ == "__main__":
    unittest.main()
