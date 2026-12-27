"""Exercise the desktop media-key helper without any audio service or hardware."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import cabinet_media_keys as keys


def sink(name, *levels, **data):
    return {'name': name, 'volume': {str(i): {'value': value} for i, value in enumerate(levels)},
            **data}


HDMI = sink('alsa_output.pci-00.hdmi-stereo')
JACK = sink('alsa_output.pci-00.analog-stereo', active_port='analog-output-headphones')
USB = sink('alsa_output.usb-DAC.analog-stereo', 32768, 16384)
BT = sink('bluez_output.AB_12_CD_34_EF_56.2')
OUTPUTS = [HDMI, JACK, USB, BT]


class CabinetMediaKeyTests(unittest.TestCase):
    def test_selected_physical_device_and_default(self):
        for selected in (JACK, USB, BT):
            with self.subTest(name=selected['name']):
                self.assertIs(keys.choose(OUTPUTS, {'audio_sink': selected['name']}, HDMI['name']),
                              selected)
        self.assertIs(keys.choose(OUTPUTS, {'audio_sink': USB['name']}, BT['name']), USB)
        self.assertIs(keys.choose(OUTPUTS, {}, USB['name']), USB)
        self.assertIs(keys.choose(OUTPUTS, {'audio_sink': 'gone'}, JACK['name']), JACK)

    def test_changed_bluetooth_suffix_or_address_property(self):
        config = {'audio_sink': BT['name'][:-1] + '1', 'audio_address': 'ab:12:cd:34:ef:56'}
        self.assertIs(keys.choose(OUTPUTS, config, USB['name']), BT)
        named = sink('headset', properties={
            'device.api': 'bluez5', 'api.bluez5.address': 'AB:12:CD:34:EF:56'})
        self.assertIs(keys.choose([USB, named], config, USB['name']), named)

    def test_hdmi_default_chooses_playing_then_other_connected_speaker(self):
        playing = BT | {'state': 'RUNNING'}
        self.assertIs(keys.choose([HDMI, JACK, USB, playing], {}, HDMI['name']), playing)
        self.assertIs(keys.choose([HDMI, USB], {'audio_sink': HDMI['name']}, HDMI['name']), USB)
        self.assertIsNone(keys.choose([], {}, ''))

    def test_excluded_even_when_saved_and_default(self):
        for row in (HDMI, sink('auto_null'), sink('dummy'), sink('alsa_output.test.monitor'),
                    sink('alsa_output.card', active_port='dp-output-1'),
                    sink('alsa_output.card', active_port={'name': 'hdmi-output-0'}),
                    sink('alsa_output.card', description='Digital Stereo (DisplayPort)'),
                    sink('alsa_output.card', properties={'alsa.name': 'Intel Display Audio'}),
                    sink('alsa_output.card', properties={'media.class': 'Audio/Source'}),
                    sink('alsa_output.card', properties={'node.virtual': 'true'}),
                    sink('alsa_output.card', driver='module-null-sink.c'),
                    sink('alsa_output.card', description='Dummy Output'),
                    sink('alsa_output.card', ports=[{'name': 'speaker', 'type': 'hdmi'}]),
                    sink('@DEFAULT_SINK@', properties={'device.bus': 'usb'}),
                    sink('--help', properties={'device.api': 'alsa'})):
            with self.subTest(row=row):
                self.assertIsNone(keys.choose([row], {'audio_sink': row['name']}, row['name']))

    def test_shared_card_uses_current_port_only(self):
        ports = {'jack': {'availability': 'unknown'}, 'screen': {'description': 'HDMI 1'},
                 'line': {'available': False}}
        card = sink('alsa_output.card', ports=ports, active_port={'name': 'jack'},
                    monitor_source_name='alsa_output.card.monitor')
        saved = {'audio_sink': card['name'], 'audio_port': 'jack'}
        self.assertIs(keys.choose([USB, card], saved, USB['name']), card)
        self.assertIs(keys.choose([USB, card], dict(saved, audio_port='line'), USB['name']), USB)
        for active in ('screen', 'line', 'missing', None):
            self.assertIsNone(keys.choose([card | {'active_port': active}], saved, card['name']))
        unplugged = JACK | {'ports': [{'name': JACK['active_port'], 'availability': 'not available'}]}
        self.assertIs(keys.choose([HDMI, unplugged, USB], {}, HDMI['name']), USB)

    def test_five_points_clamped_and_channel_balance_preserved(self):
        for key, start, target in [('up', 0, 3277), ('up', 65000, 65536), ('up', 65536, 65536),
                                   ('down', 65536, 62259), ('down', 1, 0), ('down', 0, 0)]:
            row = sink(USB['name'], start, start)
            self.assertEqual(keys.action(row, key), ['set-sink-volume', USB['name'], str(target), str(target)])
        self.assertEqual(keys.action(sink(USB['name'], 40000, 20000, 0), 'down')[2:],
                         ['36723', '18362', '0'])
        self.assertEqual(keys.action(BT, 'mute'), ['set-sink-mute', BT['name'], 'toggle'])

    def test_cli_uses_saved_output_and_system_pactl_without_changing_settings(self):
        with TemporaryDirectory() as work, patch.dict(os.environ, XDG_CONFIG_HOME=work,
                                                       XDG_RUNTIME_DIR=work):
            state = Path(work) / 'sk-jukebox-linux/settings.json'
            state.parent.mkdir()
            original = json.dumps({'audio_sink': USB['name'], 'volume': 45})
            state.write_text(original)
            with patch('subprocess.check_output', side_effect=[
                    json.dumps(OUTPUTS), BT['name'], '', json.dumps([HDMI]), HDMI['name']]) as run:
                keys.main('mute')
                keys.main('up')
            self.assertEqual([call.args[0] for call in run.call_args_list], [
                ['pactl', '-f', 'json', 'list', 'sinks'], ['pactl', 'get-default-sink'],
                ['pactl', 'set-sink-mute', USB['name'], 'toggle'],
                ['pactl', '-f', 'json', 'list', 'sinks'], ['pactl', 'get-default-sink']])
            self.assertEqual(run.call_args.kwargs['env']['LC_ALL'], 'C')
            self.assertEqual(state.read_text(), original)

    def test_repeat_reads_the_updated_level_and_recovers_after_unplug(self):
        first = sink(USB['name'], 0, 0)
        louder = sink(USB['name'], keys.STEP, keys.STEP)
        with TemporaryDirectory() as work, patch.dict(os.environ, XDG_CONFIG_HOME=work,
                                                       XDG_RUNTIME_DIR=work):
            with patch.object(keys, 'pactl', side_effect=[
                    json.dumps([HDMI, first]), HDMI['name'], '',
                    json.dumps([HDMI, louder]), HDMI['name'], '',
                    json.dumps([HDMI, BT]), HDMI['name'], '']) as run:
                keys.main('up')
                keys.main('up')
                keys.main('mute')
            self.assertEqual([call.args for call in run.call_args_list if call.args[0].startswith('set-')], [
                ('set-sink-volume', USB['name'], '3277', '3277'),
                ('set-sink-volume', USB['name'], '6554', '6554'),
                ('set-sink-mute', BT['name'], 'toggle')])


if __name__ == '__main__':
    unittest.main()
