"""Watch PhoneUse frames and solve hand-state QR codes from a private lobby."""

import base64
import copy
import io
import json
from pathlib import Path
import socket
from threading import Condition, Event, Thread
import time
import zlib

from PIL import Image, ImageDraw, ImageFont
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

from bridge import LocalServiceError, decide, phone_config, phone_input_issue
from card_reader import read_cards
from dependencies import zxingcpp
from poker_now import PokerNowFeed
from poker_turn import ScreenSpot, screen_region
from rebet import RebetFeed, looks_like_rebet


QR_PREFIX = "SHARINGAN-2:1:"
MAX_HAND_BYTES = 12000
MAX_QR_CHARS = 2000
MAX_DECISION_PREVIEW_LAG = .6
REBET_VISIBILITY_GRACE = 1.5
HOLE_READ_RETRY_DELAY = 2
HAND_FIELDS = {
    "hand_id", "small_blind", "big_blind", "button_seat", "hero_seat",
    "hole_cards", "board", "players", "history",
}


def hand_qr_text(hand):
    """Encode a complete SHARINGAN /v1/act hand for display by the lobby."""
    if not HAND_FIELDS <= hand.keys():
        raise ValueError("The QR code needs a complete hand, including starting stacks and history.")
    state = {key: hand[key] for key in HAND_FIELDS}
    data = json.dumps(state, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(data) > MAX_HAND_BYTES:
        raise ValueError("The hand is too large for the live QR reader.")
    text = QR_PREFIX + base64.urlsafe_b64encode(zlib.compress(data, level=9)).decode("ascii")
    if len(text) > MAX_QR_CHARS:
        raise ValueError("The compressed hand exceeds the live QR size limit.")
    return text


def read_hand_qr(text):
    if not text.startswith(QR_PREFIX) or len(text) > MAX_QR_CHARS:
        return None
    try:
        compressed = base64.b64decode(text[len(QR_PREFIX):], altchars=b"-_", validate=True)
        decoder = zlib.decompressobj()
        data = decoder.decompress(compressed, MAX_HAND_BYTES + 1)
        if len(data) > MAX_HAND_BYTES or not decoder.eof or decoder.unused_data:
            return None
        state = json.loads(data)
    except (ValueError, zlib.error):
        return None
    if not isinstance(state, dict) or not HAND_FIELDS <= state.keys():
        return None
    hand = {key: state[key] for key in HAND_FIELDS}
    hand["options"] = {"sample": False, "include_probs": True, "search": False}
    return hand


def hand_qr_image(hand):
    """Create a QR image with a white margin. Display it while the hero is to act."""
    code = zxingcpp.create_barcode(hand_qr_text(hand), zxingcpp.BarcodeFormat.QRCode)
    image = zxingcpp.write_barcode_to_image(code, add_quiet_zones=True)
    height, width = image.shape
    return Image.frombytes("L", (width, height), bytes(image))


def phone_frames(stop, *, on_status=None):
    port, token = phone_config()
    label = "Waiting for your iPhone over USB or Screen Mirroring…"
    while not stop.is_set():
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=3) as sock:
                with connect(
                    f"ws://127.0.0.1:{port}/ws", sock=sock, proxy=None, compression=None,
                    open_timeout=3, close_timeout=0.2, max_queue=4, max_size=6 * 1024 * 1024,
                ) as ws:
                    ws.send(json.dumps({"token": token}))
                    live = False
                    last_message = time.monotonic()
                    while not stop.is_set():
                        try:
                            message = ws.recv(timeout=0.4)
                        except TimeoutError:
                            if time.monotonic() - last_message > 2:
                                raise OSError("PhoneUse stopped sending live status.")
                            continue
                        last_message = time.monotonic()
                        if isinstance(message, bytes):
                            if live:
                                yield message, ""
                            continue
                        status = json.loads(message)
                        if not isinstance(status, dict):
                            continue
                        if status.get("kind") == "error":
                            raise LocalServiceError("PhoneUse rejected the watch connection.")
                        if status.get("kind") != "status":
                            continue
                        if on_status:
                            on_status(status)
                        video = status.get("video", {})
                        live = bool(video.get("live") and not video.get("demo"))
                        if not live:
                            message = "Waiting for a fresh iPhone frame…" if video.get("transport_connected") else label
                            yield None, message
        except (OSError, ValueError, WebSocketException) as error:
            if on_status:
                on_status({})
            if getattr(getattr(error, "rcvd", None), "code", None) == 1008:
                raise LocalServiceError("PhoneUse rejected the local watch token.") from None
            yield None, "Waiting for the PhoneUse mirror on this PC…"
            stop.wait(1)


