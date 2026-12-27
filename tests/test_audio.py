"""Use the real Qt decoder and bundled MP3s without opening a sound device."""

from pathlib import Path
import time
import unittest

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from sk_audio import Audio


class AudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["audio-tests", "-platform", "offscreen"])
        root = Path(__file__).resolve().parents[1]
        cls.songs = sorted((root / "Demo Music").rglob("*.mp3"))

    def setUp(self):
        self.audio = Audio(silent=True)
        self.audio.set_volume(0)
        self.errors = []
        self.finished = []
        self.audio.failed.connect(self.errors.append)
        self.audio.finished.connect(lambda: self.finished.append(True))
        self.addCleanup(self.audio.stop)

    def wait_for(self, condition):
        deadline = time.monotonic() + 5
        while not condition():
            if time.monotonic() > deadline:
                self.fail(f"Timed out at {self.audio.position} ms, errors: {self.errors}")
            QTest.qWait(20)

    def test_mp3_meter_pause_seek_and_advance(self):
        audio = self.audio
        self.assertGreaterEqual(len(self.songs), 2)
        audio.play(self.songs[0])
        self.wait_for(lambda: audio.position > 150 and max(audio.levels) > 0)
        self.assertGreater(audio.duration, 500)
        first = audio.levels.copy()
        self.assertEqual(len(first), 32)
        self.assertTrue(all(0 <= level <= 1 for level in first))
        self.wait_for(lambda: audio.levels != first)
        audio.pause_toggle()
        self.assertTrue(audio.paused)
        self.assertFalse(any(audio.levels))
        QTest.qWait(80)
        paused_at = audio.position
        QTest.qWait(100)
        self.assertEqual(audio.position, paused_at)
        audio.pause_toggle()
        self.wait_for(lambda: audio.position > paused_at)

        # Simulate the queue owner advancing to the next track on natural EOS.
        audio.finished.connect(lambda: audio.play(self.songs[1]))
        audio.seek(audio.duration - 400)
        self.wait_for(lambda: self.finished and audio.position > 60 and max(audio.levels) > 0)
        audio.stop()
        QTest.qWait(100)
        self.assertEqual(len(self.finished), 1)
        self.assertEqual(self.errors, [])
        self.assertEqual((audio.position, audio.duration), (0, 0))
        self.assertFalse(any(audio.levels))

    def test_invalid_media_and_cancelled_load(self):
        self.audio.play(Path(__file__))
        self.wait_for(lambda: self.errors)
        self.audio.play(Path(__file__).with_suffix(".absent"))
        self.audio.stop()
        QTest.qWait(100)
        self.assertEqual(len(self.errors), 1)
        self.assertTrue(self.errors[0])
        self.assertFalse(self.finished)

    def test_silent_player_never_opens_page_audio(self):
        from unittest.mock import patch
        with patch("sk_audio.QMediaPlayer") as sound, patch("sk_audio.QAudioOutput") as output:
            self.audio.page_turn()
            sound.assert_not_called()
            output.assert_not_called()

    def test_page_effect_has_its_own_media_output_and_follows_volume(self):
        from unittest.mock import Mock, patch
        output = Mock()
        output.volume.return_value = .5
        with (patch.object(self.audio, "_output", output),
              patch("sk_audio.QMediaPlayer") as sound,
              patch("sk_audio.QAudioOutput") as page_output):
            effect = sound.return_value
            effect.isPlaying.return_value = False
            self.audio.page_turn()
            self.assertEqual(effect.play.call_count, 1)
            effect.setAudioOutput.assert_called_once_with(page_output.return_value)
            self.assertTrue(effect.setSource.call_args.args[0].toLocalFile().endswith("page-turn.wav"))
            self.assertAlmostEqual(page_output.return_value.setVolume.call_args.args[0], .3)
            effect.isPlaying.return_value = True
            self.audio.page_turn()
            sound.assert_called_once()
            page_output.assert_called_once()
            self.assertEqual(effect.play.call_count, 1)
            output.volume.return_value = 0.
            self.audio.set_volume(0)
            effect.stop.assert_called_once()
            effect.isPlaying.return_value = False
            self.audio.page_turn()
            self.assertEqual(effect.play.call_count, 1)
            output.volume.return_value = 1.
            self.audio.set_volume(100)
            self.audio.page_turn()
            self.assertEqual(effect.play.call_count, 2)
            self.assertAlmostEqual(page_output.return_value.setVolume.call_args.args[0], .6)

    def test_page_sample_is_short_nonempty_and_decodes(self):
        import wave
        sample = Path(__file__).resolve().parents[1] / 'page-turn.wav'
        with wave.open(str(sample)) as pcm:
            self.assertEqual(pcm.getsampwidth(), 2)
            self.assertTrue(.25 < pcm.getnframes()/pcm.getframerate() < .66)
        self.audio.play(sample)
        self.wait_for(lambda: max(self.audio.levels) > 0)
        self.wait_for(lambda: self.finished)
        self.assertFalse(self.errors)
