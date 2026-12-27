"""NetworkManager contract tests. All buses and Wi-Fi devices are simulated."""

from copy import deepcopy
from threading import Event
import unittest
from unittest.mock import patch

import sk_network as net

try:
    # Check the real argument types when available, without opening D-Bus.
    from gi.repository import GLib
except ImportError:
    GLib = None


class NoDelay(Event):
    def wait(self, timeout=None):
        return self.is_set()


class FakeManager:
    def __init__(self):
        self.devices = {
            "/ethernet": dict(DeviceType=1),
            "/ignored": dict(DeviceType=2, Managed=False),
            "/spare": dict(DeviceType=2, Managed=True, Interface="wlx1", State=30),
            "/wifi": dict(DeviceType=2, Managed=True, Interface="wlp3s0",
                          State=100, Mode=2,
                          ActiveConnection="/old", ActiveAccessPoint="/ap",
                          LastScan=10),
        }
        self.wifi = self.devices["/wifi"]
        self.props = {
            **self.devices,
            net.NM_PATH: dict(WirelessEnabled=True),
            "/old": dict(Connection="/previous"),
            "/ap": dict(Ssid=b"Home"),
            "/pending": dict(State=2),
        }
        self.actions = []
        self.saved = None
        self.fail = None
        self.on_activation = lambda: None

    def bus(self):
        return FakeBus(self)


class FakeBus:
    def __init__(self, nm):
        self.nm = nm

    @staticmethod
    def v(signature, value):
        return GLib.Variant(signature, value) if GLib else value

    def prop(self, path, interface, name):
        return self.nm.props[path][name]

    def call(self, path, interface, method, signature=None, *args):
        nm = self.nm
        if method == "GetDevices":
            return (list(nm.devices),)
        if method == "GetAll":
            return (nm.props[path],)
        nm.actions.append(method)
        if method == nm.fail:
            raise net._NetworkError("Simulated D-Bus failure")
        args = GLib.Variant(signature, args).unpack() if GLib and signature else deepcopy(args)
        if method == "RequestScan":
            nm.wifi["LastScan"] += 1
        elif method == "AddAndActivateConnection2":
            nm.profile, nm.device, _, nm.options = args
            nm.wifi["ActiveConnection"] = "/pending"
            wireless = nm.profile["802-11-wireless"]
            if wireless["mode"] != "infrastructure":
                raise AssertionError("Unexpected Wi-Fi mode")
            nm.props["/ap"]["Ssid"] = wireless["ssid"]
            nm.on_activation()
            return "/temporary", "/pending", {}
        elif method == "Update" and path == "/temporary":
            nm.saved, = args
        elif method == "Delete" and path == "/temporary":
            if nm.wifi["ActiveConnection"] == "/pending":
                nm.wifi["ActiveConnection"] = "/"
        elif method == "ActivateConnection" and args == ("/previous", "/wifi", "/"):
            nm.wifi["ActiveConnection"] = "/old"
        else:
            raise AssertionError(f"Unexpected operation {method} on {path}")
        return ()


