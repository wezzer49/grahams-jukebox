"""Exercise the dedicated Options theme chooser without a player or network."""

import unittest
from unittest.mock import patch

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QPushButton

from sk_config import defaults
from sk_options import Options
from sk_wifi import WifiPanel


K = Qt.Key
LEFT = Qt.MouseButton.LeftButton
THEMES = ("classic", "midnight", "vinyl", "flipbook")


class ThemeTabTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["theme-tests", "-platform", "offscreen"])

    def setUp(self):
        self.enterContext(patch.object(WifiPanel, "start"))
        self.original, bindings = defaults()
        self.original.update(roots=[], theme="vinyl", usb=False)
        self.dialog = Options(self.original, bindings)
        self.addCleanup(self.close)
        self.buttons = self.dialog.theme_buttons
        self.previews = []
        self.dialog.theme_previewed.connect(self.previews.append)
        self.dialog.show()
        self.app.processEvents()
        self.open_tab("Themes")

    def close(self):
        self.dialog.close()
        self.dialog.deleteLater()
        QTest.qWait(8)

    def open_tab(self, label):
        tabs = self.dialog.tabs
        names = [tabs.tabText(i) for i in range(tabs.count())]
        self.assertIn(label, names)
        bar = tabs.tabBar()
        QTest.mouseClick(bar, LEFT, pos=bar.tabRect(names.index(label)).center())
        self.app.processEvents()
        self.assertEqual(tabs.tabText(tabs.currentIndex()), label)

    def assert_selected(self, key):
        self.assertEqual(self.dialog.config["theme"], key)
        self.assertEqual([k for k, button in self.buttons.items() if button.isChecked()], [key])
        self.assertEqual(self.original["theme"], "vinyl")

    def test_four_previews_fit_in_two_rows_and_two_columns(self):
        self.assertEqual(set(self.buttons), set(THEMES))
        page = self.dialog.tabs.currentWidget()
        tiles = []
        for key in THEMES:
            button = self.buttons[key]
            self.assertTrue(button.isVisible())
            self.assertFalse(button.icon().isNull())
            self.assertTrue(button.visibleRegion().contains(button.rect().center()))
            rect = QRect(button.mapTo(page, QPoint()), button.size())
            self.assertTrue(page.rect().contains(rect))
            self.assertFalse(any(rect.intersects(previous) for previous in tiles))
            tiles.append(rect)
        self.assertEqual(len({rect.center().x() for rect in tiles}), 2)
        self.assertEqual(len({rect.center().y() for rect in tiles}), 2)
        self.assert_selected("vinyl")

    def test_each_click_previews_exactly_one_theme(self):
        self.previews.clear()
        for index, key in enumerate(THEMES):
            QTest.mouseClick(self.buttons[key], LEFT)
            self.app.processEvents()
            self.assert_selected(key)
            self.assertEqual(self.previews, list(THEMES[:index + 1]))
            self.assertTrue(self.dialog.isVisible())
        self.assertTrue(self.dialog.theme_timer.isActive())

    def test_player_and_keys_round_trip_stops_hidden_animation(self):
        dlg = self.dialog
        for label in ("Player", "Keys"):
            QTest.mouseClick(self.buttons["flipbook"], LEFT)
            self.assertTrue(dlg.theme_timer.isActive())
            self.open_tab(label)
            self.assertFalse(dlg.theme_timer.isActive())
            self.assertFalse(self.buttons["flipbook"].isVisible())
            self.assertTrue((dlg.step if label == "Player" else dlg.table).isVisible())
            self.open_tab("Themes")
            self.assert_selected("flipbook")
            self.assertTrue(self.buttons["flipbook"].isVisible())

    def test_player_shortcut_opens_themes_and_changing_preview_stops_motion(self):
        self.open_tab("Player")
        shortcut = next(b for b in self.dialog.findChildren(QPushButton)
                        if b.isVisible() and b.text().startswith("Choose theme"))
        QTest.mouseClick(shortcut, LEFT)
        self.app.processEvents()
        tile = self.buttons["flipbook"]
        self.assertTrue(tile.isVisible())
        original_icon = tile.icon().cacheKey()
        QTest.mouseClick(tile, LEFT)
        QTest.qWait(120)
        self.assertNotEqual(tile.icon().cacheKey(), original_icon)
        QTest.mouseClick(self.buttons["midnight"], LEFT)
        self.assert_selected("midnight")
        self.assertFalse(self.dialog.theme_timer.isActive())
        self.assertEqual(tile.icon().cacheKey(), original_icon)

    def test_arrow_keys_navigate_the_grid(self):
        # Navigate by physical row and column even if themes are reordered.
        def position(key):
            button = self.buttons[key]
            center = button.mapTo(self.dialog, button.rect().center())
            return center.y(), center.x()

        a, b, c, d = sorted(self.buttons, key=position)
        QTest.mouseClick(self.buttons[a], LEFT)
        self.buttons[a].setFocus()
        for arrow, destination in ((K.Key_Right, b), (K.Key_Down, d),
                                   (K.Key_Left, c), (K.Key_Up, a)):
            QTest.keyClick(self.app.focusWidget(), arrow)
            self.app.processEvents()
            self.assertIs(self.app.focusWidget(), self.buttons[destination])
            QTest.keyClick(self.app.focusWidget(), K.Key_Return)
            self.assert_selected(destination)
            self.assertEqual(self.previews[-1], destination)
            self.assertTrue(self.dialog.isVisible())

    def test_cancel_rejects_preview_and_preserves_input_config(self):
        dlg = self.dialog
        QTest.mouseClick(self.buttons["flipbook"], LEFT)
        self.assert_selected("flipbook")
        cancel = next(b for b in dlg.findChildren(QPushButton) if b.isVisible() and b.text() == "Cancel")
        QTest.mouseClick(cancel, LEFT)
        self.app.processEvents()
        self.assertFalse(dlg.isVisible())
        self.assertEqual(dlg.result(), QDialog.DialogCode.Rejected)
        self.assertEqual(self.original["theme"], "vinyl")
        self.assertFalse(dlg.theme_timer.isActive())

    def test_flipbook_sound_switch_preview_and_save(self):
        dlg = self.dialog
        sounds = []
        dlg.page_turned.connect(lambda: sounds.append(True))
        switch = dlg.checks['page_sound']
        self.assertTrue(switch.isChecked())
        QTest.mouseClick(self.buttons['flipbook'], LEFT)
        self.assertEqual(len(sounds), 1)
        QTest.qWait(1300)
        self.assertEqual(len(sounds), 2)
        switch.click()
        QTest.mouseClick(self.buttons['flipbook'], LEFT)
        QTest.qWait(1300)
        self.assertEqual(len(sounds), 2)
        dlg.accept()
        self.assertFalse(dlg.config['page_sound'])
