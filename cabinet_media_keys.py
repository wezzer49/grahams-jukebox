#!/usr/bin/env python3
"""Bind desktop speaker keys to this script with one argument: up, down or mute."""
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys


FULL = 65536
STEP = round(FULL / 20)
ADDRESS = re.compile(r'(?<![0-9a-f])(?:[0-9a-f]{2}[:_-]){5}[0-9a-f]{2}(?![0-9a-f])', re.I)
EXCLUDED = re.compile(
    r'hdmi|display[ _-]*(?:port|audio)|monitor|dummy|(?:^|[^a-z0-9])(?:dp|null)(?![a-z])', re.I)


def pactl(*args):
    return subprocess.check_output(
        ['pactl', *args], text=True, encoding='utf-8', timeout=3,
        stderr=subprocess.DEVNULL, env=dict(os.environ, LC_ALL='C')).strip()


def active_port(sink):
    """Read the selected physical port, including pactl's two JSON formats."""
    active = sink.get('active_port') or {}
    if isinstance(active, str):
        active = {'name': active}
    ports = sink.get('ports') or []
    if isinstance(ports, dict):
        ports = [dict(data, name=name) for name, data in ports.items()]
    if ports:
        if not active and len(ports) == 1:
            return ports[0]
        for port in ports:
            if port.get('name') == active.get('name'):
                return port | active
        # Don't guess which of several ports a shared card is using.
        return None
    return active


def eligible(sink):
    name = sink.get('name')
    if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]*', name):
        return False
    props = sink.get('properties') or {}
    if not (name.startswith(('bluez_output.', 'bluez_sink.', 'alsa_output.'))
            or props.get('device.api') in ('alsa', 'bluez5')
            or props.get('device.bus') in ('usb', 'bluetooth')):
        return False
    if props.get('media.class', 'Audio/Sink') != 'Audio/Sink' or str(
            props.get('node.virtual')).lower() in ('true', '1'):
        return False
    port = active_port(sink)
    if port is None:
        return False
    for item in (sink, port):
        value = item.get('availability', item.get('available'))
        if str(value).strip().lower() in ('false', 'no', 'unavailable', 'not available', 'unplugged'):
            return False
    # A real speaker also has a monitor_source and may share a card with HDMI.
    # Inspect only this endpoint and its active port.
    fields = [name, sink.get('description'), sink.get('driver'),
              port.get('name'), port.get('description'), port.get('type')]
    fields.extend(props.get(k) for k in (
        'node.name', 'node.description', 'node.nick', 'device.name', 'device.description',
        'device.class', 'device.profile.name', 'device.profile.description',
        'alsa.name', 'alsa.id', 'api.alsa.path'))
    return not any(EXCLUDED.search(str(field)) for field in fields)


def bluetooth_address(sink):
    props = sink.get('properties') or {}
    for value in (props.get('api.bluez5.address'), props.get('device.address'),
                  props.get('bluez.path'), sink['name']):
        match = ADDRESS.search(str(value))
        if match:
            return re.sub('[_-]', ':', match.group().upper())
    return ''


def choose(sinks, config, default):
    choices = [s for s in sinks if eligible(s)]
    saved = config.get('audio_sink')
    port = config.get('audio_port')
    address = config.get('audio_address')
    if isinstance(address, str) and ADDRESS.fullmatch(address):
        address = re.sub('[_-]', ':', address.upper())
        for sink in choices:
            if bluetooth_address(sink) == address:
                return sink
    for sink in choices:
        if sink['name'] == saved and (not port or active_port(sink).get('name') == port):
            return sink
    for sink in choices:
        if sink['name'] == default:
            return sink
    if choices:
        return next((s for s in choices if s.get('state') == 'RUNNING'), choices[0])
    return None


def action(sink, key):
    name = sink['name']
    if key == 'mute':
        return ['set-sink-mute', name, 'toggle']
    delta = {'up': STEP, 'down': -STEP}[key]
    levels = [v['value'] for v in sink['volume'].values()]
    if not levels or any(type(v) is not int or v < 0 for v in levels):
        raise ValueError('Missing speaker volume')
    # Preserve channel balance and cap the loudest channel at 100%.
    highest = max(levels)
    target = min(FULL, max(0, highest + delta))
    values = [round(v * target / highest) if highest else target for v in levels]
    return ['set-sink-volume', name, *map(str, values)]


def main(key):
    state = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'sk-jukebox-linux'
    runtime = Path(os.environ.get('XDG_RUNTIME_DIR') or state)
    runtime.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Serialize rapid key repeats so every increment uses the preceding result.
    with (runtime / 'jukebox-media-keys.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            config = json.loads((state / 'settings.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            config = {}
        sinks = json.loads(pactl('-f', 'json', 'list', 'sinks'))
        default = pactl('get-default-sink')
        sink = choose(sinks, config if isinstance(config, dict) else {}, default)
        if sink is not None:
            pactl(*action(sink, key))


if __name__ == '__main__':
    if len(sys.argv) != 2 or sys.argv[1] not in ('up', 'down', 'mute'):
        sys.exit('Use up, down or mute')
    try:
        main(sys.argv[1])
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError):
        sys.exit('Could not adjust the speaker. Check pactl and the desktop audio service.')
