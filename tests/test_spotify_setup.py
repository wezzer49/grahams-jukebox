"""Run setup offscreen with disposable settings and no live installs or sign-in."""
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QEventLoop, QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from sk_cabinet import DEFAULTS
from sk_config import defaults, load, save
from sk_jukebox import Jukebox
from sk_setup import Setup
import sk_spotify_setup as flow

K = Qt.Key


class InstallerTests(unittest.TestCase):
    def test_installer_is_present_verified_and_user_only(self):
        with patch.object(flow.platform, 'machine', return_value='x86_64'), \
                patch.object(flow.shutil, 'which', return_value='/usr/bin/flatpak'):
            args = flow.installer_command()
            self.assertEqual(args, ['/usr/bin/flatpak', 'install', '--user', '--assumeyes',
                                    '--noninteractive', '--from', str(flow.INSTALLER)])
            self.assertIn('Name=com.spotify.Client', flow.INSTALLER.read_text())
            self.assertIn('RuntimeRepo=https://dl.flathub.org/', flow.INSTALLER.read_text())
            with tempfile.TemporaryDirectory() as root, patch.object(flow, 'INSTALLER', Path(root) / 'fake'):
                with self.assertRaises(RuntimeError):
                    flow.installer_command()
                flow.INSTALLER.write_text('[Flatpak Ref]\nName=other')
                with self.assertRaises(RuntimeError):
                    flow.installer_command()

    def test_no_flatpak_or_unsupported_cpu_requires_no_changes(self):
        with patch.object(flow.shutil, 'which', return_value=None):
            with self.assertRaisesRegex(RuntimeError, 'Flatpak'):
                flow.installer_command()
        with patch.object(flow.platform, 'machine', return_value='armv7l'), \
                patch.object(flow.shutil, 'which', return_value='/usr/bin/flatpak'):
            with self.assertRaisesRegex(RuntimeError, 'Flatpak'):
                flow.installer_command()


class SetupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(['opt-in', '-platform', 'offscreen'])

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state = root / 'settings.json'
        self.cfg, self.bindings = defaults()
        self.cfg.update(roots=[str(root)], demo=True, fullscreen=False,
                        cabinet=DEFAULTS | {'Select': int(K.Key_X), 'Next page': int(K.Key_D),
                                            'Previous page': int(K.Key_A)})
        self.detect = self.enterContext(patch.object(flow, 'detect', return_value=('installed', ['/bin/spotify'])))
        self.enterContext(patch('sk_wifi.Network'))
        self.command = self.enterContext(patch.object(flow, 'installer_command', return_value=[
            sys.executable, '-B', '-c', 'pass']))
        self.launch = self.enterContext(patch.object(flow.QProcess, 'startDetached', return_value=(True, 123)))
        self.bus = self.enterContext(patch('sk_mpris.SpotifyBus')).return_value
        self.bus.read.return_value = None

    def wait(self, test):
        end = time.monotonic() + 4
        while not test():
            if time.monotonic() > end:
                self.fail('Timed out waiting for Spotify setup')
            loop = QEventLoop()
            QTimer.singleShot(15, loop.quit)
            loop.exec()

    def wizard(self, stage='installed', standalone=False):
        w = Setup(self.cfg, self.bindings, first=not standalone, silent=True, start=4 if standalone else 3)
        w.show()
        self.addCleanup(self.close, w)
        if not standalone:
            w.go.click()
        self.wait(lambda: w.spotify.stage == stage)
        return w

    def close(self, widget):
        widget.close()
        widget.deleteLater()
        QTest.qWait(8)

    def press(self, *keys):
        for key in keys:
            QTest.keyClick(self.app.focusWidget(), key)
            self.app.processEvents()

    def test_skip_is_default_and_persists_without_touching_spotify(self):
        w = self.wizard()
        self.assertEqual(w.counter.text(), 'Step 5 of 5')
        self.assertEqual(self.app.focusWidget(), w.go)
        self.press(K.Key_X)
        self.assertEqual(w.result(), 1)
        self.assertTrue(w.config['setup_done'])
        self.assertFalse(w.config['spotify_enabled'])
        save(self.state, w.config, [])
        self.assertEqual(load(self.state)[0], w.config)
        self.command.assert_not_called()
        self.launch.assert_not_called()
        self.bus.read.assert_not_called()

    def test_existing_spotify_reuses_window_and_requires_confirmation(self):
        self.bus.read.return_value = dict(owner=':42.8', title='Do not store me')
        w = self.wizard()
        self.press(K.Key_D, K.Key_X)
        self.wait(lambda: w.spotify.stage == 'signin')
        self.bus.command.assert_called_once_with(':42.8', 'Raise')
        self.launch.assert_not_called()
        self.command.assert_not_called()
        self.assertFalse(w.config['spotify_enabled'])
        self.press(K.Key_X)
        self.wait(lambda: not w.isVisible())
        self.assertTrue(w.config['spotify_enabled'])
        self.assertTrue(w.config['setup_done'])
        save(self.state, w.config, [])
        self.assertTrue(load(self.state)[0]['spotify_enabled'])
        self.assertNotIn('Do not store me', self.state.read_text())

    def test_install_then_open_foreground_and_validate_controls(self):
        self.detect.return_value = ('available', self.command.return_value)
        w = self.wizard('available')
        self.assertIn('Install', w.spotify.action.text())
        w.spotify.action.click()
        self.wait(lambda: w.spotify.stage == 'signin')
        self.launch.assert_called_once_with(sys.executable, ['run', 'com.spotify.Client'])
        w.spotify.confirm.click()
        self.wait(lambda: w.spotify.stage == 'error')
        self.assertIn('responding', w.spotify.status.text())
        self.assertFalse(w.config['spotify_enabled'])
        self.detect.return_value = ('installed', ['/bin/spotify'])
        w.spotify.action.click()
        self.wait(lambda: w.spotify.stage == 'installed')
        w.spotify.action.click()
        self.wait(lambda: w.spotify.stage == 'signin')
        self.bus.read.return_value = dict(owner=':1.9')
        w.spotify.confirm.click()
        self.wait(lambda: not w.isVisible())
        self.assertTrue(w.config['spotify_enabled'])

    def test_skip_cancels_pending_install_without_opening_client(self):
        self.command.return_value[-1] = 'import time; time.sleep(20)'
        self.detect.return_value = ('available', self.command.return_value)
        w = self.wizard('available')
        w.spotify.action.click()
        self.assertTrue(w.spotify.timeout.isActive())
        w.go.click()
        self.assertFalse(w.isVisible())
        self.assertTrue(w.config['setup_done'])
        self.assertFalse(w.config['spotify_enabled'])
        self.assertIsNone(w.spotify.process)
        self.assertFalse(w.spotify.timeout.isActive())
        self.launch.assert_not_called()

    def test_install_failure_timeout_and_back(self):
        self.command.return_value[-1] = 'raise SystemExit(1)'
        self.detect.return_value = ('available', self.command.return_value)
        w = self.wizard('available')
        w.spotify.action.click()
        self.wait(lambda: w.spotify.stage == 'error')
        self.assertIn('failed', w.spotify.status.text())
        self.command.return_value[-1] = 'import time; time.sleep(20)'
        w.spotify.action.click()
        self.wait(lambda: w.spotify.stage == 'available')
        w.spotify.action.click()
        w.spotify.timed_out()
        self.assertIn('timed out', w.spotify.status.text())
        w.back.click()
        self.assertEqual(w.stack.currentIndex(), 3)
        self.assertFalse(w.config['setup_done'])
        self.launch.assert_not_called()

    def test_missing_dependency_skip_and_existing_setup_turn_off(self):
        self.detect.side_effect = RuntimeError('No Flatpak available.')
        w = self.wizard('error')
        self.assertIn('Flatpak', w.spotify.status.text())
        w.go.click()
        self.assertFalse(w.config['spotify_enabled'])
        self.cfg['spotify_enabled'] = True
        w = self.wizard('error', standalone=True)
        self.assertEqual(w.go.text(), 'Keep Spotify')
        self.assertTrue(w.spotify.off.isVisible())
        w.spotify.off.click()
        self.assertEqual(w.config, self.cfg | {'spotify_enabled': False})
        self.assertFalse(w.config['setup_done'])

    def test_existing_cabinets_upgrade_and_explicit_off_wins(self):
        self.state.write_text(json.dumps({'setup_done': True}))
        self.assertTrue(load(self.state)[0]['spotify_enabled'])
        self.state.write_text(json.dumps({'setup_done': True, 'spotify_enabled': False}))
        self.assertFalse(load(self.state)[0]['spotify_enabled'])

    def test_local_startup_leaves_spotify_off_until_enabled_with_f8(self):
        self.cfg['setup_done'] = True
        save(self.state, self.cfg, [])
        box = Jukebox(self.state, silent=True)
        box.startup()
        self.addCleanup(self.close, box)
        self.wait(lambda: box.worker is None)
        self.assertFalse(box.config['spotify_enabled'])
        self.detect.assert_not_called()
        self.command.assert_not_called()
        self.launch.assert_not_called()
        self.bus.read.assert_not_called()
        self.bus.read.return_value = dict(owner=':19.1')
        def check_step():
            w = self.app.activeModalWidget()
            if isinstance(w, Setup):
                if w.spotify.stage == 'installed':
                    w.spotify.action.click()
                if w.spotify.stage == 'signin':
                    w.spotify.confirm.click()
        timer = QTimer(box)
        timer.timeout.connect(check_step)
        timer.start(50)
        QTimer.singleShot(2500, box, lambda: self.app.activeModalWidget() and self.app.activeModalWidget().reject())
        self.press(K.Key_F8)
        timer.stop()
        self.assertTrue(box.config['spotify_enabled'])
        self.command.assert_not_called()
        self.launch.assert_not_called()
        self.assertEqual(load(self.state)[0], self.cfg | {'spotify_enabled': True})
        self.assertIsNone(box.spotify)
