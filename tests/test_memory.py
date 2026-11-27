import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts import memory


SMOKE = '2026-11-27-h001-smoke'


class MemoryTests(unittest.TestCase):
    def test_seed_recalls_failure_and_untested_decision(self):
        output = io.StringIO()
        with redirect_stdout(output):
            memory.main(['recall', f'{SMOKE} costs'])

        self.assertIn('$979.51', output.getvalue())
        self.assertIn('$1,000.00 cash', output.getvalue())
        self.assertIn('Untested', output.getvalue())
        self.assertIn('sealed holdout', output.getvalue())

    def test_trial_requires_materially_new_inputs_or_evidence(self):
        records = memory.lessons(memory.ROOT)
        smoke = dict(records)[SMOKE]
        proposal = {
            'hypothesis_id': 'Other label',
            'trial': dict(smoke['trial']),
            'reason': 'Check the fixed rule on a different archive.',
            'acceptance': 'Compare the signed benchmark-relative result under fixed costs.',
        }
        proposal['trial']['strategy'] = f' {proposal["trial"]["strategy"].upper()} '
        with self.assertRaisesRegex(ValueError, 'duplicate trial'):
            memory.check_trial(memory.ROOT, records, proposal)

        proposal['new_evidence'] = smoke['evidence']
        with self.assertRaisesRegex(ValueError, 'already in the memory ledger'):
            memory.check_trial(memory.ROOT, records, proposal)

        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / memory.EXPERIMENTS).mkdir(parents=True)
            relative = memory.EXPERIMENTS / 'independent-result.json'
            (root / relative).write_text(json.dumps({'observation': 'New evidence'}), encoding='utf-8')
            proposal['new_evidence'] = {
                'path': relative.as_posix(),
                'sha256': memory.evidence_digest(root, relative),
            }
            output = io.StringIO()
            with redirect_stdout(output):
                memory.check_trial(root, records, proposal)
            self.assertIn('New evidence hash verified', output.getvalue())

            (root / relative).write_text('{}', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'hash mismatch'):
                memory.check_trial(root, records, proposal)

        del proposal['new_evidence']
        proposal['trial']['dataset'] = 'a different archive manifest'
        with redirect_stdout(output):
            memory.check_trial(memory.ROOT, records, proposal)
        self.assertIn('in dataset', output.getvalue())
        self.assertIn('Predeclared acceptance', output.getvalue())


if __name__ == '__main__':
    unittest.main()
