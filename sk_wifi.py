"""Local Wi-Fi controls shared by first-start setup and Options."""
import queue
import threading

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from sk_network import Network, valid, _NetworkError


# A cancelled join may still be restoring the previous connection.
_adapter = threading.Lock()


def work(job, events, stop, factory, data=None):
    """Run one NetworkManager operation. Never return a password to the UI."""
    try:
        if not _adapter.acquire(timeout=4):
            raise _NetworkError('The previous connection is still closing. Try again in a moment.')
        try:
            if stop.is_set():
                return
            network = factory()
            if job == 'check':
                result = 'current', network.current()
            elif job == 'scan':
                result = 'list', network.scan(stop)
            elif job == 'join':
                name, password, security = data
                if not network.join(name, password, security, stop):
                    raise _NetworkError('Could not connect. Check the Wi-Fi password and signal, then try again.')
                result = 'success', name
            else:
                raise ValueError('Unknown Wi-Fi operation')
        finally:
            _adapter.release()
    except _NetworkError as exc:
        result = 'error', str(exc)
    except Exception:
        result = 'error', 'Wi-Fi setup is unavailable. Try again or continue offline.'
    if not stop.is_set():
        events.put(result)


def label(text='', role='note'):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(True)
    widget.setObjectName(role)
    return widget


def button(text, fn, primary=False):
    b = QPushButton(text)
    b.setAutoDefault(False)
    b.setObjectName('primary' if primary else 'action')
    b.clicked.connect(fn)
    return b


