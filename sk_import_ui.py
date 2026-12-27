"""Manual album import. Scanning is read-only and copying needs explicit consent."""
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from time import monotonic

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QSize, QStorageInfo, Qt, QThread, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QProgressBar, QPushButton, QVBoxLayout)

from sk_import import discover, import_albums
from sk_eject import prepare, eject
from sk_import_art import Art


def mounted_media():
    roots = (Path('/run/media'), Path('/media'))
    return sorted(Path(v.rootPath()) for v in QStorageInfo.mountedVolumes()
                  if v.isValid() and v.isReady() and any(
                      root in Path(v.rootPath()).parents for root in roots))


def count(n, noun):
    return f'{n} {noun}' if n == 1 else f'{n} {noun}s'


def space(size):
    if size >= 1024**3:
        return f'{size / 1024**3:.2f} GB'
    return f'{max(0.1, size / 1024**2):.1f} MB'


@lru_cache(maxsize=5)
def record_cover(palette):
    """Draw an original record sleeve. The preview and the saved file use the same bytes."""
    colour, paper = (('#f36742', '#ffda8b'), ('#3ac8ad', '#fff0c1'), ('#b494fb', '#ffd5bc'),
                     ('#ef749a', '#ffd881'), ('#6fb9ff', '#cff8e8'))[palette]
    image = QImage(512, 512, QImage.Format.Format_RGB32)
    image.fill(QColor(paper))
    paint = QPainter(image)
    try:
        paint.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint.translate(256, 256)
        paint.rotate(-32)
        for y in (-186, -146, -106, 36, 82, 128, 174):
            paint.fillRect(-400, y, 800, 22, QColor(colour))
        paint.setPen(Qt.PenStyle.NoPen)
        paint.setBrush(QColor('#121929'))
        paint.drawEllipse(QPointF(0, 0), 201, 201)
        for r in range(94, 195, 9):
            paint.setPen(QPen(QColor('#313950'), 2))
            paint.drawEllipse(QPointF(0, 0), r, r)
        paint.setPen(Qt.PenStyle.NoPen)
        for radius, ink in ((82, paper), (72, colour), (19, '#121929'), (9, paper)):
            paint.setBrush(QColor(ink))
            paint.drawEllipse(QPointF(0, 0), radius, radius)
    finally:
        paint.end()
    data = QBuffer()
    data.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(data, 'PNG'):
        raise RuntimeError('Could not create the replacement cover.')
    return Art(bytes(data.data()), 'cover.png')


class _Job(QThread):
    status = Signal(str)
    transfer = Signal(object, object)  # byte counts can exceed Qt’s signed 32-bit int

    def __init__(self, dialog, plan):
        super().__init__(dialog)
        self.plan = plan
        self.sources = dialog.sources
        self.destination = dialog.destination
        self.libraries = dialog.libraries
        self.result = None
        self.error = ''
        self.devices = ()
        self.reported = 0

    def written(self, done, total):
        now = monotonic()
        if done in (0, total) or now - self.reported >= 0.1:
            self.transfer.emit(done, total)
            self.reported = now

    def run(self):
        kwargs = dict(cancelled=self.isInterruptionRequested, progress=self.status.emit)
        try:
            if self.plan is None:
                self.devices = prepare(self.sources)
                self.result = discover(self.sources, self.destination, libraries=self.libraries, **kwargs)
            else:
                self.result = import_albums(self.plan, transferred=self.written, **kwargs)
        except Exception as exc:
            self.error = str(exc) or 'Check the drive and try again.'


class _Eject(QThread):
    """Run slow desktop device operations off the Qt event loop."""
    def __init__(self, dialog, devices):
        super().__init__(dialog)
        self.devices = devices
        self.failed = []
        self.errors = []

    def run(self):
        for device in self.devices:
            try:
                eject(device)
            except Exception as exc:
                self.failed.append(device)
                self.errors.append(f'{device.label} — {exc}')


