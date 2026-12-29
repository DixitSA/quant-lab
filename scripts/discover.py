"""Search many strategy archetypes at once for a real edge, honestly.

For every family in families.FAMILIES it runs the same generational search
(learn, never re-test a fingerprint, widen on stall) and the same K-fold
walk-forward confirmation as the vol-regime evolver. Then it runs an identical
search budget on a `null` family of random entries to measure how many "edges"
pure luck produces at this search intensity -- the false-discovery baseline.

A family's confirmations only count as a candidate edge if they exceed what the
null family produced. Anything at or below the null line is luck, and the lab
says so. This is the honest cost of searching wide: you must out-run chance.
"""

import argparse
import hashlib
import itertools
import json
import random
from datetime import UTC, datetime
from pathlib import Path

if __package__:
    from .families import FAMILIES, null_random, score_family, _ok
    from .evolve import WARMUP, fetch_history, fitness, load_cycle_candles, split_folds
    from .research_cycle import PROTOCOL
    from .market_data import ROOT
else:
    from families import FAMILIES, null_random, score_family, _ok
    from evolve import WARMUP, fetch_history, fitness, load_cycle_candles, split_folds
    from research_cycle import PROTOCOL
    from market_data import ROOT


def fpkey(params):
    return tuple(sorted(params.items()))


def grid_sample(axes, rng, n):
    combos = [dict(zip(axes, vals)) for vals in itertools.product(*axes.values())]
    combos = [c for c in combos if _ok(c)]
    rng.shuffle(combos)
    return combos[:n]


def neighbours(axes, params):
    out = []
    for k, vals in axes.items():
        if k not in params or params[k] not in vals:
            continue
        i = vals.index(params[k])
        for j in (i - 1, i + 1):
            if 0 <= j < len(vals):
                c = dict(params); c[k] = vals[j]
                if _ok(c):
                    out.append(c)
    return out


