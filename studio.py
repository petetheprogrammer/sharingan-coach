"""Sharingan Coach for Windows. Uses the locally installed decision and video services."""
import argparse
import ctypes
from pathlib import Path
import queue
import sys
import threading
import traceback
from datetime import datetime
import engine as e
from ui import *
from mirror import Live
from archive import Archive
from practice import Practice
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QMainWindow, QStackedWidget, QButtonGroup, QMessageBox
from PySide6.QtGui import QShortcut, QKeySequence
from PySide6.QtNetwork import QLocalServer, QLocalSocket

PREFS = e.ROOT / "logs" / "studio.ini"
LOG = e.ROOT / "logs" / "studio-errors.log"


def report_error(typ, value, tb):
    with LOG.open("a", encoding="utf8") as output:
        print(datetime.now().isoformat(), file=output)
        traceback.print_exception(typ, value, tb, file=output)


class Studio(QMainWindow):
    def __init__(self, prefs=PREFS, *, watch=True, capture=None):
        super().__init__()
        self.setWindowTitle("Sharingan Coach")
        self.settings = QSettings(str(prefs), QSettings.IniFormat)
        self.setMinimumSize(954, 666)
        self.resize(1420, 940)
        self.tasks = queue.Queue()
        self.worker_timer = QTimer(self)
        self.worker_timer.timeout.connect(self.check_tasks)
        self.worker_timer.start(50)
        self.setWindowIcon(QIcon(logo(128)))
        holder = QWidget()
        self.setCentralWidget(holder)
        root = layout(holder, horizontal=True, gap=0)
        main = layout(gap=0)
        root.addLayout(main, 1)
        header = panel("header")
        main.addWidget(header)
        header.setFixedHeight(64)
        top = layout(header, True, 0, (18, 0, 18, 0))
        brand = label()
        brand.setPixmap(logo(37))
        top.addWidget(brand)
        top.addSpacing(11)
        self.wordmark = QWidget()
        words = layout(self.wordmark, True, 5)
        words.addWidget(label("Sharingan", "brand"))
        words.addWidget(label("Coach", "brandAccent"))
        top.addWidget(self.wordmark)
        top.addStretch()
        self.buttons = QButtonGroup(self)
        for i, (name, icon) in enumerate((("Live table", "live"), ("History", "history"))):
            btn = button(name, lambda j=i: self.go(j), icon, "nav", name + f"  ·  Ctrl+{i+1}")
            btn.setCheckable(True)
            self.buttons.addButton(btn, i)
            top.addWidget(btn)
            top.addSpacing(3)
            QShortcut(QKeySequence(f"Ctrl+{i+1}"), self, activated=lambda j=i: self.go(j))
        top.addStretch()
        self.state = label("Connecting", "dim")
        self.state.setFixedHeight(29)
        self.state.setAlignment(Qt.AlignCenter)
        self.state.setMinimumWidth(141)
        top.addWidget(self.state)
        top.addSpacing(14)
        self.pin = button(icon="pin", kind="flat", tip="Always on top")
        self.pin.setCheckable(True)
        self.pin.toggled.connect(self.pin_window)
        top.addWidget(self.pin)
        top.addSpacing(2)
        self.theme = button(action=self.switch_theme, icon="sun", kind="flat", tip="Switch theme")
        top.addWidget(self.theme)
        self.pages = QStackedWidget()
        self.pages.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.body = row(0)
        self.body.addWidget(self.pages)
        main.addLayout(self.body, 1)
        self.live = Live(self)
        root.insertWidget(0, self.live.preview)
        self.archive = Archive(self)
        for page in (self.live, self.archive):
            self.pages.addWidget(page)
        self.buttons.button(0).setChecked(True)
        self.light = self.settings.value("light", False, bool)
        self.apply_theme()
        self.archive.refresh()
        QShortcut(QKeySequence("Escape"), self, activated=self.live.cancel_touch)
        QShortcut(QKeySequence("F11"), self, activated=self.toggle_fullscreen)
        self.restore_maximized = False
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self.search)
        if watch:
            self.live.start(review=capture)
        else:
            self.live.stop()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "live"):
            self.arrange()

    def arrange(self):
        preview = self.live.preview
        preview.updateGeometry()
        live = self.page() == 0
        room = self.width() - (preview.sizeHint().width() if live else 0)
        self.wordmark.setVisible(room >= 850)
        margin = 18 if live else max(18, (room-1580)//2)
        v = 14 if self.height() > 815 else 9
        self.body.setContentsMargins(margin, v, margin, v)

    def toggle_fullscreen(self):
        self.live.cancel_touch()
        if self.isFullScreen():
            self.showMaximized() if self.restore_maximized else self.showNormal()
        else:
            self.restore_maximized = self.isMaximized()
            self.showFullScreen()
        self.live.full.setText(" Exit full screen" if self.isFullScreen() else " Full screen")

    def work(self, task, callback):
        def run():
            try:
                result = task()
            except (ValueError, OSError, e.LocalServiceError) as exc:
                self.tasks.put((callback, False, str(exc)))
            except Exception:
                report_error(*sys.exc_info())
                self.tasks.put((callback, False, "The operation failed. Check studio-errors.log for details."))
            else:
                self.tasks.put((callback, True, result))
        threading.Thread(target=run, daemon=True).start()

    def check_tasks(self):
        while True:
            try:
                callback, ok, result = self.tasks.get_nowait()
            except queue.Empty:
                return
            callback(ok, result)

    def page(self):
        return self.pages.currentIndex()

    def go(self, idx):
        self.live.lock_touch()
        self.pages.setCurrentIndex(idx)
        self.live.preview.setVisible(idx == 0)
        self.arrange()
        self.buttons.button(idx).setChecked(True)
        if idx == 1:
            self.archive.refresh()
        elif idx == 0:
            self.live.poll()

    def search(self):
        self.go(1)
        self.archive.query.setFocus()
        self.archive.query.selectAll()

    def practice(self):
        self.live.lock_touch()
        self.archive.refresh()
        dialog = Practice(self, self.archive.items)
        dialog.exec()
        dialog.deleteLater()

    def switch_theme(self):
        self.light = not self.light
        self.settings.setValue("light", self.light)
        self.apply_theme()

    def apply_theme(self):
        self.theme.setProperty("glyph", "moon" if self.light else "sun")
        set_theme(self, self.light)
        if self.isVisible():
            self.title_bar()

    def title_bar(self):
        if sys.platform == "win32" and not self.testAttribute(Qt.WA_DontShowOnScreen):
            hwnd = ctypes.c_void_p(int(self.winId()))
            for key, val in ((20, int(not self.light)), (35, int.from_bytes(bytes.fromhex(C["header"][1:]), "little"))):
                n = ctypes.c_uint32(val)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, key, ctypes.byref(n), ctypes.sizeof(n))

    def showEvent(self, event):
        super().showEvent(event)
        self.title_bar()

    def pin_window(self, on):
        was_maximized = self.isMaximized()
        full = self.isFullScreen()
        self.setWindowFlag(Qt.WindowStaysOnTopHint, on)
        self.showFullScreen() if full else self.showMaximized() if was_maximized else self.show()
        self.activateWindow()

    def bring_forward(self):
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        self.live.stop()
        if self.live.pending:
            answer = QMessageBox.question(self, "Saving history", "Some hands haven't been saved. Close anyway?",
                                          QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                event.ignore()
                return
        self.settings.sync()
        event.accept()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--paused-capture", type=Path)
    parser.add_argument("--paused", action="store_true")
    args = parser.parse_args()
    sys.excepthook = report_error
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Sharingan.Coach.Desktop")
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    app.setApplicationName("Sharingan Coach")
    name = "SharinganCoachStudio-" + e.os.environ["USERNAME"]
    client = QLocalSocket()
    client.connectToServer(name)
    if client.waitForConnected(300):
        client.disconnectFromServer()
        return 0
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.UserAccessOption)
    server.listen(name)
    capture = args.paused_capture.read_bytes() if args.paused_capture else None
    window = Studio(watch=not args.paused, capture=capture)

    def activate():
        sock = server.nextPendingConnection()
        if sock:
            sock.deleteLater()
        window.bring_forward()
    server.newConnection.connect(activate)
    window.showMaximized()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
