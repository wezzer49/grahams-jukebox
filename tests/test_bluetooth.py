"""Bluetooth setup tests. Every D-Bus object and operation is simulated."""
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import sk_bluetooth as bt


ADAPTER = '/org/bluez/hci0'
OTHER = '/org/bluez/hci1'
BOX = '10:20:30:40:50:60'
HEADSET = '12:34:56:78:9A:BC'


class FakeBus:
    def __init__(self):
        self.objects = {
            ADAPTER: {bt._ADAPTER: dict(Powered=True, Alias='Test adapter')},
            OTHER: {bt._ADAPTER: dict(Powered=False)},
        }
        self.calls = []
        self.failure = ''
        self.during = lambda method: None

    def add(self, address=BOX, adapter=ADAPTER, **props):
        path = adapter + '/dev_' + address.replace(':', '_')
        self.objects[path] = {bt._DEVICE: dict(Adapter=adapter, Address=address, **props)}
        return path

    def set_power(self, path, powered):
        self.calls.append((path, 'PowerOn' if powered else 'PowerOff'))
        self.objects[path][bt._ADAPTER]['Powered'] = powered

    def call(self, path, interface, method, *, cancel=None):
        if method == 'GetManagedObjects':
            assert (path, interface) == ('/', bt._MANAGER)
            return self.objects,
        self.calls.append((path, method))
        if self.failure == method:
            raise bt.BluetoothError('Simulated failure')
        if method in ('StartDiscovery', 'StopDiscovery'):
            assert interface == bt._ADAPTER
        else:
            assert interface == bt._DEVICE
            target = self.objects[path][interface]
            if method == 'Pair':
                target['Paired'] = True
            elif method in ('Connect', 'Disconnect'):
                target['Connected'] = method == 'Connect'
            else:
                raise AssertionError('Unexpected Bluetooth action ' + method)
        self.during(method)
        return ()


