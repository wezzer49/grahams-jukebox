"""Synchronous BlueZ operations for an audio setup worker. No Qt or shell calls."""
from contextlib import suppress
from dataclasses import dataclass
import re
from threading import Event, Thread
from time import monotonic, sleep


_BLUEZ = 'org.bluez'
_ADAPTER = 'org.bluez.Adapter1'
_DEVICE = 'org.bluez.Device1'
_MANAGER = 'org.freedesktop.DBus.ObjectManager'
_PROPERTIES = 'org.freedesktop.DBus.Properties'
_SINK = '0000110b-0000-1000-8000-00805f9b34fb'
_ADDRESS = re.compile(r'(?:[0-9A-F]{2}:){5}[0-9A-F]{2}')
_SCAN_SECONDS = 12


@dataclass(frozen=True)
class Device:
    address: str
    name: str
    paired: bool
    connected: bool
    rssi: int | None = None


@dataclass(frozen=True)
class Status:
    powered: bool
    devices: tuple[Device, ...]
    adapter: str


class BluetoothError(RuntimeError):
    """A message suitable for the local setup screen."""


def _check(cancel):
    if cancel is not None and cancel.is_set():
        raise InterruptedError('Bluetooth operation cancelled.')


def _audio(props):
    # The remote device is the sink. Class and icon help before SDP completes.
    icon = props.get('Icon', '').lower()
    kind = props.get('Class', 0) & 0x1ffc
    if ((kind & 0x1f00) in (0x100, 0x200, 0x300, 0x500, 0x600)
            or icon.startswith(('phone', 'computer', 'input-', 'network-', 'audio-microphone'))):
        return False
    uuids = {uuid.lower() for uuid in props.get('UUIDs', ())}
    if _SINK in uuids:
        return True
    if kind == 0x410 or '0000110a-0000-1000-8000-00805f9b34fb' in uuids:
        return False  # Microphone or source-only device.
    return (kind in (0x404, 0x408, 0x414, 0x418, 0x41c, 0x420, 0x428, 0x43c, 0x44c)
            or icon in ('audio-headphones', 'audio-headset', 'audio-speakers', 'audio-speaker')
            or (icon == 'audio-card' and kind in (0, 0x400)))


def _label(props, fallback):
    name = props.get('Alias') or props.get('Name') or ''
    name = ''.join(c for c in name if c.isprintable()).strip()
    return name[:80] or fallback


def _error(method, code):
    if code in ('ServiceUnknown', 'NameHasNoOwner'):
        return 'Bluetooth is unavailable. Check that the Linux Bluetooth service is running.'
    if code in ('NotAuthorized', 'AccessDenied', 'NotPermitted'):
        return 'Linux denied Bluetooth access. Check Bluetooth permissions in Settings.'
    if code in ('UnknownObject', 'DoesNotExist', 'UnknownMethod'):
        return 'The Bluetooth device is no longer available. Search again.'
    if code == 'InProgress':
        return 'Another Bluetooth operation is in progress. Try again shortly.'
    if code == 'NotReady':
        return 'Bluetooth is off or blocked. Check the adapter and aeroplane mode in Linux Settings.'
    if method == 'Set':
        return 'Could not change Bluetooth power. Check the adapter and aeroplane mode in Linux Settings.'
    if method == 'Pair':
        return 'Pairing failed. Put the device in pairing mode and accept any Linux confirmation prompt.'
    if method == 'Connect':
        return 'Could not connect. Keep the device nearby and disconnect it from other players.'
    if method == 'Disconnect':
        return 'Could not disconnect the device. Check Bluetooth in Linux Settings.'
    return 'Bluetooth is unavailable. Check the adapter and try again.'


class _Bus:
    def __init__(self):
        try:
            from gi.repository import Gio, GLib
        except (ImportError, ValueError):
            raise BluetoothError('Bluetooth setup needs PyGObject and Gio.') from None
        self.gio, self.glib = Gio, GLib
        try:
            self.connection = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        except GLib.Error:
            raise BluetoothError('Cannot reach the Linux system bus.') from None

    def call(self, path, interface, method, params=None, *, cancel=None):
        _check(cancel)
        timeout = {'Pair': 60000, 'Connect': 25000, 'Disconnect': 10000}.get(method, 5000)
        # Bridge the worker's threading.Event while a Linux pairing prompt is open.
        token = None
        if cancel is not None:
            token = self.gio.Cancellable()
            done = Event()

            def watch():
                while not done.wait(.1):
                    if cancel.is_set():
                        token.cancel()
                        break

            Thread(target=watch, name='bluetooth-cancel', daemon=True).start()
        try:
            return self.connection.call_sync(
                _BLUEZ, path, interface, method, params, None,
                self.gio.DBusCallFlags.NO_AUTO_START, timeout, token).unpack()
        except self.glib.Error as exc:
            code = (self.gio.DBusError.get_remote_error(exc) or '').rsplit('.', 1)[-1]
            if token and (token.is_cancelled() or code in ('Timeout', 'NoReply') or
                          exc.matches(self.gio.io_error_quark(), self.gio.IOErrorEnum.TIMED_OUT)):
                # Cancelling Gio stops our wait, but BlueZ owns the operation.
                if method in ('Pair', 'Connect'):
                    with suppress(BluetoothError):
                        self.call(path, _DEVICE, 'CancelPairing' if method == 'Pair' else 'Disconnect')
                _check(cancel)
            if (method, code) in (('Pair', 'AlreadyExists'), ('Connect', 'AlreadyConnected'),
                                  ('Disconnect', 'NotConnected')):
                return ()
            raise BluetoothError(_error(method, code)) from None
        finally:
            if token is not None:
                done.set()

    def set_power(self, path, powered):
        params = self.glib.Variant('(ssv)', (_ADAPTER, 'Powered', self.glib.Variant('b', powered)))
        self.call(path, _PROPERTIES, 'Set', params)


