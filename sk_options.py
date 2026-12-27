"""Local settings. Wi-Fi and Bluetooth actions take effect immediately."""

from pathlib import Path

from PySide6.QtCore import QElapsedTimer, QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QKeySequence
from sk_brand import APP_NAME
from sk_config import BASE, DEFAULT_QUEUE_LIMIT, MAX_QUEUE_LIMIT
from sk_import_ui import AlbumImport
from sk_themes import FlipbookPreview, PAGE_THEMES, THEMES, preview
from sk_sound import SoundPanel
from sk_update_ui import UpdatePanel
from sk_wifi import WifiPanel
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout,
    QGridLayout, QHeaderView, QLabel, QListWidget, QPushButton, QScrollArea, QSizePolicy,
    QTabWidget, QTableWidget,
    QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
)


_STYLE = """
QDialog#options { background: #141920; }
QWidget { color: #ecf1f6; font-size: 15px; }
QLabel[muted="true"] { color: #afbecd; font-size: 14px; }
QLabel[heading="true"] { font-size: 18px; font-weight: bold; }
QTabWidget::pane { border: 1px solid #354354; background: #1c232d; border-radius: 6px; }
QTabBar::tab { background: #141920; color: #a7b6c4; padding: 9px 18px;
                border-bottom: 3px solid transparent; }
QTabBar::tab:selected { color: #ffe2a2; border-bottom-color: #efb754; }
QPushButton, QComboBox { background: #2b3745; border: 1px solid #435367;
                         border-radius: 5px; padding: 7px 14px; min-width: 64px; }
QPushButton:hover, QComboBox:hover { background: #38485b; }
QPushButton:pressed { background: #1b2531; }
QPushButton:disabled { color: #8793a1; background: #232c37; border-color: #344151; }
QPushButton#save { color: #221909; background: #efb754; border-color: #efb754;
                    font-weight: bold; }
QPushButton#save:hover { background: #ffce75; }
QListWidget, QTableWidget, QComboBox QAbstractItemView {
    background: #121820; alternate-background-color: #18212b; border: 1px solid #384658;
    border-radius: 5px; selection-background-color: #384f6a; selection-color: white; }
QListWidget::item, QTableWidget::item { padding: 5px 8px; }
QHeaderView::section { background: #273443; color: #c4cfdb; padding: 6px;
                        font-weight: bold; border: none; }
QCheckBox { spacing: 10px; padding: 4px; border: 1px solid transparent; }
QCheckBox::indicator { width: 18px; height: 18px; }
QPushButton:focus, QComboBox:focus, QCheckBox:focus, QListWidget:focus,
QTableWidget:focus { border: 1px solid #efb754; }
QPushButton#save:focus { border-color: white; }
QToolButton#theme { background: #10161e; color: #e4ecf5; font-weight: bold;
                    padding: 3px; border-radius: 6px; border: 2px solid #435367; }
QToolButton#theme:hover { background: #2b3745; border-color: #91a6ba; }
QToolButton#theme:checked { color: #ffce75; background: #393022; border-color: #efb754; }
QToolButton#theme:focus { border-color: #fff3dc; }
"""

_COMPACT = """
QWidget { font-size: 13px; }
QLabel[muted="true"] { font-size: 13px; }
QLabel[heading="true"] { font-size: 15px; }
QPushButton, QComboBox { min-width: 46px; padding: 5px 7px; }
QCheckBox { padding: 2px; }
QTabBar::tab { padding: 6px 8px; }
QScrollArea { border: none; background: transparent; }
"""


def _label(text, heading=False):
    label = QLabel(text)
    label.setProperty("heading" if heading else "muted", True)
    label.setWordWrap(True)
    return label


def _button(text, callback):
    button = QPushButton(text)
    button.setAutoDefault(False)
    button.clicked.connect(callback)
    return button


def _key_name(key):
    return QKeySequence(int(key)).toString() or f"Key {int(key)}"