class BluetoothTests(unittest.TestCase):
    def setUp(self):
        self.bus = FakeBus()
        self.bt = bt.Bluetooth(bus=self.bus)
        self.cancel = Event()

    def test_status_audio_only_and_keeps_paired_without_signal(self):
        self.bus.add(Alias='Speaker', Paired=True, UUIDs=[bt._SINK.upper()])
        self.bus.add(HEADSET, Name='Headphones', Connected=True, Class=0x240418, RSSI=-63)
        self.bus.add('00:00:00:00:00:01', Icon='audio-speakers')
        self.bus.add('00:00:00:00:00:02', Icon='audio-headset', Alias='Ear\nbuds')
        self.bus.add('00:00:00:00:00:03', Class=0x240414)
        self.bus.add('00:00:00:00:00:04', adapter=OTHER, UUIDs=[bt._SINK])
        for n, props in enumerate([
            dict(Icon='phone', UUIDs=[bt._SINK]),
            dict(Class=0x020c, UUIDs=[bt._SINK]),
            dict(Class=0x0540), dict(Icon='input-mouse', UUIDs=[bt._SINK]),
            dict(Icon='audio-card', Class=0x0410),
            dict(Icon='audio-card', UUIDs=['0000110a-0000-1000-8000-00805f9b34fb']),
            dict(Icon='audio-headset', Blocked=True), dict(Alias='Bluetooth Speaker'),
        ]):
            self.bus.add(f'00:00:00:00:01:{n:02d}', **props)
        state = self.bt.status()
        self.assertEqual(state.adapter, 'Test adapter')
        self.assertEqual(len(state.devices), 5)
        self.assertEqual(state.devices[0], bt.Device(HEADSET, 'Headphones', False, True, -63))
        self.assertEqual(state.devices[1], bt.Device(BOX, 'Speaker', True, False))
        self.assertEqual(state.devices[-1].name, 'Earbuds')
        self.assertEqual(self.bus.calls, [])

    def test_no_adapter_and_adapter_lost(self):
        self.bt.status()
        del self.bus.objects[ADAPTER]
        with self.assertRaises(bt.BluetoothError):
            self.bt.scan(self.cancel)
        self.bus.objects.clear()
        with self.assertRaises(bt.BluetoothError):
            bt.Bluetooth(bus=self.bus).status()
        self.assertFalse(self.bus.calls)

    def test_only_explicit_power_on_changes_adapter(self):
        self.bus.objects[ADAPTER][bt._ADAPTER]['Powered'] = False
        self.bus.add(Paired=True, Icon='audio-headphones')
        state = self.bt.status()
        self.assertFalse(state.powered)
        self.assertEqual(len(state.devices), 1)
        for task in (lambda: self.bt.scan(self.cancel), lambda: self.bt.connect(BOX, self.cancel)):
            with self.assertRaisesRegex(bt.BluetoothError, 'Turn on'):
                task()
        self.assertFalse(self.bus.calls)
        self.assertTrue(self.bt.power_on().powered)
        self.assertTrue(self.bt.power_on().powered)
        self.assertEqual(self.bus.calls, [(ADAPTER, 'PowerOn')])

    def test_power_cycle_without_devices(self):
        self.assertEqual(self.bt.power_off(), bt.Status(False, (), 'Test adapter'))
        self.assertFalse(self.bt.power_off().powered)
        self.assertEqual(bt.Bluetooth(bus=self.bus).power_on(), bt.Status(True, (), 'Test adapter'))
        self.assertEqual(self.bus.calls, [(ADAPTER, 'PowerOff'), (ADAPTER, 'PowerOn')])

    def test_power_change_must_be_confirmed(self):
        with patch.object(self.bus, 'set_power'), patch.object(bt, 'sleep'):
            with self.assertRaisesRegex(bt.BluetoothError, 'power'):
                self.bt.power_off()
        self.assertTrue(self.bt.status().powered)

    def test_reconnect_only_contacts_selected_paired_output(self):
        self.bus.add(Icon='audio-speakers', Paired=True, Connected=True)
        path = self.bus.add(HEADSET, Icon='audio-headphones', Paired=True)
        state = self.bt.reconnect(HEADSET.lower(), self.cancel)
        self.assertTrue(all(d.connected and d.paired for d in state.devices))
        self.bt.reconnect(HEADSET, self.cancel)
        self.assertEqual(self.bus.calls, [(path, 'Connect')])
        off = self.bt.power_off()
        self.assertEqual(len(off.devices), 2)
        self.assertTrue(all(d.paired and not d.connected for d in off.devices))
        with self.assertRaisesRegex(bt.BluetoothError, 'Turn on'):
            self.bt.reconnect(HEADSET, self.cancel)
        self.assertEqual(self.bus.calls, [(path, 'Connect'), (ADAPTER, 'PowerOff')])

    def test_reconnect_never_pairs_or_scans(self):
        self.bus.add(Icon='audio-speakers', Paired=False)
        self.bus.add(HEADSET, Icon='audio-headphones', Paired=True, Blocked=True)
        with self.assertRaisesRegex(bt.BluetoothError, 'paired'):
            self.bt.reconnect(BOX, self.cancel)
        for address in (HEADSET, '00:00:00:00:00:00', None):
            with self.assertRaises(bt.BluetoothError):
                self.bt.reconnect(address, self.cancel)
        self.cancel.set()
        with self.assertRaises(InterruptedError):
            self.bt.reconnect(BOX, self.cancel)
        self.assertFalse(self.bus.calls)

    def test_failed_reconnect_has_no_fallback_to_pairing(self):
        path = self.bus.add(Icon='audio-speakers', Paired=True)
        self.bus.failure = 'Connect'
        with self.assertRaises(bt.BluetoothError):
            self.bt.reconnect(BOX, self.cancel)
        self.assertEqual(self.bus.calls, [(path, 'Connect')])

    def test_search_updates_and_finishes_on_deadline(self):
        self.bus.add(Icon='audio-speakers', Paired=True)
        snapshots = []
        def update(state):
            snapshots.append(state)
            if len(snapshots) == 1:
                self.bus.add(HEADSET, Icon='audio-headset', RSSI=-50)
        with patch.object(bt, '_SCAN_SECONDS', .01):
            final = self.bt.scan(self.cancel, update)
        self.assertEqual([len(s.devices) for s in snapshots], [1, 2])
        self.assertEqual(final, snapshots[-1])
        self.assertEqual(self.bus.calls, [(ADAPTER, 'StartDiscovery'), (ADAPTER, 'StopDiscovery')])

    def test_cancel_or_progress_failure_releases_only_own_search(self):
        with self.assertRaises(InterruptedError):
            self.bt.scan(self.cancel, lambda _: self.cancel.set())
        self.assertEqual(self.bus.calls[-1], (ADAPTER, 'StopDiscovery'))
        self.cancel.clear()
        self.bus.calls.clear()
        def fail(state):
            raise RuntimeError('UI closed')
        with self.assertRaisesRegex(RuntimeError, 'UI closed'):
            self.bt.scan(self.cancel, fail)
        self.assertEqual(self.bus.calls[-1], (ADAPTER, 'StopDiscovery'))
        self.bus.failure = 'StartDiscovery'
        self.bus.calls.clear()
        with self.assertRaises(bt.BluetoothError):
            self.bt.scan(self.cancel)
        self.assertEqual(self.bus.calls, [(ADAPTER, 'StartDiscovery')])

    def test_pair_connect_reconnect_and_disconnect_only_chosen_device(self):
        self.bus.add(Icon='audio-speakers', Paired=True, Connected=True)
        target = self.bus.add(HEADSET, Icon='audio-headset')
        state = self.bt.connect(HEADSET.lower(), self.cancel)
        self.assertTrue(all(d.paired and d.connected for d in state.devices))
        self.bt.connect(HEADSET, self.cancel)
        state = self.bt.disconnect(HEADSET, self.cancel)
        self.assertTrue(state.devices[0].connected)
        self.assertFalse(state.devices[1].connected)
        self.assertTrue(state.devices[1].paired)
        self.bt.connect(HEADSET, self.cancel)
        self.assertEqual(self.bus.calls, [(target, method) for method in
                                          ('Pair', 'Connect', 'Disconnect', 'Connect')])

    def test_non_audio_blocked_and_unknown_targets_rejected(self):
        self.bus.add(Icon='input-keyboard')
        self.bus.add(HEADSET, Icon='audio-headphones', Blocked=True)
        for address in (HEADSET, BOX, '/org/bluez/hci0', '00:00:00:00:00:00', None):
            with self.assertRaises(bt.BluetoothError):
                self.bt.connect(address, self.cancel)
            with self.assertRaises(bt.BluetoothError):
                self.bt.disconnect(address, self.cancel)
        self.assertFalse(self.bus.calls)

    def test_unconfirmed_connection_is_not_reported_as_success(self):
        path = self.bus.add(Icon='audio-headphones', Paired=True)
        self.bus.during = lambda _: self.bus.objects[path][bt._DEVICE].update(Connected=False)
        with patch.object(self.cancel, 'wait', return_value=False):
            with self.assertRaisesRegex(bt.BluetoothError, 'Could not connect'):
                self.bt.connect(BOX, self.cancel)
        self.assertEqual(self.bus.calls, [(path, 'Connect')])

    def test_pairing_failure_or_cancel_prevents_connect(self):
        path = self.bus.add(Icon='audio-speakers')
        self.bus.failure = 'Pair'
        with self.assertRaises(bt.BluetoothError):
            self.bt.connect(BOX, self.cancel)
        self.bus.failure = ''
        self.bus.during = lambda _: self.cancel.set()
        with self.assertRaises(InterruptedError):
            self.bt.connect(BOX, self.cancel)
        with self.assertRaises(InterruptedError):
            self.bt.scan(self.cancel)
        with self.assertRaises(InterruptedError):
            self.bt.disconnect(BOX, self.cancel)
        self.assertEqual(self.bus.calls, [(path, 'Pair')] * 2)


