"""Read visible card faces using a smaller local vision model."""

import base64
import io
import json
import os
from pathlib import Path
import re
import socket
import subprocess
from threading import Lock
import time

from PIL import Image, ImageOps

from bridge import LocalServiceError, request_json
from hand import SUITS


ROOT = Path(__file__).resolve().parent
PORT = 8093
URL = f"http://127.0.0.1:{PORT}"
MODEL = "sharingan-card-reader"
CARD = re.compile(r"[2-9TJQKA][cdhs]")
START_LOCK = Lock()


def ready():
    try:
        result = request_json(f"{URL}/v1/models", service="Card reader", timeout=1)
    except LocalServiceError:
        return False
    return any(model.get("id") == MODEL for model in result.get("data", []))


def start_reader():
    with START_LOCK:
        if ready():
            return
        try:
            with socket.create_connection(("127.0.0.1", PORT), timeout=.5):
                raise LocalServiceError("The card reader port is already in use.")
        except OSError:
            pass

        engine = Path(os.environ.get("COACH_LLAMA_SERVER", ROOT / "card-model" / "llama-server.exe"))
        model_root = ROOT / "card-model"
        weights = model_root / "Qwen3VL-4B-Instruct-Q4_K_M.gguf"
        projector = model_root / "mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf"
        if not all(path.is_file() for path in (engine, weights, projector)):
            raise LocalServiceError("The local card reader files are missing.")
        logs = ROOT.parent / "logs"
        args = [
            str(engine), "--host", "127.0.0.1", "--port", str(PORT), "--alias", MODEL,
            "-m", str(weights), "--mmproj", str(projector), "--jinja", "--parallel", "1",
            "--ctx-size", "4096", "--threads", "10", "--threads-batch", "14",
            "--fit", "on", "--fit-target", "384", "--image-min-tokens", "64",
            "--image-max-tokens", "448", "--reasoning", "off",
        ]
        try:
            with (logs / "card-reader.log").open("ab") as log:
                process = subprocess.Popen(args, cwd=engine.parent, stdin=subprocess.DEVNULL,
                                           stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW)
        except OSError:
            raise LocalServiceError("The local card reader could not start.") from None
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if ready():
                return
            if process.poll() is not None:
                raise LocalServiceError("The card reader stopped. See card-reader.log in the install folder.")
            time.sleep(.25)
        raise LocalServiceError("The card reader did not load in time.")


def read_visible_row(picture, bounds, count, *, upright_corners=False):
    left, top, right, bottom = bounds
    width, height = picture.size
    crop = picture.crop((round(left * width), round(top * height),
                         round(right * width), round(bottom * height)))
    crop = crop.resize((crop.width * 2, crop.height * 2), Image.Resampling.LANCZOS)
    image = io.BytesIO()
    crop.save(image, "JPEG", quality=94)
    data = base64.b64encode(image.getvalue()).decode("ascii")
    schema = {
        "type": "object",
        "properties": {"cards": {"type": "array", "items": {"type": "string"},
                                 "minItems": count, "maxItems": count}},
        "required": ["cards"],
        "additionalProperties": False,
    }
    instruction = (
        f"Transcribe these {count} playing cards in left-to-right order. "
        "Read the rank and suit from each actual card. Use T for ten and c,d,h,s for clubs, "
        'diamonds, hearts, spades. Return a JSON object with key "cards". Use "?" if unclear.'
    )
    if upright_corners:
        instruction = (
            "This image has two card tiles, left and right. Each tile shows a rank above a suit symbol. "
            "For each tile combine rank and suit into one code e.g. Ah. "
            "Use h for the red heart, d for the red diamond, c for the black three-lobed club, "
            "and s for the black spade. Use T for 10. Return the two codes left to right."
        )
    reply = request_json(
        f"{URL}/v1/chat/completions", service="Card reader", timeout=14,
        body={
            "model": MODEL, "temperature": 0, "max_tokens": 96,
            "messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + data}},
                {"type": "text", "text": instruction},
            ]}],
            "response_format": {"type": "json_object", "schema": schema},
        },
    )
    try:
        cards = json.loads(reply["choices"][0]["message"]["content"])["cards"]
        if not isinstance(cards, list) or len(cards) != count or not all(isinstance(card, str) for card in cards):
            raise ValueError()
        cards = ["".join(card.translate(SUITS).split()).replace("10", "T", 1) for card in cards]
        cards = [card[:1].upper() + card[1:].lower() for card in cards]
        if not all(CARD.fullmatch(card) for card in cards):
            raise ValueError()
    except (IndexError, KeyError, TypeError, ValueError):
        raise LocalServiceError("The visible cards could not be read confidently.") from None
    return cards


def straighten_corners(picture, quads):
    tiles = Image.new("RGB", (136, 82), "#234737")
    red_suits = []
    for index, quad in enumerate(quads):
        points = tuple(value for x, y in quad for value in (x * picture.width, y * picture.height))
        corner = picture.transform((56, 70), Image.Transform.QUAD, points, Image.Resampling.BICUBIC)
        corner = ImageOps.autocontrast(corner, cutoff=.5, preserve_tone=True)
        suit_pixels = corner.crop((9, 40, 42, 68)).getdata()
        # The turn outline can enter the crop. Its orange pixels have more green than suit ink.
        red_suits.append(sum(red > green + 50 and red > blue + 40 and green <= blue + 35
                             for red, green, blue in suit_pixels) >= 18)
        tiles.paste(corner, (4 + index * 72, 6))
    return tiles, red_suits


def read_cards(jpeg, hole_bounds, board_bounds, board_count, *, hole_quads=()):
    start_reader()
    with Image.open(io.BytesIO(jpeg)) as screenshot:
        picture = screenshot.convert("RGB")
    if hole_quads:
        tiles, red_suits = straighten_corners(picture, hole_quads)
        hole = read_visible_row(tiles, (0, 0, 1, 1), 2, upright_corners=True)
        if any((card[1] in "dh") != red for card, red in zip(hole, red_suits)):
            raise LocalServiceError("The visible suit colors did not match the card reader.")
    else:
        hole = read_visible_row(picture, hole_bounds, 2)
    board = read_visible_row(picture, board_bounds, board_count) if board_count else []
    if len(set(hole + board)) != len(hole + board):
        raise LocalServiceError("The card read showed a duplicate card.")
    return hole, board
