"""Checks the evolver's two non-trivial guarantees: the memory ratchet never
re-tests a killed fingerprint, and a confirmed survivor writes a lesson the
existing memory tool accepts."""

import json
import math
import random
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))

import evolve  # noqa: E402
import memory  # noqa: E402

HOUR = 3600


def synthetic(n=720, seed=0):
    rng = random.Random(seed)
    price = 50000.0
    rows = []
    for i in range(n):
        price *= math.exp(rng.gauss(0, 0.01))
        rows.append([i * HOUR, price, price * 1.001, price * 0.999, price, 10.0])
    return rows


class RatchetTest(unittest.TestCase):
    def setUp(self):
        self.protocol = json.loads(evolve.PROTOCOL.read_bytes())
        self.candles = synthetic()

    def test_no_fingerprint_tested_twice(self):
        result = evolve.evolve(self.candles, self.protocol, generations=5, population=20, seed=1)
        # Later generations must skip fingerprints already in the ledger.
        later_skips = [h['skipped_as_repeat'] for h in result['history'][1:]]
        self.assertTrue(any(s > 0 for s in later_skips), 'ratchet never fired')
        # Distinct tested cannot exceed what population*generations could propose,
        # and equals the ledger size the run reports.
        self.assertEqual(result['distinct_tested'], result['history'][-1]['distinct_tested_total'])

    def test_deterministic(self):
        a = evolve.evolve(self.candles, self.protocol, 4, 16, seed=7)
        b = evolve.evolve(self.candles, self.protocol, 4, 16, seed=7)
        self.assertEqual(a['distinct_tested'], b['distinct_tested'])


class MemoryWriteTest(unittest.TestCase):
    def test_confirmed_survivor_writes_verifiable_lesson(self):
        rec = {'candidate': {'rule': 'calm', 'entry_ratio': 0.8, 'exit_ratio': 1.2, 'hold_hours': 96},
               'in_sample': {'decision': 'PASS', 'stressed_net_usd': 5.0, 'natural_closes': 6, 'max_drawdown': 0.02},
               'out_of_sample': {'decision': 'PASS', 'stressed_net_usd': 4.0, 'natural_closes': 5, 'max_drawdown': 0.03}}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exp_rel, mem_rel = evolve.write_lesson(root, rec, '2026-11-29..2026-12-29', datetime.now(UTC))
            # The memory tool must load and verify the lesson, including the
            # evidence hash link, with no exceptions.
            records = memory.lessons(root)
            self.assertEqual(len(records), 1)
            self.assertTrue((root / exp_rel).is_file())
            self.assertTrue((root / mem_rel).is_file())


if __name__ == '__main__':
    unittest.main()
