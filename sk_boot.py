"""Stable launcher for side-by-side player versions. Uses only the standard library."""
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile

APP_DIR = Path(__file__).resolve().parent
DEFAULT_INI = None
TAG_WHEEL = APP_DIR / 'mutagen.whl'
if TAG_WHEEL.is_file() and str(TAG_WHEEL) not in sys.path:
    sys.path.append(str(TAG_WHEEL))
BUNDLED = 'bundled'
RESTART = 75
MODULE = re.compile(r'sk_[a-z0-9_]+\.py')
REVISION = re.compile(r'[0-9a-f]{40}')
_data = Path(os.getenv('XDG_DATA_HOME', ''))
if not _data.is_absolute():
    _data = Path.home() / '.local/share'
STORE = _data / 'sk-jukebox-linux' / 'versions' / hashlib.sha256(os.fsencode(APP_DIR)).hexdigest()[:16]
running = BUNDLED
_trial = None


def sources(directory):
    return {p.name: p.read_bytes() for p in sorted(directory.glob('sk_*.py'))
            if MODULE.fullmatch(p.name) and p.name != 'sk_boot.py'
            and p.is_file() and not p.is_symlink()}


def fingerprint(directory):
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in sources(directory).items()}
    return hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()


def state():
    # A manual reinstall or git pull takes priority over a downloaded version.
    try:
        data = json.loads((STORE / 'versions.json').read_text())
        if (isinstance(data, dict) and data.get('base') == fingerprint(APP_DIR)
                and all(isinstance(v, str) and (v == BUNDLED or REVISION.fullmatch(v))
                        for k, v in data.items() if k in ('current', 'previous', 'pending'))
                and 'current' in data):
            return data
    except (OSError, ValueError):
        pass
    return {'current': BUNDLED, 'base': fingerprint(APP_DIR)}


def save(data):
    STORE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=STORE, mode='w', delete=False) as f:
        json.dump(data, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, STORE / 'versions.json')


def folder(version):
    if version == BUNDLED:
        return APP_DIR
    if not REVISION.fullmatch(version):
        raise ValueError('Invalid version')
    path = STORE / version
    if (path.is_symlink() or not (path / 'sk_jukebox.py').is_file()
            or (path / 'fingerprint').read_text() != fingerprint(path)):
        raise ValueError('Incomplete version')
    return path


def ready():
    """Promote a trial only after the new player has entered the Qt event loop."""
    global _trial
    if _trial:
        save(_trial)
        _trial = None


def restart():
    args = [str(APP_DIR / 'sk_jukebox.py')] + [a for a in sys.argv[1:] if a != '--setup']
    os.execv(sys.executable, [sys.executable, '-B', *args])


def activate(path):
    # Missing modules must fail rather than load a mix of two builds.
    sys.path[:] = [str(path)] + [entry for entry in sys.path
                                if Path(entry).resolve() not in (APP_DIR, path)]


def launch():
    global running, _trial
    data = state()
    target = data.pop('pending', None)
    if target:
        # Consume the request before executing new code. Even an abrupt exit
        # before ready() leaves the last working build selected next time.
        save(data)
        _trial = dict(data, previous=data['current'], current=target)
    running = target or data['current']
    try:
        if running != BUNDLED:
            activate(folder(running))
        from sk_jukebox import main
        result = main()
    except Exception:
        if not _trial and running == BUNDLED:
            raise
        import traceback
        traceback.print_exc()
        if not _trial:
            save(dict(data, current=BUNDLED))
        restart()
    if result == RESTART:
        restart()
    return result
