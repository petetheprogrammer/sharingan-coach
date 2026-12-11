"""Offline regression tests. Use synthetic images only, with no phone or solver."""
from io import BytesIO
import time
from threading import Event, Thread
import unittest
from unittest.mock import patch

import engine  # Sets up the local backend import path.
import live
import rebet
import cv2
import numpy as np
from PIL import Image
from rebet import RebetFeed
from pinned_rebet import BottomLeftFeed, _read_table
from rebet_faces import CORNERS, RANKS, SUITS, FaceReader
from verified_live import LocalServiceError, ScreenSpot, VerifiedCoach, solve_rebet


def synthetic(reader, cards, shift=0, dim=False):
    rgb = np.full((300, 244, 3), (32, 104, 68), np.uint8)
    for (cx, cy, angle), (rank, suit) in zip(CORNERS, cards):
        x, y = cx - 140, cy - 1430 + shift
        tile = np.full((64, 40, 3), 255, np.uint8)
        for r, c, name in [(4, 4, rank), (32, 7, suit)]:
            mask = reader.masks[name]
            h, w = mask.shape
            tile[r:r+h,c:c+w] = 255 - mask[:, :, None]
            if suit in "hd":
                tile[r:r+h,c:c+w,0] = 237
        mat = cv2.getRotationMatrix2D((20, 17), -angle, 120/110)
        mat[:, 2] += [x-20, y-17]
        cv2.warpAffine(tile, mat, (244, 300), dst=rgb, borderMode=cv2.BORDER_TRANSPARENT)
    if dim:
        rgb //= 2
    return Image.fromarray(rgb)


def frame(reader, pair, **opts):
    img = Image.new("RGB", (960, 2080))
    img.paste(synthetic(reader, pair, **opts), (140, 1430))
    buf = BytesIO()
    img.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def table_frame(reader, pair, *, active=False):
    img = Image.new("RGB", (960, 2080), (23, 99, 50))
    img.paste((244, 112, 8), (230, 146, 400, 195))
    img.paste(synthetic(reader, pair), (140, 1430))
    img.paste("white", (189, 1636, 325, 1710))
    if active:
        img.paste((244, 112, 8), (44, 1843, 184, 1865))
    buf = BytesIO()
    img.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def label(text, x, y):
    return {"text": text, "bounds": (x-.025, y-.004, x+.025, y+.004)}


