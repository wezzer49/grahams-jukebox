"""User-confirmed, code-only updates from the public main branch."""
from dataclasses import dataclass
import fcntl
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import sk_boot as boot
from sk_update_source import UpdateError, blob_id, download, latest


@dataclass(frozen=True)
class Update:
    revision: str
    summary: str
    changes: tuple[str, ...]


def current_version():
    if boot.running == boot.BUNDLED:
        return 'Bundled build · ' + boot.fingerprint(boot.APP_DIR)[:9]
    return 'GitHub · ' + boot.running[:9]


def pending_update():
    return 'pending' in boot.state()


def can_rollback():
    data = boot.state()
    return 'previous' in data and 'pending' not in data


def _compare():
    revision, summary, files = latest()
    required = {'sk_boot.py', 'sk_jukebox.py', 'sk_update.py', 'sk_update_source.py',
                'sk_config.py', 'sk_options.py', 'sk_update_ui.py'}
    if not required.issubset(files):
        raise UpdateError('This GitHub version is missing required player files.')
    # The original launcher is always local, including its recovery path.
    files = {k: v for k, v in files.items() if k != 'sk_boot.py'}
    local = boot.sources(boot.folder(boot.running))
    changed = tuple(sorted(name for name in local.keys() | files.keys()
                           if name not in local or blob_id(local[name]) != files.get(name)))
    return Update(revision, summary, changed), files


def check_update() -> Update:
    return _compare()[0]


def _smoke_test(path):
    # The same Python, Qt and local runtime will be used after the restart.
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', SK_JUKEBOX_SILENT='1')
    probe = ('import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); '
             'import sk_boot; sk_boot.activate(Path(sys.argv[2])); '
             'import sk_jukebox, sk_options, sk_setup, sk_update; '
             'from sk_jukebox import Jukebox, main; from sk_update_ui import UpdatePanel')
    try:
        result = subprocess.run([sys.executable, '-B', '-c', probe, str(boot.APP_DIR), str(path)],
                                cwd=path, env=env, timeout=25, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        raise UpdateError('Could not test this update. Your current player is unchanged.') from None
    if result.returncode != 0:
        raise UpdateError('This update cannot start on this device. Your current player is unchanged.')


def _stage(update):
    offer, files = _compare()
    if not offer.changes or offer != update:
        raise UpdateError('The available update changed. Please check again.')
    data = download(offer.revision, files)
    with tempfile.TemporaryDirectory(dir=boot.STORE) as directory:
        temp = Path(directory)
        for name, content in data.items():
            try:
                compile(content, name, 'exec')
            except (SyntaxError, ValueError):
                raise UpdateError('This update is incompatible with the installed Python version.') from None
            (temp / name).write_bytes(content)
        _smoke_test(temp)
        if boot.sources(temp) != data:
            raise UpdateError('The staged player failed verification.')
        (temp / 'fingerprint').write_text(boot.fingerprint(temp))
        dest = boot.STORE / offer.revision
        if dest.exists():
            # A previously rolled back version may be selected again.
            if boot.sources(boot.folder(offer.revision)) != data:
                raise UpdateError('The saved version differs from GitHub.')
        else:
            temp.rename(dest)
    return offer.revision


def _prepare(update):
    try:
        boot.STORE.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (boot.STORE / 'install.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            data = boot.state()
            if 'pending' in data or data['current'] != boot.running:
                raise UpdateError('Restart the player before making another change.')
            if update is None:
                if 'previous' not in data:
                    raise UpdateError('There is no previous version to restore.')
                version = data['previous']
                boot.folder(version)
            else:
                version = _stage(update)
            if boot.state() != data:
                raise UpdateError('The installed player changed. Please check again.')
            boot.save(dict(data, pending=version))
    except BlockingIOError:
        raise UpdateError('Another update is in progress.') from None
    except (OSError, ValueError):
        raise UpdateError('Could not prepare this version. Check storage space and permissions.') from None


def install_update(update: Update):
    _prepare(update)


def rollback():
    _prepare(None)
