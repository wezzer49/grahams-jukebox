"""One Spotify Connect session. The desktop app owns sign-in and audio."""
import queue
import re
import shutil
import subprocess
import threading
import time

from PySide6.QtCore import QObject, QProcess, QTimer, QUrl, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from sk_mpris import SpotifyBus
from sk_jam import invite
from sk_qr import qr_png

FLATPAK = 'com.spotify.Client'
GUIDE = 'Open Devices in Spotify and choose this computer.'
UNCERTAIN = 'Check Spotify before resuming your local music. The jukebox could not confirm a pause.'
START_TIMEOUT = 30
MAX_ART = 2 * 1024 * 1024
ART_URL = re.compile(r'https://i\.scdn\.co/image/[a-fA-F0-9]{40}')


def desktop_command():
    native = shutil.which('spotify')
    if native:
        return [native]
    flatpak = shutil.which('flatpak')
    if flatpak:
        try:
            if subprocess.run([flatpak, 'info', FLATPAK], timeout=3, check=False,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
                return [flatpak, 'run', FLATPAK]
        except (OSError, subprocess.TimeoutExpired):
            pass
    return []


def launch():
    args = desktop_command()
    if not args:
        raise RuntimeError('Install Spotify for Linux and sign in once on this computer.')
    ok, _ = QProcess.startDetached(args[0], args[1:] + ['--minimized'])
    if not ok:
        raise RuntimeError('Open Spotify on this computer, sign in and try again.')


def pause_before_return(bus, owner):
    """Only resume local audio after the desktop client is quiet."""
    state = bus.read()
    if not state or state['state'] != 'Playing':
        return True
    if not owner or state['owner'] != owner:
        return False
    bus.command(owner, 'Pause')
    for _ in range(8):
        time.sleep(.1)
        state = bus.read()
        if not state or state['state'] != 'Playing':
            return True
    return False


def session(events, commands, stopping):
    """Keep process detection and bounded, synchronous D-Bus calls off the UI."""
    owner = None
    launched = False
    try:
        bus = SpotifyBus()
        state = bus.read()
        if state is None and not stopping.is_set():
            launch()
            launched = True
            limit = time.monotonic() + START_TIMEOUT
            while not stopping.wait(.4):
                state = bus.read()
                if state:
                    break
                if time.monotonic() > limit:
                    events.put(('end', (False, 'Sign in to Spotify on the computer, then try again.')))
                    return
        if state:
            owner = state['owner']
        while not stopping.is_set():
            if not state:
                events.put(('end', (True, 'Spotify closed.')))
                return
            if state['owner'] != owner:
                events.put(('end', (False, 'Spotify restarted. Check playback before resuming.')))
                return
            events.put(('state', state))
            try:
                action = commands.get(timeout=.8)
            except queue.Empty:
                action = None
            if stopping.is_set():
                break
            if action:
                try:
                    bus.command(owner, action)
                except RuntimeError:
                    events.put(('warning', 'Spotify did not accept that control. Try it in Spotify.'))
            state = bus.read()
        quiet = pause_before_return(bus, owner)
        events.put(('end', (quiet, '' if quiet else UNCERTAIN)))
    except RuntimeError as error:
        # A failed launch can return directly to local music. After a successful
        # launch, a lost session bus can leave Spotify playing independently.
        events.put(('end', (not (owner or launched), UNCERTAIN if owner or launched else str(error))))
    except Exception:
        events.put(('end', (False, 'Spotify is unavailable. Check the desktop app and audio.')))


class SpotifyMode(QObject):
    finished = Signal(bool, str)
    changed = Signal()
    warning = Signal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self.track = {}
        self.jam_qr = None
        self.jam_large = False
        self.cover = None
        self.url = ''
        self.reply = None
        self.network = None
        self.events = queue.SimpleQueue()
        self.commands = queue.Queue(6)
        self.stopping = threading.Event()
        self.timer = QTimer(self)
        self.timer.setInterval(75)
        self.timer.timeout.connect(self.receive)
        self.hint = 'Opening Spotify… Sign in on this computer if asked.'

    def start(self):
        self.timer.start()
        threading.Thread(target=session, args=(self.events, self.commands, self.stopping),
                         name='spotify-controls', daemon=True).start()

    def send(self, command):
        if not self.track or self.stopping.is_set():
            return
        try:
            self.commands.put_nowait(command)
        except queue.Full:
            self.warning.emit('Waiting for Spotify…')

    @property
    def jam_ready(self):
        return bool(self.track) and not self.stopping.is_set()

    def show_jam(self, link):
        if not self.jam_ready or not invite(link):
            return False
        try:
            # One pixel per module. The screen scales by an integer factor
            # after accounting for the window size and monitor pixel ratio.
            qr = QPixmap()
            if not qr.loadFromData(qr_png(link, 1), 'PNG'):
                return False
        except (ImportError, ValueError, OSError):
            return False
        self.jam_qr = qr
        self.changed.emit()
        return True

    def jam_action(self, action):
        if not self.jam_ready or self.jam_qr is None:
            return False
        if action == 'hide':
            self.jam_qr = None
        elif action not in ('large', 'small'):
            return False
        self.jam_large = action == 'large'
        self.changed.emit()
        return True

    def clear_session(self):
        self.track = {}
        self.jam_large = False
        self.jam_qr = None
        self.set_art('')

    def leave(self):
        if self.stopping.is_set():
            return
        self.hint = 'Returning to your local music…'
        self.stopping.set()
        try:
            self.commands.put_nowait(None)
        except queue.Full:
            pass
        self.clear_session()
        self.changed.emit()

    def receive(self):
        while not self.events.empty():
            kind, data = self.events.get()
            if kind == 'end':
                self.timer.stop()
                self.stopping.set()
                self.clear_session()
                self.finished.emit(*data)
                return
            if self.stopping.is_set():
                continue
            if kind == 'state':
                if data != self.track:
                    self.track = data
                    self.hint = GUIDE
                    self.set_art(data['art'])
                    self.changed.emit()
            elif kind == 'warning':
                self.warning.emit(data)

    def set_art(self, url):
        # Never follow arbitrary metadata URLs, local files or redirects.
        if self.url == url:
            return
        self.url = url
        self.cover = None
        if self.reply:
            old, self.reply = self.reply, None
            old.abort()
        if not ART_URL.fullmatch(url):
            return
        if self.network is None:
            self.network = QNetworkAccessManager(self)
        request = QNetworkRequest(QUrl(url))
        request.setTransferTimeout(6500)
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                             QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        reply = self.reply = self.network.get(request)
        reply.setReadBufferSize(MAX_ART + 1)
        reply.readyRead.connect(lambda: reply.abort() if reply.bytesAvailable() > MAX_ART else None)
        reply.finished.connect(lambda: self.art_ready(reply))

    def art_ready(self, reply):
        reply.deleteLater()
        if self.reply != reply:
            return
        self.reply = None
        if (reply.error() != QNetworkReply.NetworkError.NoError or
                reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute) != 200 or
                not 0 < reply.bytesAvailable() <= MAX_ART):
            return
        image = QPixmap()
        if image.loadFromData(reply.readAll(), 'JPEG'):
            self.cover = image
            self.changed.emit()
