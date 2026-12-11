"""Reusable desktop controls, vector icons, and card drawing."""
import engine as e
from PySide6.QtCore import Qt, QSize, QRectF, QPointF, QEvent, QTimer, Signal
from PySide6.QtGui import (QPainter, QPainterPath, QPen, QColor, QFont, QFontMetrics,
                          QLinearGradient, QPixmap, QIcon, QImage)
from PySide6.QtWidgets import (QApplication, QWidget, QLabel, QPushButton, QHBoxLayout,
                               QVBoxLayout, QFrame, QScrollArea, QSizePolicy)
from PySide6.QtSvg import QSvgRenderer

DARK = dict(bg="#0c1016", header="#10151d", panel="#141a23", soft="#1b2330",
            edge="#26303e", line="#232c39", ink="#f4f7fb", dim="#9eacbe", muted="#8392aa",
            accent="#64e8bd", hover="#222e3e", tint="#193731", fill="#64e8bd",
            red="#ff8393", gold="#f6c577", blue="#88aefc", entry="#10161f")
LIGHT = dict(bg="#eff3f6", header="#ffffff", panel="#ffffff", soft="#edf2f6",
             edge="#d6dfe7", line="#e4e9ef", ink="#182232", dim="#536579", muted="#64748a",
             accent="#007a60", hover="#e5edf3", tint="#d7f5eb", fill="#57ddb0",
             red="#bd3a51", gold="#a56505", blue="#2f67bd", entry="#f8fafc")
C = DARK.copy()
PATHS = {
    "minus": "M5 12h14",
    "expand": "M9 4H4v5m11-5h5v5M4 15v5h5m6 0h5v-5",
    "phone": "M7 2h10q2 0 2 2v16q0 2-2 2H7q-2 0-2-2V4q0-2 2-2M10 5h4m-3 14h2",
    "table": "M2 12a10 7 0 1 0 20 0a10 7 0 1 0-20 0M7 12h.5m4 0h.5m4 0h.5",
    "live": "M8.5 8.5a5 5 0 0 0 0 7m7 0a5 5 0 0 0 0-7M5 5a10 10 0 0 0 0 14m14 0a10 10 0 0 0 0-14M11 12a1 1 0 1 0 2 0a1 1 0 1 0-2 0",
    "history": "M3 11a9 9 0 1 1 2 7M3 5v6h6m3-4v6l4 2",
    "cards": "M10 3h10q1 0 1 1v15q0 1-1 1H10q-1 0-1-1V4q0-1 1-1M6 6 2 7l4 15 5-1m4-13-2.5 3.5L15 15l2.5-3.5z",
    "star": "m12 2 3 6.5 7 1-5 5 1 7-6-3.5-6 3.5 1-7-5-5 7-1z",
    "plus": "M5 12h14M12 5v14", "next":"m9 5 7 7-7 7", "arrow":"M3 12h17m-6-6 6 6-6 6",
    "pause": "M7 5v14M16 5v14", "play":"M6 4v16l14-8z", "stop":"M5 5h14v14H5z",
    "pic":"M4 3h16q1 0 1 1v16q0 1-1 1H4q-1 0-1-1V4q0-1 1-1M3 17l5-5 4 4 5-6 4 5M8 8a1 1 0 1 0 2 0a1 1 0 1 0-2 0",
    "cam":"M3 7h4l2-3h6l2 3h4q1 0 1 2v10q0 1-1 1H3q-1 0-1-1V9q0-2 1-2M8.5 13a3.5 3.5 0 1 0 7 0a3.5 3.5 0 1 0-7 0",
    "edit":"M15 5l4 4M4 16 17 3q1-1 2 0l2 2q1 1 0 2L8 20l-5 1z",
    "pin":"m15 3 6 6m-7-5-5 6-4 1 8 8 1-4 6-6M9 15l-6 6",
    "sun":"M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5M7.5 12a4.5 4.5 0 1 0 9 0a4.5 4.5 0 1 0-9 0",
    "moon":"M21 14A9 9 0 0 1 10 3a9.5 9.5 0 1 0 11 11z",
    "lock":"M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3m-4 4v3",
    "unlock":"M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0m-4 7v3",
    "mix":"M4 6h16M4 12h11M4 18h6", "pulse":"M2 12h5l3-8 4 16 3-8h5",
    "copy":"M9 9h12v12H9zM5 15H3V3h12v2", "note":"M4 3h16v12l-6 6H4zM14 21v-6h6M8 7h8M8 11h5",
    "search":"M3 10a7 7 0 1 0 14 0a7 7 0 1 0-14 0M15 15l6 6",
    "check":"m4 12 5 5L20 6", "cross":"M6 6l12 12M6 18 18 6",
    "refresh":"M21 10a9 9 0 1 0-2 8M21 4v6h-6",
    "bolt":"m14 2-11 12h8l-1 8 11-13h-8z",
    "book":"M12 6Q8 3 2 5v14q6-2 10 1 4-3 10-1V5q-6-2-10 1v14",
    "zoom":"M3 10a7 7 0 1 0 14 0a7 7 0 1 0-14 0M15 15l6 6M7 10h6m-3-3v6",
}
SPADE = "M12 1C9 6 2 8 2 14a5 5 0 0 0 8.7 3.5Q10 21 8 23h8q-2-2-2.7-5.5A5 5 0 0 0 22 14C22 8 15 6 12 1Z"