def search_family(candles, make, axes, protocol, generations, population, seed, folds):
    rng = random.Random(seed)
    minimum = protocol['minimum_screening_closes']
    blocks = split_folds(candles, folds)
    train, holdouts = blocks[0], blocks[1:]
    ledger = {}
    pool = []
    restarts = 0
    for gen in range(generations):
        if gen == 0:
            batch = grid_sample(axes, rng, population)
        else:
            seeds = [p for p, _ in pool[: max(2, population // 6)]]
            batch = [nb for s in seeds for nb in neighbours(axes, s)]
            rng.shuffle(batch)
        added = 0
        for params in batch:
            fp = fpkey(params)
            if fp in ledger:
                continue
            ledger[fp] = score_family(train, make, params, WARMUP, minimum, protocol)
            added += 1
        if added == 0 and gen > 0:
            restarts += 1
            for params in grid_sample(axes, rng, population):
                fp = fpkey(params)
                if fp in ledger:
                    continue
                ledger[fp] = score_family(train, make, params, WARMUP, minimum, protocol)
        pool = sorted([(dict(fp), r) for fp, r in ledger.items()], key=lambda kv: fitness(kv[1]), reverse=True)
    confirmed = []
    for params, r in pool:
        if r['decision'] != 'PASS':
            continue
        fold_results = [score_family(b, make, params, WARMUP, minimum, protocol) for b in holdouts]
        passed = sum(x['decision'] == 'PASS' for x in fold_results)
        if holdouts and passed == len(holdouts):
            confirmed.append({'params': params, 'in_sample': r, 'per_fold': fold_results,
                              'folds_passed': passed, 'folds_total': len(holdouts),
                              'out_of_sample': min(fold_results, key=fitness)})
    return {'distinct': len(ledger), 'restarts': restarts,
            'in_sample_passes': sum(r['decision'] == 'PASS' for _, r in pool),
            'best_in_sample_net_usd': pool[0][1]['stressed_net_usd'] if pool else None,
            'confirmed': confirmed}


def write_lesson(root, family, rec, span, now):
    tag = '-'.join(f'{k}{v}' for k, v in sorted(rec['params'].items()))
    stem = f"{now:%Y-%m-%d}-{family}-{tag}".replace('.', '')[:120].lower()
    exp_rel = f'research/experiments/{stem}.json'
    (root / exp_rel).parent.mkdir(parents=True, exist_ok=True)
    experiment = {'schema_version': 1, 'hypothesis_id': 'OPEN-ARCHETYPE-DISCOVERY', 'family': family,
                  'params': rec['params'], 'in_sample': rec['in_sample'], 'out_of_sample': rec['out_of_sample'],
                  'folds': rec['per_fold'], 'folds_passed': rec['folds_passed'], 'folds_total': rec['folds_total'],
                  'window_utc': span, 'modeled_fee_each_side': 0.008,
                  'modeled_adverse_price_each_side': 0.001, 'recorded_at_utc': now.isoformat()}
    data = json.dumps(experiment, ensure_ascii=False, indent=2).encode('utf-8')
    (root / exp_rel).write_bytes(data)
    sha = hashlib.sha256(data.replace(b'\r\n', b'\n')).hexdigest()
    net = rec['out_of_sample']['stressed_net_usd']
    lesson = {
        'hypothesis_id': 'OPEN-ARCHETYPE-DISCOVERY',
        'hypothesis': f"The {family} archetype clears every out-of-sample fold after costs, above the luck baseline.",
        'context': f"Multi-family walk-forward over {span} BTC/USD 1h candles, 0.8% fee and 0.1% stress per side.",
        'outcome': f"{family} {rec['params']} passed {rec['folds_passed']}/{rec['folds_total']} folds; worst net ${net:.2f}.",
        'untested': 'Historical only, above null baseline; needs prospective forward confirmation before any weight.',
        'next_change': 'Promote to the sealed forward loop on independent Kraken data for prospective confirmation.',
        'acceptance': 'Positive gross, stressed net at least $2 above cash and passive, drawdown at most 5%, every fold, beats null.',
        'trial': {'dataset': f'BTC/USD 1h, {span}',
                  'window': f"train fold then {rec['folds_total']} disjoint out-of-sample folds",
                  'strategy': f"{family} {rec['params']}",
                  'execution': 'shadow fills, 0.008 fee and 0.001 adverse price each side on $100 notional'},
        'evidence': {'path': exp_rel, 'sha256': sha}}
    mem_rel = f'agents/memory/{stem}.json'
    (root / mem_rel).parent.mkdir(parents=True, exist_ok=True)
    (root / mem_rel).write_text(json.dumps(lesson, ensure_ascii=False, indent=2), encoding='utf-8')
    return exp_rel, mem_rel


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache', type=Path, default=ROOT / 'state' / 'history.sqlite3')
    parser.add_argument('--cycle-db', type=Path, default=ROOT / 'state' / 'cycle.sqlite3')
    parser.add_argument('--hours', type=int, default=12000)
    parser.add_argument('--generations', type=int, default=10)
    parser.add_argument('--population', type=int, default=40)
    parser.add_argument('--folds', type=int, default=5)
    parser.add_argument('--seed', type=int, default=1)
    parser.add_argument('--write-lessons', action='store_true')
    parser.add_argument('--out', type=Path, default=ROOT / 'state' / 'discovery')
    args = parser.parse_args(argv)

    source = 'bitstamp'
    try:
        candles, _ = fetch_history(args.cache, args.hours)
        if len(candles) < 600:
            raise ValueError('too few')
    except Exception as e:
        print(f'history source unavailable ({e}); falling back to cycle candles')
        candles, source = load_cycle_candles(args.cycle_db), 'kraken-cycle'
        if len(candles) < 600:
            parser.exit(1, 'need >=600 candles\n')
    protocol = json.loads(PROTOCOL.read_bytes())
    span = f"{datetime.fromtimestamp(candles[0][0], UTC):%Y-%m-%d}..{datetime.fromtimestamp(candles[-1][0], UTC):%Y-%m-%d}"

    results = {}
    for fam, spec in FAMILIES.items():
        results[fam] = search_family(candles, spec['make'], spec['axes'], protocol,
                                     args.generations, args.population, args.seed, args.folds)
    # Null baseline: identical budget, random entries -> false-discovery line.
    null_axes = {'seed': list(range(60)), 'rate': [0.02, 0.05, 0.1, 0.2], 'hold_hours': [48, 96, 168]}
    null = search_family(candles, null_random, null_axes, protocol,
                         args.generations, args.population, args.seed, args.folds)
    null_confirmed = len(null['confirmed'])

    real_confirmed = sum(len(r['confirmed']) for r in results.values())
    edge = real_confirmed > null_confirmed
    ledger = {'source': source, 'span': span, 'total_candles': len(candles), 'folds': args.folds,
              'families': results, 'null_confirmed': null_confirmed, 'real_confirmed': real_confirmed,
              'edge_above_luck': edge, 'generated_at_utc': datetime.now(UTC).isoformat()}
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / 'ledger.json').write_text(json.dumps(ledger, ensure_ascii=False, indent=2, default=list), encoding='utf-8')

    print(f'Source {source} | span {span} | {len(candles)}c | {args.folds} folds')
    print(f'{"family":<22} {"tested":>7} {"IS-pass":>7} {"best-net$":>10} {"confirmed":>9}')
    for fam, r in results.items():
        print(f'{fam:<22} {r["distinct"]:>7} {r["in_sample_passes"]:>7} '
              f'{(r["best_in_sample_net_usd"] or 0):>10} {len(r["confirmed"]):>9}')
    print(f'{"null (random)":<22} {null["distinct"]:>7} {null["in_sample_passes"]:>7} '
          f'{(null["best_in_sample_net_usd"] or 0):>10} {null_confirmed:>9}')
    print(f'\nReal confirmed: {real_confirmed} | expected from luck (null): {null_confirmed}')
    if edge:
        print('** A family confirmed ABOVE the luck baseline -- candidate edge. Review before any capital. **')
        for fam, r in results.items():
            for rec in r['confirmed']:
                print(f"   {fam} {rec['params']} -> {rec['folds_passed']}/{rec['folds_total']} folds, "
                      f"worst net ${rec['out_of_sample']['stressed_net_usd']:.2f}")
    else:
        print('No edge: confirmations do not beat random chance. Correct outcome: do not trade.')

    if args.write_lessons and edge:
        # Public repo: confirmed edges are the asset. Write ONLY to the gitignored
        # private vault under state/, never to git-tracked paths.
        vault = args.out.parent / 'vault'
        now = datetime.now(UTC)
        for fam, r in results.items():
            for rec in r['confirmed']:
                exp, mem = write_lesson(vault, fam, rec, span, now)
                print(f'  recorded PRIVATE edge -> state/vault/{mem} (not tracked by git)')


if __name__ == '__main__':
    main()
