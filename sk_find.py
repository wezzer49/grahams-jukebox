"""Keyboard and mouse search for the current album catalogue."""

from PySide6.QtCore import QAbstractTableModel, QEvent, QModelIndex, Qt
from sk_brand import APP_NAME
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QDialog, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QPushButton, QTableView, QVBoxLayout,
)


_STYLE = """
QDialog#find { background: #141920; }
QWidget { color: #ecf1f6; font-size: 15px; }
QLabel#heading { font-size: 19px; font-weight: bold; }
QLabel#status { color: #afbecd; font-size: 14px; }
QLineEdit, QTableView { background: #121820; alternate-background-color: #1c232d;
    selection-background-color: #384f6a; selection-color: white;
    border: 1px solid #384658; border-radius: 5px; }
QLineEdit { padding: 8px; font-size: 17px; }
QTableView::item { padding: 4px 8px; }
QHeaderView::section { background: #273443; color: #c4cfdb; padding: 7px;
                       font-weight: bold; border: none; }
QPushButton { background: #2b3745; border: 1px solid #435367;
              border-radius: 5px; padding: 7px 14px; min-width: 76px; }
QPushButton:hover { background: #38485b; }
QPushButton#choose:enabled { color: #221909; background: #efb754; font-weight: bold; }
QPushButton#choose:enabled:hover { background: #ffce75; }
QPushButton:disabled { color: #8793a1; }
QPushButton:focus, QLineEdit:focus, QTableView:focus { border-color: #efb754; }
QPushButton#choose:focus { border-color: white; }
"""


class _Results(QAbstractTableModel):
    """Keep row coordinates only. Qt fetches the text for visible rows."""

    def __init__(self, albums, jump, parent):
        super().__init__(parent)
        self.albums = albums
        self.jump = jump
        self.rows = []
        self.headers = ("Artist", "Album") if jump else ("Type", "Artist", "Album or track")
        self.indexed = [
            (album.artist.casefold(), album.title.casefold(),
             () if jump else tuple(track.title.casefold() for track in album.tracks))
            for album in albums
        ]

    def search(self, query):
        query = query.strip().casefold()
        albums, tracks = [], []
        words = query.split()
        for i, (artist, title, songs) in enumerate(self.indexed):
            if self.jump or not query:
                if artist.startswith(query):
                    albums.append((i, None))
                continue
            missing = [word for word in words if word not in artist and word not in title]
            if not missing:
                albums.append((i, None))
                # Expose an album's songs for direct selection, too.
                tracks.extend((i, j) for j in range(len(songs)))
            elif len(missing) == 1:
                tracks.extend((i, j) for j, song in enumerate(songs) if missing[0] in song)
            else:
                tracks.extend((i, j) for j, song in enumerate(songs)
                              if all(word in song for word in missing))
        self.beginResetModel()
        self.rows = albums + tracks
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.headers)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.headers[section]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or role not in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return None
        i, j = self.rows[index.row()]
        album = self.albums[i]
        if role == Qt.ItemDataRole.ToolTipRole:
            parts = [album.artist, album.title]
            if j is not None:
                parts.append(album.tracks[j].title)
            return " • ".join(parts)
        if self.jump:
            return (album.artist, album.title)[index.column()]
        if j is None:
            return ("Album", album.artist, album.title)[index.column()]
        return ("Track", album.artist, f"{album.tracks[j].title}  ·  {album.title}")[index.column()]


class Find(QDialog):
    def __init__(self, albums, parent=None, jump=False):
        super().__init__(parent)
        self.selection = None
        title = "Jump to artist" if jump else "Find music"
        self.setWindowTitle(f"{APP_NAME} • {title}")
        self.setObjectName("find")
        self.setStyleSheet(_STYLE)
        self.resize(690, 500)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)
        heading = QLabel(title)
        heading.setObjectName("heading")
        layout.addWidget(heading)
        self.query = QLineEdit()
        self.query.setAccessibleName(title)
        self.query.setPlaceholderText("First letters of an artist’s name" if jump
                                      else "Search for an artist, album or track")
        self.query.setClearButtonEnabled(True)
        layout.addWidget(self.query)

        self.table = QTableView()
        self.table.setAccessibleName("Matches")
        self.results = _Results(albums, jump, self)
        self.table.setModel(self.results)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setTabKeyNavigation(False)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(34)
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(len(self.results.headers) - 1, QHeaderView.ResizeMode.Stretch)
        if not jump:
            self.table.setColumnWidth(0, 84)
        self.table.setColumnWidth(0 if jump else 1, 210)
        layout.addWidget(self.table, 1)

        footer = QHBoxLayout()
        self.status = QLabel()
        self.status.setObjectName("status")
        footer.addWidget(self.status, 1)
        cancel = QPushButton("Cancel")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        self.choose = QPushButton()
        self.choose.setObjectName("choose")
        self.choose.clicked.connect(self.accept)
        footer.addWidget(self.choose)
        layout.addLayout(footer)

        self.query.textChanged.connect(self._search)
        self.query.returnPressed.connect(self.accept)
        self.table.doubleClicked.connect(self.accept)
        self.table.selectionModel().currentRowChanged.connect(self._update_action)
        self.query.installEventFilter(self)
        self.table.installEventFilter(self)
        self._search("")
        self.query.setFocus()

    def _search(self, text):
        self.results.search(text)
        count = self.results.rowCount()
        if count:
            self.table.setCurrentIndex(self.results.index(0, 0))
            self.table.scrollToTop()
            self.status.setText(f"{count:,} {'match' if count == 1 else 'matches'}    ↑ ↓  Browse")
        else:
            self.status.setText("No matches" if self.results.albums else "No music in the library")
        self._update_action()

    def _update_action(self):
        index = self.table.currentIndex()
        self.choose.setEnabled(index.isValid())
        track = index.isValid() and self.results.rows[index.row()][1] is not None
        self.choose.setText("Add track" if track else "View album")

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if obj is self.query and key in (Qt.Key.Key_Up, Qt.Key.Key_Down,
                                             Qt.Key.Key_PageUp, Qt.Key.Key_PageDown):
                QApplication.sendEvent(self.table, event)
                return True
            if obj is self.table:
                if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    self.accept()
                    return True
                if key == Qt.Key.Key_Backspace or (event.text() and event.text().isprintable()):
                    self.query.setFocus()
                    QApplication.sendEvent(self.query, event)
                    return True
        return super().eventFilter(obj, event)

    def accept(self):
        index = self.table.currentIndex()
        if index.isValid():
            self.selection = self.results.rows[index.row()]
            super().accept()
