"""Identify a desktop-mounted USB volume and safely unmount only that volume."""
from dataclasses import dataclass
import json
from pathlib import Path
import re
import subprocess


@dataclass(frozen=True)
class _Volume:
    node: str
    number: str
    sequence: int  # Linux assigns a new disk sequence number on reconnection.


@dataclass(frozen=True)
class Device:
    root: Path
    label: str
    volume: _Volume
    mount_id: int


def _run(*args):
    return subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, check=True, timeout=15).stdout


def _inventory():
    """Return only uncomplicated USB disks, plus the full Linux mount table."""
    try:
        disks = json.loads(_run('lsblk', '--json', '--tree', '--output',
                                'NAME,PATH,TYPE,TRAN,MAJ:MIN,DISK-SEQ,MOUNTPOINTS'))['blockdevices']
        mounts = json.loads(_run('findmnt', '--json', '--list', '--output',
                                 'ID,TARGET,SOURCE,FSROOT,MAJ:MIN'))['filesystems']
        volumes = {}
        for disk in disks:
            if disk.get('type') != 'disk' or disk.get('tran') != 'usb':
                continue
            parts = disk.get('children') or []
            if parts:
                if len(parts) != 1 or any(disk['mountpoints']):
                    continue
                part = parts[0]
                if part.get('type') != 'part' or part.get('children'):
                    continue
            else:
                part = disk
            sequence = int(disk.get('disk-seq') or 0)
            node = part.get('path') or ''
            number = part.get('maj:min') or ''
            if (sequence <= 0 or not re.fullmatch(r'/dev/sd[a-z]+[0-9]*', node)
                    or not re.fullmatch(r'[0-9]+:[0-9]+', number)):
                continue
            volumes[_Volume(node, number, sequence)] = [Path(p) for p in part['mountpoints'] if p]
        # Missing or incomplete data must never be mistaken for an empty mount table.
        if not mounts or not all(m['target'] and m['source'] and m['maj:min'] for m in mounts):
            raise ValueError
        return volumes, mounts
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError) as exc:
        raise RuntimeError('Cannot verify the USB drive. Leave it connected and try again.') from exc


def _related(mounts, volume, root):
    # Include bind mounts, overmounts and other filesystems nested in this mount.
    return [m for m in mounts if m['source'].partition('[')[0] == volume.node
            or m['maj:min'] == volume.number or Path(m['target']).is_relative_to(root)]


def _media(path):
    return Path('/media') in path.parents or Path('/run/media') in path.parents


def prepare(sources):
    """Remember USB mount identities at scan time. Local folder imports still work."""
    devices = []
    try:
        paths = [Path(p) for p in sources]
        paths = [p for p in paths if _media(p) and p.resolve() == p]
        if not paths:
            return ()
        volumes, mounts = _inventory()
        for volume, points in volumes.items():
            if len(points) != 1:
                continue
            root = points[0]
            if not _media(root) or not any(p.is_relative_to(root) for p in paths):
                continue
            matches = _related(mounts, volume, root)
            if len(matches) != 1:
                continue
            mount = matches[0]
            if (mount['source'] == volume.node and mount['target'] == str(root)
                    and mount.get('fsroot') == '/' and int(mount.get('id') or 0) > 0):
                label = ' '.join(root.name.split())[:48] or 'USB drive'
                devices.append(Device(root, label, volume, int(mount['id'])))
    except (OSError, RuntimeError, TypeError, ValueError):
        return ()
    return tuple(devices)


def eject(device):
    """Only report success when the original disk is still present and unmounted."""
    if device not in prepare([device.root]):
        raise RuntimeError('The drive has changed. Scan again before ejecting.')
    try:
        _run('udisksctl', 'unmount', '--no-user-interaction', '--block-device', device.volume.node)
    except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
        raise RuntimeError('Could not eject the drive. Close any open files and retry.') from exc
    volumes, mounts = _inventory()
    if volumes.get(device.volume) != [] or _related(mounts, device.volume, device.root):
        raise RuntimeError('Could not confirm safe removal. Leave the drive connected and check again.')
