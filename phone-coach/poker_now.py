"""Read visible Poker Now action labels and chip amounts from the iPhone view."""

import asyncio
from collections import deque
from dataclasses import dataclass
from decimal import Decimal
import io
import os
from pathlib import Path
import re
import sys
from time import monotonic

from PIL import Image

from poker_history import BettingHistory
from poker_log import recover_visible_log
from poker_turn import build_spot, hero_seat_is_lit


AMOUNT = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?"
NUMBER = re.compile(AMOUNT)
DOMAIN = re.compile(r"\bpokernow\.(?:com|club)\b", re.IGNORECASE)
ACTION = re.compile(
    rf"(?P<move>check(?:ed|s)?|call(?:ed|s)?|bet(?:s)?|rais(?:e|ed|es)|fold(?:ed|s)?|all[\s-]?in)"
    rf"(?:\s+(?:to\s+)?(?P<amount>{AMOUNT}))?",
    re.IGNORECASE,
)
BLINDS = re.compile(rf"\bNLH\b[^\d]*(?P<small>{AMOUNT})\s*/\s*(?P<big>{AMOUNT})", re.IGNORECASE)
VERBS = {"check": "checked", "call": "called", "bet": "bet",
         "rais": "raised", "fold": "folded", "all": "went all-in"}


@dataclass(frozen=True)
class TextLine:
    text: str
    left: float
    top: float
    right: float
    bottom: float

    @property
    def x(self):
        return (self.left + self.right) / 2

    @property
    def y(self):
        return (self.top + self.bottom) / 2


@dataclass(frozen=True)
class Seat:
    side: str
    name: TextLine
    stack: str

    @property
    def position(self):
        return self.side, round(self.name.y / 0.04)


@dataclass(frozen=True)
class TableRead:
    actions: dict
    board_visible: bool
    opening_posts: tuple = ()
    is_hero_turn: bool = False
    spot_data: dict | None = None
    betting: dict | None = None
    paused: bool = False
    board_count: int | None = None
    board_bounds: tuple | None = None
    hole_bounds: tuple | None = None


def load_phone_ocr():
    default = Path.home() / "Desktop" / "phoneuse-windows"
    roots = [Path(os.environ.get("PHONEUSE_ROOT", default))]
    if os.environ.get("OneDrive"):
        roots.append(Path(os.environ["OneDrive"]) / "Desktop" / "phoneuse-windows")
    for phoneuse in roots:
        packages = phoneuse / ".venv-windows" / "Lib" / "site-packages"
        if not (phoneuse / "phoneuse" / "windows" / "ocr.py").is_file() or not packages.is_dir():
            continue
        for path in (str(phoneuse), str(packages)):
            if path not in sys.path:
                sys.path.append(path)
        from phoneuse.windows.ocr import recognize

        return recognize
    raise RuntimeError("The installed PhoneUse OCR runtime could not be found.")


def seat_labels(lines):
    seats = []
    for stack in lines:
        if not NUMBER.fullmatch(stack.text) or not 0.24 < stack.y < 0.805:
            continue
        if stack.left < 0.25:
            side = "left"
        elif stack.left > 0.72:
            side = "right"
        elif 0.35 < stack.left < 0.64 and stack.y > 0.72:
            side = "bottom"
        else:
            continue
        names = [
            line for line in lines
            if 0.007 < stack.y - line.y < 0.025
            and abs(stack.left - line.left) < 0.022
            and not NUMBER.fullmatch(line.text)
            and not ACTION.fullmatch(line.text)
            and 1 <= len(line.text) <= 32
            and any(character.isalpha() for character in line.text)
            and not re.search(r"\b(?:chat|log|join|turn|total|owner|pot|nlh)\b", line.text, re.IGNORECASE)
        ]
        if len(names) == 1:
            seats.append(Seat(side, names[0], stack.text))
    return seats


def nearby_seat(label, seats):
    candidates = []
    for seat in seats:
        name = seat.name
        height = name.y - label.y
        if seat.side == "bottom":
            matches = 0.063 < height < 0.107 and 0.36 < label.x < 0.71
        elif seat.side == "left":
            matches = 0.013 < height < 0.046 and 0.16 < label.x - name.left < 0.43
        else:
            matches = 0.013 < height < 0.046 and 0.15 < name.right - label.x < 0.42
        if matches:
            candidates.append(seat)
    return candidates[0] if len(candidates) == 1 else None


