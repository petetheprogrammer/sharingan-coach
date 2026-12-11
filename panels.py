from ui import *
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QStyledItemDelegate, QStyle


class Recommendation(QWidget):
    def __init__(self, caption):
        super().__init__()
        self.caption = caption
        self.setMinimumWidth(340)
        self.setFixedHeight(264)
        self.update_hand()
        self.emblem = vector(f'<path d="{SPADE}" stroke="#98ffdc" stroke-width=".15" fill="#7cfbd4"/>', 200)
        self.back = logo(37)

    def deck_art(self, p, width):
        """Fan of card backs for the idle table."""
        for dx, dy, angle, tint in ((-71, 13, -18, "#317565"), (0, -1, 0, "#499b80"),
                                     (70, 12, 17, "#72d7ac")):
            p.save()
            p.translate(width-165+dx, 127+dy)
            p.rotate(angle)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 17, 22, 70))
            p.drawRoundedRect(QRectF(-50, -69, 112, 158), 11, 11)
            base = QRectF(-56, -79, 112, 158)
            gradient = QLinearGradient(-56, -79, 55, 79)
            gradient.setColorAt(0, QColor("#215b51"))
            gradient.setColorAt(1, QColor("#102e33"))
            p.setBrush(gradient)
            p.setPen(QPen(QColor(tint), 1.6))
            p.drawRoundedRect(base, 11, 11)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(tint), .7))
            p.drawRoundedRect(base.adjusted(6, 6, -6, -6), 7, 7)
            p.setPen(QPen(QColor(116, 231, 189, 40), .8))
            for side in (-1, 1):
                for n in range(-108, 109, 12):
                    left, right = max(-49, -72-n), min(49, 72-n)
                    p.drawLine(left, side*(left+n), right, side*(right+n))
            p.setBrush(QColor("#154037"))
            p.setPen(QPen(QColor(tint), 1))
            p.drawEllipse(QPointF(0, 0), 31, 31)
            p.drawPixmap(-18, -18, self.back)
            p.restore()

    def update_hand(self, result=None, title="Ready to analyze", detail="", hole=None, board=None, stage=""):
        self.result = result or {}
        self.title = e.action_text(result) if result else title
        self.hole, self.board = e.get_cards(self.result) if result else (hole or [], board or [])
        self.stage = self.result.get("street", stage).capitalize()
        self.badge = self.stage
        if result:
            source = e.SOURCES.get(result.get("source"), "SHARINGAN-2")
            parts = [source]
            call = (result.get("legal", {}).get("call") or {}).get("added")
            if call:
                parts.append(e.currency(call, result.get("amount_scale", 1)) + " to call")
            if result.get("dealt_in"):
                parts.append(f"{result['dealt_in']} dealt in")
            note = result.get("history_note") or (result.get("fallback_reason") or "").replace("_", " ")
            if note:
                parts.append(note)
            detail = "   ·   ".join(parts)
        self.detail = detail
        self.setToolTip("\n".join((self.title, self.detail)))
        self.setAccessibleName(" ".join([self.caption, self.title, self.detail, *self.hole, *self.board]))
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        r = QRectF(.5, .5, w-1, h-1)
        path = QPainterPath()
        path.addRoundedRect(r, 18, 18)
        p.setClipPath(path)
        grad = QLinearGradient(0, h, w, 0)
        for where, color in ((0, "#102525"), (.55, "#103831"), (1, "#165649")):
            grad.setColorAt(where, QColor(color))
        p.fillPath(path, grad)
        p.setPen(QPen(QColor(136, 255, 223, 20), 1))
        for radius in range(82, 368, 24):
            p.drawEllipse(QPointF(w-60, 18), radius*1.24, radius)
        idle_art = (w >= 825 and not self.result and not self.hole and not self.board
                    and self.caption == "Live coach" and not self.stage)
        if idle_art:
            self.deck_art(p, w)
        else:
            p.save()
            p.setOpacity(.057)
            p.translate(w-92, 69)
            p.rotate(14)
            p.drawPixmap(-100, -100, self.emblem)
            p.restore()
        p.setPen(QPen(QColor("#24544a"), 1))
        p.drawPath(path)
        m = 26 if w >= 475 else 18
        caption = self.caption.upper()
        p.drawPixmap(m, 20, glyph("bolt" if self.result else "live", "#75efca", 17))
        text(p, QRectF(m+24, 14, w-155, 28), caption, 12, "#83efce", True)
        if self.badge:
            box = QRectF(w-m-85, 16, 85, 26)
            p.setBrush(QColor(150, 255, 220, 23))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(box, 13, 13)
            text(p, box, self.badge, 13, "#aff9da", True, Qt.AlignCenter)
        px = 45 if self.result else 36
        while px > 21 and QFontMetrics(font(px, True)).horizontalAdvance(self.title) > w-2*m:
            px -= 1
        text(p, QRectF(m-1, 43, w-2*m, 55), self.title, px, "#f6fffd", True)
        p.setFont(font(14))
        p.setPen(QColor("#bad9d3"))
        end_x = w-324 if idle_art else w-m
        p.drawText(QRectF(m, 100, end_x-m, 41), Qt.TextWordWrap | Qt.AlignTop, self.detail)
        p.setPen(QColor(214, 255, 249, 35))
        p.drawLine(m, 147, end_x, 147)
        gap = 7 if w > 475 else 4
        width = min(50, int((w-2*m-5*gap-22)/7))
        cw = width * 1.32
        start = m + 2*width + gap + min(44, max(20, (w-2*m-5*gap-7*width)*.3))
        text(p, QRectF(m, 154, start-m-4, 21), "YOUR CARDS", 11, "#a8c9c1", True)
        text(p, QRectF(start, 154, w-start-m, 21), "BOARD", 11, "#a8c9c1", True)
        for seq, n, x in ((self.hole, 2, m), (self.board, 5, start)):
            for i in range(n):
                card(p, x+(width+gap)*i, 181, width, cw, seq[i] if i < len(seq) else "")
        made = e.strength(self.hole, self.board)
        if made:
            end = start+width*5+4*gap
            free = w-end-m-12
            if free > 120:
                text(p, QRectF(end+12, 189, free, 20), "HAND", 11, "#a8c9c1", True, Qt.AlignRight)
                text(p, QRectF(end+12, 211, free, 26), made, 17, "#85f0cd", True, Qt.AlignRight)
            else:
                text(p, QRectF(start+48, 154, w-m-start-48, 21), made, 12, "#85f0cd", True, Qt.AlignRight)
        p.end()


