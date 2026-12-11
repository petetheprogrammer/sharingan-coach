"""Read the visible portrait Rebet poker table from PhoneUse frames."""

import asyncio
from collections import deque
from dataclasses import dataclass, replace
from decimal import Decimal
from io import BytesIO
import re

from PIL import Image

from poker_history import BettingHistory, BettingRound
from poker_now import TextLine
from poker_turn import ScreenSpot, screen_region


@dataclass(frozen=True)
class SeatLayout:
    x: float
    avatar_y: float
    stack_y: float
    wager_x: float
    wager_y: float


# Clockwise from the bottom-left seat on the iPhone portrait layout.
SEATS = (
    SeatLayout(.117, .782, .868, .322, .710),
    SeatLayout(.098, .595, .675, .230, .647),
    SeatLayout(.117, .375, .455, .254, .427),
    SeatLayout(.184, .200, .280, .305, .252),
    SeatLayout(.515, .139, .220, .514, .270),
    SeatLayout(.850, .201, .281, .712, .252),
    SeatLayout(.884, .372, .449, .747, .423),
    SeatLayout(.902, .595, .675, .763, .647),
)
BOARD_X = (.260, .386, .512, .637, .763)
POT_LABEL_BOUNDS = (.513, .581, .644, .609)
HOLE_BOUNDS = (.182, .713, .356, .831)
# Visible rank and suit corners for the bottom-left seat, at 960 x 2080.
HOLE_QUADS = tuple(tuple((x / 960, y / 2080) for x, y in corners) for corners in (
    ((185, 1497), (164, 1558), (213, 1575), (234, 1514)),
    ((251, 1550), (202, 1591), (233, 1630), (282, 1589)),
))
STREET_NAMES = {0: "Preflop", 3: "Flop", 4: "Turn", 5: "River"}
# Blind posts verified on these Rebet tables, keyed by the opening pot.
KNOWN_BLINDS = {75: (25, 50), 150: (50, 100), 243: (81, 162)}

AMOUNT = r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]*)\.[0-9]{2}"
MONEY = re.compile(rf"[$]?(?P<amount>{AMOUNT})[,.]?")
MOVE = re.compile(rf"(FOLD|CHECK|CALL|BET|RAISE|ALL[ -]IN)(?: +(?:TO +)?([$]?{AMOUNT}))?", re.I)
MOVES = {
    "fold": "Folded", "check": "Checked", "call": "Called",
    "bet": "Bet", "raise": "Raised", "all in": "Went all-in",
}
INACTIVE = {"away", "sit out", "sitting out"}


@dataclass(frozen=True)
class Seat:
    position: int
    name: str
    stack: int | None
    wager: int | None
    move: str
    move_amount: int | None
    dealt: bool
    away: bool
    acting: bool
    waiting: bool = False
    cards_visible: bool = False
    cards_dimmed: bool = False


@dataclass(frozen=True)
class Table:
    seats: tuple[Seat, ...]
    dealer: int | None
    board_count: int | None
    pot: int | None
    acting: int | None
    hero_turn: bool
    call_amount: int | None
    hero_verified: bool
    visible_raise: bool | None = None


def amount(text):
    match = MONEY.fullmatch(text.strip())
    return int(Decimal(match["amount"].replace(",", "")) * 100) if match else None


def show_amount(value):
    return f"{value // 100:,}.{value % 100:02d}"


def inside(lines, x, y, x_radius, y_radius):
    return [line for line in lines if abs(line.x - x) <= x_radius and abs(line.y - y) <= y_radius]


def unique(values):
    values = {value for value in values if value is not None}
    return next(iter(values)) if len(values) == 1 else None


def pixel(image, x, y):
    return image.getpixel((round(x * (image.width - 1)), round(y * (image.height - 1))))


def orange(rgb):
    red, green, blue = rgb
    return red >= 170 and red > green + 48 and green > blue + 14


def looks_like_rebet(image):
    if image.height < image.width * 1.75 or image.height > image.width * 2.36:
        return False
    if image.mode != "RGB":
        image = image.convert("RGB")
    felt_points = ((.49, .33), (.43, .68), (.63, .68), (.48, .75), (.48, .83))
    felt = sum(g > max(r, b) + 19 for r, g, b in (pixel(image, x, y) for x, y in felt_points))
    if felt < 3:
        return False
    # The orange ReBet wordmark stays at the top as the cards and controls change.
    return sum(orange(pixel(image, .252 + i * .010, .073 + j * .004))
               for i in range(16) for j in range(5)) >= 12


