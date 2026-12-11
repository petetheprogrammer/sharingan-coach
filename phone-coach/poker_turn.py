"""Reconstruct Poker Now decision points from independently visible table facts."""

from dataclasses import dataclass
from io import BytesIO
import json

from PIL import Image, ImageChops

from bridge import LocalServiceError, decide
from card_reader import read_cards
from poker_calculations import decide as decide_multiway


def screen_region(image, bounds):
    width, height = image.size
    return image.crop(tuple(round(value * size) for value, size in zip(bounds, (width, height, width, height))))


def hero_seat_is_lit(image, left, top):
    plate = screen_region(image, (left + .125, top + .002, left + .198, top + .025))
    white = sum(plate.convert("L").histogram()[215:])
    return white > plate.width * plate.height * .73


@dataclass(frozen=True)
class ScreenSpot:
    request: dict
    hole_bounds: tuple
    board_bounds: tuple | None
    board_count: int
    call_amount: int
    alternatives: tuple = ()
    table: str = "pokernow"
    amount_scale: int = 1
    hole_quads: tuple = ()
    engine: str = "sharingan"
    visible_raise: bool | None = None

    @property
    def key(self):
        return self.table + ":" + json.dumps((self.request, self.alternatives, self.visible_raise), sort_keys=True, separators=(",", ":"))

    def same_turn_view(self, confirmed_jpeg, new_jpeg):
        if self.table != "pokernow":
            return False
        hero_left = self.hole_bounds[0] + .010
        hero_top = self.hole_bounds[1] + .067
        with Image.open(BytesIO(new_jpeg)) as new, Image.open(BytesIO(confirmed_jpeg)) as confirmed:
            if new.size != confirmed.size or not hero_seat_is_lit(new, hero_left, hero_top):
                return False
            regions = (
                (self.hole_bounds, (80, 30)),
                ((.166, hero_top - .332, .840, hero_top - .251), (140, 32)),
                ((.401, hero_top - .378, .604, hero_top - .330), (80, 24)),
                ((.080, hero_top + .064, .919, hero_top + .090), (160, 18)),
            )
            for bounds, size in regions:
                before = screen_region(confirmed, bounds).convert("L").resize(size)
                after = screen_region(new, bounds).convert("L").resize(size)
                histogram = ImageChops.difference(before, after).histogram()
                if sum(histogram[21:]) > before.width * before.height * .022:
                    return False
        return True

    def solve(self, jpeg):
        hole, board = read_cards(jpeg, self.hole_bounds, self.board_bounds, self.board_count,
                                 hole_quads=self.hole_quads)
        if self.engine == "poker_calculations":
            players = [{**player, "holeCards": hole if index == 0 else []}
                       for index, player in enumerate(self.request["players"])]
            state = {**self.request, "players": players, "communityCards": board}
            result = decide_multiway(state, self.call_amount, self.visible_raise)
            return {**result, "screen_cards": (hole, board), "amount_scale": self.amount_scale}

        request = {**self.request, "hole_cards": hole, "board": board}

        def get_decision(data):
            result = decide(data)
            legal = result.get("legal", {})
            call = (legal.get("call") or {}).get("added")
            expected = call == self.call_amount if self.call_amount else legal.get("check")
            if not expected or result.get("source") == "fallback":
                raise LocalServiceError("The reconstructed betting history did not match the available moves.")
            return result

        if self.alternatives:
            variants = [(label, get_decision({**request, "history": history}))
                        for label, history in self.alternatives]
            first = variants[0][1]
            agreed = all(result["action"] == first["action"] for _, result in variants)
            return {
                **first, "action": first["action"] if agreed else None, "probs": [],
                "screen_cards": (hole, board),
                "history_note": "Assuming one minimum preflop raise",
                "choices": [(label, result["action"], result["probs"]) for label, result in variants],
            }
        return {**get_decision(request), "screen_cards": (hole, board), "amount_scale": self.amount_scale}


def in_order(seats, after):
    return [(after + step) % seats for step in range(1, seats + 1)]


def round_actions(order, commitments, initial, already_bet):
    """Replay one action per seat with independently read ending contributions."""
    moves = []
    target = already_bet
    for seat in order:
        chips = commitments[seat]
        prior = initial[seat]
        if chips < target or chips < prior:
            return None
        if chips == prior:
            move = {"seat": seat, "type": "check"}
        elif chips == target:
            move = {"seat": seat, "type": "call"}
        else:
            move = {"seat": seat, "type": "raise" if target else "bet", "to": chips}
        target = max(target, chips)
        moves.append(move)
    return moves, target


