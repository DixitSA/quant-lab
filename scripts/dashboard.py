"""One-screen, human-readable progress tracker. Hands-off answer to the only
question that matters: is there an edge yet, or not? Reads the forward loop's
status, the historical evolver's ledger, and the memory lessons. Writes nothing.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATUS = ROOT / 'state' / 'status.json'
LEDGER = ROOT / 'state' / 'evolution' / 'ledger.json'
DISCOVERY = ROOT / 'state' / 'discovery' / 'ledger.json'
CARRY = ROOT / 'state' / 'carry' / 'ledger.json'
VERDICT = ROOT / 'state' / 'judge.json'
MEMORY = ROOT / 'agents' / 'memory'


def load(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def line(label, value):
    print(f'  {label:<28} {value}')


def main():
    status = load(STATUS)
    ledger = load(LEDGER)
    discovery = load(DISCOVERY)
    carry = load(CARRY)
    verdict = load(VERDICT)
    lessons = sorted(MEMORY.glob('*.json')) if MEMORY.is_dir() else []

    # The judge (scripts/judge.py) is the sole authority on whether anything
    # clears the user's bar; the dashboard just reports its verdict.
    confirmed = (ledger or {}).get('confirmed') or []
    edge = bool(verdict and verdict.get('present'))

    print('=' * 62)
    if edge:
        print('  ** PRESENT: ' + ', '.join(verdict['present_sources']) +
              ' -- review before any capital **')
    else:
        print('  STATUS: nothing clears the bar yet. Testing continues hands-off.')
    print('=' * 62)

    print('\nForward loop (prospective, no lookahead):')
    if status:
        line('phase', status.get('phase'))
        line('current candidate', status.get('candidate'))
        line('strategies cohorts started', status.get('cohorts_started'))
        line('cohorts failed', status.get('cohorts_failed'))
        line('screening/confirm passes', f"{status.get('screening_passes')}/{status.get('confirmation_passes')}")
        line('paper-qualified', status.get('paper_qualified'))
        line('observed candles', status.get('observed_candles'))
        line('last closed candle (UTC)', status.get('latest_closed_open_utc'))
        line('next step', status.get('next_step'))
    else:
        print('  (no forward status yet -- run scripts/research_cycle.py)')

    print('\nHistorical evolver (fast, many generations):')
    if ledger:
        hist = ledger.get('history') or []
        last = hist[-1] if hist else {}
        line('data source / span', f"{ledger.get('source')} / {ledger.get('span')}")
        line('candles / folds', f"{ledger.get('total_candles')} / {ledger.get('folds')} "
                                 f"({ledger.get('holdout_folds')} holdout)")
        line('distinct strategies tested', f"{ledger.get('distinct_tested')} "
                                           f"({ledger.get('restarts')} widening restarts)")
        line('generations run', len(hist))
        line('repeats skipped (last gen)', last.get('skipped_as_repeat'))
        line('in-sample passes', last.get('in_sample_passes_total'))
        line('best in-sample net $', last.get('best_in_sample_net_usd'))
        line('confirmed (every fold)', len(confirmed))
        for rec in confirmed:
            c = rec['candidate']
            print(f"    -> {c['rule']} e{c['entry_ratio']}/x{c['exit_ratio']}/{c['hold_hours']}h "
                  f"{rec.get('folds_passed')}/{rec.get('folds_total')} folds, "
                  f"worst net ${rec['out_of_sample']['stressed_net_usd']:.2f}")
    else:
        print('  (no evolver ledger yet -- run scripts/evolve.py)')

    print('\nMulti-family discovery (archetypes vs luck baseline):')
    if discovery:
        line('data source / span', f"{discovery.get('source')} / {discovery.get('span')}")
        fams = discovery.get('families') or {}
        for fam, r in fams.items():
            print(f"    {fam:<22} tested {r.get('distinct'):>4}  IS-pass {r.get('in_sample_passes'):>3}  "
                  f"confirmed {len(r.get('confirmed') or []):>2}")
        line('real confirmed', discovery.get('real_confirmed'))
        line('expected from luck (null)', discovery.get('null_confirmed'))
        line('edge above luck?', discovery.get('edge_above_luck'))
    else:
        print('  (no discovery ledger yet -- run scripts/discover.py)')

    print('\nFunding carry (delta-neutral, structural premium):')
    if carry:
        line('coins scanned (liquid)', f"{carry.get('scanned')} ({carry.get('liquid_scanned')})")
        line('cash bar / risk haircut', f"{carry.get('cash_apr'):.1%} / {carry.get('risk_haircut_apr'):.1%}")
        for r in sorted(carry.get('rows') or [], key=lambda r: r.get('net_apr_hc', 0), reverse=True)[:6]:
            flag = '*' if r['coin'] in (carry.get('present') or []) else ' '
            print(f"    {flag} {r['coin']:<6} net {r['net_apr']:>6.1%}  afterHC {r['net_apr_hc']:>6.1%}  "
                  f"gross {r['gross_apr']:>6.1%}  maxDD {r['max_dd']:>5.1%}")
        line('clears honest bar (liquid)', f"{carry.get('present_count')} -> {', '.join(carry.get('present') or []) or 'none'}")
    else:
        print('  (no carry ledger yet -- run scripts/carry.py)')

    print(f'\nMemory ledger: {len(lessons)} verified lesson(s). '
          f"Latest: {lessons[-1].stem if lessons else 'none'}")
    print(f'\nRendered {datetime.now(UTC):%Y-%m-%d %H:%M UTC}. '
          'All results are simulated; no live authorization exists.')
    return edge


if __name__ == '__main__':
    main()
