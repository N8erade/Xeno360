"""How the launcher looks: colors, the style sheet, game covers and the small widgets the pages are made of."""
from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSlider, QVBoxLayout, QWidget

AMBER, GREEN, BLUE, RED, GRAY = "#f0a63c", "#7fcf72", "#69b4ea", "#f08a72", "#8d929b"
TITLE_FONTS = ["Bahnschrift", "Segoe UI Variable Display", "Segoe UI", "Inter", "DejaVu Sans"]

STYLE = """
* { font-size: 14px; color: #eceae4; }
QMainWindow, #page, QScrollArea, #scroll { background: #15181c; border: none; }
#side { background: #0f1114; }
#brand { font-family: "Bahnschrift", "Segoe UI Variable Display", "Segoe UI"; font-size: 20px; font-weight: 600; }
#version { color: #6d7078; font-size: 12px; }
#title { font-family: "Bahnschrift", "Segoe UI Variable Display", "Segoe UI"; font-size: 30px; font-weight: 600; }
#heading { font-family: "Bahnschrift", "Segoe UI Variable Display", "Segoe UI"; font-size: 17px; font-weight: 600; }
#muted, #help { color: #a3a199; }
#help { font-size: 13px; }
#error { color: #ffb09d; }
#row { border: none; border-bottom: 1px solid #22262c; }
#panel { background: #1c2025; border: 1px solid #282d34; border-radius: 10px; }
#panel QLabel { background: transparent; }
#banner { background: #22262c; border-bottom: 1px solid #3a3f48; }
#card { background: #1c2025; border: 1px solid #282d34; border-radius: 10px; }
#card:hover { border: 1px solid #565c67; }
#card:focus { border: 1px solid #f0a63c; }
#card QLabel { background: transparent; }

QPushButton { background: #2a2f36; border: 1px solid #3b414a; border-radius: 7px; padding: 8px 16px; }
QPushButton:hover { background: #353b44; }
QPushButton:focus, QComboBox:focus, QSpinBox:focus, QToolButton:focus, QLineEdit:focus { border: 1px solid #f0a63c; }
QPushButton:disabled { color: #71747b; background: #20242a; border-color: #2a2f36; }
QPushButton#primary, QToolButton#primary { background: #f0a63c; border-color: #f0a63c; color: #1c1305; font-weight: 600; }
QPushButton#primary { font-size: 16px; padding: 11px 30px; }
QPushButton#primary:hover, QToolButton#primary:hover { background: #ffbb58; }
QPushButton#primary:disabled { background: #4b3d24; border-color: #4b3d24; color: #a08d6b; }
QPushButton#small { padding: 6px 14px; }
QPushButton#small_primary { padding: 6px 14px; background: #f0a63c; border-color: #f0a63c; color: #1c1305; font-weight: 600; }
QPushButton#small_primary:hover { background: #ffbb58; }
QPushButton#small_primary:disabled { background: #4b3d24; border-color: #4b3d24; color: #a08d6b; }
QPushButton#link { background: transparent; border: none; padding: 4px 2px; color: #a3a199; text-align: left; }
QPushButton#link:hover { color: #ffffff; }
QPushButton#choice { padding: 7px 15px; }
QPushButton#choice:checked { background: #f0a63c; color: #1c1305; border-color: #f0a63c; font-weight: 600; }
QToolButton { background: #2a2f36; border: 1px solid #3b414a; border-radius: 7px; padding: 10px 14px; }
QToolButton:hover { background: #353b44; }
QToolButton::menu-indicator { image: none; }
QPushButton::menu-indicator { image: none; }

QTabWidget::pane { border: none; border-top: 1px solid #282d34; }
QTabBar { background: #15181c; }
QTabBar::tab { background: transparent; padding: 11px 2px; margin-right: 26px; color: #a3a199; border-bottom: 2px solid transparent;
  font-size: 15px; }
QTabBar::tab:hover { color: #eceae4; }
QTabBar::tab:selected { color: #ffffff; border-bottom: 2px solid #f0a63c; }
QTabBar::tab:focus { color: #ffbb58; }
QComboBox, QSpinBox { background: #22262c; border: 1px solid #3b414a; border-radius: 7px; padding: 7px 10px; min-width: 210px; }
QComboBox::drop-down { border: none; width: 26px; }
QComboBox::down-arrow { image: url(ARROW); width: 12px; height: 12px; }
QSpinBox { min-width: 80px; }
QComboBox QAbstractItemView, QMenu { background: #22262c; border: 1px solid #3b414a; selection-background-color: #3b414a; }
QMenu::item { padding: 8px 22px; } QMenu::item:selected { background: #3b414a; }
QPlainTextEdit { background: #0f1114; border: 1px solid #22262c; border-radius: 7px; color: #c9c5bc; }
QProgressBar { background: #22262c; border: none; border-radius: 3px; max-height: 6px; min-height: 6px; }
QProgressBar::chunk { background: #f0a63c; border-radius: 3px; }
QSlider::groove:horizontal { height: 4px; background: #3b414a; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #f0a63c; border-radius: 2px; }
QSlider::handle:horizontal { background: #eceae4; width: 16px; margin: -6px 0; border-radius: 8px; }
QSlider::handle:horizontal:focus { background: #ffbb58; }
QCheckBox { spacing: 10px; }
QCheckBox::indicator { width: 20px; height: 20px; border-radius: 5px; border: 1px solid #5d646f; background: #22262c; }
QCheckBox::indicator:checked { background: #f0a63c; border-color: #f0a63c; image: url(CHECK); }
QCheckBox::indicator:focus { border-color: #ffbb58; }
QCheckBox::indicator:disabled { background: #1c2025; border-color: #2f343c; }
QScrollBar:vertical { background: transparent; width: 10px; }
QScrollBar::handle:vertical { background: #3b414a; border-radius: 5px; min-height: 30px; }
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page { background: none; height: 0; }
QMessageBox, QInputDialog, QProgressDialog { background: #22262c; }
QLineEdit { background: #1c2025; border: 1px solid #3b414a; border-radius: 7px; padding: 8px 12px; }
QToolTip { background: #22262c; border: 1px solid #3b414a; color: #eceae4; }
"""


