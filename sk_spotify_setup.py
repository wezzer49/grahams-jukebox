"""Optional Spotify installation and sign-in for the local cabinet wizard."""
import hashlib
import platform
import queue
import shutil
import threading

from PySide6.QtCore import QProcess, Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QHBoxLayout, QProgressBar, QVBoxLayout, QWidget

from sk_config import BASE
from sk_wifi import button, label


INSTALLER = BASE / 'com.spotify.Client.flatpakref'
# Flathub's stable installation reference contains its repository signing key.
REFERENCE_SHA256 = '3d95ea39a1aaeeea40627236e3d34a0d3c14587e170086e2c356a58d55304f92'
TIMEOUT_MS = 15 * 60 * 1000


def installer_command():
    flatpak = shutil.which('flatpak')
    if not flatpak or platform.machine().lower() not in ('x86_64', 'amd64'):
        raise RuntimeError('Automatic installation needs Flatpak on 64-bit Intel or AMD Linux. '
                           'Install Spotify from your software centre, then check again.')
    try:
        valid = INSTALLER.is_file() and hashlib.sha256(INSTALLER.read_bytes()).hexdigest() == REFERENCE_SHA256
    except OSError:
        valid = False
    if not valid:
        raise RuntimeError('The Spotify installer is missing or changed. Extract the NUC package again.')
    return [flatpak, 'install', '--user', '--assumeyes', '--noninteractive', '--from', str(INSTALLER)]


def detect():
    """Only inspect local software. Reaching this page must never start Spotify."""
    try:
        from gi.repository import Gio
        from sk_spotify import desktop_command
    except (ImportError, ValueError):
        raise RuntimeError('Spotify controls need PyGObject, Gio and Qt Network. '
                           'You can skip this step and play local music.') from None
    command = desktop_command()
    if command:
        return 'installed', command
    return 'available', installer_command()


def open_client(command):
    from sk_mpris import SpotifyBus
    bus = SpotifyBus()
    running = bus.read()
    if running:
        try:
            bus.command(running['owner'], 'Raise')
        except RuntimeError:
            # Some desktop clients leave raising the window to the compositor.
            pass
    return ('signin' if running else 'launch'), command


def check_controls():
    """The user confirms sign-in. MPRIS can confirm connectivity, not identity."""
    from sk_mpris import SpotifyBus
    if not SpotifyBus().read():
        raise RuntimeError('Spotify is not responding yet. Finish signing in, leave the app open and try again.')
    return 'ready', None


def run_job(output, task, args):
    try:
        output.put(task(*args))
    except RuntimeError as error:
        output.put(('error', str(error)))
    except Exception:
        output.put(('error', 'Could not reach Spotify. Check the desktop app or skip this step.'))


