"""Adapters for the installed local readers, model and hand archive."""
from collections import Counter
from contextlib import closing
from datetime import datetime
from itertools import combinations
import json
import os
from pathlib import Path
import sqlite3
import sys

ROOT = Path(os.environ["LOCALAPPDATA"]) / "PokerSharingan"
BACKEND = ROOT / "phone-coach"
sys.path[:0] = [str(ROOT / "studio-runtime"), str(BACKEND)]
from PIL import Image
import activity_archive
from bridge import (decide, LocalServiceError,
                    phone_config, phone_input_issue, request_json)
from hand import STREETS, cards
import live
from live import phone_frames, demo_frames
from pinned_rebet import BottomLeftFeed
from verified_live import VerifiedCoach as LiveCoach
from phone_touch import PhoneTouch

# The shared watch loop constructs live.RebetFeed directly. Select Studio's
# reader in this process only, leaving the original phone-coach app untouched.
live.RebetFeed = BottomLeftFeed

SUITS = dict(zip("shdc", "♠♥♦♣"))
RANKS = "23456789TJQKA"
SOURCES = {"blueprint": "Saved strategy", "search": "Live search",
           "fallback": "Fallback", "poker_calculations": "Poker-Calculations"}
BY_COUNT = {n: s for s, n in STREETS.items()}
HISTORY_LIMIT = 10


def enable_phone_input(cancelled):
    """Use PhoneUse's manual Enable input operation only on an explicit lock click."""
    port, token = phone_config()
    base = f"http://127.0.0.1:{port}/api/"
    options = dict(service="PhoneUse", headers={"Authorization": f"Bearer {token}"}, timeout=4)
    state = request_json(base + "status", **options)
    issue = phone_input_issue(state)
    if state.get("agent_active"):
        raise LocalServiceError("PhoneUse is busy. Wait until the current action ends.")
    if issue == "Input off":
        if not state.get("agents_paused", False):
            raise LocalServiceError("Pause agent control in PhoneUse before enabling manual touch.")
        if cancelled.is_set():
            return
        state = request_json(base + "control", body={"operation": "enable"}, **options)
        issue = phone_input_issue(state)
    if issue:
        raise LocalServiceError(f"PhoneUse could not enable touch. {issue}.")


def valid(seq, sizes):
    if not isinstance(seq, (tuple, list)) or len(seq) not in sizes or not all(isinstance(c, str) for c in seq):
        return []
    try:
        return cards(" ".join(seq), len(seq), "cards")
    except ValueError:
        return []


def get_cards(result):
    pair = result.get("screen_cards") or (result.get("hole_cards"), result.get("board"))
    return valid(pair[0], (2,)), valid(pair[1], (3, 4, 5))


def currency(value, scale):
    return f"{value // 100:,}.{value % 100:02}" if scale == 100 else f"{value:,}"


def action_text(result, action=None):
    move = action if action is not None else result.get("action")
    if not move:
        return "Depends on the raiser"
    kind = move["type"]
    name = kind.replace("_", " ").capitalize()
    amount = move.get("added") if kind == "call" else move.get("to")
    if kind == "call" and amount is None:
        amount = (result.get("legal", {}).get("call") or {}).get("added")
    if kind == "raise":
        name = "Bet" if result.get("street") != "preflop" and result.get("legal", {}).get("check") else "Raise to"
    if amount is not None:
        name += " " + currency(amount, result.get("amount_scale", 1))
    if move.get("all_in") and kind != "all_in":
        name += "  ·  All in"
    return name


def strategy(result):
    if result.get("choices"):
        for label, move, options in result["choices"]:
            freq = next((p["p"] for p in options if p["type"] == move["type"]
                         and p.get("to") == move.get("to")), None)
            yield f"{action_text(result, move)} if {label}", freq, move["type"]
    else:
        for opt in sorted(result.get("probs") or [], key=lambda x: -x["p"]):
            if opt["p"] > 0:
                yield action_text(result, opt), opt["p"], opt["type"]


def strength(hole, board):
    """Evaluate the best made hand, including the board playing on its own."""
    if len(hole) != 2:
        return ""
    if not board:
        if hole[0][0] == hole[1][0]:
            names = "twos threes fours fives sixes sevens eights nines tens jacks queens kings aces".split()
            return "Pocket " + names[RANKS.index(hole[0][0])]
        return "Suited" if hole[0][1] == hole[1][1] else "Offsuit"

    def rank(five):
        values = sorted(RANKS.index(c[0]) for c in five)
        same = sorted(Counter(values).values(), reverse=True)
        flush = len({c[1] for c in five}) == 1
        straight = len(same) == 5 and (values[-1] - values[0] == 4 or values == [0, 1, 2, 3, 12])
        if straight and flush:
            return 9 if values[0] == 8 else 8
        if same[0] == 4: return 7
        if same == [3, 2]: return 6
        if flush: return 5
        if straight: return 4
        if same[0] == 3: return 3
        if same[:2] == [2, 2]: return 2
        return int(same[0] == 2)

    best = max(rank(five) for five in combinations([*hole, *board], 5))
    return ("High card", "One pair", "Two pair", "Three of a kind", "Straight",
            "Flush", "Full house", "Four of a kind", "Straight flush", "Royal flush")[best]