class AlbumImport(QDialog):
    imported = Signal(str)

    def __init__(self, destination, parent=None, *, libraries=()):
        super().__init__(parent)
        self.setWindowTitle('Scan for albums')
        self.setObjectName('albumImport')
        self.setStyleSheet("""
            #albumImport { background: #141920; }
            #albumImport QLabel { color: #ecf1f6; }
            #albumImport QLabel#warning { color: #ffce75; }
            #albumImport QPushButton:focus, #albumImport QListWidget:focus {
                border: 3px solid #fff4ce; padding: 2px 5px;
            }
            #headline { color: #fff3dc; font-size: 20px; font-weight: bold; }
            #warning { font-weight: bold; }
            #albums::item { padding: 4px; border-bottom: 1px solid #293342; }
            #albums::indicator { width: 21px; height: 21px; margin-right: 8px; }
            #albums::indicator:unchecked { border: 1px solid #a7b6c4; border-radius: 4px; }
            #albums::item:selected { background: #29374a; color: white; }
            #addAlbums:enabled { background: #efb754; color: #15191d; font-weight: bold; }
            QProgressBar { background: #273443; border: none; min-height: 14px; max-height: 14px; }
            #albumImport QLabel#percent { font-weight: bold; color: #ffce75; font-size: 20px; }
            QProgressBar::chunk { background: #efb754; }
        """)
        area = self.screen().availableGeometry().size() - QSize(30, 65)
        self.resize(QSize(704, 550).boundedTo(area))
        self.destination = Path(destination)
        self.libraries = tuple(libraries)
        self.worker = self.plan = None
        self.sources = []
        self.covers = []
        self.devices = ()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 16)
        layout.setSpacing(10)

        def label(name):
            widget = QLabel()
            widget.setObjectName(name)
            widget.setTextFormat(Qt.TextFormat.PlainText)
            widget.setWordWrap(True)
            layout.addWidget(widget)
            return widget

        self.headline = label('headline')
        self.detail = label('detail')
        self.warning = label('warning')
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setAccessibleName('Album import progress')
        meter = QHBoxLayout()
        self.percent = QLabel('0%')
        self.percent.setObjectName('percent')
        self.percent.hide()
        meter.addWidget(self.progress, 1)
        meter.addWidget(self.percent)
        layout.addLayout(meter)
        self.listing = QListWidget()
        self.listing.setObjectName('albums')
        self.listing.setAccessibleName('Albums to add')
        self.listing.setIconSize(QSize(54, 54))
        self.listing.setAlternatingRowColors(True)
        self.listing.itemChanged.connect(self.selection)
        layout.addWidget(self.listing, 1)
        self.summary = label('summary')
        buttons = QHBoxLayout()
        layout.addLayout(buttons)

        def button(text, slot):
            b = QPushButton(text)
            b.setAutoDefault(False)
            b.clicked.connect(slot)
            buttons.addWidget(b)
            return b

        self.retry = button('Scan again', self.scan_drives)
        self.choose = button('Choose folder…', self.choose_folder)
        buttons.addStretch()
        self.release = button('Eject USB', self.release_drives)
        self.release.hide()
        self.cancel = button('Cancel', self.reject)
        self.add = button('Add albums', self.copy)
        self.add.setObjectName('addAlbums')
        self.scan_drives()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            # A held Enter from "Scan for albums" must never confirm a copy.
            if event.isAutoRepeat():
                return
            focused = self.focusWidget()
            if isinstance(focused, QPushButton) and focused.isEnabled():
                focused.click()
            elif focused is self.listing and self.add.isVisible() and self.add.isEnabled():
                self.add.setFocus()
            return
        super().keyPressEvent(event)

    def scan_drives(self):
        self.start(mounted_media())

    def choose_folder(self):
        path = QFileDialog.getExistingDirectory(self, 'Choose a drive or music folder')
        if path:
            self.start([Path(path)])

    def start(self, sources):
        self.sources = sources
        self.devices = ()
        self.release.hide()
        self.percent.hide()
        self.plan = None
        self.covers.clear()
        self.listing.clear()
        self.listing.setEnabled(True)
        self.show_warning('')
        self.summary.clear()
        self.add.hide()
        if not sources:
            self.headline.setText('No USB drive found')
            self.detail.setText('Connect a USB drive and wait for Linux to mount it, then scan again. '
                                'Or choose the folder that contains your albums.')
            self.progress.hide()
            self.cancel.setText('Close')
            self.retry.setFocus()
            return
        self.run_job(None)

    def show_warning(self, text):
        self.warning.setText(text)
        self.warning.setVisible(bool(text))

    def run_job(self, plan):
        self.headline.setText('Adding albums…' if plan else 'Scanning for albums…')
        self.detail.setText('Keep the drive connected.' if plan else 'Checking for music and cover art.')
        self.add.hide()
        self.show_warning('')
        self.cancel.setText('Stop')
        self.progress.setRange(0, 100 if plan else 0)
        self.percent.setVisible(plan is not None)
        if plan:
            self.update_progress(0, plan.size)
        self.progress.show()
        self.listing.setEnabled(False)
        self.retry.setEnabled(False)
        self.choose.setEnabled(False)
        job = self.worker = _Job(self, plan)
        job.status.connect(self.detail.setText)
        job.transfer.connect(self.update_progress)
        job.finished.connect(self.finished_job)
        job.start()

    def update_progress(self, done, total):
        # Reserve 100% until the final fsync and directory rename have completed.
        value = min(99, done * 100 // total) if total else 0
        self.progress.setValue(value)
        self.percent.setText(f'{value}%')
        written = space(done) if done else '0 MB'
        self.summary.setText(f'{written} of {space(total)} copied. Keep the drive connected.')

    def finished_job(self):
        job, self.worker = self.worker, None
        job.deleteLater()
        self.progress.hide()
        self.percent.hide()
        self.retry.setEnabled(True)
        self.choose.setEnabled(True)
        self.cancel.setEnabled(True)
        self.cancel.setText('Close')
        self.cancel.setFocus()
        if job.error:
            self.headline.setText('Import stopped' if job.plan else 'Scan stopped')
            self.detail.setText(job.error[:240])
            self.summary.clear()
        elif job.plan is None:
            self.devices = job.devices
            self.review(job.result, set(job.result.titles))
        else:
            result = job.result
            self.plan = None
            self.covers.clear()
            self.listing.clear()
            self.listing.setEnabled(True)
            self.headline.setText(count(result.added, 'album') + ' added')
            self.detail.setText('Copy stopped. Completed albums are saved.' if result.cancelled
                                else 'Finished checking albums.')
            if result.errors:
                self.show_warning('Some albums could not be added. Check the drive and scan again.')
                self.listing.addItems(list(result.errors))
            self.summary.setText(f'{result.skipped} already on the jukebox.' if result.skipped else '')
            if result.added:
                self.imported.emit(str(self.destination))
            if result.errors or result.cancelled or not result.added:
                return
            self.percent.setText('100%')
            self.progress.setValue(100)
            self.percent.show()
            self.progress.show()
            # Eject only the actual, verified source of each selected album.
            tracks = [album.tracks[0] for album in job.plan.albums]
            self.devices = tuple(d for d in self.devices if any(p.is_relative_to(d.root) for p in tracks))
            if self.devices:
                self.release_drives()
            else:
                self.detail.setText('Saved on the jukebox. No USB device was ejected.')
                if any(Path('/media') in p.parents or Path('/run/media') in p.parents for p in tracks):
                    self.show_warning('USB could not be verified. Keep it connected until safely ejected.')

    def release_drives(self):
        if self.worker or not self.devices:
            return
        self.release.hide()
        self.show_warning('')
        self.detail.setText('Ejecting USB… Keep the drive connected.')
        for button in (self.cancel, self.retry, self.choose):
            button.setEnabled(False)
        job = self.worker = _Eject(self, self.devices)
        job.finished.connect(self.release_finished)
        job.start()

    def release_finished(self):
        job, self.worker = self.worker, None
        job.deleteLater()
        self.devices = tuple(job.failed)
        for button in (self.cancel, self.retry, self.choose):
            button.setEnabled(True)
        if job.failed:
            self.detail.setText('USB still needs to be ejected. Leave it connected.')
            self.show_warning('\n'.join(job.errors)[:240])
            self.release.setText('Retry eject')
            self.release.show()
            self.release.setFocus()
        else:
            labels = ', '.join(d.label for d in job.devices)
            self.detail.setText(f'Safe to remove USB • {labels}')
            self.cancel.setFocus()

    def review(self, plan, existing):
        self.plan = plan
        self.listing.setEnabled(True)
        n = len(plan.albums)
        self.headline.setText(count(n + plan.skipped, 'album') + ' found')
        skipped = f'{plan.skipped} already added. ' if plan.skipped else ''
        if not n:
            if len(self.devices) == 1:
                self.release.setText('Eject USB')
                self.release.show()
            self.detail.setText('All albums are already on the jukebox.' if plan.skipped else
                                'No music found. Choose a folder containing audio files, or try a different drive.')
            return
        self.detail.setText(skipped + 'Would you like to add the selected albums to the jukebox?')
        self.cancel.setText('Cancel')
        self.listing.blockSignals(True)
        missing = 0
        same_title = False
        for a in plan.albums:
            key = a.title.strip().casefold()
            match = key in existing
            existing.add(key)
            same_title |= match
            missing += a.cover is None
            art = a.cover or record_cover(sum(map(ord, a.title)) % 5)
            self.covers.append(art)
            pix = QPixmap()
            pix.loadFromData(art.data)
            icon = QIcon(pix.scaled(54, 54, Qt.AspectRatioMode.KeepAspectRatio,
                                    Qt.TransformationMode.SmoothTransformation))
            notes = [count(len(a.tracks), 'track')]
            if a.cover is None:
                notes.append('Missing artwork')
            if match:
                notes.append('Same title, different files')
            text = a.title.replace('\n', ' ') + '\n' + '   ·   '.join(notes)
            item = QListWidgetItem(icon, text, self.listing)
            item.setToolTip("Album • " + text)
            item.setCheckState(Qt.CheckState.Checked if a.cover and not match else Qt.CheckState.Unchecked)
        self.listing.blockSignals(False)
        warnings = []
        if missing:
            warnings.append(f'Missing artwork on {count(missing, "album")}. Tick to use the record cover shown.')
        if same_title:
            warnings.append('Matching titles are unticked. Tick only if you want another edition.')
        self.show_warning('\n'.join(warnings))
        self.add.show()
        self.selection()
        self.listing.setCurrentRow(0)
        if self.add.isEnabled():
            self.add.setFocus()
        else:
            self.listing.setFocus()

    def selected(self):
        return tuple(replace(a, cover=self.covers[i]) for i, a in enumerate(self.plan.albums)
                     if self.listing.item(i).checkState() == Qt.CheckState.Checked)

    def selection(self):
        if not self.plan or self.listing.count() != len(self.plan.albums):
            return
        chosen = self.selected()
        self.add.setEnabled(bool(chosen))
        self.add.setText('Add ' + count(len(chosen), 'album') if chosen else 'Add albums')
        self.summary.setText(f'{space(sum(a.size for a in chosen))} selected  ·  Tab to move, Space to tick, Enter to confirm.'
                             if chosen else 'Use the arrows and Space to select an album. Tab to move between buttons.')

    def copy(self):
        if self.worker or not self.plan:
            return
        selection = self.selected()
        if selection:
            self.run_job(replace(self.plan, albums=selection))

    def reject(self):
        if isinstance(self.worker, _Eject):
            return
        if self.worker:
            self.worker.requestInterruption()
            self.cancel.setText('Stopping…')
            self.cancel.setEnabled(False)
            return
        super().reject()
