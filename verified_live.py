"""Publish Rebet cards only while the same visible hand is confirmed."""
import subprocess
import time
from io import BytesIO
from threading import Thread

from bridge import LocalServiceError, decide
from live import MAX_DECISION_PREVIEW_LAG, LiveCoach
from PIL import Image
from poker_turn import ScreenSpot, decide_multiway
from rebet import RebetFeed

from live_stats import TableFacts, calculate_batch, multiway_state
from precompute import Lookahead, identity
from rebet_faces import FaceReader


class UnverifiedTurn(LocalServiceError):
    """A conflicting screen needs new evidence, not a retry of the same request."""


def solve_rebet(spot, hole, board):
    """Use the same confirmed faces for display, inference and the archive."""
    if (len(hole) != 2 or spot.board_count not in (0, 3, 4, 5) or len(board) != spot.board_count
            or len(set(hole + board)) != 2 + len(board)):
        raise UnverifiedTurn("Waiting for a clear view of your cards and the board.")
    hole, board = list(hole), list(board)
    if spot.engine == "poker_calculations":
        state = multiway_state(spot, hole, board)
        result = decide_multiway(state, spot.call_amount, spot.visible_raise)
    else:
        if spot.alternatives:
            raise UnverifiedTurn("Waiting for a verified betting history.")
        result = decide({**spot.request, "hole_cards": hole, "board": board})
        legal = result.get("legal", {})
        cost = (legal.get("call") or {}).get("added")
        expected = cost == spot.call_amount if spot.call_amount else legal.get("check")
        unavailable = result.get("action", {}).get("type") == "raise" and spot.visible_raise is False
        if not expected or unavailable or result.get("source") == "fallback":
            raise UnverifiedTurn("The betting history did not match the available moves.")
    return {**result, "screen_cards": (hole, board), "amount_scale": spot.amount_scale}


