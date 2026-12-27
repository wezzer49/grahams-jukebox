"""Cabinet routing against fake Qt devices, audio streams and pactl."""
import os
from threading import Event
from time import monotonic
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QObject, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from sk_audio import Audio
from sk_config import defaults
from sk_outputs import OutputError, outputs, route_spotify
from sk_routing import AudioRoute, _resolve, describe, preference
from sk_sound import SoundPanel


HDMI = 'alsa_output.pci-00.hdmi-stereo'
USB = 'alsa_output.usb-DAC.analog-stereo'
BT = 'bluez_output.AB_12_CD_34_EF_56.2'


class Media(QObject):
    audioOutputsChanged = Signal()


def device(name, label, default=False):
    mock = Mock()
    mock.id.return_value = name.encode()
    mock.description.return_value = label
    mock.isDefault.return_value = default
    return mock


class VideoOnlyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(['video-only', '-platform', 'offscreen'])

    def setUp(self):
        self.enterContext(patch.dict(os.environ, SK_JUKEBOX_VIDEO_ONLY='1', SK_JUKEBOX_SILENT='0'))
        self.current = {HDMI: device(HDMI, 'TV', True), USB: device(USB, 'DAC')}
        self.sinks = [dict(name=HDMI, index=1), dict(name=USB, index=2)]
        self.streams = []
        self.enterContext(patch('sk_outputs._list', side_effect=lambda kind:
                                self.streams if kind == 'sink-inputs' else self.sinks))
        self.ctl = self.enterContext(patch('sk_outputs._pactl'))
        self.enterContext(patch('sk_routing.QMediaDevices', Media))
        self.enterContext(patch('sk_routing.devices', return_value=self.current))
        self.enterContext(patch('sk_sound.devices', return_value=self.current))
        self.enterContext(patch('sk_audio.QMediaPlayer'))
        self.enterContext(patch('sk_audio.QAudioBufferOutput'))
        self.enterContext(patch('sk_audio.QAudioOutput', side_effect=lambda *_: Mock()))

    def wait(self, done):
        end = monotonic() + 3
        while not done():
            if monotonic() >= end:
                self.fail('Timed out waiting for the simulated audio route')
            QTest.qWait(15)

    def test_no_preference_startup_unplug_and_recovery_with_page_and_wizard_audio(self):
        audio, wizard = Audio(), Audio()
        audio._output.volume.return_value = .45
        audio._output.setMuted.assert_called_once_with(True)
        audio.page_turn()
        self.assertIsNone(audio._page_output)
        wizard.copy_output(audio)
        route = AudioRoute(audio)
        self.addCleanup(route.close)
        route.configure({})
        self.wait(lambda: route.last == USB)
        audio.page_turn()
        streams = (audio._output, audio._page_output, wizard._output)
        for stream in streams:
            stream.setDevice.assert_called_with(self.current[USB])
        del self.current[USB]
        route.media.audioOutputsChanged.emit()
        for stream in streams:
            stream.setMuted.assert_called_with(True)
        self.wait(lambda: 'muted' in route.error)
        self.current[BT] = device(BT, 'Speaker')
        route.media.audioOutputsChanged.emit()
        self.wait(lambda: route.last == BT)
        for stream in streams:
            stream.setDevice.assert_called_with(self.current[BT])
            stream.setMuted.assert_called_with(False)
            self.assertEqual(stream.setDevice.call_count, 2)

    def test_sound_picker_and_automatic_test_never_select_the_display(self):
        config, _ = defaults()
        config.update(audio_sink=HDMI, audio_label='TV')
        sound = SoundPanel(config)
        self.addCleanup(sound.deleteLater)
        sound._show_outputs(outputs(describe(self.current)), '')
        self.assertFalse(sound.choice.sink)
        self.assertEqual(sound.routes.topLevelItemCount(), 2)
        self.assertIn('DAC', sound.routes.topLevelItem(0).text(0))
        sound.test_sound()
        sound.sample._output.setDevice.assert_called_once_with(self.current[USB])
        del self.current[USB]
        sound._show_outputs(outputs(describe(self.current)), '')
        self.assertIsNone(sound.sample)
        self.assertFalse(sound.test.isEnabled())
        self.assertEqual(sound.routes.topLevelItemCount(), 1)

    def test_shared_analogue_ports_and_display_metadata(self):
        inputs = [('card', 'Internal', True), ('card2', 'TV', False),
                  ('card3', 'DisplayPort', False), ('auto_null', 'Dummy Output', False)]
        self.sinks = [dict(name='card', active_port='speaker', ports=[
            dict(name='hdmi-output-0'), dict(name='speaker'), dict(name='jack')]),
            dict(name='card2', properties={'alsa.name': 'Intel Display Audio'})]
        self.assertEqual([o.port for o in outputs(inputs)], ['speaker', 'jack'])
        choice = preference({'audio_sink': 'card', 'audio_port': 'jack'})
        self.assertEqual(_resolve(choice, inputs, False, Event()), ('card', ''))
        self.ctl.assert_called_once_with('set-sink-port', 'card', 'jack')
        self.sinks[0]['ports'][2]['available'] = False
        self.sinks[0]['active_port'] = 'hdmi-output-0'
        self.assertEqual(_resolve(choice, inputs, False, Event())[0], '')
        self.ctl.assert_called_once()

    def test_running_speaker_fallback_saved_choice_and_qt_only(self):
        inputs = describe(self.current) + [(BT, 'Speaker', False)]
        self.sinks.append(dict(name=BT, state='RUNNING'))
        for saved, expected in (('', BT), ('missing', BT), (USB, USB), (HDMI, BT)):
            choice = preference({'audio_sink': saved})
            self.assertEqual(_resolve(choice, inputs, False, Event())[0], expected)
        with patch('sk_outputs._list', side_effect=OutputError('No pactl')):
            self.assertEqual(_resolve(preference({}), inputs, False, Event())[0], USB)
            self.assertEqual(outputs(inputs[:1]), [])
        self.ctl.assert_not_called()

    def test_generic_sink_with_display_only_metadata_is_also_blocked_for_spotify(self):
        self.streams = [dict(index=9, sink=1, properties={'application.name': 'Spotify'})]
        for info in (dict(properties={'device.description': 'DisplayPort'}),
                     dict(active_port={'name': 'generic', 'type': 'hdmi'}),
                     dict(ports=[{'name': 'dp-output-2'}])):
            self.sinks = [dict(name='card', **info)]
            self.assertEqual(outputs([('card', 'Digital', True)]), [])
            with self.assertRaises(OutputError):
                route_spotify('card')
        self.ctl.assert_not_called()

    def test_delayed_spotify_stream_and_no_moves_to_hdmi(self):
        route = AudioRoute(Audio())
        self.addCleanup(route.close)
        route.configure({})
        route.spotify_mode(True)
        self.wait(lambda: not route.worker.busy)
        self.assertEqual(route.poll.interval(), 2000)
        self.assertTrue(route.poll.isActive())
        self.streams = [dict(index=9, sink=1, properties={'application.name': 'Spotify'}),
                        dict(index=10, sink=1, properties={'application.name': 'Browser'})]
        route.poll.timeout.emit()
        self.wait(lambda: not route.worker.busy)
        self.ctl.assert_called_once_with('move-sink-input', '9', USB)
        del self.current[USB]
        route.poll.timeout.emit()
        self.wait(lambda: not route.worker.busy)
        self.assertIn('muted', route.error)
        with self.assertRaises(OutputError):
            route_spotify(HDMI)
        self.ctl.assert_called_once()

    def test_standard_launch_preserves_default_and_display_outputs(self):
        with patch.dict(os.environ, SK_JUKEBOX_VIDEO_ONLY='0'):
            rows = outputs(describe(self.current))
            self.assertEqual([r.sink for r in rows], [HDMI, USB])
            audio = Audio()
            audio.set_output(self.current[HDMI])
            audio._output.setDevice.assert_called_once_with(self.current[HDMI])
            audio._output.setMuted.assert_not_called()
            self.assertEqual(_resolve(preference({}), describe(self.current), False, Event()), ('', ''))
