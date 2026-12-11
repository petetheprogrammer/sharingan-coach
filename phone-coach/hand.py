"""Convert the editable hand details into an inference request."""

import re
import uuid


STREETS = {"Preflop": 0, "Flop": 3, "Turn": 4, "River": 5}
ACTIONS = {"post_sb", "post_bb", "fold", "check", "call", "bet", "raise", "all_in"}
SUITS = str.maketrans({"♣": "c", "♦": "d", "♥": "h", "♠": "s"})


def chips(text, label):
    if not re.fullmatch(r"[0-9]+", text.strip()):
        raise ValueError(f"Enter a whole number for {label}.")
    value = int(text)
    if value <= 0:
        raise ValueError(f"Enter a positive number for {label}.")
    return value


def seat(text, label):
    if text.strip() not in {"0", "1", "2", "3", "4", "5"}:
        raise ValueError(f"Choose seat 0 to 5 for {label}.")
    return int(text)


def cards(text, count, label):
    values = text.strip().translate(SUITS)
    tokens = re.split(r"[\s,]+", values) if values else []
    if len(tokens) != count:
        raise ValueError(f"Enter {count} cards for {label}.")
    result = []
    for token in tokens:
        token = re.sub("^10", "T", token)
        if not re.fullmatch(r"[2-9tjqka][cdhs]", token, re.IGNORECASE):
            raise ValueError(f'Card "{token}" is unclear. Use a rank and suit such as Ah or Td.')
        result.append(token[0].upper() + token[1].lower())
    return result


def actions(text):
    history = []
    for line_no, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        parts = line.split()
        if len(parts) not in (2, 3) or parts[1].lower() not in ACTIONS:
            raise ValueError(f"History line {line_no} needs a seat, an action, and an amount for bets or raises.")
        position, action = seat(parts[0], f"history line {line_no}"), parts[1].lower()
        if action in {"bet", "raise"} and len(parts) != 3:
            raise ValueError(f"Enter the total amount for the {action} on history line {line_no}.")
        row = {"seat": position, "type": action}
        if len(parts) == 3:
            if action in {"fold", "check"}:
                raise ValueError(f"History line {line_no} is a {action} and takes no amount.")
            row["to"] = chips(parts[2], f"history line {line_no}")
        history.append(row)
    return history


def make_request(fields, starting_stacks, history_text, history_confirmed):
    if not history_confirmed:
        raise ValueError("Confirm the betting history once you have reviewed the hand from the start.")
    if fields["street"] not in STREETS:
        raise ValueError("Choose the street shown in the capture.")
    hole = cards(fields["hole_cards"], 2, "your hole cards")
    board = cards(fields["board"], STREETS[fields["street"]], "the board")
    if len(set(hole + board)) != len(hole + board):
        raise ValueError("The same card appears twice. Check the hole cards and board.")
    small = chips(fields["small_blind"], "the small blind")
    big = chips(fields["big_blind"], "the big blind")
    if small >= big:
        raise ValueError("The small blind must be smaller than the big blind.")
    hero = seat(fields["hero_seat"], "your seat")
    button = seat(fields["button_seat"], "the button")
    players = [
        {"seat": position, "stack_start": chips(value, f"seat {position}'s starting stack")}
        for position, value in enumerate(starting_stacks)
        if value.strip()
    ]
    if len(players) < 2 or hero not in {player["seat"] for player in players}:
        raise ValueError("Enter the starting stacks for every player dealt in, including yourself.")
    return {
        "hand_id": uuid.uuid4().hex,
        "small_blind": small,
        "big_blind": big,
        "button_seat": button,
        "hero_seat": hero,
        "hole_cards": hole,
        "board": board,
        "players": players,
        "history": actions(history_text),
        "options": {"sample": False, "include_probs": True},
    }