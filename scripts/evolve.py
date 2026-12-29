"""Mine years of historical candles across generations, learning from each: the
search concentrates on survivors, never re-tests a killed fingerprint, and widens
again (random restart) whenever it stalls. A candidate is only CONFIRMED if it
clears the costed gate on EVERY disjoint out-of-sample fold -- not one lucky
holdout. Reuses the sealed forward engine's costed scorer read-only and records
confirmed findings as hash-linked lessons the existing memory tool can verify.

Honesty: searching wider over more candidates raises the chance that something
passes by luck (multiple testing). That is why confirmation requires passing
every out-of-sample fold and the distinct-tested count is reported -- a single
pass among thousands is not evidence. If nothing clears every fold, that is the
correct result: there is no edge in this rule-space, and the lab says so.
"""

import argparse
import hashlib
import json
import random
import sqlite3
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

if __package__:
    from .market_data import ROOT
    from .research_cycle import PROTOCOL, fingerprint, score
else:
    from market_data import ROOT
    from research_cycle import PROTOCOL, fingerprint, score

HOUR = 3600
WARMUP = 170                                                    # protocol warmup_candles
MIN_FOLD = WARMUP + 150                                         # smallest fold that can be scored
RATIOS = [round(0.30 + 0.05 * i, 2) for i in range(33)]        # 0.30 .. 1.90, fine grid
HOLDS = list(range(12, 169, 12))                               # 12 .. 168
RULES = ('calm', 'compression', 'cooling')
BITSTAMP = 'https://www.bitstamp.net/api/v2/ohlc/btcusd/?step=3600&limit=1000&start={start}'


# ---- data -----------------------------------------------------------------