def pill_color(image, label):
    x = label.x * image.width
    y = label.y * image.height
    offset = (label.bottom - label.top) * image.height * 0.73
    points = [
        image.getpixel((round(x), round(max(0, min(image.height - 1, y + side * offset)))))
        for side in (-1, 1)
    ]
    if all(red > 150 and green > 150 and blue > 150 and max(red, green, blue) - min(red, green, blue) < 60
           for red, green, blue in points):
        return "light"
    if all(red >= 145 and green >= 145 and green > blue + 25 and red > blue + 25
           for red, green, blue in points):
        return "chips"
    return ""


def has_board(image, blinds):
    width, height = image.size
    strip = image.crop((round(width * 0.18), round((blinds.y - 0.128) * height),
                        round(width * 0.83), round((blinds.y - 0.067) * height)))
    white = sum(strip.convert("L").histogram()[222:])
    return white > strip.width * strip.height * 0.04


def cards_visible(image, seat):
    name = seat.name
    y = round((name.top - (0.04 if seat.side == "bottom" else 0.027)) * image.height)
    if seat.side == "bottom":
        samples = [image.getpixel((round((name.left + offset) * image.width), y))
                   for offset in (0.046, 0.16)]
        return all(min(rgb) > 190 for rgb in samples)
    x = round(min(0.95, name.left + 0.068) * image.width)
    red, green, blue = image.getpixel((x, y))
    return red > 138 and red > max(green, blue) + 20


def hero_card_bounds(seat):
    name = seat.name
    return name.left - .010, name.top - .067, name.left + .21, name.top - .009


def integer_chips(value):
    amount = Decimal(value.replace(",", ""))
    return int(amount) if amount == amount.to_integral_value() else None


def button_texture(image, seat):
    name = seat.name
    if seat.side == "bottom":
        x, y = name.left + 0.003, name.y - 0.072
    elif seat.side == "left":
        x, y = name.left + 0.258, name.y + 0.008
    else:
        x, y = name.left - 0.040, name.y + 0.008
    width, height = image.size
    patch = image.crop((round((x - .021) * width), round((y - .012) * height),
                        round((x + .021) * width), round((y + .012) * height)))
    colors = list(patch.getdata())
    white = sum(min(rgb) > 200 for rgb in colors)
    blue = sum(b > max(r, g) + 22 and b > 95 and r < 160 for r, g, b in colors)
    return white > len(colors) * .32 and blue > len(colors) * .025


def visible_board_count(image, blinds):
    width, height = image.size
    y = round((blinds.y - .118) * height)
    cards = [
        min(image.getpixel((round((.264 + .133 * index) * width), y))) >= 215
        for index in range(5)
    ]
    count = sum(cards)
    if count not in (0, 3, 4, 5) or cards != [index < count for index in range(5)]:
        return None
    return count


def community_bounds(blinds, count):
    return (.168, blinds.y - .132, .176 + .133 * count, blinds.y - .057) if count else None


def visible_call_amount(lines):
    calls = [
        integer_chips(match["amount"])
        for line in lines
        if .81 < line.y < .87 and .10 < line.x < .35
        and (match := ACTION.fullmatch(line.text))
        and match["move"].lower() == "call" and match["amount"]
    ]
    if len(calls) > 1 or (calls and calls[0] is None):
        return None
    if calls:
        call = calls[0]
    elif any(.81 < line.y < .87 and .57 < line.x < .75 and line.text.upper() == "CHECK" for line in lines):
        call = 0
    else:
        return None
    return call


