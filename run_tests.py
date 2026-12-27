"""Run from the player directory with python3 -B run_tests.py.

Requires Python 3.11+, PySide6 6.8+, NumPy, Segno and FFmpeg with libmp3lame.
The test player runs offscreen, with no speakers or user settings.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from PySide6.QtGui import QImage


def fixtures(root):
    # The level meter tests require changing, nonzero PCM. Never open an audio device.
    noise = 'anoisesrc=r=24000:a=0.025:s=42'
    command = ['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i']
    subprocess.run(command + [noise, '-t', '0.52', '-c:a', 'pcm_s16le', 'page-turn.wav'],
                   cwd=root, check=True)
    subprocess.run(command + [noise, '-t', '15', '-c:a', 'libmp3lame', 'sample.mp3'],
                   cwd=root, check=True)
    subprocess.run(command + ['anullsrc=r=16000:cl=stereo', '-t', '1.5', 'speaker-check.wav'],
                   cwd=root, check=True)
    (root / 'Greetings').mkdir()
    for key in ('ready', 'welcome'):
        shutil.copyfile(root / 'speaker-check.wav', root / 'Greetings' / f'{key}.wav')
    for i in range(1, 11):
        album = root / 'Demo Music' / f'Artist {i:02}' / f'Album {i:02}'
        album.mkdir(parents=True)
        image = QImage(64, 64, QImage.Format.Format_RGB32)
        image.fill(0x305070 + 0x100800 * i)
        image.save(str(album / 'folder.png'))
        for j in range(1, 4):
            shutil.copyfile(root / 'sample.mp3', album / f'{j:02} - Track {i:02}-{j:02}.mp3')


def run(source):
    if not (source / 'sk_jukebox.py').is_file() or not (source / 'tests/test_audio.py').is_file():
        sys.exit('Run this from the player directory containing sk_jukebox.py and tests/.')
    with TemporaryDirectory(prefix='jukebox-tests-') as directory:
        root = Path(directory)
        (root / 'tests').mkdir()
        # Explicit allowlist. Never copy music, artwork, wheels, local settings or previews.
        for pattern in ('*.py', 'tests/test_*.py', 'com.spotify.Client.flatpakref'):
            for path in source.glob(pattern):
                if path.is_file() and not path.is_symlink():
                    shutil.copyfile(path, root / path.relative_to(source))
        fixtures(root)
        bus = f'unix:path={root}/no-bus'
        env = dict(os.environ, HOME=directory, TMPDIR=directory, XDG_RUNTIME_DIR=directory,
                   XDG_CONFIG_HOME=str(root / 'config'), XDG_DATA_HOME=str(root / 'data'),
                   XDG_CACHE_HOME=str(root / 'cache'), QT_QPA_PLATFORM='offscreen',
                   SK_JUKEBOX_SILENT='1', SK_JUKEBOX_VIDEO_ONLY='0', SK_JUKEBOX_WAIT_FOR_SPEAKER='0',
                   DBUS_SESSION_BUS_ADDRESS=bus, DBUS_SYSTEM_BUS_ADDRESS=bus)
        return subprocess.run([sys.executable, '-B', '-m', 'unittest', 'discover', '-s', 'tests'],
                              cwd=root, env=env).returncode


if __name__ == '__main__':
    sys.exit(run(Path.cwd()))
