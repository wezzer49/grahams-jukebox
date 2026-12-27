"""Short, offline startup announcements for Graham's Jukebox."""
from pathlib import Path
from time import monotonic

from PySide6.QtCore import QTimer


GREETINGS = {
    'ready': 'Graham’s Jukebox. Ready!',
    'welcome': 'Welcome to Graham’s Jukebox',
    'off': 'Off',
}
GREETING_LIMIT = 30


def greeting_path(key):
    if key not in ('ready', 'welcome'):
        return None
    return Path(__file__).with_name('Greetings') / f'{key}.wav'


class StartupGreeting(QTimer):
    """Wait for a stable route, then speak once without using song transport."""

    def __init__(self, player):
        super().__init__(player)
        self.started = False
        self.sample = None
        self.candidate = None
        self.setInterval(350)
        self.timeout.connect(self.check)
        player.audio.output_changed.connect(self.route_changed)

    def start_once(self):
        if self.started:
            return
        self.started = True
        player = self.parent()
        self.path = greeting_path(player.config['greeting'])
        if (not self.path or not self.path.is_file() or not player.audio.has_output
                or not player.config['volume']):
            return
        # A USB-powered Bluetooth speaker can take most of the reconnect window.
        self.deadline = monotonic() + (120 if player.route.choice.address else 15)
        self.start()

    def route_changed(self, device):
        self.candidate = None
        if self.sample:
            self.cancel()

    def check(self):
        if not self.isActive():
            return
        player = self.parent()
        if (monotonic() >= self.deadline or player.closing or player.spotify
                or not player.isVisible() or not player.config['volume']
                or (player.current and not player.audio.cued)):
            self.cancel()
            return
        if player.worker:
            return
        device = player.route.ready_device()
        if device is None:
            self.candidate = None
            return
        # Give the endpoint time to open before the first syllable.
        if self.candidate != bytes(device.id()):
            self.candidate = bytes(device.id())
            return
        self.stop()
        from sk_audio import Audio
        self.sample = Audio(self)
        self.sample.set_output(device)
        self.sample.set_volume(min(GREETING_LIMIT, player.config['volume']))
        self.sample.finished.connect(self.cancel)
        self.sample.failed.connect(self.cancel)
        self.sample.play(self.path)

    def cancel(self):
        self.stop()
        if self.sample is not None:
            self.sample.stop()
            self.sample.deleteLater()
            self.sample = None