class WifiPanel(QWidget):
    connected = Signal(str)
    available = Signal(str)

    def __init__(self, *, network=None, parent=None):
        super().__init__(parent)
        self.factory = network or Network
        self.busy = False
        self.events = self.stop_event = None
        self.ssid = ''
        self.nets = []
        self.setStyleSheet("""
            QLabel#status { font-weight: bold; font-size: 19px; color: #fff3dc; }
            QLabel#note { color: #bac6d3; font-size: 15px; }
            QLineEdit, QComboBox { color: white; padding: 8px; border: 1px solid #576d87;
                                      background: #111820; border-radius: 5px; }
            QPushButton#primary { background: #efb754; color: #15191f; font-weight: bold; }
            QPushButton:focus, QComboBox:focus, QLineEdit:focus { border: 2px solid #fff3dc; }
        """)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.pages = QStackedWidget()
        root.addWidget(self.pages)

        home = self._page()
        self.status = label('Checking Wi-Fi…', 'status')
        self.note = label()
        home.addWidget(self.status)
        home.addWidget(self.note)
        home.addSpacing(8)
        self.manual = button('Choose a network', lambda: self.start('scan'), True)
        self.retry = button('Check again', lambda: self.start('check'))
        home.addWidget(self.manual)
        home.addWidget(self.retry)
        home.addStretch()

        progress = self._page()
        self.wait_text = label('', 'status')
        progress.addWidget(self.wait_text)
        self.cancel = button('Cancel', self.abort)
        progress.addWidget(self.cancel)
        progress.addStretch()

        manual = self._page()
        self.net_title = label('Choose your Wi-Fi network', 'status')
        manual.addWidget(self.net_title)
        self.networks = QComboBox()
        self.networks.setAccessibleName('Wi-Fi network')
        self.networks.setEditable(True)
        self.networks.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.networks.lineEdit().setMaxLength(32)
        self.networks.lineEdit().setPlaceholderText('Network name')
        self.networks.setMinimumWidth(200)
        self.networks.setMinimumContentsLength(12)
        self.networks.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        manual.addWidget(self.networks)
        self.password = QLineEdit()
        self.password.setMaxLength(64)
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setPlaceholderText('Wi-Fi password')
        self.password.setAccessibleName('Wi-Fi password')
        self.networks.currentTextChanged.connect(lambda _: self.password.clear())
        self.networks.lineEdit().returnPressed.connect(self.password.setFocus)
        self.password.returnPressed.connect(self.join)
        manual.addWidget(self.password)
        self.manual_info = label()
        manual.addWidget(self.manual_info)
        actions = QHBoxLayout()
        self.back = button('Back', self.home)
        self.rescan = button('Scan again', lambda: self.start('scan'))
        self.join_button = button('Connect', self.join, True)
        actions.addWidget(self.back)
        actions.addWidget(self.rescan)
        actions.addStretch()
        actions.addWidget(self.join_button)
        manual.addLayout(actions)
        manual.addStretch()

        self.poll = QTimer(self)
        self.poll.setInterval(100)
        self.poll.timeout.connect(self.receive)

    def _page(self):
        widget = QWidget()
        self.pages.addWidget(widget)
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.setSpacing(10)
        layout.addStretch()
        return layout

    def showEvent(self, event):
        super().showEvent(event)
        self.start('check')

    def hideEvent(self, event):
        self.shutdown()
        super().hideEvent(event)

    def shutdown(self):
        self.poll.stop()
        self.password.clear()
        if self.stop_event:
            self.stop_event.set()
        self.events = self.stop_event = None
        self.busy = False

    def home(self):
        self.password.clear()
        self.pages.setCurrentIndex(0)
        self.manual.setFocus()

    def abort(self):
        self.shutdown()
        self.home()
        self.status.setText('Wi-Fi setup cancelled')
        self.note.setText('Check your connection again or continue offline.')

    def join(self):
        name, password = self.networks.currentText(), self.password.text()
        if not valid(name, password):
            self.manual_info.setText('Check the network name and enter a password of 8 to 63 characters or a 64-digit key.')
            (self.password if name else self.networks).setFocus()
            return
        security = next((n['security'] for n in self.nets if n['name'] == name), 'WPA2')
        self.start('join', (name, password, security))

    def start(self, job, data=None):
        if self.busy:
            return
        self.password.clear()
        self.busy = True
        self.job = job
        self.events = queue.SimpleQueue()
        self.stop_event = threading.Event()
        self.wait_text.setText({'check': 'Checking Wi-Fi…', 'scan': 'Looking for Wi-Fi networks…',
                                'join': 'Connecting to Wi-Fi…'}[job])
        self.pages.setCurrentIndex(1)
        self.cancel.setFocus()
        self.poll.start()
        threading.Thread(target=work, args=(job, self.events, self.stop_event, self.factory, data),
                         name='jukebox-wifi', daemon=True).start()

    def receive(self):
        if self.events is None or self.events.empty():
            return
        kind, data = self.events.get()
        self.poll.stop()
        self.events = self.stop_event = None
        self.busy = False
        if kind == 'list':
            self.nets = data
            self.networks.clear()
            self.networks.addItems([n['name'] for n in data])
            self.net_title.setText('Choose your Wi-Fi network' if data else 'Enter your Wi-Fi network name')
            self.manual_info.setText('Choose a personal WPA2 or WPA3 network or type its name. '
                                     'Connect switches Wi-Fi immediately.')
            self.pages.setCurrentIndex(2)
            self.networks.setFocus()
        elif kind == 'error' and self.job == 'join':
            self.manual_info.setText(data)
            self.pages.setCurrentIndex(2)
            self.password.setFocus()
        elif kind == 'error':
            self.home()
            self.status.setText('Wi-Fi unavailable')
            self.note.setText(data)
            self.retry.setFocus()
        else:
            self.home()
            self.ssid = data
            self.status.setText('Connected to ' + data if data else 'Wi-Fi is not connected')
            if kind == 'success':
                self.note.setText('Wi-Fi saved. Linux will reconnect automatically.')
                self.connected.emit(data)
            elif data:
                self.note.setText('Keep this connection or choose a different network.')
                self.available.emit(data)
            else:
                self.note.setText('Local music works offline. You can connect later in Options.')
