"""Sound-tab greeting drafts and previews with no real audio or Bluetooth."""
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from sk_config import defaults
from sk_greeting import GREETINGS, GREETING_LIMIT
from sk_options import Options
from sk_outputs import Output
from sk_sound import SoundPanel


USB = Output('usb', '', 'USB DAC')
JACK = Output('card', 'jack', 'Headphones', default=True)


class GreetingSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(['greeting', '-platform', 'offscreen'])

    def setUp(self):
        self.enterContext(patch.dict(os.environ, SK_JUKEBOX_VIDEO_ONLY='1'))
        self.enterContext(patch('sk_sound.QMediaDevices'))
        self.enterContext(patch.object(SoundPanel, 'reload'))
        self.enterContext(patch.object(SoundPanel, '_poll'))
        self.outputs = {'usb': Mock(), 'card': Mock()}
        self.enterContext(patch('sk_sound.devices', return_value=self.outputs))
        self.enterContext(patch('sk_sound.greeting_path', side_effect=lambda key:
                                None if key == 'off' else Path(key + '.wav')))
        self.audio = self.enterContext(patch('sk_sound.Audio', side_effect=lambda *_a, **_kw: Mock()))
        self.config, self.bindings = defaults()

    def open(self, config, size=(1024, 768)):
        with patch.object(Options, 'screen') as screen:
            screen.return_value.availableGeometry.return_value = QRect(0, 0, *size)
            dialog = Options(config, self.bindings)
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.close)
        dialog.show()
        dialog.tabs.setCurrentIndex(dialog.sound_tab)
        dialog.sound._show_outputs([JACK, USB], '')
        self.app.processEvents()
        return dialog

    def test_save_cancel_and_reopen(self):
        self.config.pop('greeting', None)
        dialog = self.open(self.config)
        sound = dialog.sound
        self.assertEqual(sound.greeting.currentData(), 'ready')
        self.assertEqual([sound.greeting.itemText(i) for i in range(sound.greeting.count())],
                         list(GREETINGS.values()))
        sound.greeting.setCurrentIndex(sound.greeting.findData('welcome'))
        sound.preview.click()
        sample = sound.sample
        dialog.reject()
        sample.stop.assert_called_once()
        self.assertNotIn('greeting', self.config)
        self.assertNotIn('greeting', dialog.config)
        for value in ('welcome', 'off'):
            dialog = self.open(self.config)
            sound = dialog.sound
            sound.greeting.setCurrentIndex(sound.greeting.findData(value))
            self.assertEqual(sound.preview.isEnabled(), value != 'off')
            dialog.findChild(QPushButton, 'save').click()
            self.assertEqual(dialog.config['greeting'], value)
            reopened = self.open(dialog.config)
            self.assertEqual(reopened.sound.greeting.currentData(), value)
            reopened.close()

    def test_selected_route_preview_limits_and_mute(self):
        sound = self.open(self.config).sound
        sound.silent = True
        sound.routes.setCurrentItem(sound.routes.topLevelItem(2))
        sound.greeting.setCurrentIndex(sound.greeting.findData('welcome'))
        sound.volume.setValue(95)
        QTest.keyClick(sound.preview, Qt.Key.Key_Return)
        sample = sound.sample
        self.audio.assert_called_once_with(sound, silent=True)
        sample.play.assert_called_once_with(Path('welcome.wav'))
        sample.set_output.assert_called_once_with(self.outputs['usb'])
        sample.set_volume.assert_called_once_with(GREETING_LIMIT)
        sound.volume.setValue(10)
        sample.set_volume.assert_called_with(10)
        sound.volume.setValue(100)
        sample.set_volume.assert_called_with(GREETING_LIMIT)
        sound.volume.setValue(0)
        sample.stop.assert_called_once()
        self.assertFalse(sound.preview.isEnabled())
        sound.volume.setValue(20)
        self.assertTrue(sound.preview.isEnabled())
        sound._show_outputs([], '')
        self.assertFalse(sound.preview.isEnabled())
        sound.preview.click()
        self.audio.assert_called_once()

    def test_test_sound_and_preview_replace_and_stop_each_other(self):
        dialog = self.open(self.config)
        sound = dialog.sound
        sound.preview.click()
        first = sound.sample
        first.set_output.assert_called_once_with(self.outputs['card'])
        self.assertEqual(sound.preview.text(), 'Stop preview')
        sound.test.click()
        first.stop.assert_called_once()
        second = sound.sample
        self.assertEqual(second.play.call_args.args[0].name, 'speaker-check.wav')
        sound.preview.click()
        second.stop.assert_called_once()
        third = sound.sample
        sound.preview.click()
        third.stop.assert_called_once()
        self.assertIsNone(sound.sample)
        sound.preview.click()
        sound.greeting.setCurrentIndex(sound.greeting.findData('off'))
        self.assertIsNone(sound.sample)
        self.assertFalse(sound.preview.isEnabled())
        self.assertTrue(sound.test.isEnabled())
        sound.greeting.setCurrentIndex(sound.greeting.findData('ready'))
        sound.preview.click()
        dialog.tabs.setCurrentIndex(0)
        self.assertIsNone(sound.sample)
        self.assertEqual(sound.preview.text(), 'Preview')

    def test_compact_layout_and_recovery_from_missing_audio(self):
        dialog = self.open(self.config, (640, 480))
        sound = dialog.sound
        self.assertLessEqual(dialog.frameGeometry().width(), 640)
        self.assertLessEqual(dialog.frameGeometry().height(), 480)
        sound.greeting.setCurrentIndex(sound.greeting.findData('welcome'))
        sound.preview.click()
        self.app.processEvents()
        for control in (sound.greeting, sound.preview):
            self.assertTrue(sound.rect().contains(control.geometry()))
            self.assertFalse(control.visibleRegion().isEmpty())
        self.assertGreater(sound.greeting.width(), sound.greeting.fontMetrics().horizontalAdvance(
            sound.greeting.currentText()) + 20)
        sound.sample.failed.connect.call_args.args[0]('decode failed')
        self.assertIn('greeting', sound.hint.text())
        self.assertIsNone(sound.sample)
        self.assertTrue(sound.preview.isEnabled())
        sound.preview.click()
        sound.sample.finished.connect.call_args.args[0]()
        self.assertIsNone(sound.sample)
        self.assertEqual(sound.preview.text(), 'Preview')
