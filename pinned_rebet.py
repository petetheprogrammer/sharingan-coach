"""Use Rebet's fixed bottom-left player position independently of label OCR."""
import re
from dataclasses import dataclass, replace

import rebet

from live_stats import TableFacts, table_facts
from precompute import forecasts
from rebet_betting import RebetHistory, has_free_fold, verified_spot


def _lines(rows):
    return [rebet.TextLine(row["text"].strip(), *row["bounds"])
            for row in rows if isinstance(row.get("text"), str) and len(row.get("bounds", ())) == 4]


def _read_table(image, rows, name):
    table = rebet.read_table(image, rows, name)
    if table is None or table.hero_verified:
        return table
    # read_table returns a table only if seat 0 exists and an opponent is present.
    # The seat's position establishes who we are. A turn still needs the highlight
    # and the actual controls. Never infer a stack, call amount or player count.
    hero = table.seats[0]
    turn = (table.acting == 0 and hero.dealt and hero.move != "fold"
            and not hero.away and not hero.waiting)
    lines = _lines(rows) if turn else ()
    call = rebet.available_call(lines) if turn else None
    can_raise = None
    if call is not None:
        can_raise = bool(re.search(r"\b(?:RAISE|BET|ALL[ -]IN)\b", rebet.turn_controls(lines)))
    return replace(table, hero_verified=True, hero_turn=turn, call_amount=call,
                   visible_raise=can_raise)


@dataclass(frozen=True)
class CardsOnly:
    board_count: int | None
    visible: bool
    status: str


def _cards_only(image, rows):
    hero = rebet.SEATS[0]
    avatar = rebet.inside(_lines(rows), hero.x, hero.avatar_y, .095, .023)
    markers = {line.text.casefold().rstrip(".…") for line in avatar}
    visible, _ = rebet.card_visibility(image, 0, hero)
    if "fold" in markers:
        status = "Hand folded · Watching for the next deal."
    elif markers & rebet.INACTIVE:
        status = "Sitting out"
    elif "waiting" in markers:
        status = "Waiting to be dealt in"
    elif visible:
        return CardsOnly(rebet.board_cards(image), True,
                         "Reading the table · Waiting for chip counts before showing advice.")
    else:
        status = "Waiting for cards · Watching the bottom-left seat."
    return CardsOnly(None, False, status)


class BottomLeftFeed(rebet.RebetFeed):
    """Used only after the live reader identifies the Rebet portrait layout."""

    def clear(self):
        super().clear()
        self.history = RebetHistory()
        self.scenarios = ()
        self.facts = TableFacts()
        self.status = "Rebet • Watching the bottom-left seat"

    async def read_frame(self, jpeg, image):
        rows = await self.ocr(jpeg)
        table = _read_table(image, rows, self.hero_name)
        bounds, folds = rebet.needs_reread(table, image, self.folds)
        if bounds or folds:
            extra = await rebet.reread_regions(image, bounds, self.ocr, fold_labels=folds)
            if extra:
                rows = rows + extra
                table = _read_table(image, rows, self.hero_name)
        return table if table is not None else _cards_only(image, rows)

    def confirm_deal(self, table):
        super().confirm_deal(table)
        # The shared reader can verify the blinds from a provisional history.
        if self.pending_deal and not isinstance(self.pending_deal[1], RebetHistory):
            opening, _ = self.pending_deal
            history = RebetHistory()
            history.start(rebet.opening_sample(opening))
            self.pending_deal = opening, history

    def activity(self, table):
        rows = super().activity(table)
        if not has_free_fold(self.history.round):
            return rows
        return tuple((name, value.replace("SHARINGAN-2", "Poker-Calculations")
                      if name == "Engine" else value) for name, value in rows)

    def track(self, table, jpeg):
        if table.board_count is not None:
            for index, pos in enumerate(self.history.seats):
                if pos in self.folds:
                    self.history.fold_street.setdefault(index, table.board_count)
        super().track(table, jpeg)
        if len(set(self.history.seats) - self.folds) < 2:
            self.spot = self.decision_frame = None
            return
        if self.spot:
            self.spot = verified_spot(self, self.spot, table.visible_raise)
        elif not table.hero_turn and not self.awaiting_deal and 0 not in self.folds:
            self.scenarios = tuple(sorted(forecasts(self, table), key=lambda s: s.engine != "sharingan"))
        self.facts = table_facts(self, table)

    def observe_table(self, table, jpeg):
        self.scenarios = ()
        self.facts = TableFacts()
        if isinstance(table, CardsOnly):
            # Missing labels do not move the seat. Discard the last turn and
            # pass only current visible cards to the two-frame verifier.
            super().observe_table(None, jpeg)
            self.status = "Rebet • " + table.status
            if table.visible and 0 in self.folds:
                self.status = "Rebet • Hand folded · Watching for the next deal."
            elif table.visible and not self.awaiting_deal:
                self.hole_view = rebet.HOLE_BOUNDS, rebet.HOLE_QUADS
                count = table.board_count
                self.activity_board = count, rebet.community_bounds(count)
            return None
        actions = super().observe_table(table, jpeg)
        if table is None:
            self.status = "Rebet • Waiting for a clear table view"
        elif 0 in self.folds and not self.hole_view:
            self.status = "Rebet • Hand folded · Watching for the next deal."
        elif self.history.seats and len(set(self.history.seats) - self.folds) < 2:
            self.hole_view = None
            self.status = "Rebet • Hand over · Watching for the next deal."
        elif table.seats[0].stack is None and self.hole_view:
            self.status = "Rebet • Reading your chip count · Watching the bottom-left seat."
        return actions
