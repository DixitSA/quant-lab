"""Collect closed public candles and advance one frozen BTC/USD shadow research stage."""

import argparse
import json
import math
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import Request, urlopen

if __package__:
    from .market_data import HOUR, MAX_BYTES, ROOT, URL, digest, json_bytes, normalize, utc_iso
else:
    from market_data import HOUR, MAX_BYTES, ROOT, URL, digest, json_bytes, normalize, utc_iso


PROTOCOL = ROOT / 'research/hypotheses/continuous-spot.json'
WALLET = 1000
STAKE = 100
FEE = 0.008
STRESS = 0.001
ID = re.compile(r'[a-z][a-z0-9-]{2,63}\Z')
CANDIDATE_KEYS = {'id', 'rule', 'entry_ratio', 'exit_ratio', 'hold_hours', 'rationale'}


def bounded_text(value, limit):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= limit


def fingerprint(candidate):
    return tuple(candidate[key] for key in ('rule', 'entry_ratio', 'exit_ratio', 'hold_hours'))


def validate_library(document, sequence, seen):
    keys = {'schema_version', 'sequence', 'reviewer', 'review_reference', 'candidates'}
    if (not isinstance(document, dict) or set(document) != keys or type(document['schema_version']) is not int
            or document['schema_version'] != 1 or type(document['sequence']) is not int
            or document['sequence'] != sequence or document['reviewer'] != 'Astra'
            or not bounded_text(document['review_reference'], 250)):
        raise ValueError('Expected the next independently reviewed library')
    candidates = document['candidates']
    if not isinstance(candidates, list) or not 1 <= len(candidates) <= 3:
        raise ValueError('Library must contain one to three candidates')
    ids = {candidate['id'] for candidate in seen}
    prior = {fingerprint(candidate) for candidate in seen}
    for candidate in candidates:
        if not isinstance(candidate, dict) or set(candidate) != CANDIDATE_KEYS:
            raise ValueError('Unexpected declarative candidate fields')
        name = candidate['id']
        rule, entry, exit_, hold = fingerprint(candidate)
        if (not isinstance(name, str) or not ID.fullmatch(name) or name in ids
                or rule not in ('calm', 'compression', 'cooling')
                or any(type(ratio) not in (float, int) or not 0.1 <= ratio <= 4.0 for ratio in (entry, exit_))
                or (exit_ >= entry if rule == 'cooling' else entry >= exit_)
                or type(hold) is not int or not 12 <= hold <= 168
                or not bounded_text(candidate['rationale'], 600)):
            raise ValueError('Invalid or repeated candidate declaration')
        if fingerprint(candidate) in prior:
            raise ValueError('This rule fingerprint was already preregistered')
        ids.add(name)
        prior.add(fingerprint(candidate))
    return candidates


def signal(candidate, returns, closes, decision_index):
    def ratio(index):
        slow = sum(returns[index - 167:index + 1])
        return math.sqrt(sum(returns[index - 23:index + 1]) * 7 / slow) if slow > 0 else None

    current = ratio(decision_index)
    if current is None:
        return False, False
    entry = candidate['entry_ratio']
    exit_ = candidate['exit_ratio']
    rule = candidate['rule']
    if rule == 'calm':
        return current <= entry, current >= exit_
    if rule == 'compression':
        rising = closes[decision_index] > closes[decision_index - 72]
        return current <= entry and rising, current >= exit_ or not rising
    rising = closes[decision_index] > closes[decision_index - 12]
    previous = ratio(decision_index - 1)
    return current >= entry and previous is not None and current < previous and rising, current <= exit_ or not rising


