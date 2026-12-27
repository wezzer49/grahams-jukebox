"""Wizard UI, persistence and NUC startup, always with an isolated fake network."""
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QRect, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from sk_config import defaults, load, save
from sk_jukebox import Jukebox
from sk_options import Options
from sk_setup import Setup
import sk_wifi
from test_wifi import SimulatedSetup, PASSWORD, HOME

K = Qt.Key


class SetupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(['setup-tests', '-platform', 'offscreen'])

    def setUp(self):
        self.network = SimulatedSetup()
        self.network.ssid = 'Demo home'
        self.enterContext(patch.object(sk_wifi, 'Network', lambda: self.network))
        self.cfg, self.bindings = defaults()
        root = Path(self.enterContext(TemporaryDirectory()))
        self.state = root / 'settings.json'
        self.cfg.update(roots=[str(root / 'Music')], fullscreen=False)
        save(self.state, self.cfg)

    def make(self, first=False):
        w = Setup(self.cfg, self.bindings, first=first, silent=True)
        self.addCleanup(self.close, w)
        w.resize(1010, 738)
        w.show()
        self.wait(lambda: not w.wifi.busy)
        return w

    def close(self, widget):
        if isinstance(widget, Jukebox):
            self.wait(lambda: not widget.worker)
        widget.close()
        widget.deleteLater()
        QTest.qWait(8)

    def wait(self, test):
        end = time.monotonic() + 6
        while not test():
            if time.monotonic() > end:
                self.fail('Timed out waiting for wizard')
            QTest.qWait(15)

    def press(self, *keys):
        for key in keys:
            QTest.keyClick(self.app.focusWidget(), key)
            self.app.processEvents()

    def test_learn_just_the_cabinet_controls_and_keep_default_digits(self):
        w = self.make()
        self.assertEqual(self.network.calls, ['current'])
        self.assertEqual(self.app.focusWidget(), w.go)
        self.press(K.Key_Return, K.Key_X, K.Key_A)
        self.assertEqual(w.number, 2)
        self.assertEqual(len(w.keys), 14)
        self.assertEqual(set(w.keys), {'Select', 'Clear', 'Next page', 'Previous page', *'0123456789'})
        self.press(K.Key_A)
        self.assertIn('Already assigned', w.feedback.text())
        self.press(K.Key_D, K.Key_F12, K.Key_X)
        self.assertFalse(w.capturing)
        self.assertEqual(len(set(w.keys.values())), len(w.keys))
        self.assertEqual(w.keys['Previous page'], int(K.Key_A))
        self.press(K.Key_X, K.Key_D)
        self.assertEqual(w.theme, 'midnight')
        self.assertEqual(list(w.samples), ['classic', 'midnight', 'vinyl', 'flipbook', 'pub',
                                           'starlight', 'orbit'])
        self.assertTrue(all(not b.icon().isNull() for b in w.samples.values()))
        self.press(K.Key_X)
        self.assertEqual(w.stack.currentIndex(), 3)
        w.volume.setValue(20)
        w.usb.setChecked(True)
        w.test.click()
        self.wait(lambda: w.sample and w.sample.position > 60)
        w.test.click()
        self.assertIsNone(w.sample)
        self.assertEqual(w.stack.count(), 4)
        self.assertEqual(w.counter.text(), 'Step 4 of 4')
        self.assertEqual(w.go.text(), 'Finish setup')
        w.go.click()
        self.assertEqual(w.result(), 1)
        self.assertTrue(w.config['setup_done'])
        self.assertEqual(w.config['theme'], 'midnight')
        self.assertTrue(w.config['usb'])
        self.assertEqual(w.config['volume'], 20)
        self.assertEqual(w.config['bindings'], {})
        self.assertEqual(w.config['cabinet']['Select'], int(K.Key_X))
        save(self.state, w.config)
        self.assertEqual(load(self.state)[0], w.config)

    def test_preview_limit_does_not_change_player_volume(self):
        w = self.make()
        w.step(3)
        with patch('sk_setup.Audio.set_volume') as set_volume:
            w.volume.setValue(95)
            w.play_test()
            set_volume.assert_called_with(30)
            w.volume.setValue(15)
            set_volume.assert_called_with(15)
            w.volume.setValue(100)
            set_volume.assert_called_with(30)
            w.stop_test()
        self.assertEqual(w.volume.value(), 100)

    def test_page_theme_previews_and_selection_on_small_display(self):
        with patch.object(Setup, 'screen') as screen:
            screen.return_value.availableGeometry.return_value = QRect(0, 0, 800, 600)
            w = Setup(self.cfg, self.bindings, silent=True)
        self.addCleanup(self.close, w)
        w.show()
        self.wait(lambda: not w.wifi.busy)
        w.step(2)
        self.app.processEvents()
        self.assertLessEqual(w.frameGeometry().width(), 800)
        self.assertLessEqual(w.frameGeometry().height(), 600)
        for key in ('orbit', 'starlight'):
            self.press(K.Key_Left)
            self.assertEqual(w.theme, key)
            self.assertTrue(w.samples[key].isChecked())
            self.assertIn(key.title(), w.look.text())
        self.press(K.Key_Left)
        self.assertEqual(w.theme, 'pub')
        self.assertTrue(w.samples['pub'].isChecked())
        self.assertIn('Four covers', w.look.text())
        self.press(K.Key_Left)
        self.assertEqual(w.theme, 'flipbook')
        self.assertTrue(w.samples['flipbook'].isChecked())
        self.assertIn('Animated page turns', w.look.text())
        for sample in w.samples.values():
            self.assertTrue(sample.parentWidget().rect().contains(sample.geometry()))
            self.assertFalse(sample.icon().isNull())
        self.assertGreater(w.example.pixmap().width(), 300)
        self.assertLessEqual(w.example.pixmap().height(), w.example.height())
        self.press(K.Key_Right, K.Key_Right, K.Key_Right, K.Key_Right)
        self.assertEqual(w.theme, 'classic')
        w.samples['pub'].click()
        w.accept()
        save(self.state, w.config)
        self.assertEqual(load(self.state)[0]['theme'], 'pub')

    def test_offline_first_start_connects_with_keyboard_then_learns_keys(self):
        self.network.ssid = ''
        w = self.make(first=True)
        self.assertEqual(self.network.calls, ['current'])
        w.wifi.manual.click()
        self.wait(lambda: not w.wifi.busy)
        w.wifi.password.setText(PASSWORD)
        w.wifi.join_button.click()
        self.wait(lambda: not w.wifi.busy)
        self.assertEqual(self.network.calls, ['current', 'scan', 'join'])
        self.assertEqual(w.wifi.ssid, HOME)
        self.assertTrue(w.after_wifi.isActive())
        w.after_wifi.setInterval(5)
        self.wait(lambda: w.capturing)
        self.assertTrue(w.fullscreen.isChecked())
        self.press(K.Key_Enter, K.Key_Left, K.Key_Right, K.Key_Enter)
        self.assertFalse(w.capturing)
        self.assertEqual(len(w.assigned), 3)
        w.go.click()
        w.samples['vinyl'].click()
        w.go.click()
        self.assertEqual(w.stack.currentIndex(), 3)
        self.press(K.Key_Return)
        self.assertEqual(w.result(), 1)
        self.assertEqual(w.config['theme'], 'vinyl')
        self.assertNotIn(PASSWORD, str(w.config))
        self.assertNotIn(HOME, str(w.config))

    def test_cancel_does_not_save_or_change_bindings(self):
        w = self.make()
        w.advance()
        self.press(K.Key_X, K.Key_Left)
        w.advance()
        w.choose('vinyl')
        w.reject()
        self.assertEqual(w.config, self.cfg)
        self.assertFalse(w.config['setup_done'])
        self.assertEqual(w.config['bindings'], {})

    def test_nuc_prompt_once_and_explicit_reopen(self):
        box = Jukebox(state=self.state, silent=True)
        self.addCleanup(self.close, box)
        calls = []
        def demo(*, first):
            calls.append(first)
        with patch.object(box, 'setup', demo):
            box.startup()
            QTest.qWait(30)
            self.assertFalse(calls)
            box.startup(nuc=True)
            self.wait(lambda: calls == [True])
            box.configure(dict(box.config, setup_done=True, theme='vinyl'))
            self.wait(lambda: not box.worker)
            box.startup(nuc=True)
            QTest.qWait(30)
            self.assertEqual(calls, [True])
            box.startup(nuc=True, setup=True)
            self.wait(lambda: calls == [True, False])
        self.assertTrue(load(self.state)[0]['setup_done'])
        self.assertEqual(load(self.state)[0]['theme'], 'vinyl')

    def test_options_wizard_and_theme_on_actual_player(self):
        box = Jukebox(state=self.state, silent=True)
        self.addCleanup(self.close, box)
        box.show()
        self.wait(lambda: not box.worker)
        dialogs = []
        def choose_setup():
            o = self.app.activeModalWidget()
            dialogs.append(type(o))
            QTimer.singleShot(100, finish)
            o.setup_button.click()
        def finish():
            w = self.app.activeModalWidget()
            dialogs.append(type(w))
            w.advance()
            w.advance()
            w.choose('vinyl')
            w.advance()
            w.go.click()
        QTimer.singleShot(60, choose_setup)
        QTest.keyClick(box, K.Key_O)
        self.assertEqual(dialogs, [Options, Setup])
        self.assertTrue(box.config['setup_done'])
        self.assertEqual(box.config['theme'], 'vinyl')
        box.grab()
        self.assertEqual(box.skin.background, '#231019')
        self.assertTrue(all(call == 'current' for call in self.network.calls))

    def test_theme_click_previews_and_cancel_does_not_save_during_playback(self):
        self.cfg.update(theme='vinyl')
        save(self.state, self.cfg)
        box = Jukebox(state=self.state, silent=True)
        self.addCleanup(self.close, box)
        box.showFullScreen()
        self.wait(lambda: not box.worker)
        box.add([(0, 0), (0, 1)])
        self.wait(lambda: box.audio.position > 0)
        for keep in (False, True):
            before = box.grab().toImage()
            seen = []

            def choose():
                dialog = self.app.activeModalWidget()
                try:
                    bar = dialog.tabs.tabBar()
                    QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=bar.tabRect(dialog.themes_tab).center())
                    tile = dialog.theme_buttons['flipbook']
                    QTest.mouseClick(tile, Qt.MouseButton.LeftButton)
                    QTest.qWait(45)
                    seen.append((tile.isChecked(), not tile.icon().isNull(), box.skin.background))
                    seen.append(box.grab().toImage().pixelColor(20, 20) != before.pixelColor(20, 20))
                    # Saving settings during playback must never commit a preview.
                    box.persist()
                    seen.append(load(self.state)[0]['theme'])
                    if keep:
                        QTest.mouseClick(dialog.findChild(QPushButton, 'save'), Qt.MouseButton.LeftButton)
                    else:
                        QTest.keyClick(dialog, K.Key_Escape)
                finally:
                    if dialog.isVisible():
                        dialog.reject()

            QTimer.singleShot(40, choose)
            QTest.keyClick(box, K.Key_O)
            self.assertEqual(seen, [(True, True, '#101b1e'), True, 'vinyl'])
            self.assertIsNone(box.theme_preview)
            box.grab()
            self.assertEqual(box.skin.background, '#101b1e' if keep else '#231019')
            self.assertEqual(load(self.state)[0]['theme'], 'flipbook' if keep else 'vinyl')
            self.assertEqual((box.current, box.queue), ((0, 0), [(0, 1)]))
            self.assertFalse(box.audio.paused)

    def test_scaled_player_options_keep_all_themes_and_save_visible(self):
        with patch.object(Options, 'screen') as screen:
            screen.return_value.availableGeometry.return_value = QRect(0, 0, 533, 440)
            dialog = Options(self.cfg, self.bindings)
        self.addCleanup(self.close, dialog)
        dialog.show()
        dialog.tabs.setCurrentIndex(dialog.themes_tab)
        self.app.processEvents()
        self.assertLessEqual(dialog.frameGeometry().width(), 533)
        self.assertLessEqual(dialog.frameGeometry().height(), 440)
        tile = dialog.theme_buttons['orbit']
        save_button = dialog.findChild(QPushButton, 'save')
        for button in (*dialog.theme_buttons.values(), save_button):
            self.assertTrue(button.isVisible())
            self.assertTrue(button.visibleRegion().contains(button.rect().center()))
        QTest.keyClick(tile, K.Key_Return)
        QTest.keyClick(save_button, K.Key_Return)
        self.assertEqual(dialog.config['theme'], 'orbit')
        self.assertEqual(dialog.result(), 1)

    def test_learn_all_fourteen_including_nonstandard_numbers_and_clear(self):
        w = self.make()
        w.advance()
        self.press(K.Key_X, K.Key_A, K.Key_D, K.Key_Backspace)
        # Custom encoder sends arbitrary letter keys in place of numbers.
        for key in 'EFGHIJKLMN':
            self.press(K(ord(key)))
        self.assertFalse(w.capturing)
        self.assertEqual(len(w.assigned), 14)
        self.press(K.Key_X, K.Key_D, K.Key_X)
        self.assertEqual(w.stack.currentIndex(), 3)
        self.press(K.Key_D, K.Key_D, K.Key_X, K.Key_D, K.Key_X)
        self.assertEqual(w.volume.value(), 50)
        w.go.click()
        self.assertEqual(w.result(), 1)
        save(self.state, w.config)
        box = Jukebox(state=self.state, silent=True)
        self.addCleanup(self.close, box)
        box.show()
        self.wait(lambda: not box.worker)
        self.press(K.Key_N, K.Key_N, K.Key_E, K.Key_N, K.Key_E, K.Key_X)  # 00101
        self.assertEqual(box.current, (0, 0))
        self.assertEqual((box.mode, box.digits), ('full', '001'))
        self.press(K.Key_N, K.Key_F, K.Key_X)  # Only track 02 and Select.
        self.assertEqual(box.queue, [(0, 1)])
        self.press(K.Key_N, K.Key_E, K.Key_Backspace)
        self.assertEqual((box.mode, box.digits), ('full', '0010'))
        self.press(K.Key_Backspace, K.Key_Backspace)
        self.assertEqual(box.mode, 'grid')
        self.assertFalse(box.digits)
        self.assertEqual(box.queue, [(0, 1)])
        self.press(K.Key_D)
        self.assertEqual((box.page, box.visible), (4, [4, 5, 6, 7]))
        QTest.keyPress(box, K.Key_M)  # Cabinet 9 is entered on key down.
        self.assertEqual(box.digits, '9')
        QTest.keyRelease(box, K.Key_M)
        self.assertEqual(box.digits, '9')
        self.assertEqual(box.queue, [(0, 1)])

    def test_button_only_path_and_wifi_only_path(self):
        w = Setup(self.cfg, self.bindings, start=1, silent=True)
        self.addCleanup(self.close, w)
        w.show()
        QTest.qWait(20)
        self.press(K.Key_X, K.Key_A, K.Key_D, K.Key_C, K.Key_X, K.Key_X)
        self.assertEqual(w.result(), 1)
        self.assertFalse(w.config['setup_done'])
        self.assertEqual(w.config['cabinet']['Clear'], K.Key_C)
        self.assertEqual(self.network.calls, [])
        wifi = Setup(self.cfg, self.bindings, wifi_only=True, silent=True)
        self.addCleanup(self.close, wifi)
        wifi.show()
        self.wait(lambda: not wifi.wifi.busy)
        wifi.go.click()
        self.assertFalse(wifi.isVisible())
        self.assertEqual(wifi.config, self.cfg)