def visible_betting(lines, blinds, seats, chips, image, count):
    small, big = (integer_chips(BLINDS.search(blinds.text)[key]) for key in ("small", "big"))
    if small is None or big is None:
        return None
    bottom = [seat for seat in seats if seat.side == "bottom"]
    if len(bottom) != 1 or len(seats) not in (2, 3, 4, 5, 6):
        return None
    left = sorted((seat for seat in seats if seat.side == "left"), key=lambda seat: -seat.name.y)
    right = sorted((seat for seat in seats if seat.side == "right"), key=lambda seat: seat.name.y)
    ordered = bottom + left + right
    dealers = [index for index, seat in enumerate(ordered) if button_texture(image, seat)]
    if len(dealers) != 1:
        return None

    pot = [
        integer_chips(line.text)
        for line in lines
        if .45 < line.x < .55 and .139 < blinds.y - line.y < .166
        and NUMBER.fullmatch(line.text)
    ]
    if len(pot) > 1 or (pot and pot[0] is None):
        return None
    collected = pot[0] if pot else None
    if count is None:
        return None

    committed = [chips.get(seat.position, ("", Decimal(0)))[1] for seat in ordered]
    if any(value != value.to_integral_value() for value in committed):
        return None
    remaining = [integer_chips(seat.stack) for seat in ordered]
    if any(value is None for value in remaining):
        return None
    lit = [index for index, seat in enumerate(ordered)
           if seat.name.left < .79 and hero_seat_is_lit(image, seat.name.left, seat.name.top)]
    return {
        "small": small, "big": big, "dealer": dealers[0],
        "remaining": remaining, "commitments": [int(value) for value in committed],
        "live_seats": [cards_visible(image, seat) for seat in ordered],
        "collected": collected, "board_count": count,
        "hole_bounds": hero_card_bounds(bottom[0]), "board_bounds": community_bounds(blinds, count),
        "positions": [seat.position for seat in ordered],
        "labels": [seat.name.text for seat in ordered],
        "acting": lit[0] if len(lit) == 1 else None,
    }



def read_table(ocr_lines, image):
    lines = [
        TextLine(row["text"].strip(), *row["bounds"])
        for row in ocr_lines
        if isinstance(row.get("text"), str)
        and len(row.get("bounds", [])) == 4
    ]
    has_domain = any(DOMAIN.search(line.text) and line.y < 0.20 for line in lines)
    blinds = [line for line in lines if BLINDS.search(line.text) and 0.27 < line.y < 0.72]
    if len(blinds) != 1 or not (has_domain or any(line.text.upper() == "LEAVE SEAT" for line in lines)):
        return None
    board_visible = has_board(image, blinds[0])
    seats = seat_labels(lines)
    moves = {}
    totals = {}
    chips = {}
    for line in lines:
        if not 0.25 < line.y < 0.80:
            continue
        match = ACTION.fullmatch(line.text)
        is_total = NUMBER.fullmatch(line.text)
        if not (match or is_total):
            continue
        seat = nearby_seat(line, seats)
        if not seat:
            continue
        color = pill_color(image, line)
        if match and color == "light":
            action = next(verb for prefix, verb in VERBS.items() if match["move"].lower().startswith(prefix))
            amount = match["amount"]
            if amount:
                action += (" to " if match["move"].lower().startswith("rais") else " ") + amount
            moves[seat.position] = (seat.name.text, action)
        if is_total and color == "chips":
            totals[seat.position] = (seat.name.text, f"has {line.text} committed")
            chips[seat.position] = (seat.name.text, Decimal(line.text.replace(",", "")))

    posts = ()
    if not board_visible and not moves and len(chips) == 2 and 2 <= len(seats) <= 6:
        size = BLINDS.search(blinds[0].text)
        small = Decimal(size["small"].replace(",", ""))
        big = Decimal(size["big"].replace(",", ""))
        ordered = sorted(chips.items(), key=lambda entry: entry[1][1])
        collected = any(
            0.45 < line.x < 0.55 and 0.139 < blinds[0].y - line.y < 0.165
            and NUMBER.fullmatch(line.text) and Decimal(line.text.replace(",", "")) > 0
            for line in lines
        )
        if 0 < small < big and [entry[1][1] for entry in ordered] == [small, big] and not collected:
            if all(cards_visible(image, seat) for seat in seats):
                posts = tuple(ordered)
    hero = [seat for seat in seats if seat.side == "bottom"]
    hole_bounds = None
    if len(hero) == 1:
        seat = hero[0]
        hero_turn = hero_seat_is_lit(image, seat.name.left, seat.name.top)
        if cards_visible(image, seat):
            hole_bounds = hero_card_bounds(seat)
    else:
        hero_turn = any(.73 < line.y < .815 and line.x > .74 and line.text.upper() == "YOUR TURN"
                        for line in lines)
    count = visible_board_count(image, blinds[0])
    count = count if bool(count) == board_visible else None
    betting = visible_betting(lines, blinds[0], seats, chips, image, count)
    call = visible_call_amount(lines) if hero_turn else None
    spot = {**betting, "call_amount": call} if betting and hero_turn and call is not None else None
    paused = any("paused the game" in line.text.casefold() for line in lines)
    return TableRead(totals | moves, board_visible, posts, hero_turn, spot, betting, paused,
                     count, community_bounds(blinds[0], count), hole_bounds)


