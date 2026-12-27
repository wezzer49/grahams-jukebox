"""Offline checks using a disposable installation and a simulated GitHub listing."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import sk_boot as boot
import sk_update as updates

REV = 'b' * 40


class VersionTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        app = self.temp / 'installed player'
        app.mkdir()
        for path in boot.APP_DIR.glob('sk_*.py'):
            shutil.copy2(path, app / path.name)
        self.env = dict(os.environ, HOME=str(self.temp), XDG_DATA_HOME=str(self.temp / 'data'),
                        XDG_CONFIG_HOME=str(self.temp / 'config'),
                        QT_QPA_PLATFORM='offscreen', SK_JUKEBOX_SILENT='1')
        root = self.run_at(app, 'import sk_boot; print(sk_boot.STORE)')
        self.enterContext(patch.object(boot, 'STORE', Path(root)))
        self.enterContext(patch.object(boot, 'APP_DIR', app))
        self.enterContext(patch.object(boot, 'running', boot.BUNDLED))
        self.app = app
        self.local = boot.sources(app)
        self.remote = dict(self.local)
        self.latest = self.enterContext(patch.object(updates, 'latest', side_effect=self.listing))
        self.download = self.enterContext(patch.object(updates, 'download', return_value=self.remote))

    def listing(self):
        files = {name: updates.blob_id(data) for name, data in self.remote.items()}
        files['sk_boot.py'] = updates.blob_id((self.app / 'sk_boot.py').read_bytes())
        return REV, 'A player change', files

    def run_at(self, path, code):
        return subprocess.check_output([sys.executable, '-B', '-c', code], cwd=path,
                                       env=self.env, text=True, timeout=30).strip()

    def install(self, extra=b''):
        self.remote['sk_brand.py'] += b'\n# staged version\n' + extra
        offer = updates.check_update()
        self.assertEqual(offer.changes, ('sk_brand.py',))
        updates.install_update(offer)
        self.download.assert_called_once()

    def start(self):
        # Exercise the real bootstrap in a clean interpreter, stopping just after promotion.
        return self.run_at(self.app, """
import sk_boot
from pathlib import Path
from PySide6.QtWidgets import QApplication
ready = sk_boot.ready
def finish():
    ready()
    QApplication.closeAllWindows()
sk_boot.ready = finish
assert sk_boot.launch() == 0
import sk_brand, sk_config, sk_audio, sk_jukebox
assert sk_config.BASE == sk_boot.APP_DIR
assert sk_audio._TURN_WAV.parent == sk_boot.APP_DIR
assert sk_boot.folder(sk_boot.running) == Path(sk_jukebox.__file__).parent
assert sk_boot.folder(sk_boot.running) == Path(sk_brand.__file__).parent
print(sk_boot.running)
""").splitlines()[-1]

    def test_missing_player_module_must_not_load_from_old_build(self):
        del self.remote['sk_brand.py']
        with self.assertRaises(updates.UpdateError):
            updates.install_update(updates.check_update())
        self.assertFalse(updates.pending_update())

    def test_equal_files_skip_download_and_non_player_changes(self):
        (self.app / 'notes.md').write_text('changes')
        self.assertEqual(updates.check_update().changes, ())
        self.assertFalse(updates.pending_update())
        self.assertFalse(updates.can_rollback())
        self.download.assert_not_called()
        self.assertFalse(boot.STORE.exists())

    def test_install_restart_and_restore_preserve_files(self):
        music = self.app / 'Music'
        music.mkdir()
        sample = music / 'keep.txt'
        sample.write_text('unchanged')
        self.install()
        self.assertTrue(updates.pending_update())
        self.assertEqual(boot.state()['current'], boot.BUNDLED)
        with self.assertRaises(updates.UpdateError):
            updates.rollback()
        self.assertEqual(self.start(), REV)
        boot.running = REV
        self.assertEqual(updates.check_update().changes, ())
        self.assertTrue(updates.can_rollback())
        updates.rollback()
        self.assertEqual(self.start(), boot.BUNDLED)
        self.assertEqual(boot.sources(self.app), self.local)
        self.assertEqual(sample.read_text(), 'unchanged')

    def test_earlier_offer_or_incomplete_build_cannot_install(self):
        self.remote['sk_brand.py'] += b'\n'
        offer = updates.check_update()
        self.remote['sk_disc.py'] += b'\n'
        with self.assertRaises(updates.UpdateError):
            updates.install_update(offer)
        del self.remote['sk_jukebox.py']
        with self.assertRaises(updates.UpdateError):
            updates.check_update()
        self.download.assert_not_called()
        self.assertFalse(updates.pending_update())

    def test_bad_python_or_missing_dependency_keeps_old_player(self):
        for body in (b'invalid python!', b'import nonexisting_player_test_module'):
            with self.subTest(body=body):
                self.remote['sk_brand.py'] = self.local['sk_brand.py'] + b'\n' + body
                with self.assertRaises(updates.UpdateError):
                    updates.install_update(updates.check_update())
                self.assertFalse(updates.pending_update())
                self.assertEqual(boot.sources(self.app), self.local)

    def test_incomplete_trial_uses_previous_player_next_time(self):
        self.install()
        self.run_at(self.app, """
import sk_boot, sys, types
sys.modules['sk_jukebox'] = types.SimpleNamespace(main=lambda: 1)
sk_boot.launch()
""")
        self.assertFalse(updates.pending_update())
        self.assertEqual(self.start(), boot.BUNDLED)

    def test_tampered_or_missing_version_cannot_start(self):
        self.install()
        (boot.STORE / REV / 'sk_brand.py').write_text('incomplete')
        with self.assertRaises(ValueError):
            boot.folder(REV)

    def test_restart_preserves_interpreter_and_cabinet_flag(self):
        with patch.object(sys, 'argv', ['sk_jukebox.py', '--nuc', '--setup']), \
                patch.object(os, 'execv') as execute:
            boot.restart()
        execute.assert_called_once_with(sys.executable, [sys.executable, '-B',
                                       str(self.app / 'sk_jukebox.py'), '--nuc'])
