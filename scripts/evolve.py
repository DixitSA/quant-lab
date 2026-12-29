"""Mine historical candles across generations, learning from each: the search
concentrates on survivors, never re-tests a killed fingerprint, and only a
candidate that clears a disjoint out-of-sample window is confirmed. Reuses the
sealed forward engine's costed scorer read-only and records confirmed findings
as hash-linked lessons the existing memory tool can verify.

This proves a self-improving *search*, not profitability: if every candidate
fails out-of-sample that is the correct result, and the proof of improvement is
in the ledger (repeats skipped, search narrowing), not in any profit number.
"""

import argparse
import hashlib
import json
import random
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

if __package__:
    from .market_data import HOUR, ROOT
    from .research_cycle import PROTOCOL, fingerprint, score
else:
    from market_data import HOUR, ROOT
    from research_cycle import PROTOCOL, fingerprint, score

RATIOS = [round(0.4 + 0.1 * i, 1) for i in range(14)]          # 0.4 .. 1.7
HOLDS = [24, 48, 72, 96, 120, 144, 168]                        # ints within 12..168
RULES = ('calm', 'compression', 'cooling')
WARMUP = 170                                                   # protocol warmup_candles


def load_candles(db_path):
    con = sqlite3.connect(db_path)
    try:
        rows = con.execute(
            'SELECT ts, open, high, low, close, volume FROM candles ORDER BY ts'
        ).fetchall()
    finally:
        con.close()
    return [list(r) for r in rows]


def valid(rule, entry, exit_):
    # Same ordering the forward loop's validate_library enforces per rule.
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
    """One-step moves on each axis, keeping the rule's ordering constraint."""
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


def evaluate(candles, cand, protocol, minimum):
    report = score(candles, cand, WARMUP, minimum, protocol)
    strat = report['results']['strategy']
    return {'decision': report['decision'],
            'stressed_net_usd': strat['stressed']['profit_usd'],
            'natural_closes': strat['natural_closes'],
            'max_drawdown': strat['stressed']['max_marked_drawdown_fraction']}


def fitness(result):
    # Prefer PASS, then conclusive, then higher stressed net. Drives the search
    # toward regions that both trade enough and survive costs.
    return (result['decision'] == 'PASS', result['decision'] != 'INCONCLUSIVE', result['stressed_net_usd'])


