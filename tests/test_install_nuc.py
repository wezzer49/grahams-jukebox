"""Use a disposable home, synthetic player and fake services for every install."""
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from io import StringIO
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import install_nuc as nuc
from sk_brand import APP_NAME


class NucInstallerTests(unittest.TestCase):
    def setUp(self):
        area = TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.home = Path(area.name) / "Test Home"
        root = self.home / "Jukebox 100% $test"
        root.mkdir(parents=True)
        for name in ("sk_jukebox.py", "sk-jukebox.svg"):
            (root / name).touch()
        self.exe = self.home / "test venv" / "bin" / "python3"
        self.exe.parent.mkdir(parents=True)
        self.exe.symlink_to(sys.executable)
        self.startup = self.home / "cfg/autostart" / nuc.shortcut.NAME
        self.menu = self.home / "data/applications" / nuc.shortcut.NAME
        self.log = StringIO()
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(redirect_stdout(self.log))
        stack.enter_context(redirect_stderr(self.log))
        stack.enter_context(patch.dict(os.environ, HOME=str(self.home),
                                      XDG_CONFIG_HOME=str(self.home / "cfg"),
                                      XDG_DATA_HOME=str(self.home / "data")))
        stack.enter_context(patch.object(nuc.shortcut, "ROOT", root))
        stack.enter_context(patch.object(sys, "executable", str(self.exe)))
        self.player = stack.enter_context(patch.object(nuc, "check_player"))
        self.wifi = stack.enter_context(patch.object(nuc, "check_wifi"))
        stack.enter_context(patch("sk_library._tag_reader", return_value=None))

    def test_check_is_read_only_and_offline_install_is_allowed(self):
        self.wifi.side_effect = ImportError("gi")
        self.assertEqual(nuc.main(["--check"]), 0)
        self.assertIn("Offline playback", self.log.getvalue())
        self.assertIn("Mutagen", self.log.getvalue())
        self.assertFalse(self.startup.parent.exists())
        self.assertFalse(self.menu.parent.exists())
        self.assertEqual(nuc.main([]), 0)
        self.assertIn("automatic login", self.log.getvalue())
        self.assertEqual(self.menu.read_bytes(), self.startup.read_bytes())
        entry = self.menu.read_text()
        self.assertIn(f"Name={APP_NAME}", entry.splitlines())
        self.assertIn(nuc.shortcut.MARKER, entry.splitlines())
        self.assertIn(f'Exec="{self.exe}" -B "', entry)
        self.assertIn('100%% \\\\$test/sk_jukebox.py" --nuc', entry)
        if shutil.which("desktop-file-validate"):
            subprocess.run(["desktop-file-validate", str(self.menu), str(self.startup)], check=True)

    def test_reinstall_and_remove_only_autostart(self):
        self.assertEqual(nuc.main([]), 0)
        self.startup.write_text(self.startup.read_text().replace("--nuc", "--obsolete"))
        self.assertEqual(nuc.main([]), 0)
        menu = self.menu.read_bytes()
        self.assertEqual(self.startup.read_bytes(), menu)
        self.player.side_effect = AssertionError("Removal must work without the GUI packages")
        for _ in range(2):
            self.assertEqual(nuc.main(["--remove-autostart"]), 0)
            self.assertFalse(self.startup.exists())
            self.assertEqual(self.menu.read_bytes(), menu)

    def test_unrelated_autostart_cannot_be_overwritten_or_removed(self):
        self.startup.parent.mkdir(parents=True)
        self.startup.write_text("[Desktop Entry]\nName=Other\n")
        for args in ([], ["--remove-autostart"]):
            self.assertEqual(nuc.main(args), 1)
            self.assertEqual(self.startup.read_text(), "[Desktop Entry]\nName=Other\n")
            self.assertFalse(self.menu.exists())

    def test_symlink_is_preserved_even_if_target_is_managed(self):
        self.menu.parent.mkdir(parents=True)
        target = self.home / "different.desktop"
        target.write_text(nuc.shortcut.MARKER)
        self.menu.symlink_to(target)
        self.assertEqual(nuc.main([]), 1)
        self.assertTrue(self.menu.is_symlink())
        self.assertEqual(target.read_text(), nuc.shortcut.MARKER)
        self.assertFalse(self.startup.exists())

    def test_missing_required_package_blocks_both_entries(self):
        self.player.side_effect = ImportError("PySide6.QtMultimedia")
        self.assertEqual(nuc.main([]), 1)
        self.assertIn("PySide6.QtMultimedia", self.log.getvalue())
        self.assertFalse(self.menu.exists())
        self.assertFalse(self.startup.exists())

    def test_default_paths_when_xdg_unset_or_relative(self):
        os.environ.pop("XDG_CONFIG_HOME")
        os.environ["XDG_DATA_HOME"] = "relative"
        self.assertEqual(nuc.main([]), 0)
        for folder in (".config/autostart", ".local/share/applications"):
            self.assertTrue((self.home / folder / nuc.shortcut.NAME).is_file())
