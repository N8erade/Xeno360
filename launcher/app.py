"""The launcher window."""
from __future__ import annotations

import shutil
import subprocess
import sys
import threading
import time
import traceback
import zipfile
import zlib
from pathlib import Path

from PySide6.QtCore import QObject, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFontDatabase, QIcon, QImageReader, QPixmap
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLineEdit, QMainWindow, QMenu,
    QMessageBox, QPlainTextEdit, QProgressBar, QProgressDialog, QPushButton, QSpinBox, QStackedWidget, QTabWidget, QToolButton,
    QVBoxLayout, QWidget,
)

from . import VERSION, cheats, community, compat, content, move, pictures, saves, shaders, update
from .gamefiles import GameFileError
from .look import (
    AMBER, BLUE, GRAY, GREEN, RED, Badge, Card, Cards, NavButton, NoWheelCombo, NoWheelSlider, Picture, button, empty, label, row,
    scrolling, sheet,
)
from .project import STEPS, BuildError, Builder, Game, Library, suggested_jobs
from .settings import KEYS, OPTIONS, PC_KEYS, PRESETS, Option
from .toolchain import NO_WINDOW, WINDOWS, Cancelled, Toolchain, installer_command, supported_machine

LIBRARY, GAME, COMPATIBILITY, SETUP = range(4)             # pages of the window
# The settings most people want. The rest shows with "Show every setting".
LOOKED = 1                                     # raise it when pictures.look finds more than before
ESSENTIAL = {"window", "wide", "monitor", "pacing", "adaptive", "paced_cap", "cap", "volume", "language"}
SETTING_PAGES = ("Display", "Frame rate", "Detail", "Sound")
STATUS_COLORS = {"great": GREEN, "good": GREEN, "starts": AMBER, "broken": RED, "port_working": BLUE, "port_beta": BLUE, "port_early": GRAY}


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
    patches = Signal(str, str)                 # game id, what went wrong
    compat = Signal(str)                       # what went wrong
    picture = Signal(str)                      # game id