class VerifiedCoach(LiveCoach):
    RETRY_DELAYS = (.25, .75)

    def __init__(self, *args, **kwargs):
        self.faces = FaceReader()
        self.ahead = Lookahead()
        self.preparer = None
        self.odds_worker = None
        super().__init__(*args, **kwargs)

    def reset_hole_cards(self, hand=None):
        self.ahead.plan(None)
        super().reset_hole_cards(hand)
        self.candidate = None
        self.interrupted = None
        self.deal_pair = ()
        self.board_lock = ()
        self.board_conflict = False
        self.confirmed_board = ()
        self.rebet_active = False
        self.card_notice = ""
        self.turn_key = self.retry_at = None
        self.retries = 0
        self.facts = TableFacts()
        self.odds_key = self.odds_pending = self.odds = None
        self.read_ms = self.solve_ms = None
        self.was_prepared = False

    def update_faces(self, key, observed, board, board_count):
        """Called with self.change held, once per analyzed frame."""
        before = self.hole_cards, self.confirmed_board, self.candidate and self.candidate[2], self.board_conflict
        if key is not self.hole_hand or not self.rebet_active:
            self.reset_hole_cards(key)
            self.rebet_active = True
        if len(set(observed)) != 2 or len(observed) != 2:
            observed = ()
        # A deal may append a turn or river, never replace a verified card.
        # Keep the lock through an unreadable frame but hide all advice.
        self.board_conflict = bool(self.board_lock and observed and (
            (board_count is not None and board_count < len(self.board_lock))
            or (board and board[:len(self.board_lock)] != self.board_lock)))
        if self.board_conflict:
            board = ()
        candidate = (observed, board, board_count)
        last = self.candidate
        self.candidate = candidate
        self.hole_cards = observed if last and observed and last[0] == observed else ()
        clear = (self.hole_cards and board_count in (0, 3, 4, 5) and len(board) == board_count
                 and len(set(observed + board)) == 2 + len(board))
        self.confirmed_board = board if clear and last == candidate else ()
        if self.confirmed_board:
            self.board_lock = self.confirmed_board
        if before != (self.hole_cards, self.confirmed_board, board_count, self.board_conflict):
            # A betting-state key alone does not include the cards. Force a
            # new solve even if the seats, wagers and board count are unchanged.
            self.current_code = ""
            self.decision = self.pending = None
            self.revision += 1

    def track_hole_cards(self, reader, hand, view, jpeg, now):
        if hand is not None or not isinstance(reader, RebetFeed):
            if self.rebet_active or (hand is None and not view):
                self.reset_hole_cards()
            super().track_hole_cards(reader, hand, view, jpeg, now)
            return

        hole, board = (), ()
        count = reader.activity_board[0]
        if view:
            try:
                with Image.open(BytesIO(jpeg)) as img:
                    hole = self.faces.holes(img)
                    if hole and count:
                        board = self.faces.board(img, count)
            except (OSError, ValueError):
                hole = board = ()
        returning = "come back into view" in self.status
        same_hand = reader.activity_hand is self.hole_hand and not returning
        if returning:
            self.candidate = None
        # A single unreadable frame still hides the move. A full, fresh match
        # to the previously verified pair and board can resume immediately.
        # Losing the seat, a new deal or even one contrary read cancels this.
        if same_hand and view and self.interrupted == (hole, board, count):
            self.candidate = self.interrupted
        self.interrupted = None
        if (same_hand and view and not hole and self.hole_cards and not self.card_notice
                and count == len(self.confirmed_board)):
            self.interrupted = (self.hole_cards, self.confirmed_board, count)
        self.update_faces(reader.activity_hand, hole, board, count)
        self.card_notice = ""
        if self.hole_cards and self.deal_pair and self.hole_cards != self.deal_pair:
            # The dealer marker may have been hidden during a hand change.
            # Discard the old bets and let the feed verify the next opening.
            reader.clear()
            self.update_faces(reader.activity_hand, (), (), None)
            self.card_notice = "Verifying a new hand"
        elif view and not hole:
            self.card_notice = "Waiting for a clear view of both cards"
        elif view and not self.hole_cards:
            self.card_notice = "Verifying your cards"
        elif self.board_conflict:
            self.card_notice = "Checking the board · Earlier cards changed. Waiting for a matching read."
        elif self.hole_cards and count != 0 and not self.confirmed_board:
            self.card_notice = "Verifying the board"
        if self.hole_cards:
            self.deal_pair = self.hole_cards
        self.read_ms = (time.monotonic() - self.analyzed_at) * 1000
        ready = bool(self.hole_cards and not self.card_notice)
        self.facts = getattr(reader, "facts", TableFacts()) if ready else TableFacts()
        turn = (reader.activity_hand, identity(reader.spot), self.hole_cards, self.confirmed_board) if (
            ready and reader.spot) else None
        if self.turn_key != turn:
            self.turn_key, self.retry_at, self.retries = turn, None, 0
            self.current_code = ""
        elif turn and self.retry_at is not None and now >= self.retry_at:
            # Let the normal watch loop queue the current verified frame again.
            self.current_code = ""
            self.retry_at = None
        if ready and reader.history.seats:
            history = reader.history
            scope = (reader.activity_hand, reader.deal, history.seats, history.starts, history.dealer,
                     history.blinds, self.hole_cards, self.confirmed_board)
            self.ahead.plan(scope, getattr(reader, "scenarios", ()))
        else:
            self.ahead.plan(None)
        if ready and hasattr(reader, "facts"):
            cards = (reader.activity_hand, self.hole_cards, self.confirmed_board)
            if cards != self.odds_key:
                self.odds_key = self.odds_pending = cards
                self.odds = None
                if self.odds_worker is None:
                    self.odds_worker = Thread(target=self.estimate, name="Rebet equity", daemon=True)
                    self.odds_worker.start()
                self.change.notify_all()
        elif self.odds_pending:
            self.odds_pending = self.odds_key = None
        if self.ahead.jobs:
            if self.preparer is None:
                self.preparer = Thread(target=self.prepare, name="Rebet lookahead", daemon=True)
                self.preparer.start()
            self.change.notify_all()

    def estimate(self):
        """A single outstanding card set supersedes any older pending estimate."""
        while True:
            with self.change:
                self.change.wait_for(lambda: self.stop.is_set() or self.odds_pending)
                if self.stop.is_set():
                    return
                key, self.odds_pending = self.odds_pending, None
            try:
                _, stats = calculate_batch([], key[1], key[2], odds=True)
            except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
                stats = None
            with self.change:
                if key == self.odds_key and not self.stop.is_set():
                    self.odds = stats
                    self.change.notify_all()

    def prepare(self):
        """Run wide-table scenarios in one process, independent of odds and live solves."""
        while True:
            with self.change:
                self.change.wait_for(lambda: self.stop.is_set() or self.ahead.jobs)
                if self.stop.is_set():
                    return
                batch = [self.ahead.take()]
                hole, board = batch[0][-2:]
                wide = batch[0][2].engine == "poker_calculations"
                if wide:
                    while self.ahead.jobs and self.ahead.jobs[0][1].engine == "poker_calculations":
                        batch.append(self.ahead.take())
                spots = [item[2] for item in batch]
            try:
                if wide:
                    results, _ = calculate_batch(spots, hole, board)
                else:
                    results = [solve_rebet(spots[0], hole, board)]
            except (LocalServiceError, OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
                results = [None] * len(batch)
            with self.change:
                if self.stop.is_set():
                    return
                for (cache, key, *_), result in zip(batch, results):
                    self.ahead.finish(cache, key, result)
                self.change.notify_all()

    def snapshot(self):
        with self.change:
            frame, decision, status, hole = super().snapshot()
            if self.rebet_active:
                lag = time.monotonic() - self.analyzed_at
                if lag > MAX_DECISION_PREVIEW_LAG or "come back into view" in status:
                    return frame, None, "Rebet • Waiting for a clear table view", ()
                if self.card_notice:
                    return frame, None, "Rebet • " + self.card_notice, hole
                if decision and tuple(map(tuple, decision.get("screen_cards", ()))) != (hole, self.confirmed_board):
                    return frame, None, "Rebet • Verifying your cards", ()
                if status == "Rebet • Following visible actions" and self.ahead.wanted:
                    n = sum(k in self.ahead.results for k in self.ahead.wanted)
                    if n:
                        ready = "1 scenario ready" if n == 1 else f"{n} scenarios ready"
                        status = f"Rebet • Waiting for your turn · {ready}. Checking the next action."
                    elif self.ahead.jobs or self.ahead.active in self.ahead.wanted:
                        status = "Rebet • Waiting for your turn · Calculating possible moves."
                if "reading cards and getting a move" in status:
                    status = "Rebet • Calculating your move"
            return frame, decision, status, hole

    def solve(self):
        """A late read must never put faces from a prior frame back in the UI."""
        while not self.stop.is_set():
            with self.change:
                self.change.wait_for(lambda: self.stop.is_set() or self.pending or self.pending_hole)
                if self.stop.is_set():
                    return
                key = self.hole_hand
                job, self.pending = self.pending, None
                prepared = None
                if job is None:
                    jpeg, view = self.pending_hole
                    self.pending_hole = None
                    self.hole_retry_at = float("inf")
                else:
                    hole, board = self.hole_cards, self.confirmed_board
                    if isinstance(job[1], ScreenSpot) and job[1].table == "rebet":
                        if not hole or self.card_notice:
                            self.status = "Rebet • Waiting for a clear view of your cards"
                            continue
                        prepared = self.ahead.lookup(job[1], key, hole, board)
            if job is None:
                self.read_hole_cards(key, jpeg, view)
                continue
            rev, spot, jpeg, captured = job
            screen = isinstance(spot, ScreenSpot)
            rebet = screen and spot.table == "rebet"
            retryable = False
            try:
                if prepared is not None:
                    result = prepared
                elif rebet:
                    result = solve_rebet(spot, hole, board)
                elif screen:
                    result = spot.solve(jpeg)
                else:
                    result = {**self.infer(spot), "hole_cards": spot["hole_cards"]}
                status = f"Live decision • {(time.monotonic()-captured)*1000:.0f} ms after reading the hand"
                if prepared is not None:
                    status = "Live decision • Prepared in advance and matched to your turn"
            except (LocalServiceError, OSError, ValueError) as exc:
                result = None
                status = ("Rebet • Your turn · " if rebet else "") + str(exc)
                retryable = rebet and not isinstance(exc, (UnverifiedTurn, ValueError))
            with self.change:
                if self.stop.is_set():
                    return
                if rev != self.revision or (screen and key is not self.hole_hand):
                    continue
                if rebet and (hole != self.hole_cards or board != self.confirmed_board):
                    continue
                if retryable and self.turn_key and self.retries < len(self.RETRY_DELAYS):
                    self.retry_at = time.monotonic() + self.RETRY_DELAYS[self.retries]
                    self.retries += 1
                    status = f"Rebet • Your turn · Retrying calculation ({self.retries}/{len(self.RETRY_DELAYS)})"
                self.solve_ms = (time.monotonic() - captured) * 1000
                self.was_prepared = prepared is not None
                self.decision, self.status = result, status
                self.change.notify_all()
                if not (result and screen):
                    continue
                self.hole_cards = tuple(result["screen_cards"][0])
                self.pending_hole = None
                if self.current_activity is not None:
                    saved = {k: v for k, v in result.items() if k not in ("request_id", "timing")}
                    entry = {"request": spot.request, "alternatives": spot.alternatives, "result": saved}
                    if entry not in self.current_activity["decisions"]:
                        self.current_activity["decisions"].append(entry)