class Options(QDialog):
    albums_added = Signal(str)
    theme_previewed = Signal(str)
    page_turned = Signal()
    stop_page_sound = Signal()

    def __init__(self, config: dict, bindings: dict[str, int], parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"{APP_NAME} • Options")
        self.setObjectName("options")
        area = self.screen().availableGeometry().size() - QSize(28, 54)
        self.compact = area.width() < 712 or area.height() < 600
        self.setStyleSheet(_STYLE + (_COMPACT if self.compact else ""))
        self.resize(QSize(824, 696).boundedTo(area))
        self.setup_requested = False
        self.restart_requested = False
        self.config = dict(config)
        self.defaults = {name: int(code) for name, code in bindings.items()}
        self.keys = self.defaults.copy()
        self.checks = {}
        self.capturing = False
        overrides = config.get("bindings") or {}
        for action in self.keys:
            code = overrides.get(action)
            if isinstance(code, int) and 0 < code < Qt.Key.Key_unknown and not self._reserved(code):
                self.keys[action] = code
        # A previous config can conflict with newly introduced default shortcuts.
        conflict = len(set(self.keys.values())) != len(self.keys)
        if conflict:
            self.keys = self.defaults.copy()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 12, 18, 16)
        layout.setSpacing(14)
        if self.compact:
            layout.setContentsMargins(7, 5, 7, 7)
            layout.setSpacing(6)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        self._music()
        self._playback()
        self._themes()
        self._controls()
        sound = self._page("Sound")
        self.sound_tab = self.tabs.count()-1
        self.sound = SoundPanel(config, compact=self.compact, silent=getattr(parent, 'silent', False))
        sound.addWidget(self.sound)
        wifi = self._page("Wi-Fi")
        self.wifi = WifiPanel()
        wifi.addWidget(self.wifi)
        self.updates = UpdatePanel()
        self._page("Updates").addWidget(self.updates)
        self.updates.restart_requested.connect(self.restart_player)
        self.updates.applying.connect(self._lock_for_update)
        self.sound.committing.connect(self.updates.setDisabled)
        self.tabs.currentChanged.connect(self._stop_capture)
        if conflict:
            self.tabs.setCurrentIndex(self.keys_tab)
            self.notice.setText("Saved keys overlapped. Default keys are shown for review.")
        footer = QHBoxLayout()
        self.setup_button = _button("Setup wizard…", self.open_setup)
        footer.addWidget(self.setup_button)
        footer.addStretch()
        cancel = _button("Cancel", self.reject)
        footer.addWidget(cancel)
        save = _button("Save", self.accept)
        save.setObjectName("save")
        for button in (save, self.setup_button):
            self.sound.committing.connect(button.setDisabled)
        for button in (save, self.setup_button, cancel):
            self.updates.applying.connect(button.setDisabled)
        footer.addWidget(save)
        layout.addLayout(footer)
        for b in self.findChildren(QPushButton) + list(self.theme_buttons.values()):
            b.installEventFilter(self)

    def open_setup(self):
        self.setup_requested = True
        self.accept()

    def restart_player(self):
        self.restart_requested = True
        self.accept()

    def _lock_for_update(self, busy):
        # Keep scanning, imports and sound changes separate from installation.
        for i in range(self.tabs.count()):
            if i != self.tabs.currentIndex():
                self.tabs.setTabEnabled(i, not busy)

    def reject(self):
        if not self.updates.installing:
            super().reject()

    def _page(self, title):
        page = QWidget()
        if self.compact:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(page)
            page.setAutoFillBackground(False)
            self.tabs.addTab(scroll, title)
        else:
            self.tabs.addTab(page, title)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        if self.compact:
            layout.setContentsMargins(8, 6, 8, 6)
            layout.setSpacing(4)
        return layout

    def _check(self, layout, key, label, default=False):
        box = QCheckBox(label)
        box.setChecked(bool(self.config.get(key, default)))
        self.checks[key] = box
        layout.addWidget(box)

    def _music(self):
        page = self._page("Music")
        row = QHBoxLayout()
        row.addWidget(_label("Import from a USB drive", True))
        self.scan_button = _button("Scan for albums", self.scan_albums)
        self.scan_button.setObjectName("scanAlbums")
        row.addWidget(self.scan_button)
        page.addLayout(row)
        self.import_note = _label("Review covers and choose albums to copy. Originals stay on the drive.")
        page.addWidget(self.import_note)
        header = QHBoxLayout()
        header.addWidget(_label("Music folders", True))
        header.addStretch()
        header.addWidget(_button("Add folder…", self._add))
        remove = _button("Remove", self._remove)
        header.addWidget(remove)
        page.addLayout(header)
        self.folders = QListWidget()
        self.folders.setAccessibleName("Music folders")
        self.folders.setAlternatingRowColors(True)
        self.folders.addItems([str(path) for path in self.config.get("roots", [])])
        remove.setEnabled(False)
        self.folders.currentRowChanged.connect(lambda row: remove.setEnabled(row >= 0))
        if self.folders.count():
            self.folders.setCurrentRow(0)
        page.addWidget(self.folders, 1)
        page.addWidget(_label("Includes subfolders. Removing a folder here leaves the files intact."))
        self._check(page, "tags", "Read artist, album and track names from music tags (ID3)")
        self._check(page, "usb", "Also play directly from mounted USB drives (no copying)", False)
        self._check(page, "demo", "Show demo albums when no music is found", True)

    def scan_albums(self):
        dialog = AlbumImport(BASE / 'Music', self, libraries=self.config.get('roots', ()))
        dialog.imported.connect(self._imported)
        dialog.exec()
        dialog.deleteLater()

    def _imported(self, path):
        # Copying is a confirmed action, independent of other uncommitted settings.
        if not self.folders.findItems(path, Qt.MatchFlag.MatchExactly):
            self.folders.addItem(path)
        self.import_note.setText("Albums saved on the jukebox. Closing settings will keep them.")
        self.albums_added.emit(path)

    def _add(self):
        folder = QFileDialog.getExistingDirectory(self, "Add music folder", str(Path.home()))
        if folder:
            found = self.folders.findItems(folder, Qt.MatchFlag.MatchExactly | Qt.MatchFlag.MatchCaseSensitive)
            if found:
                self.folders.setCurrentItem(found[0])
            else:
                self.folders.addItem(folder)
                self.folders.setCurrentRow(self.folders.count() - 1)

    def _remove(self):
        self.folders.takeItem(self.folders.currentRow())

    def _playback(self):
        page = self._page("Player")
        page.addWidget(_label("Browsing", True))
        row = QHBoxLayout()
        row.addWidget(QLabel("Albums per page"))
        self.step = QComboBox()
        self.step.setAccessibleName("Albums per page")
        for count in (2, 4):
            self.step.addItem(str(count), count)
        self.step.setCurrentIndex(0 if self.config.get("page_size") == 2 else 1)
        row.addWidget(self.step)
        self.pub_size = QLabel("4  ·  Original Pub")
        row.addWidget(self.pub_size)
        row.addStretch()
        row.addWidget(_button("Choose theme…", lambda: self.tabs.setCurrentIndex(self.themes_tab)))
        page.addLayout(row)
        self._check(page, "fullscreen", "Use full screen", True)
        page.addSpacing(8)
        page.addWidget(_label("Selections and queue", True))
        queue_row = QHBoxLayout()
        queue_row.addWidget(QLabel("Maximum songs waiting"))
        self.queue_limit = QComboBox()
        self.queue_limit.setAccessibleName("Maximum songs waiting")
        for count in range(1, MAX_QUEUE_LIMIT + 1):
            self.queue_limit.addItem(str(count), count)
        self.queue_limit.setCurrentIndex(self.config.get("queue_limit", DEFAULT_QUEUE_LIMIT) - 1)
        queue_row.addWidget(self.queue_limit)
        queue_row.addStretch()
        page.addLayout(queue_row)
        page.addWidget(_label("The playing song doesn’t count. Lowering the limit keeps existing requests."))
        self._check(page, "auto", "Queue a complete number without pressing Enter")
        self._check(page, "duplicates", "Allow the same song in the queue more than once")
        page.addStretch()

    def _themes(self):
        page = self._page("Themes")
        self.themes_tab = self.tabs.count()-1
        page.setSpacing(6)
        heading = QHBoxLayout()
        heading.addWidget(_label("Choose a theme", True))
        self.theme_hint = QLabel()
        self.theme_hint.setProperty("muted", True)
        heading.addStretch()
        heading.addWidget(self.theme_hint)
        page.addLayout(heading)
        choices = QGridLayout()
        choices.setSpacing(6 if self.compact else 12)
        # Three smaller stills on the left, two rows of animated previews on the right.
        for row in range(6):
            choices.setRowStretch(row, 1)
        for column, stretch in enumerate((2, 3, 3)):
            choices.setColumnStretch(column, stretch)
        self.theme_group = QButtonGroup(self)
        self.theme_buttons = {}
        self.theme_icons = {}
        self.theme_timer = QTimer(self)
        self.theme_timer.setInterval(33)
        self.theme_timer.timeout.connect(self._animate_preview)
        self.theme_clock = QElapsedTimer()
        self.flip_preview = None
        self.saved_theme = self.config.get("theme", "classic")
        for index, (key, name) in enumerate(THEMES.items()):
            button = QToolButton()
            button.setObjectName("theme")
            button.setAccessibleName(name)
            button.setCheckable(True)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
            button.setMinimumSize(114, 69 if self.compact else 106)
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            button.clicked.connect(lambda _, k=key: self._choose_theme(k))
            self.theme_group.addButton(button)
            self.theme_buttons[key] = button
            if index < 3:
                choices.addWidget(button, index * 2, 0, 2, 1)
            else:
                row, column = divmod(index - 3, 2)
                choices.addWidget(button, row * 3, column + 1, 3, 1)
        page.addLayout(choices, 1)
        self._check(page, "page_sound", "Page-turn sound for Flipbook and Original Pub", True)
        self.checks["page_sound"].setEnabled((BASE / "page-turn.wav").is_file())
        self.checks["page_sound"].toggled.connect(self._sound_changed)
        self._choose_theme(self.saved_theme, initial=True)
        self.tabs.currentChanged.connect(self._show_themes)
        self.finished.connect(self._stop_preview)

    def _show_themes(self, index):
        if index != self.themes_tab:
            self._stop_preview()
            return
        for key, button in self.theme_buttons.items():
            if key not in self.theme_icons:
                self.theme_icons[key] = QIcon(preview(key, QSize(640, 400)))
                button.setIcon(self.theme_icons[key])

    def _stop_preview(self):
        self.theme_timer.stop()
        self.stop_page_sound.emit()
        if self.flip_preview is not None and self.flip_preview.theme in self.theme_icons:
            key = self.flip_preview.theme
            self.theme_buttons[key].setIcon(self.theme_icons[key])

    def _animate_preview(self):
        elapsed = self.theme_clock.elapsed() / 1000
        if elapsed >= 2. or not self.isVisible():
            self._stop_preview()
        else:
            if elapsed >= 1.15 and not self.preview_returning:
                self.preview_returning = True
                self._preview_sound()
            self.theme_buttons[self.flip_preview.theme].setIcon(QIcon(self.flip_preview.frame(elapsed)))

    def _preview_sound(self):
        if self.flip_preview.theme in ('flipbook', 'pub') and self.checks["page_sound"].isChecked():
            self.page_turned.emit()

    def _sound_changed(self, enabled):
        if not enabled:
            self.stop_page_sound.emit()

    def _choose_theme(self, key, initial=False):
        self._stop_preview()
        self.theme_buttons[key].setChecked(True)
        for name, button in self.theme_buttons.items():
            button.setText(("✓  " if key == name else "") + THEMES[name])
        self.theme_hint.setText(f"{THEMES[key]} selected" if key == self.saved_theme
                                else f"Previewing {THEMES[key]}  ·  Save to keep it")
        self.config["theme"] = key
        # Keep the previous page size for the other themes, including unsaved edits.
        self.step.setVisible(key != 'pub')
        self.pub_size.setVisible(key == 'pub')
        if initial:
            return
        self.theme_previewed.emit(key)
        if key in PAGE_THEMES:
            if self.flip_preview is None or self.flip_preview.theme != key:
                self.flip_preview = FlipbookPreview(key)
            if self.flip_preview.ready:
                self.preview_returning = False
                self.theme_clock.start()
                self.theme_timer.start()
                self._preview_sound()

    def _controls(self):
        page = self._page("Keys")
        self.keys_tab = self.tabs.count()-1
        page.addWidget(_label("Choose an action and press Enter to change its key."))
        self.table = QTableWidget(len(self.keys), 2)
        self.table.setAccessibleName("Key assignments")
        self.table.setHorizontalHeaderLabels(["Action", "Key"])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(32)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(1, 142)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setTabKeyNavigation(False)
        self.table.installEventFilter(self)
        self.table.cellDoubleClicked.connect(self._start_capture)
        self.table.currentCellChanged.connect(self._stop_capture)
        page.addWidget(self.table, 1)
        self.notice = _label("Numbers are reserved for album and track selection.")
        self.notice.setMinimumHeight(36)
        page.addWidget(self.notice)
        row = QHBoxLayout()
        self.change = _button("Change key", self._toggle_capture)
        self.change.setEnabled(bool(self.keys))
        row.addWidget(self.change)
        row.addStretch()
        row.addWidget(_button("Reset all keys", self._reset))
        page.addLayout(row)
        for i, (name, code) in enumerate(self.keys.items()):
            self.table.setItem(i, 0, QTableWidgetItem(name))
            self.table.setItem(i, 1, QTableWidgetItem(_key_name(code)))
        if self.keys:
            self.table.setCurrentCell(0, 0)

    @staticmethod
    def _reserved(code):
        return Qt.Key.Key_0 <= code <= Qt.Key.Key_9 or code == Qt.Key.Key_F12

    def _toggle_capture(self):
        if self.capturing:
            self._stop_capture()
        else:
            self._start_capture()

    def _start_capture(self):
        if self.table.currentRow() < 0:
            return
        self.table.setFocus()
        self.capturing = True
        self.change.setText("Cancel change")
        self.notice.setText("Press the new key. Use Cancel change to keep the current key.")

    def _stop_capture(self):
        self.capturing = False
        self.change.setText("Change key")
        self.notice.setText("Numbers are reserved for album and track selection.")

    def _reset(self):
        self._stop_capture()
        self.keys = self.defaults.copy()
        for i, code in enumerate(self.keys.values()):
            self.table.item(i, 1).setText(_key_name(code))
        self.notice.setText("Default keys restored. Choose Save to keep them.")

    def eventFilter(self, obj, event):
        if isinstance(obj, QToolButton) and event.type() == QEvent.Type.Resize:
            bounds = event.size() - QSize(20, 42)
            obj.setIconSize(QSize(640, 400).scaled(bounds, Qt.AspectRatioMode.KeepAspectRatio))
        if (isinstance(obj, (QPushButton, QToolButton)) and event.type() == QEvent.Type.KeyPress
                and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)):
            if not event.isAutoRepeat():
                obj.click()
            return True
        if obj is self.table and event.type() == QEvent.Type.KeyPress:
            code = event.key()
            if self.capturing:
                mods = Qt.KeyboardModifier
                if event.modifiers() & (mods.ControlModifier | mods.AltModifier | mods.MetaModifier):
                    self.notice.setText("Use one key without Ctrl, Alt or Meta.")
                elif not event.isAutoRepeat():
                    self._assign(code)
                return True
            if code in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if not event.isAutoRepeat():
                    self._start_capture()
                return True
        return super().eventFilter(obj, event)

    def _assign(self, code):
        if code in (Qt.Key.Key_Control, Qt.Key.Key_Shift, Qt.Key.Key_Alt, Qt.Key.Key_Meta,
                    Qt.Key.Key_AltGr, Qt.Key.Key_unknown):
            return
        if self._reserved(code):
            self.notice.setText("Digits and F12 are reserved. Press another key.")
            return
        row = self.table.currentRow()
        name = self.table.item(row, 0).text()
        for other, assigned in self.keys.items():
            if assigned == code and other != name:
                self.notice.setText(f"{_key_name(code)} is used by {other}. Press another key.")
                return
        self.keys[name] = code
        self.table.item(row, 1).setText(_key_name(code))
        self._stop_capture()
        self.notice.setText(f"{name} now uses {_key_name(code)}.")

    def accept(self):
        if self.updates.installing:
            return
        self.sound.save(self.config)
        self.config.update({key: box.isChecked() for key, box in self.checks.items()})
        self.config["roots"] = [self.folders.item(i).text() for i in range(self.folders.count())]
        self.config["page_size"] = self.step.currentData()
        self.config["queue_limit"] = self.queue_limit.currentData()
        self.config["bindings"] = {name: code for name, code in self.keys.items()
                                   if self.defaults[name] != code}
        super().accept()
