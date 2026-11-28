from io import BytesIO
import unittest

from pyarrow.feather import read_table

from research.tools.iteration.prepare import COLUMNS, HOUR, normalize


def candle(stamp, values='100,110,90,105,3,1'):
    return f'{stamp},{values}\n'.encode()


class IterationArchiveTest(unittest.TestCase):
    def test_frozen_gap_and_hourly_grid(self):
        opens = (0, 2 * HOUR, 3 * HOUR)
        expected_gap = {HOUR}
        payload = b''.join(map(candle, opens))
        table = read_table(BytesIO(normalize(payload, 0, 4 * HOUR, expected_gap)))
        self.assertEqual(table.column_names, list(COLUMNS))
        self.assertEqual([int(stamp.timestamp()) for stamp in table['date'].to_pylist()], list(opens))

        for altered in ((0, 2 * HOUR), (0, 2 * HOUR, 2 * HOUR), (0, 2 * HOUR + 1, 3 * HOUR),
                        (0, HOUR, 3 * HOUR), (0, 3 * HOUR, 2 * HOUR), (0, HOUR, 2 * HOUR, 3 * HOUR)):
            with self.subTest(opens=altered), self.assertRaises(ValueError):
                normalize(b''.join(map(candle, altered)), 0, 4 * HOUR, expected_gap)

    def test_invalid_ohlcvt_is_rejected(self):
        for values in ('nan,110,90,105,3,1', '100,104,90,105,3,1', '100,110,90,105,0,1',
                       '100,110,90,105,3,0'):
            with self.subTest(values=values), self.assertRaises(ValueError):
                normalize(candle(0, values), 0, HOUR, set())
