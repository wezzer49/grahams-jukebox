"""Simulate Linux audio and Bluetooth from the settings cog through a restart."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton

from sk_bluetooth import BluetoothError, Device, Status
from sk_config import defaults, load, save
from sk_options import Options
from sk_outputs import Output, OutputError
from sk_routing import AudioRoute, reconnect_on_start


ADDRESS = '11:22:33:44:55:66'
BT = Output('bt.1', '', 'Bluetooth · Test speaker', address=ADDRESS)
SPEAKER = Output('card', 'speaker', 'Speakers', default=True)
JACK = Output('card', 'jack', '3.5 mm jack', available=False, active=False)
SAVED = dict(audio_sink=BT.sink, audio_address=ADDRESS, audio_label=BT.label, audio_port='')


class Media(QObject):
    audioOutputsChanged = Signal()


class Radio:
    def __init__(self):
        self.on = True
        self.device = Device(ADDRESS, 'Test speaker', False, False)
        self.rows = [SPEAKER, JACK]
        self.calls = []
        self.hold_scan = False

    def status(self):
        return Status(self.on, (self.device,) if self.on else (), 'Adapter')

    def scan(self, cancel, progress):
        self.calls.append('Search')
        progress(self.status())
        if self.hold_scan and cancel.wait(2):
            self.calls.append('Stopped')
            raise InterruptedError
        return self.status()

    def connect(self, address, cancel):
        self.calls.append(('Connect', address))
        self.device = replace(self.device, paired=True, connected=True)
        self.rows = [SPEAKER, JACK, BT]
        return self.status()

    def reconnect(self, address, cancel):
        self.calls.append(('Reconnect', address))
        if not self.on or not self.device.paired:
            raise BluetoothError('Bluetooth is off or this speaker was unpaired.')
        self.device = replace(self.device, connected=True)
        self.rows = [SPEAKER, JACK, BT]
        return self.status()

    def power_off(self):
        self.calls.append('Off')
        self.on = False
        self.device = replace(self.device, connected=False)
        self.rows = [SPEAKER, JACK]
        return self.status()

    def power_on(self):
        self.calls.append('On')
        self.on = True
        return self.status()

    def disconnect(self, address, cancel):
        self.calls.append(('Disconnect', address))
        self.device = replace(self.device, connected=False)
        self.rows = [SPEAKER, JACK]
        return self.status()


class AudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(['sound', '-platform', 'offscreen'])

    def setUp(self):
        self.radio = Radio()
        self.current = {'card': Mock(), 'bt.1': Mock()}
        self.current['card'].isDefault.return_value = True
        for module in ('sk_sound', 'sk_routing'):
            self.enterContext(patch(module + '.QMediaDevices', Media))
            self.enterContext(patch(module + '.devices', return_value=self.current))
            self.enterContext(patch(module + '.outputs', side_effect=lambda _: list(self.radio.rows)))
            self.enterContext(patch(module + '.Bluetooth', return_value=self.radio))
        self.use_port = self.enterContext(patch('sk_routing.use_port'))
        self.spotify = self.enterContext(patch('sk_routing.route_spotify'))
        self.config, self.keys = defaults()

    def wait(self, check):
        end = time.monotonic() + 3
        while not check():
            if time.monotonic() > end:
                self.fail(f'Timed out, calls {self.radio.calls}')
            QTest.qWait(15)

    def settle(self):
        s = self.sound
        self.wait(lambda: not (s.job or s.discovered.busy or s.pending or s.refresh_timer.isActive()))

    def open(self):
        dialog = self.dialog = Options(self.config, self.keys)
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.close)
        dialog.show()
        self.save = dialog.findChild(QPushButton, 'save')
        self.sound = dialog.sound
        self.assertIsNone(self.sound.media)
        bar = dialog.tabs.tabBar()
        QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=bar.tabRect(dialog.sound_tab).center())
        self.settle()
        return self.sound

    def test_select_during_search_pair_test_and_remember_without_losing_queue(self):
        s = self.open()
        self.assertEqual(self.radio.calls, [])
        self.assertTrue(s.routes.topLevelItem(2).isDisabled())
        self.assertEqual(s.connect_button.text(), 'Pair & connect')
        self.radio.hold_scan = True
        s.search.click()
        self.assertEqual(s.search.text(), 'Stop search')
        s.connect_button.click()
        self.settle()
        self.assertEqual(self.radio.calls, ['Search', 'Stopped', ('Connect', ADDRESS)])
        self.assertEqual(s.choice, BT)
        self.assertEqual(s.connect_button.text(), 'Disconnect')
        self.assertEqual(self.config['audio_sink'], '')
        with patch('sk_sound.Audio') as audio:
            s.volume.setValue(75)
            s.test.click()
            audio.return_value.set_output.assert_called_once_with(self.current['bt.1'])
            audio.return_value.set_volume.assert_called_once_with(30)
            self.assertEqual(audio.return_value.play.call_args.args[0].name, 'speaker-check.wav')
            self.save.click()
            audio.return_value.stop.assert_called_once()
        with TemporaryDirectory() as d:
            path = Path(d)/'state.json'
            songs = ['A', 'B', 'C']
            save(path, dict(self.dialog.config, restore=True), songs)
            cfg, _, queue = load(path)
            self.assertEqual(queue, songs)
            self.assertEqual(cfg['volume'], 75)
            self.assertEqual({k: cfg[k] for k in SAVED}, SAVED)

    def test_off_needs_confirmation_and_on_reconnects_saved_speaker(self):
        self.config.update(SAVED)
        self.radio.connect(ADDRESS, None)
        self.radio.calls.clear()
        s = self.open()
        with patch.object(QMessageBox, 'question', side_effect=[
                QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Yes]):
            s.power.click()
            self.assertEqual(self.radio.calls, [])
            self.assertTrue(s.power.isChecked())
            s.power.click()
        self.assertFalse(self.save.isEnabled())
        self.settle()
        self.assertFalse(s.power.isChecked())
        self.assertFalse(s.search.isEnabled())
        self.assertEqual(s.choice.address, ADDRESS)
        self.assertFalse(s.test.isEnabled())
        self.assertIn('default', s.hint.text())
        s.power.click()
        self.settle()
        self.assertTrue(s.power.isChecked())
        self.assertEqual(s.choice, BT)
        self.assertEqual(self.radio.calls, ['Off', 'On', ('Reconnect', ADDRESS)])
        s.connect_button.click()
        self.settle()
        self.assertFalse(s.choice.available)
        self.assertEqual(s.connect_button.text(), 'Connect')
        self.save.click()
        self.assertEqual(self.dialog.config['audio_address'], ADDRESS)
        self.assertEqual(self.radio.calls[-1], ('Disconnect', ADDRESS))

    def test_late_audio_endpoint_disables_save_until_ready(self):
        s = self.open()
        with patch.object(self.radio, 'connect', return_value=self.radio.status()):
            s.connect_button.click()
            self.wait(lambda: bool(s.pending))
            self.assertFalse(self.save.isEnabled())
            self.radio.rows.append(replace(BT, sink='bt.2'))
            self.settle()
        self.assertTrue(self.save.isEnabled())
        self.assertEqual(s.choice.sink, 'bt.2')

    def test_no_adapter_does_not_block_wired_output_or_change_saved_choice_on_cancel(self):
        self.radio.status = Mock(side_effect=BluetoothError('No adapter found'))
        self.radio.rows[1] = replace(JACK, available=True)
        s = self.open()
        self.assertIn('No adapter', s.note.text())
        self.assertFalse(s.power.isEnabled())
        s.routes.setCurrentItem(s.routes.topLevelItem(2))
        self.assertEqual(s.choice.port, 'jack')
        self.assertFalse(s.test.isEnabled())
        self.assertIn('shared port', s.hint.text())
        s.volume.setValue(12)
        self.dialog.reject()
        self.assertEqual(self.config['audio_port'], '')
        self.assertEqual(self.dialog.config['volume'], 45)
        self.use_port.assert_not_called()

    def test_hiding_tab_stops_search_and_sample_and_ignores_late_results(self):
        s = self.open()
        self.radio.hold_scan = True
        s.search.click()
        with patch('sk_sound.Audio') as audio:
            s.test.click()
            self.dialog.tabs.setCurrentIndex(0)
            audio.return_value.stop.assert_called_once()
        self.wait(lambda: 'Stopped' in self.radio.calls)
        self.assertFalse(s.radio.busy or s.poll.isActive() or s.discovered.busy)
        self.assertIsNone(s.sample)

    def route(self):
        self.audio = QObject()
        self.audio.has_output = True
        self.audio.set_output = Mock()
        router = AudioRoute(self.audio)
        self.addCleanup(router.close)
        return router

    def test_startup_reconnect_once_and_fallback_automatically_restores_new_sink_id(self):
        self.radio.device = replace(self.radio.device, paired=True)
        router = self.route()
        router.configure(SAVED)
        self.wait(lambda: router.last == 'bt.1')
        self.audio.set_output.assert_called_with(self.current['bt.1'])
        self.radio.rows = [SPEAKER]
        router.media.audioOutputsChanged.emit()
        self.wait(lambda: router.last == ('default', 'card'))
        self.audio.set_output.assert_called_with(None)
        self.current['bt.2'] = Mock()
        self.radio.rows.append(replace(BT, sink='bt.2'))
        router.media.audioOutputsChanged.emit()
        self.wait(lambda: router.last == 'bt.2')
        router.configure(SAVED)
        self.assertEqual(self.radio.calls, [('Reconnect', ADDRESS)])
        self.audio.set_output.assert_called_with(self.current['bt.2'])
        self.spotify.assert_not_called()

    def test_startup_with_radio_off_never_powers_on_or_pairs(self):
        self.radio.on = False
        router = self.route()
        router.configure(SAVED)
        self.wait(lambda: bool(router.error) and not router.reconnect.busy)
        self.assertEqual(self.radio.calls, [('Reconnect', ADDRESS)])
        self.audio.set_output.assert_called_with(None)

    @patch.dict('os.environ', SK_JUKEBOX_WAIT_FOR_SPEAKER='1')
    def test_pi_retries_when_paired_speaker_wakes_after_boot(self):
        self.radio.device = replace(self.radio.device, paired=True)
        cancel = Mock()
        cancel.is_set.return_value = cancel.wait.return_value = False
        ready = self.radio.status()
        with patch.object(self.radio, 'reconnect', side_effect=[BluetoothError('Standby'), ready]) as call:
            self.assertIs(reconnect_on_start(ADDRESS, cancel), ready)
            self.assertEqual(call.call_count, 2)
            call.assert_called_with(ADDRESS, cancel)
            cancel.wait.assert_called_once_with(4)

    @patch.dict('os.environ', SK_JUKEBOX_WAIT_FOR_SPEAKER='1')
    def test_pi_retry_stops_on_cancel_timeout_unpair_or_power_off(self):
        for condition in ('cancel', 'timeout', 'unpaired', 'off'):
            with self.subTest(condition=condition):
                self.radio.device = replace(self.radio.device, paired=condition != 'unpaired')
                self.radio.on = condition != 'off'
                cancel = Mock()
                cancel.is_set.return_value = False
                cancel.wait.return_value = condition == 'cancel'
                with patch.object(self.radio, 'reconnect', side_effect=BluetoothError('Standby')) as call, \
                        patch('sk_routing.monotonic', side_effect=[0, 121 if condition == 'timeout' else 1]):
                    with self.assertRaises(BluetoothError):
                        reconnect_on_start(ADDRESS, cancel)
                call.assert_called_once_with(ADDRESS, cancel)
                self.assertEqual(cancel.wait.call_count, int(condition == 'cancel'))

    def test_jack_and_spotify_mode_follow_explicit_choice_then_return_to_default(self):
        self.radio.rows[1] = replace(JACK, available=True)
        router = self.route()
        router.configure({'audio_sink': 'card', 'audio_port': 'jack'})
        self.wait(lambda: router.last == 'card')
        self.use_port.assert_called_once_with('card', 'jack')
        self.audio.set_output.assert_called_with(self.current['card'])
        self.spotify.assert_not_called()
        self.radio.rows[1] = replace(JACK, available=True, active=True)
        router.spotify_mode(True)
        self.wait(lambda: not router.worker.busy)
        self.spotify.assert_called_once_with('card')
        router.configure({})
        self.wait(lambda: not router.worker.busy)
        self.spotify.assert_called_with('')
        self.audio.set_output.assert_called_with(None)
        self.assertFalse(router.poll.isActive())
        router.spotify_mode(False)
        self.assertEqual(self.spotify.call_count, 2)

    def test_bad_port_reports_error_and_falls_back(self):
        self.radio.rows[1] = replace(JACK, available=True)
        self.use_port.side_effect = OutputError('No cable')
        router = self.route()
        router.configure({'audio_sink': 'card', 'audio_port': 'jack'})
        self.wait(lambda: bool(router.error))
        self.assertEqual(router.error, 'No cable')
        self.audio.set_output.assert_called_once_with(None)
