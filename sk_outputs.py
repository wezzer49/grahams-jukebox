"""Discover Qt audio outputs and optionally route ports and Spotify via pactl."""
from dataclasses import dataclass
import json
import os
import re
import subprocess


@dataclass(frozen=True)
class Output:
    sink: str
    port: str
    label: str
    available: bool = True
    active: bool = True
    address: str = ''
    default: bool = False
    running: bool = False


def video_only():
    return os.environ.get('SK_JUKEBOX_VIDEO_ONLY') == '1'


_DISPLAY = re.compile(
    r'hdmi|display[ _-]*(?:port|audio)|monitor|dummy|(?:^|[^a-z0-9])(?:dp|null)(?![a-z])', re.I)


def display_output(*fields):
    return any(_DISPLAY.search(str(value)) for value in fields)


def _excluded(device, port):
    # Check just this endpoint and port. Other ports on the same Intel card
    # can be HDMI while the selected one is a perfectly usable analogue jack.
    props = _properties(device)
    if not port:
        active = device.get('active_port')
        port = active if isinstance(active, dict) else {'name': active}
    return display_output(
        device.get('name'), device.get('description'), device.get('driver'),
        port.get('name'), port.get('type'), port.get('description'),
        *(props.get(k) for k in ('node.name', 'node.description', 'node.nick',
                                 'device.name', 'device.description',
                                 'device.profile.name', 'device.profile.description',
                                 'alsa.id', 'alsa.name', 'api.alsa.path')))


class OutputError(RuntimeError):
    """A routing problem suitable for the local audio settings screen."""


def _pactl(*args):
    # PulseAudio localises even the JSON port availability strings.
    try:
        result = subprocess.run(
            ['pactl', *args], capture_output=True, text=True, encoding='utf-8',
            errors='replace', timeout=4, env=dict(os.environ, LC_ALL='C'))
    except FileNotFoundError:
        raise OutputError('Audio routing needs pactl. Install the PulseAudio tools.') from None
    except subprocess.TimeoutExpired:
        raise OutputError('The audio service took too long to respond. Try again.') from None
    except OSError:
        raise OutputError('Could not start pactl. Check the PulseAudio tools.') from None
    if result.returncode:
        if args[0] == 'set-sink-port':
            raise OutputError('Could not switch the audio port. Check the cable and try again.')
        if args[0] == 'move-sink-input':
            raise OutputError('Could not move Spotify audio. Check playback and try again.')
        raise OutputError('Could not read the audio service. Check Linux sound settings.')
    return result.stdout.strip()


def _list(kind):
    try:
        data = json.loads(_pactl('-f', 'json', 'list', kind))
    except ValueError:
        data = None
    if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
        raise OutputError('Could not read the audio list. Check that pactl supports JSON.')
    return data


def _properties(item):
    props = item.get('properties')
    return props if isinstance(props, dict) else {}


def _ports(device):
    ports = device.get('ports')
    if isinstance(ports, dict):
        ports = [dict(info, name=name) for name, info in ports.items() if isinstance(info, dict)]
    if not isinstance(ports, list):
        return []
    return [port for port in ports if isinstance(port, dict) and port.get('name')
            and isinstance(port['name'], str)]


def _active(device):
    active = device.get('active_port')
    return active.get('name') if isinstance(active, dict) else active


def _available(port):
    value = port.get('availability', port.get('available'))
    # An unmonitored jack has unknown availability and is still selectable.
    return value is not False and str(value).strip().lower() not in (
        'not available', 'unavailable', 'unplugged', 'no', 'false')


_MAC = re.compile(r'(?<![0-9a-f])(?:[0-9a-f]{2}[:_-]){5}[0-9a-f]{2}(?![0-9a-f])', re.I)


def _device(sink, label, props):
    info = ' '.join([sink, label] + [str(props.get(k, '')) for k in (
        'device.bus', 'device.api', 'device.name', 'device.bus_path', 'device.icon_name')]).lower()
    if 'bluetooth' in info or 'bluez' in info or props.get('api.bluez5.address'):
        for value in (props.get('api.bluez5.address'), props.get('device.address'),
                      props.get('device.string'), props.get('bluez.path'), info):
            match = _MAC.search(str(value))
            if match:
                return 'Bluetooth', re.sub('[_-]', ':', match.group().upper())
        return 'Bluetooth', ''
    if 'hdmi' in info or 'displayport' in info:
        return 'HDMI', ''
    if 'usb' in info:
        return 'USB', ''
    return '', ''


