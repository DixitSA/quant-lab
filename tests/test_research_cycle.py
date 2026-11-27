import json
import sqlite3
import unittest
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts import research_cycle as cycle


H = cycle.HOUR
EPOCH = 1767225600
WARMUP = 170


def candles(start, end, price=100):
    return [[stamp, price, price, price, price, 1.0] for stamp in range(start, end, H)]


def mock_pass(*args):
    result = {'gross': {'profit_usd': 4}, 'stressed': {'profit_usd': 3}}
    return {'decision': 'PASS', 'results': {'strategy': result, 'passive': result},
            'checks': {'stressed_cash_margin': True, 'stressed_passive_margin': True}}


class ResearchCycleTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.protocol = json.loads(cycle.PROTOCOL.read_bytes())
        self.protocol.update(screening_hours=18, confirmation_hours=18, confirmation_subblock_hours=6)
        self.protocol['candidates'] = self.protocol['candidates'][:1]

    def drive(self, now, start=EPOCH - 180 * H, rows=None):
        rows = candles(start, now) if rows is None else rows
        return cycle.step(self.directory, self.protocol, rows, now, cycle.digest(cycle.json_bytes(rows)))

    def at_end(self, status):
        return int(datetime.fromisoformat(status['next_eligible_at_utc']).timestamp())

    def handoff(self, name, doc, receipt=True):
        library = name == 'next-library.json'
        event = f"library-{doc['sequence']}" if library else f"evidence-{doc['evidence_sha256']}"
        stage = 'judge_proposal' if library else 'judge_evidence'
        doc = doc | {'review_reference': f'review-events/{event}.json'}
        if receipt:
            saved = {'event': event, 'stage': stage, 'handoff': doc,
                     'review': {'decision': 'approve' if library else doc['decision'], 'reason': 'Synthetic fixture.'},
                     'calls': [{'stage': stage, 'model': 'gpt-6-astra'}]}
            cycle.atomic_write(self.directory / doc['review_reference'], cycle.json_bytes(saved))
        cycle.atomic_write(self.directory / name, cycle.json_bytes(doc))

    def count(self, table):
        with closing(sqlite3.connect(self.directory / 'cycle.sqlite3')) as db:
            return db.execute(f'SELECT count(*) FROM {table}').fetchone()[0]

    def test_simulated_fill_clock_costs_and_forced_exits(self):
        rows = candles(EPOCH - WARMUP * H, EPOCH + 24 * H)
        candidate = self.protocol['candidates'][0] | {'hold_hours': 12}
        observed_decisions = []

        def enter(_, returns, closes, decision_index):
            observed_decisions.append(decision_index)
            return True, False

        with patch.object(cycle, 'signal', side_effect=enter):
            trips = cycle.simulate_orders(rows, candidate, WARMUP)
        self.assertEqual(trips, [[EPOCH + 6 * H, 100, EPOCH + 18 * H, 100, 'time']])
        self.assertEqual(observed_decisions[0], WARMUP + 5)
        gross = cycle.account(rows, trips, WARMUP, 0, 0)
        stress = cycle.account(rows, trips, WARMUP, cycle.FEE, cycle.STRESS)
        self.assertEqual(gross['profit_usd'], 0)
        self.assertAlmostEqual(stress['profit_usd'], -1.8)
        self.assertGreater(stress['max_marked_drawdown_fraction'], 0)
        self.assertNotEqual(stress['hourly_equity_sha256'], gross['hourly_equity_sha256'])

    def test_missing_hours_are_inconclusive_and_next_library_uses_future_data(self):
        initial = self.drive(EPOCH)
        end = self.at_end(initial)
        status = self.drive(end, start=EPOCH + 4 * H)
        self.assertEqual(status['phase'], 'replenishment_required')
        self.assertEqual(status['latest_decision'], 'INCONCLUSIVE')
        self.assertEqual(status['gap_events'], 1)
        self.assertEqual(status['cohorts_failed'], 1)
        self.drive(end, start=EPOCH + 4 * H)
        self.assertEqual(self.count('evidence'), 1)
        self.assertEqual(self.count('gaps'), 1)
        original = self.protocol['candidates'][0]
        library = {'schema_version': 1, 'sequence': 2, 'reviewer': 'Astra', 'review_reference': 'fixture',
                   'candidates': [original | {'id': 'new-label'}]}
        self.handoff('next-library.json', library)
        rejected = self.drive(end, start=EPOCH + 4 * H)
        self.assertEqual(rejected['phase'], 'replenishment_required')
        self.assertIn('fingerprint', rejected['handoff_error'])
        library['candidates'][0]['entry_ratio'] = 0.5
        self.handoff('next-library.json', library, receipt=False)
        unverified = self.drive(end + H, start=EPOCH + 4 * H)
        self.assertEqual(unverified['phase'], 'replenishment_required')
        self.assertEqual(unverified['updated_at_utc'], cycle.utc_iso(end + H))
        self.assertIn('receipt', unverified['handoff_error'])
        self.handoff('next-library.json', library)
        fresh = self.drive(end + H, start=EPOCH + 4 * H)
        self.assertEqual(fresh['phase'], 'screening')
        self.assertEqual(fresh['cohorts_started'], 2)
        self.assertEqual(self.at_end(fresh), end + 20 * H)
        self.assertEqual(self.count('seen_rules'), 2)

    def test_confirmation_is_fresh_and_matched_review_rejection_advances(self):
        self.protocol['candidates'].append(self.protocol['candidates'][0] | {'id': 'second', 'entry_ratio': 0.5})
        initial = self.drive(EPOCH)
        screen_end = self.at_end(initial)
        with patch.object(cycle, 'score', side_effect=mock_pass) as score:
            confirmation = self.drive(screen_end)
            self.assertEqual(confirmation['phase'], 'confirmation')
            self.assertEqual(self.at_end(confirmation), screen_end + 19 * H)
            self.drive(self.at_end(confirmation) - H)
            self.assertEqual(score.call_count, 1)
            review = self.drive(self.at_end(confirmation))
            self.assertEqual(score.call_count, 5)
        sha = review['pending_evidence_sha256']
        evidence = (self.directory / 'evidence' / f'{sha}.json').read_bytes()
        self.assertEqual(cycle.digest(evidence), sha)
        report = json.loads(evidence)
        self.assertEqual(report['start_utc'], cycle.utc_iso(screen_end + H))
        self.assertEqual(len(report['subblocks']), 3)
        self.assertIsNotNone(report['screening_evidence_sha256'])
        reply = {'schema_version': 1, 'reviewer': 'Astra', 'review_reference': 'fixture', 'decision': 'reject',
                 'evidence_sha256': '0' * 64}
        self.handoff('review.json', reply)
        stalled = self.drive(self.at_end(confirmation))
        self.assertEqual(stalled['phase'], 'review_required')
        reply['evidence_sha256'] = sha
        self.handoff('review.json', reply)
        advanced = self.drive(self.at_end(confirmation))
        self.assertEqual(advanced['phase'], 'screening')
        self.assertEqual(advanced['candidate'], 'second')
        self.assertEqual(advanced['latest_decision'], 'REVIEW_REJECTED')
        self.assertEqual(self.count('reviews'), 1)

    def test_first_observation_remains_frozen_after_exchange_revision(self):
        initial = self.drive(EPOCH)
        end = self.at_end(initial)
        rows = candles(EPOCH - 180 * H, end)
        rows[179][1:5] = [110] * 4
        status = self.drive(end, rows=rows)
        self.assertEqual(status['source_revisions'], 1)
        self.assertEqual(status['latest_decision'], 'INCONCLUSIVE')
        with closing(sqlite3.connect(self.directory / 'cycle.sqlite3')) as db:
            self.assertEqual(db.execute('SELECT close FROM candles WHERE ts=?', (EPOCH - H,)).fetchone()[0], 100)

    def test_internal_gap_keeps_healthy_rows_and_default_parser_remains_strict(self):
        opened = self.drive(EPOCH)
        end = self.at_end(opened)
        missing = EPOCH + 4 * H
        timestamps = [stamp for stamp in range(EPOCH, end + H, H) if stamp != missing]
        raw = cycle.json_bytes({'error': [], 'result': {
            'XXBTZUSD': [[stamp, '100', '100', '100', '100', '100', '1', 1] for stamp in timestamps], 'last': end,
        }})
        observed = datetime.fromtimestamp(end, UTC)
        with self.assertRaises(ValueError):
            cycle.normalize(raw, observed)
        clean = [[ts // 1000, *values] for ts, *values in cycle.normalize(raw, observed, allow_gaps=True)]
        status = self.drive(end, rows=clean)
        self.assertEqual(status['latest_decision'], 'INCONCLUSIVE')
        self.assertEqual(status['gap_events'], 1)
        self.assertEqual(status['latest_closed_open_utc'], cycle.utc_iso(end - H))
        self.assertEqual(status['observed_candles'], 180 + (end - EPOCH) // H - 1)

    def test_independent_approval_monitors_then_resumes_search_on_failure(self):
        self.protocol['candidates'].append(self.protocol['candidates'][0] | {'id': 'second', 'entry_ratio': 0.5})
        initial = self.drive(EPOCH)
        with patch.object(cycle, 'score', side_effect=mock_pass) as score:
            screen = self.drive(self.at_end(initial))
            end = self.at_end(screen)
            pending = self.drive(end)
            reply = {'schema_version': 1, 'reviewer': 'Astra', 'review_reference': 'fixture', 'decision': 'approve',
                     'evidence_sha256': pending['pending_evidence_sha256']}
            self.handoff('review.json', reply)
            approved = self.drive(end + H)
            later = self.drive(end + 5 * H)
            passed = self.drive(self.at_end(approved))
        self.assertEqual(score.call_count, 9)
        self.assertEqual(approved['phase'], 'monitoring')
        self.assertTrue(approved['paper_qualified'])
        self.assertGreater(later['stage_hours_observed'], approved['stage_hours_observed'])
        self.assertEqual(passed['monitoring_passes'], 1)
        self.assertGreater(self.at_end(passed), self.at_end(approved))
        end = self.at_end(passed)
        rows = candles(EPOCH - 180 * H, end)
        missing = int(datetime.fromisoformat(passed['stage_start_utc']).timestamp())
        resumed = self.drive(end, rows=[row for row in rows if row[0] != missing])
        self.assertEqual(resumed['phase'], 'screening')
        self.assertEqual(resumed['candidate'], 'second')
        self.assertFalse(resumed['paper_qualified'])
        self.assertEqual(resumed['latest_decision'], 'INCONCLUSIVE')
        self.assertEqual(resumed['monitoring_blocks_completed'], 2)
        self.assertEqual(self.count('evidence'), 4)

    def reports(self):
        return {row['stage']: (path, row) for path in (self.directory / 'evidence').glob('*.json')
                if (row := json.loads(path.read_bytes()))}

    def test_late_revision_of_screen_warmup_invalidates_before_confirmation(self):
        initial = self.drive(EPOCH)
        end = self.at_end(initial)
        with patch.object(cycle, 'score', side_effect=mock_pass) as score:
            screen = self.drive(end)
            self.assertEqual(screen['phase'], 'confirmation')
            original, report = self.reports()['screening']
            rows = candles(EPOCH - 180 * H, end + H)
            rows[80][1:5] = [120] * 4
            retired = self.drive(end + H, rows=rows)
        self.assertEqual(score.call_count, 1)
        self.assertEqual(retired['phase'], 'replenishment_required')
        self.assertEqual(retired['invalidated_cohorts'], 1)
        self.assertEqual(json.loads(original.read_bytes()), report)
        self.assertEqual(self.reports()['invalidation'][1]['invalidated'][0]['evidence_sha256'], original.stem)

    def test_late_revision_of_pending_confirmation_preempts_valid_verdict(self):
        initial = self.drive(EPOCH)
        screen_end = self.at_end(initial)
        with patch.object(cycle, 'score', side_effect=mock_pass) as score:
            confirmation = self.drive(screen_end)
            end = self.at_end(confirmation)
            pending = self.drive(end)
            sha = pending['pending_evidence_sha256']
            self.handoff('review.json', {'schema_version': 1, 'reviewer': 'Astra', 'review_reference': 'fixture',
                                         'decision': 'approve', 'evidence_sha256': sha})
            rows = candles(EPOCH - 180 * H, end + H)
            rows[-5][1:5] = [120] * 4
            retired = self.drive(end + H, rows=rows)
        self.assertEqual(score.call_count, 5)
        self.assertEqual(retired['phase'], 'replenishment_required')
        self.assertEqual(retired['invalidated_cohorts'], 1)
        event = self.reports()['invalidation'][1]
        self.assertEqual(event['invalidated'][0]['evidence_sha256'], sha)
        self.assertEqual(self.count('reviews'), 0)