class GioCallTests(unittest.TestCase):
    """Exercise error mapping and cancellation via a fake Gio connection."""

    def setUp(self):
        self.bus = bt._Bus.__new__(bt._Bus)
        self.bus.glib = SimpleNamespace(Error=RuntimeError, Variant=lambda kind, data: (kind, data))
        self.bus.gio = SimpleNamespace(
            DBusCallFlags=SimpleNamespace(NO_AUTO_START=1),
            DBusError=SimpleNamespace(get_remote_error=lambda exc: str(exc)))
        self.code = None
        self.calls = []
        self.bus.connection = SimpleNamespace(call_sync=self.call)

    def call(self, name, path, interface, method, params, reply, flags, timeout, token):
        self.calls.append((name, path, interface, method, params))
        if self.code:
            raise RuntimeError(self.code)
        return SimpleNamespace(unpack=lambda: ())

    def test_adapter_property_and_denied_access(self):
        for powered in (True, False):
            self.bus.set_power(ADAPTER, powered)
            self.assertEqual(self.calls[-1], (bt._BLUEZ, ADAPTER, bt._PROPERTIES, 'Set',
                                              ('(ssv)', (bt._ADAPTER, 'Powered', ('b', powered)))))
        self.code = 'org.freedesktop.DBus.Error.AccessDenied'
        with self.assertRaisesRegex(bt.BluetoothError, 'permissions'):
            self.bus.set_power(ADAPTER, True)
        self.code = 'org.freedesktop.DBus.Error.ServiceUnknown'
        with self.assertRaisesRegex(bt.BluetoothError, 'service'):
            bt.Bluetooth(bus=self.bus).status()

    def test_cancel_pending_pairing_stops_bluez_operation(self):
        cancel = Event()
        cancelled = Event()
        self.bus.gio.Cancellable = lambda: SimpleNamespace(
            cancel=cancelled.set, is_cancelled=cancelled.is_set)
        def pair(*args):
            if args[3] == 'Pair':
                cancel.set()
                self.assertTrue(cancelled.wait(2))
                raise RuntimeError('cancelled')
            return self.call(*args)
        self.bus.connection.call_sync = pair
        with self.assertRaises(InterruptedError):
            self.bus.call('/fake', bt._DEVICE, 'Pair', cancel=cancel)
        self.assertEqual(self.calls, [(bt._BLUEZ, '/fake', bt._DEVICE, 'CancelPairing', None)])
