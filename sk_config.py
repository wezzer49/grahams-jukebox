"""Translate the supported SK 4.x settings and virtual keys to native Qt."""
import configparser
import json
import os
from pathlib import Path
from PySide6.QtCore import Qt
from sk_cabinet import checked
from sk_greeting import GREETINGS

BASE = Path(__file__).resolve().parent
QUEUE_LIMIT = 3
THEMES = {'classic': 'Classic', 'midnight': 'Midnight', 'vinyl': 'Vinyl', 'flipbook': 'Flipbook'}
STATE = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'sk-jukebox-linux' / 'settings.json'
K = Qt.Key
_VIRTUAL = {8: K.Key_Backspace, 13: K.Key_Return, 27: K.Key_Escape, 33: K.Key_PageUp,
            34: K.Key_PageDown, 35: K.Key_End, 36: K.Key_Home, 37: K.Key_Left,
            38: K.Key_Up, 39: K.Key_Right, 40: K.Key_Down, 190: K.Key_Period,
            188: K.Key_Comma, 192: K.Key_QuoteLeft}
_VIRTUAL.update({112 + i: int(K.Key_F1) + i for i in range(12)})
_KEYS = {
    20: ('Previous page', 37), 21: ('Next page', 39), 22: ('Up', 38), 23: ('Down', 40),
    24: ('Select', 13), 25: ('Backspace', 8), 26: ('Back', 27), 27: ('Pause', 80),
    28: ('Random', 82), 29: ('Next track', 78), 30: ('Clear queue', 67),
    31: ('Find', 70), 32: ('Jump to artist', 74), 33: ('Track list', 76),
    36: ('Volume up', 33), 37: ('Volume down', 34), 40: ('Forward 5 seconds', 190),
    41: ('Back 5 seconds', 188), 42: ('About', 65), 43: ('Help', 72), 44: ('Quit', 81),
    45: ('Refresh', 116), 46: ('Export lists', 69), 47: ('Clock', 84),
    48: ('Screen saver', 83), 49: ('Options', 79), 50: ('Copy playing song', 77),
    51: ('Album 1', 112), 52: ('Album 2', 113), 53: ('Album 3', 114), 54: ('Album 4', 115),
}


def defaults(path=None):
    ini = configparser.ConfigParser(interpolation=None, strict=False)
    if path is not None:
        ini.read(path, encoding='cp1252')
    bindings = {}
    for idx, (name, fallback) in _KEYS.items():
        key = ini.getint('Keys', f'KeySet{idx}', fallback=fallback)
        bindings[name] = int(_VIRTUAL.get(key, key))
    bindings.update({'Full screen': int(K.Key_F11), 'Singles': int(K.Key_Slash),
                     'Queue shortcut': int(K.Key_Asterisk)})
    yes = ini.getboolean
    config = dict(roots=[str(BASE / 'Music')], usb=False, demo=True, volume=45, bindings={},
                  audio_sink='', audio_port='', audio_label='', audio_address='',
                  greeting='ready' if (BASE / 'Greetings/ready.wav').is_file() else 'off',
                  setup_done=False, spotify_enabled=False, theme='classic', page_sound=True, cabinet={},
                  tags=yes('Directories', 'UseID3Tags', fallback=False),
                  # The old step only controlled overlap, not the number of covers.
                  page_size=4,
                  whole=yes('Display', 'DisplayAllTracks', fallback=False) or
                        yes('Display', 'StillUseAllTracks', fallback=True),
                  auto=yes('General', 'AutoAccept', fallback=False),
                  duplicates=yes('General', 'AllowDupes', fallback=False),
                  restore=yes('General', 'RestoreQueue', fallback=True),
                  fullscreen=not yes('Display', 'Windowed', fallback=True))
    return config, bindings


def load(path):
    config, bindings = defaults()
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    for key, default in config.items():
        if type(data.get(key)) is type(default):
            config[key] = data[key]
    # Existing configured cabinets already had Spotify mode before the opt-in.
    if 'spotify_enabled' not in data and config['setup_done']:
        config['spotify_enabled'] = True
    config['roots'] = [p for p in config['roots'] if isinstance(p, str) and Path(p).is_absolute()]
    config['volume'] = max(0, min(100, config['volume']))
    config['cabinet'] = checked(config['cabinet'])
    if config['greeting'] not in GREETINGS:
        config['greeting'] = 'ready'
    if config['theme'] not in THEMES:
        config['theme'] = 'classic'
    config['page_size'] = 2 if config['page_size'] == 2 else 4
    overrides = {k: v for k, v in config['bindings'].items() if k in bindings and
                 isinstance(v, int) and 0 < v < K.Key_unknown and
                 not K.Key_0 <= v <= K.Key_9 and v != K.Key_F12}
    config['bindings'] = overrides if len(set((bindings | overrides).values())) == len(bindings) else {}
    saved = data.get('pending')
    pending = [p for p in saved if isinstance(p, str)] if config['restore'] and isinstance(saved, list) else []
    return config, bindings, pending


def save(path, config, pending):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(f'.{os.getpid()}.tmp')
    temp.write_text(json.dumps(dict(config, pending=pending if config['restore'] else []),
                               indent=2), encoding='utf-8')
    temp.replace(path)
