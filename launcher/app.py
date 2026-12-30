"""The launcher window."""
from __future__ import annotations

import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

from PySide6.QtCore import QObject, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontDatabase, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel,
    QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QProgressDialog,
    QPushButton,
    QScrollArea, QSlider, QSpinBox, QStackedWidget, QTabWidget, QToolButton, QVBoxLayout, QWidget,
)

from . import VERSION, content, move, shaders, update
from .gamefiles import GameFileError
from .project import STEPS, BuildError, Builder, Game, Library, suggested_jobs
from .settings import KEYS, OPTIONS, PAGES, PRESETS, Option
from .toolchain import NO_WINDOW, WINDOWS, Cancelled, Toolchain, installer_command, supported_machine

STYLE = """
* { font-size: 14px; color: #e9e6df; }
QMainWindow, #page, QScrollArea, #scroll { background: #17191d; border: none; }
#side { background: #101215; }
#brand { font-size: 17px; font-weight: 600; padding: 18px 18px 10px 18px; }
QListWidget { background: transparent; border: none; outline: none; }
QListWidget::item { padding: 9px 12px; margin: 1px 8px; border-radius: 6px; }
QListWidget::item:hover { background: #1c1f24; }
QListWidget::item:selected { background: #2a2e35; color: #ffffff; }
#title { font-size: 28px; font-weight: 600; }
#muted, #help { color: #a09c93; }
#help { font-size: 13px; }
#error { color: #ffb4a2; }
QPushButton { background: #2a2e35; border: 1px solid #3a3f48; border-radius: 6px; padding: 8px 16px; }
QPushButton:hover { background: #343942; }
QPushButton:focus, QComboBox:focus, QSpinBox:focus, QToolButton:focus { border: 1px solid #e8a13a; }
QPushButton:disabled { color: #6f6c66; background: #202329; border-color: #2a2e35; }
QPushButton#primary { background: #e8a13a; border-color: #e8a13a; color: #1a1408; font-weight: 600;
  font-size: 16px; padding: 11px 30px; }
QPushButton#primary:hover { background: #f4b454; }
QPushButton#primary:disabled { background: #4b3d24; border-color: #4b3d24; color: #a08d6b; }
QPushButton#side_button { background: transparent; border: none; text-align: left; padding: 10px 18px; }
QPushButton#side_button:hover { background: #1c1f24; }
QPushButton#preset:checked { background: #e8a13a; color: #1a1408; border-color: #e8a13a; }
QToolButton { background: #2a2e35; border: 1px solid #3a3f48; border-radius: 6px; padding: 10px 14px; }
QToolButton::menu-indicator { image: none; }
QTabWidget::pane { border: none; border-top: 1px solid #2a2e35; }
QTabBar { background: #17191d; }
QTabBar::tab { background: transparent; padding: 10px 2px; margin-right: 24px; color: #a09c93;
  border-bottom: 2px solid transparent; }
QTabBar::tab:selected { color: #ffffff; border-bottom: 2px solid #e8a13a; }
QTabBar::tab:focus { color: #f4b454; }
QComboBox, QSpinBox { background: #22262c; border: 1px solid #3a3f48; border-radius: 6px; padding: 7px 10px;
  min-width: 210px; }
QSpinBox { min-width: 80px; }
QComboBox QAbstractItemView, QMenu { background: #22262c; border: 1px solid #3a3f48; selection-background-color: #3a3f48; }
QMenu::item { padding: 7px 22px; } QMenu::item:selected { background: #3a3f48; }
#banner { background: #22262c; border-bottom: 1px solid #3a3f48; }
#row { border: none; border-bottom: 1px solid #22262c; }
QPlainTextEdit { background: #101215; border: 1px solid #22262c; border-radius: 6px; color: #c9c5bc; }
QProgressBar { background: #22262c; border: none; border-radius: 3px; max-height: 6px; min-height: 6px; }
QProgressBar::chunk { background: #e8a13a; border-radius: 3px; }
QSlider::groove:horizontal { height: 4px; background: #3a3f48; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #e8a13a; border-radius: 2px; }
QSlider::handle:horizontal { background: #e9e6df; width: 16px; margin: -6px 0; border-radius: 8px; }
QSlider::handle:horizontal:focus { background: #f4b454; }
QCheckBox { spacing: 10px; }
QCheckBox::indicator { width: 20px; height: 20px; border-radius: 5px; border: 1px solid #5a606b; background: #22262c; }
QCheckBox::indicator:checked { background: #e8a13a; border-color: #e8a13a; image: url(CHECK); }
QCheckBox::indicator:focus { border-color: #f4b454; }
QScrollBar:vertical { background: transparent; width: 10px; }
QScrollBar::handle:vertical { background: #3a3f48; border-radius: 5px; min-height: 30px; }
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page { background: none; height: 0; }
QMessageBox, QInputDialog { background: #22262c; }
QLineEdit { background: #17191d; border: 1px solid #3a3f48; border-radius: 6px; padding: 7px 10px; }
"""


def label(text="", name="", wrap=False) -> QLabel:
    w = QLabel(text)
    w.setObjectName(name)
    w.setWordWrap(wrap)
    w.setTextFormat(Qt.PlainText)
    return w