def simulate_orders(candles, candidate, warmup):
    """The fill candle's open is used for pricing. Its OHLC does not drive the order."""
    closes = [row[4] for row in candles]
    returns = [0.0] + [math.log(current / prior) ** 2 for prior, current in zip(closes, closes[1:])]
    trades = []
    position = None
    for i in range(warmup + 1, len(candles)):
        stamp, opened, *_ = candles[i]
        final = i == len(candles) - 1
        enter, leave = signal(candidate, returns, closes, i - 1) if stamp % (6 * HOUR) == 0 else (False, False)
        if position is not None:
            buy_stamp, buy_price = position
            held = (stamp - buy_stamp) // HOUR
            if final or held >= candidate['hold_hours'] or leave:
                trades.append([buy_stamp, buy_price, stamp, opened, 'forced' if final else 'time' if held >= candidate['hold_hours'] else 'regime'])
                position = None
        elif not final and enter:
            position = stamp, opened
    return trades


def account(candles, trades, warmup, fee, stress):
    orders = {}
    turnover = fees = 0.0
    wins, losses = [], []
    for entry_stamp, entry_price, exit_stamp, exit_price, _ in trades:
        quantity = STAKE / entry_price
        buy = STAKE * (1 + stress)
        sell = quantity * exit_price * (1 - stress)
        orders[entry_stamp] = -buy * (1 + fee), quantity
        orders[exit_stamp] = sell * (1 - fee), -quantity
        turnover += STAKE + quantity * exit_price
        fees += (buy + sell) * fee
        pnl = orders[entry_stamp][0] + orders[exit_stamp][0]
        if pnl > 0:
            wins.append(pnl)
        elif pnl < 0:
            losses.append(pnl)

    peak = cash = float(WALLET)
    marked_drawdown = inventory = 0.0
    exposed = fills = 0
    equity = []
    for stamp, _, _, _, close, _ in candles[warmup:]:
        if stamp in orders:
            usd, btc = orders[stamp]
            cash += usd
            inventory += btc
            fills += 1
        marked = cash + inventory * close * (1 - stress) * (1 - fee)
        peak = max(peak, marked)
        marked_drawdown = max(marked_drawdown, 1 - marked / peak)
        exposed += inventory > 0
        equity.append([stamp, marked])
    if inventory != 0 or fills != 2 * len(trades):
        raise ValueError('Shadow orders did not reconcile to final cash')
    return {'profit_usd': cash - WALLET, 'return_fraction': (cash - WALLET) / WALLET,
            'max_marked_drawdown_fraction': marked_drawdown, 'hourly_equity_sha256': digest(json_bytes(equity)),
            'fills': fills, 'trades': len(trades), 'wins': len(wins), 'losses': len(losses),
            'turnover_usd': turnover, 'fees_usd': fees, 'adverse_price_cost_usd': turnover * stress,
            'win_rate': len(wins) / len(trades) if trades else None,
            'profit_factor': sum(wins) / -sum(losses) if losses else None,
            'exposed_hourly_closes': exposed}


def score(candles, candidate, warmup, minimum_closes, protocol):
    strategy = simulate_orders(candles, candidate, warmup)
    first, last = candles[warmup + 1], candles[-1]
    passive = [[first[0], first[1], last[0], last[1], 'forced']]
    results = {}
    for name, trades in (('strategy', strategy), ('passive', passive), ('cash', [])):
        results[name] = {model: account(candles, trades, warmup, fee, stress) for model, fee, stress in (
            ('gross', 0, 0), ('fee_only', FEE, 0), ('stressed', FEE, STRESS),
        )}
        results[name]['natural_closes'] = sum(trade[-1] != 'forced' for trade in trades)
        results[name]['shadow_orders'] = trades
    risk = 'max_marked_drawdown_fraction'
    stress = results['strategy']['stressed']
    passive_stress = results['passive']['stressed']
    hurdle = protocol['minimum_stressed_excess_usd']
    checks = {'enough_natural_closes': results['strategy']['natural_closes'] >= minimum_closes,
              'positive_gross': results['strategy']['gross']['profit_usd'] > 0,
              'stressed_cash_margin': stress['profit_usd'] >= hurdle,
              'stressed_passive_margin': stress['profit_usd'] - passive_stress['profit_usd'] >= hurdle,
              'stressed_drawdown': stress[risk] <= min(protocol['maximum_stressed_drawdown'], passive_stress[risk])}
    disposition = 'INCONCLUSIVE' if not checks['enough_natural_closes'] else 'PASS' if all(checks.values()) else 'REJECT'
    return {'decision': disposition, 'results': results, 'checks': checks}