def _http(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 quant-lab-research/1'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def fetch_history(cache_db, target_hours):
    """Page hourly BTC/USD OHLC from Bitstamp into a local cache, incrementally."""
    cache_db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(cache_db)
    con.execute('CREATE TABLE IF NOT EXISTS candles (ts INTEGER PRIMARY KEY, open REAL, high REAL, '
                'low REAL, close REAL, volume REAL)')
    now = int(datetime.now(UTC).timestamp()) // HOUR * HOUR
    have_max = con.execute('SELECT max(ts) FROM candles').fetchone()[0]
    start = max(now - target_hours * HOUR, (have_max + HOUR) if have_max else 0)
    added = 0
    while start < now:
        rows = _http(BITSTAMP.format(start=start)).get('data', {}).get('ohlc', [])
        rows = [r for r in rows if int(r['timestamp']) < now]
        if not rows:
            break
        con.executemany('INSERT OR IGNORE INTO candles VALUES (?,?,?,?,?,?)',
                        [(int(r['timestamp']), float(r['open']), float(r['high']), float(r['low']),
                          float(r['close']), float(r['volume'])) for r in rows])
        added += len(rows)
        start = int(rows[-1]['timestamp']) + HOUR
    con.commit()
    rows = con.execute('SELECT ts, open, high, low, close, volume FROM candles ORDER BY ts').fetchall()
    con.close()
    return [list(r) for r in rows][-target_hours:], added


def load_cycle_candles(db_path):
    con = sqlite3.connect(db_path)
    try:
        rows = con.execute('SELECT ts, open, high, low, close, volume FROM candles ORDER BY ts').fetchall()
    finally:
        con.close()
    return [list(r) for r in rows]


# ---- strategy space -------------------------------------------------------

def valid(rule, entry, exit_):
    return (exit_ < entry) if rule == 'cooling' else (entry < exit_)


def candidate(rule, entry, exit_, hold):
    return {'rule': rule, 'entry_ratio': entry, 'exit_ratio': exit_, 'hold_hours': hold}


def grid():
    for rule in RULES:
        for entry in RATIOS:
            for exit_ in RATIOS:
                if valid(rule, entry, exit_):
                    for hold in HOLDS:
                        yield candidate(rule, entry, exit_, hold)


def neighbours(cand):
    rule, entry, exit_, hold = fingerprint(cand)
    out = []
    for axis, values, cur in (('entry_ratio', RATIOS, entry), ('exit_ratio', RATIOS, exit_), ('hold_hours', HOLDS, hold)):
        i = values.index(cur) if cur in values else -1
        for j in (i - 1, i + 1):
            if 0 <= j < len(values):
                nxt = dict(cand); nxt[axis] = values[j]
                if valid(nxt['rule'], nxt['entry_ratio'], nxt['exit_ratio']):
                    out.append(nxt)
    return out


# ---- evaluation -----------------------------------------------------------

def evaluate(candles, cand, protocol, minimum):
    report = score(candles, cand, WARMUP, minimum, protocol)
    strat = report['results']['strategy']
    return {'decision': report['decision'],
            'stressed_net_usd': round(strat['stressed']['profit_usd'], 2),
            'natural_closes': strat['natural_closes'],
            'max_drawdown': round(strat['stressed']['max_marked_drawdown_fraction'], 4)}


def fitness(result):
    return (result['decision'] == 'PASS', result['decision'] != 'INCONCLUSIVE', result['stressed_net_usd'])


def split_folds(candles, requested):
    folds = max(2, min(requested, len(candles) // MIN_FOLD))
    size = len(candles) // folds
    return [candles[i * size: (i + 1) * size if i < folds - 1 else len(candles)] for i in range(folds)]


def evolve(candles, protocol, generations, population, seed, folds=5):
    rng = random.Random(seed)
    minimum = protocol['minimum_screening_closes']
    blocks = split_folds(candles, folds)
    train, holdouts = blocks[0], blocks[1:]
    full_grid = list(grid())
    ledger = {}          # fingerprint -> train result (the ratchet / memory)
    history = []
    pool = []
    restarts = 0
    for gen in range(generations):
        if gen == 0:
            batch = rng.sample(full_grid, min(population, len(full_grid)))
        else:
            seeds = [c for c, _ in pool[: max(2, population // 6)]]
            batch = [nb for s in seeds for nb in neighbours(s)]
            rng.shuffle(batch)
        proposed = skipped = added = 0
        for cand in batch:
            fp = fingerprint(cand)
            proposed += 1
            if fp in ledger:
                skipped += 1
                continue
            ledger[fp] = evaluate(train, cand, protocol, minimum)
            added += 1
        did_restart = added == 0 and gen > 0
        if did_restart:
            # Search stalled on the survivors' neighbourhood: widen again.
            restarts += 1
            fresh = rng.sample(full_grid, min(population, len(full_grid)))
            for cand in fresh:
                fp = fingerprint(cand)
                proposed += 1
                if fp in ledger:
                    skipped += 1
                    continue
                ledger[fp] = evaluate(train, cand, protocol, minimum)
                added += 1
        pool = [(dict(zip(('rule', 'entry_ratio', 'exit_ratio', 'hold_hours'), fp)), r)
                for fp, r in sorted(ledger.items(), key=lambda kv: fitness(kv[1]), reverse=True)]
        best = pool[0][1]
        history.append({'generation': gen, 'proposed': proposed, 'skipped_as_repeat': skipped,
                        'new_this_gen': added, 'restart': did_restart,
                        'distinct_tested_total': len(ledger),
                        'in_sample_passes_total': sum(r['decision'] == 'PASS' for _, r in pool),
                        'best_in_sample_net_usd': best['stressed_net_usd'],
                        'best_in_sample_decision': best['decision']})

    # Walk-forward: a train PASS must clear the gate on EVERY out-of-sample fold.
    confirmed = []
    for cand, r in pool:
        if r['decision'] != 'PASS':
            continue
        fold_results = [evaluate(block, cand, protocol, minimum) for block in holdouts]
        passed = sum(fr['decision'] == 'PASS' for fr in fold_results)
        rec = {'candidate': cand, 'in_sample': r,
               'out_of_sample': min(fold_results, key=lambda fr: fitness(fr)) if fold_results else r,
               'folds_passed': passed, 'folds_total': len(holdouts), 'per_fold': fold_results,
               'confirmed': passed == len(holdouts) and len(holdouts) >= 1}
        if rec['confirmed']:
            confirmed.append(rec)
    return {'history': history, 'distinct_tested': len(ledger), 'restarts': restarts,
            'pool_top': pool[:5], 'confirmed': confirmed, 'folds': len(blocks),
            'train_candles': len(train), 'holdout_folds': len(holdouts),
            'total_candles': len(candles)}


# ---- memory ---------------------------------------------------------------

def slug(cand):
    return 'evo-{rule}-{e}-{x}-{h}'.format(rule=cand['rule'], e=int(cand['entry_ratio'] * 100),
                                           x=int(cand['exit_ratio'] * 100), h=cand['hold_hours'])


def write_lesson(root, rec, span, now):
    stem = f"{now:%Y-%m-%d}-{slug(rec['candidate'])}"
    exp_rel = f'research/experiments/{stem}.json'
    exp_path = root / exp_rel
    exp_path.parent.mkdir(parents=True, exist_ok=True)
    experiment = {'schema_version': 1, 'hypothesis_id': 'HISTORICAL-EVOLUTION',
                  'candidate': rec['candidate'], 'in_sample': rec['in_sample'],
                  'out_of_sample': rec['out_of_sample'], 'folds': rec.get('per_fold'),
                  'folds_passed': rec.get('folds_passed'), 'folds_total': rec.get('folds_total'),
                  'window_utc': span, 'modeled_fee_each_side': 0.008,
                  'modeled_adverse_price_each_side': 0.001, 'recorded_at_utc': now.isoformat()}
    data = json.dumps(experiment, ensure_ascii=False, indent=2).encode('utf-8')
    exp_path.write_bytes(data)
    sha = hashlib.sha256(data.replace(b'\r\n', b'\n')).hexdigest()
    net = rec['out_of_sample']['stressed_net_usd']
    passed = rec.get('folds_passed', 0)
    total = rec.get('folds_total', 0)
    lesson = {
        'hypothesis_id': 'HISTORICAL-EVOLUTION',
        'hypothesis': f"Vol-regime {rec['candidate']['rule']} rule clears every out-of-sample fold after costs.",
        'context': f"Generational walk-forward over {span} BTC/USD 1h candles, 0.8% fee and 0.1% stress per side.",
        'outcome': f"Passed {passed}/{total} disjoint out-of-sample folds; worst-fold stressed net ${net:.2f}.",
        'untested': 'Historical only; survives folds but not yet prospective forward confirmation. Regime is narrow.',
        'next_change': 'Confirm prospectively in the sealed forward loop on independent Kraken data before any weight.',
        'acceptance': 'Positive gross, stressed net at least $2 above cash and passive, drawdown at most 5%, every fold.',
        'trial': {'dataset': f'BTC/USD 1h, {span}',
                  'window': f"train fold then {total} disjoint out-of-sample folds; {rec['candidate']['hold_hours']}h hold",
                  'strategy': f"volatility-regime {rec['candidate']['rule']} entry {rec['candidate']['entry_ratio']} exit {rec['candidate']['exit_ratio']}",
                  'execution': 'shadow fills, 0.008 fee and 0.001 adverse price each side on $100 notional'},
        'evidence': {'path': exp_rel, 'sha256': sha}}
    mem_path = root / 'agents' / 'memory' / f'{stem}.json'
    mem_path.parent.mkdir(parents=True, exist_ok=True)
    mem_path.write_text(json.dumps(lesson, ensure_ascii=False, indent=2), encoding='utf-8')
    return exp_rel, f'agents/memory/{stem}.json'


# ---- cli ------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache', type=Path, default=ROOT / 'state' / 'history.sqlite3')
    parser.add_argument('--cycle-db', type=Path, default=ROOT / 'state' / 'cycle.sqlite3')
    parser.add_argument('--hours', type=int, default=12000, help='target hours of history to mine (~500d)')
    parser.add_argument('--generations', type=int, default=12)
    parser.add_argument('--population', type=int, default=40)
    parser.add_argument('--folds', type=int, default=5)
    parser.add_argument('--seed', type=int, default=1)
    parser.add_argument('--write-lessons', action='store_true')
    parser.add_argument('--out', type=Path, default=ROOT / 'state' / 'evolution')
    args = parser.parse_args(argv)

    source = 'bitstamp'
    try:
        candles, added = fetch_history(args.cache, args.hours)
        if len(candles) < 600:
            raise ValueError('too few from source')
    except Exception as e:  # offline or source down: fall back to the sealed loop's own candles
        print(f'history source unavailable ({e}); falling back to cycle candles')
        candles, source = load_cycle_candles(args.cycle_db), 'kraken-cycle-720'
        if len(candles) < 600:
            parser.exit(1, f'need >=600 candles, have {len(candles)}\n')

    protocol = json.loads(PROTOCOL.read_bytes())
    result = evolve(candles, protocol, args.generations, args.population, args.seed, args.folds)
    result['source'] = source
    span = f"{datetime.fromtimestamp(candles[0][0], UTC):%Y-%m-%d}..{datetime.fromtimestamp(candles[-1][0], UTC):%Y-%m-%d}"
    result['span'] = span

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / 'ledger.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=list), encoding='utf-8')

    print(f'Source {source} | span {span} | {result["total_candles"]}c '
          f'| {result["folds"]} folds (train {result["train_candles"]}c, {result["holdout_folds"]} holdout)')
    print(f'{"gen":>3} {"proposed":>8} {"skipped":>8} {"new":>5} {"distinct":>8} {"IS-pass":>7} {"best-IS-net$":>12} {"decision":>10}')
    for h in result['history']:
        print(f'{h["generation"]:>3} {h["proposed"]:>8} {h["skipped_as_repeat"]:>8} {h["new_this_gen"]:>5} '
              f'{h["distinct_tested_total"]:>8} {h["in_sample_passes_total"]:>7} '
              f'{h["best_in_sample_net_usd"]:>12} {h["best_in_sample_decision"]:>10}')
    print(f'\nDistinct strategies tested: {result["distinct_tested"]} ({result["restarts"]} widening restarts). '
          'More tested -> a single pass is likelier luck; that is why confirmation needs every fold.')
    print(f'Confirmed (cleared EVERY out-of-sample fold): {len(result["confirmed"])}')
    for rec in result['confirmed']:
        c = rec['candidate']
        print(f"  ** {c['rule']} e{c['entry_ratio']}/x{c['exit_ratio']}/{c['hold_hours']}h: "
              f"{rec['folds_passed']}/{rec['folds_total']} folds, worst net ${rec['out_of_sample']['stressed_net_usd']:.2f}")
    if not result['confirmed']:
        print('  none -- no rule beat cash+passive across every out-of-sample fold after costs. '
              'No edge in this rule-space. Correct outcome: do not trade.')

    if args.write_lessons and result['confirmed']:
        # The repo is public: a confirmed edge is the asset. Write it ONLY to the
        # gitignored private vault under state/, never to git-tracked paths.
        vault = args.out.parent / 'vault'
        now = datetime.now(UTC)
        for rec in result['confirmed']:
            exp, mem = write_lesson(vault, rec, span, now)
            print(f'  recorded PRIVATE edge -> state/vault/{mem} (not tracked by git)')


if __name__ == '__main__':
    main()
