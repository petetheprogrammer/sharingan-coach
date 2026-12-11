"""Study recorded decisions without revealing later actions or future cards."""
import random
from panels import *
from PySide6.QtWidgets import QDialog


def positions(hand, scale):
    return [
        ("Your seat", str(hand["hero_seat"])),
        ("Button", str(hand["button_seat"])),
        ("Blinds", " / ".join(e.currency(hand[k], scale) for k in ("small_blind", "big_blind"))),
        ("Stacks", "", True),
        *((f"Seat {pl['seat']}", e.currency(pl["stack_start"], scale)) for pl in hand["players"]),
    ]


def action_rows(hand, scale):
    rows = []
    verbs = {"post_sb": "Small blind", "post_bb": "Big blind", "raise": "Raise to", "all_in": "All in"}
    for action in hand["history"]:
        verb = verbs.get(action["type"], action["type"].capitalize())
        if "to" in action:
            verb += " " + e.currency(action["to"], scale)
        who = "You" if action["seat"] == hand["hero_seat"] else "Seat "+str(action["seat"])
        rows.append((who, verb))
    return rows


class Practice(QDialog):
    def __init__(self, parent, items):
        super().__init__(parent)
        self.setWindowTitle("Practice with saved hands")
        self.resize(875, 715)
        self.setMinimumSize(760, 610)
        self.pool = [rec["id"] for rec in items if rec["cards"]]
        self.answered = 0
        self.matches = 0
        self.last = None
        self.choices = []
        outer = layout(self, gap=13, inset=18)
        title = heading("book", "Practice with saved hands")
        self.score = label("", "chip")
        title.addWidget(self.score)
        outer.addLayout(title)
        self.hero = Recommendation("Practice")
        outer.addWidget(self.hero)
        grid = row(12)
        self.facts = Feed("Table setup")
        self.moves = Feed("Actions so far")
        self.mix = Mix()
        grid.addWidget(self.facts)
        grid.addWidget(self.mix)
        grid.addWidget(self.moves)
        outer.addLayout(grid, 1)
        self.feedback = label("", "dim", True)
        outer.addWidget(self.feedback)
        footer = row(8)
        footer.addWidget(button("Finish", self.accept, kind="flat"))
        footer.addStretch()
        for kind in ("fold", "check", "call", "raise"):
            b = button(kind.capitalize(), lambda k=kind: self.answer(k))
            self.choices.append((kind, b))
            b.setMinimumWidth(96)
            b.setAutoDefault(False)
            footer.addWidget(b)
        self.next = button("Next hand", self.deal, "arrow", "primary")
        footer.addWidget(self.next)
        outer.addLayout(footer)
        self.saved_order = []
        self.deal()

    def choose(self):
        if not self.pool:
            return None
        if not self.saved_order:
            self.saved_order = self.pool.copy()
            random.shuffle(self.saved_order)
            if len(self.saved_order) > 1 and self.saved_order[-1] == self.last:
                self.saved_order.insert(0, self.saved_order.pop())
        while self.saved_order:
            ident = self.saved_order.pop()
            try:
                hand = e.activity_archive.read_hand(ident)
                entries = [d for d in hand["decisions"] if d["result"].get("probs") and
                           d["result"].get("source") in ("blueprint", "search") and e.replayable(d)]
            except (ValueError, TypeError, KeyError, OSError, e.sqlite3.Error):
                continue
            if entries:
                self.last = ident
                return random.choice(entries)
        return None

    def deal(self):
        entry = self.choose()
        self.next.hide()
        self.facts.show()
        self.mix.hide()
        self.score.setText(f"{self.matches} / {self.answered} matched" if self.answered else "Practice")
        for _, b in self.choices:
            b.hide()
        if not entry:
            self.hero.update_hand(title="Session complete" if self.answered else "No practice hands yet",
                                  detail="Practice uses hands with a saved strategy and a complete betting history.")
            self.feedback.setText("Close this window to return to the coach.")
            self.moves.hide()
            self.facts.hide()
            return
        self.moves.show()
        self.res = entry["result"]
        req = e.replayable(entry)
        scale = self.res.get("amount_scale", 1)
        self.hero.caption = "Practice hand"
        legal = self.res["legal"]
        call = (legal.get("call") or {}).get("added")
        prompt = "You can check." if legal.get("check") else "It costs "+e.currency(call, scale)+" to call."
        prompt += f"   ·   Seat {req['hero_seat']}   ·   {len(req['players'])} dealt in"
        self.hero.update_hand(title="What would you do?", detail=prompt, hole=req["hole_cards"],
                              board=req["board"], stage=self.res["street"])
        self.facts.populate(positions(req, scale))
        self.moves.populate(action_rows(req, scale))
        self.moves.list.scrollToBottom()
        self.feedback.setText("Choose an action. You’ll see the recorded move and the frequency for each size.")
        for kind, btn in self.choices:
            if kind == "raise":
                btn.setText("Bet" if req["board"] and legal.get("check") else "Raise")
            btn.setVisible(bool(legal.get(kind)))

    def answer(self, kind):
        for _, b in self.choices:
            b.hide()
        self.hero.caption = "Recorded decision"
        self.hero.update_hand(self.res)
        self.facts.hide()
        self.mix.populate(self.res)
        self.mix.show()
        self.answered += 1
        matches = self.res["action"]["type"] == kind
        self.matches += int(matches)
        self.score.setText(f"{self.matches} / {self.answered} matched")
        freq = sum(o["p"] for o in self.res["probs"] if o["type"] == kind)
        name = next(b.text() for k, b in self.choices if k == kind)
        note = "Your action matched." if matches else "The recorded decision used a different action."
        self.feedback.setText(f"{note}  {name} accounts for {freq:.1%} of the strategy across all sizes.")
        self.next.show()
        self.next.setFocus()
