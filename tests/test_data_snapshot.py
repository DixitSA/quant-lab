import json
import unittest
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts import market_data


class SnapshotTests(unittest.TestCase):
    forming = 1_800_000_000
    fetched = datetime.fromtimestamp(forming + 1, UTC)

    def rows(self):
        return [
            [self.forming - offset * 3600, '100', '110', '90', '105', '101', '12.3', 5]
            for offset in (2, 1, 0)
        ]

    def payload(self, rows):
        return json.dumps({'error': [], 'result': {'XXBTZUSD': rows, 'last': self.forming}}).encode()

    def test_closed_rows_and_provenance(self):
        raw = self.payload(self.rows())
        files = market_data.snapshot(raw, self.fetched)
        manifest = market_data.verify(files)
        self.assertEqual(manifest['closed_rows'], 2)
        self.assertEqual(manifest['raw_sha256'], market_data.digest(raw))
        self.assertEqual(files[market_data.RAW], raw)
        self.assertEqual(
            json.loads(files[market_data.CANDLES])[-1],
            [(self.forming - 3600) * 1000, 100, 110, 90, 105, 12.3],
        )

    def test_accepts_720_closed_rows_and_forming_row(self):
        template = self.rows()[-1]
        rows = [[self.forming - offset * 3600, *template[1:]] for offset in range(720, -1, -1)]
        self.assertEqual(len(market_data.normalize(self.payload(rows), self.fetched)), 720)

    def test_rejects_bad_candle_series(self):
        for row, column, value in [
            (1, 0, self.forming - 7200), (0, 0, self.forming - 10800),
            (0, 0, self.forming - 7201), (1, 2, '104'), (1, 3, '-1'),
            (1, 4, 'NaN'), (1, 6, '-1'),
        ]:
            with self.subTest(row=row, column=column, value=value):
                rows = self.rows()
                rows[row][column] = value
                with self.assertRaises(ValueError):
                    market_data.normalize(self.payload(rows), self.fetched)
        with self.assertRaisesRegex(ValueError, 'Stale'):
            market_data.normalize(self.payload(self.rows()[:-1]), self.fetched)

    def test_hash_check_covers_manifest_raw_and_engine_input(self):
        files = market_data.snapshot(self.payload(self.rows()), self.fetched)
        for name in market_data.FILES:
            with self.subTest(name=name), self.assertRaises(ValueError):
                market_data.verify({**files, name: files[name] + b' '})

    def test_transfer_restores_same_snapshot_and_rejects_overwrite(self):
        files = market_data.snapshot(self.payload(self.rows()), self.fetched)
        with TemporaryDirectory() as temp:
            root = Path(temp)
            with patch.object(market_data, 'SNAPSHOTS', root / 'source'):
                manifest = market_data.freeze(files)
                bundle = market_data.archive(manifest, root / 'dataset.zip')
                with self.assertRaises(FileExistsError):
                    market_data.archive(manifest, bundle)
            with patch.object(market_data, 'SNAPSHOTS', root / 'receiver'):
                restored = market_data.restore(bundle)
                self.assertEqual(market_data.load(restored)[1], files)
                self.assertEqual(market_data.restore(bundle), restored)
                (restored.parent / market_data.CANDLES).write_text('[]', encoding='utf-8')
                with self.assertRaises(ValueError):
                    market_data.restore(bundle)


if __name__ == '__main__':
    unittest.main()