def _label(label, kind, port, shared):
    name = str(port.get('description') or '')
    detail = f"{port.get('name', '')} {port.get('type', '')} {name}".lower()
    if kind != 'Bluetooth':
        if 'headphone' in detail or 'headset' in detail:
            name = (name or 'Headphones') + ' (3.5 mm jack)'
        elif 'lineout' in detail or 'line out' in detail or 'line-out' in detail:
            name = (name or 'Line out') + ' (3.5 mm jack)'
        elif 'speaker' in detail:
            name = name or 'Speakers'
        elif 'hdmi' in detail or 'displayport' in detail:
            kind = 'HDMI'
    if shared and not name:
        name = port['name'].replace('-', ' ')
    parts = [label]
    if name and name.lower() not in label.lower():
        parts.insert(0, name)
    if kind and not any(kind.lower() in text.lower() for text in parts):
        parts.insert(0, kind)
    return ' · '.join(parts)


def outputs(devices) -> list[Output]:
    """Enrich only the endpoints the Qt player can actually select."""
    try:
        sinks = {s['name']: s for s in _list('sinks') if isinstance(s.get('name'), str)}
    except OutputError:
        sinks = {}
    choices = []
    guard = video_only()
    for sink, label, default in devices:
        if not sink:
            continue
        device = sinks.get(sink, {})
        label = label or str(device.get('description') or sink)
        kind, address = _device(sink, label, _properties(device))
        ports = _ports(device)
        for port in ports or [{}]:
            if guard and (display_output(sink, label) or _excluded(device, port)):
                continue
            # Only shared sinks require a physical switch after Qt selects the device.
            name = port['name'] if len(ports) > 1 else ''
            choices.append(Output(sink, name, _label(label, kind, port, bool(name)),
                                  _available(port), not name or name == _active(device),
                                  address, default, guard and device.get('state') == 'RUNNING'))
    return choices


def _sink(name):
    for device in _list('sinks'):
        if name and device.get('name') == name:
            return device
    raise OutputError('That audio output is no longer connected. Refresh the list.')


def use_port(sink: str, port: str):
    """Switch a shared output only after rechecking the jack at selection time."""
    if not port:
        return
    device = _sink(sink)
    selected = next((p for p in _ports(device) if p['name'] == port), None)
    if not selected or not _available(selected):
        raise OutputError('That audio port is unavailable. Check the plug and try again.')
    if port != _active(device):
        _pactl('set-sink-port', sink, port)


def _spotify(stream):
    # Only use application identity fields. Song titles and browser tabs can
    # contain "Spotify" even though their audio belongs to another application.
    props = _properties(stream)
    names = {'spotify', 'spotify-client', 'com.spotify.client', 'com.spotify.client.desktop'}
    identities = [os.path.basename(str(props.get('application.process.binary') or ''))]
    identities.extend(props.get(key) for key in (
        'application.id', 'app.id', 'flatpak.app-id', 'flatpak.app_id', 'pipewire.access.portal.app_id'))
    # Some Flatpak streams only expose the two names. Prefer the process or
    # app ID when present so a browser window named Spotify stays untouched.
    if not any(identities):
        identities = [props.get('application.name'), props.get('node.name')]
    return any(str(value).strip().lower() in names for value in identities)


def route_spotify(sink: str):
    """Move existing Spotify playback only. Leave the system default untouched."""
    streams = [s for s in _list('sink-inputs') if _spotify(s)]
    if not streams:
        return
    target = sink or _pactl('get-default-sink')
    device = _sink(target)
    if video_only():
        ports = _ports(device)
        active = next((p for p in ports if p['name'] == _active(device)), {})
        if _excluded(device, active) or (len(ports) == 1 and _excluded(device, ports[0])):
            raise OutputError('Spotify needs a speaker. Display audio is disabled.')
    if any(p['name'] == _active(device) and not _available(p) for p in _ports(device)):
        raise OutputError('The selected Spotify audio port is unplugged.')
    for stream in streams:
        if str(stream.get('sink')) in (target, str(device.get('index', ''))):
            continue
        index = str(stream.get('index'))
        if not index.isascii() or not index.isdecimal():
            raise OutputError('Could not identify the Spotify audio stream. Try again.')
        _pactl('move-sink-input', index, target)
