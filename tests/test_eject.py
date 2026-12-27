"""Exercise the entire unmount decision with simulated devices and commands."""
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from sk_eject import eject, prepare


class EjectTests(unittest.TestCase):
    def setUp(self):
        self.root = Path('/run/media/test/Album drive')
        self.node = '/dev/sdx1'
        self.point = dict(target=str(self.root), source=self.node, id=71, fsroot='/',
                          **{'maj:min': '8:99'})
        self.mounts = [dict(target='/', source='/dev/nvme0n1', id=1, fsroot='/',
                            **{'maj:min': '259:0'}), self.point]
        self.part = dict(path=self.node, type='part', mountpoints=[str(self.root)],
                         **{'maj:min': '8:99'})
        self.disk = dict(path='/dev/sdx', type='disk', tran='usb', mountpoints=[None],
                         children=[self.part], **{'disk-seq': 62})
        self.disks = [self.disk]
        self.requests = []
        self.on_unmount = self.detach
        self.run = self.enterContext(patch('sk_eject.subprocess.run', side_effect=self.command))

    def detach(self):
        self.part['mountpoints'] = [None]
        self.mounts.remove(self.point)

    def command(self, args, **kw):
        self.assertTrue(kw['check'])
        self.assertGreater(kw['timeout'], 0)
        if args[0] == 'lsblk':
            return SimpleNamespace(stdout=json.dumps({'blockdevices': self.disks}))
        if args[0] == 'findmnt':
            return SimpleNamespace(stdout=json.dumps({'filesystems': self.mounts}))
        self.assertEqual(args, ('udisksctl', 'unmount', '--no-user-interaction',
                                '--block-device', self.node))
        self.requests.append(args)
        self.on_unmount()
        return SimpleNamespace(stdout='')

    def test_selected_subfolders_unmount_only_their_own_drive(self):
        root = '/media/test/Second'
        part = dict(self.part, path='/dev/sdy1', mountpoints=[root], **{'maj:min': '8:101'})
        self.disks.append(dict(self.disk, path='/dev/sdy', children=[part], **{'disk-seq': 99}))
        self.mounts.append(dict(self.point, target=root, source=part['path'], id=72,
                                **{'maj:min': '8:101'}))
        device, = prepare([self.root / 'one', self.root / 'two'])
        self.assertEqual(device.root, self.root)
        self.assertEqual(device.label, 'Album drive')
        self.assertFalse(self.requests)
        self.assertIsNone(eject(device))
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(part['mountpoints'], [root])
        self.assertEqual(prepare([self.root]), ())

    def test_usb_without_partition_table(self):
        self.disk.pop('children')
        self.node = self.point['source'] = self.disk['path']
        self.disk.update(mountpoints=[str(self.root)], **{'maj:min': '8:99'})
        self.part = self.disk
        device, = prepare([self.root])
        eject(device)
        self.assertEqual(len(self.requests), 1)

    def test_no_local_internal_network_or_unrelated_mount(self):
        self.assertEqual(prepare([Path('/home/test/Music'), Path('/'), Path('/media')]), ())
        self.run.assert_not_called()
        self.assertEqual(prepare([self.root.with_name('Album drive 2')]), ())
        self.disk['tran'] = 'sata'
        self.assertEqual(prepare([self.root]), ())
        self.disk['tran'] = 'usb'
        self.point['source'] = '//nas/music'
        self.assertEqual(prepare([self.root]), ())
        self.assertFalse(self.requests)

    def test_no_disk_with_other_partitions_mounts_or_holders(self):
        self.disk['children'].append(dict(self.part, mountpoints=[None], path='/dev/sdx2'))
        self.assertEqual(prepare([self.root]), ())
        self.disk['children'].pop()
        self.part['children'] = [dict(type='crypt')]
        self.assertEqual(prepare([self.root]), ())
        self.part.pop('children')
        self.part['mountpoints'].append('/another')
        self.assertEqual(prepare([self.root]), ())
        self.part['mountpoints'].pop()
        self.mounts.append(dict(self.point, target='/home/test/alias', fsroot='/subdir', id=73))
        self.assertEqual(prepare([self.root]), ())
        self.mounts[-1] = dict(self.mounts[0], target=str(self.root / 'other'))
        self.assertEqual(prepare([self.root]), ())
        self.assertFalse(self.requests)

    def test_reject_replacement_remount_or_disconnect_before_request(self):
        device, = prepare([self.root])
        self.disk['disk-seq'] += 1
        with self.assertRaises(RuntimeError):
            eject(device)
        self.disk['disk-seq'] -= 1
        self.point['id'] += 1
        with self.assertRaises(RuntimeError):
            eject(device)
        self.disks.clear()
        with self.assertRaises(RuntimeError):
            eject(device)
        self.assertFalse(self.requests)

    def test_no_success_on_busy_or_no_permissions(self):
        def busy():
            raise subprocess.CalledProcessError(1, 'udisksctl')
        self.on_unmount = busy
        device, = prepare([self.root])
        with self.assertRaisesRegex(RuntimeError, 'Close any open files'):
            eject(device)
        self.assertEqual(len(self.requests), 1)
        self.assertIn(self.point, self.mounts)

    def test_nominal_success_but_mounted_replaced_or_gone(self):
        device, = prepare([self.root])
        self.on_unmount = lambda: None
        with self.assertRaisesRegex(RuntimeError, 'confirm safe removal'):
            eject(device)

        def changed():
            self.detach()
            self.disk['disk-seq'] += 1
        self.on_unmount = changed
        with self.assertRaisesRegex(RuntimeError, 'confirm safe removal'):
            eject(device)
        self.assertEqual(len(self.requests), 2)

    def test_unknown_identity_or_tool_failure_means_manual_eject(self):
        self.disk.pop('disk-seq')
        self.assertEqual(prepare([self.root]), ())
        self.run.side_effect = FileNotFoundError
        self.assertEqual(prepare([self.root]), ())
        self.run.side_effect = subprocess.TimeoutExpired('lsblk', 1)
        self.assertEqual(prepare([self.root]), ())
        self.run.side_effect = None
        self.run.return_value = SimpleNamespace(stdout='not JSON')
        self.assertEqual(prepare([self.root]), ())
        self.assertFalse(self.requests)