SCHEMA = '''
CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY CHECK (id=1), payload BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS captures (sha TEXT PRIMARY KEY, fetched_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS candles (
    ts INTEGER PRIMARY KEY, open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL,
    close REAL NOT NULL, volume REAL NOT NULL, capture_sha TEXT NOT NULL REFERENCES captures(sha)
);
CREATE TABLE IF NOT EXISTS revisions (ts INTEGER NOT NULL, sha TEXT NOT NULL, capture_sha TEXT NOT NULL,
    PRIMARY KEY (ts, sha));
CREATE TABLE IF NOT EXISTS gaps (start INTEGER PRIMARY KEY, end INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS libraries (sequence INTEGER PRIMARY KEY, payload BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS seen_rules (
    id TEXT PRIMARY KEY, rule TEXT NOT NULL, entry_ratio REAL NOT NULL, exit_ratio REAL NOT NULL,
    hold_hours INTEGER NOT NULL, library_sequence INTEGER NOT NULL,
    UNIQUE (rule, entry_ratio, exit_ratio, hold_hours)
);
CREATE TABLE IF NOT EXISTS evidence (sha TEXT PRIMARY KEY, cohort INTEGER NOT NULL, stage TEXT NOT NULL,
    start INTEGER NOT NULL, payload BLOB NOT NULL, UNIQUE (cohort, stage, start));
CREATE TABLE IF NOT EXISTS reviews (evidence_sha TEXT PRIMARY KEY REFERENCES evidence(sha), payload BLOB NOT NULL);
'''


