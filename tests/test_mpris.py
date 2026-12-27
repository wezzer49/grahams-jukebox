"""Spotify controls with simulated D-Bus replies. No desktop access."""

import sys
import unittest
from unittest.mock import Mock, call, patch

import sk_mpris as mpris


BUS = "org.freedesktop.DBus"
PATH = "/org/mpris/MediaPlayer2"
ROOT = "org.mpris.MediaPlayer2"
PLAYER = ROOT + ".Player"
OWNER = ":1.37"


class BusError(Exception):
    pass


def reply(*values):
    message = Mock()
    message.unpack.return_value = values
    return message


class SpotifyTests(unittest.TestCase):
    def setUp(self):
        self.gio, glib = Mock(), Mock()
        glib.Error = BusError
        glib.Variant.side_effect = lambda signature, values: (signature, values)
        glib.VariantType.new.side_effect = lambda signature: signature
        self.gio.DBusError.get_remote_error.side_effect = str
        self.gio.dbus_is_unique_name.side_effect = lambda value: value.startswith(":")
        self.enterContext(patch.object(mpris, "_bindings", return_value=(self.gio, glib)))
        self.timer = self.enterContext(patch.object(mpris, "Timer"))
        self.send = self.gio.bus_get_sync.return_value.call_sync
        self.bus = mpris.SpotifyBus()
        self.options = (self.gio.DBusCallFlags.NO_AUTO_START, 1500, None)
        self.lookup = call(BUS, "/org/freedesktop/DBus", BUS, "GetNameOwner",
                           ("(s)", ("org.mpris.MediaPlayer2.spotify",)), "(s)", *self.options)

    def test_session_and_timeout(self):
        cancel = self.gio.Cancellable.return_value
        self.gio.bus_get_sync.assert_called_once_with(self.gio.BusType.SESSION, cancel)
        self.timer.assert_called_once_with(1.5, cancel.cancel)
        self.timer.return_value.start.assert_called_once()
        self.timer.return_value.cancel.assert_called_once()
        self.gio.bus_get_sync.side_effect = BusError("No desktop session")
        with self.assertRaises(RuntimeError):
            mpris.SpotifyBus()
        self.assertEqual(self.timer.return_value.cancel.call_count, 2)

    def test_no_owner(self):
        self.send.side_effect = BusError(BUS + ".Error.NameHasNoOwner")
        self.assertIsNone(self.bus.read())
        self.assertEqual(self.send.call_args_list, [self.lookup])
        with self.assertRaises(RuntimeError):
            self.bus.command(OWNER, "Pause")
        self.assertEqual(self.send.call_args_list, [self.lookup, self.lookup])

    def test_read_song(self):
        metadata = {"xesam:title": "  A song ", "xesam:artist": ["A", "", " B "],
                    "xesam:album": "Album", "mpris:length": 180_523_460,
                    "mpris:artUrl": "https://example.invalid/art"}
        self.send.side_effect = [reply(OWNER), reply({
            "PlaybackStatus": "Playing", "Metadata": metadata, "Position": 32_987_654})]
        self.assertEqual(self.bus.read(), {
            "owner": OWNER, "state": "Playing", "title": "A song", "artist": "A, B",
            "album": "Album", "art": "https://example.invalid/art",
            "duration": 180523, "position": 32987})
        self.assertEqual(self.send.call_args_list, [
            self.lookup, call(OWNER, PATH, BUS + ".Properties", "GetAll",
                              ("(s)", (PLAYER,)), "(a{sv})", *self.options)])

    def test_missing_and_malformed_fields(self):
        for props in ({}, {"Metadata": [], "PlaybackStatus": "Unknown", "Position": -1000},
                      {"Metadata": {"xesam:artist": [7], "mpris:length": "invalid",
                                    "xesam:title": 27}, "Position": True}):
            self.send.side_effect = [reply(OWNER), reply(props)]
            self.assertEqual(self.bus.read(), {
                "owner": OWNER, "state": "Stopped", "title": "", "artist": "",
                "album": "", "art": "", "duration": 0, "position": 0})
        self.send.side_effect = [reply(OWNER), reply({
            "PlaybackStatus": "Paused", "Metadata": {"xesam:artist": "Solo"}})]
        track = self.bus.read()
        self.assertEqual((track["state"], track["artist"]), ("Paused", "Solo"))

    def test_player_disappears_or_bus_fails(self):
        self.send.side_effect = [reply(OWNER), BusError(BUS + ".Error.ServiceUnknown")]
        self.assertIsNone(self.bus.read())
        for sequence in ([BusError("NoReply")], [reply(OWNER), BusError("Timeout")],
                         [reply("org.mpris.MediaPlayer2.other")]):
            self.send.side_effect = sequence
            with self.assertRaises(RuntimeError):
                self.bus.read()

    def test_allowed_commands_go_only_to_verified_owner(self):
        for action in ("Previous", "Next", "PlayPause", "Pause", "Raise"):
            self.send.reset_mock()
            self.send.side_effect = [reply(OWNER), reply()]
            self.bus.command(OWNER, action)
            interface = ROOT if action == "Raise" else PLAYER
            self.assertEqual(self.send.call_args_list, [
                self.lookup, call(OWNER, PATH, interface, action, None, "()", *self.options)])

    def test_no_command_to_stale_or_arbitrary_destination(self):
        self.send.return_value = reply(OWNER)
        for action in ("Play", "Quit", "OpenUri", "Set"):
            with self.assertRaises(RuntimeError):
                self.bus.command(OWNER, action)
        self.send.assert_not_called()
        for destination in (":1.47", "org.mpris.MediaPlayer2.other", "", None):
            with self.assertRaises(RuntimeError):
                self.bus.command(destination, "Next")
        self.assertEqual(self.send.call_args_list, [self.lookup] * 4)

    def test_command_failed(self):
        self.send.side_effect = [reply(OWNER), BusError(BUS + ".Error.ServiceUnknown")]
        with self.assertRaises(RuntimeError):
            self.bus.command(OWNER, "Previous")


class OptionalDependencyTests(unittest.TestCase):
    def test_missing_gio(self):
        with patch.dict(sys.modules, {"gi.repository": None}):
            with self.assertRaisesRegex(RuntimeError, "Gio"):
                mpris.SpotifyBus()


if __name__ == "__main__":
    unittest.main()
