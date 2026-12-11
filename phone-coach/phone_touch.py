"""Forward a held mouse button as one manual iPhone touch."""

import json
from threading import Condition
from time import monotonic

from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

from bridge import LocalServiceError, phone_config, verified_touch_frame


class PhoneTouch:
    def __init__(self, point, displayed, stopped):
        self.origin = self.point = point
        self.displayed = displayed
        self.stopped = stopped
        self.changed = Condition()
        self.ended = False
        self.cancelled = False

    def move(self, point):
        with self.changed:
            if not self.ended and not self.cancelled:
                self.point = point
                self.changed.notify()

    def release(self, point):
        with self.changed:
            if not self.ended and not self.cancelled:
                self.point = point or self.point
                self.ended = True
                self.changed.notify()

    def cancel(self):
        with self.changed:
            self.cancelled = True
            self.changed.notify()

    def cancelled_or_stopped(self):
        return self.cancelled or self.stopped.is_set()

    @staticmethod
    def exchange(socket, message, expected="input_ack"):
        socket.send(json.dumps(message))
        reply = socket.recv(timeout=3)
        if not isinstance(reply, str):
            raise LocalServiceError("PhoneUse did not acknowledge the touch.")
        try:
            result = json.loads(reply)
        except ValueError:
            raise LocalServiceError("PhoneUse returned an unreadable touch response.") from None
        if isinstance(result, dict) and result.get("kind") == "error":
            raise LocalServiceError(result.get("error") or "PhoneUse rejected the touch.")
        if not isinstance(result, dict) or result.get("kind") != expected:
            raise LocalServiceError("PhoneUse did not acknowledge the touch.")

    def send(self):
        if self.cancelled_or_stopped():
            return False
        port, token = phone_config()
        try:
            with connect(f"ws://127.0.0.1:{port}/ws", proxy=None, compression=None,
                         open_timeout=3, close_timeout=.3, max_size=16384) as socket:
                self.exchange(socket, {"token": token, "input_only": True}, "manual_ready")
                x, y = self.origin
                frame_id = verified_touch_frame(port, token, x, y, self.displayed)
                if self.cancelled_or_stopped():
                    return False
                self.exchange(socket, {"kind": "input", "event": "press", "x": x, "y": y, "frame_id": frame_id})
                started = monotonic()
                last = self.origin
                while True:
                    # Send only the latest position after each acknowledged move.
                    with self.changed:
                        self.changed.wait_for(lambda: self.ended or self.point != last or self.cancelled_or_stopped(), .1)
                        target, ended = self.point, self.ended
                    if self.cancelled_or_stopped():
                        break
                    if target != last:
                        self.exchange(socket, {"kind": "input", "event": "move", "x": target[0], "y": target[1]})
                        last = target
                    if ended:
                        break
                if not self.cancelled_or_stopped():
                    with self.changed:
                        self.changed.wait_for(self.cancelled_or_stopped, max(0, .06 - (monotonic() - started)))
                self.exchange(socket, {"kind": "release"})
                return not self.cancelled_or_stopped()
        except TimeoutError:
            raise LocalServiceError("PhoneUse took too long to respond. Check the iPhone before trying again.") from None
        except (OSError, WebSocketException):
            # The server releases this client's touch when its socket closes.
            raise LocalServiceError("The iPhone touch connection was interrupted.") from None
