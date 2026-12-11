"""Local calculations from the installed Poker-Calculations library."""

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

import poker_calculations as pc

WORKER = Path(__file__).with_name("calculations.cjs")
LIBRARY = pc.ROOT / "dependencies" / "poker-calculations" / "node_modules" / "poker-calculations"


@dataclass(frozen=True)
class TableFacts:
    opponents: int | None = None
    pot: int | None = None
    call: int | None = None
    side_pot: bool = False

    @property
    def break_even(self):
        if self.side_pot or not self.pot or not self.call:
            return None
        return self.call / (self.pot + self.call)


def table_facts(reader, table):
    """Only quote a price when it matches a verified action at this turn."""
    history = reader.history
    state = history.round
    spot = reader.spot
    if spot and spot.engine == "poker_calculations":
        players = spot.request["players"]
        spent = [p["totalCommittedHand"] for p in players]
        stacks = [p["stack"] for p in players]
        folded = {i for i, p in enumerate(players) if p["folded"]}
    elif (
        state
        and state.actor is not None
        and table.board_count == state.board_count
        and table.acting == history.seats[state.actor]
        and not reader.awaiting_deal
    ):
        folded = state.folded
        if {history.seats[i] for i in folded} != reader.folds.intersection(history.seats):
            return TableFacts()
        spent = [a + b for a, b in zip(state.before, state.current)]
        stacks = [start - paid for start, paid in zip(history.starts, spent)]
        seen = {s.position: s.stack for s in table.seats}
        if any(i not in folded and seen.get(pos) != stacks[i] for i, pos in enumerate(history.seats)):
            return TableFacts()
    else:
        return TableFacts()
    opponents = len(stacks) - len(folded) - 1
    if 0 in folded or not 1 <= opponents <= 7:
        return TableFacts()
    if spot is None or not table.hero_turn:
        return TableFacts(opponents)
    # A short call or an existing all-in can create separate eligible pots.
    after = list(spent)
    after[0] += spot.call_amount
    side = after[0] < max(after) or any(
        i not in folded and not stack and spent[i] < max(after) for i, stack in enumerate(stacks) if i
    )
    return TableFacts(opponents, sum(spent), spot.call_amount, side)


def multiway_state(spot, hole, board):
    players = [
        {**p, "holeCards": list(hole) if i == 0 else []} for i, p in enumerate(spot.request["players"])
    ]
    return {**spot.request, "players": players, "communityCards": list(board)}


def _verified_move(spot, output, hole, board):
    """Keep the same stack, legal-action and visible-control checks as a fresh solve."""
    if not output:
        return None
    move, legal = output["decision"], output["legalActions"]
    state = spot.request
    actor = state["actingIndex"]
    call = min(legal["toCall"], state["players"][actor]["stack"])
    if actor != 0 or legal["actingIndex"] != actor or call != spot.call_amount:
        return None
    verb = move["action"]
    action = {"type": verb}
    if verb == "raise":
        if spot.visible_raise is False or not legal["canRaise"] or type(move["raiseBy"]) is not int:
            return None
        target = state["currentBet"] + move["raiseBy"]
        if not legal["minRaiseTo"] <= target <= legal["maxRaiseTo"]:
            return None
        action["to"] = target
    elif verb == "call" and legal["canCall"] and call > 0:
        action["added"] = call
    elif not (
        (verb == "check" and legal["canCheck"] and call == 0)
        or (verb == "fold" and legal["canFold"] and call > 0)
    ):
        return None
    return {
        "action": action,
        "source": "poker_calculations",
        "street": state["phase"],
        "legal": {"check": legal["canCheck"]},
        "dealt_in": len(state["players"]),
        "screen_cards": (list(hole), list(board)),
        "amount_scale": spot.amount_scale,
    }


def calculate_batch(spots, hole, board, *, odds=False):
    """One process per batch. A failed prediction never blocks the live solver."""
    if (
        len(hole) != 2
        or len(board) not in (0, 3, 4, 5)
        or len({*hole, *board}) != 2 + len(board)
        or any(s.engine != "poker_calculations" or s.board_count != len(board) for s in spots)
    ):
        raise ValueError("Unconfirmed cards or table")
    payload = {
        "cards": (hole, board) if odds else None,
        "states": [multiway_state(s, hole, board) for s in spots],
    }
    result = subprocess.run(
        [str(pc.RUNTIME), str(WORKER), str(LIBRARY)],
        input=json.dumps(payload),
        encoding="utf-8",
        capture_output=True,
        check=True,
        timeout=5,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    data = json.loads(result.stdout)
    moves = []
    for spot, raw in zip(spots, data["decisions"], strict=True):
        try:
            moves.append(_verified_move(spot, raw, hole, board))
        except (KeyError, IndexError, TypeError, ValueError):
            moves.append(None)
    return moves, data["stats"]
