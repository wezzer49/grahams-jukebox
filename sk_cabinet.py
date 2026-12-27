"""Positions from the front panel of the Sound Leisure cabinet in the video."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

K = Qt.Key
ACTIONS = ('Select', 'Previous page', 'Next page', 'Clear', *'1234567890')
NAMES = {'Select': 'Red key beside 0', 'Previous page': 'Left red arrow',
         'Next page': 'Right red arrow', 'Clear': 'C beside 0'}
DEFAULTS = {'Select': int(K.Key_Return), 'Previous page': int(K.Key_Left),
            'Next page': int(K.Key_Right), 'Clear': int(K.Key_C),
            **{d: ord(d) for d in '1234567890'}}


def normal(key):
    return int(K.Key_Return) if key == K.Key_Enter else int(key)


def checked(mapping):
    if (not isinstance(mapping, dict) or set(mapping) != set(ACTIONS) or
            not all(type(k) is int and 0 < k < K.Key_unknown and k != K.Key_F12
                    for k in mapping.values())):
        return {}
    result = {name: normal(k) for name, k in mapping.items()}
    return result if len(set(result.values())) == len(ACTIONS) else {}


class Diagram(QWidget):
    """Match the two round buttons and the four rows of the physical keypad."""
    def __init__(self):
        super().__init__()
        self.keys = {}
        root = QVBoxLayout(self)
        root.setContentsMargins(2, 0, 2, 0)
        root.setSpacing(12)
        arrows = QHBoxLayout()
        arrows.addWidget(self.key('Previous page', '◀◀', True))
        arrows.addWidget(self.key('Next page', '▶▶', True))
        root.addLayout(arrows)
        grid = QGridLayout()
        grid.setSpacing(5)
        for i, name in enumerate((*'123456789', 'Select', '0', 'Clear')):
            grid.addWidget(self.key(name, {'Select':'✓','Clear':'C'}.get(name, name), False), *divmod(i, 3))
        root.addLayout(grid)
        self.highlight(None, {})

    def key(self, name, text, round_button):
        label = QLabel(text)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setFixedSize(52, 52 if round_button else 42)
        self.keys[name] = (label, round_button)
        return label

    def highlight(self, current, learned):
        for name, (key, circle) in self.keys.items():
            fill = '#c32537' if circle or name == 'Select' else '#0c141f'
            stroke = '#ffcb65' if name == current else '#65ccaf' if name in learned else '#48586d'
            key.setStyleSheet(f'background: {fill}; border: {4 if name == current else 2}px solid {stroke};'
                              f'border-radius: {26 if circle else 6}px; font-weight: bold; '
                              f'font-size: {15 if circle else 19}px; color: white;')