class CardTests(unittest.TestCase):
    def setUp(self):
        # Start only the solver thread in the delayed-result test.
        with patch("live.Thread.start"):
            self.coach = VerifiedCoach(None)
        self.feed = RebetFeed(None)
        self.feed.activity_board = (0, None)
        self.spot = ScreenSpot({}, (), None, 0, 0, table="rebet", amount_scale=100)

    def tearDown(self):
        self.coach.close()

    def see(self, jpeg, visible=True):
        with self.coach.change:
            self.coach.analyzed_at = time.monotonic()
            self.coach.track_hole_cards(self.feed, None, visible, jpeg, self.coach.analyzed_at)
            return self.coach.snapshot()[3]

    def test_deck(self):
        reader = self.coach.faces
        for rank in RANKS:
            for suit in SUITS:
                pair = (rank+suit, "As" if rank != "A" else "5s")
                for shift in (0, -20, -30, 14):
                    self.assertEqual(reader.holes_in_crop(synthetic(reader, pair, shift)), pair)

    def test_between_pixel_suit(self):
        reader = self.coach.faces
        for name in "cs":
            tile = np.full((86, 64), 255, np.uint8)
            tile[12:39, 16:48] -= reader.masks["9"]
            mark = cv2.warpAffine(reader.masks[name], np.float32([[1, 0, 19.5], [0, 1, 40.5]]),
                                  (64, 86))
            tile -= cv2.GaussianBlur(mark, (7, 7), .65)
            self.assertEqual(reader.corner(cv2.cvtColor(tile, cv2.COLOR_GRAY2RGB)), "9" + name)
            self.assertIsNone(reader.corner(cv2.cvtColor(tile // 2, cv2.COLOR_GRAY2RGB)))

    def test_lost_seat_and_fold(self):
        pair = ("2h", "2d")
        old = frame(self.coach.faces, pair)
        other = frame(self.coach.faces, ("As", "5s"), shift=-20)
        self.assertFalse(self.see(old))
        self.assertEqual(self.see(old), pair)
        self.coach.decision = {"screen_cards": (pair, ())}
        self.assertFalse(self.see(other, False))
        self.assertIsNone(self.coach.snapshot()[1])
        self.assertFalse(self.see(other))
        self.assertFalse(self.see(other))  # Same hand ID but changed pair. Reset bets.
        self.feed.activity_board = (0, None)
        self.assertFalse(self.see(other))
        self.assertEqual(self.see(other), ("As", "5s"))
        self.assertFalse(self.see(frame(self.coach.faces, ("As", "5s"), dim=True)))
        self.assertFalse(self.see(b"corrupt"))

    def test_board(self):
        key = self.feed.activity_hand
        pair, board = ("As", "5s"), ("Tc", "4c", "Kd")
        with self.coach.change:
            self.coach.update_faces(key, pair, board, 3)
            self.assertFalse(self.coach.confirmed_board)
            self.coach.update_faces(key, pair, board, 3)
            self.assertEqual(self.coach.confirmed_board, board)
            self.coach.update_faces(key, pair, ("As", "4c", "Kd"), 3)
            self.assertFalse(self.coach.confirmed_board)
        with self.assertRaises(LocalServiceError):
            solve_rebet(self.spot, pair, board)
        with patch("verified_live.decide", return_value={"legal": {"check": True}}) as decide:
            answer = solve_rebet(self.spot, pair, ())
            self.assertEqual(decide.call_args.args[0]["hole_cards"], list(pair))
            self.assertEqual(answer["screen_cards"], (list(pair), []))

    def test_fixed_seat_missing_labels(self):
        self.assertIs(live.RebetFeed, BottomLeftFeed)
        pair = ("As", "5s")
        jpeg = table_frame(self.coach.faces, pair)
        hero = label("20.00", .117, .868)
        other = label("17.50", .098, .675)

        async def ocr(data):
            return rows if data == jpeg else []

        self.feed = live.RebetFeed(ocr)
        for rows in ([hero, other], [hero], [other], [], [hero, other]):
            for _ in range(2):
                self.feed.read(jpeg)
                self.assertNotIn("Looking for your seat", self.feed.status)
                self.assertIsNone(self.feed.spot)
                cards = self.see(jpeg, self.feed.hole_view)
            self.assertEqual(cards, pair)
        for marker in ("Fold", "Waiting", "Sitting out"):
            rows = [label(marker, .117, .782)]
            self.feed.read(jpeg)
            self.assertFalse(self.see(jpeg, self.feed.hole_view))
        rows = []
        self.feed.folds.add(0)
        self.feed.read(jpeg)
        self.assertFalse(self.feed.hole_view)

    def test_fixed_seat_turn_needs_controls(self):
        jpeg = table_frame(self.coach.faces, ("Tc", "8d"), active=True)
        rows = [label("20.00", .117, .868), label("17.50", .098, .675)]
        with Image.open(BytesIO(jpeg)) as img:
            self.assertTrue(rebet.looks_like_rebet(img))
            table = _read_table(img, rows, "missing name")
            self.assertTrue(table.hero_verified and table.hero_turn)
            self.assertIsNone(table.call_amount)
            rows.append(label("FOLD CALL 0.50 RAISE", .5, .92))
            table = _read_table(img, rows, "missing name")
            self.assertEqual(table.call_amount, 50)
            self.assertTrue(table.visible_raise)
            self.assertIsNone(_read_table(img, rows[1:], "missing name"))

    def test_late_result(self):
        started, finish, completed = Event(), Event(), Event()
        def delayed(*args):
            started.set()
            finish.wait(3)
            return {"screen_cards": (["2h", "2d"], [])}
        old = frame(self.coach.faces, ("2h", "2d"))
        self.see(old)
        self.see(old)
        with patch("verified_live.solve_rebet", side_effect=delayed):
            self.coach.pending = (self.coach.revision, self.spot, old, time.monotonic())
            worker = Thread(target=self.coach.solve, daemon=True)
            worker.start()
            self.assertTrue(started.wait(2))
            self.assertFalse(self.see(old, False))
            with self.coach.change:
                self.coach.infer = lambda step: completed.set() or {}
                self.coach.pending = (self.coach.revision, {"hole_cards": []}, old, time.monotonic())
                finish.set()
            self.assertTrue(completed.wait(2))
            self.assertFalse(self.coach.hole_cards)
            self.assertFalse((self.coach.decision or {}).get("screen_cards"))
            self.coach.close()
            worker.join(2)


if __name__ == "__main__":
    unittest.main()
