"""Resolve a saved output against the current Linux audio devices."""

import os
from queue import Empty, SimpleQueue
from threading import Event, Thread
from time import monotonic

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtMultimedia import QMediaDevices

from sk_bluetooth import Bluetooth, BluetoothError
from sk_outputs import Output, OutputError, display_output, outputs, route_spotify, use_port, video_only


class Worker(QObject):
    """Run blocking Linux calls off the UI thread. Only Qt drains the results."""

    def __init__(self, parent):
        super().__init__(parent)
        self.timer = QTimer(self)
        self.timer.setInterval(45)
        self.timer.timeout.connect(self._receive)
        self.cancel = Event()
        self.done = self.progress = None

    @property
    def busy(self):
        return self.timer.isActive()

    def start(self, work, done, progress=None):
        self.stop()
        self.done, self.progress = done, progress
        self.cancel = cancel = Event()
        self.queue = queue = SimpleQueue()

        def run():
            try:
                value = work(cancel, lambda status: queue.put((False, status, '')))
                queue.put((True, value, ''))
            except InterruptedError:
                queue.put((True, None, ''))
            except RuntimeError as exc:
                queue.put((True, None, str(exc)))
            except Exception:
                queue.put((True, None, 'Could not reach the audio service. Try Refresh.'))

        self.timer.start()
        Thread(target=run, daemon=True).start()

    def stop(self):
        self.cancel.set()
        self.timer.stop()
        self.done = self.progress = None

    def _receive(self):
        while self.busy:
            try:
                final, result, error = self.queue.get_nowait()
            except Empty:
                return
            if final:
                done = self.done
                self.stop()
                done(result, error)
                return
            if self.progress:
                self.progress(result)


def devices():
    return {bytes(d.id()).decode('utf-8', 'replace'): d for d in QMediaDevices.audioOutputs()}


def describe(current):
    return [(key, d.description(), d.isDefault()) for key, d in current.items()]


def preference(config):
    row = Output(config.get('audio_sink', ''), config.get('audio_port', ''),
                 config.get('audio_label', ''), address=config.get('audio_address', ''))
    if video_only() and display_output(row.sink, row.port, row.label):
        return Output('', '', '')
    return row


def automatic_output(rows):
    """Choose an available, active port without changing the desktop's default."""
    return max((r for r in rows if r.available and r.active),
               key=lambda r: (r.default, r.running), default=None)


def reconnect_on_start(address, cancel):
    """Allow a USB-powered cabinet speaker time to wake up once per launch."""
    radio = Bluetooth()
    retry = os.environ.get('SK_JUKEBOX_WAIT_FOR_SPEAKER') == '1'
    deadline = monotonic() + 120
    while not cancel.is_set():
        try:
            return radio.reconnect(address, cancel)
        except BluetoothError:
            if not retry or monotonic() >= deadline:
                raise
            state = radio.status()
            saved = next((d for d in state.devices if d.address == address and d.paired), None)
            if not state.powered or saved is None:
                raise
            if saved.connected:
                return state
            if cancel.wait(4) or monotonic() >= deadline:
                raise
    raise InterruptedError


def match(choice, rows):
    # Linux can assign a different sink suffix on Bluetooth reconnect.
    for row in rows:
        if (row.sink, row.port) == (choice.sink, choice.port):
            return row
    if choice.address:
        return next((r for r in rows if r.address == choice.address and r.available), None)
    if not choice.port:
        return next((r for r in rows if r.sink == choice.sink and r.active), None)
    return None


def _resolve(choice, current, spotify, cancel):
    sink, warning = '', ''
    guard = video_only()
    rows = outputs(current) if choice.sink or guard else []
    if choice.sink:
        target = match(choice, rows)
        if target and target.available:
            if target.port and not target.active and not cancel.is_set():
                try:
                    use_port(target.sink, target.port)
                except OutputError as exc:
                    warning = str(exc)
            if not warning:
                sink = target.sink
        else:
            warning = ('Saved output unavailable. Using another speaker.' if guard else
                       'Saved output unavailable. Using the system default.')
    if guard and not sink:
        target = automatic_output(rows)
        if not target:
            return '', 'Local sound muted. Connect a speaker or headphones.'
        sink = target.sink
    if spotify and not cancel.is_set():
        try:
            route_spotify(sink)
        except OutputError as exc:
            warning = warning or str(exc)
    return sink, warning


