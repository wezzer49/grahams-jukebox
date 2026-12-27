"""Theme examples using the player’s real album grid and footer painters."""
from functools import lru_cache
from types import SimpleNamespace

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap

from sk_config import BASE, THEMES
from sk_display import Display, SKINS
from sk_library import Album, Track


@lru_cache(maxsize=1)
def _examples():
    # Keep previews available with an empty library and never show personal covers.
    return [Album(f'Artist {i}', f'Album {i}', [
        Track(BASE / f'preview-{i}-{j}', f'Track {j}') for j in range(1, 4)
    ]) for i in range(1, 7)]


class _Sample(Display):
    """A fixed moment in the demo catalogue, independent of the live player."""

    def __init__(self, theme):
        self.config = dict(theme=theme, page_size=4, whole=True)
        self.page = self.row = 0
        self.mode = 'grid'
        self.digits = ''
        self.cabinet = {}
        self.random_on = False
        self.skin = SKINS.get(theme, SKINS['classic'])
        self.albums = _examples()
        self.focus = 0
        self.current = (0, 0) if self.albums else None
        self.bad = set()
        self.queue = [(i, 0) for i in self.visible[1:]]
        self.audio = SimpleNamespace(
            position=86000, duration=211000, paused=False,
            levels=[.18, .24, .45, .73, .86, .59, .37, .54, .75, .61, .44, .36,
                    .41, .32, .21, .29, .45, .66, .52, .23, .42, .47, .28, .48,
                    .31, .19, .23, .15, .16, .08, .11, .04])
        self.message = 'DEMO     Left / Right  Albums      F  Find      /  Singles      O  Options      H  Help'
        self.worker = None
        self.demo = True
        self.album_count = self.track_count = ''

    @property
    def visible(self):
        return list(range(self.page, min(self.page + self.config['page_size'], len(self.albums))))

    def hit(self, rect, action):
        pass

    def shortcut(self, action):
        return 'O'

    def number(self, i):
        return str(i + 1).zfill(len(str(len(self.albums))))

    def width_track(self, i):
        return max(2, len(str(len(self.albums[i].tracks))))

    def code(self, song):
        i, j = song
        return self.number(i) + str(j + 1).zfill(self.width_track(i))


def preview(theme, size: QSize) -> QPixmap:
    """Paint at native layout resolution before shrinking for the chooser."""
    if size.isEmpty():
        return QPixmap()
    sample = _Sample(theme)
    height = min(1160, max(720, round(size.height() * 1280 / size.width())))
    image = QPixmap(1280, height)
    image.fill(QColor(sample.skin.background))
    sample.p = QPainter(image)
    try:
        sample.p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        sample.p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        if theme == 'flipbook' and sample.albums:
            from sk_flipbook import body
            body(sample, height)
        else:
            sample.album_grid(height - 182)
        sample.footer(height - 172)
    finally:
        sample.p.end()
    return image.scaled(size, Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation)


class FlipbookPreview:
    """A silent page turn drawn from the sample catalogue, independent of playback."""
    def __init__(self):
        from sk_flipbook import snapshot, slot_height

        self.sample = sample = _Sample('flipbook')
        sample.regions = []
        self.ready = len(sample.albums) > sample.config['page_size']
        if not self.ready:
            return
        self.first = snapshot(sample, slot_height(800), 1.)
        sample.focus = sample.page = sample.config['page_size']
        self.second = snapshot(sample, slot_height(800), 1.)

    def frame(self, elapsed):
        from sk_flipbook import body, deck

        returning = elapsed >= 1.15
        progress = min(1., (elapsed - (1.15 if returning else 0.)) / .82)
        old, new = (self.second, self.first) if returning else (self.first, self.second)
        motion = SimpleNamespace(old=old, new=new, direction=-1 if returning else 1,
                                 progress=progress)
        sample = self.sample
        sample.focus = sample.page = 0 if returning else sample.config['page_size']
        sample.audio.position = 86000 + round(1000*elapsed)
        sample.audio.paused = False
        frame = QPixmap(640, 400)
        sample.p = QPainter(frame)
        try:
            sample.p.scale(.5, .5)
            sample.p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            body(sample, 800, motion)
            deck(sample, 800, sample.message)
        finally:
            sample.p.end()
        return frame
