"""Simulated GitHub replies. The update tests never require network access."""

import io
import json
import unittest
from unittest.mock import call, patch
from zipfile import ZipFile, ZipInfo

import sk_update_source as source


REV = 'a' * 40
TREE = 'b' * 40
PREFIX = 'grahams-jukebox-' + REV + '/'
CONTENT = b'hello world\n'
OID = '3b18e512dba79e4c8300dd08aeb37f8e728b8dad'


def archive(*entries):
    buf = io.BytesIO()
    with ZipFile(buf, 'w') as z:
        for name, content in entries:
            z.writestr(name, content)
    return buf.getvalue()


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.connection = self.enterContext(patch.object(source, 'HTTPSConnection'))
        self.http = self.connection.return_value
        self.reply = self.http.getresponse.return_value
        self.reply.status = 200
        self.commit = {'sha': REV, 'commit': {'tree': {'sha': TREE},
                                               'message': 'New controls\nMore detail'}}
        self.entry = dict(path='sk_boot.py', type='blob', mode='100644', sha=OID)
        self.listing = dict(sha=TREE, truncated=False, tree=[self.entry])

    def test_resolve_main_once_and_filter_to_root_player_code(self):
        self.listing['tree'].extend(dict(path=name) for name in
                                    ('tests/sk_app.py', 'Music/sk_boot.py', 'cover.jpg', 'install.py'))
        self.reply.read.side_effect = [json.dumps(self.commit), json.dumps(self.listing)]
        self.assertEqual(source.latest(), (REV, 'New controls', {'sk_boot.py': OID}))
        self.assertEqual([c.args for c in self.http.request.call_args_list], [
            ('GET', '/repos/wezzer49/grahams-jukebox/commits/main'),
            ('GET', '/repos/wezzer49/grahams-jukebox/git/trees/' + TREE)])
        self.assertEqual(self.connection.call_args_list, [call('api.github.com', timeout=12)] * 2)

    def test_invalid_incomplete_or_linked_tree_is_rejected(self):
        for change in ({'truncated': True}, {'sha': REV}, {'tree': []},
                       {'tree': [dict(self.entry, mode='120000')]}, {'tree': [self.entry] * 2}):
            with self.subTest(change=change):
                self.reply.read.side_effect = [json.dumps(self.commit), json.dumps(self.listing | change)]
                with self.assertRaises(source.UpdateError):
                    source.latest()

    def test_download_pinned_commit_only_returns_verified_subset(self):
        self.assertEqual(source.blob_id(CONTENT), OID)
        self.reply.read.return_value = archive(
            (PREFIX + 'sk_boot.py', CONTENT), (PREFIX + 'sk_app.py', b'skipped'),
            (PREFIX + '../sk_boot.py', b'outside'), (PREFIX + 'cover.png', b'skipped'))
        self.assertEqual(source.download(REV, {'sk_boot.py': OID}), {'sk_boot.py': CONTENT})
        self.connection.assert_called_once_with('codeload.github.com', timeout=12)
        self.assertEqual(self.http.request.call_args.args,
                         ('GET', '/wezzer49/grahams-jukebox/zip/' + REV))

    def test_invalid_requests_are_rejected_before_network_access(self):
        for rev, name in [('main', 'sk_app.py'), (REV, 'sub/sk_app.py'), (REV, 'sk_file.py/..')]:
            with self.assertRaises(source.UpdateError):
                source.download(rev, {name: OID})
        self.assertEqual(source.download(REV, {}), {})
        self.connection.assert_not_called()

    def test_missing_changed_symlink_or_bad_archive_fails_as_a_unit(self):
        link = ZipInfo(PREFIX + 'sk_app.py')
        link.external_attr = 0o120777 << 16
        good = (PREFIX + 'sk_boot.py', CONTENT)
        for data in (b'invalid', archive(good), archive(good, (link, CONTENT)),
                     archive(good, (PREFIX + 'sk_app.py', b'changed'))):
            self.reply.read.return_value = data
            with self.assertRaises(source.UpdateError):
                source.download(REV, {'sk_boot.py': OID, 'sk_app.py': OID})

    def test_timeout_limits_rate_and_redirects_fail_without_retry(self):
        with patch.object(source, '_LIMIT', 10):
            self.reply.read.return_value = b'X' * 11
            with self.assertRaisesRegex(source.UpdateError, 'size limit'):
                source.latest()
        self.reply.read.side_effect = TimeoutError('private data')
        with self.assertRaisesRegex(source.UpdateError, 'internet connection'):
            source.latest()
        for status in (302, 403, 429, 503):
            self.reply.status = status
            self.http.request.reset_mock()
            with self.assertRaises(source.UpdateError):
                source.latest()
            self.http.request.assert_called_once()