class PokerNowFeed:
    def __init__(self):
        self.ocr = load_phone_ocr()
        self.activity_hand = object()
        self.hand_history = BettingHistory()
        self.street_events = deque()
        self.activity_board = (None, None)
        self.previous = {}
        self.sequence = 0
        self.deal_count = 0
        self.last_readable = 0
        self.is_hero_turn = False
        self.spot = None
        self.hole_view = None
        self.review = None
        self.decision_frame = None
        self.hand_blinds = ()
        self.pending_blinds = ()
        self.board_since_deal = False

    @property
    def events(self):
        return tuple((name, action) for _, name, action in self.street_events)

    def add_event(self, name, action):
        self.street_events.appendleft((self.activity_board[0], name, action))

    def clear(self):
        self.activity_hand = object()
        self.hand_history.round = None
        self.street_events.clear()
        self.activity_board = (None, None)
        self.previous.clear()
        self.is_hero_turn = False
        self.spot = None
        self.hole_view = None
        self.review = None
        self.decision_frame = None
        self.hand_blinds = ()
        self.pending_blinds = ()
        self.board_since_deal = False

    def read(self, jpeg):
        now = monotonic()
        if self.review and now > self.review[2]:
            self.review = None
        self.hole_view = None
        self.decision_frame = None
        self.activity_board = (None, None)
        with Image.open(io.BytesIO(jpeg)) as source:
            if source.height < source.width * 1.5:
                self.clear()
                return None
            image = source.convert("RGB")
        # The felt is a cheap gate before running OCR, unless reviewing the table log.
        red, green, blue = image.getpixel((round(image.width * 0.68), round(image.height * 0.37)))
        has_felt = green >= max(red, blue) + 12
        if not has_felt and not self.review:
            self.clear()
            return None
        lines = asyncio.run(self.ocr(jpeg))
        current = read_table(lines, image) if has_felt else None
        if self.review:
            sample, captured, _ = self.review
            restored = recover_visible_log(lines, sample)
            if restored:
                self.hand_history = restored
                self.spot = build_spot(deal_id=self.deal_count, tracked=restored.round,
                                       starting_stacks=restored.starts, **sample)
                if self.spot:
                    self.is_hero_turn = True
                    self.decision_frame = captured
                    return self.events
        if current is None:
            self.is_hero_turn = False
            self.spot = None
            if now - self.last_readable > 2.4 and not self.review:
                self.clear()
            return None
        self.last_readable = now
        previous_deal = self.deal_count
        events = self.update(current)
        if current.hole_bounds:
            self.hole_view = current.hole_bounds, ()
        if previous_deal != self.deal_count:
            self.review = None
            self.hand_history.round = None
        if current.opening_posts and current.betting and self.hand_history.round is None:
            self.hand_history.start(current.betting)
        tracked = self.hand_history.observe(current.betting)
        self.is_hero_turn = current.is_hero_turn
        self.spot = build_spot(deal_id=self.deal_count, tracked=tracked,
                               starting_stacks=self.hand_history.starts, **current.spot_data) if current.spot_data else None
        if self.spot:
            self.review = None
            self.decision_frame = jpeg
        elif current.spot_data and current.paused:
            self.review = current.spot_data, jpeg, now + 150
        else:
            self.review = None
        return events

    def update(self, current):
        self.activity_board = (current.board_count, current.board_bounds)
        self.sequence += 1
        self.board_since_deal |= current.board_visible
        signature = tuple((seat, value) for seat, (_, value) in current.opening_posts)
        if signature and (current.betting or signature == self.pending_blinds):
            if signature != self.hand_blinds or self.board_since_deal:
                self.activity_hand = object()
                self.street_events.clear()
                self.previous.clear()
                self.deal_count += 1
                self.hand_blinds = signature
                self.board_since_deal = False
                self.add_event("New hand", "Blinds posted")
                for blind, (seat, (name, amount)) in zip(("small blind", "big blind"), current.opening_posts):
                    self.add_event(name, f"posted {blind} {amount:g}")
                    self.previous[seat] = current.actions[seat][1], self.sequence
        self.pending_blinds = signature
        for seat, (name, action) in current.actions.items():
            seen = self.previous.get(seat)
            if seen is None or seen[0] != action or self.sequence - seen[1] > 3:
                self.add_event(name, action)
            self.previous[seat] = action, self.sequence
        self.previous = {seat: value for seat, value in self.previous.items() if self.sequence - value[1] <= 3}
        return self.events
