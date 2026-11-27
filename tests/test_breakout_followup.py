import importlib
import sys
import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from pandas import DataFrame
from pandas.testing import assert_frame_equal

from research.tools.breakout_followup.replay import account, verdict, wilder_atr, WARMUP


with patch.dict(sys.modules, {'DonchianBreakout': importlib.import_module('user_data.strategies.DonchianBreakout')}):
    from research.tools.breakout_followup.Followup import DonchianAtrExit, DonchianTimeExit, DonchianTrendFilter


def analyze(strategy, frame):
    indicators = strategy.populate_indicators(frame.copy(), {})
    return strategy.populate_entry_trend(indicators, {})


class BreakoutFollowupTests(unittest.TestCase):
    def test_filter_prefix_and_parent_entry_constraint(self):
        closes = [120] * 179 + [100] * 21 + [103, 100, 125, 90]
        frame = DataFrame({'close': closes, 'high': [c + 1 for c in closes],
                           'low': [c - 1 for c in closes], 'volume': [1] * len(closes)})
        strategy = DonchianTrendFilter({})
        full = analyze(strategy, frame)
        self.assertEqual(full.loc[200, 'enter_long'], 0)
        self.assertEqual(full.loc[202, 'enter_long'], 1)
        frame.loc[202, 'volume'] = 0
        self.assertNotEqual(analyze(strategy, frame).loc[202, 'enter_long'], 1)
        assert_frame_equal(full.iloc[:202], analyze(strategy, frame.iloc[:202]), check_dtype=False)

    def test_wilder_auditor_matches_talib_and_is_causal(self):
        frame = DataFrame({'high': [100 + x % 4 for x in range(50)], 'low': [97] * 50, 'close': [98] * 50})
        indicators = DonchianAtrExit({}).populate_indicators(frame, {})
        audited = wilder_atr(list(frame.itertuples(index=False)))
        self.assertTrue(indicators['atr14'].iloc[:14].isna().all())
        for expected, native in zip(audited[14:], indicators['atr14'].iloc[14:], strict=True):
            self.assertAlmostEqual(expected, native)
        self.assertEqual(audited[:20][14:], wilder_atr(list(frame.iloc[:20].itertuples(index=False)))[14:])

    def test_atr_only_ratchets_from_completed_in_position_candles(self):
        opened = datetime(2026, 4, 1, tzinfo=UTC)
        hour = timedelta(hours=1)
        frame = DataFrame({'date': [opened + (i - 1) * hour for i in range(4)],
                           'high': [999, 110, 106, 999], 'close': [98, 108, 103, 98], 'atr14': [2] * 4})
        values = {}
        trade = SimpleNamespace(open_date_utc=opened, get_custom_data=values.get, set_custom_data=values.__setitem__)
        # Match the Trade API's named default argument.
        trade.get_custom_data = lambda key, default: values.get(key, default)
        strategy = DonchianAtrExit({})
        strategy.dp = SimpleNamespace(get_analyzed_dataframe=lambda *_: (frame, opened))
        self.assertIsNone(strategy.custom_exit('BTC/USD', trade, opened))
        self.assertEqual(values, {})
        self.assertIsNone(strategy.custom_exit('BTC/USD', trade, opened + hour))
        self.assertEqual(values['atr_ratchet'], 104)
        self.assertEqual(strategy.custom_exit('BTC/USD', trade, opened + 2 * hour), 'atr14_ratchet')
        self.assertEqual(values['atr_ratchet'], 104)

    def test_time_exit_and_verdict_precedence(self):
        opened = datetime(2026, 5, 20, tzinfo=UTC)
        trade = SimpleNamespace(open_date_utc=opened)
        strategy = DonchianTimeExit({})
        self.assertIsNone(strategy.custom_exit('BTC/USD', trade, opened + timedelta(hours=47)))
        self.assertEqual(strategy.custom_exit('BTC/USD', trade, opened + timedelta(hours=48)), 'time_48h')
        candles = [SimpleNamespace(date=opened + timedelta(hours=i), close=100) for i in range(WARMUP + 3)]
        child = account(candles, [(WARMUP + 1, WARMUP + 2, 1, 100, 110)]) | {'natural_closes': 7}
        cash = account(candles, [])
        self.assertEqual(child['gross']['profit_usd'], 10)
        self.assertEqual(verdict(cash, child, cash)['decision'], 'INCONCLUSIVE')
        self.assertEqual(verdict(cash, child | {'natural_closes': 8}, cash)['decision'], 'REJECT')
