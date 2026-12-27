"""NetworkManager client for local Wi-Fi status, scanning and connection."""

from contextlib import suppress
import getpass
import re
from threading import Event
from uuid import uuid4


NM = "org.freedesktop.NetworkManager"
NM_PATH = "/org/freedesktop/NetworkManager"
DEV = NM + ".Device"
WIFI = DEV + ".Wireless"
AP = NM + ".AccessPoint"
ACTIVE = NM + ".Connection.Active"
PROFILE = NM + ".Settings.Connection"
PROP = "org.freedesktop.DBus.Properties"
_PSK, _SAE = 0x100, 0x400


def _text(value, minimum, maximum):
    if not isinstance(value, str) or len(value) > maximum:
        return False
    try:
        return (minimum <= len(value.encode()) <= maximum
                and all(ord(c) >= 32 and ord(c) != 127 for c in value))
    except UnicodeError:
        return False


def valid(ssid, password) -> bool:
    """Validate SSID and personal passphrase or a 64-digit hexadecimal PSK."""
    return (_text(ssid, 1, 32) and isinstance(password, str)
            and (_text(password, 8, 63) or bool(re.fullmatch(r"[a-fA-F0-9]{64}", password))))


class _NetworkError(RuntimeError):
    """A network failure that can be shown without exposing request data."""


class _Bus:
    def __init__(self):
        try:
            from gi.repository import Gio, GLib
        except (ImportError, ValueError):
            raise _NetworkError("Wi-Fi setup requires PyGObject and Gio.") from None
        self.v = GLib.Variant
        self._error = GLib.Error
        self._flags = Gio.DBusCallFlags.NONE
        try:
            self.connection = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        except GLib.Error:
            raise _NetworkError("Cannot reach the system D-Bus.") from None

    def call(self, path, interface, method, signature=None, *args):
        payload = self.v(signature, args) if signature else None
        try:
            return self.connection.call_sync(
                NM, path, interface, method, payload, None, self._flags, 10000, None).unpack()
        except self._error:
            raise _NetworkError(f"NetworkManager could not complete {method}.") from None

    def prop(self, path, interface, name):
        return self.call(path, PROP, "Get", "(ss)", interface, name)[0]


