"""View-only by default. Touch uses the original per-gesture screen verification."""
import io
from math import ceil
from threading import Event
from time import monotonic
from panels import *
from PySide6.QtWidgets import QStackedWidget
import live as backend


def practice_frames(stop):
    for frame in e.demo_frames(stop):
        yield frame
        if stop.wait(6):
            break


def practice_data(jpeg):
    with e.Image.open(io.BytesIO(jpeg)) as img:
        qr = backend.zxingcpp.read_barcodes(img.convert("L"), formats=backend.zxingcpp.BarcodeFormat.QRCode)
    return backend.read_hand_qr(qr[0].text) if qr else None


class Preview(QWidget):
    def __init__(self, live):
        super().__init__()
        self.live = live
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(196, 275)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        self.setAccessibleName("Phone preview")
        self.reset()

    def reset(self, msg="Waiting for iPhone"):
        self.zoom = 100
        self.table = False
        self.pan = None
        self.fx = self.fy = .5
        self.msg = msg
        self.jpeg, self.demo = None, None
        self.pix = QPixmap()
        self.bounds = QRectF()
        self.updateGeometry()
        if hasattr(self.live, "preview"):
            self.live.update_zoom()
            self.live.host.arrange()
        self.update()

    def present(self, jpeg, demo=False, table=False):
        old_size = self.pix.size()
        if demo:
            self.demo = practice_data(jpeg)
        elif not self.pix.loadFromData(jpeg, "JPEG"):
            self.reset("Frame unavailable")
            return
        self.jpeg = jpeg
        if self.pix.size() != old_size or self.table != table or demo:
            self.table = table
            key = "preview/tableZoom" if table else "preview/phoneZoom"
            value = self.live.host.settings.value(key, 110 if table else 100, int)
            self.fx = self.fy = .5
            self.set_zoom(100 if demo else value, save=False)
        self.update()

    def image_size(self):
        host = self.live.host
        aspect = (self.pix.width() / self.pix.height() if not self.pix.isNull()
                  else 376/610 if self.demo else 960/2080)
        h = min(host.height(), (host.width()-620)/aspect) * self.zoom / 100
        return h * aspect, h

    def sizeHint(self):
        width, _ = self.image_size()
        return QSize(min(ceil(width), self.live.host.width()-620), 275)

    def image_rect(self):
        w, h = self.image_size()
        return QRectF((self.width()-w)*self.fx, (self.height()-h)*self.fy, w, h)

    def set_zoom(self, value, save=True):
        if save and (self.demo or not self.jpeg):
            return
        self.live.cancel_touch()
        self.pan = None
        self.zoom = min(200, max(100, value))
        if self.zoom == 100:
            self.fx = self.fy = .5
        if save:
            key = "preview/tableZoom" if self.table else "preview/phoneZoom"
            self.live.host.settings.setValue(key, self.zoom)
        self.live.host.arrange()
        self.live.update_zoom()
        self.bounds = QRectF()
        self.update()

    def shift(self, dx, dy):
        w, h = self.image_size()
        if w > self.width() + 1:
            self.fx = max(0., min(1., self.fx - dx/(w-self.width())))
        if h > self.height() + 1:
            self.fy = max(0., min(1., self.fy - dy/(h-self.height())))
        self.bounds = QRectF()
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect())
        p.fillRect(r, QColor("#080d13"))
        if self.demo:
            self.draw_demo(p)
        elif self.jpeg:
            # Keep the full destination rectangle, including the clipped edges,
            # so touch always maps back to the original phone frame.
            self.bounds = self.image_rect()
            p.drawPixmap(self.bounds, self.pix, QRectF(self.pix.rect()))
        else:
            mid = r.height()/2
            p.drawPixmap(round(r.width()/2)-24, round(mid)-64, glyph("phone", "#6b8098", 48))
            text(p, QRectF(0, mid, r.width(), 28), self.msg, 17, "#cbdaec", True, Qt.AlignCenter)
            text(p, QRectF(0, mid+31, r.width(), 25), "PhoneUse  ·  USB or mirroring", 13, "#8a9eb2", False, Qt.AlignCenter)
        p.end()

    def draw_demo(self, p):
        data = self.demo
        turn = bool(data["board"])
        scale = min(self.width()/376, self.height()/610)
        p.translate((self.width()-376*scale)/2, (self.height()-610*scale)/2)
        p.scale(scale, scale)
        text(p, QRectF(0, 16, 376, 24), "PRACTICE TABLE     /     " + ("02" if turn else "01"),
             13, "#79dcc0", True, Qt.AlignCenter)
        r = QRectF(37, 74, 302, 454)
        p.setPen(QPen(QColor("#354458"), 11))
        grad = QLinearGradient(30, 40, 350, 560)
        grad.setColorAt(0, QColor("#106354"))
        grad.setColorAt(1, QColor("#0a302d"))
        p.setBrush(grad)
        p.drawRoundedRect(r, 150, 150)
        p.setPen(QPen(QColor("#509b83"), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r.adjusted(13, 13, -13, -13), 140, 140)
        text(p, QRectF(0, 216, 376, 30), "Pot   " + ("750" if turn else "150"), 18, "#fbfffd", True, Qt.AlignCenter)
        for i in range(5):
            card(p, 79+45*i, 264, 38, 52, data["board"][i] if i < len(data["board"]) else "")
        text(p, QRectF(0, 331, 376, 25), "50 / 100     •     NO LIMIT", 12, "#9acad0", True, Qt.AlignCenter)
        for i, (x, y) in enumerate(((188, 520), (55, 405), (55, 165), (188, 77), (321, 165), (321, 405))):
            rect = QRectF(x-49, y-24, 98, 48)
            p.setBrush(QColor("#14202a"))
            p.setPen(QPen(QColor("#64e8bd" if i == 0 else "#354957"), 2))
            p.drawRoundedRect(rect, 12, 12)
            who = ["You", "Seat 1", "Seat 2", "Dealer", "Small blind", "Big blind"][i]
            last = (["Raised 250", "Folded", "Folded", "Folded", "Folded", "Bet 200"] if turn else
                    ["To act", "10,000", "10,000", "10,000", "Posted 50", "Posted 100"])[i]
            if turn and not i:
                last = "To act"
            text(p, QRectF(x-49, y-22, 98, 20), who, 13, "#f0f7fc", True, Qt.AlignCenter)
            text(p, QRectF(x-49, y-1, 98, 20), last, 12, "#80debb" if i == 0 else "#b1c1d7", False, Qt.AlignCenter)
        for i, key in enumerate(data["hole_cards"]):
            card(p, 136+i*55, 419, 49, 65, key)
        text(p, QRectF(0, 567, 376, 25), "Demo hands rotate every 10 seconds", 13, "#93a5b9", False, Qt.AlignCenter)

    def position(self, event, clamp=False):
        r, pt = self.bounds, event.position()
        if r.isEmpty() or (not clamp and not r.contains(pt)):
            return None
        return tuple(max(0, min(1, value)) for value in
                     ((pt.x()-r.x())/r.width(), (pt.y()-r.y())/r.height()))

    def mousePressEvent(self, event):
        if event.button() == Qt.RightButton and self.zoom > 100 and not self.live.touch:
            self.pan = event.position()
        elif event.button() == Qt.LeftButton and self.pan is None:
            self.live.press(self.position(event))

    def mouseMoveEvent(self, event):
        if self.pan is not None:
            delta = event.position() - self.pan
            self.pan = event.position()
            self.shift(delta.x(), delta.y())
        elif self.live.touch and (pos := self.position(event, True)):
            self.live.touch.move(pos)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.RightButton:
            self.pan = None
        elif event.button() == Qt.LeftButton and self.live.touch:
            self.live.touch.release(self.position(event, True))

    def wheelEvent(self, event):
        if self.live.touch or self.demo or not self.jpeg or self.pan is not None:
            return
        step = event.angleDelta().y()
        if event.modifiers() & Qt.ControlModifier and step:
            self.set_zoom(self.zoom + (10 if step > 0 else -10))
        else:
            self.shift(event.angleDelta().x() / 2, step / 2)

    def resizeEvent(self, event):
        self.bounds = QRectF()
        self.pan = None
        self.live.cancel_touch()

    def focusOutEvent(self, event):
        self.pan = None
        self.live.cancel_touch()


class Shortcut(QPushButton):
    def __init__(self, icon, name, description, action, tone):
        super().__init__()
        self.icon_name, self.name, self.description, self.tone = icon, name, description, tone
        self.clicked.connect(lambda: action())
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(67)
        self.setAccessibleName(name)
        self.setToolTip(description)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = self.width()
        p.setPen(Qt.NoPen)
        if self.underMouse() or self.hasFocus():
            p.setBrush(QColor(C["hover"]))
            p.drawRoundedRect(QRectF(self.rect()), 10, 10)
        tint = QColor(C[self.tone])
        tint.setAlpha(25)
        p.setBrush(tint)
        p.drawRoundedRect(QRectF(6, 13, 41, 41), 12, 12)
        p.drawPixmap(16, 23, glyph(self.icon_name, C[self.tone], 21))
        text(p, QRectF(60, 9, w-80, 24), self.name, 15, C["ink"], True)
        text(p, QRectF(60, 33, w-70, 23), self.description, 13, C["dim"])
        p.drawPixmap(w-21, 15, glyph("next", C["muted"], 15))
        p.end()


class Live(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.session = self.touch = None
        self.enabling = None
        self.await_status_until = 0
        self.touch_generation = None
        self.demo = False
        self.feedback_until = 0
        self.pending = []
        self.retry = 0
        info = layout(self, gap=12)
        self.preview = Preview(self)
        bar = row(7)
        self.unlock = button("Enable touch", icon="lock", kind="normal",
                             tip="Enable manual taps and drags on this iPhone")
        self.unlock.setCheckable(True)
        self.unlock.toggled.connect(self.update_touch)
        self.unlock.clicked.connect(self.toggle_touch)
        bar.addWidget(self.unlock)
        self.pause = button("Pause", self.toggle, "pause")
        bar.addWidget(self.pause)
        bar.addSpacing(6)
        self.zoom_hint = label("", "dim")
        self.zoom_hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        bar.addWidget(self.zoom_hint, 1)
        self.smaller = button(icon="minus", action=lambda: self.preview.set_zoom(self.preview.zoom-10),
                              tip="Zoom out")
        self.percent = label("100%", "bold")
        self.percent.setFixedWidth(50)
        self.percent.setAlignment(Qt.AlignCenter)
        self.bigger = button(icon="plus", action=lambda: self.preview.set_zoom(self.preview.zoom+10),
                             tip="Zoom in")
        self.fit = button("Fit", lambda: self.preview.set_zoom(100), tip="Show the entire phone")
        self.full = button("Full screen", host.toggle_fullscreen, "expand", tip="Toggle full screen · F11")
        for widget in (self.smaller, self.percent, self.bigger, self.fit, self.full):
            bar.addWidget(widget)
        info.addLayout(bar)
        self.update_zoom()
        self.hero = Recommendation("Live coach")
        info.addWidget(self.hero)
        self.stack = QStackedWidget()
        info.addWidget(self.stack, 1)
        welcome = QWidget()
        grid = layout(welcome, horizontal=True, gap=15)
        recent = panel()
        col = layout(recent, gap=6, inset=(15, 11, 12, 13))
        top = heading("history", "Recent decisions")
        top.addWidget(button("View all", lambda: self.host.go(1), kind="link"))
        col.addLayout(top)
        self.hands = hand_list()
        self.hands.itemClicked.connect(self.open_hand)
        self.hands.itemActivated.connect(self.open_hand)
        col.addWidget(self.hands, 1)
        self.empty = label("Completed hands will show up here.", "dim", True)
        col.addWidget(self.empty)
        grid.addWidget(recent, 11)
        quick = panel()
        options = layout(quick, gap=4, inset=(14, 17, 14, 14))
        options.addLayout(heading("bolt", "Quick start"))
        options.addSpacing(4)
        for idx, parts in enumerate((
                ("play", "Try live demo", "Watch two example hands", lambda: self.start(True), "accent"),
                ("book", "Practice saved hands", "Choose a move, then compare", self.host.practice, "gold"))):
            if idx:
                options.addWidget(rule())
            options.addWidget(Shortcut(*parts))
        options.addStretch()
        self.summary = panel("well")
        stats = layout(self.summary, True, 6, (8, 12, 8, 12))
        self.figures = []
        for title in ("Hands", "Decisions", "Starred"):
            value = label("", "title")
            caption = label(title, "dim")
            group = layout(gap=3)
            for line in (value, caption):
                line.setAlignment(Qt.AlignCenter)
                group.addWidget(line)
            self.figures.append(value)
            stats.addLayout(group, 1)
        options.addWidget(self.summary)
        grid.addWidget(scroll(quick), 9)
        self.stack.addWidget(welcome)
        play = QWidget()
        active = layout(play, gap=12)
        self.odds = LiveOdds()
        active.addWidget(self.odds)
        lower = row(15)
        active.addLayout(lower, 1)
        self.mix = Mix()
        self.feed = Feed()
        lower.addWidget(self.mix, 10)
        lower.addWidget(self.feed, 11)
        self.stack.addWidget(play)
        self.feedback = label("", "dim", True)
        self.feedback.setMinimumHeight(22)
        self.feedback.setMaximumHeight(42)
        footer = row(10)
        footer.addWidget(self.feedback, 1)
        self.timing = label("", "small")
        self.timing.setToolTip("Read measures frame arrival through table recognition. "
                               "Live and Prepared measure the time after verification to calculate or match a move.")
        self.timing_at = 0
        self.timing_move = None
        footer.addWidget(self.timing)
        info.addLayout(footer)
        self.timer = QTimer(self)
        self.timer.setInterval(25)
        self.timer.timeout.connect(self.poll)
        self.last = None
        self.shown = None

    def update_zoom(self):
        zoom = self.preview.zoom
        ready = bool(self.preview.jpeg and not self.demo)
        self.percent.setText(f"{zoom}%" if ready else "Fit")
        self.smaller.setEnabled(ready and zoom > 100)
        self.bigger.setEnabled(ready and zoom < 200)
        self.fit.setEnabled(ready and zoom > 100)
        self.percent.setToolTip("Scroll or right-drag to pan. Ctrl+scroll to zoom.")
        self.zoom_hint.setText("Scroll or right-drag to pan" if ready and zoom > 100 else "")
        self.zoom_hint.setVisible(self.width() >= 800)

    def resizeEvent(self, event):
        self.zoom_hint.setVisible(self.width() >= 800)

    def open_hand(self, item):
        ident = item.data(Qt.UserRole)["id"]
        self.host.go(1)
        self.host.archive.open_id(ident)

    def recent(self):
        history = self.host.archive.items
        counts = (len(history), sum(rec.get("decisions", 0) for rec in history),
                  sum(rec["star"] for rec in history))
        for field, value in zip(self.figures, counts):
            field.setText(f"{value:,}")
        items = [it for it in history if it["action"]]
        self.hands.clear()
        self.empty.setVisible(not items)
        for rec in items:
            add_hand(self.hands, {**rec, "stage":rec["decision_street"]})

    def feedback_msg(self, msg):
        self.feedback.setText(msg)
        self.feedback.setToolTip(msg)
        self.feedback_until = monotonic() + 4

    def update_touch(self):
        if not self.unlock.isChecked():
            self.cancel_touch()
        self.unlock.setText(" Enabling…" if self.enabling else
                            " Touch on" if self.unlock.isChecked() else " Enable touch")
        self.unlock.setProperty("glyph", "unlock" if self.unlock.isChecked() else "lock")
        paint_icon(self.unlock)
        self.preview.setCursor(Qt.PointingHandCursor if self.unlock.isChecked() else Qt.ArrowCursor)

    def lock_touch(self):
        if self.enabling:
            self.enabling.set()
            self.enabling = None
            self.await_status_until = 0
            self.update_touch()
        self.unlock.setChecked(False)
        self.cancel_touch()

    def toggle_touch(self, checked):
        if not checked:
            return self.feedback_msg("Touch off in Coach. PhoneUse input stays on.")
        session = self.session
        if not session or self.demo or not self.preview.jpeg or self.host.page() != 0:
            self.lock_touch()
            return self.feedback_msg("Connect your iPhone and open Live table first.")
        issue = session.phone_input_status()
        if issue == "":
            self.touch_generation = session.stream_generation
            return self.feedback_msg("Touch on. Click to tap or drag to swipe.")
        self.unlock.setChecked(False)
        if issue != "Input off":
            return self.feedback_msg(issue or "Waiting for PhoneUse input status.")

        # The shared input switch belongs to PhoneUse. Never request agent
        # permission or make the preview interactive before live status agrees.
        request = self.enabling = Event()
        self.touch_generation = session.stream_generation
        self.unlock.setEnabled(False)
        self.update_touch()
        self.feedback_msg("Turning on manual input in PhoneUse…")

        def finished(ok, result):
            if self.enabling is not request or self.session is not session:
                return
            if not ok:
                self.lock_touch()
                self.feedback_msg(result)
            else:
                self.await_status_until = monotonic() + 3
            self.poll()

        self.host.work(lambda: e.enable_phone_input(request), finished)

    def sync_touch(self, jpeg, issue):
        ready = bool(self.session and jpeg and self.preview.jpeg and not self.demo
                     and self.host.page() == 0)
        if (self.enabling or self.unlock.isChecked()) and (
                not ready or self.session.stream_generation != self.touch_generation):
            self.lock_touch()
            self.feedback_until = 0
        if self.enabling:
            if issue not in ("", "Input off"):
                self.lock_touch()
                self.feedback_msg(issue or "Touch unavailable. Check your phone connection.")
            elif self.await_status_until and issue == "":
                self.enabling = None
                self.await_status_until = 0
                self.unlock.setChecked(True)
                self.feedback_msg("Touch on. Click to tap or drag to swipe.")
            elif self.await_status_until and monotonic() >= self.await_status_until:
                self.lock_touch()
                self.feedback_msg("PhoneUse hasn't confirmed input. Click Enable touch to try again.")
        elif issue != "" and self.unlock.isChecked():
            self.lock_touch()
            self.feedback_msg(issue or "Touch unavailable.")
        self.unlock.setEnabled(ready and self.enabling is None)

    def cancel_touch(self):
        if self.touch:
            self.touch.cancel()

    def press(self, point):
        session = self.session
        if not (self.unlock.isChecked() and point and self.preview.jpeg and session) or self.touch or self.demo:
            return
        issue = session.phone_input_status()
        if issue is None or issue:
            return self.feedback_msg(issue or "Phone input is unavailable.")
        touch = self.touch = e.PhoneTouch(point, self.preview.jpeg, session.stop)

        def sent(ok, value):
            if self.touch is touch:
                self.touch = None
            if session is self.session and value:
                self.feedback_msg("Touch sent" if ok else value)
        self.host.work(touch.send, sent)

    def toggle(self):
        if self.session and not self.demo:
            self.stop()
        else:
            self.start()

    def start(self, demo=False, review=None):
        if self.session:
            self.stop()
        self.demo = demo
        self.hero.caption = "Demo decision" if demo else "Live coach"
        self.pause.setText(" End demo" if demo else " Pause")
        self.pause.setProperty("glyph", "stop" if demo else "pause")
        paint_icon(self.pause)
        self.preview.reset("Starting demo" if demo else "Waiting for iPhone")
        self.session = e.LiveCoach(practice_frames if demo else e.phone_frames, infer=e.live_decision, review_image=review)
        self.shown = self.last = None
        self.feedback_until = 0
        self.poll()
        self.timer.start(25)

    def stop(self):
        self.timer.stop()
        self.lock_touch()
        if self.session:
            self.session.close()
        self.save(force=True)
        self.session = None
        self.demo = False
        self.shown = self.last = None
        self.hero.caption = "Live coach"
        self.pause.setText(" Resume")
        self.pause.setProperty("glyph", "play")
        paint_icon(self.pause)
        self.preview.reset("Live view paused")
        self.feedback_until = 0
        self.poll()
        if self.pending:
            self.timer.start(1000)
        else:
            self.timer.setInterval(25)

    def save(self, force=False):
        if self.session:
            completed = self.session.take_completed_activity()
            if completed:
                self.pending.extend(completed)
                del self.pending[:-e.HISTORY_LIMIT]
        if self.pending and (force or self.retry < monotonic()):
            try:
                self.host.archive.prepare()
                e.activity_archive.save_hands(self.pending)
            except (e.sqlite3.Error, OSError):
                self.retry = monotonic()+3
                self.feedback_msg("History is busy. Retrying the save…")
            else:
                self.pending.clear()
                self.host.archive.refresh()

    def poll(self):
        session = self.session
        confirmed_board = ()
        facts = stats = read_ms = move = None
        table = False
        if session:
            with session.change:
                jpeg, decision, msg, hole = session.snapshot()
                table = session.rebet_active
                if hole:
                    confirmed_board = session.confirmed_board
                if table and jpeg:
                    read_ms = session.read_ms
                    if hole and not session.card_notice:
                        facts, stats = session.facts, session.odds
                    if decision and session.solve_ms is not None:
                        move = session.was_prepared, session.solve_ms
                actions = session.observed_actions()
                issue = session.phone_input_status()
        else:
            jpeg, decision, msg, hole, actions, issue = None, None, "Mirroring paused.", (), None, None
        self.save()
        self.odds.show_stats(facts, stats)
        if read_ms is None:
            self.timing.clear()
            self.timing_at = 0
        elif monotonic() >= self.timing_at or move != self.timing_move:
            timing = f"Read {read_ms:.0f} ms"
            if move:
                source = "Prepared" if move[0] else "Live"
                elapsed = "<1" if move[1] < 1 else f"{move[1]:.0f}"
                timing += f"   ·   {source} {elapsed} ms"
            self.timing.setText(timing)
            self.timing_move = move
            self.timing_at = monotonic()+.5
        if not session and not self.pending:
            self.timer.stop()
        if (jpeg is not self.shown or (jpeg and table != self.preview.table)) and self.host.page() == 0:
            if jpeg:
                self.preview.present(jpeg, self.demo, table)
            else:
                self.preview.reset()
            self.shown = jpeg
        self.sync_touch(jpeg, issue)
        hint = "Enable manual taps and drags on the iPhone"
        if self.enabling:
            hint = "Waiting for PhoneUse to confirm manual input…"
        elif self.unlock.isChecked():
            hint = "Turn off touch in Coach. PhoneUse input stays on."
        elif issue == "Input off" and jpeg:
            hint = "Click Enable touch to turn on manual input in PhoneUse and Coach."
        elif issue and jpeg:
            hint = f"{issue} in PhoneUse. The preview is read-only."
        elif self.demo:
            hint = "The practice table is read-only."
        elif not jpeg:
            hint = "Waiting for iPhone video."
        if self.unlock.toolTip() != hint:
            self.unlock.setToolTip(hint)
            self.unlock.setAccessibleName(hint)
        status = "Demo" if self.demo else ("iPhone connected" if jpeg else "Connecting" if session else "Paused")
        caption = "●  " + status if jpeg else status
        if self.host.state.text() != caption:
            self.host.state.setText(caption)
            self.host.state.setObjectName("chip" if jpeg else "dim")
            self.host.state.style().unpolish(self.host.state)
            self.host.state.style().polish(self.host.state)
            self.host.state.updateGeometry()
        stamp = id(decision), msg, hole, confirmed_board, actions, bool(jpeg), self.demo, id(self.preview.demo)
        if self.last != stamp:
            self.last = stamp
            active = actions is not None or bool(decision) or bool(hole) or self.demo or msg.startswith("Rebet")
            self.stack.setCurrentIndex(1 if active else 0)
            title, reason = e.idle_message(msg, bool(jpeg), bool(session), actions)
            display = list(actions or [])
            stage = ""
            board = list(confirmed_board)
            if self.demo and self.preview.demo:
                demo = self.preview.demo
                board = demo["board"]
                stage = e.BY_COUNT[len(board)]
                names = {"post_sb":"Small blind", "post_bb":"Big blind", "bet":"Bet", "raise":"Raise to"}
                for step in reversed(demo["history"]):
                    verb = names.get(step["type"], step["type"].capitalize())
                    display.append((f"Seat {step['seat']}" if step["seat"] else "You",
                                    verb+(" "+str(step["to"]) if "to" in step else "")))
            elif actions and actions[0][0] == "Rebet":
                stage = actions[0][1].partition(" · ")[0]
            self.hero.update_hand(decision, title, reason, e.valid(hole, (2,)), board, stage)
            if active:
                self.mix.populate(decision, "Waiting for a verified decision. Keep the table visible from the opening blinds.")
                self.feed.populate(display, keep=True)
        if monotonic() >= self.feedback_until:
            note = msg if decision or self.demo or msg.startswith(("Rebet", "Poker Now")) else (
                hint if jpeg and issue else
                "Click Enable touch to control your iPhone." if jpeg and not self.unlock.isChecked()
                else "Click or drag inside the preview to send a touch." if jpeg else
                "Connect via USB or enable Screen Mirroring in PhoneUse." if session else
                  "You can still review saved hands in History.")
            if self.feedback.text() != note:
                self.feedback.setText(note)
                self.feedback.setToolTip(note)