class OptionRow(QFrame):
    def __init__(self, option, changed, unit=None, digits=1):
        super().__init__()
        self.unit, self.digits = option.unit if unit is None else unit, digits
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
            self.number.setMinimumWidth(48)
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
            self.number.setText(f"{v * 100:.0f}%" if self.option.percent else f"{v:.{self.digits}f}{self.unit}")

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
         "Right": "Arrow right", "WheelUp": "Wheel up", "WheelDown": "Wheel down"}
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
    def __init__(self, picked, wheel=False):
        super().__init__()
        self.picked, self.waiting, self.keys = picked, False, []
        self.wheel = wheel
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

    def wheelEvent(self, event):
        if self.waiting and self.wheel and event.angleDelta().y():
            self._take("WheelUp" if event.angleDelta().y() > 0 else "WheelDown")
            event.accept()
        else:
            super().wheelEvent(event)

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
        self.touring: dict[str, Preload] = {}      # games that preload their shaders. They are in `running` as well
        self.fetching = False                  # community patches
        self.looking: set[str] = set()         # games whose files are searched for a picture
        self.reading = False                   # compatibility lists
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
            (self.events.update, self.on_update), (self.events.patches, self.on_patches), (self.events.picture, self.on_picture), (self.events.compat, self.on_compat),
        ):
            signal.connect(slot)
        self.setWindowTitle("Xeno360")
        self.resize(1180, 800)
        self.setMinimumSize(900, 580)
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
        self.pages.addWidget(self._library_page())
        self.pages.addWidget(self._game_page())
        self.pages.addWidget(self._compat_page())
        self.pages.addWidget(self._setup_page())
        self.refresh_library()
        self.check_tools()
        if not supported_machine():
            self.setup_note.setText("Xeno360 needs a 64-bit Intel or AMD PC with Windows.")

    # -- building the window ---------------------------------------------------
    def _sidebar(self):
        side = QWidget()
        side.setObjectName("side")
        side.setFixedWidth(214)
        col = QVBoxLayout(side)
        col.setContentsMargins(0, 18, 0, 14)
        col.setSpacing(4)
        head = QHBoxLayout()
        head.setContentsMargins(20, 0, 16, 16)
        head.setSpacing(10)
        logo = label()
        picture = QPixmap(str(Path(__file__).parent / "icon.png"))
        ratio = self.devicePixelRatioF()
        picture = picture.scaled(QSize(30, 30) * ratio, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        picture.setDevicePixelRatio(ratio)
        logo.setPixmap(picture)
        head.addWidget(logo)
        head.addWidget(label("Xeno360", "brand"), 1)
        col.addLayout(head)
        self.library_nav = NavButton("Library", "library", AMBER)
        self.compat_nav = NavButton("Compatibility", "check", GREEN)
        self.setup_nav = NavButton("Setup", "gear", BLUE)
        for nav, action in ((self.library_nav, self.show_library), (self.compat_nav, self.show_compat), (self.setup_nav, self.show_setup)):
            nav.clicked.connect(lambda _=False, a=action: a())
            col.addWidget(nav)
        col.addStretch(1)
        version = label(f"Version {VERSION}", "version")
        version.setContentsMargins(22, 0, 0, 0)
        col.addWidget(version)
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

    def _library_page(self):
        page = QWidget()
        page.setObjectName("page")
        col = QVBoxLayout(page)
        col.setContentsMargins(36, 26, 26, 16)
        col.setSpacing(16)
        head = QHBoxLayout()
        head.addWidget(label("Library", "title"), 1)
        self.add_button = QToolButton()
        self.add_button.setObjectName("primary")
        self.add_button.setText("Add a game")
        self.add_button.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self.add_button)
        menu.addAction("Disc image or .xex file", self.add_file)
        menu.addAction("Folder with default.xex", self.add_folder)
        self.add_button.setMenu(menu)
        head.addWidget(self.add_button)
        col.addLayout(head)

        self.start = QWidget()                 # shown while the library is empty
        steps = QVBoxLayout(self.start)
        steps.setContentsMargins(0, 4, 10, 0)
        steps.setSpacing(12)
        for number, title, text, extra in (
            ("1", "Add a game you ripped", "A disc image (.iso), a package file, or the folder that holds default.xex. You can also drop it "
             "on this window. Your game files are only read, never changed.",
             (button("Choose a file", self.add_file, "small_primary"), button("Choose a folder", self.add_folder, "small"))),
            ("2", "Press Recompile", "Xeno360 turns the game's console code into a real PC program. That takes from several minutes to "
             "over an hour, once for each game.", ()),
            ("3", "Play", "Choose resolution, frame rate, keys and cheats here, or press F1 in the game.",
             (button("See which games work", self.show_compat, "small"),))):
            line = row(title, text, *extra, name="panel", space=18)
            big = label(number, "title")
            big.setFixedWidth(34)
            big.setStyleSheet(f"color: {AMBER};")
            line.layout().insertWidget(0, big, 0, Qt.AlignTop)
            steps.addWidget(line)
        steps.addStretch(1)
        col.addWidget(self.start, 1)

        inner = QWidget()
        box = QVBoxLayout(inner)
        box.setContentsMargins(0, 0, 10, 0)
        self.cards = Cards()
        box.addWidget(self.cards)
        box.addStretch(1)
        self.shelf = scrolling(inner)
        col.addWidget(self.shelf, 1)
        return page

    def _game_page(self):
        page = QWidget()
        page.setObjectName("page")
        col = QVBoxLayout(page)
        col.setContentsMargins(36, 14, 36, 14)
        col.setSpacing(0)
        back = button("‹  Library", self.show_library, "link", "Back to the library")
        back.setCursor(Qt.PointingHandCursor)
        col.addWidget(back, 0, Qt.AlignLeft)
        col.addSpacing(6)
        head = QHBoxLayout()
        head.setSpacing(20)
        self.picture = Picture(118, text=False)
        self.picture.setFixedWidth(210)
        head.addWidget(self.picture, 0, Qt.AlignTop)
        names = QVBoxLayout()
        names.setSpacing(5)
        self.name_label = label("", "title", True)
        self.info_label = label("", "help", True)
        self.status = label("", "", True)
        names.addWidget(self.name_label)
        names.addWidget(self.info_label)
        names.addWidget(self.status)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        names.addWidget(self.bar)
        names.addStretch(1)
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
        menu.addAction("Choose a cover picture", self.pick_cover)
        self.cover_action = menu.addAction("Use the game's own picture", self.drop_cover)
        self.move_action = menu.addAction("Game files have moved", self.relocate_game)
        menu.addAction("Open saves folder", lambda: self.open_path("saves"))
        menu.addAction("Open project folder", lambda: self.open_path("project"))
        menu.addAction("Show last game log", self.show_game_log)
        menu.addSeparator()
        self.remove_action = menu.addAction("Remove from launcher", self.remove_game)
        more.setMenu(menu)
        head.addWidget(more, 0, Qt.AlignTop)
        col.addLayout(head)
        col.addSpacing(10)
        col.addWidget(self._rating_row())
        col.addSpacing(4)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setDrawBase(False)
        self.rows: dict[str, OptionRow] = {}
        self.tabs.addTab(scrolling(self._settings_tab()), "Settings")
        self.tabs.addTab(scrolling(self._controls_tab()), "Controls")
        self.cheats_tab = QWidget()
        self.cheats_box = QVBoxLayout(self.cheats_tab)
        self.cheats_box.setContentsMargins(0, 14, 14, 14)
        self.cheats_box.setSpacing(0)
        self.tabs.addTab(scrolling(self.cheats_tab), "Cheats")
        self.saves_tab = QWidget()
        self.saves_box = QVBoxLayout(self.saves_tab)
        self.saves_box.setContentsMargins(0, 14, 14, 14)
        self.saves_box.setSpacing(0)
        self.tabs.addTab(scrolling(self.saves_tab), "Saves")
        self.tabs.addTab(scrolling(self._content_tab()), "Updates and DLC")
        self.tabs.addTab(self._recompile_tab(), "Log")
        col.addWidget(self.tabs, 1)
        return page

    def open_tab(self, name: str):
        self.tabs.setCurrentIndex(next(i for i in range(self.tabs.count()) if self.tabs.tabText(i) == name))

    def _rating_row(self):
        self.rating_buttons, choices = {}, []
        group = QButtonGroup(self)
        group.setExclusive(False)
        for key, name, meaning in compat.RATINGS:
            choice = button(name, lambda k=key: self.rate(k), "choice", f"This game: {name}")
            choice.setCheckable(True)
            choice.setToolTip(meaning)
            group.addButton(choice)
            self.rating_buttons[key] = choice
            choices.append(choice)
        self.share_button = button("Share it", self.share_rating, "small")
        self.share_button.setToolTip("Opens a filled-in report on the project's page. Nothing is sent until you press the button there.")
        self.rating_row = row("How does it run?", "", *choices, self.share_button, name="panel", space=10)
        return self.rating_row

    def _option_rows(self, box, name):
        for option in (o for o in OPTIONS if o.page == name):
            line = OptionRow(option, self.setting_changed)
            self.rows[option.id] = line
            box.addWidget(line)

    def _settings_tab(self):
        inner = QWidget()
        box = QVBoxLayout(inner)
        box.setContentsMargins(0, 12, 14, 14)
        box.setSpacing(0)
        box.addWidget(self._preset_row())
        box.addSpacing(10)
        box.addWidget(self._shader_row())
        self.headings = {}
        for name in SETTING_PAGES:
            title = label(name, "heading")
            title.setContentsMargins(0, 20, 0, 2)
            self.headings[name] = title
            box.addWidget(title)
            self._option_rows(box, name)
        foot = QHBoxLayout()
        foot.setContentsMargins(0, 18, 0, 0)
        self.all_button = button("Show every setting", self.toggle_all)
        foot.setSpacing(10)
        foot.addWidget(self.all_button)
        foot.addWidget(button("Reset all settings", self.reset_settings))
        foot.addStretch(1)
        box.addLayout(foot)
        box.addStretch(1)
        self.all_settings = False
        return inner

    def toggle_all(self):
        self.all_settings = not self.all_settings
        self.show_rows()

    def show_rows(self):
        """Only the settings this game has, and only the usual ones unless all are asked for."""
        self.all_button.setText("Show fewer settings" if self.all_settings else "Show every setting")
        used = set()
        for line in self.rows.values():
            option = line.option
            there = option.fits(self.game.supports)
            shown = there and (self.all_settings or option.id in ESSENTIAL or option.page == "Controls")
            line.setVisible(shown)
            used |= {option.page} if shown else set()
        for pc, holder in self.key_lists.items():
            holder.setVisible(pc == ("pc" in self.game.supports))
        for name, (words, use) in self.key_words.items():
            words.setText(self.game.uses.get(name, use))
        for name, title in self.headings.items():
            title.setVisible(name in used)

    def _controls_tab(self):
        inner = QWidget()
        box = QVBoxLayout(inner)
        box.setContentsMargins(0, 4, 14, 14)
        box.setSpacing(0)
        self._option_rows(box, "Controls")
        self._add_keys(box)
        box.addStretch(1)
        return inner

    def _preset_row(self):
        self.preset_group = QButtonGroup(self)
        self.preset_group.setExclusive(False)
        self.preset_buttons = {}
        for name in PRESETS:
            choice = button(name, lambda n=name: self.apply_preset(n), "choice", f"Picture quality: {name}")
            choice.setCheckable(True)
            self.preset_buttons[name] = choice
        line = row("Picture quality", "", *self.preset_buttons.values(), name="panel", space=14)
        self.preset_help = line.help
        self.preset_help.show()
        return line

    def _add_keys(self, box):
        """Two lists. Games that understand the PC version's commands get those instead of the controller's buttons."""
        self.key_buttons, self.key_lists, self.key_words = {}, {}, {}
        for pc, keys, words in (
                (False, KEYS, "The names on the left fit most shooters. The controller button is what the game really sees."),
                (True, PC_KEYS, "These are the PC version's own actions and its usual keys. The mouse wheel works too.")):
            inner = QWidget()
            col = QVBoxLayout(inner)
            col.setContentsMargins(0, 0, 0, 0)
            col.setSpacing(0)
            self._key_list(col, keys, words, pc)
            self.key_lists[pc] = inner
            box.addWidget(inner)

    def _key_list(self, box, keys, words, pc):
        head = QHBoxLayout()
        head.setContentsMargins(0, 22, 0, 6)
        text = QVBoxLayout()
        text.addWidget(label("Keys"))
        text.addWidget(label(f"Click a button on the right, then press the key or mouse button you want. {words}", "help", True))
        head.addLayout(text, 1)
        reset = QPushButton("Reset keys")
        reset.clicked.connect(lambda: self.reset_keys(pc))
        head.addWidget(reset, 0, Qt.AlignTop)
        box.addLayout(head)
        for name, use, button_name, _ in keys:
            holder = QFrame()
            holder.setObjectName("row")
            line = QHBoxLayout(holder)
            line.setContentsMargins(0, 7, 0, 7)
            line.addWidget(words_for := label(use), 1)
            if not pc:
                self.key_words[name] = (words_for, use)
            if button_name:
                line.addWidget(label(button_name, "muted"), 1)
            button = KeyButton(lambda key, n=name: self.bind_key(n, key), pc)
            button.setAccessibleName(f"Keys for {use}, {button_name}" if button_name else f"Keys for {use}")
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
        holder.setObjectName("panel")
        line = QHBoxLayout(holder)
        line.setContentsMargins(18, 14, 18, 14)
        line.setSpacing(12)
        text = QVBoxLayout()
        text.setSpacing(3)
        text.addWidget(label("Shader preload"))
        self.shader_label = label("", "help", True)
        text.addWidget(self.shader_label)
        line.addLayout(text, 1)
        self.preload_button = button("Preload", self.preload, "small_primary")
        self.preload_button.setAccessibleName("Preload the shaders of this game")
        line.addWidget(self.preload_button)
        self.clear_shaders = QPushButton("Clear")
        self.clear_shaders.setAccessibleName("Clear saved shaders")
        self.clear_shaders.clicked.connect(self.forget_shaders)
        line.addWidget(self.clear_shaders)
        self.auto_preload = QCheckBox("Preload every game by itself after a recompile")
        self.auto_preload.setChecked(bool(update.choices(self.library.home).get("auto_preload")))
        self.auto_preload.toggled.connect(lambda on: update.choose(self.library.home, auto_preload=on))
        text.addSpacing(5)
        text.addWidget(self.auto_preload)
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
        col.setContentsMargins(36, 26, 36, 28)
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

    def _compat_page(self):
        page = QWidget()
        page.setObjectName("page")
        col = QVBoxLayout(page)
        col.setContentsMargins(36, 26, 26, 14)
        col.setSpacing(10)
        head = QHBoxLayout()
        head.addWidget(label("Compatibility", "title"), 1)
        self.compat_button = button("Look for new results", self.refresh_compat)
        head.addWidget(self.compat_button)
        col.addLayout(head)
        intro = label("Which games work, best first. Green and amber ones were played with Xeno360. Blue ones have a PC version of their "
                      "own, made for that single game with the same method: a good sign, but Xeno360 may lack its fixes.", "muted", True)
        col.addWidget(intro)
        line = QHBoxLayout()
        line.setSpacing(8)
        self.compat_search = QLineEdit()
        self.compat_search.setPlaceholderText("Search for a game")
        self.compat_search.setAccessibleName("Search for a game")
        self.compat_search.setClearButtonEnabled(True)
        self.compat_search.textChanged.connect(lambda _: self.show_entries())
        line.addWidget(self.compat_search, 1)
        self.compat_filters = {}
        self.compat_filter = "all"
        for key, name in (("all", "All"), ("players", "Played in Xeno360"), ("port", "PC versions")):
            choice = button(name, lambda k=key: self.filter_compat(k), "choice")
            choice.setCheckable(True)
            choice.setChecked(key == "all")
            self.compat_filters[key] = choice
            line.addWidget(choice)
        col.addLayout(line)
        self.compat_note = label("", "help", True)
        col.addWidget(self.compat_note)
        inner = QWidget()
        self.compat_box = QVBoxLayout(inner)
        self.compat_box.setContentsMargins(0, 0, 12, 0)
        self.compat_box.setSpacing(0)
        col.addWidget(scrolling(inner), 1)
        source = button("PC versions from the recompiled-games-list project (CC BY 4.0)",
                        lambda: QDesktopServices.openUrl(QUrl(compat.PORTS_PAGE)), "link")
        source.setCursor(Qt.PointingHandCursor)
        col.addWidget(source, 0, Qt.AlignLeft)
        return page

    # -- library -----------------------------------------------------------------
    @staticmethod
    def own_cover(game: Game) -> Path:
        return game.folder / "cover.png"

    def look_for_pictures(self):
        """Reads the artwork from the discs, once for each game."""
        waiting = [g for g in self.library.games if g.looked != LOOKED and g.id not in self.looking and g.source.root.exists()]
        if not waiting or not self.tools.rexglue.exists():
            return
        self.looking |= {g.id for g in waiting}

        def work():
            for game in waiting:
                pictures.look(game, self.tools)
                self.events.picture.emit(game.id)
        threading.Thread(target=work, daemon=True).start()

    def on_picture(self, game_id):
        self.looking.discard(game_id)
        if game := self.find(game_id):
            game.looked = LOOKED
            game.save()
            self.show_cover(game)

    def show_cover(self, game):
        self.show_cards()
        if self.game is game:
            self.picture.show_game(game.name, game.cover())

    def state_of(self, game: Game) -> tuple[str, str, str]:
        """What a card says about a game, in which color, and its next step."""
        if self.building == game.id:
            return "Recompiling", AMBER, "Show"
        if game.id in self.touring:
            return "Preloading shaders", AMBER, "Show"
        if game.id in self.running:
            return "Playing", GREEN, "Show"
        if game.ready:
            return (f"Played {time_text(game.played)}" if game.played >= 60 else "Ready to play"), GREEN, "Play"
        if game.outdated:
            return "Needs a recompile", AMBER, "Recompile"
        return "Not recompiled yet", GRAY, "Recompile"

    def show_cards(self):
        cards = []
        for game in self.library.games:
            state, color, action = self.state_of(game)

            def act(g=game, a=action):
                self.open_game(g.id)
                if a != "Show":
                    self.main_action()
            known = compat.for_game(game, self.library.home)
            card = Card(game.name, game.cover(), state, color, action, action != "Recompile" or not self.building, act,
                        (known.label, STATUS_COLORS[known.status]) if known else None)
            card.opened.connect(lambda g=game: self.open_game(g.id))
            cards.append(card)
        self.cards.show_cards(cards)
        self.start.setVisible(not cards)
        self.shelf.setVisible(bool(cards))

    def show_library(self):
        self.show_cards()
        self.library_nav.setChecked(True)
        self.pages.setCurrentIndex(LIBRARY)

    def refresh_library(self, select: Game | None = None):
        if select:
            self.open_game(select.id)
        else:
            self.game = None
            self.show_library()

    def find(self, game_id: str) -> Game | None:
        return next((g for g in self.library.games if g.id == game_id), None)

    def open_game(self, game_id: str):
        self.game = self.find(game_id)
        if not self.game:
            return
        self.load_settings()
        self.load_cheats()
        self.load_content()
        self.load_saves()
        self.jobs.blockSignals(True)
        self.jobs.setValue(self.game.jobs or suggested_jobs())
        self.jobs.blockSignals(False)
        if self.game.id not in self.logs:      # the log of the last recompile is kept with the game
            self.logs[self.game.id] = self.game.last_log()
        self.log_view.setPlainText("\n".join(self.logs[self.game.id]))
        self.log_view.moveCursor(self.log_view.textCursor().MoveOperation.End)
        self.refresh_game()
        self.library_nav.setChecked(True)
        self.pages.setCurrentIndex(GAME)

    def refresh_game(self):
        game = self.game
        if not game:
            return
        self.name_label.setText(game.name)
        self.picture.show_game(game.name, game.cover())
        self.cover_action.setVisible(self.own_cover(game).exists())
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
        shown = playing and game.id not in self.touring              # Play ends a preload
        self.main_button.setText("Cancel" if busy else "Playing" if shown else "Play" if game.ready else "Recompile")
        self.main_button.setEnabled(not shown and not self.adding and (busy or game.ready or not self.building))
        self.rebuild_action.setEnabled(not self.building and not playing and not self.adding)
        self.move_action.setEnabled(not busy and not playing and not self.adding)
        self.remove_action.setEnabled(not busy and not playing and not self.adding)
        self.bar.setVisible(busy)
        self.show_rating()
        text, bad = self.messages.get(game.id, ("", False))
        if not text:
            if game.ready:
                text = "Ready to play." + (f" You have played {time_text(game.played)}." if game.played >= 60 else "")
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
        self.status.setObjectName("error" if bad else "")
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
        self.look_for_pictures()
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
            elif Path(path).is_file() and saves.is_save(path):
                self.bring_saves(path)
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
                          "settings, its saves and their backups. Your ripped game files stay where they are.", parent=self)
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
        self.open_tab("Log")

    def pick_cover(self):
        path = QFileDialog.getOpenFileName(self, "Choose a picture", "", "Pictures (*.png *.jpg *.jpeg *.bmp *.webp)")[0]
        if not path:
            return
        reader = QImageReader(path)
        reader.setAutoTransform(True)
        picture = reader.read()
        if picture.isNull() or not picture.scaled(1200, 1200, Qt.KeepAspectRatio, Qt.SmoothTransformation).save(str(self.own_cover(self.game)), "PNG"):
            QMessageBox.warning(self, "That picture cannot be used", "Choose a PNG or JPEG file.")
            return
        self.refresh_game()

    def drop_cover(self):
        self.own_cover(self.game).unlink(missing_ok=True)
        self.refresh_game()

    # -- how well it runs ----------------------------------------------------------
    def show_rating(self):
        game = self.game
        self.rating_row.setVisible(bool(game.built and game.program.exists()) and self.building != game.id)
        for key, choice in self.rating_buttons.items():
            choice.setChecked(key == game.rating)
        self.share_button.setVisible(bool(game.rating and game.source.title_id))
        known = compat.for_game(game, self.library.home)
        others = known and known.source == "players" and not game.rating
        self.rating_row.help.setText(
            next((meaning for key, _, meaning in compat.RATINGS if key == game.rating), "")
            or (f"Known so far: {known.label}." if others else "Your answer goes on the Compatibility page of this launcher."))
        self.rating_row.help.show()

    def rate(self, key: str):
        self.game.rating = "" if self.game.rating == key else key
        self.game.save()
        self.show_rating()

    def share_rating(self):
        QDesktopServices.openUrl(QUrl(compat.report_link(self.game)))

    def show_compat(self):
        self.compat_nav.setChecked(True)
        self.pages.setCurrentIndex(COMPATIBILITY)
        self.show_entries()
        if compat.stale(self.library.home):
            self.refresh_compat()

    def filter_compat(self, key: str):
        self.compat_filter = key
        for name, choice in self.compat_filters.items():
            choice.setChecked(name == key)
        self.show_entries()

    def show_entries(self):
        empty(self.compat_box)
        text = compat.plain(self.compat_search.text())
        mine = {compat.plain(n) for g in self.library.games for n in (g.name, g.known.name) if n}
        titles = {g.source.title_id for g in self.library.games if g.source.title_id}
        shown = 0
        for entry in compat.entries(self.library.home, self.library.games):
            if (text and text not in compat.plain(entry.name)
                    or self.compat_filter != "all" and (entry.source == "port") != (self.compat_filter == "port")):
                continue
            shown += 1
            notes = [entry.note] if entry.note else []
            if entry.source == "here":
                notes.insert(0, "Your own result.")
            elif entry.source == "players" and entry.reports > 1:
                notes.append(f"{entry.reports} reports.")
            badge = Badge(entry.label, STATUS_COLORS[entry.status])
            controls = [Badge("In your library", GRAY)] if entry.title_id in titles or compat.plain(entry.name) in mine else []
            if entry.url:
                controls.append(button("Open its page", lambda u=entry.url: QDesktopServices.openUrl(QUrl(u)), "small", f"Open the page of {entry.name}"))
            line = row(entry.name, " ".join(notes), *controls, space=10)
            badge.setFixedWidth(150)
            badge.setAlignment(Qt.AlignCenter)
            line.layout().insertWidget(0, badge, 0, Qt.AlignVCenter)
            self.compat_box.addWidget(line)
        self.compat_box.addStretch(1)
        if not self.reading:
            self.compat_note.setText(f"{shown} games" if shown else "No game with that name is on the list. That says nothing about it: "
                                     "add it, try it, and share how it runs.")

    def refresh_compat(self):
        if self.reading:
            return
        self.reading = True
        self.compat_button.setEnabled(False)
        self.compat_note.setText("Looking for new results")

        def work():
            try:
                compat.refresh(self.library.home)
                self.events.compat.emit("")
            except Exception as error:
                self.events.compat.emit(str(error))
        threading.Thread(target=work, daemon=True).start()

    def on_compat(self, problem):
        self.reading = False
        self.compat_button.setEnabled(True)
        if self.pages.currentIndex() == COMPATIBILITY:
            self.show_entries()
            if problem:
                self.compat_note.setText("The lists could not be reached, so this is what was known before.")

    # -- settings ----------------------------------------------------------------
    def load_settings(self):
        self.settings = self.game.settings
        for option_id, line in self.rows.items():
            line.show_value(self.settings.get(option_id))
        self.show_preset()
        self.show_keys()
        self.show_shaders()

    def show_shaders(self):
        game, number = self.game, shaders.count(self.game)
        self.shader_label.setText(
            (f"{number} shaders are saved, and all of them are prepared before the game starts. " if number else "None are saved yet. ")
            + "Preload collects more in the background. No window opens, and you can use the PC meanwhile. "
            + ("It goes through the levels of this game." if cheats.stops(game) else "In this game it gets as far as pressing buttons takes it.")
            + " Clear them only if the picture is broken after a driver update.")
        busy, playing = game.id in self.touring, game.id in self.running
        self.clear_shaders.setEnabled(bool(number) and not playing)
        self.preload_button.setText("Stop" if busy else "Preload")
        self.preload_button.setEnabled(busy or bool(game.built) and not playing and self.building != game.id)

    # -- preloading shaders ------------------------------------------------------------
    def preload(self, game=None):
        """Runs the game out of sight, where it saves the shaders it meets."""
        asked, game = game is None, game or self.game
        if game.id in self.touring:
            self.stop_preload(game)
            return
        if game.id in self.running:
            return
        if not game.can_preload:
            if asked:
                self.say(game.id, "Recompile this game once more, then preload its shaders. This version of Xeno360 adds what that needs.", True)
            return
        if not game.find_files():
            self.say(game.id, f"The game files are no longer at {game.source.root}. Reconnect the drive, or use More > Game files have moved.", True)
            return
        if game.locked and not (asked and self.free_program(game)):
            return
        shaders.adopt(game)
        (self.settings if self.game is game else game.settings).save()             # writes the values this game needs
        game.end_tour()                        # what is left of an earlier one
        hidden = {}
        if WINDOWS:
            start = subprocess.STARTUPINFO()
            start.dwFlags |= subprocess.STARTF_USESHOWWINDOW                # and wShowWindow stays 0, which hides the window
            hidden = {"startupinfo": start, "creationflags": NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS}
        try:
            process = subprocess.Popen(game.tour_command(), cwd=game.folder, env=game.tour_env(),
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **hidden)
        except OSError as error:
            self.say(game.id, f"The game could not start: {error}", True)
            return
        self.running[game.id] = process
        run = self.touring[game.id] = Preload(shaders.count(game), bool(cheats.stops(game)))
        started = time.monotonic()

        def wait():
            code = process.wait()
            self.events.exited.emit(game.id, code, time.monotonic() - started)
        threading.Thread(target=wait, daemon=True).start()
        self.watch_preload(game, run)
        self.refresh_all()

    def stop_preload(self, game, then_play=False):
        run = self.touring[game.id]
        run.stopped, run.then_play = True, run.then_play or then_play
        self.running[game.id].terminate()

    def refresh_all(self):
        """Everything that depends on whether the game runs."""
        if self.game:
            self.refresh_game()
            self.load_content()
            self.load_saves()
            self.load_cheats()
            self.show_shaders()
        self.refresh_cards()

    def watch_preload(self, game, run):
        if self.touring.get(game.id) is not run or run.stopped:
            return
        found, state = max(shaders.count(game) - run.before, 0), game.tour_state()
        if run.over(found, state, time.monotonic()):
            run.done = True
            QTimer.singleShot(1500, lambda: self.touring.get(game.id) is run and self.stop_preload(game))     # the last shaders are written by then
            return
        where = f"Level {state[0]} of {state[1]}, {state[3]}. " if state and state[0] else ""
        self.say(game.id, f"Preloading shaders in the background. {where}{found} new so far. You can use the PC, or press Play at any time.")
        QTimer.singleShot(1000, lambda: self.watch_preload(game, run))

    def preload_ended(self, game, code):
        run, state = self.touring.pop(game.id), game.tour_state()
        game.end_tour()
        added = max(shaders.count(game) - run.before, 0)
        found = f"{added} new shader{'' if added == 1 else 's'} saved." if added else "It found no new shaders."
        levels = f" It reached {state[2]} of {state[1]} levels." if run.levels and state else ""
        if run.done and run.levels and state and state[3] == "failed":
            self.say(game.id, f"The game started, but it did not go to its levels. {found}", True)
        elif run.done or run.stopped:
            self.say(game.id, f"Preloading {'finished' if run.done else 'stopped'}. {found}{levels}")
        else:                                  # the game ended by itself
            reason = (game.learn_from_crash() if code else "") or (game.crash_reason() if code else "")
            self.say(game.id, f"The game closed while it preloaded. {found}{levels} {reason}".strip(), bool(code) and not added)
        if self.game is game:
            self.load_settings()
        self.refresh_all()
        if run.then_play and self.game is game:
            self.play()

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
        for name, control in self.key_buttons.items():
            control.show_keys(self.settings.keys(name))
        self.show_rows()

    def bind_key(self, name, key):
        self.settings.reload()                 # the menu in the game writes the same file
        self.settings.bind(name, key)
        self.show_keys()

    def reset_keys(self, pc=False):
        self.settings.reload()                 # the menu in the game writes the same file
        self.settings.reset_keys(pc)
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
        for control in (self.add_content_button, self.add_content_folder, *self.content_buttons()):
            control.setEnabled(not busy)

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
        self.open_tab("Updates and DLC")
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
            self.load_cheats()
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

    # -- saves --------------------------------------------------------------------
    def load_saves(self, note="", failed=False):
        """What the selected game has saved, and the backups of it."""
        box, game = self.saves_box, self.game
        empty(box)
        playing = game.id in self.running
        now, stored = saves.current(game), saves.backups(game)

        def lines(title, nothing, rows):
            heading = label(title, "heading")
            heading.setContentsMargins(0, 14, 0, 2)
            box.addWidget(heading)
            for line in rows or [label(nothing, "help", True)]:
                box.addWidget(line)

        def small(text, action, name, enabled=True):
            control = button(text, action, "small", name)
            control.setAccessibleName(name)
            control.setEnabled(enabled)
            return control
        make = button("Back up now", self.back_up_saves, "small_primary")
        make.setEnabled(bool(now))
        box.addWidget(row("Backups keep your progress safe", "A backup holds everything this game has saved. Restoring one puts all of it back.",
                          small("Open folder", lambda: self.open_path("saves"), "Open the saves folder"), make, name="panel", space=14))
        box.addSpacing(10)
        if note:
            box.addWidget(label(note, "error" if failed else "", True))
            box.addSpacing(6)
        if playing:
            box.addWidget(label("Close the game to restore, delete or import.", "muted", True))
        line = OptionRow(Option("keep_saves", "", "Automatic backups", f"After you play, when something was saved. The newest {saves.KEEP} are "
                                "kept. Backups you make yourself stay until you delete them.", (), kind="toggle"), self.keep_saves_changed)
        line.show_value(game.keep_saves)
        box.addWidget(line)
        lines("Saved now", "Nothing yet. Saves appear here after the game has saved.", [
            row(s.name, "  ·  ".join(filter(None, (saves.when_text(s.changed), saves.size_text(s.size), s.help))),
                small("Delete", lambda s=s: self.delete_save(s), f"Delete {s.name}", not playing), space=10) for s in now])
        lines("Backups", "None yet.", [
            row(b.name, f"{saves.when_text(b.made)}  ·  {saves.size_text(b.size)}",
                small("Delete", lambda b=b: self.delete_backup(b), f"Delete the backup {b.name}, {saves.when_text(b.made)}"),
                small("Save a copy", lambda b=b: self.export_backup(b), f"Save a copy of {b.name}, {saves.when_text(b.made)}"),
                small("Restore", lambda b=b: self.restore_backup(b), f"Restore {b.name}, {saves.when_text(b.made)}", not playing), space=10)
            for b in stored])
        box.addSpacing(18)
        box.addWidget(row("Bring saves from somewhere else", "A backup made here, a save copied from your own console's USB drive, or a folder "
                          "with saves from the Xenia emulator. Some games refuse saves of another player.",
                          small("Choose a folder", lambda: self.bring_saves(QFileDialog.getExistingDirectory(
                              self, "Choose the folder with the saves")), "Import saves from a folder", not playing),
                          small("Choose a file", lambda: self.bring_saves(QFileDialog.getOpenFileName(
                              self, "Choose a backup or a save", "", "All files (*)")[0]), "Import a backup or a save", not playing),
                          name="panel", space=14))
        box.addStretch(1)

    def keep_saves(self, game):
        """The automatic backup. A problem with it must not stop anyone from playing."""
        if game.keep_saves:
            try:
                saves.keep(game)
            except OSError as error:
                self.say(game.id, f"The saves could not be backed up: {error}", True)

    def keep_saves_changed(self, _, value):
        self.game.keep_saves = bool(value)
        self.game.save()

    def saves_free(self) -> bool:
        """Whether the saves can be changed now."""
        if self.game.id in self.running:
            self.load_saves("The game is running. Close it first.", True)
            return False
        return self.free_program(self.game)

    def change_saves(self, action, done):
        """Runs something that changes saves or backups, and says how it went."""
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            result = action()
            note, failed = done(result) if callable(done) else done, False
        except (GameFileError, OSError, ValueError, RuntimeError, zipfile.BadZipFile, zlib.error, shutil.Error) as error:
            note, failed = f"That did not work, and your saves are as they were. {error}", True
        finally:
            QApplication.restoreOverrideCursor()
        self.load_saves(note, failed)

    def sure(self, title, text, yes) -> bool:
        box = QMessageBox(QMessageBox.Question, title, text, parent=self)
        agreed = box.addButton(yes, QMessageBox.AcceptRole)
        box.setDefaultButton(box.addButton("Cancel", QMessageBox.RejectRole))
        box.exec()
        return box.clickedButton() is agreed

    def back_up_saves(self):
        name, ok = QInputDialog.getText(self, "Back up now", "Name of the backup (you can leave it empty)")
        if ok:
            self.change_saves(lambda: saves.back_up(self.game, "hand", name.strip()[:80]), "Backed up.")

    def restore_backup(self, backup):
        if self.saves_free() and self.sure("Restore", f"Go back to \"{backup.name}\" from {saves.when_text(backup.made)}?\n\nIt replaces everything "
                                           "this game has saved. What is there now gets a backup first.", "Restore"):
            self.change_saves(lambda: saves.restore(self.game, backup), f"Restored {backup.name}, {saves.when_text(backup.made)}.")

    def delete_save(self, save):
        if self.saves_free() and self.sure("Delete", f"Delete \"{save.name}\" from {self.game.name}?\n\nIt stays in a backup, so you can "
                                           "get it back.", "Delete"):
            self.change_saves(lambda: saves.delete(self.game, save), f"Deleted {save.name}. It is still in the newest backup that has it.")

    def delete_backup(self, backup):
        if self.sure("Delete backup", f"Delete the backup \"{backup.name}\" from {saves.when_text(backup.made)}? It cannot be brought back.", "Delete"):
            self.change_saves(lambda: saves.remove_backup(backup), "Deleted the backup.")

    def export_backup(self, backup):
        path = QFileDialog.getSaveFileName(self, "Save a copy", f"{backup.path.stem} {self.game.id}.zip", "Backups (*.zip)")[0]
        if path:
            self.change_saves(lambda: saves.export(backup, Path(path)), f"Saved a copy as {Path(path).name}.")

    def bring_saves(self, path):
        if not path:
            return
        if not self.game:
            QMessageBox.information(self, "Open the game first", "Saves belong to a game. Open the game in your library, then add them.")
            return
        self.open_tab("Saves")
        if not self.saves_free():
            return
        path, game = Path(path), self.game
        if path.is_file() and zipfile.is_zipfile(path):
            self.change_saves(lambda: saves.add_backup(game, path), lambda b: f"Added {b.name}, {saves.when_text(b.made)}, to the backups. "
                              "Press Restore beside it to use it.")
            return
        try:
            found = saves.look(path)
        except (GameFileError, OSError) as error:
            self.load_saves(str(error), True)
            return
        fitting = [f for f in found if f.title_id == game.source.title_id]
        if not fitting:
            others = ", ".join(sorted({f.title_id for f in found}))
            self.load_saves(f"Those saves are for another game (title ID {others}). This game is {game.source.title_id}." if others else
                            "No saves were found there.", True)
            return
        names = ", ".join(f.name for f in fitting[:5]) + (f" and {len(fitting) - 5} more" if len(fitting) > 5 else "")
        if self.sure("Import saves", f"Add {names} to {game.name}?\n\nSaves with the same name are replaced. What is there now gets a backup first.", "Add"):
            self.change_saves(lambda: saves.bring(game, fitting, self.tools), lambda n: f"Added {n} save{'s' if n > 1 else ''}.")

    # -- cheats ------------------------------------------------------------------
    def load_cheats(self, problem=""):
        """The switches of the selected game: the launcher's own, those of its fixes, and community patches."""
        box, game = self.cheats_box, self.game
        empty(box)
        items, file = cheats.switches(game), community.file_for(game)
        starting = [p for p in game.known.patches if not p.sites]
        busy = self.building == game.id
        playing = game.id in self.running

        def panel(title, text, *controls):
            box.addWidget(row(title, text, *controls, name="panel", space=14))
            box.addSpacing(10)
        if problem:
            panel("Community patches", problem)
        if game.known.cod and not cheats.in_house(game):
            panel("Xeno360's own cheats do not fit this version of the game", "The recompile did not find the player or the frame in its code. "
                  + ("Remove the title update to use them." if game.update else "It is another edition than the ones they were made with."))
        if game.needs_cheats and not busy:
            recompile = button("Recompile", self.start_build, "small_primary")
            recompile.setEnabled(not self.building and not playing)
            panel("Recompile once to add these", "You can go on playing without them until then.", recompile)
        elif playing and items:
            panel("Press F1 in the game", "Its Cheats page changes all of this while you play. What you change here now counts from the next start.")
        elif game.built_switches:
            panel("Switch these on here, or press F1 while you play", "Everything can be changed at any time. Cheats can break a scripted "
                  "scene, so make a backup on the Saves tab first.", button("Turn everything off", self.clear_cheats, "small"))
        group = ""
        values = game.switch_values() if items else {}
        levels = [item for item in items if item.group == cheats.LEVELS]
        if levels:                             # buttons for the game itself, so one line is enough here
            items = tuple(item for item in items if item not in levels)
        for item in items:
            if item.group != group:
                group = item.group
                self._cheat_heading(group)
            box.addWidget(self._cheat_row(game, item, values))
        if levels:
            self._cheat_heading(cheats.LEVELS)
            box.addWidget(row(f"{len(levels)} missions and maps", "Press F1 while you play, open Cheats, and choose one. It leaves the "
                              "level you are in.", label("In the F1 menu", "help")))
        if starting:
            if group != "This game":
                self._cheat_heading("This game")
            for patch in starting:
                line = OptionRow(Option(patch.id, "", patch.label, f"{patch.help} Counts from the next start.", (), kind="toggle"),
                                 lambda key, value, g=game: self.extra_changed(g, key, value))
                line.show_value(game.patch_on(patch))
                box.addWidget(line)
        box.addSpacing(18)
        stored = bool(community.patches(game))
        fetch = button("Look for new ones" if stored else "Get them" if file else "Look in the database", self.fetch_patches,
                       "small_primary" if file and not stored else "small")
        fetch.setEnabled(not self.fetching and not busy and bool(game.source.media_id.strip("0")))
        own = button("Add a file", self.add_patches, "small", "A .patch.toml file made for the Xenia emulator")
        controls = [button("Remove", self.drop_patches, "small", "Remove the community patches")] if stored else []
        for control in (*controls, own):
            control.setEnabled(not busy and not self.fetching)
        panel("Community patches" if stored else "There are community patches for this game" if file else "Community patches from the internet",
              "Cheats, frame rate and picture changes that players of the Xenia emulator made. Xeno360 downloads them from "
              "github.com/xenia-canary/game-patches, the emulator's own collection. They are plain text, and only the ones that "
              "fit this exact version of the game are used. They were not tested with recompiled games.", *controls, own, fetch)
        box.addStretch(1)

    def _cheat_heading(self, text):
        title = label(text, "heading")
        title.setContentsMargins(0, 12, 0, 2)
        self.cheats_box.addWidget(title)

    def _cheat_row(self, game, item, values):
        if item.id in game.left_out:
            line = row(item.label, f"Does not work here: {game.left_out[item.id]}.")
            line.title.setObjectName("muted")
            return line
        if item.kind == "button":
            return row(item.label, item.help, label("In the F1 menu", "help"))
        if item.kind == "slider":
            line = OptionRow(Option(item.id, "", item.label, item.help, (), kind="slider", span=item.span),
                             lambda key, value: game.set_switch(key, value), item.unit, 0 if item.span[2] >= 1 else 2)
        else:
            line = OptionRow(Option(item.id, "", item.label, item.help, (), kind="toggle"), lambda key, value: game.set_switch(key, value))
        line.show_value(values.get(item.id, item.normal))
        return line

    def clear_cheats(self):
        self.game.clear_switches()
        self.load_cheats()

    def fetch_patches(self):
        game, self.fetching = self.game, True
        self.load_cheats()

        def work():
            try:
                community.fetch(game)
                self.events.patches.emit(game.id, "")
            except Exception as error:
                self.events.patches.emit(game.id, str(error))
        threading.Thread(target=work, daemon=True).start()

    def add_patches(self):
        path = QFileDialog.getOpenFileName(self, "Choose a patch file", "", "Xenia patch files (*.toml);;All files (*)")[0]
        if not path:
            return
        try:
            community.add(self.game, Path(path))
        except (OSError, ValueError) as error:
            self.load_cheats(f"{Path(path).name} was not added. {error}")
            return
        self.load_cheats()

    def on_patches(self, game_id, problem):
        self.fetching = False
        if self.game and self.game.id == game_id:
            self.load_cheats(problem)

    def drop_patches(self):
        community.stored(self.game).unlink(missing_ok=True)
        self.load_cheats()

    @staticmethod
    def extra_changed(game, key, value):
        game.options[key] = value
        game.save()

    def show_preset(self):
        current = self.settings.preset()
        for name, choice in self.preset_buttons.items():
            choice.setChecked(name == current)
        self.preset_help.setText({
            "Low": "The console's resolution with less detail, for slow graphics cards.", "Original": "As on the console, in 720p.",
            "High": "1440p with sharper textures and smooth edges.", "Ultra": "4K with the best of everything. Needs a strong graphics card.",
        }.get(current, "Choose one for a quick start, or set everything below yourself."))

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
        self.load_cheats()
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

    def refresh_cards(self):
        if self.pages.currentIndex() == LIBRARY:
            self.show_cards()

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
        self.refresh_cards()
        if self.game and self.game.id == game_id:
            self.load_settings()               # a recompile can find that the mouse can aim directly
            self.load_cheats()
            self.load_content()
        if result == "ok" and self.auto_preload.isChecked() and (game := self.find(game_id)):
            self.preload(game)

    # -- playing ----------------------------------------------------------------------
    def play(self):
        game = self.game
        if game.id in self.touring:
            self.say(game.id, "Stopping the preload, then the game starts.")
            self.stop_preload(game, then_play=True)
            return
        if not game.find_files():
            self.say(game.id, f"The game files are no longer at {game.source.root}. Reconnect the drive, or use More > Game files have moved.", True)
            return
        if not self.free_program(game):
            return
        self.keep_saves(game)                  # in case the launcher was closed while the game ran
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
        if not game.picture.exists():          # the game brings its picture when it starts
            QTimer.singleShot(20000, lambda: self.show_cover(game))
        started = time.monotonic()

        def wait():
            code = process.wait()
            self.events.exited.emit(game.id, code, time.monotonic() - started)
        threading.Thread(target=wait, daemon=True).start()
        self.refresh_game()
        self.load_content()
        self.load_saves()
        self.load_cheats()
        self.show_shaders()

    def on_exited(self, game_id, code, seconds):
        self.running.pop(game_id, None)
        game = self.find(game_id)
        if not game:
            return
        if game_id in self.touring:
            self.preload_ended(game, code)
            return
        game.played += seconds
        self.keep_saves(game)
        self.show_cover(game)                  # the first start brings the game's picture
        game.save()
        reason = game.learn_from_crash() if code else ""
        mending = game.learned and bool(reason) and self.game is game and not self.building and self.tools_ready
        reason = reason or (game.crash_reason() if code or seconds < 180 else "")
        if self.game is game:
            self.load_content()
            self.load_saves()
            self.load_settings()               # the in-game menus and the lines above can change them
            self.load_cheats()
        if code or reason:                     # the runtime reports 0 when a game closes itself
            self.logs[game_id] = game.log_tail(200).splitlines()
            if self.game is game:
                self.log_view.setPlainText("\n".join(self.logs[game_id]))
                self.log_view.moveCursor(self.log_view.textCursor().MoveOperation.End)
                self.open_tab("Log")
            if mending:                        # only a few files change, so this is much quicker than the first time
                self.start_build()
                self.say(game_id, "The game reached code that the recompiler had missed. The launcher is adding it now. "
                                  "Press Play again when it is done. Some games need this several times.")
                return
            self.say(game_id, reason or f"The game stopped with an error (code {code}) after "
                              f"{seconds:.0f} seconds. The end of its log is below.", True)
        else:
            self.say(game_id, "")
        self.refresh_cards()

    # -- setup -------------------------------------------------------------------------
    def show_setup(self):
        self.setup_nav.setChecked(True)
        self.pages.setCurrentIndex(SETUP)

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
        self.setup_nav.show_note("" if self.tools_ready else AMBER)
        self.setup_nav.setAccessibleName("Setup" if self.tools_ready else "Setup, needs attention")
        if not self.tools_ready and not self.library.games and not self.setup_shown:
            self.show_setup()                      # a new PC needs this first
        self.setup_shown = True
        self.refresh_game()
        self.look_for_pictures()

    def install_missing(self):
        """The SDK is installed here. Anything else goes to the system installer in its own window."""
        if self.installing or self.only_sdk_missing:
            self.install_sdk()
            return
        root = Path(__file__).resolve().parent.parent
        command = installer_command(root)
        if not command:
            self.setup_note.setText("Xeno360 can install these only on Windows.")
            return
        if not self.confirm_install():
            return
        self.install_button.setEnabled(False)
        self.recheck_button.setEnabled(False)
        self.setup_note.setText("Starting")
        self.setup_bar.setRange(0, 0)
        self.setup_bar.show()

        def work():
            try:
                self.events.installed.emit(self.run_windows_installer(command, root))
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
        for game_id in self.touring:           # nobody could see or end them any more
            self.running[game_id].terminate()
        self.cancel_install.set()
        self.closing.set()
        event.accept()


