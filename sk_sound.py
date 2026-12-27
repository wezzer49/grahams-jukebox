"""Cabinet sound settings. Output and volume are drafts until Options is saved."""

from dataclasses import replace
from time import monotonic

from PySide6.QtCore import QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtMultimedia import QMediaDevices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
                               QPushButton, QSizePolicy, QSlider, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from sk_audio import Audio
from sk_bluetooth import Bluetooth
from sk_config import BASE
from sk_greeting import GREETINGS, GREETING_LIMIT, greeting_path
from sk_outputs import Output, outputs, video_only
from sk_routing import Worker, automatic_output, describe, devices, match, preference


_STYLE = """
QTreeWidget { background: #121820; border: 1px solid #384658; border-radius: 6px;
              outline: 0; padding: 3px; }
QTreeWidget:focus { border-color: #efb754; }
QTreeWidget::item { padding: 6px; border: 1px solid transparent; }
QTreeWidget::item:hover { background: #243141; }
QTreeWidget::item:selected { background: #30455d; color: #ffffff; }
QTreeWidget#outputs::item:selected { background: #3a3225; color: #ffe2a2; }
QTreeWidget::item:disabled { color: #8492a1; }
QLabel#level { font-weight: bold; color: #ffce75; }
QSlider { min-height: 22px; }
QSlider::groove:horizontal { height: 6px; background: #34445a; border-radius: 3px; }
QSlider::handle:horizontal { background: #efb754; width: 18px; margin: -6px 0; border-radius: 9px; }
QSlider::sub-page:horizontal { background: #efb754; border-radius: 3px; }
QCheckBox { spacing: 6px; font-weight: bold; }
QCheckBox:checked { color: #89e0be; }
QCheckBox:focus { border: 1px solid #efb754; border-radius: 5px; }
QCheckBox::indicator { width: 38px; height: 20px; background: transparent; border: none; }
"""

_RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter


class PowerSwitch(QCheckBox):
    """Keep the native check box hit area, focus and accessible state."""

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        y = (self.height() - 20) // 2
        p.setBrush(QColor('#278568' if self.isChecked() else '#465466'))
        p.drawRoundedRect(5, y, 38, 20, 10, 10)
        p.setBrush(QColor('#f0fff9' if self.isEnabled() else '#8a99a7'))
        p.drawEllipse(26 if self.isChecked() else 8, y+3, 14, 14)
        p.end()


