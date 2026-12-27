"""Guided setup for a keyboard-encoded cabinet. No network changes on desktop launch."""
from pathlib import Path

from PySide6.QtCore import QEvent, QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QKeySequence
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QFileDialog, QFrame,
                               QHBoxLayout, QPushButton, QSizePolicy, QSlider,
                               QStackedWidget, QVBoxLayout, QWidget)

from sk_audio import Audio
from sk_brand import APP_NAME
from sk_config import BASE, THEMES
from sk_cabinet import ACTIONS, NAMES, DEFAULTS, Diagram, checked, normal
from sk_spotify_setup import SpotifySetup
from sk_themes import preview
from sk_wifi import WifiPanel, button, label


STYLE = """
QDialog#setup { background: #10151d; }
QWidget { font-size: 16px; color: #eef4fa; }
QLabel#brand { font-size: 21px; font-weight: 750; color: #fff3dc; }
QLabel#mark { color: #191c20; background: #efb754; border-radius: 20px; font-weight: 900; font-size: 19px; }
QLabel#note { color: #b6c4d2; font-size: 15px; }
QLabel#heading { font-size: 28px; font-weight: bold; color: #fff8e9; }
QLabel#section { font-size: 19px; font-weight: bold; }
QLabel#prompt { font-size: 36px; font-weight: bold; color: #ffce75; }
QLabel#step { color: #ffca65; font-size: 15px; font-weight: bold; }
QLabel#nav { color: #9daebf; border-bottom: 3px solid #334052; padding: 8px 0; font-size: 15px; }
QLabel#nav[active="true"] { color: #ffca65; font-weight: bold; border-color: #efb754; }
QFrame#card { background: #1b2532; border-radius: 10px; border: 1px solid #314055; }
QPushButton, QComboBox { background: #283647; padding: 10px 16px; border: 2px solid #44566b;
                        border-radius: 7px; color: #f0f3f7; font-weight: 600; }
QPushButton:disabled { color: #8593a1; background: #212a33; }
QPushButton:hover { background: #36495e; }
QPushButton#primary { background: #efb754; border-color: #efb754; color: #181b22; font-weight: bold; }
QPushButton#primary:hover { background: #ffcf7e; }
QPushButton#spotifyAction { background: #56df98; border-color: #56df98; color: #0c251b; font-weight: bold; }
QPushButton#spotifyAction:hover { background: #77f2ae; }
QPushButton#spotifyAction:focus { border-color: #ffffff; }
QPushButton:focus, QPushButton#primary:focus, QSlider:focus, QCheckBox:focus {
    border: 2px solid #fff3dc; }
QPushButton#sample { padding: 7px; background: #111720; border: 2px solid #354354;
                     text-align: left; font-size: 17px; }
QPushButton#sample:hover { background: #263445; }
QPushButton#sample:checked { border-color: #efb754; color: #ffce75; background: #372d20; }
QPushButton#sample:focus { border-color: #fff3dc; }
QCheckBox, QSlider { border: 2px solid transparent; padding: 5px; spacing: 10px; }
QCheckBox::indicator { width: 20px; height: 20px; }
QSlider::groove:horizontal { height: 6px; background: #34445a; border-radius: 3px; }
QSlider::handle:horizontal { background: #efb754; width: 18px; margin: -6px 0; border-radius: 9px; }
QSlider::sub-page:horizontal { background: #efb754; }
"""

K = Qt.Key
A = Qt.AlignmentFlag
STEPS = ('Wi-Fi', 'Buttons', 'Theme', 'Sound & music', 'Spotify')
THEME_NOTES = {
    'classic': 'Black background and bright track numbers',
    'midnight': 'Deep blue with cool cyan highlights',
    'vinyl': 'Burgundy with warm gold highlights',
    'flipbook': 'Animated page turns and CDs',
}


def key_name(key):
    return 'Enter' if key in (K.Key_Enter, K.Key_Return) else QKeySequence(key).toString()


def section(title):
    row = QHBoxLayout()
    row.addWidget(label(title, 'section'), 1)
    return row


class SetupPages(QStackedWidget):
    """Keep inactive pages from forcing the theme chooser off a small screen."""

    def minimumSizeHint(self):
        page = self.currentWidget()
        return page.minimumSizeHint() if page else super().minimumSizeHint()