def light_patch(image, bounds, minimum, fraction):
    patch = screen_region(image, bounds).convert("L")
    return sum(patch.histogram()[minimum:]) >= patch.width * patch.height * fraction


def wager_chip_visible(image, layout):
    x, y = layout.wager_x, layout.wager_y
    patch = screen_region(image, (x - .039, y - .012, x + .039, y + .012))
    minimum = patch.width * patch.height * .20
    if sum(patch.convert("L").histogram()[165:]) >= minimum:
        return True
    return sum(
        (red >= 150 and red > max(green, blue) + 55)
        or (blue >= 125 and blue > max(red, green) + 45)
        for red, green, blue in patch.getdata()
    ) >= minimum


def board_cards(image):
    present = [
        light_patch(image, (x - .030, .484, x + .037, .495), 205, .69)
        for x in BOARD_X
    ]
    count = sum(present)
    return count if count in STREET_NAMES and present == [i < count for i in range(5)] else None


def community_bounds(count):
    return (BOARD_X[0] - .063, .476, BOARD_X[count - 1] + .063, .561) if count else None


def seat_outline(image, layout):
    return any(
        sum(orange(pixel(image, layout.x + offset, layout.stack_y + depth))
            for offset in (-.044, -.018, .018, .044)) >= 3
        for depth in (.021, .025)
    )


def occupied_plate(image, layout):
    def dark_gray(rgb):
        return 15 <= min(rgb) <= max(rgb) <= 65 and max(rgb) - min(rgb) <= 13

    return sum(dark_gray(pixel(image, layout.x + offset, layout.stack_y))
               for offset in (-.064, -.047, .047, .064)) >= 3


def card_visibility(image, position, layout):
    if position == 0:
        return light_patch(image, HOLE_BOUNDS, 175, .19), False
    samples = tuple(
        pixel(image, layout.x + offset, layout.avatar_y - depth)
        for offset in (-.055, -.034, -.012, .010, .031, .052)
        for depth in (.048, .057, .066)
    )
    visible = sum(red >= 108 and red > max(green, blue) + 40 for red, green, blue in samples) >= 5
    dimmed = sum(80 <= red < 160 and red > max(green, blue) + 29 for red, green, blue in samples) >= 8
    return visible, dimmed


def visible_seat(image, lines, position, layout):
    stack_lines = inside(lines, layout.x, layout.stack_y, .088, .017)
    stack = unique(amount(line.text) for line in stack_lines)
    if stack is None and not occupied_plate(image, layout):
        return None
    names = inside(lines, layout.x, layout.stack_y - .015, .091, .011)
    name = unique(line.text for line in names
                  if any(character.isalpha() for character in line.text)
                  and len(line.text) <= 32 and not MOVE.fullmatch(line.text)
                  and line.text.casefold() not in INACTIVE) or ""

    avatar = inside(lines, layout.x, layout.avatar_y, .095, .023)
    markers = {line.text.casefold().rstrip(".\u2026") for line in avatar}
    wager_lines = inside(lines, layout.wager_x, layout.wager_y, .052, .018)
    wager = unique(amount(line.text) for line in wager_lines)
    actions = [match for line in wager_lines + avatar if (match := MOVE.fullmatch(line.text))]
    moves = {match[1].casefold().replace("-", " ") for match in actions}
    move = "fold" if "fold" in markers else unique(moves) or ""
    move_amount = unique(amount(match[2]) for match in actions if match[2])
    if wager is None:
        if move == "check" or not wager_chip_visible(image, layout):
            wager = 0
    cards_visible, cards_dimmed = card_visibility(image, position, layout)
    return Seat(position, name, stack, wager, move, move_amount,
                move == "fold" or bool(wager) or cards_visible,
                bool(markers & INACTIVE), seat_outline(image, layout),
                waiting="waiting" in markers, cards_visible=cards_visible, cards_dimmed=cards_dimmed)


def dealer_locations(position):
    if position == 0:
        return [(.280, .866)]
    if position == 4:
        return [(.589, .265)]
    layout = SEATS[position]
    offset = .12 if position < 5 else -.12
    return [(layout.x + offset, layout.avatar_y + .022)]


def dealer_position(lines, seats):
    return unique(seat.position for seat in seats for line in lines
                  if (line.text.casefold() == "dealer"
                      or (seat.position in (0, 4) and line.text.casefold() == "deale"))
                  and any(abs(line.x - x) <= .059 and abs(line.y - y) <= .027
                          for x, y in dealer_locations(seat.position)))


