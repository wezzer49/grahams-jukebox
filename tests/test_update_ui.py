"""Options can check, stage, and request a restart without touching GitHub or disk."""
import threading
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

import sk_update
from sk_config import defaults
from sk_options import Options


OFFER = sk_update.Update('abcd12345' + '0' * 31, '<b>New player</b>', ('sk_options.py',))
CHOICE = QMessageBox.StandardButton


class UpdateTabTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(['update-tests', '-platform', 'offscreen'])

    def setUp(self):
        self.enterContext(patch.object(sk_update, 'current_version', return_value='Bundled build'))
        self.pending = self.enterContext(patch.object(sk_update, 'pending_update', return_value=False))
        self.enterContext(patch.object(sk_update, 'can_rollback', return_value=True))
        self.check = self.enterContext(patch.object(sk_update, 'check_update', return_value=OFFER))
        self.install = self.enterContext(patch.object(sk_update, 'install_update'))
        self.restore = self.enterContext(patch.object(sk_update, 'rollback'))
        with patch.object(Options, 'screen') as screen:
            screen.return_value.availableGeometry.return_value = QRect(0, 0, 533, 440)
            self.dialog = Options(*defaults())
        self.addCleanup(self.close)
        self.panel = self.dialog.updates
        self.dialog.show()

    def close(self):
        self.dialog.close()
        self.dialog.deleteLater()
        QTest.qWait(10)

    def open_tab(self):
        tabs = self.dialog.tabs
        tabs.setCurrentIndex(tabs.count() - 1)
        self.app.processEvents()
        self.assertEqual(tabs.tabText(tabs.currentIndex()), 'Updates')
        self.assertIn('Bundled build', self.panel.version.text())
        self.check.assert_not_called()

    def wait(self):
        deadline = time.monotonic() + 3
        while self.panel.poll.isActive() and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertFalse(self.panel.poll.isActive())
        self.app.processEvents()

    def test_keyboard_check_then_install_then_confirm_player_restart(self):
        self.open_tab()
        panel = self.panel
        self.assertTrue(panel.check.visibleRegion().contains(panel.check.rect().center()))
        QTest.keyClick(panel.check, Qt.Key.Key_Enter)
        self.wait()
        self.assertIn('abcd12345', panel.status.text())
        self.assertEqual(panel.detail.textFormat(), Qt.TextFormat.PlainText)
        self.assertEqual(panel.detail.text(), OFFER.summary)
        self.install.assert_not_called()
        self.assertTrue(panel.install.visibleRegion().contains(panel.install.rect().center()))
        self.assertTrue(panel.install.hasFocus())
        release = threading.Event()
        self.install.side_effect = lambda _: release.wait(3)
        try:
            QTest.keyClick(panel.install, Qt.Key.Key_Return)
            self.assertFalse(self.dialog.tabs.isTabEnabled(0))
            self.assertFalse(self.dialog.setup_button.isEnabled())
            QTest.keyClick(self.dialog, Qt.Key.Key_Escape)
            self.assertTrue(self.dialog.isVisible())
        finally:
            release.set()
        self.wait()
        self.install.assert_called_once_with(OFFER)
        self.assertTrue(self.dialog.tabs.isTabEnabled(0))
        self.assertTrue(panel.restart.isVisible())
        self.assertTrue(panel.restart.hasFocus())
        self.assertFalse(self.dialog.restart_requested)
        with patch.object(QMessageBox, 'question', side_effect=[CHOICE.Cancel, CHOICE.Yes]) as question:
            panel.restart.click()
            self.assertIn('clears the queue', question.call_args.args[2])
            self.assertFalse(self.dialog.restart_requested)
            panel.restart.click()
        self.assertTrue(self.dialog.restart_requested)
        self.assertEqual(self.dialog.result(), QDialog.DialogCode.Accepted)

    def test_retry_handles_offline_error_then_no_changes(self):
        self.open_tab()
        self.check.side_effect = [sk_update.UpdateError('Offline'), RuntimeError('private details'),
                                  sk_update.Update(OFFER.revision, OFFER.summary, ())]
        for message in ('Offline', 'Please try again', 'abcd12345'):
            self.panel.check.click()
            self.wait()
            self.assertIn(message, self.panel.detail.text())
            self.assertNotIn('private details', self.panel.detail.text())
            self.assertFalse(self.panel.install.isVisible())
        self.assertIn('up to date', self.panel.status.text())

    def test_staging_failure_unlocks_player(self):
        self.open_tab()
        self.install.side_effect = sk_update.UpdateError('Check again')
        self.panel.check.click()
        self.wait()
        self.panel.install.click()
        self.wait()
        self.assertTrue(self.panel.check.isEnabled())
        self.assertTrue(self.dialog.setup_button.isEnabled())
        self.assertFalse(self.panel.restart.isVisible())
        self.assertEqual(self.panel.detail.text(), 'Check again')

    def test_restore_requires_confirmation_and_does_not_restart(self):
        self.open_tab()
        with patch.object(QMessageBox, 'question', side_effect=[CHOICE.Cancel, CHOICE.Yes]):
            self.panel.restore.click()
            self.restore.assert_not_called()
            self.panel.restore.click()
        self.wait()
        self.restore.assert_called_once_with()
        self.assertTrue(self.panel.restart.isVisible())
        self.assertFalse(self.dialog.restart_requested)

    def test_pending_on_reopen_only_offers_restart(self):
        self.pending.return_value = True
        self.open_tab()
        self.assertTrue(self.panel.restart.isVisible())
        for button in (self.panel.restore, self.panel.check, self.panel.install):
            self.assertFalse(button.isVisible())

    def test_close_during_check_is_safe(self):
        self.open_tab()
        release = threading.Event()
        started = threading.Event()
        done = threading.Event()

        def slow_check():
            started.set()
            release.wait(3)
            done.set()
            return OFFER

        self.check.side_effect = slow_check
        try:
            self.panel.check.click()
            self.assertTrue(started.wait(1))
            self.dialog.close()
            self.assertFalse(self.dialog.isVisible())
            self.doCleanups()
        finally:
            release.set()
        self.assertTrue(done.wait(1))
        self.install.assert_not_called()
