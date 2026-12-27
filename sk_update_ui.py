"""Manual player updates, independent of playback and unsaved settings."""
import queue
import threading

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMessageBox, QProgressBar,
                               QPushButton, QVBoxLayout, QWidget)

import sk_update
from sk_update_source import REPO


def _work(results, action, *args):
    """Only pass plain Python objects between the worker and the dialog."""
    try:
        result = action(*args)
    except sk_update.UpdateError as exc:
        results.put((None, str(exc) or 'Please try again.'))
    except Exception:
        results.put((None, 'Please try again. The current player can still be used.'))
    else:
        results.put((result, ''))


def _label(text='', heading=False):
    label = QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setProperty('heading' if heading else 'muted', True)
    label.setText(text)
    return label


def _button(text, callback):
    button = QPushButton(text)
    button.setAutoDefault(False)
    button.clicked.connect(callback)
    return button


class UpdatePanel(QWidget):
    applying = Signal(bool)
    restart_requested = Signal()

    def __init__(self):
        super().__init__()
        self.installing = False
        self.offer = None
        self.results = queue.SimpleQueue()
        self.poll = QTimer(self)
        self.poll.setInterval(75)
        self.poll.timeout.connect(self._receive)

        page = QVBoxLayout(self)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(10)
        page.addWidget(_label('Player updates', True))
        self.version = _label()
        page.addWidget(self.version)
        page.addWidget(_label(f'GitHub  ·  {REPO}'))
        page.addSpacing(8)
        self.status = _label('Check for a newer version', True)
        self.detail = _label('You can keep listening while the player checks GitHub.')
        page.addWidget(self.status)
        page.addWidget(self.detail)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setFixedHeight(5)
        self.progress.setStyleSheet('QProgressBar { border: none; background: #121820; }'
                                    'QProgressBar::chunk { background: #efb754; }')
        self.progress.hide()
        page.addWidget(self.progress)
        self.check = _button('Check for updates', self._check)
        self.install = _button('Install update', self._install)
        self.restart = _button('Restart player', self._restart)
        self.restore = _button('Restore previous version…', self._restore)
        actions = QHBoxLayout()
        for button in (self.install, self.restart, self.check):
            actions.addWidget(button)
        actions.addStretch()
        page.addLayout(actions)
        page.addWidget(self.restore, alignment=Qt.AlignmentFlag.AlignLeft)
        page.addStretch()
        page.addWidget(_label('Updates keep your music and settings. Changes take effect '
                              'the next time the player starts.'))

    def showEvent(self, event):
        super().showEvent(event)
        if self.version.text():
            return
        try:
            self.version.setText(f'Running  ·  {sk_update.current_version()}')
            pending = sk_update.pending_update()
            if pending:
                self._ready()
            else:
                self.install.hide()
                self.restart.hide()
                self.restore.setVisible(sk_update.can_rollback())
        except (OSError, sk_update.UpdateError):
            self.status.setText('Updates unavailable')
            self.detail.setText('Could not read the installed version. Check the player folder.')
            for button in (self.check, self.install, self.restart, self.restore):
                button.hide()

    def _ready(self):
        self.status.setText('Ready to restart')
        self.detail.setText('Restart the player now or keep listening and restart later.')
        self.restart.show()
        self.install.hide()
        self.check.hide()
        self.restore.hide()

    def _check(self):
        self.offer = None
        self.install.hide()
        self._start('Checking GitHub…', sk_update.check_update)

    def _install(self):
        if self.offer:
            self._start('Preparing update…', sk_update.install_update, self.offer, installing=True)

    def _restore(self):
        if self._confirm('Restore previous version?',
                         'The previous player version will run on the next start. '
                         'Your music and settings will stay in place.'):
            self._start('Restoring previous version…', sk_update.rollback, installing=True)

    def _confirm(self, title, text):
        choice = QMessageBox.StandardButton
        return QMessageBox.question(self, title, text, choice.Yes | choice.Cancel, choice.Cancel) == choice.Yes

    def _restart(self):
        if self._confirm('Restart player?',
                         'Save these settings and restart the player now? '
                         'This stops playback and clears the queue.'):
            self.restart_requested.emit()

    def _start(self, status, action, *args, installing=False):
        if self.poll.isActive():
            return
        self.installing = installing
        if installing:
            self.applying.emit(True)
        self.status.setText(status)
        self.detail.setText('Please leave the player on.' if installing else 'Playback continues as usual.')
        self.progress.show()
        # Disabling the focused button would move Enter to the setup wizard.
        self.setFocus()
        for button in (self.check, self.install, self.restore):
            button.setEnabled(False)
        self.poll.start()
        threading.Thread(target=_work, args=(self.results, action, *args),
                         name='jukebox-updates', daemon=True).start()

    def _receive(self):
        try:
            result, error = self.results.get_nowait()
        except queue.Empty:
            return
        self.poll.stop()
        self.progress.hide()
        for button in (self.check, self.install, self.restore):
            button.setEnabled(True)
        changed = self.installing
        if changed:
            self.installing = False
            self.applying.emit(False)
        if error:
            self.status.setText('Update failed' if changed else 'Could not check for updates')
            self.detail.setText(error)
        elif changed:
            self._ready()
        elif result.changes:
            self.offer = result
            self.status.setText(f'Update available  ·  {result.revision[:9]}')
            self.detail.setText(result.summary)
            self.install.show()
        else:
            self.status.setText('Your player is up to date')
            self.detail.setText(f'GitHub  ·  {result.revision[:9]}')
        if self.hasFocus():
            if changed and not error:
                self.restart.setFocus()
            elif self.offer and not error:
                self.install.setFocus()
            else:
                self.check.setFocus()
