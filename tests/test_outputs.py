"""Audio routing with synthetic Qt endpoints and an entirely mocked pactl."""
import json
import subprocess
import unittest
from unittest.mock import patch

from sk_outputs import OutputError, outputs, route_spotify, use_port


ANALOG = 'alsa_output.pci-00.analog-stereo'
BT = 'bluez_output.AB_12_CD_34_EF_56.1'
HDMI = 'alsa_output.pci-00.hdmi-stereo'
USB = 'alsa_output.usb-dac.analog-stereo'
JACK = 'analog-output-headphones'
SPEAKER = 'analog-output-speaker'
LINE = 'analog-output-lineout'


class RoutingTests(unittest.TestCase):
    def setUp(self):
        self.sinks = [
            dict(index=31, name=ANALOG, active_port=SPEAKER, ports=[
                dict(name=SPEAKER, availability='availability unknown'),
                dict(name=JACK, availability='available'),
                dict(name=LINE, availability='not available')]),
            dict(index=32, name=BT, active_port='headphone-output',
                 ports=[dict(name='headphone-output', description='Headphones')]),
            dict(index=33, name=HDMI, active_port='hdmi-output-0',
                 ports=[dict(name='hdmi-output-0', availability='not available')]),
            dict(index=34, name=USB),
            dict(index=99, name='not-in-qt')]
        self.streams = []
        self.calls = []
        mock = patch('sk_outputs.subprocess.run', side_effect=self.pactl)
        self.run = mock.start()
        self.addCleanup(mock.stop)

    def pactl(self, args, **kwargs):
        self.assertEqual(args[0], 'pactl')
        self.assertFalse(kwargs.get('shell'))
        self.assertEqual(kwargs['env']['LC_ALL'], 'C')
        self.assertGreater(kwargs['timeout'], 0)
        command = tuple(args[1:])
        self.calls.append(command)
        if command == ('-f', 'json', 'list', 'sinks'):
            data = json.dumps(self.sinks)
        elif command == ('-f', 'json', 'list', 'sink-inputs'):
            data = json.dumps(self.streams)
        elif command == ('get-default-sink',):
            data = ANALOG + '\n'
        elif command[0] in ('set-sink-port', 'move-sink-input'):
            data = ''
        else:
            self.fail(f'Unexpected pactl operation: {command}')
        return subprocess.CompletedProcess(args, 0, stdout=data)

    def test_only_real_qt_endpoints_and_shared_analogue_ports(self):
        devices = [('', 'System default', True), (ANALOG, 'Internal', True),
                   (BT, 'Kitchen', False), (HDMI, 'TV', False), (USB, 'DAC', False)]
        speaker, jack, line, bt, tv, usb = outputs(devices)
        self.assertEqual([o.port for o in (speaker, jack, line)], [SPEAKER, JACK, LINE])
        self.assertTrue(all(o.sink == ANALOG and o.default for o in (speaker, jack, line)))
        self.assertTrue(speaker.available and speaker.active)
        self.assertTrue(jack.available)
        self.assertFalse(jack.active)
        self.assertFalse(line.available)
        self.assertIn('Speakers', speaker.label)
        self.assertIn('3.5 mm', jack.label)
        self.assertIn('Line out', line.label)
        self.assertEqual((bt.port, tv.port, usb.port), ('', '', ''))
        self.assertEqual(bt.address, 'AB:12:CD:34:EF:56')
        self.assertIn('Bluetooth', bt.label)
        self.assertNotIn('3.5 mm', bt.label)
        self.assertFalse(tv.available)
        self.assertIn('HDMI', tv.label)
        self.assertIn('USB', usb.label)
        self.assertEqual(self.calls, [('-f', 'json', 'list', 'sinks')])

    def test_address_from_properties_and_unknown_availability(self):
        self.sinks[1].update(name='headset', properties={'api.bluez5.address': 'ab:cd:00:11:22:ff'})
        self.sinks[0].update(active_port={'name': JACK}, ports={
            JACK: {'availability': 'unknown'}, SPEAKER: {'available': False}})
        wireless, jack, speaker = outputs([('headset', 'Lounge', False), (ANALOG, 'PC', False)])
        self.assertEqual(wireless.address, 'AB:CD:00:11:22:FF')
        self.assertTrue(jack.available and jack.active)
        self.assertFalse(speaker.available)

    def test_qt_only_when_pactl_missing_offline_or_invalid(self):
        devices = [(BT, 'Kitchen', False), ('other', 'DAC', True)]
        self.run.side_effect = [FileNotFoundError(), subprocess.TimeoutExpired('pactl', 4),
                                subprocess.CompletedProcess([], 1, stderr='private details'),
                                subprocess.CompletedProcess([], 0, stdout='not JSON'),
                                subprocess.CompletedProcess([], 0, stdout='{}')]
        for _ in range(5):
            bt, dac = outputs(devices)
            self.assertEqual(bt.address, 'AB:12:CD:34:EF:56')
            self.assertEqual((dac.sink, dac.label, dac.default), devices[1])
            self.assertTrue(bt.available and dac.available)
            self.assertEqual((bt.port, dac.port), ('', ''))

    def test_only_switch_a_present_available_inactive_port(self):
        use_port(BT, '')
        self.run.assert_not_called()
        use_port(ANALOG, SPEAKER)
        use_port(ANALOG, JACK)
        self.sinks[0]['ports'][1]['availability'] = 'not available'
        for sink, port in ((ANALOG, JACK), (ANALOG, LINE), (ANALOG, 'gone'), ('gone', SPEAKER)):
            with self.assertRaises(OutputError):
                use_port(sink, port)
        self.assertEqual([c for c in self.calls if c[0] == 'set-sink-port'],
                         [('set-sink-port', ANALOG, JACK)])

    def test_move_only_identified_spotify_streams_on_other_outputs(self):
        identities = [{'node.name': 'spotify'}, {'application.name': 'Spotify'},
                      {'application.process.binary': '/usr/bin/spotify'},
                      {'application.id': 'com.spotify.Client'}, {'app.id': 'com.spotify.Client'}]
        self.streams = [dict(index=100 + i, sink=31, properties=props)
                        for i, props in enumerate(identities)]
        self.streams += [
            dict(index=110, sink=32, properties=identities[0]),
            dict(index=111, sink='32', properties=identities[1]),
            dict(index=112, sink=31, properties={'media.name': 'Spotify', 'application.name': 'Firefox'}),
            dict(index=113, sink=31, properties={'application.name': 'My Spotify helper'}),
            dict(index=114, sink=31, properties={'node.name': 'spotifyd'}),
            dict(index=115, sink=31, properties={'application.name': 'SK Jukebox'}),
            dict(index=116, sink=31, properties={'application.name': 'Spotify',
                                                'application.process.binary': 'firefox'})]
        route_spotify(BT)
        self.assertEqual(self.calls[2:], [('move-sink-input', str(i), BT) for i in range(100, 105)])

    def test_no_spotify_needs_no_device_and_default_moves_only_its_stream(self):
        self.streams = [dict(index=9, sink=32, properties={'application.name': 'Music'})]
        route_spotify('')
        self.assertEqual(self.calls, [('-f', 'json', 'list', 'sink-inputs')])
        self.streams.append(dict(index=10, sink=32, properties={'node.name': 'spotify'}))
        route_spotify('')
        self.assertEqual(self.calls[-1], ('move-sink-input', '10', ANALOG))
        for target in ('disconnected', HDMI):
            with self.assertRaises(OutputError):
                route_spotify(target)
        self.assertEqual(sum(cmd[0] == 'move-sink-input' for cmd in self.calls), 1)

    def test_operation_failures_are_reported_without_raw_subprocess_details(self):
        self.run.side_effect = [FileNotFoundError(), subprocess.TimeoutExpired('pactl', 4),
                                subprocess.CompletedProcess([], 0, stdout=json.dumps(self.sinks)),
                                subprocess.CompletedProcess([], 1, stderr='private details')]
        with self.assertRaisesRegex(OutputError, 'pactl'):
            route_spotify(BT)
        with self.assertRaisesRegex(OutputError, 'too long'):
            use_port(ANALOG, JACK)
        with self.assertRaisesRegex(OutputError, 'switch the audio port') as caught:
            use_port(ANALOG, JACK)
        self.assertNotIn('private details', str(caught.exception))
