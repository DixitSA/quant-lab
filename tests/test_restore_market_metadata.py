import io
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts import restore_market_metadata


class RestoreMarketMetadataTests(unittest.TestCase):
    def test_wrong_digest_cannot_create_or_overwrite_fixtures(self):
        source = restore_market_metadata.ROOT
        fixtures = (
            'research/tools/iteration/kraken-assets.json.gz',
            'research/tools/iteration/kraken-pairs.json.gz',
            'data/nfi/kraken-assetpairs.json',
            'data/nfi/runner/kraken-assets.json',
        )
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('research/hypotheses/breakout-followup-lock.json',
                         'research/experiments/nfi-feasibility.json'):
                target = root / name
                target.parent.mkdir(parents=True)
                copyfile(source / name, target)
            body = root / 'wrong.json'
            body.write_bytes(b'{}')
            with patch.object(restore_market_metadata, 'ROOT', root):
                for name in fixtures:
                    with self.subTest(fixture=name):
                        target = root / name
                        target.parent.mkdir(parents=True, exist_ok=True)
                        for exists in (False, True):
                            if exists:
                                target.write_bytes(b'previous fixture')
                            error = io.StringIO()
                            with redirect_stderr(error), self.assertRaises(SystemExit) as result:
                                restore_market_metadata.main([name, '--raw', str(body)])
                            self.assertEqual(result.exception.code, 1)
                            self.assertIn('SHA-256 mismatch', error.getvalue())
                            if exists:
                                self.assertEqual(target.read_bytes(), b'previous fixture')
                            else:
                                self.assertFalse(target.exists())
