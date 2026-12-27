"""Exercise the actual SK player and a fake desktop Spotify client offscreen."""
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch, Mock

from PySide6.QtCore import Qt, QPoint, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from sk_cabinet import DEFAULTS
from sk_config import defaults, save, load
from sk_jukebox import Jukebox
from sk_options import Options
import sk_spotify as spotify

K = Qt.Key


class Desktop:
    def __init__(self):
        self.data = dict(owner=':42.8', state='Playing', title='Night Drive', artist='Example',
                         album='Screen test', art='', duration=182000, position=5000)
        self.commands = []

    def read(self):
        return self.data.copy() if self.data else None

    def command(self, owner, action):
        assert self.data['owner'] == owner
        self.commands.append(action)
        if action == 'PlayPause':
            self.data['state'] = 'Paused' if self.data['state'] == 'Playing' else 'Playing'
        elif action == 'Pause':
            self.data['state'] = 'Paused'
        else:
            self.data['title'] = action + ' song'


class ModeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(['spotify-tests', '-platform', 'offscreen'])

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state = root / 'settings.json'
        cfg, _ = defaults()
        cfg.update(roots=[str(root)], demo=True, fullscreen=False, restore=True, spotify_enabled=True)
        save(self.state, cfg, [])
        self.client = Desktop()
        self.enterContext(patch.object(spotify, 'SpotifyBus', return_value=self.client))
        self.launch = self.enterContext(patch.object(spotify, 'launch'))
        self.box = box = Jukebox(self.state, silent=True)
        self.addCleanup(self.close)
        box.resize(1280, 1024)
        box.show()
        self.wait(lambda: box.worker is None)

    def close(self):
        self.box.close()
        self.wait(lambda: not self.box.worker and not self.box.spotify)
        self.box.deleteLater()
        QTest.qWait(8)

    def wait(self, test):
        end = time.monotonic() + 5
        while not test():
            if time.monotonic() > end:
                self.fail('Timed out. ' + self.box.message)
            QTest.qWait(15)

    def press(self, *keys):
        for key in keys:
            QTest.keyClick(self.box, key)
        self.app.processEvents()

    def queue_album(self):
        QTest.keyClicks(self.box, '0100')
        self.press(K.Key_Enter)
        self.wait(lambda: self.box.audio.position > 100)
        self.assertEqual(self.box.queue, [(0, 1), (0, 2)])

    def active(self):
        self.wait(lambda: self.box.spotify and self.box.spotify.track)
        track = self.box.spotify.track
        self.assertEqual((track['artist'], track['title']), ('Example', 'Night Drive'))
        self.assertFalse(self.box.grab().isNull())

    def test_long_clear_protects_local_queue_and_nine_is_a_digit_on_return(self):
        b = self.box
        self.queue_album()
        self.press(K.Key_F8)
        self.active()
        b.hold_clear.setInterval(40)
        QTest.keyPress(b, K.Key_C)
        self.wait(lambda: not b.hold_clear.isActive())
        QTest.keyRelease(b, K.Key_C)
        self.assertIsNotNone(b.spotify)
        self.assertEqual(b.queue, [(0, 1), (0, 2)])
        self.press(K.Key_9)
        self.assertIsNotNone(b.spotify)
        self.assertEqual(b.digits, '')
        self.assertEqual(self.client.commands, [])
        self.press(K.Key_C)
        self.wait(lambda: not b.spotify)
        self.assertEqual(b.queue, [(0, 1), (0, 2)])
        self.assertEqual(b.digits, '')
        QTest.keyPress(b, K.Key_9)
        self.assertEqual(b.digits, '9')
        QTest.keyRelease(b, K.Key_9)
        self.assertEqual(b.digits, '9')

    def test_learned_controls_hold_zero_and_resume_in_place(self):
        b = self.box
        self.queue_album()
        b.config['cabinet'] = DEFAULTS | {'Select': int(K.Key_X), 'Previous page': int(K.Key_A),
                                         'Next page': int(K.Key_D), 'Clear': int(K.Key_Backspace),
                                         '0': int(K.Key_Z)}
        b.keyboard()
        b.hold_zero.setInterval(45)
        self.press(K.Key_Z)
        self.assertEqual(b.digits, '0')
        self.press(K.Key_Backspace)
        QTest.keyPress(b, K.Key_Z)
        self.active()
        QTest.keyRelease(b, K.Key_Z)
        self.assertTrue(b.audio.paused)
        pos = b.audio.position
        self.press(K.Key_A, K.Key_D, K.Key_X)
        self.wait(lambda: b.spotify.track['state'] == 'Paused')
        self.assertEqual(self.client.commands, ['Previous', 'Next', 'PlayPause'])
        self.press(K.Key_1, K.Key_R, K.Key_N, K.Key_Z, K.Key_X)
        self.wait(lambda: self.client.data['state'] == 'Playing')
        self.assertEqual(b.audio.position, pos)
        self.assertEqual(b.queue, [(0, 1), (0, 2)])
        self.assertFalse(b.random_on)
        self.press(K.Key_Backspace)
        self.wait(lambda: not b.spotify)
        self.assertEqual(self.client.commands[-1], 'Pause')
        self.assertFalse(b.audio.paused)
        self.assertEqual(b.current, (0, 0))
        self.assertGreaterEqual(b.audio.position, pos)
        self.assertEqual(b.digits, '')
        self.launch.assert_not_called()

    def test_keyboard_transport_and_mouse_return_keep_local_playback_paused(self):
        b = self.box
        self.queue_album()
        self.press(K.Key_P)
        self.assertTrue(b.audio.paused)
        volume = b.config['volume']
        self.press(K.Key_F8)
        self.active()
        with patch.object(b, 'refresh', wraps=b.refresh) as refresh:
            self.press(K.Key_R, K.Key_F5, K.Key_PageUp)
            refresh.assert_not_called()
        self.assertEqual(b.config['volume'], volume)
        self.assertFalse(b.random_on)
        self.press(K.Key_Left, K.Key_Right, K.Key_P)
        self.wait(lambda: b.spotify.track['state'] == 'Paused')
        self.assertEqual(b.spotify.track['title'], 'Next song')
        self.assertEqual(self.client.commands, ['Previous', 'Next', 'PlayPause'])
        QTest.mouseClick(b, Qt.MouseButton.LeftButton, pos=QPoint(1100, 60))
        self.wait(lambda: not b.spotify)
        self.assertTrue(b.audio.paused)
        self.assertEqual(b.current, (0, 0))
        self.assertEqual(b.queue, [(0, 1), (0, 2)])
        self.press(K.Key_Left)
        self.assertEqual(self.client.commands, ['Previous', 'Next', 'PlayPause'])
        self.assertNotIn('Night Drive', self.state.read_text())

    def test_failed_launch_resumes_and_warns_on_screen(self):
        self.queue_album()
        self.client.data = None
        self.launch.side_effect = RuntimeError('Install Spotify first.')
        self.press(K.Key_F8)
        self.wait(lambda: not self.box.spotify)
        self.launch.assert_called_once()
        self.assertFalse(self.box.audio.paused)
        self.assertIn('Install Spotify', self.box.message)

    def test_options_opens_local_settings_without_starting_setup_again(self):
        self.press(K.Key_F8)
        self.active()
        mode = self.box.spotify
        controls = []

        def dismiss():
            dialog = self.app.activeModalWidget()
            if isinstance(dialog, Options):
                controls.append((dialog.setup_button.isVisible(), dialog.spotify_button.isVisible()))
            if dialog:
                dialog.reject()

        QTimer.singleShot(60, self.box, dismiss)
        self.press(K.Key_O)
        self.assertEqual(controls, [(False, False)])
        self.assertIs(self.box.spotify, mode)
        self.assertEqual(self.client.commands, [])
        self.launch.assert_not_called()

    def test_options_launch_mouse_transport_and_unexpected_disconnect(self):
        track, self.client.data = self.client.data, None
        self.launch.side_effect = lambda: setattr(self.client, 'data', track)
        QTimer.singleShot(60, lambda: self.app.activeModalWidget().spotify_button.click())
        self.press(K.Key_O)
        self.active()
        self.launch.assert_called_once()
        QTest.mouseClick(self.box, Qt.MouseButton.LeftButton, pos=QPoint(925, 653))
        self.wait(lambda: self.client.commands == ['PlayPause'])
        self.client.data = None
        self.wait(lambda: not self.box.spotify)
        self.assertIn('closed', self.box.message)

    def test_failed_pause_does_not_mix_music(self):
        self.queue_album()
        self.press(K.Key_F8)
        self.active()
        self.client.command = Mock(side_effect=RuntimeError('No player'))
        self.press(K.Key_C)
        self.wait(lambda: not self.box.spotify)
        self.assertTrue(self.box.audio.paused)
        self.assertIn('Check Spotify', self.box.message)
        self.assertEqual(self.box.current, (0, 0))

    def test_close_while_streaming_preserves_the_queue(self):
        self.queue_album()
        self.press(K.Key_F8)
        self.active()
        self.box.close()
        self.wait(lambda: not self.box.isVisible())
        self.assertEqual(self.client.commands, ['Pause'])
        self.assertEqual(len(load(self.state)[2]), 3)

    def test_explicit_start_in_spotify_mode_without_autoplay(self):
        self.client.data.update(state='Stopped', title='', album='', artist='', duration=0)
        self.box.startup(spotify=True)
        self.wait(lambda: self.box.spotify and self.box.spotify.track)
        self.assertFalse(self.client.commands)
        self.assertFalse(self.box.grab().isNull())
        self.press(K.Key_F8)
        self.wait(lambda: not self.box.spotify)
        self.assertFalse(self.client.commands)

    def test_artwork_policy_rejects_non_spotify_sources(self):
        mode = spotify.SpotifyMode(self.box)
        with patch.object(spotify, 'QNetworkAccessManager') as network:
            for url in ('file:///tmp/test.jpg', 'http://localhost/', 'https://i.scdn.co.evil/image/abc',
                        'https://i.scdn.co/image/' + 'a'*40 + '?data=1'):
                mode.set_art(url)
            network.assert_not_called()
            mode.set_art('https://i.scdn.co/image/' + 'a'*40)
            old = mode.reply
            network.return_value.get.assert_called_once()
            mode.set_art('')
            old.abort.assert_called_once()
            mode.art_ready(old)
            self.assertIsNone(mode.cover)


class LauncherTests(unittest.TestCase):
    def test_minimised_native_and_flatpak_launch(self):
        with patch.object(spotify, 'QProcess') as proc, patch.object(spotify.shutil, 'which') as which, \
                patch.object(spotify.subprocess, 'run') as check:
            proc.startDetached.return_value = (True, 123)
            which.return_value = '/bin/spotify'
            spotify.launch()
            proc.startDetached.assert_called_with('/bin/spotify', ['--minimized'])
            which.side_effect = lambda name: '/bin/flatpak' if name == 'flatpak' else None
            check.return_value.returncode = 0
            spotify.launch()
            proc.startDetached.assert_called_with('/bin/flatpak', ['run', 'com.spotify.Client', '--minimized'])
            check.return_value.returncode = 1
            with self.assertRaisesRegex(RuntimeError, 'Install Spotify'):
                spotify.launch()