def turn_controls(lines):
    return " ".join(line.text for line in lines if .878 < line.y < .957).upper()


def available_call(lines):
    text = turn_controls(lines)
    if re.search(r"\b(?:CHECK OR FOLD|SHOW|AUTO FOLD)\b", text):
        return None
    if not re.search(r"\b(?:FOLD|BET|RAISE|ALL[ -]IN)\b", text):
        return None
    calls = re.findall(rf"\bCALL\s+([$]?{AMOUNT})", text)
    if len(calls) == 1:
        return amount(calls[0])
    return 0 if not calls and re.search(r"\bCHECK\b", text) else None


def read_table(image, ocr_lines, hero_name):
    lines = [TextLine(row["text"].strip(), *row["bounds"])
             for row in ocr_lines if isinstance(row.get("text"), str) and len(row.get("bounds", ())) == 4]
    hero_labels = inside(lines, SEATS[0].x, SEATS[0].stack_y - .015, .10, .023)
    hero_verified = any(line.text.casefold() == hero_name.casefold() for line in hero_labels)
    seats = tuple(seat for index, layout in enumerate(SEATS)
                  if (seat := visible_seat(image, lines, index, layout)))
    if not seats or seats[0].position != 0 or len(seats) < 2:
        return None

    # The chip artwork can also contain digits. Read the separate total to its right.
    left, top, right, bottom = POT_LABEL_BOUNDS
    pot_lines = [line for line in lines if left <= line.left < line.x <= right and top <= line.y <= bottom]
    pot = unique(amount(line.text) for line in pot_lines)
    if pot is None:
        pot = unique(amount(item) for line in pot_lines for item in line.text.split())
    active = unique(seat.position for seat in seats if seat.acting)
    hero_turn = hero_verified and active == 0 and seats[0].dealt and seats[0].move != "fold"
    call = available_call(lines) if hero_turn else None
    can_raise = bool(re.search(r"\b(?:RAISE|BET|ALL[ -]IN)\b", turn_controls(lines))) if call is not None else None
    return Table(seats, dealer_position(lines, seats), board_cards(image), pot, active, hero_turn,
                 call, hero_verified, can_raise)


async def reread_regions(image, bounds_list, ocr, *, fold_labels=()):
    """Read small chip or seat labels without the angle of full-screen OCR."""
    crops = [(screen_region(image, bounds), bounds, False) for bounds in bounds_list]
    for bounds in fold_labels:
        crop = screen_region(image, bounds).convert("L").point(lambda value: 255 if value >= 150 else 0)
        crops.append((crop, bounds, True))
    sheet = Image.new("RGB", (max(crop.width for crop, _, _ in crops) * 2 + 20,
                             sum(crop.height * 2 + 20 for crop, _, _ in crops)), "#171717")
    blocks = []
    y = 10
    for crop, bounds, fold_only in crops:
        width, height = crop.width * 2, crop.height * 2
        sheet.paste(crop.resize((width, height), Image.Resampling.LANCZOS), (10, y))
        blocks.append((y, width, height, bounds, fold_only))
        y += height + 20
    data = BytesIO()
    sheet.save(data, "PNG")
    repaired = []
    for row in await ocr(data.getvalue()):
        x0, y0, x1, y1 = row["bounds"]
        top, bottom = y0 * sheet.height, y1 * sheet.height
        for y, width, height, (left, upper, right, lower), fold_only in blocks:
            if y <= top < bottom <= y + height:
                if fold_only and row["text"].strip().casefold() != "fold":
                    break
                repaired.append({"text": row["text"], "bounds": (
                    left + (x0 * sheet.width - 10) * (right - left) / width,
                    upper + (top - y) * (lower - upper) / height,
                    left + (x1 * sheet.width - 10) * (right - left) / width,
                    upper + (bottom - y) * (lower - upper) / height,
                )})
                break
    return repaired