class SpotifySetup(QWidget):
    """No login form, credentials or automatic install on navigation."""
    selected = Signal(bool)

    def __init__(self, enabled):
        super().__init__()
        self.enabled = enabled
        self.process = None
        self.results = None
        self.command = []
        self.stage = 'idle'
        self.poll = QTimer(self)
        self.poll.setInterval(75)
        self.poll.timeout.connect(self.receive)
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self.timed_out)

        body = QHBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(24)
        self.preview = label()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setFixedWidth(310)
        body.addWidget(self.preview)
        col = QVBoxLayout()
        col.setSpacing(12)
        body.addLayout(col, 1)
        col.addStretch()
        col.addWidget(label('Spotify Connect', 'section'))
        col.addWidget(label('Pick songs on your phone. The jukebox shows the artwork and plays through your speakers.'))
        col.addWidget(label('You’ll need internet and a Spotify account.', 'step'))
        col.addWidget(label('Sign in to Spotify on this computer using the same account as your phone. '
                            'You may need a keyboard and mouse. The jukebox never asks for your password.'))
        self.status = label()
        col.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setFixedHeight(6)
        self.progress.setTextVisible(False)
        self.progress.setStyleSheet('QProgressBar {background:#334052;border:0;} '
                                    'QProgressBar::chunk {background:#49e18c;}')
        col.addWidget(self.progress)
        row = QHBoxLayout()
        self.action = button('Check again', self.act)
        self.action.setObjectName('spotifyAction')
        self.confirm = button('I’ve signed in', self.confirm_login)
        self.confirm.setObjectName('spotifyAction')
        self.off = button('Turn off Spotify', lambda: self.selected.emit(False))
        for widget in (self.action, self.confirm, self.off):
            row.addWidget(widget)
        row.addStretch()
        col.addLayout(row)
        col.addStretch()

    def begin(self):
        pix = QPixmap(str(BASE / 'Setup previews' / 'Spotify.png'))
        if pix.isNull():
            self.preview.hide()
        else:
            self.preview.setPixmap(pix.scaledToWidth(310, Qt.TransformationMode.SmoothTransformation))
        self.job(detect, 'Checking this computer for Spotify…')

    def display(self, stage, message, action=''):
        self.stage = stage
        self.status.setText(message)
        self.status.setStyleSheet('color: #ffbdad;' if stage == 'error' else 'color: #a7e6c8;')
        self.action.setObjectName('action' if stage == 'signin' else 'spotifyAction')
        self.action.style().unpolish(self.action)
        self.action.style().polish(self.action)
        self.action.setText(action)
        self.action.setVisible(bool(action))
        self.off.setVisible(self.enabled and stage not in ('signin', 'busy', 'installing'))
        self.confirm.setVisible(stage == 'signin')
        self.progress.setVisible(stage in ('busy', 'installing'))

    def job(self, task, message, *args):
        self.display('busy', message)
        self.results = queue.SimpleQueue()
        self.poll.start()
        threading.Thread(target=run_job, args=(self.results, task, args),
                         name='spotify-setup', daemon=True).start()

    def receive(self):
        if self.results is None or self.results.empty():
            return
        stage, value = self.results.get()
        self.results = None
        self.poll.stop()
        if stage == 'ready':
            self.selected.emit(True)
        elif stage == 'error':
            self.display('error', value, 'Check again')
        else:
            self.command = value
            if stage == 'launch':
                # Only launch if the user is still on the opt-in page.
                if not QProcess.startDetached(value[0], value[1:])[0]:
                    self.display('error', 'Could not open Spotify. Try the Linux app menu.', 'Check again')
                    return
                stage = 'signin'
            if stage == 'available':
                self.display(stage, 'Setup downloads the community package from Flathub and adds '
                             'Flathub as a software source for this user if needed.',
                             'Install and open Spotify')
            elif stage == 'installed':
                self.display(stage, 'Spotify is already installed. Open it to sign in or check your account.',
                             'Open Spotify')
            elif stage == 'signin':
                self.display(stage, 'Use Spotify or your browser to sign in. Press Alt+Tab to switch '
                             'windows, then come back here and confirm to finish.', 'Reopen Spotify')
                self.confirm.setFocus()

    def act(self):
        if self.stage == 'available':
            self.install()
        elif self.stage in ('installed', 'signin'):
            self.job(open_client, 'Opening Spotify for sign-in…', self.command)
        elif self.stage == 'error':
            self.begin()

    def confirm_login(self):
        if self.stage == 'signin':
            self.job(check_controls, 'Checking Spotify playback controls…')

    def install(self):
        if self.stage != 'available' or self.process is not None:
            return
        try:
            command = installer_command()
        except RuntimeError as error:
            self.display('error', str(error), 'Check again')
            return
        self.display('installing', 'Downloading Spotify and its runtime. This can take several minutes. '
                     'Leaving this step cancels the download. Installed components may remain.')
        proc = self.process = QProcess(self)
        proc.setStandardOutputFile(QProcess.nullDevice())
        proc.setStandardErrorFile(QProcess.nullDevice())
        proc.setStandardInputFile(QProcess.nullDevice())
        proc.finished.connect(lambda code, status: self.installed(
            proc, code == 0 and status == QProcess.ExitStatus.NormalExit))
        proc.errorOccurred.connect(lambda error: self.installed(proc, False)
                                   if error == QProcess.ProcessError.FailedToStart else None)
        self.timeout.start(TIMEOUT_MS)
        proc.start(command[0], command[1:])

    def installed(self, proc, ok):
        if proc is not self.process:
            return
        self.timeout.stop()
        self.process = None
        proc.deleteLater()
        if not ok:
            self.display('error', 'Installation failed. Check your internet connection and disk space, '
                         'then try again or skip Spotify.', 'Check again')
            return
        from sk_spotify import FLATPAK
        self.job(open_client, 'Spotify installed. Opening it for sign-in…', [proc.program(), 'run', FLATPAK])

    def timed_out(self):
        self.shutdown()
        self.display('error', 'The download timed out. Check your connection or skip Spotify.', 'Check again')

    def shutdown(self):
        self.poll.stop()
        self.results = None
        self.timeout.stop()
        proc, self.process = self.process, None
        if proc:
            proc.terminate()
            if not proc.waitForFinished(350):
                proc.kill()
                proc.waitForFinished(350)
            proc.deleteLater()