def scrolling(widget: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    widget.setObjectName("scroll")
    area.setWidget(widget)
    return area


class NoWheelCombo(QComboBox):
    """Scrolling the page must not change a setting."""
    def wheelEvent(self, event):
        event.ignore()


class NoWheelSlider(QSlider):
    def wheelEvent(self, event):
        event.ignore()


class Worker(QObject):
    """Carries events from worker threads to the window."""
    log = Signal(str, str)
    step = Signal(str, int, str)
    progress = Signal(str, int, int)
    built = Signal(str, str, str)              # game id, result, message
    download = Signal(int, int, str)
    installed = Signal(str)
    checked = Signal(object)
    exited = Signal(str, int, float)
    added = Signal(str, str, bool)             # game id, message, failed
    update = Signal(str, str, str)             # state, version, text


class OptionRow(QFrame):
    def __init__(self, option, changed):
        super().__init__()
        self.setObjectName("row")
        self.option, self.changed, self.quiet = option, changed, False
        line = QHBoxLayout(self)
        line.setContentsMargins(0, 13, 0, 13)
        line.setSpacing(24)
        text = QVBoxLayout()
        text.setSpacing(3)
        text.addWidget(label(option.label))
        if option.help:
            text.addWidget(label(option.help, "help", True))
        line.addLayout(text, 1)
        if option.kind == "toggle":
            self.control = QCheckBox()
            self.control.toggled.connect(self._emit)
        elif option.kind == "slider":
            self.control = NoWheelSlider(Qt.Horizontal)
            low, high, step = option.span
            self.control.setRange(round(low / step), round(high / step))
            self.control.setFixedWidth(170)
            self.number = label("", "muted")
            self.number.setFixedWidth(48)
            self.control.valueChanged.connect(self._emit)
            line.addWidget(self.number)
        else:
            self.control = NoWheelCombo()
            for text_, value in option.choices:
                self.control.addItem(text_, value)
            self.control.currentIndexChanged.connect(self._emit)
        self.control.setAccessibleName(option.label)
        self.control.setAccessibleDescription(option.help)
        line.addWidget(self.control)

    def value(self):
        if self.option.kind == "toggle":
            return self.control.isChecked()
        if self.option.kind == "slider":
            return round(self.control.value() * self.option.span[2], 4)
        return self.option.choices[self.control.currentIndex()][1]

    def _show_number(self):
        if self.option.kind == "slider":
            v = self.value()
            self.number.setText(f"{v * 100:.0f}%" if self.option.percent else f"{v:.1f}×")

    def _emit(self, *_):
        self._show_number()
        if not self.quiet and not (self.option.kind == "choice" and self.control.currentIndex() >= len(self.option.choices)):
            self.changed(self.option.id, self.value())

    def show_value(self, value):
        self.quiet = True
        if self.option.kind == "toggle":
            self.control.setChecked(bool(value))
        elif self.option.kind == "slider":
            self.control.setValue(round(float(value) / self.option.span[2]))
            self._show_number()
        else:
            known = [v for _, v in self.option.choices]
            while self.control.count() > len(known):
                self.control.removeItem(self.control.count() - 1)
            if value in known:
                self.control.setCurrentIndex(known.index(value))
            else:                              # set by hand or from the in-game menu
                self.control.addItem("Custom", value)
                self.control.setCurrentIndex(self.control.count() - 1)
        self.quiet = False


KEY_NAMES = {
    Qt.Key_Space: "Space", Qt.Key_Return: "Return", Qt.Key_Enter: "NumpadEnter", Qt.Key_Escape: "Escape",
    Qt.Key_Tab: "Tab", Qt.Key_Backtab: "Tab", Qt.Key_Backspace: "Backspace", Qt.Key_Delete: "Delete",
    Qt.Key_Insert: "Insert", Qt.Key_Home: "Home", Qt.Key_End: "End", Qt.Key_PageUp: "PageUp",
    Qt.Key_PageDown: "PageDown", Qt.Key_Left: "Left", Qt.Key_Right: "Right", Qt.Key_Up: "Up", Qt.Key_Down: "Down",
    Qt.Key_CapsLock: "CapsLock", Qt.Key_QuoteLeft: "Backtick", Qt.Key_AsciiTilde: "Backtick",
    Qt.Key_Minus: "Minus", Qt.Key_Equal: "Plus", Qt.Key_Plus: "Plus", Qt.Key_Comma: "Comma", Qt.Key_Period: "Period",
    Qt.Key_Semicolon: "Semicolon", Qt.Key_Slash: "Slash", Qt.Key_Backslash: "Backslash", Qt.Key_BracketLeft: "LBracket",
    Qt.Key_BracketRight: "RBracket", Qt.Key_Apostrophe: "Quote",
}
MOUSE_NAMES = {Qt.LeftButton: "LMB", Qt.RightButton: "RMB", Qt.MiddleButton: "MMB", Qt.BackButton: "Mouse4",
               Qt.ForwardButton: "Mouse5"}
SHOWN = {"LMB": "Left mouse", "RMB": "Right mouse", "MMB": "Middle mouse", "Mouse4": "Mouse back", "Mouse5": "Mouse forward",
         "LShift": "Left Shift", "RShift": "Right Shift", "LCtrl": "Left Ctrl", "RCtrl": "Right Ctrl", "LAlt": "Left Alt",
         "RAlt": "Right Alt", "Return": "Enter", "Up": "Arrow up", "Down": "Arrow down", "Left": "Arrow left",
         "Right": "Arrow right"}
RIGHT_SIDE = {Qt.Key_Shift: (0x36, 62), Qt.Key_Control: (0x11D, 105), Qt.Key_Alt: (0x138, 108)}   # Windows, Linux


def key_name(event) -> str:
    """The SDK's name for a pressed key, or an empty string for one it cannot bind."""
    key = event.key()
    if key in RIGHT_SIDE:
        side = "R" if event.nativeScanCode() == RIGHT_SIDE[key][0 if WINDOWS else 1] else "L"
        return side + {Qt.Key_Shift: "Shift", Qt.Key_Control: "Ctrl", Qt.Key_Alt: "Alt"}[key]
    if event.modifiers() & Qt.KeypadModifier and Qt.Key_0 <= key <= Qt.Key_9:
        return f"Numpad{chr(key)}"
    if Qt.Key_A <= key <= Qt.Key_Z or Qt.Key_0 <= key <= Qt.Key_9:
        return chr(key)
    return KEY_NAMES.get(key, "")


class KeyButton(QPushButton):
    """Shows the keys of one controller button. Click it, then press the new key or mouse button."""
    def __init__(self, picked):
        super().__init__()
        self.picked, self.waiting, self.keys = picked, False, []
        self.setMinimumWidth(210)
        self.clicked.connect(self._listen)

    def show_keys(self, keys):
        self.keys, self.waiting = keys, False
        self.setText(" or ".join(SHOWN.get(k, k) for k in keys) or "No key")

    def _listen(self):
        self.waiting = True
        self.setText("Press a key or mouse button")

    def _take(self, name):
        if name:
            self.waiting = False
            self.picked(name)

    def event(self, event):
        if self.waiting and event.type() in (event.Type.KeyPress, event.Type.ShortcutOverride):   # Tab too
            if event.type() == event.Type.KeyPress and not event.isAutoRepeat():
                self._take(key_name(event))
            event.accept()
            return True
        return super().event(event)

    def mousePressEvent(self, event):
        if self.waiting:
            self._take(MOUSE_NAMES.get(event.button(), ""))
        else:
            super().mousePressEvent(event)

    def focusOutEvent(self, event):
        self.show_keys(self.keys)
        super().focusOutEvent(event)


class Window(QMainWindow):
    def __init__(self, library: Library, tools: Toolchain):
        super().__init__()
        self.library, self.tools = library, tools
        self.game: Game | None = None
        self.builder: Builder | None = None
        self.building: str = ""
        self.setup_shown = False
        self.adding = False
        self.running: dict[str, subprocess.Popen] = {}
        self.logs: dict[str, list[str]] = {}
        self.messages: dict[str, tuple[str, bool]] = {}
        self.tools_ready = False
        self.only_sdk_missing = False
        self.cancel_install = threading.Event()
        self.installing = False
        self.updating = False
        self.update_state = ""
        self.closing = threading.Event()
        self.events = Worker()
        for signal, slot in (
            (self.events.log, self.on_log), (self.events.step, self.on_step), (self.events.progress, self.on_progress),
            (self.events.built, self.on_built), (self.events.download, self.on_download),
            (self.events.installed, self.on_installed), (self.events.checked, self.on_checked),
            (self.events.exited, self.on_exited), (self.events.added, self.on_added),
            (self.events.update, self.on_update),
        ):
            signal.connect(slot)
        self.setWindowTitle("Xeno360")
        self.resize(1120, 760)
        self.setMinimumSize(860, 560)
        self.setAcceptDrops(True)

        body = QWidget()
        row = QHBoxLayout(body)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self._sidebar())
        self.pages = QStackedWidget()
        right = QVBoxLayout()
        right.setSpacing(0)
        right.addWidget(self._banner())
        right.addWidget(self.pages, 1)
        row.addLayout(right, 1)
        self.setCentralWidget(body)
        self.pages.addWidget(self._welcome_page())
        self.pages.addWidget(self._game_page())
        self.pages.addWidget(self._setup_page())
        self.refresh_library()
        self.check_tools()
        if not supported_machine():
            self.setup_note.setText("This launcher needs a 64-bit Intel or AMD PC with Windows or Linux.")

    # -- building the window ---------------------------------------------------
    def _sidebar(self):
        side = QWidget()
        side.setObjectName("side")
        side.setFixedWidth(250)
        col = QVBoxLayout(side)
        col.setContentsMargins(0, 0, 0, 10)
        col.setSpacing(2)
        col.addWidget(label("Xeno360", "brand"))
        self.list = QListWidget()
        self.list.setAccessibleName("Games")
        self.list.setIconSize(QSize(28, 28))
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)     # long names end in dots instead
        self.list.setTextElideMode(Qt.ElideRight)
        self.list.currentItemChanged.connect(lambda item, _: item and self.open_game(item.data(Qt.UserRole)))
        self.list.itemClicked.connect(lambda item: self.open_game(item.data(Qt.UserRole)))
        col.addWidget(self.list, 1)
        self.add_file_button = QPushButton("Add disc image or .xex")
        self.add_folder_button = QPushButton("Add game folder")
        self.setup_button = QPushButton("Setup")
        for button, action in ((self.add_file_button, self.add_file), (self.add_folder_button, self.add_folder),
                               (self.setup_button, self.show_setup)):
            button.setObjectName("side_button")
            button.clicked.connect(action)
            col.addWidget(button)
        return side

    def _banner(self):
        """News about updates, above every page. It never covers anything or asks for an answer."""
        self.banner = QFrame()
        self.banner.setObjectName("banner")
        line = QHBoxLayout(self.banner)
        line.setContentsMargins(36, 9, 16, 9)
        self.banner_text = label("", "", True)
        line.addWidget(self.banner_text, 1)
        news = QPushButton("What's new")
        news.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(update.PAGE)))
        self.banner_button = QPushButton()
        self.banner_button.clicked.connect(self.update_action)
        line.addWidget(news)
        line.addWidget(self.banner_button)
        self.banner.hide()
        return self.banner

    def _welcome_page(self):
        page = QWidget()
        page.setObjectName("page")
        col = QVBoxLayout(page)
        col.setContentsMargins(48, 40, 48, 40)
        col.addStretch(1)
        col.addWidget(label("Add a game you ripped", "title"))
        col.addWidget(label(
            "Choose the disc image (.iso), the package file, or the folder that holds default.xex. "
            "You can also drop it on this window. Your game files are only read, never changed.", "muted", True))
        col.addSpacing(14)
        row = QHBoxLayout()
        add = QPushButton("Add disc image or .xex")
        add.setObjectName("primary")
        add.clicked.connect(self.add_file)
        folder = QPushButton("Add game folder")
        folder.clicked.connect(self.add_folder)
        row.addWidget(add)
        row.addWidget(folder)
        row.addStretch(1)
        col.addLayout(row)
        col.addStretch(2)
        return page

    def _game_page(self):
        page = QWidget()
        page.setObjectName("page")
        col = QVBoxLayout(page)
        col.setContentsMargins(36, 28, 36, 16)
        head = QHBoxLayout()
        names = QVBoxLayout()
        self.name_label = label("", "title", True)
        self.info_label = label("", "muted", True)
        names.addWidget(self.name_label)
        names.addWidget(self.info_label)
        head.addLayout(names, 1)
        self.main_button = QPushButton("Recompile")
        self.main_button.setObjectName("primary")
        self.main_button.clicked.connect(self.main_action)
        head.addWidget(self.main_button, 0, Qt.AlignTop)
        more = QToolButton()
        more.setText("More")
        more.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(more)
        self.rebuild_action = menu.addAction("Recompile again", self.start_build)
        menu.addAction("Rename", self.rename_game)
        self.move_action = menu.addAction("Game files have moved", self.relocate_game)
        menu.addAction("Open saves folder", lambda: self.open_path("saves"))
        menu.addAction("Open project folder", lambda: self.open_path("project"))
        menu.addAction("Show last game log", self.show_game_log)
        menu.addSeparator()
        self.remove_action = menu.addAction("Remove from launcher", self.remove_game)
        more.setMenu(menu)
        head.addWidget(more, 0, Qt.AlignTop)
        col.addLayout(head)
        self.status = label("", "muted", True)
        col.addWidget(self.status)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        col.addWidget(self.bar)
        col.addSpacing(8)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setDrawBase(False)
        self.rows: dict[str, OptionRow] = {}
        for name in PAGES:
            inner = QWidget()
            box = QVBoxLayout(inner)
            box.setContentsMargins(0, 10, 14, 10)
            box.setSpacing(0)
            if name == "Detail":
                box.addWidget(self._preset_row())
            for option in (o for o in OPTIONS if o.page == name):
                row = OptionRow(option, self.setting_changed)
                self.rows[option.id] = row
                box.addWidget(row)
            if name == "Controls":
                self._add_keys(box)
            if name == "Detail":
                box.addWidget(self._shader_row())
            box.addStretch(1)
            if name == PAGES[-1]:
                reset = QPushButton("Reset all settings")
                reset.clicked.connect(self.reset_settings)
                box.addWidget(reset, 0, Qt.AlignLeft)
            self.tabs.addTab(scrolling(inner), name)
        self.tabs.addTab(scrolling(self._content_tab()), "Updates and DLC")
        self.extras = QWidget()
        self.extras_box = QVBoxLayout(self.extras)
        self.extras_box.setContentsMargins(0, 10, 14, 10)
        self.extras_box.setSpacing(0)
        self.extras_tab = self.tabs.addTab(scrolling(self.extras), "This game")
        self.tabs.addTab(self._recompile_tab(), "Recompile")
        col.addWidget(self.tabs, 1)
        return page

    def _preset_row(self):
        holder = QFrame()
        holder.setObjectName("row")
        line = QHBoxLayout(holder)
        line.setContentsMargins(0, 13, 0, 13)
        text = QVBoxLayout()
        text.addWidget(label("Quality preset"))
        text.addWidget(label("Also sets the render resolution on the Display tab.", "help", True))
        line.addLayout(text, 1)
        self.preset_group = QButtonGroup(self)
        self.preset_group.setExclusive(False)
        self.preset_buttons = {}
        for name in PRESETS:
            button = QPushButton(name)
            button.setObjectName("preset")
            button.setCheckable(True)
            button.clicked.connect(lambda _=False, n=name: self.apply_preset(n))
            self.preset_buttons[name] = button
            line.addWidget(button)
        return holder

    def _add_keys(self, box):
        head = QHBoxLayout()
        head.setContentsMargins(0, 22, 0, 6)
        text = QVBoxLayout()
        text.addWidget(label("Keys"))
        text.addWidget(label("Click a button on the right, then press the key or mouse button you want. The names on the "
                             "left fit most shooters. The controller button is what the game really sees.", "help", True))
        head.addLayout(text, 1)
        reset = QPushButton("Reset keys")
        reset.clicked.connect(self.reset_keys)
        head.addWidget(reset, 0, Qt.AlignTop)
        box.addLayout(head)
        self.key_buttons = {}
        for name, use, button_name, _ in KEYS:
            holder = QFrame()
            holder.setObjectName("row")
            line = QHBoxLayout(holder)
            line.setContentsMargins(0, 7, 0, 7)
            line.addWidget(label(use), 1)
            line.addWidget(label(button_name, "muted"), 1)
            button = KeyButton(lambda key, n=name: self.bind_key(n, key))
            button.setAccessibleName(f"Keys for {use}, {button_name}")
            self.key_buttons[name] = button
            line.addWidget(button)
            box.addWidget(holder)

    def _content_tab(self):
        inner = QWidget()
        col = QVBoxLayout(inner)
        col.setContentsMargins(0, 16, 14, 10)
        col.setSpacing(0)
        col.addWidget(label("Add the title update and DLC files you copied from your own console, for example from a USB "
                            "drive's Content folder. The launcher keeps only those made for this game. The files are "
                            "copied, and the originals are not changed.", "help", True))
        col.addSpacing(12)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.add_content_button = QPushButton("Add files")
        self.add_content_button.clicked.connect(self.pick_content)
        self.add_content_folder = QPushButton("Add a folder")
        self.add_content_folder.clicked.connect(lambda: self.add_content(
            [QFileDialog.getExistingDirectory(self, "Choose the folder that holds the update and DLC files")]))
        row.addWidget(self.add_content_button)
        row.addWidget(self.add_content_folder)
        row.addStretch(1)
        col.addLayout(row)
        self.content_note = label("", "muted", True)
        self.content_note.setContentsMargins(0, 10, 0, 6)
        col.addWidget(self.content_note)
        self.content_box = QVBoxLayout()
        self.content_box.setSpacing(0)
        col.addLayout(self.content_box)
        col.addStretch(1)
        return inner

    def _shader_row(self):
        holder = QFrame()
        holder.setObjectName("row")
        line = QHBoxLayout(holder)
        line.setContentsMargins(0, 13, 0, 13)
        text = QVBoxLayout()
        text.setSpacing(3)
        text.addWidget(label("Saved shaders"))
        self.shader_label = label("", "help", True)
        text.addWidget(self.shader_label)
        line.addLayout(text, 1)
        self.clear_shaders = QPushButton("Clear")
        self.clear_shaders.setAccessibleName("Clear saved shaders")
        self.clear_shaders.clicked.connect(self.forget_shaders)
        line.addWidget(self.clear_shaders)
        return holder

    def _recompile_tab(self):
        tab = QWidget()
        tab.setObjectName("scroll")
        col = QVBoxLayout(tab)
        col.setContentsMargins(0, 16, 0, 0)
        row = QHBoxLayout()
        row.addWidget(label("Compile jobs"))
        self.jobs = QSpinBox()
        self.jobs.setRange(1, 128)
        self.jobs.setToolTip("Fewer jobs use less memory. More jobs finish sooner.")
        self.jobs.setAccessibleName("Compile jobs")
        self.jobs.valueChanged.connect(self.jobs_changed)
        row.addWidget(self.jobs)
        row.addSpacing(24)
        self.force = QCheckBox("Continue past analysis errors")
        self.force.setToolTip("Builds even if parts of the game's code were not understood. The game can crash there.")
        self.force.toggled.connect(self.force_changed)
        row.addWidget(self.force)
        row.addStretch(1)
        copy = QPushButton("Copy log")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(self.log_view.toPlainText()))
        row.addWidget(copy)
        col.addLayout(row)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(20000)
        self.log_view.setPlaceholderText("The recompile log appears here.")
        self.log_view.setAccessibleName("Recompile log")
        mono = QFontDatabase.systemFont(QFontDatabase.FixedFont)
        self.log_view.setStyleSheet(f'QPlainTextEdit {{ font-family: "{mono.family()}"; font-size: 12px; }}')
        col.addWidget(self.log_view, 1)
        return tab

    def _setup_page(self):
        page = QWidget()
        page.setObjectName("page")
        col = QVBoxLayout(page)
        col.setContentsMargins(36, 28, 36, 28)
        col.addWidget(label("Setup", "title"))
        col.addWidget(label("Recompiling needs these tools once. Playing a finished game does not.", "muted", True))
        col.addSpacing(10)
        self.check_box = QVBoxLayout()
        self.check_box.setSpacing(0)
        col.addLayout(self.check_box)
        col.addSpacing(10)
        row = QHBoxLayout()
        self.install_button = QPushButton("Install everything missing")
        self.install_button.setObjectName("primary")
        self.install_button.clicked.connect(self.install_missing)
        self.recheck_button = QPushButton("Check again")
        self.recheck_button.clicked.connect(self.check_tools)
        row.addWidget(self.install_button)
        row.addWidget(self.recheck_button)
        folder_button = QPushButton("Open the launcher's folder")
        folder_button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.library.home))))
        row.addWidget(folder_button)
        self.move_button = QPushButton("Bring over the earlier version")
        self.move_button.clicked.connect(lambda: self.offer_move(True))
        self.move_button.hide()
        row.addWidget(self.move_button)
        row.addStretch(1)
        col.addLayout(row)
        self.setup_note = label("", "muted", True)
        col.addWidget(self.setup_note)
        self.setup_bar = QProgressBar()
        self.setup_bar.setTextVisible(False)
        self.setup_bar.hide()
        col.addWidget(self.setup_bar)
        col.addSpacing(16)
        row = QFrame()
        row.setObjectName("row")
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 12, 0, 12)
        text = QVBoxLayout()
        self.auto_box = QCheckBox("Update Xeno360 automatically")
        self.auto_box.setChecked(update.automatic(self.library.home))
        self.auto_box.toggled.connect(self.auto_changed)
        text.addWidget(self.auto_box)
        self.update_note = label("", "help", True)
        text.addWidget(self.update_note)
        line.addLayout(text, 1)
        self.update_button = QPushButton("Check for updates")
        self.update_button.clicked.connect(self.check_update)
        line.addWidget(self.update_button, 0, Qt.AlignTop)
        col.addWidget(row)
        col.addStretch(1)
        return page

    # -- library -----------------------------------------------------------------
    @staticmethod
    def _tile(name: str) -> QIcon:
        pix = QPixmap(56, 56)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        hue = sum(ord(c) * (i + 3) for i, c in enumerate(name)) % 360
        p.setBrush(QColor.fromHsl(hue, 70, 75))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(0, 0, 56, 56, 12, 12)
        p.setPen(QColor("#ffffff"))
        font = QFont()
        font.setPixelSize(26)
        font.setBold(True)
        p.setFont(font)
        p.drawText(pix.rect(), Qt.AlignCenter, (name[:1] or "?").upper())
        p.end()
        return QIcon(pix)

    def refresh_library(self, select: Game | None = None):
        self.list.blockSignals(True)
        self.list.clear()
        for game in self.library.games:
            item = QListWidgetItem(self._tile(game.name), game.name)
            item.setData(Qt.UserRole, game.id)
            self.list.addItem(item)
        self.list.blockSignals(False)
        target = select or (self.library.games[0] if self.library.games else None)
        if target:
            self.open_game(target.id)
        else:
            self.game = None
            self.pages.setCurrentIndex(0)

    def find(self, game_id: str) -> Game | None:
        return next((g for g in self.library.games if g.id == game_id), None)

    def open_game(self, game_id: str):
        self.game = self.find(game_id)
        if not self.game:
            return
        self.list.blockSignals(True)
        self.list.setCurrentRow(self.library.games.index(self.game))
        self.list.blockSignals(False)
        self.load_settings()
        self.load_extras()
        self.load_content()
        self.jobs.blockSignals(True)
        self.jobs.setValue(self.game.jobs or suggested_jobs())
        self.jobs.blockSignals(False)
        self.force.blockSignals(True)
        self.force.setChecked(self.game.force)
        self.force.blockSignals(False)
        self.log_view.setPlainText("\n".join(self.logs.get(self.game.id, [])))
        self.log_view.moveCursor(self.log_view.textCursor().MoveOperation.End)
        self.refresh_game()
        self.pages.setCurrentIndex(1)

    def refresh_game(self):
        game = self.game
        if not game:
            return
        self.name_label.setText(game.name)
        facts = [game.source.kind_label]
        if game.source.disc:
            facts.append(game.source.disc)
        if game.source.title_id:
            facts.append(f"Title ID {game.source.title_id}")
        if game.update:
            facts.append(f"Update {game.update['version']}" if game.update.get("version") else "Updated")
        if game.source.modules:
            facts.append("1 DLL" if len(game.source.modules) == 1 else f"{len(game.source.modules)} DLLs")
        self.info_label.setText("  ·  ".join(facts) + (f"\n{game.known.note}" if game.known.note else ""))
        busy = self.building == game.id
        playing = game.id in self.running
        self.main_button.setText("Cancel" if busy else "Playing" if playing else "Play" if game.ready else "Recompile")
        self.main_button.setEnabled(not playing and not self.adding and (busy or game.ready or not self.building))
        self.rebuild_action.setEnabled(not self.building and not playing and not self.adding)
        self.move_action.setEnabled(not busy and not playing and not self.adding)
        self.remove_action.setEnabled(not busy and not playing and not self.adding)
        self.bar.setVisible(busy)
        text, bad = self.messages.get(game.id, ("", False))
        if not text:
            if game.ready:
                text = time.strftime("Recompiled %d %B %Y", time.localtime(game.built))
            elif game.outdated and self.tools_ready:
                text = ("Recompile the game to apply the title update."
                        if game.update and game.built_update != game.update["id"] else
                        "Recompile the game to finish removing the title update." if game.built_update != game.update.get("id", "")
                        else "There are new fixes for this game. Recompile it once to apply them.")
            elif not self.tools_ready:
                text = "Finish Setup first, then recompile this game."
            else:
                text = "Not recompiled yet. A full game usually takes from several minutes to over an hour."
        self.status.setText(text)
        self.status.setObjectName("error" if bad else "muted")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)

    def say(self, game_id: str, text: str, bad=False):
        self.messages[game_id] = (text, bad)
        if self.game and self.game.id == game_id:
            self.refresh_game()

    def add_path(self, path: str):
        if not path:
            return
        try:
            game = self.library.add(Path(path))
        except (GameFileError, OSError) as error:
            QMessageBox.warning(self, "This game cannot be added", str(error))
            return
        self.refresh_library(game)

    def add_file(self):
        self.add_path(QFileDialog.getOpenFileName(
            self, "Choose your ripped game", "", "Xbox 360 games (*.iso *.xex);;Packages and other files (*)")[0])

    def add_folder(self):
        self.add_path(QFileDialog.getExistingDirectory(self, "Choose the folder that holds default.xex"))

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        extra = []
        for path in (url.toLocalFile() for url in event.mimeData().urls()):
            if Path(path).is_file() and content.read(Path(path)):
                extra.append(path)
            else:
                self.add_path(path)
        if extra:
            self.add_content(extra)

    def rename_game(self):
        name, ok = QInputDialog.getText(self, "Rename", "Name", text=self.game.name)
        if ok and name.strip():
            self.game.name = name.strip()
            self.game.save()
            self.library._sort()
            self.refresh_library(self.game)

    def remove_game(self):
        game = self.game
        box = QMessageBox(QMessageBox.Warning, "Remove game",
                          f"Remove {game.name} from the launcher?\n\nThis permanently deletes the recompiled program, its "
                          "settings and its saves. Your ripped game files stay where they are.", parent=self)
        remove = box.addButton("Delete and remove", QMessageBox.DestructiveRole)
        box.setDefaultButton(box.addButton("Keep", QMessageBox.RejectRole))
        box.exec()
        if box.clickedButton() is remove:
            try:
                self.library.remove(game)
            except OSError as error:
                QMessageBox.warning(self, "Some files could not be deleted", str(error))
            self.refresh_library()

    def open_path(self, name: str):
        place = self.game.folder / name
        place.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(place)))

    def show_game_log(self):
        self.log_view.setPlainText(self.game.log_tail(400))
        self.log_view.moveCursor(self.log_view.textCursor().MoveOperation.End)
        self.tabs.setCurrentIndex(self.tabs.count() - 1)

    # -- settings ----------------------------------------------------------------
    def load_settings(self):
        self.settings = self.game.settings
        for option_id, row in self.rows.items():
            row.show_value(self.settings.get(option_id))
        self.show_preset()
        self.show_keys()
        self.show_shaders()

    def show_shaders(self):
        number = shaders.count(self.game)
        self.shader_label.setText(
            (f"{number} shaders are saved. " if number else "None yet. ")
            + "The game saves each one the first time it needs it and prepares all of them at the next start, so a place "
              "you have seen before does not stutter. Clear them only if the picture is broken after a driver update.")
        self.clear_shaders.setEnabled(bool(number) and self.game.id not in self.running)

    def forget_shaders(self):
        try:
            shaders.clear(self.game)
        except OSError as error:
            QMessageBox.warning(self, "They could not be deleted", str(error))
        self.show_shaders()

    def relocate_game(self):
        path = (QFileDialog.getExistingDirectory(self, "Choose the folder that holds default.xex") if self.game.source.kind == "folder"
                else QFileDialog.getOpenFileName(self, "Choose the game file in its new place", "", "Xbox 360 games (*.iso *.xex);;All files (*)")[0])
        if not path:
            return
        try:
            self.game.relocate(Path(path))
        except (GameFileError, OSError) as error:
            QMessageBox.warning(self, "This does not match", str(error))
            return
        self.messages.pop(self.game.id, None)
        self.open_game(self.game.id)

    def show_keys(self):
        for name, button in self.key_buttons.items():
            button.show_keys(self.settings.keys(name))
        for row in self.rows.values():
            if row.option.needs:
                row.setVisible(row.option.needs in self.game.supports)

    def bind_key(self, name, key):
        self.settings.reload()                 # the menu in the game writes the same file
        self.settings.bind(name, key)
        self.show_keys()

    def reset_keys(self):
        self.settings.reload()                 # the menu in the game writes the same file
        self.settings.reset_keys()
        self.show_keys()

    # -- updates and DLC ---------------------------------------------------------
    def load_content(self, note=""):
        while self.content_box.count():
            self.content_box.takeAt(0).widget().deleteLater()
        game = self.game
        entries = [(f"Title update: {game.update['name']}", lambda: self.remove_content("update"))] if game.update else []
        entries += [(f"DLC: {title}", lambda _=False, n=name: self.remove_content(n)) for name, title in content.installed_dlc(game)]
        for text, action in entries:
            holder = QFrame()
            holder.setObjectName("row")
            line = QHBoxLayout(holder)
            line.setContentsMargins(0, 10, 0, 10)
            line.addWidget(label(text, "", True), 1)
            button = QPushButton("Remove")
            button.setAccessibleName(f"Remove {text}")
            button.clicked.connect(action)
            line.addWidget(button)
            self.content_box.addWidget(holder)
        self.content_note.setText(note or ("" if entries else "Nothing added yet."))
        busy = self.adding or self.building == game.id or game.id in self.running
        for button in (self.add_content_button, self.add_content_folder, *self.content_buttons()):
            button.setEnabled(not busy)

    def content_buttons(self):
        rows = (self.content_box.itemAt(i).widget() for i in range(self.content_box.count()))
        return [button for row in rows for button in row.findChildren(QPushButton)]

    def pick_content(self):
        self.add_content(QFileDialog.getOpenFileNames(self, "Choose update and DLC files", "", "All files (*)")[0])

    def add_content(self, paths):
        paths = [p for p in paths if p]
        if not paths or self.adding:
            return
        if not self.game:
            QMessageBox.information(self, "Add the game first", "Updates and DLC belong to a game. Add the game, then add these files.")
            return
        if self.building == self.game.id or self.game.id in self.running:
            QMessageBox.information(self, "The game is busy", "Wait until the recompile is done and the game is closed, then add these files.")
            return
        items = content.find(paths)
        title = self.game.source.title_id
        fitting = [i for i in items if i.title_id == title or not title or not i.title_id.strip("0")]
        self.tabs.setCurrentIndex(next(i for i in range(self.tabs.count()) if self.tabs.tabText(i) == "Updates and DLC"))
        if not fitting:
            others = sorted({i.title_id for i in items})
            self.load_content(f"Those files are for another game (title ID {', '.join(others)}). This game is {title}." if others else
                              "No update or DLC was found there. They are package files, usually with a long name and no extension.")
            return
        game, self.adding = self.game, True
        self.load_content(f"Adding {len(fitting)} file{'s' if len(fitting) > 1 else ''}. Large DLC can take a few minutes.")
        self.refresh_game()

        def work():
            problems, done = [], 0
            for item in fitting:
                try:
                    warning = content.install(game, item, self.tools)
                    problems += [warning] if warning else []
                    done += 1
                except (GameFileError, OSError, KeyError, ValueError) as error:
                    problems.append(f"{item.name}: {error}")
            self.events.added.emit(game.id, " ".join([f"Added {done} of {len(fitting)}.", *problems]), bool(problems))
        threading.Thread(target=work, daemon=True).start()

    def on_added(self, game_id, message, failed):
        self.adding = False
        self.messages.pop(game_id, None)
        if self.game and self.game.id == game_id:
            self.load_settings()
            self.load_extras()
            self.load_content(message)
        elif failed:
            self.say(game_id, message, True)
        self.refresh_game()

    def remove_content(self, name):
        game = self.game
        what = "the title update" if name == "update" else "this DLC"
        after = " The game has to be recompiled afterwards." if name == "update" else ""
        box = QMessageBox(QMessageBox.Question, "Remove", f"Remove {what} from {game.name}?{after} Your saves and original files stay.",
                          parent=self)
        remove = box.addButton("Remove", QMessageBox.AcceptRole)
        box.setDefaultButton(box.addButton("Keep", QMessageBox.RejectRole))
        box.exec()
        if box.clickedButton() is not remove:
            return
        try:
            content.remove_update(game) if name == "update" else content.remove_dlc(game, name)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "It could not be removed", str(error))
        self.open_game(game.id)

    def load_extras(self):
        """The switches that exist only for the selected game."""
        while self.extras_box.count():
            widget = self.extras_box.takeAt(0).widget()
            if widget:
                widget.deleteLater()
        game = self.game
        for patch in game.known.patches:
            row = OptionRow(Option(patch.id, "", patch.label, patch.help, (), kind="toggle"),
                            lambda key, value, g=game: self.extra_changed(g, key, value))
            row.show_value(game.patch_on(patch))
            self.extras_box.addWidget(row)
        self.extras_box.addStretch(1)
        self.tabs.setTabVisible(self.extras_tab, bool(game.known.patches))

    @staticmethod
    def extra_changed(game, key, value):
        game.options[key] = value
        game.save()

    def show_preset(self):
        current = self.settings.preset()
        for name, button in self.preset_buttons.items():
            button.setChecked(name == current)

    def setting_changed(self, option_id, value):
        self.settings.reload()                 # the menu in the game writes the same file
        self.settings.set(option_id, value)
        self.show_preset()

    def apply_preset(self, name):
        self.settings.reload()                 # the menu in the game writes the same file
        self.settings.apply_preset(name)
        self.load_settings()

    def reset_settings(self):
        self.settings.reset()
        self.load_settings()

    def jobs_changed(self, value):
        self.game.jobs = value
        self.game.save()

    def force_changed(self, value):
        self.game.force = value
        self.game.save()

    # -- recompiling ---------------------------------------------------------------
    def main_action(self):
        if self.building == self.game.id:
            self.main_button.setEnabled(False)
            self.main_button.setText("Cancelling")
            threading.Thread(target=self.builder.cancel, daemon=True).start()
        elif self.game.ready:
            self.play()
        else:
            self.start_build()

    def start_build(self):
        if self.building:
            return
        if not self.tools_ready:
            self.show_setup()
            return
        game = self.game
        if not self.free_program(game):
            return
        self.building = game.id
        self.logs[game.id] = []
        self.messages.pop(game.id, None)
        self.log_view.clear()
        self.load_content()
        self.tabs.setCurrentIndex(self.tabs.count() - 1)
        self.bar.setRange(0, 0)
        e, key = self.events, game.id
        self.builder = Builder(game, self.tools, lambda s: e.log.emit(key, s), lambda i, s: e.step.emit(key, i, s),
                               lambda d, t: e.progress.emit(key, d, t))

        def work(builder=self.builder):
            try:
                builder.run()
                e.built.emit(key, "ok", "")
            except Cancelled:
                e.built.emit(key, "cancelled", "Recompile cancelled. Starting again continues from where it stopped.")
            except BuildError as error:
                e.built.emit(key, "failed", str(error))
            except Exception as error:
                e.log.emit(key, traceback.format_exc())
                e.built.emit(key, "failed", f"Something unexpected went wrong: {error}")
        threading.Thread(target=work, daemon=True).start()
        self.refresh_game()

    def free_program(self, game) -> bool:
        """Offers to close a copy that was left running. Returns False when it should stay open."""
        if not game.locked:
            return True
        box = QMessageBox(QMessageBox.Question, "The game is still running",
                          f"{game.name} is still running, perhaps behind another window. It has to close first. "
                          "Anything you have not saved in the game is lost.", parent=self)
        close = box.addButton("Close the game", QMessageBox.AcceptRole)
        box.addButton("Leave it open", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is not close:
            return False
        if not game.close_running():
            self.say(game.id, "The game could not be closed. End it in Task Manager, or restart Windows, then try again.", True)
            return False
        return True

    def on_log(self, game_id, text):
        self.logs.setdefault(game_id, []).append(text)
        if self.game and self.game.id == game_id:
            self.log_view.appendPlainText(text)

    def on_step(self, game_id, index, text):
        self.say(game_id, f"Step {index + 1} of {len(STEPS)}: {STEPS[index]}" + (f" ({text})" if text else ""))
        self.bar.setRange(0, 0)

    def on_progress(self, game_id, done, total):
        self.bar.setRange(0, total)
        self.bar.setValue(done)
        self.say(game_id, f"Step 4 of {len(STEPS)}: {STEPS[3]} ({done} of {total})")

    def on_built(self, game_id, result, message):
        self.building, self.builder = "", None
        self.say(game_id, message, result == "failed")
        if self.game and self.game.id == game_id:
            self.load_settings()               # a recompile can find that the mouse can aim directly
            self.load_content()

    # -- playing ----------------------------------------------------------------------
    def play(self):
        game = self.game
        if not game.source.root.exists():
            self.say(game.id, f"The game files are no longer at {game.source.root}. Reconnect the drive, or use More > Game files have moved.", True)
            return
        if not self.free_program(game):
            return
        shaders.adopt(game)
        self.settings.save()                   # writes the values this game needs
        try:
            process = subprocess.Popen(game.play_command(), cwd=game.folder, env=game.play_env(), stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        except OSError as error:
            self.say(game.id, f"The game could not start: {error}", True)
            return
        self.running[game.id] = process
        self.messages.pop(game.id, None)
        started = time.monotonic()

        def wait():
            code = process.wait()
            self.events.exited.emit(game.id, code, time.monotonic() - started)
        threading.Thread(target=wait, daemon=True).start()
        self.refresh_game()
        self.load_content()
        self.show_shaders()

    def on_exited(self, game_id, code, seconds):
        self.running.pop(game_id, None)
        game = self.find(game_id)
        if not game:
            return
        reason = game.learn_from_crash() if code else ""
        reason = reason or (game.crash_reason() if code or seconds < 60 else "")
        if self.game is game:
            self.load_content()
            self.load_settings()               # the in-game F4 menu and the lines above can change them
        if code or reason:                     # the runtime reports 0 when a game closes itself
            self.logs[game_id] = game.log_tail(200).splitlines()
            if self.game is game:
                self.log_view.setPlainText("\n".join(self.logs[game_id]))
                self.log_view.moveCursor(self.log_view.textCursor().MoveOperation.End)
                self.tabs.setCurrentIndex(self.tabs.count() - 1)
            self.say(game_id, reason or f"The game stopped with an error (code {code}) after "
                              f"{seconds:.0f} seconds. The end of its log is below.", True)
        else:
            self.say(game_id, "")

    # -- setup -------------------------------------------------------------------------
    def show_setup(self):
        self.list.clearSelection()
        self.pages.setCurrentIndex(2)

    def check_tools(self):
        self.recheck_button.setEnabled(False)
        self.setup_note.setText("Checking tools")
        threading.Thread(target=lambda: self.events.checked.emit(self.tools.checks()), daemon=True).start()

    def on_checked(self, checks):
        while self.check_box.count():
            self.check_box.takeAt(0).widget().deleteLater()
        for check in checks:
            row = QFrame()
            row.setObjectName("row")
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 12, 0, 12)
            text = QVBoxLayout()
            text.addWidget(label(check.name))
            detail = label(check.detail, "help", True)
            detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
            text.addWidget(detail)
            line.addLayout(text, 1)
            line.addWidget(label("Ready" if check.ok else "Missing", "muted" if check.ok else "error"))
            self.check_box.addWidget(row)
        self.tools_ready = all(c.ok for c in checks)
        self.only_sdk_missing = not checks[0].ok and all(c.ok for c in checks[1:])
        self.install_button.setVisible(not self.tools_ready)
        self.install_button.setEnabled(True)
        self.recheck_button.setEnabled(True)
        self.setup_note.setText("Everything is ready." if self.tools_ready else "")
        self.setup_button.setText("Setup: ready" if self.tools_ready else "Setup: needs attention")
        if not self.tools_ready and not self.library.games and not self.setup_shown:
            self.show_setup()                      # a new PC needs this first
        self.setup_shown = True
        self.refresh_game()

    def install_missing(self):
        """The SDK is installed here. Anything else goes to the system installer in its own window."""
        if self.installing or self.only_sdk_missing:
            self.install_sdk()
            return
        root = Path(__file__).resolve().parent.parent
        command = installer_command(root)
        if not command:
            self.setup_note.setText(f"Open a terminal and run: {root / 'install-linux.sh'}")
            return
        if WINDOWS and not self.confirm_install():
            return
        self.install_button.setEnabled(False)
        self.recheck_button.setEnabled(False)
        self.setup_note.setText("Starting" if WINDOWS else "Continue in the installer window. This page updates when it finishes.")
        self.setup_bar.setRange(0, 0)
        self.setup_bar.show()

        def work():
            try:
                if WINDOWS:
                    self.events.installed.emit(self.run_windows_installer(command, root))
                    return
                subprocess.run(command, cwd=root)
                if not self.tools.rexglue.exists():
                    self.tools.install_sdk(self.events.download.emit, self.cancel_install.is_set)
                self.events.installed.emit("")
            except Exception as error:
                self.events.installed.emit(f"The installer could not finish: {error}")
        threading.Thread(target=work, daemon=True).start()

    # -- updates -------------------------------------------------------------------
    def check_update(self, install=None):
        """Looks for a newer release, and fetches it when that is wanted. Everything slow happens in a thread."""
        if self.updating or self.update_state == "ready":
            return
        self.updating = True
        self.update_button.setEnabled(False)
        self.update_note.setText("Looking for updates")
        target = update.exe()
        install = bool(target) and (install is True or self.auto_box.isChecked())

        def work():
            version = ""
            try:
                release = update.latest()
                if not update.newer(release):
                    self.events.update.emit("current", "", "")
                    return
                version = release.version
                if not install:
                    self.events.update.emit("available", version, "")
                    return

                def progress(done, total):
                    self.events.update.emit("loading", version, f"{done >> 20} of {total >> 20} MB")
                file = update.download(release, self.library.home / "update", progress, self.closing.is_set)
                update.replace(file, target)
                self.events.update.emit("ready", version, "")
            except Cancelled:
                self.events.update.emit("current", "", "")
            except Exception as error:
                self.events.update.emit("failed", version, str(error))
        threading.Thread(target=work, daemon=True).start()

    def on_update(self, state, version, text):
        portable = bool(update.exe())
        self.update_state = state
        self.updating = state == "loading"
        self.update_button.setEnabled(state in ("current", "available", "failed"))
        note = {
            "current": f"Version {VERSION} is the newest.",
            "available": f"Version {version} is available. You have {VERSION}.",
            "loading": f"Downloading version {version}: {text}",
            "ready": f"Version {version} is ready. It opens the next time you start Xeno360.",
            "failed": f"The update to {version} did not work: {text}" if version else f"Could not look for updates: {text}",
        }[state]
        self.update_note.setText(note)
        # Being offline is not worth a banner. The Setup page has the reason.
        self.banner.setVisible(state in ("available", "loading", "ready") or state == "failed" and bool(version))
        self.banner_text.setText(note)
        self.banner_button.setVisible(state != "loading")
        self.banner_button.setText({"ready": "Restart now", "failed": "Try again"}.get(state, "Update" if portable else "Open the download page"))

    def update_action(self):
        if self.update_state == "ready":
            if self.building or self.installing or self.running:
                self.banner_text.setText("Xeno360 can restart when the recompile, installation or game has finished.")
                return
            if target := update.exe():
                subprocess.Popen([str(target)], cwd=target.parent, close_fds=True)
                self.close()
        elif update.exe():
            self.check_update(True)
        else:
            QDesktopServices.openUrl(QUrl(update.PAGE))

    def auto_changed(self, on):
        update.set_automatic(self.library.home, on)
        if on:
            self.check_update()

    def offer_move(self, asked=False):
        """Games from the version that lived in AppData. Asked for at the first start, and from the Setup page."""
        old = move.old_home()
        found = move.leftovers(self.library.home, old)
        self.move_button.setVisible(bool(found))
        if not found or not asked and self.library.games:
            return
        number = len(move.games(old))
        box = QMessageBox(QMessageBox.Question, "Bring everything together", "", parent=self)
        box.setText((f"The earlier version kept {number} game{'s' if number != 1 else ''} in another folder:" if number else
                     "The earlier version left files in another folder:") + f"\n\n{old}")
        box.setInformativeText(
            f"Move {'them, with their saves and settings,' if number else 'what is left'} to this launcher's folder?\n\n{self.library.home}\n\n"
            "The earlier launcher, its tools, its shortcuts and its entry in Windows' list of apps are removed. Your disc images "
            "are not touched. Close any running game first.")
        go = box.addButton("Move everything", QMessageBox.AcceptRole)
        box.addButton("Not now", QMessageBox.RejectRole)
        box.setDefaultButton(go)
        box.exec()
        if box.clickedButton() is not go:
            return
        dialog = QProgressDialog("Moving", "", 0, 0, self)
        dialog.setCancelButton(None)
        dialog.setWindowTitle("Moving your games")
        dialog.setWindowFlag(Qt.WindowCloseButtonHint, False)
        dialog.setWindowModality(Qt.WindowModal)
        dialog.setMinimumDuration(0)
        dialog.setMinimumWidth(420)
        state = {"done": 0, "total": 0, "text": "Moving", "problems": None}

        def progress(done, total, text):
            state.update(done=done, total=total, text=text)

        def work():
            try:
                state["problems"] = move.move(self.library.home, old, progress)
            except Exception as error:
                state["problems"] = [str(error)]
        threading.Thread(target=work, daemon=True).start()
        while state["problems"] is None:
            dialog.setMaximum(state["total"] >> 20)
            dialog.setValue(min(state["done"], state["total"]) >> 20)
            dialog.setLabelText(state["text"])
            QApplication.processEvents()
            time.sleep(0.03)
        dialog.close()
        self.library.reload()
        self.refresh_library()
        self.move_button.setVisible(bool(move.leftovers(self.library.home, old)))
        if state["problems"]:
            QMessageBox.warning(self, "Some things stayed", "\n\n".join(state["problems"]))

    def confirm_install(self) -> bool:
        box = QMessageBox(QMessageBox.Information, "Install what is missing", "", parent=self)
        box.setTextFormat(Qt.RichText)
        clang = "" if self.tools.clang() else ", <a href='https://llvm.org/LICENSE.txt'>LLVM</a>"
        box.setText("The missing tools are downloaded from their publishers. Visual Studio is several GB, so this can take a "
                    "while. Windows may ask for permission: choose Yes.<br><br>Installing them means you accept their licenses: "
                    f"<a href='https://visualstudio.microsoft.com/license-terms/'>Visual Studio</a>{clang}.")
        go = box.addButton("Install", QMessageBox.AcceptRole)
        box.addButton("Not now", QMessageBox.RejectRole)
        box.setDefaultButton(go)
        box.exec()
        return box.clickedButton() is go

    def run_windows_installer(self, command, root) -> str:
        """Runs the installer without a console and shows its progress here. Returns what went wrong, or nothing."""
        current, failed, last, done = "", "", "", threading.Event()

        def watch():                               # the size of the file that is being downloaded
            while not done.wait(1):
                files = [p for p in (self.tools.home / "downloads").glob("*") if p.is_file()] if current else []
                newest = max(files, key=lambda p: p.stat().st_mtime, default=None)
                size = newest.stat().st_size >> 20 if newest and time.time() - newest.stat().st_mtime < 5 else 0
                self.events.download.emit(0, 0, f"Installing {current}" + (f" ({size} MB downloaded)" if size else "")
                                          if current else "Checking what is missing")
        threading.Thread(target=watch, daemon=True).start()
        log = self.tools.home / "setup.log"
        try:
            process = subprocess.Popen(command, cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                       text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
            log.parent.mkdir(parents=True, exist_ok=True)
            with log.open("w", encoding="utf-8") as out:
                for line in process.stdout:
                    out.write(line)
                    if line.startswith("@@step "):
                        current = line[7:].strip()
                    elif line.startswith("@@failed "):
                        failed = line[9:].strip()
                    elif line.strip():
                        last = line.strip()
            code = process.wait()
        finally:
            done.set()
        if failed:
            return f"Not finished: {failed}. Press the button to retry only that. The details are in {log}."
        return f"The installer stopped. {last}" if code else ""

    def install_sdk(self):
        if self.installing:
            self.cancel_install.set()
            return
        self.installing = True
        self.cancel_install.clear()
        self.install_button.setText("Cancel")
        self.setup_bar.setRange(0, 0)
        self.setup_bar.show()

        def work():
            try:
                self.tools.install_sdk(self.events.download.emit, self.cancel_install.is_set)
                self.events.installed.emit("")
            except Cancelled:
                self.events.installed.emit("Download cancelled.")
            except Exception as error:
                self.events.installed.emit(f"The SDK could not be installed: {error}")
        threading.Thread(target=work, daemon=True).start()

    def on_download(self, done, total, text):
        self.setup_bar.setRange(0, total >> 10)
        self.setup_bar.setValue(done >> 10)
        self.setup_note.setText(text)

    def on_installed(self, error):
        self.installing = False
        self.install_button.setText("Install everything missing")
        self.install_button.setEnabled(True)
        self.recheck_button.setEnabled(True)
        self.setup_bar.hide()
        if error:
            self.setup_note.setText(error)
        else:
            self.check_tools()

    def closeEvent(self, event):
        if self.building:
            box = QMessageBox(QMessageBox.Question, "Recompile in progress",
                              "Stop the recompile and close? It can continue from where it stopped next time.", parent=self)
            stop = box.addButton("Stop and close", QMessageBox.AcceptRole)
            box.setDefaultButton(box.addButton("Keep going", QMessageBox.RejectRole))
            box.exec()
            if box.clickedButton() is not stop:
                event.ignore()
                return
            if self.builder:
                self.builder.cancel()
        self.cancel_install.set()
        self.closing.set()
        event.accept()


def make_app() -> QApplication:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Xeno360")
    app.setWindowIcon(QIcon(str(Path(__file__).parent / "icon.png")))
    app.setStyle("Fusion")
    check = (Path(__file__).parent / "check.svg").as_posix()
    app.setStyleSheet(STYLE.replace("CHECK", check))
    return app


def already_open() -> bool:
    """Shows the launcher that is already running. Two of them would overwrite each other's changes."""
    import ctypes
    kernel, user = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.windll.user32
    kernel.CreateMutexW.restype = user.FindWindowW.restype = ctypes.c_void_p
    already_open.lock = kernel.CreateMutexW(None, False, "Local\\Xeno360")       # held until this one closes
    if ctypes.get_last_error() != 183:             # ERROR_ALREADY_EXISTS
        return False
    if window := user.FindWindowW(None, "Xeno360"):
        user.ShowWindow(ctypes.c_void_p(window), 9)                                      # restores a minimized window
        user.SetForegroundWindow(ctypes.c_void_p(window))
    return True


def main() -> int:
    if WINDOWS:                                    # its own taskbar button, not Python's
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Xeno360")
        if already_open():
            return 0
    app = make_app()
    library = Library()
    window = Window(library, Toolchain(library.home))
    window.show()
    QTimer.singleShot(200, window.offer_move)
    QTimer.singleShot(1500, window.check_update)
    return app.exec()