class LiveOdds(QFrame):
    """Statistics for the current visible hand only."""
    def __init__(self):
        super().__init__()
        self.setObjectName("well")
        self.setFixedHeight(62)
        self.columns = []
        self.last = None
        box = layout(self, True, 4, (10, 7, 10, 7))
        for title in ("WIN EST.", "EQUITY", "POT ODDS", "DRAW OUTS", "OPPONENTS"):
            column = layout(gap=0)
            name, value = label(title, "kicker"), label("—", "title")
            for widget in (name, value):
                widget.setAlignment(Qt.AlignCenter)
                column.addWidget(widget)
            box.addLayout(column, 1)
            self.columns.append((name, value))
        self.hide()

    def show_stats(self, facts, stats):
        if facts is None:
            self.hide()
            self.last = None
            return
        if self.last == (facts, stats):
            return
        self.last = facts, stats
        n = facts.opponents
        values = ["—", "—", "—", "—", f"{n} random" if n else "Unknown"]
        tips = ["Estimated chance of winning outright at showdown.",
                "Estimated share of the pot, including your share of ties.",
                "Shown when the call amount and pot are verified on your turn.",
                "Next cards that complete a draw on the flop or turn.",
                "Uses random unseen hands for the remaining opponents, including all-ins."]
        if stats and n:
            estimate = stats["byCount"][n-1]
            for i, kind in enumerate(("win", "equity")):
                values[i] = f"{estimate[kind]:.1%}"
                tips[i] += f" Based on {stats['trials']:,} simulated deals against {n} random opponent hands."
        if facts.side_pot:
            tips[2] = "Multiple pots may be involved. A single call price would be misleading."
        elif facts.call == 0:
            values[2] = "Free"
            tips[2] = "No chips are required to check."
        elif facts.break_even is not None:
            values[2] = f"{facts.break_even:.1%}"
            tips[2] = (f"Call {e.currency(facts.call, 100)} into {e.currency(facts.pot, 100)}"
                       f" ({facts.pot/facts.call:.2f} to 1). Break-even equity before fees and future bets.")
        if stats and stats["outs"] is not None:
            outs = stats["outs"]
            values[3] = str(len(outs))
            tips[3] = ("Next cards that improve your hand to a straight, flush, full house, quads or "
                       "straight flush using a hole card. They may still lose.")
            if outs:
                tips[3] += "\n" + "  ".join(c[0].replace("T", "10")+e.SUITS[c[1]] for c in outs)
        for (name, value), item, tip in zip(self.columns, values, tips):
            value.setText(item)
            value.setToolTip(tip)
            name.setToolTip(tip)
            value.setAccessibleName(f"{name.text()} {item}")
        self.show()