def vector(body, size, dpr=2):
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">{body}</svg>'
    pix = QPixmap(int(size*dpr), int(size*dpr))
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    pix.setDevicePixelRatio(dpr)
    return pix


def glyph(name, color, size=20):
    path = PATHS[name]
    return vector(f'<path d="{path}" stroke="{color}" stroke-width="1.85" stroke-linejoin="round" '
                  'stroke-linecap="round" fill="none"/>', size)


def logo(size):
    return vector('<rect width="24" height="24" rx="6" fill="#64e8bd"/>'
                  f'<path d="{SPADE}" fill="#0a211f" transform="translate(2 1.6) scale(.835)"/>'
                  '<path d="M6.6 12Q12 6 17.4 12Q12 18 6.6 12" fill="#64e8bd"/>'
                  '<circle cx="12" cy="12" r="2" fill="#0a211f"/>', size)


def font(px, bold=False, face="Segoe UI"):
    f = QFont(face)
    f.setPixelSize(px)
    f.setWeight(QFont.DemiBold if bold else QFont.Normal)
    return f


def layout(parent=None, horizontal=False, gap=10, inset=0):
    box = (QHBoxLayout if horizontal else QVBoxLayout)(parent)
    box.setContentsMargins(*((inset,)*4 if isinstance(inset, int) else inset))
    box.setSpacing(gap)
    return box


def row(gap=10, inset=0):
    return layout(horizontal=True, gap=gap, inset=inset)


def panel(kind="panel"):
    w = QFrame()
    w.setObjectName(kind)
    return w


def label(text="", role="body", wrap=False):
    w = QLabel(text)
    w.setTextFormat(Qt.PlainText)
    w.setObjectName(role)
    if wrap:
        w.setWordWrap(True)
        w.setMinimumWidth(20)
        w.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return w


def rule():
    line = panel("rule")
    line.setFixedHeight(1)
    return line


def mark(name, role="accent", size=20):
    w = label()
    w.setFixedSize(size, size)
    w.setProperty("glyph", name)
    w.setProperty("color", role)
    w.setPixmap(glyph(name, C[role], size))
    return w


def heading(name, title):
    bar = row(9)
    bar.addWidget(mark(name))
    bar.addWidget(label(title, "title"))
    bar.addStretch()
    return bar


def button(text="", action=None, icon=None, kind="normal", tip=None):
    w = QPushButton((" " if icon and text else "") + text)
    w.setObjectName(kind)
    w.setCursor(Qt.PointingHandCursor)
    w.setMinimumHeight(35)
    if action:
        w.clicked.connect(lambda: action())
    if icon:
        w.setProperty("glyph", icon)
        w.setIconSize(QSize(18, 18))
        if not text:
            w.setFixedWidth(36)
        w.toggled.connect(lambda: paint_icon(w))
        paint_icon(w)
    if tip:
        w.setToolTip(tip)
        w.setAccessibleName(tip)
    return w


def paint_icon(w):
    name = w.property("glyph")
    if not name:
        return
    if isinstance(w, QLabel):
        w.setPixmap(glyph(name, C[w.property("color")], w.width()))
    else:
        color = "#0d2422" if w.objectName() == "primary" else (
            C["accent"] if w.isChecked() or w.objectName() == "link" else C["dim"])
        w.setIcon(QIcon(glyph(name, color)))


def scroll(widget):
    s = QScrollArea()
    s.setWidgetResizable(True)
    s.setFrameShape(QFrame.NoFrame)
    s.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    s.setWidget(widget)
    s.setMinimumWidth(0)
    return s


