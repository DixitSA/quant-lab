from types import SimpleNamespace
import unittest

from research.tools.iteration.autopsy import HOUR_MS, Trade, match_entries, signal_features, value_trade


def position(opened, closed):
    return Trade(opened, closed, 0, 0, 0, 'exit_signal')


class FillAutopsyTest(unittest.TestCase):
    def test_matching_reserves_exact_entries_before_one_to_one_overlap(self):
        parent = [position(0, 4), position(4, 6), position(6, 10), position(12, 14), position(18, 20)]
        child = [position(4, 9), position(9, 12), position(14, 16), position(19, 22)]
        matches, missed, unique = match_entries(parent, child)
        self.assertEqual(matches, [('exact', parent[1], child[0]), ('overlap', parent[2], child[1]),
                                   ('overlap', parent[4], child[3])])
        self.assertEqual(missed, [parent[0], parent[3]])
        self.assertEqual(unique, [child[2]])

    def test_signal_uses_closed_candles_and_marks_gaps_per_feature(self):
        hour = HOUR_MS
        candles = {index * hour: SimpleNamespace(close=100, high=101, low=99, volume=2)
                   for index in range(200)}
        candles[199 * hour] = SimpleNamespace(close=110, high=110, low=100, volume=4)
        opened = 200 * hour
        expected = signal_features(candles, opened)
        self.assertEqual(expected[0], 8)
        self.assertAlmostEqual(expected[1], 0.02)
        self.assertGreater(expected[2], 0.09)
        self.assertEqual(expected[3], 2)

        candles[opened] = SimpleNamespace(close=1_000, high=1_000, low=1, volume=10_000)
        self.assertEqual(signal_features(candles, opened), expected)
        del candles[50 * hour]
        self.assertEqual(signal_features(candles, opened), (8, 0.02, None, 2))
        del candles[198 * hour]
        self.assertEqual(signal_features(candles, opened), (8, None, None, None))

    def test_gross_fee_and_stress_reconcile_on_saved_orders(self):
        raw = {'orders': [{'amount': 1, 'safe_price': 100}, {'amount': 1, 'safe_price': 104}],
               'open_timestamp': 0, 'close_timestamp': HOUR_MS, 'exit_reason': 'exit_signal', 'profit_abs': 2.368}
        trade = value_trade(raw)
        self.assertEqual(trade.gross_usd, 4)
        self.assertAlmostEqual(trade.fee_net_usd, 2.368)
        self.assertAlmostEqual(trade.stressed_net_usd, 2.164032)
        with self.assertRaises(ValueError):
            value_trade(dict(raw, profit_abs=0))
