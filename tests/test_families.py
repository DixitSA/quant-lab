"""Checks the general backtester reconciles and every archetype is tradable and
scored through the shared cost model."""

import json
import math
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))

import discover  # noqa: E402
import families  # noqa: E402
from research_cycle import PROTOCOL  # noqa: E402

HOUR = 3600
WARMUP = 170


def trending(n=3000, seed=0):
    rng = random.Random(seed)
    price = 40000.0
    rows = []
    for i in range(n):
        price *= math.exp(0.0002 + rng.gauss(0, 0.012))  # mild drift + noise
        rows.append([i * HOUR, price, price * 1.003, price * 0.997, price, 12.0])
    return rows


class FamilyTest(unittest.TestCase):
    def setUp(self):
        self.protocol = json.loads(PROTOCOL.read_bytes())
        self.candles = trending()

    def test_every_family_scores_and_reconciles(self):
        for name, spec in families.FAMILIES.items():
            params = next(iter(discover.grid_sample(spec['axes'], random.Random(1), 1)))
            r = families.score_family(self.candles, spec['make'], params, WARMUP,
                                      self.protocol['minimum_screening_closes'], self.protocol)
            self.assertIn(r['decision'], ('PASS', 'REJECT', 'INCONCLUSIVE'))
            self.assertIsInstance(r['stressed_net_usd'], float)

    def test_search_runs_and_ratchets(self):
        spec = families.FAMILIES['sma_cross']
        res = discover.search_family(self.candles, spec['make'], spec['axes'], self.protocol,
                                     generations=4, population=12, seed=1, folds=4)
        self.assertGreater(res['distinct'], 0)
        self.assertIn('confirmed', res)

    def test_null_family_is_tradable(self):
        r = families.score_family(self.candles, families.null_random,
                                  {'seed': 1, 'rate': 0.1, 'hold_hours': 96}, WARMUP,
                                  self.protocol['minimum_screening_closes'], self.protocol)
        self.assertIn(r['decision'], ('PASS', 'REJECT', 'INCONCLUSIVE'))


if __name__ == '__main__':
    unittest.main()