class AudioRoute(QObject):
    """Leave the desktop default untouched. Follow hotplug and new Spotify streams."""

    warning = Signal(str)

    def __init__(self, audio):
        super().__init__(audio)
        self.audio = audio
        self.choice = preference({})
        self.last = None
        self.error = ''
        self.spotify = self.reset_spotify = False
        self.worker = Worker(self)
        self.reconnect = Worker(self)
        self.starting = True
        self.changed = QTimer(self)
        self.changed.setSingleShot(True)
        self.changed.timeout.connect(self._sync)
        self.poll = QTimer(self)
        self.poll.timeout.connect(self._sync)
        self.media = None
        if audio.has_output:
            self.media = QMediaDevices(self)
            self.media.audioOutputsChanged.connect(self._changed)

    def configure(self, config):
        choice = preference(config)
        startup, self.starting = self.starting, False
        if not self.media or (choice == self.choice and not (startup and video_only())):
            return
        self.reconnect.stop()
        if self.choice.sink and not choice.sink:
            self.reset_spotify = True
        self.choice = choice
        if startup and choice.address:
            # Stop after the first success. Never power up a radio or initiate pairing.
            self.reconnect.start(lambda cancel, _: reconnect_on_start(choice.address, cancel),
                                 lambda *_: self._changed())
        self.worker.stop()
        self._sync()

    def spotify_mode(self, enabled):
        self.spotify = enabled
        if self.media:
            self.worker.stop()
            self._sync()

    def ready_device(self):
        """Only announce on the chosen speaker, never on a temporary fallback."""
        if (not self.media or self.error or self.changed.isActive()
                or self.worker.busy or self.reconnect.busy):
            return None
        if self.choice.sink or video_only():
            return devices().get(self.last) if self.last else None
        device = QMediaDevices.defaultAudioOutput()
        return None if device.isNull() else device

    def _changed(self):
        if video_only() and self.last and self.last not in devices():
            # Do not let Qt fall back to a monitor while the list settles.
            self.audio.set_output(None)
            self.last = ''
        # Wait for the list to settle while an audio profile changes.
        self.changed.start(250)

    def _sync(self):
        if self.worker.busy:
            self._changed()
            return
        choice = self.choice
        guard = video_only()
        spotify = self.spotify and bool(guard or choice.sink or self.reset_spotify)
        # A new Spotify song may create a new stream. Analog jack changes
        # can happen on a shared card without an audioOutputsChanged signal.
        if self.spotify and (choice.sink or guard):
            self.poll.start(2000)
        elif choice.port or guard:
            self.poll.start(5000)
        else:
            self.poll.stop()
        current = devices()
        if not choice.sink and not guard:
            self._apply('', current, '')
            if not spotify:
                return
        info = describe(current)
        self.worker.start(lambda cancel, _: _resolve(choice, info, spotify, cancel),
                          self._resolved)

    def _resolved(self, result, error):
        sink, warning = result or ('', error)
        if self.spotify and not self.choice.sink and not warning:
            self.reset_spotify = False
        self._apply(sink, devices(), warning)

    def _apply(self, sink, current, warning):
        device = current.get(sink) if sink else None
        if sink and device is None:
            self._changed()
            return
        # Include the current default ID so an already playing track follows
        # a desktop default change even on Qt backends that cache the device.
        key = sink
        if not sink and not video_only():
            key = ('default', next((k for k, d in current.items() if d.isDefault()), ''))
        if key != self.last:
            self.audio.set_output(device)
            self.last = key
        if warning and warning != self.error:
            self.warning.emit(warning)
        self.error = warning

    def close(self):
        if self.media:
            self.media.audioOutputsChanged.disconnect(self._changed)
            self.media = None
        self.changed.stop()
        self.poll.stop()
        self.reconnect.stop()
        self.worker.stop()