def demo_frames(stop):
    example = Path(__file__).resolve().parents[1] / "example-hand.json"
    preflop = json.loads(example.read_text(encoding="utf-8"))
    turn = copy.deepcopy(preflop)
    turn.update(hand_id="live-turn-example", hole_cards=["Ah", "Kd"],
                board=["7c", "8d", "2s", "Jh"])
    turn["history"] += [
        {"seat": 0, "type": "raise", "to": 250}, {"seat": 1, "type": "fold"},
        {"seat": 2, "type": "fold"}, {"seat": 3, "type": "fold"},
        {"seat": 4, "type": "fold"}, {"seat": 5, "type": "call"},
        {"seat": 5, "type": "check"}, {"seat": 0, "type": "check"},
        {"seat": 5, "type": "bet", "to": 200},
    ]
    frames = []
    for title, hand in (("Preflop · A♠ A♥", preflop), ("Turn · A♥ K♦", turn)):
        image = Image.new("RGB", (640, 880), "#163d3a")
        draw = ImageDraw.Draw(image)
        font = ImageFont.truetype("segoeui.ttf", 42)
        draw.text((320, 160), title, fill="white", font=font, anchor="mm")
        qr = hand_qr_image(hand)
        size = (480 // qr.width) * qr.width
        image.paste(qr.resize((size, size), Image.Resampling.NEAREST), ((640 - size) // 2, 245))
        jpeg = io.BytesIO()
        image.save(jpeg, format="JPEG", quality=85)
        frames.append(jpeg.getvalue())
    while not stop.is_set():
        for jpeg in frames:
            yield jpeg, ""
            if stop.wait(4):
                return


class LiveCoach:
    def __init__(self, frames, infer=decide, *, review_image=None):
        self.stop = Event()
        self.change = Condition()
        self.frame = None
        self.latest_frame = None
        self.stream_generation = 0
        self.analyzed_at = 0
        self.current_code = ""
        self.revision = 0
        self.pending = None
        self.decision = None
        self.reset_hole_cards()
        self.actions = None
        self.activity_hand = None
        self.current_activity = None
        self.activity_events = ()
        self.activity_streets = set()
        self.activity_board_view = None
        self.completed_activity = []
        self.status = "Waiting for a live frame…"
        self.input_issue = phone_input_issue({}) if frames is phone_frames else None
        self.infer = infer
        Thread(target=self.solve, daemon=True).start()
        Thread(target=self.watch, args=(frames, review_image), daemon=True).start()
        Thread(target=self.receive, args=(frames,), daemon=True).start()

    def close(self):
        self.stop.set()
        with self.change:
            self.finish_activity()
            self.change.notify_all()

    def snapshot(self):
        with self.change:
            if (self.decision and self.latest_frame
                    and self.latest_frame[2] - self.analyzed_at > MAX_DECISION_PREVIEW_LAG):
                return self.frame, None, "Checking the current turn…", self.hole_cards
            return self.frame, self.decision, self.status, self.hole_cards

    def reset_hole_cards(self, hand=None):
        self.hole_hand = hand
        self.hole_cards = ()
        self.pending_hole = None
        self.hole_retry_at = 0

    def track_hole_cards(self, reader, hand, view, jpeg, now):
        key = reader.activity_hand if reader is not None else None
        if hand is not None:
            key = ("qr", hand["hand_id"])
        if key != self.hole_hand:
            self.reset_hole_cards(key)
        if hand is not None:
            cards = hand["hole_cards"]
            self.hole_cards = tuple(cards) if isinstance(cards, list) else ()
        elif view and not self.hole_cards and now >= self.hole_retry_at:
            self.pending_hole = jpeg, view
            self.change.notify_all()

    def observed_actions(self):
        with self.change:
            return self.actions

    def take_completed_activity(self):
        with self.change:
            if not self.completed_activity:
                return ()
            hands, self.completed_activity = self.completed_activity, []
            return hands

    def finish_activity(self):
        if self.current_activity is not None:
            streets = {str(count): [] for count in sorted(self.activity_streets)}
            for count, name, move in reversed(self.activity_events):
                street = str(count) if count is not None else "unknown"
                streets.setdefault(street, []).append((name, move))
            self.current_activity["streets"] = streets
            if self.activity_board_view is not None:
                count, bounds, jpeg = self.activity_board_view
                try:
                    with Image.open(io.BytesIO(jpeg)) as frame:
                        board = screen_region(frame, bounds).convert("RGB")
                    board.thumbnail((550, 165), Image.Resampling.LANCZOS)
                    data = io.BytesIO()
                    board.save(data, "JPEG", quality=90)
                except (OSError, ValueError):
                    pass  # The recorded actions are still available.
                else:
                    self.current_activity["board_view"] = {
                        "count": count,
                        "jpeg": base64.b64encode(data.getvalue()).decode("ascii"),
                    }
            self.completed_activity.append(self.current_activity)
            self.current_activity = None
        self.activity_events = ()
        self.activity_streets.clear()
        self.activity_board_view = None

    def track_activity(self, reader, actions, jpeg):
        hand = reader.activity_hand if reader is not None else None
        changed = hand is not self.activity_hand
        if changed:
            self.finish_activity()
            self.activity_hand = hand
        rebet = isinstance(reader, RebetFeed)
        if reader is None or actions is None:
            return changed
        count, bounds = reader.activity_board
        if (not reader.street_events and not count) or (rebet and reader.awaiting_deal and not count):
            return changed
        if self.current_activity is None:
            name = "Rebet" if rebet else "Poker Now"
            self.current_activity = {"table": name, "started_at": time.time(), "decisions": []}
        self.current_activity["rows"] = actions
        self.activity_events = tuple(reader.street_events)
        if count is not None:
            self.activity_streets.add(count)
        if bounds and (self.activity_board_view is None or count >= self.activity_board_view[0]):
            self.activity_board_view = (count, bounds, jpeg)
        return changed

    def update_phone_status(self, status):
        with self.change:
            self.input_issue = phone_input_issue(status)

    def phone_input_status(self):
        with self.change:
            return self.input_issue

    def receive(self, frames):
        try:
            stream = (phone_frames(self.stop, on_status=self.update_phone_status)
                      if frames is phone_frames else frames(self.stop))
            for jpeg, status in stream:
                if self.stop.is_set():
                    break
                if jpeg is None:
                    self.invalidate(status)
                    continue
                with self.change:
                    self.frame = jpeg
                    self.latest_frame = (jpeg, self.stream_generation, time.monotonic())
                    self.change.notify_all()
        except LocalServiceError as error:
            self.invalidate(str(error))
        except (OSError, RuntimeError, ValueError):
            self.invalidate("The live video could not be read. Stop and start the watch again.")

    def watch(self, frames, review_image):
        reader = None
        rebet = None
        previous_reader = None
        ocr_status = ""
        confirmed_spot = None
        confirmed_jpeg = None
        confirmed_at = 0
        rebet_seen_at = 0
        generation = 0
        packet = None
        if frames is phone_frames:
            try:
                reader = PokerNowFeed()
                rebet = RebetFeed(reader.ocr)
                if review_image:
                    reader.read(review_image)
            except (ImportError, OSError, RuntimeError) as error:
                ocr_status = str(error)
        try:
            while True:
                with self.change:
                    self.change.wait_for(lambda: self.stop.is_set() or (
                        self.latest_frame is not None and self.latest_frame is not packet
                    ))
                    if self.stop.is_set():
                        return
                    packet = self.latest_frame
                jpeg, packet_generation, captured_at = packet
                if packet_generation != generation:
                    generation = packet_generation
                    confirmed_spot = confirmed_jpeg = None
                    rebet_seen_at = 0
                    if previous_reader:
                        previous_reader.clear()
                    previous_reader = None
                with Image.open(io.BytesIO(jpeg)) as image:
                    codes = [
                        code.text
                        for code in zxingcpp.read_barcodes(
                            image.convert("L"), formats=zxingcpp.BarcodeFormat.QRCode,
                        )
                        if code.text.startswith(QR_PREFIX)
                    ]
                    screen_reader = rebet if rebet and looks_like_rebet(image) else reader
                code = codes[0] if len(codes) == 1 else ""
                hand = read_hand_qr(code)
                decision_frame = jpeg
                actions = None
                spot = None
                hole_view = None
                hero_turn = False
                rebet_gap = False
                if hand is not None:
                    screen_reader = None
                elif rebet is not None and screen_reader is rebet:
                    rebet_seen_at = captured_at
                elif (rebet is not None and previous_reader is rebet
                      and captured_at - rebet_seen_at <= REBET_VISIBILITY_GRACE):
                    # An animation can briefly obscure the table. Hold the history until it clears.
                    rebet_gap = True
                    screen_reader = None
                if not rebet_gap and screen_reader is not previous_reader:
                    if previous_reader:
                        previous_reader.clear()
                    confirmed_spot = confirmed_jpeg = None
                    previous_reader = screen_reader
                if screen_reader is not None:
                    try:
                        actions = screen_reader.read(jpeg)
                        spot = screen_reader.spot
                        hole_view = screen_reader.hole_view
                        decision_frame = screen_reader.decision_frame or jpeg
                        hero_turn = reader.is_hero_turn if screen_reader is reader else False
                        ocr_status = ""
                    except (OSError, RuntimeError, ValueError):
                        ocr_status = "The action reader could not read this frame."
                now = time.monotonic()
                if spot:
                    confirmed_spot, confirmed_jpeg, confirmed_at = spot, decision_frame, now
                elif (hand is None and confirmed_spot and now - confirmed_at < 2.4
                      and confirmed_spot.same_turn_view(confirmed_jpeg, jpeg)):
                    spot = confirmed_spot
                else:
                    confirmed_spot = confirmed_jpeg = None

                with self.change:
                    if generation != self.stream_generation or self.stop.is_set():
                        continue
                    self.analyzed_at = captured_at
                    self.actions = actions
                    hand_changed = not rebet_gap and self.track_activity(screen_reader, actions, jpeg)
                    if not rebet_gap:
                        self.track_hole_cards(screen_reader, hand, hole_view, jpeg, now)
                    valid_code = spot.key if spot else code if hand else ""
                    if valid_code and valid_code == self.current_code and not hand_changed:
                        continue
                    self.current_code = valid_code
                    self.revision += 1
                    self.decision = None
                    self.pending = None
                    if spot or hand:
                        if spot:
                            table_name = "Rebet" if screen_reader is rebet else "Poker Now"
                            self.status = f"{table_name} • reading cards and getting a move…"
                        else:
                            self.status = "New hand state • getting a decision…"
                        self.pending = self.revision, spot or hand, decision_frame, time.monotonic()
                        self.change.notify_all()
                    else:
                        if rebet_gap:
                            self.status = "Rebet • Waiting for the table to come back into view"
                        elif screen_reader is rebet and rebet:
                            self.status = ocr_status or rebet.status
                        elif actions is not None:
                            self.status = (
                                "Poker Now • the betting history for this turn is unclear."
                                if hero_turn else "Poker Now • following visible actions"
                            )
                        else:
                            self.status = ocr_status or "Watching iPhone • waiting for Poker Now, Rebet, or a hand-state QR code."
        except (OSError, RuntimeError, ValueError):
            with self.change:
                self.clear_analysis("Hand reading stopped. Restart the Coach to try again.")

    def invalidate(self, message):
        with self.change:
            self.frame = None
            self.latest_frame = None
            self.stream_generation += 1
            self.clear_analysis(message)
            if self.input_issue is not None:
                self.input_issue = phone_input_issue({})

    def clear_analysis(self, message):
        self.decision = None
        self.reset_hole_cards()
        self.actions = None
        self.current_code = ""
        self.revision += 1
        self.pending = None
        self.status = message

    def read_hole_cards(self, hand, jpeg, view):
        bounds, quads = view
        try:
            hole, _ = read_cards(jpeg, bounds, None, 0, hole_quads=quads)
        except (LocalServiceError, OSError, ValueError):
            hole = ()
        with self.change:
            if hand is self.hole_hand and not self.stop.is_set():
                self.hole_cards = tuple(hole)
                self.hole_retry_at = time.monotonic() + HOLE_READ_RETRY_DELAY

    def solve(self):
        while not self.stop.is_set():
            with self.change:
                self.change.wait_for(lambda: self.pending is not None or self.pending_hole is not None
                                     or self.stop.is_set())
                if self.stop.is_set():
                    return
                hole_hand = self.hole_hand
                pending, self.pending = self.pending, None
                if pending is None:
                    jpeg, view = self.pending_hole
                    self.pending_hole = None
                    self.hole_retry_at = float("inf")
            if pending is None:
                self.read_hole_cards(hole_hand, jpeg, view)
                continue
            revision, hand, jpeg, captured = pending
            try:
                if isinstance(hand, ScreenSpot):
                    result = hand.solve(jpeg)
                else:
                    result = {**self.infer(hand), "hole_cards": hand["hole_cards"]}
            except LocalServiceError as error:
                result = None
                status = str(error)
                if isinstance(hand, ScreenSpot) and hand.table == "rebet":
                    status = f"Rebet \u2022 Your turn \u00b7 {status}"
            else:
                elapsed = time.monotonic() - captured
                status = f"Live decision • {elapsed * 1000:.0f} ms after reading the hand"
            with self.change:
                if self.stop.is_set():
                    return
                if result and isinstance(hand, ScreenSpot) and hole_hand is self.hole_hand:
                    self.hole_cards = tuple(result["screen_cards"][0])
                    self.pending_hole = None
                if revision == self.revision:
                    self.decision = result
                    self.status = status
                    if result and self.current_activity is not None and isinstance(hand, ScreenSpot):
                        saved_result = {key: value for key, value in result.items() if key not in ("request_id", "timing")}
                        entry = {"request": hand.request, "alternatives": hand.alternatives, "result": saved_result}
                        decisions = self.current_activity["decisions"]
                        if entry not in decisions:
                            decisions.append(entry)