def set_theme(window, light=False):
    C.update(LIGHT if light else DARK)
    QApplication.instance().setStyleSheet("""
    QWidget {font: 14px "Segoe UI"; color: %(ink)s; background: transparent; border: none;}
    QMainWindow, QDialog, QMessageBox, QMenu {background: %(bg)s;}
    #header {background: %(header)s; border-bottom: 1px solid %(edge)s;}
    QFrame#panel {background: %(panel)s; border: 1px solid %(edge)s; border-radius: 17px;}
    QFrame#well {background: %(soft)s; border: 1px solid %(edge)s; border-radius: 11px;}
    #rule {background: %(line)s;}
    QLabel#title {font: 600 17px "Segoe UI";}
    QLabel#brand {font: 600 21px "Segoe UI"; letter-spacing: -0.4px;}
    QLabel#brandAccent {font: 600 21px "Segoe UI"; color: %(accent)s; letter-spacing: -0.4px;}
    QLabel#dim {color: %(dim)s; font-size: 13px;}
    QLabel#small {color: %(muted)s; font-size: 12px;}
    QLabel#kicker {color: %(dim)s; font: 600 11px "Segoe UI";letter-spacing: 1px;}
    QLabel#bold {font: 600 14px "Segoe UI";}
    QLabel#accent {color: %(accent)s; font-weight: 600;}
    QLabel#good {color: %(accent)s; font: 600 13px "Segoe UI";}
    QLabel#alert {color: %(red)s; font-weight: 600;}
    QLabel#chip {border-radius: 7px; background: %(tint)s; color: %(accent)s; padding: 4px 9px; font: 600 12px "Segoe UI";}
    QPushButton { background: %(soft)s; border: 1px solid %(edge)s; border-radius: 9px;
                  padding: 1px 12px; font: 600 13px "Segoe UI"; }
    QPushButton#flat, QPushButton#link, QPushButton#nav {background: transparent; border: none; padding: 1px 8px; color: %(dim)s;}
    QPushButton#nav {padding: 2px 16px; font-size: 14px; border-radius: 10px; min-height: 36px;}
    QPushButton#link {color: %(accent)s;}
    QPushButton:hover, QPushButton#flat:hover, QPushButton#nav:hover, QPushButton#link:hover {background: %(hover)s; color: %(ink)s;}
    QPushButton:checked, QPushButton#nav:checked, QPushButton#flat:checked {background: %(tint)s; color: %(accent)s;}
    QPushButton#primary {background: %(fill)s; color: #0b2420; border:none; padding: 2px 15px; font-size: 14px;}
    QPushButton#primary:hover {background:#8cf3ce;}
    QPushButton:pressed {background: %(edge)s;}
    QPushButton:disabled, QPushButton#primary:disabled {color: %(muted)s; background: %(soft)s;}
    QPushButton:focus, QLineEdit:focus, QPlainTextEdit:focus, QListWidget:focus {border:1px solid %(accent)s;}
    QLineEdit, QPlainTextEdit, QComboBox {background:%(entry)s; border:1px solid %(edge)s; border-radius:8px; padding:7px 9px;
                        selection-background-color: %(tint)s;selection-color: %(ink)s;}
    QComboBox {padding-right: 18px;}
    QComboBox::drop-down {width: 22px; border: none;}
    QComboBox QAbstractItemView {background:%(panel)s; selection-background-color:%(tint)s;selection-color:%(accent)s;}
    QCheckBox {spacing: 8px; font-size: 13px;}
    QCheckBox::indicator {width: 16px; height: 16px;}
    QCheckBox::indicator:unchecked {border: 1px solid %(muted)s; border-radius: 4px; background: %(entry)s;}
    QCheckBox::indicator:unchecked:hover {border: 1px solid %(accent)s;}
    QScrollBar:vertical {background:transparent; width:9px; margin:1px;}
    QScrollBar::handle:vertical {background:%(edge)s; min-height:22px; border-radius:4px;}
    QScrollBar::handle:vertical:hover {background:%(muted)s;}
    QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height: 0px;}
    QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent;}
    QListWidget {outline: none; border: 1px solid transparent; border-radius:8px;}
    QToolTip {color:%(ink)s; background:%(soft)s; border:1px solid %(edge)s; padding:5px;}
    QSplitter::handle {background:transparent;}
    """ % C)
    for w in window.findChildren(QWidget):
        if w.property("glyph"):
            paint_icon(w)
        w.update()


def text(p, rect, s, px, color, bold=False, align=Qt.AlignLeft, face="Segoe UI"):
    p.setFont(font(px, bold, face))
    p.setPen(QColor(color))
    s = p.fontMetrics().elidedText(s, Qt.ElideRight, max(0, int(rect.width())))
    p.drawText(rect, align | Qt.AlignVCenter, s)


def card(p, x, y, w, h, key="", dark=True):
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    r = QRectF(x, y, w, h)
    radius = w * .136
    if not key:
        p.setBrush(QColor(4, 15, 22, 45) if dark else QColor(C["soft"]))
        p.setPen(QPen(QColor(198, 240, 229, 54) if dark else QColor(C["edge"]), 1.2, Qt.DashLine))
        p.drawRoundedRect(r, radius, radius)
        p.restore()
        return
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(0, 0, 0, 50))
    p.drawRoundedRect(r.translated(0, 2), radius, radius)
    p.setBrush(QColor("#fafbff"))
    p.drawRoundedRect(r, radius, radius)
    color = "#d73450" if key[-1] in "dh" else "#152238"
    value = key[0] if key[0] != "T" else "10"
    px = round(w*(.46 if len(value) > 1 else .55))
    text(p, QRectF(x+w*.1, y, w*.84, h*.48), value, px, color, True)
    text(p, QRectF(x, y+h*.36, w*.92, h*.60), e.SUITS[key[-1]], round(w*.66), color,
         False, Qt.AlignRight, "Segoe UI Symbol")
    p.restore()
