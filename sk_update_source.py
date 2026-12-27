"""Read the public player on GitHub. Never extract an archive to disk."""

import hashlib
from http.client import HTTPException, HTTPSConnection
import io
import json
import re
import stat
from zipfile import BadZipFile, ZipFile
import zlib


REPO = 'wezzer49/grahams-jukebox'
_MODULE = re.compile(r'sk_[a-z0-9_]+\.py')
_SHA = re.compile(r'[0-9a-f]{40}')
_LIMIT = 8 * 1024 * 1024


class UpdateError(RuntimeError):
    """A short status message suitable for the settings screen."""


def blob_id(data: bytes) -> str:
    """Use Git's blob format for matching a file to the tree returned by GitHub."""
    header = f'blob {len(data)}\0'.encode('ascii')
    return hashlib.sha1(header + data, usedforsecurity=False).hexdigest()


def _get(host, path):
    # Only direct HTTPS requests to the two fixed GitHub hosts. No redirects,
    # credentials, or URLs supplied by a commit or a downloaded file.
    connection = HTTPSConnection(host, timeout=12)
    try:
        connection.request('GET', path, headers={'User-Agent': 'Grahams-Jukebox-Update'})
        response = connection.getresponse()
        if response.status in (403, 429):
            raise UpdateError('GitHub is limiting requests. Please try again later.')
        if response.status != 200:
            raise UpdateError(f'GitHub returned HTTP {response.status}. Please try again later.')
        data = response.read(_LIMIT + 1)
        if len(data) > _LIMIT:
            raise UpdateError('The update exceeds the download size limit.')
        return data
    except (OSError, HTTPException):
        raise UpdateError('Could not reach GitHub. Check your internet connection and try again.') from None
    finally:
        connection.close()


def _sha(value):
    if not isinstance(value, str) or not _SHA.fullmatch(value):
        raise UpdateError('Invalid GitHub revision. Check for updates again.')
    return value


def latest() -> tuple[str, str, dict[str, str]]:
    """Resolve main once, then use the immutable tree of that exact commit."""
    base = f'/repos/{REPO}'
    try:
        head = json.loads(_get('api.github.com', f'{base}/commits/main'))
        revision = _sha(head['sha'])
        root = _sha(head['commit']['tree']['sha'])
        message = head['commit']['message']
        if not isinstance(message, str):
            raise ValueError
        line = message.partition('\n')[0]
        summary = ''.join(c for c in line if c.isprintable()).strip()[:160]
        tree = json.loads(_get('api.github.com', f'{base}/git/trees/{root}'))
        if tree['sha'] != root or tree['truncated'] is not False:
            raise ValueError
        files = {}
        for entry in tree['tree']:
            name = entry['path']
            if not _MODULE.fullmatch(name):
                continue
            if (name in files or entry['type'] != 'blob'
                    or entry['mode'] not in ('100644', '100755')):
                raise ValueError
            files[name] = _sha(entry['sha'])
        if not files:
            raise ValueError
        return revision, summary, files
    except (KeyError, TypeError, ValueError, RecursionError):
        raise UpdateError('GitHub returned an incomplete or invalid update listing.') from None


def download(revision: str, files: dict[str, str]) -> dict[str, bytes]:
    """Read only requested root modules and verify every one before returning."""
    _sha(revision)
    for name, oid in files.items():
        if not isinstance(name, str) or not _MODULE.fullmatch(name):
            raise UpdateError('Unexpected player file in the update.')
        _sha(oid)
    if not files:
        return {}
    data = _get('codeload.github.com', f'/{REPO}/zip/{revision}')
    prefix = f'{REPO.split("/")[-1]}-{revision}/'
    result = {}
    remaining = _LIMIT
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            for item in archive.infolist():
                if not item.filename.startswith(prefix):
                    continue
                name = item.filename[len(prefix):]
                if name not in files:
                    continue
                kind = stat.S_IFMT(item.external_attr >> 16)
                if name in result or kind not in (0, stat.S_IFREG) or item.file_size > remaining:
                    raise ValueError
                content = archive.read(item)
                if blob_id(content) != files[name]:
                    raise ValueError
                result[name] = content
                remaining -= len(content)
        if result.keys() != files.keys():
            raise ValueError
    except (BadZipFile, EOFError, OSError, RuntimeError, ValueError, zlib.error):
        raise UpdateError('The downloaded update could not be verified. Please try again.') from None
    return result
