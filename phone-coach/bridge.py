"""Local iPhone capture and SHARINGAN-2 inference clients."""

import base64
from dataclasses import dataclass
import io
import json
import os
import subprocess
from pathlib import Path
import tomllib
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from PIL import Image, ImageChops, ImageStat


SHARINGAN_URL = "http://127.0.0.1:8092"


class LocalServiceError(RuntimeError):
    pass


class RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_opener = build_opener(ProxyHandler({}), RejectRedirects())


def request_json(url, *, service, body=None, headers=None, timeout=10):
    headers = dict(headers or {})
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body, allow_nan=False).encode("utf-8")
    try:
        with _opener.open(Request(url, data=data, headers=headers), timeout=timeout) as response:
            result = json.load(response)
    except HTTPError as error:
        try:
            payload = json.loads(error.read(4096))
            detail = payload.get("error", {})
            if isinstance(detail, dict):
                detail = detail.get("message", "")
        except (UnicodeError, ValueError, AttributeError):
            detail = ""
        message = detail if isinstance(detail, str) and detail else f"HTTP {error.code}"
        raise LocalServiceError(f"{service} could not complete the request. {message}") from None
    except TimeoutError:
        raise LocalServiceError(f"{service} took too long to respond.") from None
    except (URLError, OSError):
        raise LocalServiceError(f"Could not reach {service} on this PC.") from None
    except (ValueError, UnicodeError):
        raise LocalServiceError(f"{service} returned an unreadable response.") from None
    if not isinstance(result, dict):
        raise LocalServiceError(f"{service} returned an unexpected response.")
    return result


@dataclass(frozen=True)
class PhoneFrame:
    image: bytes
    text: str
    captured_at: str


def phone_config():
    root = Path(os.environ["LOCALAPPDATA"]) / "PhoneUse"
    try:
        config = tomllib.loads((root / "config.toml").read_text(encoding="utf-8-sig"))
        token = (root / "api-token").read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        raise LocalServiceError("PhoneUse is not configured on this PC.") from None
    port = config.get("web_port", 8777)
    if type(port) is not int or not 1 <= port <= 65535 or not token:
        raise LocalServiceError("PhoneUse has an invalid local port or missing access token.")
    return port, token


def read_phone():
    port, token = phone_config()
    url = f"http://127.0.0.1:{port}"
    headers = {"Authorization": f"Bearer {token}"}
    status = request_json(f"{url}/api/status", service="PhoneUse", headers=headers, timeout=4)
    video = status.get("video", {})
    if video.get("demo") or not video.get("live"):
        raise LocalServiceError("Start Screen Mirroring on your iPhone, open the poker table, and capture again.")
    frame = request_json(
        f"{url}/api/observe", service="PhoneUse", body={"include_text": True},
        headers=headers, timeout=30,
    )
    if frame.get("mime_type") != "image/jpeg" or not isinstance(frame.get("lines"), list):
        raise LocalServiceError("PhoneUse did not return a screenshot with readable text.")
    try:
        text = "\n".join(line["text"] for line in frame["lines"])
        image = base64.b64decode(frame["image"], validate=True)
        return PhoneFrame(image=image, text=text, captured_at=frame["captured_at"])
    except (KeyError, TypeError, ValueError):
        raise LocalServiceError("PhoneUse returned an incomplete screen capture.") from None


def phone_input_issue(status):
    video = status.get("video") or {}
    if not video.get("live") or video.get("demo"):
        return "Waiting for iPhone"
    if video.get("device_locked") is True:
        return "Unlock your iPhone to tap"
    if not (status.get("bluetooth") or {}).get("ready"):
        return "Input disconnected"
    if not status.get("input_enabled"):
        return "Input off"
    if status.get("agent_active"):
        return "Input busy"
    return ""


def same_tap_target(displayed, observed, x, y):
    if displayed == observed:
        return True
    with Image.open(io.BytesIO(displayed)) as shown, Image.open(io.BytesIO(observed)) as fresh:
        if shown.size != fresh.size:
            return False
        shown, fresh = shown.convert("RGB"), fresh.convert("RGB")
        # Ignore the changing status bar in the full frame, but always compare the tap area.
        regions = [(0, .08, 1, .97), (max(0, x - .09), max(0, y - .055), min(1, x + .09), min(1, y + .055))]
        for region in regions:
            box = tuple(round(value * shown.size[index % 2]) for index, value in enumerate(region))
            first = shown.crop(box).resize((96, 96))
            second = fresh.crop(box).resize((96, 96))
            delta = ImageChops.difference(first, second)
            mean_change = sum(ImageStat.Stat(delta).mean) / 3
            changed_fraction = sum(delta.convert("L").histogram()[26:]) / (96 * 96)
            if mean_change > 8 or changed_fraction > .1:
                return False
        return True


def verified_touch_frame(port, token, x, y, displayed):
    url = f"http://127.0.0.1:{port}/api"
    headers = {"Authorization": f"Bearer {token}"}
    status = request_json(f"{url}/status", service="PhoneUse", headers=headers, timeout=3)
    issue = phone_input_issue(status)
    if issue:
        raise LocalServiceError(issue)
    observed = request_json(f"{url}/observe", service="PhoneUse", headers=headers, body={}, timeout=5)
    try:
        frame_id = observed["frame_id"]
        if not isinstance(frame_id, str) or not frame_id:
            raise ValueError("Missing frame reference")
        jpeg = base64.b64decode(observed["image"], validate=True)
        matches = same_tap_target(displayed, jpeg, x, y)
    except (KeyError, TypeError, ValueError, OSError):
        raise LocalServiceError("PhoneUse could not verify the current screen.") from None
    if not matches:
        raise LocalServiceError("The screen changed before the touch. Check the preview and try again.")
    return frame_id


def start_local_service(launcher, service, *, timeout, args=()):
    if not launcher.is_file():
        raise LocalServiceError(f"The local {service} launcher is missing.")
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        completed = subprocess.run(
            [str(powershell), "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", str(launcher), *args],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise LocalServiceError(f"{service} could not start on this PC.") from None
    if completed.returncode:
        raise LocalServiceError(f"{service} could not start. Check its logs in Local AppData.")


def decide(hand):
    try:
        status = request_json(f"{SHARINGAN_URL}/v1/health", service="SHARINGAN-2", timeout=2)
    except LocalServiceError:
        launcher = Path(__file__).resolve().parents[1] / "Start-SHARINGAN-2.ps1"
        start_local_service(launcher, "SHARINGAN-2", timeout=50)
    else:
        if status.get("model_id") != "sharingan-2":
            raise LocalServiceError("The local poker service is using a different model.")
    result = request_json(f"{SHARINGAN_URL}/v1/act", service="SHARINGAN-2", body=hand, timeout=15)
    if result.get("model_id") != "sharingan-2" or not isinstance(result.get("action"), dict):
        raise LocalServiceError("The server did not return a SHARINGAN-2 decision.")
    return result
