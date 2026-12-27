"""Exercise the real player and startup lifecycle without using desktop audio."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import Mock, PropertyMock, patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from sk_audio import Audio
from sk_config import defaults, load, save
from sk_greeting import greeting_path
from sk_jukebox import Jukebox
from sk_routing import AudioRoute


class GreetingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(['startup', '-platform', 'offscreen'])

    def setUp(self):
        self.enterContext(patch.dict(os.environ, SK_JUKEBOX_SILENT='1'))
        self.state = Path(self.enterContext(TemporaryDirectory())) / 'settings.json'
        config, _ = defaults()
        config.update(roots=[], demo=True, setup_done=True, fullscreen=False, volume=95)
        save(self.state, config, [])
        self.box = box = Jukebox(self.state, silent=True)
        self.addCleanup(self.close)
        self.wait(lambda: box.worker is None)
        self.voice = box.greeting
        self.speaker = Mock()
        self.speaker.id.return_value = b'usb'

    def close(self):
        self.wait(lambda: self.box.worker is None)
        self.box.close()
        self.box.deleteLater()
        QTest.qWait(8)

    def wait(self, condition):
        end = time.monotonic() + 6
        while not condition():
            if time.monotonic() > end:
                self.fail('Timed out waiting for the player')
            QTest.qWait(15)

    def simulated_audio(self):
        self.enterContext(patch.object(Audio, 'has_output', new_callable=PropertyMock, return_value=True))
        self.route = self.enterContext(patch.object(self.box.route, 'ready_device', return_value=self.speaker))
        self.effect = self.enterContext(patch('sk_audio.Audio'))

    def test_selected_greeting_once_with_saved_queue_and_late_speaker(self):
        self.simulated_audio()
        self.box.config['greeting'] = 'welcome'
        self.box.queue = [(0, 0), (0, 1)]
        self.route.return_value = None
        self.box.startup(nuc=True)
        self.voice.check()
        self.assertTrue(self.voice.isActive())
        self.effect.assert_not_called()
        self.route.return_value = self.speaker
        self.voice.check()
        self.effect.assert_not_called()
        self.voice.check()
        sound = self.effect.return_value
        sound.set_volume.assert_called_once_with(30)
        sound.set_output.assert_called_once_with(self.speaker)
        sound.play.assert_called_once_with(greeting_path('welcome'))
        sound.finished.connect.call_args.args[0]()
        self.box.audio.output_changed.emit(self.speaker)
        self.box.startup(nuc=True)
        self.assertFalse(self.voice.isActive())
        self.assertIsNone(self.voice.sample)
        self.effect.assert_called_once()
        self.assertEqual(self.box.queue, [(0, 0), (0, 1)])
        self.assertIsNone(self.box.current)

    def test_pending_greeting_expires_without_touching_music(self):
        self.simulated_audio()
        self.box.startup()
        self.voice.deadline = 0
        self.voice.check()
        self.assertFalse(self.voice.isActive())
        self.effect.assert_not_called()

    def test_first_key_cancels_pending_greeting_and_still_opens_album(self):
        self.simulated_audio()
        self.box.startup()
        self.assertTrue(self.voice.isActive())
        QTest.keyClick(self.box, Qt.Key.Key_0)
        QTest.keyClick(self.box, Qt.Key.Key_1)
        self.assertFalse(self.voice.isActive())
        self.assertEqual(self.box.mode, 'full')
        self.effect.assert_not_called()

    def test_music_takes_priority_over_speaking(self):
        self.simulated_audio()
        self.box.config['volume'] = 12
        self.box.startup()
        self.voice.check()
        self.voice.check()
        self.effect.return_value.set_volume.assert_called_once_with(12)
        self.box.add([(0, 0)])
        self.assertIsNone(self.voice.sample)
        self.effect.return_value.stop.assert_called_once_with()
        self.assertEqual(self.box.current, (0, 0))

    def test_no_speech_during_setup_or_spotify(self):
        self.simulated_audio()
        with patch.object(self.box, 'setup') as setup, patch.object(self.box, 'enter_spotify') as spotify:
            self.box.config['setup_done'] = False
            self.box.startup(nuc=True)
            self.wait(lambda: setup.called)
            self.box.startup(spotify=True)
            self.wait(lambda: spotify.called)
        self.assertFalse(self.voice.isActive())
        self.effect.assert_not_called()

    def test_silent_launch(self):
        self.box.startup()
        self.assertFalse(self.voice.isActive())

    def test_muted_launch(self):
        self.simulated_audio()
        self.box.config['volume'] = 0
        self.box.startup()
        self.assertFalse(self.voice.isActive())

    def test_off_and_invalid_settings(self):
        self.simulated_audio()
        self.box.config['greeting'] = 'off'
        self.box.startup()
        self.assertFalse(self.voice.isActive())
        self.assertIsNone(greeting_path('off'))
        self.assertIsNone(greeting_path('../Music'))
        self.box.persist()
        self.assertEqual(load(self.state)[0]['greeting'], 'off')
        save(self.state, dict(self.box.config, greeting='unknown'), [])
        self.assertEqual(load(self.state)[0]['greeting'], 'ready')

    def test_route_waits_for_matching_saved_bluetooth_even_with_wired_fallback(self):
        route = Mock()
        route.media = True
        route.worker.busy = False
        route.reconnect.busy = True
        route.changed.isActive.return_value = False
        route.error = ''
        route.choice.sink = 'bluez.old'
        route.last = 'usb'
        with patch('sk_routing.devices', return_value={'usb': Mock(), 'bluez.new': self.speaker}):
            self.assertIsNone(AudioRoute.ready_device(route))
            route.reconnect.busy = False
            route.error = 'Saved output unavailable.'
            self.assertIsNone(AudioRoute.ready_device(route))
            route.error, route.last = '', 'bluez.new'
            self.assertIs(AudioRoute.ready_device(route), self.speaker)

    def test_bundled_speech_decodes_through_qt(self):
        for key in ('ready', 'welcome'):
            with self.subTest(key=key):
                clip = Audio(silent=True)
                self.addCleanup(clip.stop)
                path = greeting_path(key)
                self.assertTrue(path.is_file())
                clip.play(path)
                self.wait(lambda: clip.position > 100)
                self.assertTrue(800 < clip.duration < 5000)
                clip.stop()