def needs_reread(table, image, known_folds=()):
    bounds = []
    fold_labels = []
    if table is None or not table.hero_verified or table.seats[0].stack is None:
        bounds.append((.032, .838, .201, .880))
    if table:
        if table.pot is None and table.acting is not None:
            bounds.append(POT_LABEL_BOUNDS)
        if table.hero_turn and table.call_amount is None:
            bounds.append((.025, .877, .975, .942))
        for seat in table.seats:
            layout = SEATS[seat.position]
            if (table.acting is not None and not seat.acting and seat.cards_dimmed
                    and seat.move != "fold" and seat.position not in known_folds):
                # Remove the avatar picture behind Rebet's white FOLD label.
                fold_labels.append((layout.x - .053, layout.avatar_y - .021,
                                    layout.x + .053, layout.avatar_y + .025))
            if table.board_count == 0 and not seat.dealt and not (seat.away or seat.waiting):
                bounds.append((layout.x - .069, layout.avatar_y - .003,
                               layout.x + .069, layout.avatar_y + .027))
            if seat.stack is None and seat.position != 0:
                bounds.append((layout.x - .081, layout.stack_y - .012,
                               layout.x + .081, layout.stack_y + .010))
            if seat.wager is None:
                x, y = layout.wager_x, layout.wager_y
                bounds.append((x - .045, y - .012, x + .045, y + .012))
            if table.dealer is None and table.board_count == 0:
                for x, y in dealer_locations(seat.position):
                    marker = (x - .048, y - .016, x + .048, y + .016)
                    if light_patch(image, marker, 179, .23):
                        bounds.append(marker)
    return bounds, fold_labels


def opening_blinds(table, seen_dealt=()):
    """Confirm the dealt-in seats while both original blind posts are visible."""
    if not table.hero_verified or table.board_count != 0:
        return None
    seats = tuple(seat for seat in table.seats if seat.dealt or seat.position in seen_dealt)
    if (len(seats) < 2 or any(seat not in seats and (not (seat.away or seat.waiting) or seat.wager != 0)
                             for seat in table.seats)
            or any(seat.stack is None for seat in seats)):
        return None
    positions = tuple(seat.position for seat in seats)
    if 0 not in positions:
        return None
    if table.dealer is None:
        # When the dealer marker is covered, the first actor and the two
        # adjacent blind piles establish the order of the opening seats.
        if (table.acting not in positions or any(seat.move for seat in seats)
                or sum(seat.wager != 0 for seat in seats) != 2):
            return None
        first_actor = positions.index(table.acting)
        sb, bb = (first_actor - 2) % len(seats), (first_actor - 1) % len(seats)
        if seats[sb].wager == 0 or seats[bb].wager == 0:
            return None
        dealer = sb if len(seats) == 2 else (sb - 1) % len(seats)
    elif table.dealer in positions:
        dealer = positions.index(table.dealer)
        sb = dealer if len(seats) == 2 else (dealer + 1) % len(seats)
        bb = (sb + 1) % len(seats)
    else:
        return None
    small, big = seats[sb].wager, seats[bb].wager
    if (small is not None and big is not None and 0 < small < big
            and all(seat.wager is not None for seat in seats)
            and table.pot in (0, small + big)
            and (table.pot or sum(bool(seat.wager) for seat in seats) == 2)):
        return seats, dealer, sb, bb

    # Both blind piles must be visible even if one label is unreadable.
    if not table.pot or small == 0 or big == 0:
        return None
    first = (bb + 1) % len(seats)
    at_first_turn = (
        table.acting == positions[first] and not any(seat.move for seat in seats)
        and all(seat.wager == 0 for index, seat in enumerate(seats) if index not in (sb, bb))
    )
    # A full big blind to call on our first turn rules out any earlier raise.
    # Without complete evidence of who was dealt in, wait for the next opening.
    before_blinds = positions[first:] + positions[:first]
    before_blinds = before_blinds[:before_blinds.index(positions[sb])]
    hero_first_call = (
        table.hero_turn and table.call_amount is not None
        and 0 in before_blinds and seats[0].wager == 0
        and all(seat in seats or seat.waiting for seat in table.seats)
        and all(seat.stack > 0 and seat.move not in ("raise", "bet", "all in") for seat in seats)
        and all(seat.wager == 0 or seat.position in before_blinds[:before_blinds.index(0)]
                for index, seat in enumerate(seats) if index not in (sb, bb))
    )
    if not (at_first_turn or hero_first_call):
        return None

    # At the opening, the pot and either readable blind establish the other blind.
    implied_small = table.pot - big if big is not None else None
    candidates = {(value, table.pot - value) for value in (small, implied_small)
                  if value is not None and 0 < value < table.pot - value}
    known = KNOWN_BLINDS.get(table.pot)
    if known is not None:
        candidates.add(known)
    if not candidates and small is None and big is None and at_first_turn and table.hero_turn:
        call = table.call_amount
        if call is not None and 0 < call < seats[0].stack:
            # Before anyone acts, Call is the big blind less the hero's own post.
            low, remainder = divmod(table.pot - call, 2 if sb == 0 else 1)
            high = table.pot - low
            if remainder == 0 and 0 < low < high:
                candidates.add((low, high))
    if table.hero_turn and table.call_amount is not None:
        candidates = {(low, high) for low, high in candidates
                      if min(seats[0].stack, high - (low if sb == 0 else 0)) == table.call_amount}
    if known in candidates:
        small, big = known
    elif len(candidates) == 1:
        small, big = candidates.pop()
    else:
        return None
    if not at_first_turn and table.call_amount != big:
        return None

    opening = tuple(
        replace(seat, wager=small if index == sb else big)
        if index in (sb, bb) or seat.wager != 0 else seat
        for index, seat in enumerate(seats)
    )
    return opening, dealer, sb, bb


