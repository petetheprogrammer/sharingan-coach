"""Recover explicit actions from a Poker Now log visible on the phone."""

import re

from poker_history import resume_record


MOVE = re.compile(
    r'(?P<player>.+?)\s+(?P<verb>(?:posts\s+(?:a\s+)?)?(?:small|big)\s+blind(?:\s+of)?'
    r'|raises\s+to|bets|calls|checks|folds)\b(?:\s+\$?(?P<amount>[\d,]+))?$',
    re.IGNORECASE,
)


def normalized(name):
    name = re.sub(r"^\s*\d{1,2}[:.]\d{2}(?::\d{2})?\s*", "", name).strip()
    name = re.sub(r"^(?:SB|BB)\s+", "", name)
    name = re.sub(r"^(?:the\s+)?player\s+", "", name, flags=re.IGNORECASE)
    name = name.split(" @ ", 1)[0].strip(" \"'‘’“”").casefold()
    return "p1" if name == "pl" else name


def logged_actions(lines, sample):
    players = {normalized(label): seat for seat, label in enumerate(sample["labels"])}
    if len(players) != len(sample["labels"]):
        return []
    actions = []
    for row in sorted(lines, key=lambda item: (item["y"], item["x"])):
        label = row["text"].strip()
        found = MOVE.search(label)
        if not found:
            continue
        name = normalized(found["player"])
        if name not in players:
            continue
        verb = found["verb"].casefold()
        amount = int(found["amount"].replace(",", "")) if found["amount"] else None
        if "blind" in verb:
            action = "post_sb" if "small" in verb else "post_bb"
        else:
            action = verb.split()[0].removesuffix("s")
        step = {"seat": players[name], "type": action}
        if action in ("post_sb", "post_bb", "raise", "bet"):
            if not amount:
                continue
            step["to"] = amount
        elif action == "call" and amount is not None:
            step["to"] = amount
        actions.append(step)
    return actions


def recover_visible_log(lines, sample):
    visible = logged_actions(lines, sample)
    for ordering in (visible, visible[::-1]):
        starts = [index for index, action in enumerate(ordering[:-1])
                  if action["type"] == "post_sb" and ordering[index + 1]["type"] == "post_bb"]
        for start in reversed(starts):
            moves = ordering[start:]
            if any(move["type"].startswith("post_") for move in moves[2:]):
                continue
            state = resume_record(sample, moves)
            if state:
                return state
    return None