class Frequency(QWidget):
    def __init__(self, name, value, verb):
        super().__init__()
        self.name, self.value, self.verb = name, value, verb
        self.setFixedHeight(41)
        self.setToolTip(name)
        self.setAccessibleName(name + (f" {value:.1%}" if value is not None else ""))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = self.width()
        color = C[{"fold": "red", "check": "blue", "call": "blue"}.get(self.verb, "accent")]
        text(p, QRectF(0, 0, w-68, 26), self.name, 14, C["ink"], True)
        if self.value is not None:
            freq = "<0.1%" if 0 < self.value < .001 else f"{self.value:.1%}"
            text(p, QRectF(w-68, 0, 68, 26), freq, 14, color, True, Qt.AlignRight)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(C["edge"]))
            p.drawRoundedRect(QRectF(0, 30, w, 6), 3, 3)
            p.setBrush(QColor(color))
            p.drawRoundedRect(QRectF(0, 30, max(2, w*self.value), 6), 3, 3)
        p.end()


class Mix(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("panel")
        box = layout(self, gap=9, inset=(20, 14, 15, 16))
        bar = heading("mix", "Strategy mix")
        self.tag = label("", "small")
        bar.addWidget(self.tag)
        box.addLayout(bar)
        self.body = QWidget()
        self.items = layout(self.body, gap=4, inset=(0, 0, 6, 0))
        self.area = scroll(self.body)
        box.addWidget(self.area, 1)
        self.populate(None)

    def populate(self, result, hint="Frequencies appear after a decision."):
        while self.items.count():
            item = self.items.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        self.area.verticalScrollBar().setValue(0)
        opts = list(e.strategy(result)) if result else []
        self.tag.setText(("By raiser" if result.get("choices") else "Frequency") if opts else "")
        if not opts:
            if result:
                hint = "This engine returned one move without a frequency breakdown."
            self.items.addWidget(label(hint, "dim", True))
        else:
            for option in opts:
                self.items.addWidget(Frequency(*option))
        self.items.addStretch()
        self.body.adjustSize()


class Feed(QFrame):
    def __init__(self, title="Table activity"):
        super().__init__()
        self.setObjectName("panel")
        box = layout(self, gap=9, inset=(18, 14, 14, 14))
        bar = heading("pulse", title)
        self.tag = label("", "small")
        bar.addWidget(self.tag)
        box.addLayout(bar)
        self.list = QListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.list.setSelectionMode(QListWidget.NoSelection)
        self.list.setFocusPolicy(Qt.NoFocus)
        self.list.setItemDelegate(FeedRow(self.list))
        box.addWidget(self.list)
        self.last = None

    def populate(self, rows, keep=False):
        rows = tuple(tuple(r) for r in rows) or (("", "Waiting for activity"),)
        if rows == self.last:
            return
        pos = self.list.verticalScrollBar().value()
        count = self.list.count()
        self.last = rows
        self.list.clear()
        for r in rows:
            item = QListWidgetItem()
            item.setData(Qt.UserRole, r)
            item.setToolTip("   ".join(r[:2]))
            self.list.addItem(item)
        if keep and pos:
            self.list.doItemsLayout()
            self.list.verticalScrollBar().setValue(pos+(len(rows)-count)*35)
        else:
            self.list.scrollToTop()


class FeedRow(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(180, 35)

    def paint(self, p, opt, index):
        a, b, *heading = index.data(Qt.UserRole)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(opt.rect).adjusted(0, 1, -5, -1)
        x, y, w, h = r.getRect()
        if heading and heading[0]:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(C["tint"]))
            p.drawRoundedRect(r, 6, 6)
            text(p, r.adjusted(9, 0, -5, 0), a, 13, C["accent"], True)
        else:
            p.setPen(QColor(C["line"]))
            p.drawLine(r.bottomLeft(), r.bottomRight())
            col = min(w*.42, 145) if a else 0
            key = "accent" if a in ("You", "Coach") else "dim"
            text(p, QRectF(x, y, col-4, h), a, 13, C[key], True)
            text(p, QRectF(x+col, y, w-col, h), b, 13, C["ink"])
        p.restore()


class HandRow(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(230, 66)

    def paint(self, p, opt, index):
        rec = index.data(Qt.UserRole)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(opt.rect).adjusted(0, 1, -3, -1)
        x, y, w, h = r.getRect()
        active = opt.state & QStyle.State_Selected
        if active or opt.state & QStyle.State_MouseOver:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(C["tint" if active else "hover"]))
            p.drawRoundedRect(r, 9, 9)
        else:
            p.setPen(QColor(C["line"]))
            p.drawLine(r.bottomLeft(), r.bottomRight())
        if rec["cards"]:
            for i in range(2):
                card(p, x+9+i*33, y+12, 29, 39, rec["cards"][i], False)
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(C["soft"]))
            p.drawRoundedRect(QRectF(x+9, y+12, 62, 39), 6, 6)
            p.drawPixmap(int(x+28), int(y+20), glyph("pulse", C["muted"], 23))
        name = rec["table"]
        if rec.get("star"):
            name = "★  " + name
        if rec.get("note"):
            name += "  •"
        text(p, QRectF(x+85, y+6, w-104, 25), name+"   ·   "+rec["stage"], 14,
             C["accent" if active else "ink"], True)
        text(p, QRectF(x+85, y+30, w-105, 25), rec["stamp"], 12, C["dim"])
        if w >= 400 and rec["action"]:
            text(p, QRectF(x+241, y, w-274, h), rec["action"], 14, C["accent"], True, Qt.AlignRight)
        p.drawPixmap(round(x+w-24), round(y+24), glyph("next", C["muted"], 16))
        p.restore()


def hand_list():
    view = QListWidget()
    view.setMouseTracking(True)
    view.setItemDelegate(HandRow(view))
    view.setUniformItemSizes(True)
    view.setVerticalScrollMode(QListWidget.ScrollPerPixel)
    view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    view.setCursor(Qt.PointingHandCursor)
    return view


def add_hand(view, rec):
    item = QListWidgetItem()
    item.setData(Qt.UserRole, rec)
    item.setToolTip("  ·  ".join(filter(None, (rec["stamp"], rec["action"], rec.get("note")))))
    view.addItem(item)