def observed_betting_round(history, table, seats, folded):
    """Recover an exact snapshot when the visible wagers establish the raise increment."""
    current = tuple(seat.wager for seat in seats)
    if any(value is None for value in current):
        return None
    stacks = tuple(seat.stack for seat in seats)
    before = tuple(start - stack - paid for start, stack, paid in zip(history.starts, stacks, current))
    collected = table.pot if table.board_count else 0
    if min(before) < 0 or sum(before) != collected:
        return None
    if any(not seat.dealt and stacks[index] > 0 and index not in folded
           for index, seat in enumerate(seats)):
        return None

    big = history.blinds[1]
    wager = max(current)
    if table.board_count:
        # A single positive contribution is the opening bet.
        if sum(value > 0 for value in current) > 1:
            return None
        last_raise = max(big, wager)
    else:
        if sum(value > big for value in current) > 1 or wager < big:
            return None
        last_raise = max(big, wager - big)
    can_act = frozenset(index for index, stack in enumerate(stacks) if stack > 0) - folded
    return BettingRound(table.board_count, before, current, can_act, 0, last_raise, (), folded)


def opening_sample(opening):
    seats, dealer, sb, bb = opening
    small, big = seats[sb].wager, seats[bb].wager
    forced = [small if index == sb else big if index == bb else 0 for index in range(len(seats))]
    return {
        "positions": tuple(seat.position for seat in seats), "small": small, "big": big, "dealer": dealer,
        "commitments": forced,
        "remaining": [seat.stack + seat.wager - blind for seat, blind in zip(seats, forced)],
        "board_count": 0, "collected": 0, "live_seats": [True] * len(seats),
    }


