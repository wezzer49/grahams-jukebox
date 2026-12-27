"""A slow, reversible viewport for the tracks of one opened album."""

import math
from time import monotonic


class TrackScroll:
    """Move pixels only. The player's highlighted row belongs to the user."""

    SPEED = 16.0  # Logical pixels per second, about two seconds per line.
    START = 2.0
    REST = 3.5
    IDLE = 6.0

    def __init__(self):
        self.layout = None
        self.offset = 0.
        self.limit = 0
        self.direction = 1
        self.anchor = False
        self.ready = self.last = monotonic() + self.START

    def pause(self, *, anchor=False):
        self.ready = self.last = monotonic() + self.IDLE
        self.anchor |= anchor

    def rows(self, count, capacity, line, selected):
        """Return the half-open visible range and displacement of its first row."""
        layout = count, capacity, line
        if self.layout != layout:
            self.layout = layout
            self.limit = max(0, count-capacity)*line
            self.offset = min(self.offset, self.limit)
            self.anchor = True
        if self.anchor:
            self.anchor = False
            # Keep clicked rows stationary unless the selection would be clipped.
            if not self.offset <= selected*line <= self.offset + (capacity-1)*line:
                self.offset = max(0, min(self.limit, (selected-capacity//2)*line))
            if self.offset == 0:
                self.direction = 1
            elif self.offset == self.limit:
                self.direction = -1
        start, shift = divmod(self.offset, line)
        first = int(start)
        return first, min(count, first+capacity+bool(shift)), shift

    def step(self, now):
        if not self.limit or now <= self.last or self.anchor:
            return False
        # A slow or suspended desktop must not jump through several songs.
        elapsed = min(.12, now-self.last)
        self.last = now
        remaining = self.limit-self.offset if self.direction > 0 else self.offset
        speed = min(self.SPEED, 36*(now-self.ready), math.sqrt(72*remaining))
        distance = min(remaining, elapsed*speed)
        self.offset += self.direction*distance
        if distance == remaining:
            self.offset = self.limit if self.direction > 0 else 0.
            self.direction *= -1
            self.ready = self.last = now + self.REST
        return distance > 0
