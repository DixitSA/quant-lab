import unittest

from pandas import DataFrame
from pandas.testing import assert_frame_equal

from user_data.strategies.BandReversion import BandReversion
from user_data.strategies.DonchianBreakout import DonchianBreakout


def candles(closes):
    return DataFrame({
        'close': closes,
        'high': [close + 1 for close in closes],
        'low': [close - 1 for close in closes],
        'volume': [1] * len(closes),
    })


def signals(strategy, frame):
    indicators = strategy.populate_indicators(frame.copy(), {})
    entries = strategy.populate_entry_trend(indicators, {})
    return strategy.populate_exit_trend(entries, {})


class CandidateSignalsTest(unittest.TestCase):
    def test_donchian_decision_excludes_current_candle(self):
        strategy = DonchianBreakout({})
        frame = candles([100] * 50 + [103, 100, 96])
        result = signals(strategy, frame)
        self.assertEqual(result.loc[50, 'prior_high'], 101)
        self.assertEqual(list(result.index[result['enter_long'] == 1]), [50])
        self.assertEqual(result.loc[52, 'prior_low'], 99)
        self.assertEqual(list(result.index[result['exit_long'] == 1]), [52])

    def test_band_uses_typical_price_population_std_and_wilder_rsi(self):
        strategy = BandReversion({})
        frame = candles([100] * 50 + [80, 102])
        frame.loc[50, 'high'] = 83
        result = signals(strategy, frame)
        self.assertAlmostEqual(result.loc[50, 'mean'], (1900 + (83 + 79 + 80) / 3) / 20)
        typical_drop = 100 - (83 + 79 + 80) / 3
        self.assertAlmostEqual(result.loc[50, 'lower_band'], result.loc[50, 'mean'] - typical_drop * (19 ** 0.5) / 10)
        self.assertEqual(result.loc[50, 'rsi'], 0)
        self.assertEqual(list(result.index[result['enter_long'] == 1]), [50])
        self.assertNotEqual(result.loc[50, 'exit_long'], 1)
        self.assertEqual(result.loc[51, 'exit_long'], 1)

    def test_prefix_invariance_volume_and_common_risk_limits(self):
        cases = (
            (DonchianBreakout({}), [100] * 50 + [103, 100, 96, 110], (50, 52)),
            (BandReversion({}), [100] * 50 + [80, 102, 86, 110], (50, 51)),
        )
        for strategy, closes, signal_rows in cases:
            with self.subTest(strategy=type(strategy).__name__):
                self.assertEqual(strategy.timeframe, '1h')
                self.assertEqual(strategy.startup_candle_count, 49)
                self.assertEqual(strategy.stoploss, -0.1)
                self.assertEqual(strategy.minimal_roi, {})
                self.assertFalse(strategy.can_short)
                self.assertFalse(strategy.position_adjustment_enable)
                self.assertTrue(strategy.use_exit_signal and strategy.process_only_new_candles)
                frame = candles(closes)
                full = signals(strategy, frame)
                for end in (51, 52, 53):
                    assert_frame_equal(full.iloc[:end], signals(strategy, frame.iloc[:end]), check_dtype=False)
                frame.loc[list(signal_rows), 'volume'] = 0
                muted = signals(strategy, frame)
                self.assertNotEqual(muted.loc[signal_rows[0], 'enter_long'], 1)
                self.assertNotEqual(muted.loc[signal_rows[1], 'exit_long'], 1)