def database(directory):
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    connection = sqlite3.connect(directory / 'cycle.sqlite3', timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute('PRAGMA journal_mode=WAL')
    connection.execute('PRAGMA foreign_keys=ON')
    connection.executescript(SCHEMA)
    return connection


def time_floor(stamp):
    return stamp // HOUR * HOUR


def fetch():
    request = Request(URL, headers={'Cache-Control': 'no-cache', 'User-Agent': 'quant-lab-research/1'})
    with urlopen(request, timeout=30) as response:
        raw = response.read(MAX_BYTES + 1)
        fetched_at = datetime.now(UTC)
    if len(raw) > MAX_BYTES:
        raise ValueError('Unexpected public Kraken payload size')
    rows = [[timestamp // 1000, *values] for timestamp, *values in normalize(raw, fetched_at, allow_gaps=True)]
    return rows, int(fetched_at.timestamp()), digest(raw)


def ingest(db, rows, observed_at, capture_sha):
    end = time_floor(observed_at)
    if not rows or rows[-1][0] != end - HOUR:
        raise ValueError('Observation must end at the most recent closed hour')
    if any(row[0] % HOUR for row in rows) or any(left[0] >= right[0] for left, right in zip(rows, rows[1:])):
        raise ValueError('Observation must contain unique increasing hourly opens')
    db.execute('INSERT OR IGNORE INTO captures VALUES (?, ?)', (capture_sha, observed_at))
    latest, = db.execute('SELECT max(ts) FROM candles').fetchone()
    first = rows[0][0]
    if latest is not None and first > latest + HOUR:
        db.execute('INSERT OR IGNORE INTO gaps VALUES (?, ?)', (latest + HOUR, first))
    db.executemany('INSERT OR IGNORE INTO gaps VALUES (?, ?)', (
        (left[0] + HOUR, right[0]) for left, right in zip(rows, rows[1:]) if right[0] > left[0] + HOUR
    ))
    before = {row['ts']: list(row) for row in db.execute(
        'SELECT ts, open, high, low, close, volume FROM candles WHERE ts >= ? AND ts < ?', (first, end)
    )}
    for row in rows:
        stamp = row[0]
        if stamp not in before:
            db.execute('INSERT INTO candles VALUES (?, ?, ?, ?, ?, ?, ?)', (*row, capture_sha))
        elif before[stamp] != row:
            db.execute('INSERT OR IGNORE INTO revisions VALUES (?, ?, ?)', (stamp, digest(json_bytes(row)), capture_sha))


def new_stage(state, phase, now, protocol):
    state['phase'] = phase
    state['start'] = time_floor(now) + HOUR
    length = protocol['screening_hours' if phase == 'screening' else 'confirmation_hours']
    state['end'] = state['start'] + length * HOUR


def register(db, state, library, now, protocol):
    seen = list(db.execute('SELECT * FROM seen_rules'))
    sequence = state['library_sequence'] + 1
    candidates = validate_library(library, sequence, seen)
    db.execute('INSERT INTO libraries VALUES (?, ?)', (sequence, json_bytes(library)))
    db.executemany('INSERT INTO seen_rules VALUES (?, ?, ?, ?, ?, ?)', (
        (candidate['id'], *fingerprint(candidate), sequence) for candidate in candidates
    ))
    state.update(library_sequence=sequence, candidates=candidates, index=0)
    state['cohorts_started'] += 1
    new_stage(state, 'screening', now, protocol)


def next_candidate(state, now, protocol):
    state.update(screening_sha=None, pending_sha=None, qualified_sha=None, start=None, end=None)
    state['cohorts_failed'] += 1
    state['index'] += 1
    if state['index'] < len(state['candidates']):
        state['cohorts_started'] += 1
        new_stage(state, 'screening', now, protocol)
    else:
        state['phase'] = 'replenishment_required'


def read_handoff(directory, name, maximum=16_384):
    path = directory / name
    if not path.is_file():
        return None
    try:
        with path.open('rb') as payload:
            raw = payload.read(maximum + 1)
        if len(raw) > maximum:
            raise ValueError('Independent handoff exceeded its size limit')
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError('Independent handoff must be a JSON object')
        return value
    except (OSError, ValueError) as error:
        raise ValueError(f'Invalid {name}: {error}') from error


def verify_receipt(directory, handoff, event, stage, decision):
    relative = f'review-events/{event}.json'
    if handoff.get('review_reference') != relative:
        raise ValueError('Independent handoff must reference its exact durable review event')
    receipt = read_handoff(directory, relative, 512_000)
    if (receipt is None or receipt.get('event') != event or receipt.get('stage') != stage
            or json_bytes(receipt.get('handoff')) != json_bytes(handoff)):
        raise ValueError('Independent review receipt is missing or does not match the handoff')
    review = receipt.get('review')
    calls = receipt.get('calls')
    if (not isinstance(review, dict) or review.get('decision') != decision or not bounded_text(review.get('reason'), 1500)
            or not isinstance(calls, list) or not calls or not isinstance(calls[-1], dict)
            or calls[-1].get('stage') != stage or calls[-1].get('model') != 'gpt-6-astra'):
        raise ValueError('Expected the exact result of an independent Astra call')


def receive(db, directory, state, now, protocol):
    if state['phase'] == 'replenishment_required':
        doc = read_handoff(directory, 'next-library.json')
        if isinstance(doc, dict) and type(doc.get('sequence')) is int and doc['sequence'] <= state['library_sequence']:
            return
        if doc is not None:
            sequence = state['library_sequence'] + 1
            verify_receipt(directory, doc, f'library-{sequence}', 'judge_proposal', 'approve')
            register(db, state, doc, now, protocol)
    elif state['phase'] == 'review_required':
        doc = read_handoff(directory, 'review.json')
        check = {'schema_version', 'reviewer', 'review_reference', 'evidence_sha256', 'decision'}
        if isinstance(doc, dict) and doc.get('evidence_sha256') != state['pending_sha']:
            return  # Previous, delayed or mismatched reply cannot act on this cohort.
        if doc is None:
            return
        if (not isinstance(doc, dict) or set(doc) != check or type(doc['schema_version']) is not int
                or doc['schema_version'] != 1 or doc['reviewer'] != 'Astra'
                or doc['decision'] not in ('approve', 'reject') or not bounded_text(doc['review_reference'], 250)):
            raise ValueError('Invalid independent research verdict')
        verify_receipt(directory, doc, f"evidence-{state['pending_sha']}", 'judge_evidence', doc['decision'])
        db.execute('INSERT INTO reviews VALUES (?, ?)', (state['pending_sha'], json_bytes(doc)))
        state['latest_decision'] = 'REVIEW_APPROVED' if doc['decision'] == 'approve' else 'REVIEW_REJECTED'
        if doc['decision'] == 'reject':
            next_candidate(state, now, protocol)
        else:
            state.update(qualified_sha=state['pending_sha'], pending_sha=None)
            new_stage(state, 'monitoring', now, protocol)


def invalidate_revised_dependency(db, state, now, protocol):
    if state['phase'] not in ('confirmation', 'review_required', 'monitoring'):
        return
    cohort = state['cohorts_started']
    affected = []
    for sha, payload in db.execute('SELECT sha, payload FROM evidence WHERE cohort=? ORDER BY start', (cohort,)):
        report = json.loads(payload)
        if report['decision'] != 'PASS':
            continue
        start, end = (int(datetime.fromisoformat(report[key]).timestamp())
                      for key in ('first_frozen_open_utc', 'end_exclusive_utc'))
        revisions = [dict(row) for row in db.execute(
            'SELECT ts, sha, capture_sha FROM revisions WHERE ts >= ? AND ts < ? ORDER BY ts, sha', (start, end)
        )]
        if revisions:
            affected.append({'stage': report['stage'], 'evidence_sha256': sha, 'revisions': revisions})
    if not affected:
        return
    report = {'schema_version': 1, 'cohort': cohort, 'stage': 'invalidation', 'decision': 'INCONCLUSIVE',
              'library_sequence': state['library_sequence'], 'candidate': state['candidates'][state['index']],
              'study_sha256': state['study_sha256'], 'recorded_at_utc': utc_iso(now), 'checks': {}, 'results': {},
              'invalidated': affected, 'reason': 'Closed Kraken source revision affected a prior passing block or its warm-up.'}
    payload = json_bytes(report)
    db.execute('INSERT INTO evidence VALUES (?, ?, ?, ?, ?)', (digest(payload), cohort, 'invalidation', now, payload))
    state.update(latest_decision='INCONCLUSIVE', latest_gross_usd=None, latest_stressed_net_usd=None)
    state['invalidated_cohorts'] += 1
    next_candidate(state, now, protocol)


def record_block(db, state, now, protocol):
    stage, start, end = (state[key] for key in ('phase', 'start', 'end'))
    warmup = protocol['warmup_candles']
    first = start - warmup * HOUR
    rows = list(db.execute('SELECT * FROM candles WHERE ts >= ? AND ts < ? ORDER BY ts', (first, end)))
    candles = [list(row)[:6] for row in rows]
    missing = sorted(set(range(first, end, HOUR)) - {row[0] for row in candles})
    revisions, = db.execute('SELECT count(*) FROM revisions WHERE ts >= ? AND ts < ?', (first, end)).fetchone()
    candidate = state['candidates'][state['index']]
    raw = {'schema_version': 1, 'cohort': state['cohorts_started'], 'stage': stage, 'candidate': candidate,
           'library_sequence': state['library_sequence'], 'study_sha256': state['study_sha256'],
           'screening_evidence_sha256': state['screening_sha'], 'start_utc': utc_iso(start),
           'qualification_evidence_sha256': state['qualified_sha'],
           'end_exclusive_utc': utc_iso(end), 'scored_at_utc': utc_iso(now), 'source_url': URL,
           'warmup_candles': warmup, 'observed_candles': len(candles),
           'observations_sha256': digest(json_bytes(candles)), 'first_frozen_open_utc': utc_iso(first),
           'capture_sha256': sorted({row['capture_sha'] for row in rows}), 'revisions': revisions,
           'modeled_fee_each_side': FEE, 'modeled_adverse_price_each_side': STRESS,
           'missing_hour_opens_utc': [utc_iso(stamp) for stamp in missing]}
    if missing or revisions or any(row[5] <= 0 for row in candles):
        raw.update(decision='INCONCLUSIVE', reason='Missing, revised or zero-volume source candles', results={}, checks={})
    else:
        minimum = protocol['minimum_screening_closes' if stage == 'screening' else 'minimum_confirmation_closes']
        raw.update(score(candles, candidate, warmup, minimum, protocol))
        if stage != 'screening':
            width = protocol['confirmation_subblock_hours']
            subblocks = []
            for begin in range(0, 3 * width, width):
                sub = score(candles[begin:begin + warmup + width], candidate, warmup, 0, protocol)
                subblocks.append({'start_utc': utc_iso(start + begin * HOUR),
                                  'end_exclusive_utc': utc_iso(start + (begin + width) * HOUR),
                                  'strategy_stressed': sub['results']['strategy']['stressed'],
                                  'passive_stressed': sub['results']['passive']['stressed'],
                                  'cleared_margin': all(sub['checks'][key] for key in ('stressed_cash_margin', 'stressed_passive_margin'))})
            cleared = sum(block['cleared_margin'] for block in subblocks) >= 2
            raw['checks']['two_of_three_confirmation_subblocks'] = cleared
            raw['subblocks'] = subblocks
            if raw['decision'] == 'PASS' and not cleared:
                raw['decision'] = 'REJECT'
    content = json_bytes(raw)
    sha = digest(content)
    db.execute('INSERT INTO evidence VALUES (?, ?, ?, ?, ?)', (sha, raw['cohort'], stage, start, content))
    latest = raw['results'].get('strategy')
    state.update(latest_decision=raw['decision'], latest_gross_usd=latest['gross']['profit_usd'] if latest else None,
                 latest_stressed_net_usd=latest['stressed']['profit_usd'] if latest else None)
    if stage == 'monitoring':
        state['monitoring_blocks_completed'] += 1
    if raw['decision'] != 'PASS':
        next_candidate(state, now, protocol)
    elif stage == 'screening':
        state['screening_passes'] += 1
        state['screening_sha'] = sha
        new_stage(state, 'confirmation', now, protocol)
    elif stage == 'confirmation':
        state['confirmation_passes'] += 1
        state.update(phase='review_required', pending_sha=sha, start=None, end=None)
    else:
        state['monitoring_passes'] += 1
        new_stage(state, 'monitoring', now, protocol)


def atomic_write(path, payload):
    path.parent.mkdir(exist_ok=True, mode=0o700)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        temporary.write(payload)
    pending = Path(temporary.name)
    try:
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def publish(db, directory):
    with db:
        db.execute('BEGIN IMMEDIATE')
        state = json.loads(db.execute('SELECT payload FROM state').fetchone()[0])
        for sha, payload in db.execute('SELECT sha, payload FROM evidence'):
            target = directory / 'evidence' / f'{sha}.json'
            if not target.exists() or digest(target.read_bytes()) != sha:
                atomic_write(target, payload)
        phase = state['phase']
        next_steps = {'screening': 'Collect through the fixed screening end.',
                      'confirmation': 'Collect wholly new data through the fixed confirmation end.',
                      'review_required': 'Await independent review of the pending evidence digest.',
                      'replenishment_required': 'Continue collecting. Accept the next independently reviewed bounded library.',
                      'monitoring': 'Paper-qualified shadow monitoring continues through the fixed 84-day block.'}
        observations, latest = db.execute('SELECT count(*), max(ts) FROM candles').fetchone()
        gaps, = db.execute('SELECT count(*) FROM gaps').fetchone()
        revisions, = db.execute('SELECT count(*) FROM revisions').fetchone()
        candidate = state['candidates'][state['index']]['id'] if phase != 'replenishment_required' else None
        fields = {key: state[key] for key in ('library_sequence', 'cohorts_started', 'cohorts_failed',
                                              'screening_passes', 'confirmation_passes', 'latest_decision',
                                              'monitoring_blocks_completed', 'monitoring_passes', 'invalidated_cohorts',
                                              'latest_gross_usd', 'latest_stressed_net_usd', 'handoff_error')}
        start, end = state['start'], state['end']
        progress = None if start is None else db.execute(
            'SELECT count(*) FROM candles WHERE ts >= ? AND ts < ?', (start, end)
        ).fetchone()[0]
        status = {'schema_version': 1, 'updated_at_utc': utc_iso(state['observed_at']), 'phase': phase,
                  'candidate': candidate, 'cohort': state['cohorts_started'] if candidate else None,
                  'next_eligible_at_utc': utc_iso(end) if end is not None else None,
                  'stage_start_utc': utc_iso(start) if start is not None else None,
                  'stage_hours_planned': (end - start) // HOUR if start is not None else None,
                  'stage_hours_observed': progress, 'paper_qualified': phase == 'monitoring',
                  'latest_closed_open_utc': utc_iso(latest), 'observed_candles': observations,
                  'gap_events': gaps, 'source_revisions': revisions, 'next_step': next_steps[phase],
                  'pending_evidence_sha256': state['pending_sha'], **fields}
        atomic_write(directory / 'status.json', json_bytes(status))
    return status


def step(directory, protocol, rows, now, capture_sha):
    paths = (Path(__file__), Path(__file__).with_name('market_data.py'))
    study = digest(json_bytes([protocol, *(digest(path.read_bytes().replace(b'\r\n', b'\n')) for path in paths)]))
    db = database(directory)
    try:
        with db:
            db.execute('BEGIN IMMEDIATE')
            saved = db.execute('SELECT payload FROM state WHERE id=1').fetchone()
            ingest(db, rows, now, capture_sha)
            if saved is None:
                state = {'study_sha256': study, 'observed_at': now, 'library_sequence': 0, 'cohorts_started': 0,
                         'cohorts_failed': 0, 'screening_passes': 0, 'confirmation_passes': 0,
                         'latest_decision': None, 'latest_gross_usd': None, 'latest_stressed_net_usd': None,
                         'pending_sha': None, 'screening_sha': None, 'qualified_sha': None, 'handoff_error': None,
                         'monitoring_blocks_completed': 0, 'monitoring_passes': 0, 'invalidated_cohorts': 0}
                register(db, state, {'schema_version': 1, 'sequence': 1, 'reviewer': 'Astra',
                                     'review_reference': 'Committed initial protocol and pre-activation execution gate',
                                     'candidates': protocol['candidates']}, now, protocol)
            else:
                state = json.loads(saved[0])
                if state['study_sha256'] != study:
                    raise ValueError('Preregistered protocol or engine changed after activation')
                now = max(now, state['observed_at'])
                state.update(observed_at=now, handoff_error=None)
                invalidate_revised_dependency(db, state, now, protocol)
                try:
                    receive(db, directory, state, now, protocol)
                except ValueError as error:
                    state['handoff_error'] = str(error)
                if state['phase'] in ('screening', 'confirmation', 'monitoring') and now >= state['end']:
                    record_block(db, state, now, protocol)
            db.execute('INSERT OR REPLACE INTO state VALUES (1, ?)', (json_bytes(state),))
        return publish(db, directory)
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, default=ROOT / 'state/research')
    args = parser.parse_args()
    try:
        protocol = json.loads(PROTOCOL.read_bytes())
        status = step(args.state_dir, protocol, *fetch())
        print(f"{status['phase']}: {status['next_step']}")
    except (ValueError, OSError, KeyError, TypeError, sqlite3.Error) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()