class NetworkTests(unittest.TestCase):
    def setUp(self):
        self.nm = FakeManager()
        self.cancel = NoDelay()
        self.enterContext(patch.object(net, "_Bus", self.nm.bus))
        self.enterContext(patch.object(net.getpass, "getuser", return_value="listener"))

    def test_validation_counts_bytes_and_rejects_malformed_input(self):
        self.assertTrue(net.valid("é" * 16, "ü" * 4))
        self.assertTrue(net.valid("Home", "12aF" * 16))
        for ssid, password in [("", "password"), ("é" * 17, "password"),
                               ("Home", "short"), ("Home", "z" * 64),
                               ("Home", "abcde\x00fgh"), ("Home", None),
                               ("X\nY", "password"), ("Home", "\udfff" * 8)]:
            self.assertFalse(net.valid(ssid, password))

    def test_managed_active_adapter_and_connection_status(self):
        network = net.Network()
        self.assertEqual(network.interface, "wlp3s0")
        self.assertEqual(network.current(), "Home")
        self.nm.wifi["ActiveAccessPoint"] = "/"
        self.assertEqual(network.current(), "")
        self.nm.wifi["State"] = 30
        self.assertEqual(network.current(), "")
        self.nm.devices.clear()
        with self.assertRaises(RuntimeError):
            net.Network()
        self.assertFalse(self.nm.actions)

    def test_scan_filters_and_deduplicates_even_when_rate_limited(self):
        wifi = net.Network()
        self.nm.wifi["AccessPoints"] = []
        for n, (name, flags, strength) in enumerate([
            (b"A", 0x100, 25), (b"B", 0x400, 90), (b"A", 0x500, 60),
            (b"", 0x100, 98), (b"Public", 0, 100), (b"Enterprise", 0x200, 98),
            (b"Bad\xff", 0x100, 30)]):
            path = f"/net{n}"
            self.nm.wifi["AccessPoints"].append(path)
            self.nm.props[path] = dict(Ssid=name, Strength=strength, RsnFlags=flags)
        expected = [dict(name="B", signal=90, security="WPA3"),
                    dict(name="A", signal=60, security="WPA2")]
        self.assertEqual(wifi.scan(self.cancel), expected)
        self.nm.fail = "RequestScan"
        self.assertEqual(wifi.scan(self.cancel), expected)
        self.nm.props[net.NM_PATH]["WirelessEnabled"] = False
        with self.assertRaises(RuntimeError):
            wifi.scan(self.cancel)
        self.assertEqual(self.nm.actions, ["RequestScan"] * 2)

    def test_join_saves_only_validated_profile(self):
        self.assertTrue(net.Network().join("Café", "examplepass", "WPA3", self.cancel))
        nm = self.nm
        self.assertEqual(nm.actions, ["AddAndActivateConnection2", "Update"])
        self.assertEqual(nm.options, {"persist": "volatile"})
        self.assertEqual(nm.device, "/wifi")
        self.assertEqual(nm.profile["connection"]["permissions"], ["user:listener:"])
        self.assertEqual(nm.profile["connection"]["interface-name"], "wlp3s0")
        self.assertFalse(nm.profile["connection"]["autoconnect"])
        self.assertTrue(nm.saved["connection"]["autoconnect"])
        self.assertEqual(nm.profile["connection"]["uuid"], nm.saved["connection"]["uuid"])
        self.assertEqual(nm.saved["802-11-wireless-security"]["key-mgmt"], "sae")

    def test_failed_cancelled_or_unconfirmed_join_restores_prior_profile(self):
        for failure in ("wrong network", "cancel", "timeout", "rejected", "Update"):
            with self.subTest(failure):
                nm = FakeManager()
                event = NoDelay()
                nm.fail = failure
                if failure == "wrong network":
                    nm.on_activation = lambda: nm.props["/ap"].update(Ssid=b"Other")
                elif failure == "cancel":
                    nm.on_activation = event.set
                elif failure == "timeout":
                    nm.props["/pending"]["State"] = 1
                elif failure == "rejected":
                    nm.props["/pending"]["State"] = 4
                with patch.object(net, "_Bus", nm.bus):
                    self.assertFalse(net.Network().join("Home", "examplepass", "WPA2", event))
                self.assertIsNone(nm.saved)
                self.assertEqual(nm.actions[-2:], ["Delete", "ActivateConnection"])
                self.assertEqual(nm.wifi["ActiveConnection"], "/old")
                if failure != "Update":
                    self.assertNotIn("Update", nm.actions)

    def test_early_cancel_does_not_change_connection(self):
        self.cancel.set()
        wifi = net.Network()
        self.assertEqual(wifi.scan(self.cancel), [])
        self.assertFalse(wifi.join("Home", "examplepass", "WPA2", self.cancel))
        self.assertFalse(self.nm.actions)

    def test_invalid_join_does_not_change_connection(self):
        wifi = net.Network()
        for ssid, password, security in [("", "examplepass", "WPA2"),
                                         ("Home", "short", "WPA2"),
                                         ("Home", "examplepass", "Open")]:
            with self.assertRaises(ValueError):
                wifi.join(ssid, password, security, self.cancel)
        self.assertFalse(self.nm.actions)