def sheet() -> str:
    place = Path(__file__).parent
    return STYLE.replace("CHECK", (place / "check.svg").as_posix()).replace("ARROW", (place / "arrow.svg").as_posix())


def label(text="", name="", wrap=False) -> QLabel:
    w = QLabel(text)
    w.setObjectName(name)
    w.setWordWrap(wrap)
    w.setTextFormat(Qt.PlainText)
    return w


def button(text, action, name="", tip="") -> QPushButton:
    w = QPushButton(text)
    w.setObjectName(name)
    w.clicked.connect(lambda _=False: action())
    if tip:
        w.setAccessibleName(tip)
    return w


def scrolling(widget: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    widget.setObjectName("scroll")
    area.setWidget(widget)
    return area


def empty(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().hide()               # deleting waits for the event loop, and it would show until then
            item.widget().deleteLater()
        elif item.layout():
            empty(item.layout())


def row(title: str, help_: str, *controls, name="row", space=13) -> QFrame:
    """One line of a page: a title with its explanation, and what belongs to it on the right."""
    holder = QFrame()
    holder.setObjectName(name)
    line = QHBoxLayout(holder)
    line.setContentsMargins(0 if name == "row" else 18, space, 0 if name == "row" else 18, space)
    line.setSpacing(12)
    text = QVBoxLayout()
    text.setSpacing(3)
    holder.title = label(title, "", True)
    holder.help = label(help_, "help", True)
    text.addWidget(holder.title)
    text.addWidget(holder.help)
    if not help_:
        holder.help.hide()
    line.addLayout(text, 1)
    for control in controls:
        line.addWidget(control, 0, Qt.AlignVCenter)
    return holder


class NoWheelCombo(QComboBox):
    """Scrolling the page must not change a setting."""
    def wheelEvent(self, event):
        event.ignore()


class NoWheelSlider(QSlider):
    def wheelEvent(self, event):
        event.ignore()


def font(pixels: int, bold=True) -> QFont:
    f = QFont()
    f.setFamilies(TITLE_FONTS)
    f.setPixelSize(pixels)
    f.setWeight(QFont.DemiBold if bold else QFont.Normal)
    return f


class Badge(QLabel):
    """A short state in its own color, always with its text."""
    def __init__(self, text="", color=GRAY):
        super().__init__(text)
        self.setTextFormat(Qt.PlainText)
        self.setFixedHeight(24)
        self.show_state(text, color)

    def show_state(self, text, color):
        self.setText(text)
        c = QColor(color)
        self.setStyleSheet(f"QLabel {{ color: {color}; background: rgba({c.red()}, {c.green()}, {c.blue()}, 34); "
                           "border-radius: 9px; padding: 3px 10px; font-size: 12px; font-weight: 600; }}".replace("}}", "}"))
        if not text:                           # showing it before it has a place would open a window of its own
            self.hide()


def hue(name: str) -> int:
    value = 7
    for c in name.lower():
        value = (value * 31 + ord(c)) % 100003
    return value % 360


@lru_cache(64)
def _custom(path: str, stamp: float) -> QPixmap:
    return QPixmap(path)


def cover(name: str, size: QSize, scale: float, image: Path | None = None, text=True) -> QPixmap:
    """The player's own picture, or a drawn one: curved blades in a color of the game's own, with its name."""
    pix = QPixmap(size * scale)
    pix.setDevicePixelRatio(scale)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    w, h = size.width(), size.height()
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, w, h), 9, 9)
    p.setClipPath(clip)
    own = _custom(str(image), image.stat().st_mtime) if image and image.is_file() else QPixmap()
    base = hue(name)
    room, largest = w * 0.78, max(17, round(min(w / 9.5, h / 4.6)))
    if not own.isNull() and max(own.width(), own.height()) <= 128:
        # The small picture from the program. It stays small and sharp, on a soft and dark copy of itself.
        blur = own.scaled(6, 6, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).scaled(96, 96, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        part = blur.size().scaled(size, Qt.KeepAspectRatioByExpanding)
        p.drawPixmap(QRect((w - part.width()) // 2, (h - part.height()) // 2, part.width(), part.height()), blur)
        p.fillRect(QRectF(0, 0, w, h), QColor(8, 10, 13, 110))
        side = min(h - 28, 128)
        place = QRectF(w - side - 14 if text else (w - side) / 2, (h - side) / 2, side, side)
        room, largest = place.left() - 28, max(15, round(min(place.left() / 7.5, h / 6)))
        frame = QPainterPath()
        frame.addRoundedRect(place, 8, 8)
        p.save()
        p.setClipPath(frame, Qt.IntersectClip)
        p.drawPixmap(place, own, QRectF(own.rect()))
        p.restore()
    elif not own.isNull():
        part = own.size().scaled(size, Qt.KeepAspectRatioByExpanding)
        p.drawPixmap(QRect((w - part.width()) // 2, (h - part.height()) // 2, part.width(), part.height()), own)
        if text:
            shade = QLinearGradient(0, h * 0.4, 0, h)
            shade.setColorAt(0, QColor(0, 0, 0, 0))
            shade.setColorAt(1, QColor(0, 0, 0, 200))
            p.fillRect(QRectF(0, 0, w, h), shade)
    else:
        p.fillRect(QRectF(0, 0, w, h), QColor.fromHsl(base, 90, 38))
        for i in range(5):                     # like the edges of folders standing behind each other
            x = w * (0.36 + 0.15 * i)
            blade = QPainterPath(QPointF(x, -4))
            blade.cubicTo(QPointF(x + h * 0.34, h * 0.3), QPointF(x + h * 0.34, h * 0.7), QPointF(x, h + 4))
            blade.lineTo(w + 4, h + 4)
            blade.lineTo(w + 4, -4)
            tint = QLinearGradient(x, 0, x + w * 0.2, 0)
            tint.setColorAt(0, QColor.fromHsl((base + 9 * i) % 360, 120, 62 + 13 * i))
            tint.setColorAt(1, QColor.fromHsl((base + 9 * i) % 360, 110, 46 + 11 * i))
            p.fillPath(blade, tint)
    if text:
        f = font(largest)
        metrics, lines, line = QFontMetrics(f), [], ""
        for word in name.split():
            longer = f"{line} {word}".strip()
            if line and metrics.horizontalAdvance(longer) > room:
                lines.append(line)
                line = word
            else:
                line = longer
        lines = [*lines, line][:4]
        p.setFont(f)
        for number, line in enumerate(reversed(lines)):
            at = QPointF(14, h - 14 - number * metrics.height() * 0.96)
            shown = metrics.elidedText(line, Qt.ElideRight, round(max(room, w * 0.4)))
            p.setPen(QColor(0, 0, 0, 120))
            p.drawText(at + QPointF(0, 1), shown)
            p.setPen(QColor("#ffffff"))
            p.drawText(at, shown)
    p.end()
    return pix


class Picture(QWidget):
    """A cover that fills whatever width it gets."""
    def __init__(self, height: int, text=True):
        super().__init__()
        self.name, self.image, self.text = "", None, text
        self.setFixedHeight(height)

    def show_game(self, name: str, image: Path | None):
        self.name, self.image = name, image
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.drawPixmap(0, 0, cover(self.name, self.size(), self.devicePixelRatioF(), self.image, self.text))


class Card(QFrame):
    """A game in the library. The whole card opens it, and its button does the next step."""
    opened = Signal()

    def __init__(self, name: str, image: Path | None, state: str, color: str, action: str, enabled: bool, act, badge=None):
        super().__init__()
        self.setObjectName("card")
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setAccessibleName(f"{name}, {state}")
        col = QVBoxLayout(self)
        col.setContentsMargins(9, 9, 9, 11)
        col.setSpacing(9)
        picture = Picture(132)
        picture.show_game(name, image)
        col.addWidget(picture)
        line = QHBoxLayout()
        line.setContentsMargins(5, 0, 3, 0)
        texts = QVBoxLayout()
        texts.setSpacing(4)
        self.state = label(state, "help", True)
        self.state.setStyleSheet(f"color: {color};")
        texts.addWidget(self.state)
        if badge:
            holder = QHBoxLayout()
            holder.addWidget(Badge(*badge))
            holder.addStretch(1)
            texts.addLayout(holder)
        line.addLayout(texts, 1)
        self.button = button(action, act, "small_primary" if action == "Play" else "small", f"{action} {name}")
        self.button.setEnabled(enabled)
        line.addWidget(self.button, 0, Qt.AlignTop)
        col.addLayout(line)
        col.addStretch(1)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.opened.emit()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.opened.emit()
        else:
            super().keyPressEvent(event)


class Cards(QWidget):
    """As many columns as fit."""
    WIDTH = 262

    def __init__(self):
        super().__init__()
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(16)
        self.cards: list[QWidget] = []
        self.columns = 0

    def show_cards(self, cards):
        empty(self.grid)
        self.cards, self.columns = list(cards), 0
        self._place()

    def _place(self):
        columns = max(1, (self.width() + 16) // (self.WIDTH + 16))
        if columns == self.columns:
            return
        for number in range(max(self.columns, columns) + 1):
            self.grid.setColumnStretch(number, 0)
        self.columns = columns
        for number, card in enumerate(self.cards):
            self.grid.addWidget(card, number // columns, number % columns)
        for number in range(columns):
            self.grid.setColumnStretch(number, 1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place()


class NavButton(QPushButton):
    """A section of the launcher. The one that is open has an edge in the section's color."""
    def __init__(self, text: str, icon: str, color: str):
        super().__init__(text)
        self.icon_name, self.color, self.note = icon, QColor(color), ""
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(46)
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")

    def show_note(self, color: str):
        self.note = color
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        chosen = self.isChecked()
        if chosen or self.underMouse():
            back = QColor(self.color)
            back.setAlpha(30 if chosen else 14)
            p.setPen(Qt.NoPen)
            p.setBrush(back)
            p.drawRoundedRect(QRectF(10, 3, w - 20, h - 6), 8, 8)
        if chosen:                             # the edge of a blade
            edge = QPainterPath(QPointF(0, 6))
            edge.quadTo(QPointF(9, h / 2), QPointF(0, h - 6))
            p.fillPath(edge, self.color)
        if self.hasFocus():
            p.setPen(QColor("#f0a63c"))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(10.5, 3.5, w - 21, h - 7), 8, 8)
        ink = self.color if chosen else QColor("#a3a199")
        p.setPen(QPen(ink, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.translate(26, h / 2 - 9)
        self._icon(p)
        p.resetTransform()
        p.setPen(QColor("#ffffff" if chosen else "#cfcdc6"))
        f = self.font()
        f.setPixelSize(15)
        p.setFont(f)
        p.drawText(QRectF(58, 0, w - 70, h), Qt.AlignVCenter | Qt.AlignLeft, self.text())
        if self.note:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(self.note))
            p.drawEllipse(QPointF(w - 28, h / 2), 4, 4)

    def _icon(self, p):
        if self.icon_name == "library":
            for x in (0, 10):
                for y in (0, 10):
                    p.drawRoundedRect(QRectF(x, y, 7.5, 7.5), 1.5, 1.5)
        elif self.icon_name == "check":
            p.drawEllipse(QRectF(0, 0, 18, 18))
            p.drawPolyline([QPointF(5, 9.4), QPointF(8, 12.4), QPointF(13.2, 6)])
        else:                                  # a gear
            p.drawEllipse(QRectF(5.6, 5.6, 6.8, 6.8))
            for i in range(8):
                a = math.radians(45 * i)
                p.drawLine(QPointF(9 + 6.4 * math.cos(a), 9 + 6.4 * math.sin(a)), QPointF(9 + 9 * math.cos(a), 9 + 9 * math.sin(a)))
