"""Local request limits and album continuation with the muted demo player."""

from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from sk_cabinet import DEFAULTS
from sk_config import defaults, save
from sk_jukebox import Jukebox


K = Qt.Key
CLEAR = K.Key_X


class QueueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["queue-tests", "-platform", "offscreen"])

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        config, _ = defaults()
        config.update(roots=[str(root)], demo=True, usb=False, auto=False, fullscreen=False,
                      cabinet=DEFAULTS | {"Clear": int(CLEAR)})
        state = root / "settings.json"
        save(state, config, [])
        self.box = Jukebox(state=state, silent=True)
        self.addCleanup(self.close)
        self.box.show()
        self.wait(lambda: self.box.worker is None)
        self.assertTrue(self.box.demo)

    def close(self):
        self.box.close()
        self.box.deleteLater()
        QTest.qWait(8)

    def wait(self, condition):
        deadline = time.monotonic() + 4
        while not condition():
            if time.monotonic() > deadline:
                self.fail(f"Timed out with {self.box.current=}, {self.box.queue=}, {self.box.message=}")
            QTest.qWait(10)

    def request(self, *codes):
        for code in codes:
            if self.box.mode == "full":
                QTest.keyClick(self.box, CLEAR)
            QTest.keyClicks(self.box, code)
            QTest.keyClick(self.box, K.Key_Return)

    def test_fourth_waiting_request_is_refused_until_a_place_opens(self):
        b = self.box
        self.request("0101", "0201", "0302", "0403")
        waiting = [(1, 0), (2, 1), (3, 2)]
        self.assertEqual((b.current, b.queue), ((0, 0), waiting))
        self.request("0502")
        self.assertEqual((b.current, b.queue), ((0, 0), waiting))
        self.assertIn("full", b.message.lower())
        QTest.keyClick(b, K.Key_N)
        self.assertEqual((b.current, b.queue), (waiting[0], waiting[1:]))
        self.request("0502")
        self.assertEqual((b.current, b.queue), (waiting[0], waiting[1:] + [(4, 1)]))

    def test_batch_from_idle_has_one_playing_and_three_waiting(self):
        b = self.box
        b.add(b.songs[:6])
        self.assertEqual(b.current, b.songs[0])
        self.assertEqual(b.queue, b.songs[1:4])

    def test_album_request_fills_only_free_places_and_skips_duplicates(self):
        b = self.box
        self.request("0101", "0201", "0200")
        self.assertEqual((b.current, b.queue), ((0, 0), [(1, 0), (1, 1), (1, 2)]))
        QTest.keyClick(b, K.Key_N)
        self.request("0300")
        self.assertEqual((b.current, b.queue), ((1, 0), [(1, 1), (1, 2), (2, 0)]))
        self.assertIn('full', b.message.lower())

    def check_request_priority(self, advance):
        b = self.box
        self.request("0101", "0401")
        QTest.keyClick(b, CLEAR)
        QTest.keyClicks(b, "07")  # Browse a different album during playback.
        self.assertEqual(b.focus, 6)
        for expected in ((3, 0), (3, 1), (3, 2), None):
            advance()
            self.assertEqual(b.current, expected)
            self.assertFalse(b.queue)

    def test_finish_prefers_requests_then_follows_the_playing_album(self):
        self.check_request_priority(self.box.audio.finished.emit)

    def test_manual_next_prefers_requests_then_follows_the_playing_album(self):
        self.check_request_priority(lambda: QTest.keyClick(self.box, K.Key_N))

    def test_decoder_advances_once_then_stops_at_album_end(self):
        b = self.box
        self.request("0602")
        for song, following in (((5, 1), (5, 2)), ((5, 2), None)):
            self.wait(lambda: b.current == song and b.audio.duration > 1000 and b.audio.position > 75)
            b.audio.seek(b.audio.duration - 300)
            self.wait(lambda: b.current == following)
            self.assertFalse(b.queue)
            self.assertFalse(b.bad)

    def test_learned_clear_never_deletes_waiting_songs(self):
        b = self.box
        self.request("0101", "0302", "0403")
        QTest.keyClick(b, CLEAR)
        QTest.keyClicks(b, "02")
        self.assertEqual(b.digits, "02")
        QTest.keyClick(b, CLEAR)
        self.assertEqual((b.mode, b.digits), ("grid", ""))
        self.assertEqual((b.current, b.queue), ((0, 0), [(2, 1), (3, 2)]))
        QTest.keyClick(b, K.Key_L)
        QTest.keyClick(b, CLEAR)
        self.assertEqual((b.mode, b.current, b.queue), ("grid", (0, 0), [(2, 1), (3, 2)]))
        b.audio.finished.emit()
        self.assertEqual((b.current, b.queue), ((2, 1), [(3, 2)]))

    def test_added_confirmation_follows_latest_waiting_code(self):
        b = self.box
        self.request("0101")
        self.assertFalse(b.queue_confirmation)
        self.request("0201")
        b.deadline = 0
        b.tick()
        self.assertEqual(b.queue_confirmation, "Added to queue  ·  0201")
        self.request("0302")
        QTest.keyClick(b, CLEAR)
        self.assertEqual(b.queue_confirmation, "Added to queue  ·  0302")
        b.audio.finished.emit()
        self.assertEqual(b.queue_confirmation, "Added to queue  ·  0302")
        b.audio.finished.emit()
        self.assertFalse(b.queue_confirmation)
        self.request("0401")
        QTest.keyClick(b, K.Key_L)
        QTest.keyClick(b, K.Key_Return)
        self.assertFalse(b.queue_confirmation)
