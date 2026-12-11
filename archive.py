import base64
from panels import *
from PySide6.QtWidgets import QComboBox, QDialog, QLineEdit, QPlainTextEdit, QMessageBox


class Archive(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.record = self.current = None
        self.items = []
        self.prepared = False
        self.settings = host.settings
        page = layout(self, horizontal=True, gap=16)
        left = panel()
        left.setMinimumWidth(318)
        left.setMaximumWidth(455)
        page.addWidget(left, 4)
        sidebar = layout(left, gap=12, inset=16)
        bar = heading("history", "Hand history")
        self.count = label("", "chip")
        bar.addWidget(self.count)
        bar.addWidget(button(action=self.refresh, icon="refresh", kind="flat", tip="Refresh saved hands"))
        sidebar.addLayout(bar)
        sidebar.addWidget(label(f"Only the latest {e.HISTORY_LIMIT} hands are kept, including starred hands.", "dim", True))
        filters = row(6)
        self.query = QLineEdit()
        self.query.setPlaceholderText("Cards, moves, dates or notes")
        self.query.setClearButtonEnabled(True)
        self.query.textChanged.connect(self.apply_filter)
        filters.addWidget(self.query)
        self.favorites = button(icon="star", tip="Show starred hands only")
        self.favorites.setCheckable(True)
        self.favorites.toggled.connect(self.apply_filter)
        filters.addWidget(self.favorites)
        sidebar.addLayout(filters)
        self.order = QComboBox()
        self.order.addItems(["Decisions first", "Newest first"])
        self.order.setAccessibleName("Hand history order")
        self.order.setCurrentIndex(0 if self.settings.value("decisionsFirst", True, bool) else 1)
        self.order.currentIndexChanged.connect(self.change_order)
        sidebar.addWidget(self.order)
        self.list = hand_list()
        self.list.currentItemChanged.connect(self.select)
        sidebar.addWidget(self.list, 1)
        sidebar.addWidget(button("Practice saved hands", host.practice, "book"))
        self.empty = label("No matching hands", "dim", True)
        sidebar.addWidget(self.empty)
        self.detail = QWidget()
        page.addWidget(self.detail, 10)
        right = layout(self.detail, gap=14)
        actions = row(8)
        self.pick = QComboBox()
        self.pick.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.pick.setMinimumContentsLength(9)
        self.pick.currentIndexChanged.connect(self.decision)
        actions.addWidget(self.pick, 1)
        self.star = button(action=self.save_star, icon="star", tip="Star this hand")
        self.star.setCheckable(True)
        self.note = button("Note", self.edit_note, "note")
        for w in (self.star, self.note):
            actions.addWidget(w)
        right.addLayout(actions)
        self.hero = Recommendation("Recorded decision")
        right.addWidget(self.hero)
        lower = row(14)
        self.mix = Mix()
        self.feed = Feed("Hand timeline")
        self.board = label()
        self.board.setAlignment(Qt.AlignCenter)
        self.board.setMaximumHeight(82)
        self.board.setScaledContents(False)
        self.feed.layout().insertWidget(1, self.board)
        lower.addWidget(self.mix, 9)
        lower.addWidget(self.feed, 11)
        right.addLayout(lower, 1)
        self.remark = label("", "dim", True)
        self.remark.setMaximumHeight(42)
        right.addWidget(self.remark)
        self.detail.hide()

    def prepare(self):
        if not self.prepared:
            e.prepare_history()
            self.prepared = True

    def refresh(self):
        try:
            self.prepare()
            records = e.load_index()
        except (OSError, e.sqlite3.Error):
            self.empty.setText("History could not be read. Try refreshing.")
            self.empty.show()
            return
        retained = {str(rec["id"]) for rec in records}
        for key in self.settings.allKeys():
            group, _, ident = key.partition("/")
            if group in ("note", "star") and ident.isdecimal() and ident not in retained:
                self.settings.remove(key)
        self.settings.sync()
        for rec in records:
            key = str(rec["id"])
            rec["star"] = self.settings.value("star/"+key, False, bool)
            rec["note"] = self.settings.value("note/"+key, "", str)
        self.items = records
        self.apply_filter()
        self.host.live.recent()

    def change_order(self, index):
        self.settings.setValue("decisionsFirst", index == 0)
        self.apply_filter()

    def apply_filter(self, *_):
        target = self.current["id"] if self.current else None
        old_index = self.pick.currentIndex()
        scroll_pos = self.list.verticalScrollBar().value()
        self.list.blockSignals(True)
        self.list.clear()
        terms = self.query.text().casefold().split()
        selected = 0
        ordered = self.items
        if self.order.currentIndex() == 0:
            ordered = sorted(ordered, key=lambda rec: not rec.get("decisions"))
        for rec in ordered:
            if self.favorites.isChecked() and not rec["star"]:
                continue
            if not all(token in (rec["search"] + " " + rec["note"].casefold()) for token in terms):
                continue
            if target == rec["id"]:
                selected = self.list.count()
            add_hand(self.list, rec)
        self.list.blockSignals(False)
        n = self.list.count()
        self.empty.setText("No matches. Try fewer words." if self.items else "Completed hands will appear here.")
        self.empty.setVisible(not n)
        self.count.setText(str(n))
        if n:
            self.list.setCurrentRow(selected)
            if self.current and self.current["id"] == target:
                if old_index >= 0:
                    self.pick.setCurrentIndex(old_index)
                self.list.doItemsLayout()
                if not self.query.text() and not self.favorites.isChecked():
                    self.list.verticalScrollBar().setValue(scroll_pos)
        else:
            self.current = self.record = None
            self.board.clear()
            self.hero.update_hand()
            self.mix.populate(None)
            self.feed.populate([])
            self.remark.clear()
            self.remark.setToolTip("")
            self.detail.hide()

    def open_id(self, ident):
        self.favorites.setChecked(False)
        self.query.clear()
        for i in range(self.list.count()):
            rec = self.list.item(i).data(Qt.UserRole)
            if rec["id"] == ident:
                self.list.setCurrentRow(i)
                self.list.scrollToItem(self.list.item(i))
                break

    def select(self, item, previous):
        if not item:
            return
        rec = item.data(Qt.UserRole)
        self.current = next(it for it in self.items if it["id"] == rec["id"])
        self.pick.blockSignals(True)
        self.pick.clear()
        try:
            hand = e.activity_archive.read_hand(rec["id"])
            if not isinstance(hand, dict) or not isinstance(hand.get("decisions"), list):
                raise ValueError
            self.record = hand
            for i, entry in enumerate(hand["decisions"]):
                result = entry["result"]
                self.pick.addItem(f"{i+1}   ·   {result['street'].capitalize()}   ·   {e.action_text(result)}")
            self.pick.setEnabled(bool(self.pick.count()))
            if not self.pick.count():
                self.pick.addItem("Activity only")
            self.pick.setCurrentIndex(self.pick.count()-1)
            self.star.setChecked(rec["star"])
            self.note.setText("Edit note" if rec["note"] else "Note")
            self.remark.setText(rec["note"].replace("\n", " "))
            self.remark.setToolTip(rec["note"])
            self.remark.setVisible(bool(rec["note"]))
            self.detail.show()
            self.render_timeline()
            self.decision(self.pick.currentIndex())
        except (OSError, e.sqlite3.Error, IndexError, KeyError, TypeError, ValueError):
            self.detail.hide()
            self.empty.setText("This saved hand could not be read.")
            self.empty.show()
        else:
            self.empty.hide()
        finally:
            self.pick.blockSignals(False)

    def render_timeline(self):
        hand = self.record
        view = hand.get("board_view") or {}
        self.board.hide()
        self.board.clear()
        if view.get("jpeg"):
            try:
                pix = QPixmap()
                if pix.loadFromData(base64.b64decode(view["jpeg"], validate=True)):
                    self.board.setPixmap(pix.scaled(206, 75, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                    self.board.setToolTip("Last captured board for the full hand")
                    self.board.show()
            except ValueError:
                pass
        rows = []
        if "streets" in hand:
            for street, n in [*e.STREETS.items(), ("Unclear street", "unknown")]:
                moves = hand["streets"].get(str(n))
                decisions = [d["result"] for d in hand["decisions"] if d["result"]["street"].capitalize() == street]
                if moves is None and not decisions and not (isinstance(n, int) and 0 < n <= view.get("count", 0)):
                    continue
                rows.append((street, "", True))
                rows.extend(moves or [("", "No actions captured")])
                rows.extend(("Coach", e.action_text(d)) for d in decisions)
        else:
            rows.extend(hand.get("rows") or [])
        self.feed.populate(rows)

    def decision(self, idx):
        entries = self.record["decisions"]
        entry = entries[idx] if entries and 0 <= idx < len(entries) else None
        res = entry["result"] if entry else None
        self.hero.update_hand(res, "Activity only", "No decision was recorded for this hand. Review the captured actions below.")
        self.mix.populate(res, "No strategy was captured for this hand.")

    def change(self, key, val):
        self.current[key] = val
        self.settings.setValue(f"{key}/{self.current['id']}", val)
        self.settings.sync()
        if self.settings.status() != self.settings.Status.NoError:
            QMessageBox.warning(self, "Hand history", "The change could not be saved to disk.")
        self.apply_filter()
        self.host.live.recent()

    def save_star(self):
        self.change("star", self.star.isChecked())

    def edit_note(self):
        target = self.current["id"]
        window = QDialog(self)
        window.setWindowTitle("Hand note")
        window.resize(460, 280)
        box = layout(window, gap=13, inset=20)
        box.addWidget(label("Note for " + self.current["stamp"], "bold"))
        edit = QPlainTextEdit()
        edit.setPlaceholderText("What would you try differently next time?")
        edit.setPlainText(self.current["note"])
        box.addWidget(edit, 1)
        bar = row()
        bar.addStretch()
        bar.addWidget(button("Cancel", window.reject, kind="flat"))
        bar.addWidget(button("Save note", window.accept, "check", "primary"))
        box.addLayout(bar)
        if window.exec():
            if self.current and self.current["id"] == target:
                self.change("note", edit.toPlainText().strip())
            else:
                QMessageBox.information(self, "Hand history", "This hand has expired. The note was not saved.")
