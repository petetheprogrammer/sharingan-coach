"""Read the visible corner glyphs on the Rebet portrait layout.

Only median rank and suit masks from local board thumbnails are retained.
A low score, occlusion, or ambiguous result is an unknown card.
"""
import base64
import io
import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path

import cv2
import numpy as np
from activity_archive import ARCHIVE_PATH
from PIL import Image
from rebet import community_bounds, screen_region

RANKS = "23456789TJQKA"
SUITS = "cdhs"
MASKS = Path(__file__).with_name("rebet-glyphs.npz")
# Nominal rank centres, with room for movement when the seat is highlighted.
CORNERS = ((210, 1524, 19), (260, 1578, 50))


def build_masks(archive=ARCHIVE_PATH):
    groups = defaultdict(list)
    with closing(sqlite3.connect(archive.as_uri() + "?mode=ro", uri=True)) as db:
        for (blob,) in db.execute("SELECT activity FROM hands WHERE table_name='Rebet' ORDER BY id"):
            hand = json.loads(blob)
            view = hand.get("board_view")
            if not view or view.get("count") not in (3, 4, 5):
                continue
            boards = [d["result"]["screen_cards"][1] for d in hand["decisions"]
                      if d["result"].get("screen_cards")]
            board = max(boards, key=len, default=[])
            if not board:
                continue
            count = view["count"]
            with Image.open(io.BytesIO(base64.b64decode(view["jpeg"]))) as img:
                green = np.asarray(img.convert("RGB").resize((110 * count, 161)))[:, :, 1]
            for i, code in enumerate(board[:count]):
                x = i * 110 + 28
                ink = 255 - green[18:73, x-16:x+16]
                if np.median(ink) > 45 or len(code) != 2:
                    continue
                groups[code[0]].append(ink[:27])
                groups[code[1]].append(ink[28:53, 3:-3])
    if any(len(groups[key]) < 3 for key in RANKS + SUITS):
        raise ValueError("Insufficient examples to recognize the full deck.")
    return {k: np.median(groups[k], axis=0).astype(np.uint8) for k in RANKS + SUITS}


class FaceReader:
    def __init__(self, masks=None):
        if masks is None:
            with np.load(MASKS, allow_pickle=False) as data:
                masks = {k: data[k] for k in RANKS + SUITS}
        self.masks = masks
        self.fine_suits = {s: cv2.resize(masks[s], None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
                           for s in SUITS}

    def best(self, patch, keys, threshold, separation, masks=None):
        candidates = []
        for code in keys:
            mask = (self.masks if masks is None else masks)[code]
            if patch.shape[0] < mask.shape[0] or patch.shape[1] < mask.shape[1]:
                return None
            match = cv2.matchTemplate(patch, mask, cv2.TM_CCOEFF_NORMED)
            _, score, _, pos = cv2.minMaxLoc(match)
            candidates.append((score, code, pos))
        candidates.sort(reverse=True)
        score, code, pos = candidates[0]
        if score < threshold or score - candidates[1][0] < separation:
            return None
        return code, pos

    def corner(self, tile):
        ink = 255 - tile[:, :, 1]
        # Leave room for the suit beneath the rank on both board and seat tiles.
        result = self.best(ink[:-28], RANKS, .89, .022)
        if not result:
            return None
        rank, (x, y) = result
        face = tile[y:y+27, x:x+32]
        # Folded cards are dimmed. Never auto-brighten them into active cards.
        if np.median(face[:, :, 1]) < 190:
            return None
        left, top = max(x-2, 0), y+24
        area = ink[top:y+58, left:x+34]
        suit = self.best(area, SUITS, .88, .012)
        if not suit:
            # A half-pixel shift can make clubs and spades almost tie. Match
            # on a finer grid, with a stricter score and the same margin.
            fine = cv2.resize(area, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
            match = self.best(fine, SUITS, .95, .012, self.fine_suits)
            if match:
                name, (fx, fy) = match
                suit = name, (fx // 2, fy // 2)
        if not suit:
            return None
        code, (sx, sy) = suit
        mark = tile[top+sy:top+sy+25, left+sx:left+sx+26]
        center = mark[self.masks[code] > 160]
        red, green, blue = np.median(center, axis=0)
        if green > 130:
            return None
        if code in "dh":
            if red < max(green, blue) + 70:
                return None
        elif max(red, green, blue) > 110:
            return None
        return rank + code

    def holes(self, image):
        area = screen_region(image, (140/960, 1430/2080, 384/960, 1730/2080))
        return self.holes_in_crop(area)

    def holes_in_crop(self, area):
        if area.size != (244, 300):
            area = area.resize((244, 300), Image.Resampling.BILINEAR)
        rgb = np.asarray(area.convert("RGB"))
        cards = []
        for cx, cy, angle in CORNERS:
            x, y = cx - 140, cy - 1430
            matrix = cv2.getRotationMatrix2D((x, y), angle, 110/120)
            # The highlight lifts both cards. Rotation also moves the second
            # rank to the left, where the old crop could clip its first stroke.
            matrix[:, 2] += [44-x, 46-y]
            tile = cv2.warpAffine(rgb, matrix, (88, 106))
            key = self.corner(tile)
            if key is None or key in cards:
                return ()
            cards.append(key)
        return tuple(cards)

    def board_in_crop(self, area, count):
        if count not in (3, 4, 5):
            return ()
        data = np.asarray(area.convert("RGB").resize((110*count, 161)))
        cards = []
        for i in range(count):
            x = i*110
            key = self.corner(data[:86, x:x+64])
            if key is None or key in cards:
                return ()
            cards.append(key)
        return tuple(cards)

    def board(self, image, count):
        if count not in (3, 4, 5):
            return ()
        return self.board_in_crop(screen_region(image, community_bounds(count)), count)