class Bluetooth:
    """Create on a worker thread. Only explicit actions change Bluetooth state."""

    def __init__(self, *, bus=None):
        self._bus = bus if bus is not None else _Bus()
        self._adapter = None

    def _read(self):
        objects, = self._bus.call('/', _MANAGER, 'GetManagedObjects')
        adapters = {path: obj[_ADAPTER] for path, obj in objects.items() if _ADAPTER in obj}
        if self._adapter is None and adapters:
            self._adapter = min(adapters, key=lambda path: (not adapters[path].get('Powered'), path))
        adapter = adapters.get(self._adapter)
        if adapter is None:
            raise BluetoothError('No Bluetooth adapter found. Check the adapter in Linux Settings.')

        powered = bool(adapter.get('Powered'))
        paths, devices = {}, []
        for path, obj in objects.items():
            props = obj.get(_DEVICE)
            if not props or props.get('Adapter') != self._adapter or not _audio(props):
                continue
            address = props.get('Address', '').upper()
            if not _ADDRESS.fullmatch(address) or address in paths or props.get('Blocked'):
                continue
            paths[address] = path
            devices.append(Device(address, _label(props, address), bool(props.get('Paired')),
                                  powered and bool(props.get('Connected')), props.get('RSSI')))
        devices.sort(key=lambda d: (not d.connected, not d.paired, d.name.casefold(), d.address))
        name = _label(adapter, self._adapter.rsplit('/', 1)[-1])
        return Status(powered, tuple(devices), name), paths

    def status(self) -> Status:
        return self._read()[0]

    def _power(self, powered):
        state = self.status()
        if state.powered == powered:
            return state
        self._bus.set_power(self._adapter, powered)
        # A controller can report the old state briefly after the Set reply.
        for _ in range(10):
            state = self.status()
            if state.powered == powered:
                return state
            sleep(.15)
        raise BluetoothError(_error('Set', 'Failed'))

    def power_on(self) -> Status:
        return self._power(True)

    def power_off(self) -> Status:
        return self._power(False)

    def _powered(self):
        state, paths = self._read()
        if not state.powered:
            raise BluetoothError('Turn on Bluetooth before searching or connecting.')
        return state, paths

    def scan(self, cancel: Event, progress=None) -> Status:
        """Publish snapshots during discovery. Release only our own scan."""
        _check(cancel)
        state, _ = self._powered()
        _check(cancel)
        self._bus.call(self._adapter, _ADAPTER, 'StartDiscovery')
        try:
            deadline = monotonic() + _SCAN_SECONDS
            if progress:
                progress(state)
            while (remaining := deadline - monotonic()) > 0:
                if cancel.wait(min(.75, remaining)):
                    break
                latest, _ = self._powered()
                if latest != state:
                    state = latest
                    if progress:
                        progress(state)
            _check(cancel)
            return state
        finally:
            self._bus.call(self._adapter, _ADAPTER, 'StopDiscovery')

    def _selected(self, address, cancel):
        _check(cancel)
        state, paths = self._powered()
        _check(cancel)
        address = address.upper() if isinstance(address, str) else ''
        if address not in paths:
            raise BluetoothError('The selected audio device is unavailable or blocked. Search again.')
        device = next(d for d in state.devices if d.address == address)
        return paths[address], device

    def _confirm(self, device, connected, cancel):
        # A method reply can precede the change to the Connected property.
        for _ in range(10):
            _check(cancel)
            state = self.status()
            _check(cancel)
            if any(d.address == device.address and d.connected for d in state.devices) == connected:
                return state
            cancel.wait(.15)
        _check(cancel)
        raise BluetoothError(_error('Connect' if connected else 'Disconnect', 'Failed'))

    def connect(self, address: str, cancel: Event) -> Status:
        path, device = self._selected(address, cancel)
        if not device.paired:
            self._bus.call(path, _DEVICE, 'Pair', cancel=cancel)
            path, paired = self._selected(address, cancel)
            if not paired.paired:
                raise BluetoothError(_error('Pair', 'Failed'))
        # Pair may have brought up a temporary connection for service discovery.
        if not device.paired or not device.connected:
            self._bus.call(path, _DEVICE, 'Connect', cancel=cancel)
        return self._confirm(device, True, cancel)

    def reconnect(self, address: str, cancel: Event) -> Status:
        """Reconnect one known, paired audio output without changing pairing or power."""
        path, device = self._selected(address, cancel)
        if not device.paired:
            raise BluetoothError('This audio device is no longer paired. Pair it in Bluetooth settings.')
        if not device.connected:
            self._bus.call(path, _DEVICE, 'Connect', cancel=cancel)
        return self._confirm(device, True, cancel)

    def disconnect(self, address: str, cancel: Event) -> Status:
        path, device = self._selected(address, cancel)
        if device.connected:
            self._bus.call(path, _DEVICE, 'Disconnect', cancel=cancel)
        return self._confirm(device, False, cancel)