class Preload:
    """A game that runs out of sight to collect its shaders, and when it has done enough."""
    LONGEST, QUIET, LEAST = 600.0, 150.0, 240.0          # seconds, for games that only have their buttons pressed

    def __init__(self, before: int, levels: bool):
        self.before, self.levels = before, levels        # the shaders that were there. Whether the game goes through its levels
        self.began = self.moved = time.monotonic()
        self.last = None
        self.done = self.stopped = self.then_play = False

    def over(self, found: int, state, now: float) -> bool:
        if (found, state) != self.last:
            self.last, self.moved = (found, state), now
        if self.levels:                                  # the program says when it is done. A level may take 110 seconds to load
            return bool(state) and state[3] in ("done", "failed") or now - self.moved > 300
        return now - self.began > self.LONGEST or now - self.began > self.LEAST and now - self.moved > self.QUIET


def time_text(seconds: float) -> str:
    minutes = int(seconds // 60)
    if minutes < 60:
        return f"{minutes} minute{'s' if minutes != 1 else ''}"
    return f"{minutes // 60} hour{'s' if minutes >= 120 else ''}" + (f" {minutes % 60} min" if minutes % 60 else "")


def make_app() -> QApplication:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Xeno360")
    app.setWindowIcon(QIcon(str(Path(__file__).parent / "icon.png")))
    app.setStyle("Fusion")
    app.setStyleSheet(sheet())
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