def preflop_actions(order, commitments, initial, big):
    # A hero with only forced chips showing is still facing their first preflop action.
    hero = 0
    current = order.index(hero)
    if commitments[hero] != initial[hero]:
        return None
    if any(commitments[seat] != initial[seat] for seat in order[current + 1:]):
        return None
    return round_actions(order[:current], commitments, initial, big)


def postflop_actions(order, commitments, zeros):
    # A zero-contribution hero can face their first action or a bet after checking.
    current = order.index(0)
    if commitments[0] != 0:
        return None
    candidates = []
    if all(commitments[seat] == 0 for seat in order[current + 1:]):
        first = round_actions(order[:current], commitments, zeros, 0)
        if first is not None:
            candidates.append(first)
    if any(commitments[seat] for seat in order[current + 1:]):
        for first_bet in range(current + 1, len(order)):
            bettor = order[first_bet]
            if not commitments[bettor]:
                continue
            prefix = [{"seat": seat, "type": "check"} for seat in order[:first_bet]]
            after_bet = order[first_bet:] + order[:current]
            tail = round_actions(after_bet, commitments, zeros, 0)
            if tail is not None:
                actions, target = tail
                candidates.append((prefix + actions, target))
    return candidates[0] if len(candidates) == 1 else None


def build_spot(*, small, big, dealer, remaining, commitments, live_seats,
               collected, call_amount, board_count, hole_bounds, board_bounds, deal_id,
               positions=None, labels=None, acting=None, tracked=None, starting_stacks=()):
    """Accept a spot when the table establishes the sequence or a named set of alternatives."""
    players = len(remaining)
    if acting is not None and acting != 0:
        return None
    if positions is not None and len(set(positions)) != players:
        return None
    if not (2 <= players <= 6 and 0 <= dealer < players and 0 < small < big):
        return None
    if len(commitments) != players or min(remaining) <= 0 or min(commitments) < 0:
        return None
    if not all(live_seats) or board_count not in (0, 3, 4, 5):
        return None
    sb = dealer if players == 2 else (dealer + 1) % players
    bb = (sb + 1) % players
    initial = [0] * players
    initial[sb], initial[bb] = small, big
    preflop = in_order(players, bb)
    blind_posts = [{"seat": sb, "type": "post_sb", "to": small},
                   {"seat": bb, "type": "post_bb", "to": big}]
    hypotheses = ()
    if tracked and tracked.actor == 0 and len(starting_stacks) == players:
        if max(tracked.current) - tracked.current[0] != call_amount:
            return None
        history = list(tracked.actions)
        starts = starting_stacks
    elif board_count == 0:
        if collected not in (0, None) or any(chips < forced for chips, forced in zip(commitments, initial)):
            return None
        replay = preflop_actions(preflop, commitments, initial, big)
        if replay is None or replay[1] - commitments[0] != call_amount:
            return None
        history = blind_posts + replay[0]
        starts = [left + committed for left, committed in zip(remaining, commitments)]
    else:
        one_minimum_raise = board_count == 3 and collected == players * (2 * big)
        if collected != players * big and not one_minimum_raise:
            return None
        postflop = in_order(players, dealer)
        replay = postflop_actions(postflop, commitments, [0] * players)
        if replay is None or replay[1] - commitments[0] != call_amount:
            return None
        starts = [left + committed + collected // players for left, committed in zip(remaining, commitments)]
        if one_minimum_raise:
            alternatives = []
            for index, raiser in enumerate(preflop):
                earlier = [{"seat": seat, "type": "call"} for seat in preflop[:index]]
                rest = [{"seat": seat, "type": "call"} for seat in preflop[index + 1:] + preflop[:index]]
                history = blind_posts + earlier + [{"seat": raiser, "type": "raise", "to": 2 * big}] + rest + replay[0]
                if raiser == 0:
                    label = "you raised"
                elif raiser == dealer:
                    label = "the button raised"
                elif raiser == sb:
                    label = "the small blind raised"
                elif raiser == bb:
                    label = "the big blind raised"
                else:
                    label = f"{labels[raiser] if labels else 'seat ' + str(raiser)} raised"
                alternatives.append((label, history))
            hypotheses = tuple(alternatives)
            history = []
        else:
            history = blind_posts + [
                {"seat": seat, "type": "check" if seat == bb else "call"} for seat in preflop
            ]
            for _ in range(board_count - 3):
                history += [{"seat": seat, "type": "check"} for seat in postflop]
            history += replay[0]

    request = {
        "hand_id": f"pokernow-{deal_id}",
        "small_blind": small, "big_blind": big, "button_seat": dealer, "hero_seat": 0,
        "players": [{"seat": number, "stack_start": stack} for number, stack in enumerate(starts)],
        "history": history,
        "options": {"include_probs": True, "sample": False, "search": False},
    }
    return ScreenSpot(request, hole_bounds, board_bounds, board_count, call_amount, hypotheses)