def evolve(candles, protocol, generations, population, seed):
    rng = random.Random(seed)
    minimum = protocol['minimum_screening_closes']
    split = len(candles)
    # Disjoint scored windows: in-sample decisions precede out-of-sample decisions.
    in_sample = candles[: split - 260]
    out_sample = candles[split - 430:]
    ledger = {}          # fingerprint -> in-sample result   (the ratchet / memory)
    history = []
    pool = []
    full_grid = list(grid())
    for gen in range(generations):
        if gen == 0:
            batch = rng.sample(full_grid, min(population, len(full_grid)))
        else:
            seeds = [c for c, _ in pool[: max(2, population // 6)]]
            cands, pulls = [], 0
            for s in seeds:
                for nb in neighbours(s):
                    cands.append(nb)
            rng.shuffle(cands)
            batch = cands
        proposed = skipped = 0
        for cand in batch:
            fp = fingerprint(cand)
            proposed += 1
            if fp in ledger:
                skipped += 1
                continue
            ledger[fp] = evaluate(in_sample, cand, protocol, minimum)
            if len(ledger) >= population * (gen + 1) and gen > 0:
                break
        # Rank everything seen so far; carry the best forward.
        pool = sorted(ledger.items(), key=lambda kv: fitness(kv[1]), reverse=True)
        pool = [(dict(zip(('rule', 'entry_ratio', 'exit_ratio', 'hold_hours'), fp)), r) for fp, r in pool]
        best = pool[0][1]
        is_pass = sum(r['decision'] == 'PASS' for _, r in pool)
        history.append({'generation': gen, 'proposed': proposed, 'skipped_as_repeat': skipped,
                        'distinct_tested_total': len(ledger), 'in_sample_passes_total': is_pass,
                        'best_in_sample_net_usd': round(best['stressed_net_usd'], 2),
                        'best_in_sample_decision': best['decision']})
    # Out-of-sample confirmation on candidates that passed in-sample.
    confirmed = []
    for cand, r in pool:
        if r['decision'] != 'PASS':
            continue
        oos = evaluate(out_sample, cand, protocol, minimum)
        rec = {'candidate': cand, 'in_sample': r, 'out_of_sample': oos,
               'confirmed': oos['decision'] == 'PASS'}
        if oos['decision'] == 'PASS':
            confirmed.append(rec)
    return {'history': history, 'distinct_tested': len(ledger), 'pool_top': pool[:5],
            'confirmed': confirmed, 'in_sample_candles': len(in_sample),
            'out_of_sample_candles': len(out_sample)}


def slug(cand):
    return 'evo-{rule}-{e}-{x}-{h}'.format(rule=cand['rule'], e=int(cand['entry_ratio'] * 100),
                                           x=int(cand['exit_ratio'] * 100), h=cand['hold_hours'])


def write_lesson(root, rec, span, now):
    """Emit a hash-linked experiment record + lesson the memory tool can verify."""
    stem = f"{now:%Y-%m-%d}-{slug(rec['candidate'])}"
    exp_rel = f'research/experiments/{stem}.json'
    exp_path = root / exp_rel
    exp_path.parent.mkdir(parents=True, exist_ok=True)
    experiment = {'schema_version': 1, 'hypothesis_id': 'HISTORICAL-EVOLUTION',
                  'candidate': rec['candidate'], 'in_sample': rec['in_sample'],
                  'out_of_sample': rec['out_of_sample'], 'window_utc': span,
                  'modeled_fee_each_side': 0.008, 'modeled_adverse_price_each_side': 0.001,
                  'recorded_at_utc': now.isoformat()}
    data = json.dumps(experiment, ensure_ascii=False, indent=2).encode('utf-8')
    exp_path.write_bytes(data)
    sha = hashlib.sha256(data.replace(b'\r\n', b'\n')).hexdigest()
    net = rec['out_of_sample']['stressed_net_usd']
    lesson = {
        'hypothesis_id': 'HISTORICAL-EVOLUTION',
        'hypothesis': f"Vol-regime {rec['candidate']['rule']} rule survives a disjoint out-of-sample window after costs.",
        'context': f"Generational search over {span} Kraken BTC/USD 1h candles with 0.8% fee and 0.1% stress per side.",
        'outcome': f"Out-of-sample stressed net ${net:.2f}; decision {rec['out_of_sample']['decision']}.",
        'untested': 'Only one 30-day span and a single disjoint holdout; power is low and regime is narrow.',
        'next_change': 'Confirm prospectively in the forward loop before any further weight.',
        'acceptance': 'Positive gross, stressed net at least $2 above cash and passive, drawdown at most 5%.',
        'trial': {'dataset': f'Kraken XBTUSD 1h, {span}',
                  'window': f"in-sample then disjoint out-of-sample; {rec['candidate']['hold_hours']}h hold",
                  'strategy': f"volatility-regime {rec['candidate']['rule']} entry {rec['candidate']['entry_ratio']} exit {rec['candidate']['exit_ratio']}",
                  'execution': 'shadow fills, 0.008 fee and 0.001 adverse price each side on $100 notional'},
        'evidence': {'path': exp_rel, 'sha256': sha}}
    mem_path = root / 'agents' / 'memory' / f'{stem}.json'
    mem_path.parent.mkdir(parents=True, exist_ok=True)
    mem_path.write_text(json.dumps(lesson, ensure_ascii=False, indent=2), encoding='utf-8')
    return exp_rel, f'agents/memory/{stem}.json'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=ROOT / 'state' / 'cycle.sqlite3')
    parser.add_argument('--generations', type=int, default=6)
    parser.add_argument('--population', type=int, default=24)
    parser.add_argument('--seed', type=int, default=1)
    parser.add_argument('--write-lessons', action='store_true',
                        help='record out-of-sample-confirmed survivors into the git-tracked memory ledger')
    parser.add_argument('--out', type=Path, default=ROOT / 'state' / 'evolution')
    args = parser.parse_args(argv)

    candles = load_candles(args.db)
    if len(candles) < 600:
        parser.exit(1, f'need >=600 candles, have {len(candles)}; run research_cycle first\n')
    protocol = json.loads(PROTOCOL.read_bytes())
    result = evolve(candles, protocol, args.generations, args.population, args.seed)
    span = f"{datetime.fromtimestamp(candles[0][0], UTC):%Y-%m-%d}..{datetime.fromtimestamp(candles[-1][0], UTC):%Y-%m-%d}"

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / 'ledger.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=list), encoding='utf-8')

    print(f'Span {span} | in-sample {result["in_sample_candles"]}c | out-of-sample {result["out_of_sample_candles"]}c')
    print(f'{"gen":>3} {"proposed":>8} {"repeats-skipped":>15} {"distinct":>8} {"IS-pass":>7} {"best-IS-net$":>12} {"decision":>12}')
    for h in result['history']:
        print(f'{h["generation"]:>3} {h["proposed"]:>8} {h["skipped_as_repeat"]:>15} {h["distinct_tested_total"]:>8} '
              f'{h["in_sample_passes_total"]:>7} {h["best_in_sample_net_usd"]:>12} {h["best_in_sample_decision"]:>12}')
    print(f'\nDistinct fingerprints tested: {result["distinct_tested"]} '
          f'(every repeat above was skipped, not re-run -- the memory ratchet)')
    print(f'Out-of-sample confirmed survivors: {len(result["confirmed"])}')
    for rec in result['confirmed']:
        print(f'  {slug(rec["candidate"])}: OOS stressed net ${rec["out_of_sample"]["stressed_net_usd"]:.2f}, '
              f'drawdown {rec["out_of_sample"]["max_drawdown"]:.1%}')
    if not result['confirmed']:
        print('  none -- no copied/mutated rule beat cash+passive out-of-sample after costs. '
              'Correct outcome: do not trade these.')

    if args.write_lessons and result['confirmed']:
        now = datetime.now(UTC)
        for rec in result['confirmed']:
            exp, mem = write_lesson(ROOT, rec, span, now)
            print(f'  recorded lesson {mem} -> {exp}')


if __name__ == '__main__':
    main()