class RebetFeed:
    def __init__(self, ocr, hero_name="Hero"):
        self.ocr = ocr
        self.hero_name = hero_name
        self.deal = 0
        self.clear()

    def clear(self):
        self.activity_hand = object()
        self.history = BettingHistory(allow_all_in=True)
        self.street_events = deque()
        self.activity_board = (None, None)
        self.names = {}
        self.last_moves = {}
        self.last_wagers = {}
        self.folds = set()
        self.dealer = None
        self.street = None
        self.awaiting_deal = False
        self.seen_dealt = set()
        self.deal_candidate = None
        self.pending_deal = None
        self.spot = None
        self.hole_view = None
        self.decision_frame = None
        self.status = "Rebet \u2022 Looking for your seat"

    @property
    def events(self):
        return tuple((name, action) for _, name, action in self.street_events)

    def add_event(self, name, action):
        self.street_events.appendleft((self.activity_board[0], name, action))

    async def read_frame(self, jpeg, image):
        lines = await self.ocr(jpeg)
        table = read_table(image, lines, self.hero_name)
        bounds, fold_labels = needs_reread(table, image, self.folds)
        if bounds or fold_labels:
            extra = await reread_regions(image, bounds, self.ocr, fold_labels=fold_labels)
            if extra:
                table = read_table(image, lines + extra, self.hero_name)
        return table

    def read(self, jpeg):
        self.spot = None
        self.decision_frame = None
        with Image.open(BytesIO(jpeg)) as frame:
            table = asyncio.run(self.read_frame(jpeg, frame.convert("RGB")))
        return self.observe_table(table, jpeg)

    def observe_table(self, table, jpeg):
        self.spot = None
        self.hole_view = None
        self.decision_frame = None
        if table is None:
            self.activity_board = (None, None)
            self.status = "Rebet \u2022 Looking for your seat"
            return None
        after_board = self.street not in (None, 0)
        opening = opening_blinds(table) if table.board_count == 0 and (after_board or table.dealer is None) else None
        if after_board and table.board_count == 0 and opening is None:
            # A disappearing board alone is not evidence of a new hand.
            blind_total = table.pot in KNOWN_BLINDS or (self.history.blinds and table.pot == sum(self.history.blinds))
            if not blind_total:
                self.activity_board = (None, None)
                self.status = "Rebet \u2022 Waiting for a clear view of the board"
                return self.activity(replace(table, board_count=None))
        if table.dealer is None and opening is not None:
            seats, dealer, _, _ = opening
            table = replace(table, dealer=seats[dealer].position)
        new_deal = table.board_count == 0 and (
            after_board
            or (self.dealer is not None and table.dealer is not None and self.dealer != table.dealer)
            or (self.seen_dealt and table.acting is None and not table.pot
                and all(seat.wager == 0 and not seat.dealt for seat in table.seats))
        )
        if new_deal:
            self.clear()
            self.awaiting_deal = True
        self.activity_board = (table.board_count, community_bounds(table.board_count))
        if table.dealer is not None:
            self.dealer = table.dealer
        if table.board_count is not None and self.street != table.board_count:
            self.last_moves.clear()
            self.last_wagers.clear()
            self.street = table.board_count
        for seat in table.seats:
            if seat.name:
                self.names[seat.position] = seat.name
        if table.hero_verified:
            self.names[0] = self.hero_name
        # The board can clear while the last hand's cards and fold badges remain.
        opening_visible = table.board_count == 0 and table.acting is not None and table.pot is not None
        if self.history.seats or opening_visible:
            self.seen_dealt.update(seat.position for seat in table.seats if seat.dealt)
        if not self.history.seats and (opening_visible or self.pending_deal is not None):
            self.confirm_deal(table)
        if self.history.seats:
            table = self.verify_wagers(table)
        if (self.awaiting_deal and table.board_count == 0 and len(self.seen_dealt) >= 2
                and table.acting is not None and sum(bool(seat.wager) for seat in table.seats) >= 2):
            self.add_event("New hand", "Preflop")
            self.awaiting_deal = False
        self.read_actions(table)
        if self.history.seats and self.seen_dealt <= set(self.history.seats):
            self.track(table, jpeg)

        hero = table.seats[0]
        if (table.hero_verified and hero.cards_visible and 0 not in self.folds
                and not hero.away and not hero.waiting and (not self.awaiting_deal or opening_visible)):
            self.hole_view = HOLE_BOUNDS, HOLE_QUADS
        title = "Your turn" if table.hero_turn else "Following visible actions"
        if table.hero_verified and not table.hero_turn:
            if table.seats[0].waiting:
                title = "Waiting to be dealt in"
            elif table.seats[0].away:
                title = "Sitting out \u00b7 Tap I'm Back in Rebet to rejoin."
        if table.hero_turn and not self.spot:
            if table.call_amount is None:
                title += " \u00b7 Waiting for Rebet's action buttons."
            elif not self.history.seats or not self.seen_dealt <= set(self.history.seats):
                if table.board_count:
                    title += " \u00b7 Opening unverified. Watching for the next deal."
                else:
                    title += " \u00b7 Waiting to confirm the seats and blinds from a new deal."
            elif len(self.history.seats) > 6:
                title += " \u00b7 Waiting for a verified betting state."
            else:
                title += " \u00b7 Waiting for a verified betting history."
        self.status = f"Rebet \u2022 {title}"
        return self.activity(table)

    def confirm_deal(self, table):
        opening = opening_blinds(table, self.seen_dealt)
        fingerprint = None
        if opening is not None:
            seats, dealer, sb, bb = opening
            positions = tuple(seat.position for seat in seats)
            if self.seen_dealt <= set(positions):
                starts = tuple(seat.stack + seat.wager for seat in seats)
                fingerprint = positions, dealer, seats[sb].wager, seats[bb].wager, starts
        repeated = fingerprint is not None and fingerprint == self.deal_candidate
        if self.pending_deal is not None and self.track_pending_deal(table, repeated):
            return
        if repeated:
            self.start_hand(opening)
        elif fingerprint is not None:
            history = BettingHistory(allow_all_in=True)
            history.start(opening_sample(opening))
            self.deal_candidate = fingerprint
            self.pending_deal = opening, history

    def track_pending_deal(self, table, repeated):
        """Keep following bets after the first good opening read while it is being verified."""
        opening, history = self.pending_deal
        positions, dealer = history.seats, history.dealer
        small, big = history.blinds
        seats = tuple(seat for seat in table.seats if seat.position in positions)
        count = table.board_count
        previous = history.round
        if (previous is None or count is None or table.pot is None or table.acting not in positions
                or (count == 0 and table.pot not in (0, small + big))
                or table.dealer not in (None, positions[dealer])
                or tuple(seat.position for seat in seats) != positions
                or not self.seen_dealt <= set(positions)
                or any(seat.dealt and seat.position not in positions for seat in table.seats)
                or any(seat.stack is None or (count != previous.board_count and seat.wager is None) for seat in seats)):
            return False
        folded = frozenset(i for i, seat in enumerate(seats) if seat.position in self.folds or seat.move == "fold")
        tracked = history.observe({
            "positions": positions, "small": small, "big": big, "dealer": dealer,
            "remaining": [seat.stack for seat in seats], "commitments": [seat.wager or 0 for seat in seats],
            "board_count": count, "collected": table.pot if count else 0,
            "acting": positions.index(table.acting), "folded": folded,
        })
        if tracked is None:
            return False
        checked_call = table.hero_turn and table.call_amount is not None
        if checked_call and min(seats[0].stack, max(tracked.current) - tracked.current[0]) != table.call_amount:
            history.round = previous
            return False
        if repeated or checked_call:
            events = [event for event in self.street_events if event[1] != "New hand"] if len(tracked.actions) > 2 else ()
            earlier_folds = self.folds.intersection(positions)
            self.start_hand(opening, verified=history)
            self.street_events.extendleft(reversed(events))
            self.folds.update(earlier_folds)
        return True

    def verify_wagers(self, table):
        """Use the verified per-seat balances to read the cents on visible chip piles."""
        if table.board_count == 0 and table.pot in (0, sum(self.history.blinds)):
            before = (0,) * len(self.history.seats)
        else:
            previous = self.history.round
            if (not previous or table.board_count != previous.board_count
                    or table.pot != sum(previous.before)):
                return table
            before = previous.before
        saved = dict(zip(self.history.seats, zip(self.history.starts, before)))
        seats = list(table.seats)
        for index, seat in enumerate(seats):
            if seat.stack is None or seat.position not in saved:
                continue
            start, prior = saved[seat.position]
            wager = start - prior - seat.stack
            if wager > 0 and (seat.wager != 0 or seat.move):
                seats[index] = replace(seat, wager=wager)
        return replace(table, seats=tuple(seats))

    def label(self, position):
        return self.names.get(position, f"Seat {position + 1}")

    def start_hand(self, opening, verified=None):
        seats, dealer, sb, bb = opening
        self.deal += 1
        self.awaiting_deal = False
        self.pending_deal = None
        self.street_events.clear()
        self.folds.clear()
        self.last_moves.clear()
        self.last_wagers.clear()
        if verified is None:
            self.history.start(opening_sample(opening))
        else:
            self.history = verified
        self.street_events.appendleft((0, "New hand", "Blinds posted"))
        for role, index in (("small blind", sb), ("big blind", bb)):
            seat = seats[index]
            self.last_wagers[seat.position] = seat.wager
            self.street_events.appendleft((0, self.label(seat.position), f"Posted {role} {show_amount(seat.wager)}"))

    def read_actions(self, table):
        for seat in table.seats:
            if seat.move == "fold":
                if seat.position in self.folds:
                    continue
                self.folds.add(seat.position)
            wager_changed = (seat.wager or 0) > self.last_wagers.get(seat.position, 0)
            if seat.move and (seat.move != self.last_moves.get(seat.position) or wager_changed):
                value = seat.move_amount or seat.wager
                action = MOVES[seat.move]
                if value and seat.move not in ("check", "fold"):
                    action += f" {show_amount(value)}"
                self.add_event(self.label(seat.position), action)
                self.last_moves[seat.position] = seat.move
            elif wager_changed:
                self.add_event(self.label(seat.position), f"Committed {show_amount(seat.wager)}")
            if wager_changed:
                self.last_wagers[seat.position] = seat.wager

    def track(self, table, jpeg):
        positions = self.history.seats
        by_position = {seat.position: seat for seat in table.seats}
        if table.acting not in positions or table.board_count is None or table.pot is None:
            return
        replay = self.history.round
        if replay:
            # A folded player's chips remain in the hand after their seat disappears.
            for index in replay.folded:
                position = positions[index]
                if position not in by_position:
                    stack = self.history.starts[index] - replay.before[index] - replay.current[index]
                    wager = replay.current[index] if table.board_count == replay.board_count else 0
                    by_position[position] = Seat(position, "", stack, wager, "fold", None, True, False, False)
        if any(position not in by_position for position in positions):
            return
        seats = [by_position[position] for position in positions]
        small, big = self.history.blinds
        dealer = self.history.dealer
        if (table.dealer not in (None, positions[dealer])
                or any(seat.stack is None for seat in seats)
                or (table.board_count == 0 and table.pot not in (0, small + big))):
            return
        collected = table.pot if table.board_count else 0
        folded = frozenset(index for index, seat in enumerate(seats) if seat.position in self.folds)
        tracked = None
        if replay and (table.board_count == replay.board_count or all(seat.wager is not None for seat in seats)):
            sample = {
                "positions": positions, "small": small, "big": big, "dealer": dealer,
                "commitments": [seat.wager or 0 for seat in seats], "remaining": [seat.stack for seat in seats],
                "board_count": table.board_count, "collected": collected,
                "acting": positions.index(table.acting), "folded": folded,
            }
            tracked = self.history.observe(sample)
            actor = replay.actor
            if (tracked is None and actor is not None and replay.board_count == table.board_count
                    and sample["acting"] != actor and not seats[actor].cards_visible
                    and all(seat.stack == start - prior - paid
                            for seat, start, prior, paid in zip(seats, self.history.starts, replay.before, replay.current))):
                # A new turn highlight can appear before the previous actor's chips update.
                after_fold = replay.apply(replay.current[actor], fold=True)
                if after_fold and after_fold.actor == sample["acting"]:
                    tracked = self.history.observe({**sample, "folded": folded | {actor}})
                    if tracked:
                        folded = tracked.folded
                        position = positions[actor]
                        self.folds.add(position)
                        self.last_moves[position] = "fold"
                        self.add_event(self.label(position), "Folded")
        if not table.hero_turn or table.call_amount is None:
            return
        wide = len(positions) > 6
        if wide and tracked is None:
            tracked = observed_betting_round(self.history, table, seats, folded)
        if (not tracked or tracked.actor != 0 or 0 in tracked.folded
                or min(seats[0].stack, max(tracked.current) - tracked.current[0]) != table.call_amount):
            return
        if wide:
            request = self.multiway_state(seats, tracked)
        else:
            request = {
                "hand_id": f"rebet-{self.deal}", "small_blind": small, "big_blind": big,
                "button_seat": dealer, "hero_seat": 0,
                "players": [{"seat": index, "stack_start": stack} for index, stack in enumerate(self.history.starts)],
                "history": list(tracked.actions),
                "options": {"include_probs": True, "sample": False, "search": False},
            }
        count = table.board_count
        self.spot = ScreenSpot(request, HOLE_BOUNDS, community_bounds(count), count, table.call_amount,
                               table="rebet", amount_scale=100, hole_quads=HOLE_QUADS,
                               engine="poker_calculations" if wide else "sharingan",
                               visible_raise=table.visible_raise if wide else None)
        self.decision_frame = jpeg

    def multiway_state(self, seats, tracked):
        dealer = self.history.dealer
        small, big = self.history.blinds
        count = len(seats)
        opener = (dealer + (1 if tracked.board_count else 3)) % count
        spent = [prior + paid for prior, paid in zip(tracked.before, tracked.current)]
        return {
            "players": [{"seat": index, "stack": seat.stack, "folded": index in tracked.folded,
                         "committedThisStreet": tracked.current[index], "totalCommittedHand": spent[index]}
                        for index, seat in enumerate(seats)],
            "phase": STREET_NAMES[tracked.board_count].lower(),
            "pot": sum(spent), "currentBet": max(tracked.current), "buttonSeat": dealer,
            "smallBlind": small, "bigBlind": big, "actingIndex": tracked.actor,
            "lastRaiseIncrement": tracked.min_raise, "streetOpeningIndex": opener,
            "actedThisStreet": [index not in tracked.pending for index in range(count)],
        }

    def activity(self, table):
        status = STREET_NAMES.get(table.board_count, "Reading cards")
        if table.pot is not None:
            status += f" \u00b7 Pot {show_amount(table.pot)}"
        rows = [("Rebet", status)]
        if self.history.seats and self.seen_dealt <= set(self.history.seats):
            count = len(self.history.seats)
            engine = "Poker-Calculations" if count > 6 else "SHARINGAN-2"
            rows.append(("Engine", f"{engine} \u00b7 {count} dealt in"))
        if table.acting is not None:
            rows.append(("To act", "You" if table.hero_turn else self.label(table.acting)))
        hero_stack = table.seats[0].stack
        if hero_stack is not None:
            rows.append((self.label(0), f"Stack {show_amount(hero_stack)}"))
        return tuple(rows) + self.events
