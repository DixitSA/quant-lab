"""Recall and verify research lessons without changing the ledger or registry."""

import argparse
import hashlib
import json
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MEMORY = Path('agents/memory')
EXPERIMENTS = Path('research/experiments')
TRIAL_FIELDS = ('dataset', 'window', 'strategy', 'execution')
LESSON_FIELDS = ('hypothesis_id', 'hypothesis', 'context', 'outcome', 'untested', 'next_change', 'acceptance')
RECALL_LIMIT = 5


def load_object(path):
    value = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(value, dict):
        raise ValueError(f'{path} must contain a JSON object')
    return value


def required_text(record, field):
    value = record.get(field)
    if not isinstance(value, str) or not value.strip() or len(value) > 600:
        raise ValueError(f'{field} must be text between 1 and 600 characters')
    return ' '.join(value.split())


def trial_inputs(record):
    trial = record.get('trial')
    if not isinstance(trial, dict) or set(trial) != set(TRIAL_FIELDS):
        raise ValueError(f'trial must contain {", ".join(TRIAL_FIELDS)}')
    return {field: required_text(trial, field).casefold() for field in TRIAL_FIELDS}


def evidence_digest(root, evidence_path):
    path = (root / evidence_path).resolve()
    if not path.is_relative_to(root / EXPERIMENTS) or path.suffix != '.json' or not path.is_file():
        raise ValueError('evidence must be a JSON record under research/experiments')
    data = path.read_bytes().replace(b'\r\n', b'\n')
    if not isinstance(json.loads(data), dict):
        raise ValueError(f'{path.name} must contain an experiment object')
    return hashlib.sha256(data).hexdigest()


def verify_evidence(root, evidence):
    if not isinstance(evidence, dict) or set(evidence) != {'path', 'sha256'}:
        raise ValueError('evidence must contain path and sha256')
    path, expected = evidence['path'], evidence['sha256']
    if not isinstance(path, str) or Path(path).is_absolute() or len(path) > 200:
        raise ValueError('evidence path must be repository-relative and at most 200 characters')
    if not isinstance(expected, str) or not re.fullmatch('[0-9a-f]{64}', expected):
        raise ValueError('evidence sha256 must contain 64 lowercase hexadecimal characters')
    if evidence_digest(root, path) != expected:
        raise ValueError(f'evidence hash mismatch for {path}')
    return expected


def lessons(root):
    # ponytail: scan the git-tracked lessons until the ledger needs an index.
    records = []
    for path in sorted((root / MEMORY).glob('*.json')):
        try:
            record = load_object(path)
            for field in LESSON_FIELDS:
                required_text(record, field)
            trial_inputs(record)
            verify_evidence(root, record.get('evidence'))
        except (ValueError, OSError) as error:
            raise ValueError(f'{path.name} has an invalid lesson. {error}') from error
        records.append((path.stem, record))
    if not records:
        raise ValueError(f'no lessons under {MEMORY.as_posix()}')
    return records


def recall(records, query):
    terms = query.casefold().split()
    count = 0
    for name, record in reversed(records):
        searchable = f'{name} {json.dumps(record, ensure_ascii=False)}'.casefold()
        if not all(term in searchable for term in terms):
            continue
        if count == RECALL_LIMIT:
            print('More lessons match. Narrow the query to see other entries.')
            break
        print(f'{name} ({required_text(record, "hypothesis_id")})')
        for field in LESSON_FIELDS[1:]:
            print(f'  {field.replace("_", " ").capitalize()} - {required_text(record, field)}')
        evidence = record['evidence']
        print(f'  Evidence - {evidence["path"]} (SHA-256 {evidence["sha256"]})')
        count += 1
    if not count:
        print('No matching lessons.')


def check_trial(root, records, proposal):
    required_text(proposal, 'hypothesis_id')
    required_text(proposal, 'reason')
    acceptance = required_text(proposal, 'acceptance')
    trial = trial_inputs(proposal)
    prior = [(name, trial_inputs(record)) for name, record in records]
    repeats = [name for name, inputs in prior if inputs == trial]
    evidence = proposal.get('new_evidence')
    if evidence is not None:
        digest = verify_evidence(root, evidence)
        if digest in {record['evidence']['sha256'] for _, record in records}:
            raise ValueError('new_evidence is already in the memory ledger')
    if repeats and evidence is None:
        raise ValueError(f'duplicate trial matches {repeats[0]}. Change a trial input or cite new evidence.')
    if repeats:
        print(f'Trial inputs match {repeats[0]}. New evidence hash verified.')
    else:
        closest, inputs = min(prior, key=lambda entry: sum(entry[1][field] != trial[field] for field in TRIAL_FIELDS))
        changed = ', '.join(field for field in TRIAL_FIELDS if inputs[field] != trial[field])
        print(f'Trial differs from {closest} in {changed}.')
    print(f'Predeclared acceptance - {acceptance}')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    lookup = commands.add_parser('recall', help='show up to five matching lessons')
    lookup.add_argument('query', nargs='?', default='')
    commands.add_parser('verify', help='validate lesson fields and evidence hashes')
    trial = commands.add_parser('check-trial', help='check a pre-registered trial proposal for repeated inputs')
    trial.add_argument('proposal', type=Path)
    args = parser.parse_args(argv)
    try:
        records = lessons(ROOT)
        if args.command == 'recall':
            recall(records, args.query)
        elif args.command == 'verify':
            print(f'{len(records)} research lesson(s) verified.')
        else:
            check_trial(ROOT, records, load_object(args.proposal))
    except (ValueError, OSError) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()
