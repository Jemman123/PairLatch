import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import update


class UpdateTests(unittest.TestCase):
    def test_stable_and_candidate_channels(self):
        releases = [
            dict(tag_name='v1.0.0-rc.10', prerelease=True, draft=False),
            dict(tag_name='v1.0.0-rc.2', prerelease=True, draft=False),
            dict(tag_name='v1.1.0', prerelease=False, draft=True),
            dict(tag_name='v0.4.0', prerelease=False, draft=False),
        ]
        with patch.object(update, 'read_url', side_effect=lambda _: io.BytesIO(json.dumps(releases).encode())):
            self.assertIsNone(update.select_release('v0.4.0', False))
            self.assertEqual(update.select_release('v1.0.0-rc.2', True), releases[0])
            self.assertIsNone(update.select_release('v1.0.0', True))

    def test_requires_matching_asset_and_manifest_digests(self):
        tag = 'v1.0.0-rc.4'
        name = 'PairLatch-macOS.dmg'
        package = b'verified package fixture'
        digest = hashlib.sha256(package).hexdigest()
        manifest = f'{digest}  {name}\n'.encode()
        fixtures = {name: package, 'SHA256SUMS.txt': manifest}
        assets = [{'name': file, 'size': len(data), 'digest': 'sha256:' + hashlib.sha256(data).hexdigest(),
                   'browser_download_url': f'https://github.com/{update.REPOSITORY}/releases/download/{tag}/{file}'}
                  for file, data in fixtures.items()]
        release = {'tag_name': tag, 'assets': assets}
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            update, 'read_url', side_effect=lambda url: io.BytesIO(fixtures[url.rsplit('/', 1)[1]])
        ):
            first = Path(tmp) / 'first'
            first.mkdir()
            self.assertEqual(update.stage(release, first, 'darwin').read_bytes(), package)
            second = Path(tmp) / 'second'
            second.mkdir()
            fixtures[name] = b'tampered package fixture'
            with self.assertRaisesRegex(ValueError, 'published digest'):
                update.stage(release, second, 'darwin')
            third = Path(tmp) / 'third'
            third.mkdir()
            assets[0]['digest'] = 'sha256:' + '0' * 64
            with self.assertRaisesRegex(ValueError, 'manifest disagree'):
                update.stage(release, third, 'darwin')

    @unittest.skipUnless(sys.platform == 'darwin', 'macOS bundle swap')
    def test_macos_swaps_app_only_and_can_restore_it(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            app, saved, exchange = [root / name for name in ('installed', 'backup', 'PairLatch Exchange')]
            for path, data in ((app, 'old'), (saved, 'new'), (exchange, 'existing data')):
                path.mkdir()
                (path / 'fixture').write_text(data)
            update.swap_mac(app, saved)
            self.assertEqual((app / 'fixture').read_text(), 'new')
            self.assertEqual((saved / 'fixture').read_text(), 'old')
            update.swap_mac(app, saved)
            self.assertEqual((app / 'fixture').read_text(), 'old')
            self.assertEqual((exchange / 'fixture').read_text(), 'existing data')