class Network:
    def __init__(self):
        self._bus = _Bus()
        prop = self._bus.prop
        devices, = self._bus.call(NM_PATH, NM, "GetDevices")
        candidates = []
        for path in devices:
            try:
                if prop(path, DEV, "DeviceType") != 2 or not prop(path, DEV, "Managed"):
                    continue
                state = prop(path, DEV, "State")
                # Prefer the currently active adapter, then an available one.
                candidates.append((state != 100, state < 30, prop(path, DEV, "Interface"), path))
            except _NetworkError:
                continue  # USB device removed during discovery.
        if not candidates:
            raise _NetworkError("No managed Wi-Fi adapter found.")
        _, _, self.interface, self.dev = min(candidates)

    def current(self) -> str:
        """Return the connected Wi-Fi name, or an empty string when offline."""
        prop = self._bus.prop
        if prop(self.dev, DEV, "State") != 100 or prop(self.dev, WIFI, "Mode") != 2:
            return ""
        ap = prop(self.dev, WIFI, "ActiveAccessPoint")
        if ap == "/":
            return ""
        return bytes(prop(ap, AP, "Ssid")).decode("utf-8", "replace")

    def scan(self, cancel: Event) -> list[dict]:
        if cancel.is_set():
            return []
        prop = self._bus.prop
        if not prop(NM_PATH, NM, "WirelessEnabled"):
            raise _NetworkError("Wi-Fi is switched off.")
        stamp = prop(self.dev, WIFI, "LastScan")
        try:
            self._bus.call(self.dev, WIFI, "RequestScan", "(a{sv})", {})
            for _ in range(28):
                if cancel.wait(.25):
                    return []
                if prop(self.dev, WIFI, "LastScan") != stamp:
                    break
        except _NetworkError:
            pass  # NetworkManager can rate-limit scans and still have useful results.
        networks = {}
        for path in prop(self.dev, WIFI, "AccessPoints"):
            if cancel.is_set():
                return []
            try:
                ap, = self._bus.call(path, PROP, "GetAll", "(s)", AP)
                name = bytes(ap["Ssid"]).decode()
                flags, signal = ap["RsnFlags"], ap["Strength"]
            except (_NetworkError, UnicodeError, KeyError):
                continue
            if not _text(name, 1, 32) or not flags & (_PSK | _SAE):
                continue
            if name not in networks or signal > networks[name]["signal"]:
                security = "WPA2" if flags & _PSK else "WPA3"
                networks[name] = dict(name=name, signal=signal, security=security)
        return sorted(networks.values(), key=lambda n: (-n["signal"], n["name"]))

    def _profile(self, ssid, password, security):
        if not valid(ssid, password) or security not in ("WPA2", "WPA3"):
            raise ValueError("Check the Wi-Fi name, security and password.")
        v = self._bus.v
        return {
            "connection": {
                "uuid": v("s", str(uuid4())), "id": v("s", "SK Jukebox " + ssid),
                "type": v("s", "802-11-wireless"), "interface-name": v("s", self.interface),
                "permissions": v("as", [f"user:{getpass.getuser()}:"]),
                "autoconnect": v("b", False),
            },
            "802-11-wireless": {"ssid": v("ay", ssid.encode()),
                                "mode": v("s", "infrastructure")},
            "802-11-wireless-security": {
                "key-mgmt": v("s", "sae" if security == "WPA3" else "wpa-psk"),
                "proto": v("as", ["rsn"]), "psk": v("s", password), "psk-flags": v("u", 0),
            },
            "ipv4": {"method": v("s", "auto")},
            "ipv6": {"method": v("s", "auto")},
        }

    def _previous(self):
        active = self._bus.prop(self.dev, DEV, "ActiveConnection")
        if active != "/":
            return self._bus.prop(active, ACTIVE, "Connection")
        return None

    def _restore(self, prior, path, active):
        if path:
            with suppress(_NetworkError):
                self._bus.call(path, PROFILE, "Delete")
        if prior and prior != "/":
            # Leave a different connection selected by the user alone.
            with suppress(_NetworkError):
                now = self._bus.prop(self.dev, DEV, "ActiveConnection")
                if now in ("/", active):
                    self._bus.call(NM_PATH, NM, "ActivateConnection", "(ooo)", prior, self.dev, "/")

    def _ready(self, active, cancel, ssid):
        for _ in range(90):
            if cancel.is_set():
                return False
            state = self._bus.prop(active, ACTIVE, "State")
            if state in (3, 4):
                return False
            if state == 2 and self._bus.prop(self.dev, DEV, "ActiveConnection") == active:
                return self.current() == ssid
            if cancel.wait(.5):
                break
        return False

    def join(self, ssid, password, security, cancel: Event) -> bool:
        """Only NetworkManager receives the password. Save only after association."""
        if cancel.is_set():
            return False
        cfg = self._profile(ssid, password, security)
        prior = self._previous()
        path = active = None
        saved = False
        try:
            if cancel.is_set():
                return False
            path, active, _ = self._bus.call(
                NM_PATH, NM, "AddAndActivateConnection2", "(a{sa{sv}}ooa{sv})",
                cfg, self.dev, "/", {"persist": self._bus.v("s", "volatile")})
            if not self._ready(active, cancel, ssid=ssid) or cancel.is_set():
                return False
            cfg["connection"]["autoconnect"] = self._bus.v("b", True)
            self._bus.call(path, PROFILE, "Update", "(a{sa{sv}})", cfg)
            saved = True
            return True
        except _NetworkError:
            return False
        finally:
            if not saved:
                self._restore(prior, path, active)
