"""Play one local track at a time and meter its actual decoded audio."""

import os
from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtMultimedia import (
    QAudioBuffer, QAudioBufferOutput, QAudioDevice, QAudioFormat, QAudioOutput, QMediaPlayer,
)

from sk_outputs import display_output, video_only


_FORMAT = QAudioFormat.SampleFormat
_PCM = {
    _FORMAT.Float: (np.float32, 0, 1),
    _FORMAT.Int16: (np.int16, 0, 32768),
    _FORMAT.Int32: (np.int32, 0, 2147483648),
    _FORMAT.UInt8: (np.uint8, 128, 128),
}
_BANDS = 32
_TURN_WAV = Path(__file__).with_name('page-turn.wav')
_TURN_GAIN = .6
_SIZE = 2048
_WINDOW = np.hanning(_SIZE).astype(np.float32)[:, None]
# At least one FFT bin per bar, then widen towards the treble.
_EDGES = np.geomspace(1, _SIZE // 2 + 1, _BANDS + 1)[:-1]
_BINS = np.maximum(np.arange(1, _BANDS + 1), _EDGES.round().astype(int))


class Audio(QObject):
    """The owner handles queue changes in response to finished or failed."""

    finished = Signal()
    failed = Signal(str)
    output_changed = Signal(object)

    def __init__(self, parent=None, *, silent=False):
        super().__init__(parent)
        self._player = QMediaPlayer(self)
        self._output = None
        self._device = None
        self._guard = video_only()
        self._page_effect = None
        self._page_output = None
        # A buffer-only player keeps the actual decoder and playback clock running
        # without opening a sound device during headless tests.
        if not silent and os.environ.get("SK_JUKEBOX_SILENT") != "1":
            self._output = QAudioOutput(self)
            if self._guard:
                # The desktop default may be HDMI until the route is resolved.
                self._output.setMuted(True)
            self._player.setAudioOutput(self._output)
        self._monitor = QAudioBufferOutput(self)
        self._monitor.audioBufferReceived.connect(self._samples)
        self._player.setAudioBufferOutput(self._monitor)
        self._player.mediaStatusChanged.connect(self._status)
        self._player.errorOccurred.connect(self._error)
        self._serial = 0
        self._active = False
        self.cued = None
        self.levels = [0.0] * _BANDS
        self._frames = np.zeros((_SIZE, 1), dtype=np.float32)

    @property
    def position(self) -> int:
        return self._player.position()

    @property
    def duration(self) -> int:
        return self._player.duration()

    @property
    def paused(self) -> bool:
        return self.cued is not None or self._player.playbackState() == QMediaPlayer.PlaybackState.PausedState

    def cue(self, path: Path):
        """Restore the current track without opening a decoder or starting playback."""
        self.stop()
        self.cued = path

    def play(self, path: Path):
        self.stop()
        self._active = True
        path = Path(path).absolute()
        if not path.is_file():
            self._complete(f"Missing file: {path.name}")
            return
        self._player.setSource(QUrl.fromLocalFile(str(path)))
        self._player.play()

    def stop(self):
        self._serial += 1
        self._active = False
        self.cued = None
        self._player.stop()
        self._player.setSource(QUrl())
        self._clear_meter()

    def pause_toggle(self):
        if self.cued is not None:
            self.play(self.cued)
        elif self._active:
            if self.paused:
                self._player.play()
            else:
                self._player.pause()
                self._clear_meter()

    @property
    def has_output(self):
        return self._output is not None

    def set_output(self, device=None):
        """Switch the live streams without touching playback or the queue."""
        if self._guard and device is not None and display_output(bytes(device.id()), device.description()):
            device = None
        self._device = device
        for output in (self._output, self._page_output):
            if output is None:
                continue
            if self._guard and device is None:
                output.setMuted(True)
            else:
                output.setDevice(device if device is not None else QAudioDevice())
                if self._guard:
                    output.setMuted(False)
        self.output_changed.emit(device)

    def copy_output(self, other):
        self.set_output(other._device)
        if self._guard:
            other.output_changed.connect(self.set_output)

    def set_volume(self, value: int):
        if self._output is not None:
            self._output.setVolume(min(100, max(0, value)) / 100.0)
            if self._page_output is not None:
                self._page_output.setVolume(_TURN_GAIN * self._output.volume())
                if not self._output.volume():
                    self.stop_page_turn()

    def page_turn(self):
        """One short, non-overlapping effect independent of song transport."""
        if self._output is None or not self._output.volume() or (self._guard and self._device is None):
            return
        if self._page_effect is None:
            if not _TURN_WAV.is_file():
                return
            # Linux routes QSoundEffect to system alerts, which can be muted
            # separately. Use the same media path as songs, on its own player.
            effect = self._page_effect = QMediaPlayer(self)
            self._page_output = QAudioOutput(self)
            if self._device is not None:
                self._page_output.setDevice(self._device)
            self._page_output.setVolume(_TURN_GAIN * self._output.volume())
            effect.setAudioOutput(self._page_output)
            effect.setSource(QUrl.fromLocalFile(str(_TURN_WAV)))
        effect = self._page_effect
        if not effect.isPlaying():
            effect.play()

    def stop_page_turn(self):
        if self._page_effect is not None:
            self._page_effect.stop()

    def seek(self, ms: int):
        if self._active and self._player.isSeekable():
            self._clear_meter()
            self._player.setPosition(min(self.duration, max(0, int(ms))))

    def _status(self, status):
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            self._complete()
        elif status == QMediaPlayer.MediaStatus.InvalidMedia:
            self._complete(self._player.errorString() or "Invalid audio file")
        elif status == QMediaPlayer.MediaStatus.LoadedMedia and not self._player.hasAudio():
            self._complete("No audio track found")

    def _error(self, error, message):
        if error != QMediaPlayer.Error.NoError:
            self._complete(message or "Unable to play this file")

    def _complete(self, error=None):
        if not self._active:
            return
        self._active = False
        self._clear_meter()
        serial = self._serial

        # Leave Qt's decoder callback before advancing to another source. A
        # manual skip or stop in the meantime cancels this notification.
        def notify():
            if serial == self._serial:
                if error is None:
                    self.finished.emit()
                else:
                    self.failed.emit(error)

        QTimer.singleShot(0, self, notify)

    def _clear_meter(self):
        self.levels[:] = [0.0] * _BANDS
        self._frames.fill(0)

    @Slot(QAudioBuffer)
    def _samples(self, buffer):
        if not self._active or self.paused or not buffer.isValid() or not buffer.frameCount():
            return
        fmt = buffer.format()
        rate, channels = fmt.sampleRate(), fmt.channelCount()
        if not rate or not channels or fmt.sampleFormat() not in _PCM:
            return
        if channels != self._frames.shape[1]:
            self._frames = np.zeros((_SIZE, channels), dtype=np.float32)
        dtype, offset, scale = _PCM[fmt.sampleFormat()]
        pcm = np.frombuffer(buffer.constData(), dtype=dtype).reshape(-1, channels)
        n = min(len(pcm), _SIZE)
        self._frames[:-n] = self._frames[n:]
        self._frames[-n:] = (pcm[-n:].astype(np.float32) - offset) / scale
        # Meter both channels separately so out-of-phase stereo stays visible.
        spectrum = np.abs(np.fft.rfft(self._frames * _WINDOW, axis=0)).max(axis=1)
        peaks = np.maximum.reduceat(spectrum, _BINS) * (4 / _SIZE)
        db = 20 * np.log10(np.maximum(1e-6, np.nan_to_num(peaks)))
        bars = np.clip((db + 72) / 64, 0, 1)
        decay = np.exp(-len(pcm) / (rate * 0.18))
        self.levels[:] = np.maximum(bars, np.array(self.levels) * decay).tolist()
