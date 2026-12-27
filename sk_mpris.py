"""Synchronous Spotify controls for the jukebox's background worker."""

from threading import Timer


_SPOTIFY = "org.mpris.MediaPlayer2.spotify"
_PATH = "/org/mpris/MediaPlayer2"
_ROOT = "org.mpris.MediaPlayer2"
_PLAYER = _ROOT + ".Player"
_PROPERTIES = "org.freedesktop.DBus.Properties"
_BUS = "org.freedesktop.DBus"
_TIMEOUT_MS = 1500


def _bindings():
    try:
        from gi.repository import Gio, GLib
    except (ImportError, ValueError):
        raise RuntimeError("Spotify controls require PyGObject and Gio.") from None
    return Gio, GLib


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _milliseconds(value):
    # MPRIS reports position and duration in microseconds.
    return max(0, value // 1000) if type(value) is int else 0


class SpotifyBus:
    """Look up the running desktop player without activating any MPRIS service."""

    def __init__(self):
        self._gio, self._glib = _bindings()
        cancel = self._gio.Cancellable()
        timer = Timer(_TIMEOUT_MS / 1000, cancel.cancel)
        timer.daemon = True
        timer.start()
        try:
            self._bus = self._gio.bus_get_sync(self._gio.BusType.SESSION, cancel)
        except self._glib.Error:
            raise RuntimeError("Cannot reach the desktop session bus.") from None
        finally:
            timer.cancel()

    def _call(self, target, path, interface, method, params, reply):
        try:
            return self._bus.call_sync(
                target, path, interface, method, params, self._glib.VariantType.new(reply),
                self._gio.DBusCallFlags.NO_AUTO_START, _TIMEOUT_MS, None).unpack()
        except self._glib.Error as error:
            name = self._gio.DBusError.get_remote_error(error)
            if method == "GetNameOwner" and name == _BUS + ".Error.NameHasNoOwner":
                return None
            if method == "GetAll" and name in (_BUS + ".Error.NameHasNoOwner", _BUS + ".Error.ServiceUnknown"):
                return None  # The player closed between discovery and the read.
            raise RuntimeError(f"Spotify could not complete {method}.") from None

    def _owner(self):
        result = self._call(_BUS, "/org/freedesktop/DBus", _BUS, "GetNameOwner",
                            self._glib.Variant("(s)", (_SPOTIFY,)), "(s)")
        if result is None:
            return None
        owner, = result
        if not self._gio.dbus_is_unique_name(owner):
            raise RuntimeError("Invalid Spotify session owner.")
        return owner

    def read(self) -> dict | None:
        owner = self._owner()
        if owner is None:
            return None
        result = self._call(owner, _PATH, _PROPERTIES, "GetAll",
                            self._glib.Variant("(s)", (_PLAYER,)), "(a{sv})")
        if result is None:
            return None
        props, = result
        state = props.get("PlaybackStatus")
        meta = props.get("Metadata")
        if not isinstance(meta, dict):
            meta = {}
        artist = meta.get("xesam:artist")
        if isinstance(artist, (tuple, list)):
            artist = ", ".join(filter(None, map(_text, artist)))
        return {
            "owner": owner,
            "state": state if state in ("Playing", "Paused", "Stopped") else "Stopped",
            "title": _text(meta.get("xesam:title")),
            "artist": _text(artist),
            "album": _text(meta.get("xesam:album")),
            "art": _text(meta.get("mpris:artUrl")),
            "position": _milliseconds(props.get("Position")),
            "duration": _milliseconds(meta.get("mpris:length")),
        }

    def command(self, owner: str, action: str) -> None:
        if action not in ("Previous", "Next", "PlayPause", "Pause", "Raise"):
            raise RuntimeError("Unsupported Spotify control.")
        # A stale UI action must never reach another player or a restarted app.
        current = self._owner()
        if current is None or current != owner:
            raise RuntimeError("The Spotify session has changed.")
        interface = _ROOT if action == "Raise" else _PLAYER
        self._call(current, _PATH, interface, action, None, "()")
