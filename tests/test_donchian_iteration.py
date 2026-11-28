import unittest
from datetime import UTC, datetime
from types import SimpleNamespace

from pandas import DataFrame
from pandas.testing import assert_frame_equal

from research.tools.iteration.Donchian72 import Donchian72
from research.tools.iteration.replay import FEE, HOUR, STRESS, WARMUP, decision, select_fold, value_orders
from user_data.strategies.DonchianBreakout import DonchianBreakout


def signals(strategy, candles):
    indicators = strategy.populate_indicators(candles.copy(), {})
    entries = strategy.populate_entry_trend(indicators, {})
    return strategy.populate_exit_trend(entries, {})


class DonchianIterationTest(unittest.TestCase):
    def test_long_window_is_causal_and_exit_stays_identical(self):
        closes = [100] * 72 + [103, 100, 108, 100, 95, 150]
        candles = DataFrame({'close': closes, 'high': [price + 1 for price in closes],
                             'low': [price - 1 for price in closes], 'volume': [1] * len(closes)})
        candles.loc[1, 'high'] = 120
        parent = signals(DonchianBreakout({}), candles)
        candidate = Donchian72({})
        child = signals(candidate, candles)
        self.assertEqual(candidate.startup_candle_count, WARMUP)
        self.assertTrue(child['prior_high'].iloc[:72].isna().all())
        self.assertEqual(parent.loc[72, 'enter_long'], 1)
        self.assertNotEqual(child.loc[72, 'enter_long'], 1)
        self.assertEqual(child.loc[74, 'prior_high'], 104)
        self.assertEqual(child.loc[74, 'enter_long'], 1)
        self.assertEqual(child.loc[76, 'exit_long'], 1)
        assert_frame_equal(parent[['prior_low', 'exit_long']], child[['prior_low', 'exit_long']])
        for end in (73, 75, 77):
            assert_frame_equal(child.iloc[:end], signals(candidate, candles.iloc[:end]), check_dtype=False)
        candles.loc[[74, 76], 'volume'] = 0
        blocked = signals(candidate, candles)
        self.assertNotEqual(blocked.loc[74, 'enter_long'], 1)
        self.assertNotEqual(blocked.loc[76, 'exit_long'], 1)

    def test_segment_requires_real_consecutive_warmup_and_breaks_ties_early(self):
        start = datetime(2025, 1, 1, tzinfo=UTC)
        end = start + 94 * HOUR
        fold = {'id': 'fixture', 'start': start.isoformat(), 'end_exclusive': end.isoformat()}
        timestamps = [start + row * HOUR for row in range(-WARMUP, 94) if row != 10]
        selection = select_fold(timestamps, fold)
        self.assertEqual(selection['start'], start.isoformat())
        self.assertEqual(selection['retained_hours'], 10)
        self.assertEqual(selection['executable_opens'], 9)
        self.assertEqual(selection['excluded_hours'], 84)
        self.assertEqual(select_fold(timestamps[1:], fold)['start'], (start + 84 * HOUR).isoformat())

    def test_stress_is_applied_to_native_fills_and_liquidation_marks(self):
        start = datetime(2025, 1, 1, tzinfo=UTC)
        candles = [SimpleNamespace(date=start, close=90), SimpleNamespace(date=start + HOUR, close=110)]
        orders = {start: [(1, 1, 100)], start + HOUR: [(-1, 1, 110)]}
        base, stressed = (value_orders(candles, orders, stress) for stress in (0, STRESS))
        self.assertAlmostEqual(base['profit_usd'], 110 * (1 - FEE) - 100 * (1 + FEE))
        self.assertAlmostEqual(stressed['profit_usd'], 110 * (1 - STRESS) * (1 - FEE) - 100 * (1 + STRESS) * (1 + FEE))
        self.assertGreater(stressed['marked_drawdown_ratio'], base['marked_drawdown_ratio'])
        self.assertEqual(stressed['turnover_usd'], base['turnover_usd'])
        self.assertEqual(stressed['filled_orders'], 2)
        with self.assertRaises(ValueError):
            value_orders(candles[:1], orders, 0)

    def test_predeclared_decision_keeps_diagnostic_out_and_checks_all_folds(self):
        def result(profit, turnover, closes):
            metrics = {'profit_usd': profit, 'turnover_usd': turnover, 'marked_drawdown_ratio': 0.05,
                       'fees_usd': 0, 'adverse_price_cost_usd': 0, 'filled_orders': 2 * closes}
            return {'natural_closes': closes, 'fee_only': metrics, 'stressed': metrics.copy()}

        runs = [{'id': f'2025-Q{quarter}', 'purpose': 'validation', 'status': 'complete',
                 'results': {'Donchian72': result(2, 10, 5), 'DonchianBreakout': result(1, 11, 8),
                             'passive': result(0, 3, 0), 'cash': result(0, 0, 0)}} for quarter in range(1, 5)]
        diagnostic = {'id': '2024-diagnostic', 'purpose': 'diagnostic', 'status': 'failed'}
        self.assertEqual(decision([diagnostic, *runs])['decision'], 'PASS')
        self.assertEqual(decision(runs[:-1])['decision'], 'INCONCLUSIVE')
        runs[0]['results']['Donchian72']['stressed']['marked_drawdown_ratio'] = 0.06
        self.assertEqual(decision(runs)['decision'], 'REJECT')
        runs[0]['results']['Donchian72']['natural_closes'] = 4
        self.assertEqual(decision(runs)['decision'], 'INCONCLUSIVE')