def solve(hand, scale):
    result = decide(hand)
    return {**result, "screen_cards": (hand["hole_cards"], hand["board"]),
            "dealt_in": len(hand["players"]), "amount_scale": scale}


def live_decision(hand):
    return solve(hand, 1)


def replayable(entry):
    request = entry.get("request") or {}
    hole, board = get_cards(entry["result"])
    if (entry.get("alternatives") or not hole or "history" not in request or "big_blind" not in request
            or len(request.get("players", ())) > 6 or
            BY_COUNT[len(board)].lower() != entry["result"].get("street")):
        return None
    return {**request, "hole_cards": hole, "board": board}


def summary(row):
    ident, table, when, blob = row
    hand = json.loads(blob)
    results = [d["result"] for d in hand.get("decisions", [])]
    last = results[-1] if results else {}
    hole, board = get_cards(last)
    stamp = datetime.fromtimestamp(when).strftime("%b %d  ·  %I:%M:%S %p")
    stage = max([len(board), (hand.get("board_view") or {}).get("count", 0),
                 *(int(n) for n in hand.get("streets", {}) if n.isnumeric())])
    street = BY_COUNT.get(stage) if stage or "0" in hand.get("streets", {}) or last else None
    words = [table, stamp, str(ident), street or "", "".join(c[0] for c in hole)]
    for result in results:
        h, b = get_cards(result)
        words.extend([result["street"], *h, *b, action_text(result), strength(h, b)])
    words.extend(str(s) for r in hand.get("rows", ()) for s in r)
    return dict(id=ident, table=table, stamp=stamp, cards=hole, stage=street or "Activity",
                decision_street=last.get("street", "").capitalize(), decisions=len(results),
                action=action_text(last) if last else "", search=" ".join(words).casefold())


def prepare_history():
    """Trim once, then enforce the same order atomically for both Coach writers."""
    activity_archive.save_hands(())  # Initialize the shared table if needed.
    prune = f"""DELETE FROM hands WHERE id IN (
        SELECT id FROM hands ORDER BY started_at DESC, id DESC LIMIT -1 OFFSET {HISTORY_LIMIT}
    )"""
    with closing(sqlite3.connect(activity_archive.ARCHIVE_PATH, timeout=1)) as db:
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(f"""CREATE TRIGGER IF NOT EXISTS coach_recent_hands
                           AFTER INSERT ON hands BEGIN {prune}; END""")
            removed = db.execute(prune).rowcount
        # Return the old archive's free pages to the OS. Normal inserts reuse
        # pages, so there is no need to compact during play.
        if removed or db.execute("PRAGMA freelist_count").fetchone()[0] > 128:
            db.execute("VACUUM")


def load_index():
    path = activity_archive.ARCHIVE_PATH
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        rows = db.execute("SELECT id, table_name, started_at, activity FROM hands "
                          "ORDER BY started_at DESC, id DESC LIMIT ?", (HISTORY_LIMIT,))
        result = []
        for row in rows:
            try:
                result.append(summary(row))
            except (KeyError, IndexError, TypeError, ValueError):
                result.append(dict(id=row[0], table=row[1], stamp="Unreadable hand",
                                   cards=[], stage="Unknown", action="", search=str(row[0])))
    return result


def idle_message(status, connected, watching, actions):
    if not watching:
        return "Live view paused", "Resume to reconnect to your iPhone."
    if not connected:
        return "Waiting for iPhone", status
    if status.startswith("Poker Now • the betting history"):
        return "Earlier bets needed", "The betting history is incomplete. Keep the table visible from the next deal."
    if "getting a" in status or status.startswith("Checking the current"):
        return "Reading the hand…", status
    if status.startswith("Rebet • "):
        title, _, reason = status.split(" • ", 1)[1].partition(" · ")
        if title == "Your turn":
            return "Checking your turn", reason or "Waiting for a verified move."
        if title == "Following visible actions":
            return "Waiting for your turn", "Tracking the betting history on Rebet."
        return title, reason or "Following the table on Rebet."
    if actions is not None:
        return "Waiting for your turn", status
    if "waiting for Poker Now" in status:
        return "Ready for a hand", "Open Rebet, Poker Now or a supported table QR code on your iPhone."
    return "Waiting for a table", status