class Setup(QDialog):
    def __init__(self, config, defaults, parent=None, *, first=False, network=None, silent=False,
                 start=0, wifi_only=False):
        super().__init__(parent)
        self.setObjectName('setup')
        self.setWindowTitle(f'{APP_NAME} • Setup')
        self.setWindowIcon(QIcon(str(BASE / 'sk-jukebox.svg')))
        self.setStyleSheet(STYLE)
        self.config = dict(config)
        self.defaults = defaults
        self.keys = checked(config.get('cabinet')) or DEFAULTS.copy()
        self.initial = self.keys.copy()
        self.capturing = False
        self.assigned = {}
        self.number = 0
        self.theme = config.get('theme', 'classic')
        self.sample = None
        self.silent = silent
        self.first = first
        self.wifi_only = wifi_only
        self.buttons_only = start == 1
        self.spotify_only = start == 4
        self.resize(QSize(1010, 738).boundedTo(self.screen().availableGeometry().size() - QSize(36, 78)))
        # On an 800 × 600 cabinet, share one line for the title and step count
        # so the first Wi-Fi page cannot push subsequent steps past the screen.
        compact = self.height() < 652
        root = QVBoxLayout(self)
        if compact:
            root.setContentsMargins(14, 8, 14, 8)
            root.setSpacing(6)
        else:
            root.setContentsMargins(26, 18, 26, 20)
            root.setSpacing(13)
        brand = QHBoxLayout()
        logo = label(APP_NAME[0], 'mark')
        logo.setFixedSize(40, 40)
        logo.setAlignment(A.AlignCenter)
        brand.addWidget(logo)
        brand.addSpacing(6)
        self.heading = label('', 'brand' if compact else 'heading')
        brand.addWidget(self.heading if compact else label(APP_NAME, 'brand'), 1)
        self.counter = label('', 'step')
        brand.addWidget(self.counter)
        root.addLayout(brand)
        tabs = QHBoxLayout()
        tabs.setSpacing(10)
        self.steps = []
        for i, title in enumerate(STEPS):
            item = label(f'0{i + 1}    {title}', 'nav')
            item.setWordWrap(False)
            if compact:
                item.hide()
            tabs.addWidget(item, 1)
            self.steps.append(item)
        root.addLayout(tabs)
        if not compact:
            root.addWidget(self.heading)
        self.stack = SetupPages()
        root.addWidget(self.stack, 1)
        self.wifi = WifiPanel(network=network)
        self.wifi.connected.connect(self.connected)
        self.wifi.available.connect(self.already_connected)
        self.after_wifi = QTimer(self)
        self.after_wifi.setSingleShot(True)
        self.after_wifi.timeout.connect(self.next_after_wifi)
        wifi = self.page()
        wifi.addWidget(self.wifi)
        self.buttons_page()
        self.themes_page()
        self.audio_page()
        self.spotify = SpotifySetup(config.get('spotify_enabled', False))
        self.spotify.selected.connect(self.finish_spotify)
        self.page().addWidget(self.spotify)
        footer = QHBoxLayout()
        self.back = button('Back', self.previous)
        self.hint = label('')
        self.go = button('Continue', self.advance, True)
        footer.addWidget(self.back)
        footer.addSpacing(8)
        footer.addWidget(self.hint, 1)
        footer.addWidget(self.go)
        root.addLayout(footer)
        self.step(start)

    def page(self):
        frame = QFrame()
        frame.setObjectName('card')
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(20, 15, 20, 15)
        layout.setSpacing(10)
        self.stack.addWidget(frame)
        return layout

    def buttons_page(self):
        page = self.page()
        row = section('Cabinet buttons')
        self.position = label('', 'step')
        row.addWidget(self.position)
        page.addLayout(row)
        body = QHBoxLayout()
        body.setSpacing(20)
        self.diagram = Diagram()
        body.addWidget(self.diagram, 0, A.AlignCenter)
        prompt = QVBoxLayout()
        body.addLayout(prompt, 1)
        page.addLayout(body, 1)
        prompt.addStretch()
        self.request = label('')
        self.action = label('', 'prompt')
        self.note = label('', 'section')
        self.feedback = label('', 'note')
        for widget in (self.request, self.action, self.note, self.feedback):
            widget.setAlignment(A.AlignCenter)
            prompt.addWidget(widget)
        prompt.addStretch()
        controls = QHBoxLayout()
        self.reset = button('Start again', self.begin_keys)
        self.skip = button('Keep this key', self.skip_one)
        self.stop_keys = button('Finish buttons', self.finish_keys, True)
        controls.addWidget(self.reset)
        controls.addStretch()
        controls.addWidget(self.skip)
        controls.addWidget(self.stop_keys)
        page.addLayout(controls)

    def begin_keys(self):
        self.keys = self.initial.copy()
        self.assigned.clear()
        self.number = 0
        self.capturing = True
        self.skip.show()
        self.stop_keys.show()
        self.prompt('Use this key to confirm a song number.')
        self.go.setText('Use current keys')
        self.hint.setText('F12 keeps a key. Press your Select button again to finish early.')

    def prompt(self, feedback=''):
        if self.number == len(ACTIONS):
            self.finish_keys()
            return
        action = ACTIONS[self.number]
        self.position.setText(f'{self.number + 1} of {len(ACTIONS)}')
        self.diagram.highlight(action, self.assigned)
        self.request.setText('Press the highlighted button on the jukebox')
        if self.number == 4:
            feedback = 'Press 1 to learn the number keys or Select to keep the current digits.'
        self.action.setText(NAMES.get(action, 'Number ' + action))
        self.note.setText('Current key   ·   ' + key_name(self.keys[action]))
        self.feedback.setText(feedback)

    def skip_one(self):
        if self.capturing:
            self.number += 1
            self.prompt('Kept the current assignment.')

    def learn(self, key):
        if key == K.Key_F12:
            self.skip_one()
            return
        key = normal(key)
        if key in (K.Key_Control, K.Key_Shift, K.Key_Alt, K.Key_Meta, K.Key_AltGr, K.Key_unknown):
            self.feedback.setText('Press one regular key or cabinet button.')
            return
        if self.number and key == self.keys['Select']:
            self.finish_keys()
            return
        target = ACTIONS[self.number]
        existing = next((name for name, value in self.keys.items() if value == key), None)
        if existing in self.assigned:
            self.feedback.setText(f'Already assigned to {existing}. Choose another button.')
            return
        swap = ''
        if existing and existing != target:
            # Swap with an unlearned default so the map remains one-to-one.
            self.keys[existing] = self.keys[target]
            swap = f'    {existing} now uses {key_name(self.keys[existing])}.'
        self.keys[target] = key
        self.assigned[target] = key
        self.number += 1
        self.prompt(f'{target}   ·   {key_name(key)} saved for this setup.{swap}')

    def finish_keys(self):
        self.capturing = False
        self.skip.hide()
        self.stop_keys.hide()
        self.position.setText('Review')
        self.request.setText('Your controls')
        count = len(self.assigned)
        self.diagram.highlight(None, self.assigned)
        self.action.setText('Using current keys' if not count else '1 button learned' if count == 1
                            else f'{count} buttons learned')
        self.note.setText('     •     '.join(f'{name}   {key_name(self.keys[name])}'
                                           for name in ('Select', 'Previous page', 'Next page', 'Clear')))
        self.feedback.setText('Tap C to cancel a selection. Hold C for 2 seconds to clear waiting tracks.')
        self.go.setText('Save buttons' if self.buttons_only else 'Continue')
        self.hint.setText('Press Select to save.' if self.buttons_only else 'Press Select to choose a theme.')
        self.go.setFocus()

    def themes_page(self):
        page = self.page()
        row = QHBoxLayout()
        row.setSpacing(20)
        page.addLayout(row, 1)
        choices = QVBoxLayout()
        choices.setSpacing(8)
        row.addLayout(choices, 1)
        self.samples, self.examples = {}, {}
        ignore = QSizePolicy.Policy.Ignored
        for theme, title in THEMES.items():
            image = button('  ' + title, lambda _, t=theme: self.choose(t))
            image.setObjectName('sample')
            image.setCheckable(True)
            image.setAccessibleName(title)
            image.setAccessibleDescription(THEME_NOTES[theme])
            image.setSizePolicy(ignore, ignore)
            image.setMinimumSize(195, 58)
            choices.addWidget(image, 1)
            self.samples[theme] = image
        enlarged = QVBoxLayout()
        row.addLayout(enlarged, 2)
        self.example = label()
        self.example.setAlignment(A.AlignCenter)
        self.example.setSizePolicy(ignore, ignore)
        enlarged.addWidget(self.example, 1)
        self.look = label('', 'step')
        self.look.setAlignment(A.AlignCenter)
        enlarged.addWidget(self.look)

    def render_samples(self):
        # Render the album grid once per theme, then scale it for both views.
        for theme, item in self.samples.items():
            if theme not in self.examples:
                self.examples[theme] = preview(theme, QSize(800, 576))
                item.setIcon(QIcon(self.examples[theme]))
            w = min(item.width() - 138, round((item.height() - 20) / .72))
            item.setIconSize(QSize(w, round(w * .72)))
        self.show_example()

    def show_example(self):
        if self.theme in self.examples:
            self.example.setPixmap(self.examples[self.theme].scaled(
                self.example.size(), Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))

    def choose(self, theme):
        self.theme = theme
        for key, widget in self.samples.items():
            widget.setChecked(key == theme)
            widget.setText('  ' + THEMES[key] + ('  ✓' if key == theme else ''))
        self.look.setText(f'{THEMES[theme]}   ·   {THEME_NOTES[theme]}')
        self.show_example()
        self.go.setFocus()

    def audio_page(self):
        page = self.page()
        row = section('Speaker check')
        self.test = button('Play test sound', self.play_test)
        self.test.setEnabled((BASE / 'speaker-check.wav').is_file())
        row.addWidget(self.test)
        page.addLayout(row)
        page.addWidget(label('Turn the amplifier down first. To choose a speaker or pair Bluetooth, open the cog → Sound.'))
        volume = QHBoxLayout()
        volume.addWidget(label('Volume'))
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setAccessibleName('Jukebox volume')
        self.volume.setRange(0, 100)
        self.volume.setSingleStep(5)
        self.level = label('', 'step')
        self.volume.valueChanged.connect(self.change_volume)
        self.volume.setValue(self.config.get('volume', 45))
        self.change_volume(self.volume.value())
        volume.addWidget(self.volume, 1)
        volume.addWidget(self.level)
        page.addLayout(volume)
        page.addStretch()
        music = section('Music library')
        music.addWidget(button('Add folder…', self.folder))
        page.addLayout(music)
        self.roots = list(self.config['roots'])
        self.paths = label()
        self.show_location()
        page.addWidget(self.paths)
        self.usb = QCheckBox('Play directly from USB drives without copying')
        self.usb.setChecked(self.config.get('usb', False))
        self.fullscreen = QCheckBox('Open the player full screen')
        self.fullscreen.setChecked(self.config.get('fullscreen', False) or self.first)
        page.addWidget(self.usb)
        page.addWidget(self.fullscreen)
        self.sound_status = label('You can add more albums and change these choices later in Options.')
        page.addWidget(self.sound_status)

    def show_location(self):
        if not self.roots:
            self.paths.setText('No music folder selected. You can add one later.')
        else:
            path = str(Path(self.roots[-1])).replace(str(Path.home()) + '/', '~/')
            extra = f'   (+{len(self.roots) - 1} more)' if len(self.roots) > 1 else ''
            self.paths.setText(('…' + path[-62:] if len(path) > 63 else path) + extra)

    def folder(self):
        folder = QFileDialog.getExistingDirectory(self, 'Add a music folder', str(Path.home()))
        if folder and folder not in self.roots:
            self.roots.append(folder)
            self.show_location()

    def change_volume(self, value):
        self.level.setText(f'{value}%')
        if self.sample:
            self.sample.set_volume(min(value, 30))

    def play_test(self):
        if self.sample is not None:
            self.stop_test()
            return
        self.sample = Audio(self, silent=self.silent)
        if isinstance(getattr(self.parent(), 'audio', None), Audio):
            self.sample.copy_output(self.parent().audio)
        self.sample.set_volume(min(self.volume.value(), 30))
        self.sample.finished.connect(self.stop_test)
        self.sample.failed.connect(self.sound_failed)
        self.test.setText('Stop test sound')
        self.sound_status.setText('Playing the stereo test at up to 30% volume…')
        self.sample.play(BASE / 'speaker-check.wav')

    def sound_failed(self, error):
        self.stop_test()
        self.sound_status.setText('The test could not play. Check the sound output in Linux.')

    def stop_test(self):
        if self.sample is not None:
            self.sample.stop()
            self.sample.deleteLater()
            self.sample = None
            self.test.setText('Play test sound')
            self.sound_status.setText('Use the volume control to adjust the level and test again.')

    def connected(self, ssid):
        if self.wifi_only:
            self.hint.setText('Connected. Choose Done to return to the player.')
            self.go.setFocus()
            return
        self.hint.setText('Connected. Continue to set up cabinet buttons.')
        self.go.setText('Continue')
        self.go.setFocus()
        if self.first:
            self.hint.setText('Connected. Button setup starts in a moment.')
            self.after_wifi.start(2500)

    def already_connected(self, ssid):
        if self.wifi_only:
            self.hint.setText('You can choose a different Wi-Fi network here.')
            return
        self.hint.setText('Wi-Fi is connected. Continue to set up cabinet buttons.')
        self.go.setFocus()
        if self.first:
            self.after_wifi.start(3500)

    def next_after_wifi(self):
        if self.isVisible() and self.stack.currentIndex() == 0 and self.wifi.pages.currentIndex() == 0:
            self.advance()

    def step(self, index):
        self.after_wifi.stop()
        self.capturing = False
        self.stop_test()
        self.spotify.shutdown()
        self.stack.setCurrentIndex(index)
        self.stack.updateGeometry()
        self.counter.setText(f'Step {index + 1} of {len(STEPS)}')
        for i, item in enumerate(self.steps):
            item.setProperty('active', i == index)
            item.style().unpolish(item)
            item.style().polish(item)
        self.heading.setText(('Connect your jukebox', 'Teach the jukebox your buttons',
                              'Choose your theme', 'Check sound and music',
                              'Would you like to play Spotify on your jukebox?')[index])
        self.back.setText('Set up later' if index == 0 else 'Back')
        self.go.setText('Continue')
        self.go.setFocus()
        if index == 0:
            self.hint.setText('Connect with the keyboard and mouse or choose Continue to use local music offline.')
        elif index == 1:
            if self.assigned:
                self.finish_keys()
            else:
                self.begin_keys()
        elif index == 2:
            self.hint.setText('Use left and right to compare. Press Select to continue.')
            self.choose(self.theme)
            QTimer.singleShot(0, self, self.render_samples)
        elif index == 3:
            self.hint.setText('Use Add folder to choose music. You can change these settings later in Options.')
            self.adjusting = False
        elif index == 4:
            self.spotify.begin()
            self.hint.setText('Use the arrows to choose. Skip to finish with local music.' if not self.spotify.enabled
                              else 'Use the arrows to choose. Keep Spotify to finish without changes.')
            self.go.setText('Keep Spotify' if self.spotify.enabled else 'Skip Spotify')
            self.go.setFocus()
        if self.wifi_only or self.buttons_only or self.spotify_only:
            for item in self.steps:
                item.hide()
            self.counter.setText(STEPS[index])
            self.back.setText('Cancel')
            if self.wifi_only:
                self.go.setText('Done')
                self.hint.setText('Wi-Fi changes take effect when the connection succeeds.')
            elif self.buttons_only:
                self.go.setText('Save buttons')

    def previous(self):
        i = self.stack.currentIndex()
        if i and not self.buttons_only and not self.spotify_only:
            self.step(i - 1)
        else:
            self.reject()

    def advance(self):
        i = self.stack.currentIndex()
        if self.wifi_only:
            self.reject()
        elif self.buttons_only:
            self.config['cabinet'] = self.keys.copy()
            super().accept()
        elif i == 4:
            self.finish_spotify(self.spotify.enabled)
        else:
            self.step(i + 1)

    def finish_spotify(self, enabled):
        self.config['spotify_enabled'] = enabled
        if self.spotify_only:
            super().accept()
        else:
            self.accept()

    def showEvent(self, event):
        super().showEvent(event)
        QApplication.instance().installEventFilter(self)

    def hideEvent(self, event):
        self.after_wifi.stop()
        QApplication.instance().removeEventFilter(self)
        self.stop_test()
        self.wifi.shutdown()
        self.spotify.shutdown()
        super().hideEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.stack.currentIndex() == 2:
            QTimer.singleShot(0, self, self.render_samples)

    def eventFilter(self, obj, event):
        if (event.type() != QEvent.Type.KeyPress or not isinstance(obj, QWidget)
                or obj.window() is not self):
            return False
        key = event.key()
        mods = Qt.KeyboardModifier
        if event.modifiers() & (mods.ControlModifier | mods.AltModifier | mods.MetaModifier):
            return False
        if self.capturing:
            if not event.isAutoRepeat():
                self.learn(key)
            return True
        index = self.stack.currentIndex()
        key = normal(key)
        if (index > 0 and key == self.keys['Clear']) or (key == K.Key_Escape and key not in self.keys.values()):
            self.previous()
            return True
        if index == 0 and isinstance(obj, QPushButton):
            if key == self.keys['Clear']:
                self.previous()
                return True
            if key in (self.keys['Previous page'], self.keys['Next page']):
                self.focusNextPrevChild(key == self.keys['Next page'])
                return True
        if index == 3:
            if key in (self.keys['Previous page'], self.keys['Next page'], K.Key_Left, K.Key_Right):
                delta = 1 if key in (self.keys['Next page'], K.Key_Right) else -1
                items = [self.go, self.test, self.volume, self.usb, self.fullscreen, self.back]
                items = [item for item in items if item.isEnabled()]
                if obj == self.volume and self.adjusting:
                    self.volume.setValue(self.volume.value() + delta * 5)
                else:
                    self.adjusting = False
                    items[((items.index(obj) if obj in items else 0) + delta) % len(items)].setFocus()
                    self.hint.setText('Press Select to adjust volume.' if self.volume.hasFocus()
                                      else 'Use the arrows to move and Select to confirm.')
                return True
            if obj == self.volume and key in (self.keys['Select'], K.Key_Return):
                self.adjusting = not self.adjusting
                self.hint.setText('Adjust with arrows. Press Select to finish.' if self.adjusting
                                  else 'Use the arrows to move and Select to confirm.')
                return True
        if index == 2:
            themes = list(THEMES)
            if key in (K.Key_Left, K.Key_Right, self.keys['Previous page'], self.keys['Next page']):
                delta = 1 if key in (K.Key_Right, self.keys['Next page']) else -1
                self.choose(themes[(themes.index(self.theme) + delta) % len(themes)])
                return True
        if index == 4 and key in (self.keys['Previous page'], self.keys['Next page'], K.Key_Left, K.Key_Right):
            items = [self.go, self.spotify.action, self.spotify.confirm, self.spotify.off, self.back]
            items = [item for item in items if item.isVisible() and item.isEnabled()]
            delta = 1 if key in (self.keys['Next page'], K.Key_Right) else -1
            items[((items.index(obj) if obj in items else 0) + delta) % len(items)].setFocus()
            return True
        enter = key in (K.Key_Return, K.Key_Enter) or (isinstance(obj, QPushButton) and key == self.keys['Select']) or (index > 0 and key == self.keys['Select'])
        if enter and isinstance(obj, QPushButton):
            if not event.isAutoRepeat():
                obj.click()
            return True
        if enter and index > 0:
            if isinstance(obj, QCheckBox):
                obj.toggle()
            elif not event.isAutoRepeat():
                self.advance()
            return True
        if key in (K.Key_Up, K.Key_Down) and (
                isinstance(obj, (QPushButton, QCheckBox, QSlider))):
            self.focusNextPrevChild(key == K.Key_Down)
            return True
        return False

    def accept(self):
        self.config.update(theme=self.theme, roots=self.roots, volume=self.volume.value(),
                           fullscreen=self.fullscreen.isChecked(), usb=self.usb.isChecked(),
                           cabinet=self.keys.copy(),
                           setup_done=True)
        super().accept()