def _icon(kind):
    pix = QPixmap(40, 40)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(2, 2)
    p.setPen(QPen(QColor('#8acbff' if kind == 'bt' else '#c2d2e0'), 1.65,
                  Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    if kind == 'bt':
        for a, b in zip([(5, 5), (15, 14), (10, 18), (10, 2), (15, 6)],
                        [(15, 14), (10, 18), (10, 2), (15, 6), (5, 15)]):
            p.drawLine(*a, *b)
    elif kind == 'jack':
        p.drawRoundedRect(6, 8, 8, 7, 2, 2)
        p.drawLine(10, 2, 10, 8)
        p.drawLine(10, 15, 10, 18)
        p.drawLine(9, 5, 11, 5)
    elif kind == 'system':
        p.drawRoundedRect(2, 3, 16, 11, 2, 2)
        p.drawLine(10, 14, 10, 17)
        p.drawLine(6, 17, 14, 17)
    else:
        p.drawRoundedRect(4, 2, 12, 16, 2, 2)
        p.drawEllipse(7, 9, 6, 6)
        p.drawLine(9, 5, 11, 5)
    p.end()
    return QIcon(pix)


def _note():
    note = QLabel()
    note.setTextFormat(Qt.TextFormat.PlainText)
    note.setProperty('muted', True)
    note.setWordWrap(True)
    return note


def _button(text, callback):
    button = QPushButton(text)
    button.setAutoDefault(False)
    button.clicked.connect(callback)
    return button


def _list(name, compact):
    tree = QTreeWidget()
    tree.setAccessibleName(name)
    tree.setColumnCount(2)
    tree.setHeaderHidden(True)
    tree.header().setStretchLastSection(False)
    tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
    tree.setColumnWidth(1, 120)
    tree.setRootIsDecorated(False)
    tree.setIconSize(QSize(18, 18))
    tree.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
    tree.setMinimumHeight(100 if compact else 114)
    tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    tree.setUniformRowHeights(True)
    return tree


class SoundPanel(QWidget):
    committing = Signal(bool)

    def __init__(self, config, *, compact=False, silent=False):
        super().__init__()
        self.setStyleSheet(_STYLE + ('QTreeWidget::item { padding: 4px; }' if compact else ''))
        self.silent = silent
        self.choice = self.saved = preference(config)
        self.automatic = None
        self.sample = self.media = None
        self.previewing = False
        self.status = self.pending = self.after_scan = None
        self.discovered = Worker(self)
        self.radio = Worker(self)
        self.job = ''
        self.icons = {k: _icon(k) for k in ('bt', 'system', 'jack', 'speaker')}
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setSingleShot(True)
        self.refresh_timer.timeout.connect(self.refresh_outputs)
        self.poll = QTimer(self)
        self.poll.setInterval(5000)
        self.poll.timeout.connect(self._poll)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5 if compact else 9)

        def header(title):
            row = QHBoxLayout()
            heading = QLabel(title)
            heading.setProperty('heading', True)
            row.addWidget(heading)
            layout.addLayout(row)
            return row

        top = header('Play sound through')
        top.addStretch()
        self.refresh = _button('Refresh', self.reload)
        self.test = _button('Test sound', self.test_sound)
        self.test.setEnabled(False)
        top.addWidget(self.refresh)
        top.addWidget(self.test)
        self.routes = _list('Audio outputs', compact)
        self.routes.setObjectName('outputs')
        self.routes.currentItemChanged.connect(self._choose)
        layout.addWidget(self.routes, 4)
        line = QHBoxLayout()
        line.addWidget(QLabel('Local volume'))
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setAccessibleName('Local music, page sounds and startup greeting')
        self.volume.setRange(0, 100)
        self.volume.setValue(config['volume'])
        self.level = QLabel()
        self.level.setObjectName('level')
        self.level.setMinimumWidth(48)
        self.level.setAlignment(_RIGHT)
        self.volume.valueChanged.connect(self._level)
        self._level(self.volume.value())
        line.addWidget(self.volume, 1)
        line.addWidget(self.level)
        layout.addLayout(line)
        line = QHBoxLayout()
        label = QLabel('Startup greeting')
        self.greeting = QComboBox()
        label.setBuddy(self.greeting)
        self.greeting.setAccessibleName(label.text())
        for key, title in GREETINGS.items():
            if key == 'off' or (BASE / 'Greetings' / f'{key}.wav').is_file():
                self.greeting.addItem(title, key)
        self.greeting.setCurrentIndex(max(0, self.greeting.findData(config.get('greeting', 'ready'))))
        self.greeting.currentIndexChanged.connect(self._greeting_changed)
        self.preview = _button('Stop preview', self.preview_greeting)
        self.preview.setMinimumWidth(self.preview.sizeHint().width())
        self.preview.setText('Preview')
        self.preview.setEnabled(False)
        line.addWidget(label)
        line.addWidget(self.greeting, 1)
        line.addWidget(self.preview)
        layout.addLayout(line)
        self.hint = _note()
        layout.addWidget(self.hint)
        layout.addSpacing(2 if compact else 8)

        bottom = header('Bluetooth audio')
        self.power = PowerSwitch('Off')
        self.power.setAccessibleName('Bluetooth power for this computer')
        self.power.setToolTip('Turn Bluetooth on or off for this computer')
        self.power.clicked.connect(self._power)
        bottom.addWidget(self.power)
        bottom.addStretch()
        self.search = _button('Search', self._search)
        self.connect_button = _button('Connect', self._connect)
        bottom.addWidget(self.search)
        bottom.addWidget(self.connect_button)
        self.speakers = _list('Bluetooth speakers and headphones', compact)
        self.speakers.currentItemChanged.connect(self._buttons)
        layout.addWidget(self.speakers, 3)
        self.note = _note()
        layout.addWidget(self.note)
        self._buttons()

    def showEvent(self, event):
        super().showEvent(event)
        if self.media is None:
            self.media = QMediaDevices(self)
            self.media.audioOutputsChanged.connect(self._changed)
        self.reload()
        self.poll.start()

    def hideEvent(self, event):
        self.stop_test()
        self.pending = self.after_scan = None
        self.refresh_timer.stop()
        self.poll.stop()
        self.discovered.stop()
        self.radio.stop()
        self.job = ''
        self.committing.emit(False)
        super().hideEvent(event)

    def save(self, config):
        row = self.choice
        config.update(audio_sink=row.sink, audio_port=row.port, audio_label=row.label if row.sink else '',
                      audio_address=row.address, volume=self.volume.value(), greeting=self.greeting.currentData())

    def _changed(self):
        if self.isVisible():
            if video_only() and self.sample:
                self.stop_test()
            self.refresh_timer.start(250)

    def _poll(self):
        if not self.job and not self.pending:
            self.refresh_outputs()
            self._start('status', quiet=True)

    def reload(self):
        self.refresh_outputs()
        if not self.job:
            self._start('status')

    def refresh_outputs(self):
        if self.discovered.busy:
            self._changed()
            return
        info = describe(devices())
        self.discovered.start(lambda *_: outputs(info), self._show_outputs)

    def _item(self, tree, name, status, icon, data=None, available=True):
        item = QTreeWidgetItem([name, status])
        item.setIcon(0, self.icons[icon])
        item.setTextAlignment(1, _RIGHT)
        item.setForeground(1, QColor('#89e0be' if status == 'Connected' else '#b0bece'))
        item.setToolTip(0, name)
        item.setData(0, Qt.ItemDataRole.UserRole, data)
        item.setDisabled(not available)
        tree.addTopLevelItem(item)
        return item

    def _show_outputs(self, rows, error):
        if error:
            self.pending = None
            self.committing.emit(self.job not in ('', 'scan', 'status'))
            self._buttons()
            self.hint.setText(error)
            return
        if self.pending:
            found = next((r for r in rows if r.available and r.address == self.pending), None)
            if found:
                self.choice = found
                self.note.setText('Connected. Try Test sound, then Save to remember this speaker.')
                self.pending = None
            elif monotonic() < self.deadline:
                self.refresh_timer.start(500)
            else:
                self.note.setText('Connected but no audio output yet. Check the stereo profile in Linux and click Refresh.')
                self.pending = None
            self.committing.emit(bool(self.pending))
            self._buttons()
        if video_only():
            default = self.automatic = automatic_output(rows)
            system = Output('', '', 'Automatic', available=default is not None)
        else:
            default = next((r for r in rows if r.active and r.default), None)
            system = Output('', '', 'System default', available=any(r.available for r in rows))
        selected = match(self.choice, rows) if self.choice.sink else system
        if not selected:
            selected = replace(self.choice, available=False)
            rows = rows + [selected]
        self.choice = selected
        if not selected.available or not selected.active:
            self.stop_test()
        snapshot = (rows, selected)
        if snapshot != getattr(self, '_snapshot', None):
            self._snapshot = snapshot
            with QSignalBlocker(self.routes):
                self.routes.clear()
                for row in [system] + rows:
                    name = row.label
                    if not row.sink and default:
                        name += '   ·   ' + default.label
                    kind = ('system' if not row.sink else 'bt' if row.address else
                            'jack' if 'jack' in row.label else 'speaker')
                    state = ''
                    if not row.available:
                        state = 'Offline' if row.address or not row.port else 'Unplugged'
                    elif ((row.sink, row.port) == (self.saved.sink, self.saved.port)
                          or row.address and row.address == self.saved.address):
                        state = 'Saved'
                    item = self._item(self.routes, name, state, kind, row, row.available)
                    if row == selected and row.available:
                        self.routes.setCurrentItem(item)
                        self.routes.scrollToItem(item)
        self._hint()

    def _choose(self, current, previous):
        if current is None or current.isDisabled():
            return
        self.stop_test()
        self.choice = current.data(0, Qt.ItemDataRole.UserRole)
        self._hint()

    def _hint(self):
        row = self.choice
        ready = bool(hasattr(self, '_snapshot') and row.available and row.active and self.volume.value())
        self.test.setEnabled(ready and (BASE / 'speaker-check.wav').is_file())
        self.preview.setEnabled(ready and self.greeting.currentData() != 'off')
        if not row.available:
            if video_only() and not self.automatic:
                text = 'Local sound muted. Connect a speaker or headphones. HDMI is for video only.'
            elif row.sink:
                fallback = self.automatic.label if self.automatic else 'the system default'
                text = f'{row.label} is offline. Using {fallback} until it returns.'
            else:
                text = 'No audio output found. Check the cable or connect a Bluetooth speaker.'
        elif not row.active:
            text = 'Save to switch this shared port for all apps. Reopen Sound to test it.'
        elif self.previewing:
            text = f'Playing the startup greeting at up to {GREETING_LIMIT}% volume.'
        elif self.sample:
            text = 'Playing a stereo sample at up to 30% volume. Your music queue is unchanged.'
        elif not self.volume.value():
            text = 'Local sound is muted. Raise the volume to test this output.'
        elif row.port:
            text = 'This port is shared with other apps. Save to keep using it on this sound card.'
        else:
            text = 'Save to keep this output. Spotify has its own volume control.'
        self.hint.setText(text)

    def _level(self, value):
        self.level.setText(f'{value}%')
        if self.sample:
            self.sample.set_volume(min(value, GREETING_LIMIT if self.previewing else 30))
            if not value:
                self.stop_test()
        if hasattr(self, 'hint'):
            self._hint()

    def _greeting_changed(self):
        if self.previewing:
            self.stop_test()
        else:
            self._hint()

    def preview_greeting(self):
        path = greeting_path(self.greeting.currentData())
        if path is not None:
            self._play_sample(path, greeting=True)

    def test_sound(self):
        self._play_sample(BASE / 'speaker-check.wav', greeting=False)

    def _play_sample(self, path, *, greeting):
        if self.sample:
            same = self.previewing == greeting
            self.stop_test()
            if same:
                return
        if not (self.preview if greeting else self.test).isEnabled():
            return
        current = devices()
        choice = self.automatic if video_only() and not self.choice.sink else self.choice
        target = current.get(choice.sink) if choice else None
        if not current or not choice or (choice.sink and target is None):
            self.refresh_outputs()
            return
        self.previewing = greeting
        self.sample = Audio(self, silent=self.silent)
        self.sample.set_output(target)
        self.sample.set_volume(min(self.volume.value(), GREETING_LIMIT if greeting else 30))
        self.sample.finished.connect(self.stop_test)
        self.sample.failed.connect(self._failed)
        if greeting:
            self.preview.setText('Stop preview')
        else:
            self.test.setText('Stop test')
        self._hint()
        self.sample.play(path)

    def _failed(self, message):
        greeting = self.previewing
        self.stop_test()
        self.hint.setText('Could not play the greeting. Check the greeting file and speaker.'
                          if greeting else 'Test failed. Check the selected output and amplifier.')

    def stop_test(self):
        if self.sample:
            self.sample.stop()
            self.sample.deleteLater()
            self.sample = None
            self.previewing = False
            self.test.setText('Test sound')
            self.preview.setText('Preview')
            self._hint()

    def _selected(self):
        item = self.speakers.currentItem()
        return item.data(0, Qt.ItemDataRole.UserRole) if item else None

    def _buttons(self):
        on = bool(self.status and self.status.powered)
        idle = not self.job and not self.pending
        self.power.setChecked(on)
        self.power.setText('On' if on else 'Off')
        self.power.setEnabled(bool(self.status and idle))
        self.search.setText('Stop search' if self.job == 'scan' else 'Search')
        self.search.setEnabled(on and (idle or self.job == 'scan'))
        device = self._selected()
        self.connect_button.setEnabled(bool(on and device and (idle or self.job == 'scan')))
        self.connect_button.setText('Disconnect' if device and device.connected else
                                    'Pair & connect' if device and not device.paired else 'Connect')
        self.refresh.setEnabled(idle)
        self.routes.setEnabled(not self.pending)

    def _power(self, checked):
        self.power.setChecked(not checked)
        if not checked:
            answer = QMessageBox.question(
                self, 'Turn off Bluetooth?',
                'This disconnects all Bluetooth devices on this computer, including any '
                'Bluetooth mouse or keyboard. Turn Bluetooth off?',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel)
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.stop_test()
        self._start('power_on' if checked else 'power_off')

    def _search(self):
        if self.job == 'scan':
            self.radio.cancel.set()
        else:
            self._start('scan')

    def _connect(self):
        device = self._selected()
        if not device:
            return
        action = 'disconnect' if device.connected else 'connect'
        self.stop_test()
        if self.job == 'scan':
            self.after_scan = (action, device.address)
            self.radio.cancel.set()
        else:
            self._start(action, device.address)

    def _start(self, job, address='', quiet=False):
        self.job = job
        if not quiet:
            self.note.setText({
                'status': 'Checking Bluetooth…',
                'power_on': 'Turning Bluetooth on…', 'power_off': 'Turning Bluetooth off…',
                'scan': 'Searching for speakers and headphones nearby…',
                'connect': 'Connecting… Accept any pairing request from Linux.',
                'disconnect': 'Disconnecting…',
                'reconnect': 'Reconnecting your saved speaker…',
            }[job])
        self.committing.emit(job not in ('status', 'scan'))
        self._buttons()

        def run(cancel, progress):
            radio = Bluetooth()
            if job == 'scan':
                return radio.scan(cancel, progress)
            if address:
                return getattr(radio, job)(address, cancel)
            return getattr(radio, job)()

        self.radio.start(run, lambda state, err: self._finish(job, address, state, err, quiet),
                         self._display_devices)

    def _finish(self, job, address, state, error, quiet):
        self.job = ''
        self.committing.emit(False)
        previous = self.status
        if (state is not None or job == 'status') and (not quiet or state != previous):
            self._display_devices(state)
        if self.after_scan:
            action, selected = self.after_scan
            self.after_scan = None
            self._start(action, selected)
            return
        if error:
            self.note.setText(error)
        elif job == 'power_on' and self.choice.address:
            self._start('reconnect', self.choice.address)
            return
        elif job in ('connect', 'reconnect'):
            self.pending = address
            self.deadline = monotonic() + 8
            self.committing.emit(True)
            self.note.setText('Connected. Waiting for the audio output…')
        elif job == 'scan':
            self.note.setText('Select a speaker to connect.' if self.status.devices else
                              'No audio devices found. Check pairing mode and try Search again.')
        elif job == 'disconnect':
            self.note.setText('Disconnected. The device stays paired for next time.')
        elif not quiet or not previous or previous.powered != state.powered:
            self.note.setText('Put your speaker in pairing mode, then click Search. Bluetooth changes apply immediately.'
                              if state.powered else 'Bluetooth is off. Switch it on to connect a speaker or headphones.')
        if job not in ('status', 'scan'):
            self.refresh_outputs()
        self._buttons()

    def _display_devices(self, state):
        old = self._selected()
        self.status = state
        preferred = old.address if old else self.choice.address
        with QSignalBlocker(self.speakers):
            self.speakers.clear()
            if state and state.powered and state.devices:
                for device in state.devices:
                    status = ('Connected' if device.connected else 'Paired' if device.paired else 'Nearby')
                    name = device.name
                    if sum(d.name == name for d in state.devices) > 1:
                        name += '  ·  ' + device.address[-5:]
                    item = self._item(self.speakers, name, status, 'bt', device)
                    if device.address == preferred:
                        self.speakers.setCurrentItem(item)
                if not self.speakers.currentItem():
                    self.speakers.setCurrentItem(self.speakers.topLevelItem(0))
            else:
                message = ('Bluetooth unavailable' if not state else 'Bluetooth is off' if not state.powered
                           else 'Search for a speaker or headphones')
                self._item(self.speakers, message, '', 'bt', available=False)
        self._buttons()
